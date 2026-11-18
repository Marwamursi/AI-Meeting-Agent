"""Recall.ai meeting bot: joins a meeting from its link (Zoom, Meet, Teams),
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

from pipeline import analyze, save_report

load_dotenv()

POLL_SECONDS = 20
JOBS_FILE = "recall_jobs.json"  # git-ignored
jobs = {}  # bot_id -> {"meeting_url", "status", "result"}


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
        raise RuntimeError(f"Recall.ai refused the request "
                           f"({resp.status_code}): {resp.text[:300]}")
    bot_id = resp.json()["id"]
    jobs[bot_id] = {"meeting_url": meeting_url, "status": "joining",
                    "result": None}
    _save_jobs()
    asyncio.create_task(_watch(bot_id))
    return bot_id


def _last_status(bot):
    changes = bot.get("status_changes") or []
    return changes[-1].get("code") if changes else None


async def _watch(bot_id):
    job = jobs[bot_id]
    base, headers = _cfg()
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            while True:
                resp = await client.get(f"{base}/bot/{bot_id}/", headers=headers)
                resp.raise_for_status()
                bot = resp.json()
                code = _last_status(bot)
                job["status"] = code or job["status"]
                _save_jobs()
                if code == "fatal":
                    job["result"] = "bot failed to join or record"
                    break
                if code == "done":
                    await _finish(client, bot, job)
                    break
                await asyncio.sleep(POLL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        job["status"] = "error"
        job["result"] = str(exc)
    _save_jobs()


async def _finish(client, bot, job):
    recs = bot.get("recordings") or []
    url = None
    if recs:
        shortcut = (recs[0].get("media_shortcuts") or {}).get("transcript") or {}
        url = (shortcut.get("data") or {}).get("download_url")
    if not url:
        job["status"] = "done (no transcript available)"
        return
    resp = await client.get(url)  # pre-signed URL, no auth header
    resp.raise_for_status()
    transcript = transcript_to_text(resp.json())
    if not transcript.strip():
        job["status"] = "done (empty transcript)"
        return
    report = await run_in_threadpool(analyze, transcript)
    path = save_report(report, transcript, source=job["meeting_url"])
    job["status"] = "done"
    job["result"] = f"saved: {path}"


def resume_pending():
    load_jobs()
    for bot_id, job in jobs.items():
        if job["status"] not in ("done", "fatal", "error") and \
                not job["status"].startswith("done"):
            asyncio.create_task(_watch(bot_id))
