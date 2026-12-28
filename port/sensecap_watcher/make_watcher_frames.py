"""Pack the Watcher corgi sprite sheet for watcher_face.c (little-endian RGB565)."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack

from PIL import Image

ASSETS = Path(__file__).parent / "assets"
SIDE = 196
BACKGROUND = (4, 12, 23)


def blend(rgb, weight, scale):
    return tuple(bg + (fg - bg) * weight // scale for fg, bg in zip(rgb, BACKGROUND))


def pack_frames(source):
    with Image.open(source) as sheet:
        if sheet.size != (1254, 1254) or sheet.mode != "RGB":
            raise ValueError("Expected the 1254 × 1254 RGB Watcher sheet")
        tile = sheet.width // 2
        pixels = sheet.load()
        frames = bytearray()
        # Row order in the firmware is neutral, alert, thinking, speaking.
        for left, top in ((0, 0), (tile, 0), (0, tile), (tile, tile)):
            for y in range(SIDE):
                for x in range(SIDE):
                    rgb = pixels[left + x * tile // SIDE, top + y * tile // SIDE]
                    edge = min(8, x, y, SIDE - 1 - x, SIDE - 1 - y)
                    r, g, b = blend(rgb, edge, 8)
                    # The original second pass faded dark pixels after RGB565 quantization.
                    quantized = (r & 0xF8, g & 0xFC, b & 0xF8)
                    fade = min(32, max(0, max(quantized) - 24))
                    r, g, b = blend(quantized, fade, 32)
                    frames.extend(pack("<H", (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)))
    return frames


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare without writing the asset")
    args = parser.parse_args()
    target = ASSETS / "watcher_dog_frames.bin"
    frames = pack_frames(ASSETS / "watcher_dog_source.png")
    if args.check:
        if not target.is_file() or target.read_bytes() != frames:
            parser.error("Regenerate watcher_dog_frames.bin with make_watcher_frames.py")
    else:
        target.write_bytes(frames)
