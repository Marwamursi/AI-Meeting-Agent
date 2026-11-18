"""CLI: python transcription.py <audio_file>  (prints the transcript)."""
import sys

from pipeline import transcribe

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "meetings/test_meeting.mp4"
    print(transcribe(path))
