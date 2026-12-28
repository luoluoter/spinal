#!/usr/bin/env python3
"""真机 e2e(body 通道 @ xiao_s3_lcd147)。
用法: python3 e2e_dev.py <device_ip> [--touch]
阶段1(自动):HELLO/caps → 全屏绿幕+白框(玻璃变色即证据)→ 逐帧回执对账 → 越界拒帧
阶段2(--touch):30s 内戳屏 → TOUCH 事件断言"""

import sys
import time

from body import Body, BodyError

W, H = 320, 172


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else ""
    if not host:
        print("usage: e2e_dev.py <device_ip> [--touch]", file=sys.stderr)
        return 2
    do_touch = "--touch" in sys.argv

    b = Body()
    devid, fw, w, h, codecs = b.connect(host, 7788, timeout=5)
    assert devid.startswith("xiao147") and (w, h) == (W, H), (devid, w, h)
    assert codecs & 1, "raw codec bit off: %r" % codecs
    print("HELLO ok:", (devid, fw, w, h, codecs))

    # 全屏绿 + 4px 白框(与 boot 彩条图明显不同,变色即证据)
    green = b"\xe0\x07" * (W * H)
    t0 = time.time()
    seqs = b.canvas(0, 0, W, H, green)
    white_h = b"\xff\xff" * (W * 4)
    seqs += b.canvas(0, 0, W, 4, white_h)
    seqs += b.canvas(0, H - 4, W, 4, white_h)
    white_v = b"\xff\xff" * (4 * H)
    seqs += b.canvas(0, 0, 4, H, white_v)
    seqs += b.canvas(W - 4, 0, 4, H, white_v)
    b.drain_rets(seqs)
    dt = time.time() - t0
    print("CANVAS ok: %d frames (full+frame), %.2fs, %.0f frames/s" %
          (len(seqs), dt, len(seqs) / dt))

    # 越界拒帧:RET status=1 ×2,连接不断
    seqs2 = b.canvas(0, H + 10, W, 2, b"\x11" * (W * 2 * 2))
    for s in seqs2:
        rseq, status = b.wait_ret()
        assert status == 1 and rseq in seqs2, (rseq, status)
    print("reject ok: %d frames status=1, conn alive" % len(seqs2))
    print("PHASE-1 PASS(玻璃应为绿底白框)")

    if not do_touch:
        b.close()
        return 0

    # 触摸:窗口默认 30s,可用 BODY_TOUCH_TIMEOUT 环境变量加长
    import os
    window = int(os.environ.get("BODY_TOUCH_TIMEOUT", "30"))
    print(">>> 请在 %d 秒内戳一下屏幕 ..." % window, flush=True)
    got = None
    t0 = time.time()
    while time.time() - t0 < window:
        try:
            got = b.wait_touch(timeout=2)
            break
        except (BodyError, OSError):
            pass
    assert got, "%ds 内无触摸事件" % window
    print("TOUCH:", got, "(%s)" % ["down", "move", "up"][got[2]])
    b.close()
    print("E2E-DEV PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
