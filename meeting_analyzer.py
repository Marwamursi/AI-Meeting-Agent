"""CLI: python meeting_analyzer.py <transcript.txt>  (prints the report)."""
import sys

from pipeline import analyze, render_text

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "meetings/transcript.txt"
    with open(path, "r", encoding="utf-8") as f:
        print(render_text(analyze(f.read())))
