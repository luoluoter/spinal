from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from starlette.testclient import TestClient

from mcp_bus import create_app
from server import Registry
from workflow_apps import WorkflowApps


PRICE_TAG = {
    "name": "换商品更新价签",
    "purpose": "从价目表查到新商品的价格并同步两个屏幕",
    "inputs": {"price-list": "用户提供的商品和价格"},
    "slots": {"camera": {"kind": "xiao-cam"}, "tag": {"kind": "ee05"},
              "speaker": {"capability": "audio.play@1"}},
    "steps": [{"action": "拍照识别商品，再查价目表", "verify": "商品和价格匹配唯一一行"},
              {"action": "播报并刷新墨水屏，随后更新远处屏幕", "verify": "核对两块屏的刷新结果"}],
}


class WorkflowAppTests(TestCase):
    def test_save_read_prepare_and_archive_over_local_command_interface(self):
        with TemporaryDirectory() as directory:
            settings = Path(directory) / "roles.json"
            registry = Registry(settings)
            snapshot = {
                "devices": [{"identity": "organ:cam", "kind": "xiao-cam", "state": "ready"},
                            {"identity": "organ:tag", "kind": "ee05", "state": "ready"}],
                "capability_organs": [{"organ_id": "speaker", "capabilities": [
                    {"id": "audio.play@1", "available": True}]}],
            }
            with patch.object(registry, "snapshot", return_value=snapshot), TestClient(
                create_app(registry, 8767, enable_mcp=False), base_url="http://127.0.0.1:8767"
            ) as client:
                def run(tool, **args):
                    return client.post("/v1/commands/workflow_app_" + tool, json=args,
                                       headers={"X-Spinal-Command": "1"})

                save = {"app_id": "price-tag", "workflow": PRICE_TAG, "expected_revision": 0}
                self.assertEqual(run("save", **save).json()["revision"], 1)
                self.assertEqual(run("save", **save).status_code, 400)
                self.assertEqual(run("list").json()["apps"][0]["workflow"], PRICE_TAG)
                inventory = "/nervous-system/app-library/workflows"
                app_headers = {"X-Spinal-App-Library": "1", "Origin": "http://127.0.0.1:8767"}
                self.assertEqual(client.post(inventory, headers=app_headers).json()["apps"],
                                 [{"id": "price-tag", "name": PRICE_TAG["name"], "run": None}])
                self.assertEqual(client.post(inventory, headers={**app_headers, "Origin":"https://else.test"}).status_code,
                                 403)
                result = run("prepare", app_id="price-tag", bindings={"camera": "tag"}).json()
                self.assertFalse(result["ready"])
                self.assertEqual([entry["state"] for entry in result["bindings"]],
                                 ["wrong_kind", "needs_selection", "needs_selection"])
                self.assertEqual([entry["choices"] for entry in result["bindings"][1:]],
                                 [["tag"], ["speaker"]])
                self.assertTrue(all(entry["organ_id"] is None for entry in result["bindings"][1:]))
                result = run("prepare", app_id="price-tag", bindings={
                    "camera": "cam", "tag": "tag", "speaker": "speaker",
                }).json()
                self.assertTrue(result["ready"])
                client.post("/v1/commands/workflow_run_start", headers={"X-Spinal-Command": "1"}, json={
                    "run_id": "shop-demo", "app_id": "price-tag",
                    "bindings": {"camera": "cam", "tag": "tag", "speaker": "speaker"},
                }).raise_for_status()
                browser_stop = "/nervous-system/app-library/workflow-stop"
                pending = client.post(inventory, headers=app_headers).json()["apps"][0]["run"]
                self.assertEqual(pending["id"], "shop-demo")
                stale = {"run_id": "shop-demo", "expected_revision": 0}
                self.assertEqual(client.post(browser_stop, headers=app_headers, json=stale).status_code, 409)
                stopped = client.post(browser_stop, headers=app_headers,
                                      json={**stale, "expected_revision": pending["revision"]})
                self.assertEqual(stopped.json()["status"], "stopped")
                self.assertEqual(client.post(inventory, headers=app_headers).json()["apps"][0]["run"]["status"],
                                 "stopped")
                self.assertEqual(run("save", **{**save, "expected_revision": 1, "archived": True}).status_code, 200)
                self.assertEqual(client.post(inventory, headers=app_headers).json()["apps"], [])
                self.assertEqual(run("prepare", app_id="price-tag", bindings={}).status_code, 400)
            self.assertTrue(WorkflowApps(settings.with_name("workflow-apps.json")).catalog()["price-tag"]["archived"])

    def test_transport_and_remote_owner_are_distinct_requirements(self):
        from workflow_apps import binding_report

        slots = {"screen": {"kind": "lcd147", "transport": "USB", "owner": "relay"}}
        screen = {"identity": "organ:screen", "kind": "lcd147", "state": "ready", "transport": "USB"}
        snapshot = {"devices": [screen], "capability_organs": [], "organ_routes": [], "topology": {"hosts": [
            {"role": "relay-brain", "name": "Stockroom", "display_owner_state": "service_unreachable"},
            {"role": "relay-brain", "name": "Counter", "display_owner_state": "no_ready_display"},
            {"role": "relay-brain", "name": "Office", "error": "SSH unreachable", "display_owner_state": "unverified"},
            {"role": "relay-brain", "name": "Workshop"},
            {"role": "ganglion", "name": "Camera gateway"},
        ]}}
        pending, = binding_report(slots, {"screen": "screen"}, snapshot)
        self.assertEqual(pending["state"], "needs_relay_owner")
        self.assertEqual(pending["relay_checks"], [
            {"name": "Stockroom", "state": "service_unreachable"},
            {"name": "Counter", "state": "no_ready_display"},
            {"name": "Office", "state": "host_unreachable"},
            {"name": "Workshop", "state": "owner_unconfigured"},
        ])
        self.assertEqual(binding_report(slots, {}, snapshot)[0]["choices"], [])
        snapshot["organ_routes"] = [{"organ_id": "screen"}]
        self.assertEqual(binding_report(slots, {"screen": "screen"}, snapshot)[0]["state"], "ready")
        self.assertEqual(binding_report(slots, {}, snapshot)[0]["choices"], ["screen"])
        screen["transport"] = "Wi-Fi"
        self.assertEqual(binding_report(slots, {}, snapshot)[0]["choices"], [])

    def test_run_can_resume_after_restart_without_replaying_verified_steps(self):
        from workflow_apps import WorkflowRuns

        with TemporaryDirectory() as directory:
            root = Path(directory) / "workflow-runs"
            workflow = {**PRICE_TAG, "slots": {"camera": {"kind": "xiao-cam"}}}
            snapshot = {"devices": [{"identity": "organ:cam", "kind": "xiao-cam", "state": "ready",
                                     "usb_identity": "usb:fixture-camera"}],
                        "capability_organs": []}
            definitions = WorkflowApps(Path(directory) / "workflow-apps.json")
            definitions.save("price-tag", workflow, 0)
            prepared = definitions.prepare("price-tag", {"camera": "cam"}, snapshot)
            run = WorkflowRuns(root)
            self.assertEqual(run.start("round-1", prepared)["revision"], 1)
            self.assertEqual(run.start("round-1", prepared)["revision"], 1)
            with self.assertRaisesRegex(ValueError, "不可用"):
                run.advance("round-1", 1, "begin", "", {**snapshot, "devices": []})
            self.assertEqual(run.advance("round-1", 1, "begin", "", snapshot)["status"], "in_progress")
            with self.assertRaisesRegex(ValueError, "已变化"):
                run.advance("round-1", 1, "begin", "", snapshot)
            self.assertEqual(run.advance("round-1", 2, "verified", "Sample photo matched one price")["step"], 1)
            run.advance("round-1", 3, "begin", "", snapshot)
            attempt_id = run.read("round-1")["attempt_id"]
            run.authorize_attempt("round-1", attempt_id, "cam", ("lcd147_display", "digest"))
            with self.assertRaisesRegex(ValueError, "已登记"):
                WorkflowRuns(root).authorize_attempt("round-1", attempt_id, "cam", ("lcd147_display", "digest"))
            self.assertEqual(run.advance("round-1", 4, "blocked", "No display receipt")["step"], 1)

            definitions.save("price-tag", {**workflow, "name": "Updated"}, 1, archived=True)
            reopened = WorkflowRuns(root)
            record = reopened.read("round-1")
            self.assertEqual((record["status"], record["step"], record["app_revision"]), ("blocked", 1, 1))
            self.assertEqual(reopened.recent("price-tag")["runs"][0]["status"], "blocked")
            with self.assertRaisesRegex(ValueError, "依据"):
                reopened.advance("round-1", 5, "retry", "")
            reopened.advance("round-1", 5, "retry", "Checked that the display still shows the old price")
            swapped = {**snapshot, "devices": [{**snapshot["devices"][0], "usb_identity": "usb:other-camera"}]}
            with self.assertRaisesRegex(ValueError, "USB 绑定已变化"):
                reopened.advance("round-1", 6, "begin", "", swapped)
            self.assertEqual(reopened.read("round-1")["step"], 1)
            reopened.advance("round-1", 6, "begin", "", snapshot)
            self.assertEqual(reopened.advance("round-1", 7, "verified", "Both displays confirmed")["status"], "completed")
            with self.assertRaisesRegex(ValueError, "当前"):
                reopened.advance("round-1", 8, "begin", "", snapshot)
