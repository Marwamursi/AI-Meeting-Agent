import streamlit as st
import os
import subprocess
import sys
import re
from datetime import datetime

st.set_page_config(
    page_title="AI Meeting Assistant",
    layout="centered"
)

st.title("AI Meeting Assistant")

st.write(
    "Upload a meeting recording and get an AI-generated meeting report."
)

# Create folders
os.makedirs("meetings", exist_ok=True)
os.makedirs("meeting_history", exist_ok=True)


# --------------------------------------------------
# Meeting History
# --------------------------------------------------

st.sidebar.title("Meeting History")

history_files = [
    file for file in os.listdir("meeting_history")
    if file.endswith(".txt")
]

history_files.sort(reverse=True)

selected_meeting = None

if history_files:

    selected_meeting = st.sidebar.selectbox(
        "Previous Meetings",
        history_files
    )

else:

    st.sidebar.write(
        "No previous meetings."
    )


# --------------------------------------------------
# Display Previous Meeting
# --------------------------------------------------

if selected_meeting:

    history_path = os.path.join(
        "meeting_history",
        selected_meeting
    )

    with open(
        history_path,
        "r",
        encoding="utf-8"
    ) as file:

        old_report = file.read()

    st.header("Previous Meeting")

    clean_report = old_report.replace(
        "**",
        ""
    )

    summary_match = re.search(
        r"MEETING SUMMARY\s*(.*?)(?=KEY DECISIONS|$)",
        clean_report,
        re.DOTALL
    )

    decisions_match = re.search(
        r"KEY DECISIONS\s*(.*?)(?=ACTION ITEMS|$)",
        clean_report,
        re.DOTALL
    )

    actions_match = re.search(
        r"ACTION ITEMS\s*(.*?)(?=OPEN QUESTIONS|$)",
        clean_report,
        re.DOTALL
    )

    questions_match = re.search(
        r"OPEN QUESTIONS\s*(.*)",
        clean_report,
        re.DOTALL
    )

    if summary_match:

        st.subheader("Meeting Summary")

        st.write(
            summary_match.group(1).strip()
        )

    if decisions_match:

        st.subheader("Key Decisions")

        st.markdown(
            decisions_match.group(1).strip()
        )

    if actions_match:

        st.subheader("Action Items")

        actions = actions_match.group(1).strip()

        lines = [
            line.strip()
            for line in actions.splitlines()
            if line.strip()
        ]

        action_items = []

        current_person = ""
        current_task = ""
        current_deadline = ""

        for line in lines:

            line = line.lstrip("*- ").strip()

            if line.lower().startswith(
                "person responsible:"
            ):

                if current_person:

                    action_items.append({
                        "Person": current_person,
                        "Task": current_task,
                        "Deadline": current_deadline
                    })

                current_person = line.split(
                    ":",
                    1
                )[1].strip()

                current_task = ""
                current_deadline = ""

            elif line.lower().startswith("task:"):

                current_task = line.split(
                    ":",
                    1
                )[1].strip()

            elif line.lower().startswith("deadline:"):

                current_deadline = line.split(
                    ":",
                    1
                )[1].strip()

        if current_person:

            action_items.append({
                "Person": current_person,
                "Task": current_task,
                "Deadline": current_deadline
            })

        if action_items:

            st.table(action_items)

    if questions_match:

        st.subheader("Open Questions")

        st.write(
            questions_match.group(1).strip()
        )

    st.divider()


# --------------------------------------------------
# New Meeting
# --------------------------------------------------

st.header("Analyze New Meeting")

uploaded_file = st.file_uploader(
    "Upload your meeting recording",
    type=["mp4", "mp3", "wav", "m4a"]
)


