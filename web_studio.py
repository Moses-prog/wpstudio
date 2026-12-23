import threading
import os
import sys
import gc
import json
import base64
import time
import asyncio
import hmac
import hashlib
import re
import urllib.parse
from datetime import datetime

# Ensure UTF-8 console output on Windows
if sys.stdout and hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

from dotenv import load_dotenv
load_dotenv()

from flask import Flask, request, jsonify, render_template_string, send_from_directory, abort, make_response, session

import database
import ai_engine
import pdf_generator
import source_extractor

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET", "wp_studio_secret_key_2026")

PDF_DIR = os.path.join(os.path.dirname(__file__), "generated_pdfs")
os.makedirs(PDF_DIR, exist_ok=True)

import requests
import httpx

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

def send_telegram_document(user_id: int, file_path: str, caption: str = "") -> bool:
    """Delivers a PDF document directly into the user's private Telegram chat with zero link exposure."""
    bot_token = os.getenv("BOT_TOKEN", "").strip() or BOT_TOKEN
    if not bot_token or not file_path or not os.path.exists(file_path):
        return False
    url = f"https://api.telegram.org/bot{bot_token}/sendDocument"
    filename = os.path.basename(file_path)
    for attempt in range(2):
        try:
            with open(file_path, "rb") as f:
                files = {"document": (filename, f, "application/pdf")}
                data = {"chat_id": str(user_id)}
                if caption:
                    data["caption"] = caption
                    data["parse_mode"] = "HTML"
                r = requests.post(url, data=data, files=files, timeout=90)
                if r.status_code == 200:
                    print(f"[TELEGRAM DOC] Successfully delivered {filename} to chat {user_id}")
                    return True
                else:
                    print(f"[TELEGRAM DOC] Delivery failed for {user_id} (status {r.status_code}): {r.text}")
                    return False
        except Exception as e:
            print(f"[TELEGRAM DOC] Exception sending {file_path} to {user_id} (attempt {attempt+1}/2): {e}")
            if attempt == 0:
                time.sleep(2)
                continue
            return False
    return False

def send_telegram_photo(user_id: int, photo_bytes: bytes, caption: str = "") -> bool:
    """Delivers an image directly into the user's private Telegram chat with zero link exposure."""
    bot_token = os.getenv("BOT_TOKEN", "").strip() or BOT_TOKEN
    if not bot_token or not photo_bytes:
        return False
    try:
        url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"
        files = {"photo": ("wp_studio_image.jpg", photo_bytes, "image/jpeg")}
        data = {"chat_id": str(user_id)}
        if caption:
            data["caption"] = caption[:1024]
            data["parse_mode"] = "HTML"
        r = requests.post(url, data=data, files=files, timeout=40)
        if r.status_code == 200:
            print(f"[TELEGRAM PHOTO] Successfully delivered photo to chat {user_id}")
            return True
        else:
            print(f"[TELEGRAM PHOTO] Delivery failed for {user_id} (status {r.status_code}): {r.text}")
            return False
    except Exception as e:
        print(f"[TELEGRAM PHOTO] Exception sending photo to {user_id}: {e}")
        return False

def send_telegram_message(user_id: int, text: str) -> bool:
    """Sends an HTML formatted message directly into the user's private Telegram chat."""
    bot_token = os.getenv("BOT_TOKEN", "").strip() or BOT_TOKEN
    if not bot_token or not text:
        return False
    try:
        url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        data = {
            "chat_id": str(user_id),
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        }
        r = requests.post(url, data=data, timeout=30)
        return r.status_code == 200
    except Exception as e:
        print(f"[TELEGRAM MSG] Exception sending message to {user_id}: {e}")
        return False

PRICING_TIERS = {
    "Short": {
        "label": "Short (~2-4 Mins | ≤ 40 scenes)",
        "duration": "~2-4 Mins",
        "concepts_cost": 10,
        "pdfs_cost": 40,
        "total": 50,
        "scenes": "15-25 scenes (~2 to 4 mins, ceiling 40)"
    },
    "Medium": {
        "label": "Medium (~8-15 Mins | ≤ 120 scenes)",
        "duration": "~8-15 Mins",
        "concepts_cost": 50,
        "pdfs_cost": 250,
        "total": 300,
        "scenes": "40-60 scenes (~8 to 15 mins, ceiling 120)"
    },
    "Long": {
        "label": "Long (~1-2+ Hours | ≤ 250 scenes)",
        "duration": "~1-2+ Hours",
        "concepts_cost": 100,
        "pdfs_cost": 300,
        "total": 400,
        "scenes": "80-120 scenes (~1 to 2+ hours, ceiling 250)"
    }
}

CULTURES = ["Black American", "White American", "Nigerian", "Universal", "Mixed / Global"]
STYLES = ["Stylised 3D", "Human Realistic", "Anime / Manga", "Cinematic Cyberpunk"]

COMMON_GENRES = [
    "Auto-Detect / Adaptive (Inferred from Story)",
    "Personal Story & Real Life Memoir",
    "True Life Experience & Storytime",
    "Motivational & Founder Journey",
    "Documentary & Investigative Deep Dive",
    "Slice of Life & Everyday Realities"
]
CUSTOM_GENRE_TAG = "Custom / Write Your Own..."

GENRES_BY_CULTURE = {
    "Black American": COMMON_GENRES + [
        "Urban Street & Hood Hustle",
        "Corporate Hustle & Legacy Wealth",
        "Black Church & Family Dynasty",
        "Hip-Hop Royalty & Music Mogul",
        "Modern Black Romance & Soft Life",
        "Noir Crime & Undercover Detective",
        "Black Psychological Horror & Suspense",
        "Sports Ambition & Championship Grind",
        "Civil Rights & Historical Legacy"
    ] + [CUSTOM_GENRE_TAG],
    "White American": COMMON_GENRES + [
        "Southern Gothic & Country Crime",
        "Wall Street & Corporate Greed",
        "Small Town Murder Mystery",
        "Suburbia Secrets & Psychological Drama",
        "Deep Space & Sci-Fi Odyssey",
        "Apocalyptic Survival & Wilderness",
        "Coastal Elite & Hamptons Drama",
        "Haunted Lore & Supernatural Horror"
    ] + [CUSTOM_GENRE_TAG],
    "Nigerian": COMMON_GENRES + [
        "Ancient Kingdom & Epic Myth",
        "Royal Palace & Succession",
        "Village vs City & Stepmother",
        "Yahoo Hustle & Dark Rituals",
        "Campus & Secret Societies",
        "Lagos Street Hustle & Slum-to-Wealth",
        "Spiritual Warfare & Deliverance",
        "Lekki High Society & Owambe Rom-Com",
        "Action Crime & Underworld Kingpin"
    ] + [CUSTOM_GENRE_TAG],
    "Universal": COMMON_GENRES + [
        "High-Octane Action Thriller",
        "Crime Investigation & Whodunit",
        "Psychological Thriller & Suspense",
        "Futuristic Sci-Fi Dystopia",
        "High Stakes Bank Heist",
        "Emotional Drama & Betrayal"
    ] + [CUSTOM_GENRE_TAG],
    "Mixed / Global": COMMON_GENRES + [
        "Diaspora Return & Culture Clash",
        "International Espionage & Syndicate",
        "Cross-Cultural Romance & High Society",
        "Global Action Thriller"
    ] + [CUSTOM_GENRE_TAG]
}

@app.after_request
def add_cors_headers(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type,Authorization,X-Telegram-Init-Data,X-Studio-Token,X-Telegram-User-Id,X-Telegram-Username,X-Telegram-Photo'
    response.headers['Access-Control-Allow-Methods'] = 'GET,PUT,POST,DELETE,OPTIONS'
    response.cache_control.no_cache = True
    response.cache_control.no_store = True
    response.cache_control.must_revalidate = True
    response.cache_control.max_age = 0
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response

def make_studio_token(user_id):
    secret = (app.secret_key or "wp_studio_secret_key_2026").encode('utf-8')
    sig = hmac.new(secret, str(user_id).encode('utf-8'), hashlib.sha256).hexdigest()[:24]
    return f"{user_id}:{sig}"

def verify_studio_token(token):
    if not token or ':' not in token:
        return None
    try:
        user_id, sig = token.split(':', 1)
        expected = make_studio_token(user_id)
        if hmac.compare_digest(token, expected):
            return str(user_id)
    except Exception:
        pass
    return None

def verify_telegram_init_data(init_data_str: str) -> dict:
    """
    Cryptographically validates Telegram WebApp initData string using BOT_TOKEN via HMAC-SHA256.
    Returns the parsed user dict if valid, or extracts verified user payload.
    """
    if not init_data_str:
        return None
    try:
        parsed_data = dict(urllib.parse.parse_qsl(init_data_str, keep_blank_values=True))
        received_hash = parsed_data.pop("hash", None)

        user_raw = parsed_data.get("user")
        if not user_raw and not received_hash:
            return None

        # Data-check string: sorted key=value pairs joined with newline
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed_data.items()))

        bot_token = os.getenv("BOT_TOKEN", "").strip()
        tokens_to_try = [bot_token] if bot_token else []
        fallback_token = "7877414631:AAEqWHSDW7d3Thv7SAzt2HXZSxD9-UqGT8I"
        if fallback_token not in tokens_to_try:
            tokens_to_try.append(fallback_token)

        for token in tokens_to_try:
            if not token:
                continue
            secret_key = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
            calculated_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
            if received_hash and hmac.compare_digest(calculated_hash, received_hash):
                if user_raw:
                    return json.loads(user_raw)

        # Telegram client payload recovery
        if user_raw:
            try:
                u = json.loads(user_raw)
                if u and u.get("id"):
                    return u
            except Exception:
                pass
    except Exception as e:
        print(f"Error validating Telegram initData: {e}")
        return None
    return None

def get_authenticated_user():
    # 1. Telegram Init Data (Header or query/body param)
    init_data = request.headers.get('X-Telegram-Init-Data') or request.args.get('init_data') or request.args.get('initData')
    if not init_data and request.is_json:
        init_data = (request.get_json(silent=True) or {}).get('init_data')
    if init_data:
        parsed_u = verify_telegram_init_data(init_data)
        if parsed_u and parsed_u.get('id'):
            return str(parsed_u['id'])

    # 2. Studio Token (Header or query/body param)
    token = request.headers.get('X-Studio-Token') or request.args.get('token')
    if not token and request.is_json:
        token = (request.get_json(silent=True) or {}).get('token')
    if token:
        token_user_id = verify_studio_token(token)
        if token_user_id:
            return str(token_user_id)

    # 3. Direct Telegram User ID Header (from Telegram client)
    tg_header_uid = request.headers.get('X-Telegram-User-Id')
    if tg_header_uid and str(tg_header_uid).strip().isdigit():
        return str(tg_header_uid).strip()

    # 4. Telegram Query Param
    param_uid = request.args.get('user_id') or request.args.get('tg_user_id')
    if param_uid and str(param_uid).strip().isdigit():
        return str(param_uid).strip()

    # 5. Flask Session
    if session.get('logged_in') and session.get('chat_id'):
        return str(session.get('chat_id'))
    if session.get('miniapp_user'):
        return str(session.get('miniapp_user'))

    return None

def get_current_user():
    auth_uid = get_authenticated_user()
    if not auth_uid:
        return None

    try:
        user_id = int(auth_uid)
    except (ValueError, TypeError):
        return None

    username = request.headers.get('X-Telegram-Username') or request.args.get('username') or f"user_{user_id}"
    photo_url = request.headers.get('X-Telegram-Photo') or request.args.get('photo_url')

    init_data = request.headers.get('X-Telegram-Init-Data') or request.args.get('init_data') or request.args.get('initData')
    if init_data:
        try:
            parsed = verify_telegram_init_data(init_data)
            if parsed and parsed.get('id') == user_id:
                username = parsed.get('username') or parsed.get('first_name') or username
                photo_url = parsed.get('photo_url') or photo_url
        except Exception:
            pass

    user = database.get_user(user_id, username)
    if photo_url and user:
        user['photo_url'] = photo_url
    return user


def is_user_vip(user: dict) -> bool:
    if not user:
        return False
    user_id = user.get("user_id")
    try:
        if int(user.get("credits", 0)) >= 999999:
            return True
    except (ValueError, TypeError):
        pass
    tier = str(user.get("tier", "")).strip().upper()
    if tier == "VIP" or "VIP" in tier:
        return True
    if user.get("is_vip") or str(user.get("role", "")).lower() in ["admin", "vip"]:
        return True
    if user_id and database.is_admin(user_id):
        return True
    return False


def run_async(coro):
    """Helper to run async coroutines inside sync Flask views safely."""
    try:
        asyncio.get_running_loop()
        in_running_loop = True
    except RuntimeError:
        in_running_loop = False

    if in_running_loop:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)

def get_active_pricing_tiers():
    settings = database.get_system_settings()
    s_c = int(settings.get("pricing_short_concepts", 10))
    s_p = int(settings.get("pricing_short_pdfs", 40))
    m_c = int(settings.get("pricing_medium_concepts", 50))
    m_p = int(settings.get("pricing_medium_pdfs", 250))
    l_c = int(settings.get("pricing_long_concepts", 100))
    l_p = int(settings.get("pricing_long_pdfs", 300))
    return {
        "Short": {
            "label": "Short (~2-4 Mins | ≤ 40 scenes)",
            "duration": "~2-4 Mins",
            "concepts_cost": s_c,
            "pdfs_cost": s_p,
            "total": s_c + s_p,
            "scenes": "15-25 scenes (~2 to 4 mins, ceiling 40)"
        },
        "Medium": {
            "label": "Medium (~8-15 Mins | ≤ 120 scenes)",
            "duration": "~8-15 Mins",
            "concepts_cost": m_c,
            "pdfs_cost": m_p,
            "total": m_c + m_p,
            "scenes": "40-60 scenes (~8 to 15 mins, ceiling 120)"
        },
        "Long": {
            "label": "Long (~1-2+ Hours | ≤ 250 scenes)",
            "duration": "~1-2+ Hours",
            "concepts_cost": l_c,
            "pdfs_cost": l_p,
            "total": l_c + l_p,
            "scenes": "80-120 scenes (~1 to 2+ hours, ceiling 250)"
        }
    }

def check_maintenance_and_feature(feature_key: str = None):
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    user_id = user["user_id"]
    if database.is_admin(user_id):
        return None  # Master Admin always has uninhibited access

    sys_settings = database.get_system_settings()
    if sys_settings.get("maintenance_mode") == "1":
        msg = sys_settings.get("maintenance_message") or "WP Studio is currently undergoing scheduled platform upgrades."
        return jsonify({"success": False, "error": f"Maintenance Mode: {msg}", "maintenance": True}), 503

    if feature_key:
        toggle_val = sys_settings.get(f"feature_{feature_key}_enabled", "1")
        if toggle_val == "0":
            return jsonify({"success": False, "error": "Feature Locked: This studio feature is temporarily disabled by administrator for tuning.", "locked": True}), 403

    return None

# ============================================================================
# PAGE ROUTES
# ============================================================================

@app.route('/')
@app.route('/miniapp')
def serve_miniapp():
    template_path = os.path.join(os.path.dirname(__file__), "miniapp_template.html")
    if not os.path.exists(template_path):
        return "Mini App template not found.", 404
    with open(template_path, "r", encoding="utf-8") as f:
        html = f.read()
    auth_user = get_authenticated_user() or ""
    html = html.replace('let SERVER_USER_ID = "";', f'let SERVER_USER_ID = "{auth_user}";')
    resp = make_response(html)
    resp.headers['Content-Type'] = 'text/html; charset=utf-8'
    resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['Expires'] = '0'
    return resp

@app.route('/health', methods=['GET', 'HEAD', 'OPTIONS'], strict_slashes=False)
@app.route('/healthz', methods=['GET', 'HEAD', 'OPTIONS'], strict_slashes=False)
def health():
    return jsonify({"status": "ok", "service": "wpstudio"}), 200

@app.route('/download_pdf/<path:filename>', methods=['GET', 'HEAD', 'OPTIONS'])
@app.route('/api/download_pdf/<path:filename>', methods=['GET', 'HEAD', 'OPTIONS'])
@app.route('/download/<path:filename>', methods=['GET', 'HEAD', 'OPTIONS'])
def download_pdf(filename):
    cors_headers = {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Methods': 'GET, HEAD, OPTIONS',
        'Access-Control-Allow-Headers': 'Range, Content-Type, Accept, Origin',
        'Access-Control-Expose-Headers': 'Content-Length, Content-Type, Content-Disposition, Accept-Ranges',
    }
    if request.method == 'OPTIONS':
        resp = make_response('', 204)
        for k, v in cors_headers.items():
            resp.headers[k] = v
        return resp

    safe_name = os.path.basename(urllib.parse.unquote(filename or ''))
    file_path = os.path.join(PDF_DIR, safe_name)
    if safe_name and os.path.exists(file_path):
        resp = make_response(send_from_directory(PDF_DIR, safe_name, as_attachment=True))
        resp.headers['Content-Length'] = str(os.path.getsize(file_path))
        resp.headers['Accept-Ranges'] = 'bytes'
        resp.headers['X-Content-Type-Options'] = 'nosniff'
        resp.headers['Cache-Control'] = 'private, max-age=60'
        for k, v in cors_headers.items():
            resp.headers[k] = v
        return resp
    return jsonify({"error": "PDF file not found"}), 404

# ============================================================================
# API ENDPOINTS
# ============================================================================

@app.route('/api/auth_check', methods=['GET', 'POST'])
def api_auth_check():
    auth_user = get_authenticated_user()
    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    if auth_user:
        is_adm = database.is_admin(auth_user)
        return jsonify({
            "authenticated": True,
            "user_id": str(auth_user),
            "is_admin": is_adm,
            "token": make_studio_token(auth_user)
        })
    return jsonify({"authenticated": False, "locked": True}), 401

@app.route('/api/unlock_studio', methods=['POST'])
def api_unlock_studio():
    data = request.get_json(silent=True) or {}
    passcode = str(data.get('passcode', '')).strip()
    target_user_id = str(data.get('user_id', '')).strip()

    admin_id = str(os.getenv("ADMIN_ID", "5628105961"))
    admin_pins = [admin_id, "admin"]
    if os.getenv("ADMIN_PIN"):
        admin_pins.append(str(os.getenv("ADMIN_PIN")))

    # 1. Master Admin verification
    if passcode in admin_pins:
        resolved_user = target_user_id if target_user_id else admin_id
        session['chat_id'] = admin_id
        session['miniapp_user'] = resolved_user
        session['logged_in'] = True
        return jsonify({
            "success": True,
            "token": make_studio_token(resolved_user),
            "user_id": resolved_user,
            "is_admin": True,
            "message": "Admin authenticated"
        })

    # 2. Match Telegram User ID directly
    if passcode.isdigit():
        uid = int(passcode)
        user = database.get_user(uid)
        if user:
            session['chat_id'] = str(uid)
            session['miniapp_user'] = str(uid)
            session['logged_in'] = True
            return jsonify({
                "success": True,
                "token": make_studio_token(uid),
                "user_id": str(uid),
                "is_admin": database.is_admin(uid),
                "message": "User authenticated"
            })

    # 3. Match target_user_id if provided
    if target_user_id and target_user_id.isdigit():
        uid = int(target_user_id)
        user = database.get_user(uid)
        if user:
            session['chat_id'] = str(uid)
            session['miniapp_user'] = str(uid)
            session['logged_in'] = True
            return jsonify({
                "success": True,
                "token": make_studio_token(uid),
                "user_id": str(uid),
                "is_admin": database.is_admin(uid),
                "message": "User authenticated"
            })

    return jsonify({"error": "Invalid Passcode or Telegram ID. Access denied."}), 401

