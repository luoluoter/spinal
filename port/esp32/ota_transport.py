"""Upload and verify an authenticated ESP32 board A/B update using its Body session."""
import argparse
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import hashlib
import re
from pathlib import Path
from collections import deque
import struct
import subprocess
import termios
import sys
import time
from threading import Condition, Event, Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk" / "py"))
from body.client import Body, BodyError, FTYPE_CMD, FTYPE_EVENT, FTYPE_RET, PAYLOAD_MAX

OTA = 0x30
INFO, BEGIN, CHUNK, FINISH, REBOOT, CONFIRM = range(1, 7)
CAMERA_CHUNK_BYTES = 2048
FRAMED_CHUNK_BYTES = PAYLOAD_MAX - struct.calcsize("<BBI")
PROJECT = b"body_xiao_s3_lcd147"
PROJECTS = {"lcd147": PROJECT, "xiao-cam": b"body_xiao_s3_cam", "sensecap-watcher": b"body_sensecap_watcher",
            "sticky": b"body_reterminal_sticky"}
OTA_REPLY_LENGTHS = (3, 7, 92)
JPEG_EVENT = 0x100


@dataclass
class Status:
    pending: bool
    slot: int
    board_ready: bool
    challenge: bytes
    build: bytes
    layout: tuple = ()
    hardware_id: str = ""


class CameraWire:
    marker = re.compile(rb"FRAME ([0-9]{1,7})\r?\n|OTA ([0-9a-f]{6,184})\r?\n")

    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        while True:
            match = self.marker.search(self.buffer)
            if match is None:
                del self.buffer[:-192]
                return
            if match[2] is not None:
                encoded = match[2]
                del self.buffer[:match.end()]
                if len(encoded) % 2 == 0:
                    yield FTYPE_EVENT, bytes.fromhex(encoded.decode("ascii"))
                continue
            start = match.end()
            size = int(match[1])
            if not 4 <= size <= 2_000_000:
                del self.buffer[:start]
                continue
            if len(self.buffer) < start + size:
                del self.buffer[:match.start()]
                return
            frame = bytes(self.buffer[start:start + size])
            if frame.startswith(b"\xff\xd8") and frame.endswith(b"\xff\xd9"):
                del self.buffer[:start + size]
                yield JPEG_EVENT, frame
            else:
                del self.buffer[:start]


class CameraSession:
    def __init__(self, target):
        import serial
        self.serial = serial.Serial(port=None, baudrate=2_000_000, timeout=0.2,
                                    write_timeout=3, exclusive=True)
        self.serial.port = target
        self.serial.dtr = self.serial.rts = False
        self.serial.open()
        attributes = termios.tcgetattr(self.serial.fileno())
        attributes[2] &= ~termios.HUPCL
        termios.tcsetattr(self.serial.fileno(), termios.TCSANOW, attributes)
        self.frames = deque(maxlen=3)
        self.condition = Condition()
        self.stopped = Event()
        self.read_error = None
        self.reader = Thread(target=self._drain, daemon=True)
        self.reader.start()

    def _send_frame(self, kind, payload):
        if kind != FTYPE_CMD:
            raise BodyError("Invalid camera OTA frame type")
        self.serial.write(b"\nOTA " + payload.hex().encode() + b"\n")

    def _drain(self):
        decoder = CameraWire()
        try:
            while not self.stopped.is_set():
                length = min(16384, max(1, self.serial.in_waiting))
                for frame in decoder.feed(self.serial.read(length)):
                    with self.condition:
                        if frame[0] == JPEG_EVENT:
                            # Preview frames can be replaced; do not evict an ACK.
                            if not self.frames:
                                self.frames.append(frame)
                        else:
                            self.frames.append(frame)
                        self.condition.notify()
        except (OSError, TypeError) as error:
            with self.condition:
                self.read_error = error
                self.condition.notify()

    def _recv_frame(self, timeout):
        with self.condition:
            self.condition.wait_for(lambda: self.frames or self.read_error, timeout)
            if self.frames:
                return self.frames.popleft()
            if self.read_error:
                raise BodyError(f"Camera link closed: {self.read_error}")
        raise BodyError("No camera OTA response before timeout")

    def clear_jpeg(self):
        with self.condition:
            self.frames = deque((frame for frame in self.frames if frame[0] != JPEG_EVENT), maxlen=3)

    def close(self):
        self.stopped.set()
        self.reader.join(timeout=2)
        self.serial.reset_output_buffer()
        self.serial.close()


