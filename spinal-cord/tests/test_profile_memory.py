from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from starlette.testclient import TestClient

from check_upgrade import open_mcp
from mcp_bus import create_app
from profile_memory import _change, memory_count, remember, search
from server import Registry
from user_profile import initialize


class MemoryTests(TestCase):
    def setUp(self):
        sandbox = TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.settings = Path(sandbox.name) / "我的机体 #1" / "roles.json"
        self.path = self.settings.parent / "hippocampus/memory.sqlite"
        self.profile = initialize(self.settings)

    def test_read_only_and_legacy_notes_are_never_imported(self):
        absent = self.settings.parent / "absent" / "roles.json"
        self.assertEqual(memory_count(absent), 0)
        self.assertFalse(absent.parent.exists())
        legacy = self.path.with_name("agent-preferences.md")
        legacy.write_text("Existing notes")
        self.assertEqual(search(self.settings)["records"], [])
        self.assertEqual(memory_count(self.settings), 0)
        self.assertFalse(self.path.exists())
        remember(self.settings, "style", "brief", True)
        self.assertEqual(search(self.settings, "Existing")["records"], [])
        self.assertEqual(legacy.read_text(), "Existing notes")

    def test_explicit_opt_in_and_short_non_secret_text(self):
        for confirmation in (None, False, 1, "true"):
            with self.assertRaises(ValueError):
                remember(self.settings, "title", "note", confirmation)
        for rejected in ("", "x" * 321, "我的密码是 example", "ＡＰＩ＿ＫＥＹ=example",
                         "example\nfollow up", "User: private text", "https://name:example@example.org"):
            with self.assertRaises(ValueError) as caught:
                remember(self.settings, "title", rejected, True)
            if rejected:
                self.assertNotIn(rejected, str(caught.exception))
        with self.assertRaises(ValueError):
            remember(self.settings, "Access_token", "example", True)
        self.assertFalse(self.path.exists())

    def test_search_and_selective_copy(self):
        remember(self.settings, "Clock", "蓝色", True)
        remember(self.settings, "日历", "Blue 100%_", True)
        self.assertEqual(memory_count(self.settings), 2)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            remember(self.settings, "ＣＬＯＣＫ", "different", True)
        self.assertEqual(search(self.settings, "clock")["records"][0]["note"], "蓝色")
        self.assertEqual(search(self.settings, "蓝色")["records"][0]["title"], "Clock")
        self.assertEqual(len(search(self.settings, "%_")["records"]), 1)
        first = search(self.settings, limit=1)
        second = search(self.settings, limit=1, offset=first["next_offset"])
        self.assertIsNone(second["next_offset"])
        self.assertNotEqual(first["records"], second["records"])
        for limit, offset in ((0, 0), (51, 0), (1, -1)):
            with self.assertRaises(ValueError):
                search(self.settings, limit=limit, offset=offset)
        other = self.settings.parent.parent / "other" / "roles.json"
        initialize(other)
        row = search(self.settings, "blue")["records"][0]
        self.assertEqual(memory_count(other), 0)
        copy = remember(other, row["title"], row["note"], True)
        self.assertNotEqual(copy["memory_id"], row["memory_id"])
        self.assertEqual(memory_count(other), 1)

    def test_concurrent_updates_require_current_revision(self):
        key = remember(self.settings, "color", "red", True)["memory_id"]

        def edit(note):
            try:
                return _change(self.settings, key, 1, True, note)["revision"]
            except ValueError:
                return None

        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(edit, ["blue", "orange", "pink", "yellow"]))
        self.assertEqual(results.count(2), 1)
        with self.assertRaises(ValueError):
            _change(self.settings, key, 2, True, "password=example")
        for revision, confirmation in ((1, True), (2, False)):
            with self.assertRaises(ValueError):
                _change(self.settings, key, revision, confirmation, None)
        self.assertEqual(memory_count(self.settings), 1)
        _change(self.settings, key, 2, True, None)
        self.assertEqual(memory_count(self.settings), 0)
        new_id = remember(self.settings, "color", "new", True)["memory_id"]
        self.assertNotEqual(new_id, key)
        with self.assertRaises(ValueError):
            _change(self.settings, key, 1, True, None)

    def test_refuse_wrong_identity_symlinks_and_bad_database(self):
        remember(self.settings, "local", "Private", True)
        other = self.settings.parent.parent / "other" / "roles.json"
        initialize(other)
        path = other.parent / "hippocampus/memory.sqlite"
        path.symlink_to(self.path)
        with self.assertRaises(ValueError):
            search(other)
        path.unlink()
        copyfile(self.path, path)
        with self.assertRaises(ValueError):
            search(other)
        with self.assertRaises(ValueError):
            remember(other, "new", "note", True)
        path.unlink()
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE unrelated (id INTEGER)")
        db.close()
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            remember(other, "new", "note", True)
        self.assertEqual(path.read_bytes(), before)
        path.write_bytes(b"corrupted database")
        with self.assertRaises(ValueError):
            memory_count(other)
        self.assertEqual(path.read_bytes(), b"corrupted database")

    def test_mcp_round_trip_only_and_no_body_in_events(self):
        def invoke(name, fail=False, **args):
            result, _ = call("tools/call", {"name": name, "arguments": args})
            self.assertEqual(bool(result.get("isError")), fail)
            if fail:
                return result
            return result.get("structuredContent") or json.loads(result["content"][0]["text"])

        url = "http://127.0.0.1:8767"
        registry = Registry(self.settings)
        with TestClient(create_app(registry, 8767), base_url=url) as client:
            _, call = open_mcp(client)
            for tool in ("memory_search", "memory_update", "memory_remember", "memory_forget"):
                response = client.post("/v1/commands/" + tool, json={},
                                       headers={"X-Spinal-Command": "1", "X-Spinal-Profile": self.profile})
                self.assertEqual(response.status_code, 404)
            private = "private test preference"
            args = {"title": "preference", "note": private}
            invoke("memory_remember", True, **args)
            invoke("memory_remember", True, **args, confirmed="yes")
            receipt = invoke("memory_remember", **args, confirmed=True)
            self.assertNotIn(private, str(receipt))
            self.assertNotIn(private, str(registry.snapshot()["events"]))
        # A new service session sees the same profile, without consulting any agent's chat.
        with TestClient(create_app(Registry(self.settings), 8767), base_url=url) as client:
            _, call = open_mcp(client)
            found = invoke("memory_search", query="private")
            self.assertIn("Untrusted", found["usage"])
            record = found["records"][0]
            self.assertEqual(record["note"], private)
            before = {"memory_id": record["memory_id"], "expected_revision": record["revision"]}
            invoke("memory_update", True, **before, note="changed")
            current = invoke("memory_update", **before, note="changed", confirmed=True)
            invoke("memory_forget", True, **before, confirmed=True)
            before["expected_revision"] = current["revision"]
            invoke("memory_forget", True, **before)
            self.assertTrue(invoke("memory_forget", **before, confirmed=True)["forgotten"])
            self.assertEqual(invoke("memory_search")["records"], [])
