import sqlite3
import os
import json
import hmac
import hashlib
import base64
import logging
from datetime import datetime
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
logger = logging.getLogger("WPStudio")

DB_PATH = os.path.join(os.path.dirname(__file__), "wp_studio.db")

# Supabase Cloud Client
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase_client = None

if SUPABASE_URL and SUPABASE_KEY:
    try:
        from supabase import create_client
        supabase_client = create_client(SUPABASE_URL, SUPABASE_KEY)
        logger.info("Connected to Supabase Cloud as Master Database.")
    except Exception as e:
        logger.warning(f"Supabase connection warning: {e}")

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        credits INTEGER DEFAULT 20,
        tier TEXT DEFAULT 'Builder',
        custom_gemini_key TEXT,
        selected_model TEXT DEFAULT 'gemini-3.8-flash',
        stories_created INTEGER DEFAULT 0,
        created_at TEXT,
        updated_at TEXT
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ugc_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        campaign_title TEXT,
        mode TEXT,
        brand_or_product TEXT,
        script_pdf_filename TEXT,
        prompts_pdf_filename TEXT,
        created_at TEXT
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS story_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        title TEXT,
        topic TEXT,
        style TEXT,
        genre TEXT,
        duration TEXT,
        pdf_path TEXT,
        created_at TEXT
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS story_jobs (
        job_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        source_input TEXT,
        source_title TEXT,
        transcript TEXT,
        culture TEXT DEFAULT 'Universal',
        style TEXT DEFAULT 'Stylised 3D',
        genre TEXT DEFAULT 'Action Thriller',
        timezone TEXT DEFAULT 'Africa/Lagos',
        length_tier TEXT DEFAULT 'Short',
        concepts_json TEXT,
        selected_concept_idx INTEGER,
        full_story_json TEXT,
        story_bible_pdf TEXT,
        scene_prompts_pdf TEXT,
        status TEXT DEFAULT 'draft',
        created_at TEXT,
        updated_at TEXT
    )
    """)
    try:
        cursor.execute("ALTER TABLE story_jobs ADD COLUMN delivery_format TEXT DEFAULT 'Dialogue / Narrative'")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE story_jobs ADD COLUMN job_type TEXT DEFAULT 'storycraft'")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE story_jobs ADD COLUMN story_text TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN custom_openai_key TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN custom_claude_key TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN selected_provider TEXT DEFAULT 'gemini'")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN custom_higgsfield_key TEXT")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN higgsfield_mode TEXT DEFAULT 'auto'")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN higgsfield_image_model TEXT DEFAULT 'higgsfield-ai/soul/v2/standard'")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN higgsfield_video_model TEXT DEFAULT 'higgsfield-ai/dop/standard'")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN website_linked INTEGER DEFAULT 0")
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN website_label TEXT DEFAULT ''")
    except Exception:
        pass
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS cast_characters (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        name TEXT,
        age TEXT,
        gender TEXT,
        complexion TEXT,
        nose_type TEXT,
        hairstyle TEXT,
        custom_hairstyle TEXT,
        hair_color TEXT,
        body_size TEXT,
        height TEXT,
        expression TEXT,
        outfit_style TEXT,
        custom_outfit TEXT,
        background TEXT DEFAULT 'Neutral studio',
        lighting TEXT DEFAULT 'Studio',
        art_style TEXT DEFAULT 'Realistic',
        purpose TEXT DEFAULT 'Film',
        reference_image_path TEXT,
        reference_instruction TEXT,
        vision_biometrics TEXT,
        created_at TEXT,
        updated_at TEXT
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS system_settings (
        key TEXT PRIMARY KEY,
        value TEXT,
        updated_at TEXT
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS credit_transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        admin_id INTEGER,
        target_user_id INTEGER,
        action TEXT,
        amount INTEGER,
        previous_balance INTEGER,
        new_balance INTEGER,
        reason TEXT,
        created_at TEXT
    )
    """)

    # Seed default system settings if not exists
    default_settings = {
        "gemini_api_key_primary": os.getenv("GEMINI_API_KEY", ""),
        "gemini_api_key_fallback": "",
        "openai_api_key": os.getenv("OPENAI_API_KEY", ""),
        "anthropic_api_key": os.getenv("ANTHROPIC_API_KEY", ""),
        "model_gemini_enabled": "1",
        "model_gpt_enabled": "1",
        "model_claude_enabled": "1",
        "default_provider": "gemini",
        "default_model": "gemini-3.8-flash",
        "byok_enabled": "1",  # Enabled for users by default
        "maintenance_mode": "0",
        "maintenance_message": "WP Studio is currently undergoing scheduled platform upgrades. All features will resume shortly.",
        "feature_storycraft_enabled": "1",
        "feature_character_forge_enabled": "1",
        "feature_thumbnail_lab_enabled": "1",
        "feature_frame_renderer_enabled": "1",
        "pricing_short_concepts": "10",
        "pricing_short_pdfs": "40",
        "pricing_medium_concepts": "50",
        "pricing_medium_pdfs": "250",
        "pricing_long_concepts": "100",
        "pricing_long_pdfs": "300",
        "pricing_forge_cost": "5",
        "pricing_thumb_cost": "3",
        "announcement_banner_text": "",
        "announcement_banner_active": "0"
    }
    now_ts = datetime.utcnow().isoformat()
    for k, v in default_settings.items():
        cursor.execute("INSERT OR IGNORE INTO system_settings (key, value, updated_at) VALUES (?, ?, ?)", (k, str(v), now_ts))
    cursor.execute("UPDATE system_settings SET value = '1' WHERE key = 'byok_enabled' AND value = '0'")

    # Migration safeguard for existing tables
    try:
        cursor.execute("PRAGMA table_info(cast_characters)")
        c_names = [row[1] for row in cursor.fetchall()]
        for col in ["reference_image_path", "reference_instruction", "vision_biometrics"]:
            if col not in c_names:
                cursor.execute(f"ALTER TABLE cast_characters ADD COLUMN {col} TEXT")
    except Exception:
        pass
    conn.commit()
    conn.close()
    # Always sync creators & runtime settings from Supabase into local SQLite so Render restarts never wipe data
    sync_users_from_supabase()
    sync_settings_from_supabase()
    sync_cast_characters_from_supabase()
    sync_ugc_history_from_supabase()


def sync_settings_from_supabase():
    """Restores admin system_settings from Supabase after Render container restarts."""
    if not supabase_client:
        return
    try:
        res = supabase_client.table("wp_studio_system_settings").select("*").execute()
        if res.data:
            conn = get_connection()
            cursor = conn.cursor()
            for row in res.data:
                k = row.get("setting_key")
                if not k:
                    continue
                v = row.get("setting_value")
                ts = row.get("updated_at") or datetime.utcnow().isoformat()
                cursor.execute("""
                    INSERT INTO system_settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """, (str(k), "" if v is None else str(v), str(ts)))
            conn.commit()
            conn.close()
    except Exception as e:
        logger.warning(f"[DB SYNC] Notice during Supabase settings sync: {e}")


def sync_cast_characters_from_supabase(user_id: int = None):
    """Restores CastLock character sheets & biometrics from Supabase."""
    if not supabase_client:
        return
    try:
        q = supabase_client.table("wp_studio_cast_characters").select("*")
        if user_id is not None:
            q = q.eq("user_id", int(user_id))
        res = q.execute()
        if res.data:
            conn = get_connection()
            cursor = conn.cursor()
            for c in res.data:
                cid = c.get("id")
                if not cid:
                    continue
                cursor.execute("""
                    INSERT INTO cast_characters (
                        id, user_id, name, age, gender, complexion, nose_type,
                        hairstyle, custom_hairstyle, hair_color, body_size,
                        height, expression, outfit_style, custom_outfit,
                        background, lighting, art_style, purpose,
                        reference_image_path, reference_instruction, vision_biometrics, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name, age=excluded.age, gender=excluded.gender,
                        complexion=excluded.complexion, nose_type=excluded.nose_type,
                        hairstyle=excluded.hairstyle, custom_hairstyle=excluded.custom_hairstyle,
                        hair_color=excluded.hair_color, body_size=excluded.body_size,
                        height=excluded.height, expression=excluded.expression,
                        outfit_style=excluded.outfit_style, custom_outfit=excluded.custom_outfit,
                        background=excluded.background, lighting=excluded.lighting,
                        art_style=excluded.art_style, purpose=excluded.purpose,
                        reference_image_path=excluded.reference_image_path,
                        reference_instruction=excluded.reference_instruction,
                        vision_biometrics=excluded.vision_biometrics,
                        updated_at=excluded.updated_at
                """, (
                    cid, c.get("user_id"), c.get("name"), c.get("age"), c.get("gender"),
                    c.get("complexion"), c.get("nose_type"), c.get("hairstyle"), c.get("custom_hairstyle"),
                    c.get("hair_color"), c.get("body_size"), c.get("height"), c.get("expression"),
                    c.get("outfit_style"), c.get("custom_outfit"), c.get("background"), c.get("lighting"),
                    c.get("art_style"), c.get("purpose"), c.get("reference_image_path"),
                    c.get("reference_instruction"), c.get("vision_biometrics"),
                    c.get("created_at"), c.get("updated_at"),
                ))
            conn.commit()
            conn.close()
    except Exception as e:
        logger.warning(f"[DB SYNC] Notice during Supabase cast sync: {e}")