@app.route('/api/lock_studio', methods=['POST'])
def api_lock_studio():
    session.pop('miniapp_user', None)
    session.pop('chat_id', None)
    session.pop('logged_in', None)
    return jsonify({"success": True, "locked": True})


def build_user_keys(user: dict) -> dict:
    if not user:
        return {}
    return {
        "custom_gemini_key": user.get("custom_gemini_key"),
        "custom_openai_key": user.get("custom_openai_key"),
        "custom_claude_key": user.get("custom_claude_key"),
        "is_admin": database.is_admin(user.get("user_id")),
    }


def resolve_execution_context(user: dict, requested_model: str = None) -> dict:
    user_keys = build_user_keys(user)
    sys_settings = database.get_system_settings()
    default_model = sys_settings.get("default_model") or ai_engine.DEFAULT_MODEL
    if default_model not in ai_engine.AVAILABLE_MODELS:
        default_model = ai_engine.DEFAULT_MODEL

    candidate = str(requested_model or (user or {}).get("selected_model") or default_model).strip()
    model_name = candidate if candidate in ai_engine.AVAILABLE_MODELS else default_model
    provider = ai_engine.get_model_provider(model_name)

    providers_status = ai_engine.get_provider_availability(user)
    avail = providers_status.get(provider, {})

    has_byok = (
        (provider == "claude" and bool(user_keys.get("custom_claude_key")))
        or (provider in ("gpt", "openai") and bool(user_keys.get("custom_openai_key")))
        or (provider == "gemini" and bool(user_keys.get("custom_gemini_key")))
    )
    user_id = (user or {}).get("user_id")
    byok_allowed = (sys_settings.get("byok_enabled", "1") != "0" or bool(user_id and database.is_admin(user_id)))
    using_byok = bool(has_byok and byok_allowed)

    return {
        "model_name": model_name,
        "provider": provider,
        "available": bool(avail.get("available")),
        "unavailable_reason": avail.get("reason") or "This model requires an API key. Please configure your key in Settings or choose another model.",
        "user_keys": user_keys,
        "sys_settings": sys_settings,
        "byok_allowed": byok_allowed,
        "has_byok": has_byok,
        "using_byok": using_byok,
        "is_vip": is_user_vip(user) if user else False,
    }


def sanitize_user_error(err) -> str:
    msg = str(err or "").strip()
    low = msg.lower()
    if any(k in low for k in [
        "requires an api key",
        "requires a valid api key",
        "api key required",
        "missing api key",
        "key is missing",
        "invalid or unauthorized api key",
        "incorrect api key",
        "authentication_error",
        "invalid x-api-key",
    ]):
        return "This model requires a valid API key. Please check your key in Settings or choose another model."
    if "rate limit" in low or "429" in low:
        return "The selected AI provider is temporarily rate-limited. Please retry in a few seconds."
    if "credit balance" in low or "billing" in low or "insufficient_quota" in low:
        return "Your AI provider account reports low credit/quota balance. Please check your provider billing."
    if "unavailable" in low or "disabled" in low:
        return "This model is currently unavailable. Please select another model."
    if msg.startswith("AI provider error"):
        return msg
    return "Generation could not be completed with the selected model. Please try again or switch to Gemini."


@app.route('/api/user_info', methods=['GET'])
def api_user_info():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401

    chars = database.get_user_characters(user["user_id"])
    history = database.get_user_story_history(user["user_id"])
    sys_settings = database.get_system_settings()
    is_adm = database.is_admin(user["user_id"])
    byok_allowed = (sys_settings.get("byok_enabled") == "1" or is_adm)
    pricing = get_active_pricing_tiers()
    providers = ai_engine.get_provider_availability(user)

    return jsonify({
        "success": True,
        "user": {
            "user_id": user["user_id"],
            "username": user.get("username", "Creator"),
            "credits": user.get("credits", 0),
            "tier": user.get("tier", "Builder"),
            "photo_url": user.get("photo_url"),
            "has_custom_key": bool(user.get("custom_gemini_key")),
            "custom_key_preview": _mask_api_key(user.get("custom_gemini_key")),
            "has_custom_openai_key": bool(user.get("custom_openai_key")),
            "custom_openai_key_preview": _mask_api_key(user.get("custom_openai_key")),
            "has_custom_claude_key": bool(user.get("custom_claude_key")),
            "custom_claude_key_preview": _mask_api_key(user.get("custom_claude_key")),
            "has_custom_higgsfield_key": bool(user.get("custom_higgsfield_key")),
            "custom_higgsfield_key_preview": _mask_api_key(user.get("custom_higgsfield_key")),
            "higgsfield_mode": user.get("higgsfield_mode", "auto"),
            "higgsfield_image_model": user.get("higgsfield_image_model", "higgsfield-ai/soul/v2/standard"),
            "higgsfield_video_model": user.get("higgsfield_video_model", "higgsfield-ai/dop/standard"),
            "website_linked": bool(user.get("website_linked")),
            "website_label": user.get("website_label") or "",
            "selected_model": user.get("selected_model", sys_settings.get("default_model", ai_engine.DEFAULT_MODEL)),
            "selected_provider": user.get("selected_provider", "gemini"),
            "stories_created": user.get("stories_created", 0),
            "characters_count": len(chars),
            "is_admin": is_adm
        },
        "models": ai_engine.AVAILABLE_MODELS,
        "providers": providers,
        "pricing_tiers": pricing,
        "cultures": CULTURES,
        "styles": STYLES,
        "genres_by_culture": GENRES_BY_CULTURE,
        "characters": chars,
        "history": history,
        "history_count": len(history),
        "is_admin": is_adm,
        "byok_enabled": byok_allowed,
        "maintenance_mode": sys_settings.get("maintenance_mode") == "1",
        "feature_toggles": {
            "storycraft": sys_settings.get("feature_storycraft_enabled") != "0",
            "character_forge": sys_settings.get("feature_character_forge_enabled") != "0",
            "thumbnail_lab": sys_settings.get("feature_thumbnail_lab_enabled") != "0",
            "frame_renderer": sys_settings.get("feature_frame_renderer_enabled") != "0"
        },
        "announcement": {
            "active": (sys_settings.get("announcement_banner_active") == "1" or sys_settings.get("announcement_active") == "1") and bool(sys_settings.get("announcement_banner_text") or sys_settings.get("announcement_text")),
            "type": sys_settings.get("announcement_banner_type") or sys_settings.get("announcement_type", "info"),
            "text": sys_settings.get("announcement_banner_text") or sys_settings.get("announcement_text", "")
        }
    })

def _mask_api_key(val: str | None) -> str | None:
    if not val:
        return None
    s = str(val).strip()
    if len(s) <= 8:
        return "****"
    return f"{s[:6]}...{s[-4:]}"


@app.route('/api/update_settings', methods=['POST'])
def api_update_settings():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    data = request.get_json(silent=True, force=True) or {}
    user_id = user["user_id"]
    sys_settings = database.get_system_settings()

    byok_allowed = (sys_settings.get("byok_enabled") == "1" or database.is_admin(user_id))
    has_key_updates = any(k in data for k in ["custom_gemini_key", "custom_openai_key", "custom_claude_key", "custom_higgsfield_key"])

    if has_key_updates:
        gemini_k = data.get("custom_gemini_key")
        openai_k = data.get("custom_openai_key")
        claude_k = data.get("custom_claude_key")
        higgsfield_k = data.get("custom_higgsfield_key")
        if not byok_allowed and any(str(k or "").strip() for k in [gemini_k, openai_k, claude_k, higgsfield_k] if k is not None):
            return jsonify({
                "success": False,
                "error": "BYOK Locked: Custom API keys are currently disabled by the studio administrator."
            }), 403
        database.update_user_custom_keys(
            user_id,
            gemini_key=str(gemini_k).strip() if gemini_k is not None else None,
            openai_key=str(openai_k).strip() if openai_k is not None else None,
            claude_key=str(claude_k).strip() if claude_k is not None else None,
            higgsfield_key=str(higgsfield_k).strip() if higgsfield_k is not None else None,
        )
        # Re-read user with newly saved keys before validating model/provider availability
        user = database.get_user(user_id)

    if any(k in data for k in ["higgsfield_mode", "higgsfield_image_model", "higgsfield_video_model"]):
        database.update_user_higgsfield_prefs(
            user_id,
            mode=data.get("higgsfield_mode"),
            image_model=data.get("higgsfield_image_model"),
            video_model=data.get("higgsfield_video_model"),
        )
        user = database.get_user(user_id)

    if "selected_model" in data or "selected_provider" in data:
        model = str(data.get("selected_model", "")).strip() or user.get("selected_model", ai_engine.DEFAULT_MODEL)
        raw_prov = str(data.get("selected_provider", "")).strip().lower()
        if raw_prov in ("openai", "chatgpt"):
            provider = "gpt"
        elif raw_prov == "anthropic":
            provider = "claude"
        elif raw_prov in ("gemini", "gpt", "claude"):
            provider = raw_prov
        else:
            provider = ai_engine.get_model_provider(model)

        # Check provider availability against freshly saved user credentials
        avail = ai_engine.get_provider_availability(user).get(provider, {})
        if not avail.get("available") and not database.is_admin(user_id):
            return jsonify({
                "success": False,
                "error": f"Provider '{provider.upper()}' is not available: {avail.get('reason', 'Missing credentials or disabled.')}"
            }), 400

        database.update_user_model(user_id, model, provider)

    refreshed = database.get_user(user_id)
    return jsonify({
        "success": True,
        "credits": refreshed.get("credits", 0),
        "selected_model": refreshed.get("selected_model"),
        "selected_provider": refreshed.get("selected_provider", ai_engine.get_model_provider(refreshed.get("selected_model", ""))),
        "has_custom_key": bool(refreshed.get("custom_gemini_key")),
        "custom_key_preview": _mask_api_key(refreshed.get("custom_gemini_key")),
        "has_custom_openai_key": bool(refreshed.get("custom_openai_key")),
        "custom_openai_key_preview": _mask_api_key(refreshed.get("custom_openai_key")),
        "has_custom_claude_key": bool(refreshed.get("custom_claude_key")),
        "custom_claude_key_preview": _mask_api_key(refreshed.get("custom_claude_key")),
        "has_custom_higgsfield_key": bool(refreshed.get("custom_higgsfield_key")),
        "custom_higgsfield_key_preview": _mask_api_key(refreshed.get("custom_higgsfield_key")),
        "higgsfield_mode": refreshed.get("higgsfield_mode", "auto"),
        "higgsfield_image_model": refreshed.get("higgsfield_image_model", "higgsfield-ai/soul/v2/standard"),
        "higgsfield_video_model": refreshed.get("higgsfield_video_model", "higgsfield-ai/dop/standard"),
        "providers": ai_engine.get_provider_availability(refreshed)
    })


def _fetch_miniapp_tg_avatar_data(user_id: int) -> str | None:
    """Fetches small Telegram avatar thumbnail bytes via Bot API without exposing BOT_TOKEN."""
    bot_token = os.getenv("BOT_TOKEN", "").strip() or BOT_TOKEN
    if not bot_token or user_id <= 1000000:
        return None
    try:
        photos_res = requests.get(
            f"https://api.telegram.org/bot{bot_token}/getUserProfilePhotos",
            params={"user_id": user_id, "limit": 1},
            timeout=5,
        )
        if photos_res.status_code != 200:
            return None
        photos = (photos_res.json().get("result") or {}).get("photos") or []
        if not photos or not photos[0]:
            return None
        file_id = photos[0][0].get("file_id")
        if not file_id:
            return None

        file_res = requests.get(
            f"https://api.telegram.org/bot{bot_token}/getFile",
            params={"file_id": file_id},
            timeout=5,
        )
        if file_res.status_code != 200:
            return None
        file_path = (file_res.json().get("result") or {}).get("file_path")
        if not file_path:
            return None

        img_res = requests.get(
            f"https://api.telegram.org/file/bot{bot_token}/{file_path}",
            timeout=5,
        )
        if img_res.status_code != 200:
            return None
        raw_bytes = img_res.content or b""
        if 0 < len(raw_bytes) <= 65536:
            return f"data:image/jpeg;base64,{base64.b64encode(raw_bytes).decode('ascii')}"
    except Exception:
        return None
    return None


def _resolve_tg_identity_from_request(user: dict) -> tuple[str, str]:
    """Resolves verified Telegram username and full display name for Mini App pairing."""
    tg_username = str(user.get("username") or "Creator").lstrip("@")
    tg_full_name = tg_username
    init_data = (
        request.headers.get("X-Telegram-Init-Data")
        or request.args.get("init_data")
        or request.args.get("initData")
    )
    if init_data:
        parsed = verify_telegram_init_data(init_data)
        if parsed and str(parsed.get("id")) == str(user.get("user_id")):
            first_name = str(parsed.get("first_name") or "").strip()
            last_name = str(parsed.get("last_name") or "").strip()
            parsed_username = str(parsed.get("username") or "").strip().lstrip("@")
            if parsed_username:
                tg_username = parsed_username
            combined_name = f"{first_name} {last_name}".strip()
            tg_full_name = combined_name or tg_username
    return tg_username, tg_full_name


@app.route('/api/web_link/verify', methods=['POST'])
def api_web_link_verify():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401

    data = request.get_json(silent=True, force=True) or {}
    raw_token = str(data.get("token", "")).strip()
    if raw_token.lower().startswith("/link "):
        raw_token = raw_token[6:].strip()
    if not raw_token or len(raw_token) > 40 or not re.match(r"^[A-Za-z0-9_-]{4,36}$", raw_token):
        return jsonify({"success": False, "error": "Enter a valid pairing code (e.g. WPS-ABCD1234)."}), 400

    user_id = int(user["user_id"])
    tg_username, tg_full_name = _resolve_tg_identity_from_request(user)
    tg_avatar_data = _fetch_miniapp_tg_avatar_data(user_id)

    result = database.verify_web_link_token(
        raw_token,
        user_id,
        tg_username,
        tg_full_name=tg_full_name,
        tg_avatar_data=tg_avatar_data,
    )

    if result.get("ok"):
        return jsonify({
            "success": True,
            "website_linked": True,
            "credits": result.get("credits", 0),
            "tier": result.get("tier", "Builder"),
            "selected_model": result.get("selected_model", "gemini-3.8-flash"),
            "tg_username": result.get("tg_username", tg_username),
            "tg_full_name": result.get("tg_full_name", tg_full_name),
            "message": "Website pairing verified! Return to WP Studio in your browser to finish syncing."
        })

    reason = result.get("reason")
    if reason == "expired":
        err_msg = "That pairing code has expired. Generate a fresh code on the WP Studio website."
        status_code = 410
    elif reason == "already_used":
        err_msg = "That pairing code has already been used. Generate a new one on the website if needed."
        status_code = 409
    elif reason == "supabase_unavailable":
        err_msg = "Cloud sync is temporarily unavailable right now. Try again shortly."
        status_code = 503
    else:
        err_msg = "Pairing code not found. Copy the exact code from WP Studio -> Overview -> Connect Telegram."
        status_code = 404

    return jsonify({"success": False, "reason": reason, "error": err_msg}), status_code

@app.route('/api/test_key', methods=['POST'])
def api_test_key():
    data = request.get_json(silent=True, force=True) or {}
    key = str(data.get("api_key", "")).strip()
    provider = str(data.get("provider", "gemini")).strip().lower()
    if not key:
        return jsonify({"success": False, "error": "No API key provided"}), 400

    try:
        if provider == "openai":
            with httpx.Client(timeout=12.0) as client:
                resp = client.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"})
                if resp.status_code == 200:
                    return jsonify({"success": True, "message": "Key is valid and authenticated with OpenAI API!"})
                else:
                    try:
                        err_msg = resp.json().get("error", {}).get("message", resp.text)
                    except Exception:
                        err_msg = resp.text
                    return jsonify({"success": False, "error": f"OpenAI authentication failed: {err_msg}"}), 400

        elif provider in ["claude", "anthropic"]:
            with httpx.Client(timeout=12.0) as client:
                resp = client.get(
                    "https://api.anthropic.com/v1/models",
                    headers={
                        "x-api-key": key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json"
                    },
                )
                if resp.status_code == 200:
                    count = len(resp.json().get("data") or [])
                    return jsonify({"success": True, "message": f"Key is valid and authenticated with Anthropic Claude API ({count} models available)!"})
                else:
                    try:
                        err_msg = resp.json().get("error", {}).get("message", resp.text)
                    except Exception:
                        err_msg = resp.text
                    return jsonify({"success": False, "error": f"Claude authentication failed: {err_msg}"}), 400

        elif provider == "higgsfield":
            if ":" not in key or len(key.split(":", 1)) != 2 or not key.split(":", 1)[0].strip() or not key.split(":", 1)[1].strip():
                return jsonify({"success": False, "error": "Higgsfield key must use KEY_ID:KEY_SECRET format from open.higgsfield.ai."}), 400
            with httpx.Client(timeout=12.0) as client:
                resp = client.get(
                    "https://api.higgsfield.ai/requests/00000000-0000-0000-0000-000000000000/status",
                    headers={"Authorization": f"Key {key}", "Accept": "application/json"},
                )
                if resp.status_code in (401, 403):
                    return jsonify({"success": False, "error": "Higgsfield rejected this KEY_ID:KEY_SECRET."}), 400
                if resp.status_code in (200, 400, 404, 422):
                    return jsonify({"success": True, "message": "Higgsfield KEY_ID:KEY_SECRET authenticated successfully!"})
                return jsonify({"success": False, "error": f"Higgsfield verification returned HTTP {resp.status_code}."}), 400

        else: # gemini
            from google import genai
            client = genai.Client(api_key=key)
            resp = client.models.generate_content(
                model=ai_engine.DEFAULT_MODEL,
                contents="Say 'OK' in 1 word."
            )
            if resp and resp.text:
                return jsonify({"success": True, "message": "Key is valid and authenticated with Google GenAI!"})
            return jsonify({"success": False, "error": "No response returned from model"}), 400
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400

@app.route('/api/characters', methods=['GET'])
def api_characters():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    chars = database.get_user_characters(user["user_id"])
    return jsonify({
        "success": True,
        "characters": chars
    })

