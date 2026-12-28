"""Android Pi cache behavior without downloading a runtime or requiring an SDK."""
import hashlib
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from clients.mobile.tool.pi.android import verified_package


class PiCacheTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "nodejs-lts.deb"
        self.url = "https://example.invalid/node.deb"
        self.digest = hashlib.sha256(b"current").hexdigest()

    def test_refresh_then_reuse_without_network(self):
        self.path.write_bytes(b"previous")

        def download(command, *, check):
            self.assertTrue(check)
            self.assertEqual(command[-1], self.url)
            Path(command[command.index("-o") + 1]).write_bytes(b"current")
            self.assertEqual(self.path.read_bytes(), b"previous")

        with patch("subprocess.run", side_effect=download) as fetch:
            for _ in range(2):
                self.assertEqual(verified_package(self.path, self.url, self.digest), b"current")
        fetch.assert_called_once()
        self.assertEqual(self.path.read_bytes(), b"current")

    def test_bad_digest_or_interruption_never_poison_cache(self):
        for error in (ValueError, subprocess.CalledProcessError):
            with self.subTest(error=error):
                def download(command, *, check):
                    Path(command[command.index("-o") + 1]).write_bytes(b"partial")
                    if error is subprocess.CalledProcessError:
                        raise error(22, command)

                with patch("subprocess.run", side_effect=download), self.assertRaises(error):
                    verified_package(self.path, self.url, self.digest)
                self.assertEqual(list(self.path.parent.iterdir()), [])
