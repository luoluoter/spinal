"""Signal subscriptions through MCP with isolated camera and IMU transports."""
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


class SignalSubscriptionTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        registry = Registry(root / "roles.json")
        self.registry = registry
        registry.adapters.local.clear()
        identity, port = "usb:fixture-camera", "/dev/fixture-camera"
        registry.organs.register("camera", "xiao-cam", "", "", usb_identity=identity)
        registry.devices[port] = (object(), {
            "identity": identity, "usb_identity": identity, "path": port, "name": "camera",
            "kind": "xiao-cam", "state": "ready", "identified": True,
        })
        jpeg = BytesIO()
        Image.new("RGB", (32, 24), "white").save(jpeg, "JPEG")
        self.capture = self.enterContext(patch.object(registry, "capture_usb_camera",
                                                     return_value=(jpeg.getvalue(), (32, 24))))
        registry.organs.register("motion", "lcd147", "", "")
        registry.organs.imus["motion"] = {"host": "fixture.invalid", "port": 1}
        self.imu = self.enterContext(patch("mcp_bus.request", side_effect=lambda *args, **kwargs:
                                          BytesIO(b'{"hello":{"board":"xiao147"},"samples":[1,2,3]}')))
        client = self.enterContext(TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767"))
        _, self.rpc = open_mcp(client)
        self.addCleanup(registry.stop.set)

    def call(self, name, **arguments):
        result, _ = self.rpc("tools/call", {"name": name, "arguments": arguments})
        self.assertFalse(result.get("isError"), result)
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    def subscribe(self, **options):
        return self.call("signal_subscribe", organ_id="camera", signal="jpeg", **options)["subscription_id"]

    def status(self, subscription_id, **options):
        return self.call("signal_subscription_status", subscription_id=subscription_id, **options)

    def test_passive_wait_expires_without_sampling(self):
        sid = self.subscribe(duration_ms=100)
        ended = self.status(sid, after_sequence=0, wait_ms=2000)
        self.assertEqual((ended["state"], ended["sequence"], ended["latest"]), ("expired", 0, None))
        self.capture.assert_not_called()
        self.imu.assert_not_called()

    def test_cached_reads_do_not_trigger_and_status_contains_only_metadata(self):
        camera = {"organ_id": "camera", "signal": "jpeg"}
        first = self.call("read_signal", **camera)
        sid = self.subscribe()
        listed = self.call("signal_subscription_status")["subscriptions"]
        self.assertEqual([item["subscription_id"] for item in listed], [sid])
        cached = self.call("read_signal", **camera, max_age_ms=60000)
        self.assertEqual((cached["source"], cached["sample_id"]), ("cache", first["sample_id"]))
        waiting = self.status(sid)
        self.assertEqual((waiting["state"], waiting["sequence"], waiting["latest"]), ("active", 0, None))
        fresh = self.call("read_signal", **camera)
        received = self.status(sid, after_sequence=0, wait_ms=1000)
        self.assertEqual(received["sequence"], 1)
        self.assertEqual(received["latest"]["sample_id"], fresh["sample_id"])
        self.assertNotIn("base64", json.dumps(received))
        self.assertNotIn("content", received["latest"])
        saved = self.call("history_get", sample_id=received["latest"]["sample_id"])
        self.assertEqual(saved["content"], fresh["content"])
        self.assertEqual(self.status(sid)["sequence"], 1)
        self.assertEqual(self.capture.call_count, 2)

    def test_one_active_sample_completes_a_reflex_and_a_passive_listener(self):
        bindings = {"sensor": "camera"}
        recipe = {
            "name": "相机提示", "purpose": "收到新照片后在虚拟屏显示比心",
            "inputs": {}, "slots": {"sensor": {"kind": "xiao-cam"}},
            "steps": [{"action": "显示比心", "verify": "虚拟屏回读一致",
                       "reflex": {"on": {"slot": "sensor", "signal": "jpeg", "timeout_ms": 5000},
                                  "show": {"mood": "love"}}}],
        }
        self.call("workflow_app_save", app_id="greeting", workflow=recipe)
        run = self.call("workflow_run_start", run_id="test", app_id="greeting", bindings=bindings)
        self.call("workflow_run_execute", run_id="test", expected_revision=run["revision"],
                  confirm_bindings=bindings)
        listener = self.subscribe(max_samples=1)
        self.capture.assert_not_called()
        active = self.subscribe(interval_ms=5000, max_samples=1)
        sample = self.status(active, after_sequence=0, wait_ms=3000)
        self.assertEqual((sample["state"], sample["sequence"]), ("completed", 1))
        observer = self.status(listener, after_sequence=0, wait_ms=1000)
        self.assertEqual(observer["state"], "completed")
        self.assertEqual(observer["latest"]["sample_id"], sample["latest"]["sample_id"])
        deadline = time.monotonic() + 3
        while True:
            run = self.call("workflow_run_status", run_id="test")
            if run["status"] != "in_progress" or time.monotonic() >= deadline:
                break
            time.sleep(.01)
        self.assertEqual(run["status"], "completed", run)
        proof = run["reports"][-1]["proof"]
        self.assertTrue(proof["simulated"] and proof["verified"])
        self.assertEqual((proof["mood"], proof["sample_id"]), ("love", sample["latest"]["sample_id"]))
        self.capture.assert_called_once()

    def test_stopped_imu_does_not_sample_at_the_next_interval(self):
        sub = self.call("signal_subscribe", organ_id="motion", signal="imu", interval_ms=1000)
        sid = sub["subscription_id"]
        current = self.status(sid, after_sequence=0, wait_ms=2000)
        self.assertEqual((current["sequence"], current["latest"]["signal"]), (1, "imu"))
        self.assertNotIn("samples", current["latest"])
        stopped = self.call("signal_unsubscribe", subscription_id=sid)
        self.assertEqual(stopped["state"], "stopped")
        time.sleep(1.1)
        self.imu.assert_called_once()
        self.capture.assert_not_called()

    def blocked_capture(self):
        started, release = Event(), Event()

        def capture(identity):
            started.set()
            if not release.wait(3):
                raise TimeoutError("simulated capture timeout")
            return self.capture.return_value

        self.addCleanup(release.set)
        self.capture.side_effect = capture
        sid = self.subscribe(interval_ms=5000)
        self.assertTrue(started.wait(2))
        return sid, release

    def wait_idle(self):
        deadline = time.monotonic() + 2
        while self.call("signal_subscription_status")["reader_count"]:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.01)

    def test_no_delivery_or_retention_of_cancelled_inflight_sample(self):
        listener = self.subscribe()
        sid, release = self.blocked_capture()
        self.call("signal_unsubscribe", subscription_id=sid)
        release.set()
        self.wait_idle()
        self.assertEqual(self.status(sid)["state"], "stopped")
        self.assertIsNone(self.status(listener)["latest"])
        self.assertEqual(self.call("history_usage")["entries"], 0)

    def test_rebinding_during_capture_disarms_and_discards_the_frame(self):
        sid, release = self.blocked_capture()
        with self.registry.lock:
            self.registry.organs.records["camera"]["usb_identity"] = "usb:replacement"
        release.set()
        self.wait_idle()
        self.assertEqual(self.status(sid)["state"], "binding_changed")
        self.assertEqual(self.call("history_usage")["entries"], 0)
        self.capture.assert_called_once_with("usb:fixture-camera")

    def test_invalid_subscriptions_are_rejected_before_sampling(self):
        for options in ({"interval_ms": -1}, {"interval_ms": 4999}, {"duration_ms": 0},
                        {"duration_ms": 300001}, {"max_samples": -1}, {"signal": "imu"},
                        {"organ_id": "motion", "signal": "imu", "interval_ms": 999},
                        {"organ_id": "missing"}, {"signal": "unknown"}):
            with self.subTest(options=options):
                args = {"organ_id": "camera", "signal": "jpeg", **options}
                result, _ = self.rpc("tools/call", {"name": "signal_subscribe", "arguments": args})
                self.assertTrue(result.get("isError"), result)
        self.assertEqual(self.call("signal_subscription_status")["subscriptions"], [])
        self.capture.assert_not_called()
        self.imu.assert_not_called()

    def test_pull_and_freshness_over_mcp(self):
        sid = self.subscribe(on_demand=True, interval_ms=5000, max_age_ms=200, deadline_ms=100)
        idle = self.status(sid, after_sequence=0, wait_ms=125)
        self.assertEqual((idle["sequence"], idle["deadline_misses"]), (0, 0))
        self.capture.assert_not_called()
        first = self.call("signal_request_next", subscription_id=sid, after_sequence=0, wait_ms=2000)
        self.assertEqual((first["sequence"], first["freshness"]), (1, "fresh"))
        self.assertNotIn("base64", json.dumps(first))
        sample_id = first["latest"]["sample_id"]
        self.assertEqual(self.call("history_get", sample_id=sample_id, max_age_ms=1000)["source"], "history")
        self.wait_idle()
        time.sleep(.22)
        late = self.call("signal_request_next", subscription_id=sid, after_sequence=0)
        # A real scheduler can take over 100 ms on the initial pull. The idle
        # period must add no misses, even if that first delivery was late.
        self.assertEqual((late["latest"], late["freshness"]), (None, "stale"))
        self.assertFalse(late["request_pending"])
        self.assertEqual(late["deadline_misses"], first["deadline_misses"])
        old, _ = self.rpc("tools/call", {"name": "history_get",
                                        "arguments": {"sample_id": sample_id, "max_age_ms": 200}})
        self.assertTrue(old["isError"])
        self.capture.assert_called_once()
        self.assertEqual(self.call("signal_subscription_status")["reader_count"], 0)

    def test_late_camera_sample_does_not_complete_a_strict_pull(self):
        def delayed(identity):
            time.sleep(.07)
            return self.capture.return_value

        self.capture.side_effect = delayed
        observer = self.subscribe()
        sid = self.subscribe(on_demand=True, interval_ms=5000, max_age_ms=30,
                             max_samples=1, deadline_ms=50)
        result = self.call("signal_request_next", subscription_id=sid, after_sequence=0, wait_ms=1500)
        self.assertEqual((result["sequence"], result["stale_drops"], result["state"]), (0, 1, "active"))
        self.assertGreaterEqual(result["deadline_misses"], 1)
        self.assertIsNone(result["latest"])
        self.assertEqual(self.status(observer)["sequence"], 1)
        self.wait_idle()
        self.capture.assert_called_once()
