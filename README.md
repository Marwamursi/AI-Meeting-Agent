# AI Meeting Assistant

Turn meeting recordings into a clear **summary, decisions, action items and open questions**, in one click.

**Live demo:** https://ai-meeting-assistant-bsk0.onrender.com (password protected)

## Features

- **Upload a recording** (`.mp4`, `.mp3`, `.wav`, `.m4a`, `.webm`) and get a structured report.
- **Record in the browser**: capture your microphone and a meeting tab, then send it straight to the pipeline (Chrome / Edge on desktop). Works with **any** meeting platform.
- **Meeting bot**: paste a meeting link and a bot joins via [Recall.ai](https://www.recall.ai). Supported: **Google Meet, Zoom, Microsoft Teams, Webex** and **GoTo Meeting** (beta). The site recognizes the platform from the link, shows the bot's status in plain words (waiting room, recording, writing the report) and explains why it failed if it could not join.
- **Zoom live**: capture a Zoom meeting in real time through Zoom RTMS.
- **History**: every report is saved and can be reopened later.
- **Sign-in**: shared-password login with signed cookies and brute-force lockout.

## How it works

1. Audio is transcribed with **Whisper** (via [Groq](https://groq.com) free tier, or [Replicate](https://replicate.com)).
2. The transcript is analysed by **an LLM** (GPT-OSS 120B on Groq, or Llama 3 8B on Replicate), which returns structured JSON.
3. The report (summary, decisions, action items with owner and deadline, open questions) is shown in the web app and saved to `meeting_history/`.

## Tech stack

Python, FastAPI, Uvicorn, Replicate (Whisper + Llama 3), Zoom RTMS (WebSockets), Recall.ai, vanilla HTML/CSS/JS front end, Streamlit (legacy UI), hosted on Render.

## Project structure

| File | Purpose |
|---|---|
| `zoom_webhook.py` | FastAPI app: auth, Zoom webhook / OAuth, API routes, serves the website |
| `web_api.py` | Upload, job status and history API |
| `pipeline.py` | Shared transcribe → analyse → save pipeline |
| `rtms_client.py` | Zoom RTMS live capture |
| `recall_client.py` | Recall.ai meeting bot |
| `platforms.py` | Which meeting platforms the bot supports, detected from the link |
| `auth.py` | Password login and sessions |
| `web/` | Website (HTML, CSS, JS) |
| `app.py` | Streamlit interface (optional) |
| `render.yaml` | Render deployment blueprint |

## Run locally

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env            # then fill in your keys
uvicorn zoom_webhook:app --port 8000
```

Open http://127.0.0.1:8000. Only one AI key is required for uploads and browser recording: `GROQ_API_KEY` (free) or `REPLICATE_API_TOKEN` (paid).

## Environment variables

| Variable | Needed for |
|---|---|
| `GROQ_API_KEY` | Free transcription (Whisper) and analysis (Llama) via Groq. Used first when set |
| `REPLICATE_API_TOKEN` | Paid alternative / fallback for transcription and analysis |
| `APP_PASSWORD` | Turns on sign-in when hosted |
| `SECRET_KEY` | Signs session cookies |
| `PUBLIC_BASE_URL` | Public URL, used for Zoom callbacks |
| `ZOOM_CLIENT_ID`, `ZOOM_CLIENT_SECRET`, `ZOOM_WEBHOOK_SECRET` | Zoom live capture |
| `RECALL_API_KEY`, `RECALL_REGION` | Meeting bot |

Never commit your `.env` file.

## Deploy

The repo includes a `render.yaml` blueprint. On [Render](https://render.com): **New + → Blueprint**, pick this repo, fill in the environment variables, and deploy.

> The free Render plan sleeps after inactivity and has an ephemeral disk, so saved reports are cleared on redeploy.

## Notes

- A meeting bot is visible to all participants; ask the host first.
- Some meetings only let signed-in users join (common in company Google Meet and Teams). The bot joins as a guest, so in those meetings use the in-browser recorder instead, or ask the host to allow guests.
- For a platform the bot doesn't support (Discord, Slack huddles, WhatsApp...), use the in-browser recorder.
- In-browser recording works on desktop Chrome and Edge.
