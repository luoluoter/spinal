from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from starlette.testclient import TestClient

from apps.pet.actions import intent
from apps.pet.web import mount_pet
from mcp_bus import create_app
from server import Registry


class PetActionsTest(TestCase):
    def test_voice_uses_current_task_and_waits_for_desktop_result(self):
        with TemporaryDirectory() as directory:
            registry = Registry(Path(directory) / "roles.json")
            registry.lcd_input = Mock(return_value=SimpleNamespace(start=Mock(), result=lambda: b"pcm"))
            app = create_app(registry, 8767, enable_mcp=False, configure_app=mount_pet)
            with TestClient(app, base_url="http://127.0.0.1:8767") as client:
                api = {"X-Spinal-Command": "1"}
                owner = {"X-Body-Pet-Session": "test"}
                headers = {**owner, "Origin": "http://127.0.0.1:8767", "X-Body-Pet": "1"}
                client.get("/apps/pet/api/status", headers=owner)
                task = client.post("/v1/commands/pet_task", headers=api,
                                   json={"state": "running", "summary": "已跑完一组测试，正在重跑失败项"}).json()
                path = "/apps/pet/api/voice/lcd/"
                for spoken, expected in [("进度呢", "已跑完一组测试，正在"),
                                         ("告诉Agent先重跑第一项", "已留言"),
                                         ("打开项目目录", "电脑未连")]:
                    with patch("apps.pet.web.voice.enabled", return_value=True), \
                         patch("apps.pet.web.voice.transcribe", return_value=spoken):
                        self.assertEqual(client.post(path + "start", headers=headers).status_code, 200)
                        result = client.post(path + "finish", headers=headers).json()
                    self.assertEqual(result["reply"], expected)
                messages = client.post("/v1/commands/pet_task_messages", headers=api,
                                       json={"task_id": task["id"]}).json()["messages"]
                self.assertEqual([message["text"] for message in messages], ["先重跑第一项"])
                self.assertEqual(intent("删除项目文件")[0], "chat")
