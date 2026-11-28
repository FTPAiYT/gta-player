"""Windows window selection, bounded stream history and full-state DS4 output."""
import ctypes as ct
from ctypes import wintypes as win
from collections import deque
from dataclasses import dataclass
import math
from contextlib import contextmanager
from pathlib import Path
import threading
import time

import cv2
import numpy as np


def chiaki_windows():
    user, kernel = ct.windll.user32, ct.windll.kernel32
    user.IsWindowVisible.argtypes = [win.HWND]
    user.GetWindowThreadProcessId.argtypes = [win.HWND, ct.POINTER(win.DWORD)]
    user.GetWindowTextW.argtypes = [win.HWND, win.LPWSTR, ct.c_int]
    user.GetClientRect.argtypes = [win.HWND, ct.POINTER(win.RECT)]
    kernel.OpenProcess.argtypes = [win.DWORD, win.BOOL, win.DWORD]
    kernel.OpenProcess.restype = win.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [win.HANDLE, win.DWORD, win.LPWSTR, ct.POINTER(win.DWORD)]
    kernel.CloseHandle.argtypes = [win.HANDLE]
    windows = []

    @ct.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
    def visit(hwnd, _):
        if not user.IsWindowVisible(hwnd):
            return True
        pid = win.DWORD()
        user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        handle = kernel.OpenProcess(0x1000, False, pid)
        if handle:
            try:
                path, size = ct.create_unicode_buffer(32768), win.DWORD(32768)
                if kernel.QueryFullProcessImageNameW(handle, 0, path, ct.byref(size)):
                    if Path(path.value).name.lower() in {"chiaki.exe", "chiaki-ng.exe"}:
                        title = ct.create_unicode_buffer(512)
                        user.GetWindowTextW(hwnd, title, len(title))
                        rect = win.RECT()
                        user.GetClientRect(hwnd, ct.byref(rect))
                        if rect.right > 100 and rect.bottom > 100 and title.value:
                            windows.append((int(hwnd), title.value, rect.right * rect.bottom))
            finally:
                kernel.CloseHandle(handle)
        return True

    user.EnumWindows(visit, 0)
    return sorted(windows, key=lambda item: -item[2])


@contextmanager
def exclusive_controller():
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ct.c_void_p, win.BOOL, win.LPCWSTR]
    kernel.CreateMutexW.restype = win.HANDLE
    kernel.CloseHandle.argtypes = [win.HANDLE]
    mutex = kernel.CreateMutexW(None, False, r"Local\ChiakiAstraGamepad")
    error = ct.get_last_error()
    if not mutex:
        raise ct.WinError(error)
    try:
        if error == 183:  # ERROR_ALREADY_EXISTS
            raise RuntimeError("Another live player owns the controller. Close that session first.")
        yield
    finally:
        kernel.CloseHandle(mutex)


@dataclass(frozen=True)
class Frame:
    id: int
    at: float
    bgr: np.ndarray


class Frames:
    def __init__(self):
        self.condition = threading.Condition()
        self.latest = None
        self.history = deque(maxlen=24)  # 6 seconds at four snapshots/second
        self.error = None
        self.sequence = 0

    def publish(self, bgr):
        with self.condition:
            now = time.monotonic()
            self.sequence += 1
            self.latest = Frame(self.sequence, now, bgr)
            if not self.history or now - self.history[-1].at >= .24:
                self.history.append(self.latest)
            self.condition.notify_all()

    def fail(self, message):
        with self.condition:
            self.error = message
            self.condition.notify_all()

    def get(self, after=0, timeout=1.0):
        with self.condition:
            self.condition.wait_for(lambda: self.error or (self.latest and self.latest.id > after), timeout)
            if self.error:
                raise RuntimeError(self.error)
            frame = self.latest
            if not frame or frame.id <= after or time.monotonic() - frame.at > 1:
                raise RuntimeError("No fresh video from Chiaki. Restore the stream window and reconnect.")
            return frame


