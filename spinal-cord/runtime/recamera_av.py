"""Mac-side MCP transport for the fixed reCamera audio/light SSH worker."""
import json
from pathlib import Path
import re
import subprocess

from capability_adapters import CapabilityError


def shape(required=(), **properties):
    return {"type": "object", "additionalProperties": False, "required": list(required),
            "properties": properties}


INT = {"type": "integer"}
STRING = {"type": "string"}
SPECS = {
    "audio.record@1": ("record", shape(("duration_ms",), duration_ms={**INT, "minimum": 250, "maximum": 6000}),
                       shape(("wav_base64", "duration_ms", "sample_rate", "channels", "mime_type"),
                             wav_base64=STRING, duration_ms=INT, sample_rate={"const": 16000},
                             channels={"const": 1}, mime_type={"const": "audio/wav"})),
    "audio.play@1": ("play", shape(("wav_base64",), wav_base64={**STRING, "maxLength": 214_700},
                                  sync_light={"type": "boolean"}),
                     shape(("played_ms",), played_ms=INT, light_levels={"type": "array", "items": INT},
                           restored_brightness=INT)),
    "light.set@1": ("light", shape(("enabled",), enabled={"type": "boolean"}),
                    shape(("brightness",), brightness=INT)),
}


class ReCameraAV:
    def __init__(self, config):
        target = config["target"]
        key = Path(config["identity_file"]).expanduser()
        if not re.fullmatch(r"[A-Za-z0-9_][\w.-]*@[A-Za-z0-9][A-Za-z0-9.-]*", target, re.ASCII) or not key.is_absolute():
            raise ValueError("reCamera 声光 SSH 配置无效")
        self.command = ["ssh", "-T", "-oBatchMode=yes", "-oIdentitiesOnly=yes", "-oStrictHostKeyChecking=yes",
                        "-oConnectTimeout=3", "-i", str(key), target]
        self.available = {}

    def probe(self):
        try:
            self.available = self.request("probe", {})
        except CapabilityError:
            self.available = {}

    def describe(self):
        return [{"id": cap, "mode": "sync", "timeout_ms": 14_000,
                 "available": self.available.get(op) is True, "input": input_schema, "output": output_schema}
                for cap, (op, input_schema, output_schema) in SPECS.items()]

    def request(self, operation, arguments):
        try:
            result = subprocess.run(self.command,
                                    input=json.dumps({"operation": operation, "arguments": arguments}).encode(),
                                    capture_output=True, timeout=14, check=True)
            value = json.loads(result.stdout)
        except subprocess.TimeoutExpired as error:
            raise CapabilityError("timeout", "reCamera 声光操作超时") from error
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise CapabilityError("offline", "reCamera 声光连接不可用") from error
        if not isinstance(value, dict) or not isinstance(value.get("output"), dict):
            code = value.get("error") if isinstance(value, dict) else None
            raise CapabilityError(code if code in ("busy", "invalid_input") else "upstream_error",
                                  "reCamera 板端声光操作失败")
        return value["output"]
