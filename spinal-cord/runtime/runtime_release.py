"""Publish and stage signed Spinal runtime archives."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import NamedTemporaryFile, TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk" / "py"))
from app_projects import INDEX, validate_public_projects
from body.release_source import HTTPSReleaseSource

FORMAT = "spinal-runtime-release-v1"
VERSION = re.compile(r"[0-9]+[.][0-9]+[.][0-9]+(?:[-+][A-Za-z0-9.-]+)?")
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_INSTALLED = 256 * 1024 * 1024
MAX_ENTRIES = 10_000
METADATA_SIZE = 8192
INSTALLED_RELEASE = ".spinal-release"
RECEIPT_ARCHIVE = "verified-runtime.tar.gz"
REQUIRED = ("spinal-cord/runtime/server.py", "spinal-cord/runtime/mcp_bus.py",
            "sdk/py/body/client.py", "pyproject.toml")
PACKAGE_DIRS = ("sdk/py/", "spinal-cord/runtime/", "apps/", "skills/", "port/esp32/")
PACKAGE_FILES = frozenset((INDEX, "LICENSE", "README.md", "README.zh.md", "pyproject.toml",
                           "AGENTS.md", "START.html", "THIRD_PARTY_NOTICES.md", "spinal-cord/install.py",
                           "spinal-cord/backup.command", "spinal-cord/restore.command", "spinal-cord/HIPPOCAMPUS.md",
                           "spinal-cord/organ_backup.py", "spinal-cord/command.py",
                           "spinal-cord/README.md", "spinal-cord/ORGAN-ADAPTERS.md",
                           "spinal-cord/CAPABILITY-CONTRACT.md", "core/PROTOCOL.md",
                           "ganglions/lan/spinal-ganglion.service", "adapters/recamera/av_worker.py",
                           "apps/price-tag/workflow.json", "apps/price-tag/workflow-mac.json",
                           "adapters/macos/Recorder.swift",
                           "adapters/macos/transcribe.py", "adapters/macos/AppleTranscriber.swift"))
PACKAGE_SUFFIXES = frozenset((".py", ".md", ".sh", ".html", ".css", ".mjs", ".swift", ".png"))
# This legacy launcher addresses one installation's checkout, model and serial port.
LOCAL_INSTALLATION_FILES = frozenset(("apps/ear/ear_guard.sh",))


def read_file(path, limit):
    with path.open("rb") as file:
        content = file.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Release file exceeds its size limit")
    return content


def verify_manifest(payload, signature, public_key):
    with NamedTemporaryFile() as file:
        file.write(signature)
        file.flush()
        result = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(public_key),
                                 "-signature", file.name], input=payload, capture_output=True, timeout=5)
    if result.returncode:
        raise ValueError("Runtime release signature verification failed")
    manifest = json.loads(payload)
    if (not isinstance(manifest, dict) or set(manifest) != {"format", "version", "archive", "size", "sha256"}
            or manifest["format"] != FORMAT
            or not isinstance(manifest["version"], str) or len(manifest["version"]) > 80
            or not VERSION.fullmatch(manifest["version"])
            or not isinstance(manifest["archive"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*[.]tar[.]gz", manifest["archive"])
            or not isinstance(manifest["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", manifest["sha256"])
            or type(manifest["size"]) is not int or not 0 < manifest["size"] <= MAX_ARCHIVE):
        raise ValueError("Invalid runtime release manifest")
    return manifest


def publish(version, archive, destination, private_key):
    if (len(version) > 80 or not VERSION.fullmatch(version)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*[.]tar[.]gz", archive.name)):
        raise ValueError("Specify a version and a .tar.gz archive with a simple filename")
    data = read_file(archive, MAX_ARCHIVE)
    if not data:
        raise ValueError("Runtime archive is empty")
    payload = json.dumps({"format": FORMAT, "version": version, "archive": archive.name,
                          "size": len(data), "sha256": sha256(data).hexdigest()}, sort_keys=True).encode()
    result = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private_key)],
                            input=payload, capture_output=True, check=True, timeout=5)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Choose a new release directory")
    with TemporaryDirectory(dir=destination.parent) as temporary:
        staged = Path(temporary) / "release"
        staged.mkdir(mode=0o700)
        (staged / "runtime.json").write_bytes(payload)
        (staged / "runtime.sig").write_bytes(result.stdout)
        (staged / archive.name).write_bytes(data)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError("Release directory already exists")
        staged.rename(destination)


def archive_commit(repository, revision, archive):
    git = ["git", "-C", str(repository)]
    commit = subprocess.check_output(
        [*git, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}"],
        text=True, timeout=10,
    ).strip()
    entries = subprocess.check_output([*git, "ls-tree", "-rz", "--full-tree", commit], timeout=10)
    selected = []
    paths = [entry.split(b"\t", 1)[1].decode("utf-8") for entry in entries.split(b"\0")[:-1]]
    index = subprocess.check_output([*git, "show", commit + ":" + INDEX], timeout=10) if INDEX in paths else None
    validate_public_projects(paths, index)
    for entry in entries.split(b"\0")[:-1]:
        metadata, raw_path = entry.split(b"\t", 1)
        path = raw_path.decode("utf-8")
        if path in LOCAL_INSTALLATION_FILES:
            continue
        parts = PurePosixPath(path).parts
        if path not in PACKAGE_FILES and (
            not path.startswith(PACKAGE_DIRS) or PurePosixPath(path).suffix not in PACKAGE_SUFFIXES
            or any(part.startswith(".") for part in parts) or parts[-1].startswith("test_")
        ):
            continue
        if metadata.split()[0] not in (b"100644", b"100755"):
            raise ValueError(f"Runtime source is not a regular Git file: {path}")
        selected.append(path)
    if not set(REQUIRED) <= set(selected):
        raise ValueError("The selected commit lacks required runtime sources")
    with archive.open("wb") as output:
        subprocess.run([*git, "archive", "--format=tar.gz", commit, "--", *selected],
                       stdout=output, check=True, timeout=30)
    validation = archive.parent / "validation"
    extract_runtime(read_file(archive, MAX_ARCHIVE), validation)
    files = sorted(path.relative_to(validation).as_posix() for path in validation.rglob("*") if path.is_file())
    return {"commit": commit, "files": files}


def review_commit(repository, revision):
    """List the actual archive files for a commit without signing or publishing."""
    with TemporaryDirectory() as staged:
        return archive_commit(repository, revision, Path(staged) / "spinal-runtime.tar.gz")


def package_commit(repository, revision, version, destination, private_key):
    """Prepare a signed release from reviewed Git content, independent of the working tree."""
    with TemporaryDirectory() as staged:
        archive = Path(staged) / "spinal-runtime.tar.gz"
        contents = archive_commit(repository, revision, archive)
        publish(version, archive, destination, private_key)
    return {"version": version, "commit": contents["commit"], "files": len(contents["files"])}


def extract_runtime(data, directory):
    installed = 0
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        for index, member in enumerate(archive):
            parts = member.name.split("/")
            if (index >= MAX_ENTRIES or any(part in ("", ".", "..", ".git") for part in parts)
                    or not (member.isdir() or member.type in (tarfile.REGTYPE, tarfile.AREGTYPE))):
                raise ValueError("Runtime archive contains unsupported entries")
            destination = directory.joinpath(*PurePosixPath(member.name).parts)
            if member.isdir():
                destination.mkdir(parents=True, exist_ok=True)
                continue
            installed += member.size
            if member.size < 0 or installed > MAX_INSTALLED:
                raise ValueError("Runtime archive exceeds its installed size limit")
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, destination.open("xb") as output:
                shutil.copyfileobj(source, output)
            destination.chmod(0o600 | (member.mode & 0o100))
    if any(not (directory / filename).is_file() for filename in REQUIRED):
        raise ValueError("Runtime archive lacks required files")


def stage(version, read, public_key, destination, expected_sha256=None):
    payload = read("runtime.json", METADATA_SIZE)
    signature = read("runtime.sig", METADATA_SIZE)
    manifest = verify_manifest(payload, signature, public_key)
    if manifest["version"] != version:
        raise ValueError("The signed release does not match the requested version")
    if expected_sha256 is not None and manifest["sha256"] != expected_sha256:
        raise ValueError("The signed release changed after update check")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Choose a new runtime directory")
    data = read(manifest["archive"], manifest["size"])
    if len(data) != manifest["size"] or sha256(data).hexdigest() != manifest["sha256"]:
        raise ValueError("Runtime archive does not match the signed digest and size")
    with TemporaryDirectory(dir=destination.parent) as temporary:
        unpacked = Path(temporary) / "runtime"
        unpacked.mkdir(mode=0o700)
        extract_runtime(data, unpacked)
        receipt = unpacked / INSTALLED_RELEASE
        receipt.mkdir(mode=0o700)
        (receipt / "runtime.json").write_bytes(payload)
        (receipt / "runtime.sig").write_bytes(signature)
        (receipt / RECEIPT_ARCHIVE).write_bytes(data)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError("Runtime directory already exists")
        unpacked.rename(destination)
    return {"version": version, "runtime_root": str(destination.resolve())}


def extract_verified_candidate(receipt, public_key, version, expected_sha256, destination):
    manifest = verify_manifest(read_file(receipt / "runtime.json", METADATA_SIZE),
                               read_file(receipt / "runtime.sig", METADATA_SIZE), public_key)
    if manifest["version"] != version or manifest["sha256"] != expected_sha256:
        raise ValueError("Candidate version or digest changed")
    data = read_file(receipt / RECEIPT_ARCHIVE, manifest["size"])
    if len(data) != manifest["size"] or sha256(data).hexdigest() != manifest["sha256"]:
        raise ValueError("Candidate archive does not match the signed digest")
    extract_runtime(data, destination)


def check_update(runtime_root, read, public_key):
    remote = verify_manifest(read("runtime.json", METADATA_SIZE),
                             read("runtime.sig", METADATA_SIZE), public_key)
    installed = runtime_root / INSTALLED_RELEASE
    remote_version = remote["version"]
    result = {"candidate_version": remote_version, "candidate_sha256": remote["sha256"],
              "current_version": None, "status": "version_unknown"}
    if not installed.is_dir():
        return result
    current = verify_manifest(read_file(installed / "runtime.json", METADATA_SIZE),
                              read_file(installed / "runtime.sig", METADATA_SIZE), public_key)
    result["current_version"] = current["version"]
    if current["version"] == remote_version:
        result["status"] = "up_to_date" if current["sha256"] == remote["sha256"] else "release_changed"
        return result
    current_base, current_marker, _ = current["version"].split("+", 1)[0].partition("-")
    remote_base, remote_marker, _ = remote_version.split("+", 1)[0].partition("-")
    current_number = tuple(map(int, current_base.split(".")))
    remote_number = tuple(map(int, remote_base.split(".")))
    if remote_number < current_number or (remote_number == current_number and remote_marker and not current_marker):
        result["status"] = "older_release"
    elif not remote_marker and (remote_number > current_number or current_marker):
        result["status"] = "update_available"
    else:
        result["status"] = "review_release"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    signing = commands.add_parser("publish")
    signing.add_argument("version")
    signing.add_argument("archive", type=Path)
    signing.add_argument("destination", type=Path)
    signing.add_argument("--sign-with", type=Path, required=True)
    packaging = commands.add_parser("package-commit")
    packaging.add_argument("version")
    packaging.add_argument("revision")
    packaging.add_argument("destination", type=Path)
    packaging.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    packaging.add_argument("--sign-with", type=Path, required=True)
    review = commands.add_parser("review-commit")
    review.add_argument("revision")
    review.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    staging = commands.add_parser("stage")
    staging.add_argument("version")
    staging.add_argument("destination", type=Path)
    staging.add_argument("--verify-with", type=Path, required=True)
    staging.add_argument("--expected-sha256")
    sources = staging.add_mutually_exclusive_group(required=True)
    sources.add_argument("--from-directory", type=Path)
    sources.add_argument("--from-https")
    args = parser.parse_args()
    try:
        if args.command == "publish":
            publish(args.version, args.archive, args.destination, args.sign_with)
        elif args.command == "package-commit":
            print(json.dumps(package_commit(args.repo, args.revision, args.version,
                                            args.destination, args.sign_with)))
        elif args.command == "review-commit":
            print(json.dumps(review_commit(args.repo, args.revision)))
        else:
            if args.from_directory:
                def read(name, limit):
                    return read_file(args.from_directory / name, limit)
            else:
                read = HTTPSReleaseSource(args.from_https).read
            print(json.dumps(stage(args.version, read, args.verify_with, args.destination, args.expected_sha256)))
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
