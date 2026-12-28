"""Build physical host and link data from configured gateways and live evidence."""
import time

from organs import GATEWAY_LABEL


def physical_topology(organs, devices, observations, adapters=(), adapter_sources=None):
    hosts = {}
    links = []
    https_links = {}
    components = []
    gateway_adapters = {}
    direct_adapters = set()
    observed_hosts = {item["target"]: address for address, item in observations.items()}
    now = time.monotonic()

    def host(address, name):
        key = f"host:{address}"
        return hosts.setdefault(key, {"id": key, "name": name, "address": address})

    def gateway_link(parent, organ_id, source, ready, device_name=None):
        address = parent["address"]
        parent.setdefault("role", "cloud" if "base_url" in source else "ganglion")
        if source.get("gateway"):
            parent["name"] = source["gateway"]
        service = {"organ_id": organ_id, "endpoint": f"{address}:{source['port']}",
                   "state": "verified" if ready else "configured"}
        if "base_url" not in source:
            adapter_id = f"component:gateway:{parent['id']}:{organ_id}"
            service["adapter_id"] = adapter_id
        protocol = ("HTTPS · 云端" if "base_url" in source else
                    "HTTPS · SSH 转发" if source.get("forwarded_port") else "HTTPS")
        link = https_links.setdefault((parent["id"], protocol), {
            "from": "spinal-cord", "to": parent["id"], "protocol": protocol,
            "purpose": "capability", "state": "configured", "services": [],
        })
        matching = next((item for item in link["services"]
                         if item["organ_id"] == organ_id and item["endpoint"] == service["endpoint"]), None)
        if matching:
            if ready:
                matching["state"] = "verified"
        else:
            link["services"].append(service)
        if "adapter_id" in service:
            adapter_id = service["adapter_id"]
            adapter = gateway_adapters.get(adapter_id)
            if adapter is None:
                adapter = {"id": adapter_id, "name": f"{device_name or organ_id} 遥感适配器",
                           "kind": "remote-sensor-adapter", "parent": parent["id"],
                           "state": "unavailable"}
                gateway_adapters[adapter_id] = adapter
                components.append(adapter)
            if ready:
                adapter["state"] = "verified"
        if ready:
            link["state"] = "verified"

    for device in devices:
        if not device["identity"]:
            continue
        identity = device["identity"]
        organ_id = identity.removeprefix("organ:")
        if device.get("kind") == "mobile":
            address, _, _ = device["path"].rpartition(":")
            host_id = f"host:{organ_id}"
            hosts[host_id] = {
                "id": host_id, "name": device["role"] or "手机",
                "address": address, "role": "mobile", "state": device["state"],
            }
            components.append({
                "id": identity, "name": "Body App · 在线探测",
                "parent": host_id, "kind": "mobile-service", "state": device["state"],
            })
            continue
        source = organs.read_gateway(device.get("kind"), organ_id) or organs.displays.get(organ_id)
        observation = organs.observed.get(organ_id)
        attachment = observation[0] if observation else ""
        target, _, observed_path = attachment.partition(":")
        if source and source.get("direct_preview_url"):
            adapter_id = f"component:remote-sensor:{organ_id}"
            direct_adapters.add(organ_id)
            components.append({"id": adapter_id, "name": f"{device.get('name', organ_id)} 遥感适配器",
                               "parent": "spinal-cord", "kind": "remote-sensor-adapter"})
            links.extend((
                {"from": "spinal-cord", "to": adapter_id, "protocol": "进程内", "purpose": "adapter",
                 "state": "verified"},
                {"from": adapter_id, "to": identity, "protocol": "WebSocket · Ethernet", "purpose": "device",
                 "state": "verified" if organs.health.get(organ_id) else "unavailable",
                 "endpoint": source["direct_preview_url"], "evidence": "preview"},
            ))
            if source.get("usb_preview_url"):
                address = source["host"]
                parent = host(address, source.get("gateway", address))
                usb_ready = organs.camera_usb_health.get(organ_id, False)
                gateway_link(parent, organ_id, source, usb_ready, device.get("name"))
                links.append({"from": parent["id"], "to": identity, "protocol": "WebSocket · USB 网卡",
                              "purpose": "device", "state": "verified" if usb_ready else "unavailable",
                              "endpoint": source["usb_preview_url"], "evidence": "preview",
                              "medium": "wired", "transport_medium": "usb"})
            continue
        if source:
            address = source["host"]
            parent = host(address, source.get("gateway", address))
            gateway_link(parent, organ_id, source, device.get("routeActive"), device.get("name"))
            port = source.get("device_endpoint") or source.get("usb_device") or observed_path
            relay_address = source.get("serial_relay_host")
            if device["transport"] == "USB" and relay_address:
                relay = host(relay_address, source.get("serial_relay_name") or relay_address)
                links.append({"from": parent["id"], "to": relay["id"], "protocol": "SSH",
                              "purpose": "serial-relay", "endpoint": relay_address,
                              "organ_id": organ_id,
                              "state": "verified" if device.get("routeActive") else "unavailable"})
                parent = relay
        elif device.get("transport") == "TCP" and ":" in device["path"]:
            address, _, _ = device["path"].rpartition(":")
            parent = host(address, address)
            port = device["path"]
            links.append({"from": "spinal-cord", "to": parent["id"], "protocol": "TCP",
                          "purpose": "gateway", "endpoint": port,
                          "state": "verified" if device["state"] == "ready" else "configured"})
        elif target and observed_path:
            address = observed_hosts.get(target, target)
            parent = host(address, target)
            port = observed_path
        else:
            parent = {"id": "spinal-cord"}
            port = device["path"]
        protocol = source.get("device_transport", device["transport"]) if source else device["transport"]
        if protocol and protocol != "unbound" and (port or source):
            links.append({"from": parent["id"], "to": identity,
                          "protocol": protocol, "purpose": "device",
                          "state": "verified" if device["state"] == "ready" else
                                   "detected" if device["state"] == "detected" else "unavailable",
                          "endpoint": port or None})

    for adapter in adapters:
        organ_id = adapter["organ_id"]
        if organs.records.get(organ_id, {}).get("kind") == "mobile":
            continue
        if adapter.get("host_node"):
            address = adapter["host_node"].removeprefix("host:")
            parent = host(address, address)
            links.append({"from": parent["id"], "to": f"organ:{organ_id}",
                          "protocol": adapter["transport"], "purpose": "placement",
                          "state": adapter["verification"]})
            continue
        if adapter.get("attachment") == "parasitic":
            source = adapter_sources[organ_id]
            origin = "spinal-cord"
            if source.get("relay_host"):
                relay = source["relay_host"]
                origin = host(relay, source.get("gateway", relay))["id"]
            endpoint = source.get("base_url") or f"https://{source['host']}:{source['port']}"
            links.append({"from": origin, "to": f"organ:{organ_id}", "protocol": "HTTPS",
                          "purpose": "device-adapter", "state": "verified", "endpoint": endpoint,
                          "attachment": "parasitic", "evidence": "device-local-describe",
                          **({"transport_medium": source["transport_medium"]}
                             if source.get("transport_medium") in ("usb", "lan", "wifi", "ble") else {})})
            continue
        if organ_id in direct_adapters:
            continue
        if adapter.get("origin") == "host":
            identity = f"organ:{organ_id}"
            link = next((item for item in links if item["from"] == "spinal-cord" and item["to"] == identity), None)
            if link:
                link["state"] = adapter["verification"]
            else:
                links.append({"from": "spinal-cord", "to": identity,
                              "protocol": adapter["transport"], "purpose": "device",
                              "state": adapter["verification"]})
            continue
        source = adapter_sources[organ_id]
        parent = host(source["host"], source.get("gateway", source["host"]))
        if source.get("hide_topology_node") is True:
            continue
        online = adapter["state"] == "ready"
        gateway_link(parent, organ_id, source, adapter.get("adapter_reachable", online))
        identity = f"organ:{organ_id}"
        if not any(link["from"] == parent["id"] and link["to"] == identity for link in links):
            links.append({"from": parent["id"], "to": identity,
                          "protocol": "hosted", "purpose": "placement",
                          "state": "verified" if online else "unavailable"})

    for address, observation in observations.items():
        parent = host(address, observation["target"])
        parent["sshTarget"] = observation["target"]
        links.append({"from": "spinal-cord", "to": parent["id"], "protocol": "SSH",
                      "purpose": "discovery", "state": "verified" if now - observation["seen"] < 35
                      else "unavailable", "endpoint": observation["target"]})
    return {"hosts": list(hosts.values()), "links": [*https_links.values(), *links], "components": components}


