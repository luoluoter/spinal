"""Local MCP bus and USB discovery runtime."""
import argparse
from concurrent.futures import Future, ThreadPoolExecutor
import json
import platform
from pathlib import Path
import re
from secrets import token_bytes
import struct
import sys
import subprocess
from threading import Condition, Event, Lock, Thread
import time

import relay
from organ_contract import OWNER_TTL, profiles, resolve_displays
from serial.tools.list_ports import comports

from body.client import Body, BodyError, CanvasBusy, FTYPE_EVENT, PROBE_ID, crc16, open_body_serial, probe_receipt
from ee05_board import board_app as ee05_board_app
from lcd_display import LCDDisplay
from lcd_input import LCDInput
from body.ee05 import EE05RefreshPending, display_image
from io import BytesIO
from body.xiao_cam import JpegStream
from body.camera_app import COMMAND, control_camera_app, decode_reply, matching_reply
from camera import DirectPreviewAdapter, describe_jpeg
from capability_adapters import CapabilityAdapters
from control_api import OrganBusy
from mac_media import mac_media_adapters
from mac_speech import mac_speech_adapters, mac_tts_adapters
from mobile_media import MobileMediaAdapter
from organs import OrganStore
from organ_power import OrganPower
from user_profile import default_settings_path, initialize, saved_port, register_service
from topology import gateway_organs, physical_topology
from nerve_scan import scan_network
from yolo_organ import yolo_adapters

USB_BRIDGES = {(0x1A86, 0x55D3)}
BODY_HELLO = re.compile(rb"bo\x01" + bytes([FTYPE_EVENT]) + rb"\x12\x00\x01")
HAND_CONSOLE = re.compile(
    rb"(?:^|[\r\n])(?:BODY HAND boot \(soarm / Feetech STS3215, [0-9]+ baud\)|HAND: m=0x[0-9a-f]{2} pos)"
)
MODELS = {"xiao147": ("lcd147", "XIAO LCD147", "显示 · 触摸"),
          "xiaoee05": ("ee05", "EE05", "墨水屏显示"),
          "sticky97": ("sticky", "reTerminal Sticky", "墨水屏 · 触摸 · 按键 · 麦克风 · 环境与姿态")}


