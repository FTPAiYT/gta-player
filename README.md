# GTA Player — set it up with your agent

Give your local computer agent this repository link and say:

> Read the README and AGENT_SETUP.md. Help me install this GTA Player on my Windows PC, connect it to my PS5, verify that it works, and walk me through starting a session. Keep the gameplay code unchanged. Ask me for the game objective before starting live play.

**Agents: start with [AGENT_SETUP.md](AGENT_SETUP.md).** It contains the setup sequence, exact commands, expected results, troubleshooting, and the steps that need the user.

## What this does

A separate Codex gameplay session sees your PS5 through Chiaki, sends inputs through a virtual DualShock controller, and shows its public updates in a small GTA Live companion window. Give it an objective and watch it try.

This is an experiment, not a reliable game-completion bot. It can navigate and send working controls, but combat performance is unreliable. You remain responsible for supervising the session. **Hold F8 to stop controller input.** Restart the player to resume after F8.

## What you need

- A Windows x64 PC and an agent that can access that PC, or an assistant that can guide you through commands manually.
- Your own PS5, game, PlayStation account, and working Remote Play connection. Start on the same local network.
- Your own Codex sign-in and access to the configured model. This version defaults to `gpt-6.2-astra`; access must be verified for your account.
- Permission to install Chiaki and the virtual-controller driver on your PC. An administrator prompt or restart may be required.

Reading this link does not give a chat access to your computer. The setup agent needs local tools to perform the steps; otherwise it can explain them. The actual gameplay process uses Codex even if another assistant helps with installation.

## Download

Use the **portable Windows ZIP attached to a tagged GitHub Release**, not GitHub's automatic “Source code” ZIP. The portable download includes the tested Python runtime; the repository does not.

Download the accompanying `SHA256SUMS.txt` and let your agent check the ZIP hash. Extract the entire ZIP before running `Start GTA.cmd`.

The release page is the authoritative place for versioned downloads. If no release is published yet, this is a source/documentation preview, not a complete one-click download. Do not substitute guessed download URLs or unverified Python packages.

## What setup looks like

1. Your agent checks the machine and the extracted files.
2. It runs the offline tests and helps install any missing components.
3. You complete your own Codex sign-in and Chiaki/PlayStation pairing.
4. Your agent verifies the stream and controller, then checks the gameplay model on a synthetic scene.
5. You choose a goal and start the live experiment. The companion opens automatically.

The launcher already handles dependency setup. No separate companion build, Python installation, or API-key purchase is required for the tested ChatGPT sign-in route. Account access and usage limits still apply; see [OpenAI authentication](https://developers.openai.com/codex/auth/).

## What is recorded

Gameplay runs write sampled screenshots, controller events, HUD text, and public messages under `agent/runs/`. Screenshots and HUD text are provided to the gameplay model. These files can contain personal on-screen information; share only the runs you intend to share. The portable release contains no recorded gameplay sessions or account credentials.

See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) for the current behavior and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for bundled components.