def gateway_organs(records, topology):
    hosts = {host["id"]: host for host in topology["hosts"]}
    links = topology["links"]
    devices = [edge for edge in links if edge["purpose"] == "device"
               and edge["to"].startswith("organ:")]
    gateways = []
    for organ_id, record in records.items():
        if record["kind"] != "gateway":
            continue
        host_id = record["host_id"]
        host = hosts.get(host_id)
        if host is None:
            host = {"id": host_id, "name": record["name"], "address": record["address"]}
            topology["hosts"].append(host)
        host["gateway_organ_id"] = organ_id
        host["gateway_label"] = GATEWAY_LABEL
        upstream = [edge for edge in links if edge["to"] == host_id
                    and edge["purpose"] in ("capability", "serial-relay", "discovery", "gateway")]
        forwards = {(edge["to"], edge["organ_id"]): edge for edge in links
                    if edge["from"] == host_id and edge["purpose"] == "serial-relay"}
        downstream = []
        for edge in devices:
            child_id = edge["to"].removeprefix("organ:")
            relay = forwards.get((edge["from"], child_id))
            if edge["from"] != host_id and relay is None:
                continue
            route = [relay, edge] if relay else [edge]
            downstream.append({"organ_id": child_id, "transport": edge["protocol"],
                               "state": "verified" if all(hop["state"] == "verified" for hop in route)
                               else "unavailable", "route": route})
        verified = any(edge["state"] == "verified" and edge["purpose"] != "discovery" for edge in upstream)
        gateways.append({"organ_id": organ_id, "kind": "gateway", "label": GATEWAY_LABEL, "host_id": host_id,
                         "name": host["name"], "state": "ready" if verified else "unverified",
                         "upstream": upstream, "downstream": downstream})
    return gateways
