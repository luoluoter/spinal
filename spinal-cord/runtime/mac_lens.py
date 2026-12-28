"""Serve a selected camera capability over the LCD147 JPEG transport."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from hmac import compare_digest
from io import BytesIO
from ipaddress import IPv4Address
import socket
from struct import pack
from threading import Event, Thread
from time import monotonic

from PIL import Image


PORT = 8091
TOKEN_SIZE = 32
SHUTTER = {0x53, 0x54, 0x55, 0x56}
STILL_FLAG = 0x80000000
MAX_STILL = 768 * 1024


def encode_frame(image, size, quality, limit):
    frame = image.copy()
    frame.thumbnail(size)
    output = BytesIO()
    frame.save(output, format="JPEG", quality=quality)
    jpeg = output.getvalue()
    if len(jpeg) > limit:
        raise ValueError("JPEG exceeds the LCD147 transport limit")
    return jpeg


class MacLens:
    def __init__(self, bind, peer, token, capture):
        self.bind = str(IPv4Address(bind))
        self.peer = str(IPv4Address(peer))
        if len(token) != TOKEN_SIZE or IPv4Address(self.bind).is_unspecified:
            raise ValueError("需要指定 Mac 的局域网地址及 32 字节配对口令")
        self.token = token
        self.capture = capture
        self.stop = Event()
        self.connected = False
        self.frames = 0
        self.error = None
        self.listener = socket.socket()
        try:
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.bind((self.bind, PORT))
            self.listener.listen(1)
            self.listener.settimeout(.25)
        except OSError:
            self.listener.close()
            raise
        self.worker = Thread(target=self.serve, name="mac-lens", daemon=True)
        self.worker.start()

    def status(self):
        return {"running": self.worker.is_alive(), "host": self.bind, "port": PORT,
                "peer": self.peer, "connected": self.connected, "frames": self.frames,
                "error": self.error}

    def close(self):
        self.stop.set()
        self.worker.join(2)

    def serve(self):
        with self.listener:
            while not self.stop.is_set():
                try:
                    client, address = self.listener.accept()
                except socket.timeout:
                    continue
                with client:
                    if address[0] != self.peer:
                        continue
                    try:
                        client.settimeout(2)
                        with client.makefile("rb", buffering=0) as stream:
                            token = stream.read(TOKEN_SIZE)
                            while token and len(token) < TOKEN_SIZE:
                                chunk = stream.read(TOKEN_SIZE - len(token))
                                if not chunk:
                                    break
                                token += chunk
                        if compare_digest(token, self.token):
                            self.connected = True
                            self.stream(client)
                    except OSError:
                        pass
                    finally:
                        self.connected = False

    def stream(self, client):
        def publish(jpeg, flags=0):
            client.sendall(pack("!I", flags | len(jpeg)) + jpeg)

        def capture():
            result = self.capture()
            with Image.open(BytesIO(b64decode(result["jpeg_base64"], validate=True))) as jpeg:
                return jpeg.convert("RGB")

        last_header = monotonic()
        shutter = None
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(capture)
            while not self.stop.is_set():
                client.settimeout(.1)
                try:
                    commands = client.recv(32)
                    if not commands or 0x62 in commands:
                        return
                    if shutter is None:
                        shutter = next((key for key in commands if key in SHUTTER), None)
                except socket.timeout:
                    pass
                client.settimeout(2)
                if future.done():
                    try:
                        image = future.result()
                        if shutter is not None:
                            still = encode_frame(image, (640, 480) if shutter in (0x55, 0x56)
                                                 else (1600, 1200), 92 if shutter in (0x54, 0x56) else 83,
                                                 MAX_STILL)
                            publish(still, STILL_FLAG)
                        publish(encode_frame(image, (320, 240), 65, 128 * 1024))
                        self.frames += 1
                        self.error = None
                    except OSError:
                        raise
                    except (ValueError, KeyError, TypeError) as error:
                        self.error = str(error)
                        if shutter is not None:
                            publish(b"", STILL_FLAG)
                        if self.stop.wait(.3):
                            return
                    shutter = None
                    future = pool.submit(capture)
                    last_header = monotonic()
                elif monotonic() - last_header >= 1:
                    publish(b"")
                    last_header = monotonic()
