"""Isolated edge commands and controller routing. No SSH connection or physical I/O."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import patch

from starlette.testclient import TestClient

from body.client import SPINAL_PROTOCOL_VERSION
from ganglion_reflex import remote_reflex
from mcp_bus import create_app
from reflex import demo
from server import Registry
from user_profile import write_private_json


class GanglionReflexTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.registry = Registry(self.root / "roles.json")
        self.registry.adapters.local.clear()
        self.registry.organs.register("panel", "lcd147", "", "", usb_identity="usb:fixture")
        self.registry.devices["/dev/fixture"] = (object(), {
            "identity": "usb:fixture", "usb_identity": "usb:fixture", "path": "/dev/fixture",
            "name": "panel", "kind": "lcd147", "state": "ready", "identified": True,
        })
        self.display = self.enterContext(patch.object(self.registry, "display_lcd",
                                                       return_value={"display": "acknowledged"}))
        self.client = self.enterContext(TestClient(create_app(self.registry, 8767, enable_mcp=False),
                                                   base_url="http://127.0.0.1:8767"))

    def call(self, tool, *, reject=False, **params):
        response = self.client.post("/v1/commands/" + tool, headers={"X-Spinal-Command": "1"},
                                    json=params)
        self.assertEqual(response.status_code, 400 if reject else 200, response.text)
        return response.json()

    def prepare(self, *, screen=False, delay=30, valid_ms=5000):
        recipe = demo()["workflow"]
        self.bindings = {}
        for step in recipe["steps"]:
            step["reflex"]["on"] = {"delay_ms": delay}
        if screen:
            recipe["slots"]["display"] = {"kind": "lcd147"}
            recipe["steps"][-1]["reflex"]["show"]["slot"] = "display"
            self.bindings["display"] = "panel"
        self.call("workflow_app_save", app_id="test", workflow=recipe)
        self.call("workflow_run_start", run_id="wave", app_id="test", bindings=self.bindings)
        self.grant = self.call("ganglion_reflex_authorize", ganglion_id="edge", run_id="wave",
                               expected_revision=1, confirm_bindings=self.bindings, valid_ms=valid_ms)
        self.assertEqual(self.grant["state"], "authorized")
        self.assertEqual(self.grant["simulated"], not screen)

    def control(self, action, *, ganglion="edge", reject=False):
        return self.call("ganglion_reflex_local", operation=action, permit_id=self.grant["permit_id"],
                         ganglion_id=ganglion, reject=reject)

    def wait_for(self, state):
        deadline = monotonic() + 3
        while True:
            summary = self.control("status")
            if summary["state"] == state:
                return summary
            if monotonic() >= deadline:
                self.fail(summary)
            sleep(.02)

    def test_one_grant_one_execution_and_only_a_summary_leaves_the_host(self):
        self.prepare(screen=True)
        self.control("execute", ganglion="elsewhere", reject=True)
        self.control("reboot", reject=True)
        self.call("ganglion_reflex_authorize", ganglion_id="edge", run_id="wave",
                  expected_revision=1, confirm_bindings=self.bindings, reject=True)
        self.assertEqual(self.control("execute")["state"], "in_progress")
        self.control("execute")
        summary = self.wait_for("completed")
        self.assertEqual(summary, {"state": "completed", "simulated": False, "step": 2, "total": 2,
                                   "verified": 2})
        self.assertEqual(self.control("execute"), summary)
        self.display.assert_called_once()

    def test_stop_does_not_grant_permission_to_replay(self):
        self.prepare(screen=True, delay=200)
        self.control("execute")
        self.assertEqual(self.control("stop")["state"], "stopped")
        self.assertEqual(self.control("execute")["state"], "stopped")
        self.assertEqual(self.call("workflow_run_status", run_id="wave")["status"], "stopped")
        self.display.assert_not_called()

    def test_expiration_while_waiting_prevents_display(self):
        self.prepare(screen=True, delay=300, valid_ms=100)
        self.control("execute")
        self.wait_for("expired")
        self.assertEqual(self.call("workflow_run_status", run_id="wave")["status"], "blocked")
        self.display.assert_not_called()

    def test_unstarted_grant_cannot_stop_an_independent_local_run(self):
        self.prepare(delay=1000)
        self.call("workflow_run_execute", run_id="wave", expected_revision=1)
        self.assertEqual(self.control("stop")["state"], "expired")
        self.assertEqual(self.call("workflow_run_status", run_id="wave")["status"], "in_progress")

    def test_blocked_grant_does_not_inherit_a_later_manual_recovery(self):
        self.prepare(screen=True)
        self.display.return_value = {"display": "pending"}
        self.control("execute")
        failed = self.wait_for("blocked")
        self.assertEqual(failed["verified"], 1)
        run = self.call("workflow_run_status", run_id="wave")
        self.call("workflow_run_report", run_id="wave", expected_revision=run["revision"],
                  event="verified", observation="independent manual check")
        self.assertEqual(self.control("execute"), failed)
        self.display.assert_called_once()

    def test_route_changed_during_render_aborts_before_reservation(self):
        self.prepare(screen=True)
        from virtual_panel import frame

        def render(mood):
            result = frame(mood)
            if mood == "love":
                with self.registry.lock:
                    self.registry.organs.records["panel"]["endpoint"] = "127.0.0.1:1234"
            return result

        with patch("virtual_panel.frame", side_effect=render):
            self.control("execute")
            self.wait_for("blocked")
        self.display.assert_not_called()
        self.assertNotIn("effects", self.call("workflow_run_status", run_id="wave"))

    def test_controller_requires_challenge_protocol_and_allowlisted_result(self):
        settings = self.registry.settings
        write_private_json(settings.with_name("ganglions.json"),
                           {"edge": {"address": "edge.invalid", "ssh_target": "edge"}})
        self.prepare()
        key = self.grant["permit_id"]

        def probe(target, command, **options):
            return {"acknowledged": True, "ganglion_id": "edge", "challenge": command[-1].split("/")[-1],
                    "spinal_protocol_version": SPINAL_PROTOCOL_VERSION, "reflex_enabled": True}

        def proxy(target, command, payload, **options):
            self.assertEqual(target, "edge")
            self.assertNotIn(key, " ".join(command))
            data = json.loads(payload)
            self.assertEqual(data["permit_id"], key)
            return {**{k: data[k] for k in ("ganglion_id", "challenge", "spinal_protocol_version")},
                    "acknowledged": True, "result": self.control(data["operation"])}

        with patch("ganglion_scan.remote_json", side_effect=probe), patch("ganglion_reflex.remote_json") as send:
            send.side_effect = proxy
            result = remote_reflex(settings, "edge", "execute", key)
            self.assertEqual(result["state"], "in_progress")
            send.side_effect = lambda *a, **kw: {**proxy(*a, **kw), "challenge": "invalid"}
            with self.assertRaises(ValueError):
                remote_reflex(settings, "edge", "status", key)
            send.side_effect = OSError("private connection detail")
            with self.assertRaisesRegex(ValueError, "原授权"):
                remote_reflex(settings, "edge", "execute", key)
            send.side_effect = proxy
            self.wait_for("completed")
            self.assertEqual(remote_reflex(settings, "edge", "status", key)["verified"], 2)
            with patch("ganglion_reflex.probe", return_value={"spinal_protocol_version": "other"}):
                with self.assertRaises(ValueError):
                    remote_reflex(settings, "edge", "execute", key)
