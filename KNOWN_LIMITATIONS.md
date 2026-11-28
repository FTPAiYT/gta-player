# Known behavior and limitations

- This is a Windows x64 / PS5 / Chiaki experiment. Other operating systems, consoles, and games are not validated by this release.
- The gameplay agent is a separate Codex CLI process. A setup assistant reading the GitHub link does not thereby become connected to the controller.
- The default model is `gpt-6.2-astra`; verify access for each account. No substitute is silently selected.
- Combat is unreliable. A recorded trial showed ineffective aiming and repeated movement despite visible damage, ending in death. Successful installation is not evidence of good tactics or mission completion.
- `Start GTA.cmd` uses the original `--action-review` and `--prefer-cars` defaults. Setup documentation does not change them.
- Action-review mode loads the shared routine library but saves new routines inside the individual session. Those new routines are not automatically promoted to future sessions.
- `inspect_routine(name)` returns saved source and usage without executing it. It does not establish that the routine is useful or correct for the current scene.
- Journals contain sampled screenshots, not full-motion video. OCR can miss or misread HUD text. Screenshots are sent to the gameplay model during play.
- Input leases, stream freshness checks, job time limits, and F8 provide control safeguards. They do not guarantee successful survival, game saves, or mission outcomes.
- The companion follows the latest timestamped run and reads its journals. Closing it does not stop gameplay.
- The current launcher cannot deliver live chat steering to an already running Codex turn. Stop/restart with a new goal when needed.

## Validation baseline

The source snapshot passed 14 offline tests on the maintainer's PC. Chiaki connection, virtual DS4 input, and gameplay were also exercised there. This is not a claim that every fresh Windows/account configuration has been tested. A Release should identify the additional clean-extraction checks performed for its exact ZIP.
