"""Launch a scoped Codex session with the Chiaki gameplay MCP attached."""
import argparse
import contextlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from devices import chiaki_windows, Frames, WindowCapture, VirtualPad
from journal import jpeg
from transcript import Transcript, write_transcript

ROOT = Path(__file__).resolve().parent
MODEL = "gpt-6.2-astra"
PROMPT = """Play GTA on the connected PS5 using only the gta MCP tools for this task.
Begin with observe. Inspect the actual scene. If the Chiaki library, disconnected stream,
an unrelated game, or a black frame appears, stop without sending inputs and report it.
GTA can show a boatyard or another cinematic idle view with no HUD. A flashing connection-quality
icon is compatible with live video. When gameplay is visible, test with a short camera-stick nudge
and inspect the returned frames. In an idle cinematic, move the left stick forward for 1.5 seconds
to resume walking. Observe the scene after the walk before opening any menus. If the view looks frozen,
compare observations over a few seconds. On a slow stream, allow 2 seconds after an input for feedback.
If a short Back tap is missed in the pause menu, hold Circle for 1200 ms, then settle for 2200 ms.
Stop for a confirmed disconnection, a capture error, or repeated unresponsive inputs.
Start where the player is. When free roaming, choose a nearby interesting destination or visible
activity and explore. When a story activity or mission appears, follow its live instructions.
Keep the last confirmed objective in remember, anchored to the evidence frame. Interaction hints
are opportunities, not new assignments. On failure read the retry UI and recover. Recognize
completion from the game and continue in free roam. Read changing dialogue and instruction regions
using observe crops; OCR can misread both. Never infer a goal from OCR alone.
Use act for short combinations and menu inputs. For sustained movement, steering, tracking, or
timing, write small Python routines with run_controller, reacting to fresh frames with next_frame.
Use background for continuing a maneuver while inspecting progress. Begin each new type of control
with a short calibration. Compare before/after frames. Check orientation and speed before extending
the maneuver. Save working routines under reusable names. If multiple attempts have the same
outcome, inspect the map, prompt, camera or controls and try a different approach.
Use the frames returned by act and run_controller for the next decision. Batch compatible inputs
and reuse saved routines to reduce model round trips. Use the in-game pause menu if helpful.
Keep playing across objectives until the operator stops you,
the requested session time ends, the stream fails, or an actual blocker prevents progress.
When choosing a new destination or changing your plan, give the spectator one short public update
about what you are trying to do. Continue playing immediately. Skip commentary for individual presses.
If observe reports paused, stop the session. On exit call stop."""


def codex_args(exe, args, run_id=None):
    server_args = [str(ROOT/"server.py")]
    if args.command == "check-model":
        server_args.append("--fixture")
    if args.hwnd:
        server_args += ["--hwnd", str(args.hwnd)]
    if args.no_ocr:
        server_args.append("--no-ocr")
    if args.action_review:
        server_args.append("--action-review")
    if run_id:
        server_args += ["--run-id", run_id]
    config = {
        "service_tier":"priority",
        "model_reasoning_effort":"low",
        "mcp_servers.gta.command":str(Path(sys.executable)),
        "mcp_servers.gta.args":server_args,
        "mcp_servers.gta.tool_timeout_sec":30,
        "mcp_servers.gta.required":True,
        "mcp_servers.gta.default_tools_approval_mode":"approve",
    }
    flags = []
    for key, value in config.items():
        flags.extend(["-c", f"{key}={json.dumps(value)}"])
    return [exe, "exec", "--ephemeral", "--ignore-user-config", "--model", args.model, "--sandbox", "read-only",
            "--skip-git-repo-check", "-C", str(ROOT), *flags, *(["--json"] if run_id else []), "-"]


