# Framework architecture

Spinal gives agents and apps one place to discover devices, call their capabilities, and read the results.

<ol class="doc-flow" aria-label="From a user request to a new camera image">
  <li><strong>1. User and agent</strong><span>The agent understands the request and discovers a camera through MCP</span></li>
  <li><strong>2. Spinal runtime</strong><span>Finds an available connection for that device instance</span></li>
  <li><strong>3. Adapter or gateway</strong><span>Translates the request into a call the camera supports</span></li>
  <li><strong>4. Camera</strong><span>Captures a fresh image and returns it to the agent</span></li>
</ol>

<span id="what-each-layer-does" aria-hidden="true"></span>

## What each layer does {#layers}

| Layer | Responsibility | Repository directory |
| --- | --- | --- |
| Agent | Understands intent, discovers capabilities, and coordinates work | `skills/` |
| Spinal MCP | Device registration, routing, capability calls, and results | `spinal-cord/` |
| Gateways and adapters | Connect hardware and services, and translate requests | `adapters/` |
| Device firmware | Drivers, liveness acknowledgements, board resources, and optional ELF support | `port/` |
| Apps | Workflows, application state, interactions, and reproducible checks | `apps/` |

**MCP connects the agent to Spinal.** The device protocol connects Spinal or the connection owner to device firmware. See `core/PROTOCOL.md` for common frames, liveness probes, and board app lifecycle. Board-specific specs define details such as BLE UUIDs, USB framing, buttons, and slots.

**A scan records observations.** USB enumeration, gateway reachability, a fresh firmware acknowledgement, and a successful capability call each describe a different stage. Check the current acknowledgement or observe the physical result when it matters.

<span id="where-does-app-code-run" aria-hidden="true"></span>

## Where does app code run? {#app-execution}

| Interaction | Who runs it | Example |
| --- | --- | --- |
| One operation | The agent discovers and invokes a capability | EE05 price tag |
| Ongoing workflow | A host app handles the UI, state, and media | Otter Post |
| On-device interaction | An ELF runs on the board ABI and uses device resources | LCD147 Spectrum |

For continuous media or touch, the host app reuses the stream from the current connection owner. A gateway on or near a remote host connects its devices. Spinal tracks instances and connections, while each app owns its workflow state.

<span id="verify-a-camera-request" aria-hidden="true"></span>

## Verify a camera request {#verify-camera-request}

1. Discover the camera and capture capability through `list_organs` and `list_capabilities`.
2. Send a request for the selected device through MCP.
3. Open the returned image and check that it is a fresh capture.

[Protocol reference](./protocol) · [App examples](../apps/)
