"""Render the GLM telemetry HUD for the 800×480 EE05."""

from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from usage import CHINA_TIME, UsageError


SIZE = (800, 480)
FONT_FILES = (
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", "/System/Library/Fonts/Menlo.ttc", 2),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
     "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 0),
)


def font_files(override):
    for chinese, mono, bold in FONT_FILES:
        if override or Path(chinese).is_file():
            chinese = override or chinese
            return chinese, mono if Path(mono).is_file() else chinese, 0 if override else bold
    raise UsageError("缺少中文字体，请用 --font 指定中文字体文件。")


def count(value):
    return "—" if value is None else f"{value:,.0f}"


def panel(draw, left, top, right, bottom, fill=None):
    points = [(left, top), (right - 16, top), (right, top + 16),
              (right, bottom), (left + 16, bottom), (left, bottom - 16)]
    draw.polygon(points, fill=fill, outline=0, width=2)


def draw_gauge(draw, text, center_x, center_y, remaining):
    outer = (center_x - 61, center_y - 61, center_x + 61, center_y + 61)
    inner = (center_x - 46, center_y - 46, center_x + 46, center_y + 46)
    draw.arc(inner, 130, 410, fill=0, width=1)
    for index in range(20):
        start = 130 + index * 14
        draw.arc(outer, start, start + 10, fill=0, width=2)
        if remaining is not None and remaining > index * 5:
            fill = min(1.0, (remaining - index * 5) / 5)
            draw.arc(outer, start, start + 10 * fill, fill=0, width=9)
    label = "—" if remaining is None else f"{remaining:.0f}%"
    text(center_x, center_y - 16, label, 31, mono=True, anchor="mt", width=90)
    text(center_x, center_y + 20, "剩余", 14, anchor="mt")


def draw_quota(draw, text, x, window):
    panel(draw, x, 113, x + 371, 293)
    text(x + 17, 130, window["label"], 19, bold=True)
    used = window["used_percent"]
    remaining = None if used is None else min(100, max(0, 100 - used))
    draw_gauge(draw, text, x + 83, 217, remaining)
    text(x + 160, 136, "剩余额度", 16)
    text(x + 158, 160, count(window["remaining"]), 42, mono=True, width=198)
    text(x + 160, 221, f"总额 {count(window['total'])} {window['unit']}", 16, width=195)
    draw.line((x + 160, 250, x + 351, 250), fill=0)
    reset_at = window["reset_at"]
    reset = (datetime.fromtimestamp(reset_at / 1000, CHINA_TIME).strftime("%m/%d %H:%M")
             if reset_at else "—")
    text(x + 160, 263, f"重置  {reset}", 16)


def compact(value):
    for unit, scale in (("B", 1_000_000_000), ("M", 1_000_000), ("K", 1_000)):
        if value >= scale:
            return f"{value / scale:.1f}".removesuffix(".0") + unit
    return count(value)


def draw_series(draw, text, values, baseline):
    left, pitch = 123, 17
    peak = max((value for value in values if value is not None), default=None)
    text(35, baseline - 16, "峰值 " + ("—" if peak is None else compact(peak)), 13)
    draw.line((left - 2, baseline, left + 24 * pitch - 3, baseline), fill=0, width=1)
    for index, value in enumerate(values):
        if value is None:
            continue
        x = left + index * pitch
        height = max(2, round(27 * value / peak)) if peak else 2
        draw.rectangle((x + 2, baseline - height, x + 12, baseline - 1), fill=0)


def draw_history(draw, text, model):
    panel(draw, 19, 305, 781, 450)
    text(35, 319, "24 小时模型活动", 18, bold=True)
    text(469, 320, "按小时", 15)
    draw.line((542, 322, 542, 437), fill=0, width=2)

    for name, label, top, baseline in (("tokens", "TOKEN", 347, 382), ("calls", "调用", 391, 427)):
        text(35, top, label, 15, bold=True)
        draw_series(draw, text, model.get(f"{name}_by_hour", ()), baseline)
        text(561, top - 10, f"{label}合计", 15)
        text(559, top + 8, count(model.get(name)), 25, mono=True, width=191)

    hours = model.get("hours", ())
    if len(hours) == 24:
        for index in (0, 6, 12, 18, 23):
            text(130 + index * 17, 432, hours[index][11:13], 11, mono=True, anchor="mt")


def display_data(snapshot):
    windows = {window["label"]: window for window in snapshot.get("windows") or []}
    labels = ("5 小时额度", "周额度")
    if any(label not in windows for label in labels):
        raise UsageError(snapshot["errors"].get("windows", "智谱未返回这两档额度。"))
    return {"windows": [windows[label] for label in labels], "model": snapshot.get("model") or {}}


def render(data, updated_at, font_override=None):
    chinese, mono_font, bold_index = font_files(font_override)
    image = Image.new("L", SIZE, 255)
    draw = ImageDraw.Draw(image)

    def text(x, y, label, size, *, mono=False, bold=False, color=0, width=None, anchor="lt"):
        path = mono_font if mono else chinese
        index = bold_index if bold and not mono else 0
        font = ImageFont.truetype(path, size, index=index)
        while width and draw.textlength(label, font=font) > width and size > 12:
            size -= 1
            font = ImageFont.truetype(path, size, index=index)
        draw.text((x, y), label, font=font, fill=color, anchor=anchor)

    panel(draw, 19, 17, 781, 99, fill=0)
    text(35, 30, "GLM", 52, mono=True, color=255)
    draw.line((141, 33, 141, 80), fill=255, width=2)
    text(157, 34, "用量监控", 30, bold=True, color=255)
    text(159, 73, "CODING PLAN", 13, mono=True, color=255)

    for x in range(676, 750, 16):
        draw.polygon([(x, 29), (x + 6, 29), (x - 5, 49), (x - 11, 49)], fill=255)
    text(749, 68, "EE05  /  HUD", 15, mono=True, color=255, anchor="rt")
    draw.line((19, 104, 206, 104), fill=0, width=3)
    draw.line((699, 104, 781, 104), fill=0, width=3)

    for x, window in zip((19, 410), data["windows"]):
        draw_quota(draw, text, x, window)
    draw_history(draw, text, data["model"])
    if updated_at is not None:
        text(21, 460, f"上屏  {updated_at:%m/%d %H:%M}  北京时间", 14)
    if not any(value is not None for field in ("tokens", "calls")
               for value in data["model"].get(f"{field}_by_hour", ())):
        text(779, 460, "小时数据暂缺", 14, anchor="rt")
    return image.point(lambda pixel: 255 if pixel >= 150 else 0, mode="1")
