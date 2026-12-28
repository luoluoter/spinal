"""Single-owner EE05 session and timestamped button event buffer."""
from collections import deque
import threading

from .client import Body


class EE05Connection:
    def __init__(self, target, body_factory=Body, hardware_id=None):
        self.body_factory = body_factory
        self.target = target
        self.body = None
        self.hardware_id = hardware_id
        self.online = False
        self.lock = threading.RLock()
        self.events = deque(maxlen=256)
        self.dropped = 0
        self.stop = threading.Event()

    def collect_buttons(self, body):
        for button, down, uptime in body.drain_buttons():
            if len(self.events) == self.events.maxlen:
                self.dropped += 1
            self.events.append({"button": button, "down": bool(down), "uptime_ms": uptime})

    def call(self, operation):
        # The worker and tools share one reader and one writer.
        with self.lock:
            if self.body is None:
                self.body = self.body_factory()
                try:
                    self.body.open(self.target)
                    if self.hardware_id and self.body.ee05_status()["hardware_id"] != self.hardware_id:
                        raise OSError("EE05 hardware identity mismatch")
                except Exception:
                    self.body.close()
                    self.body = None
                    raise
            try:
                return operation(self.body)
            except Exception:
                self.collect_buttons(self.body)
                self.body.close()
                self.body = None
                self.online = False
                raise
            finally:
                if self.body is not None:
                    self.collect_buttons(self.body)

    def poll(self):
        while not self.stop.is_set():
            self.stop.wait(0.4 if self.status()["online"] else 2)

    def retarget(self, target):
        with self.lock:
            if self.body is not None:
                self.body.close()
                self.body = None
            self.online = False
            self.target = target


    def status(self):
        try:
            result = self.call(Body.ee05_status)
            self.online = result["online"]
            return result
        except Exception as error:
            self.online = False
            return {"online": False, "error": str(error)}

    def button_events(self):
        status = self.status()
        with self.lock:
            result = {"events": list(self.events), "dropped": self.dropped,
                      "online": status["online"]}
            self.events.clear()
            self.dropped = 0
        return result
