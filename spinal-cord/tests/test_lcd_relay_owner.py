import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import TestCase

from server import Registry


class LCDRelayOwnerTests(TestCase):
    def test_sd_read_uses_verified_owner(self):
        from unittest.mock import patch

        from mcp_bus import create_app
        from starlette.testclient import TestClient

        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            owner = {"organ_id": "lcd-1", "ssh_target": "remote", "spinal_port": 8841}
            result = {"result": "applied", "offset": 3, "total_bytes": 4, "eof": True, "data_base64": "QQ=="}
            headers = {"X-Spinal-Command": "1"}
            args = {"organ_id": "lcd-1", "filename": "BOOK.TXT", "offset": 3, "size": 512}
            with patch.object(registry, "snapshot", return_value={"organ_routes": [owner]}), patch(
                "mcp_bus.remote_json", return_value=result
            ) as forward, TestClient(create_app(registry, 8767, enable_mcp=False),
                                     base_url="http://127.0.0.1:8767") as client:
                path = "/v1/commands/lcd147_sd_read"
                self.assertEqual(client.post(path, headers=headers, json=args).json(), result)
                target, command, payload = forward.call_args.args
                self.assertEqual(target, "remote")
                self.assertIn("http://127.0.0.1:8841" + path, command)
                self.assertEqual(json.loads(payload), args)
                self.assertEqual(client.post(path, headers=headers, json={**args, "filename": "../BOOK.TXT"}).status_code, 400)
                forward.assert_called_once()

    def test_add_missing_owner_port_without_restarting_or_replacing_existing_relay(self):
        from starlette.testclient import TestClient
        from unittest.mock import patch
        from mcp_bus import create_app

        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            with patch("relay.Thread") as workers, TestClient(
                create_app(registry, 8767, enable_mcp=False), base_url="http://127.0.0.1:8767"
            ) as client:
                def add(**args):
                    return client.post("/v1/commands/add_relay_brain", json=args,
                                       headers={"X-Spinal-Command": "1"})

                self.assertEqual(add(target="remote").status_code, 200)
                self.assertEqual(registry.relay_path.stat().st_mode & 0o777, 0o600)
                registry.relay_path.chmod(0o644)
                self.assertEqual(add(target="remote", spinal_port=8841).status_code, 200)
                self.assertEqual(registry.relay_path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(add(target="remote", spinal_port=8841).status_code, 200)
                self.assertEqual(add(target="remote", spinal_port=8842).status_code, 400)
                workers.assert_called_once()
            restored = Registry(registry.settings)
            self.assertEqual(restored.relays, {"remote": {"spinal_port": 8841}})

    def test_screen_owner_failure_is_separate_from_reachable_relay(self):
        from subprocess import CalledProcessError, CompletedProcess
        from unittest.mock import patch
        from relay import refresh

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "relays.json").write_text(json.dumps({"remote": {"spinal_port": 8841}}))
            registry = Registry(root / "roles.json")
            inventory = CompletedProcess([], 0, "SPINAL_PEER 192.0.2.5\nSPINAL_USB {}\n")
            with patch("relay.subprocess.run", side_effect=[CalledProcessError(7, []), inventory]):
                refresh(registry, "remote")
            host, = registry.snapshot()["topology"]["hosts"]
            self.assertIsNone(host["error"])
            self.assertEqual(host["display_owner_state"], "service_unreachable")
            status = CompletedProcess([], 0, b'{"devices":[]}')
            with patch("relay.subprocess.run", side_effect=[status, inventory]):
                refresh(registry, "remote")
            host, = registry.snapshot()["topology"]["hosts"]
            self.assertEqual(host["display_owner_state"], "no_ready_display")

    def test_verified_remote_owner_drives_topology_and_route_together(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = "gpu-test"
            (root / "relays.json").write_text(json.dumps({target: {"spinal_port": 8841}}))
            registry = Registry(root / "roles.json")
            identity = "organ:lcd-1"
            registry.organs.register("lcd-1", "lcd147", "", "")
            remote = {"identity": identity, "kind": "lcd147", "state": "ready",
                      "identified": True, "transport": "TCP", "path": "192.0.2.1:8174"}
            registry.relay_owners[target] = {identity: {"device": remote, "seen": time.monotonic()}}
            snapshot = registry.snapshot()
            self.assertEqual(snapshot["organ_routes"],
                             [{"organ_id": "lcd-1", "kind": "lcd147",
                               "ssh_target": target, "spinal_port": 8841}])
            device = next(item for item in snapshot["devices"] if item["identity"] == identity)
            self.assertEqual(device["state"], "ready")
            links = [item for item in snapshot["topology"]["links"] if item["to"] == identity]
            self.assertEqual([(item["from"], item["protocol"]) for item in links],
                             [("host:192.0.2.1", "TCP")])
            self.assertTrue(any(link["from"] == "host:gpu-test" and link["to"] == "host:192.0.2.1"
                                for link in snapshot["topology"]["links"]))
            registry.organs.bind_gateway("wireless-gateway", {
                "id": "host:192.0.2.1", "address": "192.0.2.1", "name": "Dual NIC",
            })
            gateway, = registry.snapshot()["gateway_organs"]
            self.assertEqual(gateway["state"], "ready")
            self.assertEqual(gateway["upstream"][0]["from"], "host:gpu-test")
            self.assertEqual(gateway["downstream"][0]["organ_id"], "lcd-1")
            registry.relay_owners["second"] = registry.relay_owners[target].copy()
            self.assertEqual(registry.snapshot()["organ_routes"], [])
            registry.relay_owners.pop("second")
            registry.relay_owners[target][identity]["seen"] -= 45
            self.assertEqual(registry.snapshot()["organ_routes"], [])

    def test_usb_screen_is_routed_to_the_host_that_owns_it(self):
        import base64
        from io import BytesIO
        from types import SimpleNamespace
        from unittest.mock import patch

        from PIL import Image
        from starlette.testclient import TestClient
        from mcp_bus import create_app
        from relay import refresh_owned_organs

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "relays.json").write_text(json.dumps({"remote": {"spinal_port": 8841}}))
            local = Registry(root / "roles.json")
            local.organs.register("lcd-1", "lcd147", "", "")
            owner = Registry(root / "owner" / "roles.json")
            owner.organs.register("lcd-1", "lcd147", "", "", "usb:test-screen")
            owner.devices["/dev/test-screen"] = (object(), {
                "identity": "usb:test-screen", "kind": "lcd147", "name": "test screen",
                "state": "ready", "path": "/dev/test-screen",
            })
            headers = {"X-Spinal-Command": "1"}
            with TestClient(create_app(owner, 8841, enable_mcp=False),
                            base_url="http://127.0.0.1:8841") as remote:
                remote_snapshot = remote.post("/v1/commands/list_organs", headers=headers, json={}).json()
                remote_snapshot["devices"].append({
                    "identity": "organ:downstream", "kind": "lcd147", "state": "ready",
                    "identified": True, "transport": "TCP", "path": "192.0.2.20:8174",
                })
                remote_snapshot["organ_routes"] = [{"organ_id": "downstream"}]
                with patch("relay.subprocess.run", return_value=SimpleNamespace(
                    stdout=json.dumps(remote_snapshot).encode()
                )):
                    refresh_owned_organs(local, "remote", 8841)
                snapshot = local.snapshot()
                self.assertEqual([route["organ_id"] for route in snapshot["organ_routes"]], ["lcd-1"])
                self.assertTrue(any(link["from"] == "host:remote" and link["to"] == "organ:lcd-1"
                                    and link["protocol"] == "USB" for link in snapshot["topology"]["links"]))
                image = BytesIO()
                Image.new("RGB", (320, 172), "white").save(image, "PNG")
                png = base64.b64encode(image.getvalue()).decode()

                def forward(target, command, payload, *, timeout):
                    self.assertEqual((target, timeout), ("remote", 14))
                    self.assertIn("http://127.0.0.1:8841/v1/commands/lcd147_display_owned", command)
                    return remote.post("/v1/commands/lcd147_display_owned", headers=headers,
                                       json=json.loads(payload)).json()

                with patch("mcp_bus.remote_json", side_effect=forward) as relay, patch.object(
                    owner, "display_lcd", return_value={"display": "acknowledged"}
                ) as display, TestClient(create_app(local, 8767, enable_mcp=False),
                                        base_url="http://127.0.0.1:8767") as client:
                    args = {"organ_id": "lcd-1", "image_base64": png}
                    route = "/v1/commands/lcd147_display"
                    response = client.post(route, headers=headers, json=args)
                    self.assertEqual(response.json(), {"display": "acknowledged"})
                    self.assertEqual(display.call_args.args[1].shape, (172, 320))
                    display.side_effect = ValueError("no acknowledgement")
                    self.assertEqual(client.post(route, headers=headers, json=args).status_code, 400)
                    local.relay_owners["remote"]["organ:lcd-1"]["seen"] -= 45
                    self.assertEqual(client.post(route, headers=headers, json=args).status_code, 400)
                    self.assertEqual(relay.call_count, 2)
