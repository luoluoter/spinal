from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
from threading import Thread
import time
from unittest import TestCase

import numpy as np

from body.client import Body, BodyError, FTYPE_EVENT, FTYPE_RET, crc16
from server import Registry


def frame(kind, payload):
    data = b"bo\x01" + bytes([kind]) + struct.pack("<H", len(payload)) + payload
    return data + struct.pack("<H", crc16(data))


class LCDTCPTest(TestCase):
    def until(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.01)
        self.fail("TCP session did not reach the expected state")

    def test_partial_frame_survives_idle_timeout(self):
        left, right = socket.socketpair()
        with left, right:
            body = Body()
            body.sock = left
            message = frame(FTYPE_EVENT, b"\x02" + struct.pack("<HHB", 40, 100, 0))
            right.sendall(message[:7])
            with self.assertRaisesRegex(BodyError, "recv timeout"):
                body._pump(.01)
            right.sendall(message[7:])
            body._pump(.1)
            self.assertEqual(body._touches, [(40, 100, 0)])

    def test_display_ack_wait_drains_audio_and_touch_before_ack(self):
        left, right = socket.socketpair()
        with left, right:
            body = Body()
            body.sock = left
            observations = []
            pcm = bytes(640)

            def service_input():
                observations.append((list(body._audios), list(body._touches)))
                body._audios.clear()
                body._touches.clear()
                if len(observations) == 2:
                    right.sendall(frame(FTYPE_RET, struct.pack("<BHB", 1, 7, 0)))

            right.sendall(frame(FTYPE_EVENT, b"\x07" + pcm)
                          + frame(FTYPE_EVENT, b"\x02" + struct.pack("<HHB", 44, 90, 0)))
            self.assertEqual(body.drain_rets([7], timeout=.5, on_input=service_input), {7: 0})
            self.assertEqual(observations, [([pcm], []), ([], [(44, 90, 0)])])

    def test_display_touch_and_audio_share_tcp_and_reconnect(self):
        with TemporaryDirectory() as directory, socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.settimeout(5)
            registry = Registry(Path(directory) / "roles.json")
            route = ("lcd", f"127.0.0.1:{listener.getsockname()[1]}")
            registry.organs.register("lcd", "lcd147", "", route[1], "usb:board")
            token = registry.lcd_tcp[route] = object()
            captured = []
            hello = frame(FTYPE_EVENT, b"\x01xiao147\0" + struct.pack("<IHHB", 1, 320, 172, 3))

            def device():
                for attempt in range(2):
                    sock, _ = listener.accept()
                    with sock:
                        body = Body()
                        body.sock = sock
                        sock.sendall(hello)
                        seq = 0
                        while True:
                            _, payload = body._recv_frame(4)
                            cmd = payload[0]
                            if cmd == 1:
                                seq = struct.unpack_from("<H", payload, 1)[0]
                            if cmd == 5:
                                touch = frame(FTYPE_EVENT, b"\x02" + struct.pack("<HHB", 44, 90, 0))
                                sock.sendall(touch + frame(FTYPE_RET, struct.pack("<BHB", 1, seq, 0)))
                                if attempt:
                                    break
                            if payload == b"\x08\x01":
                                quiet = struct.pack("<h", 150) * 320
                                speech = struct.pack("<h", 700) * 320
                                captured.append(attempt)
                                for chunk in [quiet] * 5 + [speech] * 10 + [quiet] * 51:
                                    sock.sendall(frame(FTYPE_EVENT, b"\x07" + chunk))
                            if payload == b"\x08\x00" and captured and not attempt:
                                break

            peer = Thread(target=device, daemon=True)
            peer.start()
            worker = Thread(target=registry.monitor_lcd_tcp, args=(route, token), daemon=True)
            worker.start()
            try:
                self.until(lambda: route in registry.lcd_inputs)
                first = registry.lcd_input("lcd")
                pixels = np.zeros((172, 320), dtype="<u2")
                self.assertEqual(registry.display_lcd("lcd", pixels)["display"], "acknowledged")
                self.assertEqual(first.take_touches(), [(44, 90, 0)])
                first.start()
                self.until(lambda: not first.listening())
                self.assertGreater(len(first.result()), 32000)
                self.until(lambda: route in registry.lcd_inputs and registry.lcd_inputs[route] is not first)
                self.assertEqual(registry.display_lcd("lcd", pixels)["display"], "acknowledged")
                self.assertEqual(captured, [0])
            finally:
                registry.stop.set()
                worker.join(5)
                peer.join(5)
