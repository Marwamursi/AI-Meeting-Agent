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
