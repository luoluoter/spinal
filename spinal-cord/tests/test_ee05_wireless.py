import json
from pathlib import Path
import tempfile
from threading import RLock
import unittest
from unittest.mock import Mock, patch
from io import BytesIO

from PIL import Image

from body.ee05 import EE05RefreshPending, display_image

from ee05_wireless import EE05Wireless


class WirelessTest(unittest.TestCase):
    def test_app_list_only_reports_releases_from_matching_generation(self):
        from app_library import SUPPORTED
        from display_gateway import DisplayHandler

        slot = SUPPORTED["ee05"]["calendar"]
        status = {"version": 7, "boot_id": 1, "generation": 2, "installed_mask": 1 << (slot - 32)}
        versions = {"boot_id": 1, "generation": 2, "releases": {slot: 2026121107}}
        for reply, expected in ((versions, {"calendar": 2026121107}),
                                ({**versions, "generation": 3}, None),
                                ({**status, "result": "stale"}, None), (None, None)):
            with self.subTest(reply=reply):
                body = Mock()
                body.board_app.side_effect = [status.copy(), reply]
                result = DisplayHandler.board_app(body, {"operation": "list"})
                self.assertEqual(result["installed_apps"], ["calendar"])
                self.assertEqual(result.get("installed_releases"), expected)

    def test_gateway_status_lists_transport_names_without_endpoints(self):
        from display_gateway import DisplayHandler

        handler = Mock(path="/status")
        handler.server.connection = self.connection
        for wireless, profile in ((None, None), (self.wireless, None), (self.wireless, "hotspot")):
            if wireless:
                wireless.wifi_profile = profile
            handler.server.wireless = wireless
            with patch.object(self.wireless, "active_wifi_profile", return_value=profile):
                DisplayHandler.do_GET(handler)
            handler.send_json.assert_called_with({
                "online": True, "nerve": "wifi", "firmware": 3,
                "configured_link_targets": ["ble", "serial", "wifi"] if wireless else [],
                "ble_disables_gateway_wifi": bool(profile),
                "ble_switch_readiness": ("would_pause_hotspot" if profile else "ready_to_try")
                if wireless else "not_configured",
            })

    def test_mcp_status_uses_usb_worker_and_matches_refresh_ticket(self):
        import struct
        from threading import Event, Thread
        from starlette.testclient import TestClient
        from body.client import FTYPE_CMD, FTYPE_EVENT, crc16
        from mcp_bus import create_app
        from server import Registry

        def frame(kind, payload):
            packet = b"bo\x01" + bytes([kind]) + struct.pack("<H", len(payload)) + payload
            return packet + struct.pack("<H", crc16(packet))

        class FakeSerial:
            def __init__(self):
                self.buffer = frame(FTYPE_EVENT, b"\x01xiaoee05" + struct.pack("<IHHB", 2, 800, 480, 0))
                self.hello_read = Event()
                self.writes = []

            @property
            def in_waiting(self):
                return len(self.buffer)

            def read(self, size):
                if not self.buffer:
                    self.hello_read.set()
                    stop.wait(.02)
                data, self.buffer = self.buffer[:size], self.buffer[size:]
                return data

            def write(self, packet):
                self.writes.append(packet)
                if packet[6] == 0x31:
                    op, seq = struct.unpack_from("<BI", packet, 7)
                    if op == 20:
                        releases = (34, 14, 35, 0, 36, 0, 37, 16)
                        payload = struct.pack("<BBIII" + "BI" * 4, 0x31, op, seq, 9, 1, *releases)
                    else:
                        payload = struct.pack("<BBIBIIBBBBB", 0x31, op, seq, 0, 9, 1, 37, 33, 2, 7, 1)
                    self.buffer += frame(FTYPE_EVENT, payload)
                    return
                self.buffer += frame(FTYPE_EVENT, b"\x08" + struct.pack("<IBBHBBI6s", 17, 3, 0, 0, 0, 0, 1, bytes(6)))

        registry = Registry(self.state.with_name("roles.json"))
        port, token, stop = "/dev/cu.fixture", object(), Event()
        registry.devices[port] = (token, {"identity": "usb:fixture", "path": port,
                                         "name": "EE05 fixture", "state": "detected"})
        serial = FakeSerial()
        worker = Thread(target=registry.read_device_frames, args=(port, token, serial))
        worker.start()
        try:
            self.assertTrue(serial.hello_read.wait(1))
            organ_id, = registry.organs.records
            with TestClient(create_app(registry, 8767, enable_mcp=False), base_url="http://127.0.0.1:8767") as client:
                response = client.post("/v1/commands/ee05_status", headers={"X-Spinal-Command": "1"},
                                       json={"organ_id": organ_id, "expected_ticket": 17})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["refresh"], "complete")
                self.assertTrue(response.json()["matches_ticket"])
                path = "/v1/commands/ee05_status"
                args = {"headers": {"X-Spinal-Command": "1"},
                        "json": {"organ_id": organ_id, "via_gateway": True}}
                unavailable = client.post(path, **args)
                self.assertIn("尚未配置网关", unavailable.text)
                source = registry.organs.displays[organ_id] = {"host": "fixture", "port": 8890}
                status = {"online": False, "configured_link_targets": ["ble"]}
                with patch("mcp_bus.request", return_value=BytesIO(json.dumps(status).encode())) as gateway:
                    response = client.post(path, **args)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json(), status)
                    gateway.assert_called_once_with(source, "status", data=None, timeout=15)
                self.assertEqual(serial.writes, [frame(FTYPE_CMD, b"\x09")])
                # A stale network entry must not divert a locally attached board.
                with patch("gateway_client.request", side_effect=AssertionError("unexpected gateway")):
                    response = client.post("/v1/commands/board_app_report",
                                           headers={"X-Spinal-Command": "1"}, json={"organ_id": organ_id})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["active_app"], "today")
                    self.assertEqual(response.json()["apps"],
                                     [{"id": "calendar", "release": 14}, {"id": "today", "release": 16}])
                    self.assertEqual([packet[7] for packet in serial.writes[1:]], [1, 20])
        finally:
            with registry.lock:
                registry.devices.pop(port, None)
            stop.set()
            worker.join(2)
            self.assertFalse(worker.is_alive())

    def test_display_timeout_keeps_ticket_without_sending_frame_again(self):
        body = Mock()
        body.ee05_status.side_effect = [{"ticket": 99}, {"ticket": 17, "refresh": "refreshing"}]
        image = BytesIO()
        Image.new("L", (800, 480)).save(image, format="PNG")
        image.seek(0)
        with patch("body.ee05.secrets.randbelow", return_value=16), patch("body.ee05.send_frame") as send, \
                patch("body.ee05.time.monotonic", side_effect=[0, 1, 2, 37]):
            with self.assertRaises(EE05RefreshPending) as pending:
                display_image(body, image)
        self.assertEqual(pending.exception.receipt(), {"refresh": "timeout", "ticket": 17})
        send.assert_called_once()

    def test_fast_refresh_is_requested_only_on_supported_firmware(self):
        image = BytesIO()
        Image.new("1", (800, 480)).save(image, format="PNG")
        for firmware in (4, 5):
            with self.subTest(firmware=firmware), patch("body.ee05.send_frame") as send, \
                    patch("body.ee05.secrets.randbelow", return_value=16):
                body = Mock()
                body.ee05_status.side_effect = [
                    {"ticket": 99, "firmware": firmware, "nerve": "serial"},
                    {"ticket": 17, "refresh": "complete"},
                ]
                image.seek(0)
                success = display_image(body, image, refresh_mode="fast")
                self.assertEqual(success["ticket"], 17)
                self.assertEqual(send.call_args.kwargs, {"fast": firmware == 5, "serial_window": True})

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name) / "gateway.link.json"
        self.connection = Mock(lock=RLock())
        self.connection.status.return_value = {"online": True, "nerve": "wifi", "firmware": 3}
        self.wireless = EE05Wireless(self.connection, {"wifi": "192.168.1.20:7788", "ble": "ble:board",
                                                       "serial": "/dev/serial/by-id/ee05"}, self.state)
        self.wireless.action = Mock()
        self.wireless.wait_for = Mock()
        sleep = patch("ee05_wireless.time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def test_cannot_reach_trial_device_and_recovers_previous_link(self):
        self.wireless.action.return_value = True
        self.wireless.wait_for.side_effect = [OSError("no BLE"), {"nerve": "wifi"}]
        result = self.wireless.switch("ble")
        self.assertEqual(result, {"switch": "rolled_back", "nerve": "wifi"})
        self.connection.retarget.assert_called_with("192.168.1.20:7788")
        self.assertEqual(json.loads(self.state.read_text()), {"current": "wifi", "target": None, "token": None})

    def test_lost_confirmation_reply_checks_committed_target(self):
        self.wireless.action.side_effect = [True, OSError("reply lost"), True]
        self.wireless.wait_for.return_value = {"nerve": "ble"}
        result = self.wireless.switch("ble")
        self.assertEqual(result, {"switch": "complete", "nerve": "ble"})
        actions = self.wireless.action.call_args_list
        self.assertEqual([call.args[0] for call in actions], ["trial", "confirm", "committed"])
        self.assertEqual(len({call.args[2] for call in actions}), 1)
        self.assertEqual(json.loads(self.state.read_text())["current"], "ble")

    def test_older_firmware_cannot_try_usb(self):
        with self.assertRaisesRegex(OSError, "requires firmware v4"):
            self.wireless.switch("serial")
        self.wireless.action.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_offline_device_cannot_start_a_link_trial(self):
        self.connection.status.return_value = {"online": False, "nerve": "wifi", "firmware": 4}
        with self.assertRaisesRegex(OSError, "requires an online"):
            self.wireless.switch("ble")
        self.wireless.action.assert_not_called()
        self.connection.retarget.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_ble_readiness_checks_wifi_without_switching(self):
        self.wireless.wifi_profile = "dedicated-ee05-hotspot"
        status = {"online": True, "nerve": "serial", "firmware": 4}
        with patch("ee05_wireless.subprocess.run") as run:
            for active, expected in (
                ("dedicated-ee05-hotspot", "would_pause_hotspot"),
                ("network-in-use", "would_disconnect_other_wifi"),
                ("--", "ready_to_try"),
            ):
                run.return_value.stdout = active
                self.assertEqual(self.wireless.ble_switch_readiness(status), expected)
            run.side_effect = OSError("nmcli unavailable")
            self.assertEqual(self.wireless.ble_switch_readiness(status), "wifi_check_unavailable")
            self.assertEqual(self.wireless.ble_switch_readiness({**status, "nerve": "ble"}), "already_bluetooth")
        self.assertTrue(all(call.args[0][:2] == ["nmcli", "-g"] for call in run.call_args_list))
        self.wireless.action.assert_not_called()
        self.connection.retarget.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_ble_trial_preserves_an_unrelated_wifi_connection(self):
        self.wireless.wifi_profile = "dedicated-ee05-hotspot"
        self.connection.status.return_value = {"online": True, "nerve": "serial", "firmware": 4}
        with patch("ee05_wireless.subprocess.run", return_value=Mock(stdout="active-network\n")) as run:
            with self.assertRaisesRegex(OSError, "unrelated Wi-Fi"):
                self.wireless.switch("ble")
        run.assert_called_once_with(
            ["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", "wlan0"],
            capture_output=True, text=True, check=True, timeout=4,
        )
        self.wireless.action.assert_not_called()
        self.connection.retarget.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_failed_ble_trial_restores_serial_and_its_active_wifi_profile(self):
        self.wireless.wifi_profile = "dedicated-ee05-hotspot"
        self.connection.status.return_value = {"online": True, "nerve": "serial", "firmware": 4}
        self.wireless.action.return_value = True

        def wait(mode, _seconds):
            if mode == "ble":
                self.assertTrue(json.loads(self.state.read_text())["restore_wifi"])
                raise OSError("no BLE")
            return {"nerve": mode, "online": True}

        self.wireless.wait_for.side_effect = wait
        with patch("ee05_wireless.subprocess.run", return_value=Mock(stdout="dedicated-ee05-hotspot\n")) as run:
            result = self.wireless.switch("ble")
        self.assertEqual(result["switch"], "rolled_back")
        self.assertEqual(result["nerve"], "serial")
        self.assertEqual([call.args[0][-1] for call in run.call_args_list], ["wlan0", "off", "on", "wlan0"])
        self.assertEqual(json.loads(self.state.read_text()), {"current": "serial", "target": None, "token": None})

    def test_interrupted_ble_trial_recovers_wifi_from_saved_state(self):
        self.wireless.wifi_profile = "dedicated-ee05-hotspot"
        self.wireless.save("serial", "ble", 17, restore_wifi=True)
        self.wireless.wait_for.side_effect = [OSError("no BLE"), {"nerve": "serial"}]
        with patch("ee05_wireless.subprocess.run", return_value=Mock(stdout="dedicated-ee05-hotspot\n")) as run:
            self.wireless.start()
        self.assertEqual([call.args[0][-1] for call in run.call_args_list], ["off", "on", "wlan0"])
        self.assertEqual(json.loads(self.state.read_text()), {"current": "serial", "target": None, "token": None})
