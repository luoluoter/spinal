"""Exercise virtual organs through the same MCP boundary as a real client."""
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from PIL import Image
from starlette.testclient import TestClient

from check_upgrade import open_mcp
from mcp_bus import create_app
from server import Registry


class VirtualLabTest(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        app = create_app(Registry(Path(directory) / "settings.json"), 8767)
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1:8767"))
        _, self.rpc = open_mcp(self.client)

    def invoke(self, name, *, fails=False, **args):
        result, _ = self.rpc("tools/call", {"name": name, "arguments": args})
        self.assertEqual(bool(result.get("isError")), fails, result.get("content", [])[:1] if fails else name)
        if fails:
            return
        block = result["content"][0]
        if block["type"] == "image":
            self.assertEqual(block["mimeType"], "image/png")
            return b64decode(block["data"], validate=True)
        return result.get("structuredContent") or json.loads(block["text"])

    def test_simulated_tools_never_join_hardware_inventory(self):
        tools, _ = self.rpc("tools/list")
        registered = {t["name"]: t for t in tools["tools"]}
        for tool in ("virtual_camera", "virtual_sensor", "virtual_display", "virtual_scene"):
            self.assertTrue(registered[tool]["annotations"]["readOnlyHint"])
        before = self.invoke("list_organs")
        for scene in ("note", "agenda", "pet", "price"):
            for step in range(3):
                with self.subTest(scene=scene, step=step):
                    info = self.invoke("virtual_scene", scene=scene, step=step, lang="zh")
                    self.assertTrue(info["simulated"] and info["verified"])
                    self.assertIn(f"scene={scene}&step={step}&lang=zh", info["url"])
                    self.assertTrue(info["images"])
                    for channel, receipt in info["images"].items():
                        response = self.client.get(receipt["image_url"])
                        self.assertEqual(response.headers["cache-control"], "no-store")
                        self.assertEqual(sha256(response.content).hexdigest(), receipt["sha256"])
                        with Image.open(BytesIO(response.content)) as image:
                            self.assertEqual(image.size, (receipt["width"], receipt["height"]))
                            self.assertNotEqual(image.convert("L").getextrema()[0],
                                                image.convert("L").getextrema()[1])
                        if channel == "camera":
                            self.assertEqual(self.invoke("virtual_camera", subject=scene, step=step), response.content)
                    if scene == "pet":
                        self.assertEqual(self.invoke("virtual_sensor", step=step), info["sensor"])
                        self.assertEqual(info["sensor"]["roll_degrees"], [0, 24, -24][step])
                        self.assertEqual(info["images"]["display"]["sha256"],
                                         self.invoke("first_signal", mood=info["sample"]["mood"])["sha256"])
                    elif scene == "price":
                        self.assertEqual(info["alert"], step == 1)
                        self.assertEqual(info["match"]["status"], "matched" if step == 1 else "unchanged")
                    elif scene == "note":
                        self.assertEqual(info["caption"], info["sample"]["zh"])
        self.assertEqual(self.invoke("list_organs"), before)

    def test_native_drawing_and_input_boundaries(self):
        for board, dimensions in (("ee05", (800, 480)), ("lcd147", (320, 172))):
            rects = [[0, 0, *dimensions, True], [2, 4, 1, 1, False]]
            with Image.open(BytesIO(self.invoke("virtual_display", board=board, rectangles=rects))) as image:
                self.assertEqual(image.size, dimensions)
                self.assertEqual(image.getpixel((2, 4)), (255, 255, 255))
                self.assertEqual(image.getpixel((3, 4)), (0, 0, 0))
            for rect in [[-1, 0, 2, 1, True], [0, 0, 0, 1, True], [*dimensions, 1, 1, True]]:
                self.invoke("virtual_display", board=board, rectangles=[rect], fails=True)
        self.invoke("virtual_scene", scene="pet", step=3, fails=True)
        self.invoke("virtual_scene", scene="unknown", fails=True)
        self.invoke("virtual_camera", subject="hardware", fails=True)
        for path in ("note/2/display", "pet/0/camera", "price/4/display", "unknown/0/camera"):
            self.assertEqual(self.client.get(f"/first-signal/scenes/{path}.png").status_code, 404)
