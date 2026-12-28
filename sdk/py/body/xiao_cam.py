"""JPEG frame protocol for a XIAO Cam over its USB serial device."""
from secrets import token_bytes
import re
import time

import serial

from .client import PROBE_ID, probe_receipt


class JpegStream:
    header = re.compile(rb"FRAME ([1-9][0-9]{2,6})\r?\n|(?:^|\n)OTA (3e[0-9a-f]{32}(?:[0-9a-f]{64}(?:[0-9a-f]{6})?)?)\r?\n|(?:^|\n)OTA (31(?:[0-9a-f]{92}|[0-9a-f]{90}|[0-9a-f]{36}|[0-9a-f]{18}|[0-9a-f]{16}))\r?\n")

    def __init__(self, on_ack=None, on_app_reply=None):
        self.on_ack = on_ack
        self.on_app_reply = on_app_reply
        self.buffer = bytearray()
        self.length = 0

    def feed(self, chunk):
        self.buffer.extend(chunk)
        while self.buffer:
            if not self.length:
                match = self.header.search(self.buffer)
                if match is None:
                    del self.buffer[:-112]
                    return
                size, ack, app_reply = match.groups()
                del self.buffer[:match.end()]
                if app_reply is not None:
                    if self.on_app_reply is not None:
                        self.on_app_reply(bytes.fromhex(app_reply.decode()))
                    continue
                if ack is not None:
                    if self.on_ack is not None:
                        self.on_ack(ack)
                    continue
                length = int(size)
                if length > 2_000_000:
                    continue
                self.length = length
            if len(self.buffer) < self.length:
                return
            data = bytes(self.buffer[:self.length])
            del self.buffer[:self.length]
            self.length = 0
            if data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
                yield data


def capture_usb_jpeg(path, timeout=8, *, request_if_idle=False):
    parser = JpegStream()
    with serial.Serial(port=None, baudrate=2_000_000, timeout=.2,
                       write_timeout=1, exclusive=True) as port:
        port.port = path
        port.dtr = port.rts = False
        port.open()
        started = time.monotonic()
        deadline = started + timeout
        requested = False
        try:
            while time.monotonic() < deadline:
                if request_if_idle and not requested and time.monotonic() - started >= 1:
                    # A direct lens may have paused its USB stream. INFO opens
                    # the read-only maintenance capture path on current firmware.
                    port.write(b"\nOTA 3001\nOTA_JPEG\n")
                    requested = True
                for frame in parser.feed(port.read(16_384)):
                    return frame
        finally:
            if requested:
                port.write(b"\nOTA_DONE\n")
    raise TimeoutError("XIAO Cam 未返回完整 JPEG")


def probe_usb_ack(path, timeout=1.5):
    challenge = (bytes([PROBE_ID]) + token_bytes(16)).hex().encode()
    receipt = {"acknowledged": False}

    def receive(ack):
        nonlocal receipt
        result = probe_receipt(bytes.fromhex(challenge.decode()), bytes.fromhex(ack.decode()))
        if result["acknowledged"]:
            receipt = result

    parser = JpegStream(on_ack=receive)
    with serial.Serial(port=None, baudrate=2_000_000, timeout=.1,
                       write_timeout=.5, exclusive=True) as port:
        port.port = path
        port.dtr = port.rts = False
        port.open()
        port.write(b"\nOTA " + challenge + b"\n")
        deadline = time.monotonic() + timeout
        while not receipt["acknowledged"] and time.monotonic() < deadline:
            for _ in parser.feed(port.read(16384)):
                pass
    return receipt