def sync_ugc_history_from_supabase(user_id: int = None):
    """Restores AdCraft / UGC history records from Supabase."""
    if not supabase_client:
        return
    try:
        q = supabase_client.table("wp_studio_ugc_history").select("*")
        if user_id is not None:
            q = q.eq("user_id", int(user_id))
        res = q.order("id", desc=True).limit(100).execute()
        if res.data:
            conn = get_connection()
            cursor = conn.cursor()
            for r in res.data:
                rid = r.get("id")
                if not rid:
                    continue
                cursor.execute("""
                    INSERT INTO ugc_history (id, user_id, campaign_title, mode, brand_or_product, script_pdf_filename, prompts_pdf_filename, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        campaign_title=excluded.campaign_title,
                        mode=excluded.mode,
                        brand_or_product=excluded.brand_or_product,
                        script_pdf_filename=excluded.script_pdf_filename,
                        prompts_pdf_filename=excluded.prompts_pdf_filename
                """, (
                    rid, r.get("user_id"), r.get("campaign_title"), r.get("mode"),
                    r.get("brand_or_product"), r.get("script_pdf_filename"),
                    r.get("prompts_pdf_filename"), r.get("created_at"),
                ))
            conn.commit()
            conn.close()
    except Exception as e:
        logger.warning(f"[DB SYNC] Notice during Supabase ugc sync: {e}")

def _byok_cipher_key() -> bytes:
    seed = "|".join([
        os.getenv("BOT_TOKEN", ""),
        os.getenv("RENDER_BRIDGE_SECRET", ""),
        os.getenv("DEFAULT_GEMINI_API_KEY", ""),
        "wpstudio-byok-v1",
    ])
    return hashlib.sha256(seed.encode("utf-8")).digest()


def _byok_cipher_key_v2() -> bytes:
    supa_url = (os.getenv("SUPABASE_URL", "") or "").strip().rstrip("/")
    gem_key = (os.getenv("DEFAULT_GEMINI_API_KEY", "") or os.getenv("GEMINI_API_KEY", "")).strip()
    if not supa_url or not gem_key:
        return b""
    seed = f"{supa_url}|{gem_key}|wpstudio-byok-v2"
    return hashlib.sha256(seed.encode("utf-8")).digest()


def _protect_byok_payload(payload: dict) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    key_v2 = _byok_cipher_key_v2()
    version = "v2" if key_v2 else "v1"
    key = key_v2 or _byok_cipher_key()
    stream = bytearray()
    counter = 0
    while len(stream) < len(raw):
        stream.extend(hashlib.sha256(key + counter.to_bytes(4, "big")).digest())
        counter += 1
    cipher = bytes(a ^ b for a, b in zip(raw, stream[:len(raw)]))
    sig = hmac.new(key, cipher, hashlib.sha256).hexdigest()[:16]
    return f"{version}:{sig}:" + base64.urlsafe_b64encode(cipher).decode("ascii")


