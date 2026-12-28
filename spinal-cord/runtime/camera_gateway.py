"""Serve one fresh XIAO JPEG per authenticated HTTPS request."""
import argparse
import base64
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import socket
import ssl
import termios
import time

import serial



def snapshot(path):
    from body.xiao_cam import capture_usb_jpeg

    return capture_usb_jpeg(path, request_if_idle=True)


def read_preview(url):
    import websocket

    try:
        with_connection = websocket.create_connection(url, timeout=4)
        try:
            frame = json.loads(with_connection.recv())
            payload = frame.get("data", frame)
            if not isinstance(payload, dict):
                raise ValueError("Invalid preview payload")
            return payload
        finally:
            with_connection.close(timeout=0)
    except (websocket.WebSocketException, ValueError, TypeError, AttributeError) as error:
        raise OSError("reCamera preview unavailable") from error


def preview_jpeg(payload):
    encoded = payload["image"]
    if len(encoded) > 2_666_668:
        raise ValueError("JPEG exceeds size limit")
    data = base64.b64decode(encoded, validate=True)
    if not (data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")):
        raise ValueError("Invalid JPEG")
    return data


def preview_snapshot(url):
    try:
        return preview_jpeg(read_preview(url))
    except (ValueError, KeyError, TypeError) as error:
        raise OSError("reCamera JPEG unavailable") from error


def preview_inference(payload):
    fields = ("count", "resolution", "classes", "labels", "boxes", "points", "keypoints", "perf")
    if not any(field in payload for field in ("classes", "boxes", "points", "keypoints")):
        raise ValueError("Preview has no model output")
    return {field: payload[field] for field in fields if field in payload}


OBSERVE = {
    "id": "vision.observe@1", "mode": "sync", "timeout_ms": 5000,
    "input": {"type": "object", "maxProperties": 0},
    "output": {
        "type": "object", "required": ["jpeg_base64", "inference"],
        "additionalProperties": False,
        "properties": {"jpeg_base64": {"type": "string", "minLength": 1, "maxLength": 2_400_000},
                       "inference": {"type": "object"}},
    },
}


class CameraHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(9)

    def authorized(self):
        expected = "Bearer " + self.server.token
        if compare_digest(self.headers.get("Authorization", "").encode(), expected.encode()):
            return True
        self.send_error(401)
        return False

    def reply_json(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self.authorized():
            return
        if self.path == "/v1/board-app" and not self.server.preview_url:
            self.board_app()
            return
        if self.path != "/v1/invoke" or not self.server.preview_model:
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 1 <= size <= 4096:
                raise ValueError("invalid request size")
            value = json.loads(self.rfile.read(size))
            request_id = value["request_id"]
            if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", request_id)
                    or value["capability"] != OBSERVE["id"] or value["arguments"] != {}):
                raise ValueError("invalid capability request")
        except (ValueError, KeyError, TypeError):
            self.reply_json(400, {"code": "invalid_input"})
            return
        start = time.monotonic()
        try:
            payload = read_preview(self.server.preview_url)
            jpeg = preview_jpeg(payload)
            inference = preview_inference(payload)
            if len(jpeg) > 1_800_000 or len(json.dumps(inference)) > 240_000:
                raise ValueError("observation too large")
        except (OSError, ValueError, KeyError, TypeError):
            self.reply_json(503, {"code": "offline"})
            return
        self.reply_json(200, {"request_id": request_id, "model": self.server.preview_model,
                              "elapsed_ms": round((time.monotonic() - start) * 1000),
                              "output": {"jpeg_base64": payload["image"], "inference": inference}})

    def relay_control(self, arguments, timeout, limit=4096):
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(timeout)
            connection.connect(self.server.probe_socket)
            connection.sendall(json.dumps(arguments).encode() + b"\n")
            with connection.makefile("rb") as stream:
                return json.loads(stream.readline(limit))

    def board_app(self):
        from body.camera_app import camera_app_command
        from body.client import BodyError

        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 12_000:
                raise ValueError("App 请求大小无效")
            arguments = json.loads(self.rfile.read(size))
            if (not isinstance(arguments, dict)
                    or set(arguments) - {"operation", "package_base64", "manifest_base64", "app", "standard", "boot_id", "generation"}):
                raise ValueError("App 请求字段无效")
            if self.server.probe_socket:
                result = self.relay_control(arguments, 26)
            else:
                with serial.Serial(port=None, baudrate=2_000_000, timeout=.1,
                                   write_timeout=1, exclusive=True) as port:
                    port.port = self.server.device
                    port.dtr = port.rts = False
                    port.open()
                    attributes = termios.tcgetattr(port.fileno())
                    attributes[2] &= ~termios.HUPCL
                    termios.tcsetattr(port.fileno(), termios.TCSANOW, attributes)
                    result = camera_app_command(port, **arguments)
        except (ValueError, TypeError) as error:
            self.reply_json(400, {"error": str(error)})
        except (OSError, BodyError):
            self.reply_json(503, {"error": "相机串口忙、未连接或板端未回执"})
        else:
            self.reply_json(503 if "error" in result else 200, result)

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == "/v1/describe" and self.server.preview_model:
            try:
                payload = read_preview(self.server.preview_url)
                preview_jpeg(payload)
                preview_inference(payload)
                ready = True
            except (OSError, ValueError, KeyError, TypeError):
                ready = False
            self.reply_json(200, {"protocol": "spinal.capabilities.v1", "name": "reCamera",
                                  "capabilities": [{**OBSERVE, "model": self.server.preview_model,
                                                    "available": ready}]})
            return
        if self.path == "/v1/probe" and not self.server.preview_url:
            try:
                if self.server.probe_socket:
                    receipt = self.relay_control({"operation": "probe"}, 2)
                else:
                    from body.xiao_cam import probe_usb_ack

                    receipt = probe_usb_ack(self.server.device)
            except (ImportError, OSError, ValueError):
                receipt = {"acknowledged": False}
            self.reply_json(200, receipt)
            return
        if self.path == "/health":
            if self.server.preview_url:
                try:
                    preview_snapshot(self.server.preview_url)
                except OSError:
                    self.send_error(503)
                    return
            elif self.server.probe_socket:
                try:
                    if self.relay_control({"operation": "status"}, 3).get("result") != "applied":
                        raise OSError("Camera did not reply")
                except (OSError, ValueError):
                    self.send_error(503)
                    return
            elif not self.server.verified or not Path(self.server.device).exists():
                self.send_error(503)
                return
            self.send_response(204)
            self.end_headers()
            return
        if self.path == "/inference" and self.server.preview_url:
            try:
                payload = read_preview(self.server.preview_url)
                data = json.dumps(preview_inference(payload)).encode()
                if len(data) > 256_000:
                    raise ValueError("Model output too large")
            except (OSError, ValueError):
                self.send_error(503, "reCamera model output unavailable")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path != "/snapshot":
            self.send_error(404)
            return
        try:
            if self.server.preview_url:
                data = preview_snapshot(self.server.preview_url)
            elif self.server.probe_socket:
                result = self.relay_control({"operation": "snapshot"}, 3, limit=100_000)
                data = base64.b64decode(result["jpeg_base64"], validate=True)
            else:
                data = snapshot(self.server.device)
        except (OSError, ValueError, KeyError):
            self.server.verified = False
            self.send_error(503, "Camera unavailable")
            return
        self.server.verified = True
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


class CameraServer(HTTPServer):
    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(3)
        try:
            return self.tls.wrap_socket(sock, server_side=True), address
        except OSError:
            sock.close()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(config["cert"], config["key"])
    with CameraServer((config["host"], config["port"]), CameraHandler) as server:
        server.tls = context
        server.preview_url = config.get("preview_url")
        server.preview_model = config.get("preview_model") if server.preview_url else None
        server.device = config.get("device")
        server.probe_socket = config.get("probe_socket")
        server.token = config["token"]
        server.verified = False
        server.serve_forever()


if __name__ == "__main__":
    main()
