"""Registration of workflow tools for the Spinal MCP server."""
from pathlib import Path
from typing import Literal
from workflow_apps import WorkflowRuns
from reflex import ReflexRuntime, demo
from ganglion_reflex import register_ganglion_reflex
import json
from types import SimpleNamespace


def register_workflow(expose, registry, workflows, commands, sensor_binding):
    @expose(threaded=True)
    def workflow_app_templates() -> dict:
        """Read built-in zero-code App templates without installing or running them."""
        directory = Path(__file__).resolve().parents[2] / "apps" / "price-tag"
        templates = [
            {"id": key, "workflow": json.loads((directory / filename).read_text(encoding="utf-8"))}
            for key, filename in (("price-tag", "workflow.json"), ("price-tag-mac", "workflow-mac.json"))
        ]
        return {"templates": [*templates, demo()]}

    @expose(threaded=True)
    def workflow_app_list() -> dict:
        """List reusable user-defined agent workflows and their revisions."""
        return {"apps": list(workflows.catalog().values())}

    @expose(threaded=True)
    def workflow_app_save(app_id: str, workflow: dict, expected_revision: int = 0, archived: bool = False,
                          preferred_organs: dict[str, str] | None = None) -> dict:
        """Save a user-requested workflow without running it. Pass the current revision to edit or archive.

        The workflow object has exactly name, purpose, inputs, slots, and steps.
        The App ID, input IDs, and role IDs use lowercase letters, digits, and hyphens
        only, beginning with a letter or digit. Inputs map IDs to descriptions. Slots map role IDs to
        requirements such as {"capability": "camera.capture@1"} or {"kind": "lcd147"}.
        Steps is a list of objects with action and verify strings.
        For a bounded reflex, use no inputs and add reflex to EVERY step. See reflex-demo.
        Example: {"on":{"slot":"sensor","signal":"imu","timeout_ms":30000,"max_age_ms":500},
        "show":{"slot":"panel","mood":"love"}}. A delay_ms can replace the signal trigger.
        Optional max_age_ms limits time from acquisition start to dispatch (1–300000 ms).
        Old signals do not cause a refresh or extend timeout_ms.
        Omit the show slot for a virtual screen. Real panels must be lcd147 or ee05.
        Use preferred_organs to map those same role IDs to user-confirmed organ IDs
        (for example {"camera": "mac-camera"}). Omit it to retain compatible preferences,
        or pass an empty object to clear them.
        """
        return workflows.save(app_id, workflow, expected_revision, archived, preferred_organs)

    @expose(threaded=True)
    def workflow_app_prepare(app_id: str, bindings: dict) -> dict:
        """Read a saved workflow and check user-selected device IDs against current readiness. Does not operate any device."""
        return workflows.prepare(app_id, bindings, registry.snapshot())

    workflow_runs = WorkflowRuns(registry.settings.with_name("workflow-runs"))
    reflexes = ReflexRuntime(registry, workflows, workflow_runs, commands, sensor_binding)
    register_ganglion_reflex(expose, registry, commands, reflexes)

    def remember_workflow_receipt(run_id, intent, receipt):
        try:
            workflow_runs.record_effect_receipt(run_id, intent, receipt)
        except (OSError, ValueError):
            with registry.lock:
                registry.event("MCP", "流程收到设备回执，但写入运行记录失败")

    @expose(threaded=True)
    def workflow_run_start(run_id: str, app_id: str, bindings: dict) -> dict:
        """After confirming inputs and devices, start a run record without calling devices.

        Choose a run ID of 1–48 lowercase letters, digits, and hyphens, starting with a letter or digit.
        Bindings map workflow roles to the confirmed organ IDs. The run does not store the user's input values.
        """
        return workflow_runs.start(run_id, workflows.prepare(app_id, bindings, registry.snapshot()))

    @expose(threaded=True)
    def workflow_run_execute(run_id: str, expected_revision: int, confirm_bindings: dict | None = None) -> dict:
        """Arm a saved reflex once, or reconcile an interrupted run by ID. Never executes free text.

        Inspect the structured steps, not just the labels. For hardware, confirm user intent and
        pass the exact slot-to-organ bindings. Waits for fresh samples, never initiates capture.
        Read workflow_run_status for progress and receipts. Use workflow_run_report stop to cancel
        pending steps. After restart an untriggered wait starts again, reserved writes never replay.
        """
        return reflexes.execute(run_id, expected_revision, confirm_bindings)

    @expose(threaded=True)
    def workflow_run_status(run_id: str | None = None, app_id: str | None = None) -> dict:
        """Read a run or list the most recent runs, optionally filtered by App ID."""
        return reflexes.status(run_id) if run_id is not None else workflow_runs.recent(app_id)

    @expose(threaded=True)
    def workflow_run_report(run_id: str, expected_revision: int,
                            event: Literal["begin", "verified", "blocked", "retry", "stop"],
                            observation: str = "") -> dict:
        """Track a step and its attempt ID. If a blocked step is later confirmed, report verified without replay.

        Keep observations to a short result or failure summary. Leave out raw inputs, images, audio, and credentials.
        Stop cancels pending reflex steps. It cannot undo a device call already sent.
        """
        snapshot = registry.snapshot() if event == "begin" else None
        return reflexes.report(run_id, expected_revision, event, observation, snapshot)
    return SimpleNamespace(
        reflexes=reflexes,
        remember_workflow_receipt=remember_workflow_receipt,
        workflow_app_list=workflow_app_list,
        workflow_run_report=workflow_run_report,
        workflow_run_status=workflow_run_status,
        workflow_runs=workflow_runs,
    )
