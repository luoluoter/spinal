"""Wire-level EE05 owner checks with an isolated P-256 signer and no hardware."""
import hashlib
from pathlib import Path
import socket
import struct
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from app_library import DOMAIN
from app_publish import encode, personal_key, sign
from body.client import Body, BodyError, FTYPE_CMD, FTYPE_EVENT
from ee05_board import board_app


class EE05OwnerTest(TestCase):
    device = bytes(range(6))
    other = bytes(range(32))
    expected = {"boot_id": 8, "generation": 4}
    state = {**expected, "version": 7, "result": "applied", "active": 0, "installed_mask": 32}
    owner = {**expected, "owned": False, "publisher_fingerprint": None,
             "hardware_id": device.hex(), "publisher_epoch": 3}

    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as tmp:
            key = personal_key(Path(tmp))
            cls.publisher = subprocess.check_output(
                ["openssl", "pkey", "-in", str(key), "-pubout", "-outform", "DER"])
            cls.hash = hashlib.sha256(cls.publisher).digest()
            cls.elf = b"\x7fELF\x01\x01" + bytes(12) + b"^\0" + bytes(980)
            header = struct.pack("<II", len(cls.elf), 17) + hashlib.sha256(cls.elf).digest()
            cls.manifest = header + sign(key, DOMAIN + bytes([37]) + header)
        cls.bind = {**cls.expected, "mode": "bind", "app": "today", "operation": "ink_authorize",
                    "hardware_id": cls.device.hex(), "publisher_epoch": 3, "publisher_fingerprint": None,
                    "publisher_base64": encode(cls.publisher), "package_base64": encode(cls.elf),
                    "manifest_base64": encode(cls.manifest)}
        cls.guest = {**cls.bind, "mode": "guest", "publisher_fingerprint": cls.other.hex()}

    def setUp(self):
        self.body, self.peer = Body(), Body()
        self.body.sock, self.peer.sock = socket.socketpair()
        self.addCleanup(self.body.sock.close)
        self.addCleanup(self.peer.sock.close)

    def status(self, op, seq, result=0, generation=4):
        self.peer._send_frame(FTYPE_EVENT, struct.pack(
            "<BBIBIIBBBBB", 0x31, op, seq, result, 8, generation, 0, 5, 1, 7, 1))

    def ownership(self, seq, key=bytes(32), owned=0, generation=4, epoch=3):
        self.peer._send_frame(FTYPE_EVENT, struct.pack(
            "<BBIII6sH32sB", 0x31, 21, seq, 8, generation, self.device, epoch, key, owned))

    def review(self, guest=False):
        self.status(1, 1)
        self.peer._send_frame(FTYPE_EVENT, struct.pack(
            "<BBIII" + "BI" * 4, 0x31, 20, 2, 8, 4, 34, 0, 35, 0, 36, 0, 37, 16))
        self.ownership(3, self.other if guest else bytes(32), int(guest))
        self.status(22, 4)

    def requests(self, operations):
        data = []
        for seq, op in enumerate(operations, 1):
            kind, msg = self.peer._recv_frame(.1)
            self.assertEqual(kind, FTYPE_CMD)
            self.assertEqual(struct.unpack_from("<BBI", msg), (0x31, op, seq))
            if op in (22, 23, 5, 6):
                self.assertEqual(struct.unpack_from("<II", msg, 6), (8, 4))
            data.append(msg[14:])
        return data

    def test_legacy_publisher_not_confused_with_owner(self):
        self.status(1, 1)
        self.status(21, 2, result=3)
        self.peer._send_frame(FTYPE_EVENT, struct.pack(
            "<BBI6sH32s", 0x31, 11, 3, self.device, 3, self.hash))
        trust = board_app(self.body, {"operation": "trust_status"})
        self.assertNotIn("owned", trust)
        self.assertEqual(trust["publisher_fingerprint"], self.hash.hex())
        self.requests([1, 21, 11])

    def test_current_usb_owner_requires_matching_generation_and_well_formed_flag(self):
        self.status(1, 1)
        self.ownership(2, self.hash, 1)
        trust = board_app(self.body, {"operation": "trust_status"})
        self.assertEqual(trust, {**self.owner, "owned": True, "publisher_fingerprint": self.hash.hex()})
        self.status(1, 3)
        self.ownership(4, self.hash, 1, generation=5)
        with self.assertRaises(ValueError):
            board_app(self.body, {"operation": "trust_status"})
        for seq, flag, key in [(5, 2, self.hash), (6, 1, bytes(32))]:
            self.ownership(seq, key, flag)
            with self.assertRaises(BodyError):
                self.body.board_app("owner_status")

    @patch("ee05_board.time.sleep")
    def test_claim_waits_for_physical_approval_and_reads_owner_back(self, sleep):
        self.review()
        self.status(23, 5, result=6)
        self.status(23, 6, generation=5)
        self.ownership(7, self.hash, 1, generation=5, epoch=4)
        reply = board_app(self.body, self.bind)
        self.assertEqual(reply, {**self.owner, "owned": True, "result": "applied", "generation": 5,
                                 "publisher_epoch": 4, "publisher_fingerprint": self.hash.hex()})
        sent = self.requests([1, 20, 21, 22, 23, 23, 21])
        self.assertEqual(sent[3:6], [bytes([1, 37]) + self.publisher + self.manifest] * 3)

    @patch("ee05_board.time.sleep")
    def test_single_install_resumes_transfer_without_repeating_begin(self, sleep):
        self.review(guest=True)
        self.status(23, 5)
        self.status(5, 6)
        self.status(5, 7)
        self.status(6, 8, generation=5)
        reply = board_app(self.body, self.guest)
        self.assertEqual((reply["result"], reply["generation"]), ("applied", 5))
        sent = self.requests([1, 20, 21, 22, 23, 5, 5, 6])
        self.assertEqual(sent[3:5], [bytes([37]) + self.publisher + self.manifest] * 2)
        self.assertEqual(sent[5][1:] + sent[6][1:], self.elf)
        self.assertEqual(sent[7], bytes([37]))

    def test_reject_before_request_if_review_or_elf_changes(self):
        for changes, status, releases, owner in [
            ({"app": "wallpaper"}, {}, {}, {}),
            ({"app": "calendar"}, {}, {}, {}),
            ({"package_base64": encode(self.elf[:-1]+b"!")}, {}, {}, {}),
            ({"mode": "guest"}, {}, {}, {}),
            ({"hardware_id": bytes(6).hex()}, {}, {}, {}),
            ({"publisher_epoch": True}, {}, {}, {}),
            ({}, {"active": 34}, {}, {}),
            ({}, {"generation": 9}, {}, {}),
            ({}, {}, {"releases": {37: 17}}, {}),
            ({}, {}, {"releases": {}}, {}),
            ({}, {}, {"boot_id": 9}, {}),
            ({}, {}, {}, {"owned": True, "publisher_fingerprint": self.other.hex()}),
            ({"publisher_fingerprint": self.hash.hex()}, {}, {}, {"publisher_fingerprint": self.hash.hex()}),
            ({}, {}, {}, {"result": "unsupported"}),
        ]:
            body = Mock()
            body.board_app.side_effect = [{**self.state, **status},
                                          {**self.expected, "releases": {37: 16}, **releases},
                                          {**self.owner, **owner}]
            with self.subTest(fields=list(changes), status=status, releases=releases, owner=owner):
                with self.assertRaises(ValueError):
                    board_app(body, {**self.bind, **changes})
                self.assertNotIn("owner_request", [call.args[0] for call in body.board_app.call_args_list])
                body.write_started_board_app.assert_not_called()

    @patch("ee05_board.time.sleep")
    def test_unconfirmed_or_lost_response_never_continues(self, sleep):
        for reply in [None, {**self.state, "result": "stale"}, {**self.state, "boot_id": 9}]:
            body = Mock()
            body.board_app.side_effect = [
                self.state, {**self.expected, "releases": {37: 16}},
                {**self.owner, "owned": True, "publisher_fingerprint": self.other.hex()},
                self.state, reply]
            with self.assertRaises(ValueError):
                board_app(body, self.guest)
            self.assertEqual([call.args[0] for call in body.board_app.call_args_list],
                             ["status", "releases", "owner_status", "owner_request", "owner_commit"])
            body.write_started_board_app.assert_not_called()
