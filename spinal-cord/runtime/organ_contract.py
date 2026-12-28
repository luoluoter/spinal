"""Shared read model. Observations describe routes, never grant authority."""
import re
from collections import Counter
from uuid import uuid4

IDENTITY = re.compile(r"organ:([A-Za-z0-9][A-Za-z0-9_-]{0,79})")
OWNER_TTL = 40


def local_displays(snapshot):
    """Only accept a unique first-hand observation, never another relay's route."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("devices"), list):
        raise ValueError("无效的远端器官清单")
    downstream = {r["organ_id"] for r in snapshot.get("organ_routes", [])}
    devices = snapshot["devices"]
    if not all(isinstance(d, dict) for d in devices):
        raise ValueError("无效的远端器官记录")
    counts = Counter(d.get("identity") for d in devices)
    for d in devices:
        identity = d.get("identity")
        if not isinstance(identity, str):
            continue
        match = IDENTITY.fullmatch(identity)
        if not match or counts[identity] != 1 or match[1] in downstream or d.get("observed_via"):
            continue
        if d.get("kind") != "lcd147" or d.get("state") != "ready" or d.get("identified") is not True:
            continue
        path = d.get("path")
        if not isinstance(path, str) or not path:
            continue
        if d.get("transport") == "TCP" or (d.get("transport") == "USB" and
                path.startswith("/dev/") and str(d.get("usb_identity", "")).startswith("usb:")):
            yield d


def resolve_displays(devices, relays, observations, now):
    """Merge eligible routes into the snapshot without mutating the relay cache."""
    known = {d["identity"]: d for d in devices}
    owners = {}
    routes = {}
    for target, entries in observations.items():
        for identity, entry in entries.items():
            if 0 <= now - entry["seen"] < OWNER_TTL:
                owners.setdefault(identity, []).append((target, entry))
    for identity, candidates in owners.items():
        device = known.get(identity)
        if len(candidates) != 1 or (device and (device["state"] == "ready" or device.get("kind") != "lcd147")):
            continue
        target, entry = candidates[0]
        port = relays.get(target, {}).get("spinal_port")
        if type(port) is not int or not 0 < port <= 65535 or entry.get("port", port) != port:
            continue
        observed = entry["device"]
        if observed["identity"] != identity or observed.get("kind") != "lcd147":
            continue
        if device and device.get("usb_identity") and observed.get("transport") == "USB":
            if device["usb_identity"] != observed.get("usb_identity"):
                continue
        routes[identity] = {"organ_id": identity.removeprefix("organ:"), "kind": "lcd147",
                            "ssh_target": target, "spinal_port": port}
        fields = {**observed, "route": f"脊髓 → SSH → {target} → {observed['transport']}"}
        if device:
            fields["role"] = device.get("role", observed.get("role", ""))
            device.update(fields)
        else:
            devices.append(fields)
    return routes


def profiles(devices, adapters, gateways, routes):
    """Keep device and capability state independent even for the same logical ID."""
    index = {}

    def record(oid):
        return index.setdefault(oid, {"organ_id": oid, "connections": [], "capabilities": []})

    for d in devices:
        identity = d.get("identity")
        if not isinstance(identity, str) or not identity.startswith("organ:"):
            continue
        item = record(identity[6:])
        item.setdefault("kind", d.get("kind"))
        if d.get("observed_via"):
            item["connections"].append({"via": "observation", "owner": d["observed_via"],
                                        "transport": d.get("transport"), "state": "detected"})
            continue
        route = routes.get(identity)
        if isinstance(d.get("capabilities"), str):
            item["device_features"] = d["capabilities"]
        item["connections"].append({"via": "relay" if route else "device",
                                    "transport": d.get("transport"), "state": d.get("state"),
                                    **({"owner": route["ssh_target"]} if route else {})})
    for a in adapters:
        item = record(a["organ_id"])
        item.setdefault("kind", "adapter")
        item["connections"].append({"via": "adapter", "state": a["state"]})
        item["capabilities"] = [
            {"id": c["id"], "available": a["state"] == "ready" and c["available"] is True}
            for c in a["capabilities"]
        ]
    for g in gateways:
        item = record(g["organ_id"])
        item.setdefault("kind", "gateway")
        item["connections"].append({"via": "gateway", "state": g["state"]})
    return [index[key] for key in sorted(index)]


def execution_receipt(result, organ_id, operation, stage, request_id=None):
    """Controller evidence only. Never promote a submitted job to a completed action."""
    return {**result, "execution": {"request_id": request_id or uuid4().hex,
                                    "organ_id": organ_id, "operation": operation, "stage": stage}}
