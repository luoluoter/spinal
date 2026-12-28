"""Arm a virtual reflex, disconnect MCP, then verify the result in a new session."""
from hashlib import sha256
import json
import logging
from pathlib import Path
import sys
from tempfile import TemporaryDirectory, mkdtemp
import time
from urllib.parse import urlsplit

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "spinal-cord/runtime"), str(root / "sdk/py"), str(root)]
from starlette.testclient import TestClient
from check_upgrade import open_mcp
from mcp_bus import create_app
from server import Registry
from user_profile import initialize, profile_id, saved_port


def session(client, settings):
    _, rpc = open_mcp(client)
    tools, headers = rpc("tools/list")
    if not any(tool["name"] == "workflow_run_execute" for tool in tools["tools"]):
        raise RuntimeError("Missing reflex support")

    def call(name, **arguments):
        result, _ = rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise RuntimeError(result["content"])
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    state = call("hippocampus_status")
    if state["profile_id"] != profile_id(settings) or state["port"] != saved_port(settings):
        raise RuntimeError("Unexpected profile")
    call("list_organs")
    call("list_capabilities")
    return call, headers["mcp-session-id"]


def main():
    logging.disable(logging.INFO)
    with TemporaryDirectory() as folder:
        settings = Path(folder) / "roles.json"
        initialize(settings)
        port = saved_port(settings)
        # TestClient handles all requests in-process. Never start the USB discovery workers.
        app = create_app(Registry(settings), port)
        with TestClient(app, base_url=f"http://127.0.0.1:{port}") as client:
            call, first_session = session(client, settings)
            templates = call("workflow_app_templates")["templates"]
            recipe = next(t for t in templates if t["id"] == "reflex-demo")["workflow"]
            if recipe["slots"]:
                raise RuntimeError("This sample requires a virtual-only workflow")
            call("workflow_app_save", app_id="wave", workflow=recipe)
            run = call("workflow_run_start", run_id="greeting", app_id="wave", bindings={})
            call("workflow_run_execute", run_id=run["id"], expected_revision=run["revision"])
            client.delete("/mcp", headers={"Mcp-Session-Id": first_session}).raise_for_status()
            print("MCP session closed. Waiting for the virtual display…")
            time.sleep(1.3)
            read, second_session = session(client, settings)
            if second_session == first_session:
                raise RuntimeError("Expected a new MCP session")
            result = read("workflow_run_status", run_id=run["id"])
            proofs = [item["proof"] for item in result["reports"] if item["event"] == "verified"]
            if result["status"] != "completed" or [p["mood"] for p in proofs] != ["happy", "love"]:
                raise RuntimeError("Reflex did not complete")
            previews = Path(mkdtemp(prefix="spinal-reflex-"))
            for proof in proofs:
                response = client.get(urlsplit(proof["image_url"]).path)
                response.raise_for_status()
                if not (proof["simulated"] and proof["verified"] and
                        sha256(response.content).hexdigest() == proof["sha256"]):
                    raise RuntimeError("Virtual screen readback mismatch")
                image = previews / (proof["mood"] + ".png")
                image.write_bytes(response.content)
                print("Verified virtual frame", image)


if __name__ == "__main__":
    main()