def run_with_updates(command, prompt, env, folder):
    # Journal only completed public assistant messages. MCP events can contain large images.
    transcript = Transcript(folder)
    with (folder / "updates.jsonl").open("x", encoding="utf-8", buffering=1) as log:
        def publish(kind, **fields):
            row = dict(kind=kind, at=datetime.now(timezone.utc).isoformat(), **fields)
            log.write(json.dumps(row, ensure_ascii=True) + "\n")
            try:
                transcript.read()
                write_transcript(folder / "transcript.md", [transcript])
            except OSError as exc:
                print(f"Transcript write failed: {exc}", file=sys.stderr, flush=True)

        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              encoding="utf-8", errors="replace", env=env) as process:
            try:
                process.stdin.write(prompt)
                process.stdin.close()
                for line in process.stdout:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    kind = event.get("type")
                    item = event.get("item") or {}
                    if kind == "item.completed" and item.get("type") == "agent_message":
                        message = item.get("text", "").strip()
                        if message:
                            publish("message", text=message)
                            print(message, flush=True)
                    elif kind == "error" or kind == "turn.failed":
                        print(event.get("message") or event.get("error"), file=sys.stderr, flush=True)
                return process.wait()
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait()
                publish("end", code=process.returncode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["play","doctor","preview","check-model"], nargs="?", default="play")
    parser.add_argument("--hwnd", type=int, help="Choose a Chiaki window when several are open")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--no-ocr", action="store_true")
    parser.add_argument("--action-review", action="store_true",
                        help="Trial: return a pre-input frame after each synchronous maneuver")
    parser.add_argument("--goal", help="Give this play session a destination or objective and end on completion")
    parser.add_argument("--prefer-cars", action="store_true", help="Prefer taking an available car for travel")
    args = parser.parse_args()
    exe = shutil.which("codex.exe") or shutil.which("codex")
    windows = chiaki_windows()
    if args.command == "doctor":
        import importlib.metadata as md
        for package in ("pydantic-monty","windows-capture","vgamepad","opencv-python"):
            print(package, md.version(package))
        print("Codex:", exe or "missing")
        print("OCR:", shutil.which("tesseract") or
              ("installed" if Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe").is_file() else "unavailable"))
        print("Visible Chiaki windows (handle, title, area):", windows)
        pad = VirtualPad()
        pad.neutral()
        print("Virtual DS4 attached and returned to neutral.")
        if exe:
            subprocess.run([exe, "login", "status"])
        return 0
    selected = [w for w in windows if args.hwnd is None or w[0] == args.hwnd]
    if args.command != "check-model" and len(selected) != 1:
        print("Open your PS5 stream in Chiaki-ng. If several windows appear, pass --hwnd NUMBER.", windows)
        return 2
    if selected:
        args.hwnd = selected[0][0]
    if args.command == "preview":
        frames = Frames()
        with contextlib.closing(WindowCapture(frames,args.hwnd)):
            frame = frames.get(timeout=6)
            path = ROOT/"runs"/"preview.jpg"
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(jpeg(frame.bgr))
            print(path)
        return 0
    if not exe:
        print("Install the Codex CLI and sign in with codex login.", file=sys.stderr)
        return 2
    status = subprocess.run([exe,"login","status"], capture_output=True, text=True)
    if status.returncode:
        print("The Codex CLI needs sign-in. Run codex login in your terminal, then launch again.")
        return 2
    if args.command == "check-model":
        prompt = """Use only the gta MCP tools. This is a synthetic controller test. Observe the scene.
Write and run a closed-loop routine that moves the yellow dot to within .025 of screen center using
positive rx to move it left. Use color_blob and next_frame. Report the initial and final x position,
then call stop and finish. Do not use shell tools."""
        print("Checking the model on the simulated scene.", flush=True)
    else:
        prompt = PROMPT
        if args.goal:
            prompt += ("\nFor this session the operator has chosen your objective. "
                       "Keep it as your goal and decide how to reach it. "
                       "Once the game shows you have achieved it, report the evidence, call stop, "
                       "and end the session.\nObjective: " + args.goal)
        if args.prefer_cars:
            prompt += ("\nFor travel in GTA, favor taking a nearby car and driving when it would "
                       "help you reach the destination. If a particular car is costing more time "
                       "than it saves, keep making progress toward your destination.")
        print("Starting", args.model, "on", selected[0][1], flush=True)
    if args.command == "play":
        print("Hold F8 to stop controller input. Ctrl+C ends the launcher.", flush=True)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if args.command == "play":
        run_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        folder = ROOT / "runs" / run_id
        folder.mkdir(parents=True)
        return run_with_updates(codex_args(exe, args, run_id), prompt, env, folder)
    return subprocess.run(codex_args(exe,args), input=prompt, encoding="utf-8", env=env).returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, OSError) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit(130)
