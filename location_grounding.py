"""Real-world place, university, and landmark lookup for WP Studio bot and Mini App prompt engines."""

from concurrent.futures import ThreadPoolExecutor, as_completed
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
CACHE_TTL_SECONDS = 43200  # 12 hours for resolved places
MISS_CACHE_TTL_SECONDS = 120  # 2 minutes for empty lookups
MAX_LOOKUP_BUDGET_SECONDS = 6.5

SHORTHAND_PARENT_CITY: Dict[str, str] = {
    "Ignatius Ajuru University of Education": "Port Harcourt",
    "University of Port Harcourt": "Port Harcourt",
    "Rivers State University": "Port Harcourt",
    "University of Lagos": "Lagos",
    "Lagos State University": "Lagos",
}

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
    "JSON", "HTML", "HTTP", "HTTPS", "TTS", "ADHD", "ASAP", "CCTV", "FBI", "CIA",
    "SOURCE", "TITLE", "SCENE", "SCENES", "TARGET", "SCRIPT", "HOOK", "STORY",
}

IGNORE_WORDS = {
    "a", "an", "the", "my", "your", "our", "their", "this", "that", "these", "those",
    "day", "night", "morning", "evening", "afternoon", "midnight", "bedtime", "life", "story",
    "tech", "startup", "laptop", "phone", "project", "video", "short", "long", "medium",
    "film", "movie", "drama", "comedy", "thriller", "horror", "romance", "action",
    "realism", "cinematic", "general", "universal", "audience", "buyers", "creators",
    "home", "house", "office", "studio", "room", "bed", "kitchen", "work", "school",
    "preschool", "kindergarten", "class", "classroom", "college", "campus", "city",
    "town", "village", "street", "road", "today", "tomorrow", "yesterday", "once",
    "one", "two", "three", "front", "back", "hand", "time", "secret", "tears",
    "shock", "pain", "trouble", "love", "peace", "mind", "heart", "scene", "scenes",
    "title", "hook", "premise", "context", "source", "script", "dialogue", "narration",
    "character", "characters", "english", "mode", "custom", "fact", "facts", "details",
    "all", "age", "years", "year", "month", "week", "money", "business", "company",
    "market", "public", "private", "real", "space", "earth", "heaven", "hell",
    "hospital", "clinic", "court", "prison", "jail", "church", "mosque", "temple",
    "mall", "bank", "airport", "station", "park", "club", "bar", "cafe", "restaurant",
    "hotel", "beach", "forest", "woods", "island", "castle", "palace", "lab",
    "warehouse", "basement", "garage", "hallway", "elevator", "balcony", "rooftop",
    "alley", "bus", "car", "train", "plane", "ship", "traffic", "rain", "dark",
}

STOP_TAIL = {
    "the", "a", "an", "and", "or", "nor", "but", "yet", "so", "than", "then",
    "when", "where", "who", "which", "that", "while", "with", "without", "for",
    "to", "on", "of", "from", "into", "onto", "in", "at", "near", "around",
    "day", "month", "year", "years", "age", "percent",
    "building", "built", "getting", "got", "working", "living", "studying",
    "starting", "started", "making", "creating", "running", "selling", "buying",
}

NON_GEO_DESC_RE = re.compile(
    r"\b(language|dialect|ethnic group|people group|surname|given name|first name|"
    r"film|movie|song|album|single|novel|book|television|tv series|episode|"
    r"video game|software|programming|enzyme|protein|genus|species|molecule|chemical)\b",
    flags=re.IGNORECASE,
)

GEO_LEAD_RE = re.compile(
    r"\b(university|college|campus|polytechnic|institute|city|town|village|state|"
    r"country|capital|metropolis|district|suburb|neighborhood|neighbourhood|"
    r"municipality|borough|county|province|region|local government|"
    r"landmark|port city|capital city|financial hub|market|airport|bridge|located in)\b",
    flags=re.IGNORECASE,
)

_PLACE_CACHE: Dict[str, tuple] = {}


def _is_plausible_place_token(text: str) -> bool:
    if not text or len(text) < 2:
        return False
    if not re.search(r"[a-zA-Z]{2,}", text):
        return False
    words = [w.strip(".,!?;:\"'") for w in text.split() if w.strip(".,!?;:\"'")]
    if not words:
        return False
    lower_words = [w.lower() for w in words]
    if all(w in IGNORE_WORDS or w in STOP_TAIL for w in lower_words):
        return False
    if len(words) == 1 and words[0].upper() in IGNORE_UPPER:
        return False
    return True


