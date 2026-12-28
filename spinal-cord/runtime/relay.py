"""Enroll and observe a user-selected Linux relay over its existing SSH login."""
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import shlex
import subprocess
from threading import Lock, Thread
import time
from organs import write_private_json
from organ_contract import local_displays


def enroll(registry, target, spinal_port=None):
    if not isinstance(target, str) or not re.fullmatch(r"(?:[\w][\w.-]*@)?[a-zA-Z0-9][a-zA-Z0-9.-]{0,100}", target, re.ASCII):
        raise ValueError("请输入 SSH 主机名或 用户@主机")
    if spinal_port is not None and (type(spinal_port) is not int or not 0 < spinal_port <= 65535):
        raise ValueError("远端脊髓端口必须是 1 到 65535 的整数")
    with registry.lock:
        existing = registry.relays.get(target)
        if existing is not None:
            previous = existing.get("spinal_port")
            if spinal_port is None or spinal_port == previous:
                return
            if previous is not None:
                raise ValueError("中继已经配置了不同的脊髓端口，请先核对现有设备连接")
            save(registry, {**registry.relays, target: {**existing, "spinal_port": spinal_port}})
            return
        config = {"spinal_port": spinal_port} if spinal_port is not None else {}
        updated = {**registry.relays, target: config}
        save(registry, updated)
        registry.event("SSH", f"已添加中继大脑 · {target}")
    Thread(target=watch, args=(registry, target), daemon=True).start()


def save(registry, updated):
    write_private_json(registry.relay_path, updated)
    registry.relays = updated


def refresh_owned_organs(registry, target, port):
    command = shlex.join(["curl", "--max-time", "2", "-fsS",
                          f"http://127.0.0.1:{port}/v1/commands/list_organs",
                          "-H", "X-Spinal-Command: 1", "-H", "Content-Type: application/json", "-d", "{}"])
    result = subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                             "-oConnectTimeout=3", target, command], capture_output=True, timeout=5, check=True)
    snapshot = json.loads(result.stdout)
    devices = snapshot["devices"]
    now = time.monotonic()
    owned = {item["identity"]: {"device": item, "seen": now, "port": port}
             for item in local_displays(snapshot)}
    with registry.lock:
        registry.relay_owners[target] = owned
        registry.relay_owner_checks[target] = ("display_reported" if owned else "no_ready_display", now)
    return devices


def refresh(registry, target):
    with registry.lock:
        lock = registry.relay_scan_locks.setdefault(target, Lock())
    with lock:
        return _refresh(registry, target)


def _refresh(registry, target):
    source = Path(__file__).with_name("remote_serial_probe.py").read_text()
    with registry.lock:
        port = registry.relays[target].get("spinal_port")
    inventory = []
    if type(port) is int and 0 < port <= 65535:
        try:
            inventory = refresh_owned_organs(registry, target, port)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            with registry.lock:
                registry.relay_owners.pop(target, None)
                registry.relay_owner_checks[target] = ("service_unreachable", time.monotonic())
    try:
        with registry.lock:
            address = registry.relays[target].get("address", target.split("@")[-1])
            store = registry.organs
            busy = [item["usb_device"] for group in (store.cameras, store.imus, store.displays)
                    for item in group.values()
                    if item.get("host") == address and item.get("usb_device")]
        options = [arg for path in busy for arg in ("--exclude", path)]
        command = shlex.join(["python3", "-", "--discover", *options])
        result = subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                                 "-oConnectTimeout=5", target, command], input=source, text=True,
                                capture_output=True, timeout=25)
        if result.returncode:
            raise ValueError((result.stderr.strip().splitlines() or ["SSH 探测失败"])[-1][:180])
        lines = result.stdout.splitlines()
        address = str(ipaddress.ip_address(next(line[12:] for line in lines if line.startswith("SPINAL_PEER "))))
        devices = json.loads(next(line[11:] for line in lines if line.startswith("SPINAL_USB ")))
        with registry.lock:
            if registry.relays[target].get("address") != address:
                save(registry, {**registry.relays, target: {**registry.relays[target], "address": address}})
            registry.relay_errors.pop(target, None)
            now = time.monotonic()
            registry.host_observations[address] = {"target": target, "seen": now}
            registry.relay_usb_paths[target] = (address, tuple(devices))
            sources = {s.get("usb_device"): key for group in (store.cameras, store.imus, store.displays)
                       for key, s in group.items() if s.get("host") == address}
            for path, observation in devices.items():
                receipt = observation.get("receipt") if isinstance(observation, dict) else None
                kind = observation.get("kind") if isinstance(observation, dict) else observation
                if not kind:
                    continue
                digest = hashlib.sha256(f"{address}:{path}".encode()).hexdigest()[:12]
                key = sources.get(path) or f"{kind}-{digest}"
                if key not in store.records:
                    store.register(key, kind, "", "")
                if store.records[key]["kind"] == kind:
                    store.observed[key] = (f"{target}:{path}", now, receipt.get("acknowledged", False), receipt) if receipt is not None else (f"{target}:{path}", now, True)
    except (OSError, ValueError, StopIteration, subprocess.TimeoutExpired) as error:
        with registry.lock:
            registry.relay_errors[target] = str(error) or "未收到探测结果"
            registry.host_observations.pop(address, None)
            registry.relay_usb_paths.pop(target, None)
    return inventory


def watch(registry, target):
    while not registry.stop.is_set():
        refresh(registry, target)
        registry.stop.wait(10)
