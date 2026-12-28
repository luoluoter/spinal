"""Profile-local power evidence and temporary holds. No device I/O or polling."""
import json
from pathlib import Path
import re
import stat
from threading import Lock
import time

from ota_receipts import _events


FRESH_SECONDS = 90
MAX_REST_MS = 86_400_000


def _stamp(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("需要本机普通文件")
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size


def _aged(record, now):
    if not record or record["reported_at"] > now:
        return None
    age = now - record["reported_at"]
    return {**record, "age_seconds": age, "stale": age > FRESH_SECONDS}


class OrganPower:
    """A standby report inhibits background work until a wake or boot report.

    A host hold is separate from that observation. Neither ending a hold nor
    seeing a battery measurement is evidence that the device has woken up.
    """

    def __init__(self, settings):
        self.mapping = Path(settings).with_name("ota-receipts.json")
        self.lock = Lock()
        self._holds = {}
        self._batteries = {}
        self._mapping_stamp = None
        self._sources = {}
        self._reports = {}

    def _source(self, organ_id):
        stamp = _stamp(self.mapping)
        if stamp != self._mapping_stamp:
            if stamp[-1] > 256 * 1024:
                raise ValueError("回执配置过大")
            records = json.loads(self.mapping.read_bytes())
            if not isinstance(records, dict):
                raise ValueError("回执配置格式无效")
            sources = {}
            for key, item in records.items():
                if not isinstance(item, dict):
                    continue
                root, mac = item.get("directory"), item.get("mac")
                if (isinstance(root, str) and Path(root).is_absolute() and isinstance(mac, str)
                        and re.fullmatch("[0-9a-f]{12}", mac)):
                    sources[key] = (Path(root) / "device-status.jsonl", mac)
            self._reports = {key: report for key, report in self._reports.items()
                             if key in sources and self._sources.get(key) == sources[key]}
            self._mapping_stamp, self._sources = stamp, sources
        return self._sources.get(organ_id)

    def _evidence(self, organ_id, now):
        try:
            source = self._source(organ_id)
        except (OSError, ValueError, RecursionError):
            # A transient configuration failure must not wake a known sleeper.
            # Do not keep reading the old file without a verified mapping.
            _, last = self._reports.get(organ_id, (None, None))
            return _aged(last, now) if last and last["stage"] == "standby" else None
        if not source:
            return None
        path, mac = source
        previous, record = self._reports.get(organ_id, (None, None))
        try:
            stamp = _stamp(path)
            if stamp != previous:
                # Reuse the OTA parser's bounded tail and identity/build validation.
                # A transfer event cannot replace power evidence. For equal UTC
                # seconds the last complete line wins.
                for event in _events(path, mac):
                    if (event["stage"] in ("standby", "woke", "booted")
                            and type(event["slot"]) is int and event["at"] <= now
                            and (not record or event["at"] >= record["reported_at"])):
                        record = {"source": "ota", "stage": event["stage"], "reported_at": event["at"]}
                self._reports[organ_id] = stamp, record
        except (OSError, ValueError):
            # Rotation or temporary loss of this file is not a wake event.
            pass
        return _aged(record, now)

    def observe_battery(self, organ_id, output):
        """Cache only measured fields from an already authorized device result."""
        if not isinstance(output, dict):
            return
        values = {}
        if type(output.get("present")) is bool:
            values["present"] = output["present"]
        if values.get("present") is not False:
            mv = output.get("millivolts", output.get("battery_mv"))
            pct = output.get("battery_percent")
            if type(mv) is int and 0 < mv <= 65535:
                values["millivolts"] = mv
            if type(pct) is int and 0 <= pct <= 100:
                values["percent"] = pct
        if values:
            with self.lock:
                self._batteries[organ_id] = {**values, "reported_at": int(time.time())}

    def _status(self, organ_id):
        wall_ms = int(time.time() * 1000)
        now = wall_ms // 1000
        remaining = 0
        if organ_id in self._holds:
            deadline, wall_deadline = self._holds[organ_id]
            remaining = max(0, min(deadline - int(time.monotonic() * 1000), wall_deadline - wall_ms))
            if not remaining:
                del self._holds[organ_id]
        evidence = self._evidence(organ_id, now)
        state = "unknown"
        if evidence and evidence["stage"] == "standby":
            state = "standby"
        elif evidence and not evidence["stale"]:
            state = "awake"
        return {"state": state, "evidence": evidence, "rest_remaining_ms": remaining,
                "background_blocked": bool(remaining) or state == "standby",
                "battery": _aged(self._batteries.get(organ_id), now)}

    def status(self, organ_id):
        with self.lock:
            return self._status(organ_id)

    def blocked(self, organ_id):
        return self.status(organ_id)["background_blocked"]

    def rest(self, organ_id, duration_ms):
        """Set or clear an in-memory hold. Never send a sleep or wake command."""
        if type(duration_ms) is not int or not 0 <= duration_ms <= MAX_REST_MS:
            raise ValueError("后台静默时间须为 0–86400000 毫秒的整数，0 表示解除")
        with self.lock:
            if duration_ms:
                self._holds[organ_id] = (int(time.monotonic() * 1000) + duration_ms,
                                         int(time.time() * 1000) + duration_ms)
            else:
                self._holds.pop(organ_id, None)
            return self._status(organ_id)
