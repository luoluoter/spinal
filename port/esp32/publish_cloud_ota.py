"""Publish one signed ESP32 cloud OTA transition to the deployment directory."""

import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile


PROJECTS = {
    "sensecap-watcher": b"body_sensecap_watcher",
    "lcd147": b"body_xiao_s3_lcd147",
    "xiao-cam": b"body_xiao_s3_cam",
    "ee05": b"body_xiao_s3_ee05",
}


def board_image(path, project):
    image = path.read_bytes()
    if (not 256 <= len(image) <= 0xc00000 or image[0] != 0xe9 or image[12:14] != b"\x09\x00"
            or image[23] != 1 or image[32:36] != b"\x32\x54\xcd\xab"
            or image[80:112].split(b"\0", 1)[0] != project
            or hashlib.sha256(image[:-32]).digest() != image[-32:]):
        raise ValueError(f"Invalid board image: {path}")
    return image


def publish(path, contents):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(contents)
            f.flush()
            os.fsync(f.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def publish_delta(output, base, target, manifest, key):
    import detools

    with tempfile.TemporaryDirectory() as directory:
        patch_path = Path(directory) / "patch"
        restored = Path(directory) / "restored"
        detools.create_patch_filenames(str(base), str(target), str(patch_path),
                                       compression="heatshrink", patch_type="sequential")
        patch = patch_path.read_bytes()
        image = target.read_bytes()
        if len(patch) * 5 > len(image) * 4:
            return
        detools.apply_patch_filenames(str(base), str(patch_path), str(restored))
        if restored.read_bytes() != image:
            raise ValueError("Delta did not reconstruct the published image")

    old = base.read_bytes()
    manifest_hash = hashlib.sha256(manifest).digest()
    patch_hash = hashlib.sha256(patch).digest()
    descriptor = (b"WDP1\x01" + manifest_hash + old[176:208] +
                  struct.pack("<I", len(old)) + hashlib.sha256(old).digest() +
                  struct.pack("<I", len(patch)) + patch_hash)
    signature = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(key)],
        input=b"BODY-FW-DELTA-V1" + descriptor, stdout=subprocess.PIPE, check=True,
    ).stdout
    (output / "patch").mkdir(parents=True, exist_ok=True)
    (output / "delta").mkdir(parents=True, exist_ok=True)
    publish(output / "patch" / (patch_hash.hex() + ".bin"), patch)
    publish(output / "delta" / (manifest_hash.hex() + ".bin"), descriptor + signature)
    print(f"Delta {len(patch)} bytes / full {len(image)} bytes")


def main(default_board=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", choices=PROJECTS, default=default_board, required=default_board is None)
    parser.add_argument("--mac", required=True)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--next", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--include-version", action="store_true", help="Publish WOT2 for manual update clients")
    parser.add_argument("--delta", action="store_true", help="Build a verified EE05 detools patch; requires detools")
    args = parser.parse_args()
    if args.delta and (args.board != "ee05" or not args.include_version):
        parser.error("Delta requires versioned EE05 OTA")
    mac = bytes.fromhex(args.mac.replace(":", ""))
    project = PROJECTS[args.board]
    old = board_image(args.current, project)[176:208]
    image = board_image(args.next, project)
    target = image[176:208]
    if len(mac) != 6 or old == target:
        parser.error("Expected a device MAC and two different firmware builds")
    hash_bytes = hashlib.sha256(image).digest()
    payload = b"WOT1" + mac + old + target + struct.pack("<I", len(image)) + hash_bytes
    if args.include_version:
        version = image[48:80].split(b"\0", 1)[0]
        if not version or any(not 32 <= char < 127 for char in version):
            parser.error("Expected a printable firmware version")
        payload = b"WOT2" + payload[4:] + version.ljust(32, b"\0")
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(args.key)],
                               input=payload, stdout=subprocess.PIPE, check=True).stdout
    images = args.output / "images"
    images.mkdir(parents=True, exist_ok=True)
    publish(images / (hash_bytes.hex() + ".bin"), image)
    manifest = payload + signature
    if args.delta:
        publish_delta(args.output, args.current, args.next, manifest, args.key)
    publish(args.output / "manifest.bin", manifest)
    print(f"Published {old.hex()} -> {target.hex()} ({hash_bytes.hex()})")


if __name__ == "__main__":
    main()
