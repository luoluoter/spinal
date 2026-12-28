"""Authenticated EE05 display gateway for USB, Wi-Fi or BLE."""
import argparse
import base64
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler
import io
import json
from pathlib import Path
import socket
from socketserver import ThreadingMixIn
import ssl
from subprocess import DEVNULL, Popen, SubprocessError, TimeoutExpired
import time
from threading import Thread
from body.ee05_connection import EE05Connection

import serial

from ee05_board import board_app
from body.client import Body, BodyError, EE05_WALLPAPER_OPERATIONS, EE05_WALLPAPER_SLOTS
from body.ee05 import EE05RefreshPending, display_image
from camera_gateway import CameraServer
from ee05_wireless import EE05Wireless, tune_pi_ble


MAX_IMAGE = 2_000_000


class DisplayBody(Body):
    def __init__(self, pi_radio=False, serial_ssh_config=None):
        super().__init__()
        self.pi_radio = pi_radio
        self.serial_ssh_config = serial_ssh_config
        self.ssh_process = None

    def open(self, target):
        if target.startswith("ssh:"):
            alias = target.removeprefix("ssh:")
            if not alias or not alias[0].isalnum() or not self.serial_ssh_config:
                raise ValueError("EE05 serial relay requires a configured SSH alias")
            self.sock, child = socket.socketpair()
            with child:
                self.ssh_process = Popen(["ssh", "-F", self.serial_ssh_config, "-T", alias],
                                         stdin=child, stdout=child, stderr=DEVNULL)
            return self._wait_hello(5)
        if target.startswith("ble:"):
            from body.ble_stream import BleStream, MAX_WRITE_SIZE

            address = target.removeprefix("ble:")
            # BlueZ may retain the older write-only GATT description after a firmware upgrade.
            self.sock = BleStream(address, write_size=MAX_WRITE_SIZE if self.pi_radio else 20)
            if self.pi_radio:
                tune_pi_ble(address)
            return self._wait_hello(5)
        if not target.startswith("/dev/"):
            host, delimiter, port = target.partition(":")
            return self.connect(host, int(port) if delimiter else 7788, relay_greeting=False)
        port = serial.Serial(port=None, baudrate=2_000_000, timeout=.1,
                             write_timeout=1, exclusive=True)
        port.port = target
        port.dtr = port.rts = False
        port.open()
        self.sock = port
        self._wait_hello(4)

    def close(self):
        super().close()
        if self.ssh_process is not None:
            self.ssh_process.terminate()
            try:
                self.ssh_process.wait(timeout=2)
            except TimeoutExpired:
                self.ssh_process.kill()
                self.ssh_process.wait()
            self.ssh_process = None

    def _recv_frame(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                return super()._recv_frame(deadline - time.monotonic())
            except BodyError as error:
                if str(error) != "crc mismatch" and not str(error).startswith("frame too big"):
                    raise
        raise BodyError("EE05 response timed out while resynchronizing")


class DisplayHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def authorized(self):
        expected = "Bearer " + self.server.token
        if compare_digest(self.headers.get("Authorization", "").encode(), expected.encode()):
            return True
        self.send_error(401)
        return False

    def send_json(self, result):
        response = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    board_app = staticmethod(board_app)

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == "/v1/probe":
            try:
                receipt = self.server.connection.call(lambda body: body.probe_info())
            except (BodyError, OSError):
                receipt = {"acknowledged": False}
            self.send_json(receipt)
        elif self.path == "/status":
            status = self.server.connection.status()
            wireless = self.server.wireless
            self.send_json({
                **status,
                "configured_link_targets": sorted(wireless.targets) if wireless else [],
                "ble_disables_gateway_wifi": bool(wireless and wireless.wifi_profile),
                "ble_switch_readiness": wireless.ble_switch_readiness(status) if wireless else "not_configured",
            })
        elif self.path == "/health":
            if self.server.connection.online:
                result = {"online": True}
                if self.server.wireless:
                    target = self.server.connection.target
                    if target.startswith(("/dev/", "ssh:")):
                        result.update(device_transport="USB", device_endpoint=target)
                        result.update(self.server.wireless.serial_route)
                    else:
                        result.update(device_transport="BLE" if target.startswith("ble:") else "Wi-Fi",
                                      device_endpoint=target.removeprefix("ble:"))
                self.send_json(result)
            else:
                self.send_error(503)
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.authorized():
            return
        if self.path == "/v1/wallpaper":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 65_000:
                    raise ValueError("Invalid wallpaper request size")
                args = json.loads(self.rfile.read(length))
                op, slot = args["operation"], args.get("slot", 0)
                if op not in EE05_WALLPAPER_OPERATIONS or type(slot) is not int or (
                    slot != 0 if op == "list" else not 1 <= slot <= EE05_WALLPAPER_SLOTS
                ):
                    raise ValueError("Unknown wallpaper operation or slot")
                bitmap = base64.b64decode(args["bitmap_base64"], validate=True) if op == "put" else None
                response = self.server.connection.call(lambda body: body.ee05_wallpaper(op, slot, bitmap))
            except (BodyError, KeyError, OSError, TypeError, ValueError) as error:
                response = {"result": "failed", "error": str(error)}
            self.send_json(response)
            return
        if self.path == "/v1/reader":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 65_000:
                    raise ValueError("Invalid reader request size")
                args = json.loads(self.rfile.read(length))
                operation = args["operation"]
                bitmap = base64.b64decode(args["bitmap_base64"], validate=True) if operation == "page" else None
                response = self.server.connection.call(lambda body: body.ee05_reader(
                    operation, args.get("page", 0), args.get("token", 0), args.get("book_crc32", 0), bitmap))
            except (BodyError, KeyError, OSError, TypeError, ValueError) as error:
                response = {"result": "failed", "error": str(error)}
            self.send_json(response)
            return
        if self.path == "/v1/board-app":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 6500:
                    raise ValueError("App 请求大小无效")
                args = json.loads(self.rfile.read(length))
                self.send_json(self.server.connection.call(lambda body: self.board_app(body, args)))
            except (ValueError, KeyError, TypeError, OSError, BodyError) as error:
                self.send_json({"result": "failed", "error": str(error)})
            return
        if self.path == "/button-events":
            self.send_json(self.server.connection.button_events())
            return
        if self.path == "/switch-link":
            if not self.server.wireless:
                self.send_json({"error": "EE05 gateway has no wireless switch configuration"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 80:
                    raise ValueError("Invalid link request")
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict) or payload.get("target") not in ("wifi", "ble", "serial"):
                    raise ValueError("EE05 can switch to Wi-Fi, BLE or USB serial")
                status = self.server.wireless.switch(payload["target"])
            except (OSError, ValueError, BodyError, SubprocessError) as error:
                status = {"error": str(error)}
            self.send_json(status)
            return
        if self.path != "/display":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_IMAGE:
                raise ValueError("图片尺寸超出请求上限")
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError("图片数据不完整")
        except (OSError, ValueError):
            self.send_error(400)
            return
        try:
            mode = "fast" if self.headers.get_param("refresh") == "fast" else "full"
            status = self.server.connection.call(lambda body: display_image(body, io.BytesIO(data), refresh_mode=mode))
        except EE05RefreshPending as error:
            status = error.receipt()
        except (OSError, ValueError, BodyError) as error:
            status = {"error": str(error)}
        self.send_json(status)


class DisplayServer(ThreadingMixIn, CameraServer):
    daemon_threads = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(config["cert"], config["key"])
    with DisplayServer((config["host"], config["port"]), DisplayHandler) as server:
        server.tls = context
        target = config.get("target") or config["device"]
        server.token = config["token"]
        wireless = config.get("wireless")
        if wireless:
            def body_factory():
                return DisplayBody(pi_radio=bool(wireless.get("pi_wifi_profile")),
                                   serial_ssh_config=wireless.get("serial_ssh_config"))
            connection = EE05Connection(target, body_factory, wireless["hardware_id"])
        else:
            connection = EE05Connection(target, DisplayBody)
        server.connection = connection
        server.wireless = EE05Wireless(connection, wireless, args.config.with_suffix(".link.json")) if wireless else None
        if server.wireless:
            server.wireless.start()
        worker = Thread(target=connection.poll, daemon=True)
        worker.start()
        try:
            server.serve_forever()
        finally:
            connection.stop.set()
            worker.join()
            if connection.body is not None:
                connection.body.close()


if __name__ == "__main__":
    main()