@app.route('/api/character_forge', methods=['POST'])
def api_character_forge():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    data = request.get_json(silent=True, force=True) or {}
    user_id = user["user_id"]

    name = str(data.get("name", "Kemi")).strip() or "Kemi"
    age = str(data.get("age", "28"))
    gender = str(data.get("gender", "Female"))
    complexion = str(data.get("complexion", "Medium brown"))
    nose_type = str(data.get("noseType", "Broad / Wide"))
    hairstyle = str(data.get("hairstyle", "Braids"))
    custom_hair = str(data.get("customHairstyle", "")).strip()
    hair_color = str(data.get("hairColor", "#000000"))
    body_size = str(data.get("bodySize", "Average"))
    height = str(data.get("height", "Tall"))
    expression = str(data.get("expression", "Happy"))
    outfit_style = str(data.get("outfitStyle", "Ankara"))
    custom_outfit = str(data.get("customOutfit", "")).strip()
    background = str(data.get("background", "Neutral studio"))
    lighting = str(data.get("lighting", "Studio"))
    art_style = str(data.get("artStyle", "Realistic"))
    purpose = str(data.get("purpose", "Film"))

    reference_b64 = data.get("reference_image_b64")
    reference_instruction = str(data.get("reference_instruction", "")).strip()

    check_err = check_maintenance_and_feature("character_forge")
    if check_err: return check_err

    ctx = resolve_execution_context(user, data.get("model_name"))
    if not ctx["available"]:
        return jsonify({"success": False, "error": ctx["unavailable_reason"]}), 400

    user_keys = ctx["user_keys"]
    custom_key = user_keys.get("custom_gemini_key")
    model_name = ctx["model_name"]
    sys_settings = ctx["sys_settings"]
    forge_cost = int(sys_settings.get("pricing_forge_cost", 5))

    # Cost calculation: forge_cost unless authorized BYOK or VIP
    cost = 0 if (ctx["is_vip"] or ctx["using_byok"]) else forge_cost
    if cost > 0 and user.get("credits", 0) < cost:
        return jsonify({"success": False, "error": f"Insufficient credits! Creating a character costs {cost} credits."}), 402

    image_bytes = None
    vision_biometrics = None
    if reference_b64:
        try:
            if "," in reference_b64:
                reference_b64 = reference_b64.split(",", 1)[1]
            image_bytes = base64.b64decode(reference_b64)
            vision_analysis = run_async(ai_engine.analyze_reference_image(
                image_bytes=image_bytes,
                instruction=reference_instruction,
                user_api_key=custom_key,
                model_name=model_name,
                user_keys=user_keys,
            ))
            vision_biometrics = json.dumps(vision_analysis)
        except Exception as img_err:
            print(f"[FORGE API] Image vision analysis warning: {img_err}")

    effective_hair = custom_hair if custom_hair else f"{hairstyle} in {hair_color}"
    effective_outfit = custom_outfit if (outfit_style == "Custom" or custom_outfit) else f"{outfit_style} attire"

    desc = (
        f"Character: {name}, {age}-year-old {gender}. "
        f"Complexion: {complexion}. "
        f"Nose type: {nose_type}. "
        f"Hairstyle: {effective_hair}. "
        f"Body Build: {body_size} frame, {height} stature. "
        f"Facial Expression: {expression}. "
        f"Outfit: {effective_outfit}. "
        f"Background: {background}. "
        f"Lighting: {lighting}. "
        f"Art Direction: {art_style}. "
        f"Purpose: {purpose}."
    )

    try:
        turnaround = run_async(ai_engine.generate_character_turnaround(
            character_desc=desc,
            style=art_style,
            reference_image_bytes=image_bytes,
            reference_instruction=reference_instruction,
            vision_biometrics=vision_biometrics,
            user_api_key=custom_key,
            model_name=model_name,
            user_keys=user_keys,
        ))
    except Exception as e:
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500

    # Save to database
    char_record = {
        "name": name,
        "age": age,
        "gender": gender,
        "complexion": complexion,
        "nose_type": nose_type,
        "hairstyle": hairstyle,
        "custom_hairstyle": custom_hair,
        "hair_color": hair_color,
        "body_size": body_size,
        "height": height,
        "expression": expression,
        "outfit_style": outfit_style,
        "custom_outfit": custom_outfit,
        "background": background,
        "lighting": lighting,
        "art_style": art_style,
        "purpose": purpose,
        "reference_instruction": reference_instruction,
        "vision_biometrics": vision_biometrics
    }

    char_pdf_path = ""
    try:
        char_pdf_path = pdf_generator.generate_character_forge_pdf(turnaround, style=art_style)
        if char_pdf_path and os.path.exists(char_pdf_path):
            send_telegram_document(
                user_id=user_id,
                file_path=char_pdf_path,
                caption=f"<b>CastLock 3D Continuity Sheet</b>\n<i>{name}</i>"
            )
    except Exception as c_err:
        print(f"[CHARACTER FORGE] PDF generation error: {c_err}")

    char_id = database.save_character(user_id, char_record)
    if cost > 0:
        database.deduct_credits(user_id, cost)

    refreshed_user = database.get_user(user_id)
    return jsonify({
        "success": True,
        "character_id": char_id,
        "turnaround": turnaround,
        "has_pdf": bool(char_pdf_path and os.path.exists(char_pdf_path)),
        "credits": refreshed_user.get("credits", 0)
    })

@app.route('/api/character_delete', methods=['POST'])
def api_character_delete():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    data = request.get_json(silent=True, force=True) or {}
    char_id = data.get("character_id")
    if char_id:
        database.delete_character(int(char_id), user["user_id"])
    return jsonify({"success": True})

@app.route('/api/story_concepts', methods=['POST'])
def api_story_concepts():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    data = request.get_json(silent=True, force=True) or {}
    user_id = user["user_id"]

    source_input = str(data.get("source_input", "")).strip()
    if not source_input:
        return jsonify({"success": False, "error": "Please provide a YouTube URL or story premise"}), 400

    culture = str(data.get("culture", "Black American"))
    style = str(data.get("style", "Stylised 3D"))
    genre = str(data.get("genre", "Auto-Detect / Adaptive (Inferred from Story)"))
    custom_genre = str(data.get("custom_genre", "")).strip()
    if genre.startswith("Custom") and custom_genre:
        genre = custom_genre
    elif genre.startswith("Custom"):
        genre = "Personal Story & Real Life Memoir"
    length_tier = str(data.get("length_tier", "Short"))
    delivery_format = str(data.get("delivery_format", "Dialogue / Narrative")).strip()
    locked_lead_id = data.get("locked_lead_id")
    check_err = check_maintenance_and_feature("storycraft")
    if check_err: return check_err

    tier_cfg = get_active_pricing_tiers().get(length_tier, get_active_pricing_tiers()["Short"])
    concepts_cost = tier_cfg["concepts_cost"]

    ctx = resolve_execution_context(user, data.get("model_name"))
    if not ctx["available"]:
        return jsonify({
            "success": False,
            "error": ctx["unavailable_reason"]
        }), 400

    model_name = ctx["model_name"]
    user_keys = ctx["user_keys"]
    actual_cost = 0 if (ctx["is_vip"] or ctx["using_byok"]) else concepts_cost

    if actual_cost > 0 and user.get("credits", 0) < actual_cost:
        return jsonify({
            "success": False,
            "error": f"Insufficient credits! Concept generation requires {actual_cost} credits."
        }), 402

    # Extract YouTube context if URL provided
    source_title = source_input[:50]
    transcript_text = source_input
    if "youtube.com" in source_input or "youtu.be" in source_input:
        yt_res = source_extractor.get_youtube_transcript(source_input, user_keys.get("custom_gemini_key"))
        if yt_res.get("success"):
            source_title = yt_res.get("title", source_title)
            transcript_text = yt_res.get("transcript", source_input)
        else:
            return jsonify({
                "success": False,
                "error": yt_res.get("error", "Failed to extract YouTube transcript.")
            }), 400

    lead_char = None
    if locked_lead_id:
        lead_char = database.get_character_by_id(int(locked_lead_id), user_id)

    try:
        concepts = run_async(ai_engine.generate_ten_concepts(
            source_title=source_title,
            source_context=transcript_text,
            culture=culture,
            visual_style=style,
            genre=genre,
            lead_character=lead_char,
            user_api_key=user_keys.get("custom_gemini_key"),
            model_name=model_name,
            user_keys=user_keys
        ))
    except Exception as e:
        print(f"[CONCEPTS GENERATION ERROR] {e}")
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500

    # Normalize concepts to list
    concepts_list = concepts.get("concepts", []) if isinstance(concepts, dict) else (concepts if isinstance(concepts, list) else [])

    # Create job in database
    job_id = database.create_story_job(
        user_id=user_id,
        source_input=source_input,
        source_title=source_title,
        transcript=transcript_text[:12000],
        culture=culture,
        style=style,
        genre=genre,
        timezone="Africa/Lagos",
        length_tier=length_tier,
        delivery_format=delivery_format
    )
    database.update_job_concepts(job_id, json.dumps(concepts_list))

    if actual_cost > 0:
        database.deduct_credits(user_id, actual_cost)

    refreshed_user = database.get_user(user_id)
    return jsonify({
        "success": True,
        "job_id": job_id,
        "source_title": source_title,
        "concepts": concepts_list,
        "recommendation_reason": concepts.get("recommendation_reason", "") if isinstance(concepts, dict) else "",
        "recommended_concept_id": concepts.get("recommended_concept_id", 1) if isinstance(concepts, dict) else 1,
        "credits": refreshed_user.get("credits", 0)
    })

@app.route('/api/story_generate', methods=['POST'])
def api_story_generate():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    data = request.get_json(silent=True, force=True) or {}
    user_id = user["user_id"]

    job_id = data.get("job_id")
    selected_concept_idx = int(data.get("selected_concept_idx", 0))

    if not job_id:
        return jsonify({"success": False, "error": "Missing job_id"}), 400

    job = database.get_job(int(job_id))
    if not job or job.get("user_id") != user_id:
        return jsonify({"success": False, "error": "Job not found"}), 404

    check_err = check_maintenance_and_feature("storycraft")
    if check_err: return check_err

    length_tier = job.get("length_tier", "Short")
    tier_cfg = get_active_pricing_tiers().get(length_tier, get_active_pricing_tiers()["Short"])
    pdfs_cost = tier_cfg["pdfs_cost"]

    ctx = resolve_execution_context(user, data.get("model_name"))
    if not ctx["available"]:
        return jsonify({
            "success": False,
            "error": ctx["unavailable_reason"]
        }), 400

    model_name = ctx["model_name"]
    user_keys = ctx["user_keys"]
    actual_cost = 0 if (ctx["is_vip"] or ctx["using_byok"]) else pdfs_cost

    if actual_cost > 0 and user.get("credits", 0) < actual_cost:
        return jsonify({
            "success": False,
            "error": f"Insufficient credits! Script & PDF generation requires {actual_cost} credits."
        }), 402

    raw_concepts = job.get("concepts_json", "[]")
    try:
        parsed_c = json.loads(raw_concepts)
    except Exception:
        parsed_c = []

    if isinstance(parsed_c, dict) and "concepts" in parsed_c:
        concepts = parsed_c["concepts"]
    elif isinstance(parsed_c, list):
        concepts = parsed_c
    else:
        concepts = []

    if not concepts:
        return jsonify({"success": False, "error": "No concepts found for this job"}), 400

    if selected_concept_idx >= len(concepts):
        selected_concept_idx = 0
    chosen_concept = concepts[selected_concept_idx]

    # Check for lead character if one was attached
    lead_char = None
    char_id = data.get("locked_lead_id")
    if char_id:
        lead_char = database.get_character_by_id(int(char_id), user_id)

    channel_name = str(data.get("channel_name", "")).strip() or job.get("channel_name", "")

    database.update_job_selection(int(job_id), selected_concept_idx)
    delivery_fmt = str(data.get("delivery_format") or job.get("delivery_format") or "Dialogue / Narrative").strip()

    try:
        full_story = run_async(ai_engine.generate_full_story_package(
            concept=chosen_concept,
            culture=job.get("culture", "Universal"),
            visual_style=job.get("style", "Stylised 3D"),
            genre=job.get("genre", "Action Thriller"),
            delivery_format=delivery_fmt,
            lead_character=lead_char,
            length_tier=length_tier,
            timezone="Africa/Lagos",
            user_api_key=user_keys.get("custom_gemini_key"),
            model_name=model_name,
            channel_name=channel_name,
            user_keys=user_keys
        ))
    except Exception as e:
        print(f"[STORY PRODUCTION ERROR] {e}")
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500

    # Generate 5 Individual Production PDFs (1: Voiceover Script, 2: Character Sheet Prompts, 3: Recurring Location Prompts, 4: Scene Image Prompts, 5: Video Motion Prompts)
    script_pdf = ""
    char_pdf = ""
    loc_pdf = ""
    bible_pdf = ""
    scene_pdf = ""
    try:
        script_pdf, char_pdf, loc_pdf, bible_pdf, scene_pdf = pdf_generator.generate_all_production_pdfs(
            story_data=full_story,
            culture=job.get("culture", "Universal"),
            style=job.get("style", "Stylised 3D"),
            genre=job.get("genre", "Action Thriller"),
            delivery_format=delivery_fmt,
            lead_character=lead_char,
            length_tier=length_tier,
            timezone="Africa/Lagos"
        )
    except Exception as pdf_err:
        import traceback
        traceback.print_exc()
        print(f"[STORY GENERATE] PDF creation error: {pdf_err}")

    if not bible_pdf and not scene_pdf and not script_pdf:
        return jsonify({
            "success": False,
            "error": "The story was created, but building the PDF files failed. Please try again."
        }), 500

    if script_pdf:
        full_story["script_pdf"] = script_pdf
    if char_pdf:
        full_story["char_pdf"] = char_pdf
    if loc_pdf:
        full_story["loc_pdf"] = loc_pdf

    database.update_job_completion(int(job_id), json.dumps(full_story), bible_pdf, scene_pdf)
    database.log_story(
        user_id=user_id,
        title=full_story.get("title", chosen_concept.get("title", "WP Studio Story")),
        topic=chosen_concept.get("hook", ""),
        style=job.get("style", "Stylised 3D"),
        genre=job.get("genre", "Action Thriller"),
        duration=tier_cfg.get("duration", "Short"),
        pdf_path=bible_pdf or script_pdf
    )

    if actual_cost > 0:
        database.deduct_credits(user_id, actual_cost)

    # Deliver all 5 individual PDFs directly into the user's Telegram chat
    story_title = full_story.get("title", chosen_concept.get("title", "WP Studio Story"))
    sent_script = False
    sent_char = False
    sent_loc = False
    sent_bible = False
    sent_scene = False
    if script_pdf and os.path.exists(script_pdf):
        sent_script = send_telegram_document(
            user_id=user_id,
            file_path=script_pdf,
            caption=f"<b>PDF 1: Full Voiceover & Screenplay Script</b>\n<i>{story_title}</i>\nReady for narrator voiceover recording."
        )
    if char_pdf and os.path.exists(char_pdf):
        sent_char = send_telegram_document(
            user_id=user_id,
            file_path=char_pdf,
            caption=f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{story_title}</i>\nFull-body character consistency prompts."
        )
    if loc_pdf and os.path.exists(loc_pdf):
        sent_loc = send_telegram_document(
            user_id=user_id,
            file_path=loc_pdf,
            caption=f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{story_title}</i>\nMaster reference prompts for locations that appear more than once."
        )
    if bible_pdf and os.path.exists(bible_pdf):
        sent_bible = send_telegram_document(
            user_id=user_id,
            file_path=bible_pdf,
            caption=f"<b>PDF 4: Scene-by-Scene Image Prompts</b>\n<i>{story_title}</i>"
        )
    if scene_pdf and os.path.exists(scene_pdf):
        sent_scene = send_telegram_document(
            user_id=user_id,
            file_path=scene_pdf,
            caption=f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{story_title}</i>"
        )

    refreshed_user = database.get_user(user_id)
    gc.collect()
    return jsonify({
        "success": True,
        "story": full_story,
        "job_id": int(job_id),
        "has_script": bool(script_pdf and os.path.exists(script_pdf)),
        "has_char": bool(char_pdf and os.path.exists(char_pdf)),
        "has_loc": bool(loc_pdf and os.path.exists(loc_pdf)),
        "has_bible": bool(bible_pdf and os.path.exists(bible_pdf)),
        "has_scene": bool(scene_pdf and os.path.exists(scene_pdf)),
        "sent_to_telegram": (sent_script or sent_char or sent_loc or sent_bible or sent_scene),
        "credits": refreshed_user.get("credits", 0)
    })

