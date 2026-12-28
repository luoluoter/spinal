"""One private, profile-bound Pi drawing signer invoked through an App-owned pipe."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
from tempfile import NamedTemporaryFile
from uuid import UUID

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

# -IB does not put the script directory on sys.path. The build places this
# script beside app_publish.py, the checkout keeps it in tool/macos.
HERE = Path(__file__).resolve().parent
RUNTIME = HERE if (HERE / "app_publish.py").is_file() else HERE.parents[3] / "spinal-cord/runtime"
sys.path.insert(0, str(RUNTIME))
from app_library import DOMAIN, ELF_LIMITS, SHARE_FORMAT, SUPPORTED, publisher_fingerprint, share_message
from app_publish import encode
from user_profile import default_settings_path, pending_activation

BASE = {"op", "profile_id", "port", "hardware_id"}
SIGN = BASE | {"fingerprint", "app", "release", "firmware", "elf"}


class Rejected(Exception):
    """Only these fixed strings may be returned to Flutter."""


def _directory(path):
    if not path.is_absolute() or ".." in path.parts:
        raise Rejected("签名身份目录无效")
    # macOS exposes temporary folders via /var and /tmp system aliases.
    for component in (path, *path.parents):
        if component.is_symlink() and not (sys.platform == "darwin" and component in
                                          (Path("/var"), Path("/tmp"))):
            raise Rejected("签名身份目录不能使用链接")
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise Rejected("签名身份目录权限异常")
    return path


def _read(path, *, secret=False, limit=4096):
    # Validate the open descriptor, not a separate pre-open stat.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
        info = os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & (0o077 if secret else 0o022) or info.st_size > limit):
            raise Rejected("请核对本机签名身份和文件权限")
        data = file.read(limit + 1)
    if len(data) > limit:
        raise Rejected("读取签名身份失败")
    return data


def _key_location(request):
    settings = default_settings_path()
    root = _directory(settings.parent)
    meta = _directory(root / "hippocampus")
    identity = json.loads(_read(meta / "identity.json"))
    registration = json.loads(_read(meta / "mcp.json"))
    profile = request["profile_id"]
    port = request["port"]
    if (pending_activation(settings) or settings.is_symlink()
            or type(identity["version"]) is not int or identity["version"] != 1
            or identity["settings"] != settings.name
            or str(UUID(profile)) != profile or identity["profile_id"] != profile
            or registration["profile_id"] != profile or type(port) is not int
            or type(registration["port"]) is not int or not 1 <= port <= 65535
            or registration["port"] != port
            or registration["endpoint"] != f"http://127.0.0.1:{port}/mcp"):
        raise Rejected("机体已变化，请刷新脊髓连接")

    try:
        owners = json.loads(_read(root / "app-owners.json", limit=1024 * 1024))
    except FileNotFoundError:
        owners = {}
    if not isinstance(owners, dict):
        raise Rejected("本机认主登记无效")
    hardware = request["hardware_id"]
    if hardware in owners:
        # Match app_publish.profile_permit. Missing keys for enrolled devices
        # must never silently become new identities. Never read an admin key.
        profile = _directory(Path(owners[hardware]["profile"]))
        return profile / "app-owner.pem", False
    return meta / "app-owner.pem", request["op"] == "identity"


def _owner_key(path, may_create):
    if may_create and not os.path.lexists(path):
        key = ec.generate_private_key(ec.SECP256R1())
        with NamedTemporaryFile(dir=path.parent) as pending:
            pending.write(key.private_bytes(serialization.Encoding.PEM,
                                            serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption()))
            pending.flush()
            os.fsync(pending.fileno())
            try:
                os.link(pending.name, path)
            except FileExistsError:
                pass  # A concurrent first run won. Use its identity.
    try:
        key = serialization.load_pem_private_key(_read(path, secret=True), password=None)
    except FileNotFoundError:
        raise Rejected("找不到已登记的主人密钥，请恢复本机身份") from None
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise Rejected("签名身份需要 P-256 密钥")
    return key


def _drawing_elf(value):
    if not isinstance(value, str) or len(value) > 4 * ((ELF_LIMITS["ee05"] + 2) // 3):
        raise Rejected("画稿超出 EE05 应用容量")
    elf = base64.b64decode(value, validate=True)
    # lib/compiler/xtensa_elf.dart emits one aligned, executable, read-only
    # segment followed by a string table and three section headers.
    if not 84 < len(elf) <= ELF_LIMITS["ee05"] or elf[:7] != b"\x7fELF\x01\x01\x01":
        raise Rejected("画稿格式无效，请重新编译")
    header = struct.unpack_from("<HHIIIIIHHHHHH", elf, 16)
    table = len(elf) - 120
    segment = struct.unpack_from("<8I", elf, 52)
    size = segment[4]
    if (header != (3, 94, 1, 84, 52, table, 0x300, 52, 32, 1, 40, 3, 2)
            or segment != (1, 84, 84, 84, size, size, 5, 4)
            or not size or size % 4 or 84 + size + 20 != table):
        raise Rejected("画稿格式无效，请重新编译")
    return elf


def handle(request):
    if (not isinstance(request, dict) or request.get("op") not in ("identity", "sign")
            or set(request) != (BASE if request["op"] == "identity" else SIGN)
            or not re.fullmatch(r"[0-9a-f]{12}", request["hardware_id"])):
        raise Rejected("不支持的签名请求")
    key = _owner_key(*_key_location(request))
    public = encode(key.public_key().public_bytes(serialization.Encoding.DER,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo))
    fingerprint = publisher_fingerprint(public)
    if request["op"] == "identity":
        return {"fingerprint": fingerprint}
    if not hmac.compare_digest(request["fingerprint"], fingerprint):
        raise Rejected("签名身份已变化，请重新选择器官")

    slot, release, firmware = request["app"], request["release"], request["firmware"]
    if (slot not in ("calendar", "today") or type(release) is not int
            or not 0 < release <= 0xffffffff or not re.fullmatch(r"[A-Za-z0-9_.+-]{1,96}", firmware)):
        raise Rejected("请核对 EE05 槽位和版本")
    elf = _drawing_elf(request["elf"])
    metadata = {"name": "Pi 墨水画稿", "description": "在 Mac 上创作的 EE05 画稿",
                "kind": "ee05", "app": slot, "release": release, "firmware": firmware}
    # RFC 6979 makes a repeated build importable as the same bundle. The local
    # library rejects different signatures for an existing id and release.
    algorithm = ec.ECDSA(hashes.SHA256(), deterministic_signing=True)
    header = struct.pack("<II", len(elf), release) + hashlib.sha256(elf).digest()
    manifest = header + key.sign(DOMAIN + bytes([SUPPORTED["ee05"][slot]]) + header, algorithm)
    digest = hashlib.sha256(share_message(fingerprint, metadata, elf, manifest)).hexdigest()
    item = f"pi-ee05-{slot}-{digest[:40]}"
    signature = key.sign(share_message(item, metadata, elf, manifest), algorithm)
    return {"bundle": {"format": SHARE_FORMAT, "id": item, "metadata": metadata,
                       "publisher": public, "elf": encode(elf), "manifest": encode(manifest),
                       "signature": encode(signature)}}


def main():
    try:
        data = sys.stdin.buffer.read(16385)
        if len(data) > 16384:
            raise Rejected("签名请求过大")
        result = handle(json.loads(data))
    except Rejected as exc:
        result = {"error": str(exc)}
    except Exception:
        result = {"error": "请检查本机登记、签名身份和画稿格式"}
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
