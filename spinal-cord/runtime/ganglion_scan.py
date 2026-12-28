"""Verify a registered Linux ganglion and annotate its existing topology host."""
import json
import re
import subprocess
import time
from uuid import uuid4

from body.client import SPINAL_PROTOCOL_VERSION
from ganglion_agent import SOCKET_PATH, service_evidence
from preview_control import remote_json

OBSERVATION_SECONDS = 40


def registrations(settings):
    try:
        return json.loads(settings.with_name("ganglions.json").read_text())
    except FileNotFoundError:
        return {}


def probe(ganglion_id, target):
    challenge = uuid4().hex
    try:
        reply = remote_json(target, ["curl", "-fsS", "--max-time", "3", "--unix-socket", SOCKET_PATH,
                                     f"http://localhost/v1/probe/{challenge}"], timeout=6)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    if (not isinstance(reply, dict) or reply.get("acknowledged") is not True
            or reply.get("challenge") != challenge or reply.get("ganglion_id") != ganglion_id):
        return {}
    return reply


def record_observation(registry, ganglion_id, config, reply):
    """Update the challenge observation while the caller holds the registry lock."""
    if reply.get("spinal_protocol_version") == SPINAL_PROTOCOL_VERSION:
        registry.ganglion_observations[ganglion_id] = (dict(config), time.monotonic())
    else:
        observation = registry.ganglion_observations.get(ganglion_id)
        if observation and observation[0] == config:
            registry.ganglion_observations.pop(ganglion_id)


def recently_verified(registry, ganglion_id, config):
    observation = registry.ganglion_observations.get(ganglion_id)
    return bool(observation and observation[0] == config and time.monotonic() - observation[1] < OBSERVATION_SECONDS)


def annotate(graph, ganglion_id, config, reply):
    address = config["address"]
    node_id = f"host:{address}"
    host = next((item for item in graph["hosts"] if item["id"] == node_id), None)
    if host is None:
        host = {"id": node_id, "address": address}
        graph["hosts"].append(host)
    version = reply.get("spinal_protocol_version")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){2}", version):
        version = None
    state = ("unavailable" if not reply else
             "verified" if version == SPINAL_PROTOCOL_VERSION else "unverified")
    host.update(name=config.get("name", ganglion_id), role="ganglion", foreign=True,
                ganglion_id=ganglion_id, wireless=bool(config.get("wireless")),
                ganglion_ack=bool(reply), ganglion_state=state,
                reflex_enabled=state == "verified" and reply.get("reflex_enabled") is True,
                agent_version=reply.get("agent_version"), spinal_protocol_version=version,
                protocol_alignment=("aligned" if version == SPINAL_PROTOCOL_VERSION else "mismatch")
                if version else "unknown", services=service_evidence(reply.get("services", [])))
    graph["links"].append({"from": "spinal-cord", "to": node_id, "purpose": "ganglion-probe",
                           "protocol": "SSH", "state": state})
