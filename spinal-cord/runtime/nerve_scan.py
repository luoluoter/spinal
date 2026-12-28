"""Refresh configured neural links and project the results as a traversable graph."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import ipaddress
import json
import re
import socket
import subprocess
import sys
from uuid import uuid4

from body.client import BodyError, SPINAL_PROTOCOL_VERSION

import ganglion_scan
from hippocampus import annotate_deployment
from organ_contract import profiles
import relay
from gateway_client import request
from organs import usb_discovery_ids
from preview_control import remote_json
from yolo_organ import ORGAN_ID as YOLO_ORGAN_ID


def gateway_reachable(endpoint):
    host, port = endpoint.rsplit(":", 1)
    try:
        with socket.create_connection((host, int(port)), timeout=2):
            return True
    except (OSError, ValueError):
        return False


def identify_devices(devices, links, usb_paths):
    """Collapse routes only when they report the same USB hardware identity."""
    groups = {}
    for device in devices:
        serial = device.get("usb_identity") or usb_paths.get(device["node_id"], "")
        hardware_id = serial.upper() if serial.startswith("usb:") else ""
        if hardware_id:
            groups.setdefault(hardware_id, []).append(device)

    aliases = {}
    for hardware_id, members in groups.items():
        canonical = max(members, key=lambda item: (
            item["node_id"].startswith("organ:") and bool(item.get("usb_identity")),
            item["state"] == "ready", item["node_id"].startswith("organ:"),
        ))
        if any(item["state"] == "ready" for item in members):
            canonical["state"] = "ready"
        receipt = next((item for item in members if item.get("board_ack")), None)
        if receipt and not canonical.get("board_ack"):
            for field in ("board_ack", "detail", "firmware_version", "spinal_protocol_version",
                          "protocol_alignment"):
                if field in receipt:
                    canonical[field] = receipt[field]
        canonical["hardware_id"] = hardware_id.replace("USB:", "usb:", 1)
        canonical["aliases"] = [item["node_id"] for item in members if item is not canonical]
        aliases.update({alias: canonical["node_id"] for alias in canonical["aliases"]})

    for link in links:
        if link["to"] in aliases:
            link["alias"] = link["to"]
            link["to"] = aliases[link["to"]]
        protocol = link["protocol"].lower()
        if any(name in protocol for name in ("wi-fi", "wifi", "ble", "bluetooth")):
            link["medium"] = "wireless"
        elif "usb" in protocol or "ethernet" in protocol:
            link["medium"] = "wired"
        else:
            link["medium"] = "unspecified"
    return [item for item in devices if item["node_id"] not in aliases]


def observe_relay_usb(devices, links, known_usb, observations):
    """Record physical USB presence independently of the gateway and board ACK."""
    by_serial = {}
    for device in devices:
        identity = device.get("identity")
        serial = device.get("usb_identity") or known_usb.get(identity)
        if serial:
            by_serial.setdefault(serial.upper(), []).append(device)
    for address, paths in observations:
        host = f"host:{address}"
        for path in paths:
            match = re.search(r"_((?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})(?:-if[0-9]+)?$", path)
            if not match:
                continue
            for device in by_serial.get(f"USB:{match[1].upper()}", ()):
                identity = device["identity"]
                link = next((link for link in links if link["from"] == host and link["to"] == identity
                             and link["protocol"] == "USB" and link.get("endpoint") == path), None)
                if link is None:
                    links.append({"from": host, "to": identity, "protocol": "USB", "purpose": "observation",
                                  "state": "detected", "endpoint": path})
                elif link["state"] != "verified":
                    link["state"] = "detected"
                if device["state"] != "ready":
                    device.update(state="detected", detail="远端主机已枚举 USB，板端 ACK 待核验",
                                  observed_via=host, transport="USB")



def project_serial_ports(graph, devices, relay_observations, history=None):
    """Keep physical serial endpoints visible independently of board verification."""
    ports = {}
    hosts = {"spinal-cord", *(host["id"] for host in graph["hosts"])}
    links = graph["links"]
    by_node = {device["node_id"]: device for device in devices}

    def line_head(host, path):
        key = host, path
        if key not in ports:
            node_id = f"serial:{host}:{path}"
            ports[key] = {"id": node_id, "parent": host, "name": path.rsplit("/", 1)[-1],
                          "path": path, "kind": "serial-port"}
            graph["components"].append(ports[key])
        return ports[key]["id"]

    for address, paths in relay_observations:
        host = f"host:{address}"
        if host in hosts:
            for path in paths:
                if isinstance(path, str) and path.startswith("/dev/"):
                    line_head(host, path)
    if history is None:
        history = {}
    attached = set()
    registered = {node: device for node, device in by_node.items()
                  if str(device.get("identity") or "").startswith("organ:")}
    current = set()
    for link in links:
        device = by_node.get(link["to"])
        endpoint = link.get("endpoint") or (device or {}).get("path")
        if isinstance(endpoint, str) and ":/dev/" in endpoint:
            endpoint = endpoint[endpoint.index(":/dev/") + 1:]
        if (link["from"] not in hosts or link["protocol"] != "USB" or
                not isinstance(endpoint, str) or not endpoint.startswith("/dev/")):
            continue
        host = link["from"]
        link["from"] = line_head(host, endpoint)
        attached.add(link["from"])
        if link.get("state") == "verified":
            ports[host, endpoint]["state"] = "verified"
        if device is not None:
            bound = (str(device.get("identity") or "").startswith("organ:") and
                     device.get("binding_state") != "unbound")
            if bound:
                current.add(link["to"])
                if link.get("state") == "verified" or link["to"] not in history:
                    history[link["to"]] = (host, endpoint)
            if device.get("board_ack") and device.get("protocol_alignment") != "mismatch":
                device["organ_state"] = "自体器官" if bound else "异体器官"
            elif bound:
                offline = link.get("state") in ("offline", "unavailable") or device.get("state") == "offline"
                if offline:
                    link["state"] = "offline"
                    ports[host, endpoint].update(state="offline", subtitle="离线")
                device["organ_state"] = "器官异常 · 离线" if offline else "器官异常"
            else:
                device["organ_state"] = "无法识别"

    for node, (host, endpoint) in list(history.items()):
        device = registered.get(node)
        if device is None or node in current:
            continue
        if host not in hosts:
            continue
        head = line_head(host, endpoint)
        attached.add(head)
        ports[host, endpoint].update(state="offline", subtitle="离线")
        links.append({"from": head, "to": node, "protocol": "USB", "state": "offline",
                      "purpose": "observation", "endpoint": endpoint})
        device["serial_history"] = True
        if not device.get("board_ack"):
            device.update(state="offline", organ_state="器官异常 · 离线")
    for port in ports.values():
        if port["id"] not in attached:
            port["subtitle"] = "无法识别"
        links.append({"from": port["parent"], "to": port["id"], "protocol": "USB",
                      "purpose": "observation", "state": port.get("state", "detected"), "endpoint": port["path"]})

def display_hardware_id(source):
    try:
        with request(source, "status") as response:
            value = json.load(response)
        if isinstance(value, dict) and value.get("online"):
            hardware_id = value.get("hardware_id")
            if isinstance(hardware_id, str) and re.fullmatch(r"[0-9a-fA-F]{12}", hardware_id):
                return hardware_id
    except (OSError, ValueError):
        pass
    return None


def gateway_ack(source):
    try:
        with request(source, "v1/probe", timeout=3) as response:
            return json.load(response)
    except (OSError, ValueError, KeyError):
        return False


def record_board_ack(item, identity, links, receipt):
    acknowledged = isinstance(receipt, dict) and receipt.get("acknowledged") is True
    item["board_ack"] = acknowledged
    item.pop("firmware_version", None)
    item.pop("spinal_protocol_version", None)
    item["protocol_alignment"] = "unknown"
    if acknowledged:
        item.update(state="ready", detail="已收到本次板端 ACK")
        version = receipt.get("firmware_version")
        if isinstance(version, str) and 0 < len(version) <= 31 and version.isascii() and version.isprintable():
            item["firmware_version"] = version
        board_version = receipt.get("spinal_protocol_version")
        if isinstance(board_version, str) and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){2}", board_version):
            item["spinal_protocol_version"] = board_version
            item["protocol_alignment"] = "aligned" if board_version == SPINAL_PROTOCOL_VERSION else "mismatch"
        for link in links:
            if (link["to"] == identity and link["purpose"] in ("device", "placement")
                    and item.get("path") and link.get("endpoint") == item["path"]):
                link["state"] = "verified"
        return
    if item["state"] == "ready":
        item.update(state="pending", detail=("USB 已连接 · 等待板端 ACK"
                                             if item.get("transport") == "USB"
                                             else "未收到本次板端 ACK"))
    for link in links:
        if link["to"] == identity and link["state"] == "verified":
            link["state"] = "pending"


def lcd_ack(registry, organ_id, owner):
    try:
        if owner:
            result = remote_json(owner["ssh_target"], [
                "curl", "-fsS", "--max-time", "4", "-H", "X-Spinal-Command: 1",
                "-H", "Content-Type: application/json", "--data-binary", "@-",
                f"http://127.0.0.1:{owner['spinal_port']}/v1/commands/lcd147_probe_ack",
            ], json.dumps({"organ_id": organ_id}))
        else:
            result = registry.lcd_input(organ_id).board_command("probe", None, 0)
        return result
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError):
        return False


def sticky_ack(registry, organ_id):
    try:
        return registry.sticky_request(organ_id, "probe")
    except (BodyError, OSError, ValueError, TimeoutError):
        return False


def mac_network(interface, destination):
    try:
        config = subprocess.check_output(["/sbin/ifconfig", interface], text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return {}
    addresses = []
    for address, mask in re.findall(r"^\s*inet (\S+) netmask (0x[0-9a-fA-F]+)", config, re.M):
        try:
            addresses.append(ipaddress.ip_interface(f"{address}/{ipaddress.IPv4Address(int(mask, 16))}"))
        except ValueError:
            continue
    direct = [entry for entry in addresses if ipaddress.ip_address(destination) in entry.network]
    found = direct or addresses
    if len(found) == 1 and ipaddress.ip_address(destination).version == found[0].version:
        return {"source_address": str(found[0].ip), "source_network": str(found[0].network)}
    return {}


def observe_local_interfaces(graph):
    """Observe the Mac's egress interface, without guessing subsequent hops."""
    if sys.platform != "darwin":
        return
    try:
        ports = subprocess.check_output(
            ["/usr/sbin/networksetup", "-listallhardwareports"], text=True, timeout=2
        )
    except (OSError, subprocess.SubprocessError):
        return
    media = {
        interface: "wifi" if port == "Wi-Fi" else "lan"
        for port, interface in re.findall(r"^Hardware Port: ([^\n]+)\nDevice: (\S+)", ports, re.M)
        if port == "Wi-Fi" or "Ethernet" in port
    }
    hosts = {host["id"]: host["address"] for host in graph["hosts"]}
    observed = {}
    networks = {}
    for link in graph["links"]:
        target = link["to"]
        if link["from"] != "spinal-cord" or target not in hosts or link["protocol"] == "unbound":
            continue
        if target not in observed:
            observed[target] = None
            try:
                address = str(ipaddress.ip_address(hosts[target]))
                route = subprocess.check_output(["/sbin/route", "-n", "get", address],
                                                text=True, timeout=2, stderr=subprocess.DEVNULL)
                interface = re.search(r"^\s*interface:\s+(\S+)", route, re.M)
                if interface and interface[1] in media:
                    gateway = re.search(r"^\s*gateway:\s+(\S+)", route, re.M)
                    network = mac_network(interface[1], address)
                    if gateway:
                        try:
                            network["route_gateway"] = str(ipaddress.ip_address(gateway[1]))
                        except ValueError:
                            pass
                    networks[target] = {"target_address": address, **network}
                    observed[target] = interface[1], media[interface[1]]
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
        if observed[target]:
            interface, medium = observed[target]
            link.update(transport_medium=medium, local_interface=interface,
                        medium="wireless" if medium == "wifi" else "wired",
                        medium_evidence="local-route", **networks[target])


