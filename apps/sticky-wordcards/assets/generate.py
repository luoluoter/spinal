"""Generate the 1-bit glyph data from the OFL-licensed Noto Sans SC."""
import csv
from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFont

root = Path(__file__).resolve().parents[1]
rows = list(csv.reader((root / "decks.tsv").open(encoding="utf-8"), delimiter="\t"))
chars = sorted({chr(i) for i in range(32, 127)} | set("".join(r[2] + r[4] for r in rows) + "先回忆词义，再翻卡上一张下一张隐藏显示已复习小学初中大学四级六统计返回累计完成本轮翻看近七天今日等待校时比例示例清除学习进度此的？取消确认—"))
font = ImageFont.truetype(sys.argv[1], 22)
font.set_variation_by_axes([500])
ipa_font = ImageFont.truetype(sys.argv[2], 22)
ipa_font.set_variation_by_name("Medium")
ipa_chars = set("".join(r[4] for r in rows)) - set(chr(i) for i in range(32, 127))
with (root / "main" / "cards_data.h").open("w", encoding="utf-8") as out:
    out.write("/* Generated using Noto Sans SC and Noto Sans; see assets licenses. */\n")
    out.write("static const sticky_glyph_t glyphs[] = {\n")
    for c in chars:
        glyph_font = ipa_font if c in ipa_chars else font
        if c != " " and bytes(glyph_font.getmask(c)) == bytes(glyph_font.getmask("\u0378")):
            raise ValueError(f"Missing glyph {c!r}")
        canvas = Image.new("L", (24, 24))
        ImageDraw.Draw(canvas).text((0, 20), c, font=glyph_font, anchor="ls", fill=255)
        bitmap = [sum(1 << x for x in range(24) if canvas.getpixel((x, y)) > 120) for y in range(24)]
        out.write(f"    {{{ord(c)}, {max(1, min(24, round(glyph_font.getlength(c))))}, {{"
                  + ", ".join(hex(row) for row in bitmap) + "}},\n")
    out.write("};\nstatic const char *const cards[][4] = {\n")
    for _, word, translation, phrase, ipa in rows:
        out.write(f'    {{"{word}", "{translation}", "{phrase}", "{ipa}"}},\n')
    out.write("};\n")
