import json
from pathlib import Path
import tempfile
import unittest

from starlette.testclient import TestClient

from app_projects import create_project
from check_upgrade import open_mcp
from hippocampus import Hippocampus
from history_sqlite import SQLiteHistory
from mcp_bus import create_app
from profile_memory import remember
from profile_releases import index, store
from profile_storage import inventory, overview, record_verification, verified_at
from server import Registry
from user_profile import initialize


class StorageTests(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.root = Path(space.name) / "profile"
        self.settings = self.root / "roles.json"
        initialize(self.settings)

    def test_no_follow_and_no_double_count_or_file_disclosure(self):
        base = inventory(self.root)["total_bytes"]
        (self.root / "trust/secret.key").write_bytes(b"123")
        (self.root / "trust/old.apk").write_bytes(b"12345")
        (self.root / "releases/new.bin").write_bytes(b"67")
        link = self.root / "photos/linked"
        link.symlink_to(self.root.parent, target_is_directory=True)
        data = inventory(self.root)
        by_key = {row["id"]: row for row in data["categories"]}
        self.assertEqual(by_key["releases"]["bytes"], 7)
        self.assertEqual(data["legacy_release_bytes"], 5)
        self.assertEqual(by_key["trust"]["bytes"], 3)
        self.assertEqual(data["total_bytes"], base + 10)
        self.assertEqual(data["skipped"], 1)
        self.assertNotIn("secret.key", str(data))

    def test_release_store_deduplicates_and_preserves_legacy_paths(self):
        old = self.root / "trust/old.apk"
        old.write_bytes(b"contents")
        (self.root / "trust/key.pem").write_bytes(b"not an artifact")
        new = store(self.settings, old)
        self.assertEqual(store(self.settings, old), new)
        self.assertTrue(old.is_file())
        self.assertEqual(new.read_bytes(), old.read_bytes())
        self.assertEqual(index(self.settings), {"files": 2, "unique": 1, "duplicate_bytes": 8})
        recorded = (self.root / "releases/private-release-index.json").read_text()
        self.assertNotIn(str(self.root), recorded)
        self.assertNotIn("key.pem", recorded)
        new.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            store(self.settings, old)
        with self.assertRaises(ValueError):
            index(self.settings)
        self.assertEqual(old.read_bytes(), b"contents")

    def test_backup_counts_and_replaced_verification(self):
        backups = self.root / "profile-backups"
        vault = backups / "fixture.spinalvault"
        vault.write_bytes(b"fixture")
        (backups / ("a" * 32 + ".json")).write_text("{}")
        self.assertIsNone(verified_at(backups))
        record_verification(self.settings, vault.resolve())
        info = inventory(self.root)["backups"]
        self.assertTrue(info["verified_at"])
        self.assertEqual((info["portable"], info["encrypted"]), (1, 1))
        vault.write_bytes(b"changed")
        self.assertIsNone(verified_at(backups))

    def test_storage_overview_degrades_on_corrupt_memory(self):
        path = self.root / "hippocampus/memory.sqlite"
        path.write_bytes(b"broken")
        result = overview(self.settings, Hippocampus())
        self.assertIsNone(result["memory_entries"])
        self.assertEqual(path.read_bytes(), b"broken")
        self.assertEqual(result["history"]["mode"], "memory")

    def test_sqlite_usage_does_not_reveal_old_bindings_or_recreate_history(self):
        path = self.root / "history/samples.sqlite"
        cache = SQLiteHistory(path, {("hidden", "imu")}, 60, 512)
        cache.save("hidden", "imu", "source", b"secret")
        cache = SQLiteHistory(path, {("current", "imu")}, 60, 512)
        cache.save("current", "imu", "source", b"current")
        data = overview(self.settings, cache)
        self.assertEqual(data["history"]["entries"], 1)
        self.assertEqual(data["history"]["bytes"], 7)
        self.assertNotIn("current", str(data))
        path.unlink()
        self.assertIsNone(overview(self.settings, cache)["history"]["entries"])
        self.assertFalse(path.exists())

    def test_local_map_and_mcp_get_only_aggregates(self):
        create_project(self.settings, "not-public", "私人项目")
        remember(self.settings, "偏好", "测试记录不能进入页面", True)
        page = "/v1/hippocampus/overview"
        headers = {"X-Spinal-Hippocampus": "1"}
        with TestClient(create_app(Registry(self.settings), 8767), base_url="http://127.0.0.1:8767") as client:
            self.assertEqual(client.get(page).status_code, 403)
            for invalid in ({"origin": "https://another.invalid"}, {"sec-fetch-site": "cross-site"},
                            {"host": "other.invalid"}):
                self.assertEqual(client.get(page, headers={**headers, **invalid}).status_code, 403)
            page_result = client.get(page, headers=headers)
            self.assertEqual(page_result.headers["cache-control"], "no-store")
            self.assertEqual(page_result.json()["personal_projects"], 1)
            self.assertEqual(page_result.json()["memory_entries"], 1)
            self.assertEqual(client.get("/nervous-system/hippocampus.mjs").status_code, 200)
            _, call = open_mcp(client)
            result, _ = call("tools/call", {"name": "hippocampus_overview", "arguments": {}})
            data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
            self.assertEqual(data, page_result.json())
            for text in ("私人项目", "not-public", "测试记录不能进入页面", str(self.root), "profile_id"):
                self.assertNotIn(text, str(data))