def remote_interface(ssh_target, address):
    script = """import ipaddress, json, subprocess, sys
from pathlib import Path
route = json.loads(subprocess.check_output(["ip", "-j", "route", "get", sys.argv[1]]))[0]
name = route["dev"]
path = Path("/sys/class/net") / name
medium = None
if (path / "wireless").exists() or (path / "phy80211").exists():
    medium = "wifi"
elif (path / "device").exists() and (path / "type").read_text().strip() == "1":
    medium = "lan"
source = route.get("prefsrc") or route.get("src")
report = {"interface": name, "medium": medium, "target_address": sys.argv[1]}
if route.get("gateway"):
    report["route_gateway"] = route["gateway"]
if source:
    report["source_address"] = source
    addresses = json.loads(subprocess.check_output(["ip", "-j", "address", "show", "dev", name]))
    for entry in addresses[0].get("addr_info", []):
        if entry["local"] == source:
            report["source_network"] = str(ipaddress.ip_interface(f'{source}/{entry["prefixlen"]}').network)
            break
print(json.dumps(report))
"""
    try:
        address = str(ipaddress.ip_address(address))
        receipt = remote_json(ssh_target, ["python3", "-c", script, address], timeout=5)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    return receipt if isinstance(receipt, dict) else {}


def observe_remote_interfaces(graph, ganglions):
    hosts = {host["id"]: host for host in graph["hosts"]}
    targets = {host["id"]: host["sshTarget"] for host in hosts.values() if host.get("sshTarget")}
    targets.update({f"host:{config['address']}": config["ssh_target"] for config in ganglions.values()})
    links = [link for link in graph["links"] if link["from"] in targets and link["to"] in hosts
             and link["from"] != link["to"] and link["protocol"] in ("SSH", "TCP", "HTTPS")]
    pairs = {(link["from"], link["to"]) for link in links}
    if not pairs:
        return
    with ThreadPoolExecutor(max_workers=min(len(pairs), 8)) as pool:
        results = {pair: pool.submit(remote_interface, targets[pair[0]], hosts[pair[1]]["address"])
                   for pair in pairs}
        for link in links:
            receipt = results[(link["from"], link["to"])].result()
            medium, interface = receipt.get("medium"), receipt.get("interface")
            if medium in ("wifi", "lan") and isinstance(interface, str):
                link.update(transport_medium=medium, source_interface=interface,
                            medium="wireless" if medium == "wifi" else "wired",
                            medium_evidence="remote-route",
                            **{key: receipt[key] for key in ("source_address", "source_network",
                                                            "route_gateway", "target_address")
                               if isinstance(receipt.get(key), str)})


