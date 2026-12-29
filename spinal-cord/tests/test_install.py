"""Exercise the actual loopback server without using the host profile or hardware."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("spinal_install", Path(__file__).resolve().parents[1] / "install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallTest(TestCase):
    def test_read_only_source_is_buildable_in_temporary_copy(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            sdk = root / "sdk/py"
            sdk.mkdir(parents=True)
            (root / "pyproject.toml").touch()
            sdk.chmod(0o555)

            def build(command, *, check, cwd=None):
                if cwd is None:
                    Path(command[-1]).mkdir()
                else:
                    copied = cwd / "sdk/py"
                    self.assertNotEqual(copied, sdk)
                    self.assertTrue(copied.stat().st_mode & 0o200)
                    (copied / "body_sdk.egg-info").mkdir()

            with (patch.object(installer, "ROOT", root), patch("shutil.which", return_value="uv"),
                  patch("subprocess.run", side_effect=build) as execute):
                installer.prepare(root / "cache")
            self.assertEqual(execute.call_count, 2)
            self.assertEqual(sdk.stat().st_mode & 0o777, 0o555)

    def test_disposable_install_stops_after_mcp_and_image_verification(self):
        with TemporaryDirectory() as directory:
            profile = Path(directory) / "空白 用户"
            args = SimpleNamespace(check=True, no_device_workers=True, port=None, codex=False)
            with patch.dict(os.environ, SPINAL_PROFILE_DIR=str(profile)), redirect_stdout(io.StringIO()) as output:
                installer.run(args)
            self.assertNotIn("http://", output.getvalue())
            port = installer.saved_port(profile / "roles.json")
            with socket.socket() as probe:
                self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)

    def test_collision_and_second_install_do_not_replace_another_service(self):
        with TemporaryDirectory() as directory, socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            reserved.listen()
            original = reserved.getsockname()[1]
            profile = Path(directory) / "profile"
            args = SimpleNamespace(check=False, no_device_workers=True, port=original, codex=False)
            started = []
            launch = subprocess.Popen

            def remember(*cmd, **kwargs):
                child = launch(*cmd, **kwargs)
                started.append(child)
                return child

            try:
                with (patch.dict(os.environ, SPINAL_PROFILE_DIR=str(profile)), redirect_stdout(io.StringIO()),
                      patch.object(installer.subprocess, "Popen", side_effect=remember)):
                    installer.run(args)
                    port = installer.saved_port(profile / "roles.json")
                    self.assertNotEqual(port, original)
                    args.port = None
                    with redirect_stdout(io.StringIO()) as current:
                        installer.run(args)
                    self.assertNotIn("缺少", current.getvalue())
                    with (patch("check_upgrade.list_mcp_tools", return_value={"first_signal": {}}),
                          redirect_stdout(io.StringIO()) as legacy):
                        installer.run(args)
                    self.assertIn("virtual_scene", legacy.getvalue())
                    self.assertIn("已连接脊髓", legacy.getvalue())
                    with (patch("check_upgrade.list_mcp_tools", side_effect=ValueError("unavailable")),
                          redirect_stdout(io.StringIO()) as unavailable):
                        installer.run(args)
                    self.assertIn("暂时无法读取", unavailable.getvalue())
                    self.assertIn("已连接脊髓", unavailable.getvalue())
                    self.assertEqual(len(started), 1)
                    self.assertEqual(installer.saved_port(profile / "roles.json"), port)
                    self.assertIsNone(installer.verify(port, "different-profile"))
            finally:
                for child in started:
                    child.terminate()
                    child.wait(timeout=10)

    def test_preserve_conflicting_codex_configuration(self):
        existing = [{"name": "spinal", "enabled": True, "transport": {"url": "http://127.0.0.1:9011/mcp"}}]
        with (patch("shutil.which", return_value="codex"),
              patch("subprocess.check_output", return_value=json.dumps(existing)),
              patch("subprocess.run") as add):
            installer.codex_register(existing[0]["transport"]["url"])
            with self.assertRaisesRegex(ValueError, "未替换"):
                installer.codex_register("http://127.0.0.1:9012/mcp")
            add.assert_not_called()