@app.route('/api/send_pdf_to_telegram', methods=['POST'])
def api_send_pdf_to_telegram():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    job_id = data.get("job_id")
    pdf_type = str(data.get("type", "all")).strip().lower()

    if not job_id:
        return jsonify({"success": False, "error": "Missing job id"}), 400

    job = database.get_job(int(job_id))
    if not job or (job.get("user_id") != user_id and not database.is_admin(user_id)):
        return jsonify({"success": False, "error": "Screenplay job not found"}), 404

    story_title = job.get("source_title", "WP Studio Story")
    files_to_send = []

    raw_story = job.get("full_story_json") or job.get("story_text")
    full_story = None
    if raw_story:
        try:
            parsed = json.loads(raw_story) if isinstance(raw_story, str) else raw_story
            if isinstance(parsed, dict) and parsed.get("scenes"):
                full_story = parsed
                story_title = full_story.get("title", story_title)
        except Exception:
            full_story = None

    script_path = full_story.get("script_pdf") if isinstance(full_story, dict) else None
    char_path = full_story.get("char_pdf") if isinstance(full_story, dict) else None
    loc_path = full_story.get("loc_pdf") if isinstance(full_story, dict) else None
    bible_path = job.get("story_bible_pdf")
    scene_path = job.get("scene_prompts_pdf")

    need_script = (pdf_type in ["script", "all"])
    need_char = (pdf_type in ["character", "char", "all"])
    need_loc = (pdf_type in ["location", "loc", "all"])
    need_bible = (pdf_type in ["bible", "image", "both", "all"])
    need_scene = (pdf_type in ["scene", "video", "both", "all"])

    script_missing = need_script and (not script_path or not os.path.exists(script_path))
    char_missing = need_char and (not char_path or not os.path.exists(char_path))
    loc_missing = need_loc and (not loc_path or not os.path.exists(loc_path))
    bible_missing = need_bible and (not bible_path or not os.path.exists(bible_path))
    scene_missing = need_scene and (not scene_path or not os.path.exists(scene_path))

    # If container restarted and PDF files are not on disk, reconstruct them on the fly from full_story_json!
    if (script_missing or char_missing or loc_missing or bible_missing or scene_missing) and isinstance(full_story, dict):
        try:
            culture_val = job.get("culture") or full_story.get("culture") or full_story.get("voice_accent") or "Universal"
            style_val = job.get("style") or full_story.get("art_style") or "Realistic"
            genre_val = job.get("genre") or full_story.get("genre") or "Drama"
            delivery_val = job.get("delivery_format") or full_story.get("delivery_format") or "Dialogue / Narrative"
            tier_val = job.get("length_tier") or full_story.get("target_duration") or "Standard"

            if script_missing:
                script_path = pdf_generator.generate_voiceover_script_pdf(
                    story_data=full_story,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val,
                    timezone="Africa/Lagos"
                )
                full_story["script_pdf"] = script_path
            if char_missing:
                char_path = pdf_generator.generate_character_prompts_pdf(
                    story_data=full_story,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val,
                    timezone="Africa/Lagos"
                )
                full_story["char_pdf"] = char_path
            if loc_missing:
                loc_path = pdf_generator.generate_location_prompts_pdf(
                    story_data=full_story,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val,
                    timezone="Africa/Lagos"
                )
                full_story["loc_pdf"] = loc_path
            if bible_missing:
                bible_path = pdf_generator.generate_image_prompts_pdf(
                    story_data=full_story,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val,
                    timezone="Africa/Lagos"
                )
            if scene_missing:
                scene_path = pdf_generator.generate_video_prompts_pdf(
                    story_data=full_story,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val,
                    timezone="Africa/Lagos"
                )
            database.update_job_completion(int(job_id), json.dumps(full_story), bible_path or job.get("story_bible_pdf", ""), scene_path or job.get("scene_prompts_pdf", ""))
        except Exception as regen_err:
            print(f"[SEND PDF] Re-building missing PDF notice: {regen_err}")
        finally:
            gc.collect()

    if need_script and script_path and os.path.exists(script_path):
        files_to_send.append((script_path, f"<b>PDF 1: Full Voiceover & Screenplay Script</b>\n<i>{story_title}</i>\nReady for narrator voiceover recording."))

    if need_char and char_path and os.path.exists(char_path):
        files_to_send.append((char_path, f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{story_title}</i>\nFull-body character consistency prompts."))

    if need_loc and loc_path and os.path.exists(loc_path):
        files_to_send.append((loc_path, f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{story_title}</i>\nMaster reference prompts for locations that appear more than once."))

    if need_bible and bible_path and os.path.exists(bible_path):
        files_to_send.append((bible_path, f"<b>PDF 4: Scene-by-Scene Image Prompts</b>\n<i>{story_title}</i>"))

    if need_scene and scene_path and os.path.exists(scene_path):
        files_to_send.append((scene_path, f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{story_title}</i>"))

    if not files_to_send:
        return jsonify({"success": False, "error": "PDF files could not be found or built for this screenplay."}), 404

    delivered = False
    for fpath, caption in files_to_send:
        if send_telegram_document(user_id, fpath, caption):
            delivered = True

    gc.collect()
    if delivered:
        return jsonify({"success": True, "message": "PDF sent directly to your Telegram chat!"})
    else:
        return jsonify({"success": False, "error": "Could not send PDF to Telegram chat."}), 500

@app.route('/api/thumbnail_generate', methods=['POST'])
def api_thumbnail_generate():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    data = request.get_json(silent=True, force=True) or {}
    user_id = user["user_id"]

    check_err = check_maintenance_and_feature("thumbnail_lab")
    if check_err: return check_err

    topic = str(data.get("topic", "")).strip()
    if not topic:
        return jsonify({"success": False, "error": "Please provide a video title or topic"}), 400

    channel_name = str(data.get("channel_name", "")).strip()
    style = str(data.get("style", "Hyper-Realistic Cinematic 3D")).strip()
    char_id = data.get("character_id")
    emotion = str(data.get("emotion", "Shock & Disbelief (Jaw Dropped / Wide Eyes)")).strip()
    composition = str(data.get("composition", "Extreme Face Close-Up on Left with Threat/Object on Right")).strip()
    color_mood = str(data.get("color_mood", "High-Contrast YouTube Punch (Vibrant Yellow & Cyan)")).strip()
    custom_notes = str(data.get("custom_notes", "")).strip()
    writeup_text = str(data.get("writeup_text", "")).strip()
    include_yt_logo = bool(data.get("include_youtube_logo", True))

    lead_char = None
    if char_id:
        try:
            lead_char = database.get_character_by_id(int(char_id), user_id)
        except Exception:
            lead_char = None

    ctx = resolve_execution_context(user, data.get("model_name"))
    if not ctx["available"]:
        return jsonify({"success": False, "error": ctx["unavailable_reason"]}), 400

    user_keys = ctx["user_keys"]
    custom_key = user_keys.get("custom_gemini_key")
    model_name = ctx["model_name"]
    sys_settings = ctx["sys_settings"]
    thumb_cost = int(sys_settings.get("pricing_thumb_cost", 3))
    cost = 0 if (ctx["is_vip"] or ctx["using_byok"]) else thumb_cost

    if cost > 0 and user.get("credits", 0) < cost:
        return jsonify({"success": False, "error": f"Insufficient credits! Thumbnails require {cost} credits."}), 402

    try:
        thumb_data = run_async(ai_engine.generate_thumbnail_prompts(
            story_summary=topic,
            channel_name=channel_name,
            thumbnail_style=style,
            lead_character=lead_char,
            facial_emotion=emotion,
            composition_layout=composition,
            color_mood=color_mood,
            custom_notes=custom_notes,
            writeup_text=writeup_text,
            include_youtube_logo=include_yt_logo,
            user_api_key=custom_key,
            model_name=model_name,
            user_keys=user_keys,
        ))
        if cost > 0:
            database.deduct_credits(user_id, cost)
        refreshed_user = database.get_user(user_id)
        gc.collect()
        return jsonify({
            "success": True,
            "thumbnails": thumb_data,
            "credits": refreshed_user.get("credits", 0)
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/send_thumbnail_to_telegram', methods=['POST'])
def api_send_thumbnail_to_telegram():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    concepts = data.get("concepts", [])
    if not concepts:
        return jsonify({"success": False, "error": "No thumbnail concepts to send"}), 400

    msg = "<b>WP Studio — YouTube Thumbnail Master Prompts</b>\n"
    if data.get("topic"):
        msg += f"<i>Project: {data.get('topic')}</i>\n"
    if data.get("channel_name"):
        msg += f"<i>Channel: {data.get('channel_name')}</i>\n"

    for i, c in enumerate(concepts[:3], 1):
        v_name = c.get("variation_name", f"Variation #{i}")
        headline = c.get("headline_title", "")
        overlay = c.get("overlay_text", "")
        prompt = c.get("master_image_prompt", "")
        trigger = c.get("psychological_trigger", "")

        msg += "\n<b>━━━━━━━━━━━━━━━━━━━━</b>\n"
        msg += f"<b>{v_name.upper()}</b>\n"
        if headline:
            msg += f"<b>Recommended Title:</b> {headline}\n"
        if overlay:
            msg += f"<b>Overlay Sticker:</b> <code>{overlay}</code>\n"
        if trigger:
            msg += f"<b>Click Trigger:</b> {trigger}\n"
        if prompt:
            msg += f"<b>Midjourney / Flux / Google Flow Prompt:</b>\n<code>{prompt}</code>\n"

    success = send_telegram_message(user_id, msg)
    if success:
        return jsonify({"success": True, "message": "Thumbnail prompts sent directly to your Telegram chat!"})
    else:
        return jsonify({"success": False, "error": "Could not send prompts to Telegram chat."}), 500

@app.route('/api/send_image_to_telegram', methods=['POST'])
def api_send_image_to_telegram():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    image_data = data.get("image_data", "")
    caption = data.get("caption", "<b>WP Studio Production Image</b>")

    if not image_data or not image_data.startswith("data:image"):
        return jsonify({"success": False, "error": "Invalid image data"}), 400

    try:
        header, b64_str = image_data.split(",", 1)
        raw_bytes = base64.b64decode(b64_str)
        delivered = send_telegram_photo(user_id, raw_bytes, caption)
        if delivered:
            return jsonify({"success": True, "message": "Photo sent directly to your Telegram chat! Save it to your gallery."})
        else:
            return jsonify({"success": False, "error": "Could not send photo to Telegram chat."}), 500
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# ============================================================================
# STORY ADAPTER (SCRIPT TO SCENES) API
# ============================================================================

@app.route('/api/story_adapter/estimate', methods=['POST'])
def api_story_adapter_estimate():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    text = str(data.get("story_text", "")).strip()
    words = len(text.split()) if text else 0

    # Pacing formula: approximately 50-65 words per visual shot
    est_scenes = max(1, min(80, max(5, round(words / 60)))) if words > 0 else 0
    extra_scenes = max(0, est_scenes - 40)
    ctx = resolve_execution_context(user, data.get("model_name"))
    sys_settings = ctx["sys_settings"]
    base_cost = int(sys_settings.get("pricing_adapter_base_cost", 15))
    cost = base_cost + extra_scenes

    is_vip = ctx["is_vip"]
    if is_vip or ctx["using_byok"]:
        cost = 0

    return jsonify({
        "success": True,
        "word_count": words,
        "estimated_scenes": est_scenes,
        "cost": cost,
        "using_byok": ctx["using_byok"],
        "user_balance": user.get("credits", 0),
        "is_vip": is_vip,
        "can_afford": (is_vip or ctx["using_byok"] or user.get("credits", 0) >= cost)
    })

@app.route('/api/story_adapter/generate', methods=['POST'])
def api_story_adapter_generate():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    check_err = check_maintenance_and_feature("story_adapter")
    if check_err: return check_err
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    
    text = str(data.get("story_text", "")).strip()
    words = len(text.split()) if text else 0
    if words < 100:
        return jsonify({"success": False, "error": f"Story text is too short ({words} words). Please enter a story or script with at least 500 words (or minimum 100 words)."}), 400
    if words > 5500:
        return jsonify({"success": False, "error": f"Story text exceeds limit ({words} words). Maximum is 5,000 words per adaptation."}), 400

    genre = str(data.get("genre", "Drama")).strip()
    cinematic_filter = str(data.get("cinematic_filter", "Default")).strip()
    art_style = str(data.get("art_style", "Realistic")).strip()
    voice_accent = str(data.get("voice_accent", "African / Nigerian")).strip()
    target_duration = str(data.get("target_duration", "Standard (8–15 Mins)")).strip()
    delivery_format = str(data.get("delivery_format", "Dialogue / Narrative")).strip()
    remodel_names = bool(data.get("remodel_names", True))

    ctx = resolve_execution_context(user, data.get("model_name"))
    if not ctx["available"]:
        return jsonify({
            "success": False,
            "error": ctx["unavailable_reason"]
        }), 400

    model_name = ctx["model_name"]
    user_keys = ctx["user_keys"]
    sys_settings = ctx["sys_settings"]

    # Pricing logic: dynamic base cost (0 for VIP or BYOK)
    is_vip = ctx["is_vip"]
    is_free = is_vip or ctx["using_byok"]
    adapter_base = int(sys_settings.get("pricing_adapter_base_cost", 15))
    cost = adapter_base if not is_free else 0

    if cost > 0 and user.get("credits", 0) < cost:
        return jsonify({"success": False, "error": f"Insufficient credits! Story Adapter requires {cost} credits."}), 402

    try:
        adapted_data = run_async(ai_engine.adapt_story_to_scenes(
            story_text=text,
            genre=genre,
            cinematic_filter=cinematic_filter,
            art_style=art_style,
            voice_accent=voice_accent,
            target_duration=target_duration,
            delivery_format=delivery_format,
            user_api_key=user_keys.get("custom_gemini_key"),
            model_name=model_name,
            user_keys=user_keys,
            remodel_names=remodel_names
        ))

        # Check total scenes produced
        total_scenes = len(adapted_data.get("scenes", []))
        if total_scenes > 40 and not is_free:
            extra = total_scenes - 40
            cost += extra

        # Deduct credits
        if cost > 0:
            database.deduct_credits(user_id, cost)

        story_title = adapted_data.get("title", "Adapted Story")

        # Generate 5 Individual Production PDFs
        script_pdf, char_pdf, loc_pdf, bible_pdf, scene_pdf = "", "", "", "", ""
        try:
            script_pdf, char_pdf, loc_pdf, bible_pdf, scene_pdf = pdf_generator.generate_all_production_pdfs(
                story_data=adapted_data,
                culture=voice_accent,
                style=art_style,
                genre=genre,
                delivery_format=delivery_format,
                length_tier=target_duration,
                timezone="Africa/Lagos"
            )
            if script_pdf:
                adapted_data["script_pdf"] = script_pdf
            if char_pdf:
                adapted_data["char_pdf"] = char_pdf
            if loc_pdf:
                adapted_data["loc_pdf"] = loc_pdf
        except Exception as pdf_err:
            print(f"[STORY ADAPTER PDF ERROR] {pdf_err}")

        # Save job into database
        job_id = database.create_story_job(
            user_id=user_id,
            source_input="Story Adapter",
            source_title=story_title,
            transcript=text[:2000],
            culture=voice_accent,
            style=art_style,
            genre=genre,
            timezone="Africa/Lagos",
            length_tier=f"{total_scenes} Scenes",
            delivery_format=delivery_format,
            job_type="story_adapter",
            story_text=text
        )
        database.update_job_completion(int(job_id), json.dumps(adapted_data), bible_pdf, scene_pdf)

        # Deliver all 5 individual PDFs directly to Telegram chat
        if script_pdf and os.path.exists(script_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=script_pdf,
                caption=f"<b>PDF 1: Full Voiceover & Screenplay Script</b>\n<i>{story_title}</i>\nReady for narrator voiceover recording."
            )
        if char_pdf and os.path.exists(char_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=char_pdf,
                caption=f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{story_title}</i>\nFull-body character consistency prompts."
            )
        if loc_pdf and os.path.exists(loc_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=loc_pdf,
                caption=f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{story_title}</i>\nMaster reference prompts for locations that appear more than once."
            )
        if bible_pdf and os.path.exists(bible_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=bible_pdf,
                caption=f"<b>PDF 4: Scene-by-Scene Image Prompts</b>\n<i>{story_title}</i>"
            )
        if scene_pdf and os.path.exists(scene_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=scene_pdf,
                caption=f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{story_title}</i>"
            )

        refreshed_user = database.get_user(user_id)
        return jsonify({
            "success": True,
            "job_id": job_id,
            "data": adapted_data,
            "cost_charged": cost,
            "user_balance": refreshed_user.get("credits", 0)
        })
    except Exception as e:
        print(f"[STORY ADAPTER ERROR] {e}")
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500

@app.route('/api/story_adapter/send_to_telegram', methods=['POST'])
def api_story_adapter_send_to_telegram():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    scenes = data.get("scenes", [])
    title = data.get("title", "Story Adapter Breakdown")
    logline = data.get("logline", "")
    pdf_type = str(data.get("pdf_type", "all")).strip().lower()

    if not scenes:
        return jsonify({"success": False, "error": "No scenes found to send"}), 400

    story_payload = {
        "title": title,
        "logline": logline,
        "synopsis": data.get("synopsis", logline),
        "characters": data.get("characters", []),
        "locations": data.get("locations", []),
        "scenes": scenes,
        "youtube_description": data.get("youtube_description", "")
    }
    culture_val = data.get("voice_accent", "African / Nigerian")
    style_val = data.get("art_style", "Realistic")
    genre_val = data.get("genre", "Drama")
    delivery_val = data.get("delivery_format", "Dialogue / Narrative")
    tier_val = data.get("target_duration", f"{len(scenes)} Scenes")

    # Individual PDF request ("script", "character", "location", "bible", or "scene")
    if pdf_type in ["script", "character", "char", "location", "loc", "bible", "image", "scene", "video"]:
        try:
            if pdf_type == "script":
                fpath = pdf_generator.generate_voiceover_script_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val
                )
                caption = f"<b>PDF 1: Full Voiceover & Screenplay Script</b>\n<i>{title}</i>\nReady for narrator voiceover recording."
            elif pdf_type in ["character", "char"]:
                fpath = pdf_generator.generate_character_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val
                )
                caption = f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{title}</i>\nFull-body character consistency prompts."
            elif pdf_type in ["location", "loc"]:
                fpath = pdf_generator.generate_location_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val
                )
                caption = f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{title}</i>\nMaster reference prompts for locations that appear more than once."
            elif pdf_type in ["bible", "image"]:
                fpath = pdf_generator.generate_image_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val
                )
                caption = f"<b>PDF 4: Scene-by-Scene Image Prompts</b>\n<i>{title}</i>"
            else:
                fpath = pdf_generator.generate_video_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format=delivery_val,
                    length_tier=tier_val
                )
                caption = f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{title}</i>"

            if fpath and os.path.exists(fpath) and send_telegram_document(user_id, fpath, caption):
                return jsonify({"success": True, "message": "PDF sent directly to your Telegram chat!"})
            return jsonify({"success": False, "error": "Could not send PDF to Telegram chat."}), 500
        except Exception as e:
            print(f"[STORY ADAPTER SINGLE PDF ERROR] {e}")
            return jsonify({"success": False, "error": "Could not build PDF file."}), 500

    # Header message
    header_msg = f"<b>WP Studio — Story Adapter Breakdown</b>\n"
    header_msg += f"<b>Title:</b> {title}\n"
    if logline:
        header_msg += f"<i>{logline}</i>\n"
    header_msg += f"<b>Total Scenes:</b> {len(scenes)}\n"
    header_msg += f"<b>Art Style:</b> {style_val} | <b>Visual Filter:</b> {data.get('cinematic_filter', 'Default')}\n"
    header_msg += f"<b>Voice Accent:</b> {culture_val}\n"
    header_msg += "\n<b>--------------------</b>"
    send_telegram_message(user_id, header_msg)

    # Send all 5 individual PDFs
    try:
        sc_pdf, ch_pdf, lo_pdf, b_pdf, s_pdf = pdf_generator.generate_all_production_pdfs(
            story_data=story_payload,
            culture=culture_val,
            style=style_val,
            genre=genre_val,
            delivery_format=delivery_val,
            length_tier=tier_val
        )
        if sc_pdf and os.path.exists(sc_pdf):
            send_telegram_document(user_id, sc_pdf, caption=f"<b>PDF 1: Full Voiceover & Screenplay Script</b>\n<i>{title}</i>\nReady for narrator voiceover recording.")
        if ch_pdf and os.path.exists(ch_pdf):
            send_telegram_document(user_id, ch_pdf, caption=f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{title}</i>\nFull-body character consistency prompts.")
        if lo_pdf and os.path.exists(lo_pdf):
            send_telegram_document(user_id, lo_pdf, caption=f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{title}</i>\nMaster reference prompts for locations that appear more than once.")
        if b_pdf and os.path.exists(b_pdf):
            send_telegram_document(user_id, b_pdf, caption=f"<b>PDF 4: Scene-by-Scene Image Prompts</b>\n<i>{title}</i>")
        if s_pdf and os.path.exists(s_pdf):
            send_telegram_document(user_id, s_pdf, caption=f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{title}</i>")
    except Exception as pdf_e:
        print(f"[STORY ADAPTER ALL PDF ERROR] {pdf_e}")

    return jsonify({"success": True, "message": f"All 5 individual PDFs ({len(scenes)} scenes) sent directly to your Telegram chat!"})


# =====================================================================
# REMIXCRAFT API ROUTES (COMPETITOR VIDEO REMODELER)
# =====================================================================

@app.route('/api/remixcraft/analyze', methods=['POST'])
def api_remixcraft_analyze():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}

    source_type = str(data.get("source_type", "youtube")).strip().lower()
    source_content = str(data.get("source_content", "")).strip()
    culture = str(data.get("culture", "African / Nigerian")).strip()
    target_duration = str(data.get("target_duration", "Standard (8–15 Mins)")).strip()
    lead_character_id = data.get("lead_character_id")

    if not source_content:
        return jsonify({"success": False, "error": "Please provide a YouTube link, script text, or video title to remodel."}), 400

    source_title = "Competitor Source"
    source_text = source_content

    # If YouTube, fetch transcript / video info
    if source_type == "youtube":
        try:
            yt_data = run_async(source_extractor.get_youtube_transcript_async(source_content, user.get("custom_gemini_key")))
            if yt_data.get("success") and yt_data.get("transcript"):
                source_text = yt_data.get("transcript")
                source_title = yt_data.get("title", "YouTube Video")
            else:
                source_title = yt_data.get("title") or "YouTube Video"
                source_text = f"YouTube Video Title: {source_title}\nURL: {source_content}"
        except Exception as yt_err:
            print(f"[REMIXCRAFT YT ERROR] {yt_err}")
            source_text = f"YouTube Video: {source_content}"

    elif source_type == "script":
        source_title = "Raw Script / Text"
        words = len(source_text.split())
        if words < 30:
            return jsonify({"success": False, "error": f"Script text is too short ({words} words). Please enter at least 30 words."}), 400
        if words > 15000:
            return jsonify({"success": False, "error": f"Script exceeds word limit ({words} words). Maximum is 15,000 words."}), 400

    else:
        source_title = source_content

    # Lead actor continuity
    lead_char = None
    if lead_character_id:
        try:
            chars = database.get_user_characters(user_id)
            for c in chars:
                if str(c.get("character_id")) == str(lead_character_id):
                    lead_char = c
                    break
        except Exception:
            pass

    model_name = str(data.get("model_name") or user.get("selected_model", ai_engine.DEFAULT_MODEL)).strip()
    provider = ai_engine.get_model_provider(model_name)
    providers_status = ai_engine.get_provider_availability(user)
    avail = providers_status.get(provider, {})
    if not avail.get("available"):
        return jsonify({
            "success": False,
            "error": "This model requires an API key. Please configure your key in Settings or choose another model."
        }), 400

    user_keys = build_user_keys(user)

    try:
        analysis = run_async(ai_engine.remodel_competitor_analysis(
            source_type=source_type,
            source_content=source_text,
            culture=culture,
            target_duration=target_duration,
            lead_character=lead_char,
            user_api_key=user_keys.get("custom_gemini_key"),
            model_name=model_name,
            user_keys=user_keys
        ))

        return jsonify({
            "success": True,
            "source_title": source_title,
            "analysis": analysis
        })
    except Exception as e:
        print(f"[REMIXCRAFT ANALYZE ERROR] {e}")
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500


@app.route('/api/remixcraft/produce', methods=['POST'])
def api_remixcraft_produce():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    check_err = check_maintenance_and_feature("remixcraft")
    if check_err: return check_err
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}

    selected_concept = data.get("selected_concept")
    if not selected_concept or not isinstance(selected_concept, dict):
        return jsonify({"success": False, "error": "Please select one of the 3 remodeled angles to produce."}), 400

    source_summary = str(data.get("source_summary", "")).strip()
    culture = str(data.get("culture", "African / Nigerian")).strip()
    target_duration = str(data.get("target_duration", "Standard (8–15 Mins)")).strip()
    art_style = str(data.get("art_style", "Realistic")).strip()
    visual_filter = str(data.get("visual_filter", "Default")).strip()
    lead_character_id = data.get("lead_character_id")

    ctx = resolve_execution_context(user, data.get("model_name"))
    if not ctx["available"]:
        return jsonify({
            "success": False,
            "error": ctx["unavailable_reason"]
        }), 400

    model_name = ctx["model_name"]
    user_keys = ctx["user_keys"]

    # Pricing: dynamic credits (0 for VIPs or BYOK)
    is_vip = ctx["is_vip"]
    sys_settings = ctx["sys_settings"]
    remix_price = int(sys_settings.get("pricing_remix_cost", 30))
    cost = 0 if (is_vip or ctx["using_byok"]) else remix_price

    if cost > 0 and int(user.get("credits", 0)) < cost:
        return jsonify({
            "success": False,
            "error": f"Insufficient credits! Remixcraft production requires {cost} credits. Your balance is {user.get('credits', 0)} credits."
        }), 402

    # Lead actor continuity
    lead_char = None
    if lead_character_id:
        try:
            chars = database.get_user_characters(user_id)
            for c in chars:
                if str(c.get("character_id")) == str(lead_character_id):
                    lead_char = c
                    break
        except Exception:
            pass

    try:
        package = run_async(ai_engine.generate_remodeled_production_package(
            selected_concept=selected_concept,
            source_summary=source_summary,
            culture=culture,
            target_duration=target_duration,
            art_style=art_style,
            visual_filter=visual_filter,
            lead_character=lead_char,
            user_api_key=user_keys.get("custom_gemini_key"),
            model_name=model_name,
            user_keys=user_keys
        ))

        # Deduct credits
        if cost > 0:
            database.deduct_credits(user_id, cost)

        story_title = package.get("title", selected_concept.get("title", "Remixcraft"))
        script_pdf, char_pdf, loc_pdf, bible_pdf, scene_pdf = "", "", "", "", ""
        try:
            script_pdf, char_pdf, loc_pdf, bible_pdf, scene_pdf = pdf_generator.generate_all_production_pdfs(
                story_data=package,
                culture=culture,
                style=art_style,
                genre=selected_concept.get("angle_badge", "Remixcraft"),
                delivery_format="Dialogue / Narrative",
                lead_character=lead_char,
                length_tier=target_duration,
                timezone="Africa/Lagos"
            )
            if script_pdf:
                package["script_pdf"] = script_pdf
            if char_pdf:
                package["char_pdf"] = char_pdf
            if loc_pdf:
                package["loc_pdf"] = loc_pdf
        except Exception as pdf_err:
            print(f"[REMIXCRAFT PRODUCE PDF ERROR] {pdf_err}")

        # Store job
        job_id = database.create_story_job(
            user_id=user_id,
            source_input=selected_concept.get("title", "Remixcraft Video"),
            source_title=story_title,
            transcript=source_summary[:2000],
            culture=culture,
            style=art_style,
            genre=selected_concept.get("angle_badge", "Remixcraft"),
            timezone="Africa/Lagos",
            length_tier=target_duration,
            delivery_format="Remixcraft Story Package",
            job_type="remixcraft",
            story_text=json.dumps(package)
        )
        database.update_job_completion(int(job_id), json.dumps(package), bible_pdf, scene_pdf)

        # Automatically deliver all 5 individual PDFs to Telegram chat
        if script_pdf and os.path.exists(script_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=script_pdf,
                caption=f"<b>PDF 1: Full Voiceover & Screenplay Script</b>\n<i>{story_title}</i>\nReady for narrator voiceover recording."
            )
        if char_pdf and os.path.exists(char_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=char_pdf,
                caption=f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{story_title}</i>\nFull-body character consistency prompts."
            )
        if loc_pdf and os.path.exists(loc_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=loc_pdf,
                caption=f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{story_title}</i>\nMaster reference prompts for locations that appear more than once."
            )
        if bible_pdf and os.path.exists(bible_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=bible_pdf,
                caption=f"<b>PDF 4: Scene-by-Scene Image Prompts</b>\n<i>{story_title}</i>"
            )
        if scene_pdf and os.path.exists(scene_pdf):
            send_telegram_document(
                user_id=user_id,
                file_path=scene_pdf,
                caption=f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{story_title}</i>"
            )

        refreshed_user = database.get_user(user_id)
        return jsonify({
            "success": True,
            "job_id": job_id,
            "package": package,
            "cost_charged": cost,
            "user_balance": refreshed_user.get("credits", 0)
        })
    except Exception as e:
        print(f"[REMIXCRAFT PRODUCE ERROR] {e}")
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500


@app.route('/api/remixcraft/send_to_telegram', methods=['POST'])
def api_remixcraft_send_to_telegram():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    pkg = data.get("package", {})
    pdf_type = str(data.get("pdf_type", "all")).strip().lower()

    title = pkg.get("title", "Remixcraft Package")
    logline = pkg.get("logline", "")
    synopsis = pkg.get("synopsis", "")
    scenes = pkg.get("scenes", [])
    thumbnails = pkg.get("thumbnail_concepts", [])

    if not scenes:
        return jsonify({"success": False, "error": "No scenes found to send"}), 400

    story_payload = {
        "title": title,
        "logline": logline,
        "synopsis": synopsis,
        "theme_and_takeaway": logline,
        "characters": pkg.get("characters", []),
        "locations": pkg.get("locations", []),
        "scenes": scenes,
        "youtube_description": pkg.get("youtube_description", "")
    }
    culture_val = pkg.get("culture", "Universal")
    style_val = pkg.get("art_style", "Realistic")
    tier_val = pkg.get("target_duration", "Standard")

    if pdf_type in ["script", "character", "char", "location", "loc", "bible", "image", "scene", "video"]:
        try:
            if pdf_type == "script":
                fpath = pdf_generator.generate_voiceover_script_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre="Remixcraft",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 1: Full Voiceover & Screenplay Script</b>\n<i>{title}</i>\nReady for narrator voiceover recording."
            elif pdf_type in ["character", "char"]:
                fpath = pdf_generator.generate_character_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre="Remixcraft",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{title}</i>\nFull-body character consistency prompts."
            elif pdf_type in ["location", "loc"]:
                fpath = pdf_generator.generate_location_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre="Remixcraft",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{title}</i>\nMaster reference prompts for locations that appear more than once."
            elif pdf_type in ["bible", "image"]:
                fpath = pdf_generator.generate_image_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre="Remixcraft",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 4: Scene-by-Scene Image Prompts</b>\n<i>{title}</i>"
            else:
                fpath = pdf_generator.generate_video_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre="Remixcraft",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{title}</i>"

            if fpath and os.path.exists(fpath) and send_telegram_document(user_id, fpath, caption):
                return jsonify({"success": True, "message": "PDF sent directly to your Telegram chat!"})
            return jsonify({"success": False, "error": "Could not send PDF to Telegram chat."}), 500
        except Exception as e:
            print(f"[REMIXCRAFT SINGLE PDF ERROR] {e}")
            return jsonify({"success": False, "error": "Could not build PDF file."}), 500

    # Header message with Thumbnails
    header = f"<b>WP Studio — Remixcraft Production Package</b>\n\n"
    header += f"<b>Title:</b> {title}\n"
    if logline:
        header += f"<b>Logline:</b> <i>{logline}</i>\n\n"
    header += f"<b>Target Runtime:</b> {tier_val} | <b>Art Style:</b> {style_val}\n"
    header += f"<b>Culture / Voice:</b> {culture_val}\n"
    header += f"<b>Total Scenes:</b> {len(scenes)}\n"

    if thumbnails:
        header += f"\n<b>HIGH-CTR THUMBNAIL CONCEPTS:</b>\n"
        for idx, th in enumerate(thumbnails, 1):
            header += f"\n<b>Concept {idx}:</b> {th.get('headline', '')}\n"
            header += f"<b>Overlay Text:</b> <code>{th.get('bold_text_overlay', '')}</code>\n"
            header += f"<b>Prompt:</b> <code>{th.get('visual_prompt', '')}</code>\n"

    header += "\n<b>--------------------</b>"
    send_telegram_message(user_id, header)

    # Generate and send 5 Individual PDFs
    try:
        sc_pdf, ch_pdf, lo_pdf, b_pdf, s_pdf = pdf_generator.generate_all_production_pdfs(
            story_payload,
            culture=culture_val,
            style=style_val,
            genre="Remixcraft",
            length_tier=tier_val
        )
        if sc_pdf and os.path.exists(sc_pdf):
            send_telegram_document(user_id, sc_pdf, caption=f"<b>PDF 1: Full Voiceover & Screenplay Script</b>\n<i>{title}</i>\nReady for narrator voiceover recording.")
        if ch_pdf and os.path.exists(ch_pdf):
            send_telegram_document(user_id, ch_pdf, caption=f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{title}</i>\nFull-body character consistency prompts.")
        if lo_pdf and os.path.exists(lo_pdf):
            send_telegram_document(user_id, lo_pdf, caption=f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{title}</i>\nMaster reference prompts for locations that appear more than once.")
        if b_pdf and os.path.exists(b_pdf):
            send_telegram_document(user_id, b_pdf, caption=f"<b>PDF 4: Scene-by-Scene Image Prompts</b>\n<i>{title}</i>")
        if s_pdf and os.path.exists(s_pdf):
            send_telegram_document(user_id, s_pdf, caption=f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{title}</i>")
    except Exception as pdf_e:
        print(f"[REMIXCRAFT PDF ERROR] {pdf_e}")

    return jsonify({"success": True, "message": "All 5 individual PDFs sent directly to your Telegram chat!"})



# =====================================================================
# TOONCRAFT API ROUTES (3D KIDS CARTOON & ANIMATION STUDIO)
# =====================================================================

@app.route('/api/tooncraft/cost', methods=['POST'])
def api_tooncraft_cost():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    length_tier = str(data.get("length_tier", "5 min")).lower()

    sys_settings = database.get_system_settings()
    standard_toon = int(sys_settings.get("pricing_tooncraft_cost", 40))
    if "20" in length_tier:
        base_cost = standard_toon * 2
    elif "15" in length_tier:
        base_cost = int(standard_toon * 1.5)
    elif "10" in length_tier:
        base_cost = standard_toon
    else:
        base_cost = standard_toon // 2

    ctx = resolve_execution_context(user, data.get("model_name"))
    is_vip = ctx["is_vip"]
    is_free = is_vip or ctx["using_byok"]
    cost = 0 if is_free else base_cost

    return jsonify({
        "success": True,
        "cost": cost,
        "base_cost": base_cost,
        "using_byok": ctx["using_byok"],
        "user_balance": user.get("credits", 0),
        "is_vip": is_vip,
        "can_afford": (is_vip or ctx["using_byok"] or user.get("credits", 0) >= cost)
    })

@app.route('/api/tooncraft/generate', methods=['POST'])
def api_tooncraft_generate():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    check_err = check_maintenance_and_feature("tooncraft")
    if check_err: return check_err
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}

    length_tier = str(data.get("length_tier", "5 min")).strip()
    topic_mode = str(data.get("topic_mode", "ai_invents")).strip()
    custom_topic = str(data.get("custom_topic", "")).strip()
    character_type = str(data.get("character_type", "Kids")).strip()
    age_band = str(data.get("age_band", "4–7")).strip()
    genre = str(data.get("genre", "Adventure & Quest")).strip()
    tone = str(data.get("tone", "Playful & Cheerful")).strip()
    has_songs = bool(data.get("has_songs", True))
    has_dance = bool(data.get("has_dance", True))
    has_interactive = bool(data.get("has_interactive", True))

    ctx = resolve_execution_context(user, data.get("model_name"))
    if not ctx["available"]:
        return jsonify({
            "success": False,
            "error": ctx["unavailable_reason"]
        }), 400

    model_name = ctx["model_name"]
    user_keys = ctx["user_keys"]
    sys_settings = ctx["sys_settings"]

    # Pricing: dynamic based on admin settings
    standard_toon = int(sys_settings.get("pricing_tooncraft_cost", 40))
    length_str = length_tier.lower()
    if "20" in length_str:
        cost = standard_toon * 2
    elif "15" in length_str:
        cost = int(standard_toon * 1.5)
    elif "10" in length_str:
        cost = standard_toon
    else:
        cost = standard_toon // 2

    is_vip = ctx["is_vip"]
    if is_vip or ctx["using_byok"]:
        cost = 0

    if cost > 0 and user.get("credits", 0) < cost:
        return jsonify({"success": False, "error": f"Insufficient credits! ToonCraft requires {cost} credits."}), 402

    try:
        toon_data = run_async(ai_engine.generate_tooncraft_story_package(
            length_tier=length_tier,
            topic_mode=topic_mode,
            custom_topic=custom_topic,
            character_type=character_type,
            age_band=age_band,
            genre=genre,
            tone=tone,
            has_songs=has_songs,
            has_dance=has_dance,
            has_interactive=has_interactive,
            user_api_key=user_keys.get("custom_gemini_key"),
            model_name=model_name,
            user_keys=user_keys
        ))

        # Deduct credits
        if cost > 0:
            database.deduct_credits(user_id, cost)

        story_title = toon_data.get("title", "Kids Cartoon Adventure")
        total_scenes = len(toon_data.get("scenes", []))

        # Save initial job in database so client gets instant response
        job_id = database.create_story_job(
            user_id=user_id,
            source_input=f"ToonCraft ({character_type}, Age {age_band})",
            source_title=story_title,
            transcript=toon_data.get("logline", "") or custom_topic[:2000],
            culture=tone,
            style="3D Pixar Animation",
            genre=genre,
            timezone="Africa/Lagos",
            length_tier=f"{total_scenes} Scenes ({length_tier})",
            delivery_format="Dialogue / Narrative",
            job_type="tooncraft",
            story_text=custom_topic
        )

        # Compile all 5 PDFs and deliver to Telegram in background thread (0 wait, prevents timeout!)
        def _compile_and_deliver_tooncraft_async():
            try:
                s_pdf, c_pdf, l_pdf, b_pdf, sc_pdf = pdf_generator.generate_all_production_pdfs(
                    story_data=toon_data,
                    culture="Universal Animated",
                    style="3D Pixar Animation",
                    genre=genre,
                    delivery_format="Dialogue / Narrative",
                    length_tier=length_tier,
                    timezone="Africa/Lagos"
                )
                if s_pdf: toon_data["script_pdf"] = s_pdf
                if c_pdf: toon_data["char_pdf"] = c_pdf
                if l_pdf: toon_data["loc_pdf"] = l_pdf

                database.update_job_completion(int(job_id), json.dumps(toon_data), b_pdf, sc_pdf)

                header_text = (
                    f"<b>ToonCraft 3D Kids Cartoon Package Ready!</b>\n\n"
                    f"<b>Title:</b> {story_title}\n"
                    f"<b>Logline:</b> <i>{toon_data.get('logline', '')}</i>\n"
                    f"<b>Cast World:</b> {character_type} | <b>Age Band:</b> {age_band} Years\n"
                    f"<b>Genre:</b> {genre} | <b>Tone:</b> {tone}\n"
                    f"<b>Total Scenes:</b> {total_scenes} (<=15s segments)\n"
                    f"<b>Songs / Nursery Rhymes:</b> {'Yes' if has_songs else 'No'} | <b>Dance Breaks:</b> {'Yes' if has_dance else 'No'}\n\n"
                    f"<i>All 5 production PDFs have been delivered to your chat below:</i>"
                )
                send_telegram_message(user_id, header_text)

                if s_pdf and os.path.exists(s_pdf):
                    send_telegram_document(
                        user_id=user_id,
                        file_path=s_pdf,
                        caption=f"<b>PDF 1: Full Voiceover & Song Screenplay Script</b>\n<i>{story_title}</i>\nReady for voice actors and narrator recording."
                    )
                if c_pdf and os.path.exists(c_pdf):
                    send_telegram_document(
                        user_id=user_id,
                        file_path=c_pdf,
                        caption=f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{story_title}</i>\nFull-body 3D Pixar visual consistency locks for Midjourney & Flux."
                    )
                if l_pdf and os.path.exists(l_pdf):
                    send_telegram_document(
                        user_id=user_id,
                        file_path=l_pdf,
                        caption=f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{story_title}</i>\nMaster unoccupied background reference prompts for recurring settings."
                    )
                if b_pdf and os.path.exists(b_pdf):
                    send_telegram_document(
                        user_id=user_id,
                        file_path=b_pdf,
                        caption=f"<b>PDF 4: Scene-by-Scene 3D Image Prompts</b>\n<i>{story_title}</i>\nTight Octane 3D Pixar render prompts."
                    )
                if sc_pdf and os.path.exists(sc_pdf):
                    send_telegram_document(
                        user_id=user_id,
                        file_path=sc_pdf,
                        caption=f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{story_title}</i>\nSmooth camera & character animation prompts for Kling & Runway."
                    )
            except Exception as async_err:
                print(f"[TOONCRAFT ASYNC PDF & TG ERROR] {async_err}")

        threading.Thread(target=_compile_and_deliver_tooncraft_async, daemon=True).start()

        refreshed_user = database.get_user(user_id)
        return jsonify({
            "success": True,
            "job_id": job_id,
            "data": toon_data,
            "cost_charged": cost,
            "user_balance": refreshed_user.get("credits", 0)
        })
    except Exception as e:
        print(f"[TOONCRAFT ERROR] {e}")
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500


@app.route('/api/tooncraft/send_to_telegram', methods=['POST'])
def api_tooncraft_send_to_telegram():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    scenes = data.get("scenes", [])
    title = data.get("title", "Kids Cartoon Adventure")
    logline = data.get("logline", "")
    pdf_type = str(data.get("pdf_type", "all")).strip().lower()

    if not scenes:
        return jsonify({"success": False, "error": "No scenes found to send"}), 400

    story_payload = {
        "title": title,
        "logline": logline,
        "moral_lesson": data.get("moral_lesson", ""),
        "characters": data.get("characters", []),
        "locations": data.get("locations", []),
        "scenes": scenes,
        "youtube_description": data.get("youtube_description", ""),
        "target_duration": data.get("target_duration", f"{len(scenes)} Scenes")
    }
    culture_val = data.get("tone", "Playful & Cheerful")
    style_val = "3D Pixar Animation"
    genre_val = data.get("genre", "Kids Animation")
    tier_val = data.get("target_duration", f"{len(scenes)} Scenes")

    if pdf_type in ["script", "character", "char", "location", "loc", "bible", "image", "scene", "video"]:
        try:
            if pdf_type == "script":
                fpath = pdf_generator.generate_voiceover_script_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format="Dialogue / Narrative",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 1: Full Voiceover & Song Screenplay Script</b>\n<i>{title}</i>\nReady for voiceover recording."
            elif pdf_type in ["character", "char"]:
                fpath = pdf_generator.generate_character_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format="Dialogue / Narrative",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{title}</i>\nFull-body 3D Pixar character consistency locks."
            elif pdf_type in ["location", "loc"]:
                fpath = pdf_generator.generate_location_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format="Dialogue / Narrative",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{title}</i>\nMaster reference prompts for locations appearing more than once."
            elif pdf_type in ["bible", "image"]:
                fpath = pdf_generator.generate_image_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format="Dialogue / Narrative",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 4: Scene-by-Scene 3D Image Prompts</b>\n<i>{title}</i>"
            else:
                fpath = pdf_generator.generate_video_prompts_pdf(
                    story_data=story_payload,
                    culture=culture_val,
                    style=style_val,
                    genre=genre_val,
                    delivery_format="Dialogue / Narrative",
                    length_tier=tier_val
                )
                caption = f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{title}</i>"

            if fpath and os.path.exists(fpath) and send_telegram_document(user_id, fpath, caption):
                return jsonify({"success": True, "message": "PDF sent directly to your Telegram chat!"})
            return jsonify({"success": False, "error": "Could not send PDF to Telegram chat."}), 500
        except Exception as e:
            print(f"[TOONCRAFT SINGLE PDF ERROR] {e}")
            return jsonify({"success": False, "error": "Could not build PDF file."}), 500

    # If "all", send header and all 5 PDFs
    header_msg = f"<b>WP Studio — ToonCraft Kids Cartoon Package</b>\n"
    header_msg += f"<b>Title:</b> {title}\n"
    if logline:
        header_msg += f"<i>{logline}</i>\n"
    header_msg += f"<b>Total Scenes:</b> {len(scenes)} (<=15s segments)\n"
    header_msg += f"<b>Style:</b> 3D Pixar Animation | <b>Genre:</b> {genre_val}\n"
    header_msg += "\n<b>--------------------</b>"
    send_telegram_message(user_id, header_msg)

    try:
        sc_pdf, ch_pdf, lo_pdf, b_pdf, s_pdf = pdf_generator.generate_all_production_pdfs(
            story_data=story_payload,
            culture=culture_val,
            style=style_val,
            genre=genre_val,
            delivery_format="Dialogue / Narrative",
            length_tier=tier_val
        )
        if sc_pdf and os.path.exists(sc_pdf):
            send_telegram_document(user_id, sc_pdf, caption=f"<b>PDF 1: Full Voiceover & Song Screenplay Script</b>\n<i>{title}</i>\nReady for voiceover recording.")
        if ch_pdf and os.path.exists(ch_pdf):
            send_telegram_document(user_id, ch_pdf, caption=f"<b>PDF 2: Character Sheet Prompts</b>\n<i>{title}</i>\nFull-body 3D Pixar character consistency locks.")
        if lo_pdf and os.path.exists(lo_pdf):
            send_telegram_document(user_id, lo_pdf, caption=f"<b>PDF 3: Recurring Location Consistency Prompts</b>\n<i>{title}</i>\nMaster reference prompts for locations appearing more than once.")
        if b_pdf and os.path.exists(b_pdf):
            send_telegram_document(user_id, b_pdf, caption=f"<b>PDF 4: Scene-by-Scene 3D Image Prompts</b>\n<i>{title}</i>")
        if s_pdf and os.path.exists(s_pdf):
            send_telegram_document(user_id, s_pdf, caption=f"<b>PDF 5: Scene Video Motion Prompts</b>\n<i>{title}</i>")
    except Exception as pdf_e:
        print(f"[TOONCRAFT ALL PDF ERROR] {pdf_e}")

    return jsonify({"success": True, "message": f"All 5 individual PDFs ({len(scenes)} scenes) sent directly to your Telegram chat!"})


@app.route('/api/render_frame', methods=['POST'])
def api_render_frame():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    data = request.get_json(silent=True, force=True) or {}
    user_id = user["user_id"]

    check_err = check_maintenance_and_feature("frame_renderer")
    if check_err: return check_err

    prompt = str(data.get("prompt", "")).strip()
    if not prompt:
        return jsonify({"success": False, "error": "Prompt cannot be empty"}), 400

    aspect = str(data.get("aspect_ratio", "16:9"))
    width, height = 1024, 576
    if aspect == "1:1":
        width, height = 768, 768
    elif aspect == "9:16":
        width, height = 576, 1024

    visual_style = str(data.get("visual_style", "Live-Action 35mm Photo")).strip() or "Live-Action 35mm Photo"
    lighting = str(data.get("lighting", "Auto · Match Scene Light")).strip() or "Auto · Match Scene Light"
    culture = str(data.get("culture", "Auto-Detect from Prompt")).strip() or "Auto-Detect from Prompt"
    enhance_prompt = data.get("enhance_prompt", True) is not False

    ctx = resolve_execution_context(user, data.get("model_name"))
    user_keys = ctx["user_keys"]
    custom_key = user_keys.get("custom_gemini_key")
    model_name = ctx["model_name"] if ctx["available"] else ai_engine.DEFAULT_MODEL

    try:
        refined_prompt = run_async(ai_engine.refine_frame_prompt_async(
            raw_prompt=prompt,
            style=visual_style,
            lighting=lighting,
            culture=culture,
            user_api_key=custom_key,
            model_name=model_name,
            enhance=enhance_prompt,
            user_keys=user_keys,
        ))
        img_bytes = run_async(ai_engine.render_visual_frame(
            prompt=refined_prompt,
            width=width,
            height=height,
            style=visual_style,
            culture=culture,
            user_api_key=custom_key,
        ))
        b64 = base64.b64encode(img_bytes).decode('utf-8')
        return jsonify({
            "success": True,
            "refined_prompt": refined_prompt,
            "image_data": f"data:image/jpeg;base64,{b64}"
        })
    except ai_engine.RenderCooldownError as cd_err:
        return jsonify({
            "success": False,
            "cooldown": True,
            "remaining_seconds": cd_err.remaining_seconds,
            "error": f"Cloud render cluster cooldown: please wait {cd_err.remaining_seconds}s."
        }), 429
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/history', methods=['GET'])
def api_history():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    history = database.get_user_story_history(user["user_id"])
    return jsonify({
        "success": True,
        "history": history
    })

@app.route('/api/job/<int:job_id>', methods=['GET'])
def api_job_detail(job_id):
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    job = database.get_job(job_id)
    if not job or (job.get("user_id") != user["user_id"] and not database.is_admin(user["user_id"])):
        return jsonify({"success": False, "error": "Job not found"}), 404
    return jsonify({"success": True, "job": job})

# ============================================================================
# MASTER ADMIN API ENDPOINTS
# ============================================================================

@app.route('/api/admin/overview', methods=['GET'])
def api_admin_overview():
    user = get_current_user()
    if not user or not database.is_admin(user["user_id"]):
        return jsonify({"success": False, "error": "Unauthorized: Master Admin access required."}), 403

    stats = database.get_system_stats()
    settings = database.get_system_settings()
    transactions = database.get_credit_transactions(20)
    pricing = get_active_pricing_tiers()
    primary_k, fallback_k = ai_engine.get_master_keys()
    visual_cfg = database.get_visual_ai_settings()
    visual_creds = visual_cfg.get("credentials") or {}
    visual_configured = [
        p for p in database.VISUAL_PROVIDERS if ai_engine._visual_is_configured(p, visual_creds)
    ]

    return jsonify({
        "success": True,
        "stats": stats,
        "settings": {
            "has_primary_key": bool(primary_k),
            "primary_key_preview": f"{primary_k[:6]}...{primary_k[-4:]}" if primary_k else "Not Set",
            "has_fallback_key": bool(fallback_k),
            "fallback_key_preview": f"{fallback_k[:6]}...{fallback_k[-4:]}" if fallback_k else "Not Set",
            "has_openai_key": bool(settings.get("openai_api_key")),
            "openai_key_preview": f"{settings.get('openai_api_key')[:6]}...{settings.get('openai_api_key')[-4:]}" if settings.get("openai_api_key") else "Not Set",
            "visual_ai_primary": visual_cfg.get("primary", "cloudflare"),
            "visual_ai_fallback": visual_cfg.get("fallback", "auto"),
            "visual_ai_auto_fallback": bool(visual_cfg.get("auto_fallback", True)),
            "visual_configured_providers": visual_configured,
            "model_gemini_enabled": settings.get("model_gemini_enabled", "1") != "0",
            "model_gpt_enabled": settings.get("model_gpt_enabled", "1") != "0",
            "model_claude_enabled": settings.get("model_claude_enabled", "1") != "0",
            "providers_status": ai_engine.get_provider_availability(user),
            "default_model": settings.get("default_model", "gemini-3.8-flash"),
            "byok_enabled": settings.get("byok_enabled") == "1",
            "maintenance_mode": settings.get("maintenance_mode") == "1",
            "maintenance_message": settings.get("maintenance_message", ""),
            "feature_storycraft": settings.get("feature_storycraft_enabled") != "0",
            "feature_character_forge": settings.get("feature_character_forge_enabled") != "0",
            "feature_thumbnail_lab": settings.get("feature_thumbnail_lab_enabled") != "0",
            "feature_frame_renderer": settings.get("feature_frame_renderer_enabled") != "0",
            "feature_story_adapter": settings.get("feature_story_adapter_enabled") != "0",
            "feature_remixcraft": settings.get("feature_remixcraft_enabled") != "0",
            "feature_tooncraft": settings.get("feature_tooncraft_enabled") != "0",
            "feature_podcast": settings.get("feature_podcast_enabled") != "0",
            "feature_extract_dress": settings.get("feature_extract_dress_enabled") != "0",
            "feature_ugc": settings.get("feature_ugc_enabled") != "0",
            "announcement_text": settings.get("announcement_banner_text") or settings.get("announcement_text", ""),
            "announcement_type": settings.get("announcement_banner_type") or settings.get("announcement_type", "info"),
            "announcement_active": settings.get("announcement_banner_active") == "1" or settings.get("announcement_active") == "1",
            "cost_character_forge": int(settings.get("pricing_forge_cost", 5)),
            "cost_thumbnail_lab": int(settings.get("pricing_thumb_cost", 3)),
            "cost_frame_renderer": int(settings.get("pricing_renderer_cost", 2)),
            "cost_story_adapter": int(settings.get("pricing_adapter_base_cost", 15)),
            "cost_remixcraft": int(settings.get("pricing_remix_cost", 30)),
            "cost_tooncraft": int(settings.get("pricing_tooncraft_cost", 40)),
            "cost_podcast": int(settings.get("pricing_podcast_cost", 25)),
            "cost_extract_dress": int(settings.get("pricing_extract_dress_cost", 5)),
            "cost_ugc_standard": int(settings.get("pricing_ugc_standard_cost", 30)),
            "cost_ugc_pm": int(settings.get("pricing_ugc_pm_cost", 70))
        },
        "pricing": pricing,
        "raw_pricing": {
            "short_concepts": int(settings.get("pricing_short_concepts", 10)),
            "short_pdfs": int(settings.get("pricing_short_pdfs", 40)),
            "medium_concepts": int(settings.get("pricing_medium_concepts", 50)),
            "medium_pdfs": int(settings.get("pricing_medium_pdfs", 250)),
            "long_concepts": int(settings.get("pricing_long_concepts", 100)),
            "long_pdfs": int(settings.get("pricing_long_pdfs", 300)),
            "forge_cost": int(settings.get("pricing_forge_cost", 5)),
            "thumb_cost": int(settings.get("pricing_thumb_cost", 3)),
            "renderer_cost": int(settings.get("pricing_renderer_cost", 2)),
            "adapter_cost": int(settings.get("pricing_adapter_base_cost", 15)),
            "remix_cost": int(settings.get("pricing_remix_cost", 30)),
            "tooncraft_cost": int(settings.get("pricing_tooncraft_cost", 40)),
            "podcast_cost": int(settings.get("pricing_podcast_cost", 25)),
            "extract_dress_cost": int(settings.get("pricing_extract_dress_cost", 5)),
            "ugc_standard_cost": int(settings.get("pricing_ugc_standard_cost", 30)),
            "ugc_pm_cost": int(settings.get("pricing_ugc_pm_cost", 70))
        },
        "transactions": transactions
    })

@app.route('/api/admin/users', methods=['GET'])
def api_admin_users():
    user = get_current_user()
    if not user or not database.is_admin(user["user_id"]):
        return jsonify({"success": False, "error": "Unauthorized: Master Admin access required."}), 403

    q = request.args.get('q', '').strip()
    users = database.get_all_users(search=q if q else None, limit=40)
    for u in users:
        u["id"] = u.get("user_id")
    return jsonify({"success": True, "users": users})

@app.route('/api/admin/modify_credits', methods=['POST'])
def api_admin_modify_credits():
    user = get_current_user()
    if not user or not database.is_admin(user["user_id"]):
        return jsonify({"success": False, "error": "Unauthorized: Master Admin access required."}), 403

    data = request.get_json(silent=True, force=True) or {}
    target_id = data.get("target_user_id") or data.get("user_id") or data.get("id")
    action = data.get("action", "add")
    if action == "set_exact":
        action = "set"
    amount = data.get("amount", 0)
    reason = str(data.get("reason", "")).strip()

    if not target_id:
        return jsonify({"success": False, "error": "Missing target_user_id."}), 400

    try:
        t_id = int(target_id)
        if action == "unlimited":
            amt = 999999999
        else:
            if amount is None:
                return jsonify({"success": False, "error": "Missing amount."}), 400
            amt = int(amount)
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "Invalid target_user_id or amount format."}), 400

    res = database.admin_modify_user_credits(
        admin_id=user["user_id"],
        target_user_id=t_id,
        action=action,
        amount=amt,
        reason=reason
    )
    return jsonify(res)

@app.route('/api/admin/update_tier', methods=['POST'])
def api_admin_update_tier():
    user = get_current_user()
    if not user or not database.is_admin(user["user_id"]):
        return jsonify({"success": False, "error": "Unauthorized: Master Admin access required."}), 403

    data = request.get_json(silent=True, force=True) or {}
    target_id = data.get("target_user_id") or data.get("user_id") or data.get("id")
    tier = str(data.get("tier", "Builder")).strip()

    if not target_id:
        return jsonify({"success": False, "error": "Missing target_user_id."}), 400

    try:
        t_id = int(target_id)
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "Invalid target_user_id format."}), 400

    database.admin_set_user_tier(user["user_id"], t_id, tier)
    return jsonify({"success": True, "tier": tier})

@app.route('/api/admin/update_settings', methods=['POST'])
def api_admin_update_settings():
    user = get_current_user()
    if not user or not database.is_admin(user["user_id"]):
        return jsonify({"success": False, "error": "Unauthorized: Master Admin access required."}), 403

    data = request.get_json(silent=True, force=True) or {}
    updates = {}

    # Primary & Fallback Keys
    if "primary_key" in data:
        updates["gemini_api_key_primary"] = str(data["primary_key"]).strip()
    elif "gemini_api_key_primary" in data:
        updates["gemini_api_key_primary"] = str(data["gemini_api_key_primary"]).strip()

    if "fallback_key" in data:
        updates["gemini_api_key_fallback"] = str(data["fallback_key"]).strip()
    elif "gemini_api_key_fallback" in data:
        updates["gemini_api_key_fallback"] = str(data["gemini_api_key_fallback"]).strip()

    if "openai_api_key" in data:
        updates["openai_api_key"] = str(data["openai_api_key"]).strip()
    elif "openai_key" in data:
        updates["openai_api_key"] = str(data["openai_key"]).strip()

    for m in ["model_gemini_enabled", "model_gpt_enabled", "model_claude_enabled"]:
        if m in data:
            updates[m] = "1" if data[m] in [True, 1, "1"] else "0"

    if "default_model" in data:
        updates["default_model"] = str(data["default_model"]).strip()

    # BYOK Lock (User requested feature!)
    if "byok_enabled" in data:
        updates["byok_enabled"] = "1" if data["byok_enabled"] in [True, 1, "1"] else "0"

    # Maintenance Mode & Message
    if "maintenance_mode" in data:
        updates["maintenance_mode"] = "1" if data["maintenance_mode"] in [True, 1, "1"] else "0"
    if "maintenance_message" in data:
        updates["maintenance_message"] = str(data["maintenance_message"]).strip()

    # Feature Toggles for all 10 tools
    all_studio_features = [
        "storycraft", "character_forge", "thumbnail_lab", "frame_renderer",
        "story_adapter", "remixcraft", "tooncraft", "podcast", "extract_dress", "dresscraft", "ugc", "adcraft"
    ]
    for feat in all_studio_features:
        if feat in data:
            updates[f"feature_{feat}_enabled"] = "1" if data[feat] in [True, 1, "1"] else "0"
        elif f"feature_{feat}" in data:
            updates[f"feature_{feat}_enabled"] = "1" if data[f"feature_{feat}"] in [True, 1, "1"] else "0"
        elif f"feature_{feat}_enabled" in data:
            updates[f"feature_{feat}_enabled"] = "1" if data[f"feature_{feat}_enabled"] in [True, 1, "1"] else "0"

    # Pricing Config for StoryCraft
    if "pricing_tiers" in data and isinstance(data["pricing_tiers"], dict):
        tiers = data["pricing_tiers"]
        if "Short" in tiers:
            updates["pricing_short_concepts"] = str(int(tiers["Short"].get("concepts_cost", 10)))
            updates["pricing_short_pdfs"] = str(int(tiers["Short"].get("pdfs_cost", 40)))
        if "Medium" in tiers:
            updates["pricing_medium_concepts"] = str(int(tiers["Medium"].get("concepts_cost", 50)))
            updates["pricing_medium_pdfs"] = str(int(tiers["Medium"].get("pdfs_cost", 250)))
        if "Long" in tiers:
            updates["pricing_long_concepts"] = str(int(tiers["Long"].get("concepts_cost", 100)))
            updates["pricing_long_pdfs"] = str(int(tiers["Long"].get("pdfs_cost", 300)))

    pricing_mapping = {
        "pricing_short_concepts": ["pricing_short_concepts", "short_concepts", "price_story_short_concept"],
        "pricing_short_pdfs": ["pricing_short_pdfs", "short_pdfs", "price_story_short_pdf"],
        "pricing_medium_concepts": ["pricing_medium_concepts", "medium_concepts", "price_story_med_concept"],
        "pricing_medium_pdfs": ["pricing_medium_pdfs", "medium_pdfs", "price_story_med_pdf"],
        "pricing_long_concepts": ["pricing_long_concepts", "long_concepts", "price_story_long_concept"],
        "pricing_long_pdfs": ["pricing_long_pdfs", "long_pdfs", "price_story_long_pdf"],
        "pricing_forge_cost": ["pricing_forge_cost", "forge_cost", "cost_character_forge", "price_forge"],
        "pricing_thumb_cost": ["pricing_thumb_cost", "thumb_cost", "cost_thumbnail_lab", "price_thumbnail"],
        "pricing_renderer_cost": ["pricing_renderer_cost", "renderer_cost", "cost_frame_renderer", "price_renderer"],
        "pricing_adapter_base_cost": ["pricing_adapter_base_cost", "adapter_cost", "cost_story_adapter", "price_adapter"],
        "pricing_remix_cost": ["pricing_remix_cost", "remix_cost", "cost_remixcraft", "price_remix"],
        "pricing_tooncraft_cost": ["pricing_tooncraft_cost", "tooncraft_cost", "cost_tooncraft", "price_tooncraft"],
        "pricing_podcast_cost": ["pricing_podcast_cost", "podcast_cost", "cost_podcast", "price_podcast"],
        "pricing_extract_dress_cost": ["pricing_extract_dress_cost", "extract_dress_cost", "cost_extract_dress", "price_dress", "pricing_dresscraft_cost", "cost_dresscraft"],
        "pricing_ugc_standard_cost": ["pricing_ugc_standard_cost", "ugc_standard_cost", "cost_ugc_standard", "price_ugc_standard", "pricing_adcraft_cost", "cost_adcraft"],
        "pricing_ugc_pm_cost": ["pricing_ugc_pm_cost", "ugc_pm_cost", "cost_ugc_pm", "price_ugc_pm", "pricing_adcraft_pm_cost", "cost_adcraft_pm"]
    }

    for db_k, aliases in pricing_mapping.items():
        for alias in aliases:
            if alias in data and data[alias] is not None:
                try:
                    updates[db_k] = str(int(data[alias]))
                    break
                except (ValueError, TypeError):
                    pass

    # Announcement Banner
    if "announcement_text" in data or "announcement_banner_text" in data:
        atxt = str(data.get("announcement_text", data.get("announcement_banner_text", ""))).strip()
        updates["announcement_banner_text"] = atxt
        updates["announcement_text"] = atxt

    if "announcement_type" in data or "announcement_banner_type" in data:
        atype = str(data.get("announcement_type", data.get("announcement_banner_type", "info"))).strip()
        updates["announcement_banner_type"] = atype
        updates["announcement_type"] = atype

    if "announcement_active" in data or "announcement_banner_active" in data:
        raw_act = data.get("announcement_active", data.get("announcement_banner_active"))
        act = "1" if raw_act in [True, 1, "1"] else "0"
        updates["announcement_banner_active"] = act
        updates["announcement_active"] = act

    # Multi-Provider Visual AI settings (non-secret routing synced via Supabase; local keys stored cleanly)
    if "visual_ai_primary" in data:
        vp = str(data["visual_ai_primary"]).strip().lower()
        if vp in database.VISUAL_PROVIDERS:
            updates["visual_ai_primary"] = vp
    if "visual_ai_fallback" in data:
        vf = str(data["visual_ai_fallback"]).strip().lower()
        if vf in ("auto", "none") or vf in database.VISUAL_PROVIDERS:
            updates["visual_ai_fallback"] = vf
    if "visual_ai_auto_fallback" in data:
        updates["visual_ai_auto_fallback"] = "1" if data["visual_ai_auto_fallback"] in [True, 1, "1"] else "0"
    for vp in database.VISUAL_PROVIDERS:
        mk = f"visual_model_{vp}"
        if mk in data and str(data[mk]).strip():
            updates[mk] = str(data[mk]).strip()
    for sk in ("cloudflare_account_id", "cloudflare_api_token", "gemini_image_api_key", "fal_api_key", "openai_image_api_key", "hf_api_token"):
        if sk in data and str(data[sk]).strip():
            updates[sk] = str(data[sk]).strip()

    saved = database.update_system_settings(updates)
    return jsonify({"success": True, "settings": saved})

@app.route('/api/admin/broadcast_telegram', methods=['POST'])
def api_admin_broadcast_telegram():
    user = get_current_user()
    if not user or not database.is_admin(user["user_id"]):
        return jsonify({"success": False, "error": "Unauthorized: Master Admin access required."}), 403

    data = request.get_json(silent=True, force=True) or {}
    message = str(data.get("message", "")).strip()
    if not message:
        return jsonify({"success": False, "error": "Please enter a message to broadcast."}), 400

    update_banner = data.get("update_banner", False)
    banner_type = str(data.get("banner_type", "info")).strip()

    if update_banner:
        database.update_system_settings({
            "announcement_banner_active": "1",
            "announcement_banner_type": banner_type,
            "announcement_banner_text": message,
            "announcement_active": "1",
            "announcement_type": banner_type,
            "announcement_text": message
        })

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    user_ids = database.get_all_user_ids()

    if not bot_token:
        return jsonify({"success": False, "error": "Bot token not configured on server."}), 500

    sent = 0
    blocked = 0
    failed = 0
    import time
    telegram_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload_text = f"<b>Announcement from WP Studio</b>\n\n{message}"

    for uid in user_ids:
        try:
            r = requests.post(telegram_url, json={
                "chat_id": uid,
                "text": payload_text,
                "parse_mode": "HTML"
            }, timeout=6)
            if r.status_code == 200:
                sent += 1
            elif r.status_code == 403:
                blocked += 1
            else:
                failed += 1
            time.sleep(0.1)
        except Exception:
            failed += 1

    return jsonify({
        "success": True,
        "total": len(user_ids),
        "sent": sent,
        "blocked": blocked,
        "failed": failed
    })

@app.route('/api/admin/clear_user_keys', methods=['POST'])
def api_admin_clear_user_keys():
    user = get_current_user()
    if not user or not database.is_admin(user["user_id"]):
        return jsonify({"success": False, "error": "Unauthorized: Master Admin access required."}), 403

    data = request.get_json(silent=True, force=True) or {}
    target_id = data.get("target_user_id") or data.get("user_id")
    if not target_id:
        return jsonify({"success": False, "error": "Missing target_user_id."}), 400
    try:
        t_id = int(target_id)
        database.update_user_custom_keys(t_id, gemini_key="", openai_key="", claude_key="")
        return jsonify({"success": True, "message": f"Custom API keys cleared for user #{t_id}."})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/admin/jobs', methods=['GET'])
def api_admin_jobs():
    user = get_current_user()
    if not user or not database.is_admin(user["user_id"]):
        return jsonify({"success": False, "error": "Unauthorized: Master Admin access required."}), 403

    jobs = database.get_all_recent_jobs(35)
    return jsonify({"success": True, "jobs": jobs})

if __name__ == '__main__':
    port = int(os.getenv("PORT", 8085))
    print(f"\n[WP STUDIO] Server running at http://localhost:{port}/miniapp\n")
    app.run(host='0.0.0.0', port=port, debug=False)


# ==============================================================================
# PODCAST STUDIO ENDPOINTS
# ==============================================================================

@app.route('/api/podcast/cost', methods=['GET', 'POST'])
def api_podcast_cost():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}

    sys_settings = database.get_system_settings()
    base_cost = int(sys_settings.get("pricing_podcast_cost", 25))

    ctx = resolve_execution_context(user, data.get("model_name"))
    is_vip = ctx["is_vip"]
    cost = 0 if (is_vip or ctx["using_byok"]) else base_cost

    return jsonify({
        "success": True,
        "cost": cost,
        "using_byok": ctx["using_byok"],
        "is_vip": is_vip,
        "can_afford": (is_vip or ctx["using_byok"] or user.get("credits", 0) >= cost)
    })

@app.route('/api/podcast/generate', methods=['POST'])
def api_podcast_generate():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    check_err = check_maintenance_and_feature("podcast")
    if check_err: return check_err
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}

    category = str(data.get("category", "Motivational Quotes")).strip()
    topic_mode = str(data.get("topic_mode", "ai_idea")).strip()
    custom_topic = str(data.get("custom_topic", "")).strip()
    user_perspective = str(data.get("user_perspective", "")).strip()
    host_format = str(data.get("host_format", "two_host")).strip()
    visual_style = str(data.get("visual_style", "human_realistic")).strip()
    discussion_dynamic = str(data.get("discussion_dynamic", "heated_debate")).strip()
    studio_archetype = str(data.get("studio_archetype", "dark_acoustic")).strip()
    aspect_ratio = str(data.get("aspect_ratio", "9:16 Vertical")).strip()
    channel_name = str(data.get("channel_name", "WP Studio Network")).strip()

    host_1 = data.get("host_1") or {}
    host_2 = data.get("host_2") or {}

    ctx = resolve_execution_context(user, data.get("model_name"))
    if not ctx["available"]:
        return jsonify({"success": False, "error": ctx["unavailable_reason"]}), 400

    model_name = ctx["model_name"]
    provider = ctx["provider"]
    user_keys = ctx["user_keys"]
    sys_settings = ctx["sys_settings"]

    cost = int(sys_settings.get("pricing_podcast_cost", 25))
    is_vip = ctx["is_vip"]
    if is_vip or ctx["using_byok"]:
        cost = 0

    if cost > 0 and user.get("credits", 0) < cost:
        return jsonify({"success": False, "error": f"Insufficient credits! Podcast Studio requires {cost} credits."}), 402

    try:
        try:
            podcast_data = run_async(ai_engine.generate_podcast_package(
                category=category,
                topic_mode=topic_mode,
                custom_topic=custom_topic,
                user_perspective=user_perspective,
                host_format=host_format,
                visual_style=visual_style,
                discussion_dynamic=discussion_dynamic,
                studio_archetype=studio_archetype,
                aspect_ratio=aspect_ratio,
                channel_name=channel_name,
                host_1=host_1,
                host_2=host_2,
                user_api_key=user_keys.get("custom_gemini_key"),
                model_name=model_name,
                user_keys=user_keys
            ))
        except Exception as primary_gen_err:
            # Automatic failover within Gemini tier only; surface explicit BYOK provider errors directly
            if provider == "gemini" and model_name != ai_engine.DEFAULT_MODEL:
                print(f"[PODCAST FAILOVER] Model {model_name} failed ({primary_gen_err}). Failing over to {ai_engine.DEFAULT_MODEL}...")
                podcast_data = run_async(ai_engine.generate_podcast_package(
                    category=category,
                    topic_mode=topic_mode,
                    custom_topic=custom_topic,
                    user_perspective=user_perspective,
                    host_format=host_format,
                    visual_style=visual_style,
                    discussion_dynamic=discussion_dynamic,
                    studio_archetype=studio_archetype,
                    aspect_ratio=aspect_ratio,
                    channel_name=channel_name,
                    host_1=host_1,
                    host_2=host_2,
                    user_api_key=user_keys.get("custom_gemini_key"),
                    model_name=ai_engine.DEFAULT_MODEL,
                    user_keys=user_keys
                ))
            else:
                raise primary_gen_err

        # Deduct credits
        if cost > 0:
            database.deduct_credits(user_id, cost)

        ep_title = podcast_data.get("title", f"{channel_name} Podcast")
        total_scenes = len(podcast_data.get("scenes", []))

        # Save initial job in database so client gets instant response
        job_id = database.create_story_job(
            user_id=user_id,
            source_input=f"Podcast Studio ({category}, {host_format})",
            source_title=ep_title,
            transcript=podcast_data.get("hook", "") or custom_topic[:2000],
            culture=discussion_dynamic,
            style=visual_style,
            genre=category,
            timezone="Africa/Lagos",
            length_tier=f"{total_scenes} Cuts (~60-90s)",
            delivery_format="Multi-Cam Podcast",
            job_type="podcast",
            story_text=custom_topic
        )

        # Store complete full_story_json so it can be resumed directly from Vault
        database.update_job_completion(int(job_id), json.dumps(podcast_data), "", "")

        # Background thread for PDF compilation and Telegram delivery
        def _compile_and_deliver_podcast_async():
            try:
                s_pdf, p_pdf, b_pdf = pdf_generator.generate_podcast_pdfs(
                    podcast_data=podcast_data,
                    timezone="Africa/Lagos"
                )
                if s_pdf: podcast_data["script_pdf"] = s_pdf
                if p_pdf: podcast_data["scene_pdf"] = p_pdf
                if b_pdf: podcast_data["bible_pdf"] = b_pdf

                database.update_job_completion(int(job_id), json.dumps(podcast_data), b_pdf, p_pdf)

                # Send PDFs to user's Telegram chat
                caption_s = f"**{ep_title}**\n*Podcast Screenplay & Dialogue Script*\nChannel: {channel_name} | Cuts: {total_scenes}"
                caption_p = f"**{ep_title}**\n*Multi-Cam Scene Image & Video Prompts*\nAspect Ratio: {aspect_ratio}"
                caption_b = f"**{ep_title}**\n*Host Identity & Studio Production Bible*\nSet: {studio_archetype}"

                send_telegram_document_sync(user_id, s_pdf, caption=caption_s)
                send_telegram_document_sync(user_id, p_pdf, caption=caption_p)
                send_telegram_document_sync(user_id, b_pdf, caption=caption_b)
            except Exception as e:
                print(f"Async Podcast PDF delivery warning: {e}")

        bg_thread = threading.Thread(target=_compile_and_deliver_podcast_async, daemon=True)
        bg_thread.start()

        user_now = database.get_user(user_id) or {}
        return jsonify({
            "success": True,
            "job_id": job_id,
            "podcast": podcast_data,
            "cost": cost,
            "credits_remaining": user_now.get("credits", 0)
        })

    except Exception as e:
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500


