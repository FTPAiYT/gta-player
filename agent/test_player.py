"""Regression checks for real MCP transport, feedback control and bounded input."""
import base64
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

import cv2
import numpy as np
from devices import checked_pad
from fixture import start_fixture

ROOT = Path(__file__).resolve().parent
CENTER = """
def center():
    for i in range(160):
        next_frame()
        dot = color_blob([0, 0.25, 1, 0.8], [245,210,0], [255,230,10])
        if not dot:
            return 'lost'
        error = dot['x'] - 0.5
        if abs(error) < .025:
            return 'centered'
        set_pad({'rx': min(.8, max(.16, error * 4))})
    return 'gave up'
center()
"""


class ControlTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.p = start_fixture(self.stack, self.root)
        self.frame_id = json.loads(self.p.observe()[0]["text"])["frame"]

    def test_feedback_and_memory(self):
        self.p.save_routine("center", CENTER)
        self.p.routine(name="center", timeout_ms=4200)
        self.assertEqual(self.p.report["result"], "centered", self.p.report)
        self.assertLess(abs(self.p.pad.x - 160), 9)
        self.assertEqual(self.p.pad.velocity, 0)
        self.p.remember("Explore", self.frame_id, "Marker seen.")
        with self.assertRaises(ValueError):
            self.p.remember("unsupported", 999999)

    def test_inspect_routine_is_read_only(self):
        source = json.loads((ROOT / "runs/routines.json").read_text())["drive_short"]
        self.p.save_routine("drive_short", source)
        self.p.start(2)
        before = (self.p.serial, self.p.active, self.p.deadline, self.p.release_at,
                  self.p.report.copy(), self.p.routines.copy(), self.p.library_path.read_bytes(),
                  list(self.p.pad.sent), self.p.pad.velocity)
        inspected = json.loads(self.p.inspect_routine("drive_short")[0]["text"])
        self.assertEqual(inspected["name"], "drive_short")
        self.assertEqual(inspected["code"], source)
        self.assertIn("inputs", inspected["usage"])
        for key in ("frames", "turn", "gas", "reverse"):
            self.assertIn(f'args["{key}"]', inspected["code"])
        after = (self.p.serial, self.p.active, self.p.deadline, self.p.release_at,
                 self.p.report.copy(), self.p.routines.copy(), self.p.library_path.read_bytes(),
                 list(self.p.pad.sent), self.p.pad.velocity)
        self.assertEqual(after, before)

    def test_inspect_unknown_routine(self):
        for name in ("missing", "../routines.json", None, []):
            with self.assertRaisesRegex(ValueError, "Unknown saved routine"):
                self.p.inspect_routine(name)
        self.assertEqual(self.p.pad.sent, [])

    def test_templates_from_observation(self):
        self.p.routine(code="t=template([.71,.44,.79,.56],args['id']); next_frame(); match(t,[.4,.25,1,.75])['score']",
                       inputs={"id":self.frame_id})
        self.assertGreater(float(self.p.report["result"]), .98)

    def test_cancel_prevents_late_write(self):
        self.p.routine(code="while True:\n next_frame()\n set_pad({'rx':1})", background=True)
        deadline = time.monotonic()+1.5
        while not self.p.pad.velocity and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertEqual(self.p.pad.velocity, 1)
        self.p.stop()
        count = len(self.p.pad.sent)
        time.sleep(.15)
        self.assertEqual(len(self.p.pad.sent), count)
        self.assertEqual(self.p.pad.velocity, 0)

    def test_deadline_and_denied_host_access(self):
        self.p.routine(code="set_pad({'rx':1});\nwhile True: pass", timeout_ms=250)
        self.assertNotEqual(self.p.report["status"], "complete")
        self.assertEqual(self.p.pad.velocity, 0)
        self.p.routine(code="open('C:/Windows/win.ini').read()")
        self.assertNotEqual(self.p.report["status"], "complete")

    def test_stream_loss_releases(self):
        self.p.routine(code="while True:\n next_frame()\n set_pad({'rx':1},500)", background=True)
        time.sleep(.22)
        self.p.frames.fail("stream disconnected")
        time.sleep(.15)
        self.assertEqual(self.p.pad.velocity, 0)
        self.assertFalse(self.p.active)

    def test_hud_interrupt(self):
        self.p.routine(code="while True:\n next_frame()\n set_pad({'rx':1})",
                       background=True, stop_text="new instruction")
        time.sleep(.15)
        with self.p.journal.lock:
            self.p.journal.events.append({"frame":self.p.frames.get().id,"text":"NEW instruction arrived"})
        self.p.worker.join(1)
        self.assertFalse(self.p.active)
        self.assertEqual(self.p.pad.velocity, 0)
        self.assertIn("HUD interrupt", self.p.report["result"])

    def test_action_limits_and_release(self):
        for state in ({"lx":float("nan")},{"r2":-1},{"buttons":["unknown"]}):
            with self.assertRaises(ValueError):
                checked_pad(state)
        self.p.act([dict(rx=.3,buttons=["cross"],ms=80)], settle_ms=0)
        self.assertEqual(self.p.pad.sent[-1]["buttons"], ["cross"])
        self.assertEqual(self.p.pad.velocity, 0)
        self.assertGreater(self.p.frames.get().id, self.frame_id)


