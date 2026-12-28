"""Answer scans and optionally relay pre-authorized reflexes over a private Unix socket."""
import argparse
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import re
from socketserver import UnixStreamServer
import subprocess
from uuid import UUID

AGENT_VERSION = "0.2.0"
SOCKET_PATH = ".local/share/spinal-ganglion/agent.sock"
MAX_JSON = 2048
REFLEX_STATES = ("authorized", "in_progress", "completed", "stopped", "expired",
                 "blocked", "interrupted", "ready")


def service_evidence(services):
    """Only expose listener observations, never arbitrary remote config fields."""
    if not isinstance(services, list):
        return []
    evidence = []
    for row in services:
        if not isinstance(row, dict):
            continue
        name, port, listening = row.get("id"), row.get("port"), row.get("listening")
        if (isinstance(name, str) and name.strip() and len(name) <= 128
                and type(port) is int and 0 < port < 65536
                and (listening is None or type(listening) is bool)):
            evidence.append({"id": name, "port": port, "listening": listening})
    return evidence


def reflex_runtime(config):
    runtime = config.get("reflex_runtime")
    if not isinstance(runtime, dict) or set(runtime) != {"port", "profile_id"}:
        return None
    port, profile = runtime["port"], runtime["profile_id"]
    if type(port) is not int or not 0 < port < 65536 or not isinstance(profile, str):
        return None
    try:
        return (port, profile) if str(UUID(profile)) == profile else None
    except ValueError:
        return None


def valid_reflex_result(value):
    """An allowlist shared with the controller. No workflow, media, IDs or observations."""
    return (isinstance(value, dict) and set(value) == {"state", "step", "total", "simulated", "verified"}
            and value["state"] in REFLEX_STATES and type(value["simulated"]) is bool
            and all(type(value[key]) is int for key in ("step", "total", "verified"))
            and 1 <= value["total"] <= 20 and 0 <= value["step"] <= value["total"]
            and 0 <= value["verified"] <= value["total"])


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


def forward_reflex(runtime, payload):
    port, profile = runtime
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    headers = {"Content-Type": "application/json", "X-Spinal-Command": "1", "X-Spinal-Profile": profile}

    def call(command, arguments):
        connection.request("POST", "/v1/commands/" + command, json.dumps(arguments).encode(), headers)
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError("Local operation failed")
            data = response.read(MAX_JSON + 1)
            if len(data) > MAX_JSON:
                raise ValueError("Oversized local response")
            return json.loads(data, object_pairs_hook=unique_fields)

    try:
        status = call("hippocampus_status", {})
        if (not isinstance(status, dict) or status.get("profile_id") != profile
                or type(status.get("port")) is not int or status["port"] != port):
            raise ValueError("Unexpected runtime")
        result = call("ganglion_reflex_local", {k: payload[k] for k in ("ganglion_id", "operation", "permit_id")})
        if not valid_reflex_result(result):
            raise ValueError("Unexpected reflex result")
        return result
    finally:
        connection.close()


class ProbeHandler(BaseHTTPRequestHandler):
    timeout = 3

    def log_message(self, *args):
        pass

    def reply(self, status, value=None):
        data = json.dumps(value if value is not None else {"acknowledged": False}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/v1/reflex":
            return self.reply(404)
        config = self.server.config
        runtime = reflex_runtime(config)
        if runtime is None:
            return self.reply(403)
        length = self.headers.get("Content-Length", "")
        if (self.headers.get_all("Content-Type") != ["application/json"]
                or "Transfer-Encoding" in self.headers or self.headers.get_all("Content-Length") != [length]
                or not re.fullmatch("[0-9]{1,6}", length) or not 0 < int(length) <= MAX_JSON):
            return self.reply(400)
        try:
            data = self.rfile.read(int(length))
            if len(data) != int(length):
                return self.reply(400)
            payload = json.loads(data, object_pairs_hook=unique_fields)
        except (ValueError, OSError, RecursionError):
            return self.reply(400)
        if (not isinstance(payload, dict) or set(payload) != {
                "ganglion_id", "spinal_protocol_version", "challenge", "operation", "permit_id"}
                or payload["operation"] not in ("execute", "status", "stop")
                or not all(isinstance(payload[key], str) and re.fullmatch("[a-f0-9]{32}", payload[key])
                           for key in ("challenge", "permit_id"))):
            return self.reply(400)
        if not all(isinstance(payload[key], str) and payload[key] and payload[key] == config.get(key)
                   for key in ("ganglion_id", "spinal_protocol_version")):
            return self.reply(403)
        try:
            result = forward_reflex(runtime, payload)
        except (OSError, ValueError, HTTPException, RecursionError):
            return self.reply(502)
        self.reply(200, {"acknowledged": True, "challenge": payload["challenge"],
                         "ganglion_id": config["ganglion_id"],
                         "spinal_protocol_version": config["spinal_protocol_version"], "result": result})

    def do_GET(self):
        match = re.fullmatch(r"/v1/probe/([a-f0-9]{32})", self.path)
        if not match:
            self.send_error(404)
            return
        config = self.server.config
        ports = None
        if config.get("services"):
            try:
                listeners = subprocess.run(["ss", "-H", "-ltn"], check=True, capture_output=True,
                                           text=True, timeout=1).stdout
                ports = {line.split()[3].rsplit(":", 1)[-1] for line in listeners.splitlines()
                         if len(line.split()) >= 4}
            except (OSError, subprocess.SubprocessError):
                pass
        services = [{"id": name, "port": port, "listening": None if ports is None else str(port) in ports}
                    for name, port in config.get("services", {}).items()]
        self.reply(200, {"acknowledged": True, "challenge": match[1],
                         "ganglion_id": config["ganglion_id"], "agent_version": AGENT_VERSION,
                         "spinal_protocol_version": config["spinal_protocol_version"],
                         "reflex_enabled": reflex_runtime(config) is not None,
                         "services": service_evidence(services)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    path = Path.home() / SOCKET_PATH
    path.unlink(missing_ok=True)
    with UnixStreamServer(str(path), ProbeHandler) as server:
        path.chmod(0o600)
        server.config = config
        # systemd stops this standalone process with SIGTERM. Wait for a socket
        # event instead of polling serve_forever's shutdown flag twice a second.
        while True:
            server.handle_request()


if __name__ == "__main__":
    main()
