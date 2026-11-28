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

CURATED_PLACES: Dict[str, Dict[str, str]] = {
    "ignatius ajuru university of education": {
        "region": "Nigeria",
        "parent": "Port Harcourt",
        "visual": (
            "Ignatius Ajuru University of Education (IAUE) in Rumuolumeni, Port Harcourt, Rivers State, Nigeria: "
            "painted concrete and stucco Nigerian public university entrance gate and academic blocks with cream/green or off-white facades, "
            "aluminum roofs, concrete open walkways and roadside gutters, dark tarmac campus road, red laterite verges, "
            "tropical oil palm and umbrella trees, Port Harcourt sky-blue-and-white commercial shuttle buses and yellow-trimmed keke napep tricycles nearby."
        ),
        "demographics": (
            "Black Nigerian university students, lecturers, campus security, and local commuters in Port Harcourt with dark-to-deep-brown skin tones, "
            "varied natural Afro hair, cornrows, braids, and short fades wearing casual Nigerian student attire (polo shirts, tees, jeans, backpacks, corporate lecturer outfits)."
        ),
    },
    "university of port harcourt": {
        "region": "Nigeria",
        "parent": "Port Harcourt",
        "visual": (
            "University of Port Harcourt (UNIPORT) in Choba, Port Harcourt, Rivers State, Nigeria: bustling Nigerian federal university campus "
            "with concrete academic faculties, covered walkways, tropical palm and shade trees, East-West Road tarmac, "
            "sky-blue-and-white Port Harcourt shuttle buses, and keke tricycles."
        ),
        "demographics": (
            "Black Nigerian university students, faculty, and local vendors with deep-brown skin tones, natural braided/coiled hairstyles or short cuts, "
            "wearing everyday casual Nigerian campus clothing."
        ),
    },
    "rivers state university": {
        "region": "Nigeria",
        "parent": "Port Harcourt",
        "visual": (
            "Rivers State University (RSU) in Nkpolu-Oroworukwo, Port Harcourt, Nigeria: concrete campus faculties, tropical trees, "
            "paved Port Harcourt streets, sky-blue-and-white Port Harcourt minibuses and tricycles."
        ),
        "demographics": (
            "Black Nigerian university students and staff in Port Harcourt with natural dark-to-deep-brown complexions and authentic campus fashion."
        ),
    },
    "port harcourt": {
        "region": "Nigeria",
        "parent": "Rivers State",
        "visual": (
            "Port Harcourt, Rivers State, Niger Delta, Nigeria: humid tropical coastal city with wide tarmac arteries, concrete roadside drainage, "
            "dense green palms and tropical trees, plastered concrete shopfronts and residential compounds, "
            "Port Harcourt sky-blue-and-white shuttle buses and yellow-trimmed keke tricycles (NEVER Lagos yellow Danfo buses)."
        ),
        "demographics": (
            "Black Nigerian residents, traders, office workers, drivers, and youths with deep-brown skin tones, authentic Nigerian hairstyles, "
            "and everyday Port Harcourt street/corporate clothing."
        ),
    },
    "university of lagos": {
        "region": "Nigeria",
        "parent": "Lagos",
        "visual": "University of Lagos (UNILAG) in Akoka, Yaba, Lagos, Nigeria: concrete tropical campus walkways, Senate building frontage, lagoon edge trees, campus cab shuttles.",
        "demographics": "Black Nigerian university students and faculty in Lagos wearing stylish casual Nigerian campus outfits and carrying backpacks.",
    },
    "lagos": {
        "region": "Nigeria",
        "parent": "Nigeria",
        "visual": "Lagos, Nigeria: vibrant tropical West African metropolis with concrete flyovers, palm-lined bustling streets, yellow black-striped Danfo buses and keke tricycles, concrete storefronts.",
        "demographics": "Black Nigerian Lagosians, street vendors, office commuters, and youths in authentic everyday Nigerian street fashion and corporate attire.",
    },
    "abuja": {
        "region": "Nigeria",
        "parent": "Nigeria",
        "visual": "Abuja, Nigeria: wide paved boulevards, manicured tropical greenery, smooth modern concrete civic architecture, green-and-white Abuja painted taxis.",
        "demographics": "Black Nigerian residents, students, and professionals with dark-to-brown skin tones in authentic Nigerian everyday and formal outfits.",
    },
    "rumuolumeni": {
        "region": "Nigeria",
        "parent": "Port Harcourt",
        "visual": "Rumuolumeni corridor in Port Harcourt, Rivers State, Nigeria: vibrant suburban Port Harcourt road, concrete drainage gutters, roadside provision kiosks, tropical Niger Delta palms, sky-blue-and-white buses and keke tricycles.",
        "demographics": "Black Nigerian residents, IAUE students, traders, and riders with natural dark-brown skin tones in local everyday clothing.",
    },
    "nigeria": {
        "region": "Nigeria",
        "parent": "",
        "visual": "Real-world Nigerian environment with concrete and plastered buildings, tropical greenery, paved asphalt and red earth shoulders, and authentic Nigerian street textures.",
        "demographics": "Black Nigerian people in every foreground and background role with deep-brown skin tones, natural hair/braids/low fades, and realistic Nigerian clothing.",
    },
    "ghana": {
        "region": "Ghana",
        "parent": "",
        "visual": "Real-world Ghanaian cityscape or campus with lush West African greenery, concrete architecture, and local trotro transit.",
        "demographics": "Black Ghanaian people across lead and background roles in natural everyday West African campus or street attire.",
    },
    "kenya": {
        "region": "Kenya",
        "parent": "",
        "visual": "Real-world Kenyan street or campus setting with East African highland light, acacias/palms, concrete buildings, and colorful matatu minibuses where urban.",
        "demographics": "Black Kenyan students, professionals, and commuters across lead and background roles in realistic Kenyan everyday dress.",
    },
}