def observe_lcd_mouse(devices, graph, pointer_is_active):
    """Correlate the stock LCD147 mouse's public BLE address with its board serial."""
    if sys.platform != "darwin" or not any(item.get("kind") == "lcd147" for item in devices):
        return
    try:
        payload = json.loads(subprocess.check_output(
            ["/usr/sbin/system_profiler", "SPBluetoothDataType", "-json"],
            text=True, timeout=4, stderr=subprocess.DEVNULL
        ))
    except (OSError, ValueError, subprocess.SubprocessError):
        return
    mice = {}
    for controller in payload.get("SPBluetoothDataType", []):
        for entries in controller.get("device_connected", []):
            info = entries.get("LCD147 Mouse")
            if info and info.get("device_minorType") == "Mouse":
                mice[info.get("device_address", "").upper()] = info
    for device in devices:
        serial = device.get("hardware_id") or device.get("usb_identity", "")
        if device.get("kind") != "lcd147" or not re.fullmatch(
                r"usb:(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", serial):
            continue
        octets = serial.removeprefix("usb:").upper().split(":")
        # ESP32-S3 build uses four universal MACs. Public BT is base + 2 in the last octet.
        octets[-1] = f"{(int(octets[-1], 16) + 2) & 0xff:02X}"
        address = ":".join(octets)
        if address in mice and pointer_is_active(device["node_id"].removeprefix("organ:")):
            graph["links"].append({"from": "spinal-cord", "to": device["node_id"], "protocol": "BLE · HID",
                                   "purpose": "hid", "state": "verified", "endpoint": f"ble:{address}",
                                   "medium": "wireless", "transport_medium": "ble",
                                   "medium_evidence": "macos-bluetooth"})


