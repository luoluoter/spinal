"""Reflex execution and recovery with isolated per-user state and no hardware."""
from copy import deepcopy
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from starlette.testclient import TestClient

from mcp_bus import create_app
from reflex import demo, MAX_PENDING
from server import Registry
from user_profile import write_private_json
from workflow_apps import validate_workflow, WorkflowApps, WorkflowRuns


class ReflexRuntimeTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.settings = self.root / "roles.json"
        self.catalog = WorkflowApps(self.root / "workflow-apps.json")
        self.runs = WorkflowRuns(self.root / "workflow-runs")
        self.registry = Registry(self.settings)
        self.snapshot = {"devices": [{"identity": "organ:panel", "state": "ready",
                                      "kind": "ee05", "usb_identity": "usb:fixture"}],
                         "capability_organs": []}
        self.registry.snapshot = lambda: deepcopy(self.snapshot)
        self.clients = self.enterContext(ExitStack())
        self.connect()

    def connect(self):
        app = create_app(self.registry, 8767, enable_mcp=False)
        self.client = self.clients.enter_context(TestClient(app, base_url="http://127.0.0.1:8767"))

    def call(self, tool, *, rejection=False, **arguments):
        result = self.client.post("/v1/commands/workflow_" + tool, json=arguments,
                                  headers={"X-Spinal-Command": "1"})
        self.assertEqual(result.status_code, 400 if rejection else 200, result.text)
        return result.json()

    def start(self, delay=20, *, panel=False, signal=False, count=1):
        recipe = demo()["workflow"]
        recipe["steps"] = recipe["steps"][:count]
        for step in recipe["steps"]:
            step["reflex"]["on"] = {"delay_ms": delay}
            if panel:
                recipe["slots"]["out"] = {"kind": "ee05"}
                step["reflex"]["show"]["slot"] = "out"
            if signal:
                recipe["slots"]["sensor"] = {"kind": "lcd147"}
                step["reflex"]["on"] = {"slot": "sensor", "signal": "imu", "timeout_ms": delay}
        if signal:
            self.snapshot["devices"].append({"identity": "organ:motion", "state": "ready", "kind": "lcd147"})
            self.registry.organs.register("motion", "lcd147", "", "")
            self.registry.organs.imus["motion"] = {"host": "fixture.invalid", "port": 1}
        self.bindings = {**({"out": "panel"} if panel else {}), **({"sensor": "motion"} if signal else {})}
        self.call("app_save", app_id="wave", workflow=recipe)
        self.call("run_start", app_id="wave", bindings=self.bindings, run_id="test")
        return recipe

    def execute(self, revision=1, *, rejection=False):
        return self.call("run_execute", run_id="test", expected_revision=revision,
                         confirm_bindings=self.bindings, rejection=rejection)

    def wait_for(self, state):
        deadline = time.monotonic() + 3
        while True:
            run = self.call("run_status", run_id="test")
            if run["status"] == state:
                return run
            if time.monotonic() > deadline:
                self.fail(run)
            time.sleep(.01)

    def test_two_steps_run_without_agent_and_verify_each_frame(self):
        self.start(count=2)
        run = self.execute()
        self.assertEqual(run["reflex_phase"], "waiting")
        final = self.wait_for("completed")
        self.assertEqual(final["step"], 2)
        proofs = [event["proof"] for event in final["reports"] if event["event"] == "verified"]
        self.assertEqual([p["mood"] for p in proofs], ["happy", "love"])
        self.assertTrue(all(p["verified"] and p["simulated"] for p in proofs))
        self.assertNotIn("effects", final)
        self.execute(final["revision"], rejection=True)

    def test_stop_disarms_and_does_not_allow_manual_attempts_or_duplicate_workers(self):
        self.start(200, panel=True)
        self.registry.organs.register("panel", "ee05", "", "", usb_identity="usb:fixture")
        self.registry.display_usb = Mock()
        current = self.execute()
        self.execute(current["revision"], rejection=True)
        self.call("run_report", run_id="test", expected_revision=2, event="verified",
                  observation="ignored", rejection=True)
        response = self.client.post("/v1/commands/ee05_display", headers={"X-Spinal-Command": "1"},
                                    json={"organ_id": "panel", "run_id": "test", "image_base64": "",
                                          "attempt_id": current["attempt_id"]})
        self.assertIn("只能由运行时执行", response.json()["error"])
        self.call("run_report", run_id="test", expected_revision=2, event="stop")
        time.sleep(.25)
        run = self.wait_for("stopped")
        self.assertNotIn("effects", run)
        self.registry.display_usb.assert_not_called()

    def test_delay_rechecks_binding_and_archive_before_display(self):
        self.start(80, panel=True)
        self.execute()
        self.snapshot["devices"][0]["usb_identity"] = "usb:replacement"
        blocked = self.wait_for("blocked")
        self.assertNotIn("effects", blocked)
        self.snapshot["devices"][0]["usb_identity"] = "usb:fixture"
        retried = self.call("run_report", run_id="test", expected_revision=blocked["revision"],
                            event="retry", observation="原设备恢复，未曾下发")
        self.execute(retried["revision"])
        self.catalog.save("wave", blocked["workflow"], 1, archived=True)
        self.assertNotIn("effects", self.wait_for("blocked"))

    def test_timeout_never_polls_sensors_or_displays(self):
        self.start(signal=True)
        self.execute()
        run = self.wait_for("blocked")
        self.assertIn("超时", run["reports"][-1]["observation"])
        self.assertNotIn("effects", run)
        self.call("run_report", run_id="test", expected_revision=run["revision"], event="verified",
                  observation="ignored", rejection=True)

    def test_missing_imu_route_fails_before_arming(self):
        self.start(signal=True)
        self.registry.organs.imus.clear()
        self.assertIn("IMU", self.execute(rejection=True)["error"])
        self.assertEqual(self.runs.read("test")["status"], "ready")

    def test_only_fresh_imu_from_the_original_route_is_accepted(self):
        self.start(3000, signal=True)
        started, release = Event(), Event()

        def reply(*args, **kwargs):
            started.set()
            release.wait(2)
            return BytesIO(b'{"hello":{"board":"xiao147"},"samples":[1,2,3]}')

        def read():
            response = self.client.post("/v1/commands/read_signal", headers={"X-Spinal-Command": "1"},
                                        json={"organ_id": "motion", "signal": "imu"})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["sample_id"]

        with patch("mcp_bus.request", side_effect=reply), ThreadPoolExecutor(1) as pool:
            pending = pool.submit(read)
            self.assertTrue(started.wait(1))
            self.execute()
            release.set()
            pending.result(2)
            self.registry.organs.imus["motion"]["port"] = 2
            read()
            self.assertEqual(self.call("run_status", run_id="test").get("reflex_phase"), "waiting")
            self.registry.organs.imus["motion"]["port"] = 1
            accepted = read()
        result = self.wait_for("completed")
        self.assertEqual(result["reports"][-1]["proof"]["sample_id"], accepted)
        self.assertNotIn("samples", str(result))

    def test_restart_requires_explicit_rearm_of_untriggered_wait(self):
        self.start(120)
        self.execute()
        self.clients.close()
        self.connect()
        time.sleep(.15)
        run = self.wait_for("in_progress")
        self.assertEqual(run["reflex_phase"], "interrupted")
        self.execute(run["revision"])
        self.assertEqual(self.wait_for("completed")["step"], 1)

    def test_stop_during_io_keeps_late_receipt_but_never_sends_next_step(self):
        self.start(panel=True, count=2)
        self.registry.organs.register("panel", "ee05", "", "", usb_identity="usb:fixture")
        dispatched, resume, done = Event(), Event(), Event()

        def delayed(*args):
            dispatched.set()
            resume.wait(2)
            done.set()
            return {"ticket": 22, "refresh": "complete"}

        self.registry.display_usb = Mock(side_effect=delayed)
        self.execute()
        self.assertTrue(dispatched.wait(2))
        stopped = self.call("run_report", run_id="test", expected_revision=2, event="stop")
        self.assertNotIn("receipt", stopped["effects"][0])
        resume.set()
        self.assertTrue(done.wait(2))
        deadline = time.monotonic() + 2
        while "receipt" not in self.runs.read("test")["effects"][0]:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.01)
        self.assertEqual(self.runs.read("test")["status"], "stopped")
        self.registry.display_usb.assert_called_once()

    def test_reconcile_interrupted_writes_without_replay(self):
        self.start(panel=True)
        self.registry.display_usb = Mock()
        for name, ticket, status in (("missing", None, "blocked"), ("done", 9, "completed")):
            self.call("run_start", app_id="wave", bindings=self.bindings, run_id=name)
            running = self.runs.advance(name, 1, "begin", "", self.snapshot)
            # Simulate a process crash between reservation / acknowledgement and advancement.
            effect = {"attempt_id": running["attempt_id"], "organ_id": "panel", "action": "ee05_display",
                      "payload_digest": "fixture"}
            if ticket:
                effect["receipt"] = {"refresh": "complete", "ticket": ticket}
            write_private_json(self.runs.path(name), {**running, "effects": [effect]})
            result = self.call("run_execute", run_id=name, expected_revision=2, confirm_bindings=self.bindings)
            self.assertEqual(result["status"], status)
        self.registry.display_usb.assert_not_called()

    def test_bounded_concurrency_and_legacy_steps_stay_manual(self):
        recipe = self.start(60000)
        self.execute()
        for i in range(1, MAX_PENDING + 1):
            self.call("run_start", app_id="wave", run_id=str(i), bindings={})
            self.call("run_execute", run_id=str(i), expected_revision=1, rejection=i == MAX_PENDING)
        del recipe["steps"][0]["reflex"]
        self.call("app_save", app_id="manual", workflow=recipe)
        self.call("run_start", run_id="manual", app_id="manual", bindings={})
        self.call("run_execute", run_id="manual", expected_revision=1, rejection=True)

    def test_rejects_mixed_text_steps_unknown_commands_invalid_times_and_wrong_roles(self):
        for rule in [None, {}, {"on": {"delay_ms": False}, "show": {"mood": "love"}},
                     {"on": {"delay_ms": 300001}, "show": {"mood": "happy"}},
                     {"on": {"delay_ms": 3}, "show": {"mood": "love", "slot": "unknown"}},
                     {"on": {"delay_ms": 3}, "show": {"mood": "love", "command": "unknown"}}]:
            recipe = demo()["workflow"]
            recipe["steps"][0]["reflex"] = rule
            with self.assertRaises(ValueError):
                validate_workflow(recipe)
        del recipe["steps"][0]["reflex"]
        with self.assertRaises(ValueError):
            validate_workflow(recipe)
