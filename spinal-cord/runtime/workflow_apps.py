"""User-owned workflow definitions interpreted by the agent."""
from hashlib import sha256
import json
import re
from threading import Lock
from uuid import uuid4

from capability_adapters import CAPABILITY_ID
from organs import KINDS, write_private_json
from reflex import current_attempt, validate_reflexes

IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
DEVICE_TRANSPORTS = ("USB", "BLE", "Wi-Fi", "TCP")


def identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value)


def text(value, limit):
    return isinstance(value, str) and 0 < len(value.strip()) <= limit


def validate_bindings(slots, bindings):
    if (not isinstance(bindings, dict) or not bindings.keys() <= slots.keys()
            or any(not identifier(value) for value in bindings.values())):
        raise ValueError("设备绑定包含未声明的角色或无效的器官 ID")


def validate_workflow(workflow):
    if not isinstance(workflow, dict) or set(workflow) != {"name", "purpose", "inputs", "slots", "steps"}:
        raise ValueError("流程需要名称、用途、输入、设备角色和步骤")
    if not text(workflow["name"], 80) or not text(workflow["purpose"], 500):
        raise ValueError("流程名称或用途无效")
    inputs, slots, steps = workflow["inputs"], workflow["slots"], workflow["steps"]
    if (not isinstance(inputs, dict) or len(inputs) > 16
            or any(not identifier(key) or not text(value, 200) for key, value in inputs.items())):
        raise ValueError("流程输入无效")
    if not isinstance(slots, dict) or len(slots) > 16:
        raise ValueError("设备角色无效")
    for key, requirement in slots.items():
        if not identifier(key) or not isinstance(requirement, dict):
            raise ValueError("设备角色应指定板型或能力")
        if "kind" in requirement:
            value = requirement["kind"]
            valid = (isinstance(value, str) and value in KINDS
                     and set(requirement) <= {"kind", "transport", "owner"}
                     and ("transport" not in requirement or requirement["transport"] in DEVICE_TRANSPORTS)
                     and ("owner" not in requirement or (value == "lcd147" and requirement["owner"] == "relay")))
        else:
            value = requirement.get("capability")
            valid = (set(requirement) == {"capability"} and isinstance(value, str)
                     and CAPABILITY_ID.fullmatch(value))
        if not valid:
            raise ValueError("设备角色的板型或能力无效")
    if (not isinstance(steps, list) or not 1 <= len(steps) <= 20
            or any(not isinstance(step, dict) or set(step) - {"reflex"} != {"action", "verify"}
                   or not all(text(step[key], 600) for key in ("action", "verify")) for step in steps)):
        raise ValueError("每一步需要操作和完成判据")
    validate_reflexes(workflow)


class WorkflowApps:
    def __init__(self, path):
        self.path = path
        self.lock = Lock()

    def catalog(self):
        try:
            records = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if not isinstance(records, dict):
            raise ValueError("流程 App 文件无效")
        return records

    def save(self, app_id, workflow, expected_revision, archived=False, preferred_organs=None):
        if (not identifier(app_id) or type(expected_revision) is not int or expected_revision < 0
                or type(archived) is not bool):
            raise ValueError("流程 App ID、版本或状态无效")
        validate_workflow(workflow)
        if preferred_organs is not None:
            validate_bindings(workflow["slots"], preferred_organs)
        with self.lock:
            records = self.catalog()
            previous = records.get(app_id)
            if (previous["revision"] if previous else 0) != expected_revision:
                raise ValueError("流程版本已变化，请重新读取")
            record = {"id": app_id, "revision": expected_revision + 1,
                      "archived": archived, "workflow": workflow}
            if preferred_organs is None and previous:
                preferred_organs = {
                    slot: organ for slot, organ in previous.get("preferred_organs", {}).items()
                    if previous["workflow"]["slots"][slot] == workflow["slots"].get(slot)
                }
            if preferred_organs:
                record["preferred_organs"] = preferred_organs
            records[app_id] = record
            write_private_json(self.path, records)
            return record

    def validate_catalog(self, records):
        if not isinstance(records, dict):
            raise ValueError("流程 App 备份无效")
        for app_id, record in records.items():
            if (not identifier(app_id) or not isinstance(record, dict)
                    or set(record) - {"preferred_organs"} != {"id", "revision", "archived", "workflow"}
                    or record["id"] != app_id
                    or type(record["revision"]) is not int or record["revision"] < 1
                    or type(record["archived"]) is not bool):
                raise ValueError("流程 App 备份字段无效")
            validate_workflow(record["workflow"])
            validate_bindings(record["workflow"]["slots"], record.get("preferred_organs", {}))

    def restore(self, records):
        self.validate_catalog(records)
        with self.lock:
            if self.path.exists():
                raise FileExistsError("已有流程 App 文件")
            if records:
                write_private_json(self.path, records)

    def prepare(self, app_id, bindings, snapshot):
        record = self.catalog().get(app_id)
        if not record or record["archived"]:
            raise ValueError("流程 App 不存在或已归档")
        report = binding_report(record["workflow"]["slots"], bindings, snapshot,
                                preferred_organs=record.get("preferred_organs"))
        return {**record, "bindings": report, "ready": all(item["state"] == "ready" for item in report)}