def lcd_pointer_active(registry, organ_id, owner):
    try:
        if owner:
            state = remote_json(owner["ssh_target"], [
                "curl", "-fsS", "--max-time", "4", "-H", "X-Spinal-Command: 1",
                "-H", "Content-Type: application/json", "--data-binary", "@-",
                f"http://127.0.0.1:{owner['spinal_port']}/v1/commands/lcd147_board_app",
            ], json.dumps({"organ_id": organ_id, "operation": "status"}), timeout=5)
        else:
            state = registry.lcd_input(organ_id).board_command("status", None, 0)
        return isinstance(state, dict) and state.get("result") == "applied" and state.get("active") == 3
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError):
        return False



def setup_candidates(devices):
    """Derive first-time setup guidance from the current scan evidence."""
    result = []
    for device in devices:
        identity = device.get("identity") or ""
        registered = identity.startswith("organ:") and not device.get("observed_via")
        unbound = device.get("binding_state") == "unbound"
        acknowledged = not device.get("observed_via") and device.get("board_ack") is True
        alignment = device.get("protocol_alignment", "unknown") if acknowledged else "unknown"
        if device.get("usb_serial_conflict"):
            state = "usb_serial_conflict"
            message = "多台 USB 设备报告相同序列号。请拔掉其他设备，只留下你要接入的那一台，再扫描。"
        elif device.get("transport") == "USB" and device.get("state") == "busy":
            state = "usb_in_use"
            message = "这台设备的 USB 连接正在被另一个程序使用。请让该程序释放设备，再重新扫描。"
        elif acknowledged and alignment == "mismatch":
            state = "check_protocol"
            message = "板端已应答，但协议版本不同。先核对板型和兼容固件。"
        elif unbound:
            state = "reconnect"
            message = "已保存设备登记。请确认实物和连接，再接回这个器官。"
        elif registered and device.get("state") == "offline" and device.get("usb_identity") and not device.get("transport"):
            state = "replace_usb"
            message = "原 USB 设备离线。若已更换设备，可确认接回同型号的新设备。"
        elif registered or device.get("transport") != "USB":
            continue
        elif device.get("kind") == "xiao-hand":
            state = "boot_log_observed"
            message = "已读到 XIAO Hand 原型固件的日志。可按板型指南核对舵机状态；当前无需再次写入空白板。"
        elif not device.get("kind"):
            state = "identify_device"
            message = "发现一个 USB 端口。请先核对设备型号和数据线。"
        elif (device.get("state") == "ready" and not device.get("observed_via")
              and not (identity or device.get("hardware_id"))):
            state = "usb_identity_unavailable"
            message = "已识别设备型号，但这条 USB 连接没有可用于绑定的设备标识。请让 AI 检查是否支持直连或其他接入方式。"
        elif acknowledged and device.get("hardware_id") and alignment == "aligned":
            state = "confirm_device"
            message = "已核验板型和本次应答。请确认这是你要接入的设备。"
        else:
            state = "verify_connection"
            message = "发现设备线索。请核对供电和连接，再扫描一次。"
        result.append({
            "node_id": device["node_id"],
            "name": device.get("name") or "USB 设备",
            "kind": device.get("kind"),
            "path": device.get("path"),
            "state": state,
            "message": message,
            "board_ack": acknowledged,
            "protocol_alignment": alignment,
            **({"previous_usb_identity": device["usb_identity"]} if state == "replace_usb" else {}),
            **({"organ_id": identity.removeprefix("organ:")} if registered else {}),
        })
    return result


