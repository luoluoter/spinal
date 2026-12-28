"""五子棋棋盘、落子渲染与连子规则。"""

W, H = 320, 172
N, CELL, OX, OY = 13, 13, 81, 7

WOOD = (216, 168, 87)
GRID = (90, 70, 50)
BLACK = (16, 20, 24)
WHITE = (242, 239, 232)
DARK = (16, 20, 24)
GRAY = (110, 110, 110)


def c5(t):
    return ((t[0] & 0xF8) << 8) | ((t[1] & 0xFC) << 3) | (t[2] >> 3)


CW, CG, CB, CWT, CD, CGY = c5(WOOD), c5(GRID), c5(BLACK), c5(WHITE), c5(DARK), c5(GRAY)

fb = [[CD] * W for _ in range(H)]
B = None  # sdk,init 注入


def init(body):
    global B
    B = body


def flush(x, y, w, h):
    px = b"".join(v.to_bytes(2, "little") for row in fb[y:y + h] for v in row[x:x + w])
    B.begin_frame()
    seqs = B.canvas(x, y, w, h, px, batch=True)
    B.end_frame()
    B.drain_rets([seqs[-1]])


def fb_fill(x, y, w, h, c):
    for r in range(y, y + h):
        fb[r][x:x + w] = [c] * w


def paint_board():
    fb_fill(0, 0, W, H, CD)     # 整屏清底:切 app 时旧画面残影不再残留(2026-11-25 反馈)
    flush(0, 0, W, H)
    span = (N - 1) * CELL + 1
    fb_fill(OX, OY, span, span, CW)
    flush(OX, OY, span, span)
    for i in range(N):
        fb_fill(OX, OY + i * CELL, span, 1, CG)
        flush(OX, OY + i * CELL, span, 1)
        fb_fill(OX + i * CELL, OY, 1, span, CG)
        flush(OX + i * CELL, OY, 1, span)


def paint_stone(col, row, color_u16, ring_u16):
    """子块 (CELL+1)²,圆心=格点,实心 r=CELL//2-1,外描 1px 反色。"""
    size = CELL + 1
    half = size // 2
    r_in = CELL // 2 - 1
    x0, y0 = OX + col * CELL - half, OY + row * CELL - half
    for dy in range(size):
        for dx in range(size):
            d2 = (dx - half) ** 2 + (dy - half) ** 2
            if d2 <= r_in * r_in:
                fb[y0 + dy][x0 + dx] = color_u16
            elif d2 <= (r_in + 2) ** 2:
                fb[y0 + dy][x0 + dx] = ring_u16
    flush(x0, y0, size, size)


def paint_end(winner):
    if winner == "black":
        bg, st, ring = CW, CB, CWT
    elif winner == "white":
        bg, st, ring = CD, CWT, CB
    else:
        bg, st, ring = CGY, CD, CWT
    fb_fill(0, 0, W, H, bg)
    cx, cy, r = W // 2, H // 2, 50
    for dy in range(-r - 2, r + 3):
        for dx in range(-r - 2, r + 3):
            d2 = dx * dx + dy * dy
            if 0 <= cx + dx < W and 0 <= cy + dy < H:
                if d2 <= r * r:
                    fb[cy + dy][cx + dx] = st
                elif d2 <= (r + 2) ** 2:
                    fb[cy + dy][cx + dx] = ring
    flush(0, 0, W, H)


def paint_box(x, y, s):
    """标定靶:白框黑心方块。"""
    fb_fill(0, 0, W, H, CD)
    fb_fill(x, y, s, s, CWT)
    fb_fill(x + 4, y + 4, s - 8, s - 8, CD)
    fb_fill(x + s // 2 - 3, y + s // 2 - 3, 6, 6, CWT)
    flush(0, 0, W, H)


# ---- 规则 ----

def lines(g, c, r, who):
    out = []
    for dc, dr in ((1, 0), (0, 1), (1, 1), (1, -1)):
        cnt = 1
        for sgn in (1, -1):
            x, y = c + sgn * dc, r + sgn * dr
            while 0 <= x < N and 0 <= y < N and g[y][x] == who:
                cnt += 1
                x += sgn * dc
                y += sgn * dr
        oe = 0
        for sgn in (1, -1):
            x, y = c + sgn * dc, r + sgn * dr
            if 0 <= x < N and 0 <= y < N and g[y][x] == 0:
                oe += 1
        out.append((cnt, oe))
    return out


def win_at(g, c, r, who):
    return any(cnt >= 5 for cnt, _ in lines(g, c, r, who))


def full(g):
    return all(g[r][c] != 0 for r in range(N) for c in range(N))


class Board:
    """棋局状态 + 上屏。黑=1(人),白=2(agent)。"""

    def __init__(self):
        self.g = [[0] * N for _ in range(N)]
        self.over = None
        paint_board()

    def place(self, c, r, who):
        self.g[r][c] = who
        paint_stone(c, r, CB if who == 1 else CWT, CWT if who == 1 else CB)

    def check(self, c, r, who):
        """落子后判胜/平,over 时上终局屏。返回 over 值或 None。"""
        if win_at(self.g, c, r, who):
            self.over = "black" if who == 1 else "white"
        elif full(self.g):
            self.over = "draw"
        if self.over:
            paint_end(self.over)
        return self.over