class WindowCapture:
    def __init__(self, frames, hwnd):
        from windows_capture import WindowsCapture
        self.frames = frames
        self.hwnd = hwnd
        self.capture = WindowsCapture(window_hwnd=hwnd, cursor_capture=False)
        self.last_copy = 0.0

        @self.capture.event
        def on_frame_arrived(frame, capture_control):
            try:
                now = time.monotonic()
                if now - self.last_copy < .028:
                    return
                self.last_copy = now
                bgr = cv2.cvtColor(frame.frame_buffer, cv2.COLOR_BGRA2BGR)
                # Bound retained pixel memory even on a 4K desktop.
                h, w = bgr.shape[:2]
                scale = min(1.0, 1920 / w, 1080 / h)
                if scale < 1:
                    bgr = cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                frames.publish(bgr)
            except Exception as exc:
                frames.fail(f"Window capture failed: {exc}")
                capture_control.stop()

        @self.capture.event
        def on_closed():
            frames.fail("The captured Chiaki window closed. Restart the player after reconnecting.")

        self.control = self.capture.start_free_threaded()

    def close(self):
        self.control.stop()


BUTTONS = {
    "cross": "CROSS", "circle": "CIRCLE", "square": "SQUARE", "triangle": "TRIANGLE",
    "l1": "SHOULDER_LEFT", "r1": "SHOULDER_RIGHT", "l3": "THUMB_LEFT", "r3": "THUMB_RIGHT",
    "options": "OPTIONS", "touchpad": None,
}
DPAD = ("neutral", "up", "up_right", "right", "down_right", "down", "down_left", "left", "up_left")
AXES = ("lx", "ly", "rx", "ry", "l2", "r2")


def checked_pad(values):
    if not isinstance(values, dict) or set(values) - set(AXES) - {"buttons", "dpad"}:
        raise ValueError("Use lx,ly,rx,ry,l2,r2,buttons,dpad.")
    result = {}
    for axis in AXES:
        v = values.get(axis, 0)
        lower = 0 if axis in ("l2", "r2") else -1
        if type(v) not in (int, float) or not math.isfinite(v) or not lower <= v <= 1:
            raise ValueError(f"{axis} must be in [{lower},1]")
        result[axis] = float(v)
    buttons = values.get("buttons", [])
    if not isinstance(buttons, list) or any(b not in BUTTONS for b in buttons):
        raise ValueError(f"buttons must be a list from {list(BUTTONS)}")
    direction = values.get("dpad", "neutral")
    if direction not in DPAD:
        raise ValueError(f"dpad must be one of {DPAD}")
    return dict(result, buttons=buttons, dpad=direction)


class VirtualPad:
    def __init__(self):
        import vgamepad as vg
        self.vg = vg
        self.device = vg.VDS4Gamepad()

    def send(self, state):
        d, vg = self.device, self.vg
        d.reset()
        d.left_joystick_float(state["lx"], state["ly"])
        d.right_joystick_float(state["rx"], state["ry"])
        for name in state["buttons"]:
            if name == "touchpad":
                d.press_special_button(vg.DS4_SPECIAL_BUTTONS.DS4_SPECIAL_BUTTON_TOUCHPAD)
            else:
                d.press_button(getattr(vg.DS4_BUTTONS, "DS4_BUTTON_" + BUTTONS[name]))
        for axis, side in (("l2", "LEFT"), ("r2", "RIGHT")):
            getattr(d, side.lower() + "_trigger_float")(state[axis])
            if state[axis] > 0:
                d.press_button(getattr(vg.DS4_BUTTONS, "DS4_BUTTON_TRIGGER_" + side))
        hat = DPAD.index(state["dpad"])
        d.directional_pad(8 if hat == 0 else hat - 1)
        d.update()

    def neutral(self):
        self.device.reset()
        self.device.update()


def region(image, box):
    """Coordinates are screen fractions [left,top,right,bottom]."""
    if len(box) != 4 or not all(type(n) in (int, float) and 0 <= n <= 1 for n in box):
        raise ValueError("Use a normalized [left,top,right,bottom] crop.")
    h, w = image.shape[:2]
    x, y, r, b = (round(n * size) for n, size in zip(box, (w, h, w, h)))
    if r <= x or b <= y:
        raise ValueError("Crop is empty.")
    return image[y:b, x:r], x, y
