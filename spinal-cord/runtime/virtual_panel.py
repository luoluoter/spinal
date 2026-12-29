"""A stateless, local display for a first MCP call. Never register a fake device."""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from PIL import Image, ImageDraw
from starlette.responses import HTMLResponse, Response

PAGE = Path(__file__).resolve().parents[2] / "START.html"
SIZE = (320, 172)


@lru_cache(maxsize=2)
def artwork(name="pixels"):
    # The offline page and the installed MCP use the same fixtures.
    page = PAGE.read_text(encoding="utf-8")
    return json.loads(page.split(f'<script id="{name}" type="application/json">', 1)[1].split("</script>", 1)[0])


@lru_cache(maxsize=3)
def frame(mood):
    spec = artwork()
    if mood not in spec["faces"]:
        raise ValueError("Choose happy, love or sleep")
    panel = Image.new("RGB", SIZE, spec["colors"]["."])
    draw = ImageDraw.Draw(panel)
    for layer in (spec["base"], spec["faces"][mood]):
        for left, top, rows in layer:
            for j, row in enumerate(rows):
                for i, symbol in enumerate(row):
                    if symbol != " ":
                        x, y = (left + i) * 8, 2 + (top + j) * 8
                        draw.rectangle((x, y, x + 7, y + 7), fill=spec["colors"][symbol])
    return checked_png(panel)


def checked_png(panel):
    buf = BytesIO()
    panel.save(buf, "PNG")
    data = buf.getvalue()
    with Image.open(BytesIO(data)) as check:
        if check.size != panel.size or check.tobytes() != panel.tobytes():
            raise RuntimeError("Virtual screen readback mismatch")
    return data


def mount_demo(app, expose, port, enable_mcp):
    @expose(read_only=True)
    def first_signal(mood: str = "happy") -> dict:
        """Show happy, love or sleep on a virtual screen. Return a local preview URL. Never touches hardware."""
        png = frame(mood)
        root = f"http://127.0.0.1:{port}/first-signal/"
        return {"simulated": True, "verified": True, "width": SIZE[0], "height": SIZE[1],
                "mood": mood, "sha256": sha256(png).hexdigest(),
                "url": f"{root}?mood={mood}", "image_url": f"{root}{mood}.png"}

    async def demo_page(request):
        page = PAGE.read_text(encoding="utf-8")
        if enable_mcp:
            page = page.replace('data-mode="offline"', 'data-mode="mcp"', 1)
        return HTMLResponse(page, headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    async def demo_image(request):
        mood = request.path_params["mood"]
        if mood not in artwork()["faces"]:
            return Response(status_code=404)
        return Response(frame(mood), media_type="image/png", headers={"Cache-Control": "no-store"})

    app.add_route("/first-signal/", demo_page)
    app.add_route("/first-signal/{mood}.png", demo_image)
