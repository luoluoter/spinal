"""Use real P-256 packages and a temporary AppLibrary. Only board I/O is simulated."""
import hashlib
import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app_library import AppLibrary, SUPPORTED, publisher_fingerprint
from app_publish import personal_key, publish
from ee05_ink import InkDeployment


class InkDeploymentTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.library = AppLibrary(root / "app-library")
        self.elf = root / "sample.elf"
        self.elf.write_bytes(bytes.fromhex("7f454c460101") + bytes(12) + b"^" + bytes(90))
        self.key = personal_key(root / "profile")
        self.bundle = self.publish()
        self.publisher = publisher_fingerprint(self.bundle["publisher"])
        self.reset()

    def publish(self, slot="today", release=9, item="picture"):
        bundle = publish(SimpleNamespace(id=item, kind="ee05", app=slot, key=self.key, elf=self.elf,
                                         name="Sketch", description="Drawing", firmware="fixture-v1",
                                         release=release))
        self.library.import_bundle(bundle)
        return bundle

    def reset(self, mode="owner"):
        self.mode = mode
        self.calls = []
        self.board = dict(boot_id=123, generation=6, active_app="calendar", child_locked=False)
        self.slots = dict(calendar=1, today=8, wallpaper=3, reader=5)
        self.trust = dict(owned=mode != "bind", hardware_id="02005e000001", publisher_epoch=2,
                          publisher_fingerprint={"bind": None, "owner": self.publisher, "guest": "a" * 64}[mode])
        self.ink = InkDeployment(self.library, lambda _: "ee05", lambda *_: "fixture-v1",
                                 self.report, self.command, self.authorize)

    def report(self, target):
        self.assertEqual(target, "panel")
        return dict(self.board, organ_id=target, source="board_ack", kind="ee05", inventory_complete=True,
                    run_state="running" if self.board["active_app"] else "idle",
                    apps=[dict(id=k, release=v) for k, v in self.slots.items()])

    def command(self, target, operation, slot, **args):
        self.assertEqual(target, "panel")
        if operation == "trust_status":
            return dict(self.trust, boot_id=self.board["boot_id"], generation=self.board["generation"])
        self.calls.append(operation)
        for key in ("boot_id", "generation"):
            self.assertEqual(args[key], self.board[key])
        meta = self.bundle["metadata"]
        if operation == "stop":
            self.assertEqual(slot, self.board["active_app"])
            self.board["active_app"] = None
        else:
            self.assertIsNone(self.board["active_app"])
            self.assertEqual(slot, meta["app"])
            if operation in ("install", "guest", "bind"):
                self.assertEqual(args["package_base64"], self.bundle["elf"])
                self.assertEqual(args["manifest_base64"], self.bundle["manifest"])
                if operation == "bind":
                    self.trust.update(owned=True, publisher_epoch=self.trust["publisher_epoch"] + 1,
                                      publisher_fingerprint=self.publisher)
                else:
                    self.assertEqual(operation == "guest", self.trust["publisher_fingerprint"] != self.publisher)
                    self.slots[slot] = meta["release"]
            else:
                self.assertEqual(operation, "start")
                self.assertEqual(self.slots[slot], meta["release"])
                self.board["active_app"] = slot
        self.board["generation"] = (self.board["generation"] + 1) & 0xffffffff
        return self.receipt(operation)

    def receipt(self, operation):
        return dict(result="applied", organ_id="panel", boot_id=self.board["boot_id"],
                    generation=self.board["generation"])

    def authorize(self, target, request):
        self.assertEqual(request["operation"], "ink_authorize")
        self.assertEqual(request["mode"], self.mode)
        self.assertEqual(request["publisher_base64"], self.bundle["publisher"])
        for key in ("hardware_id", "publisher_epoch", "publisher_fingerprint"):
            self.assertEqual(request[key], self.trust[key])
        return self.command(target, self.mode, request["app"],
                            **{k: v for k, v in request.items() if k != "operation"})

    def review(self):
        return dict(plan=self.ink.plan("panel"), mode=self.mode, item_id=self.bundle["id"],
                    fingerprint=self.publisher, sha256=hashlib.sha256(self.elf.read_bytes()).hexdigest(),
                    slot=self.bundle["metadata"]["app"], release=self.bundle["metadata"]["release"], run=True)

    def install(self, review):
        return self.ink.install("panel", self.bundle["id"], review)

    def test_owner_bind_and_guest_install_and_verify_once(self):
        for mode, writes in (("owner", ["stop", "install", "start"]),
                             ("bind", ["stop", "bind", "install", "start"]),
                             ("guest", ["stop", "guest", "start"])):
            with self.subTest(mode=mode):
                self.reset(mode)
                review = self.review()
                self.assertEqual(self.calls, [])
                result = self.install(review)
                self.assertEqual(self.calls, writes)
                self.assertEqual(result["mode"], mode)
                self.assertEqual(result["sha256"], review["sha256"])
                self.assertEqual(result["observed"], self.ink.plan("panel"))
                self.assertEqual(self.board["active_app"], "today")
                self.assertEqual(self.slots, dict(calendar=1, today=9, wallpaper=3, reader=5))
                self.assertEqual(self.trust["publisher_epoch"], 3 if mode == "bind" else 2)
                self.assertEqual(self.trust["publisher_fingerprint"], "a" * 64 if mode == "guest" else self.publisher)

    def test_mcp_installs_through_the_registered_display_gateway(self):
        from starlette.testclient import TestClient
        from check_upgrade import open_mcp
        from mcp_bus import create_app
        from server import Registry
        from user_profile import initialize, profile_id

        settings = self.library.root.parent / "roles.json"
        initialize(settings)
        registry = Registry(settings)
        registry.organs.register("panel", "ee05", "", "")
        gateway = {"host": "fixture", "port": 8411}
        registry.organs.displays["panel"] = gateway
        slots = SUPPORTED["ee05"]

        def request(source, route, **kwargs):
            self.assertEqual(source, gateway)
            if route == "v1/probe":
                state = dict(acknowledged=True, firmware_version="fixture-v1")
            else:
                self.assertEqual(route, "v1/board-app")
                args = json.loads(kwargs["data"])
                op = args["operation"]
                if op == "list":
                    state = dict(self.receipt(op), active=slots.get(self.board["active_app"], 0),
                                 installed_mask=sum(1 << (slots[k] - 32) for k in self.slots),
                                 installed_apps=[k for k in slots if k in self.slots],
                                 installed_releases=self.slots, child_locked=False)
                elif op == "ink_authorize":
                    state = self.authorize("panel", args)
                else:
                    state = self.command("panel", args.pop("operation"), args.pop("app"), **args)
            return BytesIO(json.dumps(state).encode())

        with (patch("gateway_client.request", side_effect=request),
              TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767") as client):
            _, rpc = open_mcp(client)

            def call(name, **arguments):
                result, _ = rpc("tools/call", dict(name=name, arguments=arguments))
                self.assertFalse(result.get("isError"), result.get("content"))
                return result.get("structuredContent") or json.loads(result["content"][0]["text"])

            status = call("hippocampus_status")
            self.assertEqual((status["profile_id"], status["port"]), (profile_id(settings), 8767))
            self.assertIn("devices", call("list_organs"))
            self.assertIn("organs", call("list_capabilities"))
            for mode in ("owner", "bind", "guest"):
                with self.subTest(mode=mode):
                    self.reset(mode)
                    review = self.review()
                    self.assertEqual(call("ee05_ink_plan", organ_id="panel"), review["plan"])
                    self.assertEqual(self.calls, [])
                    reply = call("ee05_ink_install", organ_id="panel", item_id="picture", confirmation=review)
                    self.assertEqual(reply["mode"], mode)
                    self.assertEqual(reply["observed"], call("ee05_ink_plan", organ_id="panel"))
                    self.assertEqual(reply["observed"]["active_app"], "today")
                    self.assertEqual(self.calls.count("install"), int(mode != "guest"))

    def test_empty_calendar_slot_on_idle_board_and_generation_wrap(self):
        self.bundle = self.publish(slot="calendar", item="alternative")
        self.slots.pop("calendar")
        self.board.update(active_app=None, generation=0xffffffff)
        result = self.install(self.review())
        self.assertEqual(self.calls, ["install", "start"])
        self.assertEqual(result["observed"]["generation"], 1)
        self.assertEqual(result["observed"]["active_app"], "calendar")

    def test_stale_or_forged_confirmation_cannot_stop_a_running_app(self):
        review = self.review()
        for field, alternative in (("run", 1), ("release", 9.0), ("mode", "bind"), ("item_id", "other"),
                                   ("slot", "calendar"), ("sha256", "c" * 64), ("fingerprint", "b" * 64)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.install({**review, field: alternative})
        for source, changes in (
            (self.board, dict(boot_id=124, generation=7, active_app=None, child_locked=True)),
            (self.trust, dict(hardware_id="02005e000002", publisher_epoch=3, publisher_fingerprint="d" * 64)),
            (self.slots, dict(reader=7, today=9)),
        ):
            for field, value in changes.items():
                with self.subTest(field=field), patch.dict(source, {field: value}), self.assertRaises(ValueError):
                    self.install(review)
        self.assertEqual(self.calls, [])

    def test_reject_unreliable_board_or_ownership_evidence(self):
        for update in (dict(source="cache"), dict(kind="lcd147"), dict(organ_id="other"),
                       dict(inventory_complete=False), dict(boot_id=True), dict(generation=-1),
                       dict(run_state="idle"), dict(active_app="missing"), dict(active_app={}),
                       dict(apps=[]), dict(apps=None), dict(apps=[None]), dict(apps=[{}]),
                       dict(apps=[dict(id="calendar", release=0)]),
                       dict(apps=[dict(id="calendar", release=1)] * 2)):
            with self.subTest(update=update), patch.object(self.ink, "report", return_value={
                    **self.report("panel"), **update}), self.assertRaises(ValueError):
                self.ink.plan("panel")
        for absent in ("apps", "active_app", "run_state"):
            board = self.report("panel")
            del board[absent]
            with (self.subTest(absent=absent), patch.object(self.ink, "report", return_value=board),
                  self.assertRaises(ValueError)):
                self.ink.plan("panel")
        trust = self.command("panel", "trust_status", "calendar")
        for state in (None, {k: v for k, v in trust.items() if k != "owned"}, dict(trust, owned=False),
                      dict(trust, publisher_fingerprint=None), dict(trust, generation=999)):
            with (self.subTest(state=state), patch.object(self.ink, "command", return_value=state),
                  self.assertRaises(ValueError)):
                self.ink.plan("panel")
        self.assertEqual(self.calls, [])

    def test_exhausted_owner_epoch_rejected_before_stopping_any_app(self):
        self.reset("bind")
        self.trust["publisher_epoch"] = 65535
        with self.assertRaisesRegex(ValueError, "代次"):
            self.install(self.review())
        self.assertEqual(self.calls, [])
        self.assertEqual(self.board["active_app"], "calendar")

    def test_same_or_older_release_incompatible_firmware_and_non_canvas_slot(self):
        for version in (9, 10):
            with patch.dict(self.slots, today=version), self.assertRaises(ValueError):
                self.install(self.review())
        with patch.object(self.ink, "firmware", return_value="fixture-v2"), self.assertRaises(ValueError):
            self.install(self.review())
        self.bundle = self.publish(slot="reader", item="wrong-slot")
        with self.assertRaises(ValueError):
            self.install(self.review())
        self.assertEqual(self.calls, [])

    def test_changed_library_after_review_does_not_stop_the_board(self):
        review = self.review()
        self.bundle = self.publish(release=10)
        with self.assertRaises(ValueError):
            self.install(review)
        review = self.review()
        item = self.library.catalog()["picture"]
        for part in ("share_signature", "manifest", "elf"):
            path = self.library.root / item[part]
            data = path.read_bytes()
            path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
            with self.subTest(part=part), self.assertRaisesRegex(ValueError, "签|摘要"):
                self.install(review)
            path.write_bytes(data)
        self.assertEqual(self.calls, [])

    def test_lost_or_mismatched_receipt_never_replays_a_write(self):
        for step in ("stop", "bind", "guest", "install", "start"):
            for reason in ("timeout", "rejected", "stale", "missing", "generation"):
                with self.subTest(step=step, reason=reason):
                    self.reset(step if step in ("bind", "guest") else "owner")
                    review = self.review()
                    receipt = self.receipt

                    def fault(operation):
                        if operation != step:
                            return receipt(operation)
                        if reason == "timeout":
                            raise TimeoutError()
                        if reason == "missing":
                            return None
                        if reason == "generation":
                            return dict(receipt(operation), generation=1)
                        if reason == "stale":
                            return dict(receipt(operation), boot_id=456)
                        return {"result": "failed"}

                    with (patch.object(self, "receipt", side_effect=fault),
                          self.assertRaises((ValueError, TimeoutError))):
                        self.install(review)
                    writes = self.calls.copy()
                    self.assertEqual(writes[-1], step)
                    self.assertEqual(writes.count(step), 1)
                    with self.assertRaises(ValueError):
                        self.install(review)
                    self.assertEqual(self.calls, writes)

    def test_after_stop_recheck_device_and_slot_before_install(self):
        receipt = self.receipt
        for field in ("hardware_id", "version", "active", "intervening_write"):
            self.reset()

            def changed(operation):
                response = receipt(operation)
                if operation == "stop":
                    if field == "hardware_id":
                        self.trust["hardware_id"] = "02005e000002"
                    elif field == "version":
                        self.slots["reader"] += 1
                    elif field == "intervening_write":
                        self.board["generation"] += 1
                    else:
                        self.board["active_app"] = "calendar"
                return response

            with (self.subTest(field=field), patch.object(self, "receipt", side_effect=changed),
                  self.assertRaises(ValueError)):
                self.install(self.review())
            self.assertEqual(self.calls, ["stop"])

    def test_applied_ack_alone_cannot_prove_ownership_version_or_run_state(self):
        receipt = self.receipt
        for step in ("bind", "guest", "install", "start"):
            self.reset(step if step in ("bind", "guest") else "owner")

            def changed(operation):
                if operation == step:
                    if step in ("bind", "guest"):
                        # A binding must set the new owner. A guest install must preserve the old one.
                        self.trust["publisher_fingerprint"] = "b" * 64
                    elif step == "install":
                        self.slots["today"] -= 1
                    else:
                        self.board["active_app"] = "calendar"
                return receipt(operation)

            with (self.subTest(step=step), patch.object(self, "receipt", side_effect=changed),
                  self.assertRaises(ValueError)):
                self.install(self.review())
            self.assertEqual(self.calls[-1], step)