def _unprotect_byok_payload(token: str) -> dict:
    if not token or not isinstance(token, str) or (not token.startswith("v1:") and not token.startswith("v2:")):
        return {}
    try:
        version, sig, b64_data = token.split(":", 2)
        cipher = base64.urlsafe_b64decode(b64_data.encode("ascii"))
        key = _byok_cipher_key_v2() if version == "v2" else _byok_cipher_key()
        if not key:
            return {}
        expected = hmac.new(key, cipher, hashlib.sha256).hexdigest()[:16]
        if not hmac.compare_digest(sig, expected):
            return {}
        stream = bytearray()
        counter = 0
        while len(stream) < len(cipher):
            stream.extend(hashlib.sha256(key + counter.to_bytes(4, "big")).digest())
            counter += 1
        plain = bytes(a ^ b for a, b in zip(cipher, stream[:len(cipher)]))
        data = json.loads(plain.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_user_cloud_byok(user_id: int) -> dict:
    if not supabase_client:
        return {}
    try:
        res = (
            supabase_client.table("wp_studio_system_settings")
            .select("setting_value")
            .eq("setting_key", f"byok_cfg:{int(user_id)}")
            .limit(1)
            .execute()
        )
        if res.data:
            raw_tok = res.data[0].get("setting_value", "")
            decoded = _unprotect_byok_payload(raw_tok)
            if decoded and isinstance(raw_tok, str) and raw_tok.startswith("v1:") and _byok_cipher_key_v2():
                try:
                    supabase_client.table("wp_studio_system_settings").upsert({
                        "setting_key": f"byok_cfg:{int(user_id)}",
                        "setting_value": _protect_byok_payload(decoded),
                        "updated_at": datetime.utcnow().isoformat(),
                    }).execute()
                except Exception:
                    pass
            return decoded
    except Exception as e:
        logger.debug(f"[BYOK CLOUD] Read notice for {user_id}: {e}")
    return {}


def _save_user_cloud_byok(user_id: int, patch: dict):
    if not supabase_client or not patch:
        return
    try:
        cur = _load_user_cloud_byok(user_id)
        for k, v in patch.items():
            cur[k] = v
        now_ts = datetime.utcnow().isoformat()
        supabase_client.table("wp_studio_system_settings").upsert({
            "setting_key": f"byok_cfg:{int(user_id)}",
            "setting_value": _protect_byok_payload(cur),
            "updated_at": now_ts,
        }).execute()
    except Exception as e:
        logger.warning(f"[BYOK CLOUD] Save notice for {user_id}: {e}")


def _infer_provider(model_name: str, explicit_provider: str = None) -> str:
    if explicit_provider:
        p = str(explicit_provider).strip().lower()
        if p in ("openai", "chatgpt"):
            return "gpt"
        if p == "anthropic":
            return "claude"
        if p in ("gemini", "gpt", "claude"):
            return p
    m = (model_name or "").lower()
    if "claude" in m:
        return "claude"
    if "gpt" in m or "openai" in m or "chatgpt" in m:
        return "gpt"
    return "gemini"


def sync_users_from_supabase():
    """
    Syncs all creators from Supabase cloud into the local SQLite database.
    Prevents creators from ever disappearing when Render restarts or container redeploys.
    """
    if not supabase_client:
        return
    try:
        res = supabase_client.table("wp_studio_users").select("*").execute()
        if res.data:
            cloud_byok_map = {}
            try:
                cfg_res = (
                    supabase_client.table("wp_studio_system_settings")
                    .select("setting_key, setting_value")
                    .like("setting_key", "byok_cfg:%")
                    .execute()
                )
                for crow in (cfg_res.data or []):
                    sk = str(crow.get("setting_key") or "")
                    if sk.startswith("byok_cfg:"):
                        try:
                            cloud_byok_map[int(sk.split(":", 1)[1])] = _unprotect_byok_payload(crow.get("setting_value", ""))
                        except Exception:
                            pass
            except Exception:
                pass

            conn = get_connection()
            cursor = conn.cursor()
            for u in res.data:
                uid = u.get("user_id")
                if not uid:
                    continue
                cloud_cfg = cloud_byok_map.get(int(uid), {})
                username = u.get("username") or "Creator"
                credits = int(u.get("credits", 20))
                tier = u.get("tier", "Builder")
                custom_key = u.get("custom_gemini_key")
                custom_openai_key = u.get("custom_openai_key") if "custom_openai_key" in u else cloud_cfg.get("custom_openai_key")
                custom_claude_key = u.get("custom_claude_key") if "custom_claude_key" in u else cloud_cfg.get("custom_claude_key")
                custom_higgsfield_key = u.get("custom_higgsfield_key") if "custom_higgsfield_key" in u else cloud_cfg.get("custom_higgsfield_key")
                higgsfield_mode = u.get("higgsfield_mode") or cloud_cfg.get("higgsfield_mode") or "auto"
                higgsfield_image_model = u.get("higgsfield_image_model") or cloud_cfg.get("higgsfield_image_model") or "higgsfield-ai/soul/v2/standard"
                higgsfield_video_model = u.get("higgsfield_video_model") or cloud_cfg.get("higgsfield_video_model") or "higgsfield-ai/dop/standard"
                selected_model = u.get("selected_model") or cloud_cfg.get("selected_model") or "gemini-3.8-flash"
                selected_provider = u.get("selected_provider") or cloud_cfg.get("selected_provider") or _infer_provider(selected_model)
                stories_created = int(u.get("stories_created", 0))
                created_at = u.get("created_at") or datetime.utcnow().isoformat()
                updated_at = u.get("updated_at") or datetime.utcnow().isoformat()
                cursor.execute("""
                    INSERT INTO users (user_id, username, credits, tier, custom_gemini_key, custom_openai_key, custom_claude_key, custom_higgsfield_key, higgsfield_mode, higgsfield_image_model, higgsfield_video_model, selected_model, selected_provider, stories_created, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        username=excluded.username,
                        credits=excluded.credits,
                        tier=excluded.tier,
                        custom_gemini_key=COALESCE(excluded.custom_gemini_key, users.custom_gemini_key),
                        custom_openai_key=COALESCE(excluded.custom_openai_key, users.custom_openai_key),
                        custom_claude_key=COALESCE(excluded.custom_claude_key, users.custom_claude_key),
                        custom_higgsfield_key=COALESCE(excluded.custom_higgsfield_key, users.custom_higgsfield_key),
                        higgsfield_mode=COALESCE(excluded.higgsfield_mode, users.higgsfield_mode),
                        higgsfield_image_model=COALESCE(excluded.higgsfield_image_model, users.higgsfield_image_model),
                        higgsfield_video_model=COALESCE(excluded.higgsfield_video_model, users.higgsfield_video_model),
                        selected_model=excluded.selected_model,
                        selected_provider=excluded.selected_provider,
                        stories_created=excluded.stories_created,
                        updated_at=excluded.updated_at
                """, (uid, username, credits, tier, custom_key, custom_openai_key, custom_claude_key, custom_higgsfield_key, higgsfield_mode, higgsfield_image_model, higgsfield_video_model, selected_model, selected_provider, stories_created, created_at, updated_at))
            conn.commit()
            conn.close()
            logger.info(f"[DB SYNC] Successfully loaded {len(res.data)} creators from Supabase Cloud.")
    except Exception as e:
        logger.warning(f"[DB SYNC] Notice during Supabase user sync: {e}")


def get_user(user_id: int, username: str = None) -> dict:
    """
    Cloud-First: Reads directly from Supabase so any balance edits in the Supabase dashboard
    immediately reflect in Telegram, while hydrating Claude/OpenAI BYOK keys and active provider cleanly.
    """
    now = datetime.utcnow().isoformat()
    user = None

    # 1. Read from Supabase first (Master Authority)
    if supabase_client:
        try:
            res = supabase_client.table("wp_studio_users").select("*").eq("user_id", user_id).execute()
            if res.data and len(res.data) > 0:
                user = res.data[0]
            else:
                new_user = {
                    "user_id": user_id,
                    "username": username or "Creator",
                    "credits": 20,
                    "tier": "Builder",
                    "custom_gemini_key": None,
                    "selected_model": "gemini-3.8-flash",
                    "stories_created": 0,
                    "created_at": now,
                    "updated_at": now
                }
                supabase_client.table("wp_studio_users").insert(new_user).execute()
                user = new_user
        except Exception as e:
            logger.warning(f"Supabase read notice, falling back to local cache: {e}")

    # 2. Hydrate optional extended BYOK fields & sync to local SQLite cache
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    row_d = dict(row) if row else {}

    if user:
        needs_cloud_cfg = (
            "custom_claude_key" not in user
            or "custom_openai_key" not in user
            or "custom_higgsfield_key" not in user
            or "higgsfield_mode" not in user
            or "selected_provider" not in user
            or user.get("custom_claude_key") is None
            or user.get("custom_openai_key") is None
            or user.get("custom_higgsfield_key") is None
        )
        cloud_cfg = _load_user_cloud_byok(user_id) if needs_cloud_cfg else {}

        if "custom_openai_key" in cloud_cfg:
            user["custom_openai_key"] = cloud_cfg["custom_openai_key"] or None
        elif not user.get("custom_openai_key") and row_d.get("custom_openai_key"):
            user["custom_openai_key"] = row_d.get("custom_openai_key")

        if "custom_claude_key" in cloud_cfg:
            user["custom_claude_key"] = cloud_cfg["custom_claude_key"] or None
        elif not user.get("custom_claude_key") and row_d.get("custom_claude_key"):
            user["custom_claude_key"] = row_d.get("custom_claude_key")

        if "custom_higgsfield_key" in cloud_cfg:
            user["custom_higgsfield_key"] = cloud_cfg["custom_higgsfield_key"] or None
        elif not user.get("custom_higgsfield_key") and row_d.get("custom_higgsfield_key"):
            user["custom_higgsfield_key"] = row_d.get("custom_higgsfield_key")

        hf_mode = (cloud_cfg.get("higgsfield_mode") or user.get("higgsfield_mode") or row_d.get("higgsfield_mode") or "auto").strip().lower()
        user["higgsfield_mode"] = hf_mode if hf_mode in ("auto", "mcp", "extension", "api") else "auto"
        user["higgsfield_image_model"] = (
            cloud_cfg.get("higgsfield_image_model")
            or user.get("higgsfield_image_model")
            or row_d.get("higgsfield_image_model")
            or "higgsfield-ai/soul/v2/standard"
        )
        user["higgsfield_video_model"] = (
            cloud_cfg.get("higgsfield_video_model")
            or user.get("higgsfield_video_model")
            or row_d.get("higgsfield_video_model")
            or "higgsfield-ai/dop/standard"
        )

        web_linked, web_label = _resolve_website_link_status(user_id, row_d)
        user["website_linked"] = web_linked
        user["website_label"] = web_label

        if not user.get("selected_model") and cloud_cfg.get("selected_model"):
            user["selected_model"] = cloud_cfg.get("selected_model")
        if cloud_cfg.get("selected_provider") and "selected_provider" not in user:
            user["selected_provider"] = cloud_cfg.get("selected_provider")
        if not user.get("selected_provider"):
            user["selected_provider"] = row_d.get("selected_provider") or _infer_provider(user.get("selected_model", ""))

        if row:
            cursor.execute("""
                UPDATE users SET username=?, credits=?, tier=?, custom_gemini_key=?, custom_openai_key=?, custom_claude_key=?, custom_higgsfield_key=?, higgsfield_mode=?, higgsfield_image_model=?, higgsfield_video_model=?, website_linked=?, website_label=?, selected_model=?, selected_provider=?, stories_created=?, updated_at=?
                WHERE user_id=?
            """, (user.get("username"), user["credits"], user.get("tier"), user.get("custom_gemini_key"), user.get("custom_openai_key"), user.get("custom_claude_key"), user.get("custom_higgsfield_key"), user.get("higgsfield_mode"), user.get("higgsfield_image_model"), user.get("higgsfield_video_model"), 1 if web_linked else 0, web_label, user.get("selected_model"), user.get("selected_provider", "gemini"), user.get("stories_created", 0), now, user_id))
        else:
            cursor.execute("""
                INSERT INTO users (user_id, username, credits, tier, custom_gemini_key, custom_openai_key, custom_claude_key, custom_higgsfield_key, higgsfield_mode, higgsfield_image_model, higgsfield_video_model, website_linked, website_label, selected_model, selected_provider, stories_created, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (user_id, user.get("username"), user["credits"], user.get("tier"), user.get("custom_gemini_key"), user.get("custom_openai_key"), user.get("custom_claude_key"), user.get("custom_higgsfield_key"), user.get("higgsfield_mode"), user.get("higgsfield_image_model"), user.get("higgsfield_video_model"), 1 if web_linked else 0, web_label, user.get("selected_model"), user.get("selected_provider", "gemini"), user.get("stories_created", 0), now, now))
        conn.commit()
        conn.close()
        return user

    if not row:
        cursor.execute("""
            INSERT INTO users (user_id, username, credits, tier, custom_gemini_key, selected_model, stories_created, created_at, updated_at)
            VALUES (?, ?, 20, 'Builder', NULL, 'gemini-3.8-flash', 0, ?, ?)
        """, (user_id, username, now, now))
        conn.commit()
        cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()

    user = dict(row)
    user["website_linked"] = bool(user.get("website_linked"))
    user["website_label"] = str(user.get("website_label") or "")
    conn.close()
    return user

def deduct_credits(user_id: int, cost: int) -> bool:
    user = get_user(user_id)
    if not user:
        return False

    # VIP / Admin Unlimited Credits: Never deplete balance
    if (
        int(user.get("credits", 0)) >= 999999
        or str(user.get("tier", "")).strip().upper() == "VIP"
        or is_admin(user_id)
        or bool(user.get("is_vip"))
    ):
        return True

    if user["credits"] < cost:
        return False

    new_credits = user["credits"] - cost
    now = datetime.utcnow().isoformat()

    # 1. Deduct in Supabase
    if supabase_client:
        try:
            supabase_client.table("wp_studio_users").update({
                "credits": new_credits,
                "stories_created": user.get("stories_created", 0) + 1,
                "updated_at": now
            }).eq("user_id", user_id).execute()
        except Exception as e:
            logger.warning(f"Supabase deduct error: {e}")

    # 2. Deduct in local cache
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE users SET credits = ?, stories_created = stories_created + 1, updated_at = ?
        WHERE user_id = ?
    """, (new_credits, now, user_id))
    conn.commit()
    conn.close()
    return True

def add_credits(user_id: int, amount: int) -> bool:
    user = get_user(user_id)
    if not user:
        return False
    new_credits = user.get("credits", 0) + amount
    now = datetime.utcnow().isoformat()
    if supabase_client:
        try:
            supabase_client.table("wp_studio_users").update({
                "credits": new_credits,
                "updated_at": now
            }).eq("user_id", user_id).execute()
        except Exception as e:
            logger.error(f"Error adding credits in Supabase: {e}")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET credits = ?, updated_at = ? WHERE user_id = ?", (new_credits, now, user_id))
    conn.commit()
    conn.close()
    return True

def update_user_key(user_id: int, api_key: str):
    update_user_custom_keys(user_id, gemini_key=api_key)

def update_user_custom_keys(user_id: int, gemini_key: str = None, openai_key: str = None, claude_key: str = None, higgsfield_key: str = None):
    now = datetime.utcnow().isoformat()
    clean_gem = gemini_key.strip() if (gemini_key is not None and gemini_key.strip()) else None
    clean_gpt = openai_key.strip() if (openai_key is not None and openai_key.strip()) else None
    clean_claude = claude_key.strip() if (claude_key is not None and claude_key.strip()) else None
    clean_hf = higgsfield_key.strip() if (higgsfield_key is not None and higgsfield_key.strip()) else None

    conn = get_connection()
    cursor = conn.cursor()
    updates = []
    params = []
    if gemini_key is not None:
        updates.append("custom_gemini_key = ?")
        params.append(clean_gem)
    if openai_key is not None:
        updates.append("custom_openai_key = ?")
        params.append(clean_gpt)
    if claude_key is not None:
        updates.append("custom_claude_key = ?")
        params.append(clean_claude)
    if higgsfield_key is not None:
        updates.append("custom_higgsfield_key = ?")
        params.append(clean_hf)
    updates.append("updated_at = ?")
    params.append(now)
    params.append(user_id)

    sql = f"UPDATE users SET {', '.join(updates)} WHERE user_id = ?"
    cursor.execute(sql, tuple(params))
    conn.commit()
    conn.close()

    if supabase_client:
        if gemini_key is not None:
            try:
                supabase_client.table("wp_studio_users").update({
                    "custom_gemini_key": clean_gem,
                    "updated_at": now,
                }).eq("user_id", user_id).execute()
            except Exception as e:
                logger.warning(f"Supabase Gemini key update notice: {e}")

        ext_patch = {}
        if gemini_key is not None:
            ext_patch["custom_gemini_key"] = clean_gem or ""
        if openai_key is not None:
            ext_patch["custom_openai_key"] = clean_gpt or ""
        if claude_key is not None:
            ext_patch["custom_claude_key"] = clean_claude or ""
        if higgsfield_key is not None:
            ext_patch["custom_higgsfield_key"] = clean_hf or ""

        if ext_patch:
            ext_patch["byok_updated_at"] = now
            # Always mirror encrypted BYOK keys to wp_studio_system_settings so keys persist and sync with website
            _save_user_cloud_byok(user_id, ext_patch)
            try:
                col_update = {"updated_at": now}
                if openai_key is not None:
                    col_update["custom_openai_key"] = clean_gpt
                if claude_key is not None:
                    col_update["custom_claude_key"] = clean_claude
                supabase_client.table("wp_studio_users").update(col_update).eq("user_id", user_id).execute()
            except Exception:
                pass


def update_user_higgsfield_prefs(
    user_id: int,
    mode: str = None,
    image_model: str = None,
    video_model: str = None,
):
    now = datetime.utcnow().isoformat()
    updates = []
    params = []
    ext_patch = {}

    if mode is not None:
        norm_mode = str(mode).strip().lower()
        if norm_mode not in ("auto", "mcp", "extension", "api"):
            norm_mode = "auto"
        updates.append("higgsfield_mode = ?")
        params.append(norm_mode)
        ext_patch["higgsfield_mode"] = norm_mode

    if image_model is not None and str(image_model).strip():
        clean_img = str(image_model).strip().lstrip("/")[:120]
        updates.append("higgsfield_image_model = ?")
        params.append(clean_img)
        ext_patch["higgsfield_image_model"] = clean_img

    if video_model is not None and str(video_model).strip():
        clean_vid = str(video_model).strip().lstrip("/")[:120]
        updates.append("higgsfield_video_model = ?")
        params.append(clean_vid)
        ext_patch["higgsfield_video_model"] = clean_vid

    if not updates:
        return

    conn = get_connection()
    cursor = conn.cursor()
    updates.append("updated_at = ?")
    params.append(now)
    params.append(user_id)
    cursor.execute(f"UPDATE users SET {', '.join(updates)} WHERE user_id = ?", tuple(params))
    conn.commit()
    conn.close()

    if supabase_client and ext_patch:
        ext_patch["byok_updated_at"] = now
        _save_user_cloud_byok(user_id, ext_patch)


def update_user_model(user_id: int, model_name: str, provider: str = None):
    now = datetime.utcnow().isoformat()
    norm_provider = _infer_provider(model_name, provider)

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE users SET selected_model = ?, selected_provider = ?, updated_at = ? WHERE user_id = ?",
        (model_name, norm_provider, now, user_id),
    )
    conn.commit()
    conn.close()

    if supabase_client:
        # Update core guaranteed selected_model column alone first so missing selected_provider never aborts model save
        try:
            supabase_client.table("wp_studio_users").update({
                "selected_model": model_name,
                "updated_at": now,
            }).eq("user_id", user_id).execute()
        except Exception as e:
            logger.warning(f"Supabase model update notice: {e}")

        try:
            supabase_client.table("wp_studio_users").update({
                "selected_provider": norm_provider,
                "updated_at": now,
            }).eq("user_id", user_id).execute()
        except Exception:
            pass

        _save_user_cloud_byok(user_id, {
            "selected_model": model_name,
            "selected_provider": norm_provider,
        })

