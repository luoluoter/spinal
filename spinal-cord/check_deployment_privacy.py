"""Check Spinal source or compare a history-free release with the staged tree."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "spinal-cord/runtime"))

PRIVATE_FILES = {
    "private-release-index.json", ".last-verified.json", ".spinal-project.json", "roles.json", "ganglions.json", "relays.json", "deployment.json", "android.properties",
    "workflow-apps.json", "app-owners.json", "firmware.json", "adapter-sources.json",
    "camera-sources.json", "display-sources.json", "imu-sources.json", "voice-url.txt",
    "sdkconfig.local", "local.properties", "result.json", ".ds_store", ".env",
    ".gitconfig", ".git-credentials", ".netrc", ".npmrc", ".pypirc", "id_rsa", "id_ed25519",
}
PRIVATE_DIRS = {
    "hippocampus", "app-projects", "app-project-archives", "profile-backups",
    "restored-profiles", "app-library", "workflow-runs", ".git", "__macosx",
    ".codegraph", ".venv", "node_modules", ".idea", ".vscode", ".video_agent",
    ".codex", ".ssh", ".aws", ".gnupg",
}
SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----|\b(?:sk-(?:ai-)?[A-Za-z0-9_-]{28,}|"
    rb"gh[pousr]_[A-Za-z0-9]{32,}|github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_-]{20,}|"
    rb"AKIA[A-Z0-9]{16})\b|/(?:Users|home)/[^/\s]+/"
    rb"|[A-Za-z]:[\\/]+Users[\\/]+[^\\/\r\n]+[\\/]"
)


def registration_markers(value):
    if isinstance(value, list):
        for row in value:
            yield from registration_markers(row)
    elif isinstance(value, dict):
        for field, item in value.items():
            if isinstance(item, str) and field in {"token", "api_key", "usb_serial", "serial", "device_id",
                                                   "password", "wifi_password", "passphrase", "access_token"} and len(item) >= 8:
                yield item
            if isinstance(item, str) and field in {"mac", "hardware_id", "usb_identity", "usb_device"}:
                for address in re.findall(r"(?i)(?<![0-9a-f])(?:[0-9a-f]{2}[:-]?){5}[0-9a-f]{2}(?![0-9a-f])", item):
                    compact = re.sub("[:-]", "", address)
                    yield compact
                    for separator in (":", "-"):
                        yield separator.join(re.findall("..", compact))
            yield from registration_markers(item)
    elif isinstance(value, str):
        for ip in re.findall(r"(?<![.0-9])(?:192[.]168|10[.]\d+|172[.](?:1[6-9]|2\d|3[01]))[.]\d+[.]\d+(?![.0-9])", value):
            if ip != "192.168.4.1":  # firmware setup AP
                yield ip


def identifiers(root):
    for source in ("ota-receipts", "roles-organs", "adapter-sources", "camera-sources",
                   "display-sources", "imu-sources", "relays", "ganglions"):
        path = root.parent / (source + ".json")
        if path.is_file():
            yield from registration_markers(json.loads(path.read_text(encoding="utf-8")))
    deployment = root / "deployment.json"
    if not deployment.is_file() and not (root / "identity.json").is_file():
        raise ValueError("Expected an initialized hippocampus directory")
    data = json.loads(deployment.read_text(encoding="utf-8")) if deployment.exists() else {"hosts": {}}
    if (root / "identity.json").is_file():
        yield json.loads((root / "identity.json").read_text(encoding="utf-8"))["profile_id"]
    for address, entry in data["hosts"].items():
        yield address
        yield entry["alias"]
    for note in data.get("notes", {}).values():
        if isinstance(note, dict) and note.get("serial"):
            yield note["serial"]
    relay = root / "android.properties"
    if relay.exists():
        for line in relay.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "host" or key.strip().endswith("Sha256"):
                yield value.strip()
    voice = root / "voice-url.txt"
    if voice.exists():
        yield urlsplit(voice.read_text().strip()).hostname
    extra = root / "private-markers.txt"
    if extra.exists():
        yield from (s.strip() for s in extra.read_text().splitlines() if s.strip())


def inspect(name, data, markers, depth=0):
    path = PurePosixPath(name.lower())
    if (path.is_absolute() or ".." in path.parts or "\\" in name or
            set(path.parts) & PRIVATE_DIRS or path.parts[:1] == ("projects",) or
            (path.name.startswith(".env.") and path.name not in {".env.example", ".env.sample", ".env.template"}) or
            path.name in PRIVATE_FILES or path.name.endswith("-organs.json") or
            path.suffix in {".spinalvault", ".sqlite3", ".sqlite-wal", ".sqlite-shm", ".sqlite-journal", ".key", ".pem", ".p12", ".pfx", ".jks", ".keystore", ".sqlite", ".db"}):
        raise ValueError("private or unsafe path")
    raw = name.encode() + b"\n" + data
    if data.startswith(b"SPINAL-VAULT") or data.startswith(b"SQLite format 3\x00"):
        raise ValueError("private profile data")
    if path.name == "ee05.sdk":
        # The unprovisioned linker input must not choose a deployment's OTA
        # or application publisher for the user. Both use a P-256 DER SPKI.
        if not data.startswith(b"E5L1") or sha256(data[:-32]).digest() != data[-32:]:
            raise ValueError("invalid EE05 SDK")
        if bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d03010703420004") in data:
            raise ValueError("deployment key embedded in public EE05 SDK")
    if SECRET.search(raw) or (b"\0" in data and SECRET.search(data.replace(b"\0", b""))):
        raise ValueError("credential or home path")
    folded = raw.lower()
    if any(marker in folded for marker in markers):
        raise ValueError("local deployment identifier")
    if path.suffix in {".zip", ".3mf"} or data.startswith(b"PK\x03\x04"):
        if depth >= 3:
            raise ValueError("archive nesting limit")
        with zipfile.ZipFile(BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 64 * 1024**2:
                raise ValueError("archive size limit")
            for item in archive.infolist():
                inspect(item.filename, archive.read(item), markers, depth + 1)


def inspect_apk(path, markers):
    """Inspect built code too. Flutter can embed absolute paths during compilation."""
    with zipfile.ZipFile(path) as archive:
        if "AndroidManifest.xml" not in archive.namelist():
            raise ValueError("APK manifest missing")
        if sum(item.file_size for item in archive.infolist()) > 256 * 1024**2:
            raise ValueError("APK size limit")
        for item in archive.infolist():
            try:
                inspect(item.filename, archive.read(item), markers, depth=1)
            except ValueError as exc:
                raise ValueError(f"APK entry {item.filename}: {exc}") from exc
        return len(archive.infolist())


def snapshot(markers, root=ROOT):
    # A tree object excludes commit messages, author identity and historical revisions.
    if not (root / ".git").exists():
        raise ValueError("A release export requires the original Git checkout")
    git = ["git", "-C", str(root)]
    if Path(subprocess.check_output([*git, "rev-parse", "--show-toplevel"], text=True).strip()).resolve() != root.resolve():
        raise ValueError("Unexpected Git root")
    tree = subprocess.check_output([*git, "write-tree"], text=True).strip()
    raw = subprocess.check_output([*git, "archive", "--format=tar", tree])
    result = {}
    with tarfile.open(fileobj=BytesIO(raw)) as archive:
        for item in archive:
            if item.isdir():
                continue
            if not item.isfile():
                raise ValueError("non-regular file in export")
            body = archive.extractfile(item).read()
            try:
                inspect(item.name, body, markers)
            except ValueError as exc:
                raise ValueError(f"{item.name}: {exc}") from exc
            result[item.name] = (body, item.mode & 0o111)
    from app_projects import INDEX, validate_public_projects
    validate_public_projects(result, result.get(INDEX, (None,))[0])
    return result


def directory_files(root, *, development=False):
    """Never follow links. Only local development checks omit generated outputs."""
    def walk(folder):
        for path in folder.iterdir():
            name = path.relative_to(root).as_posix()
            if path.is_symlink():
                raise ValueError(f"Link in source copy: {name}")
            if path.is_dir():
                if development and (name in {"build", ".venv", "sdk/py/body_sdk.egg-info"}
                                    or path.name == "__pycache__"):
                    continue
                if path.name.lower() in PRIVATE_DIRS:
                    raise ValueError(f"Private directory in source copy: {name}")
                yield from walk(path)
            elif path.is_file():
                yield name, path
            else:
                raise ValueError(f"Non-regular file in source copy: {name}")

    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a source directory")
    yield from walk(root)


def check_copy(files, root):
    """Compare every file, including dotfiles, to the already inspected tree."""
    missing = set(files)
    for name, path in directory_files(root):
        if name not in files or path.read_bytes() != files[name][0]:
            raise ValueError(f"Unexpected or changed file: {name}")
        missing.remove(name)
    if missing:
        raise ValueError(f"Missing source file: {min(missing)}")


def check_unpacked(root):
    """Check a developer's unpacked sources without consulting any parent Git repository."""
    from app_projects import INDEX, validate_public_projects
    names = set()
    for name, path in directory_files(root, development=True):
        try:
            inspect(name, path.read_bytes(), set())
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        names.add(name)
    validate_public_projects(names, (root / INDEX).read_bytes())
    print(f"Checked {len(names)} unpacked source files, excluding local build outputs.")


