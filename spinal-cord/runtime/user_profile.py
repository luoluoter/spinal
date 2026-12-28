"""One local account per Spinal settings directory. No hardware imports."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4


def default_settings_path():
    profile = os.environ.get("SPINAL_PROFILE_DIR")
    if profile is not None:
        directory = Path(profile)
        if not directory.is_absolute():
            raise ValueError("SPINAL_PROFILE_DIR must be an absolute path")
        return directory / "roles.json"
    return legacy_settings_path()


def legacy_settings_path():
    home = Path.home()
    legacy = home / "Library/Application Support/Spinal Cord/roles.json"
    if sys.platform != "linux" or legacy.parent.is_dir():
        return legacy
    config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    return (config if config.is_absolute() else home / ".config") / "spinal" / "roles.json"


def write_private_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        pending = Path(file.name)
        try:
            json.dump(value, file, ensure_ascii=False)
            file.flush()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def _create_once(path, data):
    # Publish a complete file without replacing a concurrent first install.
    if path.is_symlink():
        raise ValueError("Refusing a linked profile file")
    if path.exists():
        if not path.is_file():
            raise ValueError("Invalid profile file")
        return
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8") as tmp:
        json.dump(data, tmp)
        tmp.flush()
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            pass


def profile_id(settings):
    path = settings.parent / "hippocampus" / "identity.json"
    identity = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(identity, dict) or identity.get("version") != 1
            or identity.get("settings") != settings.name or not isinstance(identity.get("profile_id"), str)):
        raise ValueError("Invalid hippocampus identity or mismatched settings")
    return str(UUID(identity["profile_id"]))


def _import_catalog(source, destination):
    data = json.loads(source.read_text(encoding="utf-8"))
    # Retain the meaning of paths relative to the old catalog, including keys.
    def rebase(entry, fields):
        for field in fields:
            if isinstance(entry.get(field), str) and entry[field]:
                entry[field] = str(source.parent / entry[field])

    catalog = data.get("release_catalog", {})
    rebase(catalog, ["public_key"] if "base_url" in catalog else ["public_key", "manifest", "signature"])
    for device in data.get("devices", {}).values():
        rebase(device, ["signing_key"])
    for release in data.get("releases", []):
        rebase(release, ["image"])
    _create_once(destination, data)


def initialize(settings):
    root = settings.parent.resolve()
    repository = Path(__file__).resolve().parents[2]
    if root == repository or repository in root.parents or root == Path.home() or root == Path(root.anchor):
        raise ValueError("Choose a dedicated user profile outside the source tree")
    if settings.is_symlink():
        raise ValueError("Refusing a linked settings file")
    meta = root / "hippocampus"
    for directory in (root, meta):
        if directory.is_symlink():
            raise ValueError("Refusing a linked profile directory")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Keep the user tree private, including a pre-existing dedicated legacy root.
    if hasattr(os, "getuid") and root.stat().st_uid != os.getuid():
        raise ValueError("Profile belongs to another account")
    if root == legacy_settings_path().parent.resolve():
        root.chmod(0o700)
    meta.chmod(0o700)
    if (not (meta / "identity.json").exists() and "SPINAL_PROFILE_DIR" not in os.environ
            and settings.resolve() == legacy_settings_path().resolve()):
        # Only the original default profile can adopt the pre-profile catalog.
        legacy = Path.home() / ".config/body/firmware.json"
        if legacy.is_file() and not (root / "firmware.json").exists():
            _import_catalog(legacy, root / "firmware.json")
    _create_once(meta / "identity.json",
                 {"version": 1, "profile_id": str(uuid4()), "settings": settings.name})
    identity = profile_id(settings)
    for name in ("trust", "releases", "photos", "history", "app-library", "workflow-runs", "profile-backups"):
        directory = root / name
        if directory.is_symlink():
            raise ValueError("Refusing a linked profile directory")
        directory.mkdir(mode=0o700, exist_ok=True)
    _create_once(meta / "deployment.json", {"version": 1, "hosts": {}})
    return identity


def pending_activation(settings):
    return os.path.lexists(settings.parent / "hippocampus/pending-activation")


def saved_port(settings):
    if pending_activation(settings):
        raise ValueError("恢复的机体尚未启动。使用安装器为它重新登记本机服务。")
    try:
        entry = json.loads((settings.parent / "hippocampus/mcp.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 8767
    if (not isinstance(entry, dict) or entry.get("profile_id") != profile_id(settings)
            or type(entry.get("port")) is not int or not 1 <= entry["port"] <= 65535):
        raise ValueError("Invalid MCP registration")
    return entry["port"]


def register_service(settings, port):
    write_private_json(settings.parent / "hippocampus/mcp.json",
                       {"profile_id": profile_id(settings), "port": port,
                        "endpoint": f"http://127.0.0.1:{port}/mcp"})
    (settings.parent / "hippocampus/pending-activation").unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path)
    args = parser.parse_args()
    settings = args.settings or default_settings_path()
    print(json.dumps({"profile_id": initialize(settings), "port": saved_port(settings)}))