def add_usb_setup_choices(candidates, registry):
    with registry.lock:
        store = registry.organs
        reserved = registry.adapters.sources.keys() | registry.adapters.local.keys()
        local = [device for _, device in registry.devices.values()
                 if device.get("identity") and device["state"] == "ready" and device.get("kind")]
        identities = Counter(device["identity"] for device in local)
        choices = {}
        for device in local:
            identity, kind = device["identity"], device["kind"]
            if not identity.startswith("usb:") or identities[identity] != 1:
                continue
            for discovered_id in usb_discovery_ids(kind, identity):
                if discovered_id not in reserved and store.is_usb_discovery(discovered_id, identity, kind):
                    choices.setdefault(kind, []).append({
                        "discovered_id": discovered_id, "usb_identity": identity,
                        "path": device["path"], "name": device["name"],
                    })
        for candidate in candidates:
            target = candidate.get("organ_id")
            previous_identity = candidate.get("previous_usb_identity")
            if previous_identity in registry.usb_serial_conflicts:
                candidate["message"] = "原设备的 USB 标识有冲突，请先核对实物并解除冲突，再决定是否替换。"
            if (candidate["state"] in ("reconnect", "replace_usb") and target not in reserved
                    and not (previous_identity and registry.usb_identity_present(previous_identity))
                    and not any(target in sources for sources in (store.cameras, store.displays, store.imus))):
                candidate["usb_choices"] = choices.get(candidate["kind"], [])


