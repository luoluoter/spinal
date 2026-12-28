"""Build the Sticky vocabulary partition from four normalized TSV files."""
import argparse
import csv
from pathlib import Path
import struct

from PIL import Image, ImageDraw, ImageFont

MISSING = "数据源不足无法提供"
DECKS = ("小学", "初中", "大学四级", "大学六级")


def pack(source, chinese_font, latin_font):
    chinese = ImageFont.truetype(str(chinese_font), 22)
    latin = ImageFont.truetype(str(latin_font), 22)
    chinese.set_variation_by_axes([500])
    latin.set_variation_by_name("Medium")
    missing_ipa = bytes(latin.getmask("\u0378"))
    entries, counts = [], []
    for name in DECKS:
        with (source / f"{name}.tsv").open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file, delimiter="\t"))
        counts.append(len(rows))
        if not 0 < len(rows) <= 8192:
            raise ValueError(f"{name}: invalid deck size")
        for row in rows:
            ipa = row["ipa_raw"].strip().strip("[]/")
            if not ipa or any(c != " " and bytes(latin.getmask(c)) == missing_ipa for c in ipa):
                ipa = MISSING
            else:
                ipa = f"/{ipa}/"
            entries.append((row["word"], row["definition"], row.get("phrase") or MISSING, ipa))
    chars = sorted(set("".join(value for entry in entries for value in entry)))
    glyphs = bytearray()
    for c in chars:
        if ord(c) > 65535:
            raise ValueError(f"Unsupported character {c!r}")
        font = chinese if ord(c) >= 0x2e80 else latin
        canvas = Image.new("L", (24, 24))
        ImageDraw.Draw(canvas).text((0, 20), c, font=font, anchor="ls", fill=255)
        rows = [sum(1 << x for x in range(24) if canvas.getpixel((x, y)) > 120) for y in range(24)]
        glyphs.extend(struct.pack("<HBx24I", ord(c), max(1, min(24, round(font.getlength(c)))), *rows))
    header_size = 32
    entry_base = header_size + len(glyphs)
    string_base = entry_base + 16 * len(entries)
    strings, offsets, intern = bytearray(), bytearray(), {}
    for entry in entries:
        for value in entry:
            if value not in intern:
                intern[value] = string_base + len(strings)
                strings.extend(value.encode() + b"\0")
            offsets.extend(struct.pack("<I", intern[value]))
    size = string_base + len(strings)
    header = struct.pack("<8I", 0x31564b53, size, len(chars), entry_base, *counts)
    return header + glyphs + offsets + strings, counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("source", "chinese_font", "latin_font", "output"):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    blob, counts = pack(args.source, args.chinese_font, args.latin_font)
    if len(blob) > 0x400000:
        parser.error("Vocabulary exceeds the 4 MiB partition")
    args.output.write_bytes(blob)
    print(counts, len(blob))
