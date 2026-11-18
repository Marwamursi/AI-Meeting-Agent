import os
import re

import httpx
import streamlit as st
from dotenv import load_dotenv

from pipeline import list_history, load_history, render_text, run_pipeline

load_dotenv()

st.set_page_config(page_title="AI Meeting Assistant", page_icon="🎙️",
                   layout="wide")
os.makedirs("meetings", exist_ok=True)

WEBHOOK_URL = os.getenv("WEBHOOK_LOCAL_URL", "http://localhost:8000")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600&family=Tajawal:wght@400;500;700&display=swap');
html, body, .stApp, .stApp p, .stApp label, .stApp li, .stApp input,
.stApp textarea, .stApp button, .stApp td, .stApp th,
[data-testid="stMarkdownContainer"], [data-testid="stCaptionContainer"],
[data-testid="stMetricLabel"], [data-testid="stMetricValue"] {
  font-family: 'Tajawal', system-ui, sans-serif;
}
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6,
.hero h1 {
  font-family: 'Fraunces', 'Tajawal', Georgia, serif; font-weight: 600;
  letter-spacing: -0.01em;
}
.block-container {padding-top: 2rem; max-width: 1100px;}
.hero {background: linear-gradient(120deg,#B45309,#92400E); color: #fff;
       padding: 1.6rem 2rem; border-radius: 16px; margin-bottom: 1.2rem;}
.hero h1 {color:#fff; margin:0; font-size:2rem;}
.hero p {color:#FDE9CE; margin:.3rem 0 0 0;}
.card {background:#FFFBF4; border:1px solid #E6DAC4; border-radius:14px;
       padding:1rem 1.2rem; margin-bottom:.8rem;}
.card h4 {margin:0 0 .4rem 0; color:#B45309; font-size:1rem;}
.card, .card * {unicode-bidi: plaintext;}
div[data-testid="stMetric"] {background:#FFFBF4; border:1px solid #E6DAC4;
       border-radius:12px; padding:.6rem 1rem;}
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="hero">
  <h1>🎙️ AI Meeting Assistant</h1>
  <p>Turn any meeting into a clear summary, decisions and action items.</p>
</div>
""", unsafe_allow_html=True)


# ---------------- Helpers ----------------
def server_get(path, timeout=8):
    try:
        resp = httpx.get(f"{WEBHOOK_URL}{path}", timeout=timeout)
        return resp.json(), None
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)


def server_up():
    data, err = server_get("/health", timeout=2)
    return err is None


def zoom_meeting_id(link):
    m = re.search(r"/(?:j|wc/join|s)/(\d{9,12})", link) or \
        re.fullmatch(r"\s*(\d[\d ]{8,14})\s*", link)
    return m.group(1).replace(" ", "") if m else None


def show_report(report, key):
    c1, c2, c3 = st.columns(3)
    c1.metric("Decisions", len(report["decisions"]))
    c2.metric("Action items", len(report["action_items"]))
    c3.metric("Open questions", len(report["open_questions"]))

    with st.container(border=True):
        st.markdown("##### 📝 Summary")
        st.write(report["summary"] or "None mentioned.")

    left, right = st.columns(2)
    with left:
        with st.container(border=True):
            st.markdown("##### ✅ Key decisions")
            if report["decisions"]:
                st.markdown("\n".join(f"- {d}" for d in report["decisions"]))
            else:
                st.caption("None mentioned.")
    with right:
        with st.container(border=True):
            st.markdown("##### ❓ Open questions")
            if report["open_questions"]:
                st.markdown("\n".join(f"- {q}"
                                      for q in report["open_questions"]))
            else:
                st.caption("None mentioned.")

    with st.container(border=True):
        st.markdown("##### 📌 Action items")
        if report["action_items"]:
            st.dataframe(
                [{"Person": a["person"], "Task": a["task"],
                  "Deadline": a["deadline"]} for a in report["action_items"]],
                hide_index=True, width="stretch")
        else:
            st.caption("None mentioned.")

    st.download_button("⬇️ Download report (.txt)", render_text(report),
                       file_name="meeting_report.txt", mime="text/plain",
                       key=f"dl_{key}")


# ---------------- Sidebar ----------------
with st.sidebar:
    st.markdown("### 🗂️ Meeting history")
    history = list_history()
    selected = None
    if history:
        selected = st.selectbox("Open a past meeting", history,
                                label_visibility="collapsed")
        st.caption(f"{len(history)} saved meeting(s)")
    else:
        st.info("No meetings yet.")
    st.divider()
    st.markdown("### 🔌 Webhook server")
    if server_up():
        st.success("Connected")
    else:
        st.error("Not running")
        st.code("uvicorn zoom_webhook:app --port 8000", language="bash")
        st.caption("Needed for the bot and Zoom live tabs only.")

tab_upload, tab_bot, tab_zoom, tab_history = st.tabs(
    ["📄 Upload recording", "🤖 Meeting bot", "🔴 Zoom live", "🗂️ History"])

# ---------------- Upload ----------------
with tab_upload:
    st.markdown("#### Analyze a recording")
    uploaded = st.file_uploader("Drop an mp4, mp3, wav or m4a file",
                                type=["mp4", "mp3", "wav", "m4a"])
    if uploaded is not None:
        file_path = os.path.join("meetings", os.path.basename(uploaded.name))
        with open(file_path, "wb") as f:
            f.write(uploaded.getbuffer())
        st.caption(f"Uploaded: {uploaded.name}")
        if st.button("Analyze meeting", type="primary", key="analyze"):
            try:
                with st.status("Working on your meeting…", expanded=True) as s:
                    st.write("Transcribing and analyzing…")
                    transcript, report, _ = run_pipeline(file_path)
                    s.update(label="Done", state="complete", expanded=False)
            except Exception as exc:  # noqa: BLE001
                st.error("Processing failed.")
                st.code(str(exc), language="text")
            else:
                show_report(report, "new")
                with st.expander("Transcript"):
                    st.write(transcript)

# ---------------- Bot ----------------
with tab_bot:
    st.markdown("#### Send a bot to any meeting")
    st.caption("The bot joins as a participant (everyone sees it) and the "
               "report shows up in History when the meeting ends. "
               "Needs RECALL_API_KEY in .env.")
    with st.form("bot_form"):
        bot_link = st.text_input("Meeting link",
                                 placeholder="https://zoom.us/j/123456789?pwd=…")
        bot_name = st.text_input("Bot name", value="AI Meeting Assistant")
        go = st.form_submit_button("Send bot", type="primary")
    if go:
        if not bot_link.strip():
            st.error("Paste a meeting link first.")
        else:
            try:
                resp = httpx.post(f"{WEBHOOK_URL}/bot/join",
                                  json={"meeting_url": bot_link.strip(),
                                        "bot_name": bot_name}, timeout=30)
            except Exception as exc:  # noqa: BLE001
                st.error("Webhook server is not reachable.")
                st.code(str(exc), language="text")
            else:
                if resp.status_code == 200:
                    st.success("Bot is joining — admit it if there is a "
                               "waiting room.")
                else:
                    st.error(resp.json().get("detail", resp.text))

    st.markdown("##### Bot sessions")
    if st.button("🔄 Refresh", key="bot_refresh"):
        pass
    jobs, err = server_get("/bot/status")
    if err:
        st.caption("Server not reachable.")
    elif not jobs:
        st.caption("No bot sessions yet.")
    else:
        for bot_id, job in reversed(list(jobs.items())):
            with st.container(border=True):
                a, b = st.columns([3, 1])
                a.markdown(f"**{job['meeting_url']}**")
                a.caption(job.get("result") or "")
                b.markdown(f"`{job['status']}`")

# ---------------- Zoom live ----------------
with tab_zoom:
    st.markdown("#### Capture your own live Zoom meeting")
    st.caption("Works only while the meeting is running, hosted by the Zoom "
               "account you authorized at /auth/zoom, with RTMS enabled.")
    zoom_link = st.text_input("Zoom meeting link",
                              placeholder="https://zoom.us/j/123456789?pwd=…")
    if st.button("Start capturing", type="primary", key="rtms_start"):
        meeting_id = zoom_meeting_id(zoom_link)
        if not meeting_id:
            st.error("Could not find a meeting ID in that link.")
        else:
            data, err = server_get(f"/rtms/start/{meeting_id}", timeout=15)
            if err:
                st.error("Webhook server is not reachable.")
                st.code(err, language="text")
            elif "error" in data:
                st.error(data["error"])
            elif data.get("status_code") in (200, 202, 204):
                st.success("Capture started. Keep the meeting running.")
            else:
                st.warning("Zoom did not accept the request.")
                st.json(data)
    st.markdown("##### Capture status")
    if st.button("🔄 Refresh", key="rtms_refresh"):
        pass
    sessions, err = server_get("/rtms/status")
    if err:
        st.caption("Server not reachable.")
    elif not sessions:
        st.caption("No live sessions yet.")
    else:
        st.dataframe([{"stream": k[:8] + "…", **v}
                      for k, v in sessions.items()],
                     hide_index=True, width="stretch")

# ---------------- History ----------------
with tab_history:
    if selected:
        st.markdown(f"#### {selected}")
        show_report(load_history(selected), "hist")
    else:
        st.info("Analyzed meetings will appear here.")
