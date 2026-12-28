# Send a message to a virtual screen

Try the [browser demo](../guide/quickstart) first, or use the Python example to send your own text through MCP.

<PathSketch :steps="[
  ['app', 'Your app', 'hello.py'],
  ['net', 'Discover and call', 'Spinal MCP'],
  ['screen', 'Virtual screen', 'panel.png']
]" />

With `uv` installed, run this from the repository root. The first run downloads dependencies.

```sh
uv run --python 3.12 --no-project --with '.[service,mcp]' examples/first_signal.py
```

Look for `responded` and open the PNG at the end of the line.

![The virtual screen shows three connected lines and the greeting Hello, Spinal!](../../assets/first-signal.png)

## Change the greeting

In `templates/app/hello.py`, replace `Hello, Spinal!` with `My first organ`. Run the command again and open the new image. The virtual panel in `templates/organ/panel.py` accepts 1 to 24 printable ASCII characters.

The example uses a temporary profile and an in-process MCP session. It checks the request and device IDs, image dimensions and a sample pixel. The PNG remains available after the temporary registry closes.

[Code map](./codebase) · [Connect hardware](./hardware) · [Chinese guide](/contribute/first-signal)
