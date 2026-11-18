"""Shared pipeline: transcription -> analysis -> report rendering/storage.

Used by the Streamlit app, the CLI wrappers and the Zoom webhook.
Nothing here relies on fixed file names, so concurrent runs don't collide.
"""
import json
import os
import re
import time
from datetime import datetime

import replicate
from dotenv import load_dotenv

load_dotenv()

HISTORY_DIR = "meeting_history"
WHISPER_MODEL = (
    "openai/whisper:8099696689d249cf8b122d833c36ac3f75505c666a395ca40ef26f68e7d3d16e"
)
LLM_MODEL = "meta/meta-llama-3-8b-instruct"

EMPTY_REPORT = {
    "summary": "",
    "decisions": [],
    "action_items": [],
    "open_questions": [],
}


def _join_output(output):
    if isinstance(output, str):
        return output
    return "".join(str(part) for part in output)


def transcribe(audio_path):
    """Transcribe an audio/video file with Whisper on Replicate."""
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"Audio file not found: {audio_path}")
    with open(audio_path, "rb") as audio_file:
        output = replicate.run(WHISPER_MODEL, input={"audio": audio_file})
    if isinstance(output, dict):
        return output.get("transcription", "")
    return str(output)


PROMPT = """You are an AI meeting assistant.
Analyze the meeting transcript below and answer with ONE JSON object only
(no markdown, no text before or after) using exactly this shape:

{{
  "summary": "short summary of the meeting",
  "decisions": ["decision 1", "decision 2"],
  "action_items": [
    {{"person": "name", "task": "what they must do", "deadline": "when"}}
  ],
  "open_questions": ["unanswered question"]
}}

Rules:
1. Only include information supported by the transcript. Do not invent details.
2. If something is unknown use "Not mentioned" (for a deadline or person).
3. Use empty lists when there are no decisions / action items / open questions.
4. Keep it concise.

TRANSCRIPT:
{transcript}
"""


def _extract_json(text):
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
    return None


def _normalize(data, raw):
    if not isinstance(data, dict):
        report = dict(EMPTY_REPORT)
        report["summary"] = raw.strip()
        return report
    items = []
    for item in data.get("action_items") or []:
        if isinstance(item, dict):
            items.append({
                "person": str(item.get("person", "Not mentioned")),
                "task": str(item.get("task", "")),
                "deadline": str(item.get("deadline", "Not mentioned")),
            })
    return {
        "summary": str(data.get("summary", "")).strip(),
        "decisions": [str(x) for x in data.get("decisions") or []],
        "action_items": items,
        "open_questions": [str(x) for x in data.get("open_questions") or []],
    }


def analyze(transcript, max_attempts=3):
    """Analyze a transcript and return a normalized report dict."""
    if not transcript.strip():
        raise ValueError("Transcript is empty.")
    prompt = PROMPT.format(transcript=transcript)
    last_error = None
    for attempt in range(max_attempts):
        try:
            output = replicate.run(
                LLM_MODEL,
                input={"prompt": prompt, "max_new_tokens": 1000, "temperature": 0.2},
            )
            raw = _join_output(output)
            return _normalize(_extract_json(raw), raw)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if "429" in str(exc) and attempt < max_attempts - 1:
                time.sleep(6)
                continue
            raise
    raise RuntimeError(f"Analysis failed: {last_error}")


def render_text(report):
    """Plain-text version of a report (for download / legacy format)."""
    lines = ["MEETING SUMMARY", report["summary"] or "None mentioned.", "",
             "KEY DECISIONS"]
    lines += [f"- {d}" for d in report["decisions"]] or ["None mentioned."]
    lines += ["", "ACTION ITEMS"]
    if report["action_items"]:
        for a in report["action_items"]:
            lines += [f"- Person responsible: {a['person']}",
                      f"  Task: {a['task']}",
                      f"  Deadline: {a['deadline']}"]
    else:
        lines.append("None mentioned.")
    lines += ["", "OPEN QUESTIONS"]
    lines += [f"- {q}" for q in report["open_questions"]] or ["None mentioned."]
    return "\n".join(lines)


def parse_legacy_text(text):
    """Parse an old-style .txt report (markdown-ish sections) into a dict."""
    clean = text.replace("**", "")

    def section(name, nxt):
        pattern = rf"{name}\s*(.*?)(?={nxt}|$)" if nxt else rf"{name}\s*(.*)"
        m = re.search(pattern, clean, re.DOTALL)
        return m.group(1).strip() if m else ""

    def bullets(block):
        out = [l.lstrip("*- ").strip() for l in block.splitlines() if l.strip()]
        return [l for l in out if l.lower() != "none mentioned."]

    items, cur = [], None
    for line in section("ACTION ITEMS", "OPEN QUESTIONS").splitlines():
        line = line.strip().lstrip("*- ").strip()
        low = line.lower()
        if low.startswith("person responsible:"):
            if cur:
                items.append(cur)
            cur = {"person": line.split(":", 1)[1].strip(), "task": "",
                   "deadline": ""}
        elif cur and low.startswith("task:"):
            cur["task"] = line.split(":", 1)[1].strip()
        elif cur and low.startswith("deadline:"):
            cur["deadline"] = line.split(":", 1)[1].strip()
    if cur:
        items.append(cur)
    return {
        "summary": section("MEETING SUMMARY", "KEY DECISIONS"),
        "decisions": bullets(section("KEY DECISIONS", "ACTION ITEMS")),
        "action_items": items,
        "open_questions": bullets(section("OPEN QUESTIONS", None)),
    }


def save_report(report, transcript="", source=""):
    os.makedirs(HISTORY_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    path = os.path.join(HISTORY_DIR, f"meeting_{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"created": stamp, "source": source, "transcript": transcript,
                   "report": report}, f, ensure_ascii=False, indent=2)
    return path


def list_history():
    if not os.path.isdir(HISTORY_DIR):
        return []
    return sorted(
        (f for f in os.listdir(HISTORY_DIR) if f.endswith((".json", ".txt"))),
        reverse=True,
    )


def load_history_full(filename):
    """Report plus transcript/source for one history entry."""
    if filename not in list_history():
        raise FileNotFoundError(filename)
    path = os.path.join(HISTORY_DIR, filename)
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    if filename.endswith(".json"):
        data = json.loads(content)
        return {"report": data["report"],
                "transcript": data.get("transcript", ""),
                "source": data.get("source", "")}
    return {"report": parse_legacy_text(content), "transcript": "",
            "source": "legacy report"}


def load_history(filename):
    path = os.path.join(HISTORY_DIR, os.path.basename(filename))
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    if filename.endswith(".json"):
        return json.loads(content)["report"]
    return parse_legacy_text(content)


def run_pipeline(audio_path, on_stage=None):
    notify = on_stage or (lambda stage: None)
    notify("transcribing")
    transcript = transcribe(audio_path)
    notify("analyzing")
    report = analyze(transcript)
    path = save_report(report, transcript, source=os.path.basename(audio_path))
    return transcript, report, path
