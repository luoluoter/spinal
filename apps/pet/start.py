"""Start Water Otter Post Office and reuse the local Spinal Cord service."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener
import webbrowser


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "spinal-cord/runtime"))
from user_profile import default_settings_path, saved_port, initialize

OPENER = build_opener(ProxyHandler({}))


def ready(url):
    try:
        with OPENER.open(url, timeout=1) as response:
            result = json.load(response)
        return "lcds" in result and "boards" in result
    except HTTPError as error:
        raise RuntimeError(f"端口上已有服务，宠物入口返回 HTTP {error.code}。升级或重启现有脊髓后再启动。") from error
    except (URLError, TimeoutError):
        return False
    except ValueError as error:
        raise RuntimeError("端口上已有其他服务，请先检查现有服务") from error


def environment(path):
    python = path / "bin" / "python"
    if not python.exists():
        if sys.version_info >= (3, 10):
            subprocess.run([sys.executable, "-m", "venv", str(path)], check=True)
        else:
            user_uv = Path.home() / ".local/bin/uv"
            uv = shutil.which("uv") or (str(user_uv) if user_uv.is_file() else None)
            if not uv:
                raise RuntimeError("需要 Python 3.10+ 或 uv，以创建运行环境")
            subprocess.run([uv, "venv", "--seed", "--python", "3.12", str(path)], check=True)
    check = subprocess.run([str(python), "-c", "import body, serial, uvicorn, starlette, PIL, numpy, jsonschema"],
                           capture_output=True)
    if check.returncode:
        subprocess.run([str(python), "-m", "pip", "install", "-e", f"{ROOT}[service]"], check=True)
    return python


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--settings", type=Path, help="Use an alternate organ registry")
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    settings = args.settings or default_settings_path()
    identity = initialize(settings)
    if args.port is None:
        args.port = saved_port(settings)
    if not 1 <= args.port <= 65535:
        parser.error("端口超出范围")
    base = f"http://127.0.0.1:{args.port}/apps/pet/"
    status_url = base + "api/status"
    try:
        if not ready(status_url):
            support = settings.parent
            python = environment(ROOT / "spinal-cord/.pet-venv")
            if not ready(status_url):
                command = [str(python), str(ROOT / "spinal-cord/runtime/server.py"),
                           "--no-mcp", "--port", str(args.port), "--settings",
                           str(settings.resolve())]
                log_path = support / f"pet-{args.port}.log"
                with log_path.open("ab") as log:
                    service = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL,
                                               stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                for _ in range(75):
                    if ready(status_url):
                        break
                    if service.poll() is not None:
                        raise RuntimeError(f"脊髓启动失败，日志：{log_path}")
                    time.sleep(.2)
                else:
                    service.terminate()
                    raise RuntimeError(f"脊髓启动超时，日志：{log_path}")
        probe = subprocess.run([sys.executable, str(ROOT / "spinal-cord/command.py"),
                                "hippocampus_status", "--port", str(args.port), "--settings", str(settings)],
                               capture_output=True)
        if probe.returncode or json.loads(probe.stdout).get("profile_id") != identity:
            raise RuntimeError("端口上的服务未使用当前海马体，请核对服务和端口")
        with OPENER.open(status_url, timeout=2) as response:
            devices = json.load(response)
        url = base + "?walk=1&hardware=1"
        if not args.no_open:
            webbrowser.open(url)
        print(json.dumps({"url": url, "lcds": devices["lcds"], "boards": devices["boards"]},
                         ensure_ascii=False))
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
