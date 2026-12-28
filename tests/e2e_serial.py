#!/usr/bin/env python3
"""e2e_serial —— 串口神经一致性(最小组合的验收:一台主机 + 一根 USB 线)。
需设备为无 WiFi 凭据构建(自动进入串口模式)。用法:
  python3 e2e_serial.py /dev/ttyACM0"""

import sys

sys.path.insert(0, ".")
sys.path.insert(0, "sdk/py")  # 兼容从仓根直跑
from body import Body, BodyError  # noqa: E402

W, H = 320, 172


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else None
    if not port:
        print("usage: e2e_serial.py <serial_port>", file=sys.stderr)
        return 2

    b = Body()
    caps = b.connect_serial(port)
    print("HELLO ok:", caps)
    devid, fw, w, h, codecs = caps
    assert devid.startswith("xiao147") and (w, h) == (W, H) and codecs & 1, caps

    green = b"\xe0\x07" * (W * H)
    seqs = b.canvas(0, 0, W, H, green)
    b.drain_rets(seqs)
    print("CANVAS ok: %d frames over serial" % len(seqs))

    seqs2 = b.canvas(0, H + 10, W, 2, b"\x11" * (W * 2 * 2))
    for s in seqs2:
        rseq, status = b.wait_ret()
        assert status == 1 and rseq in seqs2, (rseq, status)
    print("reject ok: %d frames status=1, conn alive" % len(seqs2))

    b.close()
    print("E2E-SERIAL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
