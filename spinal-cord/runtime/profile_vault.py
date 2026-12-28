"""Local, encrypted profile snapshots. Restore only to a new, inactive directory.

Format v1: magic + random salt, then length-prefixed AES-GCM records. Each
archive has a distinct scrypt-derived key. Record position determines the
nonce; the header is authenticated on every record. File metadata, file
contents and the required final record are all encrypted.
"""
import argparse
from contextlib import closing, contextmanager, nullcontext
from getpass import getpass, GetPassWarning
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import stat
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time
from uuid import UUID, uuid4
import warnings

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from user_profile import default_settings_path

MAGIC = b"SPINAL-VAULT\x01"
BLOCK = 1024 * 1024
MAX_FILES = 500_000
REPOSITORY = Path(__file__).resolve().parents[2]
EXCLUDED = {"profile-backups", "restored-profiles", "cache", "logs"}
SIDECARS = ("-wal", "-journal", "-shm")
IDENTITY = "hippocampus/identity.json"


def _safe_name(name):
    if not isinstance(name, str) or not name or len(name) > 4096 or "\\" in name or "\0" in name:
        raise ValueError("Invalid archive path")
    path = PurePosixPath(name)
    if (path.is_absolute() or ".." in path.parts or not path.parts or path.as_posix() != name
            or path.parts[0] in EXCLUDED or ":" in path.parts[0]):
        raise ValueError("Invalid archive path")
    return path


def _location(path, *, output=False, exporting=None):
    path = Path(path).absolute()
    # macOS provides /tmp and /var as system aliases for /private/*.
    if path.is_symlink() or ".." in path.parts or any(
            p.is_symlink() and not (p in (Path("/tmp"), Path("/var")) and p.resolve() == Path("/private") / p.name)
            for p in path.parents):
        raise ValueError("请直接选择真实文件或目录，不要使用链接或相对上级路径")
    dest = path.parent.resolve(strict=True) / path.name
    if output:
        if os.path.lexists(dest):
            raise FileExistsError("Choose a new destination")
        profile = default_settings_path().parent.resolve()
        local = (exporting is not None and dest.parent == exporting / "profile-backups"
                 and dest.suffix == ".spinalvault")
        if REPOSITORY in dest.parents or any((parent / ".git").exists() for parent in dest.parents):
            raise ValueError("请选择仓库之外的全新目录")
        if not local and (dest == profile or profile in dest.parents or any(
                (parent / IDENTITY).exists() for parent in dest.parents)):
            raise ValueError("请选择仓库和现有机体之外的全新目录")
    return dest


def _read(stream, size):
    block = stream.read(size)
    if len(block) != size:
        raise ValueError("备份文件不完整，请检查是否复制完成")
    return block


class _Records:
    def __init__(self, file, password, writing=False):
        if not isinstance(password, bytes) or not 12 <= len(password) <= 1024:
            raise ValueError("口令长度须为 12 至 1024 字节")
        self.file, self.counter = file, 0
        if writing:
            self.header = MAGIC + os.urandom(32)
            file.write(self.header)
        else:
            self.header = _read(file, len(MAGIC) + 32)
            if not self.header.startswith(MAGIC):
                raise ValueError("请选择 Spinal 创建的加密备份文件")
        kdf = Scrypt(salt=self.header[-32:], length=32, n=2**16, r=8, p=2)
        self.aead = AESGCM(kdf.derive(password))

    def nonce(self):
        self.counter += 1
        return self.counter.to_bytes(12, "big")

    def put(self, raw):
        if len(raw) > BLOCK:
            raise ValueError("Oversize record")
        record = self.aead.encrypt(self.nonce(), raw, self.header)
        self.file.write(len(record).to_bytes(4, "big"))
        self.file.write(record)

    def get(self):
        size = int.from_bytes(_read(self.file, 4), "big")
        if not 16 <= size <= BLOCK + 16:
            raise ValueError("备份记录损坏，请检查原文件")
        try:
            return self.aead.decrypt(self.nonce(), _read(self.file, size), self.header)
        except InvalidTag:
            raise ValueError("口令错误或备份已损坏") from None


