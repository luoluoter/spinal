"""Persistent organ registrations with independent live endpoint checks."""
from dataclasses import dataclass
import hashlib
import http.client
import ipaddress
import json
from pathlib import Path
import re
import socket
import struct
import time

from user_profile import write_private_json
from camera import capture, capture_gateway, describe_jpeg
from gateway_client import request

from body.client import Body
from body.client import BodyError

GATEWAY_LABEL = "神经节"
CAMERA_KINDS = ("xiao-cam", "recamera")


@dataclass(frozen=True)
class _CameraCheck:
    due: float
    failures: int

    @classmethod
    def after(cls, ready, previous):
        failures = 0 if ready else min(3, 1 + (previous.failures if previous else 0))
        # The existing 5 s sweep notices loss after ~30 s and recovery after
        # up to ~120 s, plus sweep/transport latency. Explicit scans bypass it.
        return cls(time.monotonic() + (30, 30, 60, 120)[failures], failures)


KINDS = {
    "mobile": ("手机器官", "在线状态", None),
    "mac-camera": ("Mac 本机摄像头", "JPEG 采集", None),
    "lcd147": ("XIAO LCD147", "显示 · 触摸", "xiao147"),
    "recamera": ("reCamera", "JPEG 采集", None),
    "xiao-cam": ("XIAO Cam", "JPEG 采集", None),
    "ee05": ("EE05", "墨水屏显示", "xiaoee05"),
    "sticky": ("reTerminal Sticky", "墨水屏 · 触摸 · 环境与姿态", "sticky97"),
}


def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("设备关闭了连接")
        data.extend(chunk)
    return bytes(data)


def capture_tcp(endpoint):
    host, port = endpoint.rsplit(":", 1)
    with socket.create_connection((host, int(port)), timeout=3) as sock:
        size = struct.unpack(">I", read_exact(sock, 4))[0]
        if not 4 <= size <= 2_000_000:
            raise ValueError("JPEG 长度错误")
        return describe_jpeg(read_exact(sock, size))


def probe_mobile(endpoint, organ_id):
    connection = http.client.HTTPConnection(endpoint, timeout=2)
    try:
        connection.request("GET", "/health")
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError("手机器官未上线")
            descriptor = json.loads(response.read(1025))
            if (not isinstance(descriptor, dict) or descriptor.get("kind") != "mobile"
                    or descriptor.get("organ_id") != organ_id or descriptor.get("version") != 1):
                raise ValueError("手机器官标识或协议版本不符")
            return descriptor
    except http.client.HTTPException as error:
        raise ValueError("手机器官响应无效") from error
    finally:
        connection.close()


def send_mobile_topology(registry, endpoint, organ_id):
    snapshot = registry.snapshot()
    payload = json.dumps({
        "organ_id": organ_id,
        "snapshot": {key: snapshot[key] for key in ("topology", "devices", "capability_organs")},
    }, ensure_ascii=False).encode()
    if len(payload) > 1_000_000:
        return
    connection = http.client.HTTPConnection(endpoint, timeout=2)
    try:
        connection.request("POST", "/v1/topology", body=payload,
                           headers={"Content-Type": "application/json"})
        with connection.getresponse() as response:
            response.read(1024)
    except (OSError, http.client.HTTPException):
        # A failed UI update does not invalidate the latest health observation.
        pass
    finally:
        connection.close()


def probe(kind, endpoint):
    if kind in CAMERA_KINDS:
        capture_tcp(endpoint)
    else:
        host, port = endpoint.rsplit(":", 1)
        body = Body()
        try:
            device, *_ = body.connect(host, int(port), timeout=2)
            if device.rstrip("\0") != KINDS[kind][2]:
                raise ValueError("板型不符")
        finally:
            body.close()


def validate_endpoint(endpoint):
    host, port = endpoint.rsplit(":", 1)
    address = ipaddress.IPv4Address(host)
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")
    if not any(address in ipaddress.ip_network(network) for network in networks):
        raise ValueError("请使用本机或局域网 IPv4 地址")
    if not 1 <= int(port) <= 65535:
        raise ValueError("无效端口")
    return f"{address}:{int(port)}"


def usb_discovery_ids(kind, identity):
    digest = hashlib.sha256(identity.encode()).hexdigest()
    return (f"{kind}-{digest[:length]}" for length in (12, 24, 32))


