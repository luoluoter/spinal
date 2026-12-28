"""Local release files. Index existing paths without moving a signer's live files."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile

from profile_storage import RELEASE_TYPES
from user_profile import default_settings_path, initialize, write_private_json


def digest(path, copy=None):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size == 0:
            raise ValueError("需要非空普通文件")
        checksum = sha256()
        while block := source.read(1024 * 1024):
            checksum.update(block)
            if copy is not None:
                copy.write(block)
        after = path.lstat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError("文件在读取时发生变化，请重新检查")
    return checksum.hexdigest(), before.st_size


def store(settings, source):
    """Store a new immutable-by-convention copy without ever overwriting an object."""
    suffix = source.suffix.lower()
    if suffix not in RELEASE_TYPES:
        raise ValueError("只归档 APK、应用包、固件和差分文件")
    initialize(settings)
    folder = settings.parent / "releases" / "objects"
    if folder.is_symlink():
        raise ValueError("发布目录不能是链接")
    folder.mkdir(mode=0o700, exist_ok=True)
    with NamedTemporaryFile(dir=folder) as out:
        checksum, size = digest(source, out)
        out.flush()
        os.fsync(out.fileno())
        target = folder / (checksum + suffix)
        try:
            os.link(out.name, target)
        except FileExistsError:
            if digest(target) != (checksum, size):
                raise ValueError("同名发布文件损坏，已保留原文件")
    return target


def index(settings):
    """Refresh a private, relocatable checksum inventory, never a source of trust."""
    initialize(settings)
    root = settings.parent
    objects = {}
    def fail(error):
        raise error

    for base in ("trust", "releases"):
        for folder, dirs, files in os.walk(root / base, onerror=fail, followlinks=False):
            for name in sorted(files):
                path = Path(folder) / name
                if path.suffix.lower() not in RELEASE_TYPES or path.is_symlink():
                    continue
                checksum, size = digest(path)
                if Path(folder) == root / "releases/objects" and path.stem != checksum:
                    raise ValueError("归档文件与登记摘要不一致")
                entry = objects.setdefault(checksum, {"bytes": size, "paths": []})
                entry["paths"].append(path.relative_to(root).as_posix())
    write_private_json(root / "releases/private-release-index.json", {"version": 1, "objects": objects})
    return {"files": sum(len(item["paths"]) for item in objects.values()), "unique": len(objects),
            "duplicate_bytes": sum(row["bytes"] * (len(row["paths"]) - 1) for row in objects.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("index")
    commands.add_parser("store").add_argument("file", type=Path)
    args = parser.parse_args()
    settings = default_settings_path()
    try:
        if args.action == "store":
            print(store(settings, args.file))
        print(json.dumps(index(settings)))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
