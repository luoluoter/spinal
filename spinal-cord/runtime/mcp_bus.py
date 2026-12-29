"""Loopback MCP endpoint for agent-driven organ registration."""
import asyncio
import base64
from concurrent.futures import Future
from functools import partial, wraps
from threading import Lock
from hashlib import sha256
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
from ipaddress import IPv4Address
from pathlib import Path
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time
from uuid import uuid4
from typing import Any, Literal
from urllib.error import HTTPError

from app_projects import list_projects
from profile_memory import register_memory
from profile_storage import overview
from app_library import AppLibrary, publisher_fingerprint, same_review, trust_fields
from organ_contract import execution_receipt
from app_release_sources import list_releases
from workflow_apps import WorkflowApps
from body.client import BodyError, LCD147_SD_READ_MAX
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, HTMLResponse, JSONResponse

from lcd_display import decode_lcd_png
from lcd_stream import mount_lcd_stream
from hippocampus import Hippocampus
from signal_subscriptions import BindingChanged, register_subscriptions
from preview_control import control_preview, remote_json
from mac_lens import MacLens
from mac_lens_pairing import LCD_IP, PREFIX as MAC_LENS_QR_PREFIX, join_camera_hotspot, parse_lens_qr
from camera_apps import CameraApp
from device_onboarding import DeviceOnboarding, decode_qr, join_lcd147, render_qr, stage_lcd147
from control_api import OrganBusy, OrganCoordinator, command_handler
from camera import capture, capture_gateway, describe_jpeg
from camera_gateway import preview_inference, read_preview
from mac_media import built_in_camera, mac_camera_frame
from gateway_client import request
from capability_adapters import CLOUD_AUTHORIZATION_REQUIRED, CapabilityAdapters, CapabilityError, ORGAN_ID
from jsonschema.exceptions import SchemaError
from mobile_media import MobileMediaAdapter
from ota_receipts import read_receipt
from organs import GATEWAY_LABEL, capture_tcp, write_private_json
from user_profile import profile_id
from nerve_scan import local_usb_setup


class SessionActivity:
    def __init__(self, app, registry, on_shutdown=None):
        self.app = app
        self.registry = registry
        self.on_shutdown = on_shutdown

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            try:
                await self.app(scope, receive, send)
            finally:
                if scope["type"] == "lifespan" and self.on_shutdown:
                    self.on_shutdown()
            return

        headers = dict(scope.get("headers", []))
        existing = headers.get(b"mcp-session-id")
        initialize = bytearray()

        async def receive_initialize():
            message = await receive()
            if len(initialize) <= 16_384:
                initialize.extend(message.get("body", b"")[:16_385 - len(initialize)])
            return message

        async def track(message):
            if scope["path"] == "/mcp" and message["type"] == "http.response.start":
                if 200 <= message["status"] < 300:
                    session = dict(message.get("headers", [])).get(b"mcp-session-id")
                    if session and not existing:
                        try:
                            info = json.loads(initialize)["params"]["clientInfo"]
                            name = info.get("name", "MCP 客户端")
                        except (ValueError, KeyError, TypeError, AttributeError):
                            name = "MCP 客户端"
                        if headers.get(b"x-spinal-client"):
                            name = headers[b"x-spinal-client"].decode("utf-8", "replace")
                        name = "".join(ch for ch in str(name) if ch.isprintable()).strip()[:48]
                    with self.registry.lock:
                        if scope["method"] == "DELETE":
                            if existing in self.registry.mcp_sessions:
                                entry = self.registry.mcp_sessions[existing]
                                entry.update(closed=True, seen=time.monotonic())
                                self.registry.event("MCP", f"{entry['name']} · 会话已关闭")
                        elif session and not existing:
                            name = name or "MCP 客户端"
                            self.registry.mcp_sessions[session] = {
                                "id": uuid4().hex, "name": name, "seen": time.monotonic(),
                                "infrastructure": headers.get(b"x-spinal-client-role") == b"infrastructure",
                            }
                            self.registry.event("MCP", f"{name} · 会话已连接")
                        elif existing in self.registry.mcp_sessions:
                            self.registry.mcp_sessions[existing]["seen"] = time.monotonic()
            await send(message)

        incoming = receive_initialize if not existing and scope["method"] == "POST" else receive
        await self.app(scope, incoming, track)


