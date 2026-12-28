#!/usr/bin/env python3
"""Sign and install one ELF in the LCD147 application slot."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "port" / "esp32"))
from ota_transport import open_board

APPS = {"spectrum": 1, "pointer": 3, "touch_trigger": 4, "camera_preview": 5}
DOMAIN = b"BODY-APP-HID-SLOT-V1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="LCD147 IP:port or exact USB serial device")
    parser.add_argument("app", choices=APPS)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--release", required=True, type=int, help="Increasing version across both app types")
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args()
    image = args.elf.read_bytes()
    if not 52 <= len(image) <= 8192 or not 0 < args.release <= 0xffffffff:
        parser.error("ELF size must be 52–8192 bytes and release must be a positive u32")
    app = APPS[args.app]
    header = struct.pack("<II", len(image), args.release) + hashlib.sha256(image).digest()
    signature = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(args.key)],
        input=DOMAIN + bytes([app]) + header, capture_output=True, check=True,
    ).stdout

    with open_board(args.target) as board:
        before = board.board_app("status", timeout=2)
        if not before:
            raise SystemExit("No board application status")
        result = board.install_board_app(image, before, app=app, manifest=header + signature)
        if not result or result.get("result") != "applied":
            raise SystemExit(f"Install failed: {result}")
        installed = [name for name in APPS if result.get(name + "_available")]
        if installed != [args.app]:
            raise SystemExit(f"Unexpected slot occupancy: {result}")
        if args.activate:
            result = board.board_app("activate", expected=result, app=app, timeout=5)
            if not result or result.get("result") != "applied" or result.get("active") != app:
                raise SystemExit(f"Activation failed: {result}")
    print(f"Installed {args.app} in the application slot, release {args.release}")


if __name__ == "__main__":
    main()
