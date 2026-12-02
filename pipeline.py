"""Shared pipeline: transcription -> analysis -> report rendering/storage.

Used by the Streamlit app, the CLI wrappers and the Zoom webhook.
Nothing here relies on fixed file names, so concurrent runs don't collide.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime

import httpx
import replicate
from dotenv import load_dotenv

load_dotenv()

HISTORY_DIR = "meeting_history"
WHISPER_MODEL = (
    "openai/whisper:8099696689d249cf8b122d833c36ac3f75505c666a395ca40ef26f68e7d3d16e"
)
LLM_MODEL = "meta/meta-llama-3-8b-instruct"

# Free tier (Groq). Used automatically when GROQ_API_KEY is set.
GROQ_BASE = "https://api.groq.com/openai/v1"
GROQ_STT_MODEL = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")
GROQ_LLM_MODEL = os.getenv("GROQ_LLM_MODEL", "openai/gpt-oss-120b")
GROQ_MAX_BYTES = 24 * 1024 * 1024  # free tier upload limit is 25 MB
CHUNK_CHARS = 12000  # keeps each request under the free token limits


def provider():
    """'groq' (free) when GROQ_API_KEY is set, else 'replicate'.
    Set LLM_PROVIDER=replicate or groq to force one."""
    forced = os.getenv("LLM_PROVIDER", "").strip().lower()
    if forced in ("groq", "replicate"):
        return forced
    return "groq" if os.getenv("GROQ_API_KEY") else "replicate"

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


def _groq_post(path, retries=4, **kwargs):
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set.")
    headers = {"Authorization": f"Bearer {key}"}
    for attempt in range(retries):
        resp = httpx.post(f"{GROQ_BASE}{path}", headers=headers, timeout=300,
                          **kwargs)
        if resp.status_code == 429 and attempt < retries - 1:
            try:
                wait = float(resp.headers.get("retry-after", 8))
            except ValueError:
                wait = 8
            time.sleep(min(max(wait, 2), 45))
            continue
        if resp.status_code >= 400:
            raise RuntimeError(f"Groq error {resp.status_code}: {resp.text[:300]}")
        return resp
    raise RuntimeError("Groq rate limit reached (429). Try again in a minute.")


def _prepare_audio(audio_path):
    """Return (path, temp_dir). Shrinks big files with ffmpeg to fit the free limit."""
    if os.path.getsize(audio_path) <= GROQ_MAX_BYTES:
        return audio_path, None
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError(
            "The file is larger than 24 MB (free transcription limit) and ffmpeg "
            "is not installed to shrink it. Upload a shorter or smaller recording.")
    tmp = tempfile.mkdtemp()
    out = os.path.join(tmp, "audio.mp3")
    try:
        subprocess.run(
            [ffmpeg, "-y", "-i", audio_path, "-vn", "-ac", "1", "-ar", "16000",
             "-b:a", "32k", out],
            check=True, capture_output=True, timeout=900)
    except subprocess.CalledProcessError as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError("Could not convert the recording: "
                           + exc.stderr.decode(errors="ignore")[-200:]) from exc
    if os.path.getsize(out) > GROQ_MAX_BYTES:
        shutil.rmtree(tmp, ignore_errors=True)
        raise ValueError("Recording is too long for the free transcription limit "
                         "(about 90 minutes at most).")
    return out, tmp


def _transcribe_groq(audio_path):
    path, tmp = _prepare_audio(audio_path)
    try:
        with open(path, "rb") as f:
            data = f.read()
        resp = _groq_post(
            "/audio/transcriptions",
            files={"file": (os.path.basename(path), data)},
            data={"model": GROQ_STT_MODEL, "response_format": "json"},
        )
        return resp.json().get("text", "")
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def transcribe(audio_path):
    """Transcribe an audio/video file (Groq Whisper if free tier is on, else Replicate)."""
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"Audio file not found: {audio_path}")
    if provider() == "groq":
        return _transcribe_groq(audio_path)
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
5. If a task is addressed to someone by name ("Omar, please test..."), that
   person is the owner of the task.
6. If the speaker says "I will ..." and their name is not in the transcript,
   use "Speaker (not named)" as the person.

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


def _llm_raw(prompt):
    if provider() == "groq":
        resp = _groq_post("/chat/completions", json={
            "model": GROQ_LLM_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            "max_tokens": 4000,
            "reasoning_effort": "low",
            "response_format": {"type": "json_object"},
        })
        return resp.json()["choices"][0]["message"]["content"]
    output = replicate.run(
        LLM_MODEL,
        input={"prompt": prompt, "max_new_tokens": 1000, "temperature": 0.2},
    )
    return _join_output(output)


def _analyze_chunk(transcript, max_attempts=3):
    prompt = PROMPT.format(transcript=transcript)
    last_error = None
    for attempt in range(max_attempts):
        try:
            raw = _llm_raw(prompt)
            return _normalize(_extract_json(raw), raw)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if "429" in str(exc) and attempt < max_attempts - 1:
                time.sleep(6)
                continue
            raise
    raise RuntimeError(f"Analysis failed: {last_error}")


def _split(text, size):
    parts, cur = [], ""
    for sentence in re.split(r"(?<=[.!?\u061f])\s+", text):
        if cur and len(cur) + len(sentence) + 1 > size:
            parts.append(cur)
            cur = ""
        while len(sentence) > size:  # very long text without punctuation
            parts.append(sentence[:size])
            sentence = sentence[size:]
        cur = (cur + " " + sentence).strip()
    if cur:
        parts.append(cur)
    return parts


def _merge(reports):
    def uniq(seq):
        seen, out = set(), []
        for x in seq:
            key = x.strip().lower()
            if key and key not in seen:
                seen.add(key)
                out.append(x)
        return out

    summaries = [r["summary"] for r in reports if r["summary"]]
    summary = " ".join(summaries)
    if len(summaries) > 1:
        try:
            raw = _llm_raw(
                "Combine these partial meeting summaries into one short summary. "
                'Answer with ONE JSON object only: {"summary": "..."}\n\n'
                + "\n".join(f"- {s}" for s in summaries))
            data = _extract_json(raw)
            if isinstance(data, dict) and str(data.get("summary", "")).strip():
                summary = str(data["summary"]).strip()
        except Exception:  # noqa: BLE001  (keep the joined summaries)
            pass
    items, seen = [], set()
    for r in reports:
        for a in r["action_items"]:
            key = (a["person"].lower(), a["task"].lower())
            if key not in seen:
                seen.add(key)
                items.append(a)
    return {
        "summary": summary,
        "decisions": uniq(d for r in reports for d in r["decisions"]),
        "action_items": items,
        "open_questions": uniq(q for r in reports for q in r["open_questions"]),
    }


def analyze(transcript, max_attempts=3):
    """Analyze a transcript and return a normalized report dict.
    Long transcripts are split in chunks on the free tier and merged."""
    if not transcript.strip():
        raise ValueError("Transcript is empty.")
    if provider() != "groq" or len(transcript) <= CHUNK_CHARS:
        return _analyze_chunk(transcript, max_attempts)
    reports = [_analyze_chunk(p, max_attempts)
               for p in _split(transcript, CHUNK_CHARS)]
    return _merge(reports)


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
