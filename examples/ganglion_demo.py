"""Run an isolated, two-process ganglion with a virtual panel and no device workers."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4

import httpx

root = Path(__file__).resolve().parents[1]
runtime = root / "spinal-cord/runtime"
sys.path[:0] = [str(runtime), str(root / "sdk/py"), str(root)]
from body.client import SPINAL_PROTOCOL_VERSION
from ganglion_agent import SOCKET_PATH, valid_reflex_result
from user_profile import initialize, profile_id, register_service


def stop(process):
    process.terminate()
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def local(client, name, **args):
    response = client.post("/v1/commands/" + name, json=args)
    response.raise_for_status()
    return response.json()


def main():
    with ExitStack() as stack:
        # Short paths also fit the macOS Unix socket limit.
        home = Path(stack.enter_context(TemporaryDirectory(dir="/tmp", prefix="spinal-")))
        settings = home / "profile/roles.json"
        initialize(settings)
        identity = profile_id(settings)
        env = {**os.environ, "HOME": str(home), "SPINAL_PROFILE_DIR": str(settings.parent),
               "PYTHONPATH": os.pathsep.join(sys.path[:3]), "PYTHONDONTWRITEBYTECODE": "1"}
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            register_service(settings, port)
            fd = listener.fileno()
            server = subprocess.Popen([sys.executable, str(runtime / "server.py"), "--no-device-workers",
                                       "--no-mcp", "--port", str(port), "--listen-fd", str(fd)],
                                      pass_fds=(fd,), env=env)
            stack.callback(stop, server)
        base = f"http://127.0.0.1:{port}"
        headers = {"X-Spinal-Command": "1", "X-Spinal-Profile": identity}
        with httpx.Client(base_url=base, headers=headers, trust_env=False, timeout=10) as client:
            status = local(client, "hippocampus_status")
            if status["profile_id"] != identity or status["port"] != port or status["mcp_enabled"]:
                raise RuntimeError("Expected an independent command-only runtime")
            recipes = local(client, "workflow_app_templates")["templates"]
            workflow = next(r["workflow"] for r in recipes if r["id"] == "reflex-demo")
            if workflow["slots"]:
                raise RuntimeError("The demo must be virtual")
            local(client, "workflow_app_save", app_id="wave", workflow=workflow)
            local(client, "workflow_app_prepare", app_id="wave", bindings={})
            run = local(client, "workflow_run_start", app_id="wave", run_id="demo", bindings={})
            grant = local(client, "ganglion_reflex_authorize", ganglion_id="edge", run_id="demo",
                          expected_revision=run["revision"], confirm_bindings={})
        path = home / SOCKET_PATH
        path.parent.mkdir(parents=True, mode=0o700)
        config = path.with_name("config.json")
        target = {"ganglion_id": "edge", "spinal_protocol_version": SPINAL_PROTOCOL_VERSION}
        config.write_text(json.dumps({**target, "reflex_runtime": {"profile_id": identity, "port": port}}))
        agent = subprocess.Popen([sys.executable, str(runtime / "ganglion_agent.py"), str(config)], env=env)
        stack.callback(stop, agent)
        deadline = monotonic() + 5
        while not path.is_socket():
            if agent.poll() is not None or monotonic() >= deadline:
                raise RuntimeError("No local socket")
            sleep(.02)

        def dispatch(operation):
            with httpx.Client(transport=httpx.HTTPTransport(uds=str(path)), base_url="http://localhost") as peer:
                challenge = uuid4().hex
                probe = peer.get("/v1/probe/" + challenge).raise_for_status().json()
                if not (probe["challenge"] == challenge and probe["reflex_enabled"]
                        and all(probe[k] == value for k, value in target.items())):
                    raise RuntimeError("Unexpected ganglion")
                keys = {**target, "challenge": uuid4().hex}
                payload = {**keys, "operation": operation, "permit_id": grant["permit_id"]}
                reply = peer.post("/v1/reflex", json=payload).raise_for_status().json()
                if (reply.get("acknowledged") is not True or not valid_reflex_result(reply["result"])
                        or not all(reply.get(k) == value for k, value in keys.items())):
                    raise RuntimeError("Unverified response")
                return reply["result"]

        if dispatch("execute")["state"] != "in_progress":
            raise RuntimeError("Start not accepted")
        print("Controller disconnected. Local MCP disabled. No physical devices.")
        sleep(1.5)
        result = dispatch("status")
        deadline = monotonic() + 4
        while result["state"] == "in_progress" and monotonic() < deadline:
            sleep(.25)
            result = dispatch("status")
        if result != dict(state="completed", step=2, total=2, simulated=True, verified=2):
            raise RuntimeError("Missing terminal receipts")
        if dispatch("execute") != result:
            raise RuntimeError("A repeated request started another run")
        with httpx.Client(base_url=base, headers=headers, trust_env=False) as client:
            run = local(client, "workflow_run_status", run_id="demo")
            proofs = [item["proof"] for item in run["reports"] if item["event"] == "verified"]
            if len(run["reports"]) != 4 or [p["mood"] for p in proofs] != ["happy", "love"]:
                raise RuntimeError("Unexpected attempt count or order")
            for proof in proofs:
                image = client.get("/first-signal/" + proof["mood"] + ".png").raise_for_status()
                if sha256(image.content).hexdigest() != proof["sha256"]:
                    raise RuntimeError("Virtual frame readback mismatch")
        print("Reconnected:", result)
        print("2 virtual frames checked locally. Duplicate dispatch did not replay.")


if __name__ == "__main__":
    main()
