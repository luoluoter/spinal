import unittest
from unittest.mock import patch

from watcher_ganglion import APPLY, CHECK, STATUS, WatcherGanglion


class WatcherGanglionTest(unittest.TestCase):
    def setUp(self):
        self.relay = WatcherGanglion("02005e005310")
        self.device = {"mac": self.relay.mac, "version": "0.3.26", "state": 0, "percent": 0}

    def invoke(self, capability, request_id="test", **arguments):
        return self.relay.invoke({"capability": capability, "request_id": request_id,
                                  "arguments": arguments})["output"]

    def test_offline_devices_reject_mutating_requests(self):
        self.assertFalse(self.invoke(STATUS)["online"])
        with self.assertRaises(ConnectionError):
            self.invoke(APPLY, version="0.3.27")
        self.assertEqual(self.relay.poll(self.device), b"")

    def test_check_and_apply_are_separate_commands(self):
        self.relay.poll(self.device)
        self.assertEqual(self.invoke(CHECK)["stage"], "queued")
        with self.assertRaises(BlockingIOError):
            self.invoke(APPLY, "apply", version="0.3.27")
        self.assertEqual(self.relay.poll(self.device), b"C")
        self.assertEqual(self.invoke(CHECK)["stage"], "delivered")
        with self.assertRaises(ValueError):
            self.invoke(APPLY, version="0.3.27")
        self.assertEqual(self.relay.poll(self.device), b"")
        self.invoke(APPLY, "apply", version="0.3.27")
        self.assertEqual(self.relay.poll(self.device), b"A0.3.27")

    def test_expired_command_is_not_delivered_after_reconnect(self):
        with patch("watcher_ganglion.monotonic", return_value=10):
            self.relay.poll(self.device)
            self.invoke(APPLY, version="0.3.27")
        with patch("watcher_ganglion.monotonic", return_value=41):
            self.assertEqual(self.relay.poll(self.device), b"")
            self.assertEqual(self.invoke(APPLY, version="0.3.27")["stage"], "expired")

    def test_trial_locks_commands_until_confirmed_poll(self):
        self.relay.poll(self.device)
        self.relay.observe_ota({"stage": "trial"})
        self.assertEqual(self.invoke(STATUS)["state"], "trial")
        with self.assertRaises(BlockingIOError):
            self.invoke(CHECK)
        self.relay.poll(dict(self.device, state=10))
        self.assertEqual(self.invoke(CHECK)["stage"], "queued")

    def test_update_progress_locks_new_commands(self):
        self.relay.poll(self.device)
        self.relay.observe_ota({"stage": "verifying", "received": 32, "total": 32})
        status = self.invoke(STATUS)
        self.assertEqual((status["state"], status["percent"]), ("verifying", 100))
        with self.assertRaises(BlockingIOError):
            self.invoke(APPLY, version="0.3.27")


if __name__ == "__main__":
    unittest.main()
