from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from hashlib import sha256
from http.client import HTTPSConnection
from io import StringIO
import json
from pathlib import Path
import socket
import ssl
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from profile_memory import _change, memory_count, remember, search
import profile_sync as sync
from user_profile import initialize

HOST = "127.0.0.1"


class ExchangeTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.settings = Path(root.name) / "roles.json"
        self.owner = initialize(self.settings)
        self.sync = sync.ProfileSync(self.settings)
        self.addCleanup(self.sync.stop)
        addresses = patch.object(sync, "_addresses", return_value=[HOST])
        addresses.start()
        self.addCleanup(addresses.stop)
        self.token = None

    def start(self, ids=(), allow_new=False):
        with patch.object(sync, "_qr", wraps=sync._qr) as qr:
            response = self.sync.start(HOST, list(ids), allow_new, {key: 1 for key in ids})
            self.invite = qr.call_args.args[0]
        self.assertEqual(response["status"], "waiting")
        self.assertTrue(response["qr"].startswith("data:image/png;base64,iVBOR"))
        self.assertEqual(set(self.invite), {"v", "kind", "host", "port", "code", "pin"})
        self.assertEqual(self.invite["kind"], "spinal-memory")
        self.assertEqual(self.invite["v"], 1)
        self.assertNotIn("qr", self.sync.status())
        self.assertNotIn(self.invite["code"], str(self.sync.status()))
        self.token = None

    def post(self, path, body, headers=None):
        # Trust only this test's QR fingerprint, checked before sending any data.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with closing(HTTPSConnection(HOST, self.invite["port"], context=context, timeout=3)) as peer:
            peer.connect()
            self.assertEqual(sha256(peer.sock.getpeercert(True)).hexdigest(), self.invite["pin"])
            values = {"Content-Type": "application/json; charset=utf-8"}
            if self.token:
                values["Authorization"] = "Bearer " + self.token
            peer.request("POST", path, json.dumps(body), {**values, **(headers or {})})
            reply = peer.getresponse()
            self.assertEqual(reply.getheader("Cache-Control"), "no-store")
            return reply.status, json.loads(reply.read())

    def ok(self, path, body=None):
        status, data = self.post(path, body or {})
        self.assertEqual(status, 200)
        return data

    def pair(self):
        data = self.ok("/pair", {"code": self.invite["code"]})
        self.token = data["token"]
        self.assertEqual(data["profile_id"], self.owner)
        self.assertNotIn(self.token, str(self.sync.status()))
        self.assertEqual(self.sync.status()["status"], "paired")
        return data

    def test_address_discovery_and_explicit_consent_before_binding(self):
        # Helpers are tested without reading any interface on the host.
        with patch.object(sync, "_addresses", create=True) as fake:
            fake.return_value = []
            self.assertEqual(self.sync.options()["addresses"], [])
            with self.assertRaises(ValueError):
                self.sync.start(HOST, [], True)
        key = remember(self.settings, "display", "blue", True)["memory_id"]
        _change(self.settings, key, 1, True, "green")
        with patch.object(sync, "_Listener") as listener:
            for address, ids, allow, expected in [
                (HOST, [], False, {}), (HOST, [], 1, {}), (HOST, [key], False, {key: 1}),
                (HOST, [key], False, {key: True}), ("0.0.0.0", [key], False, None),
                (HOST, [uuid4().hex], False, None), (HOST, [key, key], False, None),
            ]:
                with self.assertRaises(ValueError):
                    self.sync.start(address, ids, allow, expected)
            listener.assert_not_called()
        self.assertEqual(self.sync.options()["memories"][0]["revision"], 2)
        self.assertEqual(self.sync.status()["status"], "idle")

    def test_session_is_single_use_bounded_and_keeps_private_notes_local(self):
        key = remember(self.settings, "display", "blue", True)["memory_id"]
        hidden = remember(self.settings, "not shared", "private value", True)["memory_id"]
        stream = StringIO()
        with redirect_stderr(stream):
            self.start([key])
            wrong = self.post("/pair", {"code": "wrong"})
            self.assertEqual(wrong[0], 401)
            self.assertEqual(self.post("/pull", {})[0], 401)
            with ThreadPoolExecutor(2) as pool:
                outcomes = list(pool.map(lambda _: self.post("/pair", {"code": self.invite["code"]}), range(2)))
            self.assertEqual(sorted(result[0] for result in outcomes), [200, 401])
            data = next(row for status, row in outcomes if status == 200)
            self.token = data["token"]
            self.assertFalse(data["allow_new"])
            self.assertEqual([m["memory_id"] for m in data["memories"]], [key])
            self.assertNotIn(hidden, str(data))
            self.assertNotIn("private value", str(data))
            for route, body, headers, expected in [
                ("/submit", {"title": "new", "note": "red"}, {}, 400),
                ("/submit", {"memory_id": hidden, "revision": 1, "note": "a"}, {}, 409),
                ("/submit", {"memory_id": key, "revision": True, "note": "a"}, {}, 400),
                ("/submit", {"memory_id": key, "revision": 1, "note": None}, {}, 400),
                ("/submit", {"memory_id": key, "revision": 1, "note": "a" * 9000}, {}, 400),
                ("/submit", {"memory_id": key, "revision": 1, "note": "password: demo"}, {}, 400),
                ("/mcp", {}, {}, 400), ("/pull", {}, {"Origin": "https://example.org"}, 400),
                ("/pull", {}, {"Authorization": "Bearer wrong"}, 401),
            ]:
                self.assertEqual(self.post(route, body, headers)[0], expected)
            self.assertEqual(self.sync.status()["pending"], [])
            self.assertIn(429, [self.post("/pull", {})[0] for _ in range(41)])
            self.assertEqual(self.sync.stop(), self.sync.stop())
        self.assertEqual(stream.getvalue(), "")
        self.assertEqual(memory_count(self.settings), 2)
        with self.assertRaises(OSError):
            socket.create_connection((HOST, self.invite["port"]), timeout=.3)

    def test_approve_or_reject_one_proposal_at_a_time_and_replay(self):
        key = remember(self.settings, "style", "简短", True)["memory_id"]
        self.start([key], allow_new=True)
        self.pair()
        update = {"memory_id": key, "revision": 1, "note": "简洁", "client_id": uuid4().hex}
        create = {"title": "字体", "note": "大字", "client_id": uuid4().hex}
        first = self.ok("/submit", update)
        self.assertEqual(self.ok("/submit", update), first)
        self.assertEqual(first["id"], update["client_id"])
        self.assertEqual(self.post("/submit", dict(update, note="different"))[0], 409)
        self.assertEqual(self.post("/submit", dict(update, client_id=uuid4().hex))[0], 409)
        self.assertEqual(self.post("/submit", {"title": "ＳTYLE", "note": "new"})[0], 409)
        self.assertEqual(self.ok("/submit", create)["status"], "pending")
        self.assertEqual(memory_count(self.settings), 1)
        self.assertEqual(search(self.settings)["records"][0]["note"], "简短")
        edit, extra = self.sync.status()["pending"]
        self.assertEqual(edit["local_note"], "简短")
        self.assertFalse(edit["conflict"])
        with self.assertRaises(ValueError):
            self.sync.resolve(first["id"], True)
        with self.assertRaises(ValueError):
            self.sync.resolve(edit["id"], "yes")
        self.sync.resolve(edit["id"], True)
        self.sync.resolve(extra["id"], False)
        with self.assertRaises(ValueError):
            self.sync.resolve(edit["id"], True)
        self.assertEqual(self.ok("/submit", update)["status"], "accepted")
        self.assertEqual(self.ok("/submit", create)["status"], "rejected")
        self.assertEqual(self.ok("/pull")["memories"][0]["note"], "简洁")
        self.assertEqual(memory_count(self.settings), 1)
        submission = self.ok("/submit", dict(create, client_id=uuid4().hex))
        self.sync.resolve(self.sync.status()["pending"][0]["id"], True)
        pull = self.ok("/pull")
        accepted = next(row for row in pull["results"] if row["id"] == submission["id"])
        self.assertEqual(accepted["status"], "accepted")
        self.assertEqual(accepted["revision"], 1)
        self.assertIn(accepted["memory_id"], {m["memory_id"] for m in pull["memories"]})
        self.assertEqual(memory_count(self.settings), 2)

    def test_out_of_band_change_is_never_shared_or_overwritten(self):
        key = remember(self.settings, "light", "blue", True)["memory_id"]
        self.start([key], True)
        self.pair()
        edit = {"memory_id": key, "revision": 1, "note": "red"}
        self.ok("/submit", edit)
        self.ok("/submit", {"title": "font", "note": "small"})
        _change(self.settings, key, 1, True, "private")
        remember(self.settings, "font", "private", True)
        for proposal in self.sync.status()["pending"]:
            self.assertTrue(proposal["conflict"])
            with self.assertRaises(ValueError):
                self.sync.resolve(proposal["id"], True)
            self.sync.resolve(proposal["id"], False)
        self.assertEqual(self.post("/submit", dict(edit, revision=2))[0], 409)
        data = self.ok("/pull")
        self.assertEqual(data["memories"], [])
        self.assertNotIn("private", str(data))
        self.assertEqual([r["note"] for r in search(self.settings)["records"]], ["private", "private"])

    def test_invitation_and_session_expiry_release_listener(self):
        with patch.object(sync, "PAIR_SECONDS", .1):
            self.start(allow_new=True)
            timer = self.sync.timer
            timer.join(3)
            self.assertIsNone(self.sync.server)
        self.start(allow_new=True)
        self.pair()
        self.ok("/submit", {"title": "display", "note": "red"})
        with patch.object(sync, "time", return_value=self.sync.wall_deadline + 1):
            self.assertEqual(self.sync.status()["status"], "idle")
        self.assertFalse(self.sync.pending)
        self.assertIsNone(self.sync.token)
        self.assertEqual(memory_count(self.settings), 0)


class AddressTests(TestCase):
    def test_only_rfc1918_addresses_are_offered(self):
        lan = "172.31.254.251"
        for report in [
            f"inet 127.0.0.1 netmask 0xff000000\ninet {lan} netmask 0xffffff00\ninet 192.0.2.5 netmask 0xffffff00",
            f"2: en0 inet {lan}/24 scope global\n3: en0 inet {lan}/24 scope global",
        ]:
            with patch.object(sync.subprocess, "check_output", return_value=report):
                self.assertEqual(sync._addresses(), [lan])
