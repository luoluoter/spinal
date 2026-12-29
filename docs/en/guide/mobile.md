# Connect a device from Android

[Install the arm64 preview](./download), then open **这台手机 → LCD147 试玩** to change the simulated display offline. Check for preview updates in **这台手机 → 应用更新**. Cloud apps and firmware downloads below need a configured release source. The public preview has no pilot service credentials.

## Pick an app and connect a board

<PathSketch :steps="[
  ['cloud', 'Catalog', 'Pick an app'],
  ['usb', 'USB', 'Check the board'],
  ['app', 'Deploy', 'Check the screen']
]" />

1. In **云应用** (Cloud apps), select a board and an app. This saves a candidate on your phone. Nothing has been written yet.
2. Connect an EE05 or LCD147 with a USB data cable. Grant Android USB access and return to **设备星系** (Device map). For EE05 Wi-Fi setup, open **无线配网** and use Bluetooth or the device hotspot.
3. Tap the connected board. Check the app, firmware and target slot before deploying. Installing into an occupied slot replaces its app. Keep the cable connected until the board replies, then launch the app and check the screen.

Tap **有更新** to compare an installed app with the available version. **固件更新** updates board firmware separately. The board needs power and internet access to download an update itself.

## Pi brain {#pi-brain}

Open **Pi 大脑 → 交给 Pi → 查看器官** to inspect connected devices without signing into a model. For a drawing, choose **开发应用** and ask Pi to “Draw a blue pixel cat.” Preview the result before installing it. Pi keeps EE05 monochrome drafts separate from LCD147 color drafts.

<div class="pi-examples">
  <div><img src="../../assets/mobile/brain-out-false.png" alt="Signal travelling from Pi through the phone to EE05"><strong>Request sent</strong>Wait for the board to reply.</div>
  <div><img src="../../assets/mobile/brain-back-true.png" alt="LCD147 returning a reply to Pi"><strong>Reply received</strong>Compare the result with the real display.</div>
</div>

These screenshots use demo data. If a request stays unconfirmed, read the device state before trying again.

::: details Model access and remote devices

Pi is bundled with the Android client. Choose the matching GLM or Z.AI plan for your key, or authorize ChatGPT in the system browser. The quota ring appears when the provider reports a remaining allowance. Model tasks send the request and capability list to the selected provider.

Use a trusted, protected HTTPS endpoint ending in `/mcp` for remote access. The phone cannot supply extra authentication headers. Keep unauthenticated MCP services off the public internet.

:::

### Share one preference {#memory}

Connect both devices to the same local network. On the computer, open **海马体** (Hippocampus), start phone sync and select just the preference you want to share. On Android, open **Pi 大脑 → 海马体** and scan the computer’s QR code. Save the copy on the phone. Edit it and send it back to review both versions on the computer.

The code lasts two minutes. Close the computer’s Hippocampus window to end the session. To share a preference with a model, attach it separately to a Pi task.

## LCD147 color workshop {#panel}

Open **光栅工坊** on the LCD147 node. Change `FFBB66` to `FF3366` to change the mouth color. Preview and local compilation work without a model.

**通过 USB 核对目标** only reads the board. Deploying replaces the time-freeze app in slot 7. Stay in preview if you lack a compatible signed recovery package with a higher release number. First-time authorization still needs a computer. Physical validation of this workflow is pending.

## Switch between two boards {#two-boards}

Connect LCD147 and rotate it while viewing live sensor data. Switch to EE05 and check that you see its calendar apps and slots. Reconnect LCD147 and check that only its controls return. Packages must match the actual firmware build. If no package matches, keep the installed app.

## EE05 ownership and drawings

Official apps can run without claiming the board. For personal apps, compare the eight-digit code on the agent, phone and screen before holding B2 for two seconds. Once paired, the same publisher can install compatible updates directly. Another publisher needs one-time approval. The phone and Mac hold separate signing identities.

Unbinding preserves Wi-Fi and personal content. A factory reset clears them. Revoke remote access separately before handing over the board.

[Device catalog](./organs) · [Full mobile guide in Chinese](/guide/mobile)
