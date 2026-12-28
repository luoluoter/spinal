import base64
import socket
import struct
from unittest import TestCase
from unittest.mock import patch

from body.client import Body, CanvasBusy, FTYPE_EVENT, FTYPE_RET, PAYLOAD_MAX
from lcd_input import LCDInput


class BoardAppTest(TestCase):
    def setUp(self):
        self.body = Body()
        self.body.sock, self.peer = socket.socketpair()
        self.addCleanup(self.body.sock.close)
        self.addCleanup(self.peer.close)

    def send(self, kind, payload):
        # Use the real frame writer on the device side as well.
        device = Body()
        device.sock = self.peer
        device._send_frame(kind, payload)

    def test_independent_releases(self):
        for request, entries in enumerate(([(34, 11), (35, 0), (36, 12), (37, 0)],
                                            [(1, 44), (3, 9), (4, 0), (5, 0), (6, 0), (7, 123)]), 1):
            self.send(FTYPE_EVENT, struct.pack("<BBIII", 0x31, 20, request, 17, 4) +
                      b"".join(struct.pack("<BI", *item) for item in entries))
            self.assertEqual(self.body.board_app("releases"), {
                "boot_id": 17, "generation": 4, "releases": {k: v for k, v in entries if v}})

    def test_request_reply_and_stale_status(self):
        self.send(FTYPE_EVENT, struct.pack("<BBIBIIBBBB", 0x31, 2, 99, 0, 17, 4, 1, 1, 1, 1))
        self.send(FTYPE_EVENT, struct.pack("<BBIBIIBBBB", 0x31, 2, 1, 2, 17, 4, 1, 1, 1, 1))
        status = self.body.board_app("activate", expected={"boot_id": 17, "generation": 3}, app=1)
        self.assertEqual((status["result"], status["generation"], status["active"]), ("stale", 4, 1))
        device = Body()
        device.sock = self.peer
        _, payload = device._recv_frame(.1)
        self.assertEqual(struct.unpack("<BBIIIB", payload), (0x31, 2, 1, 17, 3, 1))

    def test_canvas_busy_does_not_prevent_control_reply(self):
        self.send(FTYPE_RET, struct.pack("<BHB", 1, 9, 2))
        with self.assertRaises(CanvasBusy):
            self.body.drain_rets([9], timeout=.1)
        self.send(FTYPE_EVENT, struct.pack("<BBIBIIBBBB", 0x31, 1, 1, 0, 17, 4, 1, 1, 1, 1))
        self.assertEqual(self.body.board_app("status")["active"], 1)

    def test_sd_status_and_old_firmware_reply(self):
        capacity = 32 * 1024 ** 3
        self.send(FTYPE_EVENT, struct.pack("<BBI2siQ", 0x31, 16, 1, b"SD", 0, capacity))
        self.assertEqual(self.body.board_app("sd_status"),
                         {"mounted": True, "mount_error": 0, "capacity_bytes": capacity})
        self.send(FTYPE_EVENT, struct.pack("<BBIBIIBBBB", 0x31, 16, 2, 3, 17, 4, 1, 1, 1, 1))
        self.assertEqual(self.body.board_app("sd_status"), {"result": "unsupported"})

    def test_sd_read_chunk_eof_and_no_mount(self):
        request = struct.pack("<IH", 7, 512) + b"BOOK.TXT"
        self.send(FTYPE_EVENT, struct.pack("<BBI2sBII", 0x31, 17, 1, b"SD", 0, 7, 9) + b"\x00\xff")
        self.assertEqual(self.body.board_app("sd_read", data=request),
                         {"result": "applied", "offset": 7, "total_bytes": 9, "eof": True,
                          "data_base64": base64.b64encode(b"\x00\xff").decode("ascii")})
        device = Body()
        device.sock = self.peer
        _, payload = device._recv_frame(.1)
        self.assertEqual(payload, struct.pack("<BBIIIB", 0x31, 17, 1, 0, 0, 0) + request)
        self.send(FTYPE_EVENT, struct.pack("<BBI2sBII", 0x31, 17, 2, b"SD", 1, 7, 0))
        self.assertEqual(self.body.board_app("sd_read", data=request), {"result": "unmounted"})

    def test_child_lock_and_install_permissions_are_distinct(self):
        self.send(FTYPE_EVENT, struct.pack("<BBIBIIBBBB", 0x31, 1, 1, 0, 17, 4, 1, 1, 2, 2))
        status = self.body.board_app("status")
        self.assertTrue(status["authorized"])
        self.assertFalse(status["install_authorized"])
        self.assertFalse(status["child_locked"])
        self.send(FTYPE_EVENT, struct.pack("<BBIBIIBBBB", 0x31, 2, 2, 6, 17, 5, 1, 6, 2, 2))
        status = self.body.board_app("activate", expected={"boot_id": 17, "generation": 5}, app=2)
        self.assertEqual(status["result"], "locked")
        self.assertFalse(status["authorized"])
        self.assertTrue(status["install_authorized"])
        self.assertTrue(status["child_locked"])

    def test_install_chunks_fit_transport(self):
        package = bytes(range(256)) * 12
        with patch.object(self.body, "board_app", return_value={"result": "applied", "version": 3}) as send:
            self.body.install_board_app(package, {"boot_id": 1, "generation": 2})
        calls = send.call_args_list
        self.assertEqual((calls[1].args[0], calls[-1].args[0]), ("begin", "commit"))
        chunks = [call.kwargs["data"] for call in calls[2:-1]]
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) + 15 <= PAYLOAD_MAX for chunk in chunks))
        self.assertEqual(b"".join(chunks), package)

    def test_streams_close_on_mount_and_can_reopen_on_release(self):
        player = LCDInput()
        audio = player.open_stream("audio")
        touch = player.open_stream("touch", exclusive=True)
        player.update_board_state({"boot_id": 17, "generation": 1, "active": 1})
        self.assertIsNone(audio.read())
        self.assertIsNone(touch.read())
        with self.assertRaisesRegex(ValueError, "板载应用"):
            player.open_stream("audio")
        player.update_board_state({"boot_id": 17, "generation": 2, "active": 0})
        self.assertIsNotNone(player.open_stream("audio"))

    def test_publisher_trust_uses_board_reply_and_standard_mutation_header(self):
        mac = bytes.fromhex("02005e005311")
        digest = bytes(range(32))
        self.send(FTYPE_EVENT, struct.pack("<BBI6sH32s", 0x31, 11, 1, mac, 4, digest))
        trust = self.body.board_app("trust_status")
        self.assertEqual(trust, {"hardware_id": mac.hex(), "publisher_epoch": 4,
                                 "publisher_fingerprint": digest.hex()})
        device = Body()
        device.sock = self.peer
        _, payload = device._recv_frame(.1)
        self.assertEqual(payload, struct.pack("<BBIIIB", 0x31, 11, 1, 0, 0, 0xfe))

        self.send(FTYPE_EVENT, struct.pack("<BBIBIIBBBB", 0x31, 12, 2, 0, 17, 9, 0, 1, 1, 6))
        permit = bytes.fromhex("000400") + b"test-signature"
        result = self.body.board_app("trust_update", expected={"boot_id": 17, "generation": 8}, data=permit)
        self.assertEqual((result["result"], result["generation"]), ("applied", 9))
        _, payload = device._recv_frame(.1)
        self.assertEqual(payload, struct.pack("<BBIIIB", 0x31, 12, 2, 17, 8, 0) + permit)
