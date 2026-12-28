"""Serve the Mac reader and send the selected page through Body MCP."""
import argparse
import base64
from contextlib import asynccontextmanager
from dataclasses import replace
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from PIL import Image
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
import uvicorn

from import_book import choose_font, render_page, result_value
from reader_layout import Book, DEFAULT_FONT, FONT_SIZES, ORIENTATIONS, lay_out


HERE = Path(__file__).resolve().parent
MAX_BOOK_BYTES = 32 * 1024 * 1024
PANEL_TRANSPOSE = {90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180,
                   270: Image.Transpose.ROTATE_270}
SAMPLE = """第一节　潮声

傍晚，潮水漫过石阶。灯塔下面有一家修表铺，每当有人把坏掉的表送来，店主就问他，想找回哪一段时间。

这天，一位背着湿邮包的旅人推开门。他没有带表，只从袋子里取出一张空白的明信片。
\f第二节　信号

旅人把卡片放在窗边。薄薄的纸吸了海雾，慢慢显出一行字。

「灯亮起来以后，请向北走。」

店主把雨衣递给他。灯塔刚好转过来，一道光照在铺子里没有指针的钟上。
\f第三节　清晨

北边是一片平坦的礁石，退潮后露出一条窄路。路的尽头泊着一艘小船。

旅人把明信片夹进船上的航海簿，坐下来等待日出。海风翻动纸页，最后停在一张干净的空白页上。"""


@asynccontextmanager
async def mcp_session(url):
    async with streamable_http_client(url) as (reader, writer, _):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            yield client


async def screens(client):
    devices = result_value(await client.call_tool("list_organs", {})).get("devices", [])
    return [
        {"id": device["identity"].removeprefix("organ:"),
         "name": device["name"], "transport": device.get("transport")}
        for device in devices
        if device.get("kind") == "ee05" and device.get("state") == "ready"
        and device["identity"].startswith("organ:")
    ]


