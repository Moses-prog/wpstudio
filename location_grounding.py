"""Real-world place, university, and landmark lookup for WP Studio bot and Mini App prompt engines."""

import hashlib
import logging
import re
import time
from typing import Dict, List, Optional
import httpx

logger = logging.getLogger("WPStudio")

WIKI_API = "https://en.wikipedia.org/w/api.php"
NOMINATIM_API = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "WPStudio/1.0 (+https://wpstudio.app)"
CACHE_TTL_SECONDS = 43200  # 12 hours

SHORTHAND_HINTS: Dict[str, str] = {
    "iaue": "Ignatius Ajuru University of Education",
    "uniport": "University of Port Harcourt",
    "rsu": "Rivers State University",
    "rsust": "Rivers State University",
    "unilag": "University of Lagos",
    "unn": "University of Nigeria, Nsukka",
    "oau": "Obafemi Awolowo University",
    "absu": "Abia State University",
    "futo": "Federal University of Technology Owerri",
    "delsu": "Delta State University, Nigeria",
    "lasu": "Lagos State University",
    "abu": "Ahmadu Bello University",
    "uniben": "University of Benin",
    "unizik": "Nnamdi Azikiwe University",
    "unilorin": "University of Ilorin",
    "unical": "University of Calabar",
    "knust": "Kwame Nkrumah University of Science and Technology",
    "phc": "Port Harcourt",
}

IGNORE_UPPER = {
    "AI", "UI", "UX", "IT", "TV", "VR", "AR", "3D", "4K", "8K", "HD", "PDF",
    "UGC", "CTR", "SEO", "DNA", "WP", "VS", "OK", "AM", "PM", "CEO", "CTO",
    "API", "MCP", "SSS", "UE5", "CGI", "POV", "MVP", "SAAS", "CAM", "INT", "EXT",
}

IGNORE_WORDS = {
    "a", "an", "the", "my", "your", "our", "their", "this", "that", "these", "day",
    "night", "morning", "evening", "life", "story", "tech", "startup", "laptop",
    "project", "video", "short", "long", "medium", "film", "drama", "comedy",
    "thriller", "horror", "romance", "action", "realism", "cinematic", "general",
    "universal", "audience", "buyers", "creators", "home", "office", "studio",
    "room", "bed", "kitchen", "work", "school", "college", "campus", "city",
    "town", "street", "road", "today", "tomorrow", "yesterday", "once", "one",
}

_PLACE_CACHE: Dict[str, tuple] = {}


def extract_candidate_places(text: str) -> List[str]:
    """Extract up to 4 candidate location/campus/institution names from prompt text."""
    trimmed = (text or "").strip()[:3500]
    if not trimmed:
        return []

    candidates: List[str] = []
    seen_lower = set()

    def add_candidate(raw: str) -> None:
        cleaned = re.sub(r'^[\'"(\[]+|[\'",.!?;:)\]]+$', "", raw or "")
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if len(cleaned) < 2:
            return
        lower = cleaned.lower()
        if lower in IGNORE_WORDS or cleaned.upper() in IGNORE_UPPER:
            return
        if lower in SHORTHAND_HINTS:
            cleaned = SHORTHAND_HINTS[lower]
            lower = cleaned.lower()
        if lower not in seen_lower:
            seen_lower.add(lower)
            candidates.append(cleaned)

    # 1. Explicit shorthand campuses / cities anywhere in prompt (case-insensitive)
    for short, expanded in SHORTHAND_HINTS.items():
        if re.search(rf"\b{re.escape(short)}\b", trimmed, flags=re.IGNORECASE):
            add_candidate(expanded)

    if re.search(r"\b(?:in|at|from|near|around|to)\s+ph\b", trimmed, flags=re.IGNORECASE):
        add_candidate("Port Harcourt")

    # 2. Preposition-led phrases (matches lowercase places/venues too)
    prep_matches = re.findall(
        r"\b(?:in|at|near|from|around|across|inside|outside)\s+([a-zA-Z0-9][a-zA-Z0-9'&.-]{1,32}(?:\s+[a-zA-Z0-9][a-zA-Z0-9'&.-]{1,28}){0,2})",
        trimmed,
        flags=re.IGNORECASE,
    )
    stop_tail = {"the", "a", "an", "and", "then", "when", "where", "with", "for", "to", "on", "day", "month", "year"}
    for phrase in prep_matches:
        words = phrase.strip().split()
        kept: List[str] = []
        for w in words:
            wl = w.strip(".,!?;:\"'").lower()
            if not wl or wl in stop_tail:
                break
            if wl in IGNORE_WORDS and not kept:
                kept = []
                break
            kept.append(w)
        if kept:
            add_candidate(" ".join(kept))

    # 3. Uppercase acronyms
    for acr in re.findall(r"\b([A-Z]{2,8})\b", trimmed):
        if acr not in IGNORE_UPPER:
            add_candidate(acr)

    # 4. Multi-word Proper Nouns (e.g., Port Harcourt, Victoria Island, Camden Market)
    for proper in re.findall(r"\b([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){1,2})\b", trimmed):
        add_candidate(proper)

    return candidates[:4]


