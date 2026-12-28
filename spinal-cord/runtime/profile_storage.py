"""Profile-scoped inventory. Never return names of files, organs, projects or users."""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat

from app_projects import list_projects
from user_profile import write_private_json


LABELS = {
    "identity": "机体与偏好", "devices": "器官与链路", "trust": "信任与签发",
    "releases": "发布文件", "projects": "个人项目", "packages": "应用仓",
    "archives": "项目归档", "memory": "长期记忆", "history": "信号历史",
    "photos": "照片", "workflows": "工作流", "backups": "本机备份",
    "runtime": "运行环境", "other": "其他",
}
DIRECTORIES = {
    "hippocampus": "identity", "trust": "trust", "releases": "releases",
    "app-projects": "projects", "app-project-archives": "archives", "app-library": "packages",
    "workflow-runs": "workflows", "profile-backups": "backups", "restored-profiles": "backups",
    "runtime-candidates": "runtime", "first-install": "runtime", "logs": "runtime", "cache": "runtime",
    "photos": "photos", "history": "history",
}
RELEASE_TYPES = {".apk", ".bdp", ".bin", ".elf", ".spinalapp"}
KEY_TYPES = {".key", ".der", ".pem", ".crt", ".p12", ".jks", ".keystore"}


def category(path):
    first = path.parts[0]
    suffix = path.suffix.lower()
    if first == "hippocampus" and path.name.startswith("memory.sqlite"):
        return "memory"
    if first == "trust" and suffix in RELEASE_TYPES:
        return "releases"  # Existing signer URLs and paths must keep working.
    if first in DIRECTORIES:
        return DIRECTORIES[first]
    if suffix in KEY_TYPES or first == "app-owners.json":
        return "trust"
    if first == "workflow-apps.json":
        return "workflows"
    if suffix == ".json":
        return "devices"
    return "other"


RECEIPT = ".last-verified.json"


def _fingerprint(archive):
    info = archive.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("无效备份文件")
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def record_verification(settings, archive):
    """Record a completed local verification, never an encryption key or an external path."""
    folder = settings.parent / "profile-backups"
    if folder.is_symlink() or archive.parent != folder.resolve() or archive.suffix != ".spinalvault":
        raise ValueError("只记录当前机体的本地加密归档")
    write_private_json(folder / RECEIPT, {"name": archive.name, "stamp": _fingerprint(archive),
                       "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})


def verified_at(folder):
    path = folder / RECEIPT
    try:
        if folder.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size > 2048:
            return None
        data = json.loads(path.read_bytes())
        name = data["name"]
        if not isinstance(name, str) or Path(name).name != name or Path(name).suffix != ".spinalvault":
            return None
        if data["stamp"] == _fingerprint(folder / name):
            return datetime.fromisoformat(data["at"]).isoformat(timespec="seconds")
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def inventory(root):
    counts, sizes = Counter(), Counter()
    backups = {"portable": 0, "encrypted": 0}
    skipped = legacy = 0
    pending = [root]
    if root.is_symlink():
        raise ValueError("不支持链接的用户目录")
    while pending:
        folder = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        skipped += 1
                        continue
                    path = Path(entry.path)
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(path)
                    elif stat.S_ISREG(info.st_mode):
                        rel = path.relative_to(root)
                        key = category(rel)
                        counts[key] += 1
                        sizes[key] += info.st_size
                        if key == "releases" and rel.parts[0] == "trust":
                            legacy += info.st_size
                        if rel.parent == Path("profile-backups"):
                            if re.fullmatch(r"[a-f0-9]{32}\.json", rel.name):
                                backups["portable"] += 1
                            if rel.suffix == ".spinalvault":
                                backups["encrypted"] += 1
                    else:
                        skipped += 1
        except OSError:
            skipped += 1
    backups["verified_at"] = verified_at(root / "profile-backups")
    return {"categories": [{"id": key, "label": label, "files": counts[key], "bytes": sizes[key]}
                           for key, label in LABELS.items()],
            "total_bytes": sum(sizes.values()), "skipped": skipped, "legacy_release_bytes": legacy,
            "backups": backups}


def overview(settings, history):
    from profile_memory import memory_count
    result = inventory(settings.parent)
    warnings = []
    if result["skipped"]:
        warnings.append("链接、特殊文件或不可读目录未计入")
    if result["legacy_release_bytes"]:
        warnings.append("旧签发目录中的发布文件已单列，原路径仍可用")
    try:
        projects = list_projects(settings)
        result["personal_projects"] = len(projects["personal"])
        if projects["unreadable"]:
            warnings.append("部分个人项目登记无法读取")
    except (ValueError, OSError):
        result["personal_projects"] = None
        warnings.append("个人项目目录不可用")
    try:
        result["memory_entries"] = memory_count(settings)
    except (ValueError, OSError):
        result["memory_entries"] = None
        warnings.append("长期记忆暂不可读")
    stats = history.usage()
    result["history"] = {k: stats.get(k) for k in ("mode", "bytes", "retention_seconds", "max_bytes")}
    result["history"]["entries"] = (None if stats.get("error") else stats.get(
        "entries", sum(row["entries"] for row in stats.get("signals", []))))
    if stats.get("error"):
        warnings.append("信号数据库异常，仍可采集实时信号")
    if stats["mode"] == "sqlite" and not history.path.resolve().is_relative_to(settings.parent.resolve()):
        warnings.append("外部信号数据库不在机体备份范围内")
    if not result["backups"]["encrypted"]:
        warnings.append("本机备份目录未发现加密包，普通迁移不含个人源码和长期记忆")
    return {"schema": 1, **result, "warnings": warnings}