def create_app(url, font_file, initial_book=None, orientation="landscape", font_size=DEFAULT_FONT):
    book = initial_book or Book.read("灯塔来信", SAMPLE.encode())
    layout = lay_out(book, font_file, orientation, font_size)
    view_page = 1
    display = None
    sending = False
    paginating = False

    @lru_cache(maxsize=2)
    def layout_for(orientation, font_size):
        return lay_out(book, font_file, orientation, font_size)

    def book_summary():
        return {
            "id": book.id, "title": book.title, "pages": len(layout.pages),
            "layout_id": layout.id, "orientation": layout.orientation, "font_size": layout.font_size,
            "rotation": layout.rotation,
        }

    def check_write(request):
        if request.headers.get("x-reader-request") != "1":
            raise HTTPException(403, "请从本机阅读界面操作")

    def check_page(page):
        if type(page) is not int or not 1 <= page <= len(layout.pages):
            raise HTTPException(404, "页码不存在")

    def page_image(page, *, device=False):
        check_page(page)
        image = render_page(book.title, layout.pages[page - 1], page, len(layout.pages), layout.fonts,
                            "在 Mac 阅读器翻页", layout.geometry)
        if device and layout.rotation:
            # Rotate pixels opposite to the user's physical turn.
            image = image.transpose(PANEL_TRANSPOSE[layout.rotation])
        data = BytesIO()
        image.save(data, "PNG")
        return data.getvalue()

    async def home(_):
        return FileResponse(HERE / "web" / "index.html")

    async def state(_):
        error = None
        try:
            async with mcp_session(url) as client:
                devices = await screens(client)
        except Exception:
            devices, error = [], "无法连接本机脊髓，仍可在 Mac 预览"
        return JSONResponse({"book": book_summary(), "page": view_page,
                             "screens": devices, "display": display, "error": error})

    async def preview(request):
        if request.path_params["book_id"] != book.id or request.query_params.get("layout", layout.id) != layout.id:
            raise HTTPException(409, "书或排版已切换，请刷新阅读器")
        return Response(page_image(request.path_params["page"]), media_type="image/png")

    async def upload(request):
        nonlocal book, layout, view_page, paginating
        check_write(request)
        if sending or paginating:
            raise HTTPException(409, "请等当前排版或刷新完成")
        title = Path(request.query_params.get("filename", "未命名.txt")).stem.strip()[:120] or "未命名"
        raw = bytearray()
        paginating = True
        try:
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MAX_BOOK_BYTES:
                    raise HTTPException(413, "TXT 文件最大为 32 MiB")
                raw.extend(chunk)
            new_book = await run_in_threadpool(Book.read, title, raw)
            new_layout = await run_in_threadpool(lay_out, new_book, font_file, layout.orientation, layout.font_size)
            book, layout, view_page = new_book, new_layout, 1
            layout_for.cache_clear()
        except ValueError as error:
            raise HTTPException(400, str(error))
        finally:
            paginating = False
        return JSONResponse(book_summary())

    async def reflow(request):
        nonlocal layout, view_page, paginating
        check_write(request)
        args = await read_args(request)
        if sending or paginating:
            raise HTTPException(409, "请等当前排版或刷新完成")
        if args.get("book_id") != book.id or args.get("layout_id") != layout.id:
            raise HTTPException(409, "书或排版已切换，请刷新阅读器")
        requested_orientation, requested_size = args.get("orientation"), args.get("font_size")
        if (type(requested_orientation) is not str or requested_orientation not in ORIENTATIONS
                or type(requested_size) is not int or requested_size not in FONT_SIZES):
            raise HTTPException(400, "请选择支持的字号和屏幕方向")
        page = args.get("page")
        check_page(page)
        anchor = args.get("anchor")
        if type(anchor) is not int or not 0 <= anchor < len(book.text):
            anchor = layout.starts[page - 1]
        paginating = True
        try:
            requested_axis = ORIENTATIONS[requested_orientation] % 180
            if requested_axis != layout.rotation % 180 or requested_size != layout.font_size:
                axis = "portrait" if requested_axis else "landscape"
                layout = await run_in_threadpool(layout_for, axis, requested_size)
            if layout.orientation != requested_orientation:
                layout = replace(layout, orientation=requested_orientation)
            view_page = layout.page_at(anchor)
        finally:
            paginating = False
        return JSONResponse({"book": book_summary(), "page": view_page, "anchor": anchor})

    async def read_args(request):
        try:
            args = await request.json()
        except ValueError:
            raise HTTPException(400, "请求数据无效")
        if not isinstance(args, dict):
            raise HTTPException(400, "请求数据无效")
        return args

    async def send(request):
        nonlocal sending, display, view_page
        check_write(request)
        args = await read_args(request)
        if args.get("book_id") != book.id or args.get("layout_id", layout.id) != layout.id:
            raise HTTPException(409, "书或排版已切换，请刷新阅读器")
        if sending or paginating:
            raise HTTPException(409, "请等当前排版或刷新完成")
        page, organ_id = args.get("page"), args.get("organ_id")
        mode = args.get("refresh_mode", "fast")
        if mode not in ("fast", "full"):
            raise HTTPException(400, "无效的刷新方式")
        if mode == "full" and (not display or any(
            args.get(key) != display[key] for key in ("book_id", "layout_id", "page", "organ_id")
        )):
            raise HTTPException(409, "请先把当前页同步到 EE05")
        image = page_image(page, device=True)
        sending = True
        try:
            async with mcp_session(url) as client:
                if organ_id not in {screen["id"] for screen in await screens(client)}:
                    raise HTTPException(409, "所选 EE05 当前不可用")
                if mode == "full":
                    current = result_value(await client.call_tool("ee05_status", {"organ_id": organ_id}))
                    if current.get("ticket") != display["ticket"] or current.get("refresh") != "complete":
                        raise HTTPException(409, "EE05 画面已变化，请先重新同步")
                arguments = {
                    "organ_id": organ_id, "image_base64": base64.b64encode(image).decode("ascii"),
                }
                tools = await client.list_tools()
                display_tool = next((tool for tool in tools.tools if tool.name == "ee05_display"), None)
                if display_tool and "refresh_mode" in display_tool.inputSchema.get("properties", {}):
                    arguments["refresh_mode"] = mode
                receipt = result_value(await client.call_tool("ee05_display", arguments))
                if receipt.get("refresh") != "complete" or not receipt.get("ticket"):
                    return JSONResponse({"error": receipt.get("error") or "EE05 未确认整屏刷新",
                                         "receipt": receipt}, status_code=502)
                view_page = page
                display = {"book_id": book.id, "layout_id": layout.id, "page": page,
                           "organ_id": organ_id, "ticket": receipt["ticket"]}
                return JSONResponse(display)
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(502, "脊髓未返回刷新回执，请在重试前查看墨水屏") from error
        finally:
            sending = False

    return Starlette(routes=[
        Route("/", home),
        Route("/api/state", state),
        Route("/api/page/{book_id}/{page:int}", preview),
        Route("/api/book", upload, methods=["POST"]),
        Route("/api/layout", reflow, methods=["POST"]),
        Route("/api/display", send, methods=["POST"]),
        Mount("/reader", StaticFiles(directory=HERE / "web")),
    ], middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])])


def main():
    default_mcp = "http://127.0.0.1:8767/mcp"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8792)
    parser.add_argument("--mcp-url", default=default_mcp)
    parser.add_argument("--font")
    parser.add_argument("--book", type=Path)
    parser.add_argument("--orientation", choices=ORIENTATIONS, default="landscape")
    parser.add_argument("--font-size", choices=FONT_SIZES, type=int, default=DEFAULT_FONT)
    args = parser.parse_args()
    try:
        initial_book = None
        if args.book:
            if args.book.stat().st_size > MAX_BOOK_BYTES:
                raise ValueError("TXT 文件最大为 32 MiB")
            initial_book = Book.read(args.book.stem, args.book.read_bytes())
        app = create_app(args.mcp_url, choose_font(args.font), initial_book, args.orientation, args.font_size)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