def _fetch_wikipedia_place(client: httpx.Client, query: str) -> Optional[dict]:
    try:
        search = client.get(
            WIKI_API,
            params={"action": "query", "list": "search", "srsearch": query, "srlimit": 2, "format": "json"},
        )
        if search.status_code != 200:
            return None
        hits = search.json().get("query", {}).get("search", [])
        title = (hits[0].get("title") or "").strip() if hits else ""
        if not title:
            return None

        detail = client.get(
            WIKI_API,
            params={
                "action": "query",
                "prop": "extracts|categories|description",
                "titles": title,
                "explaintext": 1,
                "exintro": 1,
                "exchars": 950,
                "cllimit": 12,
                "format": "json",
            },
        )
        if detail.status_code != 200:
            return None
        pages = detail.json().get("query", {}).get("pages", {}) or {}
        page = next(iter(pages.values()), {}) if pages else {}
        if not isinstance(page, dict):
            return None

        extract = re.sub(r"\s+", " ", str(page.get("extract") or "")).strip()
        desc = str(page.get("description") or "").strip()

        kept_cats: List[str] = []
        parent_place = ""
        region_hint = ""
        for cat in page.get("categories") or []:
            cname = str(cat.get("title") or "").replace("Category:", "").strip()
            if not cname or re.match(r"^(All |Articles|Commons category|Pages |Use |Short description|Wikipedia|CS1|Coordinates)", cname, flags=re.IGNORECASE):
                continue
            kept_cats.append(cname)
            if not parent_place:
                pm = re.match(
                    r"^(?:Education|Universities|Colleges|Buildings and structures|People|History|Sport|Neighbourhoods|Towns|Populated places|Transport|Markets)\s+in\s+(.+)$",
                    cname,
                    flags=re.IGNORECASE,
                )
                if pm:
                    parent_place = pm.group(1).strip()
            if not region_hint:
                rm = re.search(r"\b(Nigeria|Ghana|Kenya|South Africa|United Kingdom|United States|Canada|India|Japan|France)\b", cname, flags=re.IGNORECASE)
                if rm:
                    region_hint = rm.group(1)

        if not region_hint:
            rm2 = re.search(r"\b(Nigerian|Nigeria|Ghana|Kenyan|Kenya|British|American|Canadian|Japanese|French|Indian)\b", f"{extract} {desc}", flags=re.IGNORECASE)
            if rm2:
                word = rm2.group(1).lower()
                region_hint = {"nigerian": "Nigeria", "kenyan": "Kenya"}.get(word, rm2.group(1))

        geo_signal = f"{extract} {desc} {' '.join(kept_cats)}".lower()
        if not re.search(
            r"\b(university|college|campus|school|polytechnic|institute|city|town|village|state|country|district|neighborhood|neighbourhood|capital|metropolis|municipality|local government|market|bridge|airport|island|street|avenue|road|located in|rivers state|lagos|abuja|port harcourt)\b",
            geo_signal,
        ):
            return None

        return {
            "title": title,
            "extract": (extract or desc)[:520],
            "categories_text": ", ".join(kept_cats[:5]),
            "region_hint": region_hint,
            "parent_place": parent_place,
        }
    except Exception:
        return None