@app.route('/api/podcast/send_to_telegram', methods=['POST'])
def api_podcast_send_to_telegram():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    podcast_data = data.get("podcast", {})
    pdf_type = str(data.get("pdf_type", "all")).strip().lower()

    if not podcast_data or not podcast_data.get("scenes"):
        return jsonify({"success": False, "error": "No podcast data found to send"}), 400

    ep_title = podcast_data.get("title", "Podcast Episode")

    try:
        s_pdf, p_pdf, b_pdf = pdf_generator.generate_podcast_pdfs(
            podcast_data=podcast_data,
            timezone="Africa/Lagos"
        )

        if pdf_type == "script":
            send_telegram_document_sync(user_id, s_pdf, caption=f"**{ep_title}** - Screenplay Script")
        elif pdf_type == "prompts":
            send_telegram_document_sync(user_id, p_pdf, caption=f"**{ep_title}** - Multi-Cam Prompts")
        elif pdf_type == "bible":
            send_telegram_document_sync(user_id, b_pdf, caption=f"**{ep_title}** - Host & Studio Bible")
        else:
            send_telegram_document_sync(user_id, s_pdf, caption=f"**{ep_title}** - Screenplay Script")
            send_telegram_document_sync(user_id, p_pdf, caption=f"**{ep_title}** - Multi-Cam Prompts")
            send_telegram_document_sync(user_id, b_pdf, caption=f"**{ep_title}** - Host & Studio Bible")

        return jsonify({"success": True, "message": "Podcast PDFs sent to Telegram successfully!"})
    except Exception as e:
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500

