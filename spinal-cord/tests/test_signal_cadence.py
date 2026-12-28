"""Mixed-rate subscribers on one simulated IMU, using the real minimum interval."""
from threading import Event
from time import monotonic, sleep
from unittest import TestCase

from hippocampus import Hippocampus
from signal_subscriptions import SignalSubscriptions


class SignalCadenceTests(TestCase):
    def start_pair(self, second_read=None):
        history = Hippocampus()
        ready = Event()
        self.starts = []

        def read(key, wanted):
            if not ready.wait(2) or not wanted():
                return
            started = monotonic()
            self.starts.append(started)
            if len(self.starts) == 2 and second_read:
                second_read(wanted)
            if wanted():
                self.bus.publish(history.save(*key, b"{}"), started)

        self.bus = SignalSubscriptions(lambda organ, signal, **_: (organ, signal, "route"),
                                       read, Event())
        self.addCleanup(self.bus.close)
        self.slow = self.bus.subscribe("motion", "imu", 4100, 2500, 2)["subscription_id"]
        self.fast = self.bus.subscribe("motion", "imu", 4100, 1000, 3)["subscription_id"]
        ready.set()
        self.assertEqual(self.bus.status(self.slow, after_sequence=0, wait_ms=2000)["sequence"], 1)

    def test_fast_completion_does_not_restart_the_slow_interval(self):
        self.start_pair()
        # Fast reads at 0, 1 and 2 seconds. Slow is due at 2.5 seconds and can
        # read at 3 once the IMU's one-second floor allows it, not at 4.5.
        slow = self.bus.status(self.slow, after_sequence=1, wait_ms=5000)
        fast = self.bus.status(self.fast)
        self.assertEqual((fast["state"], fast["sequence"]), ("completed", 3))
        self.assertEqual((slow["state"], slow["sequence"]), ("completed", 2))
        self.assertEqual(len(self.starts), 4)
        self.assertGreaterEqual(min(b - a for a, b in zip(self.starts, self.starts[1:])), 1)

    def test_early_slow_subscriber_cannot_keep_cancelled_fast_read_alive(self):
        started, release, checked = Event(), Event(), Event()
        retained = []

        def delayed(wanted):
            started.set()
            if release.wait(2):
                retained.append(wanted())
                checked.set()

        self.start_pair(delayed)
        self.addCleanup(release.set)
        self.assertTrue(started.wait(2))
        self.bus.unsubscribe(self.fast)
        release.set()
        self.assertTrue(checked.wait(2))
        self.assertEqual(retained, [False])
        self.assertEqual(self.bus.status(self.slow)["state"], "active")

    def test_only_due_subscribers_are_charged_for_a_failed_read(self):
        def fail(wanted):
            raise OSError("simulated IMU failure")

        self.start_pair(fail)
        deadline = monotonic() + 2
        while not self.bus.status(self.fast)["errors"]:
            self.assertLess(monotonic(), deadline)
            sleep(.01)
        self.assertEqual(self.bus.status(self.fast)["errors"], 1)
        self.assertEqual(self.bus.status(self.slow)["errors"], 0)
