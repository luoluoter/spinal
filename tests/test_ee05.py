import base64
import struct
import sys
import unittest
from unittest.mock import patch
from pathlib import Path
from zlib import crc32

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdk" / "py"))
from body.client import Body, BodyError, FTYPE_CMD, FTYPE_EVENT
from body.ee05 import send_frame
from PIL import Image


class EE05ProtocolTest(unittest.TestCase):
    def test_serial_window_limits_worst_case_tiles_and_preserves_ticket(self):
        body = Body()
        window = []
        credits = 0
        end = []

        def write(kind, payload):
            if payload[0] == 1:
                window.append(len(payload) + 8)
                self.assertLessEqual(len(window), 8)
                self.assertLess(sum(window) + 25, 8192)
            elif payload[0] == 5:
                end.append(payload)

        def acknowledge(timeout):
            nonlocal credits
            self.assertGreater(len(window), 0)
            credits += 1
            window.clear()
            return True

        body._send_frame = write
        body.probe_ack = acknowledge
        body.drain_rets = lambda seqs, timeout: self.assertEqual(seqs, [body._seq])
        # Alternating pixels force the RGB565 raw-row fallback.
        image = Image.frombytes("1", (800, 480), b"\xaa" * 48_000)
        with patch("body.ee05.time.sleep") as sleep:
            send_frame(body, image, 123, serial_window=True)
            sleep.assert_not_called()
        self.assertGreater(credits, 0)
        self.assertEqual(end, [b"\x05" + struct.pack("<I", 123)])

    def test_serial_window_stops_before_end_without_a_fresh_reply(self):
        body = Body()
        writes = []
        body._send_frame = lambda kind, payload: writes.append(payload[0])
        body.probe_ack = lambda timeout: False
        with self.assertRaisesRegex(BodyError, "USB send window"):
            send_frame(body, Image.new("1", (800, 480)), 123, serial_window=True)
        self.assertNotIn(5, writes)

    def test_status_and_interleaved_buttons(self):
        body = Body()
        body.caps = ("xiaoee05", 2, 800, 480, 3)
        frames = iter([
            (FTYPE_EVENT, b"\x04\x01\x01"),
            (FTYPE_EVENT, b"\x04\x03\x00" + struct.pack("<I", 950)),
            (FTYPE_EVENT, b"\x08" + struct.pack(
                "<IBBHBBI6s", 42, 3, 0, 3910, 80, 0b001, 1000, b"\x12\x34\x56\x78\x90\xab"
            )),
        ])
        body._recv_frame = lambda timeout: next(frames)
        writes = []
        body._send_frame = lambda kind, payload: writes.append((kind, payload))
        result = body.ee05_status()
        self.assertEqual(writes, [(FTYPE_CMD, b"\x09")])
        self.assertEqual(result["hardware_id"], "1234567890ab")
        self.assertEqual(result["buttons_down"], [1])
        self.assertEqual((result["ticket"], result["refresh"]), (42, "complete"))
        self.assertEqual(body.wait_button(), (1, 1))
        self.assertEqual(body.drain_buttons(), [(3, 0, 950)])

    def test_tracked_and_legacy_frame_end(self):
        body = Body()
        writes = []
        body._send_frame = lambda kind, payload: writes.append((kind, payload))
        body.begin_frame(800, 480)
        body.end_frame(42)
        body.end_frame()
        body.end_frame(73, fast=True)
        with self.assertRaises(ValueError):
            body.end_frame(fast=True)
        self.assertEqual(writes, [
            (FTYPE_CMD, b"\x04" + struct.pack("<HH", 800, 480)),
            (FTYPE_CMD, b"\x05" + struct.pack("<I", 42)),
            (FTYPE_CMD, b"\x05"),
            (FTYPE_CMD, b"\x05" + struct.pack("<I", 73) + b"\x01"),
        ])

    def test_legacy_firmware_cannot_claim_refresh_status(self):
        body = Body()
        body.caps = ("xiaoee05", 1, 800, 480, 3)
        with self.assertRaises(BodyError):
            body.ee05_status()

    def test_legacy_wallpaper_inventory(self):
        body = Body()
        requests = []
        body._send_frame = lambda kind, payload: requests.append(payload)

        def read_reply(_):
            _, op, slot = requests[-1]
            return FTYPE_EVENT, struct.pack("<6B5I", 10, op, slot, op == 0, 1, 1, 42, 123, 0, 0, 0)

        body._recv_frame = read_reply
        listing = body.ee05_wallpaper("list")
        self.assertEqual(listing["capacity"], 4)
        self.assertEqual(listing["slots"], [{"slot": 1, "crc32": 123}])
        with self.assertRaisesRegex(BodyError, "Update EE05 firmware"):
            body.ee05_wallpaper("clear", 1)

    def test_wallpaper_preview_and_show_ticket(self):
        body = Body()
        requests = []
        bitmap = bytes(range(250)) * 192
        body._send_frame = lambda kind, payload: requests.append(payload)

        def read_reply(_):
            _, op, slot, *args = requests[-1]
            if op == 8:
                start, size = struct.unpack("<HH", bytes(args))
                chunk = bitmap[start:start + size]
            else:
                chunk = b""
            if op == 4 or slot == 5:
                ticket = 42
            else:
                ticket = 43
            fields = (10, op, slot, 1, 16, 5, ticket, 0, 0, 0, 0, crc32(bitmap))
            payload = struct.pack("<6B6I", *fields) if op >= 6 or slot == 5 else b""
            return FTYPE_EVENT, payload + chunk

        body._recv_frame = read_reply
        preview = body.ee05_wallpaper("get", 5)
        self.assertEqual(preview["capacity"], 5)
        self.assertEqual(base64.b64decode(preview["bitmap_base64"]), bitmap)
        self.assertEqual(body.ee05_wallpaper("show", 5)["ticket"], 42)
