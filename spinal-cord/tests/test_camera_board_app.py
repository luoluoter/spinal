import base64
from unittest import TestCase

from body.camera_app import camera_app_command


class CameraPort:
    def __init__(self, reject=None):
        self.reject = reject
        self.writes = []
        self.replies = []

    def write(self, data):
        command = bytes.fromhex(data.strip().split()[1].decode())
        self.writes.append(command[1])
        reply = bytes([0x31, command[1], int(command[1] == self.reject), 16, 0, 5, 0, 0, 0])
        self.replies.append(b"OTA " + reply.hex().encode() + b"\n")

    def read(self, _):
        return self.replies.pop(0)


class CameraBoardAppTest(TestCase):
    def test_install_start_and_stop(self):
        port = CameraPort()
        package = base64.b64encode(b"E" * 2000).decode()
        manifest = base64.b64encode(b"S" * 100).decode()
        self.assertEqual(camera_app_command(port, "install", package, manifest)["release"], 5)
        self.assertEqual(camera_app_command(port, "start")["result"], "applied")
        self.assertEqual(camera_app_command(port, "stop")["result"], "applied")
        self.assertEqual(port.writes, [4, 5, 5, 6, 2, 3])

    def test_rejected_chunk_aborts_transfer(self):
        port = CameraPort(reject=5)
        package = base64.b64encode(b"E" * 52).decode()
        manifest = base64.b64encode(b"S" * 100).decode()
        self.assertEqual(camera_app_command(port, "install", package, manifest)["result"], "failed")
        self.assertEqual(port.writes, [4, 5, 7])


    def test_switch_targets_second_resident_app(self):
        from body.camera_app import control_camera_app, decode_reply

        requests = []

        def exchange(opcode, payload):
            requests.append((opcode, payload))
            return decode_reply(bytes([0x31, opcode, 0, 17, 17, 1, 0, 0, 0, 3]))

        state = control_camera_app(exchange, "switch", app="camera_preview_economy")
        self.assertEqual(requests, [(0x82, b"\x11")])
        self.assertEqual(state["active"], 17)
        self.assertEqual(state["installed_apps"], ["camera_preview", "camera_preview_economy"])

    def test_standard_camera_reply_correlates_requests_and_guards_mutations(self):
        import struct
        from body.camera_app import control_camera_app, decode_reply, matching_reply

        calls = []
        def exchange(opcode, payload):
            request, boot, generation, app = struct.unpack("<IIIB", payload[:13])
            calls.append((opcode, boot, generation, app))
            reply = struct.pack("<BBIBIIBBBB", 0x31, opcode, request, 0, 42, 8, 17, 25, 2, 7)
            self.assertTrue(matching_reply(reply, opcode, payload))
            self.assertFalse(matching_reply(reply, opcode, b"\0\0\0\0" if request else b"\1\0\0\0"))
            return decode_reply(reply)

        state = control_camera_app(exchange, "list", standard=True)
        self.assertEqual(state["installed_apps"], ["camera_preview", "camera_preview_economy"])
        self.assertEqual((state["boot_id"], state["generation"]), (42, 8))
        control_camera_app(exchange, "switch", app="camera_preview_economy", standard=True)
        self.assertEqual(calls, [(0x40, 0, 0, 16), (0x41, 0, 0, 17), (0x42, 42, 8, 17)])

    def test_usb_parser_delivers_standard_trust_reply_between_frames(self):
        import struct
        from body.camera_app import decode_reply
        from body.xiao_cam import JpegStream

        replies = []
        parser = JpegStream(on_app_reply=replies.append)
        receipt = struct.pack("<BBI6sH32s", 0x31, 0x4B, 1, bytes.fromhex("0123456789ab"), 3, b"x" * 32)
        frame = b"\xff\xd8" + bytes(104) + b"\xff\xd9"
        wire = b"FRAME 108\n" + frame + b"\nOTA " + receipt.hex().encode() + b"\n"
        self.assertEqual(list(parser.feed(wire[:140])) + list(parser.feed(wire[140:])), [frame])
        self.assertEqual(decode_reply(replies[0])["publisher_epoch"], 3)

    def test_owner_status_extension(self):
        import struct
        from body.camera_app import decode_reply
        from body.xiao_cam import JpegStream

        replies = []
        parser = JpegStream(on_app_reply=replies.append)
        packet = struct.pack("<BBI6sH32sB", 0x31, 0x4b, 4, bytes(6), 3, b"x"*32, 1)
        list(parser.feed(b"OTA " + packet.hex().encode() + b"\n"))
        self.assertTrue(decode_reply(replies[0])["owned"])
        self.assertEqual(decode_reply(replies[0])["publisher_fingerprint"], "78"*32)
