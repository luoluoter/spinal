"""Use only the public MCP tools. The transport is supplied by the host."""
from uuid import uuid4


def run(call, organ_id):
    organs = call("list_capabilities", {"organ_id": organ_id})["organs"]
    if not any(o["organ_id"] == organ_id and o["state"] == "ready" and
               any(c["id"] == "panel.write" and c["available"] for c in o["capabilities"])
               for o in organs):
        raise RuntimeError("No compatible panel")
    request_id = uuid4().hex
    result = call("invoke_capability", {"organ_id": organ_id, "capability": "panel.write",
                                       "arguments": {"text": "Hello, Spinal!"}, "request_id": request_id})
    receipt = result["execution"]
    if (receipt["request_id"], receipt["organ_id"], receipt["operation"], receipt["stage"]) != (
            request_id, organ_id, "panel.write", "responded"):
        raise RuntimeError("Mismatched execution receipt")
    return result
