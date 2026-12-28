#!/usr/bin/env python3
"""hwcheck — 一屏看完 lcd147 的全部硬件能力(硬件验收 demo)。

参考 Seeed 官方 Hello,XIAO! 那种"单屏总览",按 body 的横屏 320x172 重排为两列。
每格只显示真有数据的东西:拿不到就画 "---",绝不编数。

格子与数据来源(全部来自设备上行事件,见 core/msg.h):
  SYSTEM   devid / 固件能力位 / 画布尺寸     <- HELLO
  NERVE    连了哪条神经、会话是否活着        <- 本地(连接参数 + 推帧回执)
  TOUCH    最近触点 + 画的次数               <- TOUCH 事件
  MOTION   加速度 g / 角速度 dps              <- IMU 事件(静息 2s 一次,摇晃即报)
  MIC      声量条                             <- SOUND 事件(固件只在 rms>2000 时上报)
  BATTERY  电压 / 电量                        <- BATTERY 事件(固件每约 2 秒采样上报)
  BUTTON   USR1 / USR2 电平                   <- BUTTON 事件(按下时上报)

用法:
  python3 hwcheck.py --serial '/dev/tty.usbmodem*'      # 真机(引号传 glob,拔插自愈)
  python3 hwcheck.py --tcp 127.0.0.1:7790               # sim
  python3 hwcheck.py --backlight 60 ...                 # 顺手设背光(验证 BACKLIGHT 命令)

右上角 12x12 是固件自己的诊断点(绿=会话中),本 app 不碰它,留着对照。
"""
import argparse
import glob
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                os.pardir, os.pardir, "sdk", "py"))

from body import Body, BodyError          # noqa: E402
from body.surface import Surface, rgb565  # noqa: E402
import font5x7 as F                       # noqa: E402

W, H = 320, 172

# 配色(贴参考图:黑底 + 每格一种霓虹色)
BG = rgb565(6, 8, 12)
GREEN = rgb565(0, 230, 90)
CYAN = rgb565(40, 210, 255)
YELLOW = rgb565(255, 230, 60)
BLUE = rgb565(70, 120, 255)
ORANGE = rgb565(255, 150, 40)
DIM = rgb565(70, 80, 95)
WHITE = rgb565(235, 240, 248)

CHAR_W, CHAR_H = 6, 8          # 5x7 字形 + 1 像素间距


def text(s, x, y, s_, color):
    """在 Surface 上画一行字。不认识的字符画成空白。"""
    cx = x
    for ch in s_:
        rows = F.FONT.get(ch)
        if rows:
            for ry, row in enumerate(rows):
                if not row:
                    continue
                for rx in range(5):
                    if row & (1 << (4 - rx)):
                        s.set(cx + rx, y + ry, color)
        cx += CHAR_W
    return cx


def bar(s, x, y, w, h, frac, color):
    s.fill(x, y, w, h, DIM)
    fw = int(max(0.0, min(1.0, frac)) * w)
    if fw > 0:
        s.fill(x, y, fw, h, color)


def box(s, x, y, w, h, color):
    """空心框(Surface 只有 fill,用四条 1px 边)。w/h 为外框尺寸。"""
    s.fill(x, y, w, 1, color)            # 上
    s.fill(x, y + h - 1, w, 1, color)    # 下
    s.fill(x, y, 1, h, color)            # 左
    s.fill(x + w - 1, y, 1, h, color)    # 右


def changed_bands(a, b, band=4):
    """两帧 RGB565-LE 字节流 -> 变化行带 [(y0,y1)]。画面静止时返回 [] = 零流量。
    band:把相邻的变化行并成带(减少块数),最多隔 band 行不合并。"""
    if a == b:
        return []
    row = W * 2
    rows = [y for y in range(H) if a[y * row:(y + 1) * row] != b[y * row:(y + 1) * row]]
    out = []
    y0 = yp = rows[0]
    for y in rows[1:]:
        if y - yp > band:
            out.append((y0, yp + 1))
            y0 = y
        yp = y
    out.append((y0, yp + 1))
    return out


def _lvl(state):
    """按钮事件里的 state -> 文字。0=按下(低有效) 1=松开;None=还没收到过。"""
    return {0: "DOWN", 1: "UP"}.get(state, "---")


