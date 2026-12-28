# A first organ and application

Run the command in the [main README](../README.md) or use `make demo` with the service and MCP extras installed. The [example](../examples/first_signal.py) owns the temporary profile and the transport. It never opens a physical device.

1. Copy [panel.py](organ/panel.py). Give the adapter its own ID, input schema and output schema. The host chooses where to write. Register the instance in the example's local registry.
2. Copy [hello.py](app/hello.py). Discover the capability, send a unique request and check the receipt. Change the message and inspect the saved image.
3. Run `make test-runtime` to check invalid arguments and stale receipts. For a persistent external organ follow the [adapter contract](../spinal-cord/CAPABILITY-CONTRACT.md). Board ELF apps follow the [firmware ABI](../port/ELF-APPS.md).

Local adapters run trusted Python in the host process. Never load arbitrary code from a device.
