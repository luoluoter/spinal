"""Rasterize a SIL OFL font into the standalone Watcher subtitle bitmap."""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RANGES = [(0x20, 0x7f), (0x2000, 0x2070), (0x3000, 0x3040),
          (0x4e00, 0xa000), (0xff00, 0xffef)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("font", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    narrow = ImageFont.truetype(str(args.font), 15)
    wide = ImageFont.truetype(str(args.font), 19)
    for font in (narrow, wide):
        font.set_variation_by_axes([500])
    image = Image.new("L", (20, 20))
    draw = ImageDraw.Draw(image)
    with args.output.open("wb") as output:
        for start, end in RANGES:
            for code in range(start, end):
                draw.rectangle((0, 0, 19, 19), fill=0)
                text = chr(code)
                font, width = (narrow, 12) if code < 0x80 else (wide, 20)
                left, top, right, bottom = font.getbbox(text)
                draw.text(((width - (right - left)) // 2 - left,
                           (20 - (bottom - top)) // 2 - top), text, font=font, fill=255)
                mask = image.load()
                for y in range(20):
                    bits = sum(1 << x for x in range(20) if mask[x, y] >= 82)
                    output.write(bits.to_bytes(3, "little"))


if __name__ == "__main__":
    main()
