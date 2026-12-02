"""Shared-password sign-in for the hosted site.

Enabled only when APP_PASSWORD is set (hosting). Without it the site is
local-only (see the guard in zoom_webhook.py).
"""
import hashlib
import hmac
import os
import secrets
import time

COOKIE = "ma_session"
SESSION_SECONDS = 7 * 24 * 3600
MAX_FAILS, WINDOW = 5, 600

_SECRET = (os.getenv("SECRET_KEY") or secrets.token_hex(32)).encode()
_fails = {}  # ip -> [count, first_ts]


def open_access():
    """OPEN_ACCESS=1 -> no password at all (public site)."""
    return os.getenv("OPEN_ACCESS", "").strip().lower() in ("1", "true", "yes")


def enabled():
    return bool(os.getenv("APP_PASSWORD")) and not open_access()


def _sign(value):
    return hmac.new(_SECRET, value.encode(), hashlib.sha256).hexdigest()


def make_token():
    expiry = str(int(time.time()) + SESSION_SECONDS)
    return f"{expiry}.{_sign(expiry)}"


def valid(token):
    if not token or "." not in token:
        return False
    expiry, sig = token.split(".", 1)
    if not hmac.compare_digest(sig, _sign(expiry)):
        return False
    try:
        return int(expiry) > time.time()
    except ValueError:
        return False


def blocked(ip):
    rec = _fails.get(ip)
    if not rec:
        return False
    if time.time() - rec[1] > WINDOW:
        _fails.pop(ip, None)
        return False
    return rec[0] >= MAX_FAILS


def check_password(ip, password):
    """True if correct. Counts failures per IP and locks out brute force."""
    if blocked(ip):
        return False
    expected = os.getenv("APP_PASSWORD", "")
    ok = bool(expected) and hmac.compare_digest(
        hashlib.sha256(password.encode()).digest(),
        hashlib.sha256(expected.encode()).digest())
    if ok:
        _fails.pop(ip, None)
    else:
        rec = _fails.setdefault(ip, [0, time.time()])
        rec[0] += 1
    return ok


# ---- per-visitor usage limits (only when OPEN_ACCESS=1) -------------------
_hits = {}  # (bucket, ip) -> [timestamps]


def client_ip(request):
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _env_int(name, default):
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def limits_on():
    return open_access()


def max_upload_bytes(default):
    if not limits_on():
        return default
    return _env_int("MAX_UPLOAD_MB", 50) * 1024 * 1024


def check_rate(bucket, ip, per_hour, per_day):
    """Return 0 if allowed (and count it), else seconds to wait."""
    if not limits_on():
        return 0
    now = time.time()
    key = (bucket, ip)
    hits = [t for t in _hits.get(key, []) if now - t < 86400]
    last_hour = [t for t in hits if now - t < 3600]
    if len(last_hour) >= per_hour:
        wait = int(3600 - (now - min(last_hour))) + 1
    elif len(hits) >= per_day:
        wait = int(86400 - (now - min(hits))) + 1
    else:
        hits.append(now)
        _hits[key] = hits
        if len(_hits) > 5000:  # keep memory bounded
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > 86400]:
                _hits.pop(k, None)
        return 0
    _hits[key] = hits
    return wait


def upload_limit(ip):
    return check_rate("upload", ip,
                      _env_int("LIMIT_UPLOADS_PER_HOUR", 3),
                      _env_int("LIMIT_UPLOADS_PER_DAY", 10))


def bot_limit(ip):
    return check_rate("bot", ip,
                      _env_int("LIMIT_BOTS_PER_HOUR", 1),
                      _env_int("LIMIT_BOTS_PER_DAY", 3))
