"""Capture evidence while the model is thinking, including transient HUD text."""
from collections import deque
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

import cv2
from devices import region


HUD = {
    "objective_or_dialogue": (.17, .70, .86, .98),
    "help": (.01, .02, .43, .26),
    "interaction": (.62, .67, .99, .98),
}


def jpeg(image, width=None, quality=83):
    if width and image.shape[1] > width:
        scale = width / image.shape[1]
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("Could not encode frame.")
    return data.tobytes()


class Journal:
    def __init__(self, root, frames, ocr=True, run_id=None):
        if run_id is not None:
            datetime.strptime(run_id, "%Y%m%d-%H%M%S-%f")
        self.folder = Path(root) / (run_id or datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        self.folder.mkdir(parents=True, exist_ok=run_id is not None)
        self.frames = frames
        self.lock = threading.RLock()
        self.logfile = (self.folder / "events.jsonl").open("a", encoding="utf-8", buffering=1)
        self.events = deque(maxlen=50)
        self.memory = {}
        self.halt = threading.Event()
        self.tesseract = shutil.which("tesseract") or r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        self.ocr = ocr and Path(self.tesseract).is_file()
        self.threads = []
        for target in ([self.record_frames, self.read_hud] if self.ocr else [self.record_frames]):
            t = threading.Thread(target=target, daemon=True)
            t.start()
            self.threads.append(t)

    def log(self, kind, **data):
        with self.lock:
            self.logfile.write(json.dumps(dict(t=time.monotonic(), kind=kind, **data), ensure_ascii=True) + "\n")

    def record_frames(self):
        """Sampled JPEG timeline indexed by frame id rather than a fixed playback clock."""
        last = 0
        while not self.halt.is_set():
            try:
                f = self.frames.get(last, .25)
                last = f.id
                name = f"frame-{f.id:08}.jpg"
                (self.folder / name).write_bytes(jpeg(f.bgr, 800, 68))
                self.log("frame", frame=f.id, captured=f.at, image=name)
            except RuntimeError:
                pass
            except OSError as exc:
                print(f"Frame recording stopped: {exc}", file=sys.stderr)
                return
            self.halt.wait(.45)

    def read_hud(self):
        # One OCR process reads all three bands. Line y coordinates retain source region.
        import numpy as np
        previous = {}
        last = 0
        while not self.halt.is_set():
            try:
                f = self.frames.get(last, .4)
                last = f.id
                strips, bounds, y = [], [], 0
                for name, box in HUD.items():
                    cut, _, _ = region(f.bgr, box)
                    gray = cv2.cvtColor(cut, cv2.COLOR_BGR2GRAY)
                    strip = cv2.resize(gray, (900, max(20, round(gray.shape[0] * 900 / gray.shape[1]))))
                    strips.extend([strip, np.zeros((22, 900), np.uint8)])
                    bounds.append((name, y, y + strip.shape[0]))
                    y += strip.shape[0] + 22
                png = cv2.imencode(".png", np.vstack(strips))[1].tobytes()
                process = subprocess.run(
                    [self.tesseract, "stdin", "stdout", "--psm", "11", "tsv"],
                    input=png, capture_output=True, timeout=4, creationflags=subprocess.CREATE_NO_WINDOW,
                )
                if process.returncode:
                    raise ValueError(process.stderr.decode(errors="replace")[-300:])
                words = {name: [] for name in HUD}
                for line in process.stdout.decode("utf-8", "replace").splitlines()[1:]:
                    cells = line.split("\t", 11)
                    if len(cells) != 12 or cells[0] != "5" or float(cells[10]) < 65:
                        continue
                    center = int(cells[7]) + int(cells[9]) / 2
                    for name, top, bottom in bounds:
                        if top <= center < bottom:
                            words[name].append(cells[11])
                for name, tokens in words.items():
                    text = " ".join(tokens).strip()[:450]
                    if len(text) >= 3 and text != previous.get(name):
                        event = dict(frame=f.id, region=name, text=text, captured=f.at)
                        with self.lock:
                            self.events.append(event)
                            self.log("hud", **event)
                        crop = region(f.bgr, HUD[name])[0]
                        (self.folder / f"hud-{f.id}-{name}.jpg").write_bytes(jpeg(crop))
                    previous[name] = text
            except RuntimeError:
                pass
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                self.log("ocr_error", error=str(exc))
            self.halt.wait(.2)

    def close(self):
        self.halt.set()
        for thread in self.threads:
            thread.join(5)
        with self.lock:
            self.logfile.close()
