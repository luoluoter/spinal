"""Touch and one utterance on the existing LCD147 serial owner."""
from collections import deque
from concurrent.futures import Future
from threading import Lock
import time

import numpy as np

from lcd_stream import LCDStream, TOUCH


class LCDInput:
    def __init__(self, trackpad_view=None):
        self.lock = Lock()
        self.touches = deque(maxlen=32)
        self.buttons = deque(maxlen=16)
        self.state = "idle"
        self.armed = False
        self.streams = {}
        self.connected = True
        self.touch_claim = None
        self.portrait = False
        self.trackpad_view = trackpad_view
        self.trackpad = None
        self.last_audio_stats = None
        self.audio_display_count = 0
        self.audio_display_max = 0
        self.board_state = None
        self.board_request = None

    def take_touches(self):
        with self.lock:
            events = list(self.touches)
            self.touches.clear()
            return events

    def take_buttons(self):
        with self.lock:
            events = list(self.buttons)
            self.buttons.clear()
            return events

    def board_command(self, operation, expected, app, package=None, manifest=None):
        with self.lock:
            if not self.connected or self.board_request is not None:
                raise ValueError("板载应用控制不可用或繁忙")
            future = Future()
            self.board_request = (future, operation, expected, app, package, manifest)
        try:
            return future.result(timeout=50 if package is not None else 3)
        finally:
            future.cancel()

    def take_board_command(self):
        with self.lock:
            command, self.board_request = self.board_request, None
            return command

    def board_active(self):
        with self.lock:
            return bool(self.board_state and self.board_state["active"])

    def update_board_state(self, state):
        with self.lock:
            previous = self.board_state
            self.board_state = state
            changed = not previous or any(previous[key] != state[key] for key in ("boot_id", "generation"))
            if changed and state["active"]:
                if state["active"] == 1 and (audio := self.streams.pop("audio", None)):
                    self.last_audio_stats = self._audio_stats(audio)
                    audio.close()
                if touch := self.streams.pop("touch", None):
                    touch.close()
                self.touch_claim = self.trackpad = None
                self.portrait = False
                if state["active"] == 1:
                    self.armed = False
                if state["active"] == 1 and self.state in ("starting", "listening", "complete"):
                    self.state = "preempted"
                    self.samples.clear()
                    self.pre.clear()
                self.touches.clear()
                self.buttons.clear()
            return changed

    def open_stream(self, kind, *, exclusive=False, trackpad=False, portrait=False):
        with self.lock:
            if self.board_state and self.board_state["active"] and (kind == "touch" or self.board_state["active"] == 1):
                raise ValueError("板载应用占用 LCD147")
            if not self.connected or kind in self.streams:
                raise ValueError("LCD147 信号不可用或已有订阅")
            if kind == "audio" and (self.armed or self.state in ("starting", "listening")):
                raise ValueError("LCD147 正在录音")
            if trackpad and self.trackpad_view is None:
                raise ValueError("触控板应用画面未配置")
            stream = LCDStream(8 if kind == "audio" else 16)
            self.streams[kind] = stream
            if kind == "audio":
                self.audio_display_count = 0
                self.audio_display_max = 0
            if kind == "touch" and (exclusive or trackpad):
                self.touch_claim = stream
                if trackpad:
                    self.trackpad = self.trackpad_view(portrait=portrait)
                    self.portrait = portrait
            return stream

    def close_stream(self, kind, stream):
        with self.lock:
            if self.streams.get(kind) is stream:
                if kind == "audio":
                    self.last_audio_stats = self._audio_stats(stream)
                del self.streams[kind]
                if self.touch_claim is stream:
                    self.touch_claim = None
                    self.trackpad = None
                    self.portrait = False
                stream.close()

    def disconnect(self):
        with self.lock:
            self.connected = False
            if self.board_request:
                self.board_request[0].cancel()
                self.board_request = None
            if audio := self.streams.get("audio"):
                self.last_audio_stats = self._audio_stats(audio)
            for stream in self.streams.values():
                stream.close()
            self.streams.clear()
            self.touch_claim = None
            self.trackpad = None
            self.portrait = False

    def record_display(self, seconds):
        with self.lock:
            if "audio" in self.streams:
                self.audio_display_count += 1
                self.audio_display_max = max(self.audio_display_max, seconds)

    def _audio_stats(self, stream):
        return {**stream.stats(), "display_frames": self.audio_display_count,
                "max_display_ms": round(self.audio_display_max * 1000, 1)}

    def audio_stats(self):
        with self.lock:
            stream = self.streams.get("audio")
            return {"active": stream is not None,
                    "metrics": self._audio_stats(stream) if stream else self.last_audio_stats}

    def trackpad_active(self):
        with self.lock:
            return self.trackpad is not None

    def trackpad_frame(self):
        with self.lock:
            return self.trackpad.frame() if self.trackpad else None

    def start(self):
        with self.lock:
            if self.board_state and self.board_state["active"] == 1:
                raise ValueError("板载应用占用麦克风")
            if self.armed or self.state in ("starting", "listening") or "audio" in self.streams:
                raise ValueError("已在录音")
            self.deadline = time.monotonic() + 8
            self.state = "starting"
            self.samples = bytearray()
            self.pre = deque(maxlen=15)
            self.floor = None
            self.voiced = 0
            self.quiet = 0
            self.started = False

    def listening(self):
        with self.lock:
            return self.state in ("starting", "listening")

    def result(self):
        with self.lock:
            if self.state in ("starting", "listening"):
                return None
            if self.state == "preempted":
                raise ValueError("录音已被板载应用接管")
            if self.state != "complete":
                raise ValueError("没有听清")
            self.state = "idle"
            return bytes(self.samples)

    def _feed(self, chunk):
        samples = np.frombuffer(chunk, dtype="<i2").astype(np.float32)
        if not samples.size:
            return
        rms = float(np.sqrt(np.mean(samples * samples)))
        if self.floor is None:
            self.floor = min(rms, 300)
        voiced = rms > max(100, self.floor * 1.45 + 30)
        if not self.started:
            self.pre.append(chunk)
            if not voiced:
                self.floor = self.floor * .95 + rms * .05
            self.voiced = self.voiced + samples.size if voiced else 0
            if self.voiced >= 1280:
                self.samples.extend(b"".join(self.pre))
                self.started = True
                self.deadline = time.monotonic() + 15
            return
        self.samples.extend(chunk)
        self.quiet = 0 if voiced else self.quiet + samples.size
        if self.quiet > 16000:
            self.state = "complete"

    def service(self, body):
        """Called only on the serial owner; never run model inference here."""
        with self.lock:
            if self.board_state and self.board_state["active"]:
                body._touches.clear()
                body.drain_buttons()
                if self.board_state["active"] == 1:
                    body._audios.clear()
                    return
            if self.touch_claim is None:
                self.touches.extend(body._touches)
            touch_stream = self.streams.get("touch")
            if touch_stream:
                for event in body._touches:
                    touch_stream.publish(TOUCH.pack(*event))
                    if self.trackpad:
                        self.trackpad.feed(*event)
            body._touches.clear()
            buttons = body.drain_buttons()
            if self.touch_claim is None:
                self.buttons.extend(button for button, down, _ in buttons if down == 1)
            if self.portrait and touch_stream:
                for button, down, _ in buttons:
                    if button in (1, 2) and down in (0, 1):
                        touch_stream.publish(bytes((button, down)))
                        self.trackpad.button(button, down)
            audio_stream = self.streams.get("audio")
            wanted = self.state in ("starting", "listening") or audio_stream is not None
            if wanted and not self.armed:
                body._audios.clear()
                body.audio_ctrl(True)
                self.armed = True
            if self.state == "starting":
                self.state = "listening"
            if audio_stream:
                for chunk in body._audios:
                    if len(chunk) == 640:
                        audio_stream.publish(chunk)
            if self.state == "listening":
                for chunk in body._audios:
                    self._feed(chunk)
                    if self.state != "listening":
                        break
                if time.monotonic() >= self.deadline and self.state == "listening":
                    self.state = "complete" if self.started else "empty"
            body._audios.clear()
            if self.armed and self.state != "listening" and not audio_stream:
                body.audio_ctrl(False)
                self.armed = False