class ProtocolTest(unittest.TestCase):
    def test_trial_inputs_and_saved_routines(self):
        with tempfile.TemporaryDirectory() as root, ExitStack() as stack:
            baseline_library = Path(root) / "routines.json"
            baseline_library.write_text('{"coast":"0"}', encoding="utf-8")
            game = start_fixture(stack, root, action_review=True)
            first = json.loads(game.observe()[0]["text"])["frame"]
            game.remember("Reach the dock", first)
            game.save_routine("coast", "42")
            self.assertEqual(json.loads(baseline_library.read_text()), {"coast":"0"})
            self.assertEqual(json.loads(game.library_path.read_text()), {"coast":"42"})
            for response in (
                game.act([{"rx":.25, "ms":480}], settle_ms=100),
                game.routine(code="for i in range(16):\n next_frame()\n set_pad({'rx':-.25})"),
            ):
                state, before, _, current, _ = response
                state = json.loads(state["text"])
                label = json.loads(before["text"])
                self.assertEqual(state["memory"]["objective"], "Reach the dock")
                self.assertGreater(label["ms_ago"], 325)
                self.assertEqual(json.loads(current["text"])["current_frame"], state["frame"])
                with (game.journal.folder / "events.jsonl").open() as file:
                    inputs = [r for line in file if (r := json.loads(line))["kind"] == "pad"
                              and r["job"] == state["job"]["job"]]
                self.assertLessEqual(label["before_input_frame"], inputs[0]["frame"])
                self.assertLessEqual(inputs[-1]["frame"], state["frame"])
                self.assertEqual(game.pad.velocity, 0)
            self.assertIn("earlier_frame", json.loads(game.observe(history_ms=300)[1]["text"]))

    def test_stdio_roundtrip(self):
        with tempfile.TemporaryDirectory() as root:
            proc = subprocess.Popen([sys.executable, str(ROOT/"server.py"), "--fixture", "--runs", root],
                                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                    encoding="utf-8")
            def call(i, method, params):
                proc.stdin.write(json.dumps(dict(jsonrpc="2.0",id=i,method=method,params=params))+"\n")
                proc.stdin.flush()
                reply = json.loads(proc.stdout.readline())
                self.assertEqual(reply["id"], i)
                return reply["result"]
            try:
                self.assertIn("tools",call(1,"initialize",{"protocolVersion":"2025-06-18"})["capabilities"])
                listed = call(2,"tools/list",{})["tools"]
                self.assertEqual(len(listed),7)
                inspector = next(t for t in listed if t["name"] == "inspect_routine")
                self.assertEqual(inspector["inputSchema"]["required"], ["name"])
                result = call(3,"tools/call",{"name":"observe","arguments":{"crops":[[.2,.2,.8,.8]]}})
                data = base64.b64decode(result["content"][-1]["data"])
                self.assertEqual(cv2.imdecode(np.frombuffer(data,np.uint8),1).shape[:2],(108,192))
                result = call(4,"tools/call",{"name":"run_controller","arguments":{"code":CENTER,"timeout_ms":4200}})
                self.assertEqual(json.loads(result["content"][0]["text"])["job"]["result"],"centered")
                self.assertNotIn("before_input_frame", "".join(b.get("text", "") for b in result["content"]))
                call(5,"tools/call",{"name":"save_routine","arguments":{"name":"center","code":CENTER}})
                result = call(6,"tools/call",{"name":"inspect_routine","arguments":{"name":"center"}})
                self.assertNotIn("isError", result)
                self.assertEqual(json.loads(result["content"][0]["text"])["code"], CENTER)
                result = call(7,"tools/call",{"name":"inspect_routine","arguments":{"name":"missing"}})
                self.assertTrue(result["isError"])
                self.assertIn("Unknown saved routine", result["content"][0]["text"])
            finally:
                proc.stdin.close()
                proc.wait(8)
                errors = proc.stderr.read()
                proc.stderr.close()
                proc.stdout.close()
                self.assertEqual(proc.returncode,0,errors)
            self.assertTrue(list(Path(root).glob("simulated/*/events.jsonl")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
