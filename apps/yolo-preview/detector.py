#!/usr/bin/env python3
"""Local YOLO inference service."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
from pathlib import Path
import time

from PIL import Image, ImageDraw, ImageFont
from ultralytics import YOLO


ORGAN = {"organ_id": "yolo-detector", "name": "YOLO 对象检测",
         "capabilities": [{"id": "vision.detect@1"}]}


class Detector:
    def __init__(self, weights, device):
        self.model = YOLO(str(weights))
        self.device = device
        self.font = ImageFont.truetype("DejaVuSans.ttf", 11)
        self.model.predict(Image.new("RGB", (320, 172)), imgsz=320, device=device,
                           conf=.35, verbose=False)

    def objects(self, jpeg):
        with Image.open(BytesIO(jpeg)) as image:
            if image.format != "JPEG" or image.width * image.height > 4_194_304:
                raise ValueError("Expected JPEG up to 4 megapixels")
            width, height = image.size
            result = self.model.predict(image.convert("RGB"), imgsz=640, device=self.device,
                                        conf=.35, max_det=100, verbose=False)[0]
        detections = [{"label": result.names[int(label)], "confidence": round(confidence, 4),
                       "box": [round(value, 2) for value in (x1, y1, x2, y2)]}
                      for x1, y1, x2, y2, confidence, label in result.boxes.data.cpu().tolist()]
        return {"width": width, "height": height, "detections": detections}

    def annotate(self, jpeg):
        with Image.open(BytesIO(jpeg)) as image:
            canvas = image.convert("RGB")
        # Match the screen's crop, so the boxes and labels remain visible.
        top = (canvas.height - 172) // 2
        view = canvas.crop((0, top, 320, top + 172))
        t0 = time.monotonic()
        result = self.model.predict(view, imgsz=320, device=self.device,
                                    conf=.35, max_det=12, verbose=False)[0]
        elapsed_ms = (time.monotonic() - t0) * 1000
        draw = ImageDraw.Draw(view)
        for x1, y1, x2, y2, confidence, label in result.boxes.data.cpu().tolist():
            draw.rectangle((x1, y1, x2, y2), outline="#9eff59", width=2)
            text = f"{result.names[int(label)]} {confidence:.0%}"
            width = draw.textbbox((0, 0), text, font=self.font)[2] + 6
            x = min(int(x1), 320 - width)
            y = max(0, int(y1) - 14)
            draw.rectangle((x, y, x + width, y + 13), fill="#07200d")
            draw.text((x + 3, y), text, font=self.font, fill="white")
        draw.rectangle((3, 3, 68, 17), fill="#07200d")
        draw.text((7, 3), f"YOLO · {len(result.boxes)}", font=self.font, fill="#d9ffcd")
        canvas.paste(view, (0, top))
        output = BytesIO()
        canvas.save(output, format="JPEG", quality=78)
        return output.getvalue(), len(result.boxes), elapsed_ms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8092)
    parser.add_argument("--device", default="0")
    args = parser.parse_args()
    if not args.weights.is_file():
        parser.error("supply a local YOLO weights file")
    detector = Detector(args.weights, args.device)
    model_name = args.weights.stem

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(2)

        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path != "/health":
                self.send_error(404)
                return
            content = json.dumps(ORGAN).encode()
            self.respond(content, "application/json")
            self.wfile.write(content)

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if self.path not in ("/detect", "/objects") or not 0 < length <= 256 * 1024:
                    self.send_error(400)
                    return
                data = self.rfile.read(length)
                if self.path == "/objects":
                    content = json.dumps({"model": model_name, "output": detector.objects(data)}).encode()
                    self.respond(content, "application/json")
                    self.wfile.write(content)
                    return
                jpeg, count, elapsed = detector.annotate(data)
                self.respond(jpeg, "image/jpeg", count, elapsed)
                self.wfile.write(jpeg)
            except (ValueError, Image.DecompressionBombError):
                self.send_error(400)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                return
            except OSError:
                self.send_error(400)

        def respond(self, content, media_type, count=None, elapsed=None):
            self.send_response(200)
            self.send_header("Content-Type", media_type)
            self.send_header("Content-Length", str(len(content)))
            if count is not None:
                self.send_header("X-Yolo-Objects", str(count))
                self.send_header("X-Yolo-Milliseconds", f"{elapsed:.1f}")
            self.end_headers()

    with HTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"YOLO ready on localhost:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