def log_story(user_id: int, title: str, topic: str, style: str, genre: str, duration: str, pdf_path: str = None):
    now = datetime.utcnow().isoformat()
    if supabase_client:
        try:
            supabase_client.table("wp_studio_story_history").insert({
                "user_id": user_id,
                "title": title,
                "topic": topic,
                "style": style,
                "genre": genre,
                "duration": duration,
                "pdf_path": pdf_path,
                "created_at": now
            }).execute()
        except Exception:
            pass

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO story_history (user_id, title, topic, style, genre, duration, pdf_path, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (user_id, title, topic, style, genre, duration, pdf_path, now))
    conn.commit()
    conn.close()

def create_story_job(user_id: int, source_input: str, source_title: str, transcript: str, culture: str, style: str, genre: str, timezone: str, length_tier: str, delivery_format: str = "Dialogue / Narrative", job_type: str = "storycraft", story_text: str = "") -> int:
    now = datetime.utcnow().isoformat()
    highest_id = 0

    # 1. Fetch highest job_id from Supabase to prevent duplicate primary key errors across container restarts
    if supabase_client:
        try:
            res = supabase_client.table("wp_studio_jobs").select("job_id").order("job_id", desc=True).limit(1).execute()
            if res.data and len(res.data) > 0 and res.data[0].get("job_id"):
                highest_id = max(highest_id, int(res.data[0]["job_id"]))
        except Exception as e:
            logger.warning(f"Supabase max job_id lookup error: {e}")

    # 2. Check highest job_id in local SQLite
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT MAX(job_id) FROM story_jobs")
    row = cursor.fetchone()
    if row and row[0]:
        highest_id = max(highest_id, int(row[0]))

    new_job_id = highest_id + 1

    # 3. Insert into SQLite
    cursor.execute("""
        INSERT INTO story_jobs (job_id, user_id, source_input, source_title, transcript, culture, style, genre, timezone, length_tier, delivery_format, job_type, story_text, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)
    """, (new_job_id, user_id, source_input, source_title, transcript, culture, style, genre, timezone, length_tier, delivery_format, job_type, story_text, now, now))
    conn.commit()
    conn.close()

    # 4. Insert into Supabase Master Database
    if supabase_client:
        try:
            job_payload = {
                "job_id": new_job_id,
                "user_id": user_id,
                "source_input": source_input,
                "source_title": source_title,
                "transcript": transcript,
                "culture": culture,
                "style": style,
                "genre": genre,
                "timezone": timezone,
                "length_tier": length_tier,
                "status": "draft",
                "created_at": now,
                "updated_at": now
            }
            if delivery_format:
                job_payload["delivery_format"] = delivery_format
            try:
                supabase_client.table("wp_studio_jobs").insert(job_payload).execute()
            except Exception as se:
                if "delivery_format" in str(se):
                    job_payload.pop("delivery_format", None)
                    supabase_client.table("wp_studio_jobs").insert(job_payload).execute()
                else:
                    raise se
        except Exception as e:
            logger.warning(f"Supabase insert job notice: {e}")

    return new_job_id

