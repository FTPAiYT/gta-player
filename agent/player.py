"""Owns the controller. Only the current job can write to the virtual device."""
import base64
from collections import deque
import ctypes
import json
import re
import threading
import time

import cv2
import numpy as np
from pydantic_monty import Monty

from devices import checked_pad, region
from journal import jpeg


def integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in [{low}, {high}].")
    return value


def image_block(image, width=None):
    return {"type": "image", "mimeType": "image/jpeg",
            "data": base64.b64encode(jpeg(image, width)).decode("ascii")}


def text_block(value):
    return {"type": "text", "text": json.dumps(value, ensure_ascii=True, default=str)}


class Player:
    def __init__(self, frames, pad, journal, hotkey=True, action_review=False):
        self.frames, self.pad, self.journal = frames, pad, journal
        self.hotkey = hotkey
        self.action_review = action_review
        self.lock = threading.RLock()
        self.quit = threading.Event()
        self.paused = False
        self.serial = 0
        self.deadline = self.release_at = 0
        self.active = False
        self.worker = None
        self.report = {"status": "idle"}
        baseline_library = journal.folder.parent / "routines.json"
        self.library_path = journal.folder / "routines.json" if action_review else baseline_library
        self.routines = (json.loads(baseline_library.read_text(encoding="utf-8"))
                         if baseline_library.exists() else {})
        if action_review:
            journal.log("experiment", name="action_review")
        self.saved_frames = deque(maxlen=12)
        self.seen = False
        self.pool_context = Monty(min_processes=1, max_processes=1, request_timeout=3)
        self.pool = self.pool_context.__enter__()
        self.watch = threading.Thread(target=self.watchdog, daemon=True)
        self.watch.start()

    def watchdog(self):
        while not self.quit.wait(.015):
            with self.lock:
                if self.hotkey and ctypes.windll.user32.GetAsyncKeyState(0x77) & 0x8000:  # F8
                    if not self.paused:
                        self.paused = True
                        self.stop("F8 pressed; restart the player to resume")
                now = time.monotonic()
                f = self.frames.latest
                if self.active and (now >= self.deadline or self.frames.error or not f or now - f.at > .7):
                    self.stop("deadline or stream loss")
                elif self.release_at and now >= self.release_at:
                    self.release()

    def release(self):
        self.pad.neutral()
        if self.release_at:
            self.journal.log("neutral")
        self.release_at = 0

    def stop(self, reason="stopped"):
        with self.lock:
            self.serial += 1
            self.active = False
            self.release()
            self.report = {"status": reason}

    def start(self, seconds):
        with self.lock:
            if self.paused or self.quit.is_set():
                raise RuntimeError("Player stopped by operator.")
            if not self.seen:
                raise RuntimeError("Call observe first to identify the game screen.")
            self.frames.get()
            self.stop("replaced")
            self.active = True
            self.deadline = time.monotonic() + seconds
            self.report = {"status": "running", "job": self.serial}
            return self.serial

    def check(self, job):
        if not self.active or job != self.serial or time.monotonic() >= self.deadline:
            raise RuntimeError("Job ended or was interrupted.")
        return self.frames.get()

    def send(self, job, values, duration):
        state = checked_pad(values)
        with self.lock:
            f = self.check(job)
            self.release_at = min(time.monotonic() + duration, self.deadline)
            self.pad.send(state)
            self.journal.log("pad", job=job, frame=f.id, state=state, expires=self.release_at)

    def finish(self, job, status, result=None):
        with self.lock:
            if self.serial == job:
                self.active = False
                self.release()
                self.report = {"job": job, "status": status, "result": result}
                self.journal.log("job_end", **self.report)

    def observe(self, crops=None, history_ms=350):
        return self._observation(crops, history_ms)

    def _observation(self, crops, history_ms, before=None):
        integer(history_ms, 0, 5000, "history_ms")
        f = self.frames.get()
        crops = crops or []
        if len(crops) > 4:
            raise ValueError("At most four crops per observation.")
        if before is None:
            with self.frames.condition:
                past = min(self.frames.history, key=lambda p: abs(f.at - history_ms / 1000 - p.at), default=f)
        else:
            past = before
        h, w = f.bgr.shape[:2]
        with self.lock, self.journal.lock:
            self.saved_frames.append(f)
            state = dict(frame=f.id, width=w, height=h, age_ms=round((time.monotonic()-f.at)*1000),
                         job=self.report.copy(), paused=self.paused, memory=self.journal.memory.copy(),
                         ocr_enabled=self.journal.ocr, recent_hud=list(self.journal.events)[-10:],
                         routines=list(self.routines), recording=str(self.journal.folder))
        for shot in (past, f) if history_ms else (f,):
            path = self.journal.folder / f"observed-{shot.id:08}.jpg"
            if not path.exists():
                path.write_bytes(jpeg(shot.bgr, quality=90))
        self.journal.log("observation", frame=f.id, captured=f.at,
                         earlier=past.id if history_ms else None, crops=crops)
        body = [text_block(state)]
        if history_ms and past.id != f.id:
            label = "before_input_frame" if before is not None else "earlier_frame"
            body += [text_block({label: past.id, "ms_ago": round((f.at-past.at)*1000)}),
                     image_block(past.bgr, 680)]
        body += [text_block({"current_frame": f.id}), image_block(f.bgr, 1200)]
        for box in crops:
            body += [text_block({"crop_of": f.id, "box": box}), image_block(region(f.bgr, box)[0])]
        self.seen = True
        return body

    def act(self, steps, settle_ms=120):
        if not isinstance(steps, list) or not 1 <= len(steps) <= 32:
            raise ValueError("Use one to 32 steps.")
        integer(settle_ms, 0, 3500, "settle_ms")
        schedule = []
        for step in steps:
            ms = integer(step["ms"], 15, 2000, "ms")
            schedule.append((ms/1000, checked_pad({k:v for k,v in step.items() if k != "ms"})))
        total = sum(d for d,_ in schedule)
        if total > 8:
            raise ValueError("Sequence exceeds eight seconds.")
        job = self.start(total + 1)
        try:
            before = self.frames.get() if self.action_review else None
            for duration, state in schedule:
                self.send(job, state, duration)
                end = time.monotonic() + duration
                while time.monotonic() < end:
                    self.check(job)
                    time.sleep(min(.01, max(0, end-time.monotonic())))
        finally:
            self.finish(job, "actions ended")
        baseline = self.frames.get().id
        time.sleep(settle_ms/1000)
        self.frames.get(baseline)
        return self._observation(None, 350, before)

    def inspect_routine(self, name):
        """Return saved source without executing it or changing the current job."""
        if not isinstance(name, str) or name not in self.routines:
            raise ValueError("Unknown saved routine. Use a name listed by observe.")
        return [text_block(dict(
            name=name, code=self.routines[name],
            usage="Call run_controller with this name. Supply the values referenced by args "
                  "in the source through its inputs object; check the code for required keys "
                  "and defaults. Inspection does not execute or validate the routine.",
        ))]

    def save_routine(self, name, code):
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name) or not isinstance(code,str) or len(code) > 16000:
            raise ValueError("Use a lowercase routine name and at most 16000 code characters.")
        library = {**self.routines, name: code}
        tmp = self.library_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(library, indent=2), encoding="utf-8")
        tmp.replace(self.library_path)
        self.routines = library
        self.journal.log("routine_saved", name=name, code=code)
        return [text_block({"saved": name})]

    def remember(self, objective, evidence_frame, note=""):
        if len(objective) > 600 or len(note) > 1200:
            raise ValueError("Memory entry too long.")
        with self.lock, self.journal.lock:
            evidence = {f.id for f in self.saved_frames} | {e["frame"] for e in self.journal.events}
            if evidence_frame not in evidence:
                raise ValueError("Use an observed frame ID or recent HUD evidence.")
            self.journal.memory = dict(objective=objective, evidence_frame=evidence_frame, note=note)
            self.journal.log("memory", **self.journal.memory)
        return [text_block(self.journal.memory)]

    def routine(self, code=None, name=None, timeout_ms=3000, background=False, inputs=None, stop_text=None):
        integer(timeout_ms, 100, 15000, "timeout_ms")
        if bool(code) == bool(name):
            raise ValueError("Supply exactly one of code or saved name.")
        source = code or self.routines[name]
        if not isinstance(source, str) or len(source) > 16000:
            raise ValueError("Routine exceeds 16000 characters.")
        if not isinstance(inputs or {}, dict) or len(json.dumps(inputs)) > 12000:
            raise ValueError("inputs must be a small JSON object.")
        if stop_text is not None and (not isinstance(stop_text, str) or len(stop_text) > 180):
            raise ValueError("stop_text must be a short substring.")
        # A previous controller relinquishes the device before the next worker starts.
        self.stop("replaced")
        if self.worker and self.worker.is_alive():
            self.worker.join(3.5)
            if self.worker.is_alive():
                raise RuntimeError("Previous routine is finishing. Observe and retry.")
        job = self.start(timeout_ms/1000)
        initial = self.frames.get()
        self.journal.log("routine", job=job, name=name, code=source, inputs=inputs)

        def execute():
            try:
                sdk = RoutineAPI(self, job, initial, stop_text)
                limits = dict(max_feed_duration_secs=timeout_ms/1000, max_turn_duration_secs=.4,
                              max_memory=12*1024*1024, max_suspensions=2400, max_total_sleep_secs=0)
                with self.pool.checkout(limits=limits) as session:
                    output = session.feed_run(source, inputs={"args": inputs or {}},
                                              external_lookup=sdk.functions(), print_callback=lambda *_: None)
                result = str(output)[:1500]
                self.finish(job, "complete", result)
            except Exception as exc:
                self.finish(job, "interrupted or failed", str(exc)[:1500])

        self.worker = threading.Thread(target=execute, daemon=True)
        self.worker.start()
        if background:
            return [text_block({"started": job, "timeout_ms": timeout_ms})]
        self.worker.join(timeout_ms/1000 + 1)
        if self.worker.is_alive():
            self.stop("routine timed out")
        return self._observation(None, 200, initial if self.action_review else None)

    def close(self):
        self.quit.set()
        self.stop("closed")
        self.watch.join(1)
        if self.worker:
            self.worker.join(3.5)
        self.pool_context.__exit__(None, None, None)


