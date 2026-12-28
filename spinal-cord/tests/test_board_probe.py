from pathlib import Path
import re
from unittest import TestCase
from unittest.mock import patch

from body.client import Body, FTYPE_RET, PROBE_ID, SPINAL_PROTOCOL_VERSION, probe_receipt
from body.xiao_cam import JpegStream
from nerve_scan import record_board_ack


class BoardProbeTests(TestCase):
    def test_only_the_current_challenge_can_be_acknowledged(self):
        body = Body()
        stale = bytes([PROBE_ID]) + b"s" * 16
        current = bytes([PROBE_ID]) + b"c" * 16
        with patch("secrets.token_bytes", return_value=current[1:]), patch.object(body, "_send_frame"):
            with patch.object(body, "_recv_frame", return_value=(FTYPE_RET, stale)):
                self.assertFalse(body.probe_ack(timeout=.005))
            with patch.object(body, "_recv_frame", side_effect=[(FTYPE_RET, stale), (FTYPE_RET, current)]):
                self.assertTrue(body.probe_ack())

    def test_version_is_only_taken_from_the_matching_receipt(self):
        body = Body()
        current = bytes([PROBE_ID]) + b"c" * 16
        stale = bytes([PROBE_ID]) + b"s" * 16
        replies = [(FTYPE_RET, stale + b"9.9.9".ljust(32, b"\0")),
                   (FTYPE_RET, current + b"0.1.0".ljust(32, b"\0"))]
        with (patch("secrets.token_bytes", return_value=current[1:]), patch.object(body, "_send_frame"),
              patch.object(body, "_recv_frame", side_effect=replies)):
            receipt = body.probe_info()
        self.assertEqual(receipt, {"acknowledged": True, "firmware_version": "0.1.0"})
        device = {"state": "pending"}
        record_board_ack(device, "organ:test", [], receipt)
        self.assertEqual(device["firmware_version"], "0.1.0")

    def test_protocol_version_matches_firmware_definition(self):
        header = (Path(__file__).resolve().parents[2] / "core/protocol_version.h").read_text()
        parts = re.findall(r"^#define SPINAL_PROTOCOL_(?:MAJOR|MINOR|PATCH) (\d+)$", header, re.MULTILINE)
        self.assertEqual(".".join(parts), SPINAL_PROTOCOL_VERSION)

    def test_scan_distinguishes_alignment_from_liveness(self):
        challenge = bytes([PROBE_ID]) + b"c" * 16
        prefix = challenge + b"0.1.0".ljust(32, b"\0")
        item = {"state": "pending"}
        aligned = bytes(map(int, SPINAL_PROTOCOL_VERSION.split(".")))
        for suffix, expected in ((aligned, "aligned"), (bytes([255, 0, 0]), "mismatch"),
                                 (b"", "unknown")):
            with self.subTest(expected=expected):
                record_board_ack(item, "organ:test", [], probe_receipt(challenge, prefix + suffix))
                self.assertEqual(item["protocol_alignment"], expected)
                self.assertEqual(item["state"], "ready")
                self.assertEqual(item["firmware_version"], "0.1.0")
        self.assertNotIn("spinal_protocol_version", item)

    def test_camera_ack_is_read_at_frame_boundary(self):
        ack = b"3e" + b"1" * 102
        jpeg = b"\xff\xd8\nOTA " + ack + b"\n" + b"0" * 80 + b"\xff\xd9"
        received = []
        parser = JpegStream(received.append)
        wire = b"FRAME " + str(len(jpeg)).encode() + b"\n" + jpeg + b"\nOTA " + ack + b"\r\n"
        frames = [frame for offset in range(0, len(wire), 7) for frame in parser.feed(wire[offset:offset + 7])]
        self.assertEqual(frames, [jpeg])
        self.assertEqual(received, [ack])

    def test_gateway_link_does_not_count_as_board_ack(self):
        device = {"state": "ready"}
        links = [{"to": "host:relay", "state": "verified"},
                 {"to": "organ:display", "state": "verified"}]
        record_board_ack(device, "organ:display", links, False)
        self.assertFalse(device["board_ack"])
        self.assertEqual(device["state"], "pending")
        self.assertEqual([link["state"] for link in links], ["verified", "pending"])
