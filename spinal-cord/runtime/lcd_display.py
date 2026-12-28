"""Render an acknowledged LCD147 frame on an already-owned serial session."""
from io import BytesIO
import time

import numpy as np
from PIL import Image

from body.client import PIXEL_BUDGET


LCD_SIZE = (320, 172)
USB_PACKET_PAUSE_SECONDS = 0.001


def decode_lcd_png(data):
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        if image.size != LCD_SIZE:
            raise ValueError("LCD147 图像必须为 320 × 172 PNG")
        rgb = np.asarray(image.convert("RGB"), dtype=np.uint16)
    red, green, blue = rgb.transpose(2, 0, 1)
    return ((red >> 3) << 11 | (green >> 2) << 5 | blue >> 3).astype("<u2")


class LCDDisplay:
    def __init__(self, body, on_input=None):
        self.body = body
        self.on_input = on_input
        self.previous = None
        self.last_frame = 0

    def draw(self, pixels):
        previous = self.previous if time.monotonic() - self.last_frame < 1.6 else None
        if previous is None:
            x0, y0 = 0, 0
            x1, y1 = LCD_SIZE
        else:
            ys, xs = np.nonzero(previous != pixels)
            if len(xs):
                x0, x1 = int(xs.min()), int(xs.max()) + 1
                y0, y1 = int(ys.min()), int(ys.max()) + 1
            else:
                # 静态画面只重发一像素维持串口会话。
                x0, x1, y0, y1 = 0, 1, 0, 1
        self._present(pixels, x0, y0, x1, y1)
        self.previous = pixels
        self.last_frame = time.monotonic()
        # 应用还没有订阅这些事件，避免长时间播放时 SDK 队列堆积。
        self.body._imus.clear()
        self.body._sounds.clear()
        if self.on_input is not None:
            self.on_input()
        self.body.drain_buttons()

    def _present(self, pixels, x0, y0, x1, y1):
        # 相邻块重叠一行或一列，使固件在 END 时合并成一个面板窗口。
        max_width = PIXEL_BUDGET // 4  # 即使 RLE 压不动，至少可以发两行 RGB565。
        width = min(x1 - x0, max_width)
        self.body.begin_frame(*LCD_SIZE)
        for x in range(x0, max(x0 + 1, x1 - 1), max(1, width - 1)):
            right = min(x + width, x1)
            column = pixels[y0:y1, x:right]
            # 每色段四字节。按行计数给出编码长度上界，避免 SDK 把一个块拆成多条消息。
            runs = np.count_nonzero(column[:, 1:] != column[:, :-1], axis=1) + 1
            costs = np.concatenate(([0], np.cumsum(runs * 4)))
            top = 0
            while True:
                bottom = int(np.searchsorted(costs, costs[top] + PIXEL_BUDGET, side="right")) - 1
                codec = 1
                if bottom - top < min(2, len(column) - top):
                    bottom = min(top + PIXEL_BUDGET // (2 * (right - x)), len(column))
                    codec = 0
                seqs = self.body.canvas(x, y0 + top, right - x, bottom - top,
                                        column[top:bottom].tobytes(), codec=codec, batch=True)
                if right < x1 or bottom < len(column):
                    time.sleep(USB_PACKET_PAUSE_SECONDS)
                if bottom == len(column):
                    break
                top = bottom - 1
        self.body.end_frame()
        if self.on_input is None:
            self.body.drain_rets([seqs[-1]], timeout=1)
        else:
            self.body.drain_rets([seqs[-1]], timeout=1, on_input=self.on_input)
