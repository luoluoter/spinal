#!/usr/bin/env python3
"""Capture a XIAO JPEG, run local SDXL img2img, and display it on EE05."""

import argparse
import json
from pathlib import Path
import secrets
import sys
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from PIL import Image, ImageOps
from serial import Serial

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk" / "py"))
from body import Body
from body.ee05 import send_frame
from body.xiao_cam import capture_usb_jpeg

LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


def generate(server, photo, output, seed):
    # ComfyUI's LoadImage reads its input directory. Send the prepared photo
    # to the local instance through its upload API with a unique filename.
    with Image.open(photo) as source:
        source.load()
        ImageOps.fit(source.convert("RGB"), (960, 576), LANCZOS).save(
            photo.with_name("model-input.jpg"), quality=95
        )
    boundary = secrets.token_hex(16)
    name = f"body-manga-{boundary}.jpg"
    payload = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
        "Content-Type: image/jpeg\r\n\r\n"
    ).encode() + photo.with_name("model-input.jpg").read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    request = Request(server + "/upload/image", payload, {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    })
    with urlopen(request, timeout=30) as response:
        uploaded = json.load(response)["name"]

    workflow = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {
            "ckpt_name": "sd_xl_base_1.0.safetensors"}},
        "2": {"class_type": "LoadImage", "inputs": {"image": uploaded}},
        "3": {"class_type": "VAEEncode", "inputs": {"pixels": ["2", 0], "vae": ["1", 2]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {
            "clip": ["1", 1], "text": "black and white Japanese manga panel, crisp clean ink "
            "outlines, simplified anime illustration, white paper, large solid black shapes, "
            "high contrast, redraw the original scene and preserve its composition"}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {
            "clip": ["1", 1], "text": "color, photograph, blurry, muddy shading, lettering, watermark"}},
        "6": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0],
            "latent_image": ["3", 0], "seed": seed, "steps": 24, "cfg": 6,
            "sampler_name": "dpmpp_2m", "scheduler": "karras", "denoise": 0.66}},
        "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "SaveImage", "inputs": {
            "images": ["7", 0], "filename_prefix": "body-manga"}},
    }
    request = Request(server + "/prompt", json.dumps({"prompt": workflow}).encode(),
                      {"Content-Type": "application/json"})
    with urlopen(request, timeout=30) as response:
        job = json.load(response)["prompt_id"]
    print(f"ComfyUI job {job}", flush=True)
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        with urlopen(server + "/history/" + job, timeout=15) as response:
            result = json.load(response).get(job)
        if result:
            if result["status"]["status_str"] != "success":
                raise RuntimeError(f"ComfyUI job failed: {result['status']}")
            image = result["outputs"]["8"]["images"][0]
            with urlopen(server + "/view?" + urlencode(image), timeout=30) as response:
                output.write_bytes(response.read())
            return
        time.sleep(1)
    raise TimeoutError(f"ComfyUI job {job} did not finish")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", required=True, help="XIAO camera serial device")
    parser.add_argument("--paper", required=True, help="EE05 serial device or host:port")
    parser.add_argument("--comfy", default="http://127.0.0.1:8188")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", required=True, type=Path, help="New directory for this run")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    photo = args.output / "capture.jpg"
    output = args.output / "manga.png"
    photo.write_bytes(capture_usb_jpeg(args.camera))
    started = time.monotonic()
    generate(args.comfy.rstrip("/"), photo, output, args.seed)
    print(f"Image generated in {time.monotonic() - started:.1f}s", flush=True)
    with Image.open(output) as generated:
        gray = ImageOps.autocontrast(generated.convert("L"), cutoff=1)
        panel = ImageOps.fit(gray, (800, 480), LANCZOS).point(
            lambda value: 255 if value >= 145 else 0, mode="1"
        )
    panel.save(args.output / "paper.png")
    body = Body()
    try:
        device, _, width, height, codecs = body.open(args.paper)
        if (device, width, height) != ("xiaoee05", 800, 480) or not codecs & 2:
            raise RuntimeError(f"Expected RLE16-capable EE05, got {body.caps}")
        print(f"EE05 HELLO: {width}x{height}; sending one frame", flush=True)
        send_frame(body, panel)
        print("EE05 accepted frame; waiting for panel refresh", flush=True)
        if isinstance(body.sock, Serial):
            deadline = time.monotonic() + 12
            console = bytearray()
            while time.monotonic() < deadline:
                console.extend(body.sock.read(1024))
                if b"full refresh 800x480" in console:
                    print("EE05 firmware reported a full 800x480 refresh", flush=True)
                    break
            else:
                print("EE05 refresh confirmation unavailable on serial console", flush=True)
            (args.output / "ee05-serial.bin").write_bytes(console)
        else:
            time.sleep(12)
    finally:
        body.close()


if __name__ == "__main__":
    main()
