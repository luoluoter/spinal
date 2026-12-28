import tempfile
import time
import unittest
from pathlib import Path

from server import Registry


class McpPresenceTest(unittest.TestCase):
    def test_gateway_binding_survives_restart_and_can_be_released(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "roles.json"
            registry = Registry(settings)
            host = {"id": "host:192.168.1.2", "address": "192.168.1.2", "name": "test-host"}
            self.assertTrue(registry.organs.bind_gateway("room-gateway", host))
            self.assertFalse(registry.organs.bind_gateway("room-gateway", host))
            with self.assertRaisesRegex(ValueError, "已绑定神经节"):
                registry.organs.bind_gateway("another-gateway", host)
            reopened = Registry(settings)
            gateway, = reopened.snapshot()["gateway_organs"]
            self.assertEqual(gateway["state"], "unverified")
            self.assertEqual(gateway["downstream"], [])
            self.assertTrue(reopened.organs.bind_gateway("room-gateway", None))
            self.assertEqual(Registry(settings).snapshot()["gateway_organs"], [])

    def test_closed_and_idle_sessions_do_not_count_as_active(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            now = time.monotonic()
            registry.mcp_sessions = {
                b"a": {"id": "a", "name": "closed client", "seen": now, "closed": True},
                b"b": {"id": "b", "name": "idle client", "seen": now - 121},
                b"probe": {"id": "probe", "name": "online probe", "seen": now,
                           "infrastructure": True},
            }
            state = registry.snapshot()
            self.assertFalse(state["agentActive"])
            self.assertEqual({a["status"] for a in state["agents"]}, {"closed", "idle"})

            registry.mcp_sessions[b"c"] = {"id": "c", "name": "closed client", "seen": now}
            state = registry.snapshot()
            self.assertTrue(state["agentActive"])
            self.assertEqual({a["id"] for a in state["agents"]}, {"b", "c"})
