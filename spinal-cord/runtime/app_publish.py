"""Offline signing for App releases and device-owner grants."""
import argparse
import base64
import hashlib
import json
import os
import stat
from pathlib import Path
import re
import struct
import subprocess
from tempfile import TemporaryDirectory

from app_library import AppLibrary, DOMAIN, SHARE_FIELDS, SHARE_FORMAT, SUPPORTED
from app_library import publisher_der, publisher_fingerprint, share_message, trust_fields, trust_message, once_message
from app_library import MAX_APP_PACKAGE, MAX_INDEX_ITEMS, index_message


def encode(value):
    return base64.b64encode(value).decode("ascii")


def personal_key(directory):
    """One private signing identity per local profile. Never overwrite an existing key."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = directory / "app-owner.pem"
    if not key.exists():
        with TemporaryDirectory(dir=directory) as scratch:
            candidate = Path(scratch) / "owner.pem"
            subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey",
                            "-noout", "-out", str(candidate)], capture_output=True, check=True)
            candidate.chmod(0o600)
            try:
                os.link(candidate, key)
            except FileExistsError:
                pass
    info = key.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
        raise ValueError("个人签名密钥必须由当前用户独占")
    return key


def sign(key, message):
    return subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)],
                          input=message, capture_output=True, check=True).stdout


def publish(args):
    elf = args.elf.read_bytes()
    metadata = {field: getattr(args, field) for field in SHARE_FIELDS}
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", args.id):
        raise ValueError("发布 ID 格式无效")
    if any(not 0 < len(metadata[field]) <= 180 for field in SHARE_FIELDS if field != "release"):
        raise ValueError("发布元数据长度无效")
    app_id = SUPPORTED[args.kind].get(args.app)
    if app_id is None or not 0 < args.release <= 0xffffffff:
        raise ValueError("发布目标或序号无效")
    publisher = encode(subprocess.run(["openssl", "pkey", "-in", str(args.key), "-pubout", "-outform", "DER"],
                                      capture_output=True, check=True).stdout)
    publisher_der(publisher)
    header = struct.pack("<II", len(elf), args.release) + hashlib.sha256(elf).digest()
    manifest = header + sign(args.key, DOMAIN + bytes([app_id]) + header)
    AppLibrary(Path("."))._validate_elf({**metadata, "publisher": publisher}, elf, manifest)
    return {"format": SHARE_FORMAT, "id": args.id, "metadata": metadata, "publisher": publisher,
            "elf": encode(elf), "manifest": encode(manifest),
            "signature": encode(sign(args.key, share_message(args.id, metadata, elf, manifest)))}


def authorize(args):
    request = json.loads(args.request.read_text())
    if (request["format"] != "spinal-app-trust-request-v1" or
            not re.fullmatch(r"[0-9a-f]{12}", request["hardware_id"])):
        raise ValueError("授权请求格式无效")
    action = request["action"]
    if action in ("unbind", "once"):
        public = subprocess.check_output(["openssl", "pkey", "-in", str(args.key), "-pubout", "-outform", "DER"])
        if publisher_fingerprint(encode(public)) != request["publisher_fingerprint"]:
            raise ValueError("当前签发身份与设备主人不匹配")
    if action == "once":
        bundle = request["bundle"]
        if bundle.get("format") != SHARE_FORMAT or not bundle.get("publisher"):
            raise ValueError("需要已签名的分享包")
        with TemporaryDirectory() as scratch:
            AppLibrary(Path(scratch)).import_bundle(bundle)
        message = once_message(request)
        print("仅安装这一次", json.dumps(bundle["metadata"], sort_keys=True))
        print("签发人", publisher_fingerprint(bundle["publisher"]))
    else:
        message = trust_message(request, trust_fields(request))
        if action in ("grant", "bind"):
            print("滴血认主" if action == "bind" else "授权发布者", publisher_fingerprint(request["publisher"]))
        else:
            print("抹除血契" if action == "unbind" else "撤销第三方发布者")
    print("器官", request["organ_id"], "硬件 ID", request["hardware_id"])
    print("当前发布者", request["publisher_fingerprint"] or "无")
    if input("确认后输入器官硬件 ID ").strip() != request["hardware_id"]:
        raise ValueError("未确认器官")
    return {"challenge": request, "signature": encode(sign(args.key, message))}


def profile_permit(config, challenge):
    """Sign only the reviewed device/action. No user-supplied key paths or raw signing RPC."""
    action = challenge["action"]
    if action not in ("bind", "unbind", "once"):
        raise ValueError("只支持认主、抹除血契及单次安装")
    try:
        identity = json.loads(config.read_text())[challenge["hardware_id"]]
        profile = Path(identity["profile"])
        if not profile.is_absolute() or not (profile / "app-owner.pem").is_file():
            raise ValueError
        owner = personal_key(profile)
        key = Path(identity["admin_key"]) if action == "bind" else owner
        info = key.lstat()
        if (not key.is_absolute() or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077
                or info.st_uid != os.getuid()):
            raise ValueError
        public = subprocess.check_output(["openssl", "pkey", "-in", str(owner), "-pubout", "-outform", "DER"],
                                         stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=5)
        expected = (publisher_fingerprint(challenge["publisher"]) if action == "bind"
                    else challenge["publisher_fingerprint"])
        if publisher_fingerprint(encode(public)) != expected:
            raise ValueError
        message = once_message(challenge) if action == "once" else trust_message(challenge, trust_fields(challenge))
        return {"challenge": challenge, "signature": encode(sign(key, message))}
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError):
        raise ValueError("请检查此设备登记的签发身份与密钥权限") from None


def publish_index(args):
    if len(args.packages) > MAX_INDEX_ITEMS:
        raise ValueError("App 发布目录项目过多")
    publisher = encode(subprocess.run(["openssl", "pkey", "-in", str(args.key), "-pubout", "-outform", "DER"],
                                      capture_output=True, check=True).stdout)
    items = {}
    with TemporaryDirectory() as scratch:
        library = AppLibrary(Path(scratch))
        for path in args.packages:
            with path.open("rb") as stream:
                data = stream.read(MAX_APP_PACKAGE + 1)
            if len(data) > MAX_APP_PACKAGE:
                raise ValueError("App 包超出大小限制")
            bundle = json.loads(data)
            if not isinstance(bundle, dict) or bundle.get("publisher") != publisher:
                raise ValueError("App 包使用了不同的发布者")
            item_id = library.import_bundle(bundle)["id"]
            if item_id in items or path.name != item_id + ".spinalapp":
                raise ValueError("App 包重复或文件名与发布 ID 不符")
            if any(not value.isprintable() for value in bundle["metadata"].values() if isinstance(value, str)):
                raise ValueError("App 发布文本不可显示")
            items[item_id] = {"id": item_id, **bundle["metadata"]}
            if getattr(args, "pin_digests", False):
                items[item_id]["package_sha256"] = hashlib.sha256(data).hexdigest()
    message = index_message(publisher, [items[key] for key in sorted(items)])
    return {**json.loads(message), "signature": encode(sign(args.key, message))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    release = commands.add_parser("publish")
    release.add_argument("--elf", type=Path, required=True)
    release.add_argument("--kind", choices=SUPPORTED, required=True)
    release.add_argument("--release", type=int, required=True)
    for field in ("id", "app", "firmware", "name", "description"):
        release.add_argument("--" + field, required=True)
    permit = commands.add_parser("authorize")
    permit.add_argument("--request", type=Path, required=True)
    index = commands.add_parser("index")
    index.add_argument("packages", type=Path, nargs="+")
    index.add_argument("--pin-digests", action="store_true", help="Include signed package digests for current runtimes")
    for command in (release, permit, index):
        if command is release:
            identity = command.add_mutually_exclusive_group(required=True)
            identity.add_argument("--key", type=Path)
            identity.add_argument("--personal", type=Path, metavar="PROFILE_DIR",
                                  help="Create or reuse this private profile's app signing key")
        else:
            command.add_argument("--key", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if getattr(args, "personal", None):
            args.key = personal_key(args.personal)
        action = {"publish": publish, "authorize": authorize, "index": publish_index}
        result = action[args.operation](args)
        with args.out.open("x", encoding="utf-8") as output:
            json.dump(result, output, ensure_ascii=False, separators=(",", ":"))
        if getattr(args, "personal", None):
            print("认主核对码", publisher_fingerprint(result["publisher"])[:8].upper())
    except (ValueError, OSError, struct.error, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