def binding_report(slots, bindings, snapshot, *, preferred_organs=None):
    validate_bindings(slots, bindings)

    devices = {entry["identity"].removeprefix("organ:"): entry
               for entry in snapshot["devices"] if (entry.get("identity") or "").startswith("organ:")}
    adapters = {entry["organ_id"]: entry for entry in snapshot["capability_organs"]}
    relay_owners = {route["organ_id"] for route in snapshot.get("organ_routes", [])}

    def target_state(requirement, target):
        if "kind" in requirement:
            device = devices.get(target, {})
            state = ("unknown_target" if not device else "wrong_kind" if device.get("kind") != requirement["kind"]
                     else "ready" if device.get("state") == "ready" else "unavailable")
            if state == "ready":
                if "transport" in requirement and device.get("transport") != requirement["transport"]:
                    state = "wrong_transport"
                elif requirement.get("owner") == "relay" and target not in relay_owners:
                    state = "needs_relay_owner"
        else:
            adapter = adapters.get(target)
            state = ("unknown_target" if adapter is None else "ready" if any(
                cap["id"] == requirement["capability"] and cap.get("available") is True
                for cap in adapter["capabilities"]
            ) else "unavailable")
        return state

    bindings_report = []
    for slot, requirement in slots.items():
        target = bindings.get(slot)
        state = target_state(requirement, target) if target else "needs_selection"
        result = {"slot": slot, "organ_id": target, "state": state, **requirement}
        if state == "needs_selection":
            candidates = devices if "kind" in requirement else adapters
            states = {candidate: target_state(requirement, candidate) for candidate in sorted(candidates)
                      if identifier(candidate)}
            result["choices"] = [candidate for candidate, current in states.items() if current == "ready"]
            preferred = (preferred_organs or {}).get(slot)
            if preferred in result["choices"]:
                result["suggested_organ_id"] = preferred
            elif preferred:
                device = devices.get(preferred, {})
                result["preferred_device"] = {
                    "organ_id": preferred, "state": states.get(preferred, "unknown_target"),
                    **({"label": device["role"]} if device.get("role") else {}),
                    **({"actual_transport": device.get("transport")} if "transport" in requirement else {}),
                }
            if "kind" in requirement and not result["choices"]:
                result["blocked_choices"] = [
                    {"organ_id": candidate, "state": current,
                     **({"label": devices[candidate]["role"]} if devices[candidate].get("role") else {}),
                     **({"actual_transport": devices[candidate].get("transport")} if "transport" in requirement else {})}
                    for candidate, current in states.items() if current in ("unavailable", "wrong_transport", "needs_relay_owner")
                ]
        if requirement.get("owner") == "relay" and state != "ready" and not result.get("choices"):
            result["relay_checks"] = [
                {"name": host.get("name") or "远端电脑",
                 "state": ("host_unreachable" if host.get("error")
                           else host.get("display_owner_state") or "owner_unconfigured")}
                for host in snapshot.get("topology", {}).get("hosts", [])
                if host.get("role") == "relay-brain"
            ]
        if target in devices and "transport" in requirement:
            result["actual_transport"] = devices[target].get("transport")
        if target in devices and "kind" in requirement:
            usb_identity = devices[target].get("usb_identity")
            if isinstance(usb_identity, str) and usb_identity:
                result["usb_binding_digest"] = sha256(usb_identity.encode()).hexdigest()
        bindings_report.append(result)
    return bindings_report


