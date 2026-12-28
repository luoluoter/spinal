"""Offline signer tests. Run with spinal-cord/.mcp-venv/bin/python -B this_file.py."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

import ink_signer
from app_library import AppLibrary, publisher_fingerprint
from app_publish import personal_key
from user_profile import initialize, register_service

SIGNER = Path(ink_signer.__file__)
HARDWARE = "0123456789ab"


def drawing():
    # Match the Dart compiler's single segment layout without shipping an ELF.
    segment = struct.pack("<8I", 1, 84, 84, 84, 96, 96, 5, 4)
    header = struct.pack("<HHIIIIIHHHHHH", 3, 94, 1, 84, 52, 200, 0x300, 52, 32, 1, 40, 3, 2)
    return base64.b64encode(b"\x7fELF\x01\x01\x01" + bytes(9) + header + segment + bytes(236)).decode()


class SigningTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.meta = self.root / "hippocampus"
        self.key = self.meta / "app-owner.pem"
        settings = self.root / "roles.json"
        profile = initialize(settings)
        register_service(settings, 12345)
        self.request = dict(op="identity", port=12345, profile_id=profile, hardware_id=HARDWARE)
        env = patch.dict(os.environ, SPINAL_PROFILE_DIR=str(self.root))
        env.start()
        self.addCleanup(env.stop)

    def run_helper(self, request, script=SIGNER):
        data = request if isinstance(request, bytes) else json.dumps(request).encode()
        reply = subprocess.run([sys.executable, "-IB", script], input=data,
                               capture_output=True, check=True, timeout=10)
        self.assertEqual(reply.stderr, b"")
        self.assertNotIn(b"PRIVATE KEY", reply.stdout)
        self.assertNotIn(str(self.root).encode(), reply.stdout)
        return json.loads(reply.stdout)

    def sign_args(self):
        return dict(self.request, op="sign", **ink_signer.handle(self.request),
                    app="today", firmware="0.5.36", release=2, elf=drawing())

    def test_package_import_and_retry(self):
        runtime = self.root / "source/spinal-cord/runtime"
        runtime.mkdir(parents=True)
        for f in [SIGNER] + [ink_signer.RUNTIME / name for name in
                             ("app_library.py", "app_publish.py", "user_profile.py")]:
            shutil.copy(f, runtime)
        request = self.sign_args()
        bundle = self.run_helper(request, runtime / SIGNER.name)["bundle"]
        self.assertTrue(bundle["id"].startswith("pi-ee05-"))
        self.assertLessEqual(len(bundle["id"]), 63)
        self.assertEqual(publisher_fingerprint(bundle["publisher"]), request["fingerprint"])
        library = AppLibrary(self.root / "app-library")
        self.assertEqual(library.import_bundle(bundle)["result"], "imported")
        repeated = self.run_helper(request)["bundle"]
        self.assertEqual(repeated, bundle)
        self.assertEqual(library.import_bundle(repeated)["result"], "present")
        for changes in [{"app": "calendar"}, {"release": 3}, {"firmware": "0.5.36-rc1"}]:
            other = ink_signer.handle({**request, **changes})["bundle"]
            self.assertNotEqual(other["id"], bundle["id"])
            library.import_bundle(other)
        with self.assertRaises(ValueError):
            library.import_bundle({**bundle, "metadata": {**bundle["metadata"], "release": 15}})

    def test_single_key_for_concurrent_initialization(self):
        with ThreadPoolExecutor(max_workers=4) as workers:
            ids = list(workers.map(ink_signer.handle, [self.request] * 8))
        self.assertEqual(len(set(row["fingerprint"] for row in ids)), 1)
        self.assertEqual(self.key.stat().st_mode & 0o777, 0o600)
        another = ink_signer.handle(dict(self.request, hardware_id="0123456789ac"))
        self.assertEqual(another, ids[0])

    def test_explicit_owner_and_loss(self):
        identity = ink_signer.handle(self.request)
        profile = self.root / "configured"
        old_key = personal_key(profile)
        (self.root / "app-owners.json").write_text(json.dumps({HARDWARE: {"profile": str(profile)}}))
        explicit = ink_signer.handle(self.request)
        self.assertNotEqual(explicit, identity)
        changed = self.sign_args()
        self.assertIn("bundle", self.run_helper(changed))
        old_key.unlink()
        self.assertIn("error", self.run_helper(self.request))
        self.assertFalse(old_key.exists())

    def test_reject_registration_change_before_creation(self):
        for changes in [{"profile_id": "00000000-0000-4000-8000-000000000001"},
                        {"port": 14}, {"port": True}, {"path": str(self.key)}]:
            self.assertIn("error", self.run_helper({**self.request, **changes}))
        pending = self.meta / "pending-activation"
        pending.touch()
        self.assertIn("error", self.run_helper(self.request))
        pending.unlink()
        mcp = self.meta / "mcp.json"
        mcp.write_text(json.dumps({**json.loads(mcp.read_text()), "endpoint": "http://example.invalid/"}))
        self.assertIn("error", self.run_helper(self.request))
        self.assertFalse(self.key.exists())

    def test_reject_unreviewed_key_and_content(self):
        request = self.sign_args()
        for changes in [{"fingerprint": "0" * 64}, {"app": "wallpaper"}, {"app": "reader"},
                        {"elf": "invalid"}, {"elf": "A" * 6000}, {"elf": drawing()[:-40]},
                        {"release": True}, {"release": 0}, {"release": 2**32},
                        {"firmware": "x\ny"}, {"admin_key": "ignored"}]:
            with self.subTest(fields=list(changes)):
                self.assertIn("error", self.run_helper({**request, **changes}))
        self.key.unlink()
        self.assertIn("error", self.run_helper(request))
        self.assertFalse(self.key.exists())
        self.assertIn("error", self.run_helper(b"?" * 17000))

    def test_reject_linked_and_exposed_files(self):
        request = self.sign_args()
        self.key.chmod(0o644)
        self.assertIn("error", self.run_helper(request))
        self.key.chmod(0o600)
        original = self.root / "elsewhere"
        self.key.rename(original)
        self.key.symlink_to(original)
        self.assertIn("error", self.run_helper(request))
        self.key.unlink()
        (self.root / "app-owners.json").symlink_to(self.root / "missing")
        self.assertIn("error", self.run_helper(self.request))
        self.assertFalse(self.key.exists())


if __name__ == "__main__":
    main()
