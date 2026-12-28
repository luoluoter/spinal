from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from server import Registry


class LCDUSBPreferenceTest(TestCase):
    def test_registered_network_device_prefers_ready_local_usb(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            port = "/dev/cu.lcd147"
            organ = "lcd147-test"
            identity = "usb:lcd147-test"
            endpoint = "192.0.2.5:7788"
            record = {"kind": "lcd147", "usb_identity": identity, "endpoint": endpoint, "role": ""}
            registry.organs.records[organ] = record
            registry.devices[port] = (object(), {
                "path": port, "identity": identity, "kind": "lcd147", "state": "ready",
            })
            registry.lcd_inputs[(organ, endpoint)] = network = object()
            self.assertIs(registry.lcd_input(organ), network)
            registry.lcd_inputs[port] = usb = object()
            self.assertIs(registry.lcd_input(organ), usb)
            registered, = registry.organs.snapshot([registry.devices[port][1]])
            self.assertEqual(registered["identity"], f"organ:{organ}")
            self.assertEqual(registered["transport"], "USB")
