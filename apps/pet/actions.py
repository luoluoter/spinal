"""Task handoff and acknowledgements from the local desktop helper."""
from collections import deque
import re
from threading import Event, Lock
import time
from uuid import uuid4


DESKTOP = {"打开项目日志": "logs", "打开水獭日志": "logs", "打开项目目录": "folder",
           "打开项目文件夹": "folder", "打开项目": "folder"}
PROGRESS = {"进度", "进度呢", "任务进度", "当前任务", "做到哪了", "做到哪儿了", "卡在哪了", "卡在哪里"}
HANDOFF = re.compile(r"^(?:告诉(?:agent|代理|智能体)|转告(?:agent|代理|智能体)|"
                     r"给(?:agent|代理|智能体)留言)[，,：:\s]*(.+)$", re.I)


def intent(text):
    phrase = re.sub(r"^(?:请|帮我|麻烦你)+", "", text.strip()).strip("。？！?！.!，, ")
    if phrase in DESKTOP:
        return "desktop", DESKTOP[phrase]
    if phrase in PROGRESS:
        return "progress", None
    if phrase in {"继续", "继续吧", "先等等", "暂停一下", "先停一下"}:
        return "message", phrase
    match = HANDOFF.fullmatch(phrase)
    if match:
        return "message", match[1][:200]
    return "chat", text


class Handoff:
    def __init__(self):
        self.lock = Lock()
        self.messages = deque(maxlen=40)
        self.jobs = {}
        self.heartbeat = float("-inf")

    def message(self, task_id, text):
        with self.lock:
            self.messages.append({"id": uuid4().hex, "task_id": task_id, "text": text})

    def list_messages(self, task_id):
        with self.lock:
            return {"messages": [item.copy() for item in self.messages if item["task_id"] == task_id]}

    def desktop(self, action):
        with self.lock:
            if time.monotonic() - self.heartbeat > 5:
                return "电脑未连"
            if self.jobs:
                return "电脑忙"
            key = uuid4().hex
            done = Event()
            job = self.jobs[key] = {"action": action, "done": done, "claimed": False, "ok": False}
        try:
            if not done.wait(10):
                return "未确认"
            return "已打开" if job["ok"] else "打开失败"
        finally:
            with self.lock:
                self.jobs.pop(key, None)

    def next_desktop(self):
        with self.lock:
            self.heartbeat = time.monotonic()
            for key, job in self.jobs.items():
                if not job["claimed"]:
                    job["claimed"] = True
                    return {"id": key, "action": job["action"]}
        return {}

    def complete_desktop(self, id, ok):
        if type(ok) is not bool:
            raise ValueError("缺少执行结果")
        with self.lock:
            job = self.jobs.get(id)
            if not job or not job["claimed"] or job["done"].is_set():
                return {"accepted": False}
            job["ok"] = ok
            job["done"].set()
            return {"accepted": True}
