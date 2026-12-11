"""Meeting platforms the Recall.ai bot can join, detected from the link.

Recall.ai supports Zoom, Google Meet, Microsoft Teams, Webex and
GoTo Meeting (beta): https://docs.recall.ai/docs/bot-overview
Other platforms can still be captured with the in-browser recorder.
"""
import re
from urllib.parse import urlparse

# Each pattern is matched against the link's host name. Keep them plain
# (no look-behind, no named groups) so the website can reuse them in JS.
PLATFORMS = [
    {"id": "google_meet", "name": "Google Meet",
     "host": r"^meet\.google\.com$",
     "example": "https://meet.google.com/abc-defg-hij"},
    {"id": "zoom", "name": "Zoom",
     "host": r"(^|\.)(zoom\.us|zoom\.com|zoomgov\.com)$",
     "example": "https://zoom.us/j/123456789?pwd=..."},
    {"id": "teams", "name": "Microsoft Teams",
     "host": r"^(teams\.microsoft\.com|teams\.live\.com|teams\.cloud\.microsoft|"
             r"(gov\.|dod\.)?teams\.microsoft\.us)$",
     "example": "https://teams.microsoft.com/l/meetup-join/..."},
    {"id": "webex", "name": "Webex",
     "host": r"(^|\.)webex\.com$",
     "example": "https://yourcompany.webex.com/meet/name"},
    {"id": "goto", "name": "GoTo Meeting", "beta": True,
     "host": r"^(meet\.goto\.com|([a-z0-9-]+\.)?gotomeeting\.com|gotomeet\.me)$",
     "example": "https://meet.goto.com/123456789"},
]

_COMPILED = [(p, re.compile(p["host"], re.IGNORECASE)) for p in PLATFORMS]


def host_of(url):
    """Lower-case host name of a link, or '' if it is not a web link."""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https"):
        return ""
    return (parsed.hostname or "").lower()


def detect(url):
    """The platform dict for a meeting link, or None if it isn't supported."""
    host = host_of(url)
    if not host:
        return None
    for platform, pattern in _COMPILED:
        if pattern.search(host):
            return platform
    return None


def names():
    return ", ".join(p["name"] for p in PLATFORMS)


def public_list():
    """What the website needs to detect platforms as the user types."""
    return [{k: p.get(k) for k in ("id", "name", "host", "example", "beta")}
            for p in PLATFORMS]
