#!/usr/bin/env python3
"""gomoku @ body —— 算法对手 demo:启发式 AI 执白,人戳屏执黑。

用法:
  python3 gomoku.py <device_ip> play            # 人(黑)对启发式 AI(白),TCP 神经
  python3 gomoku.py --serial '/dev/tty.usbmodem*' play   # 串口神经(glob 自动解析)
  python3 gomoku.py <device_ip|serial> selftest # AI 对 AI 打一局(免指头验收)
"""

import glob
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                os.pardir, os.pardir, "sdk", "py"))

from body import Body, BodyError
from board import Board, N, OX, OY, CELL, init as board_init

PAT = {(5, 0): 10_000_000, (5, 1): 10_000_000, (5, 2): 10_000_000,
       (4, 2): 1_000_000, (4, 1): 100_000,
       (3, 2): 50_000, (3, 1): 5_000,
       (2, 2): 500, (2, 1): 100, (1, 2): 50}


def score_at(g, c, r, who):
    from board import lines
    return sum(PAT.get(t, 0) for t in lines(g, c, r, who))


def ai_move(g, who, foe):
    best, bv = None, -1
    for r in range(N):
        for c in range(N):
            if g[r][c] != 0:
                continue
            v = score_at(g, c, r, who) + int(score_at(g, c, r, foe) * 0.9)
            if v > bv:
                bv, best = v, (c, r)
    return best


def open_body(target):
    b = Body()
    b.open(target)   # sdk 统一入口:串口 glob / host:port / host
    return b


def main():
    argv = sys.argv[1:]
    selftest = "selftest" in argv
    serial = None
    if "--serial" in argv:
        i = argv.index("--serial")
        serial = argv[i + 1] if i + 1 < len(argv) else None
        del argv[i:i + 2]
    target = serial or (argv[0] if argv else None)
    if not target:
        print("usage: gomoku.py <device_ip> | --serial <glob>  [play|selftest]",
              file=sys.stderr)
        return 2

    b = open_body(target)
    board_init(b)
    bd = Board()

    if selftest:
        who = 1
        while bd.over is None:
            c, r = ai_move(bd.g, who, 3 - who)
            bd.place(c, r, who)
            print("move", (c, r), "black" if who == 1 else "white", flush=True)
            bd.check(c, r, who)
            who = 3 - who
            time.sleep(0.15)
        print("result:", bd.over, flush=True)
        return 0

    print("your move: touch a cell (black); touch end screen to restart", flush=True)
    while True:
        try:
            x, y, phase = b.wait_touch(timeout=3600)
        except (BodyError, OSError):
            continue
        if phase != 0:
            continue
        if bd.over is not None:
            bd = Board()
            print("new game", flush=True)
            continue
        c, r = (x - OX) // CELL, (y - OY) // CELL
        if not (0 <= c < N and 0 <= r < N) or bd.g[r][c] != 0:
            continue
        bd.place(c, r, 1)
        print("you:", (c, r), flush=True)
        if bd.check(c, r, 1):
            print("result: YOU WIN", flush=True)
            continue
        ac, ar = ai_move(bd.g, 2, 1)
        bd.place(ac, ar, 2)
        print("ai :", (ac, ar), flush=True)
        if bd.check(ac, ar, 2):
            print("result: AI WIN", flush=True)


if __name__ == "__main__":
    sys.exit(main())
