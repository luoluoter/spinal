import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from concurrent.futures import ThreadPoolExecutor

from starlette.testclient import TestClient

from check_upgrade import open_mcp
from mcp_bus import create_app
from server import Registry
from user_profile import initialize, register_service, saved_port


class ProfileTest(TestCase):
    def test_concurrent_init_keeps_one_identity_and_legacy_data(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / "roles.json"
            old = root / "roles-organs.json"
            old.write_text('{"desk":{"kind":"ee05"}}')
            with ThreadPoolExecutor(max_workers=5) as pool:
                ids = set(pool.map(initialize, [settings] * 10))
            self.assertEqual(len(ids), 1)
            self.assertEqual(old.read_text(), '{"desk":{"kind":"ee05"}}')
            self.assertEqual(saved_port(settings), 8767)
            register_service(settings, 28109)
            self.assertEqual(initialize(settings), ids.pop())
            self.assertEqual(saved_port(settings), 28109)
            for name in ("identity.json", "mcp.json", "deployment.json"):
                self.assertEqual((root / "hippocampus" / name).stat().st_mode & 0o777, 0o600)
            self.assertFalse((root / "history/samples.sqlite").exists())

    def test_no_reset_on_broken_metadata_or_write_inside_checkout(self):
        with TemporaryDirectory() as tmp:
            settings = Path(tmp) / "roles.json"
            initialize(settings)
            file = settings.parent / "hippocampus/identity.json"
            file.write_text("{")
            with self.assertRaises(ValueError):
                initialize(settings)
            self.assertEqual(file.read_text(), "{")
        with self.assertRaises(ValueError):
            initialize(Path(__file__).parent / "roles.json")

    def test_mcp_and_local_commands_are_profile_aware(self):
        with TemporaryDirectory() as tmp:
            first, second = [Path(tmp) / name / "roles.json" for name in ("first", "second")]
            one, two = map(initialize, (first, second))
            self.assertNotEqual(one, two)
            with TestClient(create_app(Registry(first), 8767), base_url="http://127.0.0.1:8767") as client:
                _, call = open_mcp(client)
                result, _ = call("tools/call", {"name": "hippocampus_status", "arguments": {}})
                info = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                self.assertEqual(info, {"profile_id": one, "port": 8767, "mcp_enabled": True, "history_mode": "memory"})
                for identity, code in [(one, 200), (two, 409)]:
                    response = client.post("/v1/commands/list_organs", json={},
                                           headers={"X-Spinal-Command": "1", "X-Spinal-Profile": identity})
                    self.assertEqual(response.status_code, code)
