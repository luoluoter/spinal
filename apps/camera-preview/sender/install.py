#!/usr/bin/env python3
"""Install or control the signed XIAO Cam app over its registered USB port."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "port" / "esp32"))
from ota_transport import BodyError, FTYPE_CMD, FTYPE_EVENT, open_board

APP_ID = 16
COMMAND = 0x31
STATUS, ACTIVATE, RELEASE, BEGIN, APPEND, COMMIT, ABORT = range(1, 8)


def exchange(camera, operation, payload=b""):
    camera._send_frame(FTYPE_CMD, bytes((COMMAND, operation)) + payload)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        kind, reply = camera._recv_frame(max(0.01, deadline - time.monotonic()))
        if kind == FTYPE_EVENT and len(reply) == 9 and reply[:2] == bytes((COMMAND, operation)):
            if reply[2]:
                raise BodyError(f"Camera app operation {operation} rejected")
            return {"installed": reply[3], "active": reply[4], "release": int.from_bytes(reply[5:], "little")}
    raise BodyError(f"No camera app response for operation {operation}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="Exact XIAO Cam USB serial path")
    parser.add_argument("operation", choices=("status", "activate", "release", "install"))
    parser.add_argument("--elf", type=Path)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--release", type=int)
    args = parser.parse_args()
    if args.operation == "install":
        if not args.elf or not args.key or args.release is None:
            parser.error("install requires --elf, --key and --release")
        image = args.elf.read_bytes()
        if not 52 <= len(image) <= 8192 or not 0 < args.release <= 0xffffffff:
            parser.error("ELF must be 52–8192 bytes and release a positive u32")
        header = struct.pack("<II", len(image), args.release) + hashlib.sha256(image).digest()
        signature = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", str(args.key)],
            input=b"BODY-APP-HID-SLOT-V1" + bytes([APP_ID]) + header, capture_output=True, check=True,
        ).stdout
    with open_board(args.target, "xiao-cam") as camera:
        if args.operation != "install":
            result = exchange(camera, {"status": STATUS, "activate": ACTIVATE, "release": RELEASE}[args.operation])
        else:
            try:
                exchange(camera, BEGIN, header + signature)
                for offset in range(0, len(image), 1024):
                    exchange(camera, APPEND, image[offset:offset + 1024])
                result = exchange(camera, COMMIT)
            except (OSError, BodyError):
                try:
                    exchange(camera, ABORT)
                except (OSError, BodyError):
                    pass
                raise
        print(result)


if __name__ == "__main__":
    main()
