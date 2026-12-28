#!/usr/bin/env python3
"""ear — lcd147 成为 AI 的耳朵:持续听,本地 STT,结果上玻璃。

链路:PDM 麦(16k/16bit/mono)→ 固件 ear 模式 → AUDIO 事件帧 → 本 app:
  VAD 切句(含 1.5s 句前窗口)→ faster-whisper 本地转写 → 文本
  → ①stdout ②transcripts.jsonl 结果缓存 ③玻璃显示(走图传,固件零改动)。

    手指点玻璃 = 触觉 · 手臂 = 动作 · 耳朵 = 听觉
"""
import argparse
import json
import queue
import sys
import threading
import time

import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                os.pardir, os.pardir, "sdk", "py"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from body import Body  # noqa: E402
from body.surface import Surface  # noqa: E402

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from segmenter import Segmenter, rms16  # noqa: E402
from stt import EarSTT  # noqa: E402

W, H = 320, 172
_GREEN = (0, 230, 90)
_CYAN = (40, 210, 255)
_WHITE = (235, 240, 248)
_DIM = (90, 100, 115)
_BG = (6, 10, 14)
_YELLOW = (255, 210, 70)

_HIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transcripts.jsonl")


def cjk_font(size):
    """中文可读字体:Linux 可使用 Noto CJK;找不到退 None(PIL 默认,中文会方块)。"""
    for p in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-DemiLight.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
              "/System/Library/Fonts/Hiragino Sans GB.ttc"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return None


_F20 = cjk_font(20)
_F13 = cjk_font(13)
_F16 = cjk_font(16)


UIPAGE = """<!doctype html>
<html lang="zh"><head><meta charset="utf-8"><title>ear — 实时数据</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{background:#0a1017;color:#c9d1d9;font:14px/1.5 ui-monospace,Menlo,monospace;
     margin:0;padding:20px}
h1{font-size:15px;color:#38bdf8;margin:0 0 14px}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:14px}
.card{background:#111827;border:1px solid #21262d;border-radius:10px;padding:12px}
.card .k{font-size:11px;color:#8b949e}
.card .v{font-size:26px;color:#34d399;font-weight:600}
canvas{width:100%;height:140px;background:#0d1117;border:1px solid #21262d;border-radius:10px}
#tr{background:#111827;border:1px solid #21262d;border-radius:10px;padding:12px;
    margin-top:12px;min-height:40px;color:#e2e9f2;font-family:system-ui}
.badge{display:inline-block;padding:3px 10px;border-radius:99px;background:#14532d;
       color:#bbf7d0;font-size:12px;margin-bottom:10px}
</style></head><body>
<h1>ear — 声波与转写实时数据</h1>
<div class="badge" id="state">…</div>
<div class="grid">
  <div class="card"><div class="k">RMS 电平</div><div class="v" id="rms">0</div></div>
  <div class="card"><div class="k">音频块 /s</div><div class="v" id="bps">0</div></div>
  <div class="card"><div class="k">吞吐 KB/s</div><div class="v" id="kbs">0</div></div>
  <div class="card"><div class="k">已识别句</div><div class="v" id="seg">0</div></div>
</div>
<canvas id="wave" width="1200" height="280"></canvas>
<div id="tr">(尚无转写)</div>
<div class="card" style="margin-top:12px">
  <button onclick="playRecent()"
    style="background:#14532d;color:#bbf7d0;border:0;border-radius:8px;
           padding:8px 16px;font-size:13px;cursor:pointer">回放最近 60s(人工确认)</button>
  <audio id="rec" controls style="width:100%;margin-top:8px;display:none"></audio>
  <div class="k" style="margin-top:10px">已存语句片段(clips/,与 transcripts.jsonl 成对)</div>
  <div id="clips" style="margin-top:6px"></div>
</div>
<script>
let hist = [], lastB = 0, lastT = 0, bps = 0;
async function tick() {
  try {
    const d = (await (await fetch('/api/stats')).json()).data;
    hist.push(d.rms); if (hist.length > 150) hist.shift();
    const now = Date.now();
    if (now - lastT >= 1000) { bps = (d.blocks - lastB); lastB = d.blocks; lastT = now; }
    document.getElementById('rms').textContent = d.rms;
    document.getElementById('bps').textContent = bps;
    document.getElementById('kbs').textContent = (d.bytes / 1024).toFixed(0);
    document.getElementById('seg').textContent = d.segments;
    document.getElementById('state').textContent = d.state + ' · 开机于 ' + d.start;
    const cv = document.getElementById('wave'), g = cv.getContext('2d');
    g.fillStyle = '#0d1117'; g.fillRect(0, 0, cv.width, cv.height);
    const bw = cv.width / 150;
    for (let i = 0; i < hist.length; i++) {
      const h = Math.min(hist[i] / 20000, 1) * (cv.height - 10);
      g.fillStyle = hist[i] > 2000 ? '#34d399' : '#1f3a2e';
      g.fillRect(i * bw, cv.height - h, bw - 1, h);
    }
    g.fillStyle = '#f87171'; g.fillRect(0, cv.height - 2, 2000 / 20000 * cv.width, 2);
    document.getElementById('tr').textContent = d.last_text || '(尚无转写 — 对麦克风说话)';
  } catch (e) {}
}
async function playRecent() {
  const a = document.getElementById('rec');
  a.src = '/api/audio/recent?ts=' + Date.now();
  a.style.display = 'block';
  a.play();
}
async function loadClips() {
  try {
    const items = (await (await fetch('/api/clips')).json()).data;
    document.getElementById('clips').innerHTML = items.length
      ? items.map(c => `<div style="margin:4px 0"><span style="color:#8b949e;font-size:11px">${c.name} (${(c.size/1024).toFixed(0)}KB)</span><br><audio controls preload="none" style="height:30px;width:100%" src="/clips/${c.name}"></audio></div>`).join('')
      : '<span style="color:#8b949e;font-size:12px">(还没有语句 — 对麦克风说话后这里出现可听的 WAV)</span>';
  } catch (e) {}
}
setInterval(tick, 250); setInterval(loadClips, 5000); loadClips(); tick();
</script></body></html>
"""

