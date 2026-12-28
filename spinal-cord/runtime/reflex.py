"""One-shot, profile-local workflow steps. Text is never interpreted as a command."""
import base64
from contextvars import ContextVar
from dataclasses import dataclass
from threading import Condition, Thread
from time import monotonic, time

MAX_PENDING = 8
current_attempt = ContextVar("reflex_attempt", default=None)
SOURCES = {"imu": ("lcd147",), "jpeg": ("xiao-cam", "recamera", "mac-camera")}
DISPLAYS = {"lcd147": "lcd147_display", "ee05": "ee05_display"}


def demo():
    return {"id": "reflex-demo", "workflow": {
        "name": "小屏打招呼", "purpose": "在虚拟屏上依次微笑和比心，自动检查两次画面",
        "inputs": {}, "slots": {},
        "steps": [{"action": action, "verify": "虚拟屏像素回读一致",
                   "reflex": {"on": {"delay_ms": delay}, "show": {"mood": mood}}}
                  for action, mood, delay in (("微笑", "happy", 100), ("比心", "love", 1000))],
    }}


def validate_reflexes(workflow):
    if not any("reflex" in step for step in workflow["steps"]):
        return
    slots = workflow["slots"]
    used = set()

    def role(slot, allowed):
        if not isinstance(slot, str) or slots.get(slot, {}).get("kind") not in allowed:
            raise ValueError("反射弧角色缺失或器官类型不匹配")
        used.add(slot)

    for step in workflow["steps"]:
        rule = step.get("reflex")
        if not isinstance(rule, dict) or set(rule) != {"on", "show"}:
            raise ValueError("反射弧的每一步都需要 on 和 show，不能混入手动步骤")
        on, show = rule["on"], rule["show"]
        if not isinstance(on, dict) or not isinstance(show, dict):
            raise ValueError("反射弧需要触发条件和显示目标")
        if set(on) == {"delay_ms"}:
            duration = on["delay_ms"]
        elif set(on) - {"max_age_ms"} == {"slot", "signal", "timeout_ms"} and on["signal"] in ("imu", "jpeg"):
            role(on["slot"], SOURCES[on["signal"]])
            duration = on["timeout_ms"]
            if "max_age_ms" in on and (type(on["max_age_ms"]) is not int or not 1 <= on["max_age_ms"] <= 300_000):
                raise ValueError("反射弧信号最大时长为 1–300000 毫秒")
        else:
            raise ValueError("反射弧只支持延时或等待一个新信号")
        if type(duration) is not int or not 1 <= duration <= 300_000:
            raise ValueError("反射弧每步等待时间为 1–300000 毫秒")
        if set(show) - {"slot", "mood"} or show.get("mood") not in ("happy", "love", "sleep"):
            raise ValueError("反射弧只支持内置表情")
        if "slot" in show:
            role(show["slot"], DISPLAYS)
    if workflow["inputs"] or used != slots.keys():
        raise ValueError("反射弧不能包含外部输入或未使用的角色")


class _ExpiredSignal(ValueError):
    """Raised only before a display action has been reserved."""


@dataclass
class Trigger:
    armed: float
    deadline: float
    wall_deadline: float
    source: tuple | None
    targets: tuple
    permit: object | None = None
    max_age_ms: int | None = None
    sample_id: str | None = None
    sample_deadline: float = 0
    sample_wall_deadline: float = 0
    phase: str = "waiting"

    def remaining(self):
        remaining = self.deadline - monotonic()
        # A suspended host may stop its monotonic clock. Never let an old
        # signal through on resume, or shorten a delay on a wall-clock jump.
        return min(remaining, self.wall_deadline - time()) if self.source else remaining

    def fresh(self):
        return monotonic() < self.sample_deadline and time() < self.sample_wall_deadline

    def offer(self, sample, started, started_wall):
        if self.sample_id and self.fresh():
            return False
        self.sample_id = None
        self.sample_deadline, self.sample_wall_deadline = self.deadline, self.wall_deadline
        if self.max_age_ms is not None:
            if started_wall is None:
                started_wall = sample.received - (sample.monotonic - started)
            age = self.max_age_ms / 1000
            self.sample_deadline = min(self.deadline, started + age)
            self.sample_wall_deadline = min(self.wall_deadline, started_wall + age)
        if not self.fresh():
            return False
        self.sample_id = sample.sample_id
        return True

    def check_signal(self):
        if self.source and not self.fresh():
            raise _ExpiredSignal("信号已过期，未下发动作")


