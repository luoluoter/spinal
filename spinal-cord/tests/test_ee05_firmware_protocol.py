"""EE05 firmware status, review, and exact-version apply on a socket pair."""
import socket
import struct
from unittest import TestCase

from body.client import Body, BodyError, FTYPE_CMD, FTYPE_EVENT
from ee05_board import board_app


class EE05FirmwareTest(TestCase):
    device = bytes(range(6))
    scope = {"hardware_id": device.hex(), "current": "0.5.33"}

    def setUp(self):
        self.body, self.board = Body(), Body()
        self.body.caps = ("xiaoee05", 6, 800, 480, 0)
        self.body.sock, self.board.sock = socket.socketpair()
        self.addCleanup(self.body.sock.close)
        self.addCleanup(self.board.sock.close)

    def command(self, action, **args):
        return board_app(self.body, {"operation": "ink_firmware", "action": action, **args})

    def respond(self, seq, op=0, state=3, size=88, target=b"0.5.34", current=b"0.5.33",
                hardware=device, accepted=1, received=4, percent=40):
        packet = struct.pack("<5BI6s32s32sBII", 0x3c, op, accepted, state, percent, seq, hardware,
                             target, current, 2, received, 10)
        self.board._send_frame(FTYPE_EVENT, packet[:size])

    def requests(self, *commands):
        for seq, op in enumerate(commands, 1):
            kind, data = self.board._recv_frame(.1)
            self.assertEqual(kind, FTYPE_CMD)
            self.assertEqual(data, struct.pack("<BBI", 0x3c, op, seq) +
                             (b"0.5.34".ljust(32, b"\0") if op == 2 else b""))
        with self.assertRaisesRegex(BodyError, "recv timeout"):
            self.board._recv_frame(.01)

    def test_status_supports_legacy_and_progress_frames(self):
        for seq, size in enumerate((79, 80, 88), 1):
            self.respond(seq + 100, op=2)
            self.respond(seq, size=size)
            self.assertEqual(self.command("status"), {
                **self.scope, "accepted": True, "state": 3, "percent": 40, "version": "0.5.34",
                "transfer": 0 if size == 79 else 2, "received": 4 if size == 88 else 0,
                "total": 10 if size == 88 else 0})
        self.requests(0, 0, 0)

    def test_check_and_apply_revalidate_on_same_connection(self):
        self.respond(1, state=0, target=b"")
        self.respond(2, op=1, state=1, target=b"")
        self.assertEqual(self.command("check", **self.scope)["state"], 1)
        self.respond(3)
        self.respond(4, op=2, state=4)
        self.assertEqual(self.command("apply", **self.scope, version="0.5.34")["state"], 4)
        self.requests(0, 1, 0, 2)

    def test_unreviewed_or_changed_target_never_writes(self):
        cases = [({}, {"state": 2}), ({}, {"state": 4}), ({}, {"accepted": 0}),
                 ({}, {"current": b"0.5.31"}), ({}, {"hardware": bytes(range(1, 7))}),
                 ({"hardware_id": None}, {}), ({"current": None}, {}),
                 ({"version": "0.5.35"}, {}), ({"version": "0.5.32"}, {"target": b"0.5.32"})]
        for seq, (args, fields) in enumerate(cases, 1):
            self.respond(seq, **fields)
            with self.assertRaises(ValueError):
                self.command("apply", **{**self.scope, "version": "0.5.34", **args})
        self.requests(*[0] * len(cases))

    def test_reject_malformed_or_misrouted_reply_without_resending(self):
        for seq, fields in enumerate(({"percent": 120}, {"received": 11}, {"state": 14},
                                      {"hardware": bytes(6)}, {"current": b"\xff"}), 1):
            self.respond(seq, **fields)
            with self.assertRaises(BodyError):
                self.command("check", **self.scope)
        self.respond(6)
        self.respond(7, op=2, state=4, hardware=bytes(range(1, 7)))
        with self.assertRaises(BodyError):
            self.command("apply", **self.scope, version="0.5.34")
        self.requests(0, 0, 0, 0, 0, 0, 2)

    def test_no_raw_flash_inputs_or_unknown_operations(self):
        with self.assertRaises(ValueError):
            self.command("check", version="0.5.34", **self.scope)
        with self.assertRaises(ValueError):
            self.command("apply", version="0.5.34", image="bad", **self.scope)
        with self.assertRaises(ValueError):
            self.command("erase")
        self.requests()
