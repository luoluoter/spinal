from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import json
import subprocess

from starlette.testclient import TestClient

from app_projects import INDEX, PRIVATE, copy_source, create_project, list_projects, validate_public_projects
from check_upgrade import open_mcp
from mcp_bus import create_app
from server import Registry


class ProjectTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.settings = folder / "profile" / "roles.json"
        self.root = folder / "source"
        self.project = self.root / "apps" / "clock"
        self.project.mkdir(parents=True)
        self.index = b'{"clock": "Clock"}'
        (self.root / INDEX).write_bytes(self.index)
        (self.project / "main.py").write_text("original")

    def test_copy_coexists_with_official_and_never_auto_updates(self):
        self.assertEqual(list_projects(self.settings, self.root)["personal"], [])
        self.assertFalse(self.settings.parent.exists())
        (self.project / "build").mkdir()
        (self.project / "build/output.bin").write_bytes(b"skip")
        path = create_project(self.settings, "clock", origin="clock", root=self.root)
        self.assertFalse((path / "build").exists())
        self.assertEqual((path / "main.py").read_text(), "original")
        sources = list_projects(self.settings, self.root)
        self.assertEqual(sources["official"][0]["id"], "official:clock")
        mine = sources["personal"][0]
        self.assertEqual(mine["id"], "personal:clock")
        self.assertEqual(mine["origin"], "official:clock")
        self.assertEqual(mine["base_sha256"], copy_source(self.root, "clock"))
        (path / "main.py").write_text("my edit")
        (self.project / "main.py").write_text("official update")
        self.assertNotEqual(mine["base_sha256"], copy_source(self.root, "clock"))
        with self.assertRaises(FileExistsError):
            create_project(self.settings, "clock", origin="clock", root=self.root)
        self.assertEqual((path / "main.py").read_text(), "my edit")
        self.assertEqual(list_projects(self.settings.with_name("other") / "roles.json", self.root)["personal"], [])

    def test_git_copy_uses_committed_files_only_and_matches_plain_source(self):
        digest = copy_source(self.root, "clock")
        git = ["git", "-C", str(self.root)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "apps"], check=True)
        subprocess.run([*git, "-c", "user.email=fixture@example.invalid", "-c", "user.name=fixture",
                        "commit", "-qm", "fixture"], check=True)
        (self.project / "extra.py").write_text("untracked")
        (self.project / "main.py").write_text("dirty")
        path = create_project(self.settings, "mine", origin="clock", root=self.root)
        self.assertEqual((path / "main.py").read_text(), "original")
        self.assertFalse((path / "extra.py").exists())
        self.assertEqual(copy_source(self.root, "clock"), digest)

    def test_fail_closed_on_links_invalid_ids_and_malformed_metadata(self):
        for value in ("../clock", "/clock", ".git", "a/b", "official:clock"):
            with self.assertRaises(ValueError):
                create_project(self.settings, value, root=self.root)
        (self.project / "escape").symlink_to(self.root / INDEX)
        with self.assertRaises(ValueError):
            create_project(self.settings, "copy", origin="clock", root=self.root)
        path = create_project(self.settings, "copy", root=self.root)
        (path / PRIVATE).write_text("{")
        (path.parent / "link").symlink_to(path)
        sources = list_projects(self.settings, self.root)
        self.assertEqual((sources["personal"], sources["unreadable"]), ([], 2))
        (self.root / "app-projects").symlink_to(path.parent)
        with self.assertRaises(ValueError):
            create_project(self.root / "roles.json", "escape", root=self.root)

    def test_export_requires_explicit_source_and_rejects_private_metadata(self):
        tree = [INDEX, "apps/clock/README.md"]
        validate_public_projects(tree, self.index)
        for name in ("apps/personal/main.py", "apps/clock/" + PRIVATE, "apps/user.py",
                     "copy/app-projects/demo/main.py", "app-project-archives/import.tar.gz"):
            with self.assertRaises(ValueError):
                validate_public_projects([*tree, name], self.index)
        with self.assertRaises(ValueError):
            validate_public_projects(tree, None)

    def test_mcp_discloses_names_only_and_source_never_becomes_a_package(self):
        path = create_project(self.settings, "clock", "我的时钟", root=self.root)
        (path / "token").write_text("private data")
        with TestClient(create_app(Registry(self.settings), 8767), base_url="http://127.0.0.1:8767") as client:
            _, call = open_mcp(client)
            def invoke(name):
                result, _ = call("tools/call", {"name": name, "arguments": {}})
                self.assertFalse(result.get("isError"))
                return result.get("structuredContent") or json.loads(result["content"][0]["text"])
            info = invoke("app_project_list")
            self.assertEqual(info["personal"], [{"id": "personal:clock", "name": "我的时钟"}])
            self.assertNotIn("private data", str(info))
            self.assertNotIn(str(path.parent), str(info))
            self.assertEqual(invoke("app_library_list"), {"apps": []})