class Registry:
    def __init__(self, settings, usb_serial=None, trackpad_view=None):
        self.settings = settings
        self.power = OrganPower(settings)
        self.usb_serial = usb_serial
        self.trackpad_view = trackpad_view
        local_adapters = {**mac_media_adapters(), **mac_speech_adapters(settings), **mac_tts_adapters(settings),
                          **yolo_adapters(settings)}
        self.organs = OrganStore(settings.with_name(f"{settings.stem}-organs.json"))
        adapter_path = settings.with_name("adapter-sources.json")
        adapter_configs = json.loads(adapter_path.read_text()) if adapter_path.exists() else {}
        for organ_id, source in self.organs.cameras.items():
            if adapter_configs.get(organ_id, {}).get("device_hardware_id"):
                continue
            if source.get("direct_preview_url") and source.get("inference_model"):
                local_adapters[organ_id] = DirectPreviewAdapter(organ_id, source, self.organs.health)
        local_adapters.update({
            organ_id: MobileMediaAdapter(self.organs, organ_id)
            for organ_id, record in self.organs.records.items() if record["kind"] == "mobile"
        })
        self.adapters = CapabilityAdapters(settings.with_name("adapter-sources.json"), local_adapters)
        self.mcp_sessions = {}
        self.host_observations = {}
        self.relay_path = settings.with_name("relays.json")
        self.relays = json.loads(self.relay_path.read_text()) if self.relay_path.exists() else {}
        self.relay_errors = {}
        self.relay_scan_locks = {}
        self.relay_owners = {}
        self.relay_owner_checks = {}
        self.relay_usb_paths = {}
        self.ganglion_observations = {}
        self.serial_history = {}
        self.lock = Lock()
        self.network_scan_lock = Lock()
        self.camera_frames = {}
        self.camera_probes = {}
        self.camera_app_requests = {}
        self.camera_app_lock = Lock()
        self.display_frames = {}
        self.sticky_commands = {}
        self.lcd_inputs = {}
        self.lcd_tcp = {}
        self.frame_ready = Condition(self.lock)
        self.stop = Event()
        self.devices = {}
        self.usb_serial_conflicts = set()
        self.usb_setup_pauses = {}
        self.usb_open = set()
        self.usb_changed = Condition(self.lock)
        self.events = []
        self.sequence = 0
        self.roles = json.loads(settings.read_text()) if settings.exists() else {}

    def event(self, label, message, *, route=None):
        self.sequence += 1
        self.events.append({"id": self.sequence, "time": time.strftime("%H:%M:%S"),
                            "label": label, "message": message,
                            **({"route": route} if route else {})})
        del self.events[:-40]

    def update(self, path, token, **changes):
        with self.lock:
            entry = self.devices.get(path)
            if entry and entry[0] is token and any(entry[1].get(k) != v for k, v in changes.items()):
                if changes.get("state") == "ready":
                    self.organs.discover_usb(changes.get("kind"), entry[1]["identity"])
                entry[1].update(changes)
                self.event("USB", f"{entry[1]['name']} · {changes.get('detail', '')}")

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            self.mcp_sessions = {key: session for key, session in self.mcp_sessions.items()
                                 if now - session["seen"] < 3600}
            agents = []
            sessions = sorted((value for value in self.mcp_sessions.values() if not value.get("infrastructure")),
                              key=lambda value: value["seen"], reverse=True)
            open_names = {session["name"] for session in sessions if not session.get("closed")}
            closed_names = set()
            for session in sessions:
                name = session["name"]
                if session.get("closed"):
                    if name in open_names or name in closed_names:
                        continue
                    closed_names.add(name)
                    status = "closed"
                else:
                    status = "active" if now - session["seen"] < 120 else "idle"
                agents.append({"id": session["id"], "name": name, "status": status})
            devices = [{**device, "role": self.roles.get(device["identity"], "")}
                       for _, device in self.devices.values()]
            devices = self.organs.snapshot(devices)
            routes = resolve_displays(devices, self.relays, self.relay_owners, now)
            adapters = self.adapters.list()
            mac_camera = next((item for item in adapters if item["organ_id"] == "mac-camera"
                               and item.get("origin") == "host"), None)
            if mac_camera:
                for device in devices:
                    if device["identity"] != "organ:mac-camera":
                        continue
                    verification = mac_camera["verification"]
                    if verification != "configured":
                        device["state"] = "ready" if verification == "verified" else "offline"
                        device["detail"] = ("最近一次取图成功" if verification == "verified"
                                            else "取图未获验证")
            topology = physical_topology(self.organs, devices, self.host_observations,
                                         adapters, self.adapters.sources)
            if sys.platform == "darwin":
                topology["local_host"] = {"id": "spinal-cord", "name": platform.node() or "Mac",
                                          "os": "macOS", "architecture": platform.machine()}
            for target, config in self.relays.items():
                address = config.get("address", target)
                host = next((h for h in topology["hosts"] if h["address"] == address), None)
                if host is None:
                    host = {"id": f"host:{address}", "address": address, "name": target}
                    topology["hosts"].append(host)
                host.update(role="relay-brain", sshTarget=target, error=self.relay_errors.get(target))
                port = config.get("spinal_port")
                if type(port) is int and 0 < port <= 65535:
                    observation = self.relay_owner_checks.get(target)
                    host["display_owner_state"] = (
                        observation[0] if observation and now - observation[1] < OWNER_TTL else "unverified"
                    )
                if not any(link["to"] == host["id"] and link["protocol"] == "SSH"
                           for link in topology["links"]):
                    topology["links"].append({"from": "spinal-cord", "to": host["id"],
                                              "protocol": "SSH", "purpose": "discovery",
                                              "state": "unavailable" if host["error"] else "configured"})
            for identity, route in routes.items():
                target = route["ssh_target"]
                address = self.relays[target].get("address", target)
                owned_device = self.relay_owners[target][identity]["device"]
                endpoint = owned_device["path"]
                transport = owned_device["transport"]
                gateway, _, port = endpoint.rpartition(":")
                parent = f"host:{address}"
                # Replace the local projection of the relay-owned device connection.
                topology["links"] = [link for link in topology["links"]
                                     if link["to"] != identity and not (
                                         link["purpose"] == "gateway" and link.get("endpoint") == endpoint)]
                if transport == "TCP" and gateway and port.isdecimal() and gateway != address:
                    gateway_id = f"host:{gateway}"
                    node = next((host for host in topology["hosts"] if host["id"] == gateway_id), None)
                    if node is None:
                        node = {"id": gateway_id, "address": gateway, "name": gateway}
                        topology["hosts"].append(node)
                    node.setdefault("role", "ganglion")
                    topology["links"].append({"from": parent, "to": gateway_id, "protocol": "TCP",
                                              "purpose": "gateway", "state": "verified", "endpoint": endpoint})
                    parent = gateway_id
                topology["links"].append({"from": parent, "to": identity, "protocol": transport,
                                          "purpose": "device", "state": "verified", "endpoint": endpoint})
            gateways = gateway_organs(self.organs.records, topology)
            return {"organ_profiles": profiles(devices, adapters, gateways, routes),
                    "devices": devices, "events": list(self.events), "gateway_organs": gateways,
                    "topology": topology, "capability_organs": adapters, "organ_routes": list(routes.values()),
                    "agentActive": any(agent["status"] == "active" for agent in agents), "agents": agents}


    def scan_network(self):
        with self.network_scan_lock:
            return scan_network(self)

    def probe_usb_camera(self, path):
        challenge = bytes([PROBE_ID]) + token_bytes(16)
        future = Future()
        with self.lock:
            token, _ = self.devices.get(path, (None, {}))
            if not token or path in self.camera_probes:
                return False
            self.camera_probes[path] = (token, challenge, future)
        try:
            return future.result(timeout=5)
        except TimeoutError:
            return False
        finally:
            with self.lock:
                del self.camera_probes[path]

    def usb_camera_app(self, path, **arguments):
        def exchange(opcode, payload):
            future = Future()
            with self.lock:
                device = self.devices.get(path)
                if not device or device[1].get("kind") != "xiao-cam":
                    raise ValueError("USB 相机已断开")
                self.camera_app_requests[path] = (device[0], opcode, payload, future)
            try:
                return future.result(timeout=4)
            except TimeoutError:
                raise BodyError("XIAO Cam 板端未确认 App 操作") from None
            finally:
                with self.lock:
                    del self.camera_app_requests[path]

        with self.camera_app_lock:
            return control_camera_app(exchange, **arguments)

    def capture_usb_camera(self, identity):
        start = time.monotonic()
        with self.frame_ready:
            def latest():
                for path, (_, device) in self.devices.items():
                    frame = self.camera_frames.get(path)
                    if (device["identity"] == identity and device.get("kind") == "xiao-cam"
                            and device["state"] == "ready" and frame and frame[0] > start):
                        return frame[1]
                return None

            frame = self.frame_ready.wait_for(latest, timeout=8)
        if not frame:
            raise TimeoutError("USB 相机没有返回新帧")
        return describe_jpeg(frame)

    def local_display_path(self, identity, kind):
        return next((path for path, (_, device) in self.devices.items()
                     if device["identity"] == identity and device.get("kind") == kind
                     and device["state"] == "ready"), None)

    def lcd_path(self, organ_id, record):
        identity = record.get("usb_identity")
        local = self.local_display_path(identity, "lcd147") if identity else None
        if local in self.lcd_inputs:
            return local
        endpoint = record["endpoint"]
        path = (organ_id, endpoint)
        return path if endpoint and path in self.lcd_inputs else None

    def lcd_input(self, organ_id):
        with self.lock:
            _, record = self.organs.resolve("lcd147", organ_id)
            player = self.lcd_inputs.get(self.lcd_path(organ_id, record))
            if player is None:
                raise ValueError("LCD147 未连接")
            return player

    def _queue_display(self, path, token, image, refresh_mode="full"):
        if path in self.display_frames:
            raise ValueError("显示器正在等待显示")
        future = Future()
        self.display_frames[path] = (token, future, image, refresh_mode)
        return future

    def display_lcd(self, organ_id, image):
        with self.lock:
            _, record = self.organs.resolve("lcd147", organ_id)
            path = self.lcd_path(organ_id, record)
            if path is None:
                raise ValueError("LCD147 尚未连接")
            player = self.lcd_inputs.get(path)
            if player and player.board_active():
                raise OrganBusy("板载应用占用 LCD147")
            if player and player.trackpad_active():
                raise ValueError("LCD147 正在显示触摸鼠标界面")
            identity = record.get("usb_identity")
            if isinstance(path, str):
                token = None
            else:
                future = self._queue_display(path, self.lcd_tcp[path], image)
                token = self.lcd_tcp[path]
        if token is None:
            return self.display_usb(identity, "lcd147", image)
        return self._await_display(path, future, "lcd147")

    def display_usb(self, identity, kind, image, *, refresh_mode="full"):
        with self.lock:
            path = self.local_display_path(identity, kind)
            if path is None:
                raise ValueError("显示器尚未通过本机 USB 握手")
            player = self.lcd_inputs.get(path)
            if player and player.board_active():
                raise OrganBusy("板载应用占用 LCD147")
            if player and player.trackpad_active():
                raise ValueError("LCD147 正在显示触摸鼠标界面")
            future = self._queue_display(path, self.devices[path][0], image, refresh_mode)
        return self._await_display(path, future, kind)

    def ee05_usb_status(self, identity):
        with self.lock:
            path = self.local_display_path(identity, "ee05")
            if path is None:
                raise ValueError("EE05 尚未通过本机 USB 握手")
            # A status request shares the display queue and its serial owner.
            future = self._queue_display(path, self.devices[path][0], None)
        return self._await_display(path, future, "ee05", timeout=5)

    def ee05_usb_app(self, identity, request):
        """Serialize App management with frame transfers on the existing reader."""
        with self.lock:
            path = self.local_display_path(identity, "ee05")
            if path is None:
                raise ValueError("EE05 的 USB 连接已变化，请重新核对")
            future = self._queue_display(path, self.devices[path][0], request, "board_app")
        timeout = 115 if request and request.get("operation") == "ink_authorize" else 55
        return self._await_display(path, future, "ee05", timeout=timeout if request else 5)

    def _await_display(self, path, future, kind, timeout=None):
        try:
            return future.result(timeout=timeout if timeout is not None else (8 if kind == "lcd147" else 65))
        finally:
            future.cancel()
            with self.lock:
                pending = self.display_frames.get(path)
                if pending and pending[1] is future:
                    del self.display_frames[path]

    def pause_usb_for_setup(self, path, expected_setup_id=None):
        with self.usb_changed:
            entry = self.devices.get(path)
            if not entry:
                raise ValueError("这个端口未出现在本机自动发现列表")
            _, device = entry
            if expected_setup_id is not None and device.get("setup_id") != expected_setup_id:
                raise ValueError("这个 USB 连接已变化，请重新选择设备")
            if device.get("usb_serial_conflict"):
                raise ValueError("多台 USB 设备报告相同序列号。只保留目标设备，再重新选择。")
            identity = device.get("identity")
            if (device.get("kind") or device["state"] != "detected"
                    or (identity and any(record.get("usb_identity") == identity
                                         for record in self.organs.records.values()))
                    or path in self.camera_probes or path in self.camera_app_requests
                    or path in self.display_frames):
                raise ValueError("此端口已有设备或任务，请使用对应设备的维护流程")
            self.usb_setup_pauses[path] = time.monotonic() + 2700
            self.devices.pop(path)
            self.usb_changed.notify_all()
            def scanner_closed():
                return all(open_path != path for open_path, _ in self.usb_open)
            if not self.usb_changed.wait_for(scanner_closed, timeout=4):
                self.usb_setup_pauses.pop(path, None)
                raise ValueError("扫描器尚未关闭串口，已恢复自动发现")
        return {"port": path, "state": "scanner_released", "usb_identity": identity}

    def resume_usb_after_setup(self, path):
        with self.lock:
            self.usb_setup_pauses.pop(path, None)
        return {"port": path, "state": "scanning"}

    def usb_identity_present(self, identity):
        """Check presence, including ambiguous serials, while holding the registry lock."""
        return identity in self.usb_serial_conflicts or any(
            device.get("identity") == identity for _, device in self.devices.values()
        )

    def scan(self, pool):
        while not self.stop.is_set():
            ports = {}
            for port in comports():
                if self.usb_serial and port.serial_number != self.usb_serial:
                    continue
                if port.vid not in (0x303A, 0x2886) and (port.vid, port.pid) not in USB_BRIDGES:
                    continue
                callout = port.device.replace("/dev/tty.", "/dev/cu.", 1)
                ports[callout if Path(callout).exists() else port.device] = port
            counts = {}
            for p in ports.values():
                if p.serial_number:
                    counts[p.serial_number] = counts.get(p.serial_number, 0) + 1
            with self.lock:
                self.usb_serial_conflicts = {f"usb:{serial}" for serial, count in counts.items() if count > 1}
                now = time.monotonic()
                self.usb_setup_pauses = {path: deadline for path, deadline in self.usb_setup_pauses.items()
                                         if deadline > now}
                records = list(self.organs.records.items())
                ports = {path: port for path, port in ports.items()
                         if path not in self.usb_setup_pauses}
                endpoints = {(key, record["endpoint"]) for key, record in records
                             if record["kind"] == "lcd147" and record["endpoint"]}
                for route in self.lcd_tcp.keys() - endpoints:
                    self.lcd_tcp.pop(route)
                    self.lcd_inputs.pop(route, None)
                for route in endpoints - self.lcd_tcp.keys():
                    token = self.lcd_tcp[route] = object()
                    pool.submit(self.monitor_lcd_tcp, route, token)
                for path in self.devices.keys() - ports.keys():
                    _, removed = self.devices.pop(path)
                    self.camera_frames.pop(path, None)
                    self.lcd_inputs.pop(path, None)
                    self.event("USB", f"{removed['name']} · 已断开")
                for path, p in ports.items():
                    conflict = counts.get(p.serial_number, 0) > 1
                    identity = f"usb:{p.serial_number}" if p.serial_number and not conflict else None
                    previous = self.devices.get(path)
                    if (previous and previous[1]["identity"] == identity
                            and previous[1].get("usb_serial_conflict", False) == conflict):
                        continue
                    token = object()
                    self.camera_frames.pop(path, None)
                    self.lcd_inputs.pop(path, None)
                    bridge = (p.vid, p.pid) in USB_BRIDGES
                    self.devices[path] = (token, {"identity": identity, "path": path,
                        "setup_id": token_bytes(16).hex(),
                        "usb_serial_conflict": conflict,
                        "name": "USB 串口桥" if bridge else (p.product or "USB 设备"),
                        "state": "detected",
                        "detail": "待确认板型" if bridge else "等待固件识别",
                        "capabilities": ""})
                    self.event("USB", f"发现设备 · {Path(path).name}")
                    pool.submit(self.monitor, path, token, 115200 if bridge else 2000000)
            self.stop.wait(1)

    def monitor_lcd_tcp(self, route, token):
        organ_id, endpoint = route
        host, port = endpoint.rsplit(":", 1)
        while not self.stop.is_set():
            with self.lock:
                if self.lcd_tcp.get(route) is not token:
                    return
            if self.power.blocked(organ_id):
                self.stop.wait(5)
                continue
            body = Body()
            player = None
            try:
                model, _, width, height, _ = body.connect(host, int(port), timeout=1, relay_greeting=False)
                if (model.rstrip("\0"), width, height) != ("xiao147", 320, 172):
                    raise BodyError("TCP 端点不是 LCD147")
                body.audio_ctrl(False)
                player = LCDInput(self.trackpad_view)
                with self.lock:
                    if self.lcd_tcp.get(route) is not token:
                        return
                    self.lcd_inputs[route] = player
                    self.organs.health[organ_id] = True
                    self.event("TCP", f"{organ_id} · LCD147 已连接")
                self.serve_lcd(route, token, body, player, tcp=True)
            except (OSError, BodyError):
                pass
            finally:
                if player is not None:
                    player.disconnect()
                body.close()
                with self.lock:
                    if self.lcd_tcp.get(route) is token:
                        self.lcd_inputs.pop(route, None)
                        self.organs.health[organ_id] = False
            self.stop.wait(.4)

    def sticky_request(self, organ_id, action, expected=None, package=None, manifest=None):
        future = Future()
        with self.lock:
            record = self.organs.records.get(organ_id, {})
            path = self.local_display_path(record.get("usb_identity"), "sticky")
            if path is None or path not in self.sticky_commands:
                raise ValueError("Sticky 的 USB 会话未连接")
            if self.sticky_commands[path] is not None:
                raise ValueError("Sticky 正在处理上一条指令")
            request = (future, action, expected, package, manifest)
            self.sticky_commands[path] = request
        try:
            return future.result(timeout=45 if action == "install" else 12)
        finally:
            with self.lock:
                if self.sticky_commands.get(path) is request:
                    self.sticky_commands[path] = None

    def serve_sticky(self, path, token, body):
        with self.lock:
            self.sticky_commands[path] = None
        try:
            while not self.stop.is_set():
                with self.lock:
                    if self.devices.get(path, (None,))[0] is not token:
                        return
                    request = self.sticky_commands[path]
                if request and not request[0].done():
                    future, action, expected, package, manifest = request
                    try:
                        if action == "probe":
                            result = body.probe_info()
                        elif action == "hardware":
                            result = body.sticky_status()
                        elif action == "peripheral":
                            result = body.sticky_command(package[0], package[1:])
                        elif action == "install":
                            result = body.install_board_app(package, expected, app=48, manifest=manifest)
                        else:
                            result = body.board_app(action, expected=expected, app=48,
                                                    timeout=2, data=package or b"")
                        future.set_result(result if result is not None else {"result": "unsupported"})
                    except (BodyError, OSError, ValueError) as error:
                        future.set_exception(error)
                try:
                    body._pump(.10)
                    body._touches.clear()
                    body._buttons.clear()
                except BodyError as error:
                    if str(error) != "recv timeout":
                        raise
        finally:
            with self.lock:
                request = self.sticky_commands.pop(path, None)
                if request and not request[0].done():
                    request[0].set_exception(BodyError("Sticky 已断开"))

    def serve_lcd(self, path, token, body, player, tcp=False):
        lcd = LCDDisplay(body, on_input=lambda: player.service(body))
        trackpad_visible = False
        last = time.monotonic()
        next_app_poll = 0
        supports_board_app = False
        while not self.stop.is_set():
            command = player.take_board_command()
            if command or time.monotonic() >= next_app_poll:
                future, operation, expected, app, package, manifest = command or (None, "status", None, 0, None, None)
                try:
                    state = None
                    if future is None or future.set_running_or_notify_cancel():
                        if operation == "probe":
                            receipt = body.probe_info()
                            if receipt["acknowledged"]:
                                last = time.monotonic()
                            future.set_result(receipt)
                            continue
                        if operation == "install":
                            state = body.install_board_app(package, expected, app, manifest)
                        else:
                            state = body.board_app(operation, expected=expected, app=app,
                                                   timeout=2 if command else .15, data=package or b"")
                    if state and "active" in state and player.update_board_state(state):
                        lcd.previous = None
                        body._audios.clear()
                        body._touches.clear()
                    if future and future.running():
                        future.set_result(state or {"result": "unsupported"})
                except (BodyError, OSError, ValueError) as error:
                    if future and future.running():
                        future.set_exception(error)
                    raise
                if state is not None:
                    last = time.monotonic()
                    supports_board_app = True
                next_app_poll = time.monotonic() + (.5 if supports_board_app else 60)
            with self.lock:
                current = (self.lcd_tcp.get(path) if tcp else self.devices.get(path, (None,))[0])
                if current is not token:
                    return
                pending = self.display_frames.pop(path, None)
            if pending and pending[0] is token and pending[1].set_running_or_notify_cancel():
                _, future, pixels, _ = pending
                if player.board_active():
                    future.set_exception(OrganBusy("板载应用占用 LCD147"))
                    continue
                if player.trackpad_active():
                    future.set_exception(ValueError("LCD147 正在显示触摸鼠标界面"))
                    continue
                try:
                    draw_started = time.monotonic()
                    lcd.draw(pixels)
                    player.record_display(time.monotonic() - draw_started)
                    player.service(body)
                    if trackpad_visible:
                        with self.lock:
                            self.event("LCD", "触摸鼠标已交还画面")
                        trackpad_visible = False
                except CanvasBusy:
                    future.set_exception(OrganBusy("板载应用占用 LCD147"))
                    next_app_poll = 0
                    continue
                except (BodyError, OSError, ValueError) as error:
                    future.set_exception(ValueError(f"设备未确认显示：{error}"))
                    raise BodyError(str(error)) from error
                future.set_result({"display": "acknowledged"})
                last = time.monotonic()
            player.service(body)
            try:
                body._pump(.02 if pending else .045)
            except BodyError as error:
                if str(error) != "recv timeout":
                    raise
            else:
                last = time.monotonic()
            player.service(body)
            trackpad = player.trackpad_frame()
            if trackpad is not None:
                draw_started = time.monotonic()
                try:
                    lcd.draw(trackpad)
                except CanvasBusy:
                    next_app_poll = 0
                    continue
                player.record_display(time.monotonic() - draw_started)
                if not trackpad_visible:
                    with self.lock:
                        self.event("LCD", "触摸鼠标画面已获 LCD147 回执")
                    trackpad_visible = True
                last = time.monotonic()
            body._imus.clear()
            body._sounds.clear()
            body.drain_buttons()
            # A relay socket can stay established after the board loses power.
            # Use the existing app-status poll as a heartbeat on compatible TCP firmware.
            if (not tcp or supports_board_app) and time.monotonic() - last > 8:
                raise BodyError("LCD147 没有返回板端响应")

    def monitor(self, path, token, baud=2000000):
        dialin = path.replace("/dev/cu.", "/dev/tty.", 1)
        while True:
            with self.lock:
                if self.devices.get(path, (None,))[0] is not token:
                    return
            try:
                paths = [p for p in {path, dialin} if Path(p).exists()]
                if not paths:
                    return
                check = subprocess.run(["lsof", "-t", *paths], capture_output=True, timeout=2)
                if check.stdout.strip():
                    self.update(path, token, state="busy", detail="串口被其他进程占用")
                else:
                    with self.usb_changed:
                        if self.devices.get(path, (None,))[0] is not token:
                            return
                        self.usb_open.add((path, token))
                    try:
                        with open_body_serial(path, baud, timeout=0.2, write_timeout=0.5) as conn:
                            self.read_device(path, token, conn)
                    finally:
                        with self.usb_changed:
                            self.usb_open.discard((path, token))
                            self.usb_changed.notify_all()
            except (OSError, BodyError, subprocess.TimeoutExpired):
                self.update(path, token, state="detected", detail="等待重新连接")
            self.stop.wait(2)

    def read_device(self, path, token, conn):
        try:
            self.read_device_frames(path, token, conn)
        finally:
            with self.lock:
                if self.devices.get(path, (None,))[0] is token:
                    self.lcd_inputs.pop(path, None)

    def read_device_frames(self, path, token, conn):
        buffer = bytearray()
        sent_probe = None
        sent_app = None

        def acknowledge_camera(ack):
            nonlocal kind, last
            if sent_probe:
                challenge, future = sent_probe
                receipt = probe_receipt(challenge, bytes.fromhex(ack.decode("ascii")))
                if receipt["acknowledged"] and not future.done():
                    kind = "camera"
                    last = time.monotonic()
                    self.update(path, token, kind="xiao-cam", name="XIAO Cam",
                                capabilities="JPEG 采集", state="ready", detail="硬件可用")
                    future.set_result(receipt)

        def acknowledge_app(reply):
            if sent_app:
                _, opcode, payload, future = sent_app
                if not future.done() and matching_reply(reply, opcode, payload):
                    future.set_result(decode_reply(reply))

        camera = JpegStream(on_ack=acknowledge_camera, on_app_reply=acknowledge_app)
        last = time.monotonic()
        kind = None
        body = None
        while True:
            with self.lock:
                if self.devices.get(path, (None,))[0] is not token:
                    return
                probe = self.camera_probes.get(path)
                app_request = self.camera_app_requests.get(path)
                pending = self.display_frames.get(path)
                if pending and pending[0] is token and (body and body.caps[0] == "xiaoee05"):
                    del self.display_frames[path]
                else:
                    pending = None
            if pending and pending[1].set_running_or_notify_cancel():
                _, future, image, refresh_mode = pending
                try:
                    if refresh_mode == "board_app":
                        # A null request reads signed-install compatibility data.
                        result = body.probe_info(timeout=3) if image is None else ee05_board_app(body, image)
                    elif image is None:
                        result = body.ee05_status()
                    else:
                        result = display_image(body, BytesIO(image), refresh_mode=refresh_mode)
                except EE05RefreshPending as error:
                    result = error.receipt()
                except (BodyError, OSError, ValueError) as error:
                    if refresh_mode == "board_app" and isinstance(error, ValueError):
                        future.set_exception(error)
                        continue
                    message = ("板端未确认 App 请求" if refresh_mode == "board_app"
                               else "未能读取设备状态" if image is None else "设备未确认显示")
                    future.set_exception(ValueError(f"{message}：{error}"))
                    raise BodyError(str(error)) from error
                future.set_result(result)
                last = time.monotonic()
            if kind != "body" and probe and probe[0] is token and sent_probe != probe[1:]:
                sent_probe = probe[1:]
                conn.write(b"\nOTA " + sent_probe[0].hex().encode("ascii") + b"\n")
            if kind == "camera" and app_request and app_request[0] is token and sent_app is not app_request:
                sent_app = app_request
                _, opcode, payload, _ = sent_app
                conn.write(b"\nOTA " + (bytes([COMMAND, opcode]) + payload).hex().encode("ascii") + b"\n")
            waiting_for_ack = ((probe and probe[0] is token and not probe[2].done()) or
                               (app_request and app_request[0] is token and not app_request[3].done()))
            chunk = conn.read(16_384 if waiting_for_ack else conn.in_waiting or 1)
            buffer.extend(chunk)
            consumed = 0
            if kind is None and HAND_CONSOLE.search(buffer):
                kind = "hand-console"
                self.update(path, token, kind="xiao-hand", name="XIAO Hand", state="detected",
                            detail="已读取原型固件日志，尚未登记为器官")
            for match in BODY_HELLO.finditer(buffer):
                frame = buffer[match.start():match.start() + 26]
                if len(frame) != 26 or crc16(frame[:-2]) != int.from_bytes(frame[-2:], "little"):
                    continue
                model = frame[7:15].rstrip(b"\0").decode("ascii", "replace")
                if model not in MODELS and "ee05" not in model.lower():
                    continue
                device_kind, name, caps = MODELS.get(model, MODELS["xiaoee05"])
                firmware, width, height = struct.unpack_from("<IHH", frame, 15)
                if device_kind in ("lcd147", "ee05", "sticky") and body is None:
                    body = Body()
                    body.sock = conn
                    body.caps = (model, firmware, width, height, frame[23])
                self.update(path, token, kind=device_kind, name=name, capabilities=f"{caps} · {width}×{height}",
                            state="ready", detail="硬件可用")
                if device_kind == "sticky" and (width, height) == (800, 480):
                    conn.timeout = .05
                    self.serve_sticky(path, token, body)
                    return
                if device_kind == "lcd147" and (width, height) == (320, 172):
                    player = LCDInput(self.trackpad_view)
                    with self.lock:
                        if self.devices.get(path, (None,))[0] is not token:
                            return
                        self.lcd_inputs[path] = player
                    conn.timeout = .015
                    try:
                        self.serve_lcd(path, token, body, player)
                    finally:
                        player.disconnect()
                    return
                last = time.monotonic()
                kind = "body"
                consumed = match.start() + len(frame)
            if kind != "body":
                for frame in camera.feed(chunk):
                    self.update(path, token, kind="xiao-cam", name="XIAO Cam",
                                capabilities="JPEG 采集", state="ready", detail="硬件可用")
                    last = time.monotonic()
                    kind = "camera"
                    with self.frame_ready:
                        if self.devices.get(path, (None,))[0] is token:
                            self.camera_frames[path] = (last, frame)
                            self.frame_ready.notify_all()
            del buffer[:max(consumed, len(buffer) - 128)]
            if kind != "hand-console" and time.monotonic() - last > 8:
                self.update(path, token, state="detected",
                            detail="等待固件响应" if kind else "尚未识别固件")


