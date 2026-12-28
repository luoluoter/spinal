"""Discover and invoke capabilities on explicitly trusted adapter endpoints."""
import json
import re
import time
from urllib.error import HTTPError, URLError

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from gateway_client import cloud_credentials, cloud_endpoint, request


DESCRIPTION_LIMIT = 65_536
RESULT_LIMIT = 2_650_000
ORGAN_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
DISABLED_CLOUD_FILE = "disabled-cloud-organs.json"
CLOUD_AUTHORIZATION_REQUIRED = "云端服务拒绝凭据，请重新授权器官"
JOB_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
CAPABILITY_ID = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+@[1-9][0-9]*")


class CapabilityError(ValueError):
    def __init__(self, code, message):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def read_json(response, limit=DESCRIPTION_LIMIT):
    data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("适配器响应过大")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("适配器响应必须为 JSON 对象")
    return value


def schema_nodes(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from schema_nodes(item)
    elif isinstance(value, list):
        for item in value:
            yield from schema_nodes(item)


def check_schema(schema):
    if not isinstance(schema, dict):
        raise ValueError("能力 schema 必须为 JSON 对象")
    if any({"$ref", "$dynamicRef"}.intersection(node) for node in schema_nodes(schema)):
        raise ValueError("v1 能力 schema 应自包含，不支持引用")
    Draft202012Validator.check_schema(schema)


def validate_disabled_cloud(disabled):
    if not isinstance(disabled, list) or any(not isinstance(item, str) or not ORGAN_ID.fullmatch(item)
                                             for item in disabled):
        raise ValueError("已停用器官配置无效")
    return set(disabled)


class CapabilityAdapters:
    def __init__(self, path, local=None, *, include_disabled=False):
        sources = json.loads(path.read_text()) if path.is_file() else {}
        if not isinstance(sources, dict):
            raise ValueError("adapter-sources.json 包含无效的地址或身份配置")
        self.sources = {}
        for organ_id, source in sources.items():
            if not ORGAN_ID.fullmatch(organ_id) or not isinstance(source, dict):
                raise ValueError("adapter-sources.json 包含无效的地址或身份配置")
            if "base_url" in source:
                if (not cloud_credentials(source)
                        or (source.get("cert") is not None and not isinstance(source["cert"], str))
                        or "forwarded_port" in source):
                    raise ValueError("云端适配器身份配置无效")
                host, port = cloud_endpoint(source["base_url"])
                self.sources[organ_id] = {**source, "host": host, "port": port}
            elif {"host", "port", "cert", "token"}.issubset(source):
                self.sources[organ_id] = source
            else:
                raise ValueError("adapter-sources.json 包含无效的地址或身份配置")
        self.local = local or {}
        self.disabled_path = path.with_name(DISABLED_CLOUD_FILE)
        try:
            disabled = json.loads(self.disabled_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            disabled = []
        self.disabled_cloud = validate_disabled_cloud(disabled)
        if not include_disabled:
            self.sources = {key: value for key, value in self.sources.items()
                            if key not in self.disabled_cloud or "base_url" not in value}
        self.descriptions = {}
        self.errors = {}

    def describe(self, organ_id, source=None):
        if source is None:
            source = self.sources[organ_id]
        with request(source, "v1/describe", timeout=3) as response:
            value = read_json(response)
        capabilities = value.get("capabilities")
        if (value.get("protocol") != "spinal.capabilities.v1" or not isinstance(capabilities, list)
                or not isinstance(value.get("name"), str) or not 1 <= len(value["name"]) <= 80
                or not 1 <= len(capabilities) <= 32):
            raise ValueError("适配器声明格式无效")
        seen = set()
        for item in capabilities:
            if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                    or not CAPABILITY_ID.fullmatch(item["id"]) or item["id"] in seen
                    or type(item.get("available")) is not bool
                    or type(item.get("timeout_ms")) is not int or not 1 <= item["timeout_ms"] <= 60_000):
                raise ValueError("适配器能力声明无效")
            check_schema(item.get("input"))
            check_schema(item.get("output"))
            if item.get("mode", "sync") not in ("sync", "job"):
                raise ValueError("适配器作业模式无效")
            if item.get("mode") == "job":
                check_schema(item.get("job_output"))
            seen.add(item["id"])
        return value

    def check_one(self, registry, organ_id):
        if organ_id in self.local:
            return
        with registry.lock:
            source = self.sources.get(organ_id)
            if source is None or self.errors.get(organ_id) == CLOUD_AUTHORIZATION_REQUIRED:
                return
        try:
            description = self.describe(organ_id, source)
            with registry.lock:
                if self.sources.get(organ_id) is source:
                    self.descriptions[organ_id] = description
                    if self.errors.get(organ_id) != CLOUD_AUTHORIZATION_REQUIRED:
                        self.errors.pop(organ_id, None)
            return
        except HTTPError as error:
            error.close()
            failure = (CLOUD_AUTHORIZATION_REQUIRED if "base_url" in source and error.code == 401
                       else "声明读取失败")
        except (OSError, ValueError, TypeError, SchemaError, RecursionError):
            failure = "声明读取失败"
        with registry.lock:
            if (self.sources.get(organ_id) is source
                    and self.errors.get(organ_id) != CLOUD_AUTHORIZATION_REQUIRED):
                self.errors[organ_id] = failure

    def check(self, registry):
        while not registry.stop.is_set():
            for organ_id in self.sources:
                if hasattr(registry, "power") and registry.power.blocked(organ_id):
                    continue
                self.check_one(registry, organ_id)
            registry.stop.wait(5)

    def device_local_attachment(self, key, source):
        description = self.descriptions.get(key, {})
        expected_id = source.get("device_hardware_id")
        if not (expected_id and key not in self.errors and
                description.get("hardware_id") == expected_id and
                description.get("deployment") == "device-local"):
            return {}
        return {"attachment": "parasitic", "hardware_id": expected_id,
                "adapter_version": description.get("adapter_version")}

    def list(self, organ_id=None):
        local = [adapter.describe() for key, adapter in self.local.items()
                 if organ_id is None or organ_id == key]
        return local + [
            {"organ_id": key, "name": self.descriptions.get(key, {}).get("name", key),
             "host": source["host"], **({"placement": "cloud"} if "base_url" in source else {}),
             **self.device_local_attachment(key, source),
             "hide_topology_node": source.get("hide_topology_node") is True,
             "adapter_reachable": key in self.descriptions and key not in self.errors,
             "state": "offline" if key in self.errors else
             "ready" if any(item["available"] for item in self.descriptions.get(key, {}).get("capabilities", []))
             else "offline" if key in self.descriptions else "pending",
             "capabilities": [
                 {**item, "available": item["available"] and key not in self.errors}
                 for item in self.descriptions.get(key, {}).get("capabilities", [])
             ]}
            for key, source in self.sources.items() if key not in self.local and (organ_id is None or key == organ_id)
        ]

    def resolve(self, organ_id, capability):
        """Check authority and live availability while holding the registry lock."""
        if organ_id in self.disabled_cloud:
            raise CapabilityError("offline", "这个云端器官已在本机停用。需要重新接入时，请先确认。")
        if self.errors.get(organ_id) == CLOUD_AUTHORIZATION_REQUIRED:
            raise CapabilityError("authorization_required", CLOUD_AUTHORIZATION_REQUIRED)
        matches = self.list(organ_id)
        if len(matches) != 1 or matches[0].get("organ_id") != organ_id or matches[0]["state"] != "ready":
            raise CapabilityError("offline", "适配器未就绪或身份不唯一")
        specs = [c for c in matches[0]["capabilities"] if c["id"] == capability]
        if len(specs) != 1:
            raise CapabilityError("invalid_input", "器官没有唯一声明该能力")
        if specs[0]["available"] is not True:
            raise CapabilityError("offline", "上游能力未就绪")
        return specs[0]

    def invoke(self, organ_id, spec, arguments, request_id):
        if not isinstance(arguments, dict) or not Draft202012Validator(spec["input"]).is_valid(arguments):
            raise CapabilityError("invalid_input", "参数与能力声明不符")
        adapter = self.local.get(organ_id)
        if adapter:
            started = time.monotonic()
            if hasattr(adapter, "run_capability"):
                output, model = adapter.run_capability(spec["id"], arguments)
            elif hasattr(adapter, "run_with_model"):
                output, model = adapter.run_with_model(arguments)
            else:
                output, model = adapter.run(arguments), adapter.backend
            result = {"request_id": request_id, "model": model, "output": output,
                      "elapsed_ms": round((time.monotonic() - started) * 1000)}
        else:
            result = self._invoke_remote(organ_id, spec, arguments, request_id)
        if (not isinstance(result, dict) or result.get("organ_id", organ_id) != organ_id
                or result.get("capability", spec["id"]) != spec["id"]
                or result.get("request_id") != request_id or not isinstance(result.get("model"), str)
                or "output" not in result or not Draft202012Validator(spec["output"]).is_valid(result["output"])):
            raise CapabilityError("upstream_error", "适配器返回结果与声明不符")
        return {**result, "organ_id": organ_id, "capability": spec["id"]}

    def _invoke_remote(self, organ_id, spec, arguments, request_id):
        payload = json.dumps({"request_id": request_id, "capability": spec["id"], "arguments": arguments}).encode()
        if len(payload) > RESULT_LIMIT:
            raise CapabilityError("invalid_input", "请求超出大小限制")
        source = self.sources.get(organ_id)
        if source is None:
            raise CapabilityError("offline", "适配器未就绪")
        try:
            with request(source, "v1/invoke", data=payload,
                         timeout=spec["timeout_ms"] / 1000 + 2, content_type="application/json") as response:
                result = read_json(response, RESULT_LIMIT)
        except HTTPError as error:
            if "base_url" in source and error.code == 401:
                error.close()
                raise CapabilityError("authorization_required", CLOUD_AUTHORIZATION_REQUIRED) from error
            try:
                with error:
                    failure = read_json(error)
            except (ValueError, OSError):
                failure = {}
            code = failure.get("code")
            if code not in ("busy", "offline", "timeout", "invalid_input", "upstream_error"):
                code = "upstream_error"
            raise CapabilityError(code, f"{organ_id} 调用失败") from error
        except TimeoutError as error:
            raise CapabilityError("timeout", f"{organ_id} 请求超时") from error
        except URLError as error:
            code = "timeout" if isinstance(error.reason, TimeoutError) else "offline"
            raise CapabilityError(code, f"{organ_id} 适配器未响应") from error
        except OSError as error:
            raise CapabilityError("offline", f"{organ_id} 适配器连接失败") from error
        except ValueError as error:
            raise CapabilityError("upstream_error", "适配器返回无效 JSON") from error
        return result

    def job(self, organ_id, job_id, capabilities):
        source = self.sources.get(organ_id)
        if source is None or organ_id in self.local:
            raise CapabilityError("invalid_input", "器官未声明异步作业")
        if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
            raise CapabilityError("invalid_input", "作业 ID 格式无效")
        try:
            with request(source, f"v1/jobs/{job_id}", timeout=8) as response:
                value = read_json(response, RESULT_LIMIT)
        except HTTPError as error:
            if error.code == 404:
                raise CapabilityError("invalid_input", "适配器没有此作业") from error
            raise CapabilityError("upstream_error", "适配器无法查询作业") from error
        except (OSError, ValueError) as error:
            raise CapabilityError("offline", "适配器未返回作业状态") from error
        spec = next((item for item in capabilities if item["id"] == value.get("capability")
                     and item.get("mode") == "job"), None)
        if (not spec or value.get("job_id") != job_id
                or value.get("state") not in ("submitted", "queued", "running", "complete", "failed", "unknown")
                or (value["state"] == "complete"
                    and not Draft202012Validator(spec["job_output"]).is_valid(value.get("output")))):
            raise CapabilityError("upstream_error", "适配器返回无效作业状态")
        return {**value, "organ_id": organ_id}