class ReflexRuntime:
    """One worker per active run. Only a fresh, already acquired sample can wake it."""

    def __init__(self, registry, workflows, runs, commands, sensor_binding):
        self.registry = registry
        self.workflows = workflows
        self.runs = runs
        self.commands = commands
        self.sensor_binding = sensor_binding
        self.changed = Condition()
        self.active = {}
        self.closed = False

    def close(self):
        with self.changed:
            self.closed = True
            self.changed.notify_all()

    def suspend(self, organ_id):
        """Do not automatically replay a waiting action after a quiet period."""
        with self.changed:
            for run_id, trigger in list(self.active.items()):
                if organ_id in trigger.targets:
                    run = self.runs.read(run_id)
                    if run["status"] == "in_progress":
                        self._block(run, "器官暂停后台访问，已发出的动作请核对回执")
                        del self.active[run_id]
            self.changed.notify_all()

    def publish(self, sample, started, started_wall=None):
        with self.changed:
            wake = False
            for trigger in self.active.values():
                if (trigger.phase == "waiting"
                        and trigger.source == (sample.organ_id, sample.signal, sample.binding)
                        and trigger.armed <= started <= sample.monotonic <= trigger.deadline):
                    if trigger.remaining() <= 0 or trigger.offer(sample, started, started_wall):
                        wake = True
            if wake:
                self.changed.notify_all()

    def status(self, run_id):
        with self.changed:
            run = self.runs.read(run_id)
            if "reflex" in run["workflow"]["steps"][0] and run["status"] == "in_progress":
                current = self.active.get(run_id)
                run["reflex_phase"] = current.phase if current else "interrupted"
                if current and current.phase == "waiting" and current.remaining() <= 0:
                    self.changed.notify_all()
            return run

    def report(self, run_id, revision, event, observation, snapshot):
        with self.changed:
            run = self.runs.read(run_id)
            proof = None
            if "reflex" in run["workflow"]["steps"][0]:
                if event != "stop" and not (run["status"] == "blocked" and event in ("retry", "verified")):
                    raise ValueError("请用 workflow_run_execute 执行反射弧，或用 stop 停止")
                if event == "verified":
                    if not self._effect(run):
                        raise ValueError("本步没有登记设备操作，无法核对完成")
                    proof = {"source": "manual", "simulated": False}
            result = self.runs.advance(run_id, revision, event, observation, snapshot, proof=proof)
            if event == "stop":
                trigger = self.active.pop(run_id, None)
                if trigger and trigger.permit:
                    trigger.permit.record(result)
                self.changed.notify_all()
            return result

    def _check_definition(self, run):
        record = self.workflows.catalog().get(run["app_id"])
        if (not record or record["archived"] or record["revision"] != run["app_revision"]
                or record["workflow"] != run["workflow"]):
            raise ValueError("反射弧已修改或归档，请重新核对步骤和设备")

    def execute(self, run_id, revision, confirm_bindings, *, permit=None):
        with self.changed:
            run = self.runs.read(run_id)
            if type(revision) is not int or revision != run["revision"]:
                raise ValueError("运行状态已变化，请重新读取")
            if "reflex" not in run["workflow"]["steps"][0]:
                raise ValueError("普通工作流仍由 Agent 逐步执行")
            if run_id in self.active or run["status"] not in ("ready", "in_progress"):
                raise ValueError("该运行正在执行或当前状态不允许执行")
            if self.closed or self.registry.stop.is_set() or len(self.active) >= MAX_PENDING:
                raise ValueError("运行时已停止或反射弧并发已满")
            self._check_definition(run)
            validate_reflexes(run["workflow"])
            targets = {item["slot"]: item["organ_id"] for item in run["bindings"]}
            if (confirm_bindings if confirm_bindings is not None else {}) != targets:
                raise ValueError("请核对本次反射弧的所有目标，并传入相同的 confirm_bindings")
            if run["status"] == "in_progress":
                # On restart, never submit an already reserved device operation twice.
                if self._effect(run):
                    run = self._settle_device(run)
                    if run["status"] != "ready":
                        return run
                else:
                    self.runs.check_current_bindings(run, run["bindings"], self.registry.snapshot())
            run, trigger = self._arm(run, targets, permit)
            try:
                Thread(target=self._work, args=(run, targets, trigger), daemon=True, name="spinal-reflex").start()
            except RuntimeError:
                self.active.pop(run_id)
                raise
            return {**run, "reflex_phase": "waiting"}

    def _arm(self, run, targets, permit):
        if any(self.registry.power.blocked(target) for target in targets.values()):
            raise ValueError("器官正在休息，无法启动反射弧")
        if permit:
            permit.check(self.registry, run)
        on = run["workflow"]["steps"][run["step"]]["reflex"]["on"]
        source = (self.sensor_binding(targets[on["slot"]], on["signal"], require_route=True)
                  if "signal" in on else None)
        if run["status"] == "ready":
            run = self.runs.advance(run["id"], run["revision"], "begin", "", self.registry.snapshot())
        now = monotonic()
        duration = on.get("timeout_ms", on.get("delay_ms")) / 1000
        trigger = Trigger(now, now + duration, time() + duration, source, tuple(targets.values()),
                          permit, on.get("max_age_ms"))
        self.active[run["id"]] = trigger
        return run, trigger

    def _effect(self, run):
        if "attempt_id" not in run:
            return None
        return next((effect for effect in self.runs.read(run["id"]).get("effects", [])
                     if effect["attempt_id"] == run["attempt_id"]), None)

    def _settle_device(self, run, sample_id=None):
        effect = self._effect(run) or {}
        receipt = effect.get("receipt", {})
        slot = run["workflow"]["steps"][run["step"]]["reflex"]["show"].get("slot")
        target = next((item for item in run["bindings"] if item["slot"] == slot), {})
        kind = target.get("kind")
        matches = (kind in DISPLAYS and effect.get("action") == DISPLAYS[kind]
                   and effect.get("organ_id") == target["organ_id"])
        confirmed = (kind == "lcd147" and receipt.get("display") == "acknowledged"
                     or kind == "ee05" and receipt.get("refresh") == "complete"
                     and type(receipt.get("ticket")) is int and 0 < receipt["ticket"] <= 0xffffffff)
        if matches and confirmed:
            return self.runs.advance(run["id"], run["revision"], "verified", "已核对屏幕回执",
                                     proof={"simulated": False, "sample_id": sample_id})
        return self._block(run, "未取得屏幕完成回执，请先核对设备状态和已有票据")

    def _block(self, run, observation):
        result = self.runs.advance(run["id"], run["revision"], "blocked", observation)
        trigger = self.active.get(run["id"])
        if trigger and trigger.permit:
            trigger.permit.record(result)
        return result

    def reserve_display(self, run_id, attempt_id, organ_id, effect, snapshot):
        """Recheck the grant after rendering, immediately before reserving a write."""
        with self.changed:
            trigger = self.active.get(run_id)
            if trigger:
                run = self.runs.read(run_id)
                self._check_definition(run)
                if self.registry.power.blocked(organ_id):
                    raise ValueError("器官暂停后台访问")
                if trigger.permit:
                    trigger.permit.check(self.registry, run)
                trigger.check_signal()
            intent = self.runs.authorize_attempt(run_id, attempt_id, organ_id, effect, snapshot)
            return intent, bool(trigger and trigger.permit)

    def _display(self, run, targets):
        show = run["workflow"]["steps"][run["step"]]["reflex"]["show"]
        if "slot" not in show:
            result = self.commands["first_signal"](show["mood"])
            if not result["verified"] or not result["simulated"] or result["mood"] != show["mood"]:
                raise ValueError("虚拟屏回读失败")
            return result
        from virtual_panel import frame

        slot = show["slot"]
        kind = run["workflow"]["slots"][slot]["kind"]
        image = base64.b64encode(frame(show["mood"])).decode("ascii")
        token = current_attempt.set(run["attempt_id"])
        try:
            self.commands[DISPLAYS[kind]](organ_id=targets[slot], image_base64=image,
                                          run_id=run["id"], attempt_id=run["attempt_id"])
        finally:
            current_attempt.reset(token)
        return None

    def _work(self, run, targets, trigger):
        run_id = run["id"]
        try:
            while True:
                with self.changed:
                    while self.active.get(run_id) is trigger and not self.closed and not self.registry.stop.is_set():
                        remaining = trigger.remaining()
                        if trigger.permit:
                            remaining = min(remaining, trigger.permit.remaining())
                        if trigger.sample_id or remaining <= 0:
                            break
                        self.changed.wait(remaining)
                    else:
                        return
                    if trigger.permit:
                        if trigger.permit.remaining() <= 0:
                            self._block(run, "神经节授权已过期，未下发新动作")
                            return
                        trigger.permit.check(self.registry, run)
                    if any(self.registry.power.blocked(target) for target in trigger.targets):
                        self._block(run, "器官暂停后台访问，未下发新动作")
                        return
                    if trigger.source and (not trigger.sample_id or trigger.remaining() <= 0):
                        self._block(run, "等待有效信号超时，未显示")
                        return
                    if trigger.source and self.sensor_binding(*trigger.source[:2]) != trigger.source:
                        self._block(run, "信号来源已变更，未显示")
                        return
                    self._check_definition(run)
                    self.runs.check_current_bindings(run, run["bindings"], self.registry.snapshot())
                    trigger.phase = "dispatching"
                # Never hold the lifecycle lock over device I/O. The display tool
                # reserves the effect under the run lock before sending anything.
                try:
                    trigger.check_signal()
                    result = self._display(run, targets)
                except _ExpiredSignal:
                    # No write reserved. Continue the same one-shot wait with
                    # its original deadline, without initiating another read.
                    with self.changed:
                        if self.active.get(run_id) is not trigger:
                            return
                        trigger.sample_id = None
                        trigger.phase = "waiting"
                    continue
                with self.changed:
                    if self.active.get(run_id) is not trigger:
                        return
                    if result:
                        run = self.runs.advance(run_id, run["revision"], "verified", "虚拟屏像素回读一致",
                                                proof={**result, "sample_id": trigger.sample_id})
                    else:
                        run = self._settle_device(run, trigger.sample_id)
                    if trigger.permit and run["status"] != "blocked":
                        trigger.permit.record(run)
                    if run["status"] != "ready" or self.closed or self.registry.stop.is_set():
                        return
                    run, trigger = self._arm(run, targets, trigger.permit)
                    if trigger.permit:
                        trigger.permit.record(run)
        except Exception:
            # Do not persist exception strings, which can contain endpoint details.
            with self.changed:
                if self.active.get(run_id) is trigger:
                    if run["status"] == "in_progress":
                        self._block(run, "设备、流程或显示结果无法确认，请核对绑定和回执")
                    elif run["status"] == "ready":
                        # The previous step completed, but the next could not be armed.
                        self._block(run, "下一步的设备或信号链路不可用")
        finally:
            with self.changed:
                if self.active.get(run_id) is trigger:
                    del self.active[run_id]
