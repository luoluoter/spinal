import importlib.util
import json
import stat
import tempfile
import unittest
from pathlib import Path


spec = importlib.util.spec_from_file_location(
    "organ_backup", Path(__file__).resolve().parents[1] / "organ_backup.py"
)
organ_backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(organ_backup)


class OrganBackupTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.settings = self.root / "source" / "roles.json"
        source = organ_backup.OrganStore(organ_backup.organ_path(self.settings))
        source.register("shop-display", "lcd147", "展示屏", "192.168.7.10:7788", "usb:display-1")
        source.bind_gateway("shop-gateway", {
            "id": "gateway-1", "name": "shop-host", "address": "192.168.7.20",
        })
        (self.settings.parent / "adapter-sources.json").write_text('{"tts":{"host":"shop","port":8844,"cert":"fixture-cert","token":"fixture-secret"}}')
        self.backup = self.root / "backup.json"
        self.target = self.root / "restored" / "roles.json"

    def test_mcp_backup_and_restore_use_separate_private_profiles(self):
        from starlette.testclient import TestClient
        from check_upgrade import open_mcp
        from mcp_bus import create_app
        from server import Registry

        adapter_path = self.settings.with_name("adapter-sources.json")
        sources = json.loads(adapter_path.read_text())
        sources["cloud-camera"] = {"base_url": "https://example.org/camera", "token": "cloud-secret"}
        sources["paused-cloud"] = {"base_url": "https://example.org/paused", "token": "paused-secret"}
        adapter_path.write_text(json.dumps(sources))
        self.settings.with_name("disabled-cloud-organs.json").write_text('["paused-cloud"]')
        app = create_app(Registry(self.settings), 8767)
        with TestClient(app, base_url="http://127.0.0.1:8767") as client:
            _, rpc = open_mcp(client)
            listing, _ = rpc("tools/list")
            tools = {tool["name"]: tool for tool in listing["tools"]}
            for name in ("list_organs", "list_capabilities", "list_profile_reconnect", "list_usb_setup_candidates"):
                self.assertTrue(tools[name]["annotations"]["readOnlyHint"])
            for name in ("reconnect_device_gateways", "restore_usb_binding", "restore_user_profile"):
                self.assertFalse(tools[name].get("annotations", {}).get("readOnlyHint"))

            def call(name, **arguments):
                result, _ = rpc("tools/call", {"name": name, "arguments": arguments})
                self.assertFalse(result.get("isError"), result)
                return result.get("structuredContent") or json.loads(result["content"][0]["text"])

            role = "货架价格屏"
            bound = call("set_organ_role", organ_id="shop-display", role=role, expected_role="展示屏")
            self.assertTrue(bound["changed"])
            original = organ_backup.organ_path(self.settings).read_bytes()
            saved = call("backup_user_profile")
            profile = Path(saved["path"])
            self.assertEqual(stat.S_IMODE(profile.stat().st_mode), 0o600)
            self.assertNotIn("fixture-secret", profile.read_text())
            self.assertNotIn("cloud-secret", profile.read_text())
            self.assertNotIn("paused-secret", profile.read_text())
            self.assertEqual(saved["disabled_cloud"], 1)
            self.assertEqual(saved["organs"], 1)
            external = self.root / "backup from old computer.json"
            external.write_bytes(profile.read_bytes())
            invalid = self.root / "invalid.json"
            invalid.write_text("{}")
            for rejected in (invalid, self.root / "missing.json"):
                result, _ = rpc("tools/call", {"name": "import_user_profile",
                                               "arguments": {"backup_path": str(rejected)}})
                self.assertTrue(result.get("isError"))
            self.assertEqual(list(profile.parent.iterdir()), [profile])
            preview = call("import_user_profile", backup_path=str(external))
            self.assertNotEqual(preview["backup_id"], saved["backup_id"])
            imported = profile.with_name(preview["backup_id"] + ".json")
            self.assertEqual(stat.S_IMODE(imported.stat().st_mode), 0o600)
            self.assertEqual(imported.read_bytes(), external.read_bytes())
            destination = Path(preview["settings_path"])
            self.assertTrue(preview["dry_run"])
            self.assertFalse(destination.parent.exists())
            restored = call("restore_user_profile", backup_id=preview["backup_id"], apply=True)
            self.assertFalse(restored["dry_run"])
            self.assertEqual(restored["mcp_check"], "verified")
            recovered = Registry(destination)
            self.assertEqual(recovered.adapters.disabled_cloud, {"paused-cloud"})
            destination.with_name("adapter-sources.json").write_text(json.dumps({"paused-cloud": sources["paused-cloud"]}))
            self.assertNotIn("paused-cloud", Registry(destination).adapters.sources)
            self.assertEqual(recovered.organs.records["shop-display"]["role"], role)
            self.assertEqual(organ_backup.organ_path(self.settings).read_bytes(), original)
        with TestClient(create_app(recovered, 8767), base_url="http://127.0.0.1:8767") as client:
            _, rpc = open_mcp(client)

            def cloud_state():
                result, _ = rpc("tools/call", {"name": "list_profile_reconnect", "arguments": {}})
                self.assertFalse(result.get("isError"), result)
                data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                self.assertNotIn("example.org", json.dumps(data))
                return next(row for row in data["connections"] if row["id"] == "cloud-camera")["state"]

            self.assertEqual(cloud_state(), "needs_configuration")
            report, _ = rpc("tools/call", {"name": "list_profile_reconnect", "arguments": {}})
            restored = report.get("structuredContent") or json.loads(report["content"][0]["text"])
            self.assertIn({"id": "paused-cloud", "kind": "cloud", "state": "disabled"}, restored["connections"])
            pending = {"id": "shop-display", "kind": "lcd147", "state": "needs_binding"}
            self.assertIn({**pending, "label": role}, restored["connections"])
            snapshot, _ = rpc("tools/call", {"name": "list_organs", "arguments": {}})
            inventory = snapshot.get("structuredContent") or json.loads(snapshot["content"][0]["text"])
            display = next(row for row in inventory["devices"] if row["identity"] == "organ:shop-display")
            self.assertEqual(display["role"], role)
            self.assertNotEqual(display["state"], "ready")
            recovered.organs.register("shop-display", "lcd147", role, "", "usb:new-display")
            report, _ = rpc("tools/call", {"name": "list_profile_reconnect", "arguments": {}})
            rebound = report.get("structuredContent") or json.loads(report["content"][0]["text"])
            self.assertNotIn("shop-display", {row["id"] for row in rebound["connections"]})
            self.assertNotIn("usb:new-display", json.dumps(rebound))
            recovered.adapters.sources["cloud-camera"] = sources["cloud-camera"]
            self.assertEqual(cloud_state(), "awaiting_verification")
            recovered.adapters.descriptions["cloud-camera"] = {}
            self.assertEqual(cloud_state(), "reachable")
            recovered.adapters.sources["cloud-camera"] = {"base_url": "https://example.org/other"}
            self.assertEqual(cloud_state(), "review_changed_route")

    def test_browser_download_upload_preview_and_restore_without_touching_active_profile(self):
        import subprocess
        from unittest.mock import patch
        from starlette.testclient import TestClient
        from mcp_bus import create_app
        from server import Registry

        origin = "http://127.0.0.1:8767"
        headers = {"X-Spinal-Profile": "1", "Origin": origin}
        base = "/nervous-system/profile/"
        original = organ_backup.organ_path(self.settings).read_bytes()
        with TestClient(create_app(Registry(self.settings), 8767, enable_mcp=False), base_url=origin) as client:
            self.assertEqual(client.post(base + "backup").status_code, 403)
            download = client.post(base + "backup", headers=headers)
            self.assertEqual(download.status_code, 200)
            self.assertIn("attachment", download.headers["Content-Disposition"])
            self.assertNotIn(b"fixture-secret", download.content)
            self.assertEqual(client.post(base + "preview", headers=headers, content=b"{}").status_code, 409)
            uploaded = client.post(base + "preview", headers=headers, content=download.content).json()
            destination = Path(uploaded["settings_path"])
            self.assertTrue(uploaded["dry_run"])
            self.assertFalse(destination.parent.exists())
            applied = client.post(base + "restore", headers=headers, content=uploaded["backup_id"])
            self.assertEqual(applied.status_code, 200, applied.text)
            self.assertEqual(applied.json()["mcp_check"], "verified")
            self.assertIn("shop-display", Registry(destination).organs.records)

            uploaded = client.post(base + "preview", headers=headers, content=download.content).json()
            run = subprocess.run

            def report_with_different_organ(command, **options):
                completed = run(command, **options)
                if Path(command[1]).name == "check_upgrade.py":
                    report = json.loads(completed.stdout)
                    self.assertEqual(report["saved_devices"], 1)
                    report["saved_device_ids"] = ["organ:different-display"]
                    completed.stdout = json.dumps(report).encode()
                return completed

            with patch("mcp_bus.subprocess.run", side_effect=report_with_different_organ):
                needs_review = client.post(base + "restore", headers=headers, content=uploaded["backup_id"])
            self.assertEqual(needs_review.status_code, 200, needs_review.text)
            self.assertEqual(needs_review.json()["mcp_check"], "review")
        self.assertEqual(organ_backup.organ_path(self.settings).read_bytes(), original)

    def test_portable_restore_requires_rebinding_and_keeps_original(self):
        original = organ_backup.organ_path(self.settings).read_bytes()
        result = organ_backup.export_organs(self.settings, self.backup)
        self.assertEqual(result, {"organs": 1, "gateways_to_reconnect": 1})
        bundle = self.backup.read_text()
        for private in ("usb:display-1", "192.168.7", "gateway-1", "fixture-secret"):
            self.assertNotIn(private, bundle)
        self.assertEqual(stat.S_IMODE(self.backup.stat().st_mode), 0o600)
        organ_backup.restore_organs(self.backup, self.target, dry_run=True)
        self.assertFalse(self.target.parent.exists())

        organ_backup.restore_organs(self.backup, self.target)
        restored = organ_backup.OrganStore(organ_backup.organ_path(self.target))
        self.assertEqual(restored.records["shop-display"], {
            "kind": "lcd147", "role": "展示屏", "endpoint": "", "usb_identity": "",
        })
        self.assertEqual(restored.observed, {})
        self.assertEqual(organ_backup.organ_path(self.settings).read_bytes(), original)
        with self.assertRaises(FileExistsError):
            organ_backup.restore_organs(self.backup, self.target)
        with self.assertRaises(FileExistsError):
            organ_backup.export_organs(self.settings, self.backup)

    def test_private_backup_keeps_bindings_and_rejects_conflicts(self):
        organ_backup.export_organs(self.settings, self.backup, keep_bindings=True)
        data = json.loads(self.backup.read_text())
        self.assertEqual(data["organs"]["shop-display"]["usb_identity"], "usb:display-1")
        organ_backup.restore_organs(self.backup, self.target)
        restored = organ_backup.OrganStore(organ_backup.organ_path(self.target))
        self.assertEqual(restored.records["shop-display"]["endpoint"], "192.168.7.10:7788")
        self.assertEqual(restored.health, {})

        data["organs"]["another-display"] = data["organs"]["shop-display"]
        self.backup.write_text(json.dumps(data))
        conflicting = self.root / "conflicting" / "roles.json"
        with self.assertRaises(ValueError):
            organ_backup.restore_organs(self.backup, conflicting)
        self.assertFalse(organ_backup.organ_path(conflicting).exists())

    def test_rejects_duplicate_ids_and_shared_settings_directory(self):
        self.backup.write_text('{"version":1,"includes_bindings":false,"organs":{"a":{},"a":{}}}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            organ_backup.restore_organs(self.backup, self.target)
        self.assertFalse(self.target.parent.exists())
        self.backup.unlink()
        organ_backup.export_organs(self.settings, self.backup)
        with self.assertRaises(FileExistsError):
            organ_backup.restore_organs(self.backup, self.settings.with_name("other.json"))

    def test_app_backup_restores_drafts_and_signed_releases_without_trust(self):
        import subprocess
        from argparse import Namespace
        from app_publish import publish

        key = self.root / "publisher.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt",
                        "ec_paramgen_curve:P-256", "-out", str(key)], check=True, capture_output=True)
        elf = bytearray(52)
        elf[:6], elf[18:20] = b"\x7fELF\x01\x01", b"^\x00"
        source = self.root / "preview.elf"
        source.write_bytes(elf)
        bundle = publish(Namespace(elf=source, id="preview", kind="lcd147", app="camera_preview",
                                   release=10, name="Preview", description="Camera receiver",
                                   firmware="expected", key=key))
        library = organ_backup.AppLibrary(self.settings.with_name("app-library"))
        library.import_bundle(bundle)
        draft = library.import_bundle({"format": organ_backup.DRAFT_FORMAT,
                                       "name": "Preview draft", "elf": bundle["elf"]})
        catalog_path = library.root / "catalog.json"
        catalog = library.catalog()
        catalog["local-only"] = {**catalog["preview"], "share_signature": ""}
        catalog_path.write_text(json.dumps(catalog))
        (library.root / "owner-private.pem").write_text("do-not-export")
        counts = organ_backup.export_apps(self.settings, self.backup)
        self.assertEqual(counts, {"apps": 2, "apps_requiring_local_release_configuration": 1})
        self.assertNotIn("do-not-export", self.backup.read_text())
        self.assertNotIn("local-only", self.backup.read_text())

        profile = self.root / "portable-profile.json"
        organ_backup.export_profile(self.settings, profile)
        profile_target = self.root / "portable-restore" / self.target.name
        preview = organ_backup.restore_profile(profile, profile_target, dry_run=True)
        self.assertEqual(preview["local_app_references"], {"local-only": "Preview"})
        self.assertEqual(preview["apps_requiring_local_release_configuration"], 1)
        self.assertFalse(profile_target.parent.exists())
        restored_profile = organ_backup.restore_profile(profile, profile_target)
        self.assertEqual(restored_profile["inventory"]["saved_app_ids"], sorted(["preview", draft["id"]]))
        self.assertNotIn("do-not-export", profile.read_text())

        organ_backup.restore_apps(self.backup, self.target, dry_run=True)
        self.assertFalse(self.target.parent.exists())
        organ_backup.restore_apps(self.backup, self.target)
        restored = organ_backup.AppLibrary(self.target.with_name("app-library"))
        self.assertEqual(restored.export_bundle("preview"), bundle)
        self.assertEqual({entry["id"]: entry["trust_state"] for entry in restored.list()},
                         {"preview": "third_party", draft["id"]: "unsigned"})
        with self.assertRaises(FileExistsError):
            organ_backup.restore_apps(self.backup, self.target)

        backup = json.loads(self.backup.read_text())
        backup["apps"].reverse()
        backup["apps"][1]["metadata"]["name"] = "tampered"
        self.backup.write_text(json.dumps(backup))
        failed = self.root / "failed" / "roles.json"
        with self.assertRaisesRegex(ValueError, "分享包验签失败"):
            organ_backup.restore_apps(self.backup, failed)
        self.assertFalse(failed.with_name("app-library").exists())

    def test_topology_stays_pending_and_excludes_credentials(self):
        from server import Registry
        from check_upgrade import open_mcp
        from mcp_bus import create_app
        from starlette.testclient import TestClient

        (self.settings.parent / "relays.json").write_text(json.dumps({
            "shop": {"name": "Shop", "address": "192.168.7.20", "ssh_target": "ops@shop",
                     "spinal_port": 8767, "token": "relay-secret"},
        }))
        ganglion = {"name": "Display host", "address": "192.168.7.21", "ssh_target": "ops@display", "wireless": True}
        self.settings.with_name("ganglions.json").write_text(json.dumps({
            "display-host": {**ganglion, "token": "ganglion-secret"},
        }))
        (self.settings.parent / "adapter-sources.json").write_text(json.dumps({
            "tts": {"host": "shop", "port": 8844, "token": "adapter-secret", "cert": "/private/cert.pem"},
            "cloud": {"base_url": "https://example.test/team", "token": "cloud-secret"},
        }))
        (self.settings.parent / "camera-sources.json").write_text(json.dumps({
            "camera": {"host": ganglion["address"],
                       "direct_preview_url": "ws://user:password@camera:8090/?token=secret",
                       "av_ssh": {"identity_file": "/private/id"}},
        }))
        counts = organ_backup.export_topology(self.settings, self.backup)
        self.assertEqual(counts, {"gateways": 1, "relays": 1, "sources": 3, "ganglions": 1})
        data = json.loads(self.backup.read_text())
        self.assertEqual(data["gateway_bindings"]["shop-gateway"], {"host_id": "gateway-1"})
        self.assertEqual(data["ganglions"], {"display-host": ganglion})
        self.assertEqual(data["sources"]["adapter-sources"]["tts"], {"host": "shop", "port": 8844})
        self.assertEqual(data["sources"]["adapter-sources"]["cloud"], {"base_url": "https://example.test/team"})
        self.assertEqual(data["sources"]["camera-sources"]["camera"], {"host": ganglion["address"]})
        for secret in ("password", "secret", "/private", "identity_file"):
            self.assertNotIn(secret, self.backup.read_text())
        organ_backup.restore_topology(self.backup, self.target, dry_run=True)
        self.assertFalse(self.target.parent.exists())
        result = organ_backup.restore_topology(self.backup, self.target)
        self.assertEqual(result["state"], "pending_reconnect")
        runtime = Registry(self.target)
        self.assertEqual(runtime.relays, {})
        self.assertEqual(runtime.adapters.sources, {})
        self.assertEqual(runtime.organs.cameras, {})
        self.assertFalse(self.target.with_name("ganglions.json").exists())
        with TestClient(create_app(runtime, 8767), base_url="http://127.0.0.1:8767") as client:
            _, rpc = open_mcp(client)
            result, _ = rpc("tools/call", {"name": "list_profile_reconnect", "arguments": {}})
            connections = result.get("structuredContent") or json.loads(result["content"][0]["text"])
            self.assertIn({"id": "display-host", "kind": "ganglions", "label": "Display host", "state": "needs_configuration"},
                          connections["connections"])
            self.assertNotIn("192.168.7.21", json.dumps(connections))
            self.assertIn({"id": "camera", "kind": "camera-sources", "state": "needs_configuration",
                           "saved_ganglion_id": "display-host"}, connections["connections"])
            plan_path = self.target.with_name("topology-reconnect.json")
            original_plan = plan_path.read_bytes()
            duplicate = json.loads(original_plan)
            duplicate["ganglions"]["other-host"] = {"address": ganglion["address"]}
            plan_path.write_text(json.dumps(duplicate))
            result, _ = rpc("tools/call", {"name": "list_profile_reconnect", "arguments": {}})
            ambiguous = result.get("structuredContent") or json.loads(result["content"][0]["text"])
            self.assertNotIn("saved_ganglion_id", next(item for item in ambiguous["connections"] if item["id"] == "camera"))
            plan_path.write_bytes(original_plan)
            from ganglion_scan import SPINAL_PROTOCOL_VERSION
            from unittest.mock import patch

            def reconnect(**override):
                result, _ = rpc("tools/call", {"name": "reconnect_ganglion",
                                               "arguments": {"ganglion_id": "display-host", **override}})
                return result.get("structuredContent") or json.loads(result["content"][0]["text"])

            with patch("ganglion_scan.probe", return_value={}) as probe:
                self.assertEqual(reconnect(ssh_target="-invalid")["status"], "connection_details_required")
                probe.assert_not_called()
                self.assertEqual(reconnect()["status"], "verification_failed")
                self.assertFalse(self.target.with_name("ganglions.json").exists())
                probe.return_value = {"spinal_protocol_version": SPINAL_PROTOCOL_VERSION}
                self.assertEqual(reconnect()["status"], "registered")
                fresh, _ = rpc("tools/call", {"name": "list_profile_reconnect", "arguments": {}})
                report = fresh.get("structuredContent") or json.loads(fresh["content"][0]["text"])
                self.assertIn({"id": "display-host", "kind": "ganglions", "label": "Display host", "state": "reachable"}, report["connections"])
                self.assertEqual(reconnect(address="192.168.7.22")["status"], "existing_route_requires_review")
                observed, at = runtime.ganglion_observations["display-host"]
                runtime.ganglion_observations["display-host"] = (observed, at - 45)
                stale, _ = rpc("tools/call", {"name": "list_profile_reconnect", "arguments": {}})
                report = stale.get("structuredContent") or json.loads(stale["content"][0]["text"])
                self.assertIn({"id": "display-host", "kind": "ganglions", "label": "Display host", "state": "awaiting_verification"},
                              report["connections"])
            self.assertEqual(json.loads(self.target.with_name("ganglions.json").read_text()),
                             {"display-host": ganglion})
            self.assertEqual(self.target.with_name("ganglions.json").stat().st_mode & 0o777, 0o600)
        data["sources"]["adapter-sources"]["tts"]["token"] = "injected"
        self.backup.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "unsafe fields"):
            organ_backup.restore_topology(self.backup, self.root / "rejected" / "roles.json")
        self.assertFalse((self.root / "rejected").exists())

    def test_ee05_reconnect_requires_fresh_board_status_from_current_gateway(self):
        from io import BytesIO
        from types import SimpleNamespace
        from unittest.mock import patch

        from starlette.testclient import TestClient

        from check_upgrade import open_mcp
        from mcp_bus import create_app
        from server import Registry

        saved_source = {"host": "192.168.7.30", "port": 8443, "token": "fixture-secret", "cert": "fixture.pem",
                        "gateway": "Shop", "device_transport": "Wi-Fi", "forwarded_port": 8444}
        source = {**saved_source, "device_transport": "USB", "forwarded_port": 8445}
        self.settings.with_name("display-sources.json").write_text(json.dumps({"price-tag": saved_source}))
        store = organ_backup.OrganStore(organ_backup.organ_path(self.settings))
        store.register("price-tag", "ee05", "价签", "")
        organ_backup.export_profile(self.settings, self.backup)
        organ_backup.restore_profile(self.backup, self.target)
        runtime = Registry(self.target)
        clock = SimpleNamespace(monotonic=lambda: 100.0)
        with TestClient(create_app(runtime, 8767), base_url="http://127.0.0.1:8767") as client:
            _, rpc = open_mcp(client)

            def state():
                result, _ = rpc("tools/call", {"name": "list_profile_reconnect", "arguments": {}})
                self.assertFalse(result.get("isError"), result)
                data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                return next(row["state"] for row in data["connections"] if row["id"] == "price-tag")

            def read_status():
                result, _ = rpc("tools/call", {"name": "ee05_status",
                                               "arguments": {"organ_id": "price-tag", "via_gateway": True}})
                return result

            def reconnect():
                result, _ = rpc("tools/call", {"name": "reconnect_display_gateway",
                                               "arguments": {"organ_id": "price-tag"}})
                self.assertFalse(result.get("isError"), result)
                return result.get("structuredContent") or json.loads(result["content"][0]["text"])

            config = self.target.with_name("display-sources.json")
            self.assertEqual(state(), "needs_configuration")
            self.assertEqual(reconnect()["status"], "configuration_required")
            with patch("mcp_bus.time", clock), patch("mcp_bus.request") as request:
                config.write_text(json.dumps({"price-tag": {**source, "port": 8446}}))
                self.assertEqual(reconnect()["status"], "saved_endpoint_requires_review")
                request.assert_not_called()
                config.write_text(json.dumps({"price-tag": source}))
                request.return_value = BytesIO(b'{"online":false}')
                self.assertEqual(reconnect()["status"], "board_not_online")
                self.assertNotIn("price-tag", runtime.organs.displays)
                request.return_value = BytesIO(b'{"online":true}')
                path = "/nervous-system/profile/"
                headers = {"X-Spinal-Profile": "1", "Origin": "http://127.0.0.1:8767"}
                self.assertEqual(client.post(path + "reconnect", json=["price-tag"]).status_code, 403)
                response = client.post(path + "reconnect-list", headers=headers)
                self.assertEqual(response.status_code, 200)
                [option] = [row for row in response.json()["connections"] if row.get("can_reconnect_gateway")]
                self.assertTrue(option["can_reconnect_gateway"])
                self.assertNotIn("fixture-secret", response.text)
                self.assertEqual(client.post(path + "reconnect", headers=headers, json=["price-tag"] * 2).status_code, 409)
                response = client.post(path + "reconnect", headers=headers, json=["price-tag", "absent-camera"])
                self.assertEqual(response.status_code, 200, response.text)
                batch = response.json()
                self.assertEqual(batch["devices"], [
                    {"organ_id": "price-tag", "status": "registered"},
                    {"organ_id": "absent-camera", "status": "unsupported_or_unknown_device"},
                ])
                self.assertEqual(state(), "reachable")
                self.assertTrue(runtime.organs.health["price-tag"])
                clock.monotonic = lambda: 140.0
                runtime.organs.health["price-tag"] = True
                self.assertEqual(state(), "awaiting_verification")
                def gateway_reply(online):
                    request.return_value = BytesIO(json.dumps({"online": online}).encode())

                gateway_reply(True)
                self.assertFalse(read_status().get("isError"))
                self.assertEqual(state(), "reachable")
                clock.monotonic = lambda: 180.0
                self.assertEqual(state(), "awaiting_verification")
                gateway_reply(True)
                self.assertFalse(read_status().get("isError"))
                self.assertEqual(state(), "reachable")
                gateway_reply(False)
                self.assertFalse(read_status().get("isError"))
                self.assertEqual(state(), "awaiting_verification")
                gateway_reply(True)
                self.assertFalse(read_status().get("isError"))
                self.assertEqual(state(), "reachable")
                request.side_effect = OSError("gateway unavailable")
                self.assertTrue(read_status().get("isError"))
                self.assertEqual(state(), "awaiting_verification")
                request.side_effect = None
                gateway_reply(True)
                self.assertFalse(read_status().get("isError"))
                self.assertEqual(state(), "reachable")
                runtime.organs.displays["price-tag"] = dict(source)
                self.assertEqual(state(), "awaiting_verification")
                runtime.organs.displays["price-tag"] = {**source, "port": 8446}
                self.assertEqual(state(), "review_changed_route")

    def test_profile_validates_every_part_before_publishing(self):
        import base64
        from starlette.testclient import TestClient
        from mcp_bus import create_app
        from server import Registry
        from workflow_apps import WorkflowRuns

        library = organ_backup.AppLibrary(self.settings.with_name("app-library"))
        draft = library.import_bundle({"format": organ_backup.DRAFT_FORMAT, "name": "draft",
                                       "elf": base64.b64encode(b"\x7fELF" + bytes(48)).decode("ascii")})
        original_workflows = organ_backup.WorkflowApps(self.settings.with_name("workflow-apps.json"))
        workflow = original_workflows.save(
            "sample", {"name": "Sample", "purpose": "Retain user workflow", "inputs": {},
                       "slots": {"screen": {"kind": "lcd147"}},
                       "steps": [{"action": "Inspect", "verify": "Result is visible"}]}, 0,
            preferred_organs={"screen": "shop-display"},
        )
        snapshot = {"devices": [{"identity": "organ:shop-display", "kind": "lcd147", "state": "ready"}],
                    "capability_organs": []}
        prepared = original_workflows.prepare("sample", {"screen": "shop-display"}, snapshot)
        original_runs = WorkflowRuns(self.settings.with_name("workflow-runs"))
        run = original_runs.start("before-migration", prepared)
        run = original_runs.advance(run["id"], run["revision"], "begin", "", snapshot)
        observation = "Private receipt from the original installation"
        original_runs.advance(run["id"], run["revision"], "verified", observation)
        counts = organ_backup.export_profile(self.settings, self.backup)
        self.assertNotIn(observation, self.backup.read_text())
        self.assertEqual((counts["organs"], counts["apps"], counts["gateways"], counts["workflows"]), (1, 1, 1, 1))
        report = organ_backup.restore_profile(self.backup, self.target, dry_run=True)
        self.assertTrue(report["dry_run"])
        self.assertFalse(self.target.parent.exists())

        payload = json.loads(self.backup.read_text())
        payload["disabled_cloud"] = ["../external"]
        broken = self.root / "unsafe-cloud-backup.json"
        broken.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError, "已停用器官"):
            organ_backup.restore_profile(broken, self.target)
        self.assertFalse(self.target.parent.exists())

        payload = json.loads(self.backup.read_text())
        payload["topology"]["relays"]["unexpected"] = {"token": "invalid"}
        broken = self.root / "broken-backup.json"
        broken.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError, "unsafe fields"):
            organ_backup.restore_profile(broken, self.target)
        self.assertFalse(self.target.parent.exists())

        report = organ_backup.restore_profile(self.backup, self.target)
        self.assertFalse(report["dry_run"])
        self.assertEqual(report["state"], "pending_reconnect")
        self.assertEqual(report["inventory"], {"saved_device_ids": ["organ:shop-display"],
                                               "saved_app_ids": [draft["id"]],
                                               "saved_workflow_revisions": {"sample": workflow["revision"]}})
        self.assertFalse(self.target.with_name("workflow-runs").exists())
        self.assertEqual(original_runs.read("before-migration")["status"], "completed")
        runtime = Registry(self.target)
        self.assertIn("shop-display", runtime.organs.records)
        self.assertEqual(runtime.relays, {})
        restored = organ_backup.AppLibrary(self.target.with_name("app-library"))
        self.assertEqual(restored.list()[0]["id"], draft["id"])
        workflows = organ_backup.WorkflowApps(self.target.with_name("workflow-apps.json"))
        self.assertEqual(workflows.catalog(), {"sample": workflow})
        offline = workflows.prepare("sample", {}, runtime.snapshot())["bindings"][0]
        self.assertNotIn("suggested_organ_id", offline)
        self.assertEqual(offline["choices"], [])
        port, token = "/dev/cu.fixture-display", object()
        runtime.devices[port] = (token, {"identity": "usb:display-1", "name": "Fixture display",
                                         "path": port, "state": "detected"})
        runtime.update(port, token, kind="lcd147", state="ready")
        origin = "http://127.0.0.1:8767"
        headers = {"Origin": origin, "X-Spinal-Setup": "1"}
        with TestClient(create_app(runtime, 8767, enable_mcp=False), base_url=origin) as client:
            setup = client.get("/nervous-system/setup", headers=headers).json()
            saved, = [item for item in setup["setup_candidates"] if item.get("organ_id") == "shop-display"]
            choice, = saved["usb_choices"]
            response = client.post("/nervous-system/setup/restore-usb", headers=headers, json={
                "organ_id": "shop-display", "discovered_id": choice["discovered_id"],
                "usb_identity": choice["usb_identity"],
            })
            self.assertEqual(response.status_code, 200, response.text)
        spare_port, spare_token = "/dev/cu.fixture-spare-display", object()
        runtime.devices[spare_port] = (spare_token, {
            "identity": "usb:spare-display", "name": "Fixture display", "path": spare_port, "state": "detected",
        })
        runtime.update(spare_port, spare_token, kind="lcd147", state="ready")
        from check_upgrade import open_mcp

        with TestClient(create_app(runtime, 8767), base_url=origin) as client:
            _, rpc = open_mcp(client)

            def prepare(bindings):
                result, _ = rpc("tools/call", {"name": "workflow_app_prepare",
                                               "arguments": {"app_id": "sample", "bindings": bindings}})
                self.assertFalse(result.get("isError"), result)
                return result.get("structuredContent") or json.loads(result["content"][0]["text"])

            connected = prepare({})
            binding, = connected["bindings"]
            self.assertEqual(len(binding["choices"]), 2)
            self.assertEqual(binding["suggested_organ_id"], "shop-display")
            self.assertIsNone(binding["organ_id"])
            self.assertFalse(connected["ready"])
            self.assertTrue(prepare({"screen": "shop-display"})["ready"])
            runtime.devices.pop(port)
            disconnected = prepare({})
            binding, = disconnected["bindings"]
            self.assertEqual(len(binding["choices"]), 1)
            self.assertNotIn("shop-display", binding["choices"])
            self.assertEqual(binding["preferred_device"],
                             {"organ_id": "shop-display", "state": "unavailable", "label": "展示屏"})
            self.assertIsNone(binding["organ_id"])
            self.assertFalse(disconnected["ready"])
        self.assertEqual(runtime.organs.records["shop-display"]["endpoint"], "")
        self.assertEqual(stat.S_IMODE(self.target.parent.stat().st_mode), 0o700)
        with self.assertRaises(FileExistsError):
            organ_backup.restore_profile(self.backup, self.target)
