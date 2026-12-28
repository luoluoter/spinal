"""Read the operator-registered reCamera's existing OS and Node-RED metadata."""
import json
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def read_metadata(url, *, headers=None, limit=1_048_576):
    request = Request(url, headers=headers or {})
    with urlopen(request, timeout=3) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("reCamera 响应超出大小限制")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("reCamera 元数据格式无效")
    return value


def runtime_status(source):
    endpoint = urlsplit(source["direct_preview_url"])
    if endpoint.scheme not in ("ws", "wss") or not endpoint.hostname:
        raise ValueError("reCamera 直连地址无效")
    host = f"[{endpoint.hostname}]" if ":" in endpoint.hostname else endpoint.hostname
    scheme = "https" if endpoint.scheme == "wss" else "http"
    origin = f"{scheme}://{host}"
    status = {}
    try:
        response = read_metadata(origin + "/api/deviceMgr/queryDeviceInfo", limit=65_536)
        info = response["data"]
        if response.get("code") != 0 or not info.get("osVersion"):
            raise ValueError("Supervisor 未报告 OS")
        status["supervisor"] = {"state": "available", "device_name": info.get("deviceName"),
                                "device_type": info.get("type"), "os_name": info.get("osName"),
                                "os_version": info["osVersion"]}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        status["supervisor"] = {"state": "unavailable"}

    node_red = status["node_red"] = {"state": "unavailable"}
    try:
        settings = read_metadata(origin + ":1880/settings", limit=65_536)
        if not isinstance(settings.get("version"), str):
            raise ValueError("Node-RED 未报告版本")
        node_red.update(state="reachable", version=settings["version"], flow_inventory="unavailable")
        config = read_metadata(origin + ":1880/flows", headers={"Node-RED-API-Version": "v2"})
        entries = config["flows"]
        if not isinstance(config.get("rev"), str) or not isinstance(entries, list):
            raise ValueError("Node-RED 未返回流程清单")
        node_red.update(flow_inventory="available", revision=config["rev"], flows=[
            {"id": item["id"], "label": item.get("label", ""),
             "enabled": not item.get("disabled", False),
             "node_types": sorted({node["type"] for node in entries
                                   if node.get("z") == item["id"] and isinstance(node.get("type"), str)})}
            for item in entries if item.get("type") == "tab"
        ])
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        pass
    return status
