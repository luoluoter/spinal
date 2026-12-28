"""Authenticated Watcher command relay and Spinal capability adapter."""
import re
from threading import Lock
from time import monotonic

STATUS = "watcher.status@1"
CHECK = "firmware.check@1"
APPLY = "firmware.apply@1"
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"
STATE_NAMES = ("ready", "checking", "no_update", "available", "downloading", "verifying",
               "restarting", "offline", "failed", "busy", "confirmed", "trial", "rolled_back")
TOKEN = re.compile(r"[a-zA-Z0-9_-]{1,80}")


class WatcherGanglion:
    def __init__(self, mac, manifest=None):
        self.mac = mac
        self.manifest = manifest
        self.lock = Lock()
        self.seen = None
        self.status = {}
        self.command = None
        self.requests = {}
        self.operator_allowed = lambda: True

    def cancel_pending(self):
        with self.lock:
            if self.command:
                self.command["stage"] = "cancelled"
                self.command = None

    def online(self, now):
        return self.seen is not None and now - self.seen < 25

    def describe(self):
        with self.lock:
            online = self.online(monotonic())
        return {"protocol": "spinal.capabilities.v1", "name": "SenseCAP Watcher",
                "hardware_id": self.mac, "deployment": "cloud-relay",
                "capabilities": [
                    {"id": name, "available": online or name == STATUS,
                     "timeout_ms": 3000, "model": "sensecap-watcher",
                     "input": {"type": "object", "properties": properties,
                               "required": list(properties), "additionalProperties": False},
                     "output": {"type": "object"}}
                    for name, properties in (
                        (STATUS, {}), (CHECK, {}),
                        (APPLY, {"version": {"type": "string", "pattern": "^" + VERSION + "$"}}),
                    )]}

    def poll(self, value):
        if value.get("mac") != self.mac:
            raise ValueError("Unexpected Watcher")
        version = value.get("version")
        state, percent = value.get("state"), value.get("percent")
        if (not isinstance(version, str) or not re.fullmatch(VERSION, version)
                or type(state) is not int or not 0 <= state <= 12
                or type(percent) is not int or not 0 <= percent <= 100):
            raise ValueError("Invalid Watcher state")
        with self.lock:
            now = monotonic()
            self.seen = now
            self.status = {"version": version, "state": state, "percent": percent}
            if self.command is None or self.command["expires"] <= now:
                self.command = None
                return b""
            if not self.operator_allowed():
                self.command["stage"] = "cancelled"
                self.command = None
                return b""
            command, self.command = self.command, None
            command["stage"] = "delivered"
            return b"C" if command["action"] == "check" else b"A" + command["version"].encode("ascii")

    def observe_ota(self, entry):
        state = {"downloading": 4, "verifying": 5, "staged": 6, "failed": 8, "trial": 11,
                 "rolled_back": 12, "standby": 7}.get(entry["stage"])
        with self.lock:
            if self.seen is not None and state is not None:
                self.seen = None if state == 7 else monotonic()
                self.status["state"] = state
                if "total" in entry:
                    self.status["percent"] = min(100, 100 * entry["received"] // entry["total"])

    def published_version(self):
        if self.manifest is None:
            return None
        try:
            with self.manifest.open("rb") as stream:
                manifest = stream.read(142)
            if manifest[:4] == b"WOT2" and manifest[4:10].hex() == self.mac and len(manifest) == 142:
                version = manifest[110:142].split(b"\0", 1)[0].decode("ascii")
                if re.fullmatch(VERSION, version):
                    return version
        except (OSError, UnicodeError):
            pass
        return None

    def invoke(self, value):
        name, request_id, args = (value.get(key) for key in ("capability", "request_id", "arguments"))
        if not isinstance(request_id, str) or not TOKEN.fullmatch(request_id) or not isinstance(args, dict):
            raise ValueError("Invalid request")
        if name == APPLY:
            version = args.get("version")
            if set(args) != {"version"} or not isinstance(version, str) or not re.fullmatch(VERSION, version):
                raise ValueError("A target firmware version is required")
        elif name in (STATUS, CHECK) and not args:
            version = ""
        else:
            raise ValueError("Unknown capability or arguments")
        now = monotonic()
        with self.lock:
            self.requests = {rid: entry for rid, entry in self.requests.items()
                             if now - entry["created"] < 300}
            online = self.online(now)
            if name == STATUS:
                output = {"online": online, "mac": self.mac, **self.status}
                if "state" in output:
                    output["state"] = STATE_NAMES[output["state"]]
                output["published_version"] = self.published_version()
            elif not self.operator_allowed():
                raise ConnectionError("Access revoked")
            elif request_id in self.requests:
                previous = self.requests[request_id]
                if (previous["capability"], previous["version"]) != (name, version):
                    raise ValueError("Request ID already used")
                output = {"stage": previous["stage"] if previous["expires"] > now
                          or previous["stage"] == "delivered" else "expired"}
            else:
                if not online:
                    raise ConnectionError("Watcher offline")
                if (self.command and self.command["expires"] > now
                        or self.status.get("state") in (1, 4, 5, 6, 11)
                        or len(self.requests) >= 100):
                    raise BlockingIOError("Watcher busy")
                self.command = {"capability": name, "action": "apply" if name == APPLY else "check",
                                "version": version, "created": now, "expires": now + 30,
                                "stage": "queued"}
                self.requests[request_id] = self.command
                output = {"stage": "queued", "expires_in_seconds": 30}
        return {"request_id": request_id, "model": "sensecap-watcher",
                "elapsed_ms": 0, "output": output}
