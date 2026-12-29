"""Delivery guarantees for passive, periodic and pull-based signal subscriptions."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic, sleep, time
from unittest import TestCase
from unittest.mock import Mock, patch

from hippocampus import Hippocampus, Sample
from signal_subscriptions import SignalSubscriptions


KEY = ("motion", "imu", "test-route")


class SignalQualityTests(TestCase):
    def setUp(self):
        self.history = Hippocampus()
        self.read = Mock(side_effect=self.capture)
        self.bus = SignalSubscriptions(lambda *args, **kwargs: KEY, self.read, Event())
        self.addCleanup(self.bus.close)

    def capture(self, key, wanted):
        if wanted():
            start = monotonic()
            self.bus.publish(self.history.save(*key, b"{}"), start)

    def subscribe(self, **options):
        args = dict(duration_ms=30000, interval_ms=0, max_samples=0)
        args.update(options)
        return self.bus.subscribe(*KEY[:2], **args)["subscription_id"]

    def pull(self, **options):
        return self.subscribe(interval_ms=1000, on_demand=True, **options)

    def wait_idle(self):
        until = monotonic() + 2
        while self.bus.status()["reader_count"]:
            self.assertLess(monotonic(), until)
            sleep(.005)

    def test_deadlines_are_lazy_cumulative_and_frozen_at_expiry(self):
        with patch("signal_subscriptions.monotonic", return_value=10) as mono, \
                patch("signal_subscriptions.time", return_value=100) as utc, \
                patch("signal_subscriptions.Thread") as thread:
            sid = self.subscribe(duration_ms=1625, deadline_ms=250, max_age_ms=100)
            mono.return_value = 10.125
            utc.return_value = 100.625  # the host slept for part of the wait
            self.assertTrue(self.bus.status(sid)["overdue"])
            self.assertEqual(self.bus.status(sid)["deadline_misses"], 2)
            self.bus.publish(Sample("ok", *KEY, 100.625, 10.125, b""), 10.11, 100.61)
            fresh = self.bus.status(sid)
            self.assertEqual((fresh["freshness"], fresh["overdue"], fresh["deadline_misses"]),
                             ("fresh", False, 2))
            utc.return_value = 101.125
            old = self.bus.status(sid)
            self.assertEqual((old["latest"], old["freshness"], old["sequence"]), (None, "stale", 1))
            self.assertEqual(old["deadline_misses"], 4)
            utc.return_value = 100.625
            self.assertIsNone(self.bus.status(sid)["latest"])
            utc.return_value = 120
            ended = self.bus.status(sid)
            self.assertEqual((ended["state"], ended["deadline_misses"]), ("expired", 6))
            utc.return_value = 500
            self.assertEqual(self.bus.status(sid)["deadline_misses"], 6)
            thread.assert_not_called()
            self.read.assert_not_called()

    def test_slow_acquisition_is_rejected_per_listener_and_does_not_consume_limit(self):
        strict = self.subscribe(max_age_ms=100, max_samples=1)
        other = self.subscribe()
        start = monotonic()
        sample = self.history.save(*KEY, b"{}")
        self.bus.publish(sample, start, time() - 3)
        rejected = self.bus.status(strict, 0)
        self.assertEqual((rejected["sequence"], rejected["stale_drops"], rejected["state"]),
                         (0, 1, "active"))
        self.assertEqual(rejected["skipped"], 0)
        self.assertIsNone(rejected["latest"])
        self.assertEqual(self.bus.status(other)["latest"]["sample_id"], sample.sample_id)
        self.capture(KEY, lambda: True)
        self.assertEqual(self.bus.status(strict)["state"], "completed")
        self.assertEqual(self.bus.status(other, 0)["skipped"], 1)
        self.read.assert_not_called()

    def test_long_wait_returns_on_gap_without_device_io_or_alarm_worker(self):
        sid = self.subscribe(deadline_ms=80)
        start = monotonic()
        status = self.bus.status(sid, 0, 1500)
        self.assertLess(monotonic() - start, 1.)
        self.assertTrue(status["overdue"])
        self.assertGreaterEqual(status["deadline_misses"], 1)
        self.assertEqual(status["skipped"], 0)
        self.assertEqual(self.bus.status()["reader_count"], 0)
        self.read.assert_not_called()

    def test_idle_pull_accepts_no_unsolicited_data_and_read_only_wait_never_starts_it(self):
        with patch("signal_subscriptions.Thread") as thread:
            sid = self.pull(deadline_ms=5)
            self.capture(KEY, lambda: True)
            idle = self.bus.status(sid, 0, 30)
            self.assertEqual((idle["sequence"], idle["deadline_misses"]), (0, 0))
            self.assertFalse(idle["request_pending"])
            self.assertEqual(self.bus.status()["reader_count"], 0)
            thread.assert_not_called()
            self.read.assert_not_called()

    def test_idle_cursor_preserves_both_on_time_and_late_delivery_counts(self):
        # Drive the same request and receipt code without depending on CPU load.
        for delay, expected in ((0.050, 0), (0.150, 1)):
            with self.subTest(delay=delay), patch("signal_subscriptions.monotonic", return_value=10) as mono, \
                    patch("signal_subscriptions.time", return_value=100) as utc:
                sid = self.pull(deadline_ms=100, max_age_ms=200)
                with patch.object(self.bus, "_start"), patch.object(self.bus, "_wait"):
                    self.bus.request_next(sid, 0, 2000)
                mono.return_value, utc.return_value = 10 + delay, 100 + delay
                self.bus.publish(Sample("ok", *KEY, 100 + delay, 10 + delay, b""), 10.01, 100.01)
                first = self.bus.status(sid)
                self.assertEqual((first["freshness"], first["deadline_misses"]), ("fresh", expected))
                mono.return_value, utc.return_value = 11, 101
                idle = self.bus.request_next(sid, 0)
                self.assertEqual((idle["freshness"], idle["deadline_misses"]), ("stale", expected))
                self.assertFalse(idle["request_pending"])
                self.bus.unsubscribe(sid)
        self.read.assert_not_called()

    def test_concurrent_demand_coalesces_and_lost_reply_does_not_replay(self):
        sids = [self.pull() for _ in range(3)]
        ready = Barrier(4)
        def request(sid):
            ready.wait(2)
            return self.bus.request_next(sid, 0, 1500)

        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(request, sids + sids[:1]))
        self.assertEqual([item["sequence"] for item in results], [1] * 4)
        self.assertEqual(len({item["latest"]["sample_id"] for item in results}), 1)
        self.wait_idle()
        self.assertEqual(self.bus.request_next(sids[0], 0, 800)["sequence"], 1)
        self.assertEqual(self.bus.status()["reader_count"], 0)
        self.read.assert_called_once()

    def test_timed_out_request_cannot_deliver_to_a_later_request(self):
        entered, release = Event(), Event()
        retained = []
        def delayed(key, wanted):
            if not wanted():
                return
            entered.set()
            release.wait(2)
            retained.append(wanted())
        self.read.side_effect = delayed
        self.addCleanup(release.set)
        sid = self.pull(deadline_ms=50)
        result = self.bus.request_next(sid, 0, 175)
        self.assertTrue(entered.is_set())
        self.assertFalse(result["request_pending"])
        self.assertEqual(result["deadline_misses"], 3)
        with ThreadPoolExecutor(1) as pool:
            follow = pool.submit(self.bus.request_next, sid, 0, 200)
            until = monotonic() + 1
            while not self.bus.status(sid)["request_pending"]:
                self.assertLess(monotonic(), until)
                sleep(.005)
            release.set()
            self.assertEqual(follow.result()["sequence"], 0)
        self.wait_idle()
        self.assertEqual(retained, [False])
        self.read.assert_called_once()

    def test_blocked_and_stopped_demands_do_not_resume(self):
        sid = self.pull()
        self.bus.blocked = lambda _: True
        self.assertEqual(self.bus.request_next(sid, 0, 1000)["state"], "power_blocked")
        self.bus.blocked = None
        self.assertEqual(self.bus.request_next(sid, 0, 100)["state"], "power_blocked")
        sid = self.pull()
        self.bus.unsubscribe(sid)
        self.assertEqual(self.bus.request_next(sid, 0, 100)["state"], "stopped")
        self.assertEqual(self.history.usage()["entries"], 0)
        self.wait_idle()

    def test_single_failure_ends_request_and_applies_backoff(self):
        self.read.side_effect = OSError("private transport")
        sid = self.pull()
        result = self.bus.request_next(sid, 0, 1000)
        self.assertEqual(result["errors"], 1)
        self.assertNotIn("private transport", str(result))
        self.assertGreater(result["backoff_ms"], 1000)
        self.assertFalse(result["request_pending"])
        self.bus.request_next(sid, 0, 100)
        self.wait_idle()
        self.read.assert_called_once()

    def test_bad_limits_and_future_cursors_rejected_without_work(self):
        for args in (dict(max_age_ms=True), dict(max_age_ms=300001), dict(deadline_ms=-1),
                     dict(deadline_ms=1.0), dict(on_demand=1), dict(on_demand=True)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.subscribe(**args)
        passive, pull = self.subscribe(), self.pull()
        for args in ((passive, 0, 100), (pull, 1, 10), (pull, -1, 10), (pull, 0, 0), (pull, 0, 10001)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.bus.request_next(*args)
        self.read.assert_not_called()

    def test_lease_does_not_grow_after_sleep_and_clock_rollback(self):
        with patch("signal_subscriptions.monotonic", return_value=10) as mono, \
                patch("signal_subscriptions.time", return_value=100) as utc:
            sid = self.pull(duration_ms=10000)
            mono.return_value, utc.return_value = 11, 109
            self.assertEqual(self.bus.status(sid)["remaining_ms"], 1000)
            mono.return_value, utc.return_value = 12, 101
            self.assertEqual(self.bus.request_next(sid, 0, 50)["state"], "expired")
            self.read.assert_not_called()

    def test_record_eviction_cannot_bypass_cooldown(self):
        from signal_subscriptions import MAX_RECORDS
        self.bus.binding = lambda organ, signal, **_: (organ, signal, "route")
        sid = self.pull(max_samples=1)
        self.assertEqual(self.bus.request_next(sid, 0, 1000)["sequence"], 1)
        self.wait_idle()
        for i in range(MAX_RECORDS):
            other = self.bus.subscribe(f"other-{i}", "imu", 10000, 0, 0)
            self.bus.unsubscribe(other["subscription_id"])
        self.assertNotIn(sid, self.bus.entries)
        sid = self.pull()
        with patch("signal_subscriptions.Thread") as thread:
            self.assertEqual(self.bus.request_next(sid, 0, 80)["sequence"], 0)
            thread.assert_not_called()
        self.read.assert_called_once()

    def test_no_fast_retry_when_slow_consumer_finds_source_busy(self):
        from control_api import OrganBusy
        self.read.side_effect = OrganBusy("already reading")
        sid = self.subscribe(interval_ms=60000)
        sleep(1.2)
        self.read.assert_called_once()
        self.assertEqual(self.bus.status(sid)["errors"], 0)
        self.capture(KEY, lambda: True)
        self.assertEqual(self.bus.status(sid)["sequence"], 1)
