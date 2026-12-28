from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk" / "py"))
import ota_transport as ota


class FakeBody:
    """Answers raw frames in order and remembers what was sent."""

    def __init__(self, frames, width=412, height=412):
        self.frames = iter(frames)
        self.sent = []
        self.seq = 0
        self.caps = ("watcher", 0x1001B, width, height, 5)

    def _send_frame(self, kind, payload):
        self.sent.append((kind, payload))

    def _recv_frame(self, timeout):
        return next(self.frames)

    def _send_canvas(self, x, y, w, h, codec, payload):
        self.seq += 1
        self.canvas = (x, y, w, h, codec, payload)
        return self.seq

    def connect_serial(self, target, retries=1):
        return self.caps

    def close(self):
        pass


class WatcherOtaTest(unittest.TestCase):
    """The Watcher shares upstream 0x30 between OTA replies and wheel turns."""

    def test_wheel_events_are_not_mistaken_for_ota_replies(self):
        reply = bytes((ota.OTA, ota.INFO, 0)) + bytes(89)
        wheels = [(ota.FTYPE_EVENT, b"\x30" + struct.pack("<i", delta)) for delta in (1, 257)]
        body = FakeBody(wheels + [(ota.FTYPE_EVENT, reply)])
        self.assertEqual(ota.command(body, ota.INFO), bytes(89))

    def test_build_id_requires_the_watcher_project(self):
        image = bytearray(208)
        image[0] = 0xE9
        image[32:36] = b"\x32\x54\xcd\xab"
        image[80:103] = b"body_sensecap_watcher"
        image[176:208] = b"w" * 32
        self.assertEqual(ota.build_id(bytes(image), "sensecap-watcher"), b"w" * 32)
        with self.assertRaises(ValueError):
            ota.build_id(bytes(image), "lcd147")

    def test_canvas_check_needs_the_matching_accepted_receipt(self):
        other = ota.FTYPE_RET, b"\x01" + struct.pack("<HB", 4, 0)
        accepted = ota.FTYPE_RET, b"\x01" + struct.pack("<HB", 1, 0)
        body = FakeBody([(ota.FTYPE_EVENT, b"\x30" + struct.pack("<i", -1)), other, accepted])
        ota.check_canvas(body)
        self.assertEqual(body.canvas, (0, 0, 8, 8, 0, b"\xff\xff" * 64))
        rejected = ota.FTYPE_RET, b"\x01" + struct.pack("<HB", 1, 1)
        with self.assertRaises(ota.BodyError):
            ota.check_canvas(FakeBody([rejected]))

    def test_watcher_connection_checks_the_panel_size(self):
        for width, height, accepted in ((412, 412, True), (320, 172, False)):
            body = FakeBody([], width, height)
            with patch.object(ota, "Body", return_value=body):
                if accepted:
                    with ota.open_board("/dev/example", "sensecap-watcher") as connected:
                        self.assertIs(connected, body)
                else:
                    with self.assertRaises(ota.BodyError), ota.open_board("/dev/example", "sensecap-watcher"):
                        pass


if __name__ == "__main__":
    unittest.main()
