"""Expose selected local inference providers using the Spinal Cord v1 contract."""
import argparse
import base64
import binascii
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import re
import ssl
from threading import Lock
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4
import wave

from jsonschema import Draft202012Validator

from image_jobs import ImageJobs


LIMIT = 2_650_000
AUDIO_LIMIT = 1_000_000
IMAGE_LIMIT = 1_800_000
JOB_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
REQUEST_ID = re.compile(r"[a-zA-Z0-9_-]{1,64}")
LOCAL = build_opener(ProxyHandler({}))


class InvocationError(Exception):
    def __init__(self, code, status):
        super().__init__(code)
        self.status = status


def shape(properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def text(limit):
    return {"type": "string", "minLength": 1, "maxLength": limit}


def json_request(url, payload=None, timeout=2, headers=None):
    if isinstance(payload, dict):
        payload = json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"}
    with LOCAL.open(Request(url, data=payload, headers=headers or {}), timeout=timeout) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("upstream response too large")
    return json.loads(data)


def binary(encoded, max_bytes):
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise InvocationError("invalid_input", 400) from error
    if not 1 <= len(data) <= max_bytes:
        raise InvocationError("invalid_input", 400)
    return data


class Speech:
    id = "speech.transcribe@1"
    timeout = 55
    input = shape({"wav_base64": text(AUDIO_LIMIT * 4 // 3 + 4)})
    output = shape({"text": {"type": "string"}})

    def __init__(self, config):
        self.url = f"http://127.0.0.1:{int(config['port'])}"
        self.model = config["model"]

    def ready(self):
        with LOCAL.open(self.url + "/health", timeout=1) as response:
            return response.status == 200

    def invoke(self, arguments):
        wav = binary(arguments["wav_base64"], AUDIO_LIMIT)
        try:
            with wave.open(BytesIO(wav)) as audio:
                if not 1 <= audio.getframerate() or audio.getnframes() / audio.getframerate() > 30:
                    raise InvocationError("invalid_input", 400)
                if not audio.readframes(audio.getnframes()):
                    raise InvocationError("invalid_input", 400)
        except (wave.Error, EOFError) as error:
            raise InvocationError("invalid_input", 400) from error
        boundary = uuid4().hex
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n"
                f"{self.model}\r\n--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="clip.wav"\r\n'
                "Content-Type: audio/wav\r\n\r\n").encode()
        body += wav + f"\r\n--{boundary}--\r\n".encode()
        data = json_request(self.url + "/v1/audio/transcriptions", body, self.timeout,
                            {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        return {"text": data["text"]}


class Vision:
    id = "vision.describe@1"
    timeout = 55
    input = shape({"image_base64": text(IMAGE_LIMIT * 4 // 3 + 4), "prompt": text(1000)})
    output = shape({"text": text(16_000)})

    def __init__(self, config):
        self.url = f"http://127.0.0.1:{int(config['port'])}"
        self.model = config["model"]

    def ready(self):
        return any(item["name"] == self.model for item in json_request(self.url + "/api/tags")["models"])

    def invoke(self, arguments):
        image = binary(arguments["image_base64"], IMAGE_LIMIT)
        if not image.startswith((b"\xff\xd8", b"\x89PNG\r\n\x1a\n")):
            raise InvocationError("invalid_input", 400)
        data = json_request(self.url + "/api/chat", {
            "model": self.model, "stream": False, "keep_alive": "30s",
            "options": {"num_predict": 160, "temperature": 0},
            "messages": [{"role": "user", "content": arguments["prompt"],
                          "images": [arguments["image_base64"]]}],
        }, timeout=self.timeout)
        return {"text": data["message"]["content"]}


def available(provider):
    try:
        return provider.ready()
    except (OSError, ValueError, KeyError, TypeError):
        return False


class Handler(BaseHTTPRequestHandler):
    def authorized(self):
        if compare_digest(self.headers.get("Authorization", "").encode(),
                          self.server.authorization):
            return True
        self.reply(401, {"code": "unauthorized"})
        return False

    def reply(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.authorized():
            return
        if self.path.startswith("/v1/jobs/"):
            job_id = self.path.removeprefix("/v1/jobs/")
            if not JOB_ID.fullmatch(job_id) or self.server.images is None:
                self.reply(404, {"code": "not_found"})
                return
            try:
                result = self.server.images.status(job_id)
            except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
                self.reply(502, {"code": "upstream_error"})
                return
            self.reply(200 if result is not None else 404, result or {"code": "not_found"})
            return
        if self.path != "/v1/describe":
            self.reply(404, {"code": "not_found"})
            return
        capabilities = []
        for provider in self.server.providers.values():
            item = {"id": provider.id, "input": provider.input, "output": provider.output,
                    "model": provider.model, "available": available(provider),
                    "mode": getattr(provider, "mode", "sync"), "timeout_ms": provider.timeout * 1000}
            if isinstance(provider, ImageJobs):
                item["job_output"] = provider.job_output
            capabilities.append(item)
        self.reply(200, {"protocol": "spinal.capabilities.v1", "name": self.server.name,
                         "capabilities": capabilities})

    def do_POST(self):
        if not self.authorized():
            return
        if self.path != "/v1/invoke":
            self.reply(404, {"code": "not_found"})
            return
        try:
            result = self.invoke()
        except InvocationError as error:
            self.reply(error.status, {"code": str(error)})
        except TimeoutError:
            self.reply(504, {"code": "timeout"})
        except URLError as error:
            self.reply(504 if isinstance(error.reason, TimeoutError) else 502,
                       {"code": "timeout" if isinstance(error.reason, TimeoutError) else "upstream_error"})
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
            self.reply(502, {"code": "upstream_error"})
        else:
            self.reply(200, result)

    def invoke(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 1 <= size <= LIMIT:
                raise InvocationError("invalid_input", 400)
            value = json.loads(self.rfile.read(size))
            request_id = value["request_id"]
            provider = self.server.providers.get(value["capability"])
            arguments = value["arguments"]
            if not REQUEST_ID.fullmatch(request_id) or not provider or not Draft202012Validator(
                    provider.input).is_valid(arguments):
                raise InvocationError("invalid_input", 400)
        except (ValueError, KeyError, TypeError) as error:
            raise InvocationError("invalid_input", 400) from error
        if not self.server.gpu.acquire(blocking=False):
            raise InvocationError("busy", 409)
        try:
            started = time.monotonic()
            if isinstance(provider, ImageJobs):
                try:
                    existing = provider.existing(request_id, arguments)
                except ValueError as error:
                    raise InvocationError("invalid_input", 400) from error
            else:
                existing = None
            if existing:
                result = {"job_id": existing}
            else:
                if self.server.images is not None:
                    try:
                        queue = self.server.images.queue()
                    except (OSError, ValueError):
                        if isinstance(provider, ImageJobs):
                            raise
                        queue = {"queue_running": [], "queue_pending": []}
                    if queue["queue_running"] or queue["queue_pending"]:
                        raise InvocationError("busy", 409)
                result = ({"job_id": provider.submit(request_id, arguments)}
                          if isinstance(provider, ImageJobs) else provider.invoke(arguments))
            if not Draft202012Validator(provider.output).is_valid(result):
                raise InvocationError("upstream_error", 502)
            return {"request_id": request_id, "model": provider.model,
                    "elapsed_ms": round((time.monotonic() - started) * 1000), "output": result}
        finally:
            self.server.gpu.release()


class AdapterServer(ThreadingHTTPServer):
    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(5)
        try:
            return self.tls.wrap_socket(sock, server_side=True), address
        except OSError:
            sock.close()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    providers = [provider(config[key]) for key, provider in (("stt", Speech), ("vlm", Vision)) if key in config]
    image_config = config.get("image")
    images = ImageJobs(image_config, json_request, LOCAL.open) if image_config else None
    if images:
        providers.append(images)
    if not providers:
        parser.error("至少配置一种本机推理服务")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(config["cert"], config["key"])
    with AdapterServer((config["host"], config["port"]), Handler) as server:
        server.tls = tls
        server.name = config["name"]
        server.authorization = f"Bearer {config['token']}".encode()
        server.providers = {provider.id: provider for provider in providers}
        server.images = images
        server.gpu = Lock()
        server.serve_forever()


if __name__ == "__main__":
    main()
