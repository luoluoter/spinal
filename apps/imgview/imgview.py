#!/usr/bin/env python3
"""imgview v2 — 玻璃=纯显示,交互归主机(2026-11-19 用户裁决)。

设备只做一件事:全屏显示图片(零交互,慢链路不跟手)。
裁剪/旋转/适配在本地控制台完成:浏览器拖选区域→自动推送上屏。

用法: python3 imgview.py <图片> --serial /dev/tty.usbmodem101 [--port 8411]
      python3 imgview.py <图片> --sim 127.0.0.1:7791   (sim 调试)
控制台: http://127.0.0.1:<port>
"""

import http.server
import json
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                os.pardir, os.pardir, "sdk", "py"))

from PIL import Image

W, H = 320, 172
PORT = 8411
ST = {"cx": None, "cy": None, "fw": None, "fh": None,
      "rot": 0, "fill": False}  # 框中心/尺寸(原图坐标)+任意角度
B = None
IMG = None
THUMB = [None]  # 控制台用缩略图(加载快)

try:
    import numpy as np
except ImportError:
    np = None


def to_rgb565(im):
    im = im.convert("RGB")
    if np is not None:
        a = np.asarray(im, dtype=np.uint16)
        r = (a[..., 0] & 0xF8) << 8
        g = (a[..., 1] & 0xFC) << 3
        b = a[..., 2] >> 3
        out = (r | g | b).astype("<u2")
        return out.tobytes()
    raw = im.tobytes()
    out = bytearray(im.width * im.height * 2)
    for i in range(im.width * im.height):
        r, g, b = raw[3 * i], raw[3 * i + 1], raw[3 * i + 2]
        v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out[2 * i] = v & 0xFF
        out[2 * i + 1] = v >> 8
    return bytes(out)


