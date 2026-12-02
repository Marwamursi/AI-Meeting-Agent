"""HTTP API used by the website (upload, jobs, history)."""
import os
import threading
import time
import uuid

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

import auth

from pipeline import list_history, load_history_full, run_pipeline

router = APIRouter(prefix="/api")

ALLOWED_EXT = {".mp4", ".mp3", ".wav", ".m4a", ".webm"}
MAX_BYTES = 500 * 1024 * 1024
jobs = {}


def _worker(job_id, path):
    job = jobs[job_id]
    try:
        transcript, report, hist = run_pipeline(
            path, on_stage=lambda stage: job.update(stage=stage))
        job.update(stage="done", report=report, transcript=transcript,
                   history=os.path.basename(hist))
    except Exception as exc:  # noqa: BLE001
        job.update(stage="error", error=str(exc))


@router.post("/upload")
async def upload(request: Request, file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, "Use an mp4, mp3, wav, m4a or webm file.")
    wait = auth.upload_limit(auth.client_ip(request))
    if wait:
        mins = max(1, wait // 60)
        raise HTTPException(429, f"Usage limit reached. Try again in about {mins} min.")
    max_bytes = auth.max_upload_bytes(MAX_BYTES)
    os.makedirs("meetings", exist_ok=True)
    job_id = uuid.uuid4().hex[:12]
    path = os.path.join("meetings", f"{job_id}{ext}")  # never the client name
    size, too_big = 0, False
    with open(path, "wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                too_big = True
                break
            out.write(chunk)
    if too_big:
        os.remove(path)
        raise HTTPException(413, f"File is larger than {max_bytes // (1024 * 1024)} MB.")
    jobs[job_id] = {"stage": "queued", "name": file.filename,
                    "created": time.time()}
    threading.Thread(target=_worker, args=(job_id, path), daemon=True).start()
    return {"job_id": job_id}


@router.get("/jobs/{job_id}")
async def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return job


@router.get("/history")
async def history():
    items = []
    for name in list_history():
        try:
            data = load_history_full(name)
        except Exception:  # noqa: BLE001
            continue
        report = data["report"]
        stamp = name.replace("meeting_", "").rsplit(".", 1)[0]
        items.append({
            "name": name,
            "stamp": stamp,
            "summary": (report.get("summary") or "")[:140],
            "actions": len(report.get("action_items", [])),
        })
    return items


@router.get("/history/{name}")
async def history_item(name: str):
    try:
        return load_history_full(name)
    except FileNotFoundError:
        raise HTTPException(404, "Meeting not found")
