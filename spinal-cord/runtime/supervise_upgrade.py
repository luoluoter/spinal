"""Trial a prepared Spinal checkout, with startup fallback on the same port."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
import shutil
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time
import tarfile
from uuid import uuid4

import httpx

from check_upgrade import COMPATIBLE_CHANGES, REPOSITORY, compare_contract, probe_mcp
from runtime_release import HTTPSReleaseSource, VERSION, stage


def preflight(slot, settings):
    check = Path(__file__).with_name("check_upgrade.py")
    output = subprocess.run([slot["python"], "-E", str(check), "--runtime-root", slot["root"],
                             "--settings", str(settings)], check=True, capture_output=True, timeout=30)
    return json.loads(output.stdout)


def compatible(available, baseline):
    differences = compare_contract(available, baseline)
    return not any(value for key, value in differences.items() if key not in COMPATIBLE_CHANGES)


@contextmanager
def launch(slot, settings, listener, port, no_device_workers):
    script = Path(slot["root"]) / "spinal-cord" / "runtime" / "server.py"
    argv = [slot["python"], str(script), "--settings", str(settings), "--port", str(port),
            "--listen-fd", str(listener.fileno())]
    if no_device_workers:
        argv.append("--no-device-workers")
    environment = os.environ.copy()
    sdk = str(Path(slot["root"]) / "sdk" / "py")
    environment["PYTHONPATH"] = sdk
    process = subprocess.Popen(argv, cwd=slot["root"], env=environment, pass_fds=(listener.fileno(),))
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def saved_ids(settings):
    def read_map(path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    organs = read_map(settings.with_name(f"{settings.stem}-organs.json"))
    apps = read_map(settings.with_name("app-library") / "catalog.json")
    return {f"organ:{key}" for key, record in organs.items() if record["kind"] != "gateway"}, set(apps)


def wait_for_mcp(process, port, baseline, expected, seconds):
    deadline = time.monotonic() + seconds
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=0.5, trust_env=False) as client:
        while process.poll() is None and time.monotonic() < deadline:
            try:
                protocol, tools, devices, apps, workflows = probe_mcp(client)
            except (httpx.HTTPError, OSError, ValueError, KeyError):
                time.sleep(0.1)
                continue
            device_ids = {device.get("identity") for device in devices}
            app_ids = {app["id"] for app in apps}
            report = {**baseline, "protocol": protocol, "tools": tools, "saved_apps": len(apps),
                      "saved_device_ids": sorted(expected[0] & device_ids),
                      "saved_app_ids": sorted(app_ids),
                      "saved_workflow_revisions": {row["id"]: row["revision"] for row in workflows}}
            if not compatible(report, baseline) or not expected[0] <= device_ids or app_ids != expected[1]:
                raise ValueError("Live MCP does not expose the expected contract or registered devices")
            if process.poll() is None:
                return
    raise ValueError("Runtime exited or did not pass MCP startup checks")


def verify_rollback_launch(slot, settings, baseline, seconds):
    """Prove the fallback can actually launch under this supervisor before activation."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        with launch(slot, settings, listener, port, no_device_workers=True) as child:
            wait_for_mcp(child, port, baseline, saved_ids(settings), seconds)


def write_selection(path, active, previous):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as pending:
        staged = Path(pending.name)
        try:
            json.dump({"active": active, "previous": previous}, pending)
            pending.flush()
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)



def copy_profile(settings, destination):
    source = settings.parent.resolve()
    destination = destination.parent.resolve() / destination.name
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError("Trial profile must be separate from the active settings directory")
    if os.path.lexists(destination):
        raise FileExistsError("Choose a new trial profile directory")
    with TemporaryDirectory(dir=destination.parent) as temporary:
        staged = Path(temporary) / "profile"
        # Preserve links only in staging, then reject them without reading their targets.
        shutil.copytree(source, staged, symlinks=True)
        if any(item.is_symlink() for item in staged.rglob("*")):
            raise ValueError("Trial profile cannot contain symbolic links")
        staged.chmod(0o700)
        if os.path.lexists(destination):
            raise FileExistsError("Trial profile directory already exists")
        staged.rename(destination)
    return destination / settings.name