class WorkflowRuns:
    """Persist an agent's step reports without invoking devices."""
    def __init__(self, directory):
        self.directory = directory
        self.lock = Lock()

    def path(self, run_id):
        if not identifier(run_id):
            raise ValueError("流程运行 ID 无效")
        return self.directory / (run_id + ".json")

    def read(self, run_id):
        try:
            return json.loads(self.path(run_id).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ValueError("找不到这次流程运行") from None

    def authorize_attempt(self, run_id, attempt_id, organ_id, effect=None, snapshot=None):
        if run_id is None and attempt_id is None:
            return
        if not identifier(run_id) or not isinstance(attempt_id, str) or not re.fullmatch(r"[0-9a-f]{32}", attempt_id):
            raise ValueError("请同时提供本次运行和步骤尝试 ID")
        with self.lock:
            run = self.read(run_id)
            if run["status"] != "in_progress" or run.get("attempt_id") != attempt_id:
                raise ValueError("此流程尝试已结束或不再有效")
            if "reflex" in run["workflow"]["steps"][run["step"]] and current_attempt.get() != attempt_id:
                raise ValueError("反射弧的步骤只能由运行时执行")
            bindings = [binding for binding in run["bindings"] if binding["organ_id"] == organ_id]
            if not bindings:
                raise ValueError("此器官不在本次运行的已确认设备中")
            if snapshot is not None:
                self.check_current_bindings(run, bindings, snapshot)
            if effect is not None:
                action, payload_digest = effect
                intent = {"attempt_id": attempt_id, "organ_id": organ_id,
                          "action": action, "payload_digest": payload_digest}
                effects = run.setdefault("effects", [])
                if any(all(existing.get(key) == value for key, value in intent.items()) for existing in effects):
                    raise ValueError("同一次尝试已登记这个动作，请先核对设备结果")
                if len(effects) >= 128:
                    raise ValueError("本次运行的设备动作记录已满")
                effects.append(intent)
                write_private_json(self.path(run_id), run)
                return intent

    def check_current_bindings(self, run, bindings, snapshot):
        slots = {item["slot"]: run["workflow"]["slots"][item["slot"]] for item in bindings}
        targets = {item["slot"]: item["organ_id"] for item in bindings}
        checked = binding_report(slots, targets, snapshot)
        unavailable = [f"{item['slot']} ({item['state']})" for item in checked if item["state"] != "ready"]
        if unavailable:
            raise ValueError("运行设备不可用：" + ", ".join(unavailable))
        current_by_slot = {item["slot"]: item for item in checked}
        replaced = [item["slot"] for item in bindings
                    if item.get("usb_binding_digest") and item["usb_binding_digest"]
                    != current_by_slot[item["slot"]].get("usb_binding_digest")]
        if replaced:
            raise ValueError("本次运行的 USB 绑定已变化，请核对原步骤并确认新的运行：" + ", ".join(replaced))

    def record_effect_receipt(self, run_id, intent, receipt):
        if intent is None or not receipt:
            return
        with self.lock:
            run = self.read(run_id)
            for effect in run.get("effects", []):
                if all(effect.get(key) == value for key, value in intent.items()):
                    if "receipt" not in effect:
                        effect["receipt"] = receipt
                        write_private_json(self.path(run_id), run)
                    return

    def recent(self, app_id):
        runs = sorted(self.directory.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
        matches = []
        for path in runs:
            run = self.read(path.stem)
            if app_id is None or run["app_id"] == app_id:
                matches.append({key: run[key] for key in ("id", "app_id", "status", "step", "revision")})
                if len(matches) == 20:
                    break
        return {"runs": matches}

    def start(self, run_id, prepared):
        if not prepared["ready"]:
            raise ValueError("设备尚未准备好，无法开始流程")
        path = self.path(run_id)
        identity = {"app_id": prepared["id"], "app_revision": prepared["revision"],
                    "bindings": prepared["bindings"]}
        with self.lock:
            if path.exists():
                existing = self.read(run_id)
                bindings = [{key: value for key, value in current.items()
                             if key != "usb_binding_digest" or key in previous}
                            for previous, current in zip(existing["bindings"], identity["bindings"])]
                if (existing["app_id"] != identity["app_id"] or existing["app_revision"] != identity["app_revision"]
                        or len(existing["bindings"]) != len(identity["bindings"]) or existing["bindings"] != bindings):
                    raise ValueError("此运行 ID 已用于其他流程或设备")
                return existing
            run = {"id": run_id, **identity, "workflow": prepared["workflow"], "status": "ready",
                   "step": 0, "revision": 1, "reports": []}
            write_private_json(path, run)
            return run

    def advance(self, run_id, expected_revision, event, observation, snapshot=None, *, proof=None):
        if event not in ("begin", "verified", "blocked", "retry", "stop"):
            raise ValueError("未知的流程运行操作")
        if event in ("verified", "blocked", "retry") and not text(observation, 600):
            raise ValueError("请附上本步的结果、阻塞原因或确认可重试的依据")
        if not isinstance(observation, str) or (observation and not text(observation, 600)):
            raise ValueError("运行记录太长或无效")
        with self.lock:
            run = self.read(run_id)
            if type(expected_revision) is not int or run["revision"] != expected_revision:
                raise ValueError("运行状态已变化，请重新读取")
            status = run["status"]
            if event == "begin" and status == "ready":
                self.check_current_bindings(run, run["bindings"], snapshot)
                run["attempt_id"] = uuid4().hex
                next_status = "in_progress"
            elif event == "verified" and status in ("in_progress", "blocked"):
                next_status = "completed" if run["step"] + 1 == len(run["workflow"]["steps"]) else "ready"
            elif event == "blocked" and (status == "in_progress" or
                                         status == "ready" and "reflex" in run["workflow"]["steps"][run["step"]]):
                next_status = "blocked"
            elif event == "retry" and status == "blocked":
                next_status = "ready"
            elif event == "stop" and status in ("ready", "in_progress", "blocked"):
                next_status = "stopped"
            else:
                raise ValueError("该操作与当前运行状态不符")
            if len(run["reports"]) >= 119 and event != "stop":
                raise ValueError("本次流程记录已满，可以停止这次运行")
            report = {"step": run["step"], "event": event, "observation": observation}
            if proof is not None:
                report["proof"] = proof
            if "attempt_id" in run:
                report["attempt_id"] = run["attempt_id"]
            run["reports"].append(report)
            if event == "verified":
                run["step"] += 1
            if event in ("verified", "retry", "stop"):
                run.pop("attempt_id", None)
            run.update(status=next_status, revision=expected_revision + 1)
            write_private_json(self.path(run_id), run)
            return run
