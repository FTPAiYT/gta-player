"""First-run launcher for the transferable Windows GTA player."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import winreg


APP = Path(__file__).resolve().parent
PROGRAMS = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
LOCAL = Path(os.environ["LOCALAPPDATA"])


def codex_path():
    # Codex Desktop ships the CLI beside its helpers, sometimes off PATH.
    found = shutil.which("codex.exe") or shutil.which("codex")
    if found:
        return Path(found)
    link = LOCAL / "Microsoft/WinGet/Links/codex.exe"
    if link.is_file():
        return link
    return max((LOCAL / "OpenAI/Codex/bin").glob("*/codex.exe"),
               key=lambda path: path.stat().st_mtime, default=None)


def chiaki_path():
    candidates = [shutil.which("chiaki.exe"), shutil.which("chiaki-ng.exe"),
                  PROGRAMS / "chiaki-ng/chiaki.exe", LOCAL / "Programs/chiaki-ng/chiaki.exe"]
    return next((Path(p) for p in candidates if p and Path(p).is_file()), None)


def has_driver():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\ViGEmBus"):
            return True
    except FileNotFoundError:
        return False


def setup():
    from devices import chiaki_windows

    needed = []
    if not chiaki_path() and not chiaki_windows():
        needed.append("StreetPea.chiaki-ng")
    if not has_driver():
        needed.append("ViGEm.ViGEmBus")
    if not codex_path():
        needed.append("OpenAI.Codex")
    ocr = PROGRAMS / "Tesseract-OCR/tesseract.exe"
    if not ocr.is_file() and not shutil.which("tesseract.exe"):
        needed.append("tesseract-ocr.tesseract")
    if needed:
        print("Windows components to install: " + ", ".join(needed))
        if not shutil.which("winget.exe"):
            raise RuntimeError("Install Microsoft App Installer from the Microsoft Store, then reopen Start GTA.")
        input("Press Enter to install them using Windows Package Manager, or Ctrl+C to exit. ")
        for package in needed:
            result = subprocess.run(["winget.exe", "install", "--id", package, "--exact", "--source", "winget"])
            if result.returncode and package != "tesseract-ocr.tesseract":
                raise RuntimeError(f"{package} setup did not finish. Reopen Start GTA after installation.")
            if result.returncode:
                print("Text recognition is unavailable. The player can still read the game pictures.")
    exe = codex_path()
    if not exe or not has_driver():
        raise RuntimeError("Finish the Windows installations, including any requested restart, then reopen Start GTA.")
    os.environ["PATH"] = str(exe.parent) + os.pathsep + os.environ.get("PATH", "")
    if subprocess.run([str(exe), "login", "status"], capture_output=True).returncode:
        print("Sign in to Codex for this PC.", flush=True)
        subprocess.run([str(exe), "login"], check=True)

    if not chiaki_windows():
        client = chiaki_path()
        if client:
            subprocess.Popen([str(client)], cwd=client.parent)
    input("Connect Chiaki to your PS5. When GTA is visible in the stream, press Enter here. ")
    if not chiaki_windows():
        raise RuntimeError("The Chiaki window is not visible. Restore the stream and reopen Start GTA.")


def main():
    os.chdir(APP)
    if sys.argv[1:] == ["--check"]:
        from importlib.metadata import version
        import tkinter
        import windows_capture
        import numpy
        import cv2
        from PIL import Image
        import json
        import unittest
        from pydantic_monty._binary import find_monty_binary
        runtime = Path(sys.executable).parent
        if not Path(find_monty_binary()).resolve().is_relative_to(runtime):
            raise RuntimeError("Monty resolved outside the portable runtime.")
        for module in (tkinter, windows_capture, numpy, cv2, Image):
            if not Path(module.__file__).resolve().is_relative_to(runtime):
                raise RuntimeError(f"{module.__name__} resolved outside the portable runtime.")
        print(f"Python {sys.version.split()[0]}, Tcl {tkinter.Tcl().eval('info patchlevel')}, "
              f"vgamepad {version('vgamepad')}, "
              f"{len(json.loads((APP/'runs/routines.json').read_text(encoding='utf-8')))} saved routines.", flush=True)
        suite = unittest.defaultTestLoader.loadTestsFromNames(["test_player", "test_watch"])
        return 0 if unittest.TextTestRunner().run(suite).wasSuccessful() else 1
    setup()
    goal = input("Goal for Astra (press Enter for free roam): ").strip()
    args = [sys.executable, str(APP / "play.py"), "play", "--action-review", "--prefer-cars"]
    if goal:
        args += ["--goal", goal]
    # The companion and player use the same files and the same Python distribution.
    subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), str(APP / "watch.py")], cwd=APP)
    return subprocess.call(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
    except (KeyboardInterrupt, EOFError):
        sys.exit(130)
