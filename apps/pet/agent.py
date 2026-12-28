"""Voice requests bound to one operator-selected harness conversation."""
from threading import Lock
from uuid import uuid4


class AgentInbox:
    def __init__(self, thread_id):
        self.thread_id = thread_id
        self.lock = Lock()
        self.current = None

    def submit(self, text):
        if not text.strip():
            return {"reply": "没听清"}
        with self.lock:
            if self.current and self.current["state"] in ("queued", "running"):
                return {"reply": "上一轮还在办"}
            self.current = {"id": uuid4().hex, "thread_id": self.thread_id,
                            "text": text, "state": "queued"}
            return {"agent_id": self.current["id"], "reply": "等待送达"}

    def pending(self):
        with self.lock:
            if self.current and self.current["state"] == "queued":
                return {"request": self.current.copy()}
            return {"request": None}

    def update(self, id, state, detail=""):
        with self.lock:
            request = self.current
            allowed = {"queued": {"running", "failed"}, "running": {"complete", "attention", "failed"},
                       "attention": {"complete", "failed"}}
            if not request or request["id"] != id or state not in allowed.get(request["state"], set()):
                raise ValueError("语音请求已过期或状态不匹配")
            request.update(state=state, detail=detail)
            return {"state": state}

    def status(self, id):
        with self.lock:
            request = self.current
            if not request or request["id"] != id:
                raise ValueError("语音请求已更新")
            state = request["state"]
            detail = request.get("detail", "")
        labels = {"queued": "等待送达", "running": "Agent处理中", "complete": "已办完",
                  "attention": "等你确认", "failed": "未完成"}
        short = next(iter(detail.splitlines()), "").strip()[:10]
        return {"state": state, "reply": (short if state == "complete" else "") or labels[state],
                "detail": detail}
