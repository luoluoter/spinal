"""Read-only probe executed on the machine that owns the USB endpoints."""
import argparse
import binascii
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import secrets
import struct
import subprocess
import time

import serial

HELLO = re.compile(rb"bo\x01\x41\x12\x00\x01")
JPEG_HEADER = re.compile(rb"FRAME ([1-9][0-9]{2,6})\r?\n")
MODELS = {b"xiao147": "lcd147", b"xiaoee05": "ee05", b"sticky97": "sticky"}


def identify(buffer):
    for match in HELLO.finditer(buffer):
        frame = buffer[match.start():match.start() + 26]
        if len(frame) == 26 and binascii.crc_hqx(frame[:-2], 0xFFFF) == int.from_bytes(frame[-2:], "little"):
            kind = MODELS.get(bytes(frame[7:15]).rstrip(b"\0"))
            if kind:
                return kind
    for match in JPEG_HEADER.finditer(buffer):
        start = match.end()
        length = int(match[1])
        if length <= 2_000_000 and start + length <= len(buffer):
            if buffer[start:start + 2] == b"\xff\xd8" and buffer[start + length - 2:start + length] == b"\xff\xd9":
                return "xiao-cam"
    return None


def sticky_ack(port):
    challenge = b"\x3e" + secrets.token_bytes(16)
    request = b"bo\x01\x42" + struct.pack("<H", len(challenge)) + challenge
    port.write(request + struct.pack("<H", binascii.crc_hqx(request, 0xFFFF)))
    buffer = bytearray()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        buffer.extend(port.read(900))
        for match in re.finditer(rb"bo\x01\x43", buffer):
            frame = buffer[match.start():match.start() + 60]
            if len(frame) != 60 or frame[4:6] != b"\x34\x00" or frame[6:23] != challenge:
                continue
            if binascii.crc_hqx(frame[:-2], 0xFFFF) != int.from_bytes(frame[-2:], "little"):
                continue
            return {"acknowledged": True,
                    "firmware_version": bytes(frame[23:55]).split(b"\0", 1)[0].decode("ascii", "replace"),
                    "spinal_protocol_version": ".".join(map(str, frame[55:58]))}
    return {"acknowledged": False}


def detect(path):
    check = subprocess.run(["fuser", path], capture_output=True, timeout=2)
    if check.returncode == 0:
        return None
    try:
        with serial.Serial(port=None, baudrate=115200 if "USB_Single_Serial" in path else 2000000, timeout=0.2, exclusive=True) as port:
            port.port = path
            port.dtr = port.rts = False
            port.open()
            deadline = time.monotonic() + 6
            buffer = bytearray()
            while time.monotonic() < deadline:
                buffer.extend(port.read(8192))
                kind = identify(buffer)
                if kind:
                    return {"kind": kind, "receipt": sticky_ack(port)} if kind == "sticky" else kind
                del buffer[:-2_000_064]
    except OSError:
        pass
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--verify-address")
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--exclude", action="append", default=[])
    args = parser.parse_args()
    if args.verify_address:
        addresses = json.loads(subprocess.check_output(["ip", "-j", "-4", "address"], timeout=3))
        if any(info.get("local") == args.verify_address for interface in addresses
               for info in interface.get("addr_info", [])):
            print("SPINAL_HOST_IP " + args.verify_address)
    peer = os.environ.get("SSH_CONNECTION", "").split()
    if len(peer) == 4:
        print("SPINAL_PEER " + peer[2])
    paths = list(args.paths)
    excluded = {Path(path).resolve() for path in args.exclude}
    observed = {}
    if args.discover:
        selected = {Path(path).resolve() for path in paths}
        serial_dir = Path("/dev/serial/by-id")
        candidates = [*serial_dir.glob("usb-Espressif_USB_JTAG_serial_debug_unit_*"),
                      *serial_dir.glob("usb-1a86_USB_Single_Serial_*")]
        for port in sorted(serial_dir.glob("usb-1a86_USB_Dual_Serial_*")):
            if port.resolve().exists() and port.resolve() not in selected:
                observed[str(port)] = None
        for port in sorted(candidates):
            target = port.resolve()
            if not target.exists() or target in selected:
                continue
            selected.add(target)
            if target in excluded:
                observed[str(port)] = None
            else:
                paths.append(str(port))
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(paths)))) as pool:
        observed.update(zip(paths, pool.map(detect, paths)))
        print("SPINAL_USB " + json.dumps(observed))


if __name__ == "__main__":
    main()
