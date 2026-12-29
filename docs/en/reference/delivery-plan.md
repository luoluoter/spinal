# Release checks

**Spinal 0.1.0** includes [the framework and two client previews](../guide/download). The clients, signed firmware and [board apps](../apps/) ship independently. Record the build you actually tested.

## First run {#first-run}

| Try this | What it checks |
| --- | --- |
| Open `START.html` offline. Disconnect Sticky in the complex scene and roll again. | The simulated EE05 still shows the result. |
| Run `python3 spinal-cord/install.py --check` with internet access. | The temporary MCP service verifies the 320 × 172 image and all four virtual scenes without device discovery. |
| Call the tools from a new assistant session. | A fresh Codex session returned verified images via MCP. This checks tool calls directly, without asking a model to interpret the prompt. |
| Upgrade from a previous release candidate and simulate a failed start. | In isolation the old runtime recovered the same port, identity, sample registration and image. |
| Open the [client previews](../guide/download). | The Mac package build probes the bundled MCP service. Android installation and updating still need a phone. |
| Follow `examples/ee05_ink.md` and run `python3 examples/ee05_ink.py`. | Signature preflight passed. The ELF and firmware image both rendered `4c223b45` in the ESP32-S3 emulator. The physical screen still needs a check. |

For a full [assistant setup](../guide/quickstart), start a new session and ask for a heart on the virtual display. Open the returned preview and check its MCP verification message.

## Hardware trials {#rc1-hardware}

These trials still need physical devices.

1. **Mac and EE05.** Deploy the signed pixel cat to an empty slot. Replace the heart with a crescent, redeploy as the same owner and relaunch from the menu after reboot. Compare the screen with the preview.
2. **Android and two boards.** Connect EE05, LCD147, then EE05 again. Check the app list, selected slot and visible result each time. The first LCD147 authorization needs a computer.
3. **Watcher.** Unplug USB while keeping the voice build powered. Hold the wheel to speak, release it and check speech and captions. Trigger a test service error, listen for three barks, then restore service and try again.
4. **Camera.** Photograph a new drawing. Change it and repeat after reconnecting. Match each image to its capture receipt.

## Profile privacy {#海马体验收}

Pair the phone and computer with a one-time QR code. Share one of two sample preferences. Check that the second stays private, that you can reject an edit, and that reconnecting after separate offline edits shows both versions.

## Clients and boards {#current}

Android `0.3.14+64` includes selective preference exchange. The universal macOS DMG uses ad hoc signing and has no Apple notarization. The Mac can sign and deploy EE05 drawings and export LCD147 source and unsigned ELF files. See [Version compatibility](./compatibility) for the EE05 pilot and RC builds.

## Recovery {#异常与恢复}

Use a dedicated test board with a known recovery path for interruption and transfer tests. Verify that the old build stays usable after a failed download, that Wi-Fi reconnects and that a failed trial boot rolls back. Confirm the running build on the same board before reporting success.

## Shared interfaces {#framework}

Six firmware targets compiled. Host tests covered routing, signature checks and ownership using test keys. Each release build still needs physical checks for startup, output, interrupted installation and revocation.

[Detailed test matrix in Chinese](/reference/delivery-plan) · [Production checks](./roadmap-notes#release)
