"""Read the Watcher camera through body MCP and interpret it with a configured model."""
import asyncio
import base64
import hashlib
from io import BytesIO
import json
import os
import time
from urllib.request import ProxyHandler, Request, build_opener

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP
from PIL import Image

server = FastMCP("Watcher Vision")
LOCAL_HTTP = build_opener(ProxyHandler({}))
SPINAL_MCP = os.environ.get("BODY_WATCHER_VISION_MCP", "http://127.0.0.1:8767/mcp")
CAMERA = os.environ.get("BODY_WATCHER_VISION_CAMERA", "sensecap-watcher")
MODEL = os.environ.get("BODY_WATCHER_VISION_MODEL", "llava-llama3:latest")
GENERATE = os.environ.get("BODY_WATCHER_VISION_GENERATE", "http://127.0.0.1:11435/api/generate")


async def capture():
    async with streamable_http_client(SPINAL_MCP) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("camera_snapshot", {
                "organ_id": CAMERA, "max_age_ms": 0,
            })
    for content in result.content:
        if content.type == "image" and not result.isError:
            return content.data
    raise RuntimeError("Watcher 没有返回新照片")


def describe(image, question):
    payload = {
        "model": MODEL,
        "prompt": ("请只依据这张图片，用简洁中文回答用户的问题。人物外观只描述可见穿着、动作和姿态。"
                   "如果没有看到人，明确说明。画面不清楚时说明局限，不猜测。\n用户问题：" + question),
        "images": [image],
        "stream": False,
        "keep_alive": 0,
        "options": {"num_ctx": 4096, "num_predict": 160, "temperature": 0.1},
    }
    request = Request(GENERATE, json.dumps(payload).encode(),
                      {"Content-Type": "application/json"})
    with LOCAL_HTTP.open(request, timeout=75) as response:
        result = json.load(response)
    text = result.get("response", "").strip()
    if not text:
        raise RuntimeError("视觉模型没有返回描述")
    return text


def inspect_frame(image, capture_seconds):
    raw = base64.b64decode(image, validate=True)
    with Image.open(BytesIO(raw)) as frame:
        width, height = frame.size
        histogram = frame.convert("L").histogram()
    dark_fraction = sum(histogram[:41]) / (width * height)
    return {
        "camera": CAMERA,
        "width": width,
        "height": height,
        "jpeg_bytes": len(raw),
        "jpeg_sha256": hashlib.sha256(raw).hexdigest(),
        "capture_seconds": round(capture_seconds, 2),
        "percent_pixels_luma_lte_40": round(dark_fraction * 100, 1),
    }, dark_fraction >= .97


@server.tool()
async def look(query: str = "描述镜头前的画面") -> dict:
    """拍一张 Watcher 的实时新图并用视觉模型回答。用户让你看桌面、描述自己的可见外观或询问眼前物体时调用。"""
    question = query.strip()
    if not 1 <= len(question) <= 500:
        raise ValueError("请输入 1 到 500 字的视觉问题")
    async with asyncio.timeout(105):
        started = time.monotonic()
        image = await capture()
        capture_seconds = time.monotonic() - started
        trace, too_dark = inspect_frame(image, capture_seconds)
        if too_dark:
            return {"status": "too_dark", "description": "已拍照，但画面过暗，看不清人物或物体细节。",
                    "vision_model_called": False, "capture": trace}
        started = time.monotonic()
        description = await asyncio.to_thread(describe, image, question)
        return {"status": "analyzed", "description": description,
                "vision_model_called": True, "vision_model": MODEL,
                "vision_seconds": round(time.monotonic() - started, 2), "capture": trace}


if __name__ == "__main__":
    server.run()
