# Agent setup guide

Use this guide when the user asks you to install or run this project. It is setup documentation, not permission to control a console or instructions for the separate gameplay agent. The user's request and your tool permissions govern what you may do.

Your objective is to get the existing player running on the user's machine, with clear evidence at each stage. Do not redesign gameplay, rewrite prompts, change models silently, disable safeguards, or alter unrelated machine settings as part of installation.

## 1. Establish the environment

- Check that you have local access to the intended Windows x64 PC. If you only have a remote Linux container or browser, guide the user through the Windows steps instead of installing there.
- Ask only for information you cannot inspect: whether the PS5/game is available and the user's intended installation location if needed.
- Find an existing extracted player before downloading another copy. Reuse a working installation; preserve `agent/runs/` and the user's Chiaki pairing.
- Identify the release version, source tag, and download origin. Use this repository's tagged GitHub Release and the portable asset plus `SHA256SUMS.txt`. Do not treat GitHub's source ZIP as the portable package.
- If there is no portable release, report that the download is unavailable. Do not invent a link or improvise a dependency upgrade.

Compare the downloaded ZIP with the checksum from the same release:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath 'C:\path\to\downloaded-player.zip'
```

Extract to a new folder rather than overwriting an existing installation. The extracted root must contain `Start GTA.cmd`, `agent/start_pc.py`, `agent/watch.py`, `agent/server.py`, `agent/runs/routines.json`, `runtime/python.exe`, `runtime/pythonw.exe`, and `runtime/Scripts/monty.exe`.

For the commands below, set the real extracted root, not the literal example:

```powershell
$playerRoot = 'C:\path\to\GTA Player - Windows'
Set-Location -LiteralPath $playerRoot
$env:MONTY_BIN = Join-Path $playerRoot 'runtime\Scripts\monty.exe'
$env:PYTHONDONTWRITEBYTECODE = '1'
```

## 2. Verify the bundled runtime before live setup

```powershell
& '.\Start GTA.cmd' --check
```

Expected for v0.1.0: **14 tests, OK**, using the bundled Python 3.12 runtime. This checks synthetic control, cancellation, time limits, stream-loss handling, saved-routine inspection, MCP transport, and transcript behavior. It does not connect to the PS5, test real controller delivery, or verify model access.

If extraction is incomplete, obtain the complete release. Do not fix a missing portable runtime with a random system Python or by updating the pinned packages. `requirements.txt` describes core dependencies; it is not a complete recipe for recreating the packaged Python/Tk/Pillow installation.

## 3. Install only missing dependencies

The normal interactive route is to run `Start GTA.cmd` in a visible terminal. Its existing setup checks for missing components, offers installation through Windows Package Manager, checks Codex sign-in, opens Chiaki, and waits for the PS5 stream. Do not automate Enter through those prompts: the final prompts lead into live play.

For an agent doing setup in stages, inspect `agent/start_pc.py` and use these exact package IDs as needed:

| Component | Windows Package Manager ID | Purpose |
| --- | --- | --- |
| Chiaki-ng | `StreetPea.chiaki-ng` | PS5 Remote Play |
| ViGEmBus | `ViGEm.ViGEmBus` | Virtual DualShock controller |
| Codex CLI | `OpenAI.Codex` | Gameplay model session |
| Tesseract | `tesseract-ocr.tesseract` | Optional HUD text recognition |

Example, after checking the package and the user's installation authorization:

```powershell
winget show --id StreetPea.chiaki-ng --exact --source winget
winget install --id StreetPea.chiaki-ng --exact --source winget
```

Use the other exact IDs in the same way. Let Windows verify installer hashes. The user may need to handle administrator prompts or a requested restart. Do not force a restart or disable driver-signature/security settings. If `winget` is unavailable, follow Microsoft's [App Installer instructions](https://learn.microsoft.com/windows/package-manager/winget/) before proceeding.

Tesseract is optional: the player can still use pictures without it. The launcher normally looks for `C:\Program Files\Tesseract-OCR\tesseract.exe` or an executable on PATH. Do not describe OCR as working until it is detected.

## 4. Check Codex and let the user sign in

The launcher can locate Codex outside PATH. For staged commands, use its own discovery function instead of copying a path from the author's PC:

```powershell
$codexExe = (& '.\runtime\python.exe' -B -c 'import start_pc; p=start_pc.codex_path(); print(p or "")').Trim()
if (-not $codexExe) { throw 'Codex was not found. Finish its installation first.' }
$env:PATH = (Split-Path -Parent $codexExe) + [IO.Path]::PathSeparator + $env:PATH
& $codexExe login status
```

If not signed in, run `& $codexExe login` and have the user complete the browser flow using their own account. Do not ask them to paste passwords, authentication files, API keys, or OAuth callback URLs into a public issue or shared chat. Do not copy credentials from another machine or person.

The tested route uses ChatGPT sign-in. Other authentication options exist, but have separate access/billing implications; do not switch the user to API billing as a silent workaround. [Official authentication guide](https://developers.openai.com/codex/auth/).

## 5. Pair Chiaki with the user's PS5

Open the installed Chiaki application. Guide the user through [Chiaki's current registration instructions](https://chiaki-ng.github.io/chiaki-ng/setup/configuration/#registering-your-playstation).

- On PS5, enable Remote Play under **Settings → System → Remote Play**.
- Start with the PC and PS5 on the same local network.
- If the detected console says **Automatic Registration Available**, the user can choose **Yes**. This route requires Chiaki's PSN setup.
- Otherwise, use the manual registration flow and the PS5's **Link Device** code. The user completes PSN sign-in and supplies the pairing code in Chiaki itself.
- Connect to the console and open the intended game. Leave the stream window visible.

Do not guess which console/account is theirs. Never include their Chiaki configuration or pairing credentials in a release or diagnostic upload.

## 6. Verify the installed components and actual stream

In the prepared PowerShell session:

```powershell
& '.\runtime\python.exe' -B '.\agent\play.py' doctor
& '.\runtime\python.exe' -B '.\agent\play.py' preview
```

`doctor` reports dependencies and Codex authentication, lists visible Chiaki windows, and briefly attaches a virtual DS4 and returns it to neutral. It does not send gameplay button presses. This may make a controller appear in Chiaki.

`preview` saves `agent/runs/preview.jpg`. Inspect that image. It must show the intended live game or its pause menu, not the Chiaki console library, a disconnected stream, another game, or a black frame. These commands do not prove that live game controls work.

If multiple Chiaki windows are visible, inspect the listed windows and pass the correct handle with `--hwnd NUMBER` for `preview` and later `play` commands. Do not guess. The simple launcher does not forward arbitrary flags; use `agent/play.py` directly for these options.

## 7. Verify gameplay-model access separately

The default model is `gpt-6.2-astra`, with the existing launcher configuration. A successful login is not proof of model access. Tell the user this next test uses their Codex account, then run the small synthetic test:

```powershell
& '.\runtime\python.exe' -B '.\agent\play.py' check-model
```

It should move a synthetic yellow dot toward screen center and report the initial/final positions. It uses a simulated controller and scene; it does not send inputs to the PS5. Inspect the outcome, not only the exit code.

If the model is unavailable, report the exact error. Do not claim setup is ready or silently select another model. `play.py` accepts `--model`, but a replacement is a separate user choice that requires verification and may change gameplay quality.

If a required CLI option is unrecognized, check `codex exec --help` and the [official CLI documentation](https://developers.openai.com/codex/cli/). Resolve the version mismatch before live play. Do not remove sandbox/approval options just to bypass startup errors.

## 8. Start the user's experiment

Confirm the desired goal if the user has not supplied one. Explain **hold F8 to stop controller input** and **Ctrl+C in the launcher terminal to end the session**. F8 latches the controller stopped; restart the player to resume. Closing the companion only closes the viewer.

For the ordinary route, open `Start GTA.cmd` in a visible terminal. It asks the user to confirm the connected stream, then asks for the goal and opens the companion automatically. An empty goal means free roam. Do not start a duplicate player if one already owns the controller.

For an agent launching a session non-interactively after setup and authorization, use Python argument arrays so paths/goals are quoted correctly:

```python
import os
import subprocess
import sys
from pathlib import Path
import start_pc

