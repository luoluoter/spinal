import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from PIL import Image
from starlette.testclient import TestClient

from check_upgrade import open_mcp
from mcp_bus import create_app
from server import Registry


class VirtualPanelTest(TestCase):
    def test_mcp_preview_matches_png_and_preserves_discovery(self):
        with TemporaryDirectory() as tmp:
            registry = Registry(Path(tmp) / "roles.json")
            with TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767") as client:
                self.assertIn('data-mode="mcp"', client.get("/first-signal/").text)
                _, call = open_mcp(client)

                def invoke(name, **kwargs):
                    result, _ = call("tools/call", {"name": name, "arguments": kwargs})
                    self.assertFalse(result.get("isError"))
                    return result.get("structuredContent") or json.loads(result["content"][0]["text"])

                before = invoke("list_organs")
                frames = set()
                for mood in ("happy", "love", "sleep"):
                    info = invoke("first_signal", mood=mood)
                    self.assertTrue(info["simulated"] and info["verified"])
                    self.assertEqual(info["mood"], mood)
                    self.assertEqual(info["url"], f"http://127.0.0.1:8767/first-signal/?mood={mood}")
                    response = client.get(info["image_url"])
                    self.assertEqual(response.headers["content-type"], "image/png")
                    self.assertEqual(sha256(response.content).hexdigest(), info["sha256"])
                    with Image.open(BytesIO(response.content)) as image:
                        self.assertEqual(image.size, (320, 172))
                        self.assertGreater(len(image.getcolors()), 2)
                        frames.add(image.tobytes())
                self.assertEqual(len(frames), 3)
                self.assertEqual(invoke("first_signal")["mood"], "happy")
                bad, _ = call("tools/call", {"name": "first_signal", "arguments": {"mood": "unknown"}})
                self.assertTrue(bad["isError"])
                self.assertEqual(client.get("/first-signal/unknown.png").status_code, 404)
                self.assertEqual(invoke("list_organs"), before)

    def test_disabled_mcp_serves_offline_page(self):
        with TemporaryDirectory() as tmp:
            app = create_app(Registry(Path(tmp) / "roles.json"), 8767, enable_mcp=False)
            with TestClient(app, base_url="http://127.0.0.1:8767") as client:
                self.assertIn('data-mode="offline"', client.get("/first-signal/").text)