def update_job_concepts(job_id: int, concepts_json):
    now = datetime.utcnow().isoformat()
    c_str = json.dumps(concepts_json) if not isinstance(concepts_json, str) else concepts_json
    c_parsed = json.loads(concepts_json) if isinstance(concepts_json, str) else concepts_json

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE story_jobs SET concepts_json = ?, status = 'concepts_ready', updated_at = ? WHERE job_id = ?", (c_str, now, job_id))
    conn.commit()
    conn.close()

    if supabase_client:
        try:
            supabase_client.table("wp_studio_jobs").update({
                "concepts_json": c_parsed,
                "status": "concepts_ready",
                "updated_at": now
            }).eq("job_id", job_id).execute()
        except Exception as e:
            logger.warning(f"Supabase update concepts notice: {e}")

def update_job_selection(job_id: int, selected_idx: int):
    now = datetime.utcnow().isoformat()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE story_jobs SET selected_concept_idx = ?, status = 'concept_selected', updated_at = ? WHERE job_id = ?", (selected_idx, now, job_id))
    conn.commit()
    conn.close()

    if supabase_client:
        try:
            supabase_client.table("wp_studio_jobs").update({
                "selected_concept_idx": selected_idx,
                "status": "concept_selected",
                "updated_at": now
            }).eq("job_id", job_id).execute()
        except Exception as e:
            logger.warning(f"Supabase update selection notice: {e}")

def update_job_completion(job_id: int, full_story_json, bible_pdf: str, scene_pdf: str):
    now = datetime.utcnow().isoformat()
    s_str = json.dumps(full_story_json) if not isinstance(full_story_json, str) else full_story_json
    s_parsed = json.loads(full_story_json) if isinstance(full_story_json, str) else full_story_json

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE story_jobs SET full_story_json = ?, story_bible_pdf = ?, scene_prompts_pdf = ?, status = 'completed', updated_at = ? WHERE job_id = ?", (s_str, bible_pdf, scene_pdf, now, job_id))
    conn.commit()
    conn.close()

    if supabase_client:
        try:
            supabase_client.table("wp_studio_jobs").update({
                "full_story_json": s_parsed,
                "story_bible_pdf": bible_pdf,
                "scene_prompts_pdf": scene_pdf,
                "status": "completed",
                "updated_at": now
            }).eq("job_id", job_id).execute()
        except Exception as e:
            logger.warning(f"Supabase update completion notice: {e}")

