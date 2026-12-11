import base64
import hashlib
import hmac
import json
import os
import secrets
import time

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import asyncio

import auth
import platforms
import recall_client
import web_api
import rtms_client
from pipeline import analyze, render_text, save_report

load_dotenv()

app = FastAPI()

# ---------------- Configuration ----------------
ZOOM_CLIENT_ID = os.getenv("ZOOM_CLIENT_ID")
ZOOM_CLIENT_SECRET = os.getenv("ZOOM_CLIENT_SECRET")
ZOOM_WEBHOOK_SECRET = os.getenv("ZOOM_WEBHOOK_SECRET")
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
ZOOM_REDIRECT_URI = f"{PUBLIC_BASE_URL}/auth/zoom/callback"

TOKENS_FILE = "zoom_tokens.json"  # git-ignored
MAX_WEBHOOK_AGE_SECONDS = 300

oauth_states = set()


# ---------------- Token storage ----------------
def load_tokens():
    try:
        with open(TOKENS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_tokens(tokens):
    tokens["saved_at"] = int(time.time())
    with open(TOKENS_FILE, "w", encoding="utf-8") as f:
        json.dump(tokens, f)
    try:
        os.chmod(TOKENS_FILE, 0o600)
    except OSError:
        pass


def _basic_auth_header():
    raw = f"{ZOOM_CLIENT_ID}:{ZOOM_CLIENT_SECRET}".encode()
    return {
        "Authorization": "Basic " + base64.b64encode(raw).decode(),
        "Content-Type": "application/x-www-form-urlencoded",
    }


async def get_access_token():
    """Return a valid access token, refreshing it when it has expired."""
    tokens = load_tokens()
    if not tokens.get("access_token"):
        return None
    expires_at = tokens.get("saved_at", 0) + int(tokens.get("expires_in", 3600)) - 60
    if time.time() < expires_at:
        return tokens["access_token"]
    if not tokens.get("refresh_token"):
        return None
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            "https://zoom.us/oauth/token",
            headers=_basic_auth_header(),
            data={"grant_type": "refresh_token",
                  "refresh_token": tokens["refresh_token"]},
        )
    if resp.status_code != 200:
        return None
    new_tokens = resp.json()
    save_tokens(new_tokens)
    return new_tokens["access_token"]


# ---------------- Webhook signature ----------------
def verify_signature(request: Request, raw_body: bytes):
    timestamp = request.headers.get("x-zm-request-timestamp", "")
    signature = request.headers.get("x-zm-signature", "")
    if not (ZOOM_WEBHOOK_SECRET and timestamp and signature):
        return False
    try:
        if abs(time.time() - int(timestamp)) > MAX_WEBHOOK_AGE_SECONDS:
            return False
    except ValueError:
        return False
    message = f"v0:{timestamp}:{raw_body.decode()}"
    expected = "v0=" + hmac.new(ZOOM_WEBHOOK_SECRET.encode(),
                                message.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


# ---------------- Routes ----------------
# Access control.
# - Hosted (APP_PASSWORD set): everything needs the shared-password sign-in,
#   except Zoom's callbacks and the login page.
# - Local (no APP_PASSWORD): everything except Zoom's callbacks is reachable
#   only from this computer, never through the ngrok tunnel.
PUBLIC_PATHS = ("/zoom/webhook", "/auth/zoom/callback")
AUTH_OPEN = ("/login.html", "/style.css", "/api/login", "/api/session",
             "/health")


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if path.startswith(PUBLIC_PATHS) or auth.open_access():
        return await call_next(request)
    if auth.enabled():
        if path in AUTH_OPEN or auth.valid(request.cookies.get(auth.COOKIE)):
            return await call_next(request)
        if path.startswith(("/api", "/bot", "/rtms", "/analyze", "/auth")):
            return JSONResponse({"detail": "Sign in required"}, 401)
        return RedirectResponse("/login.html")
    host = request.client.host if request.client else ""
    proxied = any(h in request.headers for h in
                  ("x-forwarded-for", "x-forwarded-host", "forwarded"))
    if host not in ("127.0.0.1", "::1", "localhost") or proxied:
        return JSONResponse({"detail": "Local access only"}, 403)
    return await call_next(request)


def _client_ip(request: Request):
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class LoginIn(BaseModel):
    password: str


@app.post("/api/login")
async def login(data: LoginIn, request: Request):
    if not auth.enabled():
        return {"ok": True}
    ip = _client_ip(request)
    if auth.blocked(ip):
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    if not auth.check_password(ip, data.password):
        raise HTTPException(401, "Wrong password.")
    resp = JSONResponse({"ok": True})
    secure = (request.url.scheme == "https"
              or request.headers.get("x-forwarded-proto") == "https")
    resp.set_cookie(auth.COOKIE, auth.make_token(), max_age=auth.SESSION_SECONDS,
                    httponly=True, samesite="lax", secure=secure)
    return resp


@app.post("/api/logout")
async def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE)
    return resp


@app.get("/api/session")
async def session(request: Request):
    return {"auth": auth.enabled(),
            "signed_in": (not auth.enabled())
            or auth.valid(request.cookies.get(auth.COOKIE))}


app.include_router(web_api.router)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/auth/zoom")
async def zoom_login():
    if not (ZOOM_CLIENT_ID and PUBLIC_BASE_URL):
        raise HTTPException(500, "ZOOM_CLIENT_ID / PUBLIC_BASE_URL not set in .env")
    state = secrets.token_urlsafe(32)
    oauth_states.add(state)
    url = ("https://zoom.us/oauth/authorize?response_type=code"
           f"&client_id={ZOOM_CLIENT_ID}"
           f"&redirect_uri={ZOOM_REDIRECT_URI}&state={state}")
    return RedirectResponse(url=url)