def render_glass(status, rms, transcript, count):
    """整帧脑侧 PIL 绘制(CJK 零字模负担)→ RGB565 LE 字节。屏幕走图传,固件零改动。"""
    im = Image.new("RGB", (W, H), _BG)
    d = ImageDraw.Draw(im)
    d.text((10, 8), "EAR 听觉器官", font=_F20, fill=_GREEN)
    d.text((10, 36), status, font=_F16, fill=_CYAN)
    d.text((206, 40), f"{rms}", font=_F13, fill=_DIM)
    bw = int(min(1.0, rms / 20000.0) * (W - 20))
    d.rectangle((10, 60, 10 + max(bw, 1), 72), fill=_GREEN)
    d.text((10, 84), "最近一句:", font=_F13, fill=_DIM)
    if transcript:
        y = 104
        line = transcript
        while line and y < 152:  # 14 字/行 @20px
            d.text((10, y), line[:14], font=_F20, fill=_WHITE)
            line = line[14:]
            y += 24
    else:
        d.text((10, 104), "(还没有识别到语句)", font=_F16, fill=_DIM)
    d.text((10, 158), f"已识别 {count} 句", font=_F13, fill=_DIM)
    import numpy as np
    a = np.asarray(im, dtype=np.uint16)
    pix = ((a[..., 0] & 0xF8) << 8) | ((a[..., 1] & 0xFC) << 3) | (a[..., 2] >> 3)
    return pix.astype("<u2").tobytes()


