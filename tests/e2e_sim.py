#!/usr/bin/env python3
"""e2e 一致性(body 通道全链):sdk ↔ sim ——
HELLO/caps → CANVAS 全屏分帧 + 逐帧回执 → 越界拒帧 → TOUCH 回流 →
会话落盘 BMP 逐像素对账。判据 = README 里程碑 M2。运行:make e2e"""

import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SIM = os.path.join(HERE, "..", "build", "port", "sim", "body_sim")
sys.path.insert(0, os.path.join(HERE, "..", "sdk", "py"))
from body import Body, BodyError  # noqa: E402

W, H = 320, 172
PORT = 7790


def rgb565(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


BARS = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0),
        (0, 255, 255), (255, 0, 255), (255, 255, 255), (40, 40, 40)]


def pattern_rgb565():
    """与 port/sim render 同规格 + RLE 绿角(12x12 @ 原点,由 codec1 路径补画)。"""
    px = [[rgb565(*BARS[min(x // 40, 7)]) for x in range(W)] for _ in range(H)]
    for x in range(W):
        px[0][x] = px[H - 1][x] = 0xFFFF
        px[H // 2 - 1][x] = px[H // 2][x] = 0xFFFF
    for y in range(H):
        px[y][W // 2 - 1] = px[y][W // 2] = 0xFFFF
    for yy in range(12):  # RLE 绿角(codec1 路径最后补画,期望=终态)
        for xx in range(12):
            px[yy][xx] = 0x07E0
    return px


def expand(p):
    """u16 → (r8,g8,b8),位复制展开 —— 与 bmp.c 同算法。"""
    r5, g6, b5 = (p >> 11) & 0x1F, (p >> 5) & 0x3F, p & 0x1F
    return (r5 << 3) | (r5 >> 2), (g6 << 2) | (g6 >> 4), (b5 << 3) | (b5 >> 2)


def parse_bmp(path):
    d = open(path, "rb").read()
    off = int.from_bytes(d[10:14], "little")
    row = (W * 3 + 3) // 4 * 4  # 4 字节对齐
    out = [[None] * W for _ in range(H)]
    for y in range(H):
        base = off + (H - 1 - y) * row
        for x in range(W):
            b, g, r = d[base + 3 * x], d[base + 3 * x + 1], d[base + 3 * x + 2]
            out[y][x] = (r, g, b)
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="body_e2e_")
    dump = os.path.join(tmp, "session.bmp")
    sim = subprocess.Popen([SIM, "serve", str(PORT), dump],
                           stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE)
    try:
        b = Body()
        caps = None
        for _ in range(50):
            try:
                caps = b.connect("127.0.0.1", PORT, timeout=1.0)
                break
            except OSError:
                time.sleep(0.1)
        assert caps is not None, "sim 未上线"
        devid, fw, w, h, codecs = caps
        assert (devid, fw, w, h) == ("BODYSIM1", 1, W, H), caps
        assert codecs & 1, "raw codec 位未置: %r" % caps
        print("HELLO ok:", caps)

        # 1) CANVAS 全屏:python 独立画图,分帧发送,逐帧回执对账
        px = pattern_rgb565()
        raw = b"".join(p.to_bytes(2, "little") for row_ in px for p in row_)
        t0 = time.time()
        seqs = b.canvas(0, 0, W, H, raw)
        b.drain_rets(seqs)
        dt = time.time() - t0
        print("CANVAS ok: %d frames, %dB wire, %.2fs (%.0f frames/s)"
              % (len(seqs), len(seqs) * 912, dt, len(seqs) / dt))

        # 2) 越界拒帧:两行全出界 → RET status=1 ×2,连接不断
        seqs2 = b.canvas(0, H + 10, W, 2, b"\x11" * (W * 2 * 2))
        for s in seqs2:
            rseq, status = b.wait_ret()
            assert status == 1, "expected reject, got seq=%d status=%d" % (rseq, status)
            assert rseq in seqs2, "bad echoed seq %d" % rseq
        print("reject ok: %d frames all status=1, conn alive" % len(seqs2))

        # 2.5) RLE16 路径:平色矩形 1 帧上屏(codec1 + caps 位)
        assert b.caps[4] & 2, "rle16 cap bit off: %r" % (b.caps,)
        green = (0x07E0).to_bytes(2, "little") * (12 * 12)
        seqs3 = b.canvas(0, 0, 12, 12, green, codec=1)
        assert len(seqs3) == 1, "flat rle rect should be 1 frame, got %d" % len(seqs3)
        b.drain_rets(seqs3)
        print("rle16 ok: flat 12x12 in 1 frame")

        # 3) 连接健康:中央 2x2 白块(本就是白,不动像素)
        s3 = b.canvas(W // 2 - 1, H // 2 - 1, 2, 2, b"\xff\xff" * 4)
        b.drain_rets(s3)

        # 4) TOUCH 回流:stdin 注入 down/up
        sim.stdin.write(b"touch 160 86 0\ntouch 160 86 2\n")
        sim.stdin.flush()
        assert b.wait_touch() == (160, 86, 0), "touch down"
        assert b.wait_touch() == (160, 86, 2), "touch up"
        print("TOUCH ok: (160,86,down/up)")

        # 5) 会话结束落盘 → 逐像素对账(与 python 独立图案)
        b.close()
        sim.wait(timeout=10)
        got = parse_bmp(dump)
        exp = pattern_rgb565()
        bad = sum(1 for y in range(H) for x in range(W) if got[y][x] != expand(exp[y][x]))
        assert bad == 0, "%d px mismatch" % bad
        err = sim.stderr.read().decode()
        summary = [l for l in err.splitlines() if "session end" in l]
        assert summary and "174 ok / 2 rejected" in summary[0], err
        print("pixel check ok: %dx%d exact" % (W, H))
        print("E2E PASS")
        return 0
    finally:
        if sim.poll() is None:
            sim.kill()


if __name__ == "__main__":
    sys.exit(main())
