"""Delegate one reviewed workflow run to a registered ganglion, never arbitrary commands."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import subprocess
from time import monotonic, time
from typing import Literal
from uuid import uuid4

from ganglion_agent import SOCKET_PATH, valid_reflex_result
from ganglion_scan import SPINAL_PROTOCOL_VERSION, probe, registrations
from preview_control import remote_json
from reflex import validate_reflexes
from workflow_apps import identifier


OPERATIONS = ("execute", "status", "stop")
MAX_PERMITS = 64


def _fingerprint(registry, run):
    """Pin the reviewed definition, routes and physical USB bindings, not display labels."""
    targets = {row["organ_id"] for row in run["bindings"]}
    snapshot = registry.snapshot()
    if any(route["organ_id"] in targets for route in snapshot.get("organ_routes", [])):
        raise ValueError("神经节不能再次转交给其他中继")
    with registry.lock:
        records = {}
        for target in targets:
            record = registry.organs.records.get(target)
            if not record:
                raise ValueError("器官未在神经节本地登记")
            records[target] = [record, registry.organs.read_gateway(record["kind"], target),
                               registry.organs.displays.get(target)]
        fields = [run["app_id"], run["app_revision"], run["workflow"], run["bindings"], records]
        return sha256(json.dumps(fields, sort_keys=True).encode()).digest()


@dataclass
class Permit:
    ganglion_id: str
    run_id: str
    revision: int
    fingerprint: bytes
    expires: float
    wall_expires: float
    result: dict

    def remaining(self):
        return min(self.expires - monotonic(), self.wall_expires - time())

    def check(self, registry, run):
        if self.result["state"] not in ("authorized", "in_progress", "ready") or self.remaining() <= 0:
            raise ValueError("神经节授权已结束")
        if self.fingerprint != _fingerprint(registry, run):
            raise ValueError("神经节任务或链路已变化，需重新核对")

    def record(self, run):
        # Freeze each permit's own outcome. A later manual retry on this run is
        # not proof that the delegated action succeeded.
        state = run["status"]
        if state == "blocked" and self.remaining() <= 0:
            state = "expired"
        self.result.update(state=state, step=run["step"], verified=sum(
            event["event"] == "verified" and "proof" in event
            and event["proof"].get("source") != "manual" for event in run["reports"]))


def _validate(ganglion_id, operation, permit_id):
    if (not identifier(ganglion_id) or operation not in OPERATIONS or not isinstance(permit_id, str)
            or not re.fullmatch("[a-f0-9]{32}", permit_id)):
        raise ValueError("神经节、操作或授权编号无效")


def remote_reflex(settings, ganglion_id, operation, permit_id):
    _validate(ganglion_id, operation, permit_id)
    config = registrations(settings).get(ganglion_id)
    if not isinstance(config, dict) or not isinstance(config.get("ssh_target"), str):
        raise ValueError("当前机体未登记此神经节")
    target = config["ssh_target"]
    hello = probe(ganglion_id, target)
    if hello.get("spinal_protocol_version") != SPINAL_PROTOCOL_VERSION or hello.get("reflex_enabled") is not True:
        raise ValueError("未核验神经节协议或本地反射弧未启用")
    if registrations(settings).get(ganglion_id) != config:
        raise ValueError("神经节登记已变化")
    identity = {"ganglion_id": ganglion_id, "spinal_protocol_version": SPINAL_PROTOCOL_VERSION,
                "challenge": uuid4().hex}
    payload = {**identity, "operation": operation, "permit_id": permit_id}
    try:
        reply = remote_json(target, ["curl", "-fsS", "--max-time", "6", "--unix-socket", SOCKET_PATH,
                                     "-H", "Content-Type: application/json", "--data-binary", "@-",
                                     "http://localhost/v1/reflex"], json.dumps(payload), timeout=10)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError("未收到神经节回执，请按原授权查询状态，勿重新下发") from None
    if (not isinstance(reply, dict) or reply.get("acknowledged") is not True
            or not all(reply.get(k) == v for k, v in identity.items())
            or not valid_reflex_result(reply.get("result"))):
        raise ValueError("无法核验神经节回执")
    return {"ganglion_id": ganglion_id, **reply["result"]}


def register_ganglion_reflex(expose, registry, commands, reflexes):
    # Every grant is ephemeral, scoped to one profile and one run, and serialized
    # with the worker's arm/stop transitions. A restart cannot recreate authority.
    permits = {}

    @expose(threaded=True)
    def ganglion_reflex_authorize(ganglion_id: str, run_id: str, expected_revision: int,
                                  confirm_bindings: dict, valid_ms: int = 60000) -> dict:
        """On the executing host only, authorize one ready reflex after reviewing all steps and devices.
        This grants no sensor capture, installation, upgrade, or other command. Never log the permit ID.
        The deadline applies to subsequent steps too. Authorizing does not start execution."""
        if (not identifier(ganglion_id) or type(valid_ms) is not int or not 1 <= valid_ms <= 300000
                or type(expected_revision) is not int):
            raise ValueError("神经节 ID、修订号或授权期限无效")
        with reflexes.changed:
            run = reflexes.runs.read(run_id)
            if (run["status"] != "ready" or run["revision"] != expected_revision
                    or "reflex" not in run["workflow"]["steps"][0]):
                raise ValueError("仅可授权当前就绪的反射弧")
            validate_reflexes(run["workflow"])
            reflexes._check_definition(run)
            if confirm_bindings != {row["slot"]: row["organ_id"] for row in run["bindings"]}:
                raise ValueError("请核对当前神经节的器官绑定")
            reflexes.runs.check_current_bindings(run, run["bindings"], registry.snapshot())
            if any(registry.power.blocked(target) for target in confirm_bindings.values()):
                raise ValueError("器官正在休息")
            for key, grant in list(permits.items()):
                if grant.remaining() <= 0 or grant.result["state"] in ("stopped", "expired"):
                    if len(permits) >= MAX_PERMITS:
                        del permits[key]
                elif grant.run_id == run_id and grant.revision == expected_revision:
                    raise ValueError("该运行已有有效授权")
            if len(permits) >= MAX_PERMITS:
                raise ValueError("神经节授权数量已达上限")
            permit_id = uuid4().hex
            duration = valid_ms / 1000
            summary = {"state": "authorized", "simulated": not run["bindings"], "verified": 0,
                       "step": run["step"], "total": len(run["workflow"]["steps"])}
            grant = Permit(ganglion_id, run_id, expected_revision, _fingerprint(registry, run),
                           monotonic() + duration, time() + duration, summary)
            permits[permit_id] = grant
            return {"permit_id": permit_id, "ganglion_id": ganglion_id, "valid_ms": valid_ms, **summary}

    def local(ganglion_id, operation, permit_id):
        _validate(ganglion_id, operation, permit_id)
        with reflexes.changed:
            grant = permits.get(permit_id)
            if not grant or grant.ganglion_id != ganglion_id:
                raise ValueError("当前神经节没有此授权")
            state = grant.result["state"]
            if state == "authorized":
                run = reflexes.runs.read(grant.run_id)
                if grant.remaining() <= 0 or run["revision"] != grant.revision or run["status"] != "ready":
                    grant.result["state"] = "expired"
                elif operation == "stop":
                    grant.result["state"] = "stopped"
                elif operation == "execute":
                    grant.check(registry, run)
                    bindings = {row["slot"]: row["organ_id"] for row in run["bindings"]}
                    grant.record(reflexes.execute(grant.run_id, grant.revision, bindings, permit=grant))
            elif state == "in_progress" and operation == "stop":
                trigger = reflexes.active.get(grant.run_id)
                if trigger and trigger.permit is grant:
                    run = reflexes.runs.read(grant.run_id)
                    reflexes.report(grant.run_id, run["revision"], "stop", "神经节已停止后续步骤", None)
            return dict(grant.result)

    # The controller may not choose an endpoint. The loopback bridge calls only this local handler.
    commands["ganglion_reflex_local"] = local

    @expose(threaded=True)
    def ganglion_reflex(ganglion_id: str, operation: Literal["execute", "status", "stop"],
                        permit_id: str) -> dict:
        """Control a pre-authorized reflex over a registered ganglion. After a lost reply request status
        with the same permit. Only progress and verified counts are returned, never samples or inputs."""
        return remote_reflex(registry.settings, ganglion_id, operation, permit_id)