def main(*, on_ready=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", "--mcp-port", dest="port", type=int)
    parser.add_argument("--no-mcp", action="store_true")
    parser.add_argument("--no-device-workers", action="store_true",
                        help="serve the MCP interface without scanning or connecting to devices")
    parser.add_argument("--listen-fd", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--usb-serial", help="scan only the device with this USB serial number")
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--history-db", type=Path)
    parser.add_argument("--history-allow", action="append", default=[], metavar="ORGAN:SIGNAL")
    parser.add_argument("--history-seconds", type=int, default=86400)
    parser.add_argument("--history-max-bytes", type=int, default=512 * 1024 * 1024)
    args = parser.parse_args()
    args.settings = args.settings or default_settings_path()
    initialize(args.settings)
    if args.port is None:
        args.port = saved_port(args.settings)
    if not 1 <= args.port <= 65535:
        parser.error("Port must be in 1..65535")
    history = None
    if args.history_allow and args.history_db is None:
        args.history_db = args.settings.parent / "history" / "samples.sqlite"
    if args.history_db:
        allowed = {tuple(item.rsplit(":", 1)) for item in args.history_allow}
        if (not allowed or any(len(item) != 2 or not item[0] or item[1] not in ("jpeg", "imu")
                               for item in allowed)
                or min(args.history_seconds, args.history_max_bytes) <= 0):
            parser.error("SQLite 需要有效的 --history-allow ORGAN:SIGNAL 与正数容量、保留时间")
        from history_sqlite import SQLiteHistory
        history = SQLiteHistory(args.history_db, allowed, args.history_seconds, args.history_max_bytes)
    import uvicorn
    from mcp_bus import create_app

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from apps.pet.web import mount_pet
    from apps.lcd_pointer_view import LCDTrackpad

    registry = Registry(args.settings, usb_serial=args.usb_serial, trackpad_view=LCDTrackpad)
    pool = None
    if not args.no_device_workers:
        pool = ThreadPoolExecutor(max_workers=8)
        scanner = Thread(target=registry.scan, args=(pool,), daemon=True)
        scanner.start()
        Thread(target=registry.organs.check, args=(registry,), daemon=True).start()
        Thread(target=registry.adapters.check, args=(registry,), daemon=True).start()
        for target in list(registry.relays):
            Thread(target=relay.watch, args=(registry, target), daemon=True).start()
    try:
        app = create_app(registry, args.port, enable_mcp=not args.no_mcp, history=history,
                         configure_app=mount_pet)
        config = uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning")
        class ProfileServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started and not args.no_mcp and args.listen_fd is None:
                    register_service(args.settings, args.port)
                if self.started and on_ready is not None:
                    on_ready()

        server = ProfileServer(config)
        if args.listen_fd is None:
            server.run()
        else:
            import socket
            with socket.socket(fileno=args.listen_fd) as listener:
                server.run(sockets=[listener])
    finally:
        registry.stop.set()
        if pool is not None:
            scanner.join()
            with registry.lock:
                registry.devices.clear()
            pool.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    main()