def render_canvas():
    """取景框渲染:底图绕框中心旋转 rot 度后,取框覆盖区域 → 适配玻璃。
    cx/cy/fw/fh = 框中心与尺寸(原图坐标);rot 任意角度(顺时针度)。"""
    import math
    im = IMG.convert("RGB")
    rot = ST["rot"] % 360
    # ST 坐标是缩略图坐标(前端所见),乘系数换算到原图渲染
    sf = im.width / THUMB[0].width
    cx = (ST["cx"] if ST["cx"] is not None else THUMB[0].width / 2) * sf
    cy = (ST["cy"] if ST["cy"] is not None else THUMB[0].height / 2) * sf
    fw = (ST["fw"] if ST["fw"] else THUMB[0].width) * sf
    fh = (ST["fh"] if ST["fh"] else THUMB[0].height) * sf
    if rot:
        im_r = im.rotate(-rot, expand=True, resample=Image.BICUBIC,
                         center=(cx, cy))
        th = math.radians(rot)
        dx, dy = cx - im.width / 2, cy - im.height / 2
        nx = im_r.width / 2 + dx * math.cos(th) - dy * math.sin(th)
        ny = im_r.height / 2 + dx * math.sin(th) + dy * math.cos(th)
        box = (nx - fw / 2, ny - fh / 2, nx + fw / 2, ny + fh / 2)
        box = (max(0, min(im_r.width - 2, int(box[0]))),
               max(0, min(im_r.height - 2, int(box[1]))),
               max(2, min(im_r.width, int(box[2]))),
               max(2, min(im_r.height, int(box[3]))))
        im = im_r.crop(box)
    else:
        box = (cx - fw / 2, cy - fh / 2, cx + fw / 2, cy + fh / 2)
        box = (max(0, min(im.width - 2, int(box[0]))),
               max(0, min(im.height - 2, int(box[1]))),
               max(2, min(im.width, int(box[2]))),
               max(2, min(im.height, int(box[3]))))
        im = im.crop(box)
    r = (max if ST["fill"] else min)(W / im.width, H / im.height)
    nw, nh = max(1, int(im.width * r)), max(1, int(im.height * r))
    canvas = Image.new("RGB", (W, H), (8, 10, 16))
    canvas.paste(im.resize((nw, nh), Image.LANCZOS),
                 ((W - nw) // 2, (H - nh) // 2))
    return canvas


_reject_streak = 0  # 连续被拒 = 会话半死(设备重启过),自杀让看护换新会话


def render_now():
    """推全屏帧(与 /preview.png 同管线 —— 所见即所得)。"""
    global _reject_streak
    B.begin_frame()
    try:
        B.begin_frame()
        seqs = B.canvas(0, 0, W, H, to_rgb565(render_canvas()), codec=0, batch=True)
        B.end_frame()
        B.drain_rets([seqs[-1]], timeout=30)  # BEGIN..END:设备压逐块 RET,END 原子上屏 + 一条汇总
        _reject_streak = 0
    except BodyError:
        _reject_streak += 1
        print("render reject streak:", _reject_streak, file=sys.stderr, flush=True)
        if _reject_streak >= 3:
            print("session half-dead, exit for watchdog reconnect",
                  file=sys.stderr, flush=True)
            os._exit(1)
        B.end_frame()
        return
    B.end_frame()


PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>imgview 取景器</title>
<style>
*{box-sizing:border-box;user-select:none;-webkit-user-select:none}
body{font-family:system-ui,-apple-system;margin:0;background:#0a1017;color:#e2e9f2;
     overflow:hidden;height:100vh}
#stage{position:absolute;inset:0;cursor:grab}
#stage.dragging{cursor:grabbing}
#tools{position:fixed;display:flex;gap:6px;padding:7px;border-radius:12px;
       background:rgba(10,16,23,.85);backdrop-filter:blur(6px);
       border:1px solid #2a3d55;box-shadow:0 4px 16px rgba(0,0,0,.5);z-index:40}
.bub{width:40px;height:40px;border-radius:50%;border:1px solid #2a3d55;
     background:#16222f;color:#dfe8f2;font-size:17px;cursor:pointer;
     display:flex;align-items:center;justify-content:center;transition:.15s;position:relative}
.bub:hover{background:#1f3145;border-color:#3a557a;transform:scale(1.1)}
.bub.on{background:#155c38;border-color:#1e8e56;color:#c9f5dd}
.bub .lb{position:absolute;top:112%;left:50%;transform:translateX(-50%);
         font-size:10px;color:#9db2c9;white-space:nowrap;opacity:0;transition:.15s;pointer-events:none}
.bub:hover .lb{opacity:1}
#bar{position:fixed;right:14px;top:14px;display:flex;gap:8px;align-items:center;z-index:40}
#bar button,#b_img{padding:8px 16px;font-size:13px;border:1px solid #2a3d55;border-radius:9px;
       background:#16222f;color:#dfe8f2;cursor:pointer;transition:.15s}
#bar button:hover,#b_img:hover{background:#1f3145}
#name{font-size:12px;color:#7d95ad;max-width:200px;overflow:hidden;
      text-overflow:ellipsis;white-space:nowrap}
#status{position:fixed;left:50%;bottom:16px;transform:translateX(-50%);
        background:rgba(21,92,56,.92);color:#c9f5dd;font-size:13px;
        border-radius:20px;padding:8px 20px;opacity:0;transition:.3s;pointer-events:none;z-index:60}
#status.show{opacity:1}
</style></head><body>
<div id="stage"><canvas id="cv"></canvas></div>
<div id="tools">
  <button class="bub dir on" data-d="0">0°<span class="lb">方向 0°</span></button>
  <button class="bub dir" data-d="90">90°<span class="lb">方向 90°</span></button>
  <button class="bub dir" data-d="180">180°<span class="lb">方向 180°</span></button>
  <button class="bub dir" data-d="270">270°<span class="lb">方向 270°</span></button>
  <button class="bub" id="t_fill">⬒<span class="lb">填充: 保比例</span></button>
  <button class="bub" id="t_center">⌖<span class="lb">框回中心</span></button>
  <button class="bub" id="t_up">＋<span class="lb">换一张图</span></button>
</div>
<div id="bar">
  <span id="name"></span>
  <button id="b_img">换图</button>
  <button id="b_center">框回中心</button>
  <button id="b_reset">复位</button>
</div>
<input type="file" id="f" accept="image/*">
<div id="status">✓ 已推送</div>
<script>
const $ = id => document.getElementById(id);
const cv = $("cv"), cx = cv.getContext("2d");
const stage = $("stage"), tools = $("tools");
let img = new Image();
let view = { scale: 1, tx: 0, ty: 0 };       // 底图视口
let glass = { cx: 0, cy: 0, size: 440 };     // 框中心(原图坐标)+ 屏幕长边px
let rot = 0, fill = false;
let mode = null, drag = null, snapPending = null;

img.onload = () => { resetView(); };
img.onerror = () => flash("原图加载失败");
img.src = "/img.png?t=" + Date.now();

function centerView() {
  // 底图中心恒等于页面中心(缩放只改倍率,位置永不动)
  view.tx = cv.width / 2 - img.width * view.scale / 2;
  view.ty = cv.height / 2 - img.height * view.scale / 2;
}
function resetView() {
  view.scale = Math.min(cv.width / img.width, cv.height / img.height) * 0.9;
  centerView();
  glass = { cx: img.width / 2, cy: img.height / 2, size: 440 };
  rot = 0;
  draw();
}
function applySize() {
  cv.width = Math.floor(window.innerWidth);
  cv.height = Math.floor(window.innerHeight);
}
applySize(); window.onresize = () => { applySize(); centerView(); draw(); };

function gScreen() {  // 框屏幕尺寸(随旋转宽高互换)
  const land = rot % 180 === 0;
  return land ? [glass.size, glass.size * 172 / 320]
              : [glass.size * 172 / 320, glass.size];
}
function gCenterScreen() {  // 框中心屏幕坐标
  return [glass.cx * view.scale + view.tx, glass.cy * view.scale + view.ty];
}
function gOriginal() {  // 框覆盖的原图尺寸(fw,fh,随 rot 互换)
  const [sw, sh] = gScreen();
  return [sw / view.scale, sh / view.scale];
}

function draw() {
  cx.fillStyle = "#0a1017"; cx.fillRect(0, 0, cv.width, cv.height);
  cx.save();
  cx.translate(view.tx, view.ty); cx.scale(view.scale, view.scale);
  cx.drawImage(img, 0, 0);
  cx.restore();
  const [sw, sh] = gScreen();
  const [gx, gy] = gCenterScreen();
  const rad = rot * Math.PI / 180;
  // 玻璃框 + 实时画面 + 手柄(旋转坐标系)
  cx.save();
  cx.translate(gx, gy); cx.rotate(rad);
  cx.strokeStyle = "rgba(46,204,113,.95)"; cx.lineWidth = 2.5;
  cx.strokeRect(-sw / 2, -sh / 2, sw, sh);
  const [fw, fh] = gOriginal();
  cx.fillStyle = "#2ecc71"; cx.font = "12px system-ui";
  cx.fillText(Math.round(fw) + " × " + Math.round(fh), -sw / 2 + 8, -sh / 2 + 18);
  cx.restore();
  positionTools();
}

function positionTools() {
  const [sw, sh] = gScreen();
  const [gx, gy] = gCenterScreen();
  const rad = rot * Math.PI / 180;
  const hw = Math.abs(sw / 2 * Math.cos(rad)) + Math.abs(sh / 2 * Math.sin(rad));
  const hh = Math.abs(sw / 2 * Math.sin(rad)) + Math.abs(sh / 2 * Math.cos(rad));
  const r = cv.getBoundingClientRect();
  const sr = stage.getBoundingClientRect();
  const bx = gx * (r.width / cv.width) + (r.left - sr.left);
  const by = gy * (r.height / cv.height) + (r.top - sr.top);
  const x1 = bx + hw * (r.width / cv.width);
  const y0 = by - hh * (r.height / cv.height);
  const tw = 230, th = 60;
  let tx = x1 + 12;
  if (tx + tw > window.innerWidth - 10) tx = Math.max(6, x1 - tw - 12);
  let ty = Math.max(6, Math.min(window.innerHeight - th - 10, y0));
  tools.style.left = tx + "px";
  tools.style.top = ty + "px";
}


function flash(t) { const s = $("status"); s.textContent = t;
  s.classList.add("show"); setTimeout(() => s.classList.remove("show"), 1300); }

let pushTimer = null, liveTimer = null, lastPush = 0;
function doPush() {
  clearTimeout(pushTimer);
  pushTimer = setTimeout(async () => {
    const [fw, fh] = gOriginal();
    const r = await fetch("/api/set", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cx: glass.cx, cy: glass.cy, fw, fh, rot, fill }) });
    const s = await r.json();
        flash("✓ 已推送 · " + rot + "°");
  }, 320);
}
function schedulePush() {
  // 拖动中实时取景:距上次推送 ≥260ms 立即推,否则尾随 debounce
  clearTimeout(liveTimer);
  const now = Date.now();
  if (now - lastPush >= 260) {
    lastPush = now;
    clearTimeout(pushTimer);
    doPush();
  } else {
    liveTimer = setTimeout(schedulePush, 260 - (now - lastPush));
  }
}