if uploaded_file is not None:

    file_path = os.path.join(
        "meetings",
        uploaded_file.name
    )

    with open(
        file_path,
        "wb"
    ) as file:

        file.write(
            uploaded_file.getbuffer()
        )

    st.success(
        f"Uploaded: {uploaded_file.name}"
    )


    if st.button("Analyze Meeting"):

        env = os.environ.copy()

        env["AUDIO_PATH"] = file_path


        # -----------------------------
        # Transcription
        # -----------------------------

        with st.spinner(
            "Transcribing meeting..."
        ):

            transcription_result = subprocess.run(
                [
                    sys.executable,
                    "transcription.py"
                ],
                capture_output=True,
                text=True,
                env=env
            )


        if transcription_result.returncode != 0:

            st.error(
                "Transcription failed."
            )

            st.code(
                transcription_result.stderr,
                language="text"
            )


        else:

            st.success(
                "Transcription completed."
            )


            # -----------------------------
            # AI Analysis
            # -----------------------------

            with st.spinner(
                "Analyzing meeting..."
            ):

                analysis_result = subprocess.run(
                    [
                        sys.executable,
                        "meeting_analyzer.py"
                    ],
                    capture_output=True,
                    text=True,
                    env=env
                )


            if analysis_result.returncode != 0:

                st.error(
                    "Meeting analysis failed."
                )

                st.code(
                    analysis_result.stderr,
                    language="text"
                )


            else:

                st.success(
                    "Meeting analysis completed."
                )


                report_path = (
                    "meetings/meeting_report.txt"
                )


                if os.path.exists(
                    report_path
                ):

                    with open(
                        report_path,
                        "r",
                        encoding="utf-8"
                    ) as file:

                        report = file.read()


                    # -----------------------------
                    # Save to History
                    # -----------------------------

                    timestamp = datetime.now().strftime(
                        "%Y-%m-%d_%H-%M-%S"
                    )

                    history_filename = (
                        f"meeting_{timestamp}.txt"
                    )

                    history_path = os.path.join(
                        "meeting_history",
                        history_filename
                    )

                    with open(
                        history_path,
                        "w",
                        encoding="utf-8"
                    ) as file:

                        file.write(report)


                    # -----------------------------
                    # Display New Report
                    # -----------------------------

                    st.divider()

                    st.header(
                        "Meeting Report"
                    )

                    clean_report = report.replace(
                        "**",
                        ""
                    )


                    summary_match = re.search(
                        r"MEETING SUMMARY\s*(.*?)(?=KEY DECISIONS|$)",
                        clean_report,
                        re.DOTALL
                    )

                    decisions_match = re.search(
                        r"KEY DECISIONS\s*(.*?)(?=ACTION ITEMS|$)",
                        clean_report,
                        re.DOTALL
                    )

                    actions_match = re.search(
                        r"ACTION ITEMS\s*(.*?)(?=OPEN QUESTIONS|$)",
                        clean_report,
                        re.DOTALL
                    )

                    questions_match = re.search(
                        r"OPEN QUESTIONS\s*(.*)",
                        clean_report,
                        re.DOTALL
                    )


                    if summary_match:

                        st.subheader(
                            "Meeting Summary"
                        )

                        st.write(
                            summary_match.group(1).strip()
                        )


                    if decisions_match:

                        st.subheader(
                            "Key Decisions"
                        )

                        st.markdown(
                            decisions_match.group(1).strip()
                        )


                    if actions_match:

                        st.subheader(
                            "Action Items"
                        )

                        actions = actions_match.group(1).strip()

                        lines = [
                            line.strip()
                            for line in actions.splitlines()
                            if line.strip()
                        ]

                        action_items = []

                        current_person = ""
                        current_task = ""
                        current_deadline = ""


                        for line in lines:

                            line = line.lstrip(
                                "*- "
                            ).strip()


                            if line.lower().startswith(
                                "person responsible:"
                            ):

                                if current_person:

                                    action_items.append({
                                        "Person": current_person,
                                        "Task": current_task,
                                        "Deadline": current_deadline
                                    })


                                current_person = line.split(
                                    ":",
                                    1
                                )[1].strip()

                                current_task = ""
                                current_deadline = ""


                            elif line.lower().startswith(
                                "task:"
                            ):

                                current_task = line.split(
                                    ":",
                                    1
                                )[1].strip()


                            elif line.lower().startswith(
                                "deadline:"
                            ):

                                current_deadline = line.split(
                                    ":",
                                    1
                                )[1].strip()


                        if current_person:

                            action_items.append({
                                "Person": current_person,
                                "Task": current_task,
                                "Deadline": current_deadline
                            })


                        if action_items:

                            st.table(
                                action_items
                            )


                    if questions_match:

                        st.subheader(
                            "Open Questions"
                        )

                        st.write(
                            questions_match.group(1).strip()
                        )


                    st.divider()


                    st.download_button(
                        label="Download Report",
                        data=report,
                        file_name="meeting_report.txt",
                        mime="text/plain"
                    )


                else:

                    st.warning(
                        "Meeting report was not created."
                    )