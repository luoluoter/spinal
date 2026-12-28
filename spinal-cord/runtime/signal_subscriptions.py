"""Bounded, in-memory demand for fresh sensor samples. No idle service loop."""
from dataclasses import dataclass
from threading import Condition, Lock, Thread
from time import monotonic, time
from typing import Literal
from uuid import uuid4

from control_api import OrganBusy

MIN_INTERVAL_MS = {"imu": 1000, "jpeg": 5000}
MAX_LIFETIME_MS = 300_000
MAX_SUBSCRIPTIONS = 32
MAX_READERS = 4
MAX_RECORDS = 64
MAX_SOURCES = 64
COALESCE_SECONDS = .03


class BindingChanged(ValueError):
    """The original, explicitly requested signal route is no longer valid."""


@dataclass(slots=True)
class Window:
    """A lease or one outstanding request. Sleep can pause the monotonic clock."""

    start: float
    wall: float
    duration: float = float("inf")
    offset: float = 0

    def elapsed(self, now, wall):
        # Remember sleep already observed, even after a wall clock correction.
        elapsed = now - self.start
        extra = wall - self.wall - elapsed
        if extra > self.offset:
            self.offset = extra
        return elapsed + self.offset

    def remaining(self, now, wall):
        return max(0., self.duration - self.elapsed(now, wall))


