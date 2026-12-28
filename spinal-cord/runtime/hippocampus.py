"""User deployment labels and bounded storage for acquired organ samples."""
import json
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
import time
from uuid import uuid4


class _SampleClock:
    """One nondecreasing retention clock per history, advanced only on access."""

    def __init__(self):
        self.lock = Lock()
        self.anchor = None

    def read(self):
        with self.lock:
            wall, mono = time.time(), time.monotonic()
            if self.anchor is None:
                self.anchor = wall, mono, wall
                self.tick = wall
            else:
                # Wall time includes host suspension. Monotonic time protects
                # against clock corrections, including a rollback after wake.
                initial_wall, initial_mono, initial_tick = self.anchor
                utc_elapsed, elapsed = wall - initial_wall, mono - initial_mono
                self.tick = max(self.tick, initial_tick + max(utc_elapsed, elapsed))
                # Rebase only on clock divergence. Summing the larger of two
                # tiny deltas on every cache hit would accumulate read jitter.
                if abs(utc_elapsed - elapsed) >= .001:
                    self.anchor = wall, mono, self.tick
            return wall, mono, self.tick


@dataclass(frozen=True)
class Sample:
    sample_id: str
    organ_id: str
    signal: str
    binding: str
    received: float
    monotonic: float
    data: bytes
    _clock: _SampleClock | None = field(default=None, compare=False, repr=False)
    _tick: float = field(default=0, compare=False, repr=False)

    def age_ms(self, now=None):
        if self._clock is None:
            elapsed = max(time.monotonic() - self.monotonic, time.time() - self.received)
        else:
            elapsed = (self._clock.read()[2] if now is None else now) - self._tick
        return max(0, elapsed * 1000)

    def metadata(self, *, now=None, max_age_ms=0):
        age = self.age_ms(now)
        if max_age_ms and age > max_age_ms:
            raise ValueError("样本已超过指定时效")
        return {
            "sample_id": self.sample_id, "organ_id": self.organ_id, "signal": self.signal,
            "received_at": datetime.fromtimestamp(self.received, timezone.utc).isoformat(),
            "age_ms": int(age),
            "bytes": len(self.data),
        }


class Hippocampus:
    def __init__(self, seconds=60, max_bytes=32 * 1024 * 1024, per_signal=16):
        self.seconds = seconds
        self.max_bytes = max_bytes
        self.per_signal = per_signal
        self.samples = deque()
        self.used = 0
        self.lock = Lock()
        self._clock = _SampleClock()

    def _remove(self, sample):
        self.samples.remove(sample)
        self.used -= len(sample.data)

    def _prune(self, now):
        cutoff = now - self.seconds
        while self.samples and self.samples[0]._tick <= cutoff:
            self._remove(self.samples[0])

    def save(self, organ_id, signal, binding, data):
        with self.lock:
            wall, mono, now = self._clock.read()
            sample = Sample(uuid4().hex, organ_id, signal, binding, wall, mono, data, self._clock, now)
            self._prune(now)
            if len(data) > self.max_bytes:
                return sample
            matching = [item for item in self.samples if (item.organ_id, item.signal) == (organ_id, signal)]
            if len(matching) >= self.per_signal:
                self._remove(matching[0])
            while self.used + len(data) > self.max_bytes:
                self._remove(self.samples[0])
            self.samples.append(sample)
            self.used += len(data)
            return sample

    def latest(self, organ_id, signal, binding, max_age_ms):
        with self.lock:
            now = self._clock.read()[2]
            self._prune(now)
            return next((s for s in reversed(self.samples)
                         if (s.organ_id, s.signal, s.binding) == (organ_id, signal, binding)
                         and s.age_ms(now) <= max_age_ms), None)

    def history(self, organ_id, signal, since, until, limit, offset):
        with self.lock:
            now = self._clock.read()[2]
            self._prune(now)
            samples = [s.metadata(now=now) for s in reversed(self.samples)
                       if s.organ_id == organ_id and s.signal == signal and since <= s.received <= until]
            return samples[offset:offset + limit]

    def get(self, sample_id):
        with self.lock:
            self._prune(self._clock.read()[2])
            return next((s for s in self.samples if s.sample_id == sample_id), None)

    def usage(self):
        with self.lock:
            self._prune(self._clock.read()[2])
            return {"mode": "memory", "entries": len(self.samples), "bytes": self.used,
                    "max_bytes": self.max_bytes, "retention_seconds": self.seconds}


# Deployment preferences are durable and scoped to the active profile. Unlike
# samples they have no TTL. They never create hosts or confer trust.
DEPLOYMENT_ROLES = ("lan-wlan", "wired-lan")


def deployment_path(settings):
    return settings.parent / "hippocampus" / "deployment.json"


def load_deployment(settings):
    try:
        data = json.loads(deployment_path(settings).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": 1, "hosts": {}}
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("hosts"), dict):
        raise ValueError("Unsupported deployment profile")
    return data


def annotate_deployment(settings, hosts):
    try:
        entries = load_deployment(settings)["hosts"]
    except (OSError, ValueError):
        return "unavailable"
    for host in hosts:
        entry = entries.get(host.get("address"))
        if not isinstance(entry, dict) or entry.get("role") not in DEPLOYMENT_ROLES:
            continue
        label = entry.get("alias")
        if isinstance(label, str) and label.isprintable() and 0 < len(label.strip()) <= 64:
            host["deployment"] = {"alias": label.strip(), "role": entry["role"]}
    return "configured" if entries else "empty"


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    from user_profile import default_settings_path, write_private_json, initialize

    parser = argparse.ArgumentParser(description="Manage local host labels without changing routes")
    parser.add_argument("--settings", type=Path)
    parser.add_argument("address")
    parser.add_argument("role", choices=(*DEPLOYMENT_ROLES, "remove"))
    parser.add_argument("alias", nargs="?")
    args = parser.parse_args()
    args.settings = args.settings or default_settings_path()
    initialize(args.settings)
    profile = load_deployment(args.settings)
    if args.role == "remove":
        profile["hosts"].pop(args.address, None)
    else:
        alias = (args.alias or "").strip()
        if not args.address.strip() or not alias.isprintable() or not 1 <= len(alias) <= 64:
            parser.error("Provide an address and a printable alias of 1–64 characters")
        profile["hosts"][args.address] = {"alias": alias, "role": args.role}
    write_private_json(deployment_path(args.settings), profile)
