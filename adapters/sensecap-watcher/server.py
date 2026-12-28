"""Expose Watcher display and input through the body capability contract."""
import argparse
import base64
from collections import deque
from concurrent.futures import Future
from datetime import datetime
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import logging
from pathlib import Path
from select import select
import ssl
import socket
from ipaddress import IPv4Address
from queue import Empty, Full, Queue
import struct
from threading import Lock, Thread
import time
import zlib
from uuid import uuid4
import wave

from jsonschema import Draft202012Validator
from PIL import Image, ImageOps
import serial

from body.client import Body, BodyError, CanvasBusy, FTYPE_CMD, FTYPE_EVENT, FTYPE_RET, PIXEL_BUDGET

SIZE = 412
LIMIT = 2_000_000
DISPLAY = "display.image@1"
PATCH = "display.patch@1"
INPUT = "input.events@1"
VOICE = "audio.utterance@1"
PLAY = "audio.play@1"
CAMERA = "camera.capture@1"
INFERENCE = "vision.infer@1"
MODELS = "vision.models@1"
MODEL_SELECT = "vision.model.select@1"
MODEL_MAINTENANCE = "vision.model.maintenance@1"
MODEL_OPERATIONS = {MODELS, MODEL_SELECT, MODEL_MAINTENANCE}
MIN_FW = {VOICE: 2, PLAY: 3}
PCM_LIMIT = 12 * 16000 * 2


def shape(properties, required=None):
    return {"type": "object", "properties": properties, "required": list(properties if required is None else required),
            "additionalProperties": False}


SCHEMAS = {
    DISPLAY: (shape({"image_base64": {"type": "string", "maxLength": LIMIT - 256}}),
              shape({"width": {"const": SIZE}, "height": {"const": SIZE}})),
    PATCH: (shape({"image_base64": {"type": "string", "maxLength": LIMIT - 256},
                   "x": {"type": "integer", "minimum": 0, "maximum": SIZE - 1},
                   "y": {"type": "integer", "minimum": 0, "maximum": SIZE - 1}}),
            shape({"width": {"type": "integer"}, "height": {"type": "integer"}})),
    INFERENCE: (shape({}), {"type": "object"}),
    CAMERA: (shape({}), shape({"mime_type": {"const": "image/jpeg"},
                              "jpeg_base64": {"type": "string", "maxLength": 2_400_000},
                              "width": {"type": "integer"}, "height": {"type": "integer"}})),
    PLAY: (shape({"wav_base64": {"type": "string", "maxLength": 520000}}),
           shape({"duration_ms": {"type": "integer", "minimum": 1}})),
    VOICE: (shape({"recording": {"type": "string", "minLength": 32, "maxLength": 32}}),
            shape({"wav_base64": {"type": "string"}})),
    INPUT: (shape({"cursor": {"type": ["integer", "null"], "minimum": 0},
                   "session": {"type": ["string", "null"], "maxLength": 32}}),
            shape({"cursor": {"type": "integer"}, "session": {"type": "string"},
                   "reset": {"type": "boolean"}, "events": {"type": "array"}})),
}


def integer(minimum, maximum):
    return {"type": "integer", "minimum": minimum, "maximum": maximum}


def rtc_fields(data):
    def bcd(value):
        return (value >> 4) * 10 + (value & 15)

    second, minute, hour, day, weekday, month, year = data
    return {"voltage_low": bool(second & 128), "year": 2000 + bcd(year),
            "month": bcd(month & 31), "day": bcd(day & 63), "weekday": weekday & 7,
            "hour": bcd(hour & 63), "minute": bcd(minute & 127), "second": bcd(second & 127)}


def network_fields(data):
    return {"networks": [{"channel": channel,
                         "rssi_dbm": struct.unpack("b", bytes([rssi]))[0],
                         "ssid": ssid.split(b"\0", 1)[0].decode(errors="replace")}
                        for channel, rssi, ssid in struct.iter_unpack("<BB33s", data[1:])]}


