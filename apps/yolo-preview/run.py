#!/usr/bin/env python3
"""Optional YOLO transform for the XIAO Cam → LCD147 live JPEG relay."""
import argparse
import json
from pathlib import Path
import runpy
import time

from http.client import HTTPConnection, HTTPException


class DetectorClient:
    def __init__(self, port, mode_file, stats_file):
        self.port = port
        self.mode_file = mode_file
        self.stats_file = stats_file
        self.count = 0
        self.last_report = 0

    def __call__(self, jpeg):
        if self.mode_file.read_text().strip() != "detect":
            return jpeg
        generation = self.mode_file.stat().st_ino
        connection = HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            connection.request("POST", "/detect", jpeg, {"Content-Type": "image/jpeg"})
            response = connection.getresponse()
            if response.status != 200:
                raise OSError(f"YOLO returned {response.status}")
            jpeg = response.read()
            boxes = int(response.getheader("X-Yolo-Objects"))
            elapsed_ms = float(response.getheader("X-Yolo-Milliseconds"))
        except (HTTPException, TypeError, ValueError) as error:
            raise OSError("Invalid YOLO response") from error
        finally:
            connection.close()
        if generation != self.mode_file.stat().st_ino:
            raise OSError("Preview mode changed during inference")
        self.count += 1
        now = time.monotonic()
        if now - self.last_report >= .75:
            temporary = self.stats_file.with_suffix(".tmp")
            temporary.write_text(json.dumps({"processed": self.count, "objects": boxes,
                                             "generation": generation, "observed_at": time.time(),
                                             "inference_ms": round(elapsed_ms, 1)}))
            temporary.replace(self.stats_file)
            self.last_report = now
        return jpeg


def main():
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--detector-port", type=int, default=8092)
    parser.add_argument("--mode-file", required=True, type=Path)
    parser.add_argument("--stats-file", required=True, type=Path)
    args, relay_args = parser.parse_known_args()
    detector = DetectorClient(args.detector_port, args.mode_file, args.stats_file)
    relay = Path(__file__).resolve().parents[1] / "camera-preview" / "usb-relay.py"
    runpy.run_path(str(relay))["main"](relay_args, frame_transform=detector)


if __name__ == "__main__":
    main()
