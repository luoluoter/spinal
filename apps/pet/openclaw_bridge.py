"""Deliver LCD147 voice requests to a dedicated OpenClaw session on the Mac."""
import json
import subprocess
import sys
import time
from urllib.request import Request, urlopen


def command(base, name, **args):
    request = Request(f"{base}/v1/commands/pet_agent_{name}", json.dumps(args).encode(),
                      {"Content-Type": "application/json", "X-Spinal-Command": "1"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)


def ask(executable, session, request_id, text, *, source="LCD147 实体桌宠"):
    params = {"message": text, "sessionKey": session, "idempotencyKey": f"body-pet-{request_id}",
              "extraSystemPrompt": (f"这是 {source} 发来的直接用户请求。请执行并在当前会话回复。"
                                    "请用简体中文，首行给出最多十个字的结果。"),
              "deliver": False}
    result = subprocess.run([executable, "gateway", "call", "agent", "--expect-final",
                             "--timeout", "120000", "--json", "--params", json.dumps(params)],
                            capture_output=True, text=True, timeout=135)
    if result.returncode:
        raise ValueError(f"OpenClaw exited {result.returncode}")
    envelope = json.loads(result.stdout)
    payloads = envelope.get("result", {}).get("payloads", [])
    answer = "\n".join(item.get("text", "").strip() for item in payloads if item.get("text"))
    if envelope.get("status") != "ok" or not answer.strip() or any(item.get("isError") for item in payloads):
        raise ValueError("OpenClaw returned no successful text reply")
    return answer


def run(base, queue_id, executable, session):
    receipt = None
    while True:
        try:
            if receipt:
                command(base, "update", **receipt)
                print(f"{receipt['id']} {receipt['state']}", flush=True)
                receipt = None
            request = command(base, "pending")["request"]
            if request and request["thread_id"] == queue_id:
                request_id = request["id"]
                command(base, "update", id=request_id, state="running")
                print(f"{request_id} running", flush=True)
                try:
                    answer = ask(executable, session, request_id, request["text"])
                    receipt = dict(id=request_id, state="complete", detail=answer)
                except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                    print(f"{request_id} OpenClaw {type(error).__name__}", flush=True)
                    receipt = dict(id=request_id, state="failed", detail="OpenClaw 未返回有效回复")
        except OSError as error:
            if getattr(error, "code", None) in (400, 404, 409):
                receipt = None
            print(f"Pet queue {type(error).__name__}", flush=True)
        time.sleep(1)


if __name__ == "__main__":
    run(*sys.argv[1:])
