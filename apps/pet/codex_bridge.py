"""Mac user-session worker for a pet bound to the existing Codex window."""
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen


def command(base, name, **args):
    request = Request(f"{base}/v1/commands/pet_agent_{name}", json.dumps(args).encode(),
                      {"Content-Type": "application/json", "X-Spinal-Command": "1"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)


def wait_reply(log, offset, text):
    turn = matched = None
    with log.open(encoding="utf-8") as stream:
        stream.seek(offset)
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            position = stream.tell()
            line = stream.readline()
            if not line.endswith("\n"):
                stream.seek(position)
                time.sleep(0.4)
                continue
            item = json.loads(line)["payload"]
            if item.get("type") == "task_started":
                turn = item["turn_id"]
            elif item.get("role") == "user" and turn:
                message = "".join(part.get("text", "") for part in item.get("content", []))
                if message == text:
                    matched = turn
            elif matched and item.get("type") == "task_complete" and item.get("turn_id") == matched:
                return item.get("last_agent_message")
    return None


def run(base, log_path, thread_id, title, composer):
    log = Path(log_path)
    waiting_id = None
    while True:
        try:
            request = command(base, "pending")["request"]
            if request and request["thread_id"] == thread_id:
                request_id = request["id"]
                if waiting_id != request_id:
                    waiting_id = request_id
                    deadline = time.monotonic() + 45
                offset = log.stat().st_size
                sent = subprocess.run([composer, title], input=request["text"], text=True,
                                      timeout=20, check=False).returncode
                if sent == 0:
                    command(base, "update", id=request_id, state="running")
                    answer = wait_reply(log, offset, request["text"])
                    command(base, "update", id=request_id, state="complete" if answer else "failed",
                            detail=answer or "会话没有返回完成结果")
                elif sent == 2 and time.monotonic() >= deadline:
                    command(base, "update", id=request_id, state="failed", detail="请打开绑定的 Codex 会话")
                elif sent != 2:
                    command(base, "update", id=request_id, state="failed", detail="会话输入失败")
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            print(type(error).__name__, flush=True)
        time.sleep(1)


if __name__ == "__main__":
    run(*sys.argv[1:])
