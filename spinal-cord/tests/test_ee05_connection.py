import unittest
from unittest.mock import Mock

from body.ee05_connection import EE05Connection


class ConnectionTest(unittest.TestCase):
    def test_reconnect_preserves_pending_button_edges(self):
        first, second = Mock(), Mock()
        first.drain_buttons.return_value = [(1, 1, 100), (1, 0, 130)]
        second.drain_buttons.return_value = []
        connection = EE05Connection("target", Mock(side_effect=[first, second]))
        with self.assertRaises(OSError):
            connection.call(Mock(side_effect=OSError("disconnected")))
        first.close.assert_called_once()
        second.caps = ("xiaoee05", 2, 800, 480, 3)
        connection.status = lambda: connection.call(lambda body: {"online": body is second})
        result = connection.button_events()
        second.open.assert_called_once_with("target")
        self.assertTrue(result["online"])
        self.assertEqual(result["events"], [{"button": 1, "down": True, "uptime_ms": 100},
                                            {"button": 1, "down": False, "uptime_ms": 130}])
        self.assertEqual(connection.button_events()["events"], [])