@dataclass
class Subscription:
    subscription_id: str
    key: tuple
    lease: Window
    interval_ms: int
    max_samples: int
    changed: Condition
    max_age_ms: int
    deadline_ms: int
    on_demand: bool
    request: Window | None = None
    state: str = "active"
    sequence: int = 0
    latest: dict | None = None
    acquisition: Window | None = None
    next_due: float = 0
    busy_until: float = 0
    errors: int = 0
    stale_drops: int = 0
    # Count complete windows without a delivery, not packets lost on the device.
    misses: int = 0
    gap: int = 0
    gap_start: float = 0

    @property
    def demand(self):
        return self.request if self.on_demand else self.lease

    def due(self):
        return max(self.next_due, self.busy_until, self.demand.start + COALESCE_SECONDS)

    def gap_seconds(self, now, wall):
        if not self.deadline_ms or not self.demand:
            return 0.
        # Querying a finished lease later must not create more missed deadlines.
        end = min(self.lease.duration, self.lease.elapsed(now, wall))
        elapsed = end - self.gap_start
        if self.request:
            elapsed = min(elapsed, self.request.duration)
        self.gap = max(self.gap, int(elapsed * 1000) // self.deadline_ms)
        return elapsed

    def settle(self, now, wall):
        if self.deadline_ms:
            self.gap_seconds(now, wall)
            self.misses += self.gap
            self.gap = 0
            self.gap_start = now - self.lease.start + self.lease.offset
        self.request = None
        self.changed.notify_all()


@dataclass
class Source:
    changed: Condition
    running: bool = False
    in_flight: bool = False
    last_end: float | None = None
    retry_at: float = 0
    failures: int = 0

    def available(self, signal):
        cooldown = 0 if self.last_end is None else self.last_end + MIN_INTERVAL_MS[signal] / 1000
        return max(cooldown, self.retry_at)


class SignalSubscriptions:
    """One sleeping reader per demanded source, never one per subscriber.

    Passive and idle on-demand listeners only retain metadata. Assess freshness
    and gaps on access or publication. Only explicit waiters need a timer.
    """

    def __init__(self, binding, read, stop, blocked=None):
        self.binding = binding
        self.read = read
        self.stop = stop
        self.blocked = blocked
        self.lock = Lock()
        self.entries = {}
        self.sources = {}
        self.closed = False

    def _wake(self, entry):
        source = self.sources.get(entry.key)
        if source and entry.interval_ms:
            source.changed.notify()

    def _finish(self, entry, state):
        if entry.state == "active":
            entry.settle(monotonic(), time())
            entry.state = state
            self._wake(entry)

    def _refresh(self, entry, now, wall):
        if entry.state != "active":
            return
        if self.closed or self.stop.is_set():
            self._finish(entry, "stopped")
        elif entry.lease.elapsed(now, wall) >= entry.lease.duration:
            self._finish(entry, "expired")
        elif entry.request and not entry.request.remaining(now, wall):
            entry.settle(now, wall)
            self._wake(entry)

    def _live(self, key, now, wall):
        for entry in self.entries.values():
            if entry.state == "active" and (key is None or entry.key == key):
                self._refresh(entry, now, wall)
                if entry.state == "active":
                    yield entry

    def close(self):
        with self.lock:
            self.closed = True
            for entry in self.entries.values():
                self._finish(entry, "stopped")

    def suspend(self, organ_id):
        """End active leases. Resuming an organ does not restore capture authority."""
        with self.lock:
            for entry in self.entries.values():
                if entry.key[0] == organ_id and entry.interval_ms:
                    self._finish(entry, "power_blocked")

    def _source(self, key, now):
        # Subscription churn must never clear a hardware cooldown or error backoff.
        if key not in self.sources:
            if len(self.sources) >= MAX_SOURCES:
                self.sources = {k: s for k, s in self.sources.items()
                                if s.running or s.available(k[1]) > now}
            if len(self.sources) >= MAX_SOURCES:
                raise ValueError("采样源正在冷却，请稍后再试")
            self.sources[key] = Source(Condition(self.lock))
        return self.sources[key]

    def _start(self, key):
        source = self.sources.get(key)
        if source and source.running:
            source.changed.notify()
            return
        if sum(s.running for s in self.sources.values()) >= MAX_READERS:
            raise ValueError("同时主动采样的信号源已达上限")
        if not source:
            source = self._source(key, monotonic())
        source.running = True
        try:
            Thread(target=self._worker, args=(key, source), daemon=True, name="spinal-sampler").start()
        except RuntimeError:
            source.running = False
            raise ValueError("采样服务未能启动") from None

    def subscribe(self, organ_id, signal, duration_ms, interval_ms, max_samples,
                  max_age_ms=0, deadline_ms=0, on_demand=False):
        if (not isinstance(organ_id, str) or not organ_id or signal not in ("jpeg", "imu")
                or type(duration_ms) is not int or not 1 <= duration_ms <= MAX_LIFETIME_MS
                or type(max_samples) is not int or not 0 <= max_samples <= 10000):
            raise ValueError("请指定器官、信号、1–300000 毫秒的有效期和 0–10000 的样本上限")
        minimum = MIN_INTERVAL_MS[signal]
        if type(interval_ms) is not int or interval_ms != 0 and not minimum <= interval_ms <= MAX_LIFETIME_MS:
            raise ValueError(f"被动订阅用 0，主动采样间隔为 {minimum}–300000 毫秒")
        if any(type(ms) is not int or not 0 <= ms <= MAX_LIFETIME_MS for ms in (max_age_ms, deadline_ms)):
            raise ValueError("时效和交付期限须为 0–300000 毫秒，0 表示不限")
        if type(on_demand) is not bool or (on_demand and not interval_ms):
            raise ValueError("按需请求须指定正的采样间隔")
        key = self.binding(organ_id, signal, require_route=True)
        if interval_ms and self.blocked and self.blocked(organ_id):
            raise ValueError("器官正在休息，已阻止主动采样")
        with self.lock:
            now, wall = monotonic(), time()
            if self.closed or self.stop.is_set():
                raise ValueError("运行时已停止")
            if sum(1 for _ in self._live(None, now, wall)) >= MAX_SUBSCRIPTIONS:
                raise ValueError("信号订阅数量已达上限")
            sid = uuid4().hex
            entry = Subscription(sid, key, Window(now, wall, duration_ms / 1000), interval_ms,
                                 max_samples, Condition(self.lock), max_age_ms, deadline_ms, on_demand)
            if interval_ms and not on_demand:
                self._start(key)
            if len(self.entries) >= MAX_RECORDS:
                oldest = next(sid for sid, e in self.entries.items() if e.state != "active")
                del self.entries[oldest]
            self.entries[sid] = entry
            return self._view(entry, now, wall)

    def publish(self, sample, started, started_wall=None):
        """Only called after fresh acquisition. Do not retain the sample or media."""
        key = sample.organ_id, sample.signal, sample.binding
        with self.lock:
            if not self.entries:
                return
            now, wall = monotonic(), time()
            if started_wall is None:
                started_wall = sample.received - (sample.monotonic - started)
            metadata = None
            acquisition = Window(started, started_wall)
            age = acquisition.elapsed(now, wall) * 1000
            source = self.sources.get(key)
            if source:
                source.last_end = now
                source.failures = 0
                source.retry_at = 0
                if not source.in_flight:
                    source.changed.notify()
            for entry in self.entries.values():
                if (entry.state != "active" or sample.organ_id != entry.key[0]
                        or sample.signal != entry.key[1] or started < entry.lease.start):
                    continue
                self._refresh(entry, now, wall)
                if entry.state != "active":
                    continue
                if entry.key != key:
                    self._finish(entry, "binding_changed")
                    continue
                if entry.on_demand and (not entry.request or started < entry.request.start):
                    continue
                if entry.interval_ms:
                    if started < entry.next_due:
                        continue
                    entry.next_due = sample.monotonic + entry.interval_ms / 1000
                    entry.busy_until = 0
                if entry.max_age_ms and age > entry.max_age_ms:
                    entry.stale_drops += 1
                    if entry.on_demand:
                        entry.settle(now, wall)
                    continue
                if metadata is None:
                    metadata = sample.metadata()
                    metadata["acquisition_ms"] = round(max(sample.monotonic - started,
                                                           sample.received - started_wall) * 1000, 1)
                # All listeners share one receipt and clock, never the image data.
                entry.acquisition = acquisition
                entry.latest = metadata
                entry.sequence += 1
                if entry.max_samples and entry.sequence >= entry.max_samples:
                    self._finish(entry, "completed")
                else:
                    entry.settle(now, wall)

    def _view(self, entry, now, wall):
        source = self.sources.get(entry.key)
        latest = None
        age = entry.acquisition.elapsed(now, wall) * 1000 if entry.acquisition else None
        freshness = "empty"
        if entry.latest:
            if entry.max_age_ms and age > entry.max_age_ms:
                freshness = "stale"
            else:
                freshness = "fresh" if entry.max_age_ms else "unbounded"
                latest = {**entry.latest, "age_ms": max(0, int(age - entry.latest["acquisition_ms"]))}
        if entry.state == "active":
            entry.gap_seconds(now, wall)
        return {"subscription_id": entry.subscription_id, "organ_id": entry.key[0], "signal": entry.key[1],
                "state": entry.state, "interval_ms": entry.interval_ms, "max_samples": entry.max_samples,
                "remaining_ms": round(entry.lease.remaining(now, wall) * 1000) if entry.state == "active" else 0,
                "sequence": entry.sequence, "latest": latest, "errors": entry.errors,
                "on_demand": entry.on_demand, "request_pending": entry.request is not None,
                "max_age_ms": entry.max_age_ms, "freshness": freshness,
                "sample_age_ms": None if age is None else int(age), "stale_drops": entry.stale_drops,
                "deadline_ms": entry.deadline_ms, "deadline_misses": entry.misses + entry.gap,
                "overdue": entry.gap > 0,
                "backoff_ms": max(0, round((source.retry_at - now) * 1000))
                if source and entry.interval_ms and entry.state == "active" else 0}

    def _get(self, sid):
        if not isinstance(sid, str) or sid not in self.entries:
            raise ValueError("未找到订阅，可能已淘汰或服务已重启")
        return self.entries[sid]

    def status(self, subscription_id=None, after_sequence=None, wait_ms=0):
        if (type(wait_ms) is not int or not 0 <= wait_ms <= 10000
                or (after_sequence is not None and (type(after_sequence) is not int or after_sequence < 0))
                or (wait_ms and after_sequence is None)
                or (subscription_id is None and after_sequence is not None)):
            raise ValueError("等待新样本须提供订阅 ID 和上次序号，最长 10000 毫秒")
        with self.lock:
            now, wall = monotonic(), time()
            if subscription_id is None:
                return {"subscriptions": [self._view(e, now, wall) for e in self._live(None, now, wall)],
                        "reader_count": sum(s.running for s in self.sources.values())}
            entry = self._get(subscription_id)
            return self._wait(entry, after_sequence, wait_ms)

    def request_next(self, subscription_id, after_sequence, wait_ms=10000):
        """Open at most one bounded demand window for the consumer's current cursor."""
        if (type(after_sequence) is not int or after_sequence < 0
                or type(wait_ms) is not int or not 1 <= wait_ms <= 10000):
            raise ValueError("按需请求须提供上次序号和 1–10000 毫秒等待时间")
        with self.lock:
            entry = self._get(subscription_id)
            if not entry.on_demand or after_sequence > entry.sequence:
                raise ValueError("需要按需订阅和有效的上次序号")
            now, wall = monotonic(), time()
            self._refresh(entry, now, wall)
            if entry.state == "active" and after_sequence == entry.sequence and not entry.request:
                # A cooldown longer than the entire request needs no sampler.
                # A foreground read can still satisfy the waiting client.
                source = self._source(entry.key, now)
                due = max(now + COALESCE_SECONDS, entry.next_due, entry.busy_until,
                          source.available(entry.key[1]))
                if due - now < min(wait_ms / 1000, entry.lease.remaining(now, wall)):
                    self._start(entry.key)
                entry.gap_start = entry.lease.elapsed(now, wall)
                entry.request = Window(now, wall, wait_ms / 1000)
                entry.changed.notify_all()
            return self._wait(entry, after_sequence, wait_ms, entry.request)

    def _wait(self, entry, after, wait_ms, request=None):
        now, wall = monotonic(), time()
        limit = Window(now, wall, wait_ms / 1000)
        self._refresh(entry, now, wall)
        if entry.state == "active":
            entry.gap_seconds(now, wall)
        initial_gap = entry.gap
        while (after is not None and entry.sequence <= after and entry.state == "active"
               and (not request or request is entry.request)):
            left = min(limit.remaining(now, wall), entry.lease.remaining(now, wall))
            if entry.request:
                left = min(left, entry.request.remaining(now, wall))
            if entry.deadline_ms and entry.demand and not request:
                elapsed = entry.gap_seconds(now, wall)
                if entry.gap > initial_gap:
                    break
                left = min(left, (entry.gap + 1) * entry.deadline_ms / 1000 - elapsed)
            if left <= 0:
                break
            entry.changed.wait(left)
            now, wall = monotonic(), time()
            self._refresh(entry, now, wall)
        result = self._view(entry, now, wall)
        if after is not None:
            result["skipped"] = max(0, entry.sequence - after - 1)
        return result

    def unsubscribe(self, subscription_id):
        with self.lock:
            entry = self._get(subscription_id)
            now, wall = monotonic(), time()
            self._refresh(entry, now, wall)
            self._finish(entry, "stopped")
            return self._view(entry, now, wall)

    def _worker(self, key, source):
        # Do not acquire a registry or workflow lock under the subscription lock.
        while True:
            with self.lock:
                now, wall = monotonic(), time()
                users = [e for e in self._live(key, now, wall) if e.interval_ms and e.demand]
                if not users:
                    source.running = False
                    return
                # A fast consumer leaving must not restart a slow consumer's clock.
                due = max(min(e.due() for e in users), source.available(key[1]))
                left = min(min(e.lease.remaining(now, wall), e.demand.remaining(now, wall)) for e in users)
                wait = min(due - now, left)
                if wait > 0:
                    source.changed.wait(wait)
                    continue
                owners = [(e, e.demand) for e in users if max(e.next_due, e.busy_until) <= now]
                source.in_flight = True

            def eligible(entry, demand, now, wall):
                self._refresh(entry, now, wall)
                return entry.state == "active" and entry.demand is demand and entry.next_due <= now

            def wanted():
                if self.blocked and self.blocked(key[0]):
                    self.suspend(key[0])
                    return False
                with self.lock:
                    now, wall = monotonic(), time()
                    return any(eligible(e, demand, now, wall) for e, demand in owners)

            try:
                self.read(key, wanted)
            except BindingChanged:
                with self.lock:
                    for entry in self._live(key, monotonic(), time()):
                        self._finish(entry, "binding_changed")
            except Exception as error:
                # Do not expose backend exception text (paths, URLs, credentials).
                with self.lock:
                    now, wall = monotonic(), time()
                    failed = [e for e, demand in owners if eligible(e, demand, now, wall)]
                    if isinstance(error, OrganBusy):
                        for entry in failed:
                            # The existing foreground operation may yet supply this sample.
                            entry.busy_until = now + entry.interval_ms / 1000
                    elif failed:
                        source.failures = min(6, source.failures + 1)
                        interval = min(e.interval_ms for e in failed) / 1000
                        source.retry_at = now + min(60, interval * 2 ** source.failures)
                        for entry in failed:
                            entry.next_due = now + entry.interval_ms / 1000
                            entry.errors += 1
                            if entry.on_demand:
                                entry.settle(now, wall)
            finally:
                with self.lock:
                    source.last_end = monotonic()
                    source.in_flight = False


def register_subscriptions(expose, binding, read, stop, blocked=None):
    bus = SignalSubscriptions(binding, read, stop, blocked)

    @expose(threaded=True)
    def signal_subscribe(organ_id: str, signal: Literal["jpeg", "imu"], duration_ms: int = 30000,
                         interval_ms: int = 0, max_samples: int = 0, max_age_ms: int = 0,
                         deadline_ms: int = 0, on_demand: bool = False) -> dict:
        """Watch fresh samples. Passive by default. Only request a positive interval with explicit
        permission for active acquisition (JPEG >= 5000 ms, IMU >= 1000 ms). Duration <= 300000 ms.
        Set on_demand with a positive interval to sample only during signal_request_next.
        max_age_ms limits age from acquisition start. deadline_ms counts missed delivery periods.
        Each is 0 (disabled) or 1–300000 ms. Use max_samples=1 for a single accepted sample."""
        return bus.subscribe(organ_id, signal, duration_ms, interval_ms, max_samples,
                             max_age_ms, deadline_ms, on_demand)

    @expose(threaded=True)
    def signal_request_next(subscription_id: str, after_sequence: int, wait_ms: int = 10000) -> dict:
        """Request one fresh sample from an authorized on-demand subscription. Supply its current
        sequence (initially 0). Concurrent callers share a request. An old sequence only reads
        the result. No continuous sampling after the wait ends. Wait 1–10000 ms."""
        return bus.request_next(subscription_id, after_sequence, wait_ms)

    @expose(threaded=True, read_only=True)
    def signal_subscription_status(subscription_id: str | None = None,
                                   after_sequence: int | None = None, wait_ms: int = 0) -> dict:
        """Read metadata without starting acquisition. Latest is withheld if stale. Long wait up
        to 10 s after a known sequence, waking on delivery or a missed deadline. Deadline misses
        are gaps in delivery, skipped counts unread samples. Neither measures device packet loss."""
        return bus.status(subscription_id, after_sequence, wait_ms)

    @expose(threaded=True)
    def signal_unsubscribe(subscription_id: str) -> dict:
        """Stop this subscription. Other active listeners can keep the source running."""
        return bus.unsubscribe(subscription_id)

    return bus
