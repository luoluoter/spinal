"""No live devices, transports or real profile data."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from organ_power import FRESH_SECONDS, MAX_REST_MS, OrganPower
from ota_receipts import _events


class OrganPowerTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.settings = self.root / "roles.json"
        self.config = self.root / "ota-receipts.json"
        self.log = self.root / "device-status.jsonl"
        self.mac = "123456789abc"
        self.now = 1_800_000_000
        self.clock = self.enterContext(patch("organ_power.time"))
        self.clock.time.return_value = self.now
        self.clock.monotonic.return_value = 10
        self.power = OrganPower(self.settings)

    def bind(self, mac=None):
        self.config.write_text(json.dumps({"panel": {"mac": mac or self.mac, "directory": str(self.root)}}))

    def event(self, stage, **extra):
        row = {"at": self.now, "mac": self.mac, "slot": 16, "build": "a" * 64, "stage": stage, **extra}
        with self.log.open("a") as stream:
            stream.write(json.dumps(row) + "\n")

    def test_hold_is_ephemeral_profile_local_and_distinct_from_device_state(self):
        other = OrganPower(self.root / "other" / "roles.json")
        entry = self.power.rest("panel", 1200)
        self.assertEqual(entry, {"background_blocked": True, "rest_remaining_ms": 1200,
                                 "state": "unknown", "evidence": None, "battery": None})
        self.assertFalse(other.blocked("panel"))
        self.assertFalse(self.power.blocked("other"))
        self.assertFalse(OrganPower(self.settings).blocked("panel"))
        self.assertEqual(list(self.root.iterdir()), [])
        self.clock.monotonic.return_value = 10.5
        self.assertEqual(self.power.status("panel")["rest_remaining_ms"], 700)
        self.clock.time.return_value += 2  # Suspended host
        self.assertFalse(self.power.blocked("panel"))
        self.power.rest("panel", MAX_REST_MS)
        self.clock.time.return_value -= 30
        self.clock.monotonic.return_value += MAX_REST_MS / 1000
        self.assertFalse(self.power.blocked("panel"))
        self.power.rest("panel", 500)
        self.assertFalse(self.power.rest("panel", 0)["background_blocked"])

    def test_invalid_hold_does_not_change_existing_state(self):
        self.power.rest("panel", 600)
        for value in (-1, MAX_REST_MS + 1, None, True, 1.0, "0"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.power.rest("panel", value)
        self.assertEqual(self.power.status("panel")["rest_remaining_ms"], 600)

    def test_stale_standby_protects_until_wake_and_boot_does_not_clear_host_hold(self):
        self.bind()
        self.event("standby", at=self.now - FRESH_SECONDS - 1)
        self.event("failed")
        status = self.power.rest("panel", 0)
        self.assertEqual(status["state"], "standby")
        self.assertTrue(status["background_blocked"])
        self.assertTrue(status["evidence"]["stale"])
        self.assertEqual(status["evidence"]["reported_at"], self.now - FRESH_SECONDS - 1)
        self.assertNotIn(self.mac, str(status))
        self.assertNotIn(str(self.root), str(status))
        self.assertNotIn("build", str(status))
        self.event("woke")
        self.assertFalse(self.power.blocked("panel"))
        self.assertEqual(self.power.status("panel")["state"], "awake")
        self.event("standby")
        self.assertTrue(self.power.blocked("panel"))
        self.power.rest("panel", 4000)
        self.event("booted")
        self.assertTrue(self.power.blocked("panel"))
        self.assertEqual(self.power.status("panel")["state"], "awake")
        self.assertFalse(self.power.rest("panel", 0)["background_blocked"])
        self.clock.time.return_value += FRESH_SECONDS + 1
        self.assertEqual(self.power.status("panel")["state"], "unknown")
        self.assertTrue(self.power.status("panel")["evidence"]["stale"])

    def test_requires_exact_profile_mapping_and_matching_complete_receipts(self):
        self.bind()
        self.event("standby", mac="000000000000")
        self.event("standby", at=self.now + 1)
        self.event("standby", slot=16.0)
        self.event("standby", build="bad")
        self.assertIsNone(self.power.status("panel")["evidence"])
        self.event("standby", at=self.now - 1)
        self.event("woke", at=self.now - 2)
        self.event("woke", at=self.now + 86400)
        self.event("booted", mac="111111111111")
        with self.log.open("a") as file:
            file.write('{"uncompleted"')
        self.assertTrue(self.power.blocked("panel"))
        self.assertFalse(self.power.blocked("Panel"))
        self.assertFalse(OrganPower(self.root / "other" / "roles.json").blocked("panel"))
        self.bind("111111111111")
        self.assertEqual(self.power.status("panel")["state"], "awake")

    def test_no_log_reread_on_get_or_blocked_and_no_wake_on_log_rotation(self):
        self.bind()
        self.event("standby")
        with patch("organ_power._events", wraps=_events) as parse:
            for _ in range(5):
                self.assertTrue(self.power.blocked("panel"))
                self.power.status("panel")["evidence"]["stage"] = "woke"
            parse.assert_called_once()
            self.log.unlink()
            self.assertTrue(self.power.blocked("panel"))
            self.event("trial")
            self.assertTrue(self.power.blocked("panel"))
            self.event("woke")
            self.assertFalse(self.power.blocked("panel"))
            self.assertEqual(parse.call_count, 3)

    def test_no_network_or_linked_files_and_nonfatal_invalid_sources(self):
        self.event("standby")
        other = self.root / "other.json"
        self.bind()
        self.config.rename(other)
        self.config.symlink_to(other)
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            self.assertIsNone(self.power.status("panel")["evidence"])
            self.config.unlink()
            for value in ("invalid", "null", '[]', '{"panel":{"directory":"relative","mac":"123456789abc"}}'):
                self.config.write_text(value)
                self.assertIsNone(self.power.status("panel")["evidence"])
            self.bind()
            self.log.rename(other)
            self.log.symlink_to(other)
            self.assertIsNone(self.power.status("panel")["evidence"])

    def test_unavailable_mapping_cannot_wake_a_known_sleeper_or_follow_an_old_path(self):
        self.bind()
        self.event("standby")
        self.assertTrue(self.power.blocked("panel"))
        self.config.unlink()
        self.event("woke")
        with patch("organ_power._events") as parse:
            self.assertTrue(self.power.blocked("panel"))
            self.config.write_text("{")
            self.assertTrue(self.power.blocked("panel"))
            parse.assert_not_called()
        self.bind()
        self.assertEqual(self.power.status("panel")["state"], "awake")
        self.event("standby")
        self.assertTrue(self.power.blocked("panel"))
        self.bind("111111111111")
        self.assertIsNone(self.power.status("panel")["evidence"])

    def test_battery_uses_measurements_only_never_changes_standby(self):
        self.bind()
        self.event("standby")
        for data in (None, {}, {"battery_mv": True, "battery_percent": 101},
                     {"present": "true", "millivolts": 65536}, {"battery_percent": -1}):
            self.power.observe_battery("panel", data)
            self.assertIsNone(self.power.status("panel")["battery"])
        self.power.observe_battery("panel", {"present": True, "millivolts": 3725, "secret": "hidden"})
        battery = self.power.status("panel")["battery"]
        self.assertEqual(battery, {"present": True, "millivolts": 3725, "reported_at": self.now,
                                   "age_seconds": 0, "stale": False})
        self.assertTrue(self.power.blocked("panel"))
        self.power.observe_battery("panel", {"battery_mv": 3160, "battery_percent": 0, "hardware_id": self.mac})
        self.clock.time.return_value += FRESH_SECONDS + 1
        battery = self.power.status("panel")["battery"]
        self.assertEqual(battery["percent"], 0)
        self.assertTrue(battery["stale"])
        self.assertNotIn("present", battery)
        self.assertNotIn(self.mac, str(battery))
        self.power.observe_battery("panel", {"present": False, "millivolts": 0})
        battery = self.power.status("panel")["battery"]
        self.assertFalse(battery["present"])
        self.assertNotIn("millivolts", battery)
        self.assertIsNone(self.power.status("other")["battery"])