def _inventory(root):
    files = {}
    skipped = 0

    def visit(folder):
        nonlocal skipped
        for path in sorted(folder.iterdir()):
            name = path.relative_to(root).as_posix()
            if ((folder == root and (path.name in EXCLUDED or path.suffix in {".log", ".lock", ".pid", ".sock"}))
                    or (name.startswith(("trust/", "releases/")) and path.suffix == ".log")):
                skipped += 1
                continue
            _safe_name(name)
            info = path.lstat()
            directory = stat.S_ISDIR(info.st_mode)
            if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                raise ValueError("发现链接或特殊文件，请先核对机体目录")
            if len(files) >= MAX_FILES:
                raise ValueError("Too many entries")
            files[name] = (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if directory:
                visit(path)
    visit(root)
    return files, skipped


@contextmanager
def _snapshot(path, source, files, name):
    """SQLite's backup API includes committed WAL pages, without copying live sidecars."""
    last_progress = time.monotonic()

    def check_lock(status, remaining, total):
        nonlocal last_progress
        if status in (5, 6):  # SQLITE_BUSY, SQLITE_LOCKED (named constants since Python 3.11)
            if time.monotonic() - last_progress > 5:
                raise ValueError("数据库忙，请暂时停止写入后重试")
        else:
            last_progress = time.monotonic()

    with TemporaryDirectory(prefix="spinal-db-") as tmp:
        out = Path(tmp) / "snapshot.sqlite"
        # Even a read-only SQLite connection can create -shm and -wal for a
        # closed WAL database. Recover incomplete sidecar sets in private
        # staging only. The final inventory check still detects live writes.
        wal = files.get(name + "-wal")
        if source.peek(20)[18:20] == b"\x02\x02" and (
                not wal or not wal[3] or name + "-shm" not in files):
            staged = Path(tmp) / "input.sqlite"
            with staged.open("xb") as target:
                shutil.copyfileobj(source, target)
            for suffix in ("-wal", "-journal"):
                info = files.get(name + suffix)
                if info is None:
                    continue
                fd = os.open(str(path) + suffix, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as sidecar, Path(str(staged) + suffix).open("xb") as target:
                    current = os.fstat(sidecar.fileno())
                    if (current.st_dev, current.st_ino) != info[:2] or not stat.S_ISREG(current.st_mode):
                        raise ValueError("数据库在备份时发生变化，请稍后重试")
                    shutil.copyfileobj(sidecar, target)
            path = staged
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db, closing(sqlite3.connect(out)) as copy:
            db.backup(copy, pages=256, progress=check_lock)
            if copy.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("数据库完整性检查失败，请保留原数据")
        with out.open("rb") as source:
            yield source


def _metadata(data, settings):
    row = json.loads(data)
    if (not isinstance(row, dict) or row.get("version") != 1 or row.get("settings") != settings
            or not isinstance(row.get("profile_id"), str)):
        raise ValueError("Invalid profile identity")
    UUID(row["profile_id"])


def _write(root, settings, records):
    files, skipped = _inventory(root)
    if IDENTITY not in files or files[IDENTITY][3] > BLOCK:
        raise ValueError("请先初始化机体")
    records.put(json.dumps([settings, skipped]).encode())
    snapshots = set()
    count = size = 0
    for name, info in files.items():
        path = root / name
        if stat.S_ISDIR(info[2]):
            records.put(json.dumps([name, -1, False]).encode())
            continue
        if any(name.endswith(ext) and name[:-len(ext)] in snapshots for ext in SIDECARS):
            continue
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            current = os.fstat(file.fileno())
            if (current.st_dev, current.st_ino) != info[:2]:
                raise ValueError("资料在备份时发生变化，请等写入完成后重试")
            db = file.peek(16).startswith(b"SQLite format 3\x00")
            if db:
                snapshots.add(name)
            with (_snapshot(path, file, files, name) if db else nullcontext(file)) as src:
                remaining = os.fstat(src.fileno()).st_size
                records.put(json.dumps([name, remaining, bool(info[2] & 0o111)]).encode())
                count += 1
                size += remaining
                while remaining:
                    data = _read(src, min(remaining, BLOCK))
                    if name == IDENTITY:
                        _metadata(data, settings)
                    records.put(data)
                    remaining -= len(data)
    if not files[IDENTITY][3] or files != _inventory(root)[0]:
        raise ValueError("资料在备份时发生变化，请等写入完成后重试")
    records.put(b"")
    return {"files": count, "bytes": size, "skipped": skipped}


def export_vault(settings, archive, password, *, verify=False):
    settings = _location(settings)
    root = settings.parent
    archive = _location(archive, output=True, exporting=root)
    if (root == Path.home().resolve() or root == Path(root.anchor)
            or root == REPOSITORY or REPOSITORY in root.parents or root.stat().st_uid != os.getuid()):
        raise ValueError("Invalid profile or output location")
    with NamedTemporaryFile(dir=archive.parent) as out:
        summary = _write(root, settings.name, _Records(out, password, writing=True))
        out.flush()
        os.fsync(out.fileno())
        if verify and verify_vault(Path(out.name), password) != summary:
            raise ValueError("备份校验未通过")
        os.link(out.name, archive)
    return summary


def _unpack(archive, password, stage=None):
    archive = _location(archive)
    if not archive.is_file():
        raise ValueError("Expected a regular vault file")
    with archive.open("rb") as stream:
        records = _Records(stream, password)
        settings, skipped = json.loads(records.get())
        if len(_safe_name(settings).parts) != 1 or type(skipped) is not int or skipped < 0:
            raise ValueError("Invalid vault metadata")
        entries = {}
        count = size = 0
        identity = False
        while True:
            raw = records.get()
            if not raw:
                break
            name, length, executable = json.loads(raw)
            rel = _safe_name(name)
            if (len(entries) >= MAX_FILES or name in entries or type(length) is not int or length < -1
                    or type(executable) is not bool or (len(rel.parts) > 1 and not entries.get(str(rel.parent)))):
                raise ValueError("Invalid vault entry")
            entries[name] = length == -1
            if length == -1:
                if stage:
                    (stage / name).mkdir(mode=0o700)
                continue
            count += 1
            size += length
            with ((stage / name).open("xb") if stage else nullcontext()) as file:
                if file:
                    os.fchmod(file.fileno(), 0o700 if executable else 0o600)
                while length:
                    data = records.get()
                    if len(data) != min(length, BLOCK):
                        raise ValueError("Invalid file size")
                    if name == IDENTITY:
                        if length > BLOCK:
                            raise ValueError("Invalid profile identity")
                        _metadata(data, settings)
                        identity = True
                    if file:
                        file.write(data)
                    length -= len(data)
        if stream.read(1) or not identity:
            raise ValueError("备份长度与记录不符，请检查原文件")
        return {"files": count, "bytes": size, "skipped": skipped}


def verify_vault(archive, password):
    """Authenticate every record in memory without writing plaintext to disk."""
    return _unpack(archive, password)


def local_backup(settings, password):
    """Only publish an authenticated backup, then register its verification."""
    from profile_storage import record_verification

    settings = _location(settings)
    if not _location(settings.parent / IDENTITY).is_file():
        raise ValueError("请先初始化机体")
    folder = settings.parent / "profile-backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    archive = folder / f"{stamp}-{uuid4().hex[:12]}.spinalvault"
    summary = export_vault(settings, archive, password, verify=True)
    record_verification(settings, archive)
    return {**summary, "archive": str(archive), "verified": True}


def restore_vault(archive, destination, password):
    destination = _location(destination, output=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / "profile"
        stage.mkdir(mode=0o700)
        summary = _unpack(archive, password, stage)
        # A clone retains the source identity. Do not reuse its live endpoint
        # until an explicit start successfully registers a new local service.
        (stage / "hippocampus" / "pending-activation").touch(mode=0o600)
        destination.mkdir(mode=0o700)  # Reserve only a previously absent name.
        try:
            stage.replace(destination)
        except OSError:
            destination.rmdir()
            raise
    return {**summary, "active": False}


def main():
    parser = argparse.ArgumentParser(description="海马体私密备份，恢复不会激活机体")
    modes = parser.add_subparsers(dest="action", required=True)
    for name in ("local", "export", "verify", "restore"):
        cmd = modes.add_parser(name)
        if name == "local":
            cmd.add_argument("--show", action="store_true", help="显示校验结果，macOS 上在 Finder 中选中备份")
        if name != "local":
            cmd.add_argument("archive", type=Path)
        cmd.add_argument("--password-fd", type=int, help="从文件描述符读取一行口令")
        if name in ("local", "export"):
            cmd.add_argument("--settings", type=Path)
        if name == "restore":
            cmd.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.password_fd is not None:
        with os.fdopen(os.dup(args.password_fd), "rb") as stream:
            password = stream.readline(1027).rstrip(b"\r\n")
    else:
        with warnings.catch_warnings():
            # Never allow getpass to fall back to a terminal that echoes secrets.
            warnings.simplefilter("error", GetPassWarning)
            try:
                password = getpass("请输入私密备份口令：").encode()
                if args.action in ("local", "export") and password != getpass("再次输入口令：").encode():
                    raise ValueError("两次口令不一致")
            except GetPassWarning:
                raise ValueError("请在交互终端输入口令，或通过 --password-fd 安全传入") from None
    if args.action == "local":
        result = local_backup(args.settings or default_settings_path(), password)
        if args.show:
            import subprocess
            import sys
            print(f"备份已完成并校验，共 {result['files']} 个文件。")
            print(result["archive"])
            print("请把加密包另存到可信位置，口令分开保管。")
            if sys.platform == "darwin":
                subprocess.run(["/usr/bin/open", "-R", result["archive"]], check=False)
            return
    elif args.action == "export":
        result = export_vault(args.settings or default_settings_path(), args.archive, password)
    elif args.action == "restore":
        result = restore_vault(args.archive, args.destination, password)
    else:
        result = verify_vault(args.archive, password)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except FileExistsError:
        raise SystemExit("目标已存在，请选择新位置，原文件未覆盖")
    except (OSError, sqlite3.Error, EOFError, TypeError, RecursionError):
        raise SystemExit("操作未完成，请检查路径、权限、可用空间和数据格式")
    except ValueError as error:
        raise SystemExit(str(error))