// ── 交互 ──
let last = null;
cv.onmousedown = e => {
  e.preventDefault();
  // 底图固定:任何拖动都作用于玻璃框
  mode = "move";
  drag = { mx: e.clientX, my: e.clientY, cx0: glass.cx, cy0: glass.cy };
};
window.onmousemove = e => {
  if (!mode || mode !== "move") return;
  glass.cx = drag.cx0 + (e.clientX - drag.mx) / view.scale;
  glass.cy = drag.cy0 + (e.clientY - drag.my) / view.scale;
  draw(); schedulePush();
};
window.onmouseup = () => {
  if (mode === "move") schedulePush();
  mode = null; drag = null; stage.classList.remove("dragging");
};
// 滚轮缩放底图(锚=鼠标位置):框屏幕大小不变 → 等效变焦,框覆盖的原图区域随缩放变化
cv.onwheel = e => {
  e.preventDefault();
  const f = e.deltaY < 0 ? 1.12 : 1 / 1.12;
  view.scale = Math.max(0.15, Math.min(8, view.scale * f));
  centerView();
  draw(); schedulePush();
};
// 平移保持锁定:底图缩放锚定于鼠标,位置因果稳定
window.onmouseup = window.onmouseup; // noop keep

document.querySelectorAll(".dir").forEach(b =>
  b.onclick = () => { rot = +b.dataset.d; draw();
    document.querySelectorAll(".dir").forEach(x =>
      x.classList.toggle("on", x === b));
    schedulePush(); });
