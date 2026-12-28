# Connect hardware and services

Start with one capability. For a camera, return a fresh JPEG. For a display, send one image and confirm the refresh.

## Choose how to connect

| Situation | Approach | Reference implementation |
| --- | --- | --- |
| The device already exposes a protocol or HTTP API | A host adapter translates calls into Spinal capabilities | `adapters/local-inference/` |
| You maintain the firmware | Report stable device identity, implement acknowledgements, and handle commands in the board project | `port/xiao_s3_lcd147/` |

Adapters declare capabilities through `GET /v1/describe` and perform them through `POST /v1/invoke`. After registering the adapter, find its capability with `list_capabilities` and make one real call.

## Choose an installation path by board {#board-install-paths}

First-time setup writes firmware to a blank board. An ELF runs an app on existing firmware. Firmware OTA updates the board's firmware. Choose the path for the physical board in front of you.

| Board | Signed blank-board package | ELF through the shared App library | Firmware OTA tool |
| --- | --- | --- | --- |
| XIAO camera | Available | Standard and low-bandwidth camera preview | Available |
| LCD147 display | Available | Pointer, touch trigger, spectrum, camera preview | Available |
| EE05 e-paper display | Available | Vertical stripes, horizontal stripes, calendar | Pending |
| XIAO Hand controller | Available. Check the board guide after reset. | Pending | Pending |
| reTerminal Sticky | Follow the board guide. | Word cards | Available |
| SenseCAP Watcher | Follow the board guide. | Heartbeat messages and an RGB565 canvas slot. | Available |

These are the entry points provided by the framework. For deployment, verify the signed release source, physical target, and version. Ask the agent to rescan after a blank-board reset. The first-install check does not yet enroll XIAO Hand as an organ. [View current acceptance results](../reference/roadmap)

## Build your first adapter

<ol class="doc-flow" aria-label="Adapter development workflow">
  <li><strong>1. Declare</strong><span>Reuse a capability and version, and specify schemas and execution limits</span></li>
  <li><strong>2. Translate</strong><span>Map standard inputs to the device or backend</span></li>
  <li><strong>3. Register</strong><span>Register the instance and call it through MCP</span></li>
  <li><strong>4. Verify</strong><span>Check a real output, oversized input, and backend disconnection</span></li>
</ol>

Check existing implementations for parameter conventions. Keep upstream addresses and credentials in the deployment configuration. Return the same request ID so you can trace a call across the agent, runtime, and adapter. If a capability returns a job ID, verify repeated requests as well as job completion.

Record the instance’s stable identity, how it connects, which versions you tested, and how to reproduce the checks. If you maintain the firmware, document how to recover the board. See [protocols](../reference/protocol#adapter-interface).
