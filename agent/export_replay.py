"""Make a self-contained browser replay from a GTA Live Markdown transcript."""
import argparse
import base64
from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
import re


def chapter_image(path):
    from PIL import Image

    with Image.open(path) as original:
        # Chiaki centers the 16:9 game below its Windows title bar.
        w, h = original.size
        game_h = min(h, round(w * 9 / 16))
        top = min(h - game_h, max(0, (h - game_h + round(h * .035)) // 2))
        image = original.crop((0, top, w, top + game_h)).convert("RGB")
        image.thumbnail((1440, 810), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, "JPEG", quality=85, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def parse_transcript(text):
    sessions, entries = [], []
    header = re.compile(r"^## (\d{4}-\d{2}-\d{2}) at (\d\d:\d\d:\d\d)$")
    stamp = re.compile(r"^\*\*(\d\d:\d\d:\d\d) · (Astra|Objective|Saved note|Session)\*\*$")
    current = None
    for line in text.splitlines():
        section = header.fullmatch(line)
        event = stamp.fullmatch(line)
        if section:
            sessions.append(dict(date=section[1], start=section[2], name=f"Session {len(sessions) + 1}"))
            current = None
        elif event and sessions:
            current = dict(time=event[1], kind=event[2], session=len(sessions)-1, text="")
            entries.append(current)
        elif current is not None:
            current["text"] += line + "\n"
    if not entries or not any(e["kind"] == "Astra" for e in entries):
        raise ValueError("The transcript needs at least one dated session and one public Astra update.")
    for e in entries:
        e["text"] = e["text"].strip().replace("\u00e2\u20ac\u201d", "—")
    return sessions, entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chapter", nargs=2, action="append", metavar=("NAME", "STILL"))
    args = parser.parse_args()
    source = args.transcript.read_text(encoding="utf-8-sig")
    sessions, entries = parse_transcript(source)
    if args.chapter and len(args.chapter) != len(sessions):
        parser.error("Supply one chapter title and picture per session.")
    for section, (name, path) in zip(sessions, args.chapter or []):
        section.update(name=name, art=chapter_image(path))
    title = source.splitlines()[0].removeprefix("# ").partition(" | ")[0].strip()
    date = datetime.fromisoformat(sessions[0]["date"])
    payload = dict(title=title, date=f"{date:%B} {date.day}, {date.year}", sessions=sessions, entries=entries)
    data = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    template = Path(__file__).with_name("replay_template.html.in").read_text(encoding="utf-8")
    if template.count("__REPLAY_DATA__") != 1:
        raise ValueError("Replay template must contain one transcript placeholder.")
    args.output.write_text(template.replace("__REPLAY_DATA__", data), encoding="utf-8")


if __name__ == "__main__":
    main()