$("t_fill").onclick = () => { fill = !fill; schedulePush(); };
$("t_center").onclick = () => { glass.cx = img.width / 2; glass.cy = img.height / 2;
  draw(); schedulePush(); };
$("t_up").onclick = () => $("f").click();
$("b_img").onclick = () => $("f").click();
$("b_center").onclick = () => $("t_center").onclick();
$("b_reset").onclick = () => {
  resetView(); schedulePush();
  document.querySelectorAll(".dir").forEach(x =>
    x.classList.toggle("on", x.dataset.d === "0"));
};
$("f").onchange = e => {
  const f = e.target.files[0]; if (!f) return;
  const rd = new FileReader();
  rd.onload = async () => {
    await fetch("/api/upload?name=" + encodeURIComponent(f.name),
                { method: "POST", body: rd.result });
    $("name").textContent = f.name;
    img.src = "/img.png?t=" + Date.now();
        flash("已加载 " + f.name);
  };
  rd.readAsArrayBuffer(f);
};
</script></body></html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]  # 剥 query(?t= 缓存穿透)
        if path == "/img.png":
            import io
            buf = io.BytesIO()
            THUMB[0].save(buf, "JPEG", quality=88)
            body = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/preview.png":
            import io
            buf = io.BytesIO()
            render_canvas().save(buf, "PNG")
            body = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/api/upload":
            from urllib.parse import urlparse, unquote
            qs = urlparse(self.path).query
            name = unquote(qs.split("name=")[1]) if "name=" in qs else "up.png"
            n = int(self.headers.get("Content-Length", 0))
            data = self.rfile.read(n)
            global IMG
            tmp = "/tmp/imgview_upload_%s" % abs(hash(name))
            ext = os.path.splitext(name)[1].lower() or ".png"
            tmp += ext
            open(tmp, "wb").write(data)
            IMG = Image.open(tmp)
            t = IMG.convert("RGB")
            sc = min(1.0, 1200 / max(t.width, t.height))
            THUMB[0] = t.resize((int(t.width * sc), int(t.height * sc)),
                                Image.LANCZOS) if sc < 1 else t
            ST.update({"crop": None, "rot": 0, "fill": False})
            render_now()
            self._json({"ok": True, "size": [IMG.width, IMG.height]})
            return
        if self.path != "/api/set":
            self.send_error(404)
            return
        n = int(self.headers.get("Content-Length", 0))
        patch = json.loads(self.rfile.read(n))
        for k in ("cx", "cy", "fw", "fh", "rot", "fill"):
            if k in patch:
                ST[k] = patch[k]
        try:
            render_now()
            ok = True
        except Exception as e:
            ok = False
            print("render fail:", e, file=sys.stderr, flush=True)
        self._json({"ok": ok, "cx": ST["cx"], "cy": ST["cy"],
                    "fw": ST["fw"], "fh": ST["fh"],
                    "rot": ST["rot"], "fill": ST["fill"]})


