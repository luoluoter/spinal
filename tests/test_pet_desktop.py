import shlex
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from apps.pet.desktop import execute, log_command


class DesktopLogsTest(unittest.TestCase):
    def test_default_for_existing_installations(self):
        self.assertEqual(log_command(None), 'tail -n 120 "$HOME/.local/share/body-otter-voice/runtime.log"')

    def test_remote_path_is_one_argument(self):
        path = "/srv/pet's logs/a $file.log"
        with TemporaryDirectory() as folder, patch("apps.pet.desktop.subprocess.run") as run:
            self.assertTrue(execute("logs", Path(folder), "pet-host", Path(folder) / "copy", path))
            ssh = run.call_args_list[0].args[0]
            self.assertEqual(ssh[-2], "pet-host")
            self.assertEqual(shlex.split(ssh[-1]), ["tail", "-n", "120", path])

    def test_reject_relative_or_multiline(self):
        for path in ["relative", "", "/var/log/a\nb", "/var/log/a\0"]:
            with self.assertRaises(ValueError):
                log_command(path)