class GlassView:
    """玻璃视图:节流推帧(屏幕走图传)+ 结果缓存(JSONL)+ 线程安全(发送锁)。"""

    def __init__(self, body, enabled=True, hist_path=_HIST):
        self.b = body
        self.enabled = enabled
        self.hist_path = hist_path
        self.status = "聆听中…"
        self.rms = 0
        self.transcript = ""
        self.count = 0
        self._lock = threading.Lock()
        self._last_push = 0.0

    def set(self, status=None, rms=None, transcript=None, count=None):
        with self._lock:
            if status is not None: self.status = status
            if rms is not None: self.rms = rms
            if transcript is not None: self.transcript = transcript
            if count is not None: self.count = count

    def cache(self, dur_s, text):
        """结果缓存:JSONL 追加(一行一句,断电不丢)。"""
        try:
            with open(self.hist_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%m-%d %H:%M:%S"),
                                    "dur": round(dur_s, 2), "text": text},
                                   ensure_ascii=False) + "\n")
        except OSError as e:
            print(f"[ear] 缓存写失败: {e}", file=sys.stderr, flush=True)

    def push(self, force=False):
        if not self.enabled:
            return
        now = time.time()
        with self._lock:
            if not force and now - self._last_push < 1.0:
                return
            pix = render_glass(self.status, self.rms, self.transcript, self.count)
            self._last_push = now
        try:
            self.b.begin_frame()
            seqs = self.b.canvas(0, 0, 320, 172, pix, batch=True)
            self.b.end_frame()
            self.b.drain_rets([seqs[-1]], timeout=15)
        except Exception as e:
            print(f"[ear] 玻璃推送失败: {e}", file=sys.stderr, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", default="/dev/tty.usbmodem*")
    ap.add_argument("--tcp", default=None, help="host[:port]")
    ap.add_argument("--model", default="base", help="faster-whisper 模型名或本地目录")
    ap.add_argument("--lang", default=None, help="语言(zh/en/None=自动)")
    ap.add_argument("--threshold", type=int, default=2000, help="说话 RMS 阈值")
    ap.add_argument("--no-glass", action="store_true", help="不占玻璃(纯后耳)")
    ap.add_argument("--once", action="store_true", help="听一句话就退出(调试)")
    ap.add_argument("--ui-port", type=int, default=8413, help="实时数据页端口")
    ap.add_argument("--ui-bind", default="0.0.0.0", help="数据页绑定地址(默认全网卡,浏览器远程看)")
    args = ap.parse_args()

    print(f"ear boot: py={sys.version.split()[0]} pid={os.getpid()} ui={args.ui_port}",
          flush=True)
    b = Body()
    b.open(args.tcp or args.serial)

    glass = GlassView(b, enabled=not args.no_glass)

    import collections
    import http.server
    UI = {"rms": 0, "hist": collections.deque(maxlen=150), "state": "聆听中…",
          "blocks": 0, "bytes": 0, "segments": 0, "last_text": "", "audio_ms": 0,
          "start": time.strftime("%H:%M:%S"), "imu_n": 0, "imu_hz": 0.0, "imu_last": None}
    RECENT = collections.deque(maxlen=3000)  # 滚存最近 60s 原始音频(人工确认用)
    CLIPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clips")
    os.makedirs(CLIPS, exist_ok=True)

    class UiHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _j(self, obj):
            body = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/api/stats":
                import copy
                self._j({"code": 0, "data": {k: (list(v) if isinstance(v, collections.deque) else v)
                                             for k, v in UI.items()}})
            elif self.path == "/api/audio/recent":
                import wave as _w
                import io as _io
                buf = _io.BytesIO()
                with _w.open(buf, "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
                    w.writeframes(b"".join(list(RECENT)))
                body = buf.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/imu":
                ims = b._imus[:]
                del b._imus[:]
                self._j({"code": 0, "data": {"count": len(ims),
                                             "last": ims[-8:] if ims else []}})
            elif self.path == "/api/clips":
                try:
                    fs = sorted(os.listdir(CLIPS))[-10:]
                    items = [{"name": f, "size": os.path.getsize(os.path.join(CLIPS, f))}
                             for f in fs if f.endswith(".wav")]
                except OSError:
                    items = []
                self._j({"code": 0, "data": items})
            elif self.path.startswith("/clips/"):
                fname = os.path.basename(self.path[len("/clips/"):])
                fp = os.path.join(CLIPS, fname)
                if os.path.isfile(fp):
                    body = open(fp, "rb").read()
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_error(404)
            elif self.path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(UIPAGE.encode())
            else:
                self.send_error(404)

    def ui_serve():
        try:
            http.server.ThreadingHTTPServer((args.ui_bind, args.ui_port), UiHandler).serve_forever()
        except Exception as e:
            print(f"[ear] ui 服务失败({args.ui_bind}:{args.ui_port}): {e}", file=sys.stderr, flush=True)

    threading.Thread(target=ui_serve, daemon=True).start()
    print(f"ear 实时数据页: http://{args.ui_bind}:{args.ui_port}", flush=True)
    stt = EarSTT(model_size=args.model, language=args.lang)
    seg = Segmenter(speech_threshold=args.threshold)

    stt_q = queue.Queue()
    # 发送互斥由 glass.push 内部的 _lock 保证(不可重入锁,外层再包会自死锁)

    def stt_worker():
        n = 0
        while True:
            pcm = stt_q.get()
            if pcm is None:
                return
            n += 1
            dur = len(pcm) / 2 / 16000
            glass.set(status="识别中…")
            glass.push(force=True)
            t0 = time.time()
            text = stt.transcribe_pcm(bytes(pcm))
            glass.cache(dur, text)
            try:  # 语句留档:clips/utt_NNN_ts.wav,人工可听原始录音
                import wave as _w
                fp = os.path.join(CLIPS, f"utt_{n:03d}_{time.strftime('%H%M%S')}.wav")
                with _w.open(fp, "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
                    w.writeframes(bytes(pcm))
            except OSError as e:
                print(f"[ear] 语句存档失败: {e}", file=sys.stderr, flush=True)
            glass.set(transcript=text, count=n, status="聆听中…")
            UI["segments"] = n
            UI["last_text"] = text
            print(f"[ear #{n}] ({dur:.1f}s 音频, 转写 {time.time()-t0:.1f}s) {text or '(空)'}",
                  flush=True)
            glass.push(force=True)  # 结果立即上玻璃(push 内部自带锁)

    threading.Thread(target=stt_worker, daemon=True).start()

    print("ear: 连接成功,持续聆听中(Ctrl-C 停)", flush=True)
    b.audio_ctrl(True)
    _hb = time.time()
    glass.set(status="聆听中…")
    glass.push(force=True)
    try:
        while True:
            for chunk in b.drain_audio():
                r = rms16(chunk)
                glass.set(rms=r)
                UI["rms"] = r
                UI["hist"].append(r)
                UI["blocks"] += 1
                UI["bytes"] += len(chunk)
                UI["audio_ms"] += round(len(chunk) / 2 / 16000 * 1000)
                RECENT.append(chunk)
                if b._imus:
                    UI["imu_n"] += len(b._imus)
                    UI["imu_last"] = b._imus[-1]
                    del b._imus[:]
                for utt in seg.feed(chunk):
                    stt_q.put(bytes(utt))
                    if args.once:
                        return 0
            glass.push()  # 1s 节流:电平条/状态微刷新(push 内部自带锁)
            if time.time() - _hb > 10:
                _hz = (UI["imu_n"] - getattr(main, "_in0", 0)) / (time.time() - _hb)
                main._in0 = UI["imu_n"]
                _hb = time.time()
                print(f"[hb] 循环活着 blocks={UI['blocks']} rms={UI['rms']} "
                      f"py音队列={len(b._audios)} imu={_hz:.1f}/s "
                      f"last={UI['imu_last']}", flush=True)
            time.sleep(0.05)
    finally:
        try:
            b.audio_ctrl(False)
        except Exception:
            pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\near: 再见", file=sys.stderr)