@contextmanager
def open_board(target, board="lcd147"):
    if board == "xiao-cam":
        if not target.startswith("/dev/"):
            raise BodyError("Camera maintenance requires a registered USB connection")
        camera = CameraSession(target)
        try:
            yield camera
        finally:
            camera.close()
        return
    body = Body()
    try:
        if target.startswith("/dev/"):
            serial_options = {"baud": 115200} if board == "sticky" else {}
            caps = body.connect_serial(target, retries=1, **serial_options)
        else:
            host, colon, port = target.rpartition(":")
            caps = body.connect(host if colon else target, int(port) if colon else 7788,
                                relay_greeting=False)
        if board == "lcd147" and caps[0].rstrip("\0") != "xiao147":
            raise BodyError(f"Expected LCD147, got {caps[0]!r}")
        if board == "sticky" and (caps[0] != "sticky97" or caps[2:4] != (800, 480)):
            raise BodyError(f"Expected reTerminal Sticky, got {caps[:4]!r}")
        if board == "sensecap-watcher" and caps[2:4] != (412, 412):
            raise BodyError(f"Expected SenseCAP Watcher, got {caps[2]}x{caps[3]}")
        yield body
    finally:
        body.close()


def command(body, op, data=b"", timeout=12):
    body._send_frame(FTYPE_CMD, bytes((OTA, op)) + data)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        kind, payload = body._recv_frame(max(0.1, deadline - time.monotonic()))
        # The Watcher reports wheel turns upstream as EVENT 0x30 too, always 5 bytes.
        if (kind != FTYPE_EVENT or payload[:2] != bytes((OTA, op)) or len(payload) not in OTA_REPLY_LENGTHS):
            continue
        if payload[2]:
            raise BodyError(f"OTA command {op} refused, status {payload[2]}")
        return payload[3:]
    raise BodyError(f"OTA command {op} did not respond")


def status(body):
    data = command(body, INFO, timeout=7)
    if len(data) not in (67, 83, 89):
        raise BodyError("Invalid OTA status response")
    layout = struct.unpack("<4I", data[67:83]) if len(data) >= 83 else ()
    return Status(bool(data[0]), data[1], bool(data[2]), data[3:35], data[35:67], layout, data[83:89].hex())


def authorize(key, state, op, data=b""):
    signature = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(key)],
        input=state.challenge + bytes((op,)) + data, check=True,
        stdout=subprocess.PIPE,
    ).stdout
    return data + signature


def build_id(image, board="lcd147"):
    # The first ESP app segment begins at byte 32. The ELF SHA is 144 bytes
    # into esp_app_desc_t.
    if (len(image) < 208 or image[0] != 0xE9 or image[32:36] != b"\x32\x54\xcd\xab"
            or image[80:112].split(b"\0", 1)[0] != PROJECTS[board]):
        raise ValueError("The input does not match the selected board application")
    return image[176:208]


def upload(body, key, state, image, interrupt=False):
    descriptor = struct.pack("<I", len(image)) + hashlib.sha256(image).digest()
    command(body, BEGIN, authorize(key, state, BEGIN, descriptor))
    chunk_bytes = CAMERA_CHUNK_BYTES if isinstance(body, CameraSession) else FRAMED_CHUNK_BYTES
    for offset in range(0, len(image), chunk_bytes):
        piece = image[offset:offset + chunk_bytes]
        ack = command(body, CHUNK, struct.pack("<I", offset) + piece)
        if ack != struct.pack("<I", offset + len(piece)):
            raise BodyError(f"Incorrect OTA write acknowledgement at {offset}")
        if interrupt:
            return
    command(body, FINISH)
    state = status(body)
    command(body, REBOOT, authorize(key, state, REBOOT))
    print("Board acknowledged OTA image and reboot", flush=True)


