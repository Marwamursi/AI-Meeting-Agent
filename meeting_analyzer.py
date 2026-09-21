import os
import time
from dotenv import load_dotenv
import replicate

load_dotenv()

transcript_path = "meetings/transcript.txt"

if not os.path.exists(transcript_path):

    raise FileNotFoundError(
        "Transcript file was not found."
    )

with open(
    transcript_path,
    "r",
    encoding="utf-8"
) as file:

    transcript = file.read()

prompt = f"""
You are an AI meeting assistant.

Analyze the following meeting transcript.

TRANSCRIPT:
{transcript}

Create a clear and concise meeting report.

Use exactly these sections:

MEETING SUMMARY

Write a short summary of the meeting.

KEY DECISIONS

List the important decisions made.

ACTION ITEMS

For each action item include:

- Person responsible
- Task
- Deadline

OPEN QUESTIONS

List unanswered questions.

Important rules:

1. Only include information supported by the transcript.
2. Do not invent details.
3. If there are no open questions, write "None mentioned."
4. Keep the report concise.
5. Clearly separate each section.
"""

print("Analyzing meeting...")

max_attempts = 3

for attempt in range(max_attempts):

    try:

        output = replicate.run(
            "meta/meta-llama-3-8b-instruct",
            input={
                "prompt": prompt,
                "max_new_tokens": 800,
                "temperature": 0.2
            }
        )

        if isinstance(output, list):
            report = "".join(output)
        else:
            report = str(output)

        break

    except Exception as e:

        error_message = str(e)

        if "429" in error_message:

            if attempt < max_attempts - 1:

                print(
                    "Replicate rate limit reached. "
                    "Waiting 6 seconds before retrying..."
                )

                time.sleep(6)

            else:

                raise Exception(
                    "Replicate rate limit is still active. "
                    "Please wait a little and try again."
                )

        else:

            raise

print("\n===== MEETING REPORT =====\n")

print(report)

report_path = "meetings/meeting_report.txt"

with open(
    report_path,
    "w",
    encoding="utf-8"
) as file:

    file.write(report)

print(
    f"\nMeeting report saved to {report_path}"
)