"""Loopback service for authorizing a single approved Watcher USB update."""

import argparse
import base64
import binascii
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import struct
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore, Lock


from watcher_ganglion import WatcherGanglion
from relay_access import RelayAccess, fingerprint


class Authorization:
    def __init__(self, mac, image, key):
        self.mac = mac
        self.descriptor = struct.pack("<I", len(image)) + hashlib.sha256(image).digest()
        self.key = key
        self.sessions = {}

    def sign(self, request, ticket):
        raw = base64.b64decode(request, validate=True)
        if len(raw) not in (39, 75) or raw[:6] != self.mac:
            raise ValueError("Device is not approved")
        op = raw[38]
        now = time.monotonic()
        self.sessions = {k: v for k, v in self.sessions.items() if now < v[1]}
        if op == 2:
            if ticket or raw[39:] != self.descriptor:
                raise ValueError("Firmware is not approved")
            if len(self.sessions) >= 8:
                raise ValueError("Too many active sessions")
            ticket = secrets.token_urlsafe(24)
        elif op in (5, 6):
            saved = self.sessions.get(ticket)
            if len(raw) != 39 or saved is None or saved[0] != op:
                raise ValueError("Invalid or expired upgrade session")
        else:
            raise ValueError("Invalid operation")
        signed = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", str(self.key)],
            input=raw[6:], capture_output=True, check=True, timeout=5,
        ).stdout
        if op == 6:
            self.sessions.pop(ticket, None)
        else:
            self.sessions[ticket] = (5 if op == 2 else 6, now + 900)
        return {"signature": base64.b64encode(signed).decode(), "ticket": ticket}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mac", required=True)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--port", type=int, default=9486)
    parser.add_argument("--tls-cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    args = parser.parse_args()
    token = os.environ.get("WATCHER_SIGNER_TOKEN", "")
    if len(token) < 32:
        parser.error("WATCHER_SIGNER_TOKEN must contain at least 32 characters")
    mac = bytes.fromhex(args.mac.replace(":", ""))
    image = args.image.read_bytes()
    if (len(mac) != 6 or not 256 <= len(image) <= 0xc00000 or image[0] != 0xe9 or
            image[80:112].split(b"\0", 1)[0] != b"body_sensecap_watcher"):
        parser.error("Invalid MAC or Watcher firmware")
    authorizer = Authorization(mac, image, args.key)
    signing_lock = Lock()
    app_downloads = BoundedSemaphore(2)
    app_release = os.environ.get("BODY_ANDROID_RELEASE_DIR")
    board_app_release = os.environ.get("BODY_BOARD_APP_RELEASE_DIR")
    remote_devices = {}
    used_tokens = {token}
    for name, prefix, default_mac in (("watcher", "WATCHER", mac.hex()), ("lcd147", "LCD147", None),
                                      ("ee05", "EE05", None), ("xiao-cam", "XIAO_CAM", None)):
        folder = os.environ.get(prefix + "_OTA_DIR")
        if not folder:
            continue
        directory = Path(folder)
        device_mac = os.environ.get(prefix + "_OTA_MAC", default_mac)
        if not device_mac or len(bytes.fromhex(device_mac.replace(":", ""))) != 6:
            parser.error(f"{prefix}_OTA_MAC must identify the target device")
        device_token = (directory / "device-ota-token").read_text().strip()
        if len(device_token) < 32 or device_token in used_tokens:
            parser.error("Device OTA requires a separate access token")
        used_tokens.add(device_token)
        remote_devices[name] = (directory, device_token, device_mac.replace(":", "").lower())

    ganglion_token = os.environ.get("WATCHER_GANGLION_TOKEN", "")
    if ganglion_token and (not args.tls_cert or "watcher" not in remote_devices or
                           len(ganglion_token) < 32 or ganglion_token in used_tokens):
        parser.error("Ganglion requires HTTPS and a distinct operator token")
    ganglion = None
    if ganglion_token:
        directory, _, device_mac = remote_devices["watcher"]
        ganglion = WatcherGanglion(device_mac, directory / "manifest.bin")

    credentials = {"watcher-usb": token, **{name: entry[1] for name, entry in remote_devices.items()}}
    if ganglion:
        credentials["watcher-operator"] = ganglion_token
    access = RelayAccess(os.environ.get("BODY_RELAY_ACCESS_DB") or args.image.with_name("relay-access.sqlite3"),
                         credentials)

    if ganglion:
        ganglion.operator_allowed = lambda: access.allowed(ganglion_token) and access.allowed(credentials["watcher"])

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def authorized(self, secret=token):
            credential = self.headers.get("Authorization", "").encode()
            if (secret and hmac.compare_digest(credential, ("Bearer " + secret).encode())
                    and access.allowed(secret)):
                self.authenticated_secret = secret
                return True
            self.send_error(401)
            return False

        def send_file(self, path, vary=None):
            if not path.is_file():
                self.send_error(404)
                return
            with path.open("rb") as content:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Cache-Control", "no-store")
                if vary:
                    self.send_header("Vary", vary)
                self.send_header("Content-Length", str(os.fstat(content.fileno()).st_size))
                self.end_headers()
                while block := content.read(65536):
                    if getattr(self, "authenticated_secret", None) and not access.allowed(self.authenticated_secret):
                        self.close_connection = True
                        return
                    self.wfile.write(block)

        def send_android_download(self, path):
            if not path.is_file():
                self.send_error(404)
                return
            with path.open("rb") as content:
                size = os.fstat(content.fileno()).st_size
                range_header = self.headers.get("Range")
                start = 0
                if range_header:
                    match = re.fullmatch(r"bytes=([0-9]{1,12})-", range_header)
                    if not match or (start := int(match[1])) >= size:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.end_headers()
                        return
                self.send_response(206 if range_header else 200)
                self.send_header("Content-Type", "application/vnd.android.package-archive"
                                 if path.suffix == ".apk" else "application/octet-stream")
                self.send_header("Accept-Ranges", "bytes")
                if range_header:
                    self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
                self.send_header("Content-Length", str(size - start))
                self.end_headers()
                content.seek(start)
                while block := content.read(65536):
                    self.wfile.write(block)

        def ota_route(self):
            parts = self.path.split("/", 4)
            if len(parts) == 5 and parts[1] == "v1" and parts[3] == "ota":
                device = remote_devices.get(parts[2])
                if device:
                    return device, parts[4]
            return None

        def ota_get(self, device, suffix):
            remote_dir, remote_token, _ = device
            if not self.authorized(remote_token):
                return
            if suffix == "voice-key" and device is remote_devices.get("watcher") and args.tls_cert:
                self.send_file(remote_dir / "voice-api-key")
                return
            if suffix == "manifest":
                build = self.headers.get("X-Body-Firmware-Build", "")
                name = "manifest.bin"
                if device is remote_devices.get("ee05") and re.fullmatch(r"[0-9a-f]{64}", build):
                    name = f"manifest-{build}.bin"
                self.send_file(remote_dir / name, vary="X-Body-Firmware-Build")
                return
            if device is remote_devices.get("ee05"):
                delta = re.fullmatch(r"(delta|patch)/([0-9a-f]{64})", suffix)
                if delta:
                    kind, digest = delta.groups()
                    self.send_file(remote_dir / kind / f"{digest}.bin")
                    return
            if suffix.startswith("image/"):
                digest = suffix[6:]
                try:
                    if len(digest) == 64 and bytes.fromhex(digest).hex() == digest:
                        self.send_file(remote_dir / "images" / (digest + ".bin"))
                        return
                except ValueError:
                    pass
            self.send_error(404)

        def ota_status(self, device):
            remote_dir, remote_token, remote_mac = device
            if not self.authorized(remote_token):
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 320:
                    raise ValueError("Invalid body length")
                state = json.loads(self.rfile.read(length))
                build = state["build"]
                if (state["mac"] != remote_mac or len(build) != 64 or bytes.fromhex(build).hex() != build
                        or state["stage"] not in ("booted", "downloading", "verifying", "staged", "trial", "rolled_back", "failed", "standby", "woke", "delta_downloading", "delta_fallback")
                        or state["slot"] not in (16, 17)):
                    raise ValueError("Invalid device status")
                entry = {"at": int(time.time()), "mac": state["mac"], "build": build,
                         "stage": state["stage"], "slot": state["slot"]}
                if "reset_reason" in state:
                    reset_reason = state["reset_reason"]
                    if type(reset_reason) is not int or not 0 <= reset_reason <= 255:
                        raise ValueError("Invalid reset reason")
                    entry["reset_reason"] = reset_reason
                if "received" in state or "total" in state:
                    received, total = state.get("received"), state.get("total")
                    if (type(received) is not int or type(total) is not int
                            or not 0 <= received <= total <= 0xC00000 or total == 0
                            or state["stage"] not in ("downloading", "verifying", "delta_downloading")
                            or (state["stage"] == "verifying" and received != total)):
                        raise ValueError("Invalid OTA progress")
                    entry.update(received=received, total=total)
                timing_fields = ("read_ms", "write_ms", "hash_ms", "report_ms", "elapsed_ms")
                if any(field in state for field in timing_fields):
                    if state["stage"] != "verifying" or not all(
                            type(state.get(field)) is int and 0 <= state[field] <= 3_600_000
                            for field in timing_fields):
                        raise ValueError("Invalid OTA timings")
                    entry.update({field: state[field] for field in timing_fields})
                if not self.authorized(remote_token):
                    return
                with (remote_dir / "device-status.jsonl").open("a") as log:
                    log.write(json.dumps(entry) + "\n")
                if ganglion and device is remote_devices.get("watcher"):
                    ganglion.observe_ota(entry)
            except (KeyError, TypeError, ValueError):
                self.send_error(400)
                return
            self.send_response(204)
            self.end_headers()

        def ganglion_json(self, value=None, status=200):
            binary = isinstance(value, bytes)
            data = value if binary else json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/octet-stream" if binary else "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def ganglion_post(self, handler, token):
            if not self.authorized(token):
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 1 <= size <= 1024:
                    raise ValueError("Invalid request size")
                value = json.loads(self.rfile.read(size))
                if not isinstance(value, dict):
                    raise ValueError("Invalid request")
                if not self.authorized(token):
                    return
                result = handler(value)
            except BlockingIOError:
                self.ganglion_json({"code": "busy"}, 409)
            except ConnectionError:
                self.ganglion_json({"code": "offline"}, 503)
            except (TypeError, ValueError):
                self.ganglion_json({"code": "invalid_input"}, 400)
            else:
                self.ganglion_json(result)

        def access_info(self):
            return {"role": "watcher-operator", "hardware_id": ganglion.mac,
                    "fingerprint": fingerprint(ganglion_token)}

        def do_GET(self):
            if ganglion and self.path == "/v1/access":
                if self.authorized(ganglion_token):
                    self.ganglion_json(self.access_info())
                return
            if ganglion and self.path == "/v1/describe":
                if self.authorized(ganglion_token):
                    self.ganglion_json(ganglion.describe())
                return
            if board_app_release and self.path.startswith("/v1/board-apps/"):
                name = self.path.removeprefix("/v1/board-apps/")
                if re.fullmatch(r"(?:ee05/)?(?:index\.json|[a-z0-9][a-z0-9-]{0,63}\.spinalapp)", name):
                    self.send_file(Path(board_app_release) / name)
                else:
                    self.send_error(404)
                return
            if app_release and self.path.startswith("/v1/android/update/"):
                name = self.path.removeprefix("/v1/android/update/")
                if name == "android.json":
                    candidate = Path(app_release) / "android-delta.json"
                    capable = self.headers.get("X-Body-APK-Delta") == "1"
                    self.send_file(candidate if capable and candidate.is_file() else Path(app_release) / name,
                                   vary="X-Body-APK-Delta")
                elif re.fullmatch(r"body-[0-9]{1,10}(?:\.apk|-[0-9]{1,10}\.bdp)", name):
                    if not app_downloads.acquire(blocking=False):
                        self.send_error(503)
                        return
                    try:
                        self.connection.settimeout(60)
                        self.send_android_download(Path(app_release) / name)
                    finally:
                        app_downloads.release()
                else:
                    self.send_error(404)
                return
            ota = self.ota_route()
            if ota:
                self.ota_get(*ota)
                return
            if self.path != "/v1/watcher/firmware":
                self.send_error(404)
                return
            if not self.authorized():
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(image)))
            self.send_header("X-Firmware-SHA256", authorizer.descriptor[4:].hex())
            self.end_headers()
            for start in range(0, len(image), 65536):
                if not access.allowed(token):
                    self.close_connection = True
                    return
                self.wfile.write(image[start:start + 65536])

        def do_POST(self):
            if ganglion and self.path == "/v1/access/revoke":
                if not self.authorized(ganglion_token):
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= size <= 512 or json.loads(self.rfile.read(size)) != self.access_info():
                        raise ValueError("Stale credential")
                    access.revoke("watcher-operator", fingerprint(ganglion_token))
                    ganglion.cancel_pending()
                except ValueError:
                    self.send_error(409)
                    return
                self.ganglion_json({"revoked": True, **self.access_info()})
                return
            if ganglion and self.path == "/v1/invoke":
                self.ganglion_post(ganglion.invoke, ganglion_token)
                return
            if ganglion and self.path == "/v1/watcher/ota/ganglion":
                self.ganglion_post(ganglion.poll, remote_devices["watcher"][1])
                return
            ota = self.ota_route()
            if ota and ota[1] == "status":
                self.ota_status(ota[0])
                return
            if self.path != "/v1/watcher/sign":
                self.send_error(404)
                return
            if not self.authorized():
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 1024:
                    raise ValueError("Invalid request size")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Invalid request")
                with signing_lock:
                    if not self.authorized():
                        return
                    result = authorizer.sign(body["request"], body.get("ticket"))
            except (ValueError, KeyError, TypeError, binascii.Error):
                self.send_error(400, "Upgrade request refused")
                return
            except (OSError, subprocess.SubprocessError):
                self.send_error(503, "Signing temporarily unavailable")
                return
            if not self.authorized():
                return
            content = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    if bool(args.tls_cert) != bool(args.tls_key):
        parser.error("--tls-cert and --tls-key must be supplied together")
    tls = None
    if args.tls_cert:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(args.tls_cert, args.tls_key)

    class Server(ThreadingHTTPServer):
        def get_request(self):
            connection, peer = super().get_request()
            if tls:
                try:
                    connection.settimeout(5)
                    connection = tls.wrap_socket(connection, server_side=True)
                except OSError:
                    connection.close()
                    raise
            return connection, peer

    with Server(("127.0.0.1", args.port), Handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