def run(args):
    active = {"root": str(args.current_root.resolve()), "python": str(args.current_python.absolute())}
    candidate = None
    if args.candidate_root:
        candidate = {"root": str(args.candidate_root.resolve()), "python": str(args.candidate_python.absolute())}
    selection = args.selection.resolve()
    if not args.settings.parent.is_dir():
        raise ValueError("Settings directory does not exist")
    with selection.with_suffix(".lock").open("a") as lock, socket.socket() as listener:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = None
        if selection.exists():
            saved = json.loads(selection.read_text(encoding="utf-8"))
            active, previous = saved["active"], saved.get("previous")
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", args.port))
        listener.listen()
        port = listener.getsockname()[1]
        startup_errors = (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError)

        def settings_for(slot):
            return Path(slot.get("settings", args.settings))

        def serve(slot, contract, state, select=None):
            settings = settings_for(slot)
            expected = saved_ids(settings)
            with launch(slot, settings, listener, port, args.no_device_workers) as child:
                wait_for_mcp(child, port, contract, expected, args.startup_timeout)
                if select is not None:
                    write_selection(selection, *select)
                print(f"{state} port={port}", flush=True)
                return child.wait()

        def recover():
            print("active runtime failed; trying recorded previous runtime", file=sys.stderr, flush=True)
            return serve(previous, preflight(previous, settings_for(previous)), "rolled_back", (previous, None))

        try:
            baseline = preflight(active, settings_for(active))
        except startup_errors:
            if previous is None:
                raise
            return recover()

        activated = False
        upgrade_requested = bool(candidate or args.release_source)
        if upgrade_requested:
            active_settings = settings_for(active)
            try:
                with TemporaryDirectory() as verification:
                    inspect_settings = copy_profile(active_settings, Path(verification) / "profile")
                    verify_rollback_launch(active, inspect_settings, baseline, args.startup_timeout)
            except startup_errors as error:
                raise ValueError("No verified rollback runtime; candidate was not activated") from error
            try:
                if args.release_source:
                    release = HTTPSReleaseSource(args.release_source)
                    staged = stage(args.release_version, release.read, args.release_public_key, args.stage_root,
                                   args.release_expected_sha256)
                    candidate = {"root": staged["runtime_root"], "python": str(args.candidate_python.absolute())}
                trial_profile = args.trial_profile or active_settings.parent.with_name(
                    f"{active_settings.parent.name}-trial-{uuid4().hex}"
                )
                trial_settings = copy_profile(active_settings, trial_profile)
                candidate["settings"] = str(trial_settings)
                if not compatible(preflight(candidate, trial_settings), baseline):
                    raise ValueError("Candidate contract differs")
                expected = saved_ids(active_settings)
                with launch(candidate, trial_settings, listener, port, args.no_device_workers) as child:
                    wait_for_mcp(child, port, baseline, expected, args.startup_timeout)
                    old_slot = {**active, "settings": str(active_settings)}
                    write_selection(selection, candidate, old_slot)
                    activated = True
                    print(f"activated port={port}", flush=True)
                    code = child.wait()
                if code == 0:
                    return 0
                print(f"candidate exited with status {code}; starting previous runtime",
                      file=sys.stderr, flush=True)
            except startup_errors as error:
                print(f"candidate rejected ({type(error).__name__}); starting previous runtime",
                      file=sys.stderr, flush=True)

        try:
            code = serve(active, baseline, "rolled_back" if upgrade_requested else "ready",
                         (active, previous) if activated else None)
        except startup_errors:
            if previous is None:
                raise
            return recover()
        if not code:
            return code
        if previous is not None:
            return recover()
        print(f"runtime exited with status {code}; restarting once on the same port",
              file=sys.stderr, flush=True)
        return serve(active, baseline, "restarted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=lambda value: Path(value).resolve(), required=True)
    parser.add_argument("--selection", type=Path, required=True)
    parser.add_argument("--current-root", type=Path, default=REPOSITORY)
    parser.add_argument("--current-python", type=Path, default=Path(sys.executable))
    candidate = parser.add_mutually_exclusive_group()
    candidate.add_argument("--candidate-root", type=Path)
    candidate.add_argument("--release-source", help="Trusted HTTPS runtime release directory")
    parser.add_argument("--release-version")
    parser.add_argument("--release-expected-sha256", help="Archive digest returned by the update check")
    parser.add_argument("--release-public-key", type=lambda value: Path(value).resolve())
    parser.add_argument("--stage-root", type=lambda value: Path(value).resolve())
    parser.add_argument("--trial-profile", type=lambda value: Path(value).absolute(),
                        help="choose the new private profile directory (default: a sibling of the active profile)")
    parser.add_argument("--candidate-python", type=Path, default=Path(sys.executable))
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--startup-timeout", type=float, default=10)
    parser.add_argument("--no-device-workers", action="store_true")
    args = parser.parse_args()
    if args.release_source:
        if (not args.release_version or len(args.release_version) > 80 or not VERSION.fullmatch(args.release_version)
                or not args.release_public_key or not args.stage_root):
            parser.error("HTTPS staging requires a version, trusted public key and new stage directory")
        if args.release_expected_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", args.release_expected_sha256):
            parser.error("Expected release digest must be a lowercase SHA-256")
    elif any(value is not None for value in (args.release_version, args.release_public_key,
                                             args.stage_root, args.release_expected_sha256)):
        parser.error("Release options require --release-source")
    if args.trial_profile and not (args.candidate_root or args.release_source):
        parser.error("Trial profile requires a candidate")
    if not 0 <= args.port <= 65535 or not 0 < args.startup_timeout <= 60:
        parser.error("Invalid port or startup timeout")

    def interrupted(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    try:
        return run(args)
    except KeyboardInterrupt:
        return 0
    except ValueError as error:
        parser.exit(1, f"Runtime launcher failed: {error}\n")
    except (OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Runtime launcher failed: {type(error).__name__}\n")


if __name__ == "__main__":
    sys.exit(main())
