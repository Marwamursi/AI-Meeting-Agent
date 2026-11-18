"""Zoom RTMS client: receives the live meeting transcript over WebSockets,
then analyzes it and stores the report in the meeting history.

Protocol (per Zoom docs, protocol_version 1):
  1. open signaling WS  -> send SIGNALING_HAND_SHAKE_REQ (msg_type 1)
  2. receive msg_type 2 -> open media WS -> send DATA_HAND_SHAKE_REQ (3)
  3. receive msg_type 4 -> send CLIENT_READY_ACK (7) on the signaling WS
  4. receive msg_type 17 (transcript) on the media WS; answer keep-alives
     (12 -> 13) on both sockets.
"""
import asyncio
import hashlib
import hmac
import json
import os
import time

import websockets
from dotenv import load_dotenv
from fastapi.concurrency import run_in_threadpool

from pipeline import analyze, save_report

load_dotenv()

CLIENT_ID = os.getenv("ZOOM_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("ZOOM_CLIENT_SECRET", "")

sessions = {}  # rtms_stream_id -> state dict


def _signature(meeting_uuid, stream_id):
    msg = f"{CLIENT_ID},{meeting_uuid},{stream_id}"
    return hmac.new(CLIENT_SECRET.encode(), msg.encode(),
                    hashlib.sha256).hexdigest()


async def _media(url, state, signaling_ws):
    uuid, sid = state["meeting_uuid"], state["stream_id"]
    async with websockets.connect(url) as ws:
        await ws.send(json.dumps({
            "msg_type": 3,
            "protocol_version": 1,
            "sequence": 0,
            "meeting_uuid": uuid,
            "rtms_stream_id": sid,
            "signature": _signature(uuid, sid),
            "media_type": 8,  # TRANSCRIPT
        }))
        async for raw in ws:
            if isinstance(raw, bytes):
                continue
            msg = json.loads(raw)
            kind = msg.get("msg_type")
            if kind == 4:
                if msg.get("status_code") == 0:
                    await signaling_ws.send(json.dumps(
                        {"msg_type": 7, "rtms_stream_id": sid}))
                    state["status"] = "streaming"
                else:
                    state["status"] = f"media handshake failed: {msg.get('reason')}"
            elif kind == 17:
                c = msg.get("content", {})
                text = (c.get("data") or "").strip()
                if text:
                    state["lines"].append(f"{c.get('user_name', 'Speaker')}: {text}")
            elif kind == 12:
                await ws.send(json.dumps(
                    {"msg_type": 13, "timestamp": msg.get("timestamp")}))


async def _signaling(state, server_url):
    uuid, sid = state["meeting_uuid"], state["stream_id"]
    media_task = None
    try:
        async with websockets.connect(server_url) as ws:
            await ws.send(json.dumps({
                "msg_type": 1,
                "protocol_version": 1,
                "meeting_uuid": uuid,
                "rtms_stream_id": sid,
                "sequence": int(time.time() * 1e9),
                "signature": _signature(uuid, sid),
            }))
            async for raw in ws:
                msg = json.loads(raw)
                kind = msg.get("msg_type")
                if kind == 2:
                    if msg.get("status_code") != 0:
                        state["status"] = f"signaling failed: {msg.get('reason')}"
                        break
                    urls = msg["media_server"]["server_urls"]
                    url = urls.get("transcript") or urls.get("all")
                    media_task = asyncio.create_task(_media(url, state, ws))
                elif kind == 12:
                    await ws.send(json.dumps(
                        {"msg_type": 13, "timestamp": msg.get("timestamp")}))
    finally:
        if media_task:
            media_task.cancel()


async def run_session(meeting_uuid, stream_id, server_urls):
    """Collect the transcript for one meeting, then analyze it."""
    url = server_urls[0] if isinstance(server_urls, list) else server_urls
    state = {"meeting_uuid": meeting_uuid, "stream_id": stream_id,
             "lines": [], "status": "connecting", "finalized": False,
             "started_at": int(time.time())}
    sessions[stream_id] = state
    try:
        await _signaling(state, url)
    except Exception as exc:  # noqa: BLE001
        state["status"] = f"error: {exc}"
        print("RTMS session error:", exc)
    await finalize(stream_id)


async def finalize(stream_id):
    state = sessions.get(stream_id)
    if not state or state["finalized"]:
        return
    state["finalized"] = True
    transcript = "\n".join(state["lines"])
    if not transcript.strip():
        state["status"] = "finished (no transcript received)"
        return
    try:
        report = await run_in_threadpool(analyze, transcript)
        path = save_report(report, transcript,
                           source=f"zoom:{state['meeting_uuid']}")
        state["status"] = f"done -> {path}"
    except Exception as exc:  # noqa: BLE001
        state["status"] = f"analysis failed: {exc}"
        print("RTMS analysis error:", exc)


def status():
    return {sid: {"status": s["status"], "lines": len(s["lines"]),
                  "meeting_uuid": s["meeting_uuid"]}
            for sid, s in sessions.items()}
