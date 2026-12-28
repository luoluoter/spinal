"""Exercise host-side rest over MCP without touching a camera or a physical panel."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest import TestCase
from unittest.mock import patch

from PIL import Image
from starlette.testclient import TestClient

from check_upgrade import open_mcp
from mcp_bus import create_app
from server import Registry


class PowerIntegrationTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.registry = registry = Registry(root / "roles.json")
        registry.adapters.local.clear()
        registry.organs.register("camera", "xiao-cam", "", "127.0.0.1:9001")
        registry.organs.health["camera"] = True
        for organ, kind in (("screen", "lcd147"), ("tag", "ee05")):
            identity, path = f"usb:fixture-{organ}", f"/dev/fixture-{organ}"
            registry.organs.register(organ, kind, "", "", usb_identity=identity)
            registry.devices[path] = (object(), {
                "identity": identity, "usb_identity": identity, "path": path, "name": organ,
                "kind": kind, "state": "ready", "identified": True,
            })
        jpeg = BytesIO()
        Image.new("RGB", (32, 24), "white").save(jpeg, "JPEG")
        self.capture = self.enterContext(patch("mcp_bus.capture_tcp", return_value=(jpeg.getvalue(), (32, 24))))
        self.probe = self.enterContext(patch("organs.probe"))
        self.lcd = self.enterContext(patch.object(registry, "display_lcd",
                                                  return_value={"display": "acknowledged"}))
        self.ink = self.enterContext(patch.object(registry, "display_usb",
                                                  return_value={"refresh": "complete", "ticket": 1}))
        client = self.enterContext(TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767"))
        _, self.rpc = open_mcp(client)
        self.addCleanup(registry.stop.set)

    def call(self, name, **arguments):
        result, _ = self.rpc("tools/call", {"name": name, "arguments": arguments})
        self.assertFalse(result.get("isError"), result)
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    def rest(self, organ_id, duration_ms=30000):
        self.call("organ_rest", organ_id=organ_id, duration_ms=duration_ms)
        status = self.call("organ_power_status", organ_id=organ_id)
        self.assertEqual(status["background_blocked"], bool(duration_ms))

    def subscribe(self, interval_ms=0):
        return self.call("signal_subscribe", organ_id="camera", signal="jpeg",
                         interval_ms=interval_ms)["subscription_id"]

    def wait_idle(self):
        deadline = time.monotonic() + 2
        while self.call("signal_subscription_status")["reader_count"]:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.01)

    def test_rest_allows_manual_capture_and_passive_listeners_only(self):
        self.rest("camera")
        sid = self.subscribe()
        rejected, _ = self.rpc("tools/call", {"name": "signal_subscribe", "arguments": {
            "organ_id": "camera", "signal": "jpeg", "interval_ms": 5000}})
        self.assertTrue(rejected.get("isError"), rejected)
        self.assertEqual(self.call("signal_subscription_status")["reader_count"], 0)
        self.capture.assert_not_called()
        manual = self.call("read_signal", organ_id="camera", signal="jpeg")
        heard = self.call("signal_subscription_status", subscription_id=sid)
        self.assertEqual(heard["latest"]["sample_id"], manual["sample_id"])
        self.assertTrue(self.call("organ_power_status", organ_id="camera")["background_blocked"])
        self.capture.assert_called_once()

    def test_resume_does_not_restore_previously_active_demand(self):
        sid = self.subscribe(5000)
        first = self.call("signal_subscription_status", subscription_id=sid, after_sequence=0, wait_ms=2000)
        self.assertEqual(first["sequence"], 1)
        self.rest("camera")
        self.wait_idle()
        self.rest("camera", 0)
        status = self.call("signal_subscription_status", subscription_id=sid)
        self.assertEqual((status["state"], status["sequence"]), ("power_blocked", 1))
        self.assertEqual(self.call("signal_subscription_status")["reader_count"], 0)
        self.capture.assert_called_once()

    def test_rest_discards_inflight_sample_even_if_released_before_it_returns(self):
        started, release = Event(), Event()

        def delayed_capture(endpoint):
            started.set()
            if not release.wait(3):
                raise TimeoutError("simulated camera timeout")
            return self.capture.return_value

        self.addCleanup(release.set)
        self.capture.side_effect = delayed_capture
        listener = self.subscribe()
        sid = self.subscribe(5000)
        self.assertTrue(started.wait(2))
        self.rest("camera")
        self.rest("camera", 0)
        release.set()
        self.wait_idle()
        self.assertEqual(self.call("signal_subscription_status", subscription_id=sid)["state"], "power_blocked")
        self.assertIsNone(self.call("signal_subscription_status", subscription_id=listener)["latest"])
        self.assertEqual(self.call("history_usage")["entries"], 0)

    def test_automatic_health_probe_skips_resting_camera(self):
        def sweep():
            stop = self.registry.stop
            with patch.object(stop, "wait", side_effect=lambda _: stop.set()):
                self.registry.organs.check(self.registry)
            stop.clear()

        self.rest("camera")
        sweep()
        self.probe.assert_not_called()
        self.rest("camera", 0)
        sweep()
        self.probe.assert_called_once_with("xiao-cam", "127.0.0.1:9001")

    def test_resting_target_blocks_armed_reflex_before_dispatch(self):
        for kind, target in (("lcd147", "screen"), ("ee05", "tag")):
            with self.subTest(target=target):
                bindings = {"sensor": "camera", "panel": target}
                workflow = {
                    "name": "拍照后比心", "purpose": "等待新照片并显示表情", "inputs": {},
                    "slots": {"sensor": {"kind": "xiao-cam"}, "panel": {"kind": kind}},
                    "steps": [{"action": "比心", "verify": "屏幕确认",
                               "reflex": {"on": {"slot": "sensor", "signal": "jpeg", "timeout_ms": 10000},
                                          "show": {"slot": "panel", "mood": "love"}}}],
                }
                self.call("workflow_app_save", app_id=target, workflow=workflow)
                run = self.call("workflow_run_start", run_id=target, app_id=target, bindings=bindings)
                armed = self.call("workflow_run_execute", run_id=target, expected_revision=run["revision"],
                                  confirm_bindings=bindings)
                self.assertEqual(armed["reflex_phase"], "waiting")
                self.rest(target)
                self.call("read_signal", organ_id="camera", signal="jpeg")
                deadline = time.monotonic() + 2
                while True:
                    result = self.call("workflow_run_status", run_id=target)
                    if result["status"] != "in_progress" or time.monotonic() >= deadline:
                        break
                    time.sleep(.01)
                self.assertEqual((result["status"], result["step"]), ("blocked", 0))
                self.assertFalse(result.get("effects"))
                self.lcd.assert_not_called()
                self.ink.assert_not_called()