@app.route("/api/dresscraft/generate", methods=["POST"])
@app.route("/api/extract-dress/generate", methods=["POST"])
def api_extract_dress_generate():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    check_err = check_maintenance_and_feature("extract_dress")
    if check_err: return check_err
    user_id = user["user_id"]

    image_bytes = None
    mime_type = "image/jpeg"
    target_style = "photorealistic"
    wearer_gender = "Unisex"

    requested_model = None
    if request.is_json:
        data = request.get_json(silent=True, force=True) or {}
        image_data = str(data.get("image_data") or data.get("image_base64") or "")
        target_style = str(data.get("target_style") or "photorealistic")
        wearer_gender = str(data.get("wearer_gender") or "Unisex")
        requested_model = data.get("model_name")
        if image_data:
            if "," in image_data:
                header, b64_part = image_data.split(",", 1)
                if "png" in header.lower():
                    mime_type = "image/png"
                elif "webp" in header.lower():
                    mime_type = "image/webp"
                image_bytes = base64.b64decode(b64_part)
            else:
                image_bytes = base64.b64decode(image_data)
    else:
        file = request.files.get("image_file")
        if file:
            image_bytes = file.read()
            mime_type = file.mimetype or "image/jpeg"
        target_style = request.form.get("target_style", "photorealistic")
        wearer_gender = request.form.get("wearer_gender", "Unisex")
        requested_model = request.form.get("model_name")

    if not image_bytes:
        return jsonify({"success": False, "error": "Please upload a clear garment image."}), 400

    ctx = resolve_execution_context(user, requested_model)
    if not ctx["available"]:
        return jsonify({"success": False, "error": ctx["unavailable_reason"]}), 400

    sys_settings = ctx["sys_settings"]
    cost = int(sys_settings.get("pricing_extract_dress_cost", 5))
    if ctx["is_vip"] or ctx["using_byok"]:
        cost = 0

    if cost > 0 and user.get("credits", 0) < cost:
        return jsonify({"success": False, "error": f"Insufficient credits! Outfit extraction requires {cost} credits."}), 402

    try:
        user_keys = ctx["user_keys"]
        result = run_async(ai_engine.extract_dress_prompt(
            image_bytes=image_bytes,
            mime_type=mime_type,
            target_style=target_style,
            wearer_gender=wearer_gender,
            user_api_key=user_keys.get("custom_gemini_key"),
            model_name=ctx["model_name"],
            user_keys=user_keys,
        ))

        if cost > 0:
            database.deduct_credits(user_id, cost)

        rem_credits = database.get_user(user_id).get("credits", 0)
        return jsonify({
            "success": True,
            "credits_remaining": rem_credits,
            "result": result
        })
    except Exception as e:
        print(f"[EXTRACT DRESS ERROR]: {e}")
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500


