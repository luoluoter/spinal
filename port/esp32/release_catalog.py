"""Sign and verify ESP32 release catalogs independently of device OTA authorization."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile

FORMAT = "spinal-esp32-release-catalog-v1"
MAX_CATALOG = 128 * 1024
MAX_SIGNATURE = 512


def read_limited(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("固件发布文件超出大小限制")
    return data


def read_catalog(data):
    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("固件目录包含重复字段")
        return fields

    catalog = json.loads(data, object_pairs_hook=unique_fields)
    if (not isinstance(catalog, dict) or set(catalog) != {"format", "releases"}
            or catalog["format"] != FORMAT or not isinstance(catalog["releases"], list)
            or not catalog["releases"]):
        raise ValueError("固件发布目录格式无效")
    seen = set()
    for release in catalog["releases"]:
        if not isinstance(release, dict) or set(release) != {"board", "layout", "version", "image", "sha256"}:
            raise ValueError("固件发布项格式无效")
        board, layout, version, image, digest = (release[key] for key in
                                                ("board", "layout", "version", "image", "sha256"))
        if (not isinstance(board, str) or not re.fullmatch(r"[a-z0-9-]{1,40}", board)
                or not isinstance(layout, list) or len(layout) != 4
                or any(type(value) is not int or not 0 < value <= 0xffffffff for value in layout)
                or not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}", version)
                or not isinstance(image, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*[.]bin", image)
                or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError("固件发布项字段无效")
        key = board, tuple(layout)
        if key in seen:
            raise ValueError("同板型和分区布局重复发布")
        seen.add(key)
    return catalog["releases"]


def verify_catalog(manifest, signature, public_key):
    return verify_catalog_bytes(read_limited(manifest, MAX_CATALOG),
                                read_limited(signature, MAX_SIGNATURE), public_key)


def verify_catalog_bytes(payload, signature_bytes, public_key):
    if not verify_signature(payload, signature_bytes, public_key):
        raise ValueError("固件发布目录签名验证失败")
    return read_catalog(payload)


def verify_signature(payload, signature_bytes, public_key):
    with NamedTemporaryFile() as staged:
        staged.write(signature_bytes)
        staged.flush()
        result = subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", str(public_key), "-signature", staged.name],
            input=payload, capture_output=True, timeout=5,
        )
    return result.returncode == 0


def sign_catalog(manifest, private_key, signature):
    payload = read_limited(manifest, MAX_CATALOG)
    for release in read_catalog(payload):
        image_path = manifest.parent / release["image"]
        if image_path.is_symlink():
            raise ValueError("发布镜像须为目录中的实际文件")
        size = min(release["layout"][1], release["layout"][3])
        image = read_limited(image_path, size)
        if not image or hashlib.sha256(image).hexdigest() != release["sha256"]:
            raise ValueError("发布镜像摘要不匹配")
    result = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private_key)],
                            input=payload, capture_output=True, check=True, timeout=5)
    if len(result.stdout) > MAX_SIGNATURE:
        raise ValueError("固件发布签名超出大小限制")
    with signature.open("xb") as output:
        output.write(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("signature", type=Path)
    keys = parser.add_mutually_exclusive_group(required=True)
    keys.add_argument("--sign-with", type=Path)
    keys.add_argument("--verify-with", type=Path)
    args = parser.parse_args()
    try:
        if args.sign_with:
            sign_catalog(args.manifest, args.sign_with, args.signature)
        else:
            verify_catalog(args.manifest, args.signature, args.verify_with)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
