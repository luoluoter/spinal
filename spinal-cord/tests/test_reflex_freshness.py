"""Signal age and timeout checks with controlled clocks and no physical I/O."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from reflex import ReflexRuntime, demo
from workflow_apps import WorkflowApps, WorkflowRuns, validate_workflow


class ReflexFreshnessTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.tick, self.wall = 10.0, 1000.0
        self.enterContext(patch("reflex.monotonic", lambda: self.tick))
        self.enterContext(patch("reflex.time", lambda: self.wall))
        self.snapshot = {"devices": [{"identity": "organ:motion", "kind": "lcd147", "state": "ready"},
                                     {"identity": "organ:screen", "kind": "lcd147", "state": "ready"}],
                         "capability_organs": []}
        registry = SimpleNamespace(stop=Event(), snapshot=lambda: self.snapshot,
                                   power=SimpleNamespace(blocked=lambda target: False))
        self.virtual = Mock(return_value={"simulated": True, "verified": True, "mood": "happy"})
        self.writes = Mock()
        commands = {"first_signal": self.virtual, "lcd147_display": self.display}
        self.apps = WorkflowApps(root / "apps.json")
        self.runs = WorkflowRuns(root / "runs")
        self.runtime = ReflexRuntime(registry, self.apps, self.runs, commands,
                                     lambda organ, signal, **_: (organ, signal, "route"))
        self.addCleanup(self.runtime.close)

    def display(self, organ_id, image_base64, run_id, attempt_id):
        intent, _ = self.runtime.reserve_display(run_id, attempt_id, organ_id, ("lcd147_display", "digest"),
                                                 self.snapshot)
        self.writes(organ_id)
        self.runs.record_effect_receipt(run_id, intent, {"display": "acknowledged"})

    def recipe(self):
        workflow = demo()["workflow"]
        workflow["steps"] = workflow["steps"][:1]
        workflow["slots"]["sensor"] = {"kind": "lcd147"}
        workflow["steps"][0]["reflex"]["on"] = {"slot": "sensor", "signal": "imu", "timeout_ms": 10000}
        return workflow

    def arm(self, *, max_age_ms=100, hardware=False):
        workflow = self.recipe()
        rule = workflow["steps"][0]["reflex"]
        if max_age_ms is not None:
            rule["on"]["max_age_ms"] = max_age_ms
        bindings = {"sensor": "motion"}
        if hardware:
            bindings["out"] = "screen"
            workflow["slots"]["out"] = {"kind": "lcd147"}
            rule["show"]["slot"] = "out"
        self.apps.save("wave", workflow, 0)
        run = self.runs.start("one", self.apps.prepare("wave", bindings, self.snapshot))
        self.runtime.execute("one", run["revision"], bindings)

    def publish(self, sample_id, elapsed=0, wall_elapsed=0):
        started, started_wall = self.tick, self.wall
        self.tick += elapsed
        self.wall += wall_elapsed
        sample = SimpleNamespace(organ_id="motion", signal="imu", binding="route", sample_id=sample_id,
                                 monotonic=self.tick, received=self.wall)
        self.runtime.publish(sample, started, started_wall)

    def wait_for(self, state):
        deadline = monotonic() + 2
        while True:
            run = self.runtime.status("one")
            if run.get("reflex_phase", run["status"]) == state:
                return run
            self.assertLess(monotonic(), deadline, run)
            sleep(.005)

    def test_age_is_optional_and_only_valid_for_signal_steps(self):
        workflow = self.recipe()
        validate_workflow(workflow)
        on = workflow["steps"][0]["reflex"]["on"]
        for age in (1, 300000):
            on["max_age_ms"] = age
            validate_workflow(workflow)
        for age in (False, True, 0, -1, 300001, 1.5, "100", None):
            with self.subTest(age=age), self.assertRaises(ValueError):
                on["max_age_ms"] = age
                validate_workflow(workflow)
        delay = demo()["workflow"]
        delay["steps"][0]["reflex"]["on"]["max_age_ms"] = 5
        with self.assertRaises(ValueError):
            validate_workflow(delay)

    def test_slow_read_and_host_suspend_skip_samples_until_fresh_read(self):
        self.arm()
        self.publish("slow", elapsed=.25, wall_elapsed=-.1)
        self.publish("asleep", elapsed=.01, wall_elapsed=.25)
        with self.runtime.changed:
            self.assertIsNone(self.runtime.active["one"].sample_id)
        self.publish("fresh", elapsed=.01, wall_elapsed=.01)
        run = self.wait_for("completed")
        self.assertEqual(run["reports"][-1]["proof"]["sample_id"], "fresh")
        self.virtual.assert_called_once()

    def test_queued_signal_cannot_trigger_after_host_suspend_even_without_age_limit(self):
        self.arm(max_age_ms=None)
        with self.runtime.changed:
            self.publish("queued")
            self.wall += 11
        run = self.wait_for("blocked")
        self.assertIn("超时", run["reports"][-1]["observation"])
        self.virtual.assert_not_called()

    def test_validation_latency_consumes_sample_budget_before_the_action(self):
        self.arm()
        checked = Event()

        def slow_snapshot():
            self.tick += .15
            checked.set()
            return self.snapshot

        with patch.object(self.runtime.registry, "snapshot", slow_snapshot):
            self.publish("queued")
            self.assertTrue(checked.wait(1))
        self.wait_for("waiting")
        self.virtual.assert_not_called()
        self.publish("fresh")
        run = self.wait_for("completed")
        self.assertEqual(run["reports"][-1]["proof"]["sample_id"], "fresh")
        self.virtual.assert_called_once()

    def test_expired_during_render_reuses_the_same_wait_without_reserving_a_write(self):
        self.arm(hardware=True)
        rendered = Event()

        def render(mood):
            self.wall += .2
            rendered.set()
            return b"image"

        with patch("virtual_panel.frame", side_effect=render):
            self.publish("late")
            self.assertTrue(rendered.wait(1))
            self.wait_for("waiting")
        self.writes.assert_not_called()
        self.assertNotIn("effects", self.runtime.status("one"))
        self.publish("current")
        run = self.wait_for("completed")
        self.assertEqual(run["reports"][-1]["proof"]["sample_id"], "current")
        self.writes.assert_called_once_with("screen")

    def test_stale_samples_do_not_extend_the_original_deadline(self):
        self.arm()
        self.publish("slow", elapsed=9, wall_elapsed=9)
        self.wall += 2
        self.publish("too-late")
        run = self.wait_for("blocked")
        self.assertIn("超时", run["reports"][-1]["observation"])
        self.virtual.assert_not_called()
