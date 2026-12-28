"""surface.py — host-side RGB565 framebuffer(脑层 UI 自由度的地基)。

像素存储 = 小端 u16 的 bytearray,与协议 codec 0(raw RGB565-LE)线格式逐字节
相同 —— rect_bytes() 就是纯切片,agent 自由开发任何 UI 时零转换。

    from body import Body
    from body.surface import Surface, rgb565
    s = Surface(320, 172)
    s.fill(0, 0, 320, 172, rgb565(216, 168, 87))
    b = Body(); b.connect(ip)
    b.drain_rets(b.canvas(0, 0, s.w, s.h, s.rect_bytes(0, 0, s.w, s.h)))
"""


def rgb565(r: int, g: int, b: int) -> int:
    """8-8-8 → R5G6B5。"""
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def clip(x, y, w, h, W, H):
    if x < 0:
        w += x
        x = 0
    if y < 0:
        h += y
        y = 0
    w = min(w, W - x)
    h = min(h, H - y)
    return x, y, w, h


class Surface:
    def __init__(self, w: int, h: int):
        self.w = w
        self.h = h
        self.px = bytearray(w * h * 2)

    def _off(self, x: int, y: int) -> int:
        return (y * self.w + x) * 2

    def set(self, x: int, y: int, c: int) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            o = self._off(x, y)
            self.px[o] = c & 0xFF
            self.px[o + 1] = (c >> 8) & 0xFF

    def get(self, x: int, y: int) -> int:
        """越界返回 0 —— 与 set() 的静默裁剪同语义。"""
        if 0 <= x < self.w and 0 <= y < self.h:
            o = self._off(x, y)
            return self.px[o] | (self.px[o + 1] << 8)
        return 0

    def fill(self, x: int, y: int, w: int, h: int, c: int) -> None:
        x, y, w, h = clip(x, y, w, h, self.w, self.h)
        if w <= 0 or h <= 0:
            return
        row = bytes((c & 0xFF, (c >> 8) & 0xFF)) * w
        for r in range(h):
            o = self._off(x, y + r)
            self.px[o : o + w * 2] = row

    def rect_bytes(self, x: int, y: int, w: int, h: int) -> bytes:
        """裁剪后的矩形 → raw RGB565-LE 行主序字节(直接喂 canvas())。"""
        x, y, w, h = clip(x, y, w, h, self.w, self.h)
        if w <= 0 or h <= 0:
            return b""
        out = bytearray()
        for r in range(h):
            o = self._off(x, y + r)
            out += self.px[o : o + w * 2]
        return bytes(out)
