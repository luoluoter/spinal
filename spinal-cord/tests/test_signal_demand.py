"""Exercise source scheduling independently of the MCP transport."""
from threading import Event
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import Mock, patch

from hippocampus import Hippocampus
from signal_subscriptions import MAX_READERS, MAX_RECORDS, MAX_SUBSCRIPTIONS, SignalSubscriptions


class SignalDemandTests(TestCase):
    def setUp(self):
        self.history = Hippocampus()
        self.read = Mock(side_effect=self.sample)
        self.bus = SignalSubscriptions(lambda organ, signal, **_: (organ, signal, "route"),
                                       self.read, Event())
        self.addCleanup(self.bus.close)

    def subscribe(self, interval=0, limit=0, organ="motion"):
        result = self.bus.subscribe(organ, "imu", 30000, interval, limit)
        return result["subscription_id"]

    def sample(self, key, wanted):
        start = monotonic()
        if wanted():
            self.bus.publish(self.history.save(*key, b"{}"), start)

    def eventually(self, predicate):
        deadline = monotonic() + 2
        while not predicate():
            self.assertLess(monotonic(), deadline)
            sleep(.01)

    def test_one_read_serves_all_listeners_and_last_active_exit_stops_worker(self):
        passive = self.subscribe()
        subscribers = [self.subscribe(1000, limit=1) for _ in range(4)]
        results = [self.bus.status(sid, 0, 1500) for sid in subscribers]
        self.assertEqual({r["state"] for r in results}, {"completed"})
        self.assertEqual({r["latest"]["sample_id"] for r in results},
                         {self.bus.status(passive)["latest"]["sample_id"]})
        self.eventually(lambda: not self.bus.status()["reader_count"])
        self.read.assert_called_once()

    def test_manual_read_delays_sampling_and_skipped_counts_are_per_consumer(self):
        passive = self.subscribe()
        active = self.subscribe(1000)
        for _ in range(3):
            self.sample(("motion", "imu", "route"), lambda: True)
        sleep(.08)
        self.read.assert_not_called()
        self.assertEqual(self.bus.status(active)["sequence"], 1)
        self.assertEqual(self.bus.status(passive, 0)["skipped"], 2)
        self.assertEqual(self.bus.status(passive, 2)["skipped"], 0)
        self.assertGreaterEqual(self.bus.status(active)["latest"]["age_ms"], 60)

    def test_failed_source_backs_off_and_resubscribe_cannot_force_an_early_retry(self):
        self.read.side_effect = OSError("private endpoint")
        sid = self.subscribe(1000)
        self.eventually(lambda: self.bus.status(sid)["errors"])
        status = self.bus.status(sid)
        self.assertGreater(status["backoff_ms"], 1000)
        self.assertNotIn("private endpoint", str(status))
        self.bus.unsubscribe(sid)
        self.subscribe(1000)
        sleep(.1)
        self.read.assert_called_once()

    def test_passive_lease_cannot_cross_a_route_change(self):
        sid = self.subscribe()
        self.sample(("motion", "imu", "replacement"), lambda: True)
        self.assertEqual(self.bus.status(sid)["state"], "binding_changed")
        self.assertIsNone(self.bus.status(sid)["latest"])

    def test_expired_while_host_suspended_and_shutdown_do_not_restart_capture(self):
        with patch("signal_subscriptions.time", return_value=1):
            sid = self.subscribe()
        self.assertEqual(self.bus.status(sid)["state"], "expired")
        sid = self.subscribe(1000)
        self.bus.close()
        self.assertEqual(self.bus.status(sid)["state"], "stopped")
        self.eventually(lambda: not self.bus.status()["reader_count"])
        self.read.assert_not_called()
        with self.assertRaises(ValueError):
            self.subscribe()

    def test_subscriptions_and_workers_are_bounded_even_with_client_churn(self):
        for _ in range(MAX_RECORDS + 10):
            self.bus.unsubscribe(self.subscribe())
        self.assertEqual(len(self.bus.entries), MAX_RECORDS)
        for i in range(MAX_READERS):
            self.subscribe(1000, organ=f"motion-{i}")
        with self.assertRaises(ValueError):
            self.subscribe(1000, organ="excess")
        for _ in range(MAX_SUBSCRIPTIONS - MAX_READERS):
            self.subscribe()
        with self.assertRaises(ValueError):
            self.subscribe()
        self.assertEqual(len(self.bus.status()["subscriptions"]), MAX_SUBSCRIPTIONS)
