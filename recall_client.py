"""Recall.ai meeting bot: joins a meeting from its link (Zoom, Google Meet,
Microsoft Teams, Webex, GoTo Meeting; see platforms.py),
waits for the meeting to end, downloads the transcript, analyzes it and saves
the report to the meeting history.

Needs RECALL_API_KEY and RECALL_REGION (e.g. us-east-1) in .env.
Jobs are kept in recall_jobs.json so polling resumes after a restart.
"""
import asyncio
import json
import os

import httpx
from dotenv import load_dotenv
from fastapi.concurrency import run_in_threadpool

import platforms
from pipeline import analyze, save_report

load_dotenv()

POLL_SECONDS = 20
JOBS_FILE = "recall_jobs.json"  # git-ignored
jobs = {}  # bot_id -> {"meeting_url", "platform", "status", "label",
#                       "detail", "result", "report"}

# Recall status codes -> what the user sees. Recall may add new codes, so
# unknown ones fall back to a cleaned-up version of the code itself.
# https://docs.recall.ai/docs/bot-status-change-events
STATUS_LABELS = {
    "joining": "Joining",
    "joining_call": "Joining",
    "in_waiting_room": "In waiting room: admit the bot",
    "in_call_not_recording": "In the meeting, not recording yet",
    "recording_permission_allowed": "Recording allowed",
    "recording_permission_denied": "Host did not allow recording",
    "in_call_recording": "Recording",
    "call_ended": "Meeting ended, processing",
    "analyzing": "Writing the report",
    "done": "Report ready",
    "fatal": "Failed",
    "error": "Failed",
}

# Why a bot failed or left, for the most common Recall sub codes.
# https://docs.recall.ai/docs/sub-codes
REASONS = {
    "meeting_not_found": "No meeting was found at this link.",
    "meeting_not_started": "The meeting had not started yet.",
    "meeting_ended": "The meeting had already ended.",
    "meeting_not_accessible": "The meeting settings don't let outside guests join.",
    "meeting_requires_sign_in": "Only signed-in users can join this meeting.",
    "meeting_requires_registration": "This meeting requires registration.",
    "meeting_link_expired": "The meeting link has expired.",
    "meeting_link_invalid": "The meeting link is not valid.",
    "meeting_password_incorrect": "The meeting password is wrong or missing from the link.",
    "meeting_locked": "The meeting is locked.",
    "meeting_full": "The meeting is full.",
    "failed_to_launch_in_time": "The bot service was busy. Send the bot again.",
    "bot_errored": "The bot hit an unexpected error.",
    "bot_kicked_from_call": "The host removed the bot from the meeting.",
    "bot_kicked_from_waiting_room": "The host declined the bot in the waiting room.",
    "timeout_exceeded_waiting_room": "Nobody admitted the bot from the waiting room.",
    "call_ended_by_platform_waiting_room_timeout": "Nobody admitted the bot from the waiting room.",
    "timeout_exceeded_noone_joined": "Nobody else joined the meeting.",
    "timeout_exceeded_everyone_left": "Everyone else left the meeting.",
    "timeout_exceeded_recording_permission_denied": "The host never allowed recording.",
    "call_ended_by_host": "The host ended the meeting.",
    "call_ended_by_platform_max_length": "The platform's time limit ended the meeting.",
    "google_meet_sign_in_failed": "Google Meet asked the bot to sign in.",
    "google_meet_bot_blocked": "Google Meet blocked the bot from joining.",
    "microsoft_teams_bot_not_invited": "The Teams meeting only allows invited people.",
    "webex_password_required": "The Webex meeting needs a password.",
    "webex_pin_required": "The Webex meeting needs a PIN.",
    "zoom_web_disallowed": "The Zoom host doesn't allow joining from the web.",
}


def _humanize(code):
    return (code or "").replace("_", " ").strip().capitalize()


def label_for(status):
    if status in STATUS_LABELS:
        return STATUS_LABELS[status]
    if status.startswith("done"):
        return "Finished"
    return _humanize(status)


def reason_for(sub_code):
    if not sub_code:
        return ""
    return REASONS.get(sub_code, _humanize(sub_code) + ".")


def _set_status(job, status, detail=None):
    job["status"] = status
    job["label"] = label_for(status)
    if detail is not None:
        job["detail"] = detail


def _cfg():
    key = os.getenv("RECALL_API_KEY")
    region = os.getenv("RECALL_REGION", "us-east-1")
    if not key:
        raise RuntimeError("RECALL_API_KEY is not set in .env")
    return f"https://{region}.recall.ai/api/v1", {"Authorization": f"Token {key}"}


def _save_jobs():
    with open(JOBS_FILE, "w", encoding="utf-8") as f:
        json.dump(jobs, f)


