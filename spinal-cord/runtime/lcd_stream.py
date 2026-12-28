"""Bounded live input from the existing LCD147 connection owner."""
from collections import deque
from struct import Struct
from threading import Condition
import time

from starlette.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool


HEADER = Struct("!IH")  # owner sequence and byte count; zero bytes is a heartbeat
TOUCH = Struct("<HHB")


class LCDStream:
    def __init__(self, capacity):
        self.frames = deque(maxlen=capacity)
        self.condition = Condition()
        self.sequence = 0
        self.closed = False
        self.dropped = 0
        self.last_publish = None
        self.max_publish_gap = 0
        self.max_depth = 0

    def publish(self, payload):
        with self.condition:
            if not self.closed:
                now = time.monotonic()
                if self.last_publish is not None:
                    self.max_publish_gap = max(self.max_publish_gap, now - self.last_publish)
                self.last_publish = now
                self.sequence += 1
                if len(self.frames) == self.frames.maxlen:
                    self.dropped += 1
                self.frames.append(HEADER.pack(self.sequence, len(payload)) + payload)
                self.max_depth = max(self.max_depth, len(self.frames))
                self.condition.notify()

    def read(self):
        with self.condition:
            self.condition.wait_for(lambda: self.closed or self.frames, timeout=.25)
            if self.closed:
                return None
            return self.frames.popleft() if self.frames else HEADER.pack(self.sequence, 0)

    def stats(self):
        with self.condition:
            return {"frames": self.sequence, "dropped_before_send": self.dropped,
                    "peak_queue_frames": self.max_depth,
                    "max_publish_gap_ms": round(self.max_publish_gap * 1000, 1)}

    def close(self):
        with self.condition:
            self.closed = True
            self.frames.clear()
            self.condition.notify_all()


def mount_lcd_stream(app, registry):
    async def stream(request):
        if (request.url.hostname not in ("127.0.0.1", "localhost") or "origin" in request.headers
                or request.headers.get("x-spinal-command") != "1"):
            return JSONResponse({"error": "本机命令接口拒绝此请求"}, status_code=403)
        kind = request.path_params["kind"]
        if kind not in ("audio", "touch"):
            return JSONResponse({"error": "未知 LCD147 信号"}, status_code=404)
        try:
            player = registry.lcd_input(request.path_params["organ_id"])
        except ValueError as error:
            return JSONResponse({"error": str(error)}, status_code=503)
        try:
            mode = request.headers.get("x-body-touch-mode") if kind == "touch" else None
            subscription = player.open_stream(kind, exclusive=mode == "pointer",
                                              trackpad=mode in ("trackpad", "portrait-trackpad"),
                                              portrait=mode == "portrait-trackpad")
        except ValueError as error:
            return JSONResponse({"error": str(error)}, status_code=409)

        async def frames():
            while (data := await run_in_threadpool(subscription.read)) is not None:
                yield data

        class Response(StreamingResponse):
            async def __call__(self, scope, receive, send):
                try:
                    await super().__call__(scope, receive, send)
                finally:
                    player.close_stream(kind, subscription)

        headers = {"Cache-Control": "no-store", "X-Body-Signal": kind}
        if mode in ("pointer", "trackpad", "portrait-trackpad"):
            headers["X-Body-Touch-Mode"] = mode
        if kind == "audio":
            headers.update({"X-Body-PCM": "s16le; rate=16000; channels=1"})
        return Response(frames(), media_type="application/octet-stream", headers=headers)

    app.add_route("/v1/lcd-input/{organ_id}/{kind}", stream, methods=["GET"])
