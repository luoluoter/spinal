"""Run a real MCP round trip in-process with a disposable registry."""
import json
import logging
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "spinal-cord/runtime"), str(root / "sdk/py"), str(root)]
from starlette.testclient import TestClient
from PIL import Image
from check_upgrade import open_mcp
from server import Registry
from user_profile import initialize
from mcp_bus import create_app
from templates.organ.panel import Panel
from templates.app.hello import run


def main():
    logging.disable(logging.INFO)
    destination = Path(tempfile.mkdtemp(prefix="spinal-demo-")) / "panel.png"
    with tempfile.TemporaryDirectory() as folder:
        settings = Path(folder) / "roles.json"
        initialize(settings)
        registry = Registry(settings)
        registry.adapters.local[Panel.organ_id] = Panel(destination)
        with TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767") as client:
            protocol, rpc = open_mcp(client)

            def call(name, arguments):
                response, _ = rpc("tools/call", {"name": name, "arguments": arguments})
                if response.get("isError"):
                    raise RuntimeError(response["content"])
                return response.get("structuredContent") or json.loads(response["content"][0]["text"])

            result = run(call, Panel.organ_id)
    with Image.open(destination) as image:
        if list(image.size) != result["output"]["size"] or image.getpixel((160, 85)) != (255, 204, 124):
            raise RuntimeError("Virtual display verification failed")
    print("MCP", protocol, result["execution"]["stage"], destination)


if __name__ == "__main__":
    main()
