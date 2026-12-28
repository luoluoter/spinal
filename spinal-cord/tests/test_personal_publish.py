from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from app_publish import personal_key, sign
from app_library import verify_p256
import subprocess


class PersonalPublishTest(TestCase):
    def test_reuse_isolation_and_permissions(self):
        with TemporaryDirectory() as root:
            path = Path(root)
            key = personal_key(path / 'first')
            original = key.read_bytes()
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            self.assertEqual(personal_key(path / 'first').read_bytes(), original)
            other = personal_key(path / 'second')
            public = subprocess.check_output(['openssl', 'pkey', '-in', str(key), '-pubout'])
            verify_p256(public, sign(key, b'test'), b'test', 'signature invalid')
            with self.assertRaises(ValueError):
                verify_p256(public, sign(other, b'test'), b'test', 'signature invalid')
            key.chmod(0o644)
            with self.assertRaises(ValueError):
                personal_key(path / 'first')
            self.assertEqual(key.read_bytes(), original)
