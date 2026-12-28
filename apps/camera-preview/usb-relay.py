#!/usr/bin/env python3
"""Forward native XIAO Cam QVGA JPEGs to a paired LCD147 over TCP."""
import argparse
import base64
from contextlib import nullcontext
from hmac import compare_digest
from io import BytesIO
import json
from pathlib import Path
from queue import Empty, Queue
import socket
from socketserver import StreamRequestHandler, UnixStreamServer
import struct
import sys
import termios
import time
from threading import Condition, Event, Lock, Thread
from secrets import token_bytes

from PIL import Image, UnidentifiedImageError
import serial

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk" / "py"))
from body.xiao_cam import JpegStream
from body.client import BodyError, PROBE_ID, probe_receipt
from body.camera_app import COMMAND, control_camera_app, decode_reply, matching_reply

PORT = 8091
TOKEN_SIZE = 32
MAX_JPEG = 64 * 1024


def read_exact(connection, size):
    with connection.makefile("rb") as incoming:
        return incoming.read(size)


def main(argv=None, frame_transform=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial_port")
    parser.add_argument("--bind", required=True, help="Interface IPv4 address for the receiver")
    parser.add_argument("--peer", required=True, help="Only accept this receiver source address")
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--probe-socket", type=Path, help="Private Unix socket for camera liveness checks")
    args = parser.parse_args(argv)
    token = args.token_file.read_bytes().strip()
    if len(token) != TOKEN_SIZE:
        parser.error("token must contain exactly 32 bytes")
    camera = serial.Serial(port=None, baudrate=2_000_000, timeout=.15,
                           write_timeout=2, exclusive=True)
    camera.port = args.serial_port
    camera.dtr = camera.rts = False
    condition = Condition()
    stopped = Event()
    latest = b""
    sequence = 0
    expected_ack = None
    probe_received = Event()
    probe_lock = Lock()
    receipt = {"acknowledged": False}
    app_replies = Queue(maxsize=16)

    def receive_ack(ack):
        nonlocal receipt
        with probe_lock:
            if expected_ack is not None:
                result = probe_receipt(expected_ack, bytes.fromhex(ack.decode()))
                if result["acknowledged"]:
                    receipt = result
                    probe_received.set()

    def receive_app_reply(reply):
        if not app_replies.full():
            app_replies.put_nowait(reply)

    def exchange_app(opcode, payload=b""):
        while not app_replies.empty():
            app_replies.get_nowait()
        camera.write(b"\nOTA " + (bytes((COMMAND, opcode)) + payload).hex().encode() + b"\n")
        deadline = time.monotonic() + 2
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                reply = app_replies.get(timeout=remaining)
            except Empty:
                break
            if matching_reply(reply, opcode, payload):
                return decode_reply(reply)
        raise BodyError("XIAO Cam 板端未确认 App 操作")

    class ProbeHandler(StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(2)
            try:
                arguments = json.loads(self.rfile.readline(12_001))
                operation = arguments.get("operation")
                if operation == "probe":
                    result = self.probe()
                elif operation == "snapshot":
                    with condition:
                        seen = sequence
                        if not condition.wait_for(lambda: sequence != seen, 1.5):
                            raise TimeoutError("No new camera frame")
                        result = {"jpeg_base64": base64.b64encode(latest).decode("ascii")}
                else:
                    result = control_camera_app(exchange_app, **arguments)
            except (OSError, ValueError, TypeError, AttributeError, BodyError):
                result = {"acknowledged": False, "error": "相机控制请求失败"}
            self.wfile.write(json.dumps(result).encode() + b"\n")

        def probe(self):
            nonlocal expected_ack
            challenge = bytes([PROBE_ID]) + token_bytes(16)
            with probe_lock:
                probe_received.clear()
                expected_ack = challenge
            try:
                camera.write(b"\nOTA " + challenge.hex().encode() + b"\n")
                return receipt if probe_received.wait(1.25) else {"acknowledged": False}
            finally:
                with probe_lock:
                    expected_ack = None

    def capture():
        nonlocal latest, sequence
        decoder = JpegStream(on_ack=receive_ack, on_app_reply=receive_app_reply)
        try:
            camera.write(b"\nRES:QVGA\n")
            while not stopped.is_set():
                for jpeg in decoder.feed(camera.read(16384)):
                    if len(jpeg) > MAX_JPEG:
                        continue
                    try:
                        with Image.open(BytesIO(jpeg)) as image:
                            if image.format != "JPEG" or image.size != (320, 240):
                                continue
                    except (UnidentifiedImageError, OSError):
                        continue
                    with condition:
                        latest = jpeg
                        sequence += 1
                        condition.notify_all()
        except OSError as error:
            print(f"camera disconnected: {error}", flush=True)
        finally:
            stopped.set()
            with condition:
                condition.notify_all()

    with socket.create_server((args.bind, PORT)) as listener, camera, (
        UnixStreamServer(str(args.probe_socket), ProbeHandler) if args.probe_socket else nullcontext()
    ) as probe_server:
        attrs = termios.tcgetattr(camera.fileno())
        attrs[2] &= ~termios.HUPCL
        termios.tcsetattr(camera.fileno(), termios.TCSANOW, attrs)
        listener.settimeout(.5)
        worker = Thread(target=capture, daemon=True)
        worker.start()
        if probe_server:
            args.probe_socket.chmod(0o600)
            probe_worker = Thread(target=probe_server.serve_forever, daemon=True)
            probe_worker.start()
        print("ready: USB JPEG → paired TCP receiver", flush=True)
        try:
            while not stopped.is_set():
                try:
                    connection, (address, _) = listener.accept()
                except TimeoutError:
                    continue
                with connection:
                    if address != args.peer:
                        continue
                    connection.settimeout(1)
                    connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    try:
                        if not compare_digest(read_exact(connection, TOKEN_SIZE), token):
                            continue
                        print(f"receiver connected from {address}", flush=True)
                        seen = 0
                        while not stopped.is_set():
                            with condition:
                                ready = condition.wait_for(lambda: sequence != seen or stopped.is_set(), 2)
                                if not ready or stopped.is_set():
                                    break
                                seen, jpeg = sequence, latest
                            if frame_transform is not None:
                                jpeg = frame_transform(jpeg)
                            connection.sendall(struct.pack("!I", len(jpeg)) + jpeg)
                    except OSError:
                        continue
        finally:
            stopped.set()
            with condition:
                condition.notify_all()
            worker.join(timeout=1)
            if probe_server:
                probe_server.shutdown()
                probe_worker.join()
                args.probe_socket.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