def extract_candidate_places(text: str) -> List[str]:
    """Extract up to 3 plausible location/campus/institution names from user prompt text."""
    trimmed = (text or "").strip()[:1800]
    if not trimmed:
        return []

    candidates: List[str] = []
    seen_lower = set()

    def add_candidate(raw: str) -> None:
        cleaned = re.sub(r'^[\'"(\[]+|[\'",.!?;:)\]]+$', "", raw or "")
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        lower = cleaned.lower()
        if lower in SHORTHAND_HINTS:
            cleaned = SHORTHAND_HINTS[lower]
            lower = cleaned.lower()
        if not _is_plausible_place_token(cleaned):
            return
        if lower not in seen_lower:
            seen_lower.add(lower)
            candidates.append(cleaned)

    # 1. Explicit shorthand campuses / cities anywhere in text (case-insensitive)
    for short, expanded in SHORTHAND_HINTS.items():
        if re.search(rf"\b{re.escape(short)}\b", trimmed, flags=re.IGNORECASE):
            add_candidate(expanded)

    if re.search(r"\b(?:in|at|from|near|around|to)\s+ph\b", trimmed, flags=re.IGNORECASE):
        add_candidate("Port Harcourt")

    # 2. Preposition-led phrases (stops cleanly before conjunctions/verbs/numbers)
    prep_matches = re.findall(
        r"\b(?:in|at|near|from|around|across|inside|outside)\s+([a-zA-Z][a-zA-Z'&.-]{1,30}(?:\s+[a-zA-Z][a-zA-Z'&.-]{1,26}){0,2})",
        trimmed,
        flags=re.IGNORECASE,
    )
    for phrase in prep_matches:
        words = phrase.strip().split()
        kept: List[str] = []
        for w in words:
            wl = w.strip(".,!?;:\"'").lower()
            if not wl or wl in STOP_TAIL:
                break
            if wl in IGNORE_WORDS:
                if not kept:
                    kept = []
                break
            kept.append(w)
        if kept:
            add_candidate(" ".join(kept))

    # 3. Multi-word Proper Nouns (e.g., Port Harcourt, Victoria Island, Camden Market)
    for proper in re.findall(r"\b([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){1,2})\b", trimmed):
        add_candidate(proper)

    return candidates[:3]


def _fetch_wikipedia_place(client: httpx.Client, query: str) -> Optional[dict]:
    """Single-roundtrip Wikipedia search + extract + categories + description via generator=search."""
    try:
        resp = client.get(
            WIKI_API,
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": query,
                "gsrlimit": 2,
                "prop": "extracts|categories|description",
                "explaintext": 1,
                "exintro": 1,
                "exchars": 700,
                "cllimit": 25,
                "format": "json",
            },
        )
        if resp.status_code != 200:
            return None
        pages_map = resp.json().get("query", {}).get("pages", {}) or {}
        if not pages_map:
            return None

        ordered_pages = sorted(
            (p for p in pages_map.values() if isinstance(p, dict)),
            key=lambda p: p.get("index", 99),
        )
        for page in ordered_pages:
            title = str(page.get("title") or "").strip()
            extract = re.sub(r"\s+", " ", str(page.get("extract") or "")).strip()
            desc = str(page.get("description") or "").strip()

            if not title or (desc and NON_GEO_DESC_RE.search(desc)):
                continue

            lead_sentence = extract.split(". ")[0][:240]
            if NON_GEO_DESC_RE.search(lead_sentence) and not GEO_LEAD_RE.search(desc):
                continue

            kept_cats: List[str] = []
            parent_place = ""
            region_hint = ""
            for cat in page.get("categories") or []:
                cname = str(cat.get("title") or "").replace("Category:", "").strip()
                if not cname or re.match(
                    r"^(All |Articles|Commons category|Pages |Use |Short description|Wikipedia|CS1|Coordinates)",
                    cname,
                    flags=re.IGNORECASE,
                ):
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
                    rm = re.search(
                        r"\b(Nigeria|Ghana|Kenya|South Africa|United Kingdom|United States|Canada|India|Japan|France)\b",
                        cname,
                        flags=re.IGNORECASE,
                    )
                    if rm:
                        region_hint = rm.group(1)

            if not region_hint:
                rm2 = re.search(
                    r"\b(Nigerian|Nigeria|Ghana|Kenyan|Kenya|British|American|Canadian|Japanese|French|Indian)\b",
                    f"{lead_sentence} {desc}",
                    flags=re.IGNORECASE,
                )
                if rm2:
                    word = rm2.group(1).lower()
                    region_hint = {
                        "nigerian": "Nigeria",
                        "kenyan": "Kenya",
                        "british": "United Kingdom",
                        "american": "United States",
                    }.get(word, rm2.group(1))

            lead_signal = f"{desc} {lead_sentence} {' '.join(kept_cats)}"
            if not GEO_LEAD_RE.search(lead_signal):
                continue

            return {
                "title": title,
                "extract": (extract or desc)[:460],
                "categories_text": ", ".join(kept_cats[:4]),
                "region_hint": region_hint,
                "parent_place": parent_place,
            }
        return None
    except httpx.TimeoutException:
        raise
    except Exception:
        return None