def main():
    global B, IMG
    a = sys.argv[1:]
    img_path = a[0] if a and not a[0].startswith("--") else None
    serial = a[a.index("--serial") + 1] if "--serial" in a else None
    host = a[a.index("--sim") + 1] if "--sim" in a else None
    port = int(a[a.index("--port") + 1]) if "--port" in a else PORT
    if not img_path or not (serial or host):
        print("usage: imgview.py <图片> --serial PORT | --sim HOST[:PORT] [--port 8411]",
              file=sys.stderr)
        return 2
    global IMG
    IMG = Image.open(img_path)
    t = IMG.convert("RGB")
    sc = min(1.0, 1200 / max(t.width, t.height))  # 长边 1200(竖图按高缩)
    THUMB[0] = t.resize((int(t.width * sc), int(t.height * sc)),
                        Image.LANCZOS) if sc < 1 else t
    bodymod = __import__("body")
    B = bodymod.Body()
    globals()["BodyError"] = bodymod.BodyError
    if serial:
        B.open(serial)  # 统一入口:支持 glob('/dev/tty.usbmodem*')与具体口
    else:
        B.open(host if ":" in host else host + ":7791")
    print("imgview v2:", caps_ok(B), "|", img_path, flush=True)
    render_now()
    srv = http.server.HTTPServer(("127.0.0.1", port), Handler)  # 单线程:串口单用户资源,串行处理消灭并发竞态
    print("控制台: http://127.0.0.1:%d" % port, flush=True)
    srv.serve_forever()


def caps_ok(B):
    return getattr(B, "caps", None)


if __name__ == "__main__":
    sys.exit(main())