def create_app(registry, port, *, enable_mcp=True, history=None, configure_app=None):
    server = None
    if enable_mcp:
        from mcp.server.fastmcp import FastMCP
        from mcp.server.fastmcp.utilities.types import Image
        from mcp.types import ToolAnnotations

        read_only_annotations = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
        server = FastMCP("Spinal Cord", host="127.0.0.1", port=port, json_response=True)

    def mcp_only(operation):
        if server:
            server.tool()(operation)
        return operation

    def mcp_read_only(operation):
        if server:
            server.tool(annotations=read_only_annotations)(operation)
        return operation

    history = history or Hippocampus()
    commands = {}
    coordinator = OrganCoordinator()
    in_flight = {}
    flight_lock = Lock()

    def expose(*, exclusive_kind=None, threaded=False, read_only=False):
        def register(operation):
            if exclusive_kind:
                def resolve(organ_id):
                    if organ_id is not None:
                        return organ_id
                    with registry.lock:
                        return registry.organs.resolve(exclusive_kind, None)[0]

                operation = coordinator.exclusive(operation, resolve)
            commands[operation.__name__] = operation
            if server:
                if operation.__name__ == "camera_snapshot":
                    @server.tool(name="camera_snapshot", description=operation.__doc__)
                    def snapshot_image(organ_id: str | None = None, max_age_ms: int = 0,
                                       run_id: str | None = None, attempt_id: str | None = None) -> Image:
                        return Image(data=operation(organ_id, max_age_ms, run_id, attempt_id), format="jpeg")
                elif threaded:
                    @wraps(operation)
                    async def threaded_operation(*args, **kwargs):
                        return await run_in_threadpool(operation, *args, **kwargs)

                    server.tool(annotations=read_only_annotations if read_only else None)(threaded_operation)
                else:
                    server.tool(annotations=read_only_annotations if read_only else None)(operation)
            return operation
        return register

    @expose()
    def spinal_protocol_info() -> dict:
        """Report the device protocol version expected by this Spinal Cord MCP runtime."""
        from body.client import SPINAL_PROTOCOL_VERSION

        return {"spinal_protocol_version": SPINAL_PROTOCOL_VERSION}

    try:
        active_profile_id = profile_id(registry.settings)
    except FileNotFoundError:
        # Offline compatibility probes must not initialize or modify a profile.
        active_profile_id = None

    @expose(read_only=True)
    def hippocampus_status() -> dict:
        """Check the active profile before using this MCP. Returns no paths, credentials or device IDs."""
        return {"profile_id": active_profile_id, "mcp_enabled": enable_mcp,
                "port": port, "history_mode": history.usage()["mode"]}

    register_memory(mcp_only, registry.settings, mcp_read_only)

    @mcp_read_only
    async def hippocampus_overview() -> dict:
        """Aggregate storage, memory, signal retention and local backups. No filenames, credentials or note contents."""
        return await run_in_threadpool(overview, registry.settings, history)

    @expose(read_only=True)
    def list_organs() -> dict:
        """List organ_profiles by ID, plus raw devices, gateways and links. Check each connection separately."""
        return registry.snapshot()

    @expose()
    def bind_gateway(organ_id: str, host_id: str | None) -> dict:
        """Bind a user-selected topology host as a gateway organ. Pass null to release that role."""
        host = None
        if host_id is not None:
            hosts = registry.snapshot()["topology"]["hosts"]
            host = next((item for item in hosts if item["id"] == host_id), None)
            if host is None:
                raise ValueError(f"{GATEWAY_LABEL}必须绑定到 list_organs 中已发现的主机")
        with registry.lock:
            if registry.adapters.list(organ_id):
                raise ValueError("该器官 ID 已被能力适配器使用")
            if registry.organs.bind_gateway(organ_id, host):
                action = "已绑定" if host else "已解除"
                registry.event("MCP", f"{action}{GATEWAY_LABEL} · {organ_id}")
        return registry.snapshot()

    commands["scan_nervous_system"] = registry.scan_network

    @mcp_only
    async def scan_nervous_system() -> dict[str, Any]:
        """Refresh provisioned pathways and return all known organs, including offline ones."""
        return await run_in_threadpool(registry.scan_network)

    @mcp_read_only
    async def list_usb_setup_candidates() -> dict[str, Any]:
        """Inspect recent local USB discovery for setup or rebinding, without probing remote hosts."""
        return await run_in_threadpool(local_usb_setup, registry)

    first_install_dir = registry.settings.with_name("first-install")
    first_install_key = first_install_dir / "release-public.pem"
    first_install_cli = Path(__file__).resolve().parents[2] / "port" / "esp32" / "bootstrap.py"
    first_install_jobs = {}
    first_install_tasks = set()

    def first_install_writer_status():
        try:
            esptool_version = version("esptool")
        except PackageNotFoundError:
            return "esptool_missing"
        if not esptool_version.startswith("5.6."):
            return "esptool_incompatible"
        port_checker = shutil.which("lsof")
        if not port_checker:
            return "port_check_unavailable"
        try:
            if subprocess.call([port_checker, "-v"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=2) != 0:
                return "port_check_unavailable"
        except (OSError, subprocess.TimeoutExpired):
            return "port_check_unavailable"
        return "ready"

    async def run_first_install(board, command, options, timeout):
        if not first_install_cli.is_file():
            return {"board": board, "status": "verifier_unavailable"}
        try:
            result = await run_in_threadpool(
                subprocess.run, [sys.executable, str(first_install_cli), command, board,
                                 str(first_install_dir / board),
                                 "--verify-with", str(first_install_key), *options],
                capture_output=True, timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {"board": board, "status": "verification_unavailable"}
        if result.returncode:
            return {"board": board, "status": "verification_failed"}
        manifest = json.loads(result.stdout)
        writer_status = await run_in_threadpool(first_install_writer_status)
        return {"board": board, "status": "package_verified", "write_plan": manifest,
                "writer_status": writer_status, "manifest_sha256": sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()}

    @mcp_only
    async def list_board_firmware_releases() -> dict:
        """List verified board firmware releases. Board identity and OTA slot compatibility are checked separately."""
        def list_releases():
            config = registry.settings.with_name("firmware.json")
            tool = Path(__file__).resolve().parents[2] / "port" / "esp32" / "upgrade.py"
            if not config.is_file() or not tool.is_file():
                return {"status": "source_unavailable", "releases": []}
            try:
                result = subprocess.run([sys.executable, str(tool), "--config", str(config), "--list-releases"],
                                        capture_output=True, check=True, timeout=40)
                return {"status": "catalog_verified", **json.loads(result.stdout)}
            except (OSError, ValueError, subprocess.SubprocessError):
                return {"status": "verification_unavailable", "releases": []}
        return await run_in_threadpool(list_releases)

    @mcp_only
    async def get_cloud_ota_receipt(device: str, expected_build: str = "", since: int = 0) -> dict:
        """Read the last OTA report for a device in this profile, without contacting it.
        For an upgrade, pass the target ESP app build ID and start time in Unix seconds.
        Only a matching boot/wake report confirms the build. History is not online status.
        """
        return await run_in_threadpool(read_receipt, registry.settings, device, expected_build, since)

    @mcp_only
    async def check_board_firmware_update(device: str) -> dict:
        """Check a device named in this profile's firmware settings. Reads board status and verifies the image without writing firmware."""
        if not device or len(device) > 120 or not device.isprintable():
            raise ValueError("请提供固件设置中登记的设备名称")

        def check():
            config = registry.settings.with_name("firmware.json")
            tool = Path(__file__).resolve().parents[2] / "port" / "esp32" / "upgrade.py"
            if not config.is_file() or not tool.is_file():
                return {"status": "source_unavailable"}
            try:
                result = subprocess.run([sys.executable, str(tool), "--config", str(config),
                                         "--check-json", "--", device],
                                        capture_output=True, timeout=60)
                return json.loads(result.stdout)
            except (OSError, ValueError, subprocess.SubprocessError):
                return {"status": "verification_unavailable"}
        return await run_in_threadpool(check)

    @mcp_only
    async def check_first_install(board: Literal["cam", "lcd147", "ee05", "hand"]) -> dict:
        """Verify the local first-install package for a board model the user confirmed.

        Reports package readiness. Use device scanning for connected organs.
        """
        if not (first_install_dir / board).is_dir():
            return {"board": board, "status": "package_unavailable", "reason": "local_package_missing"}
        if not first_install_key.is_file():
            return {"board": board, "status": "package_unavailable", "reason": "trusted_key_missing"}
        return await run_first_install(board, "plan", [], 15)

    @mcp_only
    async def stage_first_install(board: Literal["cam", "lcd147", "ee05", "hand"]) -> dict:
        """Download and verify firmware for a user-confirmed board from its configured release source.

        Returns a verified write plan. Opens no serial port and writes no firmware to devices.
        """
        if (first_install_dir / board).exists():
            return await check_first_install(board)
        try:
            configured = json.loads((first_install_dir / "sources.json").read_bytes())
        except FileNotFoundError:
            return {"board": board, "status": "source_unavailable", "reason": "release_source_missing"}
        except (OSError, ValueError):
            return {"board": board, "status": "source_invalid"}
        if not isinstance(configured, dict):
            return {"board": board, "status": "source_invalid"}
        url = configured.get(board)
        if url is None:
            return {"board": board, "status": "source_unavailable", "reason": "board_source_missing"}
        if not first_install_key.is_file():
            return {"board": board, "status": "source_unavailable", "reason": "trusted_key_missing"}
        from body.release_source import HTTPSReleaseSource
        try:
            HTTPSReleaseSource(url)
        except ValueError:
            return {"board": board, "status": "source_invalid"}
        result = await run_first_install(board, "stage", [f"--from-https={url}"], 105)
        if result["status"] != "package_verified" and (first_install_dir / board).is_dir():
            return await check_first_install(board)
        return result

    @mcp_only
    async def pause_usb_for_first_install(port: str, setup_id: str | None = None) -> dict:
        """Release the user-confirmed local USB port. Pass its current setup_id to detect device replacement."""
        paused = await run_in_threadpool(registry.pause_usb_for_setup, port, setup_id)
        return {"port": paused["port"], "state": paused["state"],
                **({"usb_identity": paused["usb_identity"]} if paused.get("usb_identity") else {})}

    @mcp_only
    async def resume_usb_after_first_install(port: str) -> dict:
        """Resume automatic discovery on the port when maintenance is finished or cancelled."""
        if any(job["port"] == port and job["status"] in ("checking_port", "writing")
               for job in first_install_jobs.values()):
            raise ValueError("安装仍在进行，完成后会自动恢复扫描")
        return registry.resume_usb_after_setup(port)

    @mcp_only
    def check_first_install_boot(board: Literal["cam", "lcd147", "ee05", "hand"], port: str,
                                 expected_usb_identity: str | None = None) -> dict:
        """Check whether the selected local USB board booted and has an organ registration.

        Pass the USB identity from the installation handoff when available. Use the
        port the user confirms after reset, which can differ from the bootloader port.
        """
        expected = {"cam": "xiao-cam", "lcd147": "lcd147", "ee05": "ee05"}.get(board)
        with registry.lock:
            entry = registry.devices.get(port)
            if entry is None:
                return {"board": board, "status": "port_not_seen"}
            device = entry[1]
            if expected_usb_identity is not None and (
                    device.get("identity") != expected_usb_identity
                    or expected_usb_identity in registry.usb_serial_conflicts):
                return {"board": board, "status": "usb_identity_unconfirmed"}
            if board == "hand":
                kind = device.get("kind")
                status = ("boot_log_observed" if kind == "xiao-hand" else
                          "board_mismatch" if kind else "waiting_for_firmware")
                return {"board": board, "status": status}
            if device.get("state") != "ready":
                return {"board": board, "status": "waiting_for_firmware"}
            if device.get("kind") != expected:
                return {"board": board, "status": "board_mismatch"}
            identity = device.get("identity")
            matches = [organ_id for organ_id, record in registry.organs.records.items()
                       if identity and record.get("usb_identity") == identity
                       and record.get("kind") == expected]
        if len(matches) != 1:
            return {"board": board, "status": "registration_unconfirmed"}
        return {"board": board, "status": "boot_and_registration_observed", "organ_id": matches[0]}

    @expose(read_only=True)
    def list_capabilities(organ_id: str | None = None) -> dict:
        """Discover declared capabilities of registered adapter organs."""
        with registry.lock:
            organs = registry.adapters.list(organ_id)
            if not organs and organ_id in registry.adapters.disabled_cloud:
                return {"organs": organs, "status": "disabled"}
            if registry.adapters.errors.get(organ_id) == CLOUD_AUTHORIZATION_REQUIRED:
                return {"organs": organs, "status": "authorization_required"}
            return {"organs": organs}

    confirmed_cloud_endpoints = {}

    @mcp_only
    async def reconnect_cloud_organ(organ_id: str, confirm_changed_endpoint: bool = False) -> dict:
        """Verify a locally configured cloud organ after user approval.

        Confirm a different saved endpoint only after the user approves the change.
        """
        if not ORGAN_ID.fullmatch(organ_id):
            raise ValueError("器官 ID 格式无效")

        def reconnect():
            candidate = CapabilityAdapters(registry.settings.with_name("adapter-sources.json"), include_disabled=True)
            source = candidate.sources.get(organ_id)
            if source is None or "base_url" not in source:
                return {"organ_id": organ_id, "status": "configuration_required"}
            with registry.lock:
                if organ_id in registry.adapters.local or organ_id in registry.organs.records:
                    raise ValueError("该器官 ID 已被使用")
                existing = registry.adapters.sources.get(organ_id)
                was_disabled = organ_id in registry.adapters.disabled_cloud
                if existing is not None:
                    credentials = {"token", "token_env"}
                    old_route = {key: value for key, value in existing.items() if key not in credentials}
                    new_route = {key: value for key, value in source.items() if key not in credentials}
                    if old_route != new_route:
                        return {"organ_id": organ_id, "status": "existing_route_requires_review"}
            plan = read_reconnect_plan()
            saved = (plan or {}).get("sources", {}).get("adapter-sources", {}).get(organ_id, {})
            if not isinstance(saved, dict):
                raise ValueError("待重接计划格式无效")
            saved_endpoint = saved.get("base_url")
            endpoint = source["base_url"]
            endpoint_changed = bool(saved_endpoint and saved_endpoint != endpoint)
            with registry.lock:
                confirmed = confirmed_cloud_endpoints.get(organ_id) == (saved_endpoint, endpoint)
            if endpoint_changed and not (confirm_changed_endpoint or confirmed):
                return {"organ_id": organ_id, "status": "saved_endpoint_requires_confirmation"}
            try:
                declaration = candidate.describe(organ_id)
            except HTTPError as error:
                error.close()
                status = "authorization_required" if error.code == 401 else "verification_failed"
                return {"organ_id": organ_id, "status": status}
            except (OSError, ValueError, TypeError, SchemaError, RecursionError):
                return {"organ_id": organ_id, "status": "verification_failed"}
            with registry.lock:
                if (organ_id in registry.adapters.local or organ_id in registry.organs.records
                        or registry.adapters.sources.get(organ_id) is not existing
                        or (organ_id in registry.adapters.disabled_cloud) != was_disabled):
                    raise ValueError("器官配置已变化，请重新核对")
                if was_disabled:
                    disabled = registry.adapters.disabled_cloud - {organ_id}
                    write_private_json(registry.adapters.disabled_path, sorted(disabled))
                    registry.adapters.disabled_cloud = disabled
                if existing != source:
                    registry.adapters.sources = {**registry.adapters.sources, organ_id: source}
                registry.adapters.descriptions[organ_id] = declaration
                registry.adapters.errors.pop(organ_id, None)
                if endpoint_changed:
                    confirmed_cloud_endpoints[organ_id] = (saved_endpoint, endpoint)
                registry.event("MCP", f"云端器官已应答 · {organ_id}")
            return {"organ_id": organ_id, "status": "registered",
                    "capabilities": [item["id"] for item in declaration["capabilities"] if item["available"]]}
        return await run_in_threadpool(reconnect)

    @mcp_only
    async def cloud_organ_access(organ_id: str, revoke_expected: dict | None = None) -> dict:
        """Inspect a relay grant. Only on explicit transfer/revocation request, pass its exact grant
        as revoke_expected to permanently revoke this shared operator token on the relay.
        All clients using it lose access. Device OTA and USB signing use separate credentials.
        """
        from gateway_client import request
        with registry.lock:
            source = registry.adapters.sources.get(organ_id)
            if not source or "base_url" not in source:
                raise ValueError("请选择已接入的云端器官")

        def verify():
            token = os.environ.get(source["token_env"]) if "token_env" in source else source.get("token")
            if not token:
                return {"status": "authorization_required"}
            pinned = dict(source, token=token)
            pinned.pop("token_env", None)
            try:
                with request(pinned, "v1/access") as response:
                    info = json.loads(response.read(1024))
                if (not isinstance(info, dict) or set(info) != {"role", "hardware_id", "fingerprint"}
                        or info["role"] != "watcher-operator"
                        or not re.fullmatch("[a-f0-9]{12}", str(info["hardware_id"]))
                        or info["fingerprint"] != sha256(token.encode()).hexdigest()):
                    return {"status": "verification_failed"}
                grant = dict(info, organ_id=organ_id, endpoint=source["base_url"])
                if revoke_expected is None:
                    return {"status": "active", "grant": grant}
                with registry.lock:
                    if revoke_expected != grant or registry.adapters.sources.get(organ_id) is not source:
                        return {"status": "grant_changed"}
                with request(pinned, "v1/access/revoke", data=json.dumps(info).encode(),
                             content_type="application/json") as response:
                    if json.loads(response.read(1024)) != dict(info, revoked=True):
                        return {"status": "revocation_unconfirmed"}
                try:
                    with request(pinned, "v1/describe"):
                        return {"status": "revocation_unconfirmed"}
                except HTTPError as error:
                    error.close()
                    if error.code != 401:
                        return {"status": "revocation_unconfirmed"}
                with registry.lock:
                    if registry.adapters.sources.get(organ_id) is source:
                        registry.adapters.errors[organ_id] = CLOUD_AUTHORIZATION_REQUIRED
                        registry.adapters.descriptions.pop(organ_id, None)
                return {"status": "revoked", "grant": grant}
            except HTTPError as error:
                error.close()
                return {"status": {401: "authorization_required", 404: "unsupported",
                                   409: "grant_changed"}.get(error.code, "verification_failed")}
            except (OSError, TypeError, ValueError):
                return {"status": "revocation_unconfirmed" if revoke_expected else "verification_failed"}
        return await run_in_threadpool(verify)

    @mcp_only
    async def disconnect_cloud_organ(organ_id: str) -> dict:
        """On user request, stop this local Spinal runtime from using one cloud organ."""
        if not ORGAN_ID.fullmatch(organ_id):
            raise ValueError("器官 ID 格式无效")

        def disconnect():
            with registry.lock:
                source = registry.adapters.sources.get(organ_id)
                if source is None and organ_id in registry.adapters.disabled_cloud:
                    return {"organ_id": organ_id, "status": "disabled"}
                if source is None or "base_url" not in source or organ_id in registry.adapters.local:
                    raise ValueError("请选择已接入的云端器官")
                disabled = registry.adapters.disabled_cloud | {organ_id}
                write_private_json(registry.adapters.disabled_path, sorted(disabled))
                registry.adapters.disabled_cloud = disabled
                registry.adapters.sources = {key: value for key, value in registry.adapters.sources.items() if key != organ_id}
                registry.adapters.descriptions.pop(organ_id, None)
                registry.adapters.errors.pop(organ_id, None)
                confirmed_cloud_endpoints.pop(organ_id, None)
                registry.event("MCP", f"已停用云端器官 · {organ_id}")
            return {"organ_id": organ_id, "status": "disabled"}
        return await run_in_threadpool(disconnect)

    @expose(threaded=True)
    def invoke_capability(organ_id: str, capability: str, arguments: dict, request_id: str | None = None,
                          run_id: str | None = None, attempt_id: str | None = None) -> dict:
        """Invoke a capability from list_capabilities using its published input schema."""
        if request_id is None:
            request_id = uuid4().hex
        elif not isinstance(request_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", request_id):
            raise CapabilityError("invalid_input", "请求 ID 格式无效")
        with registry.lock:
            spec = registry.adapters.resolve(organ_id, capability)
            source = registry.adapters.sources.get(organ_id)
            registry.event("↓ Capability", f"{request_id} · {organ_id} · {capability}")
        effect = None
        if run_id is not None and capability == "audio.play@1":
            effect = (capability, sha256(json.dumps(arguments, sort_keys=True).encode()).hexdigest())
        intent = workflow_tools.workflow_runs.authorize_attempt(run_id, attempt_id, organ_id, effect)
        try:
            result = registry.adapters.invoke(organ_id, spec, arguments, request_id)
        except CapabilityError as error:
            with registry.lock:
                if (error.code == "authorization_required" and source is not None
                        and registry.adapters.sources.get(organ_id) is source):
                    registry.adapters.errors[organ_id] = error.message
                registry.event("↑ Capability", f"{request_id} · {organ_id} · {error.code}")
            raise
        with registry.lock:
            outcome = "已提交" if spec.get("mode") == "job" else "已完成"
            registry.event("↑ Capability", f"{request_id} · {organ_id} · {outcome}")
        if capability == "power.battery@1":
            registry.power.observe_battery(organ_id, result["output"])
        if intent is not None:
            output = result["output"]
            played = output.get("played_ms") if isinstance(output, dict) else None
            if type(played) is int and played > 0:
                workflow_tools.remember_workflow_receipt(run_id, intent, {"played_ms": played})
        return execution_receipt(result, organ_id, capability,
                                 "submitted" if spec.get("mode") == "job" else "responded", request_id)

    mac_lens_lock = Lock()
    mac_lens = None
    mac_lens_profile = registry.settings.with_name("mac-lens-pairing.json")

    @expose(threaded=True)
    def mac_camera_lens(operation: Literal["start", "status", "stop", "pair_usb", "scan", "resume"],
                        bind: str = "", peer: str = "", token_file: str = "",
                        usb_identity: str = "", ssid: str = "", password: str = "") -> dict:
        """Serve the Mac camera to a paired LCD147 using its signed LAN receiver profile.
        Start with the Mac and LCD147 LAN addresses and the matching local 32-byte token file.
        Starts capture only after the selected LCD147 connects and supplies that token.
        """
        nonlocal mac_lens
        with mac_lens_lock:
            if operation == "status":
                return mac_lens.status() if mac_lens else {"running": False}
            if operation == "stop":
                if mac_lens:
                    mac_lens.close()
                    if mac_lens.status()["running"]:
                        return {**mac_lens.status(), "stopping": True}
                    mac_lens = None
                return {"running": False}
            if operation in ("scan", "resume"):
                if mac_lens and mac_lens.status()["running"]:
                    raise ValueError("请先停止当前镜头")
                if operation == "scan":
                    image = invoke_capability("mac-camera", "camera.capture@1", {"built_in": True})["output"]
                    try:
                        code = decode_qr(image["jpeg_base64"], prefix=MAC_LENS_QR_PREFIX)
                    except ValueError:
                        return {"running": False, "scanning": True, "preview": image["jpeg_base64"]}
                else:
                    if not mac_lens_profile.is_file():
                        raise ValueError("请先扫描 LCD147 的配对二维码")
                    code = mac_lens_profile.read_text().strip()
                ssid, token = parse_lens_qr(code)
                address = join_camera_hotspot(ssid, token)
                mac_lens = MacLens(address, LCD_IP, token.encode(),
                                   lambda: invoke_capability("mac-camera", "camera.capture@1",
                                                             {"built_in": True})["output"])
                mac_lens_profile.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile("w", dir=mac_lens_profile.parent, delete=False) as state:
                    state.write(code)
                os.replace(state.name, mac_lens_profile)
                return mac_lens.status()
            if operation == "pair_usb":
                if mac_lens and mac_lens.status()["running"]:
                    raise ValueError("请先停止当前镜头")
                host = str(IPv4Address(bind))
                if IPv4Address(host).is_unspecified or not ssid or len(ssid.encode()) > 32 or len(password.encode()) > 64:
                    raise ValueError("请输入 Mac 局域网地址和有效 Wi-Fi 设置")
                built_in_camera()
                token = uuid4().hex
                device = selected_usb(usb_identity)
                endpoint = configure_usb_onboarding(device, ssid, password, lambda: True,
                                                    stage=partial(stage_lcd147, lens=(host, token)))
                organ_id = register_onboarded_lcd(device, endpoint)
                mac_lens = MacLens(
                    host, endpoint.partition(":")[0], token.encode(),
                    lambda: invoke_capability("mac-camera", "camera.capture@1", {"built_in": True})["output"],
                )
                return {**mac_lens.status(), "camera": organ_id}
            if operation != "start" or not token_file:
                raise ValueError("请指定操作及本机配对口令文件")
            if mac_lens and mac_lens.status()["running"]:
                raise ValueError("请先停止已运行的 Mac 镜头")
            with Path(token_file).expanduser().open("rb") as token_input:
                token = token_input.read(65).strip()
            built_in_camera()
            mac_lens = MacLens(
                bind, peer, token,
                lambda: invoke_capability("mac-camera", "camera.capture@1", {"built_in": True})["output"],
            )
            return mac_lens.status()

    @mcp_only
    async def speak_text(text: str, synthesis_organ_id: str, speaker_organ_id: str,
                         run_id: str | None = None, attempt_id: str | None = None) -> dict:
        """Speak text using user-confirmed synthesis and speaker organs. Returns playback results without audio data."""
        def speak():
            workflow_tools.workflow_runs.authorize_attempt(run_id, attempt_id, speaker_organ_id)
            speech = invoke_capability(synthesis_organ_id, "speech.synthesize@1", {"text": text},
                                       run_id=run_id, attempt_id=attempt_id)
            audio = speech.get("output")
            if not isinstance(audio, dict) or not isinstance(audio.get("wav_base64"), str):
                raise CapabilityError("upstream_error", "语音合成未返回可播放的 WAV")
            return invoke_capability(speaker_organ_id, "audio.play@1", {"wav_base64": audio["wav_base64"]},
                                     run_id=run_id, attempt_id=attempt_id)
        return await run_in_threadpool(speak)

    @expose()
    def capability_job(organ_id: str, job_id: str) -> dict:
        """Query an asynchronous job and retrieve its output when complete."""
        with registry.lock:
            matches = registry.adapters.list(organ_id)
            if not matches or matches[0]["state"] != "ready":
                raise CapabilityError("offline", "适配器未就绪")
            capabilities = matches[0]["capabilities"]
        return registry.adapters.job(organ_id, job_id, capabilities)

    def sensor_record(organ_id):
        if organ_id == "mac-camera" and organ_id in registry.adapters.local:
            return {"kind": "mac-camera", "endpoint": ""}
        record = registry.organs.records.get(organ_id)
        if record is None and organ_id in registry.adapters.sources:
            matches = registry.adapters.list(organ_id)
            if matches and any(c["id"] == "camera.capture@1" for c in matches[0]["capabilities"]):
                return {"kind": "adapter-camera", "endpoint": ""}
        return record

    def sensor_binding_locked(organ_id, signal, *, require_route=False):
        if organ_id is None and signal == "jpeg":
            organ_id = registry.organs.resolve("xiao-cam", None)[0]
        record = sensor_record(organ_id)
        allowed = ("xiao-cam", "recamera", "mac-camera", "adapter-camera") if signal == "jpeg" else ("lcd147",)
        if not record or record["kind"] not in allowed:
            raise ValueError("器官不提供此信号")
        source = (registry.adapters.sources.get(organ_id) if record["kind"] == "adapter-camera"
                  else registry.organs.read_gateway(record["kind"], organ_id))
        if require_route and not source:
            if signal == "imu":
                raise ValueError("LCD147 尚未配置 IMU 读取链路")
            if not (record.get("usb_identity") or record["endpoint"]
                    or record["kind"] in ("mac-camera", "adapter-camera")):
                raise ValueError("相机器官尚未配置取图链路")
        digest = sha256(json.dumps([record["kind"], record.get("usb_identity"),
                                    record["endpoint"], source], sort_keys=True).encode()).hexdigest()
        return organ_id, signal, digest

    def sensor_binding(organ_id, signal, *, require_route=False):
        with registry.lock:
            return sensor_binding_locked(organ_id, signal, require_route=require_route)

    def check_sensor_locked(key):
        try:
            actual = sensor_binding_locked(*key[:2])
        except (KeyError, ValueError):
            actual = None
        if actual != key:
            raise BindingChanged("采样来源已变化，请重新核对器官")

    def acquire_camera(organ_id: str | None = None, *, expected=None) -> bytes:
        """Return a freshly captured JPEG from a configured camera organ."""
        request_id = uuid4().hex[:8]
        with registry.lock:
            if expected is not None:
                check_sensor_locked(expected)
            record = sensor_record(organ_id)
            if not record or record["kind"] not in ("xiao-cam", "recamera", "mac-camera", "adapter-camera"):
                raise ValueError("所选器官不提供拍照能力")
            kind = record["kind"]
            source = registry.organs.gateway(registry.organs.cameras, organ_id)
            usb_identity = record.get("usb_identity")
            endpoint = record["endpoint"]
            if not (source or usb_identity or endpoint or kind in ("mac-camera", "adapter-camera")):
                raise ValueError("相机器官尚未配置取图链路")
            registry.event("↓ MCP", f"{request_id} · {organ_id} 请求取图")
        try:
            if kind == "mac-camera":
                data, (width, height) = mac_camera_frame(registry.adapters.local)
            elif kind == "adapter-camera":
                frame = invoke_capability(organ_id, "camera.capture@1", {})
                data, (width, height) = describe_jpeg(
                    base64.b64decode(frame["output"]["jpeg_base64"], validate=True))
            elif usb_identity:
                data, (width, height) = registry.capture_usb_camera(usb_identity)
            elif source:
                data, (width, height) = capture(source)
            else:
                data, (width, height) = capture_tcp(endpoint)
        except (OSError, ValueError) as error:
            with registry.lock:
                if expected is not None:
                    check_sensor_locked(expected)
                if not isinstance(error, CapabilityError) or error.code != "busy":
                    registry.organs.health[organ_id] = False
                registry.event("↑ MCP", f"{request_id} · {organ_id} 取图失败")
            if kind == "mac-camera":
                raise ValueError(str(error)) from None
            raise ValueError("相机网关未能返回有效 JPEG") from None
        with registry.lock:
            if expected is not None:
                check_sensor_locked(expected)
            if not (source and source.get("direct_preview_url") and source.get("usb_preview_url")):
                registry.organs.health[organ_id] = True
            registry.organs.note_camera_read(organ_id)
            registry.event("↑ MCP", f"{request_id} · {organ_id} JPEG {width}×{height} · {len(data)} B")
        return data

    acquire_camera = coordinator.exclusive(acquire_camera, lambda organ_id: organ_id)

    def camera_app_candidates():
        candidates = {}
        with registry.lock:
            for item in registry.adapters.list():
                caps = [spec for spec in item["capabilities"] if spec["id"] == "camera.capture@1"]
                if caps:
                    candidates[item["organ_id"]] = {
                        "organ_id": item["organ_id"], "name": item.get("name", item["organ_id"]),
                        "available": item["state"] == "ready" and any(cap["available"] for cap in caps),
                    }
            for key, record in registry.organs.records.items():
                if record["kind"] in ("xiao-cam", "recamera") and key not in candidates:
                    candidates[key] = {"organ_id": key, "name": key,
                                       "available": bool(record["endpoint"] or record.get("usb_identity")
                                                         or registry.organs.cameras.get(key))}
        return list(candidates.values())

    camera_app = CameraApp(registry.settings.with_name("camera-app.json"),
                           camera_app_candidates, acquire_camera,
                           photos=registry.settings.parent / "photos")

    @expose(threaded=True)
    def mac_camera_app(operation: Literal["status", "pair", "unpair", "preview", "shutter"],
                       organ_id: str = "") -> dict:
        """Control the Mac Camera app. Pair by registered lens ID; shutter saves a new photo on the Mac."""
        if operation == "status":
            return camera_app.state()
        if operation == "pair":
            return camera_app.pair(organ_id)
        if operation == "unpair":
            return camera_app.unpair()
        if operation == "preview":
            return {"jpeg_base64": base64.b64encode(camera_app.frame()).decode("ascii")}
        if operation == "shutter":
            return camera_app.frame(save=True)
        raise ValueError("未知相机操作")

    def read_sample(organ_id, signal, max_age_ms, *, expected=None, wanted=None):
        if type(max_age_ms) is not int or max_age_ms < 0:
            raise ValueError("max_age_ms 必须是非负整数")
        key = expected or sensor_binding(organ_id, signal)
        organ_id = key[0]
        with flight_lock:
            if max_age_ms:
                sample = history.latest(*key, max_age_ms)
                if sample:
                    with registry.lock:
                        registry.event("CACHE", f"{organ_id} · {signal} · {sample.sample_id}")
                    return sample, "cache"
            flight = in_flight.get(key)
            if flight is None:
                flight = in_flight[key] = Future()
                owner = True
            else:
                owner = False
        if not owner:
            if not max_age_ms:
                raise OrganBusy(f"{organ_id} 正在执行另一个请求")
            return flight.result(timeout=16), "cache"
        try:
            if wanted and not wanted():
                raise OrganBusy("本次采样已取消")
            started, started_wall = time.monotonic(), time.time()
            data = (acquire_camera(organ_id, expected=key) if signal == "jpeg"
                    else json.dumps(acquire_imu(organ_id, expected=key)).encode())
            if wanted and not wanted():
                raise OrganBusy("本次订阅已结束，丢弃迟到样本")
            sample = history.save(*key, data)
            subscriptions.publish(sample, started, started_wall)
            workflow_tools.reflexes.publish(sample, started, started_wall)
            flight.set_result(sample)
            return sample, "live"
        except BaseException as error:
            flight.set_exception(error)
            raise
        finally:
            with flight_lock:
                del in_flight[key]

    @expose()
    def camera_snapshot(organ_id: str | None = None, max_age_ms: int = 0,
                        run_id: str | None = None, attempt_id: str | None = None) -> bytes:
        """Capture a JPEG, optionally allowing a recent cached sample."""
        workflow_tools.workflow_runs.authorize_attempt(run_id, attempt_id, organ_id)
        return read_sample(organ_id, "jpeg", max_age_ms)[0].data

    @expose()
    def recamera_runtime_status(organ_id: str) -> dict:
        """Read reCamera OS version and Node-RED flow inventory without changing the device."""
        from recamera_runtime import runtime_status

        with registry.lock:
            registry.organs.resolve("recamera", organ_id)
            source = registry.organs.read_gateway("recamera", organ_id)
            if not source or not source.get("direct_preview_url"):
                raise ValueError("需要已登记的 reCamera 直连路由")
        return {"organ_id": organ_id, **runtime_status(source)}

    @expose(exclusive_kind="recamera")
    def recamera_inference(organ_id: str) -> dict:
        """Read the current output of the model running on reCamera."""
        with registry.lock:
            registry.organs.resolve("recamera", organ_id)
            source = registry.organs.gateway(registry.organs.cameras, organ_id)
            if not source or not source.get("inference_model"):
                raise ValueError("reCamera 未登记推理能力")
        if source.get("direct_preview_url"):
            data = preview_inference(read_preview(source["direct_preview_url"]))
        else:
            with request(source, "inference", timeout=6) as response:
                data = json.loads(response.read(256_001))
        if not isinstance(data, dict):
            raise ValueError("推理结果格式无效")
        return {"organ_id": organ_id, "model": source["inference_model"],
                "source": "live", "output": data}

    def sample_content(sample):
        if sample.signal == "imu":
            return json.loads(sample.data)
        return {"mime_type": "image/jpeg", "base64": base64.b64encode(sample.data).decode("ascii")}

    @expose()
    def read_signal(organ_id: str, signal: Literal["jpeg", "imu"], max_age_ms: int = 0) -> dict:
        """Read a signal with sample identity, age and live/cache provenance."""
        if signal not in ("jpeg", "imu"):
            raise ValueError("未知信号")
        sample, source = read_sample(organ_id, signal, max_age_ms)
        return {**sample.metadata(), "source": source, "content": sample_content(sample)}

    def sample_for_subscribers(key, wanted):
        read_sample(*key[:2], 0, expected=key, wanted=wanted)

    subscriptions = register_subscriptions(expose, sensor_binding, sample_for_subscribers, registry.stop,
                                           registry.power.blocked)

    def check_power_target(organ_id):
        if not isinstance(organ_id, str) or not ORGAN_ID.fullmatch(organ_id):
            raise ValueError("器官 ID 无效")
        with registry.lock:
            known = (organ_id in registry.organs.records or organ_id in registry.adapters.local
                     or organ_id in registry.adapters.sources)
        if not known and not registry.power.status(organ_id)["evidence"]:
            raise ValueError("未在当前机体中找到该器官")

    @expose(threaded=True, read_only=True)
    def organ_power_status(organ_id: str) -> dict:
        """Read cached battery and local standby evidence without querying the device.
        A host quiet period is independent of the device's physical power state."""
        check_power_target(organ_id)
        return {"organ_id": organ_id, **registry.power.status(organ_id)}

    @expose(threaded=True)
    def organ_rest(organ_id: str, duration_ms: int) -> dict:
        """Suppress automatic probes, active sampling and pending reflexes for up to 24 hours.
        Use 0 to clear this runtime's quiet period. Never sends sleep or wake to hardware."""
        check_power_target(organ_id)
        status = registry.power.rest(organ_id, duration_ms)
        if status["background_blocked"]:
            subscriptions.suspend(organ_id)
            workflow_tools.reflexes.suspend(organ_id)
        return {"organ_id": organ_id, **status}

    from mcp_history import register_history
    register_history(expose, history, sample_content)

    @expose()
    def lcd147_probe_ack(organ_id: str) -> dict:
        """Return whether the current LCD147 owner received a fresh board ACK."""
        return registry.lcd_input(organ_id).board_command("probe", None, 0)

    @expose()
    def lcd147_board_app(organ_id: str, operation: Literal["list", "status", "activate", "release", "install", "metrics", "identity", "preview_stats", "trust_status", "trust_update", "storage", "open_system", "system_status"],
                         boot_id: int | None = None, generation: int | None = None,
                         app: Literal["spectrum", "canvas", "pointer", "touch_trigger", "camera_preview", "hwcheck", "time_stop"] = "spectrum",
                         package_base64: str | None = None, manifest_base64: str | None = None) -> dict:
        """Control a compiled LCD147 app via the existing device connection owner."""
        names = ("spectrum", "canvas", "pointer", "touch_trigger", "camera_preview", "hwcheck", "time_stop")
        if operation not in ("list", "status", "activate", "release", "install", "metrics", "identity", "preview_stats", "trust_status", "trust_update", "storage", "open_system", "system_status") or app not in names:
            raise ValueError("未知板载应用或操作")
        expected = None
        if operation in ("activate", "release", "install", "trust_update", "open_system"):
            if any(type(value) is not int or not 0 <= value <= 0xffffffff
                   for value in (boot_id, generation)):
                raise ValueError("切换需要最新 boot_id 和 generation")
            expected = {"boot_id": boot_id, "generation": generation}
        package = manifest = None
        if operation == "install":
            if not package_base64 or len(package_base64) > 174_764:
                raise ValueError("板载应用包为空或过大")
            # The independent canvas loader can request physical approval on LCD147.
            if app != "canvas" and not manifest_base64:
                raise ValueError("板载应用槽需要已签名的清单")
            package = base64.b64decode(package_base64, validate=True)
            if manifest_base64:
                if len(manifest_base64) > 160:
                    raise ValueError("签名清单过长")
                manifest = base64.b64decode(manifest_base64, validate=True)
                if not 40 < len(manifest) <= 120:
                    raise ValueError("签名清单长度错误")
        if operation == "trust_update":
            if not package_base64 or len(package_base64) > 232:
                raise ValueError("发布者授权文件大小无效")
            package = base64.b64decode(package_base64, validate=True)
        target = "time_stop" if operation in ("list", "status") else app
        state = registry.lcd_input(organ_id).board_command(operation, expected, names.index(target) + 1, package, manifest)
        if state.get("version") in (1, 2, 3, 4, 6, 8):
            state["apps"] = [name for name in names if state.get(name + "_available")]
            if state["version"] >= 6 and state["app_count"] > len(state["apps"]):
                state["apps"].append("hwcheck")
            state["active_app"] = names[state["active"] - 1] if 1 <= state["active"] <= len(names) else None
            if operation == "list" and state["version"] == 8:
                versions = registry.lcd_input(organ_id).board_command("releases", None, 0)
                if versions and "releases" in versions:
                    if any(versions.get(k) != state[k] for k in ("boot_id", "generation")):
                        raise ValueError("应用清单已变化，请重新读取")
                    state["installed_releases"] = {
                        names[i-1]: release for i, release in versions["releases"].items()
                        if 1 <= i <= len(names) and names[i-1] in state["apps"]
                    }
                state["app_storage"] = "independent"
        return state

    def remote_lcd147_command(organ_id, command, arguments, timeout):
        owner = next((route for route in registry.snapshot()["organ_routes"]
                      if route["organ_id"] == organ_id), None)
        if owner is None:
            return None
        return remote_json(owner["ssh_target"], [
            "curl", "-fsS", "--max-time", str(timeout), "-H", "X-Spinal-Command: 1",
            "-H", "Content-Type: application/json", "--data-binary", "@-",
            f"http://127.0.0.1:{owner['spinal_port']}/v1/commands/{command}",
        ], json.dumps({**arguments, "organ_id": organ_id}), timeout=timeout + 1)

    @expose(read_only=True, threaded=True)
    def lcd147_sd_status(organ_id: str) -> dict:
        """Return the LCD147 microSD mount result and physical card capacity."""
        remote = remote_lcd147_command(organ_id, "lcd147_sd_status", {}, 8)
        if remote is not None:
            return remote
        return registry.lcd_input(organ_id).board_command("sd_status", None, 0)

    @expose(read_only=True, threaded=True)
    def lcd147_sd_read(organ_id: str, filename: str, offset: int = 0, size: int = LCD147_SD_READ_MAX) -> dict:
        """Read a chunk of a /books file from LCD147 microSD as base64."""
        if not re.fullmatch(r"[A-Z0-9_]{1,8}\.[A-Z0-9_]{1,3}", filename):
            raise ValueError("文件名须为 8.3 格式的大写 ASCII 短名，例如 BOOK.TXT")
        if type(offset) is not int or not 0 <= offset <= 0x7fffffff:
            raise ValueError("文件偏移超出范围")
        if type(size) is not int or not 1 <= size <= LCD147_SD_READ_MAX:
            raise ValueError(f"每次读取须为 1 至 {LCD147_SD_READ_MAX} 字节")
        remote = remote_lcd147_command(organ_id, "lcd147_sd_read",
                                       {"filename": filename, "offset": offset, "size": size}, 8)
        if remote is not None:
            return remote
        request = struct.pack("<IH", offset, size) + filename.encode("ascii")
        return registry.lcd_input(organ_id).board_command("sd_read", None, 0, package=request)

    def has_adapter_board_app(organ_id):
        with registry.lock:
            return any(capability["id"] == "board.app@1"
                       for adapter in registry.adapters.list(organ_id)
                       for capability in adapter["capabilities"])

    @expose()
    def board_app(organ_id: str, operation: Literal["list", "status", "start", "stop", "switch", "install", "trust_status", "trust_update"],
                  app: str = "camera_preview", boot_id: int | None = None, generation: int | None = None,
                  package_base64: str | None = None, manifest_base64: str | None = None) -> dict:
        """Install or control an ESP board app through the organ's connection owner."""
        result = dispatch_board_app(organ_id, operation, app, boot_id, generation,
                                    package_base64, manifest_base64)
        if operation in ("list", "status", "trust_status"):
            return result
        if (not isinstance(result, dict) or result.get("organ_id", organ_id) != organ_id
                or (result.get("result") == "applied" and boot_id is not None
                    and not same_review(boot_id, result.get("boot_id", boot_id)))):
            raise ValueError("器官回执不匹配，请重新读取设备状态")
        stage = "applied" if result.get("result") == "applied" else "unconfirmed"
        return execution_receipt(result, organ_id, "app." + operation, stage)

    def send_ee05(record, source, params):
        """Share the selected transport, never replay via another route on timeout."""
        payload = json.dumps(params).encode()
        if len(payload) > 6500:
            raise ValueError("EE05 App 请求过大")
        identity = record.get("usb_identity")
        with registry.lock:
            usb = identity and registry.local_display_path(identity, "ee05")
        if usb:
            # Never re-send a potentially applied USB operation via a gateway.
            return registry.ee05_usb_app(identity, params)
        if not source:
            raise ValueError("EE05 尚未连接 USB 或登记显示网关")
        from gateway_client import request
        with request(source, "v1/board-app", data=payload, timeout=115 if params["operation"] == "ink_authorize" else 55,
                     content_type="application/json") as response:
            return json.load(response)

    def authorize_ink(organ_id, params):
        with registry.lock:
            record = registry.organs.records.get(organ_id, {})
            if record.get("kind") != "ee05":
                raise ValueError("设备不匹配")
            source = registry.organs.displays.get(organ_id)
        return send_ee05(record, source, params)

    def dispatch_board_app(organ_id, operation, app, boot_id, generation, package_base64, manifest_base64):
        if operation not in ("list", "status", "start", "stop", "switch", "install", "trust_status", "trust_update"):
            raise ValueError("未知板载 App 操作")
        if has_adapter_board_app(organ_id):
            if app not in ("camera_preview", "heartbeat", "canvas"):
                raise ValueError("该适配器只提供 heartbeat 与 canvas 槽位")
            arguments = {"operation": operation}
            if app == "canvas":
                arguments["app"] = app
            arguments.update({key: value for key, value in {
                "boot_id": boot_id, "generation": generation, "package_base64": package_base64,
                "manifest_base64": manifest_base64,
            }.items() if value is not None})
            return invoke_capability(organ_id, "board.app@1", arguments)["output"]
        with registry.lock:
            record = registry.organs.records.get(organ_id)
            if not record:
                raise ValueError("板载 App 需要已登记的器官")
            kind = record["kind"]
            source = registry.organs.displays.get(organ_id) if kind == "ee05" else registry.organs.read_gateway(kind, organ_id)
        if kind == "lcd147":
            action = {"start": "activate", "switch": "activate", "stop": "release"}.get(operation, operation)
            remote = remote_lcd147_command(organ_id, "lcd147_board_app", {
                "operation": action, "app": app, "boot_id": boot_id, "generation": generation,
                "package_base64": package_base64, "manifest_base64": manifest_base64,
            }, 53 if operation == "install" else 8)
            if remote is not None:
                return remote
            return lcd147_board_app(organ_id, action, boot_id, generation, app, package_base64, manifest_base64)
        if kind == "sticky":
            if app not in ("wordcards", "camera_preview"):
                raise ValueError("Sticky 只提供 wordcards")
            action = {"start": "activate", "switch": "activate", "stop": "release"}.get(operation, operation)
            expected = None
            if action in ("activate", "release", "install", "trust_update"):
                if type(boot_id) is not int or type(generation) is not int:
                    raise ValueError("需要刚读到的 boot_id 和 generation")
                expected = {"boot_id": boot_id, "generation": generation}
            package = base64.b64decode(package_base64, validate=True) if package_base64 else None
            manifest = base64.b64decode(manifest_base64, validate=True) if manifest_base64 else None
            if action == "install" and (not package or len(package) > 65536 or not manifest or len(manifest) > 120):
                raise ValueError("Sticky 安装需要有效的 ELF 与签名清单")
            if action == "trust_update" and (not package or len(package) > 180):
                raise ValueError("Sticky 发布者授权无效")
            return registry.sticky_request(organ_id, action, expected, package, manifest)
        if kind == "ee05":
            params = {"operation": operation, "app": app, "boot_id": boot_id, "generation": generation,
                      "package_base64": package_base64, "manifest_base64": manifest_base64}
            return send_ee05(record, source, params)
        if kind != "xiao-cam" or app not in ("camera_preview", "camera_preview_economy"):
            raise ValueError("该板型或 App 尚不支持此操作")
        arguments = {"operation": operation, "app": app, "package_base64": package_base64,
                     "manifest_base64": manifest_base64, "boot_id": boot_id, "generation": generation,
                     "standard": True}
        with registry.lock:
            path = registry.local_display_path(record.get("usb_identity"), kind)
        if path:
            return registry.usb_camera_app(path, **arguments)
        if not source:
            raise ValueError("XIAO Cam 尚未登记 App 网关")
        payload = json.dumps(arguments).encode()
        if len(payload) > 12_000:
            raise ValueError("XIAO Cam App 请求过大")
        from gateway_client import request

        with request(source, "v1/board-app", data=payload, timeout=28,
                     content_type="application/json") as response:
            return json.load(response)

    @expose(threaded=True)
    def sticky_status(organ_id: str) -> dict:
        """Read current Sticky battery, sensors, RTC and hardware status over USB."""
        result = registry.sticky_request(organ_id, "hardware")
        registry.power.observe_battery(organ_id, result)
        return result

    @expose(threaded=True)
    def sticky_peripheral(organ_id: str, operation: Literal["wifi_scan", "ble_scan", "sd_capacity",
                          "refresh_status", "tone", "set_rtc"], hz: int = 880, duration_ms: int = 120,
                          utc_epoch: int | None = None) -> dict:
        """Read Sticky diagnostics or control its buzzer and real-time clock."""
        import struct

        if operation == "tone":
            if not 200 <= hz <= 5000 or not 1 <= duration_ms <= 1200:
                raise ValueError("蜂鸣器频率或时长超出范围")
            command = bytes([1]) + struct.pack("<HH", hz, duration_ms)
        elif operation == "set_rtc":
            if utc_epoch is None or not 946684800 <= utc_epoch <= 0xffffffff:
                raise ValueError("需要 2000 年起的 UTC 时间戳")
            command = bytes([6]) + struct.pack("<I", utc_epoch)
        else:
            codes = {"wifi_scan": 2, "ble_scan": 5, "sd_capacity": 3, "refresh_status": 4}
            if operation not in codes:
                raise ValueError("未知 Sticky 硬件操作")
            command = bytes([codes[operation]])
        result = registry.sticky_request(organ_id, "peripheral", package=command)
        if operation in ("tone", "set_rtc"):
            return {"applied": True}
        if operation == "refresh_status":
            ticket, state = struct.unpack("<IB", result)
            return {"ticket": ticket, "state": state}
        key = {"wifi_scan": "access_points", "ble_scan": "advertisements", "sd_capacity": "sectors"}[operation]
        return {key: struct.unpack("<I", result)[0]}

    @expose(threaded=True)
    def board_app_report(organ_id: str) -> dict:
        """Read a fresh inventory and runtime status from a board's App manager."""
        with registry.lock:
            kind = registry.organs.records.get(organ_id, {}).get("kind")
        if kind not in ("lcd147", "ee05", "xiao-cam", "sticky"):
            if not has_adapter_board_app(organ_id):
                raise ValueError("此器官未提供板载 App 管理")
            kind = kind or "adapter"
        state = board_app(organ_id, "list")
        if state.get("result") != "applied":
            raise ValueError("板端未确认 App 清单")
        names = state.get("apps", state.get("installed_apps"))
        active = state.get("active_app")
        releases = dict(state.get("installed_releases") or {})
        if kind == "ee05" and active is None:
            # The gateway returns names in installation-mask bit order.
            mask = state.get("installed_mask", 0)
            slots = [32 + bit for bit in range(mask.bit_length()) if mask & (1 << bit)]
            active = dict(zip(slots, names or [])).get(state.get("active"))
        elif kind == "xiao-cam":
            # The USB response gives a release for its selected slot only.
            slots = {16: "camera_preview", 17: "camera_preview_economy"}
            active = active or slots.get(state.get("active"))
            selected = slots.get(state.get("installed"))
            if names is None:
                names = list(dict.fromkeys(name for name in (selected, active) if name))
            if selected and state.get("release"):
                releases[selected] = state["release"]
        if kind == "sticky":
            names = ["wordcards"] if state.get("installed_mask", 0) & 1 else []
            active = "wordcards" if state.get("active") == 48 else None
        active_slot = state.get("active")
        run_state = "running" if active else "idle" if active_slot == 0 else "unknown"
        return {"organ_id": organ_id, "kind": kind, "source": "board_ack",
                "observed_at": time.time(), "run_state": run_state, "active_app": active,
                "apps": [{"id": name, "release": releases.get(name)} for name in names or []],
                **({"app_storage": state["app_storage"]} if "app_storage" in state else {}),
                "inventory_complete": kind != "xiao-cam" or "installed_apps" in state,
                "boot_id": state.get("boot_id"), "generation": state.get("generation"),
                "child_locked": state.get("child_locked")}

    @expose(read_only=True, threaded=True)
    def app_project_list() -> dict:
        """List official and personal source projects for this profile. Use app_library_list for installable packages."""
        return list_projects(registry.settings)

    app_library = AppLibrary(registry.settings.with_name("app-library"))

    workflows = WorkflowApps(registry.settings.with_name("workflow-apps.json"))

    profile_backup_cli = Path(__file__).resolve().parents[1] / "organ_backup.py"
    profile_backups = registry.settings.with_name("profile-backups")

    def configured_runtime_update():
        from runtime_release import HTTPSReleaseSource
        source = registry.settings.with_name("runtime-update-source.json")
        key = registry.settings.with_name("runtime-release-public.pem")
        if not source.is_file() or not key.is_file():
            return None
        with source.open("rb") as file:
            content = file.read(4097)
        if len(content) > 4096:
            raise ValueError("更新源配置过大")
        configuration = json.loads(content)
        if not isinstance(configuration, dict) or set(configuration) != {"base_url"}:
            raise ValueError("更新源配置无效")
        return HTTPSReleaseSource(configuration["base_url"]), key

    @mcp_only
    async def check_runtime_update() -> dict:
        """Check the configured signed update manifest without downloading or activating a runtime."""
        def check():
            from runtime_release import check_update
            try:
                configured = configured_runtime_update()
                if configured is None:
                    return {"status": "source_unavailable"}
                source, key = configured
                return check_update(Path(__file__).resolve().parents[2], source.read, key)
            except (ValueError, OSError, subprocess.SubprocessError):
                return {"status": "verification_unavailable"}
        return await run_in_threadpool(check)

    @mcp_only
    async def stage_runtime_update(version: str, expected_sha256: str) -> dict:
        """After the user requests it, download the checked signed candidate to a separate directory."""
        def download():
            from runtime_release import VERSION
            if len(version) > 80 or not VERSION.fullmatch(version) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
                raise ValueError("请使用检查更新返回的版本和摘要")
            configured = configured_runtime_update()
            if configured is None:
                raise ValueError("运行时更新源尚未配置")
            source, key = configured
            folder = registry.settings.with_name("runtime-candidates")
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            if folder.is_symlink():
                raise ValueError("候选目录须位于本机配置目录")
            script = Path(__file__).with_name("runtime_release.py")
            try:
                result = subprocess.run(
                    [sys.executable, str(script), "stage", version, str(folder / version),
                     "--expected-sha256", expected_sha256, "--verify-with", str(key),
                     "--from-https", source.base_url],
                    capture_output=True, check=True, timeout=120,
                )
            except (OSError, subprocess.SubprocessError):
                raise ValueError("候选暂存失败，请重查发布版本、摘要和本地目录") from None
            return {"status": "staged", **json.loads(result.stdout)}
        return await run_in_threadpool(download)

    def create_profile_backups_dir():
        profile_backups.mkdir(mode=0o700, parents=True, exist_ok=True)
        if profile_backups.is_symlink():
            raise ValueError("机体备份目录须在本机配置目录内")

    def profile_backup_command(*arguments):
        if not profile_backup_cli.is_file():
            raise ValueError("这个运行时没有安装机体备份工具")
        try:
            result = subprocess.run(
                [sys.executable, str(profile_backup_cli), *map(str, arguments)],
                capture_output=True, timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError("暂时无法执行机体备份工具") from None
        if result.returncode:
            raise ValueError("机体备份或还原检查失败")
        return json.loads(result.stdout)

    @mcp_only
    async def preflight_runtime_update(version: str, expected_sha256: str) -> dict:
        """With user approval, run a trusted staged candidate's MCP preflight with the saved device and App inventory."""
        def preflight():
            from check_upgrade import COMPATIBLE_CHANGES, compare_contract
            from runtime_release import INSTALLED_RELEASE, RECEIPT_ARCHIVE, VERSION, extract_verified_candidate, stage
            if len(version) > 80 or not VERSION.fullmatch(version) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
                raise ValueError("请使用已暂存的候选版本和摘要")
            root = Path(__file__).resolve().parents[2]
            folder = registry.settings.with_name("runtime-candidates")
            candidate = folder / version
            key = registry.settings.with_name("runtime-release-public.pem")
            if folder.is_symlink() or candidate.is_symlink() or not candidate.is_dir() or not key.is_file():
                raise ValueError("找不到已暂存的候选版本")
            receipt = candidate / INSTALLED_RELEASE
            checker = Path(__file__).with_name("check_upgrade.py")
            with TemporaryDirectory(prefix="spinal-candidate-check-") as temporary:
                scratch = Path(temporary)
                verified_runtime = scratch / "verified-runtime"
                try:
                    if (receipt / RECEIPT_ARCHIVE).exists():
                        extract_verified_candidate(receipt, key, version, expected_sha256, verified_runtime)
                    else:
                        configured = configured_runtime_update()
                        if configured is None:
                            raise ValueError("更新源不可用")
                        source, public_key = configured
                        stage(version, source.read, public_key, verified_runtime, expected_sha256)
                except (OSError, ValueError, subprocess.SubprocessError):
                    raise ValueError("无法重新验证候选镜像，请核对更新源和已暂存版本") from None
                backup = scratch / "profile.json"
                settings = scratch / "portable-profile" / "roles.json"
                profile_backup_command("export-profile", registry.settings, backup)
                profile_backup_command("restore-profile", backup, settings)
                library_source = registry.settings.with_name("app-library")
                if library_source.is_symlink():
                    raise ValueError("App 仓须在本机配置目录内")
                if library_source.is_dir():
                    from supervise_upgrade import copy_profile

                    # Upgrade keeps locally provisioned Apps as well as portable packages.
                    trial_library = settings.with_name("app-library")
                    if trial_library.exists():
                        trial_library.rename(scratch / "portable-app-library")
                    copy_profile(library_source / "catalog.json", trial_library)

                def probe(runtime):
                    result = subprocess.run([sys.executable, "-E", str(checker), "--runtime-root", str(runtime),
                                             "--settings", str(settings)],
                                            cwd=scratch, check=True, capture_output=True, timeout=30)
                    return json.loads(result.stdout)
                try:
                    baseline = probe(root)
                    candidate_report = probe(verified_runtime)
                except (OSError, ValueError, subprocess.SubprocessError):
                    return {"version": version, "status": "preflight_failed"}
            comparison = compare_contract(candidate_report, baseline)
            compatible = not any(value for name, value in comparison.items() if name not in COMPATIBLE_CHANGES)
            inventory = {
                name: {"devices": report["saved_devices"], "apps": report["saved_apps"],
                       "workflows": len(report.get("saved_workflow_revisions", {}))}
                for name, report in (("current", baseline), ("candidate", candidate_report))
            }
            return {"version": version, "status": "compatible" if compatible else "review",
                    "comparison": comparison, "inventory": inventory}
        return await run_in_threadpool(preflight)

    @mcp_only
    async def backup_user_profile() -> dict:
        """When the user requests a backup, export a private portable profile. Returns a path and counts only."""
        def backup():
            create_profile_backups_dir()
            backup_id = uuid4().hex
            path = profile_backups / f"{backup_id}.json"
            counts = profile_backup_command("export-profile", registry.settings, path)
            return {"backup_id": backup_id, "path": str(path), **counts}
        return await run_in_threadpool(backup)

    @mcp_only
    async def restore_user_profile(backup_id: str, apply: bool = False) -> dict:
        """Preview a backup by ID. Apply only after user confirmation; restores into a new inactive profile."""
        if not re.fullmatch(r"[0-9a-f]{32}", backup_id):
            raise ValueError("请使用机体备份返回的 ID")
        source = profile_backups / f"{backup_id}.json"
        if source.parent.is_symlink() or source.is_symlink() or not source.is_file():
            raise ValueError("找不到这个机体备份")
        parent = registry.settings.with_name("restored-profiles")
        destination = parent / backup_id / registry.settings.name
        if parent.is_symlink() or destination.parent.exists():
            raise ValueError("恢复位置已被使用")
        options = [] if apply else ["--dry-run"]
        counts = await run_in_threadpool(profile_backup_command, "restore-profile", source, destination, *options)
        if apply:
            expected_inventory = counts.pop("inventory")
            try:
                check = await run_in_threadpool(
                    subprocess.run, [sys.executable, str(Path(__file__).with_name("check_upgrade.py")),
                                     "--settings", str(destination)],
                    capture_output=True, check=True, timeout=30,
                )
                report = json.loads(check.stdout)
                same_inventory = all(report.get(key) == value for key, value in expected_inventory.items())
                counts["mcp_check"] = "verified" if same_inventory else "review"
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                counts["mcp_check"] = "review"
        return {"backup_id": backup_id, "settings_path": str(destination), **counts}

    profile_upload_limit = 64 * 1024 * 1024

    async def preview_imported_backup(data):
        def save_uploaded_backup():
            create_profile_backups_dir()
            identifier = uuid4().hex
            path = profile_backups / f"{identifier}.json"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(data)
            except OSError:
                path.unlink(missing_ok=True)
                raise
            return identifier, path

        identifier, path = await run_in_threadpool(save_uploaded_backup)
        try:
            return await restore_user_profile(identifier)
        except (OSError, ValueError):
            path.unlink(missing_ok=True)
            raise

    @mcp_only
    async def import_user_profile(backup_path: str) -> dict:
        """Preview a backup file the user selected on this host, without restoring or activating it."""
        source = Path(backup_path).expanduser()
        if not source.is_absolute() or source.suffix.lower() != ".json":
            raise ValueError("请选择本机的 JSON 机体备份文件")

        def read_backup():
            try:
                fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as stream:
                    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                        raise ValueError("请选择本机的 JSON 机体备份文件")
                    data = stream.read(profile_upload_limit + 1)
            except OSError:
                raise ValueError("无法读取所选机体备份") from None
            if len(data) > profile_upload_limit:
                raise ValueError("备份文件过大")
            return data

        return await preview_imported_backup(await run_in_threadpool(read_backup))

    ee05_gateway_receipts = {}

    def read_reconnect_plan():
        plan_path = registry.settings.with_name("topology-reconnect.json")
        try:
            with plan_path.open("rb") as stream:
                payload = stream.read(1_048_577)
        except FileNotFoundError:
            return None
        if len(payload) > 1_048_576:
            raise ValueError("待重接计划超出大小限制")
        plan = json.loads(payload)
        sections = ("adapter-sources", "camera-sources", "display-sources", "imu-sources")
        if (not isinstance(plan, dict) or plan.get("format") != "spinal-topology-reconnect-v1"
                or not isinstance(plan.get("sources"), dict)
                or not all(isinstance(plan["sources"].get(section), dict) for section in sections)
                or not isinstance(plan.get("relays"), dict)
                or not isinstance(plan.get("ganglions", {}), dict)
                or not isinstance(plan.get("gateway_bindings"), dict)):
            raise ValueError("待重接计划格式无效")
        return plan

    @mcp_read_only
    def list_profile_reconnect() -> dict:
        """List restored connections and current registration progress without returning addresses or credentials."""
        plan = read_reconnect_plan()
        if plan is None:
            return {"connections": []}
        sections = ("adapter-sources", "camera-sources", "display-sources", "imu-sources")
        connections = []
        ganglions = {}
        planned_hosts = {}
        for host_id, row in plan.get("ganglions", {}).items():
            if not isinstance(row, dict):
                raise ValueError("待重接计划格式无效")
            address = row.get("address")
            if isinstance(address, str) and address:
                planned_hosts.setdefault(address, []).append(host_id)
        if plan.get("ganglions"):
            from ganglion_scan import recently_verified, registrations
            ganglions = registrations(registry.settings)
        with registry.lock:
            active = (registry.adapters.sources, registry.organs.cameras,
                      registry.organs.displays, registry.organs.imus)
            for section, configured in zip(sections, active):
                for organ_id, row in plan["sources"][section].items():
                    if not isinstance(row, dict):
                        raise ValueError("待重接计划格式无效")
                    source = configured.get(organ_id)
                    route = row
                    if section == "display-sources":
                        # A transport change or a new local forward does not change the gateway.
                        route = {key: row[key] for key in ("host", "port") if key in row}
                    same_route = source is not None and all(source.get(key) == value for key, value in route.items())
                    kind = "cloud" if section == "adapter-sources" and "base_url" in row else section
                    if kind == "cloud" and source is not None:
                        same_route = same_route or confirmed_cloud_endpoints.get(organ_id) == (
                            row["base_url"], source.get("base_url"))
                    state = "needs_configuration"
                    if kind == "cloud" and organ_id in registry.adapters.disabled_cloud:
                        state = "disabled"
                    elif source is not None:
                        if not same_route:
                            state = "review_changed_route"
                        else:
                            reachable = (organ_id in registry.adapters.descriptions and organ_id not in registry.adapters.errors
                                         if section == "adapter-sources" else registry.organs.health.get(organ_id))
                            if section == "display-sources":
                                receipt = ee05_gateway_receipts.get(organ_id)
                                reachable = (receipt is not None and receipt[0] is source
                                             and time.monotonic() - receipt[1] < 40 and receipt[2])
                            state = "reachable" if reachable else "awaiting_verification"
                    connection = {"id": organ_id, "kind": kind, "state": state}
                    gateway_kind = {"camera-sources": "xiao-cam", "display-sources": "ee05"}.get(section)
                    if (gateway_kind and registry.organs.records.get(organ_id, {}).get("kind") == gateway_kind
                            and {"host", "port"} <= row.keys() and "direct_preview_url" not in row):
                        connection["can_reconnect_gateway"] = True
                    if (state == "awaiting_verification" and kind == "cloud"
                            and registry.adapters.errors.get(organ_id) == CLOUD_AUTHORIZATION_REQUIRED):
                        connection["reason"] = "authorization_required"
                    host = row.get("host")
                    owners = planned_hosts.get(host, []) if isinstance(host, str) else []
                    if len(owners) == 1 and kind != "cloud":
                        connection["saved_ganglion_id"] = owners[0]
                    connections.append(connection)
            for section, configured in (("relays", registry.relays), ("ganglions", ganglions),
                                        ("gateway_bindings", registry.organs.records)):
                for connection_id, row in plan.get(section, {}).items():
                    if not isinstance(row, dict):
                        raise ValueError("待重接计划格式无效")
                    source = configured.get(connection_id)
                    state = ("needs_configuration" if source is None else "awaiting_verification"
                             if all(source.get(key) == value for key, value in row.items()) else "review_changed_route")
                    if section == "ganglions" and source is not None and recently_verified(registry, connection_id, source):
                        state = "reachable"
                    connections.append({"id": connection_id, "kind": section, "state": state})
            reported = {connection["id"] for connection in connections}
            for organ_id, record in sorted(registry.organs.records.items()):
                if (organ_id not in reported and record["kind"] not in ("gateway", "mac-camera")
                        and not record.get("endpoint") and not record.get("usb_identity")):
                    connections.append({"id": organ_id, "kind": record["kind"], "state": "needs_binding"})
            for connection in connections:
                connection_id = connection["id"]
                if connection["kind"] == "ganglions":
                    label = plan["ganglions"][connection_id].get("name")
                else:
                    label = registry.organs.records.get(connection_id, {}).get("role")
                if label:
                    connection["label"] = label
        return {"connections": connections}

    async def reconnect_saved_gateway(organ_id, kind, section, active_sources):
        if not ORGAN_ID.fullmatch(organ_id):
            raise ValueError("器官 ID 格式无效")

        def reconnect():
            from gateway_client import cloud_credentials

            def result(status):
                return {"organ_id": organ_id, "status": status}

            plan = read_reconnect_plan()
            saved = (plan or {}).get("sources", {}).get(section, {}).get(organ_id)
            if not isinstance(saved, dict) or not {"host", "port"} <= saved.keys():
                return result("not_in_reconnect_plan")
            config = registry.settings.with_name(section + ".json")
            try:
                content = config.read_bytes()
                sources = json.loads(content)
            except (OSError, ValueError):
                return result("configuration_required")
            source = sources.get(organ_id) if isinstance(sources, dict) else None
            if (not isinstance(source, dict) or "base_url" in source or not cloud_credentials(source)
                    or source.get("direct_preview_url")
                    or not isinstance(source.get("cert"), str) or not source["cert"]):
                return result("configuration_required")
            if any(source.get(key) != saved[key] for key in ("host", "port")):
                return result("saved_endpoint_requires_review")

            trust_fields = ("host", "port", "forwarded_port", "cert", "token", "token_env")
            with registry.lock:
                _, record = registry.organs.resolve(kind, organ_id)
                existing = active_sources.get(organ_id)
                if existing is not None and any(existing.get(key) != source.get(key) for key in trust_fields):
                    return result("existing_route_requires_review")
                registry.organs.gateway({**active_sources, organ_id: source}, organ_id)
            try:
                if kind == "ee05":
                    with request(source, "status", timeout=7) as response:
                        status = json.load(response)
                    if not isinstance(status, dict) or status.get("online") is not True:
                        return result("board_not_online")
                else:
                    capture_gateway(source)
            except (OSError, ValueError, TypeError, KeyError):
                return result("verification_failed")
            try:
                if config.read_bytes() != content:
                    return result("configuration_changed")
            except OSError:
                return result("configuration_changed")
            with registry.lock:
                if (active_sources.get(organ_id) is not existing
                        or registry.organs.records.get(organ_id) != record):
                    return result("configuration_changed")
                registry.organs.gateway({**active_sources, organ_id: source}, organ_id)
                active = existing if existing is not None else source
                active_sources[organ_id] = active
                registry.organs.health[organ_id] = True
                if kind == "ee05":
                    ee05_gateway_receipts[organ_id] = (active, time.monotonic(), True)
                registry.event("MCP", f"器官网关已验证 · {organ_id}")
            return result("registered")

        return await run_in_threadpool(reconnect)

    @mcp_only
    async def reconnect_display_gateway(organ_id: str) -> dict:
        """After user confirmation, verify and load the trusted local gateway configuration for a restored EE05."""
        return await reconnect_saved_gateway(organ_id, "ee05", "display-sources", registry.organs.displays)

    @mcp_only
    async def reconnect_camera_gateway(organ_id: str) -> dict:
        """After user confirmation, verify a fresh JPEG and load the trusted HTTPS gateway of a restored XIAO Cam."""
        return await reconnect_saved_gateway(organ_id, "xiao-cam", "camera-sources", registry.organs.cameras)

    @mcp_only
    async def reconnect_device_gateways(organ_ids: list[str]) -> dict:
        """Reconnect confirmed restored EE05 and XIAO Cam gateways, returning the result for each device."""
        if (not 1 <= len(organ_ids) <= 8 or len(set(organ_ids)) != len(organ_ids)
                or any(not ORGAN_ID.fullmatch(organ_id) for organ_id in organ_ids)):
            raise ValueError("请选择 1 至 8 个不同的器官 ID")

        with registry.lock:
            kinds = {organ_id: registry.organs.records.get(organ_id, {}).get("kind") for organ_id in organ_ids}

        async def reconnect(organ_id):
            try:
                if kinds[organ_id] == "ee05":
                    return await reconnect_display_gateway(organ_id)
                if kinds[organ_id] == "xiao-cam":
                    return await reconnect_camera_gateway(organ_id)
            except (OSError, ValueError):
                return {"organ_id": organ_id, "status": "configuration_requires_review"}
            return {"organ_id": organ_id, "status": "unsupported_or_unknown_device"}

        return {"devices": await asyncio.gather(*(reconnect(organ_id) for organ_id in organ_ids))}

    @mcp_only
    async def reconnect_ganglion(ganglion_id: str, ssh_target: str | None = None, address: str | None = None) -> dict:
        """After user confirmation, verify and re-enroll a ganglion from the restored profile.

        Supply a replacement SSH alias or address only if confirmed by the user.
        """
        from ganglion_scan import SPINAL_PROTOCOL_VERSION, probe, record_observation, registrations

        if not ORGAN_ID.fullmatch(ganglion_id):
            raise ValueError("神经节 ID 格式无效")

        def reconnect():
            plan = read_reconnect_plan()
            record = (plan or {}).get("ganglions", {}).get(ganglion_id)
            if not isinstance(record, dict):
                return {"ganglion_id": ganglion_id, "status": "not_in_reconnect_plan"}
            target = ssh_target if ssh_target is not None else record.get("ssh_target", "")
            endpoint = address if address is not None else record.get("address", "")
            if (not isinstance(target, str) or not re.fullmatch(
                    r"(?:[\w][\w.-]*@)?[a-zA-Z0-9][a-zA-Z0-9.-]{0,100}", target, re.ASCII)
                    or not isinstance(endpoint, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,253}", endpoint)):
                return {"ganglion_id": ganglion_id, "status": "connection_details_required"}
            config = {key: record[key] for key in ("name", "wireless") if key in record}
            config.update(address=endpoint, ssh_target=target)
            with registry.lock:
                existing = registrations(registry.settings).get(ganglion_id)
                if existing is not None and existing != config:
                    return {"ganglion_id": ganglion_id, "status": "existing_route_requires_review"}
            reply = probe(ganglion_id, target)
            if reply.get("spinal_protocol_version") != SPINAL_PROTOCOL_VERSION:
                with registry.lock:
                    record_observation(registry, ganglion_id, config, reply)
                return {"ganglion_id": ganglion_id, "status": "protocol_mismatch" if reply else "verification_failed"}
            with registry.lock:
                records = registrations(registry.settings)
                if records.get(ganglion_id) != existing:
                    raise ValueError("神经节登记已变化，请重新核对")
                if existing is None:
                    write_private_json(registry.settings.with_name("ganglions.json"),
                                       {**records, ganglion_id: config})
                record_observation(registry, ganglion_id, config, reply)
            return {"ganglion_id": ganglion_id, "status": "registered"}
        return await run_in_threadpool(reconnect)

    from mcp_workflow import register_workflow
    workflow_tools = register_workflow(
        expose, registry, workflows, commands, sensor_binding)

    from mcp_library import register_library
    library_tools = register_library(
        app_library, board_app, board_app_report, expose, invoke_capability, lcd147_board_app, registry)

    from ee05_ink import InkDeployment
    artwork = InkDeployment(app_library, library_tools.library_organ_kind, library_tools.library_firmware,
                            board_app_report, board_app, authorize_ink)

    @mcp_only
    async def ee05_ink_firmware(organ_id: str, action: Literal["status", "check", "apply"],
                                hardware_id: str | None = None, current: str | None = None,
                                version: str | None = None) -> dict:
        """USB maintenance for EE05. Check only on request. Apply requires the user's
        approval of the exact device and offered firmware. Never resend after a timeout.
        """
        if action not in ("status", "check", "apply") or (action != "status" and (
                not re.fullmatch(r"[a-f0-9]{12}", hardware_id or "") or not current)):
            raise ValueError("设备不匹配")
        if (action == "apply") != (version is not None):
            raise ValueError("版本不匹配")
        result = await run_in_threadpool(authorize_ink, organ_id, {
            "operation": "ink_firmware", "action": action, "hardware_id": hardware_id,
            "current": current, "version": version})
        if (not isinstance(result, dict) or type(result.get("accepted")) is not bool
                or not isinstance(result.get("hardware_id"), str)
                or (hardware_id is not None and result["hardware_id"] != hardware_id)):
            raise ValueError("未确认操作回执，请先刷新板端状态")
        return {**result, "organ_id": organ_id}

    @mcp_read_only
    async def ee05_ink_plan(organ_id: str) -> dict:
        """Read a live USB EE05 owner, release inventory and firmware for a drawing review."""
        return await run_in_threadpool(artwork.plan, organ_id)

    @mcp_only
    async def ee05_ink_install(organ_id: str, item_id: str, confirmation: dict) -> dict:
        """Use only after the user requests the reviewed stop, replacement and launch.
        Accepts a signed local library item and exact review. A new owner or guest
        requires physical confirmation on the board. Never retry a lost reply.
        """
        return await run_in_threadpool(artwork.install, organ_id, item_id, confirmation)

    @mcp_only
    async def app_owner_action(organ_id: str, action: Literal["bind", "once", "unbind"],
                               item_id: str | None = None, reviewed_sha256: str | None = None) -> dict:
        """Preview a local owner operation. Only after the user approves the named device and action,
        repeat with the returned reviewed_sha256. Never send keys. Same-owner installs use app_library_install.
        """
        def run():
            from app_publish import profile_permit
            challenge = library_tools.app_library_trust_prepare(organ_id, action, item_id)
            digest = sha256(json.dumps(challenge, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            if reviewed_sha256 is None:
                return {"status": "review", "organ_id": organ_id, "action": action,
                        "hardware_id": challenge["hardware_id"], "owner": challenge["publisher_fingerprint"],
                        "publisher": publisher_fingerprint(challenge["publisher"]) if challenge["publisher"] else None,
                        "application": challenge.get("bundle", {}).get("metadata"), "reviewed_sha256": digest}
            if digest != reviewed_sha256:
                return {"status": "review_changed"}
            permit = profile_permit(registry.settings.with_name("app-owners.json"), challenge)
            return library_tools.app_library_trust_apply(permit)
        return await run_in_threadpool(run)

    @expose()
    def lcd147_audio_stats(organ_id: str) -> dict:
        """Read queue and display timing for the current or last live LCD147 audio session."""
        return registry.lcd_input(organ_id).audio_stats()

    @expose(exclusive_kind="lcd147")
    def lcd147_audio(organ_id: str) -> dict:
        """Capture three seconds of fresh 16 kHz mono PCM from an LCD147."""
        request_id = uuid4().hex[:8]
        with registry.lock:
            registry.event("↓ MCP", f"{request_id} · {organ_id} 请求录音")
        try:
            with registry.lock:
                registry.organs.resolve("lcd147", organ_id)
                source = registry.organs.gateway(registry.organs.imus, organ_id)
                if not source:
                    raise ValueError("LCD147 尚未配置音频网关")
            with request(source, "audio", timeout=16) as response:
                result = json.load(response)
            if (result["sample_rate"], result["channels"], result["format"]) != (16000, 1, "s16le") or len(
                    base64.b64decode(result["pcm_base64"], validate=True)) != 96000:
                raise ValueError("音频格式或长度异常")
        except (ValueError, TypeError, KeyError, OSError):
            with registry.lock:
                registry.event("↑ MCP", f"{request_id} · {organ_id} 录音失败")
            raise
        with registry.lock:
            registry.event("↑ MCP", f"{request_id} · {organ_id} 收到 48000 个采样")
        return {**result, "request_id": request_id}

    def acquire_imu(organ_id: str, *, expected=None) -> dict:
        """Read three fresh LCD147 IMU events from the named organ."""
        request_id = uuid4().hex[:8]
        with registry.lock:
            if expected is not None:
                check_sensor_locked(expected)
            organ_id, _ = registry.organs.resolve("lcd147", organ_id)
            source = registry.organs.gateway(registry.organs.imus, organ_id)
            if not source:
                raise ValueError("LCD147 尚未配置 IMU 读取链路")
            registry.event("↓ MCP", f"{request_id} · {organ_id} 请求 IMU")
        try:
            with request(source, "imu", timeout=15) as response:
                result = json.load(response)
            samples = result["samples"]
            if result["hello"]["board"] != "xiao147" or len(samples) != 3:
                raise ValueError("无效的 IMU 回执")
        except (OSError, ValueError, TypeError, KeyError):
            with registry.lock:
                registry.event("↑ MCP", f"{request_id} · {organ_id} IMU 读取失败")
            raise ValueError("LCD147 网关未返回完整 IMU 数据") from None
        with registry.lock:
            if expected is not None:
                check_sensor_locked(expected)
            registry.organs.health[organ_id] = True
            registry.event("↑ MCP", f"{request_id} · {organ_id} 收到 {len(samples)} 帧 IMU")
        return {"organ_id": organ_id, "request_id": request_id, **result}

    acquire_imu = coordinator.exclusive(acquire_imu, lambda organ_id: organ_id)

    @expose()
    def lcd147_imu(organ_id: str, max_age_ms: int = 0) -> dict:
        """Read LCD147 IMU, optionally allowing a recent cached sample."""
        return json.loads(read_sample(organ_id, "imu", max_age_ms)[0].data)

    def read_ee05(organ_id, operation, via_gateway=False):
        request_id = uuid4().hex[:8]
        with registry.lock:
            registry.event("↓ MCP", f"{request_id} · {organ_id} {operation}")
        gateway_status_source = None
        route = None
        try:
            with registry.lock:
                _, record = registry.organs.resolve("ee05", organ_id)
                source = registry.organs.gateway(registry.organs.displays, organ_id)
                identity = record.get("usb_identity")
                if via_gateway and not source:
                    raise ValueError("这台 EE05 尚未配置网关")
                usb = (not via_gateway and operation == "status" and identity
                       and registry.local_display_path(identity, "ee05"))
            if usb or source:
                route = {"organ_id": organ_id, "medium": "usb", "endpoint": usb} if usb else {
                    "organ_id": organ_id, "medium": "https", "endpoint": f"{source['host']}:{source['port']}"}
                with registry.lock:
                    registry.event("↓ 链路", f"{request_id} · {organ_id} {operation}", route=route)
            if usb:
                result = registry.ee05_usb_status(identity)
            elif source:
                if operation == "status":
                    gateway_status_source = source
                payload = b"" if operation == "button-events" else None
                with request(source, operation, data=payload, timeout=15) as response:
                    result = json.load(response)
            else:
                raise ValueError("EE05 尚未通过 USB 连接或配置网关")
        except (OSError, ValueError):
            with registry.lock:
                if gateway_status_source is not None:
                    ee05_gateway_receipts[organ_id] = (gateway_status_source, time.monotonic(), False)
                registry.event("↑ MCP", f"{request_id} · {organ_id} {operation} 读取失败")
            raise
        with registry.lock:
            if gateway_status_source is not None:
                online = isinstance(result, dict) and result.get("online") is True
                ee05_gateway_receipts[organ_id] = (gateway_status_source, time.monotonic(), online)
            registry.event("↑ MCP", f"{request_id} · {organ_id} {operation} 返回", route=route)
        return result

    @expose(exclusive_kind="ee05")
    def ee05_status(organ_id: str, expected_ticket: int | None = None, via_gateway: bool = False) -> dict:
        """Read fresh EE05 status and optionally match a refresh ticket.

        Set via_gateway to check the configured gateway while the board also has a local USB session.
        This reads status without switching transports.
        """
        if expected_ticket is not None and (type(expected_ticket) is not int or not 0 < expected_ticket <= 0xffffffff):
            raise ValueError("刷新票据无效")
        result = read_ee05(organ_id, "status", via_gateway)
        registry.power.observe_battery(organ_id, result)
        if expected_ticket is not None:
            observed = result.get("ticket")
            return {**result, "matches_ticket": result.get("online") is True
                    and type(observed) is int and observed == expected_ticket}
        return result

    @expose(exclusive_kind="ee05")
    def ee05_switch_link(organ_id: str, target: Literal["wifi", "ble", "serial"]) -> dict:
        """Switch EE05 to Wi-Fi, BLE or USB serial and roll back if the gateway cannot reconnect."""
        with registry.lock:
            registry.organs.resolve("ee05", organ_id)
            source = registry.organs.gateway(registry.organs.displays, organ_id)
            if not source:
                raise ValueError("EE05 尚未配置网关")
            registry.event("↓ MCP", f"{organ_id} 试切链路 · {target}")
        payload = json.dumps({"target": target}).encode()
        try:
            with request(source, "switch-link", data=payload, timeout=125,
                         content_type="application/json") as response:
                result = json.load(response)
        except (OSError, ValueError):
            result = {"error": "EE05 网关未返回切换结果"}
        with registry.lock:
            registry.event("↑ MCP", f"{organ_id} · {result.get('switch') or result.get('error')}")
        return result

    @expose(exclusive_kind="ee05")
    def ee05_wallpaper(organ_id: str, operation: Literal["list", "put", "show", "get", "clear"],
                       slot: int = 0, bitmap_base64: str | None = None) -> dict:
        """List, store, show, preview or clear an EE05 wallpaper panel (800×480, 1-bit)."""
        from body.client import EE05_WALLPAPER_BYTES, EE05_WALLPAPER_OPERATIONS, EE05_WALLPAPER_SLOTS

        with registry.lock:
            registry.organs.resolve("ee05", organ_id)
            source = registry.organs.gateway(registry.organs.displays, organ_id)
            if not source:
                raise ValueError("EE05 尚未配置网关")
        if operation not in EE05_WALLPAPER_OPERATIONS or type(slot) is not int or (
            slot != 0 if operation == "list" else not 1 <= slot <= EE05_WALLPAPER_SLOTS
        ):
            raise ValueError("壁纸槽编号无效")
        if operation == "put":
            if not bitmap_base64 or len(bitmap_base64) != EE05_WALLPAPER_BYTES // 3 * 4 or len(
                base64.b64decode(bitmap_base64, validate=True)
            ) != EE05_WALLPAPER_BYTES:
                raise ValueError("壁纸必须是 800×480 的 1-bit 位图")
        payload = json.dumps({"operation": operation, "slot": slot,
                              "bitmap_base64": bitmap_base64 if operation == "put" else None}).encode()
        from gateway_client import request
        with request(source, "v1/wallpaper", data=payload, timeout=70, content_type="application/json") as response:
            return json.load(response)

    @expose(exclusive_kind="ee05")
    def ee05_reader(organ_id: str, operation: Literal["status", "begin", "page", "commit", "show", "abort"],
                    page: int = 0, token: int = 0, book_crc32: int = 0,
                    bitmap_base64: str | None = None) -> dict:
        """Import or display an offline EE05 book. 'begin' takes the total page count as page."""
        from body.client import EE05_READER_MAX_PAGES, EE05_READER_OPERATIONS, EE05_WALLPAPER_BYTES
        from gateway_client import request

        if operation not in EE05_READER_OPERATIONS or type(page) is not int or not 0 <= page <= EE05_READER_MAX_PAGES:
            raise ValueError("电子书操作或页码无效")
        if operation == "page" and (not bitmap_base64 or len(bitmap_base64) != EE05_WALLPAPER_BYTES // 3 * 4 or
                                    len(base64.b64decode(bitmap_base64, validate=True)) != EE05_WALLPAPER_BYTES):
            raise ValueError("书页必须是 800×480 的 1-bit 位图")
        with registry.lock:
            registry.organs.resolve("ee05", organ_id)
            source = registry.organs.gateway(registry.organs.displays, organ_id)
            if not source:
                raise ValueError("EE05 尚未配置网关")
        payload = json.dumps({"operation": operation, "page": page, "token": token, "book_crc32": book_crc32,
                              "bitmap_base64": bitmap_base64 if operation == "page" else None}).encode()
        with request(source, "v1/reader", data=payload, timeout=75, content_type="application/json") as response:
            return json.load(response)

    @expose(exclusive_kind="ee05")
    def ee05_button_events(organ_id: str) -> dict:
        """Consume queued EE05 button transitions and return the overflow count."""
        return read_ee05(organ_id, "button-events")

    def lcd147_pixels(image_base64):
        if len(image_base64) > 320_000:
            raise ValueError("LCD147 PNG 超出长度限制")
        return decode_lcd_png(base64.b64decode(image_base64, validate=True))

    def lcd147_display_owned(organ_id: str, image_base64: str) -> dict:
        return registry.display_lcd(organ_id, lcd147_pixels(image_base64))

    commands["lcd147_display_owned"] = coordinator.exclusive(lcd147_display_owned, lambda organ_id: organ_id)

    def deliver_lcd147(organ_id, image_base64, pixels):
        with registry.lock:
            record = registry.organs.records.get(organ_id)
            has_local_connection = record and record["kind"] == "lcd147" and registry.lcd_path(organ_id, record)
            has_remote_observation = any(f"organ:{organ_id}" in observed
                                         for observed in registry.relay_owners.values())
        if has_local_connection or not has_remote_observation:
            return registry.display_lcd(organ_id, pixels)
        owner = next((route for route in registry.snapshot()["organ_routes"]
                      if route["organ_id"] == organ_id), None)
        if not owner:
            return registry.display_lcd(organ_id, pixels)
        payload = json.dumps({"organ_id": organ_id, "image_base64": image_base64})
        try:
            result = remote_json(owner["ssh_target"], [
                "curl", "-fsS", "--max-time", "12", "-H", "X-Spinal-Command: 1",
                "-H", "Content-Type: application/json", "--data-binary", "@-",
                f"http://127.0.0.1:{owner['spinal_port']}/v1/commands/lcd147_display_owned",
            ], payload, timeout=14)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise ValueError("远端 LCD147 未返回显示结果，请先核对画面再决定是否重试") from error
        if not isinstance(result, dict) or result.get("display") != "acknowledged":
            raise ValueError("远端 LCD147 未确认显示")
        return result

    @expose(exclusive_kind="lcd147")
    def lcd147_display(organ_id: str, image_base64: str,
                       run_id: str | None = None, attempt_id: str | None = None) -> dict:
        """Display a 320×172 PNG on a connected LCD147 and wait for its acknowledgement."""
        pixels = lcd147_pixels(image_base64)
        effect = ("lcd147_display", sha256(pixels.tobytes()).hexdigest()) if run_id is not None else None
        snapshot = registry.snapshot() if effect is not None else None
        intent, local_only = workflow_tools.reflexes.reserve_display(run_id, attempt_id, organ_id, effect, snapshot)
        result = (registry.display_lcd(organ_id, pixels) if local_only
                  else deliver_lcd147(organ_id, image_base64, pixels))
        if (intent is not None and isinstance(result, dict)
                and not result.get("error") and result.get("display") == "acknowledged"):
            workflow_tools.remember_workflow_receipt(run_id, intent, {"display": "acknowledged"})
        return result

    @expose(exclusive_kind="ee05")
    def ee05_display(image_base64: str, organ_id: str | None = None,
                     run_id: str | None = None, attempt_id: str | None = None,
                     refresh_mode: Literal["full", "fast"] = "full") -> dict:
        """Display an image and return the terminal refresh status. Supply the image as base64."""
        if refresh_mode not in ("full", "fast"):
            raise ValueError("EE05 刷新模式须为 full 或 fast")
        if len(image_base64) > 2_666_668:
            raise ValueError("图片超出 2 MB 上限")
        image = base64.b64decode(image_base64, validate=True)
        request_id = uuid4().hex[:8]
        with registry.lock:
            organ_id, record = registry.organs.resolve("ee05", organ_id)
            local = record.get("usb_identity")
            source = registry.organs.gateway(registry.organs.displays, organ_id)
            if not (source or local):
                raise ValueError("EE05 尚未配置下发链路")
            registry.event("↓ MCP", f"{request_id} · {organ_id} 下发图片 · {len(image)} B")
        effect = ("ee05_display", sha256(image).hexdigest()) if run_id is not None else None
        snapshot = registry.snapshot() if effect is not None else None
        intent, _ = workflow_tools.reflexes.reserve_display(run_id, attempt_id, organ_id, effect, snapshot)
        try:
            route = None
            if local:
                path = registry.local_display_path(local, "ee05")
                if path:
                    route = {"organ_id": organ_id, "medium": "usb", "endpoint": path}
                if route:
                    with registry.lock:
                        registry.event("↓ 链路", f"{request_id} · {organ_id} 下发图片", route=route)
                options = {"refresh_mode": "fast"} if refresh_mode == "fast" else {}
                status = registry.display_usb(local, "ee05", image, **options)
            else:
                route = {"organ_id": organ_id, "medium": "https",
                         "endpoint": f"{source['host']}:{source['port']}"}
                with registry.lock:
                    registry.event("↓ 链路", f"{request_id} · {organ_id} 下发图片", route=route)
                options = {"content_type": "image/png; refresh=fast"} if refresh_mode == "fast" else {}
                with request(source, "display", data=image, timeout=65, **options) as response:
                    status = json.load(response)
            detail = status.get("error") or f"刷新 {status.get('refresh')} · ticket={status.get('ticket')}"
        except (OSError, ValueError):
            status = {"error": "EE05 网关未返回有效结果"}
            detail = status["error"]
        with registry.lock:
            registry.event("↑ MCP", f"{request_id} · {organ_id} {detail}",
                           route=route if not status.get("error") else None)
            if status.get("refresh") == "complete":
                registry.organs.health[organ_id] = True
        if intent is not None:
            refresh, ticket = status.get("refresh"), status.get("ticket")
            if (not (status.get("error") and refresh == "complete")
                    and type(ticket) is int and 0 < ticket <= 0xffffffff
                    and refresh in ("queued", "refreshing", "complete", "busy_timeout", "spi_error", "incomplete", "timeout")):
                workflow_tools.remember_workflow_receipt(run_id, intent, {"refresh": refresh, "ticket": ticket})
        return status

    @mcp_read_only
    def match_price_list(observed_product: str, previous_product: str, price_list: list[dict[str, str]]) -> dict:
        """Match one confidently identified product against the current price list without writing to devices.
        Pass rows containing product and price strings. Never use this tool to guess visual identity.
        """
        observed = observed_product.strip().casefold()
        previous = previous_product.strip().casefold()
        if not observed or not previous or not price_list or len(price_list) > 1000:
            raise ValueError("请提供识别到的商品、原商品和本次价目表（最多 1000 项）")
        if any(set(row) != {"product", "price"} or not row["product"].strip()
               or len(row["product"]) > 100 or len(row["price"]) > 32 for row in price_list):
            raise ValueError("价目表每项须有商品名称和价格")
        if observed == previous:
            return {"status": "unchanged"}
        matches = [row for row in price_list if row["product"].strip().casefold() == observed]
        if len(matches) != 1:
            return {"status": "ambiguous" if matches else "not_found"}
        row = matches[0]
        normalize_price = import_module("apps.price-tag.render").normalize_price
        return {"status": "matched", "product": row["product"].strip(), "price": normalize_price(row["price"])}

    def price_display_png(product, price, screen):
        if len(product) > 100 or len(price) > 32:
            raise ValueError("商品名称或价格过长")
        renderer = import_module("apps.price-tag.render")
        try:
            image = renderer.render(product, price, screen=screen)
        except OSError as error:
            raise ValueError("无法读取价签字体，请检查 SPINAL_PRICE_TAG_FONT") from error
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    @mcp_read_only
    def preview_price_display(product: str, price: str, screen: Literal["ee05", "lcd147"]):
        """Render the final price image for one screen type without contacting any device."""
        return Image(data=price_display_png(product, price, screen), format="png")

    @mcp_only
    async def update_price_display(organ_id: str, product: str, price: str,
                                   run_id: str | None = None, attempt_id: str | None = None) -> dict:
        """Render a confirmed product and price in yuan and update one bound EE05 or LCD147. Returns its display receipt."""

        def update():
            workflow_tools.workflow_runs.authorize_attempt(run_id, attempt_id, organ_id)
            kind = library_tools.library_organ_kind(organ_id)
            if kind not in ("ee05", "lcd147"):
                raise ValueError("请选择已登记的 EE05 或 LCD147")
            encoded = base64.b64encode(price_display_png(product, price, kind)).decode("ascii")
            if kind == "ee05":
                return ee05_display(encoded, organ_id, run_id, attempt_id)
            return lcd147_display(organ_id, encoded, run_id, attempt_id)
        return await run_in_threadpool(update)

    @expose()
    def register_organ(organ_id: str, kind: Literal["lcd147", "xiao-cam", "recamera", "ee05", "mac-camera", "sticky", "mobile"],
                       role: str = "", endpoint: str = "", usb_identity: str | None = None) -> dict:
        """Register hardware after provisioning. Supply a TCP endpoint or the usb_identity reported by list_organs."""
        with registry.lock:
            if registry.organs.register(organ_id, kind, role, endpoint, usb_identity):
                if kind == "mobile":
                    registry.adapters.local[organ_id] = MobileMediaAdapter(registry.organs, organ_id)
                elif isinstance(registry.adapters.local.get(organ_id), MobileMediaAdapter):
                    registry.adapters.local.pop(organ_id)
                registry.event("MCP", f"已登记器官 · {organ_id}")
        return registry.snapshot()

    @mcp_only
    def set_organ_role(organ_id: str, role: str, expected_role: str) -> dict:
        """After user confirmation, name the purpose of a registered device without changing its connection.
        Use the organ ID and current role from list_organs. Pass an empty expected_role for an unassigned device.
        """
        with registry.lock:
            changed = registry.organs.set_role(organ_id, role, expected_role)
            if changed:
                registry.event("MCP", f"已绑定器官用途 · {organ_id}")
            return {"organ_id": organ_id, "role": registry.organs.records[organ_id]["role"], "changed": changed}

    @expose()
    def restore_usb_binding(organ_id: str, discovered_id: str, usb_identity: str,
                            previous_usb_identity: str | None = None) -> dict:
        """After user confirmation, move one currently identified local USB device from its automatic ID to a saved organ ID."""
        if not usb_identity.startswith("usb:"):
            raise ValueError("请使用本机 USB 扫描返回的设备标识")
        with coordinator.lock, registry.lock:
            if {organ_id, discovered_id} & coordinator.active:
                raise OrganBusy("设备正在执行另一个请求")
            devices = [device for _, device in registry.devices.values()
                       if device.get("identity") == usb_identity and device["state"] == "ready"]
            if len(devices) != 1 or not devices[0].get("kind"):
                raise ValueError("请重新扫描并确认本机只发现了一台匹配的 USB 设备")
            if any(key in registry.adapters.sources or key in registry.adapters.local
                   for key in (organ_id, discovered_id)):
                raise ValueError("器官 ID 已被适配器使用")
            if (previous_usb_identity and previous_usb_identity != usb_identity
                    and registry.usb_identity_present(previous_usb_identity)):
                raise ValueError("原 USB 设备仍连接，请先核对实物")
            if registry.organs.restore_usb_binding(organ_id, discovered_id, usb_identity, devices[0]["kind"],
                                                   previous_usb_identity):
                registry.event("USB", f"已恢复器官连接 · {organ_id}")
        return registry.snapshot()

    @expose()
    def add_relay_brain(target: str, spinal_port: int | None = None) -> dict:
        """Enroll a Linux relay via an existing trusted SSH login.

        Supply the remote runtime's confirmed loopback port to discover its managed displays.
        The port can also be added to a registered relay that does not yet have one.
        """
        from relay import enroll
        enroll(registry, target, spinal_port)
        return registry.snapshot()

    @mcp_only
    def observe_host(target: str, address: str) -> dict:
        """Report a successful SSH discovery run on an enrolled host."""
        if not target or len(target) > 80 or not target.isprintable() or ":" in target:
            raise ValueError("无效 SSH 主机名")
        address = str(IPv4Address(address))
        with registry.lock:
            previous = registry.host_observations.get(address)
            if not previous or previous["target"] != target or time.monotonic() - previous["seen"] >= 35:
                registry.event("SSH", f"{target} · 宿主机探测成功")
            registry.host_observations[address] = {"target": target, "seen": time.monotonic()}
        return registry.snapshot()

    @mcp_only
    def observe_organ(organ_id: str, source: str, online: bool) -> dict:
        """Report fresh SSH USB probe evidence for a registered organ. Evidence expires in 35 seconds."""
        if not source or len(source) > 160 or not source.isprintable():
            raise ValueError("无效的观测来源")
        with registry.lock:
            if organ_id not in registry.organs.records:
                raise ValueError("器官尚未登记")
            if any(other != organ_id and value[0] == source and
                   time.monotonic() - value[1] < 35
                   for other, value in registry.organs.observed.items()):
                raise ValueError("这个远端端口正在观测其他器官")
            previous = registry.organs.observed.get(organ_id)
            if previous is None or previous[0] != source or previous[2] != online:
                registry.event("SSH", f"{organ_id} · " + ("已核验" if online else "未收到有效帧"))
            registry.organs.observed[organ_id] = (source, time.monotonic(), online)
        return registry.snapshot()

    app = server.streamable_http_app() if server else Starlette()
    def usb_onboarding_devices():
        with registry.lock:
            return [{"usb_identity": device["identity"], "path": path,
                     "label": device.get("name") or "LCD147"}
                    for path, (_, device) in registry.devices.items()
                    if device.get("kind") == "lcd147" and device.get("state") == "ready"
                    and str(device.get("identity", "")).startswith("usb:")
                    and not device.get("usb_serial_conflict")]

    def selected_usb(usb_identity):
        matches = [item for item in usb_onboarding_devices() if item["usb_identity"] == usb_identity]
        if len(matches) != 1:
            raise ValueError("请接上唯一一台 LCD147 并重新扫描")
        return matches[0]

    def configure_usb_onboarding(device, ssid, password, active, *, stage=stage_lcd147):
        path = device["path"]
        with registry.usb_changed:
            entry = registry.devices.get(path)
            if not entry or entry[1].get("identity") != device["usb_identity"]:
                raise ValueError("USB 设备已变化，请重新选择")
            if path in registry.usb_setup_pauses or path in registry.display_frames:
                raise OrganBusy("设备正在执行另一个操作")
            registry.usb_setup_pauses[path] = time.monotonic() + 75
            registry.usb_changed.notify_all()
        try:
            with registry.usb_changed:
                if not registry.usb_changed.wait_for(
                    lambda: all(open_path != path for open_path, _ in registry.usb_open), timeout=5
                ):
                    raise ValueError("USB 会话尚未释放，请稍后重试")
            return join_lcd147(path, ssid, password, active, stage=stage)
        finally:
            registry.resume_usb_after_setup(path)

    def register_onboarded_lcd(device, endpoint):
        identity = device["usb_identity"]
        with registry.lock:
            matches = [(key, record) for key, record in registry.organs.records.items()
                       if record.get("usb_identity") == identity]
            organ_id, record = matches[0] if matches else (
                f"lcd147-{sha256(identity.encode()).hexdigest()[:12]}", {}
            )
            registry.organs.register(organ_id, "lcd147", record.get("role", ""), endpoint, identity)
            return organ_id

    onboarding = DeviceOnboarding(selected_usb, configure_usb_onboarding, register_onboarded_lcd)

    @expose(threaded=True)
    def device_onboarding(operation: Literal["devices", "start", "scan", "complete", "status", "cancel"],
                          usb_identity: str = "", session: str = "", code: str = "",
                          ssid: str = "", password: str = "", image_base64: str = "") -> dict:
        """Use a single-use QR with the LCD147 USB adapter to configure and verify Wi-Fi."""
        if operation == "devices":
            return {"devices": usb_onboarding_devices()}
        if operation == "start":
            result = onboarding.begin(usb_identity)
            return {**result, "qr_png_base64": render_qr(result["code"])}
        if operation == "scan":
            return {"code": decode_qr(image_base64)}
        if operation == "complete":
            return onboarding.complete(code, ssid, password)
        if operation in ("status", "cancel"):
            return onboarding.status(session, cancel=operation == "cancel")
        raise ValueError("未知配网操作")

    async def camera_apps_page(request):
        if request.url.hostname not in ("127.0.0.1", "localhost"):
            return JSONResponse({"error": "仅允许从本机打开"}, status_code=403)
        return FileResponse(Path(__file__).with_name("camera_apps.html"))

    async def camera_apps_action(request):
        origin = request.headers.get("origin")
        expected = f"{request.url.scheme}://{request.url.netloc}"
        if (request.url.hostname not in ("127.0.0.1", "localhost") or origin != expected
                or request.headers.get("x-body-camera") != "1"):
            return JSONResponse({"error": "仅允许脊髓本机页面操作"}, status_code=403)
        role = request.path_params["role"]
        command = {"camera": mac_camera_app, "lens": mac_camera_lens,
                   "onboarding": device_onboarding}.get(role)
        if not command:
            return JSONResponse({"error": "未知页面"}, status_code=404)
        try:
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 2_700_000:
                    raise ValueError("请求过大")
            payload = json.loads(body)
            result = await run_in_threadpool(command, **payload)
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except (OSError, ValueError, BodyError, TypeError, OrganBusy, subprocess.TimeoutExpired) as error:
            return JSONResponse({"error": str(error)}, status_code=409)

    from profile_sync_web import mount_profile_sync
    mount_profile_sync(app, registry.settings)

    from virtual_panel import mount_demo
    mount_demo(app, expose, port, enable_mcp)
    if enable_mcp:
        from virtual_lab import mount_lab
        mount_lab(app, mcp_read_only, port, match_price_list)

    app.add_route("/camera/", camera_apps_page)
    app.add_route("/camera/{role}", camera_apps_action, methods=["POST"])
    app.add_route("/v1/commands/{operation}", command_handler(commands), methods=["POST"])
    async def profile_overview(request):
        headers = {"Cache-Control": "no-store"}
        origin = request.headers.get("origin")
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("x-spinal-hippocampus") != "1"
                or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
                or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")):
            return JSONResponse({"error": "仅限本机神经地图"}, status_code=403, headers=headers)
        try:
            return JSONResponse(await hippocampus_overview(), headers=headers)
        except (OSError, ValueError):
            return JSONResponse({"error": "无法读取机体统计"}, status_code=503, headers=headers)

    async def hippocampus_module(request):
        return FileResponse(Path(__file__).with_name("hippocampus.mjs"), media_type="text/javascript",
                            headers={"Cache-Control": "no-store"})

    app.add_route("/v1/hippocampus/overview", profile_overview, methods=["GET"])
    app.add_route("/nervous-system/hippocampus.mjs", hippocampus_module, methods=["GET"])

    async def nervous_system_canvas(request):
        return HTMLResponse(Path(__file__).with_name("nerve_canvas.html").read_text(encoding="utf-8"),
                            headers={"X-Frame-Options": "SAMEORIGIN", "Cache-Control": "no-store"})

    async def nervous_system_activity(request):
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("x-spinal-activity") != "1"):
            return JSONResponse({"error": "仅允许脊髓本机页面查看活动"}, status_code=403)
        with registry.lock:
            events = [event for event in registry.events if event["label"].startswith(("↓", "↑"))]
            return JSONResponse({"sequence": registry.sequence, "events": events},
                                headers={"Cache-Control": "no-store"})

    async def nervous_system_page(request):
        profile_key = sha256(os.fsencode(registry.settings.resolve())).hexdigest()
        page = Path(__file__).with_name("nerve_scan.html").read_text(encoding="utf-8")
        return HTMLResponse(page.replace("__SPINAL_PROFILE_CACHE_KEY__", profile_key),
                            headers={"X-Frame-Options": "SAMEORIGIN", "Cache-Control": "no-store"})

    async def nervous_system_runtime_update(request):
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
                or request.headers.get("x-spinal-update") != "1"):
            return JSONResponse({"error": "仅允许脊髓本机页面检查更新"}, status_code=403)
        headers = {"Cache-Control": "no-store"}
        action = request.path_params["action"]
        if action == "check":
            return JSONResponse(await check_runtime_update(), headers=headers)
        if action != "prepare":
            return JSONResponse({"error": "未知更新操作"}, status_code=404)
        try:
            from runtime_release import VERSION
            data = bytearray()
            async for chunk in request.stream():
                if len(data) + len(chunk) > 512:
                    return JSONResponse({"error": "请求过大"}, status_code=413)
                data.extend(chunk)
            payload = json.loads(data)
            if (not isinstance(payload, dict) or set(payload) != {"version", "expected_sha256"}
                    or not isinstance(payload["version"], str) or len(payload["version"]) > 80
                    or not VERSION.fullmatch(payload["version"]) or not isinstance(payload["expected_sha256"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", payload["expected_sha256"])):
                raise ValueError("请先检查更新，再选择候选")
            candidate = registry.settings.with_name("runtime-candidates") / payload["version"]
            if not candidate.exists():
                await stage_runtime_update(**payload)
            return JSONResponse(await preflight_runtime_update(**payload), headers=headers)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            return JSONResponse({"error": str(error) if isinstance(error, ValueError)
                                 else "无法准备更新候选"}, status_code=409, headers=headers)

    async def nervous_system_profile(request):
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
                or request.headers.get("x-spinal-profile") != "1"):
            return JSONResponse({"error": "仅允许脊髓本机页面处理机体备份"}, status_code=403)
        action = request.path_params["action"]
        headers = {"Cache-Control": "no-store"}
        try:
            if action == "backup":
                backup = await backup_user_profile()
                return FileResponse(backup["path"], media_type="application/json",
                                    filename=f"spinal-profile-{backup['backup_id']}.json", headers=headers)
            if action == "reconnect-list":
                return JSONResponse(await run_in_threadpool(list_profile_reconnect), headers=headers)
            limits = {"preview": profile_upload_limit, "restore": 128, "reconnect": 512}
            if action not in limits:
                return JSONResponse({"error": "未知操作"}, status_code=404)
            body = bytearray()
            limit = limits[action]
            async for chunk in request.stream():
                if len(body) + len(chunk) > limit:
                    return JSONResponse({"error": "备份或请求过大"}, status_code=413)
                body.extend(chunk)
            if action == "restore":
                identifier = body.decode("ascii")
                result = await restore_user_profile(identifier, apply=True)
            elif action == "reconnect":
                selected = json.loads(body)
                if not isinstance(selected, list) or not all(isinstance(item, str) for item in selected):
                    raise ValueError("请先选择要接回的设备")
                result = await reconnect_device_gateways(selected)
            else:
                result = await preview_imported_backup(body)
            return JSONResponse(result, headers=headers)
        except (OSError, ValueError) as error:
            return JSONResponse({"error": str(error) if isinstance(error, ValueError)
                                 else "无法读写机体备份"}, status_code=409, headers=headers)

    async def nervous_system_snapshot(request):
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("x-spinal-snapshot") != "1"):
            return JSONResponse({"error": "仅允许脊髓本机页面查看拓扑"}, status_code=403)
        return JSONResponse(registry.snapshot(), headers={"Cache-Control": "no-store"})

    async def nervous_system_scan(request):
        origin = request.headers.get("origin")
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("x-spinal-scan") != "1"
                or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")):
            return JSONResponse({"error": "仅允许脊髓本机页面发起扫描"}, status_code=403)
        return JSONResponse(await run_in_threadpool(registry.scan_network))

    async def nervous_system_restore_usb(request):
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
                or request.headers.get("x-spinal-setup") != "1"):
            return JSONResponse({"error": "仅允许脊髓本机页面恢复 USB 绑定"}, status_code=403)
        try:
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 4096:
                    return JSONResponse({"error": "请求过大"}, status_code=413)
            payload = json.loads(body)
            fields = {"organ_id", "discovered_id", "usb_identity"}
            if (not isinstance(payload, dict) or set(payload) - {"previous_usb_identity"} != fields
                    or any(not isinstance(value, str) for value in payload.values())):
                raise ValueError("绑定参数无效")
            await run_in_threadpool(restore_usb_binding, **payload)
            return JSONResponse({"organ_id": payload["organ_id"], "result": "bound"},
                                headers={"Cache-Control": "no-store"})
        except (OSError, ValueError, OrganBusy) as error:
            return JSONResponse({"error": str(error)}, status_code=409)

    async def nervous_system_usb_setup(request):
        origin = request.headers.get("origin")
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("x-spinal-setup") != "1"
                or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")):
            return JSONResponse({"error": "仅允许脊髓本机页面查看设备接入"}, status_code=403)
        return JSONResponse(await run_in_threadpool(local_usb_setup, registry),
                            headers={"Cache-Control": "no-store"})

    async def nervous_system_stage_first_install(request):
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
                or request.headers.get("x-spinal-setup") != "1"):
            return JSONResponse({"error": "仅允许脊髓本机页面准备安装包"}, status_code=403)
        try:
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 256:
                    return JSONResponse({"error": "请求过大"}, status_code=413)
            payload = json.loads(body)
            if (not isinstance(payload, dict) or set(payload) != {"board"}
                    or payload["board"] not in ("cam", "lcd147", "ee05", "hand")):
                raise ValueError
        except ValueError:
            return JSONResponse({"error": "请确认支持的板型"}, status_code=400)
        result = await stage_first_install(payload["board"])
        writer_status = result.get("writer_status")
        return JSONResponse({"status": result["status"], "reason": result.get("reason"),
                             "writer_available": writer_status == "ready",
                             "writer_status": writer_status, "manifest_sha256": result.get("manifest_sha256")},
                            headers={"Cache-Control": "no-store"})

    async def complete_first_install(job, board, port):
        try:
            aliases = {port, port.replace("/dev/cu.", "/dev/tty.", 1)}
            in_use = await run_in_threadpool(
                subprocess.run, ["lsof", "-t", *sorted(p for p in aliases if Path(p).exists())],
                capture_output=True, timeout=4,
            ) if Path(port).exists() else None
            if in_use is None or in_use.returncode != 1 or in_use.stdout or in_use.stderr:
                raise ValueError("串口已断开、被占用，或无法确认独占状态")
            script = (
                "from pathlib import Path; import sys; "
                "sys.path.insert(0, sys.argv[1]); from bootstrap import flash_package; "
                "flash_package(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]), "
                "Path(sys.argv[5]), lambda: True, sys.argv[6])"
            )
            job["status"] = "writing"
            written = await run_in_threadpool(
                subprocess.run,
                [sys.executable, "-c", script, str(first_install_cli.parent), board,
                 str(first_install_dir / board), str(first_install_key), port, job["manifest_sha256"]],
                capture_output=True, timeout=2400,
            )
            if written.returncode:
                raise ValueError("空白检查或写入校验失败。请核对下载模式、维护依赖与设备状态")
            job["status"] = "flash_verified"
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            job.update(status="failed", error=str(error) if isinstance(error, ValueError)
                       else "安装未完成，请检查维护环境和设备状态")
        finally:
            registry.resume_usb_after_setup(port)

    async def nervous_system_first_install_progress(request):
        origin = request.headers.get("origin")
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")
                or request.headers.get("x-spinal-setup") != "1"):
            return JSONResponse({"error": "仅允许本机查看安装进度"}, status_code=403)
        jobs = []
        with registry.lock:
            for job in first_install_jobs.values():
                public = {key: value for key, value in job.items() if key != "usb_identity"}
                identity = job.get("usb_identity")
                expected = {"cam": "xiao-cam", "lcd147": "lcd147", "ee05": "ee05"}.get(job["board"])
                public["automatic_reconnect"] = bool(identity and expected)
                if job["status"] == "flash_verified" and identity and identity not in registry.usb_serial_conflicts:
                    active = [device for _, device in registry.devices.values() if device.get("identity") == identity]
                    if len(active) == 1:
                        observed = active[0]
                        if job["board"] == "hand" and observed.get("kind") == "xiao-hand":
                            public["status"] = "boot_log_observed"
                        elif expected and observed.get("kind") == expected and observed["state"] == "ready":
                            matches = [key for key, record in registry.organs.records.items()
                                       if record.get("usb_identity") == identity and record["kind"] == expected]
                            if len(matches) == 1:
                                public.update(status="organ_ready", organ_id=matches[0])
                jobs.append(public)
        return JSONResponse({"jobs": jobs}, headers={"Cache-Control": "no-store"})

    async def nervous_system_write_first_install(request):
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
                or request.headers.get("x-spinal-setup") != "1"):
            return JSONResponse({"error": "仅允许脊髓本机页面安装空白板"}, status_code=403)
        try:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 512:
                    return JSONResponse({"error": "请求过大"}, status_code=413)
                body.extend(chunk)
            args = json.loads(body)
            if (not isinstance(args, dict) or set(args) != {"board", "port", "confirmed", "manifest_sha256", "setup_id"}
                    or args["confirmed"] is not True or args["board"] not in ("cam", "lcd147", "ee05", "hand")
                    or not isinstance(args["port"], str) or not args["port"].startswith("/dev/")
                    or not isinstance(args["manifest_sha256"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", args["manifest_sha256"])
                    or not isinstance(args["setup_id"], str) or not re.fullmatch(r"[0-9a-f]{32}", args["setup_id"])):
                raise ValueError("请核对板型和串口后确认安装")
            board, port = args["board"], args["port"]
            result = await check_first_install(board)
            if result["status"] != "package_verified":
                raise ValueError("请先准备并核验安装包")
            if result["manifest_sha256"] != args["manifest_sha256"]:
                raise ValueError("安装包已变化，请重新准备并确认")
            writer_status = result["writer_status"]
            if writer_status != "ready":
                message = {
                    "esptool_missing": "本机缺少固件写入工具，请让 AI 或维护者补齐后再试。",
                    "esptool_incompatible": "本机固件写入工具版本不兼容，请让 AI 或维护者检查。",
                    "port_check_unavailable": "本机无法检查 USB 端口占用，请让 AI 或维护者检查。",
                }[writer_status]
                raise ValueError(message)
            paused = await run_in_threadpool(registry.pause_usb_for_setup, port, args["setup_id"])
            completed = [job_id for job_id, job in first_install_jobs.items()
                         if job["status"] in ("flash_verified", "failed")]
            for old_id in completed[:-15]:
                del first_install_jobs[old_id]
            job_id = uuid4().hex
            job = {"id": job_id, "board": board, "port": port, "status": "checking_port",
                   "usb_identity": paused["usb_identity"], "manifest_sha256": args["manifest_sha256"]}
            first_install_jobs[job_id] = job
            task = asyncio.create_task(complete_first_install(job, board, port))
            first_install_tasks.add(task)
            task.add_done_callback(first_install_tasks.discard)
            return JSONResponse({"id": job_id, "status": job["status"]}, status_code=202,
                                headers={"Cache-Control": "no-store"})
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            return JSONResponse({"error": str(error) if isinstance(error, ValueError)
                                 else "安装未完成，请检查维护环境和设备状态"}, status_code=409)

    preview_lock = Lock()

    def preview_operation(operation):
        with preview_lock:
            return control_preview(registry, commands.get("lcd147_board_app"), operation)

    async def nervous_system_preview(request):
        origin = request.headers.get("origin")
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("x-spinal-preview") != "1"
                or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")):
            return JSONResponse({"error": "仅允许脊髓本机页面操作图传"}, status_code=403)
        try:
            result = await run_in_threadpool(preview_operation, request.path_params["operation"])
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
            message = str(error) if isinstance(error, ValueError) else "无法联系 LCD147 会话所有者"
            return JSONResponse({"error": message}, status_code=409)

    app.add_route("/nervous-system/preview/{operation}", nervous_system_preview, methods=["POST"])
    async def nervous_system_board_apps(request):
        origin = request.headers.get("origin")
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("x-spinal-board-apps") != "1"
                or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")):
            return JSONResponse({"error": "仅允许脊髓本机页面查询板载 App"}, status_code=403)
        try:
            report = await run_in_threadpool(board_app_report, request.path_params["organ_id"])
        except (BodyError, ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
            message = str(error) if isinstance(error, ValueError) else "无法读取器官 App 状态"
            return JSONResponse({"error": message}, status_code=409)
        return JSONResponse(report, headers={"Cache-Control": "no-store"})

    def control_installed_app(organ_id, app, operation, boot_id, generation):
        if operation not in ("start", "stop", "switch"):
            raise ValueError("未知 App 操作")
        state = board_app_report(organ_id)
        if state["child_locked"]:
            raise ValueError("器官童锁已开启")
        if (boot_id, generation) != (state["boot_id"], state["generation"]):
            raise ValueError("器官状态已变化，请重新选择 App")
        if app not in {entry["id"] for entry in state["apps"]}:
            raise ValueError("器官未确认此 App 已安装")
        result = board_app(organ_id, operation, app, boot_id=boot_id, generation=generation)
        if result.get("result") != "applied":
            raise ValueError(f"器官拒绝操作（{result.get('result', '未回执')}）")
        return result

    async def nervous_system_app_library(request):
        origin = request.headers.get("origin")
        if (request.url.hostname not in ("127.0.0.1", "localhost")
                or request.headers.get("x-spinal-app-library") != "1"
                or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")):
            return JSONResponse({"error": "仅允许脊髓本机页面访问 App 库"}, status_code=403)
        operation = request.path_params["operation"]
        def saved_workflows():
            runs = {}
            for run in workflow_tools.workflow_run_status()["runs"]:
                runs.setdefault(run["app_id"], run)
            return {"apps": [
                {"id": app["id"], "name": app["workflow"]["name"], "run": runs.get(app["id"])}
                for app in workflow_tools.workflow_app_list()["apps"] if not app["archived"]
            ]}

        def stop_workflow(run_id, expected_revision):
            run = workflow_tools.workflow_run_report(run_id, expected_revision, "stop", "用户在应用仓停止了后续步骤")
            return {key: run[key] for key in ("id", "status", "step", "revision")}

        def workflow_details(run_id):
            run = workflow_tools.workflow_runs.read(run_id)
            steps = [{"action": step["action"], "observations": [], "receipts": []}
                     for step in run["workflow"]["steps"]]
            attempts = {}
            for report in run["reports"]:
                index = report["step"]
                if not 0 <= index < len(steps):
                    continue
                if report.get("attempt_id"):
                    attempts[report["attempt_id"]] = index
                if report["observation"]:
                    steps[index]["observations"].append(report["observation"])
            for effect in run.get("effects", []):
                index = attempts.get(effect["attempt_id"])
                if index is not None:
                    steps[index]["receipts"].append({
                        "organ_id": effect["organ_id"], "action": effect["action"],
                        "receipt": effect.get("receipt"),
                    })
            return {"name": run["workflow"]["name"], "status": run["status"], "step": run["step"], "steps": steps}

        methods = {"list": library_tools.app_library_list, "check": library_tools.app_library_check, "install": library_tools.app_library_install,
                   "export": library_tools.app_library_export, "import": library_tools.app_library_import,
                   "sources": library_tools.app_release_sources, "releases": library_tools.app_release_list, "fetch": library_tools.app_library_fetch,
                   "workflows": saved_workflows, "workflow-stop": stop_workflow,
                   "workflow-details": workflow_details,
                   "trust-prepare": library_tools.app_library_trust_prepare, "trust-apply": library_tools.app_library_trust_apply,
                   "control": control_installed_app}
        if operation not in methods:
            return JSONResponse({"error": "未知 App 库操作"}, status_code=404)
        try:
            args = {}
            if operation not in ("list", "sources", "workflows"):
                size = int(request.headers.get("content-length", 0))
                if not 0 < size <= (96 * 1024 if operation == "import" else 4096):
                    raise ValueError("请求大小无效")
                args = await request.json()
                if not isinstance(args, dict):
                    raise ValueError("请求格式无效")
            result = await run_in_threadpool(methods[operation], **args)
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except (BodyError, TypeError, ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
            return JSONResponse({"error": str(error) if isinstance(error, ValueError) else "无法读取发布包或联系器官"},
                                status_code=409)

    app.add_route("/nervous-system/app-library/{operation}", nervous_system_app_library, methods=["POST"])
    app.add_route("/nervous-system/board-apps/{organ_id}", nervous_system_board_apps, methods=["POST"])
    app.add_route("/nervous-system/", nervous_system_page)
    app.add_route("/nervous-system/canvas/", nervous_system_canvas)
    app.add_route("/nervous-system/activity", nervous_system_activity)
    app.add_route("/nervous-system/runtime-update/{action}", nervous_system_runtime_update, methods=["POST"])
    app.add_route("/nervous-system/profile/{action}", nervous_system_profile, methods=["POST"])
    app.add_route("/nervous-system/snapshot", nervous_system_snapshot)
    app.add_route("/nervous-system/scan", nervous_system_scan, methods=["POST"])
    app.add_route("/nervous-system/setup", nervous_system_usb_setup, methods=["GET"])
    app.add_route("/nervous-system/setup/first-install", nervous_system_stage_first_install, methods=["POST"])
    app.add_route("/nervous-system/setup/write-first-install", nervous_system_write_first_install, methods=["POST"])
    app.add_route("/nervous-system/setup/first-install-progress", nervous_system_first_install_progress, methods=["GET"])
    app.add_route("/nervous-system/setup/restore-usb", nervous_system_restore_usb, methods=["POST"])
    mount_lcd_stream(app, registry)
    if configure_app:
        configure_app(app, commands, registry)
        if "pet_task_messages" in commands:
            mcp_only(commands["pet_task_messages"])

    def shutdown():
        subscriptions.close()
        workflow_tools.reflexes.close()

    return SessionActivity(app, registry, shutdown)
