import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import profile_vault as vault
from profile_storage import record_verification, verified_at
from user_profile import initialize, profile_id


class VaultTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.root = self.base / "original"
        self.settings = self.root / "roles.json"
        initialize(self.settings)
        self.password = b"demo passphrase 321"
        self.archive = self.base / "move.spinalvault"
        self.new = self.base / "unpacked"
        env = patch.dict(os.environ, SPINAL_PROFILE_DIR=str(self.root))
        env.start()
        self.addCleanup(env.stop)

    def write(self, name, data=b"fixture"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def export(self):
        return vault.export_vault(self.settings, self.archive, self.password)

    def restore(self):
        return vault.restore_vault(self.archive, self.new, self.password)

    def test_includes_private_files_and_empty_folders_without_exposing_them(self):
        files = [
            self.write("app-projects/灯/.spinal-project.json"),
            self.write("app-projects/灯/source.py"),
            self.write("app-projects/灯/dependencies.lock"),
            self.write("hippocampus/secret.txt", b"personal-data-should-not-be-visible"),
            self.write("trust/demo.pem"),
            self.write("photos/portrait.jpg", os.urandom(2 * vault.BLOCK + 17)),
            self.write("app-library/release.elf"),
            self.write("releases/image.bin"),
            self.write("workflow-runs/run.json"),
            self.write("roles.json", b"{}"),
        ]
        files[1].chmod(0o755)
        ignored = ("logs/tasks", "cache/dump", "profile-backups/old", "restored-profiles/other",
                   "runtime.log", "runtime.lock", "releases/archive.log", "trust/test.log")
        for key in ignored:
            self.write(key)
        counts = self.export()
        self.assertEqual(counts["skipped"], len(ignored))
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o600)
        raw = self.archive.read_bytes()
        for secret in (files[3].read_bytes(), b"source.py", b"app-projects", self.password):
            self.assertNotIn(secret, raw)
        self.assertEqual(vault.verify_vault(self.archive, self.password), counts)
        self.assertFalse(self.new.exists())
        self.assertEqual(self.restore(), dict(counts, active=False))
        self.assertEqual(profile_id(self.new / "roles.json"), profile_id(self.settings))
        self.assertTrue((self.new / "history").is_dir())
        self.assertEqual(self.new.stat().st_mode & 0o777, 0o700)
        for original in files:
            recovered = self.new / original.relative_to(self.root)
            self.assertEqual(recovered.read_bytes(), original.read_bytes())
            self.assertEqual(recovered.stat().st_mode & 0o777, 0o700 if original == files[1] else 0o600)
        for name in ignored:
            self.assertFalse((self.new / name).exists())

    def test_restore_does_not_reconnect_to_a_live_source_with_same_identity(self):
        from user_profile import pending_activation, register_service, saved_port
        register_service(self.settings, 18790)
        self.export()
        self.restore()
        clone = self.new / "roles.json"
        self.assertTrue(pending_activation(clone))
        with self.assertRaises(ValueError):
            saved_port(clone)
        register_service(clone, 18791)
        self.assertEqual(saved_port(clone), 18791)
        self.assertEqual(saved_port(self.settings), 18790)

    def test_sqlite_backup_keeps_committed_wal_and_omits_sidecars(self):
        db = sqlite3.connect(self.root / "history/samples.sqlite")
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE samples (id INTEGER)")
        db.execute("INSERT INTO samples VALUES (1)")
        db.commit()
        db.execute("INSERT INTO samples VALUES (2)")
        self.export()
        self.restore()
        self.assertEqual([p.name for p in (self.new / "history").iterdir()], ["samples.sqlite"])
        restored = sqlite3.connect(self.new / "history/samples.sqlite")
        self.addCleanup(restored.close)
        self.assertEqual(restored.execute("SELECT * FROM samples").fetchall(), [(1,)])

    def test_closed_wal_can_be_backed_up_twice_without_creating_sidecars(self):
        source = self.root / "history/samples.sqlite"
        db = sqlite3.connect(source)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE readings (n INTEGER)")
            db.execute("INSERT INTO readings VALUES (42)")
            db.commit()
        finally:
            db.close()
        before = vault._inventory(self.root)
        self.export()
        vault.export_vault(self.settings, self.base / "second.spinalvault", self.password)
        self.assertEqual(vault._inventory(self.root), before)
        self.restore()
        db = sqlite3.connect(self.new / "history/samples.sqlite")
        try:
            self.assertEqual(db.execute("SELECT n FROM readings").fetchone(), (42,))
        finally:
            db.close()

    def test_wal_with_missing_shm_keeps_committed_data(self):
        source = self.base / "running.sqlite"
        db = sqlite3.connect(source)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE readings (n INTEGER)")
        db.execute("INSERT INTO readings VALUES (42)")
        db.commit()
        for suffix in ("", "-wal"):
            self.write("history/samples.sqlite" + suffix, Path(str(source) + suffix).read_bytes())
        before = vault._inventory(self.root)
        self.export()
        self.assertEqual(vault._inventory(self.root), before)
        self.restore()
        restored = sqlite3.connect(self.new / "history/samples.sqlite")
        self.addCleanup(restored.close)
        self.assertEqual(restored.execute("SELECT n FROM readings").fetchone(), (42,))

    def test_bad_password_tamper_and_truncation_never_publish(self):
        self.export()
        body = self.archive.read_bytes()
        with self.assertRaises(ValueError):
            vault.verify_vault(self.archive, b"wrong password")
        for invalid in (body[:-1], body + b"extra", body[:-5] + bytes([body[-5] ^ 1]) + body[-4:]):
            self.archive.write_bytes(invalid)
            with self.assertRaises(ValueError):
                self.restore()
            self.assertEqual(set(self.base.iterdir()), {self.root, self.archive})

    def test_no_links_no_overwrite_no_source_tree(self):
        linked = self.root / "alias"
        linked.symlink_to(self.settings.parent / "trust")
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.archive.exists())
        linked.unlink()
        os.link(self.write("f"), linked)
        with self.assertRaises(ValueError):
            self.export()
        linked.unlink()
        self.export()
        with self.assertRaises(FileExistsError):
            self.export()
        self.new.mkdir()
        with self.assertRaises(FileExistsError):
            self.restore()
        self.new.rmdir()
        for destination in (self.root / "subfolder", vault.REPOSITORY / "private"):
            with self.assertRaises(ValueError):
                vault.restore_vault(self.archive, destination, self.password)

    def test_changed_source_never_publishes_partial_export(self):
        original = vault._inventory
        def change(root):
            result = original(root)
            self.write("appeared-later")
            return result
        with patch.object(vault, "_inventory", change), self.assertRaises(ValueError):
            self.export()
        self.assertEqual(list(self.base.iterdir()), [self.root])

    def test_only_allow_local_vault_files_directly_under_backup_directory(self):
        backups = self.root / "profile-backups"
        child = backups / "nested"
        child.mkdir()
        alias = self.base / "alias"
        alias.symlink_to(backups)
        for dest in (backups / "plain.json", child / "new.spinalvault",
                     self.root / "other.spinalvault", alias / "new.spinalvault"):
            with self.assertRaises(ValueError):
                vault.export_vault(self.settings, dest, self.password)
        self.archive = backups / "private.spinalvault"
        counts = self.export()
        self.assertEqual(vault.verify_vault(self.archive, self.password), counts)
        self.assertEqual(self.restore(), dict(counts, active=False))
        self.assertFalse((self.new / "profile-backups").exists())

    def test_local_backup_validates_before_publishing_and_can_restore(self):
        self.write("app-projects/example/.spinal-project.json")
        backups = self.root / "profile-backups"
        with patch("profile_storage.record_verification", wraps=record_verification) as record:
            with patch.object(vault, "verify_vault", return_value={}), self.assertRaises(ValueError):
                vault.local_backup(self.settings, self.password)
            record.assert_not_called()
            self.assertEqual(list(backups.iterdir()), [])
            summary = vault.local_backup(self.settings, self.password)
            self.archive = Path(summary.pop("archive"))
            record.assert_called_once_with(self.settings.resolve(), self.archive)
        self.assertTrue(summary.pop("verified"))
        self.assertIsNotNone(verified_at(backups))
        self.assertEqual(self.archive.parent, backups.resolve())
        self.assertRegex(self.archive.name, r"^\d{8}T\d{6}Z-[a-f0-9]{12}\.spinalvault$")
        self.assertEqual(self.restore(), dict(summary, active=False))
        self.assertEqual((self.new / "app-projects/example/.spinal-project.json").read_bytes(), b"fixture")

    def test_paths_and_duplicate_entries(self):
        for name in (".", "..", "/absolute", "a/../b", "broken//path", "C:/secret", "c\\file", "logs/test"):
            with self.assertRaises(ValueError):
                vault._safe_name(name)
        with self.archive.open("wb") as out:
            records = vault._Records(out, self.password, writing=True)
            for record in (["roles.json", 0], ["file", 0, False], ["file", 0, False]):
                records.put(json.dumps(record).encode())
            records.put(b"")
        with self.assertRaises(ValueError):
            self.restore()
        self.assertFalse(self.new.exists())

    def test_cli_uses_fd_and_keeps_password_out_of_output(self):
        cmd = [sys.executable, vault.__file__, "export", str(self.archive), "--password-fd", "0"]
        result = subprocess.run(cmd, input=self.password + b"\n", capture_output=True, check=True)
        self.assertNotIn(self.password, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["files"], 2)
