import tempfile
import unittest
from pathlib import Path

from body.xiao_cam import JpegStream
from organs import OrganStore


def camera(serial, path):
    return {"identity": f"usb:{serial}", "path": path, "kind": "xiao-cam",
            "name": "XIAO Cam", "state": "ready"}


class OrganInstancesTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = OrganStore(Path(directory.name) / "organs.json")

    def test_two_same_model_cameras_remain_distinct(self):
        self.store.register("desk-cam", "xiao-cam", "桌面", "", "usb:desk")
        self.store.register("paper-cam", "xiao-cam", "墨水屏", "", "usb:paper")
        self.store.register("lcd147", "lcd147", "", "")
        devices = [camera("paper", "/dev/paper"), camera("desk", "/dev/desk")]
        by_id = {item["identity"]: item for item in self.store.snapshot(devices)}
        self.assertEqual(by_id["organ:desk-cam"]["path"], "/dev/desk")
        self.assertEqual(by_id["organ:paper-cam"]["path"], "/dev/paper")
        self.assertFalse(by_id["organ:lcd147"]["identified"])
        with self.assertRaisesRegex(ValueError, "指定 organ_id"):
            self.store.resolve("xiao-cam", None)
        remaining = {item["identity"]: item for item in self.store.snapshot(devices[:1])}
        self.assertEqual(remaining["organ:desk-cam"]["state"], "offline")
        self.assertEqual(remaining["organ:paper-cam"]["path"], "/dev/paper")

    def test_discovery_preserves_identity_and_user_role(self):
        self.store.discover_usb("xiao-cam", None)
        self.assertFalse(self.store.records)
        self.store.discover_usb("xiao-cam", "usb:desk")
        organ_id, record = self.store.resolve("xiao-cam", None)
        self.assertEqual(record["role"], "")
        self.store.register(organ_id, "xiao-cam", "桌面", "")
        reopened = OrganStore(self.store.path)
        reopened.discover_usb("xiao-cam", "usb:desk")
        reopened.discover_usb("xiao-cam", "usb:paper")
        self.assertEqual(len(reopened.records), 2)
        self.assertEqual(reopened.records[organ_id]["role"], "桌面")

    def test_same_physical_endpoint_cannot_bind_twice(self):
        self.store.register("a", "xiao-cam", "", "", "usb:serial-a")
        with self.assertRaisesRegex(ValueError, "已经绑定"):
            self.store.register("b", "xiao-cam", "", "", "usb:serial-a")
        self.store.register("c", "xiao-cam", "", "127.0.0.1:8001")
        with self.assertRaisesRegex(ValueError, "已经绑定"):
            self.store.register("d", "xiao-cam", "", "127.0.0.1:8001")

    def test_restore_usb_binding_uses_live_device_and_persists_original_id(self):
        from starlette.testclient import TestClient
        from mcp_bus import create_app
        from server import Registry

        registry = Registry(self.store.path.with_name("roles.json"))
        store = registry.organs
        store.register("saved-camera", "xiao-cam", "收银台", "")
        store.discover_usb("xiao-cam", "usb:shop")
        discovered_id = next(key for key in store.records if key != "saved-camera")
        arguments = {"organ_id": "saved-camera", "discovered_id": discovered_id,
                     "usb_identity": "usb:shop"}
        path = "/v1/commands/restore_usb_binding"
        headers = {"X-Spinal-Command": "1"}
        with TestClient(create_app(registry, 8767, enable_mcp=False),
                        base_url="http://127.0.0.1:8767") as client:
            self.assertEqual(client.post(path, json=arguments, headers=headers).status_code, 400)
            device = camera("shop", "/dev/fixture")
            registry.devices[device["path"]] = (object(), device)
            store.register(discovered_id, "xiao-cam", "在用设备", "")
            self.assertEqual(client.post(path, json=arguments, headers=headers).status_code, 400)
            self.assertEqual(store.records["saved-camera"]["usb_identity"], "")
            store.register(discovered_id, "xiao-cam", "", "")
            response = client.post(path, json=arguments, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(client.post(path, json=arguments, headers=headers).status_code, 200)
            ready = next(item for item in response.json()["devices"]
                         if item["identity"] == "organ:saved-camera")
            self.assertEqual((ready["state"], ready["path"]), ("ready", device["path"]))
        reopened = OrganStore(store.path)
        self.assertNotIn(discovered_id, reopened.records)
        self.assertEqual(reopened.records["saved-camera"]["role"], "收银台")
        self.assertEqual(reopened.records["saved-camera"]["usb_identity"], "usb:shop")

    def test_setup_page_restores_only_current_local_usb_choices(self):
        from unittest.mock import patch

        from starlette.testclient import TestClient

        from mcp_bus import create_app
        from server import Registry

        registry = Registry(self.store.path.with_name("roles.json"))
        store = registry.organs
        store.register("saved-screen", "lcd147", "原来的屏幕", "")
        device = {"identity": "usb:screen", "path": "/dev/fixture-screen", "kind": "lcd147",
                  "name": "LCD147", "state": "ready"}
        registry.devices[device["path"]] = (object(), device)
        store.discover_usb("lcd147", "usb:screen")
        discovered_id = next(key for key in store.records if key != "saved-screen")
        app = create_app(registry, 8767, enable_mcp=False)
        origin = "http://127.0.0.1:8767"
        headers = {"Origin": origin, "X-Spinal-Setup": "1"}
        with patch("nerve_scan.lcd_ack", return_value=False), TestClient(app, base_url=origin) as client:
            scan_path = "/nervous-system/scan"
            scan_headers = {"Origin": origin, "X-Spinal-Scan": "1"}
            scan = client.post(scan_path, headers=scan_headers).json()
            saved = next(item for item in scan["setup_candidates"] if item.get("organ_id") == "saved-screen")
            choice, = saved["usb_choices"]
            self.assertEqual(choice["discovered_id"], discovered_id)
            args = {"organ_id": "saved-screen", "discovered_id": discovered_id, "usb_identity": "usb:screen"}
            route = "/nervous-system/setup/restore-usb"
            self.assertEqual(client.post(route, json=args).status_code, 403)
            self.assertEqual(client.post(route, json=args, headers={**headers, "Origin": "https://other.test"}).status_code, 403)
            registry.devices.clear()
            self.assertEqual(client.post(route, json=args, headers=headers).status_code, 409)
            self.assertEqual(store.records["saved-screen"]["usb_identity"], "")
            registry.devices[device["path"]] = (object(), device)
            self.assertEqual(client.post(route, json=args, headers=headers).json()["result"], "bound")
            self.assertNotIn(discovered_id, store.records)
            scan = client.post(scan_path, headers=scan_headers).json()
            self.assertNotIn("saved-screen", {item.get("organ_id") for item in scan["setup_candidates"]})

    def test_jpeg_stream_waits_for_complete_frames_per_device(self):
        parser_a, parser_b = JpegStream(), JpegStream()
        frame_a = b"\xff\xd8" + b"A" * 160 + b"\xff\xd9"
        frame_b = b"\xff\xd8" + b"B" * 200 + b"\xff\xd9"
        self.assertEqual(list(parser_a.feed(b"CAM: OK\nFRAME 164\n" + frame_a[:80])), [])
        self.assertEqual(list(parser_b.feed(b"FRAME 204\n" + frame_b)), [frame_b])
        self.assertEqual(list(parser_a.feed(frame_a[80:])), [frame_a])


    def test_replace_usb_keeps_logical_id_and_rejects_an_old_device_that_reappeared(self):
        from starlette.testclient import TestClient
        from mcp_bus import create_app
        from server import Registry

        registry = Registry(self.store.path.with_name("roles.json"))
        store = registry.organs
        store.register("saved-camera", "xiao-cam", "收银台", "", "usb:old")
        self.assertEqual(store.path.stat().st_mode & 0o777, 0o600)
        new = camera("new", "/dev/replacement")
        registry.devices[new["path"]] = (object(), new)
        store.discover_usb("xiao-cam", "usb:new")
        origin = "http://127.0.0.1:8767"
        headers = {"Origin": origin, "X-Spinal-Setup": "1"}
        with TestClient(create_app(registry, 8767, enable_mcp=False), base_url=origin) as client:
            setup = client.get("/nervous-system/setup", headers=headers).json()["setup_candidates"]
            candidate = next(item for item in setup if item["state"] == "replace_usb")
            choice, = candidate["usb_choices"]
            args = {"organ_id": "saved-camera", "discovered_id": choice["discovered_id"], "usb_identity": "usb:new"}
            route = "/nervous-system/setup/restore-usb"
            self.assertEqual(client.post(route, json=args, headers=headers).status_code, 409)
            args["previous_usb_identity"] = candidate["previous_usb_identity"]
            old = camera("old", "/dev/returned")
            registry.devices[old["path"]] = (object(), old)
            self.assertEqual(client.post(route, json=args, headers=headers).status_code, 409)
            registry.devices.pop(old["path"])
            registry.usb_serial_conflicts.add("usb:old")
            setup = client.get("/nervous-system/setup", headers=headers).json()["setup_candidates"]
            conflicted = next(item for item in setup if item["state"] == "replace_usb")
            self.assertNotIn("usb_choices", conflicted)
            self.assertIn("标识有冲突", conflicted["message"])
            self.assertEqual(client.post(route, json=args, headers=headers).status_code, 409)
            self.assertEqual(store.records["saved-camera"]["usb_identity"], "usb:old")
            registry.usb_serial_conflicts.clear()
            store.path.chmod(0o644)
            self.assertEqual(client.post(route, json=args, headers=headers).json()["result"], "bound")
            self.assertEqual(store.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(store.records["saved-camera"]["usb_identity"], "usb:new")
        self.assertEqual(store.records["saved-camera"]["role"], "收银台")
        self.assertNotIn(choice["discovered_id"], store.records)


if __name__ == "__main__":
    unittest.main()
