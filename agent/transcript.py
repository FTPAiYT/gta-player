"""Write the public GTA Live timeline from the two local journals."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
import time


class Tail:
    def __init__(self, path):
        self.path = path
        self.offset = 0

    def read(self):
        try:
            with self.path.open("rb") as f:
                if self.path.stat().st_size < self.offset:
                    self.offset = 0
                f.seek(self.offset)
                for line in f:
                    if not line.endswith(b"\n"):
                        break
                    self.offset += len(line)
                    try:
                        yield json.loads(line)
                    except (ValueError, UnicodeDecodeError):
                        continue
        except FileNotFoundError:
            return


class Transcript:
    def __init__(self, folder):
        self.folder = folder
        self.start = datetime.strptime(folder.name, "%Y%m%d-%H%M%S-%f")
        self.events = Tail(folder / "events.jsonl")
        self.updates = Tail(folder / "updates.jsonl")
        self.first_tick = None
        self.entries = []
        self.ended = False
        self.goal = None

    def read(self):
        count = len(self.entries)
        for row in self.events.read():
            if self.first_tick is None:
                self.first_tick = row["t"]
            if row.get("kind") != "memory":
                continue
            when = self.start.timestamp() + row["t"] - self.first_tick
            goal = row.get("objective", "")
            note = row.get("note", "")
            changed_goal = goal != self.goal
            if changed_goal:
                self.entries.append((when, "Objective", goal or "Free roam"))
                self.goal = goal
            if (note or goal) and (not changed_goal or (note and note != goal)):
                self.entries.append((when, "Saved note", note or goal))
        for row in self.updates.read():
            if row.get("kind") not in ("message", "end"):
                continue
            when = datetime.fromisoformat(row["at"].replace("Z", "+00:00")).timestamp()
            if row["kind"] == "end":
                self.ended = True
                self.entries.append((when, "Session", row.get("reason") or "Ended"))
            elif row.get("text"):
                self.entries.append((when, "Astra", row["text"]))
        return count != len(self.entries)

    def section(self):
        lines = [f"## {self.start:%Y-%m-%d at %H:%M:%S}", ""]
        for when, label, message in sorted(self.entries, key=lambda entry: entry[0]):
            stamp = datetime.fromtimestamp(when).strftime("%H:%M:%S")
            lines.extend([f"**{stamp} · {label}**", "", message, ""])
        return "\n".join(lines)


def write_transcript(path, sessions, title="GTA Live transcript"):
    sections = [f"# {title}\n", "Times are local to the player’s PC.\n"]
    sections.extend(session.section() for session in sessions)
    tmp = NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False)
    pending = Path(tmp.name)
    try:
        with tmp:
            tmp.write("\n".join(sections))
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path, help="Timestamped gameplay session directories")
    parser.add_argument("--output", type=Path, help="Also write these sessions as a single transcript")
    parser.add_argument("--title", default="GTA Live transcript")
    parser.add_argument("--follow", action="store_true", help="Keep updating until the last session ends")
    args = parser.parse_args()
    sessions = [Transcript(p) for p in sorted(set(args.runs))]
    for session in sessions:
        if not session.folder.is_dir():
            parser.error(f"Session directory does not exist: {session.folder}")
    first = True
    while True:
        changed = False
        for session in sessions:
            if session.read() or first:
                write_transcript(session.folder / "transcript.md", [session])
                changed = True
        if args.output and changed:
            write_transcript(args.output, sessions, args.title)
        if not args.follow or sessions[-1].ended:
            break
        first = False
        time.sleep(2)


if __name__ == "__main__":
    main()