class RoutineAPI:
    def __init__(self, player, job, initial, stop_text):
        self.player, self.job = player, job
        self.frame = initial
        self.started = initial.id
        self.stop_text = (stop_text or "").casefold()
        self.templates = []

    def functions(self):
        return {name: getattr(self, name) for name in
                ("next_frame", "set_pad", "rgb", "color_blob", "template", "match", "hud", "sample_grid")}

    def guard(self):
        self.player.check(self.job)
        if self.stop_text and any(self.stop_text in e["text"].casefold() for e in self.hud()):
            raise RuntimeError("HUD interrupt: " + self.stop_text)

    def next_frame(self):
        self.guard()
        self.frame = self.player.frames.get(self.frame.id, .7)
        self.guard()
        return self.frame.id

    def set_pad(self, state, lease_ms=180):
        self.guard()
        self.player.send(self.job, state, integer(lease_ms, 15, 500, "lease_ms")/1000)

    def hud(self):
        with self.player.journal.lock:
            return [e.copy() for e in self.player.journal.events if e["frame"] > self.started][-12:]

    def rgb(self, x, y):
        if not 0 <= x <= 1 or not 0 <= y <= 1:
            raise ValueError("Pixel coordinates must be in [0,1].")
        h,w = self.frame.bgr.shape[:2]
        return self.frame.bgr[round(y*(h-1)), round(x*(w-1)), ::-1].tolist()

    def sample_grid(self, box, cols, rows):
        integer(cols, 1, 48, "cols")
        integer(rows, 1, 48, "rows")
        roi = region(self.frame.bgr, box)[0]
        return cv2.resize(roi, (cols, rows), interpolation=cv2.INTER_AREA)[:,:,::-1].tolist()

    def color_blob(self, box, rgb_low, rgb_high, min_pixels=4):
        """Return the largest connected color region's global normalized centroid."""
        integer(min_pixels, 1, 1000000, "min_pixels")
        for triple in (rgb_low, rgb_high):
            if len(triple) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in triple):
                raise ValueError("RGB bounds must contain three integers from 0 to 255.")
        img, x, y = region(self.frame.bgr, box)
        mask = cv2.inRange(img, tuple(rgb_low[::-1]), tuple(rgb_high[::-1]))
        count, _, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if count < 2:
            return None
        index = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        area = int(stats[index, cv2.CC_STAT_AREA])
        if area < min_pixels:
            return None
        h, w = self.frame.bgr.shape[:2]
        return dict(x=(x+centers[index,0])/w, y=(y+centers[index,1])/h, pixels=area)

    def template(self, box, frame_id=None):
        # Anchor the patch to the exact observation that prompted the model's request.
        frame = self.frame
        if frame_id is not None:
            with self.player.lock:
                frame = next((f for f in reversed(self.player.saved_frames) if f.id == frame_id), None)
            if frame is None:
                raise ValueError("Frame expired; observe again.")
        patch = region(frame.bgr, box)[0]
        if len(self.templates) >= 8 or patch.shape[0]*patch.shape[1] > 100000:
            raise ValueError("Use up to eight small templates.")
        if max(cv2.meanStdDev(patch)[1].flat) < 3:
            raise ValueError("Template lacks texture; use color_blob instead.")
        self.templates.append(patch.copy())
        return len(self.templates)-1

    def match(self, handle, box=(0,0,1,1)):
        integer(handle, 0, len(self.templates)-1, "template handle")
        patch = self.templates[handle]
        img, x, y = region(self.frame.bgr, box)
        ph, pw = patch.shape[:2]
        if ph > img.shape[0] or pw > img.shape[1]:
            raise ValueError("Search region is smaller than template.")
        scores = cv2.matchTemplate(img, patch, cv2.TM_CCOEFF_NORMED)
        _, score, _, (cx,cy) = cv2.minMaxLoc(scores)
        h,w = self.frame.bgr.shape[:2]
        return dict(x=(x+cx+pw/2)/w, y=(y+cy+ph/2)/h, score=score)
