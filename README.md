# Spinal · Give your AI a body.

[简体中文](README.zh.md) · [Repository map (中文)](docs/contribute/codebase.md)

**“Read me the note on my desk.”** Your AI can use a camera to see the note and a speaker to read it aloud. Spinal connects those devices, microphones and displays to your AI assistant through MCP.

**Spinal 0.1.0** · [Download and update](docs/en/guide/download.md) · [What’s included](CHANGELOG.md) · [Roadmap and evidence](docs/en/reference/roadmap-notes.md)

## Try it without hardware

Open the website in **About** on GitHub and choose **Try the demo**. To play offline, use **Code → Download ZIP**, extract the files and double-click **START.html**. Tap **Love** in the simple scene. Look for heart-shaped eyes and a simulated receipt below the cat. All you need is a browser.

Open **[Examples](docs/en/guide/scenes.md)** to read a note, display a schedule, tilt a pixel pet or update a price tag. The browser uses sample data. Select **Copy scene prompt** to replay that step through your assistant's local MCP connection.

Switch to **Complex**, select **LCD147** and tap **Shake to roll**. EE05 shows the number and Sticky chimes that many times. Tap **Sticky** to disconnect it, then roll again. Only the screen responds. Use ⇄ to switch EE05 between direct USB and a Wi-Fi relay. The browser simulates all devices and plays the chime.

![Simulated LCD147 roll of five routed through Spinal to EE05 over Wi-Fi and the Sticky buzzer over USB](docs/assets/first-signal-en.png)

## Connect your assistant

On macOS or Linux, open the extracted folder in an MCP client such as Codex and send this request.

> Read AGENTS.md, install and connect Spinal MCP, call first_signal with mood love, show me the result, then tell me which devices I can use.

If your assistant needs a new conversation to load Spinal, open one and ask it to **show a heart on the virtual display**. Open the returned preview and look for **Local MCP image verified**. Your computer generated the image. The display is virtual and the device list can be empty.

Spinal stores your device registrations and personal projects in a private [profile](spinal-cord/HIPPOCAMPUS.md) outside the checkout. Keep that folder, keys and recordings out of bug reports.

<details>
<summary>Manual setup on macOS or Linux</summary>

Use Python 3 with uv, or Python 3.12 with venv and pip. The first run downloads dependencies. From the project root, register the service with an installed Codex CLI.

```sh
python3 spinal-cord/install.py --codex
```

Start a new Codex conversation and ask it to show a heart on the virtual screen. To test in isolation first, run `python3 spinal-cord/install.py --check`. It starts a temporary service, verifies the image and exits without registering a client or scanning hardware. For other MCP clients, see the [install guide](skills/spinal-install/SKILL.md). On Windows, start with the offline demo.

</details>

## How it works

```mermaid
flowchart TD
    U["You say<br/>Take a photo of my desk and show it on the screen"] --> A["AI · Plans the two steps"]
    A --> S["Spinal · Finds the devices and sends commands and data"]
    S --> C["Camera · Takes the photo"]
    S --> D["Screen · Shows the photo"]
    S -. When a device is connected elsewhere .-> G["Ganglion · Connects devices on another machine"]
    classDef person fill:#fff0d0,stroke:#d7b471,color:#32220f
    classDef control fill:#d9f3e7,stroke:#76ad9a,color:#143c33
    classDef device fill:#e6eefb,stroke:#9bafd0,color:#1b3155
    class U person
    class A,S control
    class C,D,G device
```

Spinal calls devices like cameras and screens **organs**. To see what’s connected, ask your AI to scan your devices and draw a map.

## Try a connected device

| If you have a… | Ask your AI… |
|---|---|
| Camera | Draw a star on paper. Hold it up and ask “Take a fresh photo and show it to me.” Check for your star. |
| Speaker | “Tell me the time out loud on the speaker.” |
| Screen | “Show three things from today’s to-do list on the screen.” |

See the [app catalog](apps/README.md) for more ideas and the [runtime reference](spinal-cord/README.md) for how devices connect.

## Build your first device app

[Make a pixel cat for EE05](examples/ee05_ink.md). Turn the heart into a crescent and check the 800 × 480 preview. The example compiles a board app and verifies a temporary signature without writing to a device. A physical screen test is a separate step.

Open **Releases → v0.1.0** for the Android arm64 APK, universal macOS DMG, source ZIP and checksums. These [preview clients](clients/mobile/README.md) ship separately from signed [board firmware](port/) and app catalogs. Check the [compatibility matrix](docs/reference/compatibility.md) before connecting a board.

## Development and maintenance

| To… | Start here |
|---|---|
| Install Spinal | [Installation skill](skills/spinal-install/SKILL.md) |
| Connect devices, check their status, or maintain firmware | [Organ skill](skills/spinal-organs/SKILL.md) · [MCP runbook](skills/spinal-organs/RUNBOOK.md) |
| Set up transcription, speech synthesis, or object detection | [Compute organ skill](skills/spinal-compute/SKILL.md) |
| Build and test apps | [App skill](skills/spinal-apps/SKILL.md) · [Electronic price tag example](apps/price-tag/README.md) · [Otter Post skill](skills/otter-post/SKILL.md) |
| Connect a custom device or service | [Capability contract](spinal-cord/CAPABILITY-CONTRACT.md) · [Example adapter](adapters/local-inference/) |
| Maintain the runtime, firmware, or SDK | [Runtime](spinal-cord/README.md) · [Device protocol](core/PROTOCOL.md) · [Firmware projects](port/) · [SDK](sdk/) |

[Contributing · 参与开发](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changes](CHANGELOG.md) · [Compatibility · 兼容性](docs/reference/compatibility.md)

[Extension templates](templates/README.md) · [MIT license](LICENSE) · [Media and third-party notices](THIRD_PARTY_NOTICES.md)

For a [bug report](.github/ISSUE_TEMPLATE/bug.md), include the revision, platform, steps and what you saw. Mention whether you used a simulation or physical hardware. Follow [Security](SECURITY.md) for private reports.