def local_usb_setup(registry):
    """Show local discovery without probing remote links or opening USB ports."""
    with registry.lock:
        local = [{**device} for _, device in registry.devices.values()]
        local_setup_ids = {item["path"]: item["setup_id"] for item in local if item.get("setup_id")}
        ready_paths = {item["path"]: item["identity"] for item in local if item["state"] == "ready"}
        devices = registry.organs.snapshot(local)
        for device in devices:
            identity = device.get("identity") or ""
            device["node_id"] = identity or f"detected:{device['path']}"
        discovered = [
            {
                "node_id": device["node_id"], "name": device["name"], "path": device["path"],
                "state": "usb_ready",
                "organ_id": device["node_id"].removeprefix("organ:"), "kind": device["kind"],
                "message": "已自动接入。可以让 AI 试用；如果这是以前的设备，可在下方接回原来的器官。",
            }
            for device in devices if device.get("state") == "ready" and device.get("usb_identity")
            and device.get("transport") == "USB"
            and ready_paths.get(device["path"]) == device["usb_identity"]
            and registry.organs.is_usb_discovery(device["node_id"].removeprefix("organ:"),
                                                device["usb_identity"], device["kind"])
        ]
    candidates = setup_candidates(devices)
    for candidate in candidates:
        if candidate["state"] == "identify_device" and candidate.get("path") in local_setup_ids:
            candidate["setup_id"] = local_setup_ids[candidate["path"]]
    add_usb_setup_choices(candidates, registry)
    return {"setup_candidates": discovered + candidates}


