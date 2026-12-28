"""Exercise the mounted, local-only map controls with an isolated profile."""
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from starlette.testclient import TestClient

from check_upgrade import open_mcp
from mcp_bus import create_app
from profile_memory import _change, remember, search
import profile_sync
from server import Registry
from user_profile import initialize


HOST = "127.0.0.1"
BASE = "http://127.0.0.1:8767"
SYNC = "/v1/hippocampus/sync/"


class MapExchangeTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = Path(folder.name) / "roles.json"
        self.owner = initialize(self.settings)
        self.key = remember(self.settings, "配色", "仅在本机展示的偏好", True)["memory_id"]
        self.app = create_app(Registry(self.settings), 8767)
        self.tab = uuid4().hex
        self.headers = {"Origin": BASE, "X-Spinal-Pairing": self.tab, "Sec-Fetch-Site": "same-origin"}
        self.start = {"address": HOST, "allow_new": False, "selected": {self.key: 1}}
        local = patch.object(profile_sync, "_addresses", return_value=[HOST])
        local.start()
        self.addCleanup(local.stop)

    def test_options_and_overview_never_start_pairing_or_publish_controls_to_mcp(self):
        with patch.object(profile_sync, "_Listener") as listener, TestClient(self.app, base_url=BASE) as client:
            for route in ("hippocampus.mjs", "memory_sync.mjs"):
                module = client.get("/nervous-system/" + route)
                self.assertEqual(module.status_code, 200)
                self.assertEqual(module.headers["cache-control"], "no-store")
                self.assertNotIn("仅在本机展示的偏好", module.text)
            summary = client.get("/v1/hippocampus/overview", headers={"X-Spinal-Hippocampus": "1"})
            self.assertEqual(summary.status_code, 200)
            self.assertNotIn(self.key, summary.text)
            self.assertNotIn("仅在本机展示的偏好", summary.text)
            options = client.post(SYNC + "options", headers=self.headers, json={})
            self.assertEqual(options.json()["memories"][0]["memory_id"], self.key)
            self.assertEqual(options.headers["cache-control"], "no-store")
            self.assertNotIn(self.owner, options.text)
            status = client.post(SYNC + "status", headers=self.headers, json={})
            self.assertEqual(status.json()["status"], "idle")
            _, rpc = open_mcp(client)
            tools = rpc("tools/list", {})[0]["tools"]
            self.assertFalse(any("sync" in t["name"] and "memory" in t["name"] for t in tools))
            response = client.post("/v1/commands/profile_sync", json=self.start,
                                   headers={"X-Spinal-Command": "1", "X-Spinal-Profile": self.owner})
            self.assertEqual(response.status_code, 404)
            listener.assert_not_called()

    def test_no_cross_site_access_or_invalid_payloads(self):
        with patch.object(profile_sync, "_Listener") as listener, TestClient(self.app, base_url=BASE) as client:
            for wrong in [
                {"Origin": "null"}, {"Origin": "https://example.invalid"}, {"Origin": BASE + ".invalid"},
                {"Origin": "http://127.0.0.1:8768"}, {"Sec-Fetch-Site": "cross-site"},
                {"Host": "other.invalid", "Origin": "http://other.invalid"},
                {"X-Spinal-Pairing": ""}, {"X-Spinal-Pairing": "wrong"}, {"Content-Type": "text/plain"},
            ]:
                for action in ("options", "start"):
                    reply = client.post(SYNC + action, headers={**self.headers, **wrong}, json=self.start)
                    self.assertEqual(reply.status_code, 403)
                    self.assertEqual(reply.headers["cache-control"], "no-store")
                    self.assertNotIn(self.key, reply.text)
            missing_origin = {"X-Spinal-Pairing": self.tab}
            self.assertEqual(client.post(SYNC + "options", json={}, headers=missing_origin).status_code, 403)
            self.assertEqual(client.get(SYNC + "start", headers=self.headers).status_code, 405)
            for data, code in [("[]", 400), ("invalid", 400), (" " * 8193, 413)]:
                reply = client.post(SYNC + "start", content=data,
                                    headers={**self.headers, "Content-Type": "application/json"})
                self.assertEqual(reply.status_code, code)
            for body in [{"selected": {}}, {"selected": {self.key: True}}, {"allow_new": "yes"},
                         {"address": "0.0.0.0"}, {"selected": {self.key: 2}}]:
                reply = client.post(SYNC + "start", headers=self.headers, json={**self.start, **body})
                self.assertEqual(reply.status_code, 409)
            listener.assert_not_called()

    def test_only_the_opening_tab_can_review_or_end_an_exchange(self):
        other = {**self.headers, "X-Spinal-Pairing": uuid4().hex}
        instance = profile_sync.ProfileSync(self.settings)
        with patch.object(profile_sync, "ProfileSync", return_value=instance), \
                TestClient(self.app, base_url=BASE) as client:
            start = client.post(SYNC + "start", headers=self.headers, json=self.start)
            self.assertEqual(start.status_code, 200)
            self.assertEqual(start.headers["cache-control"], "no-store")
            self.assertTrue(start.json()["qr"].startswith("data:image/png;base64,"))
            # The actual pinned HTTPS transport is exercised in test_profile_sync.
            server = instance.server
            _, phone = instance._dispatch(server, HOST, "/pair", None, {"code": instance.code})
            auth = "Bearer " + phone["token"]
            update = {"memory_id": self.key, "revision": 1, "note": "手机暂存的建议"}
            _, proposal = instance._dispatch(server, HOST, "/submit", auth, update)
            state = client.post(SYNC + "status", headers=self.headers, json={})
            self.assertEqual(state.json()["status"], "paired")
            self.assertNotIn(phone["token"], state.text)
            self.assertNotIn("qr", state.json())
            review = state.json()["pending"][0]
            self.assertNotEqual(review["id"], proposal["id"])
            approve = {"id": review["id"], "accept": True}
            for action in ("options", "status", "resolve", "stop", "start"):
                body = self.start if action == "start" else approve
                response = client.post(SYNC + action, headers=other, json=body)
                self.assertEqual(response.status_code, 409)
                self.assertNotIn(update["note"], response.text)
            for body in [dict(approve, id=proposal["id"]), dict(approve, accept="true")]:
                self.assertEqual(client.post(SYNC + "resolve", headers=self.headers, json=body).status_code, 409)
            self.assertEqual(search(self.settings)["records"][0]["revision"], 1)
            accepted = client.post(SYNC + "resolve", headers=self.headers, json=approve)
            self.assertEqual(accepted.json()["pending"], [])
            self.assertEqual(search(self.settings)["records"][0]["note"], update["note"])
            self.assertEqual(client.post(SYNC + "resolve", headers=self.headers, json=approve).status_code, 409)
            closed = client.post(SYNC + "stop", headers=self.headers, json={})
            self.assertEqual(closed.json()["status"], "idle")
            self.assertIsNone(instance.server)
            self.assertEqual(client.post(SYNC + "status", headers=other, json={}).json()["status"], "idle")

    def test_exit_without_review_discards_pending_data_and_releases_the_port(self):
        instance = profile_sync.ProfileSync(self.settings)
        with patch.object(profile_sync, "ProfileSync", return_value=instance), \
                TestClient(self.app, base_url=BASE) as client:
            start = client.post(SYNC + "start", headers=self.headers, json=self.start)
            self.assertEqual(start.status_code, 200)
            server = instance.server
            address = server.server_address
            _, phone = instance._dispatch(server, HOST, "/pair", None, {"code": instance.code})
            auth = "Bearer " + phone["token"]
            update = {"memory_id": self.key, "revision": 1, "note": "未批准"}
            instance._dispatch(server, HOST, "/submit", auth, update)
            _change(self.settings, self.key, 1, True, "电脑的新版本")
            row = client.post(SYNC + "status", headers=self.headers, json={}).json()["pending"][0]
            self.assertTrue(row["conflict"])
            decision = {"id": row["id"], "accept": True}
            self.assertEqual(client.post(SYNC + "resolve", headers=self.headers, json=decision).status_code, 409)
            # Simulate a service shutdown before the browser can send a stop.
        self.assertIsNone(instance.server)
        self.assertFalse(instance.pending)
        self.assertIsNone(instance.token)
        self.assertEqual(search(self.settings)["records"][0]["note"], "电脑的新版本")
        with self.assertRaises(OSError):
            socket.create_connection(address, timeout=.3)