def lcd_trial_app(body, operation, app=0):
    state = body.board_app("status", timeout=2)
    if not state or state.get("result") != "applied":
        if operation == "release":
            return 0
        raise BodyError("LCD147 did not return application status after confirmation")
    if operation == "release":
        app = state["active"]
        if not app:
            return 0
    expected = {field: state[field] for field in ("boot_id", "generation")}
    result = body.board_app(operation, expected=expected, app=app, timeout=3)
    if not result or result.get("result") != "applied":
        raise BodyError(f"LCD147 could not {operation} app {app} during trial validation")
    return app


def check_imu(body):
    deadline = time.monotonic() + 12
    frames = 0
    while time.monotonic() < deadline:
        kind, payload = body._recv_frame(max(0.1, deadline - time.monotonic()))
        if kind == FTYPE_EVENT and len(payload) == 13 and payload[0] == 3:
            gravity = sum(axis * axis for axis in struct.unpack("<3h", payload[1:7]))
            if 500**2 <= gravity <= 1800**2:
                frames += 1
                if frames == 3:
                    return
    raise BodyError("Trial did not produce three valid IMU events")


def check_jpeg(body):
    body.clear_jpeg()
    body.serial.write(b"\nOTA_JPEG\n")
    from io import BytesIO
    from PIL import Image

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        kind, data = body._recv_frame(max(0.1, deadline - time.monotonic()))
        if kind != JPEG_EVENT:
            continue
        try:
            with Image.open(BytesIO(data)) as photo:
                if photo.format != "JPEG":
                    continue
                photo.load()
                return photo.size
        except OSError:
            continue
    raise BodyError("Trial did not produce a fresh, decodable JPEG")


def check_canvas(body):
    # The patch sits in a corner the round panel does not show, so the trial
    # leaves no mark on whatever the Watcher is displaying.
    seq = body._send_canvas(0, 0, 8, 8, 0, b"\xff\xff" * 64)
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        kind, payload = body._recv_frame(max(0.1, deadline - time.monotonic()))
        if kind != FTYPE_RET or len(payload) != 4 or payload[0] != 1 or payload[1:3] != struct.pack("<H", seq):
            continue
        if payload[3]:
            raise BodyError(f"Trial canvas was not accepted (status {payload[3]})")
        return
    raise BodyError("Trial did not acknowledge the canvas")