def g(v):
    """原始加速度(LSB=1mg) -> g,保留 1 位。"""
    return "%.1f" % (v / 1000.0)


def dps(v):
    """原始角速度(LSB=0.07 dps @±2000) -> 整数 dps。"""
    return "%d" % round(v * 0.07)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", default=None, help="串口,可带 *(引号)")
    ap.add_argument("--tcp", default=None, help="host:port")
    ap.add_argument("--backlight", type=int, default=None, help="背光 0-100")
    ap.add_argument("--fps", type=float, default=5.0, help="刷新率上限")
    ap.add_argument("--once", action="store_true", help="画一帧就退(截图用)")
    ap.add_argument("--dump", default=None, help="把画面另存为 RGB565 raw")
    args = ap.parse_args()
    if not args.serial and not args.tcp:
        args.serial = "/dev/tty.usbmodem*"

    def connect():
        b = Body()
        if args.tcp:
            host, port = args.tcp.rsplit(":", 1)
            b.connect(host, int(port))
            return b, "TCP " + host
        ps = sorted(glob.glob(args.serial)) if "*" in args.serial else [args.serial]
        if not ps:
            raise BodyError("没有匹配 %s 的设备" % args.serial)
        b.connect_serial(ps[0])
        return b, "USB " + os.path.basename(ps[0])

    nerve_desc = ""
    try:
        b, nerve_desc = connect()
    except (BodyError, OSError) as e:
        print("connect failed:", e, file=sys.stderr)
        return 1
    devid, fw, dw, dh, codecs = b.caps
    if args.backlight is not None:
        b.set_backlight(max(0, min(100, args.backlight)))

    S = Surface(W, H)
    prev = None

    # 最近一次事件的状态
    touch_xy = None
    touches = 0
    touch_down_at = 0.0
    imu = None
    sound = None
    batt = None
    btn = {1: None, 2: None}  # 键=固件编号(USR1=1, USR2=2)
    rets_ok = rets_bad = 0
    last_ret_age = 0.0

    def consume():
        nonlocal touch_xy, touches, imu, sound, batt, rets_ok, rets_bad
        nonlocal last_ret_age, touch_down_at
        # sdk 的 _pump 是"阻塞读一帧,读不到就抛超时",不是轮询。
        # 这里用短超时反复读:读到就归队,超时 = 当前没有上行帧,正常返回。
        # 最多读 N 帧防饿死(设备每秒发几十个 IMU/HELLO)。
        for _ in range(64):
            try:
                b._pump(0.004)
            except (BodyError, OSError) as e:
                if "timed out" in str(e).lower() or "timeout" in str(e).lower():
                    break
                raise
        while b._touches:
            x, y, phase = b._touches.pop(0)
            touch_xy = (x, y)
            if phase == 0:
                touches += 1
                touch_down_at = time.time()
        while b._imus:
            imu = b._imus.pop(0)
        while b._sounds:
            sound = b._sounds.pop(0)[0]
        for which, state, _ in b.drain_buttons():
            if which in btn:
                btn[which] = state
        if b.battery is not None:
            batt = b.battery
        while b._rets:
            _, st = b._rets.pop(0)
            if st == 0:
                rets_ok += 1
            else:
                rets_bad += 1
            last_ret_age = time.time()

    def draw(now):
        S.fill(0, 0, W, H, BG)
        C = WHITE      # 值
        M = DIM        # 无数据/次要

        # ---- 标题(两行) ----
        text(S, 6, 3, "HELLO, %s!" % devid.upper(), GREEN)
        text(S, 6, 13, "1.47IN %dx%d FW%d CODEC 0x%02X" % (dw, dh, fw, codecs), CYAN)

        # ---- 两列,行网格统一:每格 = 标题行 + N 数据行,格间 3px ----
        LX, RX, CW = 4, 162, 154          # 左列 x / 右列 x / 列宽
        PAD = 4

        def panel(x, y, h, color, title, lines):
            """画一个框:标题贴框内顶,数据行依次往下。返回下一个可用 y。"""
            box(S, x, y, CW, h, color)
            text(S, x + PAD, y + 3, title, color)
            yy = y + 13
            step = 13 if h >= 40 else 10
            for txt, col in lines:
                if txt:
                    text(S, x + PAD, yy, txt, col)
                yy += step
            return y + h + 3

        y = 24
        # ── 左列 ──
        y = panel(LX, y, 25, BLUE, "SYSTEM", [
            ("ID %s  %s" % (devid, "RLE16+RAW" if codecs & 2 else "RAW"), C)])
        y = panel(LX, y, 25, GREEN, "NERVE", [
            (nerve_desc, C)])
        y = panel(LX, y, 25, GREEN, "LINK", [
            ("RET OK %d  BAD %d" % (rets_ok, rets_bad), C if rets_ok else M)])
        y = panel(LX, y, 25, YELLOW, "TOUCH", [
            (("(%3d,%3d) TAPS %d" % (touch_xy[0], touch_xy[1], touches)) if touch_xy else "TAP THE GLASS", C if touch_xy else M)])
        y = panel(LX, y, 25, ORANGE, "BATTERY", [
            (("%d.%02dV %d%% EST" % (batt[0] // 1000, (batt[0] % 1000) // 10, batt[1]))
              if batt and 3000 <= batt[0] <= 4500 else
              ("%d MV INVALID" % batt[0]) if batt else "--- NO SAMPLE", C if batt and 3000 <= batt[0] <= 4500 else M)])

        # ── 右列 ──
        y = 24
        y = panel(RX, y, 43, GREEN, "MOTION", [
            (("ACC %s %s %s G" % (g(imu[0]), g(imu[1]), g(imu[2]))) if imu else "ACC ---", C if imu else M),
            (("GYR %s %s %s DPS" % (dps(imu[3]), dps(imu[4]), dps(imu[5]))) if imu else "GYR ---", C if imu else M)])
        # MIC:标题 + 条 + 数值
        box(S, RX, y, CW, 43, GREEN)
        text(S, RX + PAD, y + 3, "MIC LEVEL", GREEN)
        rms = sound or 0
        bar(S, RX + PAD, y + 15, CW - 2 * PAD, 12, rms / 20000.0, GREEN)
        text(S, RX + PAD, y + 31, "RAW %s" % (sound if sound is not None else "---"), C if sound is not None else M)
        y += 46
        y = panel(RX, y, 43, BLUE, "BUTTON / BACKLIGHT", [
            ("USR1 %s  USR2 %s" % (_lvl(btn[1]), _lvl(btn[2])), C if (btn[1] is not None or btn[2] is not None) else M),
            ("BL %s   USR2 TOGGLES" % (("%d%%" % args.backlight) if args.backlight is not None else "---"), M)])

        # ---- 页脚(两列底对齐后剩 ~9px) ----
        text(S, 6, 162, "XIAO ESP32-S3 PLUS · HWCHECK", rgb565(110, 120, 140))

    period = 1.0 / max(args.fps, 0.5)
    t0 = time.time()
    frames = 0
    while True:
        loop = time.time()
        try:
            consume()
            draw(loop)
            cur = S.rect_bytes(0, 0, W, H)
            b.begin_frame()
            seqs = []
            if prev is None:
                seqs = b.canvas(0, 0, W, H, cur, batch=True)
            else:
                for (y0, y1) in changed_bands(prev, cur):
                    seqs += b.canvas(0, y0, W, y1 - y0, cur[y0 * W * 2:y1 * W * 2], batch=True)
            if seqs:
                b.end_frame()
                b.drain_rets([seqs[-1]], timeout=15)
                prev = cur
            else:
                b.end_frame()
            frames += 1
            if args.dump and frames == 1:
                with open(args.dump, "wb") as fh:
                    fh.write(cur)
        except (BodyError, OSError) as e:
            if args.once or args.dump:
                print("error:", e, file=sys.stderr)
                return 1
            # 真机拔插自愈:等 2 秒重连
            time.sleep(2.0)
            try:
                b.close()
            except Exception:
                pass
            try:
                b, nerve_desc = connect()
                devid, fw, dw, dh, codecs = b.caps
            except (BodyError, OSError):
                continue
        if args.once or args.dump:
            break
        dt = time.time() - loop
        if dt < period:
            time.sleep(period - dt)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