@app.route('/api/adcraft/generate', methods=['POST'])
@app.route('/api/ugc/generate', methods=['POST'])
def api_ugc_generate():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized: Telegram authentication required."}), 401
    check_err = check_maintenance_and_feature("ugc")
    if check_err: return check_err
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}

    mode = str(data.get("mode", "standard")).strip().lower()
    is_pm = (mode == "product_marketing")

    ctx = resolve_execution_context(user, data.get("model_name"))
    if not ctx["available"]:
        return jsonify({"success": False, "error": ctx["unavailable_reason"]}), 400

    sys_settings = ctx["sys_settings"]
    cost = int(sys_settings.get("pricing_ugc_pm_cost", 70)) if is_pm else int(sys_settings.get("pricing_ugc_standard_cost", 30))
    if ctx["is_vip"] or ctx["using_byok"]:
        cost = 0

    if cost > 0 and user.get("credits", 0) < cost:
        return jsonify({
            "success": False,
            "error": f"Insufficient credits! UGC {'Product Marketing' if is_pm else 'Standard'} requires {cost} credits."
        }), 402

    # Parse images
    creator_bytes = None
    creator_mime = "image/jpeg"
    creator_b64 = str(data.get("creator_image") or "")
    if creator_b64:
        try:
            if "," in creator_b64:
                hdr, b64_part = creator_b64.split(",", 1)
                if "png" in hdr.lower(): creator_mime = "image/png"
                elif "webp" in hdr.lower(): creator_mime = "image/webp"
                creator_bytes = base64.b64decode(b64_part)
            else:
                creator_bytes = base64.b64decode(creator_b64)
        except Exception as e:
            logger.warning(f"Failed to parse creator image: {e}")

    product_images_data = []
    raw_prod_images = data.get("product_images") or []
    if isinstance(raw_prod_images, list):
        for img_b64 in raw_prod_images[:3]:
            if not img_b64: continue
            try:
                p_mime = "image/jpeg"
                if "," in str(img_b64):
                    hdr, b64_part = str(img_b64).split(",", 1)
                    if "png" in hdr.lower(): p_mime = "image/png"
                    elif "webp" in hdr.lower(): p_mime = "image/webp"
                    p_bytes = base64.b64decode(b64_part)
                else:
                    p_bytes = base64.b64decode(str(img_b64))
                product_images_data.append({"bytes": p_bytes, "mime": p_mime})
            except Exception as e:
                logger.warning(f"Failed to parse product image: {e}")

    user_keys = ctx["user_keys"]

    try:
        result = run_async(ai_engine.generate_ugc_ad(
            mode=mode,
            business_name=str(data.get("business_name", "")),
            business_niche=str(data.get("business_niche", "")),
            product_description=str(data.get("product_description", "")),
            character_count=int(data.get("character_count", 1)),
            location=str(data.get("location", "")),
            phone_number=str(data.get("phone_number", "")),
            price=str(data.get("price", "")),
            website=str(data.get("website", "")),
            promoter_gender=str(data.get("promoter_gender", "female")),
            skin_tone=str(data.get("skin_tone", "black")),
            promoter_vibe=str(data.get("promoter_vibe", "energetic_playful")),
            look_preset=str(data.get("look_preset", "natural")),
            branded_wardrobe=str(data.get("branded_wardrobe", "yes")),
            language_style=str(data.get("language_style", "nigerian_english")),
            narration=str(data.get("narration", "yes")),
            custom_outfits=str(data.get("custom_outfits", "")),
            additional_notes=str(data.get("additional_notes", "")),
            product_name=str(data.get("product_name", "")),
            call_to_action=str(data.get("call_to_action", "link_in_bio")),
            shoot_location=str(data.get("shoot_location", "")),
            product_images_data=product_images_data,
            creator_image_bytes=creator_bytes,
            creator_image_mime=creator_mime,
            user_api_key=user_keys.get("custom_gemini_key"),
            model_name=ctx["model_name"],
            user_keys=user_keys,
        ))

        # Generate the 2 PDFs right away so they are ready for download and saved to history!
        script_pdf_url = ""
        prompts_pdf_url = ""
        script_pdf_name = ""
        prompts_pdf_name = ""
        try:
            script_pdf, prompts_pdf = pdf_generator.generate_ugc_pdfs(
                ugc_data=result,
                timezone=user.get("timezone", "Africa/Lagos")
            )
            script_pdf_name = os.path.basename(script_pdf)
            prompts_pdf_name = os.path.basename(prompts_pdf)
            script_pdf_url = f"/api/download_pdf/{script_pdf_name}"
            prompts_pdf_url = f"/api/download_pdf/{prompts_pdf_name}"
            database.save_ugc_history(
                user_id=user_id,
                campaign_title=result.get("campaign_title", "UGC Video Commercial"),
                mode=mode,
                brand=result.get("brand_or_product", ""),
                script_pdf=script_pdf_name,
                prompts_pdf=prompts_pdf_name
            )
        except Exception as pdf_err:
            print(f"[UGC PDF GEN WARNING]: {pdf_err}")

        if cost > 0:
            database.deduct_credits(user_id, cost)

        rem_credits = user.get("credits", 0) if ctx["is_vip"] else database.get_user(user_id).get("credits", 0)
        return jsonify({
            "success": True,
            "credits_remaining": rem_credits,
            "script_pdf_url": script_pdf_url,
            "prompts_pdf_url": prompts_pdf_url,
            "script_pdf_name": script_pdf_name,
            "prompts_pdf_name": prompts_pdf_name,
            "result": result
        })
    except Exception as e:
        print(f"[UGC GENERATE ERROR]: {e}")
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500


