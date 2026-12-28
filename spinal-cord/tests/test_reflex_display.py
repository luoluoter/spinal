"""Exercise reflexes through MCP, mocking only the USB transports."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import patch

from PIL import Image
from starlette.testclient import TestClient

from check_upgrade import open_mcp
from lcd_display import decode_lcd_png
from mcp_bus import create_app
from server import Registry
from virtual_panel import frame


class ReflexDisplayTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        registry = Registry(root / "roles.json")
        registry.adapters.local.clear()
        for organ, kind in (("screen", "lcd147"), ("tag", "ee05"), ("camera", "xiao-cam")):
            identity, port = f"usb:fixture-{organ}", f"/dev/fixture-{organ}"
            registry.organs.register(organ, kind, "", "", usb_identity=identity)
            registry.devices[port] = (object(), {
                "identity": identity, "usb_identity": identity, "path": port, "name": organ,
                "kind": kind, "state": "ready", "identified": True,
            })
        self.lcd = self.enterContext(patch.object(registry, "display_lcd",
                                                  return_value={"display": "acknowledged"}))
        self.ink = self.enterContext(patch.object(registry, "display_usb"))
        jpeg = BytesIO()
        Image.new("RGB", (32, 24), "white").save(jpeg, "JPEG")
        self.capture = self.enterContext(patch.object(registry, "capture_usb_camera",
                                                      return_value=(jpeg.getvalue(), (32, 24))))
        client = self.enterContext(TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767"))
        _, self.rpc = open_mcp(client)
        self.addCleanup(registry.stop.set)

    def call(self, name, **arguments):
        result, _ = self.rpc("tools/call", {"name": name, "arguments": arguments})
        self.assertFalse(result.get("isError"), result)
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    def start(self, kind, target, *, on=None):
        slots = {"panel": {"kind": kind}}
        bindings = {"panel": target}
        if on:
            slots["sensor"] = {"kind": "xiao-cam"}
            bindings["sensor"] = "camera"
        workflow = {
            "name": "显示表情", "purpose": "显示一次并检查设备回执", "inputs": {}, "slots": slots,
            "steps": [{"action": "比心", "verify": "屏幕确认",
                       "reflex": {"on": on or {"delay_ms": 50}, "show": {"slot": "panel", "mood": "love"}}}],
        }
        self.call("workflow_app_save", app_id="show-love", workflow=workflow)
        run = self.call("workflow_run_start", run_id="demo", app_id="show-love", bindings=bindings)
        self.assertEqual(run["status"], "ready")
        return {"run_id": "demo", "expected_revision": run["revision"], "confirm_bindings": bindings}

    def wait_for_result(self):
        deadline = time.monotonic() + 5
        while True:
            run = self.call("workflow_run_status", run_id="demo")
            if run["status"] in ("completed", "blocked"):
                return run
            if time.monotonic() >= deadline:
                self.fail(f"Display did not settle: {run}")
            time.sleep(0.02)

    def test_only_a_new_camera_sample_triggers_the_bound_lcd(self):
        def read(max_age_ms):
            return self.call("read_signal", organ_id="camera", signal="jpeg", max_age_ms=max_age_ms)

        first = read(0)
        args = self.start("lcd147", "screen", on={"slot": "sensor", "signal": "jpeg", "timeout_ms": 3000})
        self.call("workflow_run_execute", **args)
        cached = read(60000)
        self.assertEqual(cached["sample_id"], first["sample_id"])
        self.assertEqual(cached["source"], "cache")
        self.lcd.assert_not_called()
        self.assertNotEqual(read(0)["sample_id"], first["sample_id"])
        run = self.wait_for_result()
        self.assertEqual(run["status"], "completed", run)
        self.assertEqual(run["effects"][0]["receipt"], {"display": "acknowledged"})
        self.assertEqual(self.capture.call_count, 2)
        self.lcd.assert_called_once()
        organ, pixels = self.lcd.call_args.args
        self.assertEqual(organ, "screen")
        self.assertEqual(pixels.tobytes(), decode_lcd_png(frame("love")).tobytes())
        self.ink.assert_not_called()

    def test_lcd_without_acknowledgement_blocks_the_step(self):
        self.lcd.return_value = {"display": "pending"}
        self.call("workflow_run_execute", **self.start("lcd147", "screen"))
        run = self.wait_for_result()
        self.assertEqual((run["status"], run["step"]), ("blocked", 0), run)
        self.assertNotIn("receipt", run["effects"][0])
        self.lcd.assert_called_once()

    def test_bound_ink_display_requires_confirmation_and_complete_refresh(self):
        args = self.start("ee05", "tag")
        self.ink.return_value = {"refresh": "complete", "ticket": 17}
        wrong, _ = self.rpc("tools/call", {"name": "workflow_run_execute",
                                           "arguments": {**args, "confirm_bindings": {"panel": "screen"}}})
        self.assertTrue(wrong.get("isError"), wrong)
        self.ink.assert_not_called()
        self.call("workflow_run_execute", **args)
        run = self.wait_for_result()
        self.assertEqual(run["status"], "completed", run)
        self.assertEqual(run["effects"][0]["receipt"], self.ink.return_value)
        self.ink.assert_called_once()
        identity, kind, data = self.ink.call_args.args
        self.assertEqual((identity, kind), ("usb:fixture-tag", "ee05"))
        with Image.open(BytesIO(data), formats=["PNG"]) as image:
            low, high = image.convert("L").getextrema()
            self.assertLess(low, high)
        self.lcd.assert_not_called()

    def test_queued_ink_refresh_is_not_success_and_is_not_replayed(self):
        self.ink.return_value = {"refresh": "queued", "ticket": 18}
        self.call("workflow_run_execute", **self.start("ee05", "tag"))
        run = self.wait_for_result()
        self.assertEqual((run["status"], run["step"]), ("blocked", 0), run)
        self.assertEqual(run["effects"][0]["receipt"], self.ink.return_value)
        self.ink.assert_called_once()

    def test_contradictory_ink_receipt_is_not_a_success(self):
        self.ink.return_value = {"error": "failed", "refresh": "complete", "ticket": 19}
        self.call("workflow_run_execute", **self.start("ee05", "tag"))
        run = self.wait_for_result()
        self.assertEqual(run["status"], "blocked")
        self.assertNotIn("receipt", run["effects"][0])