def encode_peripheral(capability, fields, arguments):
    if capability == "clock.wake@1":
        return struct.pack("<H", arguments["seconds"])
    if capability == "vision.watch@1":
        return struct.pack("<HB", arguments["interval_seconds"], int(arguments["mode"] == "sample"))
    if capability == "wifi.configure@1":
        ssid = arguments["ssid"].encode()
        password = arguments["password"].encode()
        token = arguments["link_token"].encode("ascii")
        if not 1 <= len(ssid) <= 32 or not 8 <= len(password) <= 64 or len(token) != 32:
            raise ValueError("invalid Wi-Fi provisioning data")
        return (IPv4Address(arguments["gateway"]).packed + token
                + bytes((len(ssid), len(password))) + ssid + password)
    if capability == "clock.rtc_set@1":
        value = datetime.fromisoformat(arguments["local_time"])
        if not 2000 <= value.year <= 2099 or value.tzinfo is not None:
            raise ValueError("RTC needs a local timestamp in 2000–2099")
        fields = (value.second, value.minute, value.hour, value.day,
                  (value.weekday() + 1) % 7, value.month, value.year - 2000)
        return bytes((item // 10 << 4) | item % 10 for item in fields)
    if capability == "storage.sd_selftest@1":
        return b"\x02"
    return bytes(arguments[field] for field in fields)


NO_ARGS = shape({})
OBJECT = {"type": "object"}
PERIPHERALS = {
    "power.battery@1": (1, NO_ARGS, (), lambda d: {"present": bool(d[0]),
                                                 "millivolts": int.from_bytes(d[1:3], "little")}),
    "audio.volume@1": (19, shape({"percent": integer(0, 100)}), ("percent",),
                       lambda d: {"applied": True}),
    "device.settings@1": (20, NO_ARGS, (), lambda d: {"volume": d[0], "brightness": d[1]}),
    "display.backlight@1": (2, shape({"percent": integer(0, 100)}), ("percent",),
                            lambda d: {"applied": True}),
    "light.rgb@1": (3, shape({color: integer(0, 255) for color in ("red", "green", "blue")}),
                    ("red", "green", "blue"), lambda d: {"applied": True}),
    "clock.rtc@1": (4, NO_ARGS, (), rtc_fields),
    "storage.sd@1": (5, shape({"probe_capacity": {"type": "boolean"}}), ("probe_capacity",),
                     lambda d: {"inserted": bool(d[0]), "sectors": int.from_bytes(d[1:], "little") or None}),
    "grove.i2c_read@1": (6, shape({"address": integer(8, 119), "register": integer(0, 255),
                                  "count": integer(1, 32)}), ("address", "register", "count"),
                         lambda d: {"hex": d.hex()}),
    "gpio.read@1": (7, shape({"pin": {"enum": [19, 20]}}), ("pin",),
                    lambda d: {"level": d[0]}),
    "wifi.scan@1": (8, NO_ARGS, (), network_fields),
    "wifi.configure@1": (12, shape({"ssid": {"type": "string"}, "password": {"type": "string"},
                                     "gateway": {"type": "string"}, "link_token": {"type": "string"}}),
                         (), lambda d: {"saved": True}),
    "wifi.reconnect@1": (13, NO_ARGS, (), lambda d: {"reconnecting": True}),
    "clock.wake@1": (14, shape({"seconds": integer(5, 3600)}), (), lambda d: {"scheduled": True}),
    "clock.wake_status@1": (15, NO_ARGS, (), lambda d: {
        "cause": "timer" if d[0] == 4 else "other" if d[0] else "power_on",
        "reset_reason": d[1], "ticket": int.from_bytes(d[2:6], "little")}),
    "vision.watch@1": (16, shape({"interval_seconds": integer(0, 3600),
                                "mode": {"enum": ["detection", "sample"]}}), (),
                       lambda d: {"applied": True}),
    "bluetooth.advertise@1": (17, shape({"enabled": {"type": "boolean"}}), ("enabled",),
                              lambda d: {"applied": True}),
    "wifi.link_status@1": (18, NO_ARGS, (), lambda d: {
        "configured": bool(d[0]), "connected": bool(d[1]), "tcp": bool(d[2]),
        "phase": d[3], "error": int.from_bytes(d[4:6], "little")}),
    "clock.rtc_set@1": (10, shape({"local_time": {"type": "string", "maxLength": 19}}), (),
                        lambda d: {"applied": True}),
    "grove.scan@1": (11, NO_ARGS, (), lambda d: {"addresses": list(d)}),
    "storage.sd_selftest@1": (5, NO_ARGS, (), lambda d: {"verified": len(d) == 5}),
    "bluetooth.scan@1": (9, NO_ARGS, (), lambda d: {"devices": d[0],
                              "strongest_rssi_dbm": struct.unpack("b", d[1:2])[0] if d[0] else None}),
}
BOARD_APP = "board.app@1"
# 回执里 installed_mask 的第 i 位对应 APPS[i];板端 App 编号是 i + 1。
APPS = ("heartbeat", "canvas")
SCHEMAS[BOARD_APP] = (shape({
    "operation": {"enum": ["list", "status", "start", "stop", "switch", "install", "identity", "metrics",
                            "trust_status", "trust_update"]},
    "app": {"enum": list(APPS)},
    "boot_id": integer(0, 0xffffffff), "generation": integer(0, 0xffffffff),
    "package_base64": {"type": "string", "maxLength": 65536},
    "manifest_base64": {"type": "string", "maxLength": 800},
}, ("operation",)), OBJECT)

SCHEMAS.update({name: (spec[1], OBJECT) for name, spec in PERIPHERALS.items()})
SCHEMAS.update({
    MODELS: (NO_ARGS, OBJECT),
    MODEL_SELECT: (shape({"model_id": integer(0, 255)}), OBJECT),
    MODEL_MAINTENANCE: (shape({"enabled": {"type": "boolean"}}), OBJECT),
})


class PeripheralError(Exception):
    pass


class SpeakerBusy(BodyError):
    pass


class WatcherBody(Body):
    playback_ack = None

    def __init__(self, device, receive, recorded=None, peer=None):
        super().__init__()
        self.receive = receive
        self.recorded = recorded
        self.pcm = None
        if peer is not None:
            self.sock = peer
            peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        else:
            port = serial.Serial(port=None, baudrate=2_000_000, timeout=.04,
                                 write_timeout=2, exclusive=True)
            port.port = device
            port.dtr = port.rts = False
            port.open()
            self.sock = port
        try:
            self._wait_hello(4)
            self.last_frame_at = time.monotonic()
            if self.caps[2:4] != (SIZE, SIZE):
                raise BodyError("unexpected Watcher dimensions")
        except (OSError, BodyError):
            self.close()
            raise

    def _wait_hello(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                kind, payload = super()._recv_frame(max(.05, deadline - time.monotonic()))
            except BodyError:
                continue
            if kind == FTYPE_EVENT and len(payload) == 18 and payload[0] == 1:
                firmware, width, height = struct.unpack_from("<IHH", payload, 9)
                self.caps = (payload[1:9].hex(), firmware, width, height, payload[17])
                return
        raise BodyError("no complete Watcher HELLO")

    def _recv_frame(self, timeout):
        frame_type, data = super()._recv_frame(timeout)
        self.last_frame_at = time.monotonic()
        if frame_type == FTYPE_RET and len(data) == 4 and data[0] == 1 and self.playback_ack:
            seq, status = struct.unpack_from("<HB", data, 1)
            expected, receipt = self.playback_ack
            if seq == expected:
                self.playback_ack = None
                receipt.set_result(status)
                return FTYPE_EVENT, b""
        if frame_type == FTYPE_EVENT and data:
            if data[0] == 0x3f and len(data) >= 6:
                self.receive("app_message", app="heartbeat", message_sequence=struct.unpack_from("<I", data, 2)[0],
                             text=data[6:].decode("utf-8", errors="replace"))
                return FTYPE_EVENT, b"\x01"
            if data[0] == 0x3b and len(data) > 2:
                self.receive("vision", trigger="sample" if data[1] else "detection",
                             inference=json.loads(data[2:]))
                return FTYPE_EVENT, b"\x01"
            if data[0] == 0x33 and len(data) == 1:
                self.pcm = bytearray()
                return FTYPE_EVENT, b"\x01"
            if data[0] == 0x34 and len(data) == 641:
                if self.pcm is not None:
                    if len(self.pcm) + 640 <= PCM_LIMIT:
                        self.pcm.extend(data[1:])
                    else:
                        self.pcm = None
                return FTYPE_EVENT, b"\x01"
            if data[0] == 0x35 and len(data) == 2:
                if self.recorded:
                    self.recorded(self.pcm if data[1] == 0 else None)
                self.pcm = None
                return FTYPE_EVENT, b"\x01"
            if data[0] == 0x30 and len(data) == 5:
                self.receive("wheel", delta=struct.unpack_from("<i", data, 1)[0])
                return FTYPE_EVENT, b"\x01"
            if data[0] == 2 and len(data) == 6:
                x, y, phase = struct.unpack_from("<HHB", data, 1)
                self.receive("touch", x=x, y=y, phase=phase)
                return FTYPE_EVENT, b"\x01"
            if data[0] == 4 and len(data) == 3:
                self.receive("button", button="wheel", pressed=bool(data[2]))
                return FTYPE_EVENT, b"\x01"
        return frame_type, data

    def draw(self, pixels, x, y, width, height):
        stride = width * 2
        raw_rows = PIXEL_BUDGET // stride
        compressed = bool(self.caps[4] & (1 << 2))
        if compressed:
            panel_pixels = bytearray(len(pixels))
            panel_pixels[::2] = pixels[1::2]
            panel_pixels[1::2] = pixels[::2]
        deadline = time.monotonic() + 20
        # TCP already provides flow control. Avoid pausing the panel mid-patch
        # to wait for acknowledgements over the Wi-Fi relay.
        window = height if compressed and isinstance(self.sock, socket.socket) else 6
        pending = []
        top = 0
        while top < height:
            count = min(raw_rows, height - top)
            codec = 0
            if compressed:
                count = min(32, height - top)
                while count > raw_rows:
                    payload = zlib.compress(panel_pixels[top * stride:(top + count) * stride], level=1)
                    if len(payload) <= PIXEL_BUDGET:
                        codec = 2
                        break
                    count = max(raw_rows, count // 2)
            if codec == 0:
                payload = pixels[top * stride:(top + count) * stride]
            pending.append(self._send_canvas(x, y + top, width, count, codec, payload))
            top += count
            if len(pending) == window or top == height:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("display timeout")
                self.drain_rets(pending, timeout=min(5, remaining))
                pending.clear()

    def peripheral(self, op, data):
        self._seq += 1
        sequence = self._seq & 0xffff
        self._send_frame(FTYPE_CMD, struct.pack("<BHB", 0x39, sequence, op) + data)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            kind, response = self._recv_frame(min(3, deadline - time.monotonic()))
            if kind == FTYPE_EVENT and len(response) >= 6 and response[0] == 0x39:
                reply, operation, error = struct.unpack_from("<HBH", response, 1)
                if (reply, operation) != (sequence, op):
                    continue
                if error:
                    raise PeripheralError(f"operation {op} returned {error:#x}")
                return response[6:]
        raise TimeoutError("peripheral timeout")

    def vision_metadata(self, capability, arguments):
        self._seq += 1
        sequence = self._seq & 0xffff
        operation = 0x3a if capability == INFERENCE else 0x3c
        payload = struct.pack("<BH", operation, sequence)
        if capability == MODELS:
            payload += b"\0\0"
        elif capability == MODEL_SELECT:
            payload += bytes((1, arguments["model_id"]))
        elif capability == MODEL_MAINTENANCE:
            payload += bytes((2 if arguments["enabled"] else 3, 0))
        self._send_frame(FTYPE_CMD, payload)
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            kind, response = self._recv_frame(max(.05, min(3, deadline - time.monotonic())))
            if kind == FTYPE_EVENT and len(response) >= 5 and response[0] == operation:
                reply, error = struct.unpack_from("<HH", response, 1)
                if reply != sequence:
                    continue
                if error == 0x103:
                    raise SpeakerBusy("Himax is busy")
                if error == 0x105:
                    raise ValueError("Himax model ID is not installed")
                if error:
                    raise PeripheralError(f"Himax operation {operation:#x} failed ({error:#x})")
                return json.loads(response[5:])
        raise TimeoutError("Himax response timeout")

    def snapshot(self):
        deadline = time.monotonic() + 25
        self._seq += 1
        sequence = self._seq & 0xffff
        self._send_frame(FTYPE_CMD, struct.pack("<BH", 0x37, sequence))
        jpeg = bytearray()
        size = None
        while time.monotonic() < deadline:
            kind, data = self._recv_frame(min(3, deadline - time.monotonic()))
            if kind != FTYPE_EVENT or not data:
                continue
            if len(data) == 9 and data[0] == 0x37:
                response, size, error = struct.unpack_from("<HIH", data, 1)
                if response == sequence and error == 0x103:
                    raise SpeakerBusy("Himax is already sampling")
                if response != sequence or error or not 4 <= size <= 1_800_000:
                    raise BodyError(f"camera capture failed ({error:#x})")
            elif data[0] == 0x38 and size is not None:
                jpeg.extend(data[1:])
                if len(jpeg) > size:
                    raise BodyError("camera length mismatch")
                if len(jpeg) == size:
                    with Image.open(BytesIO(jpeg)) as image:
                        if image.format != "JPEG":
                            raise BodyError("camera did not return JPEG")
                        image.load()
                        return {"mime_type": "image/jpeg", "width": image.width,
                                "height": image.height,
                                "jpeg_base64": base64.b64encode(jpeg).decode()}
        raise TimeoutError("camera timeout")

    def play(self, pcm, *, deferred=False, between_batches=None):
        deadline = time.monotonic() + 35
        buffered = bool(self.caps[1] & 0x4000)
        if self.playback_ack is not None:
            raise SpeakerBusy("Watcher is already playing")
        if buffered:
            self._seq += 1
            seq = self._seq & 0xffff
            self._send_frame(FTYPE_CMD, struct.pack("<BHI", 0x3d, seq, len(pcm)))
            try:
                self.drain_rets([seq], timeout=2)
            except CanvasBusy as error:
                raise SpeakerBusy("Watcher audio is busy") from error
        window = (16 if buffered else 4) if isinstance(self.sock, socket.socket) else 1
        pending = []
        for offset in range(0, len(pcm), 640):
            self._seq += 1
            seq = self._seq & 0xffff
            final = offset + 640 >= len(pcm)
            if buffered and deferred and final:
                receipt = Future()
                self.playback_ack = seq, receipt
            else:
                pending.append(seq)
            self._send_frame(FTYPE_CMD, struct.pack("<BH", 0x36, seq) + pcm[offset:offset + 640])
            if pending and (len(pending) == window or final):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("speaker timeout")
                reply_budget = 3 + len(pcm) / 32000 if buffered and final and not deferred else 2
                try:
                    self.drain_rets(pending, timeout=min(reply_budget, remaining))
                except CanvasBusy as error:
                    raise SpeakerBusy("Watcher audio is busy") from error
                pending.clear()
                if buffered and not final and between_batches is not None:
                    between_batches()
        return receipt if buffered and deferred else None


def decode_audio(encoded):
    with wave.open(BytesIO(base64.b64decode(encoded, validate=True)), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 16000):
            raise ValueError("expected 16 kHz mono PCM")
        frames = wav.getnframes()
        if not 16 <= frames <= PCM_LIMIT // 2:
            raise ValueError("invalid duration")
        pcm = wav.readframes(frames)
    if len(pcm) != frames * 2:
        raise ValueError("truncated PCM")
    return pcm


def decode_canvas(encoded, origin=None):
    with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as source:
        if source.width * source.height > 4_000_000:
            raise ValueError("image too large")
        if origin is None:
            image = ImageOps.contain(source.convert("RGB"), (SIZE, SIZE))
            canvas = Image.new("RGB", (SIZE, SIZE))
            canvas.paste(image, ((SIZE - image.width) // 2, (SIZE - image.height) // 2))
            x, y = 0, 0
        else:
            x, y = origin
            if x + source.width > SIZE or y + source.height > SIZE:
                raise ValueError("patch is outside the display")
            canvas = source.convert("RGB")
        pixels = bytearray(canvas.width * canvas.height * 2)
        for index, (red, green, blue) in enumerate(canvas.getdata()):
            struct.pack_into("<H", pixels, index * 2,
                             (red >> 3) << 11 | (green >> 2) << 5 | blue >> 3)
        return pixels, x, y, canvas.width, canvas.height


def rgb565(encoded):
    return decode_canvas(encoded)[0]


class Connection:
    def __init__(self, device, listener=None, token=None, allow_usb=True):
        self.device = device
        self.allow_usb = allow_usb
        self.peers = Queue(maxsize=1)
        self.listener = listener
        if listener is not None:
            Thread(target=self.accept_wifi, args=(token.encode("ascii"),), daemon=True).start()
        self.body = None
        self.lock = Lock()
        self.playback_lock = Lock()
        self.event_lock = Lock()
        self.events = deque(maxlen=256)
        self.audio = None
        self.cursor = 0
        self.session = uuid4().hex
        Thread(target=self.watch, daemon=True).start()

    def accept_wifi(self, token):
        while True:
            peer, address = self.listener.accept()
            try:
                peer.settimeout(2)
                received = bytearray()
                while len(received) < len(token):
                    chunk = peer.recv(len(token) - len(received))
                    if not chunk:
                        break
                    received.extend(chunk)
                if not compare_digest(bytes(received), token):
                    peer.close()
                    continue
                self.peers.put_nowait(peer)
                logging.info("Watcher Wi-Fi peer connected from %s", address[0])
            except (OSError, Full):
                peer.close()

    def publish(self, kind, **fields):
        with self.event_lock:
            self.cursor += 1
            self.events.append({"sequence": self.cursor, "kind": kind, **fields})

    def disconnect(self):
        if self.body is not None:
            if self.body.playback_ack:
                _, receipt = self.body.playback_ack
                self.body.playback_ack = None
                receipt.set_exception(BodyError("Watcher disconnected during playback"))
            self.body.close()
            self.body = None
        with self.event_lock:
            self.session = uuid4().hex
            self.events.clear()
            self.audio = None
            self.cursor = 0

    def watch(self):
        while True:
            retry = False
            with self.lock:
                try:
                    try:
                        peer = self.peers.get_nowait()
                    except Empty:
                        peer = None
                    if peer is not None:
                        self.disconnect()
                        self.body = WatcherBody(self.device, self.publish, self.recorded, peer)
                        logging.warning("Watcher attached over Wi-Fi TCP")
                    elif self.body is None and self.allow_usb:
                        self.body = WatcherBody(self.device, self.publish, self.recorded)
                    elif self.body is not None:
                        self.poll_events()
                except (OSError, BodyError):
                    self.disconnect()
                    retry = True
            with self.event_lock:
                if self.audio and time.monotonic() >= self.audio[2]:
                    self.audio = None
            time.sleep(1 if retry else .01)

    def probe_ack(self):
        if not self.lock.acquire(timeout=1):
            return {"acknowledged": False}
        try:
            return self.body.probe_info() if self.body is not None else {"acknowledged": False}
        except (OSError, BodyError):
            self.disconnect()
            return {"acknowledged": False}
        finally:
            self.lock.release()

    def poll_events(self):
        body = self.body
        if isinstance(body.sock, socket.socket):
            if body._tcp_rx or select([body.sock], [], [], 0)[0]:
                try:
                    body._pump(.025)
                except BodyError as error:
                    if str(error) != "recv timeout":
                        raise
            if time.monotonic() - body.last_frame_at > 3:
                raise BodyError("Watcher heartbeat lost")
        else:
            body._pump(1.6)

    def recorded(self, pcm):
        with self.event_lock:
            self.cursor += 1
            event = {"sequence": self.cursor, "kind": "voice", "recording": None}
            if pcm and len(pcm) >= 8000:
                event["recording"] = uuid4().hex
                self.audio = (event["recording"], pcm, time.monotonic() + 30)
            else:
                self.audio = None
            self.events.append(event)

    def take_audio(self, recording):
        with self.event_lock:
            if not self.audio or recording != self.audio[0] or time.monotonic() >= self.audio[2]:
                raise ValueError("recording is unavailable")
            pcm = self.audio[1]
            self.audio = None
        result = BytesIO()
        with wave.open(result, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(pcm)
        return {"wav_base64": base64.b64encode(result.getvalue()).decode()}

    def read_events(self, cursor, session):
        with self.event_lock:
            first = self.events[0]["sequence"] if self.events else self.cursor + 1
            reset = session != self.session or cursor is None or not first - 1 <= cursor <= self.cursor
            return {"session": self.session, "cursor": self.cursor, "reset": reset,
                    "events": [event for event in self.events if reset or event["sequence"] > cursor]}

    def peripheral(self, capability, arguments):
        if capability == "wifi.configure@1" and self.body is not None and isinstance(self.body.sock, socket.socket):
            raise ValueError("provisioning is available over USB only")
        if not self.lock.acquire(timeout=2):
            raise SpeakerBusy("Watcher serial connection is busy")
        try:
            if self.body is None:
                return None
            op, _, fields, decode = PERIPHERALS[capability]
            return decode(self.body.peripheral(op, encode_peripheral(capability, fields, arguments)))
        except (BodyError, OSError):
            self.disconnect()
            raise
        finally:
            self.lock.release()

    def vision(self, capability, arguments):
        if not self.lock.acquire(timeout=2):
            raise SpeakerBusy("Watcher serial connection is busy")
        try:
            if self.body is None:
                return None
            return self.body.snapshot() if capability == CAMERA else self.body.vision_metadata(capability, arguments)
        except SpeakerBusy:
            raise
        except (OSError, BodyError) as error:
            logging.warning("Watcher camera failed: %s", error)
            self.disconnect()
            raise
        finally:
            self.lock.release()

    def app(self, arguments):
        operation = arguments["operation"]
        app = APPS.index(arguments.get("app", APPS[0])) + 1
        expected = {key: arguments[key] for key in ("boot_id", "generation")} if (
            operation in ("start", "switch", "stop", "install", "trust_update")) else None
        payload = b""
        if operation == "install":
            package = base64.b64decode(arguments["package_base64"], validate=True)
            payload = base64.b64decode(arguments["manifest_base64"], validate=True)
        elif operation == "trust_update":
            payload = base64.b64decode(arguments.get("package_base64") or arguments["manifest_base64"], validate=True)
            if not 4 <= len(payload) <= 174:
                raise ValueError("Invalid publisher permit")
        with self.lock:
            if self.body is None:
                return None
            if not self.body.caps[1] & 0x10000:
                raise ValueError("Watcher firmware does not expose a board-app slot")
            if operation == "install":
                result = self.body.install_board_app(package, expected, app=app, manifest=payload)
            else:
                action = {"start": "activate", "switch": "activate", "stop": "release"}.get(operation, operation)
                result = self.body.board_app(action, app=app, expected=expected, data=payload, timeout=3)
        if result is None:
            raise TimeoutError("Watcher board app did not respond")
        if "installed_mask" in result:
            mask = result["installed_mask"]
            result["apps"] = [name for i, name in enumerate(APPS) if mask >> i & 1]
            result["active_app"] = APPS[result["active"] - 1] if 1 <= result["active"] <= len(APPS) else None
        return result

    def play(self, pcm):
        if not self.playback_lock.acquire(blocking=False):
            raise SpeakerBusy("Watcher is already playing")
        try:
            return self._play(pcm)
        finally:
            self.playback_lock.release()

    def _play(self, pcm):
        def between_batches():
            # A complete upload batch has no unread acknowledgements. Let
            # display and input use the device before sending the next one.
            self.lock.release()
            try:
                time.sleep(.004)
            finally:
                self.lock.acquire()
            if self.body is not body:
                raise BodyError("Watcher disconnected during audio upload")

        with self.lock:
            body = self.body
            if body is None:
                return False
            try:
                receipt = body.play(pcm, deferred=True, between_batches=between_batches)
            except SpeakerBusy:
                raise
            except (BodyError, OSError):
                if self.body is body:
                    self.disconnect()
                raise
        if receipt is not None:
            try:
                status = receipt.result(timeout=5 + len(pcm) / 32000)
            except TimeoutError:
                with self.lock:
                    if self.body is body and body.playback_ack and body.playback_ack[1] is receipt:
                        self.disconnect()
                raise
            if status:
                raise BodyError("Watcher playback failed")
        return True

    def draw(self, canvas):
        with self.lock:
            if self.body is None:
                return False
            try:
                self.body.draw(*canvas)
            except CanvasBusy as error:
                # A board app owns the screen. The link is fine, so stay connected.
                raise SpeakerBusy("Watcher display is busy") from error
            except (OSError, BodyError) as error:
                logging.warning("Watcher display transfer failed: %s", error)
                self.disconnect()
                raise
            return True


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        if compare_digest(self.headers.get("Authorization", "").encode(), self.server.authorization):
            return True
        self.reply(401, {"code": "offline"})
        return False

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == "/v1/probe":
            self.reply(200, self.server.watcher.probe_ack())
            return
        if self.path != "/v1/describe":
            self.reply(404, {"code": "not_found"})
            return
        body = self.server.watcher.body
        ready = body is not None
        self.reply(200, {"protocol": "spinal.capabilities.v1", "name": "SenseCAP Watcher",
                         "transport": "wifi-tcp" if ready and isinstance(body.sock, socket.socket) else "usb" if ready else None,
                         "capabilities": [{"id": capability, "available": ready and ((body.caps[1] & 0xff) >= MIN_FW.get(capability, 1))
                                           and (capability != BOARD_APP or bool(body.caps[1] & 0x10000))
                                           and (capability != CAMERA or bool(body.caps[1] & 0x100))
                                           and (capability != INFERENCE or bool(body.caps[1] & 0x800))
                                           and (capability not in MODEL_OPERATIONS or bool(body.caps[1] & 0x2000))
                                           and (capability not in PERIPHERALS or bool(body.caps[1] & 0x200))
                                           and (capability not in ("audio.volume@1", "device.settings@1")
                                                or bool(body.caps[1] & 0x8000))
                                           and (capability not in ("bluetooth.scan@1", "clock.rtc_set@1", "grove.scan@1",
                                                                  "storage.sd_selftest@1") or bool(body.caps[1] & 0x400))
                                           and (capability not in ("wifi.configure@1", "wifi.reconnect@1", "clock.wake@1",
                                                                  "clock.wake_status@1", "vision.watch@1", "bluetooth.advertise@1", "wifi.link_status@1")
                                                or bool(body.caps[1] & 0x1000)),
                                           "mode": "sync",
                                           "timeout_ms": 55_000 if capability == BOARD_APP else 38_000 if capability == PLAY else 38_000 if capability in MODEL_OPERATIONS or capability == INFERENCE
                                           else 28_000 if capability == CAMERA
                                           else 24_000 if capability in (DISPLAY, PATCH)
                                           else 12_000 if capability in PERIPHERALS else 3000,
                                           "input": schemas[0], "output": schemas[1]}
                                          for capability, schemas in SCHEMAS.items()]})

    def do_POST(self):
        if not self.authorized():
            return
        if self.path != "/v1/invoke":
            self.reply(404, {"code": "not_found"})
            return
        started = time.monotonic()
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= LIMIT:
                raise ValueError("request too large")
            value = json.loads(self.rfile.read(length))
            capability = value["capability"]
            arguments = value["arguments"]
            request_id = value["request_id"]
            if not isinstance(request_id, str) or not 1 <= len(request_id) <= 64:
                raise ValueError("invalid request ID")
            if not Draft202012Validator(SCHEMAS[capability][0]).is_valid(arguments):
                raise ValueError("invalid arguments")
            if capability in (DISPLAY, PATCH):
                origin = (arguments["x"], arguments["y"]) if capability == PATCH else None
                canvas = decode_canvas(arguments["image_base64"], origin)
            elif capability == PLAY:
                pcm = decode_audio(arguments["wav_base64"])
        except (ValueError, TypeError, KeyError, OSError, EOFError, wave.Error, Image.DecompressionBombError):
            self.reply(400, {"code": "invalid_input"})
            return
        watcher = self.server.watcher
        if watcher.body is None:
            self.reply(503, {"code": "offline"})
            return
        try:
            if capability == INPUT:
                output = watcher.read_events(**arguments)
            elif capability == VOICE:
                output = watcher.take_audio(**arguments)
            elif capability == BOARD_APP:
                output = watcher.app(arguments)
                if output is None:
                    self.reply(503, {"code": "offline"})
                    return
            elif capability in PERIPHERALS:
                output = watcher.peripheral(capability, arguments)
                if output is None:
                    self.reply(503, {"code": "offline"})
                    return
            elif capability in (CAMERA, INFERENCE) or capability in MODEL_OPERATIONS:
                output = watcher.vision(capability, arguments)
                if output is None:
                    self.reply(503, {"code": "offline"})
                    return
            elif capability == PLAY:
                if not watcher.play(pcm):
                    self.reply(503, {"code": "offline"})
                    return
                output = {"duration_ms": len(pcm) // 32}
            else:
                if not watcher.draw(canvas):
                    self.reply(503, {"code": "offline"})
                    return
                output = {"width": canvas[3], "height": canvas[4]}
        except (ValueError, KeyError):
            self.reply(400, {"code": "invalid_input"})
            return
        except PeripheralError as error:
            logging.warning("Watcher peripheral failed: %s", error)
            self.reply(502, {"code": "upstream_error"})
            return
        except SpeakerBusy:
            self.reply(409, {"code": "busy"})
            return
        except TimeoutError:
            self.reply(504, {"code": "timeout"})
            return
        except (BodyError, OSError):
            self.reply(502, {"code": "upstream_error"})
            return
        self.reply(200, {"request_id": request_id, "model": "sensecap-watcher",
                         "elapsed_ms": round((time.monotonic() - started) * 1000), "output": output})

    def setup(self):
        super().setup()
        self.connection.settimeout(25)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    config = json.loads(parser.parse_args().config.read_text())
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(config["cert"], config["key"])
    with ThreadingHTTPServer((config["host"], config["port"]), Handler) as server:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        server.authorization = ("Bearer " + config["token"]).encode()
        listener = None
        token = config.get("wifi_token")
        if token:
            if len(token.encode("ascii")) != 32:
                raise ValueError("Wi-Fi link token must be 32 ASCII bytes")
            listener = socket.create_server((config["host"], 7788), backlog=2)
        server.watcher = Connection(config["device"], listener, token, config.get("allow_usb", True))
        server.serve_forever()


if __name__ == "__main__":
    main()
