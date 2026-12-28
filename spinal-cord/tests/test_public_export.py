import importlib.util
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from user_profile import default_settings_path

spec = importlib.util.spec_from_file_location("privacy", Path(__file__).resolve().parents[1] / "check_deployment_privacy.py")
privacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(privacy)


class PublicExportTest(unittest.TestCase):
    def test_review_copy_checks_hidden_changed_missing_and_linked_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = {"START.html": (b"demo", False), ".gitignore": (b"temp", False)}
            for name, (data, _) in files.items():
                (root / name).write_bytes(data)
            privacy.check_copy(files, root)
            (root / ".git").mkdir()
            with self.assertRaisesRegex(ValueError, "Private directory"):
                privacy.check_copy(files, root)
            (root / ".git").rmdir()
            extra = root / ".env.local"
            extra.touch()
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                privacy.check_copy(files, root)
            extra.unlink()
            page = root / "START.html"
            page.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed"):
                privacy.check_copy(files, root)
            page.unlink()
            with self.assertRaisesRegex(ValueError, "Missing"):
                privacy.check_copy(files, root)
            page.symlink_to(root / ".gitignore")
            with self.assertRaisesRegex(ValueError, "Link"):
                privacy.check_copy(files, root)

    def test_unpacked_source_does_not_export_from_a_parent_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "nested"
            (root / "apps").mkdir(parents=True)
            (root / "apps/projects.json").write_text("{}")
            (root.parent / ".git").mkdir()
            with patch.object(privacy.subprocess, "check_output", side_effect=AssertionError):
                privacy.check_unpacked(root)
                with self.assertRaisesRegex(ValueError, "original Git checkout"):
                    privacy.snapshot(set(), root)
            (root / ".env.local").write_text("local settings")
            with self.assertRaisesRegex(ValueError, "private or unsafe"):
                privacy.check_unpacked(root)

    def test_local_settings_encodings_and_editor_data(self):
        for name in (".vscode/settings.json", "PROJECTS/private.md", ".video_agent/path",
                     ".env.production", ".ssh/config", "docs/.idea/workspace.xml", "signing.pfx"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "private or unsafe"):
                privacy.inspect(name, b"", set())
        for data in (("/" + "Users/example/" + "work").encode("utf-16-le"),
                     json.dumps("C:" + "\\Users\\Example\\work").encode(),
                     b"github_pat_" + b"x"*45):
            with self.assertRaisesRegex(ValueError, "credential or home path"):
                privacy.inspect("example", data, set())
        privacy.inspect(".env.example", b"API_KEY=", set())

    def test_public_linker_input_has_no_deployment_key(self):
        def sdk(body):
            data = b"E5L1" + body
            return data + sha256(data).digest()

        name = "assets/flutter_assets/assets/ee05.sdk"
        privacy.inspect(name, sdk(b"clean"), set())
        with self.assertRaisesRegex(ValueError, "invalid EE05 SDK"):
            privacy.inspect(name, sdk(b"clean")[:-1], set())
        public_key = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d03010703420004") + bytes(64)
        with self.assertRaisesRegex(ValueError, "deployment key"):
            privacy.inspect(name, sdk(public_key), set())

    def test_profiles_never_fall_back_on_relative_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, SPINAL_PROFILE_DIR=directory):
                self.assertEqual(default_settings_path(), Path(directory) / "roles.json")
            with patch.dict(os.environ, SPINAL_PROFILE_DIR="data"):
                with self.assertRaises(ValueError):
                    default_settings_path()

    def test_registration_cross_check(self):
        values = set(privacy.registration_markers({"unit": {"mac": "02005e005312",
                     "endpoint": "192.168.24.21:9000", "token": "fixture-token"}}))
        self.assertTrue({"02:00:5e:00:53:12", "02005e005312", "192.168.24.21", "fixture-token"} <= values)

    def test_private_names_and_data_in_archives(self):
        private = {b"example-user"}
        for name, data in [("roles.json", b"{}"), (".env", b""), ("nested/token.key", b""),
                           ("file.stl", b"\0EXAMPLE-USER"), ("../escape", b""),
                           ("settings", b"sk-" + b"x"*40)]:
            with self.assertRaises(ValueError):
                privacy.inspect(name, data, private)
        buf = io.BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr("Metadata/model.xml", b"Example-User")
        with self.assertRaises(ValueError):
            privacy.inspect("model.3mf", buf.getvalue(), private)

    def test_export_checks_built_apk_including_flutter_paths_and_nested_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk = Path(tmp) / "preview.apk"
            with ZipFile(apk, "w") as archive:
                archive.writestr("AndroidManifest.xml", b"binary")
                archive.writestr("lib/arm64-v8a/libapp.so", b"binary")
            self.assertEqual(privacy.inspect_apk(apk, set()), 2)
            payload = io.BytesIO()
            with ZipFile(payload, "w") as bundle:
                bundle.writestr("index.js", b"private-marker")
            with ZipFile(apk, "a") as archive:
                archive.writestr("assets/pi.zip", payload.getvalue())
                archive.writestr("lib/build.so", b"/Users" + b"/fixture/project/")
            with self.assertRaisesRegex(ValueError, "pi.zip.*local deployment"):
                privacy.inspect_apk(apk, {b"private-marker"})
            with self.assertRaisesRegex(ValueError, "build.so.*home path"):
                privacy.inspect_apk(apk, set())

    def test_profile_material_is_private_even_with_renamed_backups(self):
        for name, data in (("plan.spinalvault", b"test"), ("renamed", b"SPINAL-VAULT\x01fake"),
                           ("notes", b"SQLite format 3\x00"), ("cache/memory.sqlite-wal", b""),
                           ("profile-backups/portable.json", b"{}"), ("restored-profiles/item/file", b"")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                privacy.inspect(name, data, set())

    def test_archive_permissions_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.zip"
            files = {"script.sh": (b"test", True)}
            privacy.write_zip(files, path)
            with ZipFile(path) as archive:
                self.assertEqual(archive.namelist(), ["script.sh"])
                self.assertEqual(archive.comment, b"")
                self.assertEqual(archive.getinfo("script.sh").external_attr >> 16, 0o100755)
            with self.assertRaises(FileExistsError):
                privacy.write_zip(files, path)
