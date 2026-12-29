"""Check a staged Spinal runtime without starting device or relay workers."""
import argparse
import json
from pathlib import Path
import sys

from mcp.types import LATEST_PROTOCOL_VERSION

REPOSITORY = Path(__file__).resolve().parents[2]
COMPATIBLE_CHANGES = {"added_tools", "extended_inputs", "added_organ_kinds"}


def probe_runtime(settings, repository=REPOSITORY):
    runtime = repository / "spinal-cord" / "runtime"
    if not (runtime / "server.py").is_file():
        raise ValueError("Runtime checkout is missing")
    if sys.path and Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        del sys.path[0]
    sys.path[:0] = [str(runtime), str(repository / "sdk" / "py"), str(repository)]
    from starlette.testclient import TestClient
    from app_library import AppLibrary
    from mcp_bus import create_app
    from server import Registry
    from apps.lcd_pointer_view import LCDTrackpad
    from apps.pet.web import mount_pet

    if not settings.parent.is_dir():
        raise ValueError("Settings directory does not exist")
    registry = Registry(settings, trackpad_view=LCDTrackpad)
    app = create_app(registry, 8767, enable_mcp=True, configure_app=mount_pet)
    with TestClient(app, base_url="http://127.0.0.1:8767") as client:
        protocol, tools, devices, apps, workflows = probe_mcp(client)

    expected = {f"organ:{key}" for key, record in registry.organs.records.items()
                if record["kind"] != "gateway"}
    if not expected.issubset(device["identity"] for device in devices):
        raise ValueError("Some saved organs were not visible in MCP")
    if {value["id"] for value in apps} != set(AppLibrary(settings.with_name("app-library")).catalog()):
        raise ValueError("Some catalog entries were not visible in MCP")
    workflows_path = settings.with_name("workflow-apps.json")
    saved_workflows = json.loads(workflows_path.read_text()) if workflows_path.is_file() else {}
    if {row["id"]: row for row in workflows} != saved_workflows:
        raise ValueError("Some saved workflows were not visible in MCP")
    return {"protocol": protocol, "tools": tools,
            "saved_devices": len(expected), "saved_apps": len(apps),
            "saved_device_ids": sorted(expected),
            "saved_app_ids": sorted(value["id"] for value in apps),
            "saved_workflow_revisions": {row["id"]: row["revision"] for row in workflows}}



