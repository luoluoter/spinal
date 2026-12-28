"""MCP access to a configured, loopback-only YOLO organ."""
import base64
import json
import subprocess

from capability_adapters import CapabilityError
from mac_media import shape
from preview_control import detector_health, remote_json


ORGAN_ID = "yolo-detector"
MAX_JPEG_BYTES = 256 * 1024
SPEC = {
    "id": "vision.detect@1", "mode": "sync", "timeout_ms": 9_000,
    "input": shape(jpeg_base64={"type": "string", "minLength": 4,
                               "maxLength": ((MAX_JPEG_BYTES + 2) // 3) * 4}),
    "output": shape(width={"type": "integer", "minimum": 1},
                    height={"type": "integer", "minimum": 1},
                    detections={"type": "array", "items": shape(
                        label={"type": "string"},
                        confidence={"type": "number", "minimum": 0, "maximum": 1},
                        box={"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "number"}},
                    )}),
}


class YoloOrgan:
    def __init__(self, config):
        self.config = config
        self.verified = None

    def describe(self):
        return {"organ_id": ORGAN_ID, "name": "YOLO 对象检测", "origin": "host",
                "host_node": self.config["host_node"], "transport": "HTTP · Loopback",
                "state": "ready", "verification": self.verified or "configured",
                "capabilities": [{**SPEC, "available": True}]}

    def probe(self):
        try:
            ready = detector_health(self.config).get("organ_id") == ORGAN_ID
        except (OSError, ValueError, subprocess.SubprocessError):
            ready = False
        self.verified = "verified" if ready else "unavailable"
        return self.verified

    def run_with_model(self, arguments):
        try:
            jpeg = base64.b64decode(arguments["jpeg_base64"], validate=True)
        except ValueError as error:
            raise CapabilityError("invalid_input", "需要 Base64 JPEG") from error
        if not jpeg.startswith(b"\xff\xd8") or len(jpeg) > MAX_JPEG_BYTES:
            raise CapabilityError("invalid_input", "需要 256 KiB 以内的 JPEG")
        url = f"http://127.0.0.1:{self.config['port']}/objects"
        try:
            result = remote_json(self.config["host"], [
                "curl", "-sS", "--max-time", "6", "--data-binary", "@-", "--write-out", "\\n%{http_code}", url,
            ], jpeg, include_http_status=True)
        except subprocess.TimeoutExpired as error:
            raise CapabilityError("timeout", "YOLO 推理超时") from error
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise CapabilityError("offline", "无法联系 YOLO 推理器官") from error
        status, payload = result
        if status == 400:
            raise CapabilityError("invalid_input", "需要完整的 JPEG，最多 4 百万像素")
        if status != 200 or not isinstance(payload, dict) or not {"model", "output"} <= payload.keys():
            raise CapabilityError("upstream_error", "YOLO 返回了无效结果")
        self.verified = "verified"
        return payload["output"], payload["model"]


def yolo_adapters(settings):
    for filename in ("yolo-organ.json", "camera-preview.json"):
        try:
            config = json.loads(settings.with_name(filename).read_text())
            if filename == "camera-preview.json":
                config = config["detector"]
            if (isinstance(config["host"], str) and isinstance(config["host_node"], str)
                    and config["host_node"].startswith("host:") and type(config["port"]) is int
                    and 0 < config["port"] < 65536):
                return {ORGAN_ID: YoloOrgan(config)}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return {}
