"""Check a packaged SpinalRuntime in a throwaway profile without device workers.

python3 tool/macos/probe_runtime.py /path/to/Spinal.app/Contents/Resources/SpinalRuntime
Defaults to both distributions. Use --arch aarch64 or --arch x86_64 for one.
"""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import tempfile
import uuid


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


@contextmanager
def service(command, env, *, refuse=False):
    # A new process group lets us detect orphaned workers and clean up only
    # processes created by this test if a startup or shutdown check fails.
    with tempfile.TemporaryFile() as errors:
        child = subprocess.Popen(command, env=env, cwd=env["HOME"], start_new_session=True,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors)
        try:
            require(select.select([child.stdout], [], [], 45)[0], "Runtime startup timed out")
            line = child.stdout.readline().strip()
            expected = b"SPINAL_UNAVAILABLE" if refuse else b"SPINAL_READY"
            if line != expected:
                errors.seek(0)
                raise RuntimeError(f"Expected {expected!r}, got {line!r}: {errors.read(1500)!r}")
            if refuse:
                require(child.wait(timeout=8) == 1, "Conflicting service must exit without stdin EOF")
            else:
                require(child.poll() is None, "Child exited immediately after startup")
            yield
            child.stdin.close()
            allowed = (1,) if refuse else (0, -signal.SIGTERM)
            require(child.wait(timeout=12) in allowed, "Unexpected exit status")
            try:
                os.killpg(child.pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise RuntimeError("Child left a process behind")
        except BaseException:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=10)
            raise
        finally:
            child.stdin.close()
            child.stdout.close()


def verify_mcp(profile, port):
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "X-Spinal-Client-Role": "infrastructure"}
    seq = 0

    def request(method, path, body=None):
        # No redirects, environment proxies or endpoints from user settings.
        client = HTTPConnection("127.0.0.1", port, timeout=12)
        try:
            client.request(method, path, body, headers if path == "/mcp" else {})
            response = client.getresponse()
            require(200 <= response.status < 300, f"{method} {path} returned {response.status}")
            return response.read(), response.headers
        finally:
            client.close()

    def rpc(method, params):
        nonlocal seq
        seq += 1
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if method != "notifications/initialized":
            body["id"] = seq
        raw, reply_headers = request("POST", "/mcp", json.dumps(body))
        if "id" in body:
            resp = json.loads(raw)
            require(resp.get("id") == seq and "result" in resp, f"RPC failed: {method}")
            return resp["result"], reply_headers

    def call(name, **arguments):
        result, _ = rpc("tools/call", {"name": name, "arguments": arguments})
        require(not result.get("isError"), f"MCP tool failed: {name}")
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    init, h = rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                 "clientInfo": {"name": "spinal-runtime-probe", "version": "1"}})
    headers.update({"MCP-Protocol-Version": init["protocolVersion"], "MCP-Session-Id": h["MCP-Session-Id"]})
    rpc("notifications/initialized", {})
    status = call("hippocampus_status")
    require(status["profile_id"] == profile and status["mcp_enabled"] is True
            and status["port"] == port, "Runtime identity mismatch")
    require(not call("list_organs")["devices"], "Unexpected devices in a fresh profile")
    require(isinstance(call("list_capabilities")["organs"], list), "Missing capability inventory")
    projects = call("app_project_list")
    require(projects["official"] and not projects["personal"], "Unexpected project inventory")
    require(not call("app_library_list")["apps"], "Unexpected installed packages")
    require(call("hippocampus_overview")["memory_entries"] == 0, "Unexpected user memories")

    result = call("first_signal", mood="love")
    path = "/first-signal/love.png"
    require(result["image_url"] == f"http://127.0.0.1:{port}{path}" and result["verified"] is True
            and result["simulated"] is True and result["mood"] == "love", "Invalid virtual receipt")
    png, _ = request("GET", path)
    require(png.startswith(b"\x89PNG\r\n\x1a\n") and sha256(png).hexdigest() == result["sha256"]
            and int.from_bytes(png[16:20], "big") == result["width"] == 320
            and int.from_bytes(png[20:24], "big") == result["height"] == 172, "Image mismatch")
    for name in ("note", "agenda", "pet", "price"):
        scene = call("virtual_scene", scene=name, step=1)
        require(scene["verified"] and scene["simulated"] and scene["images"], "Invalid scene")
        for channel, receipt in scene["images"].items():
            image, _ = request("GET", f"/first-signal/scenes/{name}/1/{channel}.png")
            require(sha256(image).hexdigest() == receipt["sha256"], "Invalid preview")
    require(not call("list_organs")["devices"], "Preview changed the inventory")
    request("DELETE", "/mcp")
    return len(projects["official"])


def probe(payload, arch, root):
    directory = root / "Empty profile"
    directory.mkdir(mode=0o700)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(root), "TMPDIR": str(root),
           "SPINAL_PROFILE_DIR": str(directory)}
    python = payload / arch / "bin/python3.12"
    command = [python, "-IB", payload / "source/spinal-cord/runtime/desktop_service.py",
               "--no-device-workers"]
    actual = subprocess.check_output([python, "-IB", "-c", "import platform;print(platform.machine())"],
                                     cwd=root, env=env, timeout=15).decode().strip()
    require(actual == {"aarch64": "arm64", "x86_64": "x86_64"}[arch], "Interpreter architecture mismatch")
    meta = directory / "hippocampus"
    identity = meta / "identity.json"
    record = meta / "mcp.json"

    def registration():
        who = json.loads(identity.read_bytes())
        require(who["version"] == 1 and who["settings"] == "roles.json", "Invalid profile")
        saved = json.loads(record.read_bytes())
        port = saved["port"]
        require(type(port) is int and 1 <= port <= 65535 and
                saved["profile_id"] == str(uuid.UUID(who["profile_id"])) and
                saved["endpoint"] == f"http://127.0.0.1:{port}/mcp", "Invalid registration")
        return saved["profile_id"], port

    def refuse():
        before = (identity.read_bytes(), record.read_bytes())
        with service(command, env, refuse=True):
            require(before == (identity.read_bytes(), record.read_bytes()), "Registration changed on refusal")

    with service(command, env):
        profile, port = registration()
        refuse()  # Simultaneous launch must not steal this profile.
        count = verify_mcp(profile, port)
    original = record.read_bytes()
    with socket.socket() as held:
        held.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        held.bind(("127.0.0.1", port))
        held.listen()
        refuse()  # No fallback to a different port after the lock is free.
    original_id = identity.read_bytes()
    identity.write_text(json.dumps({**json.loads(original_id), "profile_id": str(uuid.uuid4())}))
    refuse()
    identity.write_bytes(original_id)
    record.write_text(json.dumps({**json.loads(original), "endpoint": "http://127.0.0.1:0/mcp"}))
    refuse()
    record.write_bytes(original)
    pending = meta / "pending-activation"
    pending.touch()
    refuse()
    pending.unlink()
    with service(command, env):
        require(registration() == (profile, port), "Profile or port changed on restart")
        require(verify_mcp(profile, port) == count, "Catalog changed on restart")
    print(f"{arch}: MCP, {count} projects, virtual PNG, startup guards, pipe EOF and restart passed",
          flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path)
    parser.add_argument("--arch", choices=("aarch64", "x86_64"))
    args = parser.parse_args()
    for name in ([args.arch] if args.arch else ("aarch64", "x86_64")):
        with tempfile.TemporaryDirectory(prefix="spinal-runtime-") as temp:
            probe(args.payload.resolve(), name, Path(temp).resolve())