def scan_network(registry):
    started_at = datetime.now(timezone.utc).isoformat()
    detector = registry.adapters.local.get(YOLO_ORGAN_ID)
    if detector:
        detector.probe()
    with registry.lock:
        records = list(registry.organs.records.items())
        usb_paths = {}
        for sources in (registry.organs.cameras, registry.organs.imus, registry.organs.displays):
            for organ_id, source in sources.items():
                match = re.search(r"_((?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})(?:-if[0-9]+)?$",
                                  source.get("usb_device") or "")
                if match:
                    usb_paths[f"organ:{organ_id}"] = f"usb:{match[1]}"
        displays = dict(registry.organs.displays)
        cameras = dict(registry.organs.cameras)
        camera_usb_ids = {record.get("usb_identity") for _, record in records
                          if record["kind"] == "xiao-cam" and record.get("usb_identity")}
        local_cameras = {path for path, (_, item) in registry.devices.items()
                         if item.get("kind") == "xiao-cam" or item.get("identity") in camera_usb_ids}
        adapters = list(registry.adapters.sources)
        relays = list(registry.relays)
    ganglions = ganglion_scan.registrations(registry.settings)
    with ThreadPoolExecutor(max_workers=8) as pool:
        ganglion_probes = {key: pool.submit(ganglion_scan.probe, key, config["ssh_target"])
                           for key, config in ganglions.items()}
        camera_probes = {path: pool.submit(registry.probe_usb_camera, path) for path in local_cameras}
        jobs = [pool.submit(registry.organs.check_one, registry, *record) for record in records]
        jobs += [pool.submit(registry.adapters.check_one, registry, organ_id) for organ_id in adapters]
        for adapter in registry.adapters.local.values():
            av = getattr(adapter, "av", None)
            if av:
                jobs.append(pool.submit(av.probe))
        remote = {target: pool.submit(relay.refresh, registry, target) for target in relays}
        for job in jobs:
            job.result()
        inventories = {target: job.result() for target, job in remote.items()}

        for probe in camera_probes.values():
            probe.result()
        snapshot = registry.snapshot()
        graph = snapshot["topology"]
        owners = {item["organ_id"]: item for item in snapshot["organ_routes"]}
        ready_lcds = {item["identity"]: item for item in snapshot["devices"]
                      if item.get("kind") == "lcd147" and item.get("identity") and item["state"] == "ready"}
        probes = {identity: pool.submit(lcd_ack, registry, identity.removeprefix("organ:"),
                                       owners.get(identity.removeprefix("organ:")))
                  for identity in ready_lcds}
        physical = {identity: (ready_lcds[identity], probe) for identity, probe in probes.items()}
        for device in snapshot["devices"]:
            identity = device.get("identity") or ""
            kind = device.get("kind")
            sources = {"ee05": displays, "xiao-cam": cameras}.get(kind, {})
            source = sources.get(identity.removeprefix("organ:"))
            if kind == "sticky":
                if "board_receipt" in device:
                    record_board_ack(device, identity, graph["links"], device.pop("board_receipt"))
                elif identity.startswith("organ:") and device["state"] == "ready":
                    physical[identity] = device, pool.submit(sticky_ack, registry, identity.removeprefix("organ:"))
                else:
                    record_board_ack(device, identity, graph["links"], False)
            if kind in ("ee05", "xiao-cam"):
                if kind == "xiao-cam" and device["path"] in local_cameras:
                    physical[identity] = device, camera_probes[device["path"]]
                elif source:
                    physical[identity] = device, pool.submit(gateway_ack, source)
                else:
                    record_board_ack(device, identity, graph["links"], False)
        for adapter in snapshot["capability_organs"]:
            organ_id = adapter["organ_id"]
            source = registry.adapters.sources.get(organ_id)
            if source and adapter.get("adapter_reachable") and any(
                    cap["id"] == "device.settings@1" for cap in adapter["capabilities"]):
                physical[f"organ:{organ_id}"] = adapter, pool.submit(gateway_ack, source)
        for identity, (item, probe) in physical.items():
            record_board_ack(item, identity, graph["links"], probe.result())
        with registry.lock:
            relay_usb_paths = list(registry.relay_usb_paths.values())
        online_displays = {device["identity"].removeprefix("organ:"): displays[device["identity"].removeprefix("organ:")]
                           for device in snapshot["devices"]
                           if device.get("kind") == "ee05" and device.get("routeActive")
                           and device["identity"].removeprefix("organ:") in displays}
        hardware_ids = {organ_id: hardware_id for organ_id, hardware_id in
                        zip(online_displays, pool.map(display_hardware_id, online_displays.values()))
                        if hardware_id}
        for organ_id, hardware_id in hardware_ids.items():
            usb_paths[f"organ:{organ_id}"] = "usb:" + ":".join(
                hardware_id[i:i + 2] for i in range(0, 12, 2))
        observe_relay_usb(snapshot["devices"], graph["links"], usb_paths, relay_usb_paths)
        services = [service for link in graph["links"] for service in link.get("services", [])]
        pending = {service["endpoint"] for service in services if service["state"] != "verified"}
        reachability = dict(zip(sorted(pending), pool.map(gateway_reachable, sorted(pending))))
    for link in graph["links"]:
        for service in link.get("services", []):
            service["gateway_reachability"] = (
                "reachable" if service["state"] == "verified" or reachability.get(service["endpoint"])
                else "unreachable"
            )
        if link.get("services") and link["state"] != "verified":
            link["state"] = ("reachable" if any(s["gateway_reachability"] == "reachable"
                                               for s in link["services"]) else "unavailable")
    for key, config in ganglions.items():
        reply = ganglion_probes[key].result()
        with registry.lock:
            ganglion_scan.record_observation(registry, key, config, reply)
        ganglion_scan.annotate(graph, key, config, reply)
    graph["components"].append({"id": "component:hippocampus", "name": "海马体",
                                "parent": "spinal-cord", "kind": "signal-history",
                                "deployment_profile": annotate_deployment(registry.settings, graph["hosts"])})

    # Include organs exposed only by the relay. Keep an explicit origin when
    # their physical attachment is visible only to that relay.
    known = {device["identity"] for device in snapshot["devices"] if device["identity"]}
    known.update(f"organ:{adapter['organ_id']}" for adapter in snapshot["capability_organs"])
    for host in graph["hosts"]:
        target = host.get("sshTarget")
        for device in inventories.get(target, []):
            identity = device.get("identity")
            if identity in known:
                continue
            node_id = f"{host['id']}/{identity or device['path']}"
            snapshot["devices"].append({**device, "node_id": node_id, "observed_via": host["id"]})
            if device.get("transport") and device.get("transport") != "unbound":
                graph["links"].append({"from": host["id"], "to": node_id, "purpose": "observation",
                                       "protocol": device["transport"],
                                       "state": "detected" if device["state"] in ("ready", "detected") else device["state"]})
    # Registry entries can exist without an observed or configured route.
    represented = {link["to"] for link in graph["links"]}
    for device in snapshot["devices"]:
        node_id = device.get("node_id") or device["identity"] or f"detected:{device['path']}"
        device["node_id"] = node_id
        if (node_id not in represented and not device.get("observed_via") and
                device.get("transport") == "USB" and device["state"] in ("ready", "detected")):
            graph["links"].append({"from": "spinal-cord", "to": node_id, "purpose": "observation",
                                   "protocol": "USB", "state": "detected", "endpoint": device["path"]})
    snapshot["devices"] = identify_devices(snapshot["devices"], graph["links"], usb_paths)
    usb_routes = {(link["from"], link["to"], link.get("endpoint")) for link in graph["links"]
                  if link["protocol"] == "USB" and link["purpose"] == "device"
                  and link["state"] in ("detected", "verified")}
    graph["links"] = [link for link in graph["links"]
                      if not (link["protocol"] == "USB" and link["purpose"] == "observation"
                              and (link["from"], link["to"], link.get("endpoint")) in usb_routes)]
    observe_local_interfaces(graph)
    observe_remote_interfaces(graph, ganglions)
    observe_lcd_mouse(snapshot["devices"], graph,
                      lambda organ_id: lcd_pointer_active(registry, organ_id, owners.get(organ_id)))
    with registry.lock:
        project_serial_ports(graph, snapshot["devices"], relay_usb_paths, registry.serial_history)
    snapshot["organ_profiles"] = profiles(
        snapshot["devices"], snapshot["capability_organs"], snapshot.get("gateway_organs", []),
        {"organ:" + key: value for key, value in owners.items()})
    candidates = setup_candidates(snapshot["devices"])
    add_usb_setup_choices(candidates, registry)
    return {"scan_id": uuid4().hex, "started_at": started_at,
            "spinal_protocol_version": SPINAL_PROTOCOL_VERSION,
            "finished_at": datetime.now(timezone.utc).isoformat(), **snapshot,
            "setup_candidates": candidates}