def load_jobs():
    try:
        with open(JOBS_FILE, "r", encoding="utf-8") as f:
            jobs.update(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        pass


def transcript_to_text(data):
    """Normalized Recall transcript (list of speaker segments) -> plain text."""
    segments = []
    for seg in data:
        words = seg.get("words") or []
        if not words:
            continue
        start = (words[0].get("start_timestamp") or {}).get("relative") or 0
        name = (seg.get("participant") or {}).get("name") or "Speaker"
        text = " ".join(w.get("text", "") for w in words).strip()
        if text:
            segments.append((start, f"{name}: {text}"))
    return "\n".join(line for _, line in sorted(segments, key=lambda s: s[0]))


async def start_bot(meeting_url, bot_name="AI Meeting Assistant"):
    base, headers = _cfg()
    body = {
        "meeting_url": meeting_url,
        "bot_name": bot_name,
        "recording_config": {
            "transcript": {"provider": {"recallai_streaming": {
                "language_code": "auto"}}},
        },
    }
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(f"{base}/bot", headers=headers, json=body)
    if resp.status_code not in (200, 201):
        raise RuntimeError(_refusal_message(resp))
    bot_id = resp.json()["id"]
    platform = platforms.detect(meeting_url)
    jobs[bot_id] = {"meeting_url": meeting_url,
                    "platform": platform["name"] if platform else "",
                    "status": "joining", "label": label_for("joining"),
                    "detail": "", "result": None, "report": None}
    _save_jobs()
    asyncio.create_task(_watch(bot_id))
    return bot_id


def _refusal_message(resp):
    """A short message for a bot that Recall.ai would not create."""
    if resp.status_code in (401, 403):
        return "The meeting bot service rejected our API key. Check RECALL_API_KEY and RECALL_REGION."
    if resp.status_code == 429:
        return "The meeting bot service is busy. Try again in a minute."
    try:
        data = resp.json()
    except ValueError:
        data = None
    detail = ""
    if isinstance(data, dict):
        field = data.get("meeting_url")
        if field:
            return "The bot service did not accept this meeting link: " + \
                (field[0] if isinstance(field, list) else str(field))
        detail = data.get("detail") or ""
    return f"The meeting bot service refused the request ({resp.status_code}). " + \
        (str(detail) or resp.text[:200])


def _last_change(bot):
    changes = bot.get("status_changes") or []
    return changes[-1] if changes else {}


async def _watch(bot_id):
    job = jobs[bot_id]
    base, headers = _cfg()
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            while True:
                resp = await client.get(f"{base}/bot/{bot_id}/", headers=headers)
                resp.raise_for_status()
                bot = resp.json()
                change = _last_change(bot)
                code = change.get("code")
                reason = reason_for(change.get("sub_code"))
                if code:
                    _set_status(job, code, reason or job.get("detail", ""))
                _save_jobs()
                if code == "fatal":
                    job["result"] = reason or "The bot could not join or record."
                    break
                if code == "done":
                    await _finish(client, bot, job)
                    break
                await asyncio.sleep(POLL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        _set_status(job, "error")
        job["result"] = str(exc)
    _save_jobs()


async def _finish(client, bot, job):
    recs = bot.get("recordings") or []
    url = None
    if recs:
        shortcut = (recs[0].get("media_shortcuts") or {}).get("transcript") or {}
        url = (shortcut.get("data") or {}).get("download_url")
    if not url:
        _set_status(job, "done (no transcript available)",
                    job.get("detail") or "The bot did not record anything.")
        return
    resp = await client.get(url)  # pre-signed URL, no auth header
    resp.raise_for_status()
    transcript = transcript_to_text(resp.json())
    if not transcript.strip():
        _set_status(job, "done (empty transcript)", "Nobody spoke while the bot was recording.")
        return
    _set_status(job, "analyzing")
    _save_jobs()
    report = await run_in_threadpool(analyze, transcript)
    path = save_report(report, transcript, source=job["meeting_url"])
    _set_status(job, "done", "")
    job["report"] = os.path.basename(path)
    job["result"] = "Report saved to History."


def resume_pending():
    load_jobs()
    for job in jobs.values():  # jobs saved by older versions
        job.setdefault("platform", (platforms.detect(job.get("meeting_url")) or {}).get("name", ""))
        job.setdefault("label", label_for(job.get("status", "")))
        job.setdefault("detail", "")
        job.setdefault("report", None)
        old = job.get("result") or ""
        if not job["report"] and old.startswith("saved: "):
            job["report"] = os.path.basename(old[len("saved: "):])
    for bot_id, job in jobs.items():
        if job["status"] not in ("done", "fatal", "error") and \
                not job["status"].startswith("done"):
            asyncio.create_task(_watch(bot_id))
