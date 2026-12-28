"""Paginate UTF-8 text and import it into the offline EE05 reader."""
import argparse
import asyncio
import base64
import json
from dataclasses import dataclass
from pathlib import Path
from zlib import crc32

from PIL import Image, ImageDraw, ImageFont

from body.client import EE05_READER_MAX_PAGES
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


SCREEN = (800, 480)
TEXT_WIDTH = 692
LINES_PER_PAGE = 9
BODY_SIZE = 27
SYSTEM_FONTS = (
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
)


def choose_font(path):
    if path:
        return path
    for candidate in SYSTEM_FONTS:
        if Path(candidate).is_file():
            return candidate
    raise ValueError("缺少中文字体，请通过 --font 指定字体")


def paginate(text, font, max_pages=EE05_READER_MAX_PAGES):
    pages = []
    for section in text.split("\f"):
        lines = []
        for paragraph in section.strip().splitlines():
            line = ""
            for char in paragraph.expandtabs(2):
                if line and font.getlength(line + char) > TEXT_WIDTH:
                    lines.append(line)
                    line = ""
                line += char
            lines.append(line)
        for start in range(0, len(lines), LINES_PER_PAGE):
            pages.append(lines[start:start + LINES_PER_PAGE])
            if max_pages is not None and len(pages) > max_pages:
                raise ValueError(f"每次最多导入 {max_pages} 页，请先拆分长文")
    if not pages:
        raise ValueError("书稿没有可显示的正文")
    return pages


@dataclass(frozen=True)
class PageGeometry:
    size: tuple = SCREEN
    margin: int = 54
    title_y: int = 25
    header_rule: int = 70
    body_y: int = 86
    line_height: int = 37
    footer_rule: int = 433
    footer_y: int = 444

    @property
    def text_width(self):
        return self.size[0] - 2 * self.margin

    @property
    def lines_per_page(self):
        return (self.footer_rule - self.body_y) // self.line_height


def reading_fonts(font_file, body_size=BODY_SIZE):
    return tuple(ImageFont.truetype(font_file, size) for size in (body_size, 28, 17))


def render_page(title, lines, number, total, fonts, controls, geometry=PageGeometry()):
    body, title_font, footer = fonts
    title = title.strip()
    if title_font.getlength(title) > geometry.text_width:
        while title and title_font.getlength(title + "…") > geometry.text_width:
            title = title[:-1]
        title += "…"
    image = Image.new("L", geometry.size, 255)
    draw = ImageDraw.Draw(image)
    left, right = geometry.margin, geometry.size[0] - geometry.margin
    draw.text((left, geometry.title_y), title, font=title_font, fill=0)
    draw.line((left, geometry.header_rule, right, geometry.header_rule), fill=0, width=2)
    for index, line in enumerate(lines):
        draw.text((left, geometry.body_y + index * geometry.line_height), line, font=body, fill=0)
    draw.line((left, geometry.footer_rule, right, geometry.footer_rule), fill=0, width=1)
    draw.text((left, geometry.footer_y), controls, font=footer, fill=0)
    draw.text((right, geometry.footer_y), f"{number} / {total}", font=footer, fill=0, anchor="rt")
    return image.point(lambda value: 255 if value >= 150 else 0, mode="1")


def render_pages(title, text, font_file):
    fonts = reading_fonts(font_file)
    pages = paginate(text, fonts[0])
    for number, lines in enumerate(pages, 1):
        yield render_page(title, lines, number, len(pages), fonts, "B1 上一页   B3 下一页   长按 B2 返回")


def result_value(result):
    if result.isError:
        raise RuntimeError(" ".join(item.text for item in result.content if item.type == "text"))
    return result.structuredContent or json.loads(result.content[0].text)


async def import_book(url, organ_id, images, show):
    bitmaps = [image.tobytes() for image in images]
    digest = 0
    for bitmap in bitmaps:
        digest = crc32(bitmap, digest)
    async with streamable_http_client(url) as (reader, writer, _):
        async with ClientSession(reader, writer) as client:
            await client.initialize()

            async def call(tool, **arguments):
                result = result_value(await client.call_tool(tool, {"organ_id": organ_id, **arguments}))
                if result.get("result") == "failed":
                    raise RuntimeError(result.get("error") or f"设备拒绝 {arguments.get('operation')}")
                return result

            state = await call("board_app", operation="list")
            if "reader" not in state.get("installed_apps", []):
                raise RuntimeError("请先安装电子书阅读器 ELF")
            if state["active"] == 36:
                await call("board_app", operation="stop", app="reader",
                           boot_id=state["boot_id"], generation=state["generation"])
            current = await call("ee05_reader", operation="status")
            if (current["pages"], current["book_crc32"]) != (len(bitmaps), digest):
                started = await call("ee05_reader", operation="begin", page=len(bitmaps), book_crc32=digest)
                token = started["token"]
                try:
                    for number, bitmap in enumerate(bitmaps, 1):
                        receipt = await call("ee05_reader", operation="page", page=number, token=token,
                                             bitmap_base64=base64.b64encode(bitmap).decode("ascii"))
                        if receipt.get("next_page") != number + 1:
                            raise RuntimeError(f"设备没有完整接收第 {number} 页")
                    stored = await call("ee05_reader", operation="commit", token=token)
                    if (stored["pages"], stored["book_crc32"]) != (len(bitmaps), digest):
                        raise RuntimeError("设备书稿校验失败")
                except (RuntimeError, OSError):
                    abort = await client.call_tool("ee05_reader", {
                        "organ_id": organ_id, "operation": "abort", "token": token,
                    })
                    if abort.isError:
                        print("上传已中断，旧书稿仍保留。")
                    raise

            if show:
                state = await call("board_app", operation="list")
                await call("board_app", operation="start", app="reader",
                           boot_id=state["boot_id"], generation=state["generation"])
                shown = await call("ee05_reader", operation="show", page=1)
                for _ in range(24):
                    status = await call("ee05_status")
                    if status.get("ticket") == shown["ticket"] and status.get("refresh") == "complete":
                        break
                    await asyncio.sleep(0.8)
                else:
                    raise RuntimeError("设备未确认首屏刷新")
    print(f"书稿已保存，共 {len(bitmaps)} 页，CRC32 {digest:08x}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text", type=Path)
    parser.add_argument("--title")
    parser.add_argument("--font")
    parser.add_argument("--preview", type=Path)
    parser.add_argument("--organ-id")
    parser.add_argument("--mcp-url", default="http://127.0.0.1:8767/mcp")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    if not (args.preview or args.organ_id):
        parser.error("请指定 --preview 或 --organ-id")
    try:
        images = list(render_pages(args.title or args.text.stem, args.text.read_text(encoding="utf-8-sig"),
                                   choose_font(args.font)))
        if args.preview:
            args.preview.mkdir(parents=True, exist_ok=True)
            for number, image in enumerate(images, 1):
                image.save(args.preview / f"{number:02d}.png")
        if args.organ_id:
            asyncio.run(import_book(args.mcp_url, args.organ_id, images, args.show))
    except (RuntimeError, ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