def write_zip(files, path):
    with zipfile.ZipFile(path, "x") as archive:
        for name, (data, executable) in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)


def check_install(files):
    """Run the public ZIP, not the checkout or its cached build products."""
    with TemporaryDirectory() as directory:
        archive = Path(directory) / "source.zip"
        source = Path(directory) / "Spinal source"
        write_zip(files, archive)
        with zipfile.ZipFile(archive) as package:
            package.extractall(source)
        check_copy(files, source)
        for name in ("AGENTS.md", "START.html", "skills/spinal-install/SKILL.md",
                     "examples/companion.ink", "examples/ee05_ink.py"):
            if not (source / name).is_file():
                raise ValueError(f"Source preview missing {name}")
        subprocess.run([sys.executable, "-I", "spinal-cord/install.py", "--check"],
                       cwd=source, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, help="Private hippocampus directory")
    parser.add_argument("--generic", action="store_true", help="Development check without private deployment markers")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--export", type=Path, help="New history-free ZIP outside the repository")
    target.add_argument("--verify-copy", type=Path, help="Compare an extracted directory with the checked Git tree")
    target.add_argument("--check-install", action="store_true",
                        help="Check MCP from a temporary copy of the history-free ZIP")
    target.add_argument("--apk", type=Path, help="Check a built APK instead of the staged source")
    args = parser.parse_args()
    if args.generic == bool(args.directory) or (args.generic and args.export):
        parser.error("Specify a private directory or --generic. Exports require a private directory.")
    values = set() if args.generic else set(identifiers(args.directory))
    if any(not v or len(v.splitlines()) != 1 for v in values):
        parser.error("Invalid deployment identifiers")
    markers = {value.encode(enc).lower() for value in values for enc in ("utf-8", "utf-16-le")}
    if args.apk:
        print(f"Checked {inspect_apk(args.apk, markers)} APK entries.")
        return 0
    if args.generic and not (ROOT / ".git").exists() and not args.verify_copy:
        check_unpacked(ROOT)
        if args.check_install:
            subprocess.run([sys.executable, "-I", "spinal-cord/install.py", "--check"], cwd=ROOT, check=True)
        return 0
    files = snapshot(markers)
    if args.verify_copy:
        check_copy(files, args.verify_copy)
        print("The directory matches the checked source tree.")
    if args.check_install:
        check_install(files)
    if args.export:
        if ROOT in args.export.resolve().parents:
            parser.error("Export outside the repository")
        write_zip(files, args.export)
        print(f"{sha256(args.export.read_bytes()).hexdigest()}  {args.export.name}")
    print(f"Checked {len(files)} files, including public Agent instructions.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        sys.exit(str(error))
