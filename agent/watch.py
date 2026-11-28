"""Read-only desktop viewer of the latest live player's public journal."""
from collections import deque
import ctypes
from datetime import datetime
from pathlib import Path
import time
import tkinter as tk
from transcript import Tail


RUNS = Path(__file__).resolve().parent / "runs"


def pad_description(state):
    parts = list(state.get("buttons", []))
    if state.get("dpad", "neutral") != "neutral":
        parts.append("D-pad " + state["dpad"].replace("_", " "))
    for key, negative, positive in (
        ("ly", "left stick forward", "left stick back"),
        ("lx", "left stick left", "left stick right"),
        ("rx", "camera left", "camera right"),
        ("ry", "camera up", "camera down"),
    ):
        value = state.get(key, 0)
        if abs(value) > .08:
            parts.append(negative if value < 0 else positive)
    for key in ("l2", "r2"):
        if state.get(key, 0) > .05:
            parts.append(f"{key.upper()} {state[key]:.0%}")
    return ", ".join(parts) or "controller neutral"


class RunStatus:
    def __init__(self, folder):
        self.folder = folder
        self.events = Tail(folder / "events.jsonl")
        self.updates = Tail(folder / "updates.jsonl")
        self.start = datetime.strptime(folder.name, "%Y%m%d-%H%M%S-%f").timestamp()
        self.first_tick = None
        self.notes = deque(maxlen=32)
        self.goal = ""
        self.routine = ""
        self.job = None
        self.action = "Waiting for a controller action"
        self.ended = False

    def read(self):
        for event in self.events.read():
            kind = event.get("kind")
            tick = event["t"]
            if self.first_tick is None:
                self.first_tick = tick
            if kind == "memory":
                self.goal = event.get("objective", "")
                note = event.get("note") or self.goal
                if note:
                    self.notes.append((self.start + tick - self.first_tick, "Saved note", note))
            elif kind == "routine":
                self.job = event["job"]
                self.routine = (event.get("name") or "custom routine").replace("_", " ")
            elif kind == "job_end":
                self.routine = ""
                self.job = None
            elif kind == "pad":
                description = pad_description(event["state"])
                self.action = f"{self.routine} · {description}" if event["job"] == self.job else description
        for entry in self.updates.read():
            if entry.get("kind") == "message" and entry.get("text"):
                when = datetime.fromisoformat(entry["at"].replace("Z", "+00:00")).timestamp()
                self.notes.append((when, "Astra", entry["text"]))
            elif entry.get("kind") == "end":
                self.ended = True

    def heartbeat(self):
        if self.ended:
            return "Session ended"
        try:
            age = time.time() - self.events.path.stat().st_mtime
        except FileNotFoundError:
            return "Starting"
        return "Live" if age < 6 else f"No new activity for {max(0, int(age))}s"


def latest_run(root):
    if root.exists():
        return max((p for p in root.glob("[0-9]" * 8 + "-" + "[0-9]" * 6 + "-" + "[0-9]" * 6)
                    if (p / "events.jsonl").is_file()), default=None)


def main():
    root = tk.Tk()
    root.withdraw()
    root.title("GTA Live")
    root.configure(bg="#182127")
    root.minsize(340, 280)
    root.geometry(f"410x375+{max(0, root.winfo_screenwidth()-435)}+48")
    bg, fg, dim, accent = "#182127", "#f2f5f4", "#a6b6bb", "#8de3c1"
    view = tk.Frame(root, bg=bg, padx=16, pady=12)
    view.pack(fill="both", expand=True)
    header = tk.Frame(view, bg=bg)
    header.pack(fill="x")
    tk.Label(header, text="GTA Live", font=("Segoe UI", 15, "bold"), bg=bg, fg=fg).pack(side="left")
    live = tk.StringVar(value="Waiting for a session")
    tk.Label(header, textvariable=live, bg=bg, fg=accent, font=("Segoe UI", 10)).pack(side="right")
    def field(label, variable):
        tk.Label(view, text=label, bg=bg, fg=dim, font=("Segoe UI", 9)).pack(anchor="w", pady=(7, 0))
        value = tk.Label(view, textvariable=variable, bg=bg, fg=fg, justify="left", anchor="w",
                         font=("Segoe UI", 10), wraplength=365)
        value.pack(fill="x")
        value.bind("<Configure>", lambda e: value.configure(wraplength=max(100, e.width - 5)))
    objective = tk.StringVar(value="Waiting for gameplay")
    action = tk.StringVar(value="—")
    field("Game objective", objective)
    field("Last controller action", action)
    tk.Label(view, text="Astra’s updates", bg=bg, fg=dim, font=("Segoe UI", 9)).pack(anchor="w", pady=(10, 3))
    feed = tk.Text(view, height=6, bg=bg, fg=fg, relief="flat", highlightthickness=0,
                   wrap="word", font=("Segoe UI", 11), state="disabled")
    feed.pack(fill="both", expand=True)
    feed.tag_configure("time", foreground=accent, font=("Segoe UI", 9))
    status = None
    prior_notes = None
    def refresh():
        nonlocal status, prior_notes
        try:
            folder = latest_run(RUNS)
            if folder and (not status or status.folder != folder):
                status = RunStatus(folder)
                prior_notes = None
            if status:
                status.read()
                live.set(status.heartbeat())
                objective.set(status.goal or "Free roam · no mission objective recorded")
                action.set(status.action)
                notes = tuple(sorted(status.notes, key=lambda n: n[0], reverse=True))
                if notes != prior_notes:
                    feed.configure(state="normal")
                    feed.delete("1.0", "end")
                    if not notes:
                        feed.insert("end", "Waiting for Astra’s first update.")
                    for when, who, message in notes:
                        stamp = datetime.fromtimestamp(when).strftime("%H:%M:%S")
                        feed.insert("end", f"{stamp}   {who}\n", "time")
                        feed.insert("end", message + "\n\n")
                    feed.configure(state="disabled")
                    prior_notes = notes
        except (OSError, ValueError) as exc:
            live.set(f"Waiting for log · {type(exc).__name__}")
        root.after(600, refresh)
    root.update_idletasks()
    # Display the companion without taking keyboard/game focus on startup.
    user = ctypes.windll.user32
    user.GetAncestor.restype = ctypes.c_void_p
    hwnd = ctypes.c_void_p(user.GetAncestor(ctypes.c_void_p(root.winfo_id()), 2))
    old = user.GetWindowLongW(hwnd, -20)
    user.SetWindowLongW(hwnd, -20, old | 0x08000000)  # WS_EX_NOACTIVATE
    root.wm_attributes("-topmost", True)
    root.deiconify()
    refresh()
    root.mainloop()


if __name__ == "__main__":
    main()
