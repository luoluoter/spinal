from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from hippocampus import Hippocampus
from history_sqlite import SQLiteHistory
from mcp_history import register_history


class HistoryTest(unittest.TestCase):
    def test_memory_age_budget_and_binding(self):
        history = Hippocampus(max_bytes=5)
        with patch("hippocampus.time.monotonic", return_value=10):
            first = history.save("cam", "jpeg", "a", b"123")
        with patch("hippocampus.time.monotonic", return_value=10.2):
            self.assertIsNone(history.latest("cam", "jpeg", "a", 100))
            self.assertEqual(history.latest("cam", "jpeg", "a", 300), first)
            self.assertIsNone(history.latest("cam", "jpeg", "other", 300))
            history.save("cam", "jpeg", "a", b"456")
            self.assertIsNone(history.get(first.sample_id))

    def test_sqlite_persists_only_allowed_samples_within_budget(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "history.sqlite"
            options = (path, {("cam", "jpeg")}, 60, 5)
            history = SQLiteHistory(*options)
            first = history.save("cam", "jpeg", "a", b"123")
            second = history.save("cam", "jpeg", "a", b"456")
            denied = history.save("other", "jpeg", "a", b"789")
            reopened = SQLiteHistory(*options)
            self.assertIsNone(reopened.get(first.sample_id))
            self.assertIsNone(reopened.get(denied.sample_id))
            self.assertEqual(reopened.get(second.sample_id).data, b"456")
            self.assertEqual(reopened.usage()["bytes"], 3)


class SampleAgeTests(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch("hippocampus.time"))
        self.clock.time.return_value = 1_800_000_000
        self.clock.monotonic.return_value = 10
        self.history = Hippocampus(seconds=60)
        self.sample = self.history.save("motion", "imu", "route", b"{}")

    def test_suspend_then_rollback_does_not_renew_cache_or_metadata(self):
        self.clock.time.return_value += 20
        self.assertIsNone(self.history.latest("motion", "imu", "route", 1000))
        self.assertEqual(self.sample.metadata()["age_ms"], 20000)
        self.clock.time.return_value -= 80
        self.clock.monotonic.return_value += 1
        self.assertIsNone(self.history.latest("motion", "imu", "route", 20000))
        entry, = self.history.history("motion", "imu", 0, 2_000_000_000, 10, 0)
        self.assertEqual(entry["age_ms"], 21000)
        new = self.history.save("motion", "imu", "route", b"{}")
        self.assertEqual((new.received, new.monotonic), (self.clock.time(), self.clock.monotonic()))
        self.assertEqual(self.history.latest("motion", "imu", "route", 1), new)
        self.clock.time.return_value += 39
        self.assertIsNone(self.history.get(self.sample.sample_id))
        self.assertEqual(self.history.get(new.sample_id).age_ms(), 39000)

    def test_host_sleep_counts_towards_retention_without_a_timer(self):
        self.clock.time.return_value += 60
        self.assertEqual(self.history.usage()["bytes"], 0)
        self.assertIsNone(self.history.get(self.sample.sample_id))
        self.assertIsNone(self.history.latest("motion", "imu", "route", 300000))

    def test_frequent_cache_reads_do_not_accumulate_clock_jitter(self):
        for _ in range(128):
            self.clock.monotonic.return_value += 1 / 2048
            self.sample.metadata()
            self.clock.time.return_value += 1 / 2048
            self.assertIs(self.history.latest("motion", "imu", "route", 63), self.sample)
        self.assertEqual(self.sample.age_ms(), 62.5)

    def test_history_max_age_prevents_stale_content_encoding_and_keeps_default(self):
        tools = {}

        def expose():
            return lambda fn: tools.setdefault(fn.__name__, fn)

        content = Mock(return_value={"values": []})
        register_history(expose, self.history, content)
        get = tools["history_get"]
        self.clock.time.return_value += 1
        for age in (-1, 999, 300001, False, 1.5, None):
            with self.subTest(max_age_ms=age), self.assertRaises(ValueError):
                get(self.sample.sample_id, max_age_ms=age)
        content.assert_not_called()
        for result in (get(self.sample.sample_id, max_age_ms=1000), get(self.sample.sample_id)):
            self.assertEqual((result["source"], result["age_ms"]), ("history", 1000))
            self.assertEqual(result["content"], content.return_value)

    def test_sqlite_replay_rejects_future_rows_and_cannot_reset_observed_age(self):
        folder = self.enterContext(TemporaryDirectory())
        options = Path(folder) / "history.sqlite", {("motion", "imu")}, 600, 4096
        with patch("history_sqlite.time", self.clock):
            stored = SQLiteHistory(*options).save("motion", "imu", "route", b"{}")
            self.clock.time.return_value += 30
            reopened = SQLiteHistory(*options)
            self.assertEqual(reopened.get(stored.sample_id).metadata()["age_ms"], 30000)
            self.clock.time.return_value -= 20
            with self.assertRaises(ValueError):
                reopened.get(stored.sample_id).metadata(max_age_ms=20000)
            self.clock.time.return_value -= 11
            self.assertIsNone(reopened.get(stored.sample_id))
            self.assertEqual(reopened.history("motion", "imu", 0, 2_000_000_000, 10, 0), [])
            self.assertEqual(reopened.usage()["bytes"], 0)
            self.clock.time.return_value += 11
            self.clock.monotonic.return_value += 600
            self.assertIsNone(reopened.get(stored.sample_id))
            self.assertEqual(reopened.usage()["bytes"], 0)


class DeploymentTest(unittest.TestCase):
    def test_profile_does_not_create_routes_or_expose_notes(self):
        from hippocampus import annotate_deployment, deployment_path
        with TemporaryDirectory() as tmp:
            settings = Path(tmp) / "roles.json"
            host = {"address": "192.0.2.5", "ganglion_state": "unavailable"}
            hosts = [host.copy()]
            path = deployment_path(settings)
            path.parent.mkdir()
            path.write_text('{"version":1,"hosts":{"192.0.2.5":{"alias":"Workshop","role":"lan-wlan",'
                            '"notes":"private"},"192.0.2.6":{"alias":"Lab","role":"wired-lan"}}}')
            self.assertEqual(annotate_deployment(settings, hosts), "configured")
            self.assertEqual(hosts, [{**host, "deployment": {"alias": "Workshop", "role": "lan-wlan"}}])
            other = [host.copy()]
            self.assertEqual(annotate_deployment(Path(tmp) / "other/roles.json", other), "empty")
            path.write_text("{")
            self.assertEqual(annotate_deployment(settings, other), "unavailable")
            self.assertEqual(other, [host])
