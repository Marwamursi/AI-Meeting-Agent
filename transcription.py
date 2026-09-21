import os
from dotenv import load_dotenv
import replicate

load_dotenv()

audio_path = os.getenv(
    "AUDIO_PATH",
    "meetings/test_meeting.mp4"
)

print("Starting transcription...")
print(f"Audio file: {audio_path}")

if not os.path.exists(audio_path):
    raise FileNotFoundError(
        f"Audio file not found: {audio_path}"
    )

with open(audio_path, "rb") as audio_file:

    output = replicate.run(
        "openai/whisper:8099696689d249cf8b122d833c36ac3f75505c666a395ca40ef26f68e7d3d16e",
        input={
            "audio": audio_file
        }
    )

if isinstance(output, dict):

    transcript = output.get(
        "transcription",
        ""
    )

else:

    transcript = str(output)

print("\nTranscript:")
print(transcript)

transcript_path = "meetings/transcript.txt"

with open(
    transcript_path,
    "w",
    encoding="utf-8"
) as file:
    file.write(transcript)

print(
    f"\nTranscript saved to {transcript_path}"
)