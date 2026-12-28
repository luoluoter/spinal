"""Reflow a local book and preserve its source position across layouts."""
from bisect import bisect_right
from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256
import re

from import_book import PageGeometry, reading_fonts


FONT_SIZES = (20, 24, 27, 32)
DEFAULT_FONT = 27
ORIENTATIONS = {"landscape": 0, "portrait": 90, "landscape-inverted": 180, "portrait-inverted": 270}
PARAGRAPH = re.compile(r"[^\n\f]*(?:[\n\f]|$)")


@dataclass
class Book:
    id: str
    title: str
    text: str

    @classmethod
    def read(cls, title, raw):
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("无法识别 TXT 编码，请使用 UTF-8 或 GB18030")
        text = text.replace("\r\n", "\n").replace("\r", "\n").expandtabs(2).strip()
        if not text or "\0" in text:
            raise ValueError("书稿没有可显示的正文，请选择纯文本 TXT")
        return cls(sha256(title.encode() + b"\0" + raw).hexdigest(), title, text)


@dataclass
class Layout:
    orientation: str
    font_size: int
    geometry: PageGeometry
    fonts: tuple
    pages: list
    starts: list

    @property
    def id(self):
        return f"{self.orientation}-{self.font_size}"

    @property
    def rotation(self):
        return ORIENTATIONS[self.orientation]

    def page_at(self, anchor):
        return max(1, bisect_right(self.starts, anchor))


def wrapped_lines(text, font, width):
    glyph_width = lru_cache(maxsize=8192)(font.getlength)
    blank = True
    for match in PARAGRAPH.finditer(text):
        if match.start() == match.end():
            break
        raw = match[0]
        page_break = raw.endswith("\f")
        paragraph = raw.removesuffix("\n").removesuffix("\f").rstrip()
        if paragraph:
            blank = False
            start = 0
            advance = 0
            for end, char in enumerate(paragraph):
                char_width = glyph_width(char)
                if end > start and advance + char_width > width:
                    yield match.start() + start, paragraph[start:end]
                    start, advance = end, 0
                advance += char_width
            yield match.start() + start, paragraph[start:]
        elif not blank and not page_break:
            yield match.start(), ""
            blank = True
        if page_break:
            yield match.end(), None
            blank = True


def lay_out(book, font_file, orientation, font_size):
    line_height = font_size + (10 if font_size >= DEFAULT_FONT else 8)
    if ORIENTATIONS[orientation] % 180:
        geometry = PageGeometry((480, 800), 30, 25, 70, 86, line_height, 753, 764)
    else:
        geometry = replace(PageGeometry(), line_height=line_height)
    fonts = reading_fonts(font_file, font_size)
    pages, starts, lines = [], [], []
    for anchor, line in wrapped_lines(book.text, fonts[0], geometry.text_width):
        if line is None or len(lines) == geometry.lines_per_page:
            if lines:
                pages.append(lines)
            lines = []
        if line is None or (not line and not lines):
            continue
        if not lines:
            starts.append(anchor)
        lines.append(line)
    if lines:
        pages.append(lines)
    if not pages:
        raise ValueError("书稿没有可显示的正文")
    return Layout(orientation, font_size, geometry, fonts, pages, starts)
