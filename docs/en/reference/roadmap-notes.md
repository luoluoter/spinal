# Milestone notes and evidence

Spinal MCP branches into [core capabilities](./roadmap#core), [ganglia](./roadmap#ganglia) and [organs](./roadmap#organs). The ganglia branch covers wired, wireless and cloud connections, plus recovery after a disconnect. The organs branch splits into [standard organs](./roadmap#regular) and [special organs](./roadmap#special).

Select a node marked + to expand it in place. Select − to collapse just that branch. Direct links open the path to the selected node. Totals count visible milestones and exclude categories.

Switch the [Spinal tech tree](./roadmap) between [horizontal](./roadmap?layout=horizontal) and [vertical](./roadmap?layout=vertical) layouts. Auto adapts to the window size. Select a stage to highlight its nodes and select it again to show the whole tree.

**Progress counts only the current stage’s checklist.** For example, “Test 2/4” on [phone deployment](./roadmap#mobile) counts app filtering and mock USB receipts. Board swaps and physical displays still need checking. Each new stage has its own checklist.

Nodes move from pending through research, development and testing to delivery. A lit node has passed the checks in its stated scope. Local checks and hardware trials are tracked separately. The [ROS 2 branch](./roadmap#ros2) is pending, so proposed trials have no progress score. Retired nodes stay visible and are excluded from the active total.

Install one MCP server with a single prompt. The user tells the agent what to do, and the agent discovers and initializes devices, coordinates them, and verifies the result. The user can do this without writing code and can take their device setup and apps to another computer.

<ol class="doc-flow" aria-label="From user request to a real device result">
  <li><strong>User → agent</strong><span>Describe the task and load the relevant Skill</span></li>
  <li><strong>Agent → Spinal MCP</strong><span>Discover capabilities and select a device instance</span></li>
  <li><strong>Spinal → connection owner</strong><span>Use the local device, adapter, or remote gateway</span></li>
  <li><strong>Device → result</strong><span>Read the actual receipt and verify the physical result where possible</span></li>
</ol>

`spinal-cord/runtime/server.py` assembles registrations, connections, and observations. `mcp_bus.py` exposes tools and the topology view. `organs.py` owns registrations, and `nerve_scan.py` gathers current observations. Live media comes from the connection owner. Board ELFs use the firmware’s drivers and ABI. See [architecture](./architecture) and [protocols](./protocol).

## Organs {#organs}

[Standard organs](./roadmap#regular) include EE05, LCD147, Watcher, XIAO Cam, Sticky and the host’s audio and video devices. Select a device to see the checks behind its status. A verified firmware update covers the listed upgrade and recovery scenarios. Other features have separate checks.

## Special organs {#pi-brain}

**Pi brain** runs in the Android app. It can call organs over Spinal MCP, build apps for EE05 and LCD147, and deploy them to a compatible board. Its [branch](./roadmap#pi) covers model access, quota checks, device calls and deployment.

**ROS 2 robot** is a proposal. Each robot would register as an organ through an optional adapter exposing authorised capabilities. Its [branch](./roadmap#ros2) covers topics, services, actions and robotics trials.

## Milestones

- Install from a public source, discover a device and verify its first result.
- Restore registrations on another host and resolve identity conflicts before use.
- Run a dual-display workflow and recover without repeating confirmed actions.
- Verify signed apps, firmware rollback and recovery of the original MCP configuration.
- Test remote access revocation and reconnection on self-hosted gateways.

## From workflows to reflex arcs {#reflex}

Existing workflows and MCP calls stay compatible. An optional **reflex arc** lets the Spinal runtime execute a step without keeping a model online.

<ol class="doc-flow" aria-label="How a reflex arc runs">
  <li><strong>Wait for a signal</strong><span>Wait for a timer, a fresh JPEG, or a new IMU sample.</span></li>
  <li><strong>Trigger once</strong><span>Show a preset expression on the virtual screen, LCD147, or EE05.</span></li>
  <li><strong>Check the result</strong><span>Check the virtual image or device receipt. Stopping prevents later steps. Commands already sent cannot be recalled.</span></li>
</ol>

**Try a reflex arc.** With runtime dependencies installed, run `python3 examples/reflex_demo.py` in the source directory. The virtual screen smiles and shows a heart after the MCP session closes. A new session checks both images.

**Sample on demand.** A reflex arc never turns on a camera by itself. By default, `signal_subscribe` listens for fresh samples from other apps without requesting any from the device.

- With user authorization, set a positive `interval_ms` to request samples. Allow at least 5 seconds between JPEG captures and 1 second between IMU readings. Each subscription lasts up to 5 minutes. For a single sample, set `max_samples=1` to stop on receipt.
- Subscriptions share a source and keep individual sampling intervals. For occasional previews, set `on_demand` and call `signal_request_next` for each sample. No sampling worker stays active between requests.

<ol class="doc-flow" aria-label="Signal quality checks">
  <li><strong>Is it fresh?</strong><span>Count from the start of acquisition. Withhold stale samples and check again before dispatching a reflex action.</span></li>
  <li><strong>Is it late?</strong><span>Count missed delivery periods separately from read failures and samples skipped by a consumer.</span></li>
  <li><strong>Is another read needed?</strong><span>Release the sampler when demand ends. Only consumers due for data can initiate an active read.</span></li>
</ol>

Run `python3 examples/signal_budget.py` to check request counts and idle behavior on a simulated IMU. Use `max_age_ms` to limit age and `deadline_ms` to detect gaps in delivery. The current JPEG and IMU interfaces cannot establish device frame loss rates.

**Run locally on a gateway.** With short-lived authorization, a gateway can finish a locally prepared, one-time reflex arc after the agent disconnects. Existing probe services leave execution disabled by default. Try `python3 examples/ganglion_demo.py`.

**Pause background activity.** `organ_rest` pauses the runtime’s background sampling and probes for the selected device without putting it to sleep. `organ_power_status` reads only existing battery, standby, and wake reports.

**Validation so far** covers two processes on one host and a virtual screen. Cross-host SSH, LCD147 and EE05 receipts and visible output, and board power consumption still need testing.

The current priority is to check real device receipts, offline recovery and idle power consumption.

## Physical and production release acceptance {#release}

[Spinal 0.1.0](../guide/download) includes the framework and two client previews. An isolated Codex session called MCP tools directly to verify the display and four examples. A separate test upgraded the runtime and rolled back to the same port and profile. The EE05 source baseline is `0.5.36-rc1`. The pixel cat rendered identically from an ELF and from linked code in the ESP32-S3 emulator. The physical screen still needs verification.

For a first [hardware trial](./delivery-plan#rc1-hardware), deploy the cat from the Mac to an empty EE05 slot. Change the heart to a crescent, redeploy as the same owner and check the display after a restart. A pilot board running `0.5.36` does not need a downgrade. Record the RC build separately. Then test selective phone pairing, swapping EE05 and LCD147, Watcher voice recovery after three error barks, and a fresh camera capture.

| What to prepare | What to record |
| --- | --- |
| An anonymously cloneable source URL and a clean environment | Start with the copied homepage prompt. Record the cloned commit and the agent’s actual MCP call result. |
| A dedicated test board of each supported model and a production signed firmware source | Record the physical model, package version, organ ID after reset, and the first actual capture, display, or sensor read. For OTA, record the versions reported during trial boot and rollback. |
| An EE05 test board, a gateway that reports publisher trust, and a production ELF source | Record signature verification, board authorization, installation, the first visible frame, and the installation check after revocation. |
| A reconnected camera, Bluetooth tag, remote LCD147, and speaker | Swap a physical product and record the fresh capture, price match, announcement, and both display results. After interruption, verify which steps already completed. |
| A production runtime source, trusted key, and a maintenance window | Record tool, organ, and app inventories before and after the update. Retest existing device capabilities. Following a failed-candidate drill, verify recovery on the original port and profile. |
| A production cloud service and revocable test-account authorization | Invoke an authorized device from outside the local network. Revoke and retry, then record the cloud rejection and a working local capability. |

## What belongs to the user? {#memory}

| Data | Current location | Backup and restore |
| --- | --- | --- |
| Device registration and names | `<settings-stem>-organs.json` | Preserve logical IDs and roles. Include hardware or network bindings only by user choice and revalidate them after moving. |
| Roles, gateways, and adapters | Settings, `relays.json`, and adapter, camera, display, and IMU source files | Hostnames, network addresses, hardware IDs, and paths can identify a private installation. Keep them in private backups and use fictional values in public examples. |
| App library and settings | `app-library/` next to settings, plus app-specific configuration | Keep user-owned packages, versions, and settings. Recheck target compatibility and publisher trust after restore. |
| Credentials, media, and history | Adapter, deployment, and history storage | Reauthorize credentials. Make media, history, and logs separate user choices. |
| Live verification, sessions, and active routes | Current runtime observations | Scan again and require fresh evidence before showing a device as verified. |

Test three restores first: reinstall on the original host, move to a new host with the same devices, and resolve conflicting names or identities. Use isolated settings and fixtures before touching live data. Run the same capability and app checks before and after.


[Source compatibility](./compatibility) · [Hardware acceptance](./delivery-plan)