def _fetch_nominatim_place(client: httpx.Client, query: str, country_hint: str = "") -> Optional[dict]:
    if not _is_plausible_place_token(query) or len(query.strip()) < 3:
        return None
    try:
        resp = client.get(
            NOMINATIM_API,
            params={"q": query, "format": "json", "addressdetails": 1, "limit": 2},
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
    except httpx.TimeoutException:
        raise
    except Exception:
        return None


def lookup_place(query: str, deadline: Optional[float] = None) -> Optional[dict]:
    """Lookup a single place/institution with TTL caching and single-hop Wikipedia first."""
    norm = (query or "").strip()
    if not _is_plausible_place_token(norm):
        return None

    key = hashlib.sha1(norm.lower().encode("utf-8")).hexdigest()
    now = time.time()
    cached = _PLACE_CACHE.get(key)
    if cached:
        ttl = CACHE_TTL_SECONDS if cached[1] is not None else MISS_CACHE_TTL_SECONDS
        if now - cached[0] < ttl:
            return cached[1]

    if deadline is not None and time.monotonic() >= deadline:
        return None

    result = None
    timed_out = False
    try:
        with httpx.Client(timeout=6.0, headers={"User-Agent": USER_AGENT}) as client:
            wiki = _fetch_wikipedia_place(client, norm)
            osm = None
            remaining = (deadline - time.monotonic()) if deadline is not None else 3.0
            # Only hit Nominatim when Wikipedia missed (Nominatim enforces 1 req/sec & slower TLS)
            if not wiki and remaining > 2.2:
                osm = _fetch_nominatim_place(client, norm, "")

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
                    "region_hint": (wiki or {}).get("region_hint") or (osm or {}).get("country", ""),
                    "parent_place": (wiki or {}).get("parent_place") or (osm or {}).get("city", ""),
                }
    except httpx.TimeoutException:
        timed_out = True
    except Exception as exc:
        logger.debug(f"Location lookup skipped for '{norm}': {exc}")

    if result is not None or not timed_out:
        _PLACE_CACHE[key] = (now, result)
    return result


def build_location_grounding_context(source_text: str, explicit_location: str = "") -> str:
    """Resolve real-world places in parallel (<= 4.2s budget) without blocking unrelated prompts."""
    explicit_clean = (explicit_location or "").strip()
    source_clean = (source_text or "").strip()
    combined = f"{explicit_clean}\n{source_clean}".strip() if explicit_clean else source_clean
    if not combined:
        return ""

    candidates = extract_candidate_places(combined)
    if not candidates and not _is_plausible_place_token(explicit_clean):
        return ""

    deadline = time.monotonic() + MAX_LOOKUP_BUDGET_SECONDS
    ordered_results: Dict[str, Optional[dict]] = {}
    targets: List[str] = []
    seen_targets = set()
    for cand in candidates[:3]:
        if cand.lower() not in seen_targets:
            seen_targets.add(cand.lower())
            targets.append(cand)
        parent_hint = SHORTHAND_PARENT_CITY.get(cand, "")
        if parent_hint and parent_hint.lower() not in seen_targets and len(targets) < 3:
            seen_targets.add(parent_hint.lower())
            targets.append(parent_hint)

    if targets:
        pool = ThreadPoolExecutor(max_workers=len(targets))
        future_map = {pool.submit(lookup_place, cand, deadline): cand for cand in targets}
        try:
            rem = max(0.3, deadline - time.monotonic())
            for fut in as_completed(future_map, timeout=rem):
                cand = future_map[fut]
                try:
                    ordered_results[cand] = fut.result()
                except Exception:
                    ordered_results[cand] = None
        except Exception:
            pass
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    facts: List[dict] = []
    seen_titles = set()
    for cand in targets:
        resolved = ordered_results.get(cand)
        if not resolved:
            continue
        ckey = resolved["canonical"].lower()
        if ckey not in seen_titles:
            seen_titles.add(ckey)
            facts.append(resolved)

    # Resolve parent city only if not already fetched and ample budget remains
    for f in list(facts):
        parent = (f.get("parent_place") or "").strip()
        if parent and parent.lower() not in seen_titles and len(facts) < 3 and (deadline - time.monotonic()) > 1.2:
            parent_res = lookup_place(parent, deadline=deadline)
            if parent_res and parent_res["canonical"].lower() not in seen_titles:
                seen_titles.add(parent_res["canonical"].lower())
                facts.append(parent_res)

    if not facts and not _is_plausible_place_token(explicit_clean):
        return ""

    lines = ["REAL-WORLD PLACE & VISUAL ENVIRONMENT GROUNDING (MANDATORY):"]
    if facts:
        lines.append("VERIFIED LOCATIONS DETECTED IN USER INPUT:")
        for f in facts:
            lines.append(f'- {f["canonical"]} (from "{f["query"]}"): {f["summary"]}')
    elif explicit_clean:
        lines.append(f"- User-specified setting: {explicit_clean}")

    lines.append(
        "- Anchor EVERY story detail, Location Bible ('locations' / 'unoccupied_reference'), scene setting, dialogue reference, "
        "and image_prompt/video_prompt in the ACTUAL real-world city, state/region, campus/district architecture, roads, foliage, "
        "and local transit of that named location."
    )
    lines.append(
        "- STRICT ANTI-STEREOTYPE RULE: NEVER replace a named city, town, or university with clichés from another city "
        "(depict the actual transit, architecture, and street character belonging to that verified city/state)."
    )
    return "\n".join(lines)
