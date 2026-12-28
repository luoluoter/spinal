from base64 import b64encode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from PIL import Image
from starlette.testclient import TestClient

from apps.pet.web import mount_pet
from mcp_bus import create_app
from server import LCDInput, Registry


class PetWebTest(TestCase):
    def test_pet_task_and_local_browser_display_lease(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            registry.organs.register("left", "lcd147", "", "", "usb:left")
            registry.devices["/dev/lcd"] = (object(), {
                "name": "LCD147", "kind": "lcd147", "identity": "usb:left", "state": "ready",
            })
            registry.lcd_inputs["/dev/lcd"] = LCDInput(registry.trackpad_view)
            registry.organs.register("board", "ee05", "", "", "")
            registry.organs.displays["board"] = {"host": "127.0.0.1", "port": 8132}
            registry.organs.health["board"] = True
            displayed = []

            def display_usb(identity, kind, pixels):
                displayed.append((identity, kind, pixels.shape))
                return {"display": "acknowledged"}

            registry.display_usb = display_usb
            board_writes = []

            def configure(app, commands, registry):
                def display_board(**arguments):
                    board_writes.append(arguments)
                    return {"refresh": "complete", "ticket": 123}
                commands["ee05_display"] = display_board
                mount_pet(app, commands, registry)

            app = create_app(registry, 8767, enable_mcp=False, configure_app=configure)
            with TestClient(app, base_url="http://127.0.0.1:8767") as client:
                page = client.get("/apps/pet/")
                self.assertIn("水獭邮局", page.text)
                self.assertEqual(client.get("/apps/pet/api/status").json()["lcds"], ["left"])
                first = {"X-Body-Pet-Session": "first"}
                second = {"X-Body-Pet-Session": "second"}
                self.assertTrue(client.get("/apps/pet/api/status", headers=first).json()["active"])
                self.assertFalse(client.get("/apps/pet/api/status", headers=second).json()["active"])
                event = client.post(
                    "/v1/commands/pet_task", headers={"X-Spinal-Command": "1"},
                    json={"state": "blocked", "summary": "请检查屏线"},
                )
                self.assertEqual(event.status_code, 200)
                self.assertEqual(client.get("/apps/pet/api/status").json()["task"], event.json())

                image = BytesIO()
                Image.new("RGB", (320, 172)).save(image, format="PNG")
                data = b64encode(image.getvalue())
                path = "/apps/pet/api/display/lcd/left"
                origin = {"Origin": "http://127.0.0.1:8767", "X-Body-Pet": "1"}
                self.assertEqual(client.post(path, content=data, headers={**origin, **second}).status_code, 409)
                bad = {**origin, **first, "Origin": "http://example.test"}
                self.assertEqual(client.post(path, content=data, headers=bad).status_code, 403)
                self.assertEqual(client.post(path, content=data, headers={**origin, **first}).status_code, 200)
                self.assertEqual(displayed, [("usb:left", "lcd147", (172, 320))])
                ack = client.post(f"/apps/pet/api/ack/{event.json()['id']}", headers={**origin, **first})
                self.assertEqual(ack.status_code, 200)
                report = client.post("/v1/commands/pet_status", json={},
                                     headers={"X-Spinal-Command": "1"}).json()
                self.assertEqual(report["acknowledgement"]["task_id"], event.json()["id"])
                board = "/apps/pet/api/display/board/board"
                headers = {**origin, **first, "X-Body-Pet-Task": event.json()["id"]}
                self.assertEqual(client.post(board, content=data, headers=headers).json()["ticket"], 123)
                self.assertEqual(client.post(board, content=data, headers=headers).json()["ticket"], 123)
                self.assertEqual(len(board_writes), 1)
                self.assertEqual(client.post(board, content=data,
                                             headers={**headers, "X-Body-Pet-Task": "expired"}).status_code, 409)
                registry.devices.clear()
                self.assertEqual(client.get("/apps/pet/api/status", headers=first).json()["lcds"], [])