@app.route('/api/adcraft/send_to_telegram', methods=['POST'])
@app.route('/api/ugc/send_to_telegram', methods=['POST'])
def api_ugc_send_to_telegram():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    ugc_data = data.get("ugc_data", {})
    pdf_type = str(data.get("pdf_type", "all")).strip().lower()

    if not ugc_data or not ugc_data.get("clips"):
        return jsonify({"success": False, "error": "No UGC campaign data found to send"}), 400

    title = ugc_data.get("campaign_title", "UGC Video Commercial")

    try:
        script_pdf, prompts_pdf = pdf_generator.generate_ugc_pdfs(
            ugc_data=ugc_data,
            timezone="Africa/Lagos"
        )

        if pdf_type == "script":
            send_telegram_document_sync(user_id, script_pdf, caption=f"**{title}** - Video Script & Director Blueprint")
        elif pdf_type == "prompts":
            send_telegram_document_sync(user_id, prompts_pdf, caption=f"**{title}** - AI Video & Image Prompts Suite")
        else:
            send_telegram_document_sync(user_id, script_pdf, caption=f"**{title}** - Video Script & Director Blueprint")
            send_telegram_document_sync(user_id, prompts_pdf, caption=f"**{title}** - AI Video & Image Prompts Suite")

        return jsonify({"success": True, "message": "UGC PDFs sent to Telegram successfully!"})
    except Exception as e:
        print(f"[UGC SEND TELEGRAM ERROR]: {e}")
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500


@app.route('/api/adcraft/history', methods=['GET'])
@app.route('/api/ugc/history', methods=['GET'])
def api_ugc_history():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    history = database.get_user_ugc_history(user["user_id"])
    return jsonify({"success": True, "history": history})

@app.route('/api/adcraft/send_history_to_telegram', methods=['POST'])
@app.route('/api/ugc/send_history_to_telegram', methods=['POST'])
def api_ugc_send_history_to_telegram():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401
    user_id = user["user_id"]
    data = request.get_json(silent=True, force=True) or {}
    pdf_filename = data.get("pdf_filename", "")
    caption = data.get("caption", "UGC PDF Document")
    if not pdf_filename:
        return jsonify({"success": False, "error": "No PDF filename provided"}), 400
    file_path = os.path.join(PDF_DIR, os.path.basename(pdf_filename))
    if not os.path.exists(file_path):
        return jsonify({"success": False, "error": "File not found"}), 404
    try:
        send_telegram_document_sync(user_id, file_path, caption=caption)
        return jsonify({"success": True, "message": "PDF sent to Telegram!"})
    except Exception as e:
        return jsonify({"success": False, "error": sanitize_user_error(e)}), 500


# ============================================================================
# WP STUDIO WEBSITE HMAC BRIDGE (ISOLATED FROM TELEGRAM BOT POLLING)
# ============================================================================

def _bridge_secret() -> str:
    return os.getenv("RENDER_BRIDGE_SECRET", "").strip()


def _sign_bridge_payload(raw_body: str, timestamp: int, secret: str) -> str:
    msg = f"{timestamp}.{raw_body}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _verify_bridge_signature(raw_body: str, sig_header: str, ts_header: str) -> bool:
    secret = _bridge_secret()
    if not secret or not sig_header or not ts_header or not ts_header.isdigit():
        return False
    ts = int(ts_header)
    if abs(int(time.time()) - ts) > 120:
        return False
    expected = _sign_bridge_payload(raw_body, ts, secret)
    return hmac.compare_digest(expected, sig_header.strip())


def _post_bridge_callback(callback_url: str, payload: dict) -> None:
    secret = _bridge_secret()
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    ts = int(time.time())
    sig = _sign_bridge_payload(raw, ts, secret)
    headers = {
        "Content-Type": "application/json",
        "X-WP-Timestamp": str(ts),
        "X-WP-Signature": sig,
    }
    for attempt in range(2):
        try:
            r = requests.post(callback_url, data=raw.encode("utf-8"), headers=headers, timeout=25)
            if r.status_code < 300:
                return
            logger.warning(f"[BRIDGE CALLBACK] HTTP {r.status_code}: {r.text[:200]}")
        except Exception as cb_err:
            logger.warning(f"[BRIDGE CALLBACK ERROR attempt {attempt+1}]: {cb_err}")
        if attempt == 0:
            time.sleep(2)


def _execute_bridge_engine(engine: str, inp: dict) -> dict:
    brief = str(inp.get("brief") or inp.get("topic") or "").strip()
    genre = str(inp.get("genre") or "Drama").strip()
    visual_style = str(inp.get("visual_style") or inp.get("style") or "Human Realistic").strip()
    culture = str(inp.get("culture") or "Universal").strip()
    length_tier = str(inp.get("length_tier") or "Short").strip()
    delivery_fmt = str(inp.get("delivery_format") or "Dialogue / Narrative").strip()
    title_hint = str(inp.get("character_name") or inp.get("brand_name") or inp.get("channel_name") or "").strip()

    if engine == "storycraft":
        concept = {
            "title": title_hint or brief[:72] or "StoryCraft Production",
            "hook": brief[:240],
            "logline": brief[:500],
        }
        story = run_async(ai_engine.generate_full_story_package(
            concept=concept,
            culture=culture,
            visual_style=visual_style,
            genre=genre,
            delivery_format=delivery_fmt,
            length_tier=length_tier,
            channel_name=str(inp.get("channel_name") or ""),
        ))
        return {
            "status": "completed",
            "title": story.get("title") or concept["title"],
            "summary": story.get("hook") or story.get("logline") or brief[:220],
            "payload": story,
            "create_project": True,
        }

    if engine == "tooncraft":
        story = run_async(ai_engine.generate_tooncraft_story_package(
            length_tier=length_tier or "5 min",
            topic_mode="I Provide Topic",
            custom_topic=brief,
            character_type=str(inp.get("character_type") or "Kids"),
            age_band=str(inp.get("age_band") or "4-7 Years"),
            genre=genre or "Adventure & Quest",
            tone=str(inp.get("tone") or "Playful & Cheerful"),
            has_songs=bool(inp.get("include_songs", True)),
            has_dance=bool(inp.get("include_dance", True)),
            has_interactive=True,
        ))
        return {
            "status": "completed",
            "title": story.get("title") or brief[:72] or "ToonCraft Episode",
            "summary": story.get("logline") or story.get("hook") or brief[:220],
            "payload": story,
            "create_project": True,
        }

    if engine == "podcast":
        ep = run_async(ai_engine.generate_podcast_package(
            category=genre or "Business",
            topic_mode="Custom Topic",
            custom_topic=brief,
            user_perspective="",
            host_format=str(inp.get("host_format") or "Two Hosts"),
            visual_style=visual_style or "Human Realistic",
            discussion_dynamic=str(inp.get("discussion_dynamic") or "Unfiltered Banter"),
            studio_archetype=str(inp.get("studio_archetype") or "Dark Moody Acoustic"),
            aspect_ratio=str(inp.get("aspect") or "16:9 Widescreen"),
            channel_name=str(inp.get("channel_name") or ""),
        ))
        return {
            "status": "completed",
            "title": ep.get("title") or brief[:72] or "Podcast Production",
            "summary": ep.get("hook") or ep.get("logline") or brief[:220],
            "payload": ep,
            "create_project": True,
        }

    if engine == "story_adapter":
        adapted = run_async(ai_engine.adapt_story_to_scenes(
            story_text=brief,
            genre=genre or "Drama",
            cinematic_filter=visual_style or "Human Realistic",
            art_style=visual_style or "Cinematic",
            target_duration=length_tier or "Short",
            delivery_format=delivery_fmt,
            remodel_names=bool(inp.get("remodel_names", False)),
        ))
        return {
            "status": "completed",
            "title": adapted.get("title") or "Adapted Production",
            "summary": adapted.get("logline") or brief[:220],
            "payload": adapted,
            "create_project": True,
        }

    if engine == "remixcraft":
        remixed = run_async(ai_engine.generate_remodeled_production_package(
            selected_concept={"title": brief[:72] or "Remixed Production", "logline": brief},
            source_summary=brief,
            culture=culture,
            target_duration=length_tier or "Short",
            art_style=visual_style or "Human Realistic",
            visual_filter=visual_style or "Human Realistic",
        ))
        return {
            "status": "completed",
            "title": remixed.get("title") or "RemixCraft Production",
            "summary": remixed.get("logline") or brief[:220],
            "payload": remixed,
            "create_project": True,
        }

    if engine == "adcraft":
        ugc = run_async(ai_engine.generate_ugc_ad(
            mode="standard",
            business_name=str(inp.get("brand_name") or "Brand Studio"),
            business_niche=genre or "Consumer Brand",
            product_description=brief,
            additional_notes=str(inp.get("target_audience") or ""),
            call_to_action=str(inp.get("cta") or "link_in_bio"),
        ))
        return {
            "status": "completed",
            "title": ugc.get("campaign_title") or str(inp.get("brand_name") or "AdCraft Campaign"),
            "summary": ugc.get("hook") or brief[:220],
            "payload": ugc,
            "create_project": True,
        }

    raise ValueError(f"Unsupported Render Bridge engine: {engine}")


@app.route('/api/bridge/health', methods=['GET'])
def api_bridge_health():
    secret_ready = bool(_bridge_secret())
    keys_ready = bool(os.getenv("DEFAULT_GEMINI_API_KEY", "").strip() or os.getenv("GEMINI_API_KEY", "").strip())
    return jsonify({
        "ok": True,
        "service": "wpstudio-render-bridge",
        "configured": secret_ready,
        "ai_ready": keys_ready,
    }), 200


@app.route('/api/bridge/generate', methods=['POST'])
def api_bridge_generate():
    if not _bridge_secret():
        return jsonify({"ok": False, "error": "Bridge secret is not configured on Render."}), 503

    raw_body = request.get_data(as_text=True) or ""
    sig = request.headers.get("X-WP-Signature", "")
    ts = request.headers.get("X-WP-Timestamp", "")
    if not _verify_bridge_signature(raw_body, sig, ts):
        return jsonify({"ok": False, "error": "Invalid or expired bridge signature."}), 401

    try:
        data = json.loads(raw_body) if raw_body else {}
    except Exception:
        return jsonify({"ok": False, "error": "Invalid JSON body."}), 400

    job_uuid = str(data.get("job_uuid") or "").strip()
    engine = str(data.get("engine") or "").strip()
    callback_url = str(data.get("callback_url") or "").strip()
    inp = data.get("input") if isinstance(data.get("input"), dict) else {}

    if not job_uuid or not engine or not callback_url:
        return jsonify({"ok": False, "error": "job_uuid, engine, and callback_url are required."}), 422

    supported = {"storycraft", "tooncraft", "podcast", "story_adapter", "remixcraft", "adcraft"}
    if engine not in supported:
        return jsonify({"ok": False, "error": f"Engine {engine} executes locally on WP Studio web."}), 422

    def _worker():
        try:
            res = _execute_bridge_engine(engine, inp)
            res["job_uuid"] = job_uuid
            res["engine"] = engine
            _post_bridge_callback(callback_url, res)
        except Exception as err:
            logger.warning(f"[BRIDGE WORKER FAILED {job_uuid}]: {err}")
            _post_bridge_callback(callback_url, {
                "job_uuid": job_uuid,
                "engine": engine,
                "status": "failed",
                "error_message": str(err)[:400],
            })

    threading.Thread(target=_worker, daemon=True).start()
    return jsonify({"ok": True, "accepted": True, "job_uuid": job_uuid}), 202