def get_job(job_id: int) -> dict:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM story_jobs WHERE job_id = ?", (job_id,))
    row = cursor.fetchone()
    conn.close()

    # If already found locally with full story, return immediately
    if row and row["full_story_json"]:
        return dict(row)

    # If missing locally or after container restart, fetch from Supabase Master DB
    if supabase_client:
        try:
            res = supabase_client.table("wp_studio_jobs").select("*").eq("job_id", job_id).execute()
            if res.data and len(res.data) > 0:
                s_job = res.data[0]
                c_json = s_job.get("concepts_json")
                if isinstance(c_json, (list, dict)):
                    c_json = json.dumps(c_json)
                f_json = s_job.get("full_story_json")
                if isinstance(f_json, (list, dict)):
                    f_json = json.dumps(f_json)

                conn = get_connection()
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO story_jobs (
                        job_id, user_id, source_input, source_title, transcript,
                        culture, style, genre, timezone, length_tier,
                        concepts_json, selected_concept_idx, full_story_json,
                        story_bible_pdf, scene_prompts_pdf, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_id) DO UPDATE SET
                        source_input = excluded.source_input,
                        source_title = excluded.source_title,
                        transcript = excluded.transcript,
                        culture = excluded.culture,
                        style = excluded.style,
                        genre = excluded.genre,
                        timezone = excluded.timezone,
                        length_tier = excluded.length_tier,
                        concepts_json = excluded.concepts_json,
                        selected_concept_idx = excluded.selected_concept_idx,
                        full_story_json = excluded.full_story_json,
                        story_bible_pdf = excluded.story_bible_pdf,
                        scene_prompts_pdf = excluded.scene_prompts_pdf,
                        status = excluded.status,
                        updated_at = excluded.updated_at
                """, (
                    s_job.get("job_id"),
                    s_job.get("user_id"),
                    s_job.get("source_input"),
                    s_job.get("source_title"),
                    s_job.get("transcript"),
                    s_job.get("culture", "Universal"),
                    s_job.get("style", "Stylised 3D"),
                    s_job.get("genre", "Action Thriller"),
                    s_job.get("timezone", "Africa/Lagos"),
                    s_job.get("length_tier", "Short"),
                    c_json,
                    s_job.get("selected_concept_idx"),
                    f_json,
                    s_job.get("story_bible_pdf"),
                    s_job.get("scene_prompts_pdf"),
                    s_job.get("status", "draft"),
                    s_job.get("created_at"),
                    s_job.get("updated_at")
                ))
                conn.commit()
                conn.close()

                s_job["concepts_json"] = c_json
                s_job["full_story_json"] = f_json
                return s_job
        except Exception as e:
            logger.warning(f"Supabase get_job notice: {e}")

    return dict(row) if row else None

def get_user_story_history(user_id: int) -> list:
    now = datetime.utcnow().isoformat()

    # 1. Fetch from Supabase Cloud first (Master Authority across container restarts)
    if supabase_client:
        try:
            res = supabase_client.table("wp_studio_jobs").select("*").eq("user_id", user_id).order("job_id", desc=True).limit(50).execute()
            if res.data:
                conn = get_connection()
                cursor = conn.cursor()
                for row in res.data:
                    c_json = row.get("concepts_json")
                    if isinstance(c_json, (list, dict)):
                        c_json = json.dumps(c_json)
                    f_json = row.get("full_story_json")
                    if isinstance(f_json, (list, dict)):
                        f_json = json.dumps(f_json)

                    cursor.execute("""
                        INSERT INTO story_jobs (
                            job_id, user_id, source_input, source_title, transcript,
                            culture, style, genre, timezone, length_tier,
                            concepts_json, selected_concept_idx, full_story_json,
                            story_bible_pdf, scene_prompts_pdf, status, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(job_id) DO UPDATE SET
                            source_input = excluded.source_input,
                            source_title = excluded.source_title,
                            transcript = excluded.transcript,
                            culture = excluded.culture,
                            style = excluded.style,
                            genre = excluded.genre,
                            timezone = excluded.timezone,
                            length_tier = excluded.length_tier,
                            concepts_json = excluded.concepts_json,
                            selected_concept_idx = excluded.selected_concept_idx,
                            full_story_json = excluded.full_story_json,
                            story_bible_pdf = excluded.story_bible_pdf,
                            scene_prompts_pdf = excluded.scene_prompts_pdf,
                            status = excluded.status,
                            updated_at = excluded.updated_at
                    """, (
                        row.get("job_id"),
                        row.get("user_id"),
                        row.get("source_input"),
                        row.get("source_title"),
                        row.get("transcript"),
                        row.get("culture", "Universal"),
                        row.get("style", "Stylised 3D"),
                        row.get("genre", "Action Thriller"),
                        row.get("timezone", "Africa/Lagos"),
                        row.get("length_tier", "Short"),
                        c_json,
                        row.get("selected_concept_idx"),
                        f_json,
                        row.get("story_bible_pdf"),
                        row.get("scene_prompts_pdf"),
                        row.get("status", "draft"),
                        row.get("created_at") or now,
                        row.get("updated_at") or now
                    ))
                conn.commit()
                conn.close()
        except Exception as e:
            logger.warning(f"Supabase fetch story history notice: {e}")

    # 2. Return all screenplays from local synced cache
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT job_id, user_id, source_input, source_title, culture, style, genre, length_tier,
               concepts_json, selected_concept_idx, full_story_json, story_bible_pdf, scene_prompts_pdf, status, created_at
        FROM story_jobs
        WHERE user_id = ?
        ORDER BY job_id DESC
        LIMIT 50
    """, (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# ============================================================================
# WP CASTLOCK — CHARACTER PERSISTENCE & ROSTER ENGINE
# ============================================================================
def save_character(user_id: int, char_data: dict) -> int:
    now = datetime.utcnow().isoformat()
    char_id = char_data.get("id")

    if not char_id:
        highest_id = 0
        if supabase_client:
            try:
                res = supabase_client.table("wp_studio_cast_characters").select("id").order("id", desc=True).limit(1).execute()
                if res.data and res.data[0].get("id"):
                    highest_id = max(highest_id, int(res.data[0]["id"]))
            except Exception:
                pass
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT MAX(id) FROM cast_characters")
        row = cursor.fetchone()
        conn.close()
        if row and row[0]:
            highest_id = max(highest_id, int(row[0]))
        char_id = highest_id + 1

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO cast_characters (
            id, user_id, name, age, gender, complexion, nose_type,
            hairstyle, custom_hairstyle, hair_color, body_size,
            height, expression, outfit_style, custom_outfit,
            background, lighting, art_style, purpose,
            reference_image_path, reference_instruction, vision_biometrics, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name, age = excluded.age, gender = excluded.gender, complexion = excluded.complexion,
            nose_type = excluded.nose_type, hairstyle = excluded.hairstyle, custom_hairstyle = excluded.custom_hairstyle,
            hair_color = excluded.hair_color, body_size = excluded.body_size, height = excluded.height,
            expression = excluded.expression, outfit_style = excluded.outfit_style, custom_outfit = excluded.custom_outfit,
            background = excluded.background, lighting = excluded.lighting, art_style = excluded.art_style,
            purpose = excluded.purpose, reference_image_path = excluded.reference_image_path,
            reference_instruction = excluded.reference_instruction, vision_biometrics = excluded.vision_biometrics,
            updated_at = excluded.updated_at
    """, (
        int(char_id), user_id, char_data.get("name", "Kemi"), str(char_data.get("age", "28")), char_data.get("gender", "Female"),
        char_data.get("complexion", "Medium brown"), char_data.get("nose_type", "Broad / Wide"),
        char_data.get("hairstyle", "Braids"), char_data.get("custom_hairstyle", ""),
        char_data.get("hair_color", "Black (#000000)"), char_data.get("body_size", "Average"),
        char_data.get("height", "Tall"), char_data.get("expression", "Happy"),
        char_data.get("outfit_style", "Ankara"), char_data.get("custom_outfit", ""),
        char_data.get("background", "Neutral studio"), char_data.get("lighting", "Studio"),
        char_data.get("art_style", "Realistic"), char_data.get("purpose", "Film"),
        char_data.get("reference_image_path"), char_data.get("reference_instruction"), char_data.get("vision_biometrics"),
        now, now
    ))
    conn.commit()
    conn.close()

    if supabase_client:
        try:
            supabase_client.table("wp_studio_cast_characters").upsert({
                "id": int(char_id),
                "user_id": int(user_id),
                "name": char_data.get("name", "Kemi"),
                "age": str(char_data.get("age", "28")),
                "gender": char_data.get("gender", "Female"),
                "complexion": char_data.get("complexion", "Medium brown"),
                "nose_type": char_data.get("nose_type", "Broad / Wide"),
                "hairstyle": char_data.get("hairstyle", "Braids"),
                "custom_hairstyle": char_data.get("custom_hairstyle", ""),
                "hair_color": char_data.get("hair_color", "Black (#000000)"),
                "body_size": char_data.get("body_size", "Average"),
                "height": char_data.get("height", "Tall"),
                "expression": char_data.get("expression", "Happy"),
                "outfit_style": char_data.get("outfit_style", "Ankara"),
                "custom_outfit": char_data.get("custom_outfit", ""),
                "background": char_data.get("background", "Neutral studio"),
                "lighting": char_data.get("lighting", "Studio"),
                "art_style": char_data.get("art_style", "Realistic"),
                "purpose": char_data.get("purpose", "Film"),
                "reference_image_path": char_data.get("reference_image_path"),
                "reference_instruction": char_data.get("reference_instruction"),
                "vision_biometrics": char_data.get("vision_biometrics"),
                "created_at": now,
                "updated_at": now,
            }).execute()
        except Exception as e:
            logger.warning(f"Supabase save character notice: {e}")

    return int(char_id)

def get_user_characters(user_id: int) -> list:
    sync_cast_characters_from_supabase(user_id)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM cast_characters WHERE user_id = ? ORDER BY id DESC", (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_character_by_id(char_id: int, user_id: int) -> dict:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM cast_characters WHERE id = ? AND user_id = ?", (char_id, user_id))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def delete_character(char_id: int, user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM cast_characters WHERE id = ? AND user_id = ?", (char_id, user_id))
    conn.commit()
    conn.close()
    if supabase_client:
        try:
            supabase_client.table("wp_studio_cast_characters").delete().eq("id", int(char_id)).eq("user_id", int(user_id)).execute()
        except Exception as e:
            logger.warning(f"Supabase delete character notice: {e}")

# ============================================================================
# MASTER ADMIN GOVERNANCE & AUDIT ENGINE
# ============================================================================
ADMIN_ID = int(os.getenv("ADMIN_ID", "5628105961").split(",")[0].strip() if os.getenv("ADMIN_ID", "5628105961").split(",")[0].strip().isdigit() else 5628105961)

def is_admin(user_id) -> bool:
    try:
        uid = int(user_id or 0)
        raw_env = os.getenv("ADMIN_ID", "5628105961")
        admin_ids = {5628105961, 7531221514}
        for part in str(raw_env).split(","):
            part_str = part.strip()
            if part_str.isdigit():
                admin_ids.add(int(part_str))
        if uid in admin_ids:
            return True
        u = get_user(uid)
        if u and str(u.get("role", "")).lower() == "admin":
            return True
        return False
    except (ValueError, TypeError):
        return False

def get_system_settings() -> dict:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT key, value FROM system_settings")
    rows = cursor.fetchall()
    conn.close()
    settings = {r["key"]: r["value"] for r in rows}
    # Ensure fallbacks if table was just created
    if "byok_enabled" not in settings:
        settings["byok_enabled"] = "0"
    if "maintenance_mode" not in settings:
        settings["maintenance_mode"] = "0"
    return settings

def get_master_gemini_keys() -> tuple:
    """
    Returns (primary_key, fallback_key) from dynamic system_settings or environment.
    """
    primary_key = ""
    fallback_key = ""
    try:
        settings = get_system_settings()
        primary_key = (settings.get("gemini_api_key_primary") or "").strip()
        fallback_key = (settings.get("gemini_api_key_fallback") or "").strip()
    except Exception:
        pass
    if not primary_key:
        primary_key = os.getenv("DEFAULT_GEMINI_API_KEY", "") or os.getenv("GEMINI_API_KEY", "")
    return primary_key, fallback_key


_VISUAL_SECRET_KEYS = {
    "cloudflare_account_id",
    "cloudflare_api_token",
    "gemini_image_api_key",
    "fal_api_key",
    "openai_image_api_key",
    "hf_api_token",
}

VISUAL_PROVIDERS = ("cloudflare", "gemini", "fal", "openai", "huggingface")

_VISUAL_DEFAULT_MODELS = {
    "cloudflare": "@cf/black-forest-labs/flux-1-schnell",
    "gemini": "gemini-2.5-flash-image",
    "fal": "fal-ai/flux/schnell",
    "openai": "gpt-image-1",
    "huggingface": "black-forest-labs/FLUX.1-schnell",
}


def get_visual_ai_settings() -> dict:
    """
    Resolves Visual AI provider routing (non-secret via system_settings + Supabase)
    and provider credentials (.env first, then local system_settings fallback).
    """
    try:
        settings = get_system_settings()
    except Exception:
        settings = {}

    primary = (settings.get("visual_ai_primary") or os.getenv("VISUAL_AI_PROVIDER", "cloudflare")).strip().lower()
    if primary not in VISUAL_PROVIDERS:
        primary = "cloudflare"

    fallback = (settings.get("visual_ai_fallback") or os.getenv("VISUAL_AI_FALLBACK", "auto")).strip().lower()
    if fallback not in ("auto", "none") and fallback not in VISUAL_PROVIDERS:
        fallback = "auto"

    raw_auto = (settings.get("visual_ai_auto_fallback") or os.getenv("VISUAL_AI_AUTO_FALLBACK", "1")).strip().lower()
    auto_fallback = raw_auto not in ("0", "false", "no", "off")

    models = {}
    for p, default_m in _VISUAL_DEFAULT_MODELS.items():
        env_var = {
            "cloudflare": "CLOUDFLARE_IMAGE_MODEL",
            "gemini": "GEMINI_IMAGE_MODEL",
            "fal": "FAL_IMAGE_MODEL",
            "openai": "OPENAI_IMAGE_MODEL",
            "huggingface": "HF_IMAGE_MODEL",
        }[p]
        models[p] = (settings.get(f"visual_model_{p}") or os.getenv(env_var, default_m)).strip() or default_m

    gem_primary, _ = get_master_gemini_keys()
    creds = {
        "cloudflare_account_id": (os.getenv("CLOUDFLARE_ACCOUNT_ID", "") or settings.get("cloudflare_account_id", "")).strip(),
        "cloudflare_api_token": (os.getenv("CLOUDFLARE_API_TOKEN", "") or settings.get("cloudflare_api_token", "")).strip(),
        "gemini_image_api_key": (
            os.getenv("GEMINI_IMAGE_API_KEY", "")
            or settings.get("gemini_image_api_key", "")
            or gem_primary
        ).strip(),
        "fal_api_key": (os.getenv("FAL_API_KEY", "") or os.getenv("FAL_KEY", "") or settings.get("fal_api_key", "")).strip(),
        "openai_image_api_key": (
            os.getenv("OPENAI_API_KEY", "")
            or settings.get("openai_image_api_key", "")
            or settings.get("openai_api_key", "")
        ).strip(),
        "hf_api_token": (
            os.getenv("HF_TOKEN", "")
            or os.getenv("HUGGINGFACE_TOKEN", "")
            or settings.get("hf_api_token", "")
        ).strip(),
    }

    return {
        "primary": primary,
        "fallback": fallback,
        "auto_fallback": auto_fallback,
        "models": models,
        "credentials": creds,
    }


def update_system_settings(new_settings: dict) -> dict:
    conn = get_connection()
    cursor = conn.cursor()
    now_ts = datetime.utcnow().isoformat()
    cloud_rows = []
    for k, v in new_settings.items():
        key_str = str(k)
        cursor.execute("""
        INSERT INTO system_settings (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (key_str, str(v), now_ts))
        if key_str not in _VISUAL_SECRET_KEYS:
            cloud_rows.append({"setting_key": key_str, "setting_value": str(v), "updated_at": now_ts})
    conn.commit()
    conn.close()
    if supabase_client and cloud_rows:
        try:
            supabase_client.table("wp_studio_system_settings").upsert(cloud_rows).execute()
        except Exception as e:
            logger.warning(f"Supabase update settings notice: {e}")
    return get_system_settings()

def get_all_users(search: str = None, limit: int = 50) -> list:
    # Ensure fresh sync from Supabase cloud
    sync_users_from_supabase()
    conn = get_connection()
    cursor = conn.cursor()
    if search:
        s = f"%{search.strip()}%"
        cursor.execute("""
        SELECT user_id, username, credits, tier, custom_gemini_key IS NOT NULL as has_custom_key,
               stories_created, created_at, updated_at
        FROM users
        WHERE username LIKE ? OR CAST(user_id AS TEXT) LIKE ?
        ORDER BY credits DESC, updated_at DESC LIMIT ?
        """, (s, s, limit))
    else:
        cursor.execute("""
        SELECT user_id, username, credits, tier, custom_gemini_key IS NOT NULL as has_custom_key,
               stories_created, created_at, updated_at
        FROM users
        ORDER BY updated_at DESC, credits DESC LIMIT ?
        """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_all_user_ids() -> list:
    """Returns all unique real Telegram user IDs registered in SQLite and Supabase."""
    user_ids = set()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT DISTINCT user_id FROM users WHERE user_id > 1000000")
        for r in cursor.fetchall():
            if r["user_id"]:
                try:
                    user_ids.add(int(r["user_id"]))
                except (ValueError, TypeError):
                    pass
        conn.close()
    except Exception as e:
        logger.error(f"Error getting SQLite user IDs: {e}")

    if supabase_client:
        try:
            res = supabase_client.table("wp_studio_users").select("user_id").gt("user_id", 1000000).execute()
            if res.data:
                for row in res.data:
                    uid = row.get("user_id")
                    if uid:
                        try:
                            user_ids.add(int(uid))
                        except (ValueError, TypeError):
                            pass
        except Exception as e:
            logger.warning(f"Error getting Supabase user IDs: {e}")

    return sorted(list(user_ids))

def admin_modify_user_credits(admin_id: int, target_user_id: int, action: str, amount: int, reason: str = "") -> dict:
    try:
        target_user_id = int(target_user_id)
        amount = int(amount)
        admin_id = int(admin_id)
    except (ValueError, TypeError):
        return {"success": False, "error": "Invalid target_user_id or amount format."}

    target_user = get_user(target_user_id)
    if not target_user:
        return {"success": False, "error": f"User ID {target_user_id} not found."}

    prev_balance = int(target_user.get("credits", 0))

    if action == "unlimited":
        new_balance = 999999999
        amount = 999999999
    elif action == "add":
        new_balance = prev_balance + amount
    elif action == "deduct":
        new_balance = max(0, prev_balance - amount)
    elif action == "set":
        new_balance = max(0, amount)
    else:
        return {"success": False, "error": "Invalid action. Use 'add', 'deduct', 'set', or 'unlimited'."}

    now_ts = datetime.utcnow().isoformat()

    # 1. Update SQLite
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET credits = ?, updated_at = ? WHERE user_id = ?", (new_balance, now_ts, target_user_id))
    cursor.execute("""
    INSERT INTO credit_transactions (admin_id, target_user_id, action, amount, previous_balance, new_balance, reason, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (admin_id, target_user_id, action, amount, prev_balance, new_balance, reason or "Admin manual adjustment", now_ts))
    conn.commit()
    conn.close()

    # 2. Sync to Supabase if active
    if supabase_client:
        try:
            supabase_client.table("wp_studio_users").update({"credits": new_balance, "updated_at": now_ts}).eq("user_id", target_user_id).execute()
        except Exception as se:
            logger.warning(f"Supabase balance sync warning: {se}")

    refreshed = get_user(target_user_id)
    return {
        "success": True,
        "previous_balance": prev_balance,
        "new_balance": new_balance,
        "user": refreshed,
        "action": action,
        "amount": amount
    }

def admin_set_user_tier(admin_id: int, target_user_id: int, tier: str) -> bool:
    try:
        target_user_id = int(target_user_id)
        admin_id = int(admin_id)
    except (ValueError, TypeError):
        return False
    now_ts = datetime.utcnow().isoformat()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET tier = ?, updated_at = ? WHERE user_id = ?", (tier, now_ts, target_user_id))
    conn.commit()
    conn.close()
    if supabase_client:
        try:
            supabase_client.table("wp_studio_users").update({"tier": tier, "updated_at": now_ts}).eq("user_id", target_user_id).execute()
        except Exception:
            pass
    return True

def get_credit_transactions(limit: int = 30) -> list:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT t.*, u.username as target_username
    FROM credit_transactions t
    LEFT JOIN users u ON t.target_user_id = u.user_id
    ORDER BY t.id DESC LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_system_stats() -> dict:
    sync_users_from_supabase()
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM users")
    total_users = cursor.fetchone()[0]

    cursor.execute("SELECT COALESCE(SUM(credits), 0) FROM users")
    total_credits = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM story_jobs WHERE status = 'completed'")
    total_stories = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM cast_characters")
    total_chars = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM story_jobs")
    total_jobs = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM users WHERE custom_gemini_key IS NOT NULL AND custom_gemini_key != ''")
    byok_users = cursor.fetchone()[0]

    conn.close()
    return {
        "total_users": total_users,
        "active_users_24h": total_users,
        "total_credits_in_circulation": total_credits,
        "total_stories_produced": total_stories,
        "total_story_jobs": total_jobs,
        "total_characters": total_chars,
        "total_characters_forged": total_chars,
        "total_jobs": total_jobs,
        "byok_users_count": byok_users
    }

def get_all_recent_jobs(limit: int = 30) -> list:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT j.job_id, j.user_id, u.username, j.source_title, j.culture, j.style, j.genre,
           j.length_tier, j.story_bible_pdf, j.scene_prompts_pdf, j.status, j.created_at
    FROM story_jobs j
    LEFT JOIN users u ON j.user_id = u.user_id
    ORDER BY j.job_id DESC LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

# Initialize on import
init_db()


def save_ugc_history(user_id: int, campaign_title: str, mode: str, brand: str, script_pdf: str, prompts_pdf: str):
    from datetime import datetime
    now = datetime.utcnow().isoformat()
    s_pdf = os.path.basename(script_pdf) if script_pdf else ""
    p_pdf = os.path.basename(prompts_pdf) if prompts_pdf else ""
    highest_id = 0
    if supabase_client:
        try:
            res = supabase_client.table("wp_studio_ugc_history").select("id").order("id", desc=True).limit(1).execute()
            if res.data and res.data[0].get("id"):
                highest_id = max(highest_id, int(res.data[0]["id"]))
        except Exception:
            pass
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT MAX(id) FROM ugc_history")
    row = cursor.fetchone()
    if row and row[0]:
        highest_id = max(highest_id, int(row[0]))
    next_id = highest_id + 1
    cursor.execute("""
        INSERT INTO ugc_history (id, user_id, campaign_title, mode, brand_or_product, script_pdf_filename, prompts_pdf_filename, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (next_id, user_id, campaign_title, mode, brand, s_pdf, p_pdf, now))
    conn.commit()
    conn.close()
    if supabase_client:
        try:
            supabase_client.table("wp_studio_ugc_history").upsert({
                "id": next_id,
                "user_id": int(user_id),
                "campaign_title": campaign_title,
                "mode": mode,
                "brand_or_product": brand,
                "script_pdf_filename": s_pdf,
                "prompts_pdf_filename": p_pdf,
                "created_at": now,
            }).execute()
        except Exception as e:
            logger.warning(f"Supabase save ugc notice: {e}")

def get_user_ugc_history(user_id: int) -> list:
    sync_ugc_history_from_supabase(user_id)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, campaign_title, mode, brand_or_product, script_pdf_filename, prompts_pdf_filename, created_at
        FROM ugc_history
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 50
    """, (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return [{
        "id": r[0],
        "campaign_title": r[1],
        "mode": r[2],
        "brand_or_product": r[3],
        "script_pdf": r[4],
        "prompts_pdf": r[5],
        "created_at": r[6]
    } for r in rows]

# Proprietary AdCraft Pro aliases
save_adcraft_history = save_ugc_history
get_user_adcraft_history = get_user_ugc_history


def _resolve_website_link_status(user_id: int, local_row: dict = None) -> tuple[bool, str]:
    linked = bool((local_row or {}).get("website_linked"))
    label = str((local_row or {}).get("website_label") or "").strip()

    if not supabase_client:
        return linked, label

    try:
        res = (
            supabase_client.table("wp_studio_system_settings")
            .select("setting_value")
            .eq("setting_key", f"website_link:{int(user_id)}")
            .limit(1)
            .execute()
        )
        if res.data:
            raw_val = res.data[0].get("setting_value") or ""
            parsed = json.loads(raw_val) if isinstance(raw_val, str) and raw_val.strip().startswith("{") else {}
            if isinstance(parsed, dict) and "linked" in parsed:
                return bool(parsed.get("linked")), str(parsed.get("label") or "").strip()
    except Exception:
        pass

    # Fallback check for existing links created before website_link:{id} key existed.
    try:
        tok_res = (
            supabase_client.table("wp_studio_link_tokens")
            .select("status")
            .eq("tg_user_id", int(user_id))
            .in_("status", ["completed", "verified"])
            .limit(1)
            .execute()
        )
        if tok_res.data:
            return True, label or "WP Studio Website"
    except Exception:
        pass

    return linked, label


def verify_web_link_token(
    token: str,
    user_id: int,
    username: str = None,
    tg_full_name: str = None,
    tg_avatar_data: str = None,
) -> dict:
    """Verify and claim a one-time website pairing token for an authenticated Telegram user."""
    clean_token = (token or "").strip().upper()
    if clean_token.startswith("LINK_"):
        clean_token = clean_token[5:]

    if not clean_token:
        return {"ok": False, "reason": "empty_token"}

    if not supabase_client:
        return {"ok": False, "reason": "supabase_unavailable"}

    tg_user = get_user(user_id, username)
    if not tg_user:
        return {"ok": False, "reason": "user_unavailable"}

    try:
        from datetime import timezone

        res = (
            supabase_client.table("wp_studio_link_tokens")
            .select("*")
            .eq("token", clean_token)
            .limit(1)
            .execute()
        )
        rows = res.data or []
        if not rows:
            return {"ok": False, "reason": "not_found"}

        row = rows[0]
        if row.get("status") != "pending":
            return {"ok": False, "reason": "already_used"}

        expires_raw = str(row.get("expires_at") or "").strip()
        if expires_raw:
            exp_dt = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > exp_dt:
                supabase_client.table("wp_studio_link_tokens").update(
                    {"status": "expired"}
                ).eq("token", clean_token).execute()
                return {"ok": False, "reason": "expired"}

        now_iso = datetime.now(timezone.utc).isoformat()
        clean_username = (username or tg_user.get("username") or "Creator").lstrip("@")
        clean_full_name = (tg_full_name or clean_username).strip()[:120]
        payload = {
            "tg_user_id": int(user_id),
            "tg_username": clean_username,
            "tg_full_name": clean_full_name,
            "status": "verified",
            "verified_at": now_iso,
        }
        if tg_avatar_data and isinstance(tg_avatar_data, str) and tg_avatar_data.startswith("data:image/"):
            payload["tg_avatar_data"] = tg_avatar_data[:96000]

        supabase_client.table("wp_studio_link_tokens").update(
            payload
        ).eq("token", clean_token).eq("status", "pending").execute()

        try:
            conn = get_connection()
            conn.execute("UPDATE users SET website_linked = 1 WHERE user_id = ?", (int(user_id),))
            conn.commit()
            conn.close()
        except Exception:
            pass

        return {
            "ok": True,
            "credits": int(tg_user.get("credits", 0) or 0),
            "tier": str(tg_user.get("tier") or "Builder"),
            "selected_model": str(tg_user.get("selected_model") or "gemini-3.8-flash"),
            "tg_username": clean_username,
            "tg_full_name": clean_full_name,
        }
    except Exception as e:
        logger.warning(f"Error verifying web link token: {e}")
        return {"ok": False, "reason": "server_error"}