app = start_pc.APP
codex = start_pc.codex_path()
if not codex:
    raise SystemExit("Codex was not found")
os.environ["PATH"] = str(codex.parent) + os.pathsep + os.environ.get("PATH", "")
os.environ["MONTY_BIN"] = str(Path(sys.executable).parent / "Scripts" / "monty.exe")
goal = input("Goal for this session: ").strip()
subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), str(app / "watch.py")], cwd=app)
args = [sys.executable, str(app / "play.py"), "play", "--action-review", "--prefer-cars"]
if goal:
    args += ["--goal", goal]
raise SystemExit(subprocess.call(args, cwd=app))
```

Run such a helper using the bundled `runtime/python.exe`; do not edit the shipped launcher. Preserve its defaults. If the user already supplied a goal, pass that exact goal as an argument instead of prompting again. Reuse an open companion instead of spawning duplicates.

Verify the companion shows the latest session and the game responds to the agent's first short calibration input. Report separately: offline tests, model access, visible stream, and live control. Do not claim competent gameplay merely because all four work.

## Troubleshooting without changing gameplay

| Symptom | Next check |
| --- | --- |
| No `runtime/python.exe` | Download the portable Release asset and extract all files. |
| No visible Chiaki window | Open Chiaki, connect the PS5, restore the stream window. |
| Multiple Chiaki windows | Identify the stream handle and use `--hwnd` with `play.py`. |
| Virtual DS4 creation fails | Check ViGEm installation, installer result, and any required restart. |
| Inputs have no visible effect | Stop the session; inspect Chiaki controller recognition, stream freshness, and the logs. Do not repeatedly send attack/movement commands. |
| Model unavailable / quota / authentication error | Surface the actual error; resolve account access before trying again. |
| “Another live player owns the controller” | Locate that player and stop it deliberately; do not bypass the single-controller lock. |
| F8 stopped the session | Restart the player when the user is ready. |
| Bad combat decisions | That is gameplay quality, not proof of a broken installation. Preserve the run for review before proposing changes. |

The current CLI run does not expose an interactive steering channel through this launcher. Do not claim to have delivered new instructions mid-run unless you actually have. A changed objective can be supplied in a new run after the current controller has stopped.

## Final handoff

Give the user the installed folder, launch command/shortcut, stop controls, checks that passed, and any remaining step. Keep credentials local. If sharing troubleshooting evidence, review the screenshots and logs with the user first. Never upload the entire installation or their `.codex`/Chiaki configuration automatically.
