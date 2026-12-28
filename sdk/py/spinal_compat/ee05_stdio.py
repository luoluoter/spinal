"""Single-device EE05 MCP stdio server."""

import argparse
import base64
import json
from pathlib import Path
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import threading
from typing import Any

from mcp.server.fastmcp import FastMCP

from body.ee05_connection import EE05Connection
from body.ee05 import display_image


def run_bridge(endpoint, organ_id):
    server = FastMCP("Body EE05")

    async def call(name, **arguments):
        async with streamable_http_client(endpoint) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, {"organ_id": organ_id, **arguments})
                if result.isError:
                    raise ValueError(result.content[0].text)
                return json.loads(result.content[0].text)

    @server.tool()
    async def ee05_status() -> dict[str, Any]:
        try:
            return await call("ee05_status")
        except Exception as error:
            return {"online": False, "error": str(error)}

    @server.tool()
    async def ee05_display(image_path: str) -> dict[str, Any]:
        image = Path(image_path).read_bytes()
        return await call("ee05_display", image_base64=base64.b64encode(image).decode("ascii"))

    @server.tool()
    async def ee05_button_events() -> dict[str, Any]:
        return await call("ee05_button_events")

    server.run(transport="stdio")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, help="EE05 serial path or host[:port]")
    parser.add_argument("--mcp", default="http://127.0.0.1:8767/mcp")
    args = parser.parse_args()
    if args.target.startswith("organ:"):
        return run_bridge(args.mcp, args.target.removeprefix("organ:"))
    device = EE05Connection(args.target)
    server = FastMCP("Body EE05")

    @server.tool()
    def ee05_status() -> dict[str, Any]:
        """Read EE05 firmware, identity, battery, buttons and the latest refresh result."""
        return device.status()

    @server.tool()
    def ee05_display(image_path: str) -> dict[str, Any]:
        """Display a local image in black and white and return its actual refresh result."""
        return device.call(lambda body: display_image(body, image_path))

    @server.tool()
    def ee05_button_events() -> dict[str, Any]:
        """Consume buffered B1/B2/B3 press/release events with device uptime timestamps."""
        return device.button_events()

    worker = threading.Thread(target=device.poll, daemon=True)
    worker.start()
    try:
        server.run(transport="stdio")
    finally:
        device.stop.set()
        worker.join()
        if device.body is not None:
            device.body.close()


if __name__ == "__main__":
    main()
