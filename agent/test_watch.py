import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from play import run_with_updates
from transcript import Transcript, write_transcript
from watch import RunStatus, Tail, latest_run


class WatchTest(unittest.TestCase):
    def test_partial_write(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "events.jsonl"
            tail = Tail(path)
            path.write_bytes(b'{"t":1')
            self.assertEqual(list(tail.read()), [])
            with path.open("ab") as f:
                f.write(b'}\n')
            self.assertEqual(list(tail.read()), [{"t":1}])
            self.assertEqual(list(tail.read()), [])

    def test_launcher_to_viewer(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "20261126-165106-202801"
            folder.mkdir()
            events = [
                {"t":11, "kind":"connected"},
                {"t":12, "kind":"memory","objective":"Find the dock","note":"Following the water."},
                {"t":13, "kind":"routine","job":1,"name":"follow_path"},
                {"t":14, "kind":"pad","job":1,"state":{"ly":-1}},
            ]
            (folder / "events.jsonl").write_text("".join(json.dumps(e)+"\n" for e in events))
            child = (
                "import sys,json; sys.stdin.read(); "
                "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'Heading to the dock.'}})); "
                "print(json.dumps({'type':'item.completed','item':{'type':'reasoning','text':'private'}}))"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                result = run_with_updates([sys.executable,"-c",child], "play", os.environ, folder)
            self.assertEqual(result, 0)
            status = RunStatus(latest_run(Path(temp)))
            status.read()
            self.assertEqual(status.goal, "Find the dock")
            self.assertEqual(status.action, "follow path · left stick forward")
            self.assertEqual([note[2] for note in status.notes], ["Following the water.", "Heading to the dock."])
            self.assertEqual(status.heartbeat(), "Session ended")
            transcript = (folder / "transcript.md").read_text(encoding="utf-8")
            for expected in ("Find the dock", "Following the water.", "Heading to the dock.", "Ended"):
                self.assertIn(expected, transcript)
            self.assertNotIn("private", transcript)

    def test_transcript_keeps_all_updates_across_retries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sessions = []
            for hour in (16, 17):
                folder = root / f"20261126-{hour}0000-000000"
                folder.mkdir()
                run = Transcript(folder)
                path = folder / "updates.jsonl"
                lines = [json.dumps({"kind":"message", "at":f"2026-11-26T{hour}:01:{i:02}+00:00",
                                     "text":f"Run {hour} · update {i}."}) for i in range(45)]
                path.write_text("\n".join(lines), encoding="utf-8")
                self.assertTrue(run.read())
                self.assertEqual(len(run.entries), 44)
                with path.open("a", encoding="utf-8") as file:
                    file.write("\n")
                self.assertTrue(run.read())
                self.assertFalse(run.read())
                sessions.append(run)
            output = root / "mission.md"
            write_transcript(output, sessions)
            result = output.read_text(encoding="utf-8")
            self.assertEqual(result.count(" · Astra**"), 90)
            self.assertLess(result.index("Run 16 · update 44."), result.index("Run 17 · update 0."))
