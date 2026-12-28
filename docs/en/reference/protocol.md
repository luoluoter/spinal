# Protocol reference

| Who communicates | Interface | Purpose | Repository reference |
| --- | --- | --- | --- |
| Agent ↔ Spinal | MCP over Streamable HTTP at `/mcp` | Discover devices, inspect capabilities, and call tools | `spinal-cord/README.md` |
| Spinal ↔ adapter | HTTP capability contract | Declare capabilities and translate calls to a device or service | `spinal-cord/CAPABILITY-CONTRACT.md` |
| Connection owner ↔ firmware | Body device protocol and board transport | Probe, transfer data, and manage board apps | `core/PROTOCOL.md` and the board’s `PROTOCOL.md` |

<span id="mcp-interface-discover-and-call" aria-hidden="true"></span>

## MCP interface: discover and call {#mcp-interface}

Use `list_organs` to find device instances and `list_capabilities` to find available operations. A camera is an instance. `camera.capture@1` identifies an operation and its version. Read the current MCP tool schema before calling it.

### Example: take a fresh photo with a registered camera {#capture-example}

<ol class="doc-flow" aria-label="From device discovery to a captured image">
  <li><strong>Select the camera</strong><span>Use list_organs to identify the camera the user selected.</span></li>
  <li><strong>Request a capture</strong><span>Call camera_snapshot with the camera’s organ ID.</span></li>
  <li><strong>Check the result</strong><span>Confirm that the tool returned a decodable JPEG.</span></li>
</ol>

Pass the following arguments to the MCP tool. Replace `shelf-camera` with the actual ID from discovery. Set `max_age_ms` to 0 to request a fresh capture.

```json
{
  "organ_id": "shelf-camera",
  "max_age_ms": 0
}
```

You can also use `invoke_capability` for cameras discovered through the capability list. For example, a local Mac camera that declares `camera.capture@1` takes `{"organ_id":"mac-camera","capability":"camera.capture@1","arguments":{}}`. This route returns a structured `output` with Base64 JPEG data and image dimensions. Discovery, declared availability, and a successful capture each give you a separate observation.

<span id="adapter-interface-declare-and-invoke" aria-hidden="true"></span>

## Adapter interface: declare and invoke {#adapter-interface}

| Endpoint | Contract |
| --- | --- |
| `GET /v1/describe` | Return capability names, versions, input and output schemas, limits, timeouts, and availability. |
| `POST /v1/invoke` | Call the device or service and return the request ID and result. Use stable failure codes such as `offline` and `timeout`. |
| `GET /v1/jobs/{job_id}` | Return status and completion for capabilities declared as jobs. Repeating a request ID returns the original job. |

<span id="device-interface-frames-on-a-byte-stream" aria-hidden="true"></span>

## Device interface: frames on a byte stream {#device-interface}

<ol class="doc-flow" aria-label="Body frame fields in order">
  <li><strong>Magic</strong><span>2 bytes, bo</span></li>
  <li><strong>Version and type</strong><span>1 byte each. EVENT, CMD, or RET</span></li>
  <li><strong>Length</strong><span>2 bytes, little-endian</span></li>
  <li><strong>Payload</strong><span>Up to 4,096 bytes</span></li>
  <li><strong>CRC16</strong><span>2 bytes covering the preceding fields</span></li>
</ol>

USB or TCP reads can contain a partial frame or several frames. Reassemble and validate them against the specification. A `PROBE_ACK` must echo the current challenge on the current connection within the deadline. Then verify identity, compatibility, and the operation result separately.

`spinal_protocol_info` reports the device protocol version expected by the host. The device protocol, frame encoding, and board firmware are versioned independently. See [Build an on-device ELF](../contribute/elf) for app deployment.
