# Use Spinal for the first time

<script setup>
import { withBase } from 'vitepress'
</script>

**Spinal 0.1.0** · [Download and update](./download) · [Release checks](../reference/roadmap-notes#release) · [Roadmap](../reference/roadmap)

<a :href="withBase('/START.html')+'?lang=en'" target="_blank" rel="noopener">Simple scene ↗</a> · Tap **Love** to see a heart and a simulated receipt. You can also open `START.html` from the extracted source offline. No installation, account or hardware is required.

<a :href="withBase('/START.html')+'?lang=en&amp;scene=complex'" target="_blank" rel="noopener">Complex scene ↗</a> · Select LCD147 and roll a die. EE05 shows the number and Sticky chimes that many times. Disconnect Sticky and roll again. Only the screen responds. Try XIAO Cam or Watcher, or use ⇄ to switch EE05 between USB and a Wi-Fi relay. The browser simulates all devices. Your camera and microphone stay off.

**[Explore four examples →](./scenes)** Read a note, display your day, tilt a pixel pet or update a price tag. Copy any step to your assistant.

<span id="install-spinal-and-find-your-devices" aria-hidden="true"></span>

## Install Spinal and find your devices {#install-and-discover}

If the installer reports missing example tools, it has kept your existing service running. The heart still works. [Verify and back up your profile before upgrading](./download).

On macOS or Linux, open Codex or another AI tool that supports MCP and send it this prompt. On Windows, start with the offline demo.

```text spinal-install-prompt
Read AGENTS.md, install and connect Spinal MCP, call first_signal with mood love, show me the result, then help me connect a device.
```

If your assistant needs a new conversation to load Spinal, open one and ask it to **show a heart on the virtual display**. Open the preview link it returns. **Local MCP image verified** confirms that the image came from your computer’s service. The display is virtual and the device list can be empty.

::: details Check the environment without registering an assistant

Run `python3 spinal-cord/install.py --check` from the project root. Use Python 3 with uv, or Python 3.12 with venv and pip. Dependencies download on first run. This check uses a temporary profile, verifies a 320 × 172 image and stops the service. It leaves your assistant configuration alone and skips device scans.

:::

Use the source URL shown in the prompt. If there is no URL, tell your agent where the local Spinal checkout is. If access fails, use a trusted local copy. Once connected, the agent can show what it found, where each device is connected, and what it can do.

<span id="try-a-device-you-already-have" aria-hidden="true"></span>

## Try a device you already have {#try-a-device}

| If the AI found a… | Ask it to… | Check the result |
| --- | --- | --- |
| Camera | Draw a star on paper, hold it up and ask “Take a fresh photo and show it to me.” | Your star appears in the photo. |
| Speaker | “Announce the current time on the speaker.” | You hear the announcement. |
| Connected display | “Show today’s three tasks on this screen.” | The screen shows the requested text. |

Your system may ask for camera or microphone permission the first time. Respond to the prompt, then ask the agent to try again. Device registrations and personal projects stay in your [local profile](../reference/roadmap-notes#memory). Keep that folder, keys and recordings out of bug reports.

::: details Build an EE05 app without a board

Ask your assistant to “Follow `examples/ee05_ink.md` in the source folder. Run the pixel cat example, change the heart to a crescent and show me both previews. Stop before deployment.” Compare the images. The example compiles an ELF, verifies a temporary signature and checks installation against a simulated device.

:::

<span id="if-the-ai-cannot-find-your-device" aria-hidden="true"></span>

## If the AI cannot find your device {#troubleshoot-discovery}

- **MCP is unreachable.** Ask the agent to check whether Spinal is running and whether its MCP configuration points to the right service.
- **The device is listed but unavailable.** Ask the agent to check the connection, system permissions, and capture dependencies.
- **No devices are listed.** Ask the agent to scan again and show you the devices and connections it actually finds.

## Set up a blank board {#set-up-a-blank-board}

Connect the board with a USB data cable and tell your AI, “I just plugged in a new board. Check whether Spinal can use it. If it needs setup, tell me what I need to confirm first.”

Your agent first checks whether the device is already ready to use. If you confirm it is a blank board, ask the agent to open the local Nervous System page and find Device Setup. The button labels below match the current interface.

<ol class="doc-flow" aria-label="Three steps to set up a blank board">
  <li><strong>Check the model</strong><span>Select the device you just plugged in, click “准备空白板” (Prepare blank board), and choose the model printed on the board.</span></li>
  <li><strong>Confirm installation</strong><span>After package verification, confirm the USB connection and click “安装到空白板” (Install to blank board).</span></li>
  <li><strong>Reset and try it</strong><span>Reset the board when the page confirms the write was verified. Once the page says the device is connected, copy the request from the install status and send it to your agent to try and assign the device.</span></li>
</ol>

If another program is using the USB connection, release it and scan again. If no trusted package is available, send the page’s message to your agent and ask it to check the firmware source. Use the fresh device reply to confirm setup succeeded.

## Keep using your devices after moving to a new computer {#move-to-another-computer}

On your old computer, ask your AI to “Back up Spinal and tell me where the backup file is.” You can also download a backup from Backup and Migration in the Nervous System interface.

Copy the backup to your new computer. After installing Spinal, ask your AI to “Preview this Spinal backup and show me what I can restore and which devices I need to reconnect. Wait for me to confirm before restoring.” In the interface, selecting a backup opens a preview.

Restore creates a new profile. Click “复制继续迁移的请求” (Copy request to continue migration) and send it to your AI. It can start and verify the new profile separately, help reconnect devices, and try your previous workflow. Confirm when you are ready to switch your daily profile. In the restored profile’s Backup and Migration panel, you can also select XIAO cameras and EE05 tags whose trusted gateways are configured, then confirm them together. It can guide you through signing in again where needed. Past run receipts stay on the original computer.

[See what you can build →](../apps/)
