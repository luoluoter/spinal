"""Official source index and profile-private working copies. No builds or publishing."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
INDEX = "apps/projects.json"
PRIVATE = ".spinal-project.json"
PRIVATE_PARTS = {PRIVATE, "app-projects", "app-project-archives", "profile-backups",
                 "restored-profiles", "hippocampus", "app-library", "workflow-runs",
                 "private-release-index.json"}
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def project_id(value):
    if not isinstance(value, str) or not SLUG.fullmatch(value):
        raise ValueError("项目 ID 仅支持小写字母、数字、连字符和下划线，最长 64 字符")
    return value


def title(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 80 or not value.isprintable():
        raise ValueError("项目名称须为 1 至 80 个可见字符")
    return value.strip()


def official_index(data):
    entries = json.loads(data)
    if not isinstance(entries, dict):
        raise ValueError("Expected an object in apps/projects.json")
    return {project_id(key): title(name) for key, name in entries.items()}


def validate_public_projects(paths, index):
    """Run against the exact Git tree selected for source or runtime publication."""
    names = set()
    for name in paths:
        parts = PurePosixPath(name).parts
        if any(part.lower() in PRIVATE_PARTS for part in parts) or name.lower().endswith(".spinalvault"):
            raise ValueError("Private app projects cannot be published")
        if len(parts) >= 2 and parts[0] == "apps":
            if len(parts) >= 3:
                names.add(parts[1])
            elif name not in {INDEX, "apps/README.md", "apps/lcd_pointer_view.py"}:
                raise ValueError("Put public application code in a registered project directory")
    if index is None and not names:
        return
    declared = official_index(index or b"{}")
    if names != set(declared):
        raise ValueError("Application directories must match apps/projects.json: " +
                         ", ".join(sorted(names.symmetric_difference(declared))))


def private_root(settings):
    directory = settings.parent.resolve() / "app-projects"
    if directory.is_symlink() or directory == ROOT or ROOT in directory.parents:
        raise ValueError("个人应用目录必须在仓库外，不能使用符号链接")
    return directory


def metadata(path):
    marker = path / PRIVATE
    if path.is_symlink() or marker.is_symlink() or not marker.is_file() or marker.stat().st_size > 4096:
        raise ValueError("无效的个人项目登记")
    row = json.loads(marker.read_bytes())
    if not isinstance(row, dict) or row.get("format") != "spinal-project-v1":
        raise ValueError("不支持的个人项目格式")
    result = {"id": "personal:" + project_id(path.name), "name": title(row.get("name"))}
    if "origin" in row:
        result["origin"] = "official:" + project_id(row["origin"])
        if not re.fullmatch("[0-9a-f]{64}", str(row.get("base_sha256", ""))):
            raise ValueError("无效的来源摘要")
        result["base_sha256"] = row["base_sha256"]
    return result


def list_projects(settings, root=ROOT):
    official = official_index((root / INDEX).read_bytes())
    directory = private_root(settings)
    personal, invalid = [], 0
    if directory.exists():
        for path in sorted(directory.iterdir()):
            if path.name.startswith("."):
                continue
            try:
                personal.append(metadata(path))
            except (ValueError, OSError):
                invalid += 1
    return {"official": [{"id": "official:" + key, "name": name} for key, name in official.items()],
            "personal": personal, "unreadable": invalid}


def source_files(root, key):
    """Use committed files in Git, or a clean extracted source ZIP without Git."""
    folder = root / "apps" / project_id(key)
    if (root / ".spinal-release").exists():
        raise ValueError("复制官方源码需要完整的源码包")
    if (root / ".git").exists():
        raw = subprocess.check_output(["git", "-C", str(root), "archive", "--format=tar",
                                       "HEAD:apps/" + key], timeout=20)
        with tarfile.open(fileobj=BytesIO(raw)) as archive:
            for member in archive:
                if member.isdir():
                    continue
                path = PurePosixPath(member.name)
                if not member.isfile() or path.is_absolute() or ".." in path.parts:
                    raise ValueError("不支持链接或特殊文件")
                yield member.name, archive.extractfile(member).read(), member.mode
    else:
        if folder.is_symlink() or folder.parent.is_symlink():
            raise ValueError("不支持链接目录")
        for path in sorted(folder.rglob("*")):
            rel = path.relative_to(folder)
            if any(p.startswith(".") or p in {"build", "dist", "__pycache__", "managed_components"}
                   for p in rel.parts) or path.name in {"sdkconfig", "sdkconfig.old"}:
                continue
            if path.is_symlink():
                raise ValueError("不支持符号链接")
            if path.is_file():
                yield rel.as_posix(), path.read_bytes(), path.stat().st_mode


def copy_source(root, key, target=None):
    files = sorted(source_files(root, key))
    if not files:
        raise ValueError("找不到官方应用源码，请使用完整源码包")
    digest = sha256()
    for name, data, mode in files:
        digest.update(name.encode() + b"\0" + sha256(data).digest())
        if target:
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            dest.chmod(0o700 if mode & 0o111 else 0o600)
    return digest.hexdigest()


def create_project(settings, key, name=None, origin=None, root=ROOT):
    folder = private_root(settings)
    path = folder / project_id(key)
    row = {"format": "spinal-project-v1"}
    if origin is not None:
        official = official_index((root / INDEX).read_bytes())
        if project_id(origin) not in official:
            raise ValueError("官方应用目录中没有这个项目")
        name = name or official[origin]
        row["origin"] = origin
    row["name"] = title(name or key)
    folder.mkdir(mode=0o700, exist_ok=True, parents=True)
    path.mkdir(mode=0o700)  # Never merge into, or replace, an existing personal project.
    try:
        if origin is not None:
            row["base_sha256"] = copy_source(root, origin, path)
        else:
            (path / "README.md").write_text("# " + row["name"] + "\n", encoding="utf-8")
        with (path / PRIVATE).open("x", encoding="utf-8") as marker:
            json.dump(row, marker, ensure_ascii=False, indent=2)
    except Exception:
        shutil.rmtree(path)
        raise
    return path


def main():
    from user_profile import default_settings_path, initialize
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    new = commands.add_parser("new", help="Create a private project, optionally from official source")
    new.add_argument("id")
    new.add_argument("--name")
    new.add_argument("--from", dest="origin", metavar="OFFICIAL_ID")
    commands.add_parser("path").add_argument("id")
    commands.add_parser("status").add_argument("id")
    args = parser.parse_args()
    settings = default_settings_path()
    if args.command == "list":
        print(json.dumps(list_projects(settings), ensure_ascii=False, indent=2))
    elif args.command == "new":
        initialize(settings)
        print(create_project(settings, args.id, args.name, args.origin))
    else:
        path = private_root(settings) / project_id(args.id)
        info = metadata(path)
        if args.command == "path":
            print(path)
            return
        if "origin" in info:
            key = info["origin"].split(":")[1]
            info["upstream"] = ("removed" if key not in official_index((ROOT / INDEX).read_bytes())
                                else "unchanged" if copy_source(ROOT, key) == info["base_sha256"] else "changed")
        print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except FileExistsError:
        raise SystemExit("个人项目已存在，请更换 ID 或用 path 打开原项目")
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error))
