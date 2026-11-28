"""Local newline-delimited MCP stdio server. Stdout is exclusively JSON-RPC."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import queue
import sys
import threading

from devices import BUTTONS, DPAD, Frames, VirtualPad, WindowCapture, chiaki_windows, exclusive_controller
from journal import Journal
from player import Player, text_block

ROOT = Path(__file__).resolve().parent
NUMBER = {"type": "number"}
STRING = {"type": "string"}
BOX = {"type":"array", "items": NUMBER, "minItems": 4, "maxItems": 4}


def obj(properties, required=()):
    return dict(type="object", properties=properties, required=list(required), additionalProperties=False)


def tool(name, description, properties, required=()):
    return dict(name=name, description=description, inputSchema=obj(properties, required))


PAD = {k: {"type":"number","minimum": -1 if k[-1] != "2" else 0, "maximum":1}
       for k in ("lx","ly","rx","ry","l2","r2")}
PAD.update(buttons={"type":"array","items":{"type":"string","enum":list(BUTTONS)}},
           dpad={"type":"string","enum":list(DPAD)}, ms={"type":"integer","minimum":15,"maximum":2000})

ROUTINE_HELP = (
    "Execute your Python source in a local Monty worker. Either code or a saved name. "
    "The final expression is the result. args is the inputs dict. next_frame() waits for a newer frame "
    "and returns its ID. set_pad(state, lease_ms=180) replaces the whole pad; refresh to keep holding. "
    "Use {'lx':..., 'ly':..., 'rx':..., 'ry':..., 'l2':..., 'r2':..., 'buttons':['cross'], "
    "'dpad':'up'}. Sticks right/down positive; triggers 0..1. "
    "Normalized image API: rgb(x,y); sample_grid(box,cols,rows) returns RGB rows; "
    "color_blob(box,rgb_low,rgb_high,min_pixels=4) returns {x,y,pixels} or None; "
    "template(box,frame_id=None) takes a patch from a returned observation; match(handle,box) returns "
    "{x,y,score}. box=[left,top,right,bottom] in [0,1]. hud() returns new OCR events. "
    "No host imports. Write loops and functions using these calls. Timeout 100..15000ms; "
    "background=true returns immediately. observe reports status. stop_text optionally interrupts on new OCR "
    "matching a substring. Input automatically releases on every exit. act or another routine replaces the job."
)
TOOLS = [
    tool("observe", "Inspect live Chiaki frames, objective memory, recent HUD text and current routine status. "
         "Use native-detail crops as normalized [left,top,right,bottom]. Images label current and earlier frames.",
         {"crops":{"type":"array","items":BOX,"maxItems":4},"history_ms":{"type":"integer","minimum":0,"maximum":5000}}),
    tool("act", "Send timed complete DS4 states; omitted fields release. Sticks right/down positive. "
         "Wait for post-action footage and return it. Sequence limit 8 seconds.",
         {"steps":{"type":"array","items":obj(PAD, ["ms"]),"minItems":1,"maxItems":32},
          "settle_ms":{"type":"integer","minimum":0,"maximum":3500}}, ["steps"]),
    tool("run_controller", ROUTINE_HELP, {"code":STRING,"name":STRING,"inputs":{"type":"object"},
         "timeout_ms":{"type":"integer","minimum":100,"maximum":15000},"background":{"type":"boolean"},
         "stop_text":STRING}),
    tool("inspect_routine", "Read a saved routine's exact Python source and usage information to identify "
         "its inputs before calling run_controller. Does not execute the routine or change controller input.",
         {"name":STRING}, ["name"]),
    tool("save_routine", "Store Python source under a name for reuse in this and later play sessions. Also archived in the run log.",
         {"name":STRING,"code":STRING}, ["name","code"]),
    tool("remember", "Set or clear the current objective and progress note, anchored to a frame you saw. "
         "Save game-issued objectives through temporary HUD changes. Use an empty objective in free roam.",
         {"objective":STRING,"evidence_frame":{"type":"integer"},"note":STRING}, ["objective","evidence_frame"]),
    tool("stop", "Cancel the active maneuver and release all controls immediately.", {}),
]


def start_live(stack, hwnd, root, ocr, run_id=None, action_review=False):
    matches = chiaki_windows()
    if hwnd:
        matches = [m for m in matches if m[0] == hwnd]
    if len(matches) != 1:
        if matches:
            raise RuntimeError(f"Multiple Chiaki windows. Select the stream with --hwnd. {matches}")
        raise RuntimeError("No visible Chiaki-ng window. Open Chiaki-ng, connect to your PS5, and show GTA.")
    stack.enter_context(exclusive_controller())
    frames = Frames()
    capture = WindowCapture(frames, matches[0][0])
    stack.callback(capture.close)
    frames.get(timeout=5)
    pad = VirtualPad()
    stack.callback(pad.neutral)
    journal = Journal(root, frames, ocr, run_id=run_id)
    stack.callback(journal.close)
    journal.log("connected", hwnd=matches[0][0], title=matches[0][1])
    game = Player(frames, pad, journal, action_review=action_review)
    stack.callback(game.close)
    return game


def serve(factory):
    inbox = queue.Queue()
    disconnected = threading.Event()
    send_lock = threading.Lock()
    active_lock = threading.Lock()
    active_request = [None]
    game = None

    def emit(payload):
        with send_lock:
            sys.stdout.write(json.dumps({"jsonrpc":"2.0", **payload}, separators=(",",":"))+"\n")
            sys.stdout.flush()

    def read():
        try:
            for line in sys.stdin:
                try:
                    msg = json.loads(line)
                    if not isinstance(msg, dict):
                        raise ValueError("Expected an object")
                except ValueError:
                    emit({"id":None, "error":{"code":-32700,"message":"Invalid JSON-RPC message"}})
                    continue
                if msg.get("method") == "notifications/cancelled":
                    with active_lock:
                        if game and active_request[0] == msg.get("params",{}).get("requestId"):
                            game.stop("caller cancelled")
                    continue
                inbox.put(msg)
        finally:
            disconnected.set()
            if game:
                game.quit.set()
                game.stop("client disconnected")
            inbox.put(None)

    threading.Thread(target=read, daemon=True).start()
    while (msg := inbox.get()) is not None:
        if "id" not in msg:
            continue
        rid, method, params = msg["id"], msg.get("method"), msg.get("params",{})
        if method == "initialize":
            versions = ("2024-11-05","2025-03-26","2025-06-18","2025-11-25")
            version = params.get("protocolVersion")
            result = dict(protocolVersion=version if version in versions else versions[-1],
                          capabilities={"tools":{}},serverInfo={"name":"chiaki-player","version":"1.0"})
        elif method == "tools/list":
            result = {"tools":TOOLS}
        elif method == "ping":
            result = {}
        elif method == "tools/call":
            try:
                name, args = params["name"], params.get("arguments",{})
                if name not in {t["name"] for t in TOOLS}:
                    raise ValueError("Unknown gameplay tool")
                if disconnected.is_set():
                    return
                if game is None:
                    game = factory()
                with active_lock:
                    active_request[0] = rid
                if disconnected.is_set():
                    return
                if name == "stop":
                    game.stop()
                    content = [text_block(game.report)]
                elif name == "run_controller":
                    content = game.routine(**args)
                else:
                    content = getattr(game, name)(**args)
                result = {"content":content}
            except Exception as exc:
                result = {"isError":True,"content":[{"type":"text","text":str(exc) or type(exc).__name__}]}
            finally:
                with active_lock:
                    active_request[0] = None
        else:
            emit({"id":rid,"error":{"code":-32601,"message":"Method not found"}})
            continue
        emit({"id":rid,"result":result})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--hwnd", type=int)
    parser.add_argument("--no-ocr", action="store_true")
    parser.add_argument("--runs", type=Path, default=ROOT/"runs")
    parser.add_argument("--run-id", help="Timestamped run reserved by the launcher")
    parser.add_argument("--action-review", action="store_true")
    parser.add_argument("--fixture", action="store_true", help="Simulated scene and pad for testing")
    args = parser.parse_args()
    with ExitStack() as stack:
        def build():
            # Roll back partial startup if a stream, driver, or worker fails.
            with ExitStack() as pending:
                if args.fixture:
                    from fixture import start_fixture
                    game = start_fixture(pending, args.runs / "simulated", args.action_review)
                else:
                    game = start_live(pending, args.hwnd, args.runs, not args.no_ocr, args.run_id, args.action_review)
                stack.enter_context(pending.pop_all())
                return game
        serve(build)