def open_mcp(client):
    headers = {"Accept": "application/json, text/event-stream", "X-Spinal-Client-Role": "infrastructure"}
    sequence = 0

    def rpc(method, params=None):
        nonlocal sequence
        sequence += 1
        response = client.post("/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": sequence, "method": method, "params": params or {},
        })
        response.raise_for_status()
        message = response.json()
        if not isinstance(message, dict):
            raise ValueError(f"Malformed MCP response: {method}")
        if "error" in message:
            error = message["error"]
            if not isinstance(error, dict) or "code" not in error:
                raise ValueError(f"Malformed MCP error: {method}")
            raise ValueError(f"MCP failed: {method} ({error['code']})")
        result = message.get("result")
        if not isinstance(result, dict):
            raise ValueError(f"Malformed MCP result: {method}")
        return result, response.headers

    version, initial_headers = rpc("initialize", {
        "protocolVersion": LATEST_PROTOCOL_VERSION, "capabilities": {},
        "clientInfo": {"name": "spinal-upgrade-check", "version": "1"},
    })
    headers["MCP-Session-Id"] = initial_headers["Mcp-Session-Id"]
    headers["MCP-Protocol-Version"] = version["protocolVersion"]
    client.post("/mcp", headers=headers,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"}).raise_for_status()

    return version["protocolVersion"], rpc


def list_mcp_tools(rpc):
    tools = {}
    params = {}
    while True:
        page, _ = rpc("tools/list", params)
        for tool in page["tools"]:
            tools[tool["name"]] = {key: tool[key] for key in ("inputSchema", "outputSchema") if key in tool}
        cursor = page.get("nextCursor")
        if not cursor:
            break
        params = {"cursor": cursor}
    return tools


def probe_mcp(client):
    protocol, rpc = open_mcp(client)
    tools = list_mcp_tools(rpc)

    def call(name):
        result, _ = rpc("tools/call", {"name": name, "arguments": {}})
        if result.get("isError"):
            raise ValueError(f"MCP tool failed: {name}")
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    devices = call("list_organs")["devices"]
    call("list_capabilities")
    apps = call("app_library_list")["apps"]
    workflows = call("workflow_app_list")["apps"] if "workflow_app_list" in tools else []
    return protocol, tools, devices, apps, workflows


def adds_optional_inputs(previous, candidate):
    """Recognize unchanged contracts with an optional top-level input extension."""
    old, new = previous.get("inputSchema"), candidate.get("inputSchema")
    if (not isinstance(old, dict) or not isinstance(new, dict)
            or old.get("type") != "object" or new.get("type") != "object"
            or {key: value for key, value in previous.items() if key != "inputSchema"}
            != {key: value for key, value in candidate.items() if key != "inputSchema"}):
        return False
    old_properties, new_properties = old.get("properties"), new.get("properties")
    if not isinstance(old_properties, dict) or not isinstance(new_properties, dict):
        return False
    added = new_properties.keys() - old_properties.keys()
    if not added or added.intersection(new.get("required", [])):
        return False
    return old == {**new, "properties": {key: value for key, value in new_properties.items() if key not in added}}


def compare_contract(current, baseline):
    previous, candidate = baseline["tools"], current["tools"]
    changed = {name for name in previous.keys() & candidate.keys() if previous[name] != candidate[name]}
    extended = {name for name in changed if adds_optional_inputs(previous[name], candidate[name])}
    added_kinds = []
    # Registering a new board kind preserves every value older clients can send.
    if "register_organ" in changed:
        old, new = previous["register_organ"], candidate["register_organ"]
        old_values = old.get("inputSchema", {}).get("properties", {}).get("kind", {}).get("enum", [])
        new_schema = new.get("inputSchema", {})
        new_kind = new_schema.get("properties", {}).get("kind", {})
        new_values = new_kind.get("enum", [])
        if len(new_values) > len(old_values) and all(kind in new_values for kind in old_values):
            with_old_enum = {**new, "inputSchema": {**new_schema, "properties": {
                **new_schema["properties"], "kind": {**new_kind, "enum": old_values},
            }}}
            if old == with_old_enum:
                added_kinds = sorted(set(new_values) - set(old_values))
                changed.remove("register_organ")
    inventory_keys = ("saved_device_ids", "saved_app_ids", "saved_workflow_revisions")
    return {
        "missing_tools": sorted(previous.keys() - candidate.keys()),
        "changed_schemas": sorted(changed - extended),
        "added_tools": sorted(candidate.keys() - previous.keys()),
        "extended_inputs": sorted(extended),
        "added_organ_kinds": added_kinds,
        "protocol_changed": current["protocol"] != baseline["protocol"],
        "inventory_counts_changed": any(current[key] != baseline[key] for key in ("saved_devices", "saved_apps")),
        "inventory_ids_changed": any(current.get(key) != baseline[key]
                                     for key in inventory_keys if key in baseline),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, help="JSON report from the installed revision")
    parser.add_argument("--runtime-root", type=Path, default=REPOSITORY,
                        help="checkout to inspect, defaults to the checker's checkout")
    args = parser.parse_args()
    try:
        report = probe_runtime(args.settings, args.runtime_root.resolve())
        if args.baseline:
            baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
            report["comparison"] = compare_contract(report, baseline)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        parser.exit(1, f"Upgrade preflight failed: {type(error).__name__}\n")
    print(json.dumps(report, ensure_ascii=False))
    comparison = report.get("comparison", {})
    return 1 if any(value for key, value in comparison.items() if key not in COMPATIBLE_CHANGES) else 0


if __name__ == "__main__":
    sys.exit(main())