def _fetch_nominatim_place(client: httpx.Client, query: str, country_hint: str = "") -> Optional[dict]:
    try:
        resp = client.get(
            NOMINATIM_API,
            params={"q": query, "format": "json", "addressdetails": 1, "limit": 3},
        )
        if resp.status_code != 200:
            return None
        rows = resp.json()
        if not isinstance(rows, list):
            return None
        for row in rows:
            if not isinstance(row, dict):
                continue
            addr = row.get("address") or {}
            country = str(addr.get("country") or "").strip()
            if country_hint and country and country_hint.lower() not in country.lower():
                continue
            city = str(addr.get("city") or addr.get("town") or addr.get("county") or addr.get("state") or "").strip()
            return {
                "display_name": str(row.get("display_name") or "").strip(),
                "city": city,
                "country": country,
            }
        return None
    except Exception:
        return None


def lookup_place(query: str) -> Optional[dict]:
    """Lookup a single place/institution with 12-hour in-memory TTL cache."""
    norm = (query or "").strip()
    if not norm:
        return None

    key = hashlib.sha1(norm.lower().encode("utf-8")).hexdigest()
    now = time.time()
    cached = _PLACE_CACHE.get(key)
    if cached and now - cached[0] < CACHE_TTL_SECONDS:
        return cached[1]

    result = None
    try:
        with httpx.Client(timeout=4.0, headers={"User-Agent": USER_AGENT}) as client:
            wiki = _fetch_wikipedia_place(client, norm)
            region_hint = (wiki or {}).get("region_hint", "")
            osm_query = f"{wiki['title']} {wiki.get('parent_place', '')}".strip() if wiki else norm
            osm = _fetch_nominatim_place(client, osm_query, region_hint)

            if wiki or osm:
                canonical = (wiki or {}).get("title") or (osm or {}).get("display_name") or norm
                parts: List[str] = []
                if wiki and wiki.get("extract"):
                    parts.append(wiki["extract"])
                if osm and osm.get("display_name"):
                    parts.append(f"Verified map hierarchy: {osm['display_name']}.")
                if wiki and wiki.get("categories_text"):
                    parts.append(f"Place tags: {wiki['categories_text']}.")
                result = {
                    "query": norm,
                    "canonical": canonical,
                    "summary": " ".join(parts).strip(),
                    "region_hint": region_hint or (osm or {}).get("country", ""),
                    "parent_place": (wiki or {}).get("parent_place") or (osm or {}).get("city", ""),
                }
    except Exception as exc:
        logger.debug(f"Location lookup skipped for '{norm}': {exc}")

    _PLACE_CACHE[key] = (now, result)
    return result


def build_location_grounding_context(source_text: str, explicit_location: str = "") -> str:
    """Resolve real-world places in prompt/file text and format mandatory AI grounding rules."""
    combined = f"{explicit_location}\n{source_text}".strip() if explicit_location.strip() else (source_text or "").strip()
    if not combined:
        return ""

    candidates = extract_candidate_places(combined)
    facts: List[dict] = []
    seen_titles = set()

    for cand in candidates[:3]:
        resolved = lookup_place(cand)
        if not resolved:
            continue
        ckey = resolved["canonical"].lower()
        if ckey not in seen_titles:
            seen_titles.add(ckey)
            facts.append(resolved)
        parent = resolved.get("parent_place") or ""
        if parent and len(facts) < 4:
            parent_res = lookup_place(parent)
            if parent_res and parent_res["canonical"].lower() not in seen_titles:
                seen_titles.add(parent_res["canonical"].lower())
                facts.append(parent_res)

    lines = ["REAL-WORLD PLACE & VISUAL ENVIRONMENT GROUNDING (MANDATORY):"]
    if facts:
        lines.append("VERIFIED LOCATIONS DETECTED IN PROMPT / SOURCE:")
        for f in facts:
            lines.append(f'- {f["canonical"]} (from "{f["query"]}"): {f["summary"]}')

    lines.append(
        "- Anchor EVERY story detail, Location Bible ('locations' / 'unoccupied_reference'), scene setting, dialogue reference, "
        "and image_prompt/video_prompt in the ACTUAL real-world city, state/region, campus/district architecture, roads, foliage, "
        "and local transit of the named location."
    )
    lines.append(
        "- STRICT ANTI-STEREOTYPE RULE: NEVER replace a named city, town, or university with clichés from a different city "
        "(for example: if the prompt mentions IAUE, UNIPORT, Rumuolumeni, or Port Harcourt, depict Port Harcourt / Rivers State "
        "surroundings such as Niger Delta greenery, sky-blue-and-white commercial shuttle buses, or yellow-trimmed keke tricycles — "
        "NEVER place Lagos yellow Danfo buses or Eko Bridge outside Lagos)."
    )
    return "\n".join(lines)
