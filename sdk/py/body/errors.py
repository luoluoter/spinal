#!/usr/bin/env python3
"""errors — body app 标准错误屏(黑屏终结者)。

app 崩溃不再黑屏:深蓝底+红条+中文标题/详情/恢复提示。
AppStore 模板约定 —— 所有 app 的 main 入口包一层:

    try:
        main_loop()
    except Exception as e:
        errors.show(B, "imgview 异常", str(e)[:160])
        raise
"""

import os
import sys

W, H = 320, 172
BG = (16, 18, 34)        # 深蓝底
BAR = (196, 40, 40)      # 顶部红条
FG = (232, 236, 244)     # 正文白
DIM = (150, 158, 176)    # 次要灰蓝
ACCENT = (255, 200, 70)  # 提示黄

try:
    from PIL import Image, ImageDraw, ImageFont
    _PIL = True
except ImportError:
    _PIL = False

_FONT_CACHE = {}


def _font(size):
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]
    f = None
    for p in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            f = ImageFont.truetype(p, size)
            break
        except Exception:
            continue
    if f is None:
        f = ImageFont.load_default()
    _FONT_CACHE[size] = f
    return f


def show(B, title, detail="", hint="按 USR1 重新运行 app"):
    """全屏错误画面(推完即返回;进程可继续善后/退出)。"""
    if not _PIL:
        return
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 18], fill=BAR)
    d.text((14, 3), "APP ERROR", fill=(255, 255, 255), font=_font(13))
    d.text((14, 34), title[:24], fill=FG, font=_font(22))
    if detail:
        for i, ln in enumerate(detail.splitlines()[:4]):
            d.text((14, 74 + i * 22), ln[:38], fill=DIM, font=_font(14))
    d.text((14, H - 26), hint, fill=ACCENT, font=_font(14))

    # PIL → RGB565-LE 字节(与 imgview 同款已验证链路,不反向依赖 app)
    px = img.convert("RGB")
    raw = px.tobytes()
    n = W * H
    out = bytearray(n * 2)
    for i in range(n):
        r, g, b = raw[3 * i], raw[3 * i + 1], raw[3 * i + 2]
        v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out[2 * i] = v & 0xFF
        out[2 * i + 1] = v >> 8
    B.begin_frame()
    B.drain_rets(B.canvas(0, 0, W, H, bytes(out), codec=0))
    B.end_frame()
