import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from starlette.testclient import TestClient

import ganglion_scan
from check_upgrade import open_mcp
from nerve_scan import local_usb_setup, project_serial_ports, setup_candidates
from mcp_bus import create_app
from nerve_scan import identify_devices, observe_lcd_mouse, observe_local_interfaces, observe_remote_interfaces, record_board_ack
from server import Registry


class NerveScanTest(TestCase):
    def test_mcp_sets_role_without_rebinding_the_device(self):
        with TemporaryDirectory() as directory:
            settings = Path(directory) / "roles.json"
            registry = Registry(settings)
            registry.organs.register("display", "lcd147", "", "192.168.7.5:8174", "usb:fixture")
            original = registry.organs.records["display"].copy()
            with TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767") as client:
                _, rpc = open_mcp(client)
                request = {"organ_id": "display", "role": "货架显示屏", "expected_role": ""}
                result, _ = rpc("tools/call", {"name": "set_organ_role", "arguments": request})
                report = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                self.assertTrue(report["changed"])
                result, _ = rpc("tools/call", {"name": "set_organ_role", "arguments": request})
                report = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                self.assertFalse(report["changed"])
                request["role"] = "收银台"
                result, _ = rpc("tools/call", {"name": "set_organ_role", "arguments": request})
                self.assertTrue(result["isError"])
            self.assertEqual(Registry(settings).organs.records["display"], {**original, "role": "货架显示屏"})

    def test_network_display_keeps_usb_visible_and_rejects_duplicate_serials(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            registry.organs.records["display"] = {
                "kind": "lcd147", "endpoint": "192.0.2.5:8174", "usb_identity": "usb:shared", "role": "",
            }
            ports = [SimpleNamespace(device=f"/dev/ttyACM{index}", serial_number="shared",
                                     vid=0x303A, pid=1, product="Display") for index in range(2)]
            pool = Mock()
            for connected in (ports[:1], ports, ports[:1]):
                registry.stop.clear()
                with patch("server.comports", return_value=connected), patch.object(
                    registry.stop, "wait", side_effect=lambda _: registry.stop.set()
                ):
                    registry.scan(pool)
                if len(connected) == 2:
                    self.assertEqual(registry.usb_serial_conflicts, {"usb:shared"})
                    self.assertEqual(set(registry.devices), {port.device for port in ports})
                    self.assertTrue(all(device["identity"] is None for _, device in registry.devices.values()))
                    candidates = local_usb_setup(registry)["setup_candidates"]
                    conflicts = [item for item in candidates if item["state"] == "usb_serial_conflict"]
                    self.assertEqual({item["path"] for item in conflicts}, {port.device for port in ports})
                    for item in conflicts:
                        self.assertNotIn("setup_id", item)
                        with self.assertRaisesRegex(ValueError, "相同序列号"):
                            registry.pause_usb_for_setup(item["path"])
                else:
                    self.assertEqual(registry.usb_serial_conflicts, set())
                    _, device = registry.devices[ports[0].device]
                    self.assertEqual(device["identity"], "usb:shared")
                    self.assertEqual(device["state"], "detected")

    def test_topology_browser_cache_is_scoped_to_the_profile(self):
        import re

        def cache_key(settings):
            with TestClient(create_app(Registry(settings), 8767, enable_mcp=False)) as client:
                page = client.get("/nervous-system/")
                self.assertEqual(page.headers["Cache-Control"], "no-store")
                self.assertNotIn(str(settings), page.text)
                key = re.search(r"spinal\.nervous-system\.snapshot\.v2\.([a-f0-9]{64})", page.text)
                self.assertIsNotNone(key)
                return key[1]

        with TemporaryDirectory() as directory:
            first = Path(directory) / "first" / "roles.json"
            second = Path(directory) / "second" / "roles.json"
            self.assertEqual(cache_key(first), cache_key(first))
            self.assertNotEqual(cache_key(first), cache_key(second))

    def test_firmware_update_check_uses_only_this_profiles_read_only_entry_point(self):
        import subprocess

        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            with TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767") as client:
                _, rpc = open_mcp(client)

                def check():
                    result, _ = rpc("tools/call", {"name": "check_board_firmware_update",
                                                   "arguments": {"device": "Sample display"}})
                    self.assertFalse(result.get("isError"), result)
                    return result.get("structuredContent") or json.loads(result["content"][0]["text"])

                expected = {"status": "update_available", "version": "2.0.0", "sha256": "a" * 64}
                with patch("mcp_bus.subprocess.run") as command:
                    self.assertEqual(check(), {"status": "source_unavailable"})
                    command.assert_not_called()
                    registry.settings.with_name("firmware.json").write_text("{}")
                    command.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(expected).encode())
                    self.assertEqual(check(), expected)
                    self.assertEqual(command.call_args.args[0][2:],
                                     ["--config", str(registry.settings.with_name("firmware.json")),
                                      "--check-json", "--", "Sample display"])
                    command.return_value = subprocess.CompletedProcess([], 1, stdout=b'{"status":"device_unavailable"}')
                    self.assertEqual(check(), {"status": "device_unavailable"})

    @patch.dict("os.environ")
    def test_firmware_catalog_migrates_once_only_for_the_default_profile(self):
        import subprocess
        import os
        os.environ.pop("SPINAL_PROFILE_DIR", None)
        with TemporaryDirectory() as directory:
            home = Path(directory)
            legacy = home / ".config/body/firmware.json"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("{}")
            default = home / "Library/Application Support/Spinal Cord/roles.json"
            default.parent.mkdir(parents=True)
            restored = home / "restored/roles.json"

            from user_profile import initialize

            def catalog(settings):
                with TestClient(create_app(Registry(settings), 8767), base_url="http://127.0.0.1:8767") as client:
                    _, rpc = open_mcp(client)
                    result, _ = rpc("tools/call", {"name": "list_board_firmware_releases", "arguments": {}})
                    self.assertFalse(result.get("isError"), result)
                    return result.get("structuredContent") or json.loads(result["content"][0]["text"])

            with patch("mcp_bus.Path.home", return_value=home), patch("mcp_bus.subprocess.run") as command:
                initialize(restored)
                initialize(default)
                legacy.write_text('{"changed":true}')
                initialize(default)
                self.assertEqual(json.loads((default.parent / "firmware.json").read_text()), {})
                self.assertEqual(catalog(restored), {"status": "source_unavailable", "releases": []})
                command.assert_not_called()
                command.return_value = subprocess.CompletedProcess([], 0, stdout=b'{"releases":[]}')
                self.assertEqual(catalog(default)["status"], "catalog_verified")
                self.assertEqual(command.call_args.args[0][2:], ["--config", str(default.parent / "firmware.json"), "--list-releases"])

    @patch.dict("os.environ")
    def test_linux_default_profile_respects_xdg_and_existing_legacy_profile(self):
        import os
        os.environ.pop("SPINAL_PROFILE_DIR", None)
        from user_profile import default_settings_path

        with TemporaryDirectory() as directory:
            home = Path(directory)
            with patch("user_profile.sys.platform", "linux"), patch("user_profile.Path.home", return_value=home):
                with patch.dict("user_profile.os.environ", {"XDG_CONFIG_HOME": "relative"}):
                    self.assertEqual(default_settings_path(), home / ".config/spinal/roles.json")
                with patch.dict("user_profile.os.environ", {"XDG_CONFIG_HOME": str(home / "configs")}):
                    self.assertEqual(default_settings_path(), home / "configs/spinal/roles.json")
                    legacy = home / "Library/Application Support/Spinal Cord/roles.json"
                    legacy.parent.mkdir(parents=True)
                    self.assertEqual(default_settings_path(), legacy)

    def test_first_install_reports_missing_release_configuration(self):
        with TemporaryDirectory() as directory:
            settings = Path(directory) / "roles.json"
            releases = settings.with_name("first-install")
            origin = "http://127.0.0.1:8767"
            headers = {"Origin": origin, "X-Spinal-Setup": "1"}
            with TestClient(create_app(Registry(settings), 8767), base_url=origin) as client:
                def reason():
                    response = client.post("/nervous-system/setup/first-install", headers=headers,
                                           json={"board": "ee05"})
                    self.assertEqual(response.status_code, 200)
                    self.assertFalse(response.json()["writer_available"])
                    return response.json()["reason"]

                self.assertEqual(reason(), "release_source_missing")
                releases.mkdir()
                sources = releases / "sources.json"
                sources.write_text("{}")
                self.assertEqual(reason(), "board_source_missing")
                sources.write_text('{"ee05":"https://example.test/ee05"}')
                self.assertEqual(reason(), "trusted_key_missing")
                (releases / "ee05").mkdir()
                self.assertEqual(reason(), "trusted_key_missing")

    def test_first_install_write_requires_confirmation_and_an_unrecognized_port(self):
        from hashlib import sha256
        from threading import Event
        import time
        from types import SimpleNamespace

        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            staged = registry.settings.with_name("first-install")
            (staged / "ee05").mkdir(parents=True)
            (staged / "release-public.pem").touch()
            port, token = "/dev/null", object()
            url = "http://127.0.0.1:8767"
            headers = {"Origin": url, "X-Spinal-Setup": "1"}
            path = "/nervous-system/setup/write-first-install"
            setup_id = "a" * 32
            payload = {"board": "ee05", "port": port, "confirmed": True, "manifest_sha256": sha256(b"{}").hexdigest(),
                       "setup_id": setup_id}
            app = create_app(registry, 8767, enable_mcp=False)
            with (TestClient(app, base_url=url) as client, patch("mcp_bus.subprocess.run") as command,
                  patch("mcp_bus.version", return_value="5.6.0"),
                  patch("mcp_bus.shutil.which", return_value="/usr/bin/lsof"),
                  patch("mcp_bus.subprocess.call", return_value=0)):
                self.assertEqual(client.post(path, json=payload).status_code, 403)
                self.assertEqual(client.post(path, headers=headers,
                                             json={**payload, "confirmed": False}).status_code, 409)
                command.assert_not_called()
                verified = SimpleNamespace(returncode=0, stdout=b"{}", stderr=b"")
                command.return_value = verified
                prepare = "/nervous-system/setup/first-install"
                for installed, lsof, exit_code, expected in (
                    ("5.6.0", "/usr/bin/lsof", 0, "ready"),
                    ("5.7.0", "/usr/bin/lsof", 0, "esptool_incompatible"),
                    ("5.6.0", None, 0, "port_check_unavailable"),
                    ("5.6.0", "/usr/bin/lsof", 127, "port_check_unavailable"),
                ):
                    with (patch("mcp_bus.version", return_value=installed),
                          patch("mcp_bus.shutil.which", return_value=lsof),
                          patch("mcp_bus.subprocess.call", return_value=exit_code)):
                        readiness = client.post(prepare, headers=headers, json={"board": "ee05"}).json()
                    self.assertEqual(readiness["status"], "package_verified")
                    self.assertEqual(readiness["writer_status"], expected)
                    self.assertEqual(readiness["writer_available"], expected == "ready")
                stale = client.post(path, headers=headers, json={**payload, "manifest_sha256": "0" * 64})
                self.assertEqual(stale.status_code, 409)
                self.assertIn("安装包已变化", stale.json()["error"])
                self.assertNotIn(port, registry.usb_setup_pauses)
                command.reset_mock()
                registry.devices[port] = (token, {"kind": "ee05", "state": "ready", "identity": "usb:fixture",
                                                  "setup_id": setup_id})
                self.assertEqual(client.post(path, headers=headers, json=payload).status_code, 409)
                self.assertEqual(command.call_count, 1)  # Package check only.
                registry.devices[port] = (object(), {"state": "detected", "identity": "usb:fixture",
                                                     "setup_id": "b" * 32})
                outdated = client.post(path, headers=headers, json=payload)
                self.assertEqual(outdated.status_code, 409)
                self.assertIn("USB 连接已变化", outdated.json()["error"])
                self.assertNotIn(port, registry.usb_setup_pauses)
                payload["setup_id"] = "b" * 32
                command.reset_mock()
                with patch("mcp_bus.shutil.which", return_value=None):
                    unavailable = client.post(path, headers=headers, json=payload)
                self.assertEqual(unavailable.status_code, 409)
                self.assertIn("无法检查 USB 端口占用", unavailable.json()["error"])
                self.assertIn(port, registry.devices)
                self.assertNotIn(port, registry.usb_setup_pauses)
                self.assertEqual(command.call_count, 1)  # Package check only.
                command.reset_mock()
                finished = Event()

                def simulate(argv, **_):
                    if argv[0] == "lsof":
                        return SimpleNamespace(returncode=1, stdout=b"", stderr=b"")
                    if argv[1] == "-c":
                        self.assertTrue(finished.wait(3))
                    return verified

                command.side_effect = simulate
                progress = "/nervous-system/setup/first-install-progress"
                submitted = client.post(path, headers=headers, json=payload)
                self.assertEqual(submitted.status_code, 202, submitted.text)
                job_id = submitted.json()["id"]
                try:
                    self.assertEqual(client.get(progress).status_code, 403)
                    visible, = client.get(progress, headers=headers).json()["jobs"]
                    self.assertEqual(visible["id"], job_id)
                    self.assertIn(visible["status"], ("checking_port", "writing"))
                    self.assertIn(port, registry.usb_setup_pauses)
                finally:
                    finished.set()
                for _ in range(40):
                    visible, = client.get(progress, headers=headers).json()["jobs"]
                    if visible["status"] == "flash_verified":
                        break
                    time.sleep(.01)
                self.assertEqual(visible["status"], "flash_verified")
                self.assertNotIn(port, registry.usb_setup_pauses)
                self.assertEqual(command.call_count, 3)
                self.assertEqual(command.call_args.args[0][-1], payload["manifest_sha256"])
                self.assertNotIn("usb_identity", visible)
                self.assertTrue(visible["automatic_reconnect"])
                new_port = "/dev/cu.fixture-reboot"
                rebooted = object()
                with registry.lock:
                    registry.devices[new_port] = (rebooted, {"state": "detected", "identity": "usb:other",
                                                            "path": new_port, "name": "EE05 fixture"})
                registry.update(new_port, rebooted, kind="ee05", state="ready")
                self.assertEqual(client.get(progress, headers=headers).json()["jobs"][0]["status"],
                                 "flash_verified")
                replacement = object()
                with registry.lock:
                    registry.devices[new_port] = (replacement, {"state": "detected", "identity": "usb:fixture",
                                                               "path": new_port, "name": "EE05 fixture"})
                registry.update(new_port, replacement, kind="ee05", state="ready")
                recovered, = client.get(progress, headers=headers).json()["jobs"]
                self.assertEqual(recovered["status"], "organ_ready")
                self.assertEqual(registry.organs.records[recovered["organ_id"]]["usb_identity"], "usb:fixture")
                registry.usb_serial_conflicts.add("usb:fixture")
                conflicted, = client.get(progress, headers=headers).json()["jobs"]
                self.assertEqual(conflicted["status"], "flash_verified")
                self.assertNotIn("organ_id", conflicted)
                registry.usb_serial_conflicts.clear()


                with registry.lock:
                    registry.devices[port] = (object(), {"state": "detected", "identity": None,
                                                         "setup_id": "c" * 32})
                payload["setup_id"] = "c" * 32
                submitted = client.post(path, headers=headers, json=payload)
                self.assertEqual(submitted.status_code, 202, submitted.text)
                second_id = submitted.json()["id"]
                for _ in range(40):
                    jobs = {job["id"]: job for job in client.get(progress, headers=headers).json()["jobs"]}
                    anonymous = jobs[second_id]
                    if anonymous["status"] == "flash_verified":
                        break
                    time.sleep(.01)
                self.assertEqual(jobs[job_id]["status"], "organ_ready")
                self.assertEqual(jobs[job_id]["organ_id"], recovered["organ_id"])
                self.assertEqual(anonymous["status"], "flash_verified")
                self.assertFalse(anonymous["automatic_reconnect"])
                self.assertNotIn("organ_id", anonymous)

                (staged / "hand").mkdir()
                hand_port = port
                registry.devices[hand_port] = (object(), {"state": "detected", "identity": "usb:fixture-hand",
                                                         "setup_id": "d" * 32})
                submitted = client.post(path, headers=headers, json={
                    **payload, "board": "hand", "port": hand_port, "setup_id": "d" * 32,
                })
                self.assertEqual(submitted.status_code, 202, submitted.text)
                hand_id = submitted.json()["id"]

                def hand_progress():
                    return next(job for job in client.get(progress, headers=headers).json()["jobs"]
                                if job["id"] == hand_id)

                for _ in range(40):
                    if hand_progress()["status"] == "flash_verified":
                        break
                    time.sleep(.01)
                self.assertEqual(hand_progress()["status"], "flash_verified")
                registry.devices["/dev/cu.fixture-hand-reboot"] = (object(), {
                    "state": "detected", "identity": "usb:fixture-hand", "kind": "xiao-hand",
                })
                hand = hand_progress()
                self.assertEqual(hand["status"], "boot_log_observed")
                self.assertNotIn("organ_id", hand)

    def test_setup_releases_only_unknown_usb_port_after_scanner_closes(self):
        from threading import Event, Thread

        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            pending, existing = "/dev/cu.unknown", "/dev/cu.existing"
            token, existing_token = object(), object()
            registry.devices[pending] = (token, {"identity": "usb:new", "state": "detected"})
            registry.devices[existing] = (existing_token, {"identity": "usb:existing", "state": "detected"})
            registry.organs.register("existing", "ee05", "", "", "usb:existing")
            opened, closed = Event(), Event()

            class FixtureConnection:
                def __enter__(self):
                    opened.set()
                    return self

                def __exit__(self, *_):
                    closed.set()

            def monitor_fixture(path, current_token, _):
                with registry.usb_changed:
                    registry.usb_changed.wait_for(lambda: registry.devices.get(path, (None,))[0] is not current_token,
                                                  timeout=.5)

            worker = Thread(target=registry.monitor, args=(pending, token))
            with (
                patch("server.Path.exists", return_value=True),
                patch("server.subprocess.run") as status,
                patch("server.open_body_serial", return_value=FixtureConnection()),
                patch.object(registry, "read_device", side_effect=monitor_fixture),
            ):
                status.return_value.stdout = b""
                worker.start()
                try:
                    self.assertTrue(opened.wait(1))
                    with self.assertRaisesRegex(ValueError, "已有设备"):
                        registry.pause_usb_for_setup(existing)
                    self.assertEqual(registry.pause_usb_for_setup(pending)["state"], "scanner_released")
                    self.assertTrue(closed.is_set())
                    self.assertIn(existing, registry.devices)
                    self.assertIn(pending, registry.usb_setup_pauses)
                    registry.resume_usb_after_setup(pending)
                    self.assertNotIn(pending, registry.usb_setup_pauses)
                finally:
                    registry.stop.set()
                    worker.join(4)
                    self.assertFalse(worker.is_alive())

    def test_live_usb_setup_reuses_discovery_and_binding(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            registry.organs.register("old-tag", "ee05", "", "")
            port = "/dev/cu.fixture"
            token = object()
            registry.devices[port] = (token, {"identity": "usb:fixture", "name": "fixture",
                                             "path": port, "state": "detected", "setup_id": "a" * 32})
            origin = "http://127.0.0.1:8767"
            headers = {"Origin": origin, "X-Spinal-Setup": "1"}
            with TestClient(create_app(registry, 8767, enable_mcp=False), base_url=origin) as client:
                def candidates():
                    response = client.get("/nervous-system/setup", headers=headers)
                    self.assertEqual(response.status_code, 200)
                    return response.json()["setup_candidates"]

                self.assertEqual(client.get("/nervous-system/setup").status_code, 403)
                install = "/nervous-system/setup/first-install"
                self.assertEqual(client.post(install, json={"board": "ee05"}).status_code, 403)
                forged = {"board": "ee05", "source": "https://example.org/"}
                self.assertEqual(client.post(install, headers=headers, json=forged).status_code, 400)
                self.assertEqual(client.post(install, headers=headers, json={"board": "ee05"}).json()["status"],
                                 "source_unavailable")
                detected, = [item for item in candidates() if item["state"] == "identify_device"]
                self.assertEqual(detected["setup_id"], "a" * 32)
                registry.update(port, token, state="busy")
                occupied, = [item for item in candidates() if item["state"] == "usb_in_use"]
                self.assertNotIn("setup_id", occupied)
                self.assertFalse(any(item["state"] == "identify_device" for item in candidates()))
                registry.update(port, token, kind="ee05", state="ready")
                ready, saved = candidates()
                self.assertEqual(ready["state"], "usb_ready")
                choice, = saved["usb_choices"]
                self.assertEqual(ready["organ_id"], choice["discovered_id"])
                self.assertEqual(ready["kind"], "ee05")
                payload = {"organ_id": "old-tag", "discovered_id": choice["discovered_id"],
                           "usb_identity": choice["usb_identity"]}
                removed = registry.devices.pop(port)
                self.assertEqual(client.post("/nervous-system/setup/restore-usb", headers=headers,
                                             json=payload).status_code, 409)
                self.assertFalse(registry.organs.records["old-tag"].get("usb_identity"))
                self.assertIn(choice["discovered_id"], registry.organs.records)
                registry.devices[port] = removed
                response = client.post("/nervous-system/setup/restore-usb", headers=headers, json=payload)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(candidates(), [])
                self.assertEqual(registry.organs.records["old-tag"]["usb_identity"], "usb:fixture")

            # The operating system may assign a different port after reconnecting.
            restarted = Registry(registry.settings)
            new_port = "/dev/cu.fixture-reconnected"
            new_token = object()
            restarted.devices[new_port] = (new_token, {"identity": "usb:fixture", "name": "fixture",
                                                       "path": new_port, "state": "detected"})
            restarted.update(new_port, new_token, kind="ee05", state="ready")
            self.assertEqual(set(restarted.organs.records), {"old-tag"})
            devices = restarted.organs.snapshot([restarted.devices[new_port][1]])
            tag, = [device for device in devices if device["identity"] == "organ:old-tag"]
            self.assertEqual((tag["state"], tag["path"]), ("ready", new_port))

    def test_first_boot_requires_live_matching_usb_device_and_registration(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            port = "/dev/cu.fixture"
            token = object()
            with TestClient(create_app(registry, 8767), base_url="http://127.0.0.1:8767") as client:
                _, rpc = open_mcp(client)

                def setup_candidates_via_mcp():
                    result, _ = rpc("tools/call", {"name": "list_usb_setup_candidates", "arguments": {}})
                    self.assertFalse(result.get("isError"), result)
                    payload = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                    return payload["setup_candidates"]

                def check(board="ee05", **options):
                    result, _ = rpc("tools/call", {"name": "check_first_install_boot",
                                                   "arguments": {"board": board, "port": port, **options}})
                    self.assertFalse(result.get("isError"), result)
                    return result.get("structuredContent") or json.loads(result["content"][0]["text"])

                self.assertEqual(check()["status"], "port_not_seen")
                self.assertEqual(setup_candidates_via_mcp(), [])
                registry.devices[port] = (token, {"identity": None, "name": "fixture", "path": port,
                                                 "state": "detected", "setup_id": "a" * 32})
                setup = setup_candidates_via_mcp()[0]
                self.assertEqual(setup["state"], "identify_device")
                registry.devices[port][1].update(setup_id="b" * 32, identity="usb:fixture")
                stale, _ = rpc("tools/call", {"name": "pause_usb_for_first_install",
                                              "arguments": {"port": port, "setup_id": setup["setup_id"]}})
                self.assertTrue(stale.get("isError"))
                self.assertIn(port, registry.devices)
                self.assertNotIn(port, registry.usb_setup_pauses)
                current = setup_candidates_via_mcp()[0]
                released, _ = rpc("tools/call", {"name": "pause_usb_for_first_install",
                                                 "arguments": {"port": port, "setup_id": current["setup_id"]}})
                self.assertFalse(released.get("isError"), released)
                report = released.get("structuredContent") or json.loads(released["content"][0]["text"])
                self.assertEqual(report["state"], "scanner_released")
                self.assertEqual(report["usb_identity"], "usb:fixture")
                self.assertNotIn(port, registry.devices)
                registry.resume_usb_after_setup(port)
                registry.devices[port] = (token, {"identity": None, "name": "fixture", "path": port,
                                                 "state": "detected"})
                self.assertEqual(check()["status"], "waiting_for_firmware")
                registry.update(port, token, kind="ee05", state="ready")
                self.assertEqual(check()["status"], "registration_unconfirmed")
                registry.update(port, token, identity="usb:fixture")
                registry.update(port, token, kind="ee05", state="ready", detail="HELLO")
                self.assertEqual(check(expected_usb_identity="usb:other")["status"], "usb_identity_unconfirmed")
                registry.usb_serial_conflicts.add("usb:fixture")
                self.assertEqual(check(expected_usb_identity="usb:fixture")["status"], "usb_identity_unconfirmed")
                registry.usb_serial_conflicts.clear()
                ready = check(expected_usb_identity="usb:fixture")
                self.assertEqual(ready["status"], "boot_and_registration_observed")
                self.assertIn(ready["organ_id"], registry.organs.records)
                self.assertEqual(setup_candidates_via_mcp()[0]["state"], "usb_ready")
                self.assertEqual(check("lcd147")["status"], "board_mismatch")
                self.assertEqual(check("hand")["status"], "board_mismatch")
                registry.devices.pop(port)
                self.assertEqual(check()["status"], "port_not_seen")

                hand_port = "/dev/cu.hand-fixture"
                hand_token = object()
                registry.devices[hand_port] = (hand_token, {
                    "identity": "usb:fixture-hand", "name": "fixture", "path": hand_port, "state": "detected",
                })
                boot = iter([b"unrelated log\r\nBODY HAND boot (soarm /", b" Feetech STS3215, 1000000 baud)\r\n"])
                serial = SimpleNamespace(in_waiting=1, read=lambda _: next(boot))
                with self.assertRaises(StopIteration):
                    registry.read_device_frames(hand_port, hand_token, serial)
                report, _ = rpc("tools/call", {"name": "check_first_install_boot",
                                               "arguments": {"board": "hand", "port": hand_port}})
                result = report.get("structuredContent") or json.loads(report["content"][0]["text"])
                self.assertEqual(result, {"board": "hand", "status": "boot_log_observed"})
                observed = next(item for item in setup_candidates_via_mcp() if item["path"] == hand_port)
                self.assertEqual(observed["state"], "boot_log_observed")
                self.assertNotIn("usb:fixture-hand", [item["usb_identity"] for item in registry.organs.records.values()])

    def test_setup_guidance_keeps_observation_separate_from_registration(self):
        def device(name, **fields):
            return {"name": name, "node_id": name, "transport": "USB", **fields}

        candidates = setup_candidates([
            device("unknown"),
            device("known", kind="lcd147"),
            device("ready-without-identity", kind="lcd147", state="ready"),
            device("old", kind="lcd147", board_ack=True, protocol_alignment="unknown"),
            device("verified", kind="lcd147", board_ack=True, protocol_alignment="aligned",
                   hardware_id="usb:fixture"),
            device("mismatch", kind="lcd147", identity="organ:mismatch", board_ack=True,
                   protocol_alignment="mismatch"),
            device("restored", identity="organ:restored", binding_state="unbound", kind="lcd147"),
            device("bound", identity="organ:bound", kind="lcd147"),
            device("seen-on-gateway", identity="organ:device", observed_via="host:remote", kind="lcd147",
                   board_ack=True, protocol_alignment="aligned", hardware_id="usb:remote"),
        ])
        self.assertEqual({item["node_id"]: item["state"] for item in candidates}, {
            "unknown": "identify_device", "known": "verify_connection", "old": "verify_connection",
            "ready-without-identity": "usb_identity_unavailable",
            "verified": "confirm_device", "mismatch": "check_protocol", "restored": "reconnect",
            "seen-on-gateway": "verify_connection",
        })
        self.assertEqual(next(item["organ_id"] for item in candidates if item["state"] == "reconnect"),
                         "restored")

    def test_serial_ports_keep_unknown_endpoints_and_share_one_organ(self):
        graph = {"hosts": [{"id": "host:192.0.2.10"}], "components": [], "links": [
            {"from": "spinal-cord", "to": "organ:cam", "protocol": "USB", "endpoint": "/dev/cu.cam"},
            {"from": "host:192.0.2.10", "to": "organ:cam", "protocol": "USB",
             "endpoint": "/dev/ttyACM0"},
        ]}
        devices = [{"node_id": "organ:cam", "identity": "organ:cam", "board_ack": True}]
        project_serial_ports(graph, devices, [("192.0.2.10", ["/dev/ttyACM0", "/dev/ttyACM1"])])
        self.assertEqual(len(graph["components"]), 3)
        self.assertEqual(sum(link["to"] == "organ:cam" for link in graph["links"]), 2)
        self.assertEqual(devices[0]["organ_state"], "自体器官")
        self.assertEqual(next(port for port in graph["components"]
                              if port["path"] == "/dev/ttyACM1")["subtitle"], "无法识别")

    def test_disconnected_registered_serial_is_retained_and_reconnects(self):
        history = {}
        for online in (True, False, True):
            device = {"node_id": "organ:cam", "identity": "organ:cam", "board_ack": online}
            graph = {"hosts": [], "components": [], "links": [
                {"from": "spinal-cord", "to": "organ:cam", "protocol": "USB",
                 "endpoint": "/dev/cu.cam", "state": "verified"}] if online else []}
            project_serial_ports(graph, [device], [], history)
            self.assertEqual(len(graph["components"]), 1)
            self.assertEqual(len(graph["links"]), 2)
            self.assertEqual({link["state"] for link in graph["links"]},
                             {"verified"} if online else {"offline"})
            self.assertEqual(device["organ_state"], "自体器官" if online else "器官异常 · 离线")

    def test_device_ack_confirms_only_the_matching_endpoint(self):
        device = {"path": "192.0.2.10:8174", "state": "pending"}
        links = [
            {"to": "organ:lcd", "purpose": "device", "endpoint": device["path"], "state": "pending"},
            {"to": "organ:lcd", "purpose": "device", "endpoint": "/dev/ttyACM0", "state": "unavailable"},
        ]
        record_board_ack(device, "organ:lcd", links, {"acknowledged": True})
        self.assertEqual([link["state"] for link in links], ["verified", "unavailable"])

    def test_mouse_link_requires_connected_matching_bluetooth_address(self):
        device = {"node_id": "organ:lcd147", "kind": "lcd147", "hardware_id": "usb:02:00:5e:00:53:02"}
        graph = {"links": []}
        mouse = {"LCD147 Mouse": {"device_address": "02:00:5E:00:53:04", "device_minorType": "Mouse"}}
        controller = {"device_not_connected": [mouse]}
        with patch("nerve_scan.sys.platform", "darwin"), patch("nerve_scan.subprocess.check_output") as run:
            run.return_value = json.dumps({"SPBluetoothDataType": [controller]})
            observe_lcd_mouse([device], graph, lambda organ_id: True)
            self.assertEqual(graph["links"], [])
            controller["device_connected"] = [mouse]
            run.return_value = json.dumps({"SPBluetoothDataType": [controller]})
            observe_lcd_mouse([device], graph, lambda organ_id: False)
            self.assertEqual(graph["links"], [])
            observe_lcd_mouse([device], graph, lambda organ_id: True)
        self.assertEqual(graph["links"][0]["purpose"], "hid")
        self.assertEqual(graph["links"][0]["endpoint"], "ble:02:00:5E:00:53:04")

    def test_remote_egress_is_observed_in_both_directions(self):
        a, b = "host:192.0.2.2", "host:192.0.2.3"
        graph = {"hosts": [{"id": a, "address": "192.0.2.2", "sshTarget": "gpu"},
                           {"id": b, "address": "192.0.2.3"}],
                 "links": [{"from": a, "to": b, "protocol": "TCP"},
                           {"from": b, "to": a, "protocol": "SSH"}]}
        reports = {"gpu": {"medium": "lan", "interface": "enp4s0"},
                   "pi": {"medium": "lan", "interface": "eth0"}}
        with patch("nerve_scan.remote_interface", side_effect=lambda host, address: reports[host]):
            observe_remote_interfaces(graph, {"dual-nic": {"address": "192.0.2.3", "ssh_target": "pi"}})
        self.assertEqual([link.get("source_interface") for link in graph["links"]], ["enp4s0", "eth0"])
        self.assertTrue(all(link.get("transport_medium") == "lan" for link in graph["links"]))

    def test_mac_egress_medium_is_independent_of_remote_protocol(self):
        host = {"id": "host:192.0.2.2", "address": "192.0.2.2"}
        link = {"from": "spinal-cord", "to": host["id"], "protocol": "SSH"}
        downstream = {"from": host["id"], "to": "organ:display", "protocol": "TCP"}
        graph = {"hosts": [host], "links": [link, downstream]}
        with patch("nerve_scan.sys.platform", "darwin"), patch("nerve_scan.subprocess.check_output", side_effect=[
            "Hardware Port: Wi-Fi\nDevice: en0\n",
            "   interface: en0\n   gateway: 198.51.100.1\n",
            "\tinet 198.51.100.6 netmask 0xffffff00 broadcast 198.51.100.255\n",
        ]):
            observe_local_interfaces(graph)
        self.assertEqual((link["protocol"], link["transport_medium"], link["local_interface"]),
                         ("SSH", "wifi", "en0"))
        self.assertEqual(link["source_network"], "198.51.100.0/24")
        self.assertEqual(link["route_gateway"], "198.51.100.1")
        self.assertNotIn("transport_medium", downstream)

    def test_ganglion_ack_requires_current_challenge_and_identity(self):
        config = {"address": "192.0.2.3", "name": "Dual NIC", "wireless": True}
        graph = {"hosts": [{"id": "host:192.0.2.3", "name": "old"}], "links": []}
        def answer(target, command, **kwargs):
            return {"acknowledged": True, "challenge": command[-1].rsplit("/", 1)[-1],
                    "ganglion_id": "dual-nic", "spinal_protocol_version": ganglion_scan.SPINAL_PROTOCOL_VERSION}

        with patch("ganglion_scan.remote_json", side_effect=answer):
            reply = ganglion_scan.probe("dual-nic", "operator@fixture-relay")
            self.assertFalse(ganglion_scan.probe("other", "operator@fixture-relay"))
        with patch("ganglion_scan.remote_json", return_value=reply):
            self.assertFalse(ganglion_scan.probe("dual-nic", "operator@fixture-relay"))
        ganglion_scan.annotate(graph, "dual-nic", config, reply)
        self.assertEqual(len(graph["hosts"]), 1)
        self.assertTrue(graph["hosts"][0]["ganglion_ack"])
        self.assertEqual(graph["hosts"][0]["protocol_alignment"], "aligned")
        self.assertEqual(graph["links"][0]["purpose"], "ganglion-probe")

    def test_board_apps_passes_through_new_app_names(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            registry.organs.register("display", "lcd147", "", "")
            headers = {"X-Spinal-Board-Apps": "1"}
            with patch.object(registry, "lcd_input") as player:
                player.return_value.board_command.return_value = {
                    "result": "applied", "apps": ["new_app"], "active_app": "new_app",
                    "boot_id": 8, "generation": 9, "child_locked": True,
                }
                app = create_app(registry, 8767, enable_mcp=False)
                with TestClient(app, base_url="http://127.0.0.1:8767") as client:
                    url = "/nervous-system/board-apps/display"
                    self.assertEqual(client.post(url).status_code, 403)
                    report = client.post(url, headers=headers).json()
                    self.assertEqual(report["apps"], [{"id": "new_app", "release": None}])
                    self.assertEqual(report["active_app"], "new_app")
                    self.assertEqual(report["run_state"], "running")
                    self.assertEqual(report["source"], "board_ack")
                    self.assertTrue(report["inventory_complete"])
                    self.assertTrue(report["child_locked"])
                    self.assertEqual((report["boot_id"], report["generation"]), (8, 9))
                player.return_value.board_command.assert_called_once_with("list", None, 7, None, None)

    def test_offline_device_keeps_its_path_and_reachable_gateway(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = {"host": "192.0.2.2", "port": 8132, "gateway": "Dual NIC", "device_transport": "Wi-Fi"}
            (root / "display-sources.json").write_text(json.dumps({"paper": source}))
            registry = Registry(root / "roles.json")
            registry.organs.register("paper", "ee05", "", "")
            registry.organs.register("spare", "lcd147", "", "")
            with patch("organs.request", side_effect=OSError), patch(
                "nerve_scan.gateway_reachable", return_value=True
            ):
                app = create_app(registry, 8767, enable_mcp=False)
                with TestClient(app, base_url="http://127.0.0.1:8767") as client:
                    self.assertEqual(client.get("/nervous-system/").status_code, 200)
                    self.assertEqual(client.post("/nervous-system/scan").status_code, 403)
                    scan = client.post("/nervous-system/scan", headers={"X-Spinal-Scan": "1"}).json()
            graph = scan["topology"]
            self.assertEqual(graph["hosts"][0]["name"], "Dual NIC")
            links = {link["to"]: link for link in graph["links"]}
            self.assertEqual(links["host:192.0.2.2"]["state"], "reachable")
            self.assertEqual(links["organ:paper"]["protocol"], "Wi-Fi")
            self.assertEqual(links["organ:paper"]["state"], "unavailable")
            self.assertNotIn("organ:spare", links)
            self.assertEqual(next(device["binding_state"] for device in scan["devices"]
                                  if device["node_id"] == "organ:spare"), "unbound")
            candidate = next(item for item in scan["setup_candidates"] if item.get("organ_id") == "spare")
            self.assertEqual(candidate["state"], "reconnect")
            self.assertFalse(candidate["board_ack"])
            adapter = next(c for c in graph["components"] if c["kind"] == "remote-sensor-adapter")
            self.assertEqual(adapter["parent"], "host:192.0.2.2")
            self.assertEqual(adapter["state"], "unavailable")
            self.assertEqual(links["host:192.0.2.2"]["services"][0]["adapter_id"], adapter["id"])
            self.assertTrue(any(c["parent"] == "spinal-cord" for c in graph["components"]))


    def test_registered_gateway_places_an_arbitrary_device_adapter_on_its_host(self):
        from topology import physical_topology

        source = {"host": "192.0.2.10", "port": 8443, "device_endpoint": "/dev/ttyACM9"}
        organs = SimpleNamespace(read_gateway=lambda kind, organ_id: source, displays={}, observed={})
        device = {"identity": "organ:fixture", "name": "测试器官", "kind": "fixture",
                  "transport": "USB", "state": "ready", "routeActive": True}
        for address, ready in (("192.0.2.10", True), ("192.0.2.20", False)):
            with self.subTest(address=address):
                source["host"] = address
                device.update(state="ready" if ready else "offline", routeActive=ready)
                graph = physical_topology(organs, [device], {})
                adapter, = [c for c in graph["components"] if c["kind"] == "remote-sensor-adapter"]
                ingress = next(link for link in graph["links"] if link.get("services"))
                device_link = next(link for link in graph["links"] if link["to"] == "organ:fixture")
                self.assertEqual(adapter["parent"], f"host:{address}")
                self.assertEqual(adapter["state"], "verified" if ready else "unavailable")
                self.assertEqual(ingress["protocol"], "HTTPS")
                self.assertEqual(ingress["services"][0]["adapter_id"], adapter["id"])
                self.assertEqual((device_link["from"], device_link["protocol"]),
                                 (adapter["parent"], "USB"))

    def test_two_routes_and_a_usb_observation_share_one_hardware_node(self):
        devices = [
            {"node_id": "organ:board", "state": "offline", "usb_identity": "usb:02:00:5e:00:53:02"},
            {"node_id": "organ:legacy", "state": "ready"},
            {"node_id": "usb:02:00:5e:00:53:02", "state": "detected", "usb_identity": "usb:02:00:5e:00:53:02"},
            {"node_id": "organ:unbound", "state": "offline"},
        ]
        links = [{"to": "organ:legacy", "protocol": "USB"}, {"to": "organ:board", "protocol": "Wi-Fi"}]
        result = identify_devices(devices, links, {"organ:legacy": "usb:02:00:5e:00:53:02"})
        self.assertEqual([item["node_id"] for item in result], ["organ:board", "organ:unbound"])
        self.assertEqual(result[0]["state"], "ready")
        self.assertEqual(len(result[0]["aliases"]), 2)
        self.assertEqual([link["to"] for link in links], ["organ:board", "organ:board"])
        self.assertEqual([link["medium"] for link in links], ["wired", "wireless"])

    def test_remote_usb_presence_survives_a_failed_camera_gateway(self):
        from nerve_scan import observe_relay_usb

        path = "/dev/serial/by-id/usb-fixture-camera_02:00:5e:00:53:20-if00"
        camera = {"identity": "organ:camera", "usb_identity": "usb:02:00:5e:00:53:20",
                  "state": "offline", "board_ack": False}
        link = {"from": "host:192.0.2.2", "to": "organ:camera", "protocol": "USB",
                "purpose": "device", "endpoint": path, "state": "unavailable"}
        links = [link]
        observe_relay_usb([camera], links, {}, [("192.0.2.2", (path,))])
        self.assertEqual(camera["state"], "detected")
        self.assertFalse(camera["board_ack"])
        self.assertEqual(links, [{**link, "state": "detected"}])
        observe_relay_usb([camera], links, {}, [("192.0.2.3", (path,))])
        self.assertEqual(links[-1]["from"], "host:192.0.2.3")
        self.assertEqual(links[-1]["purpose"], "observation")

    def test_usb_alias_keeps_fresh_ack_on_stable_device_identity(self):
        physical = {"identity": "organ:camera-stable", "node_id": "organ:camera-stable",
                    "usb_identity": "usb:02:00:5e:00:53:20", "state": "detected", "board_ack": False}
        gateway = {"identity": "organ:camera", "node_id": "organ:camera", "state": "ready",
                   "board_ack": True, "firmware_version": "0.3.0", "protocol_alignment": "aligned"}
        devices = identify_devices([physical, gateway], [], {"organ:camera": physical["usb_identity"]})
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0]["identity"], "organ:camera-stable")
        self.assertEqual(devices[0]["firmware_version"], "0.3.0")
        self.assertTrue(devices[0]["board_ack"])

    def test_lcd_canvas_is_the_independent_second_slot(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            state = {"version": 4, "result": "applied", "active": 2, "canvas_available": True}
            with patch.object(registry, "lcd_input") as owner, TestClient(
                create_app(registry, 8767), base_url="http://127.0.0.1:8767"
            ) as client:
                command = owner.return_value.board_command
                command.return_value = state
                _, rpc = open_mcp(client)
                arguments = {"organ_id": "lcd", "operation": "activate", "app": "canvas",
                             "boot_id": 8, "generation": 3}
                request = {"name": "lcd147_board_app", "arguments": arguments}
                result, _ = rpc("tools/call", request)
                report = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                self.assertEqual((report["apps"], report["active_app"]), (["canvas"], "canvas"))
                command.assert_called_once_with("activate", {"boot_id": 8, "generation": 3}, 2, None, None)
                arguments.update(operation="install", app="spectrum", package_base64="ZWxm")
                rejected, _ = rpc("tools/call", request)
                self.assertTrue(rejected["isError"])
                command.assert_called_once()

    def test_board_app_report_uses_watcher_adapter_inventory(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            capability = {"id": "board.app@1", "available": True}
            source = {"organ_id": "watcher", "state": "ready", "capabilities": [capability]}
            reply = {"output": {"result": "applied", "apps": ["heartbeat", "canvas"],
                                "active": 2, "active_app": "canvas", "boot_id": 8, "generation": 3}}
            with patch.object(registry.adapters, "list", return_value=[source]), patch.object(
                registry.adapters, "invoke", return_value=reply
            ) as invoke:
                app = create_app(registry, 8767, enable_mcp=False)
                with TestClient(app, base_url="http://127.0.0.1:8767") as client:
                    response = client.post("/nervous-system/board-apps/watcher",
                                           headers={"X-Spinal-Board-Apps": "1"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["active_app"], "canvas")
            self.assertEqual(invoke.call_args.args[:3], ("watcher", capability, {"operation": "list"}))