def await_build(target, build, pending, timeout, hardware_id="", board_type="lcd147"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with open_board(target, board_type) as body:
                candidate = status(body)
                if (candidate.build == build and candidate.pending == pending
                        and (not hardware_id or candidate.hardware_id == hardware_id)):
                    return candidate
        except (BodyError, OSError):
            pass
        time.sleep(1)
    raise BodyError(f"Timed out waiting for build {build.hex()[:16]}, trial={pending}")


@contextmanager
def open_trial(target, build, hardware_id, board_type, timeout=45):
    deadline = time.monotonic() + timeout
    last_observation = "no attempts"
    while time.monotonic() < deadline:
        stack = ExitStack()
        try:
            body = stack.enter_context(open_board(target, board_type))
            candidate = status(body)
        except (BodyError, OSError) as error:
            last_observation = str(error)
            stack.close()
        else:
            last_observation = (f"board replied: build={candidate.build.hex()[:16]} "
                                f"slot={candidate.slot:#x} pending={candidate.pending}")
            if (candidate.build == build and candidate.pending
                    and (not hardware_id or candidate.hardware_id == hardware_id)):
                with stack:
                    yield body, candidate
                return
            stack.close()
        time.sleep(1)
    raise BodyError(f"Timed out waiting for trial build {build.hex()[:16]}; "
                    f"last observation: {last_observation}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="Registered device IP:port or exact serial path")
    parser.add_argument("--board", choices=PROJECTS, default="lcd147")
    parser.add_argument("--key", type=Path)
    parser.add_argument("--image", type=Path)
    parser.add_argument("--expect", help="Current full build fingerprint required before writing")
    parser.add_argument("--outcome", choices=("confirm", "rollback", "interrupt"), default="confirm")
    args = parser.parse_args()

    if args.image is None:
        with open_board(args.target, args.board) as body:
            current = status(body)
        print(f"build={current.build.hex()} slot={current.slot:#x} pending={current.pending} board_ready={current.board_ready}")
        return
    if args.key is None or args.expect is None:
        parser.error("writing requires --key and the exact --expect current build")
    key = args.key
    if not key.is_file():
        parser.error("--key must point to the corresponding P-256 PEM private key")
    image = args.image.read_bytes()
    perform_update(args.target, key, image, args.expect, args.outcome, board_type=args.board)


def perform_update(target, key, image, expected, outcome="confirm", layout=(), hardware_id="", board_type="lcd147"):
    intended = build_id(image, board_type)
    with open_board(target, board_type) as body:
        current = status(body)
        if current.build.hex() != expected.lower() or current.pending or current.build == intended:
            raise BodyError("unexpected current state or candidate equals the running build")
        if hardware_id and current.hardware_id != hardware_id:
            raise BodyError("Device identity changed after preflight")
        if layout and current.layout != layout:
            raise BodyError("Device partition layout changed after preflight")
        upload(body, key, current, image, interrupt=outcome == "interrupt")
    if outcome == "interrupt":
        await_build(target, current.build, False, 20, hardware_id, board_type)
        print("interrupted upload preserved the running build")
        return

    try:
        with open_trial(target, intended, hardware_id, board_type) as (body, candidate):
            if candidate.slot == current.slot:
                raise BodyError("Candidate did not boot in a different slot")
            print(f"trial build={candidate.build.hex()} slot={candidate.slot:#x}", flush=True)
            startup_app = 0
            if outcome == "rollback":
                # Keep the USB session open so the trial watchdog, not a host
                # serial close/reset, is what ends the trial.
                time.sleep(95)
            elif board_type == "xiao-cam":
                width, height = check_jpeg(body)
                print(f"fresh JPEG decoded: {width}x{height}", flush=True)
            elif board_type == "sensecap-watcher":
                check_canvas(body)
                print("canvas block accepted", flush=True)
            elif board_type == "sticky":
                if not body.sticky_status().get("panel"):
                    raise BodyError("Sticky e-paper controller did not initialize")
            else:
                if board_type == "lcd147":
                    startup_app = lcd_trial_app(body, "release")
                check_imu(body)
            if outcome != "rollback":
                candidate = status(body)
                if (candidate.build != intended or not candidate.pending or not candidate.board_ready
                        or (hardware_id and candidate.hardware_id != hardware_id)):
                    raise BodyError("Trial state or board health changed during verification")
                command(body, CONFIRM, authorize(key, candidate, CONFIRM))
                confirmed = status(body)
                if confirmed.pending or confirmed.build != intended:
                    raise BodyError("Device did not report the confirmed build")
                if board_type == "xiao-cam":
                    body.serial.write(b"\nOTA_DONE\n")
                if startup_app:
                    try:
                        lcd_trial_app(body, "activate", startup_app)
                    except (BodyError, OSError) as error:
                        print(f"Firmware confirmed; startup app could not be restored: {error}",
                              file=sys.stderr, flush=True)
        if outcome == "rollback":
            await_build(target, current.build, False, 20, hardware_id, board_type)
            print("unconfirmed trial rolled back to the original build")
            return
    except (BodyError, OSError) as error:
        print(f"Trial verification stopped: {error}", file=sys.stderr, flush=True)
        if outcome == "rollback":
            raise
        # A lost confirmation response is ambiguous. Check actual device
        # state before reporting a rollback or requesting USB recovery.
        deadline = time.monotonic() + 115
        while time.monotonic() < deadline:
            try:
                with open_board(target, board_type) as body:
                    observed = status(body)
                    if hardware_id and observed.hardware_id != hardware_id:
                        raise BodyError("Unexpected device identity during recovery")
                    if not observed.pending and observed.build == intended:
                        print("confirmed; recovered after losing the confirmation response")
                        return
                    if not observed.pending and observed.build == current.build:
                        raise RuntimeError("trial failed; original build recovered")
            except (BodyError, OSError):
                pass
            except RuntimeError as outcome:
                raise BodyError(str(outcome)) from error
            time.sleep(1)
        raise BodyError(f"Could not verify confirmation or rollback: {error}") from error
    print("confirmed after reconnect, matching build fingerprint and fresh board health data")


if __name__ == "__main__":
    try:
        main()
    except (BodyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
