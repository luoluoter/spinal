"""Short-lived carrier-independent onboarding sessions and LCD147 USB adapter."""
from base64 import b64decode
from hmac import compare_digest, digest
from io import BytesIO
from ipaddress import IPv4Address
from secrets import token_hex, token_bytes
import socket
import subprocess
import sys
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic


from body.client import Body, BodyError, open_body_serial


QR_PREFIX = "body-onboard:v1:"
QR_LIFETIME = 180


class DeviceOnboarding:
    def __init__(self, devices, join, register):
        self.devices = devices
        self.join = join
        self.register = register
        self.sessions = {}
        self.lock = Lock()

    def begin(self, usb_identity):
        device = self.devices(usb_identity)
        with self.lock:
            now = monotonic()
            self.sessions = {key: value for key, value in self.sessions.items()
                             if value["deadline"] > now or value["status"] == "joining"}
            if len(self.sessions) >= 32:
                raise ValueError("配网会话已满，请先取消不用的会话")
            session = token_hex(16)
            self.sessions[session] = {"device": device, "status": "waiting",
                                      "deadline": now + QR_LIFETIME}
        return {"session": session, "code": QR_PREFIX + session, "status": "waiting",
                "expires_in": QR_LIFETIME, "device": device["label"]}

    def get(self, session):
        item = self.sessions.get(session)
        if not item or (item["deadline"] < monotonic() and item["status"] != "joining"):
            raise ValueError("配网码已失效")
        return item

    def status(self, session, cancel=False):
        with self.lock:
            item = self.get(session)
            if cancel and item["status"] in ("waiting", "joining"):
                item["status"] = "cancelled"
            return {key: item[key] for key in ("status", "endpoint", "organ_id") if key in item}

    def complete(self, code, ssid, password):
        if not code.startswith(QR_PREFIX):
            raise ValueError("这不是脊髓配网码")
        session = code[len(QR_PREFIX):]
        if not 0 < len(ssid.encode()) <= 32 or len(password.encode()) > 64:
            raise ValueError("Wi-Fi 名称或密码长度无效")
        if not ssid.strip() or "\x00" in ssid or "\x00" in password:
            raise ValueError("Wi-Fi 名称或密码包含无效字符")
        with self.lock:
            item = self.get(session)
            if item["status"] == "complete":
                return {"status": "complete", "endpoint": item["endpoint"], "organ_id": item["organ_id"]}
            if item["status"] != "waiting":
                raise ValueError("此配网码已使用，请生成新的配网码")
            item["status"] = "joining"

        def active():
            with self.lock:
                return item["status"] == "joining"

        try:
            device = self.devices(item["device"]["usb_identity"])
            if device["path"] != item["device"]["path"]:
                raise ValueError("设备已重新接线，请重新扫码确认")
            endpoint = self.join(device, ssid, password, active)
            with self.lock:
                if item["status"] != "joining":
                    return {"status": item["status"]}
                organ_id = self.register(device, endpoint)
                item.update(status="complete", endpoint=endpoint, organ_id=organ_id)
        except Exception:
            with self.lock:
                if item["status"] == "joining":
                    item["status"] = "failed"
            raise
        return self.status(session)


def wait_for_marker(stream, marker, deadline):
    buffer = b""
    while monotonic() < deadline:
        chunk = stream(4096)
        if marker in buffer + chunk:
            return
        buffer = (buffer + chunk)[-len(marker):]
    raise ValueError("设备未确认配网命令")


def stage_lcd147(path, ssid, password, secret, active, *, lens=None):
    with open_body_serial(path, baud=2_000_000, timeout=.2, write_timeout=2) as port:
        port.write(b"\nSTATUS\n")
        wait_for_marker(port.read, b"BODY:STATUS", monotonic() + 3)
        if not active():
            raise ValueError("配网已取消")
        command = f"NET-STAGE:{ssid.encode().hex()}:{password.encode().hex()}:{secret.hex()}"
        if lens:
            command += ":" + ":".join(lens)
        port.write((command + "\n").encode())
        wait_for_marker(port.read, b"BODY:NET-STAGED", monotonic() + 4)


def join_lcd147(path, ssid, password, active, *, stage=stage_lcd147):
    secret = token_bytes(32)

    def proof(label, addr):
        return digest(secret, f"{label}:{addr}".encode(), "sha256").hex()

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as announcements:
        announcements.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        announcements.bind(("", 7792))
        announcements.settimeout(.5)
        stage(path, ssid, password, secret, active)

        deadline = monotonic() + 45
        while monotonic() < deadline and active():
            try:
                data, sender = announcements.recvfrom(256)
            except socket.timeout:
                continue
            try:
                prefix, kind, addr, receipt = data.decode("ascii").split(":")
                ip = str(IPv4Address(addr))
            except (UnicodeError, ValueError):
                continue
            if (prefix, kind, ip) != ("BODY", "ONBOARD", sender[0]):
                continue
            if not compare_digest(receipt, proof("body-onboard-v1", ip)):
                continue
            client = Body()
            try:
                caps = client.connect(ip, 7788, timeout=3, relay_greeting=False)
                if caps[0].rstrip("\x00") != "xiao147" or caps[2:4] != (320, 172):
                    raise ValueError("局域网设备的板型不匹配")
            except (OSError, BodyError):
                continue
            finally:
                client.close()
            if active():
                with socket.create_connection((ip, 7788), timeout=2) as peer:
                    peer.settimeout(.5)
                    peer.sendall(f"NET-COMMIT:{proof('body-commit-v1', ip)}\n".encode())
                    def read(size):
                        try:
                            return peer.recv(size)
                        except socket.timeout:
                            return b""
                    wait_for_marker(read, b"BODY:NET-COMMITTED", monotonic() + 4)
                return f"{ip}:7788"
            break
    raise ValueError("设备尚未通过网络验证。设备会自动退出试配网，请检查 Wi-Fi 或将控制主机接入同一网络。")


def render_qr(code):
    import qrcode
    from base64 import b64encode
    data = BytesIO()
    qrcode.make(code).save(data, format="PNG")
    return b64encode(data.getvalue()).decode("ascii")

def decode_qr(encoded, prefix=QR_PREFIX):
    if sys.platform != "darwin":
        raise ValueError("此主机没有 macOS 二维码识别功能，请用浏览器扫码或粘贴配网码")
    if len(encoded) > 2_600_000:
        raise ValueError("二维码图片过大")
    image = b64decode(encoded, validate=True)
    with NamedTemporaryFile(suffix=".jpg") as file:
        file.write(image)
        file.flush()
        result = subprocess.run(["/usr/bin/xcrun", "swift", "-e", """
import Foundation
import Vision
let request = VNDetectBarcodesRequest()
request.symbologies = [.qr]
try VNImageRequestHandler(url: URL(fileURLWithPath: CommandLine.arguments[1])).perform([request])
for item in request.results ?? [] {
    if let value = item.payloadStringValue { print(value) }
}
""", file.name], capture_output=True, text=True, timeout=25)
    codes = [line for line in result.stdout.splitlines() if line.startswith(prefix)]
    if result.returncode or len(codes) != 1:
        raise ValueError("未找到唯一的脊髓配网码")
    return codes[0]