@app.get("/auth/zoom/callback")
async def zoom_callback(request: Request):
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    if not code:
        return HTMLResponse("<h2>Zoom authorization failed: no code.</h2>", 400)
    if state not in oauth_states:
        return HTMLResponse("<h2>Zoom authorization failed: invalid state.</h2>", 400)
    oauth_states.discard(state)

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            "https://zoom.us/oauth/token",
            headers=_basic_auth_header(),
            data={"grant_type": "authorization_code", "code": code,
                  "redirect_uri": ZOOM_REDIRECT_URI},
        )
    if resp.status_code != 200:
        print("Zoom token error:", resp.status_code)
        return HTMLResponse("<h2>Zoom authorization failed.</h2>"
                            "<p>Check the server log.</p>", 400)

    tokens = resp.json()
    save_tokens(tokens)
    print("Zoom OAuth successful. Scopes:", tokens.get("scope"))
    return HTMLResponse("<h2>Zoom authorization successful</h2>"
                        "<p>You can close this page.</p>")


@app.get("/rtms/start/{meeting_id}")
async def start_rtms(meeting_id: str):
    access_token = await get_access_token()
    if not access_token:
        return {"error": "Zoom is not authorized. Visit /auth/zoom first."}

    url = f"https://api.zoom.us/v2/live_meetings/{meeting_id}/rtms_app/status"
    async with httpx.AsyncClient() as client:
        resp = await client.patch(
            url,
            headers={"Authorization": f"Bearer {access_token}",
                     "Content-Type": "application/json"},
            json={"action": "start", "settings": {"client_id": ZOOM_CLIENT_ID}},
        )
    print("RTMS start response:", resp.status_code)
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001
        body = {"raw_response": resp.text}
    return {"status_code": resp.status_code, "response": body}


@app.post("/zoom/webhook")
async def zoom_webhook(request: Request):
    raw_body = await request.body()
    try:
        body = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(400, "Invalid JSON")

    event = body.get("event")
    payload = body.get("payload", {})
    print("Received Zoom event:", event)

    # Zoom's URL validation challenge (sent while saving the webhook URL)
    if event == "endpoint.url_validation":
        plain = payload["plainToken"]
        encrypted = hmac.new(ZOOM_WEBHOOK_SECRET.encode(), plain.encode(),
                             hashlib.sha256).hexdigest()
        return {"plainToken": plain, "encryptedToken": encrypted}

    # Everything else must be signed by Zoom
    if not verify_signature(request, raw_body):
        raise HTTPException(401, "Invalid Zoom signature")

    if event == "meeting.rtms_started":
        stream_id = payload.get("rtms_stream_id")
        print("RTMS started:", stream_id)
        asyncio.create_task(rtms_client.run_session(
            payload.get("meeting_uuid"), stream_id, payload.get("server_urls")))
        return {"status": "RTMS started received"}

    if event == "meeting.rtms_stopped":
        stream_id = payload.get("rtms_stream_id")
        print("RTMS stopped:", stream_id)
        # give the transcript socket a moment to flush, then analyze
        await asyncio.sleep(3)
        await rtms_client.finalize(stream_id)
        return {"status": "RTMS stopped received"}

    return {"status": "event received"}


class TranscriptIn(BaseModel):
    transcript: str
    source: str = "api"


@app.post("/analyze")
async def analyze_transcript(data: TranscriptIn):
    """Analyze transcript text and store it in the meeting history
    (the same history the Streamlit app shows)."""
    report = await run_in_threadpool(analyze, data.transcript)
    path = save_report(report, data.transcript, source=data.source)
    return {"saved_to": path, "report": report, "text": render_text(report)}


@app.get("/rtms/status")
async def rtms_status():
    return rtms_client.status()


class BotRequest(BaseModel):
    meeting_url: str
    bot_name: str = "AI Meeting Assistant"


@app.on_event("startup")
async def _resume_bots():
    recall_client.resume_pending()


@app.get("/bot/platforms")
async def bot_platforms():
    """Platforms the meeting bot can join (the website uses the host patterns)."""
    return platforms.public_list()


@app.post("/bot/join")
async def bot_join(data: BotRequest, request: Request):
    """Send a Recall.ai bot into a meeting link on any supported platform."""
    data.meeting_url = data.meeting_url.strip()
    if not platforms.host_of(data.meeting_url):
        raise HTTPException(400, "Paste the full meeting link, starting with https://")
    platform = platforms.detect(data.meeting_url)
    if not platform:
        raise HTTPException(
            400, f"The bot can't join this platform yet. It works with "
                 f"{platforms.names()}. For other platforms, use "
                 f"\"Record a meeting here\" in the Upload tab.")
    wait = auth.bot_limit(_client_ip(request))
    if wait:
        raise HTTPException(429, f"Usage limit reached. Try again in about {max(1, wait // 60)} min.")
    try:
        bot_id = await recall_client.start_bot(data.meeting_url, data.bot_name)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    return {"bot_id": bot_id, "platform": platform["name"]}


@app.get("/bot/status")
async def bot_status():
    return recall_client.jobs


# The website (must be mounted last so it doesn't shadow the routes above)
if os.path.isdir("web"):
    app.mount("/", StaticFiles(directory="web", html=True), name="site")