DIRECT_GEO_TERMS: List[str] = [
    "Port Harcourt", "Rumuolumeni", "Choba", "Lagos", "Abuja", "Ibadan", "Enugu", "Owerri",
    "Benin City", "Calabar", "Uyo", "Warri", "Nsukka", "Abeokuta", "Kano", "Kaduna", "Nigeria",
    "Ghana", "Accra", "Kumasi", "Kenya", "Nairobi", "South Africa", "Johannesburg", "Cape Town",
]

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

    # Direct geographic names (case-insensitive) even without prepositions
    for geo_term in DIRECT_GEO_TERMS:
        if re.search(rf"\b{re.escape(geo_term)}\b", trimmed, flags=re.IGNORECASE):
            add_candidate(geo_term)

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


def _find_curated_place(query: str) -> Optional[Dict[str, str]]:
    lower = (query or "").strip().lower()
    if not lower:
        return None
    if lower in CURATED_PLACES:
        return CURATED_PLACES[lower]
    for key, profile in CURATED_PLACES.items():
        if key in lower or (lower in key and len(lower) >= 5):
            return profile
    return None


def lookup_place(query: str, deadline: Optional[float] = None) -> Optional[dict]:
    """Lookup a single place/institution with TTL caching, single-hop Wikipedia first, and curated fallback."""
    norm = (query or "").strip()
    if not _is_plausible_place_token(norm):
        return None

    curated = _find_curated_place(norm)
    key = hashlib.sha1(f"v2:{norm.lower()}".encode("utf-8")).hexdigest()
    now = time.time()
    cached = _PLACE_CACHE.get(key)
    if cached:
        ttl = CACHE_TTL_SECONDS if cached[1] is not None else MISS_CACHE_TTL_SECONDS
        if now - cached[0] < ttl:
            return cached[1]

    if deadline is not None and time.monotonic() >= deadline:
        if curated:
            return {
                "query": norm,
                "canonical": norm,
                "summary": curated["visual"],
                "region_hint": curated["region"],
                "parent_place": curated["parent"],
                "visual_cues": curated["visual"],
                "demographic_cues": curated["demographics"],
            }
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

            if wiki or osm or curated:
                canonical = (wiki or {}).get("title") or (osm or {}).get("display_name") or norm
                parts: List[str] = []
                if wiki and wiki.get("extract"):
                    parts.append(wiki["extract"])
                if osm and osm.get("display_name"):
                    parts.append(f"Verified map hierarchy: {osm['display_name']}.")
                if wiki and wiki.get("categories_text"):
                    parts.append(f"Place tags: {wiki['categories_text']}.")
                if not parts and curated:
                    parts.append(curated["visual"])
                result = {
                    "query": norm,
                    "canonical": canonical,
                    "summary": " ".join(parts).strip(),
                    "region_hint": (wiki or {}).get("region_hint") or (osm or {}).get("country") or (curated or {}).get("region", ""),
                    "parent_place": (wiki or {}).get("parent_place") or (osm or {}).get("city") or (curated or {}).get("parent", ""),
                    "visual_cues": (curated or {}).get("visual", ""),
                    "demographic_cues": (curated or {}).get("demographics", ""),
                }
    except httpx.TimeoutException:
        timed_out = True
    except Exception as exc:
        logger.debug(f"Location lookup skipped for '{norm}': {exc}")

    if result is None and curated:
        result = {
            "query": norm,
            "canonical": norm,
            "summary": curated["visual"],
            "region_hint": curated["region"],
            "parent_place": curated["parent"],
            "visual_cues": curated["visual"],
            "demographic_cues": curated["demographics"],
        }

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

    lines = ["REAL-WORLD PLACE, ARCHITECTURE & LOCAL DEMOGRAPHIC GROUNDING (MANDATORY):"]
    regions: List[str] = []
    if facts:
        lines.append("VERIFIED LOCATIONS DETECTED IN USER INPUT:")
        for f in facts:
            lines.append(f'- {f["canonical"]} (from "{f["query"]}"): {f["summary"]}')
            if f.get("visual_cues"):
                lines.append(f'  Visible architectural/environment cues to spell out explicitly in image_prompt: {f["visual_cues"]}')
            if f.get("demographic_cues"):
                lines.append(f'  Local people & background extras demographic rule: {f["demographic_cues"]}')
            if f.get("region_hint") and f["region_hint"] not in regions:
                regions.append(f["region_hint"])
    elif explicit_clean:
        lines.append(f"- User-specified setting: {explicit_clean}")

    region_label = ", ".join(regions)
    lines.append(
        "- TRANSLATE NAMES TO VISIBLE CUES: Image/video models do not know local institutions by name or acronym alone "
        "(do NOT write just 'the grand gate of IAUE'). Always spell out visible local concrete/stucco architecture, foliage, "
        "tarmac roads, gutters, and transit alongside the name."
    )
    lines.append(
        "- Anchor EVERY story detail, Location Bible ('locations' / 'unoccupied_reference'), scene setting, dialogue reference, "
        "and image_prompt/video_prompt in the ACTUAL real-world city, state/region, campus/district architecture, roads, foliage, "
        "and local transit of that named location."
    )
    lines.append(
        f"- FOREGROUND & BACKGROUND PEOPLE DEMOGRAPHIC RULE (CRITICAL):{' Because this setting is grounded in ' + region_label + ',' if region_label else ''} "
        "ALL lead subjects AND EVERY visible background extra (fellow students, passersby, crowd members, lecturers, vendors, drivers) "
        "in EVERY image_prompt MUST explicitly state local ethnicity, skin tones, hair textures, and authentic everyday dress matching this place. "
        "NEVER write unqualified crowd nouns like 'students walking past', 'people in the background', or 'crowd' — diffusion models default unqualified crowds to White Westerners!"
    )
    lines.append(
        "- STRICT ANTI-STEREOTYPE RULE: NEVER replace a named city, town, or university with clichés from another city "
        "(depict the actual transit, architecture, and street character belonging to that verified city/state — e.g. Port Harcourt sky-blue shuttles/keke in IAUE/Port Harcourt, NEVER Lagos yellow Danfo outside Lagos)."
    )
    return "\n".join(lines)
