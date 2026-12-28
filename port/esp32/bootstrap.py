"""Package and verify signed Spinal first-install images for XIAO ESP32-S3."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from release_catalog import MAX_CATALOG, MAX_SIGNATURE, read_limited, verify_signature

FORMAT = "spinal-xiao-first-install-v1"
FLASH_MB = {"cam": 8, "lcd147": 16, "ee05": 16, "hand": 16}
OFFSETS = {"bootloader": 0, "partition-table": 0x8000, "otadata": 0xf000, "app": 0x20000}
PARTITION = struct.Struct("<HBBII16sI")


def check_images(board, images):
    """Validate the four supported build regions before signing or planning."""
    table = images["partition-table"]
    if len(table) != 0xc00:
        raise ValueError("Invalid partition table length")
    partitions = {}
    for pos in range(0, len(table), PARTITION.size):
        magic, kind, subtype, offset, size, label, _ = PARTITION.unpack_from(table, pos)
        if magic == 0xebeb:
            expected = b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(table[:pos]).digest()
            if table[pos:pos + 32] != expected or any(byte != 0xff for byte in table[pos + 32:]):
                raise ValueError("Invalid partition table checksum or padding")
            break
        if (magic != 0x50aa or not size or offset < 0x9000
                or offset % 4096 or size % 4096 or offset + size > FLASH_MB[board] << 20
                or any(offset < end and start < offset + size
                       for start, end, _, _ in partitions.values())):
            raise ValueError("Invalid or overlapping flash partition")
        name = label.rstrip(b"\0")
        if name in partitions:
            raise ValueError("Duplicate flash partition")
        partitions[name] = (offset, offset + size, kind, subtype)
    else:
        raise ValueError("Missing partition table checksum")

    for role, label, kind in (("otadata", b"otadata", 1), ("app", b"factory", 0)):
        start, end, actual_kind, subtype = partitions.get(label, (0, 0, None, None))
        size = len(images[role])
        if start != OFFSETS[role] or (actual_kind, subtype) != (kind, 0) or not 0 < size <= end - start:
            raise ValueError(f"{role} does not fit its expected partition")
    if images["otadata"] != b"\xff" * 8192:
        raise ValueError("Initial OTA data must select the factory image")
    for role in ("bootloader", "app"):
        image = images[role]
        if len(image) < 24 or image[0] != 0xe9 or image[12:14] != b"\x09\0":
            raise ValueError(f"{role} is not an ESP32-S3 image")
    app = images["app"]
    expected_project = f"body_xiao_s3_{board}".encode()
    if (len(app) < 112 or app[32:36] != b"\x32\x54\xcd\xab"
            or app[80:112].split(b"\0", 1)[0] != expected_project):
        raise ValueError("Embedded application project does not match the selected board")
    if len(images["bootloader"]) > OFFSETS["partition-table"]:
        raise ValueError("Bootloader overlaps the partition table")


def read_build(board, flasher_args):
    build = json.loads(read_limited(flasher_args, MAX_CATALOG))
    settings = {"flash_mode": "dio", "flash_freq": "80m", "flash_size": f"{FLASH_MB[board]}MB"}
    if build["extra_esptool_args"]["chip"] != "esp32s3" or build["flash_settings"] != settings:
        raise ValueError("Build settings do not match the selected board")
    if Path(build["app"]["file"]).name != f"body_xiao_s3_{board}.bin":
        raise ValueError("Build application does not match the selected board")
    directory = flasher_args.resolve().parent
    images = {}
    expected_files = {}
    for role, offset in OFFSETS.items():
        entry = build[role]
        path = (directory / entry["file"]).resolve()
        if (int(entry["offset"], 0) != offset or entry["encrypted"] != "false"
                or not path.is_relative_to(directory)):
            raise ValueError(f"Unexpected build location for {role}")
        images[role] = read_limited(path, FLASH_MB[board] << 20)
        expected_files[entry["offset"]] = entry["file"]
    if build["flash_files"] != expected_files:
        raise ValueError("Unexpected image in the build flash plan")
    check_images(board, images)
    return images


def describe(board, images):
    return {
        "format": FORMAT,
        "board": board,
        "chip": "esp32s3",
        "flash_mb": FLASH_MB[board],
        "flash_mode": "dio",
        "flash_freq": "80m",
        "images": {
            role: {
                "file": f"{role}.bin",
                "offset": offset,
                "bytes": len(images[role]),
                "sha256": hashlib.sha256(images[role]).hexdigest(),
            }
            for role, offset in OFFSETS.items()
        },
    }


def publish(board, flasher_args, destination, key):
    images = read_build(board, flasher_args)
    payload = json.dumps(describe(board, images), indent=2).encode() + b"\n"
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)],
                               input=payload, capture_output=True, check=True, timeout=5).stdout
    if not 0 < len(signature) <= MAX_SIGNATURE:
        raise ValueError("Invalid signature size")
    write_package(destination, payload, signature, images)


def write_package(destination, payload, signature, images):
    with TemporaryDirectory(dir=destination.parent) as temp:
        staged = Path(temp) / "release"
        staged.mkdir()
        for role, image in images.items():
            (staged / f"{role}.bin").write_bytes(image)
        (staged / "manifest.json").write_bytes(payload)
        (staged / "manifest.sig").write_bytes(signature)
        destination.mkdir()
        try:
            staged.replace(destination)
        except OSError:
            destination.rmdir()
            raise


def verify_manifest(board, payload, signature, key):
    if not verify_signature(payload, signature, key):
        raise ValueError("First-install signature verification failed")
    manifest = json.loads(payload)
    if not isinstance(manifest, dict) or manifest.get("board") != board:
        raise ValueError("First-install package is for a different board")
    expected = describe(board, dict.fromkeys(OFFSETS, b""))
    entries = manifest.get("images")
    if ({k: v for k, v in manifest.items() if k != "images"}
            != {k: v for k, v in expected.items() if k != "images"}
            or not isinstance(entries, dict) or entries.keys() != OFFSETS.keys()):
        raise ValueError("Invalid first-install manifest")
    limits = {"bootloader": 0x8000, "partition-table": 0xc00, "otadata": 8192,
              "app": (FLASH_MB[board] << 20) - OFFSETS["app"]}
    for role, entry in entries.items():
        if (not isinstance(entry, dict) or entry.keys() != expected["images"][role].keys()
                or entry["file"] != f"{role}.bin" or type(entry["offset"]) is not int
                or entry["offset"] != OFFSETS[role] or type(entry["bytes"]) is not int
                or not 0 < entry["bytes"] <= limits[role] or not isinstance(entry["sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
            raise ValueError(f"Invalid first-install entry: {role}")
    return manifest


def read_verified_images(board, manifest, read):
    images = {role: read(entry["file"], entry["bytes"]) for role, entry in manifest["images"].items()}
    if manifest != describe(board, images):
        raise ValueError("First-install manifest and images disagree")
    check_images(board, images)
    return images


def load_package(board, directory, key):
    def read(name, limit):
        path = directory / name
        if path.is_symlink():
            raise ValueError("Expected a regular package file")
        return read_limited(path, limit)

    manifest = verify_manifest(board, read("manifest.json", MAX_CATALOG),
                               read("manifest.sig", MAX_SIGNATURE), key)
    return manifest, read_verified_images(board, manifest, read)


def plan(board, directory, key):
    manifest, _ = load_package(board, directory, key)
    return manifest


def install_blank(esptool, board, port, images, confirm):
    """Inspect and write through one bootloader connection."""
    with esptool.detect_chip(str(port), connect_mode="no-reset", connect_attempts=2) as device:
        if device.CHIP_NAME != "ESP32-S3":
            raise ValueError("The connected device is not an ESP32-S3")
        if (device.secure_download_mode or device.get_secure_boot_enabled()
                or device.get_flash_encryption_enabled()):
            raise ValueError("Protected device: use its supported maintenance process")
        flash = esptool.run_stub(device)
        esptool.attach_flash(flash)
        if esptool.detect_flash_size(flash) != f"{FLASH_MB[board]}MB":
            raise ValueError("Flash capacity does not match the selected board")
        size = FLASH_MB[board] << 20
        contents = esptool.read_flash(flash, 0, size)
        if contents != b"\xff" * size:
            raise ValueError("Flash is not fully blank or could not be read completely")
        if not confirm():
            raise ValueError("Board confirmation cancelled")
        regions = sorted((offset, images[role]) for role, offset in OFFSETS.items())
        esptool.write_flash(flash, regions)
        esptool.verify_flash(flash, regions)


def flash_package(board, directory, key, port, confirm=None, expected_manifest_sha256=None):
    if confirm is None and not sys.stdin.isatty():
        raise ValueError("First installation requires interactive confirmation")
    port = port.resolve()
    if not port.is_relative_to("/dev") or not stat.S_ISCHR(port.stat().st_mode):
        raise ValueError("Choose a local serial device under /dev")
    manifest, images = load_package(board, directory, key)
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    if expected_manifest_sha256 is not None and digest != expected_manifest_sha256:
        raise ValueError("The verified package changed after confirmation")
    try:
        import esptool
    except ImportError as error:
        raise ValueError("Install esptool 5.6 in the maintenance Python environment") from error
    if not esptool.__version__.startswith("5.6."):
        raise ValueError("This writer requires esptool 5.6.x")

    def confirm_in_terminal():
        print(f"Verified empty flash at {port}. Check the physical label on the board.")
        return input(f"Type {board} to install: ").strip() == board

    try:
        install_blank(esptool, board, port, images, confirm or confirm_in_terminal)
    except (esptool.FatalError, EOFError) as error:
        raise ValueError(str(error)) from error
    print("Flash contents verified. Reset the board to boot, then scan for its organs.")


def stage(board, read, destination, key):
    """Download authenticated images before making a new local package visible."""
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Choose a new first-install package directory")
    payload = read("manifest.json", MAX_CATALOG)
    signature = read("manifest.sig", MAX_SIGNATURE)
    manifest = verify_manifest(board, payload, signature, key)
    images = read_verified_images(board, manifest, read)
    write_package(destination, payload, signature, images)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    package = commands.add_parser("publish")
    inspect = commands.add_parser("plan")
    download = commands.add_parser("stage")
    flash = commands.add_parser("flash-blank")
    for command in (package, inspect, download, flash):
        command.add_argument("board", choices=FLASH_MB)
    package.add_argument("flasher_args", type=Path)
    package.add_argument("directory", type=Path)
    package.add_argument("--sign-with", required=True, type=Path)
    inspect.add_argument("directory", type=Path)
    inspect.add_argument("--verify-with", required=True, type=Path)
    download.add_argument("directory", type=Path)
    download.add_argument("--verify-with", required=True, type=Path)
    download.add_argument("--from-https", required=True)
    flash.add_argument("directory", type=Path)
    flash.add_argument("--verify-with", required=True, type=Path)
    flash.add_argument("--port", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == "publish":
            publish(args.board, args.flasher_args, args.directory, args.sign_with)
        elif args.command == "flash-blank":
            flash_package(args.board, args.directory, args.verify_with, args.port)
        elif args.command == "stage":
            from body.release_source import HTTPSReleaseSource
            source = HTTPSReleaseSource(args.from_https)
            print(json.dumps(stage(args.board, source.read, args.directory, args.verify_with), indent=2))
        else:
            print(json.dumps(plan(args.board, args.directory, args.verify_with), indent=2))
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
