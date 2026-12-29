"""Render a price tag for EE05 or LCD147."""
import argparse
import os
from decimal import Decimal, InvalidOperation
from functools import partial
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


SYSTEM_FONTS = (
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
)


def configured_font(font_path: str | None) -> str:
    if font_path:
        return font_path
    if override := os.environ.get("SPINAL_PRICE_TAG_FONT"):
        return override
    for candidate in SYSTEM_FONTS:
        if Path(candidate).is_file():
            return candidate
    raise ValueError("缺少价签字体，请安装 Noto Sans CJK 或配置 SPINAL_PRICE_TAG_FONT")


def normalize_price(price: str) -> str:
    try:
        amount = Decimal(price)
        if not amount.is_finite() or not 0 <= amount <= Decimal("999999.99"):
            raise ValueError("价格须在 0 至 999999.99 元之间")
        if amount != amount.quantize(Decimal("0.01")):
            raise ValueError("价格最多保留两位小数")
    except InvalidOperation as exc:
        raise ValueError("请输入有效价格") from exc

    return f"{abs(amount) if amount.is_zero() else amount:.2f}"


def render(name: str, price: str, font_path: str | None = None, screen: str = "ee05", *,
           sample_font=False) -> Image.Image:
    amount = normalize_price(price)
    name = name.strip()
    if not name or not name.isprintable():
        raise ValueError("请输入单行商品名称")
    # The virtual scene has fixed Latin fixtures and must work on a bare host.
    if sample_font:
        font = ImageFont.load_default
    else:
        font_path = configured_font(font_path)
        font = partial(ImageFont.truetype, font_path)
    image = Image.new("RGB", (800, 480), "white")
    draw = ImageDraw.Draw(image)
    title_font = font(58)
    if draw.textlength(name, font=title_font) > 680:
        raise ValueError("商品名称超出标签宽度")
    price_label = f"CNY {amount}" if sample_font else f"¥{amount}"
    price_font = font(100)
    draw.rectangle((8, 8, 791, 471), outline="black", width=6)
    draw.text((400, 120), name, fill="black", font=title_font, anchor="mm")
    draw.line((60, 196, 740, 196), fill="black", width=3)
    draw.text((400, 326), price_label, fill="black", font=price_font, anchor="mm")
    if screen == "ee05":
        return image
    if screen != "lcd147":
        raise ValueError("未知的价签输出屏幕")
    image.thumbnail((320, 172), Image.Resampling.LANCZOS)
    screen_image = Image.new("RGB", (320, 172), "white")
    screen_image.paste(image, ((320 - image.width) // 2, (172 - image.height) // 2))
    return screen_image


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("price")
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", help="Override the configured or system CJK font")
    parser.add_argument("--screen", choices=("ee05", "lcd147"), default="ee05")
    args = parser.parse_args()
    try:
        render(args.name, args.price, args.font, args.screen).save(args.output, format="PNG")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
