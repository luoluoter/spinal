"""Install a user-local Spinal MCP from this checkout, then verify a real session."""
import argparse
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = HERE / "runtime"
if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, str(RUNTIME))
from user_profile import default_settings_path, initialize, pending_activation, register_service, saved_port


def prepare(cache):
    """Install outside both the source tree and the profile copied during upgrades."""
    digest = sha256((ROOT / "pyproject.toml").read_bytes())
    for source in sorted((ROOT / "sdk/py").rglob("*.py")):
        digest.update(source.relative_to(ROOT).as_posix().encode())
        digest.update(source.read_bytes())
    env = cache / ("py312-" + digest.hexdigest()[:16])
    python = env / "bin/python"
    marker = env / ".spinal-ready"
    if marker.is_file() and python.is_file():
        return python
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    uv = shutil.which("uv")
    if uv:
        create = [uv, "venv", "--quiet", "--python", "3.12", str(env)]
        install = [uv, "pip", "install", "--quiet", "--python", str(python)]
    else:
        interpreter = sys.executable if sys.version_info[:2] == (3, 12) else shutil.which("python3.12")
        if not interpreter:
            raise ValueError("需要 Python 3.12 或 uv。请让 Agent 安装 uv 后重试。")
        create = [interpreter, "-m", "venv", str(env)]
        install = [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    if not python.is_file():
        subprocess.run(create, check=True)
    # setuptools writes build/ and *.egg-info. Unpacked sources may be read-only.
    with TemporaryDirectory() as directory:
        project = Path(directory)
        shutil.copyfile(ROOT / "pyproject.toml", project / "pyproject.toml")
        sdk = project / "sdk/py"
        shutil.copytree(ROOT / "sdk/py", sdk, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
        # copytree preserves read-only modes. setuptools creates its egg-info here.
        sdk.chmod(0o700)
        subprocess.run([*install, ".[service,mcp,provision]"], cwd=project, check=True)
    marker.touch()
    return python


def verify(port, expected, *, check_scenes=False, reused=False):
    import httpx
    from check_upgrade import list_mcp_tools, open_mcp

    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False) as client:
        _, rpc = open_mcp(client)

        def call(name, **arguments):
            reply, _ = rpc("tools/call", {"name": name, "arguments": arguments})
            if reply.get("isError"):
                raise ValueError(f"工具调用失败 {name}")
            return reply.get("structuredContent") or json.loads(reply["content"][0]["text"])

        profile = call("hippocampus_status")
        if profile.get("profile_id") != expected or profile.get("port") != port or not profile.get("mcp_enabled"):
            return None
        inventory = call("list_organs")
        call("list_capabilities")
        result = call("first_signal", mood="love")
        if (result.get("verified") is not True or result.get("simulated") is not True
                or (result.get("width"), result.get("height")) != (320, 172)
                or result.get("mood") != "love"
                or result.get("url") != f"http://127.0.0.1:{port}/first-signal/?mood=love"):
            raise ValueError("虚拟屏回执不完整")
        image = client.get("/first-signal/love.png")
        image.raise_for_status()
        if result.get("sha256") != sha256(image.content).hexdigest():
            raise ValueError("虚拟屏与 MCP 回执不一致")
        if reused:
            # A previous runtime can still serve the first signal. Report missing examples
            # without stopping the user's working service or starting a second one.
            try:
                missing = {"virtual_camera", "virtual_display", "virtual_sensor", "virtual_scene"} - list_mcp_tools(rpc).keys()
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                print("已核对虚拟屏，暂时无法读取当前服务的工具清单。")
            else:
                if missing:
                    print("沿用已登记的脊髓，未替换服务。体验全部场景前请先升级，当前缺少", ", ".join(sorted(missing)))
        if check_scenes:
            for scene in ("note", "agenda", "pet", "price"):
                preview = call("virtual_scene", scene=scene, step=1)
                channels = {"note": {"camera"}, "price": {"camera", "display"}}.get(scene, {"display"})
                if (preview.get("simulated") is not True or preview.get("verified") is not True
                        or set(preview.get("images", {})) != channels):
                    raise ValueError(f"场景回执不完整 {scene}")
                for channel in channels:
                    png = client.get(f"/first-signal/scenes/{scene}/1/{channel}.png")
                    png.raise_for_status()
                    if preview["images"][channel]["sha256"] != sha256(png.content).hexdigest():
                        raise ValueError(f"场景画面与 MCP 回执不一致 {scene}")
            if call("list_organs") != inventory:
                raise ValueError("虚拟演示改变了设备清单")
        return result["url"]


def codex_register(endpoint):
    codex = shutil.which("codex")
    if not codex:
        raise ValueError("找不到 Codex 命令。请将上面的 MCP 地址登记到你的 Agent。")

    def entries():
        return json.loads(subprocess.check_output([codex, "mcp", "list", "--json"], text=True))

    def connected(servers):
        return any(s["enabled"] and s["transport"].get("url") == endpoint for s in servers)

    servers = entries()
    if connected(servers):
        return
    if any(s["name"] == "spinal" for s in servers):
        raise ValueError("Codex 的 spinal 名称已被占用，未替换已有配置。请为新机体另选名称。")
    subprocess.run([codex, "mcp", "add", "spinal", "--url", endpoint], stdout=subprocess.DEVNULL, check=True)
    if not connected(entries()):
        raise ValueError("Codex 未返回新登记的 MCP 地址")


def run(args):
    import httpx

    settings = default_settings_path()
    expected = initialize(settings)
    restored = pending_activation(settings)
    registered = not restored and (settings.parent / "hippocampus/mcp.json").exists()
    port = 0 if args.check or restored else saved_port(settings)
    if args.port is not None:
        if registered and args.port not in (0, port):
            raise ValueError("当前用户已登记其他端口。请使用独立的 SPINAL_PROFILE_DIR。")
        if not registered:
            port = args.port
    url = None
    process = None
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", port))
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
            if registered:
                try:
                    url = verify(port, expected, reused=True)
                except (httpx.HTTPError, ValueError, KeyError):
                    raise ValueError("已登记的服务未通过验证，请先检查其状态或版本。")
            if not url:
                listener.bind(("127.0.0.1", 0))
        if not url:
            listener.listen()
            port = listener.getsockname()[1]
            command = [sys.executable, str(RUNTIME / "server.py"), "--settings", str(settings), "--port", str(port)]
            if args.check or args.no_device_workers:
                command.append("--no-device-workers")
            fd = listener.fileno()
            process = subprocess.Popen([*command, "--listen-fd", str(fd)], cwd=ROOT, pass_fds=(fd,),
                                       start_new_session=True, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            listener.close()
            keep = False
            try:
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise ValueError("服务启动失败，请检查依赖和用户目录。")
                    try:
                        url = verify(port, expected, check_scenes=args.check)
                        break
                    except httpx.TransportError:
                        time.sleep(.1)
                if not url:
                    raise ValueError("本机服务身份核验失败")
                register_service(settings, port)
                keep = not args.check
            finally:
                if not keep:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
    if args.check:
        print("通过。已核对临时海马体、MCP、320 × 172 虚拟屏和四个示例场景。测试服务已停止。")
        return
    endpoint = f"http://127.0.0.1:{port}/mcp"
    print("已连接脊髓 MCP", endpoint)
    print("打开虚拟屏", url)
    if process:
        print("如需开机自启，请让 Agent 使用以下服务命令")
        print(shlex.join(command))
    if args.codex:
        codex_register(endpoint)
        print("Codex 已登记。新会话中可以直接说「让虚拟屏亮起来」。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Run a disposable end-to-end test without devices")
    parser.add_argument("--no-device-workers", action="store_true", help="Start without scanning devices")
    parser.add_argument("--codex", action="store_true", help="Register this endpoint in Codex")
    parser.add_argument("--port", type=int, help="Preferred first-start port, 0 selects a free one")
    parser.add_argument("--prepared", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.check and (args.codex or args.port is not None):
        parser.error("--check 使用临时端口且不会修改 Codex 配置")
    if args.port is not None and not 0 <= args.port <= 65535:
        parser.error("端口必须为 0 到 65535")
    if os.name != "posix":
        parser.error("此安装器支持 macOS 和 Linux")
    if args.prepared:
        import httpx
        try:
            return run(args)
        except httpx.HTTPError as error:
            raise ValueError("本机 MCP 通信失败，请确认服务已启动且版本兼容。") from error
    print("正在准备脊髓 MCP。首次运行需要联网安装依赖。", flush=True)
    with TemporaryDirectory(prefix="spinal-") as directory:
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        cache = Path.home() / ".local/share/spinal/runtimes"
        if args.check:
            cache = Path(directory)
            env["SPINAL_PROFILE_DIR"] = str(cache / "profile")
        python = prepare(cache)
        return subprocess.call([str(python), str(HERE / "install.py"), "--prepared", *sys.argv[1:]], env=env)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
