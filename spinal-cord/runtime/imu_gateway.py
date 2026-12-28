"""Authenticated LCD147 IMU reads on the host that owns the USB port."""
import argparse
import base64
from contextlib import ExitStack
import binascii
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
from socketserver import ThreadingMixIn
import ssl
import struct
from threading import Lock
import time

import serial

from camera_gateway import CameraServer


def audio_control(port, enabled):
    frame = b"bo\x01\x42\x02\x00\x08" + bytes([enabled])
    port.write(frame + struct.pack("<H", binascii.crc_hqx(frame, 0xffff)))


def sample_device(path, audio=False):
    pcm = bytearray()
    recording = False
    model = None
    samples = []
    buffer = bytearray()
    with serial.Serial(port=None, baudrate=2_000_000, timeout=.2, exclusive=True) as port, ExitStack() as cleanup:
        port.port = path
        port.dtr = port.rts = False
        port.open()
        start = time.monotonic()
        while time.monotonic() - start < 11:
            buffer.extend(port.read(2048))
            while len(buffer) >= 8:
                offset = buffer.find(b"bo\x01")
                if offset < 0:
                    del buffer[:-2]
                    break
                del buffer[:offset]
                if len(buffer) < 8:
                    break
                length = int.from_bytes(buffer[4:6], "little")
                if length > 4096:
                    del buffer[0]
                    continue
                if len(buffer) < length + 8:
                    break
                frame = buffer[:length + 8]
                if binascii.crc_hqx(frame[:-2], 0xffff) != int.from_bytes(frame[-2:], "little"):
                    del buffer[0]
                    continue
                del buffer[:length + 8]
                payload = frame[6:-2]
                if frame[3] != 0x41 or not payload:
                    continue
                if len(payload) == 18 and payload[0] == 1:
                    if payload[1:9].rstrip(b"\0") != b"xiao147":
                        raise ValueError("串口未识别为 LCD147")
                    fw, width, height, codecs = struct.unpack("<IHHB", payload[9:])
                    model = {"board": "xiao147", "fw": fw, "width": width,
                             "height": height, "codecs": codecs}
                    if audio and not recording:
                        cleanup.callback(audio_control, port, False)
                        audio_control(port, True)
                        recording = True
                if recording and payload[0] == 7 and len(payload) % 2 == 1:
                    pcm.extend(payload[1:])
                    if len(pcm) >= 96000:
                        return {"sample_rate": 16000, "format": "s16le", "channels": 1,
                                "pcm_base64": base64.b64encode(pcm[:96000]).decode("ascii")}
                if not audio and model and len(payload) == 13 and payload[0] == 3:
                    acc_x, acc_y, acc_z, gyro_x, gyro_y, gyro_z = struct.unpack("<6h", payload[1:])
                    samples.append({"elapsed_s": round(time.monotonic() - start, 3),
                                    "acc_mg": [acc_x, acc_y, acc_z],
                                    "gyro_protocol_values": [gyro_x, gyro_y, gyro_z]})
                    if len(samples) == 3:
                        return {"hello": model, "samples": samples, "event_type": "0x03"}
    raise TimeoutError("LCD147 采集超时")


class ImuHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def do_GET(self):
        expected = "Bearer " + self.server.token
        if not compare_digest(self.headers.get("Authorization", "").encode(), expected.encode()):
            self.send_error(401)
            return
        if self.path == "/health":
            if not self.server.verified or not Path(self.server.device).exists():
                self.send_error(503)
                return
            self.send_response(204)
            self.end_headers()
            return
        if self.path not in ("/imu", "/audio"):
            self.send_error(404)
            return
        if not self.server.serial_lock.acquire(blocking=False):
            self.send_error(409, "LCD147 busy")
            return
        try:
            result = sample_device(self.server.device, audio=self.path == "/audio")
            self.server.verified = True
        except (OSError, ValueError):
            self.server.verified = False
            self.send_error(503, "LCD147 capture unavailable")
            return
        finally:
            self.server.serial_lock.release()
        response = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


class ImuServer(ThreadingMixIn, CameraServer):
    daemon_threads = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(config["cert"], config["key"])
    with ImuServer((config["host"], config["port"]), ImuHandler) as server:
        server.tls = context
        server.device = config["device"]
        server.token = config["token"]
        server.serial_lock = Lock()
        server.verified = False
        server.serve_forever()


if __name__ == "__main__":
    main()
