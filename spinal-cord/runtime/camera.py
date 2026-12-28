"""Client for operator-configured XIAO camera gateways."""
import io

from PIL import Image

from gateway_client import request
from camera_gateway import OBSERVE, preview_inference, preview_jpeg, preview_snapshot, read_preview
from capability_adapters import CapabilityError
from recamera_av import ReCameraAV, SPECS


def describe_jpeg(data):
    if len(data) > 2_000_000:
        raise ValueError("JPEG 超出上限")
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "JPEG":
            raise ValueError("相机响应不是 JPEG")
        dimensions = image.size
        image.load()
    return data, dimensions


def capture_gateway(source):
    with request(source, "snapshot") as response:
        return describe_jpeg(response.read(2_000_001))


def capture(source):
    if source.get("direct_preview_url"):
        try:
            return describe_jpeg(preview_snapshot(source["direct_preview_url"]))
        except (OSError, ValueError):
            if not source.get("usb_preview_url"):
                raise
    return capture_gateway(source)

class DirectPreviewAdapter:
    """Expose the same on-device observation capability on the direct route."""
    def __init__(self, organ_id, source, health):
        self.organ_id = organ_id
        self.url = source["direct_preview_url"]
        self.backend = source["inference_model"]
        self.health = health
        self.av = ReCameraAV(source["av_ssh"]) if source.get("av_ssh") else None

    def describe(self):
        ready = self.health.get(self.organ_id, False)
        capabilities = [{**OBSERVE, "model": self.backend, "available": ready}]
        if self.av:
            capabilities.extend(self.av.describe())
        return {"organ_id": self.organ_id, "name": "reCamera", "origin": "host",
                "transport": "WebSocket · Ethernet", "state": "ready" if any(item["available"] for item in capabilities) else "offline",
                "verification": "verified" if ready else "unavailable",
                "capabilities": capabilities}

    def run_capability(self, capability, arguments):
        if self.av and capability in SPECS:
            return self.av.request(SPECS[capability][0], arguments), "reCamera ALSA / GPIO"
        return self.run(arguments), self.backend

    def run(self, arguments):
        try:
            payload = read_preview(self.url)
            preview_jpeg(payload)
            return {"jpeg_base64": payload["image"], "inference": preview_inference(payload)}
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise CapabilityError("offline", "reCamera 直连预览未返回有效观测") from error
