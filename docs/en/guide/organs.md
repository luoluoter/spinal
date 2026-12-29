# Device catalog

Spinal calls each connected device or service an **organ**. Ask your assistant to list the devices it can reach, pick one below and check the result in person. The hardware results here apply to the builds tested. The [0.1.0 downloads](./download) cover the framework and preview clients.

::: details Computer · Camera, microphone and speaker

Allow access when your operating system asks. Have the assistant take a fresh photo or announce the time. Local adapters use the computer’s audio and video devices.

:::

::: details Pi brain · Android agent

Open [Pi brain](./mobile#pi-brain) in the device map. It can call capabilities exposed by Spinal MCP and prepare apps for compatible boards. The Android source supports local compilation of EE05 monochrome drawings and LCD147 color drawings. Pi updates with the phone app.

:::

::: details EE05 · E-paper display

Connect over USB or Wi-Fi. Android supports Bluetooth and device-hotspot setup. Try refreshing the 800 × 480 display or reading button events. The adapter exposes `ee05_display`, `ee05_status` and `ee05_button_events`.

Android supports USB firmware updates. The manual OTA upgrade from 0.5.22 to 0.5.23 passed on hardware. Interrupted downloads and rollback still need testing on EE05.

:::

::: details LCD147 · Color display, touch and motion

Use USB, Wi-Fi or the board’s hotspot. Rotate the board and check the reported orientation, or draw on the display and test touch input. Choose a signed app matching the firmware build.

On-device tests covered signed OTA, keeping the previous firmware after an interrupted download and rolling back after a failed trial boot. See [LCD147 color workshop](./mobile#panel) for the separate app deployment workflow.

:::

::: details SenseCAP Watcher · Voice and wheel

Use USB for canvas and input events. The standalone voice build uses a setup hotspot. In-app hotspot guidance is pending. Hold the wheel to speak, release it and check the subtitles and spoken reply.

The device menu supports manual OTA. An explicit remote upgrade from 0.3.25 to 0.3.26 through MCP passed signature verification and boot confirmation.

:::

::: details XIAO Cam · JPEG capture

Connect by USB or a trusted camera gateway. Ask for a new photo and check for something you just placed in view. Wireless support depends on the firmware and gateway. USB and Wi-Fi tests covered signed updates, interrupted downloads and rollback.

:::

::: details reTerminal Sticky · E-paper and buzzer

Connect through USB to UART. Try the screen, buttons or buzzer with `sticky_status` and `sticky_peripheral`. The current wireless functions scan for nearby signals. Recording and phone-only setup still need testing. The firmware project includes signed OTA and rollback support.

:::

**Ownership.** The EE05 0.5.36 pilot uses USB and a physical button. Computer-side support for LCD147, Watcher builds with app slots, XIAO Cam and Sticky has compiled but still awaits installation on test boards. XIAO Hand has experimental servo firmware and no Spinal MCP driver yet.

[Quick start](./quickstart) · [Android setup](./mobile) · [App examples](../apps/) · [Protocol](../reference/protocol) · [Full catalog in Chinese](/guide/organs)