class OrganStore:
    def __init__(self, path):
        self.path = path
        self.records = json.loads(path.read_text()) if path.exists() else {}
        self.health = {}
        self.mobile_usb_debug = set()
        self.camera_usb_health = {}
        self._camera_checks = {}
        self.observed = {}
        self.identified = set()
        sources = path.with_name("camera-sources.json")
        self.cameras = json.loads(sources.read_text()) if sources.exists() else {}
        sources = path.with_name("display-sources.json")
        self.displays = json.loads(sources.read_text()) if sources.exists() else {}
        sources = path.with_name("imu-sources.json")
        self.imus = json.loads(sources.read_text()) if sources.exists() else {}

    def read_gateway(self, kind, organ_id):
        if kind in CAMERA_KINDS:
            return self.cameras.get(organ_id)
        if kind == "lcd147":
            return self.imus.get(organ_id)
        return None

    def register(self, organ_id, kind, role, endpoint, usb_identity=None):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", organ_id):
            raise ValueError("器官 ID 只能使用小写字母、数字和连字符")
        if kind not in KINDS or len(role.strip()) > 40:
            raise ValueError("板型或用途无效")
        current = self.records.get(organ_id)
        if current and current["kind"] == "gateway":
            raise ValueError(f"该器官 ID 已绑定{GATEWAY_LABEL}")
        if usb_identity is None:
            usb_identity = current.get("usb_identity", "") if current else ""
        if usb_identity and (not usb_identity.startswith("usb:") or
                             len(usb_identity) <= 4 or len(usb_identity) > 160 or
                             not usb_identity.isprintable()):
            raise ValueError("USB 绑定需要 list_organs 返回的 usb_identity")
        if kind == "mac-camera" and (endpoint or usb_identity or organ_id != "mac-camera"):
            raise ValueError("Mac 默认摄像头使用固定器官 ID mac-camera")
        if kind == "mobile" and (not endpoint or usb_identity):
            raise ValueError("手机器官需要局域网端点")
        if endpoint and usb_identity and kind != "lcd147":
            raise ValueError("网络端点与本机 USB 只能绑定一项")
        record = {"kind": kind, "role": role.strip(),
                  "endpoint": validate_endpoint(endpoint) if endpoint else "",
                  "usb_identity": usb_identity}
        if current == record:
            return False
        for key, existing in self.records.items():
            if key == organ_id:
                continue
            if record["endpoint"] and existing["endpoint"] == record["endpoint"]:
                raise ValueError("这个网络端点已经绑定其他器官")
            if usb_identity and existing.get("usb_identity") == usb_identity:
                raise ValueError("这个 USB 设备已经绑定其他器官")
        updated = {**self.records, organ_id: record}
        self.save(updated)
        self.health.pop(organ_id, None)
        self._camera_checks.pop(organ_id, None)
        self.camera_usb_health.pop(organ_id, None)
        self.mobile_usb_debug.discard(organ_id)
        self.observed.pop(organ_id, None)
        self.identified.discard(organ_id)
        return True

    def set_role(self, organ_id, role, expected_role):
        role = role.strip()
        if not role or len(role) > 40 or not role.isprintable():
            raise ValueError("用途必须为 1 到 40 个可显示字符")
        record = self.records.get(organ_id)
        if record is None or record["kind"] == "gateway":
            raise ValueError("请选择已登记的硬件器官")
        if record["role"] == role:
            return False
        if record["role"] != expected_role:
            raise ValueError("设备用途已变更，请重新核对并确认")
        self.save({**self.records, organ_id: {**record, "role": role}})
        return True

    def save(self, records):
        write_private_json(self.path, records)
        self.records = records

    def bind_gateway(self, organ_id, host):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", organ_id):
            raise ValueError("器官 ID 只能使用小写字母、数字和连字符")
        current = self.records.get(organ_id)
        if current and current["kind"] != "gateway":
            raise ValueError("该器官 ID 已被其他器官使用")
        if host is None:
            if current is None:
                return False
            self.save({key: record for key, record in self.records.items() if key != organ_id})
            return True
        if any(key != organ_id and record.get("host_id") == host["id"]
               for key, record in self.records.items()):
            raise ValueError(f"这台主机已绑定{GATEWAY_LABEL}")
        record = {"kind": "gateway", "role": "gateway", "endpoint": "",
                  "host_id": host["id"], "name": host["name"], "address": host["address"]}
        if current == record:
            return False
        self.save({**self.records, organ_id: record})
        return True

    def discover_usb(self, kind, identity):
        if not identity or kind not in KINDS:
            return
        if any(record.get("usb_identity") == identity for record in self.records.values()):
            return
        for organ_id in usb_discovery_ids(kind, identity):
            if organ_id not in self.records:
                self.register(organ_id, kind, "", "", identity)
                return

    def is_usb_discovery(self, organ_id, identity, kind):
        return (organ_id in usb_discovery_ids(kind, identity)
                and self.records.get(organ_id) == {"kind": kind, "role": "", "endpoint": "",
                                                  "usb_identity": identity}
                and organ_id not in self.observed
                and not any(organ_id in sources for sources in (self.cameras, self.displays, self.imus)))

    def restore_usb_binding(self, organ_id, discovered_id, usb_identity, kind, previous_usb_identity=None):
        target = self.records.get(organ_id)
        source = self.records.get(discovered_id)
        if not target or target["kind"] != kind or target.get("endpoint"):
            raise ValueError("原器官登记不存在、板型不同或已有其他连接")
        existing_identity = target.get("usb_identity")
        if existing_identity not in ("", None, usb_identity):
            observed = self.observed.get(organ_id)
            if (existing_identity != previous_usb_identity or self.health.get(organ_id)
                    or (observed and time.monotonic() - observed[1] < 35 and observed[2])):
                raise ValueError("原 USB 设备仍在线或绑定已变化")
        if any({organ_id, discovered_id}.intersection(sources)
               for sources in (self.cameras, self.displays, self.imus)):
            raise ValueError("器官已有已配置的来源")
        if (target.get("usb_identity") == usb_identity and source is None and
                discovered_id in usb_discovery_ids(kind, usb_identity)):
            return False
        if discovered_id == organ_id or not self.is_usb_discovery(discovered_id, usb_identity, kind):
            raise ValueError("当前 USB 登记已有用途或不是自动发现项")
        updated = {**self.records, organ_id: {**target, "usb_identity": usb_identity}}
        del updated[discovered_id]
        self.save(updated)
        for key in (organ_id, discovered_id):
            self.health.pop(key, None)
            self.observed.pop(key, None)
            self.identified.discard(key)
        return True

    def resolve(self, kind, organ_id):
        if organ_id is None:
            choices = [key for key, record in self.records.items() if record["kind"] == kind]
            if len(choices) != 1:
                raise ValueError("请指定 organ_id，可从 list_organs 获取")
            organ_id = choices[0]
        record = self.records.get(organ_id)
        if not record or record["kind"] != kind:
            raise ValueError("找不到匹配的器官")
        return organ_id, record

    def gateway(self, sources, organ_id):
        source = sources.get(organ_id)
        if source and any(key != organ_id and item["host"] == source["host"] and
                          int(item["port"]) == int(source["port"]) for key, item in sources.items()):
            raise ValueError("同一个网关端点绑定了多个器官")
        return source

    def snapshot(self, devices):
        remaining = list(devices)
        organs = []
        for organ_id, record in self.records.items():
            if record["kind"] == "gateway":
                continue
            name, capabilities, _ = KINDS[record["kind"]]
            usb_identity = record.get("usb_identity")
            match = next((device for device in remaining
                          if usb_identity and (not record["endpoint"] or record["kind"] == "lcd147")
                          and device["identity"] == usb_identity and
                          device.get("kind") == record["kind"] and device["state"] == "ready"), None)
            if match:
                remaining.remove(match)
                organs.append({**match, "identity": f"organ:{organ_id}",
                               "role": record["role"], "transport": "USB"})
                continue
            if record["kind"] == "mac-camera":
                verified = self.health.get(organ_id)
                organs.append({
                    "identity": f"organ:{organ_id}", "name": name, "path": "AVFoundation",
                    "state": "ready" if verified else "offline" if verified is False else "detected",
                    "detail": "最近一次取图成功" if verified else "等待取图验证",
                    "capabilities": capabilities, "role": record["role"],
                    "transport": "AVFoundation", "origin": "host",
                })
                continue
            source = self.read_gateway(record["kind"], organ_id)
            if source and source.get("direct_preview_url"):
                direct_online = self.health.get(organ_id, False)
                using_usb = not direct_online and self.camera_usb_health.get(organ_id, False)
                online = direct_online or using_usb
                organs.append({
                    "identity": f"organ:{organ_id}", "name": name,
                    "path": source["usb_preview_url"] if using_usb else source["direct_preview_url"],
                    "state": "ready" if online else "offline",
                    "detail": "USB 网卡取图已验证" if using_usb else
                              "局域网直连" if direct_online else "局域网直连未验证",
                    "route": f"脊髓 → WebSocket · Ethernet → {name}", "routeActive": online,
                    "capabilities": capabilities + (" · 板载模型结果" if source.get("inference_model") else ""),
                    "role": record["role"],
                    "transport": "WebSocket · USB 网卡" if using_usb else "WebSocket · Ethernet",
                })
                continue
            if source:
                online = self.health.get(organ_id, False)
                reading = "IMU" if record["kind"] == "lcd147" else "取图"
                organs.append({
                    "identity": f"organ:{organ_id}", "path": f"{source['host']}:{source['port']}",
                    "name": name, "state": "ready" if online else "offline",
                    "detail": f"{reading} 可用" if online else f"等待 {reading} 验证",
                    "route": f"脊髓 → HTTPS → {source.get('gateway', source['host'])} → {source.get('device_transport', 'USB')} → {name}",
                    "routeActive": online,
                    "capabilities": capabilities + (" · IMU" if record["kind"] == "lcd147" else
                                                     " · 板载模型结果" if source.get("inference_model") else ""),
                    "role": record["role"], "transport": source.get("device_transport", "USB"),
                })
                continue
            observed = self.observed.get(organ_id)
            display = self.displays.get(organ_id) if record["kind"] == "ee05" else None
            if display:
                observed_online = bool(observed and time.monotonic() - observed[1] < 35 and observed[2])
                online = observed_online or self.health.get(organ_id, False)
                transport = display.get("device_transport", "USB")
                protocol = "HTTPS · SSH 转发" if display.get("forwarded_port") else "HTTPS"
                gateway_name = display.get("gateway", display["host"])
                if transport == "USB" and display.get("serial_relay_host"):
                    gateway_name += f" → SSH → {display.get('serial_relay_name') or display['serial_relay_host']}"
                organs.append({
                    "identity": f"organ:{organ_id}", "path": f"{display['host']}:{display['port']}",
                    "name": name, "state": "ready" if online else "offline",
                    "detail": ("EE05 网关在线" if online and self.health.get(organ_id) else
                               "USB 已由 SSH 核验" if observed_online else "等待设备验证"),
                    "capabilities": capabilities, "role": record["role"], "transport": transport,
                    "route": f"脊髓 → {protocol} → {gateway_name} → {transport} → EE05",
                    "routeActive": online and self.health.get(organ_id, False),
                })
                continue
            if observed and time.monotonic() - observed[1] < 35:
                online = observed[2]
                organs.append({
                    "identity": f"organ:{organ_id}", "path": observed[0],
                    "name": name, "state": "ready" if online else "offline",
                    "detail": "SSH 已核验" if online else "串口未收到有效帧",
                    "capabilities": capabilities, "role": record["role"],
                    "transport": "USB",
                    "route": "在线观测：脊髓 → SSH → 远端主机 → USB",
                    **({"board_receipt": observed[3]} if len(observed) > 3 else {}),
                })
                continue
            online = self.health.get(organ_id, False)
            organs.append({
                "identity": f"organ:{organ_id}", "path": record["endpoint"] or organ_id,
                "name": name, "state": "ready" if online else "offline",
                "detail": ("硬件可用" if online else
                           "网络端点未验证" if record["endpoint"] else "已登记 · 等待设备接入"),
                "capabilities": capabilities, "role": record["role"],
                "transport": "TCP" if record["endpoint"] else "",
                **({"binding_state": "unbound"} if not record["endpoint"] and
                   not record.get("usb_identity") else {}),
            })
        for organ in organs:
            organ_id = organ["identity"].removeprefix("organ:")
            if organ["state"] == "ready" or organ.get("origin") == "host":
                self.identified.add(organ_id)
            record = self.records[organ_id]
            organ.update(kind=record["kind"], usb_identity=record.get("usb_identity", ""),
                         identified=organ_id in self.identified)
        return organs + [{**device, "transport": "USB", "usb_identity": device["identity"],
                          "identified": device["state"] == "ready"} for device in remaining]

    def _camera_schedule(self, organ_id, record):
        """Called under the registry lock. Keep only the current binding's digest and deadlines."""
        source = self.cameras.get(organ_id) or self.displays.get(organ_id)
        if not source and not record["endpoint"]:
            # The USB reader already owns these cameras. Never poll or hash their frames.
            self._camera_checks.pop(organ_id, None)
            self.camera_usb_health.pop(organ_id, None)
            return None, None
        key = [record["kind"], record["endpoint"], record.get("usb_identity"), source]
        binding = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).digest()
        previous, checks = self._camera_checks.get(organ_id, (None, None))
        if binding != previous:
            checks = {}
            self._camera_checks[organ_id] = (binding, checks)
            self.camera_usb_health.pop(organ_id, None)
        return source, checks

    def note_camera_read(self, organ_id):
        """Credit a successful active capture while the caller holds registry.lock."""
        record = self.records.get(organ_id)
        if not record or record["kind"] not in CAMERA_KINDS or record.get("usb_identity"):
            return
        source, checks = self._camera_schedule(organ_id, record)
        # capture() can transparently fall back to USB. Never use ambiguous
        # evidence to postpone either route's independent health check.
        if checks is None or (source and source.get("direct_preview_url") and source.get("usb_preview_url")):
            return
        checks["primary"] = _CameraCheck.after(True, None)

    def _check_camera(self, registry, organ_id, record, automatic):
        with registry.lock:
            if self.records.get(organ_id) != record:
                return
            source, checks = self._camera_schedule(organ_id, record)
            if checks is None:
                return
            direct = bool(source and source.get("direct_preview_url"))
            routes = ("usb", "primary") if direct and source.get("usb_preview_url") else ("primary",)
            now = time.monotonic()
            due = [(route, checks.get(route)) for route in routes
                   if not automatic or route not in checks or now >= checks[route].due]
            if not due:
                return
            source = dict(source) if source else None
        for route, previous in due:
            try:
                if route == "usb":
                    capture_gateway(source)
                elif direct:
                    capture({**source, "usb_preview_url": None})
                elif source:
                    with request(source, "health"):
                        pass
                else:
                    probe(record["kind"], record["endpoint"])
                ready = True
            except (OSError, ValueError, BodyError):
                ready = False
            with registry.lock:
                if (self.records.get(organ_id) != record
                        or self._camera_schedule(organ_id, record)[1] is not checks):
                    return
                if checks.get(route) is not previous:
                    continue  # A newer observation won while the probe was in flight.
                checks[route] = _CameraCheck.after(ready, previous)
                if route == "usb":
                    self.camera_usb_health[organ_id] = ready
                elif self.health.get(organ_id) != ready:
                    self.health[organ_id] = ready
                    link = "WebSocket" if direct else "HTTPS" if source else "TCP"
                    registry.event(link, f"{KINDS[record['kind']][0]} · " +
                                   ("已验证" if ready else "未连通或板型不符"))

    def check_one(self, registry, organ_id, record, *, automatic=False):
        if automatic and hasattr(registry, "power") and registry.power.blocked(organ_id):
            return
        if record["kind"] in CAMERA_KINDS:
            return self._check_camera(registry, organ_id, record, automatic)
        if record["kind"] == "lcd147" and record["endpoint"]:
            # Its persistent display/input session owns the socket.
            return
        source = self.read_gateway(record["kind"], organ_id) or self.displays.get(organ_id)
        if not source and not record["endpoint"]:
            return
        link = "HTTPS" if source else "TCP"
        route = None
        mobile = {}
        try:
            if source:
                with request(source, "health") as response:
                    if record["kind"] == "ee05":
                        route = json.load(response)
            elif record["kind"] == "mobile":
                mobile = probe_mobile(record["endpoint"], organ_id)
            else:
                probe(record["kind"], record["endpoint"])
            ready = True
        except (OSError, ValueError, BodyError):
            ready = False
        with registry.lock:
            if self.records.get(organ_id) != record:
                return
            if isinstance(route, dict) and route.get("device_transport") in ("BLE", "Wi-Fi", "USB"):
                for field in ("device_transport", "device_endpoint", "serial_relay_host", "serial_relay_name"):
                    if field in route:
                        source[field] = route[field]
                    else:
                        source.pop(field, None)
            if ready and mobile.get("usb_debug") is True:
                self.mobile_usb_debug.add(organ_id)
            else:
                self.mobile_usb_debug.discard(organ_id)
            if self.health.get(organ_id) != ready:
                self.health[organ_id] = ready
                registry.event(link, f"{KINDS[record['kind']][0]} · " +
                               ("已验证" if ready else "未连通或板型不符"))

        if ready and mobile.get("topology_snapshot") is True:
            send_mobile_topology(registry, record["endpoint"], organ_id)

    def check(self, registry):
        while not registry.stop.is_set():
            with registry.lock:
                records = list(self.records.items())
            for organ_id, record in records:
                self.check_one(registry, organ_id, record, automatic=True)
            registry.stop.wait(5)
