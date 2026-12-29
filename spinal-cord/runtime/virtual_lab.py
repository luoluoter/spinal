"""Stateless examples. No registry, capture hardware, account, file or deployment inputs."""
from functools import lru_cache
from hashlib import sha256
from importlib import import_module
from typing import Literal

from PIL import Image, ImageDraw, ImageFont
from starlette.responses import Response

from virtual_panel import SIZE, artwork, checked_png, frame

Scene = Literal["note", "agenda", "pet", "price"]
Steps = Literal[0, 1, 2]
BOARDS = {"ee05": (800, 480), "lcd147": SIZE}


def sample(scene, step):
    if type(step) is not int or step not in (0, 1, 2) or scene not in artwork("samples"):
        raise ValueError("Choose note, agenda, pet or price and a step from 0 to 2")
    # The last scan sees the same drink, which must not cause an alert.
    return artwork("samples")[scene][min(step, 1) if scene == "price" else step]


def camera_frame(subject, step):
    """A purpose-drawn camera fixture. Text and product identity are known, not OCR."""
    row = sample(subject, step)
    photo = Image.new("RGB", (480, 288), "#183941")
    d = ImageDraw.Draw(photo)
    for x in range(0, 530, 42):
        d.line((x, 0, x - 52, 287), fill="#21444b", width=2)
    d.ellipse((376, -86, 534, 74), fill="#346860")
    d.ellipse((-50, 192, 110, 352), fill="#35635e")
    if subject == "note":
        d.rounded_rectangle((76, 44, 420, 268), 6, fill="#10292f")
        d.rounded_rectangle((68, 34, 412, 258), 6, fill="#ffe8a9")
        d.rectangle((185, 20, 295, 49), fill="#ecb97f")
        for y in (123, 171, 219):
            d.line((96, y, 384, y), fill="#ccbc8a", width=2)
        d.text((240, 102), row["text"], font=ImageFont.load_default(33), anchor="mm", fill="#21313a")
        d.line((104, 190, 122, 205, 146, 178), fill="#2f8071", width=6)
    else:
        d.ellipse((142, 209, 345, 251), fill="#0b282e")
        d.polygon([(169, 62), (311, 62), (290, 224), (190, 224)],
                  fill="#a56542" if step else "#f5c68a")
        if step:
            d.line((238, 88, 276, 15), fill="#a5f6d0", width=9)
            for x, y in [(204, 85), (242, 97), (266, 76)]:
                d.rounded_rectangle((x, y, x + 22, y + 20), 5, fill="#fdf4d7")
        d.rounded_rectangle((158, 49, 322, 71), 8, fill="#fed9aa" if step else "#fff8e2")
        d.rounded_rectangle((112, 128, 368, 183), 8, fill="#f5eedc")
        d.text((240, 154), row["product"], font=ImageFont.load_default(26), anchor="mm", fill="#2e3338")
    return checked_png(photo)


def agenda_frame(step):
    image = Image.new("RGB", BOARDS["ee05"], "white")
    d = ImageDraw.Draw(image)
    d.text((46, 36), "TODAY    /    SAMPLE", font=ImageFont.load_default(36), fill="black")
    for index, row in enumerate(artwork("samples")["agenda"]):
        y = 114 + 110 * index
        ink = "white" if index == step else "black"
        d.rectangle((32, y, 768, y + 104), fill="black" if index == step else "white")
        for x, label in [(56, row["time"]), (260, row["text"])]:
            d.text((x, y + 52), label, font=ImageFont.load_default(50), fill=ink, anchor="lm")
    return checked_png(image)


@lru_cache(maxsize=16)
def scene_png(scene, step, channel):
    row = sample(scene, step)
    if channel == "camera" and scene in ("note", "price"):
        return camera_frame(scene, step)
    if channel == "display":
        if scene == "agenda":
            return agenda_frame(step)
        if scene == "pet":
            return frame(row["mood"])
        if scene == "price":
            render = import_module("apps.price-tag.render").render
            return checked_png(render(row["product"], row["price"], sample_font=True))
    raise ValueError("Unavailable virtual channel")


def drawing(board, rectangles):
    """The rectangle format used by the local drawing compiler, in native pixels."""
    size = BOARDS[board]
    image = Image.new("RGB", size, "white")
    pen = ImageDraw.Draw(image)
    for x, y, w, h, black in rectangles:
        if not (0 <= x < x + w <= size[0] and 0 <= y < y + h <= size[1]):
            raise ValueError(f"Rectangle outside {board} {size[0]} x {size[1]}")
        pen.rectangle((x, y, x + w - 1, y + h - 1), fill="black" if black else "white")
    return checked_png(image)


def mount_lab(app, read_only, port, match_price_list):
    from mcp.server.fastmcp.utilities.types import Image as MCPImage

    root = f"http://127.0.0.1:{port}/first-signal/"

    @read_only
    def virtual_camera(subject: Literal["note", "price"] = "note", step: Steps = 0) -> MCPImage:
        """See a synthetic desk note or drink as a PNG. No real camera. Choose sample 0, 1 or 2."""
        return MCPImage(data=scene_png(subject, step, "camera"), format="png")

    @read_only
    def virtual_sensor(step: Steps = 0) -> dict:
        """Sample a simulated tilt sensor. 0 is flat, 1 tilted right, 2 tilted left. No physical IMU."""
        return {"simulated": True, "step": step, "roll_degrees": sample("pet", step)["roll"]}

    @read_only
    def virtual_display(board: Literal["lcd147", "ee05"],
                        rectangles: list[tuple[int, int, int, int, bool]]) -> MCPImage:
        """Preview a custom monochrome app drawing on a white virtual screen. Each rectangle is
        [x, y, width, height, black]. LCD147 is 320x172, EE05 800x480. Returns PNG, never installs code.
        """
        return MCPImage(data=drawing(board, rectangles), format="png")

    @read_only
    def virtual_scene(scene: Scene, step: Steps = 0, lang: Literal["en", "zh"] = "en") -> dict:
        """Run a simulated note, agenda, pet or price example. Steps 0..2 replay fixed inputs.
        Returns a browser preview, input sample, result and PNG receipts. No real device, account or OCR.
        """
        row = sample(scene, step)
        result = {"simulated": True, "scene": scene, "step": step, "sample": row,
                  "url": f"{root}?scene={scene}&step={step}&lang={lang}", "images": {}}
        if scene == "price":
            previous = sample(scene, max(0, step - 1))
            prices = [{"product": r["product"], "price": r["price"]} for r in artwork("samples")["price"]]
            match = match_price_list(row["product"], previous["product"], prices)
            result.update(match=match, alert=match["status"] == "matched")
        elif scene == "pet":
            result["sensor"] = virtual_sensor(step)
        elif scene == "note":
            result["caption"] = row["zh" if lang == "zh" else "text"]
        channels = {"note": ("camera",), "price": ("camera", "display")}.get(scene, ("display",))
        for channel in channels:
            data = scene_png(scene, step, channel)
            result["images"][channel] = {
                "image_url": f"{root}scenes/{scene}/{step}/{channel}.png",
                "sha256": sha256(data).hexdigest(),
                "width": int.from_bytes(data[16:20], "big"), "height": int.from_bytes(data[20:24], "big"),
            }
        return {**result, "verified": True}

    async def preview(request):
        args = request.path_params
        try:
            data = scene_png(args["scene"], args["step"], args["channel"])
        except ValueError:
            return Response(status_code=404)
        return Response(data, media_type="image/png", headers={"Cache-Control": "no-store"})

    app.add_route("/first-signal/scenes/{scene}/{step:int}/{channel}.png", preview)
