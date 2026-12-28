"""Capabilities served by a registered foreground Body Mobile organ."""

import http.client
import json

from capability_adapters import CapabilityError
from mac_media import shape


IMAGE = shape(
    mime_type={"const": "image/jpeg"},
    jpeg_base64={"type": "string", "maxLength": 2_550_000},
    width={"type": "integer", "minimum": 1},
    height={"type": "integer", "minimum": 1},
)
SPECS = {
    "light.set@1": (shape(enabled={"type": "boolean"}), shape(enabled={"type": "boolean"})),
    "screen.capture@1": (shape(), IMAGE),
    "camera.capture@1": (shape(), IMAGE),
    "audio.record@1": (
        shape(duration_ms={"type": "integer", "minimum": 250, "maximum": 5000}),
        shape(mime_type={"const": "audio/wav"}, wav_base64={"type": "string", "maxLength": 1_340_000},
              duration_ms={"type": "integer", "minimum": 1}, sample_rate={"const": 16000},
              channels={"const": 1}),
    ),
    "audio.play@1": (
        shape(wav_base64={"type": "string", "minLength": 1, "maxLength": 1_340_000}),
        shape(played_ms={"type": "integer", "minimum": 1}),
    ),
}

USB_DEBUG = "usb.debug@1"
USB_DEVICE = {"type": "string", "minLength": 1, "maxLength": 120}
USB_BOARD = {"const": "xiao147"}
USB_DEBUG_SPEC = (
    {"oneOf": [
        shape(action={"const": "list"}),
        shape(action={"enum": ["inspect", "elf_stop"]}, device_id=USB_DEVICE, board=USB_BOARD),
        shape(action={"const": "elf_start"}, device_id=USB_DEVICE, board=USB_BOARD,
              slot={"type": "integer", "minimum": 1, "maximum": 7}),
    ]},
    {"type": "object"},
)


class MobileMediaAdapter:
    backend = "Body Mobile"

    def __init__(self, organs, organ_id):
        self.organs = organs
        self.organ_id = organ_id

    def describe(self):
        record = self.organs.records.get(self.organ_id, {})
        ready = record.get("kind") == "mobile" and self.organs.health.get(self.organ_id, False)
        specs = SPECS.copy()
        if ready and self.organ_id in self.organs.mobile_usb_debug:
            specs[USB_DEBUG] = USB_DEBUG_SPEC
        return {
            "organ_id": self.organ_id, "name": record.get("role") or "手机器官",
            "state": "ready" if ready else "offline", "hide_topology_node": True,
            "capabilities": [
                {"id": capability, "input": schemas[0], "output": schemas[1],
                 "mode": "sync", "timeout_ms": 90_000, "available": ready}
                for capability, schemas in specs.items()
            ],
        }

    def run_capability(self, capability, arguments):
        record = self.organs.records.get(self.organ_id, {})
        if record.get("kind") != "mobile" or not self.organs.health.get(self.organ_id):
            raise CapabilityError("offline", "请在手机上打开器官模式")
        connection = http.client.HTTPConnection(record["endpoint"], timeout=90)
        payload = json.dumps({"organ_id": self.organ_id, "capability": capability,
                              "arguments": arguments}).encode()
        try:
            connection.request("POST", "/v1/invoke", body=payload,
                               headers={"Content-Type": "application/json"})
            with connection.getresponse() as response:
                data = response.read(2_600_001)
                if len(data) > 2_600_000:
                    raise CapabilityError("upstream_error", "手机返回结果超出大小限制")
                result = json.loads(data)
                if not isinstance(result, dict):
                    raise CapabilityError("upstream_error", "手机返回格式无效")
                if response.status != 200:
                    code = {409: "busy", 503: "offline"}.get(response.status, "upstream_error")
                    raise CapabilityError(code, str(result.get("error", "手机执行失败")))
                return result, self.backend
        except TimeoutError as error:
            raise CapabilityError("timeout", "手机操作未在期限内完成") from error
        except (OSError, http.client.HTTPException) as error:
            raise CapabilityError("offline", "手机器官连接已断开") from error
        except ValueError as error:
            raise CapabilityError("upstream_error", "手机返回无效 JSON") from error
        finally:
            connection.close()
