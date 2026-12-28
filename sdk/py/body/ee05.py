"""High-level EE05 display, using the existing Body canvas protocol."""

import secrets
import time

from PIL import Image, ImageOps

from .client import BodyError


class EE05RefreshPending(BodyError):
    def __init__(self, ticket):
        self.ticket = ticket
        super().__init__(f"EE05 refresh ticket {ticket} did not reach a terminal state")

    def receipt(self):
        return {"refresh": "timeout", "ticket": self.ticket}


def send_frame(body, image, ticket=None, *, serial_window=False, fast=False):
    """Send a full mode-1 frame via USB-sized tiles and wait for the canvas ACK."""
    if image.mode != "1" or image.size != (800, 480):
        raise ValueError("EE05 requires an 800x480 mode-1 image")
    tile_rows = 4
    # Leave room in the 8 KiB USB RX ring for the probe and framing.
    frame_window = 8
    in_flight = 0
    body.begin_frame(*image.size)
    for y in range(0, image.height, tile_rows):
        for x in range(0, image.width, 400):
            # A tile can fall back to one raw frame per row. A fresh probe reply
            # confirms that the receiver parsed all earlier frames in order.
            if serial_window and in_flight + tile_rows > frame_window:
                if not body.probe_ack(timeout=2):
                    raise BodyError("EE05 did not acknowledge the USB send window")
                in_flight = 0
            tile = image.crop((x, y, x + 400, y + tile_rows))
            mono = tile.convert("L").tobytes()
            pixels = bytearray(len(mono) * 2)
            pixels[::2] = mono
            pixels[1::2] = mono
            seqs = body.canvas(x, y, tile.width, tile.height, pixels, codec=1, batch=True)
            in_flight += len(seqs)
        if not serial_window and not getattr(body.sock, "write_with_response", False):
            # Preserve the pacing on older boards and their other transports.
            time.sleep(0.025)
    if fast:
        body.end_frame(ticket, fast=True)
    else:
        body.end_frame(ticket)
    body.drain_rets([seqs[-1]], timeout=15)


def display_image(body, image_path, *, refresh_mode="full"):
    status = body.ee05_status()
    ticket = secrets.randbelow(0xffffffff) + 1
    while ticket == status["ticket"]:
        ticket = secrets.randbelow(0xffffffff) + 1
    with Image.open(image_path) as source:
        mono = ImageOps.contain(ImageOps.exif_transpose(source).convert("L"), (800, 480))
        frame = Image.new("L", (800, 480), 255)
        frame.paste(mono, ((800 - mono.width) // 2, (480 - mono.height) // 2))
        frame = frame.point(lambda level: 255 if level >= 128 else 0, mode="1")
    started = time.monotonic()
    firmware = status.get("firmware", 0)
    send_frame(body, frame, ticket,
               serial_window=status.get("nerve") == "serial" and firmware >= 4,
               fast=refresh_mode == "fast" and firmware >= 5)
    submitted = time.monotonic()
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        status = body.ee05_status()
        if status["ticket"] != ticket:
            raise BodyError("EE05 did not retain this refresh ticket")
        if status["refresh"] not in ("queued", "refreshing"):
            return {**status, "timing_ms": {
                "transfer": round((submitted - started) * 1000),
                "refresh_wait": round((time.monotonic() - submitted) * 1000),
            }}
        time.sleep(0.25)
    raise EE05RefreshPending(ticket)
