"""A Mac-side helper that opens fixed targets requested by the pet."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys
import time
from urllib.request import Request, urlopen


def call(port, operation, arguments):
    request = Request(f"http://127.0.0.1:{port}/v1/commands/{operation}",
                      data=json.dumps(arguments).encode(),
                      headers={"Content-Type": "application/json", "X-Spinal-Command": "1"})
    with urlopen(request, timeout=2) as response:
        return json.load(response)


def log_command(path):
    if path is None:
        return 'tail -n 120 "$HOME/.local/share/body-otter-voice/runtime.log"'
    if not path.startswith("/") or any(c in path for c in "\r\n\0"):
        raise ValueError("Expected an absolute remote log path")
    return "tail -n 120 " + shlex.quote(path)


def execute(action, root, log_host, log_copy, log_path=None):
    if action == "folder":
        command = ["/usr/bin/open", str(root)]
    elif action == "logs":
        with log_copy.open("wb") as output:
            subprocess.run(
                ["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3",
                 log_host, log_command(log_path)],
                stdout=output, check=True, timeout=5,
            )
        command = ["/usr/bin/open", "-a", "TextEdit", str(log_copy)]
    else:
        return False
    subprocess.run(command, check=True, timeout=4)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True, help="Local port forwarded to the pet service")
    parser.add_argument("--log-host", required=True, help="SSH destination for the fixed pet log")
    parser.add_argument("--log-path", help="Absolute runtime log path on the SSH host")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("This helper requires macOS")
    if args.log_host.startswith("-"):
        parser.error("Invalid SSH destination")
    try:
        log_command(args.log_path)
    except ValueError as error:
        parser.error(str(error))
    log_dir = Path.home() / "Library" / "Logs" / "Body"
    log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    log_copy = log_dir / "pet-runtime.log"
    while True:
        try:
            job = call(args.port, "pet_desktop_next", {})
            if job:
                try:
                    ok = execute(job["action"], args.root, args.log_host, log_copy, args.log_path)
                except (OSError, subprocess.SubprocessError):
                    ok = False
                call(args.port, "pet_desktop_complete", {"id": job["id"], "ok": ok})
                print(job["action"], "opened" if ok else "failed", flush=True)
        except (OSError, ValueError, KeyError):
            time.sleep(1.5)
        time.sleep(.4)


if __name__ == "__main__":
    main()
