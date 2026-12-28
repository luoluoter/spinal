# Find your way around the source

Follow a request from an agent to a device. All paths start at the repository root.

<PathSketch :steps="[
  ['brain', 'Agent', 'skills/'],
  ['net', 'Spinal MCP', 'spinal-cord/runtime/'],
  ['chip', 'Board', 'port/']
]" />

## Runtime and firmware {#runtime}

| What you want to change | Where to start |
| --- | --- |
| First call to a virtual device | [Run the example](./first-signal), then open `templates/app/hello.py` and `templates/organ/panel.py` |
| Discovery and calls | `spinal-cord/runtime/organ_contract.py` describes devices. `mcp_bus.py` and `capability_adapters.py` handle calls and receipts. |
| Remote access | `ganglions/lan/` and `ganglions/cloud/` contain the local and public gateways. |
| Board support | Check `organs/boards.json` for the target. Shared ESP32 components live in `port/esp32/components/` and board drivers in `port/<board>/`. |
| Apps | [App sources](../apps/) live in `apps/`. Check compatibility and ownership in `spinal-cord/runtime/app_library.py`. |

## Android and macOS {#mobile}

Both clients share the Flutter map in `clients/mobile/lib/map/neural_map.dart`. It receives nodes and callbacks. Look in `shell/orbit.dart` for phone interactions and `desktop/local_spinal.dart` for the Mac connection, both under `clients/mobile/lib/`.

## Run the checks

In a Python 3.12 virtual environment, run these commands from the repository root.

```sh
python3 -m pip install -e '.[service,mcp,provision]'
make verify
```

Build the clients, firmware and docs separately. Record the actual board and firmware version when testing hardware.

[Full code map in Chinese](/contribute/codebase)
