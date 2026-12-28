#!/usr/bin/env python3
"""e2e_takeover_serial.py — TAKEOVER/BYE 串口路径真机测试(单连接)。

流程:独连基线 canvas → TAKEOVER mode0 → 持锁 canvas → BYE → BYE 后同连接 canvas。
用法: python3 e2e_takeover_serial.py /dev/ttyACM0
"""

from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdk" / "py"))

from body import Body  # noqa: E402

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyACM0"

B = Body()
B.connect_serial(PORT)
time.sleep(0.5)

print("== 1) baseline canvas (sole connection, expect accepted)")
seqs = B.canvas(0, 0, 320, 172, bytes(320 * 172 * 2))
print("   rets:", B.drain_rets(seqs, timeout=5))

print("== 2) TAKEOVER mode0 RET status (expect 0 granted)")
print("   status:", B.takeover(mode=0))

print("== 3) canvas while holding lock")
seqs = B.canvas(0, 0, 320, 12, bytes(320 * 12 * 2))
print("   rets: expected [0]", B.drain_rets(seqs, timeout=5))

print("== 4) BYE release")
B.bye()
time.sleep(0.5)

print("== 5) canvas after BYE (sole connection still exempt)")
seqs = B.canvas(0, 0, 320, 172, bytes(320 * 172 * 2))
print("   rets: expected [0]", B.drain_rets(seqs, timeout=5))

B.close()
print("TAKEOVER/BYE serial-path DONE")
