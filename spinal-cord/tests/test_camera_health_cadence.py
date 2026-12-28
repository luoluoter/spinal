"""Automatic health probes only, using virtual time and no physical transports."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from organs import OrganStore


class CameraHealthCadenceTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = OrganStore(root / "organs.json")
        self.registry = SimpleNamespace(lock=Lock(), event=Mock(), stop=Event())
        self.now = 0
        self.enterContext(patch("organs.time", SimpleNamespace(monotonic=lambda: self.now)))
        self.probe = self.enterContext(patch("organs.probe"))
        self.request = self.enterContext(patch("organs.request"))
        self.direct = self.enterContext(patch("organs.capture"))
        self.usb = self.enterContext(patch("organs.capture_gateway"))

    def sweep(self, at):
        self.now = at
        self.registry.stop.clear()
        with patch.object(self.registry.stop, "wait", side_effect=lambda _: self.registry.stop.set()) as wait:
            self.store.check(self.registry)
            wait.assert_called_once_with(5)

    def test_only_camera_probes_are_throttled_and_manual_scan_is_immediate(self):
        self.store.register("cam", "xiao-cam", "", "127.0.0.1:9001")
        self.store.register("tag", "ee05", "", "127.0.0.1:9002")
        for t in range(0, 60, 5):
            self.sweep(t)
        kinds = [call.args[0] for call in self.probe.call_args_list]
        self.assertEqual(kinds.count("xiao-cam"), 2)
        self.assertEqual(kinds.count("ee05"), 12)
        self.store.check_one(self.registry, "cam", self.store.records["cam"])
        self.assertEqual(self.probe.call_count, 15)
        self.sweep(60)
        self.assertEqual(self.probe.call_count, 16)

    def test_failures_back_off_to_two_minutes_then_success_resets_cadence(self):
        self.store.register("cam", "recamera", "", "127.0.0.1:9001")
        self.probe.side_effect = [OSError()] * 4 + [None, None]
        for attempts, due in enumerate((0, 30, 90, 210, 330, 360), 1):
            if due:
                self.sweep(due - 1)
                self.assertEqual(self.probe.call_count, attempts - 1)
            self.sweep(due)
            self.assertEqual(self.probe.call_count, attempts)
        self.assertTrue(self.store.health["cam"])

    def test_usb_only_camera_is_owned_by_the_existing_reader(self):
        self.store.register("cam", "xiao-cam", "", "", usb_identity="usb:fixture")
        self.sweep(0)
        with self.registry.lock:
            self.store.note_camera_read("cam")
        self.sweep(120)
        for transport in (self.request, self.probe, self.direct, self.usb):
            transport.assert_not_called()
        self.assertNotIn("cam", self.store._camera_checks)

    def test_recent_active_capture_suppresses_probe_but_rebinding_bypasses_cooldown(self):
        self.store.register("cam", "xiao-cam", "", "127.0.0.1:9001")
        self.sweep(0)
        self.now = 20
        with self.registry.lock:
            self.store.note_camera_read("cam")
        self.sweep(49)
        self.assertEqual(self.probe.call_count, 1)
        self.sweep(50)
        self.assertEqual(self.probe.call_count, 2)
        self.store.register("cam", "xiao-cam", "", "127.0.0.1:9003")
        self.store.register("new", "xiao-cam", "", "127.0.0.1:9004")
        self.sweep(55)
        self.assertEqual([c.args[1] for c in self.probe.call_args_list[-2:]],
                         ["127.0.0.1:9003", "127.0.0.1:9004"])

    def test_active_success_wins_against_late_failed_probe(self):
        self.store.register("cam", "xiao-cam", "", "127.0.0.1:9001")

        def late_failure(*args):
            with self.registry.lock:
                self.store.health["cam"] = True
                self.store.note_camera_read("cam")
            raise OSError()

        self.probe.side_effect = late_failure
        self.sweep(0)
        self.assertTrue(self.store.health["cam"])
        self.registry.event.assert_not_called()

    def test_gateway_change_discards_pending_result_and_does_not_keep_cleartext(self):
        self.store.register("cam", "xiao-cam", "", "")
        source = self.store.cameras["cam"] = {"host": "fixture.invalid", "token": "fixture-only"}

        def changed(*args):
            with self.registry.lock:
                source["host"] = "replacement.invalid"
            raise OSError()

        self.request.side_effect = changed
        self.sweep(0)
        self.assertNotIn("cam", self.store.health)
        self.request.side_effect = None
        self.sweep(5)
        self.assertTrue(self.store.health["cam"])
        self.assertEqual(self.request.call_count, 2)
        self.assertNotIn("fixture-only", repr(self.store._camera_checks))
        self.assertNotIn("replacement.invalid", repr(self.store._camera_checks))

    def test_ambiguous_capture_never_prolongs_direct_or_usb_health(self):
        self.store.register("cam", "recamera", "", "")
        self.store.cameras["cam"] = {"direct_preview_url": "ws://main.invalid",
                                     "usb_preview_url": "ws://backup.invalid"}
        self.direct.side_effect = OSError()
        for t in range(0, 95, 5):
            with self.registry.lock:
                self.store.note_camera_read("cam")
            self.sweep(t)
        self.assertEqual(self.direct.call_count, 3)
        self.assertEqual(self.usb.call_count, 4)
        self.assertFalse(self.store.health["cam"])
        self.assertTrue(self.store.camera_usb_health["cam"])
        self.assertEqual(self.store.snapshot([])[0]["path"], "ws://backup.invalid")
        self.store.check_one(self.registry, "cam", self.store.records["cam"])
        self.assertEqual(self.direct.call_count, 4)
        self.assertEqual(self.usb.call_count, 5)
