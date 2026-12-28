"""Home AI backend for Watcher Eyes."""
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import os
from pathlib import Path
from urllib.parse import urlsplit
import json
import subprocess
from uuid import uuid4


class HomeAI:
    def __init__(self, key):
        config = os.environ.get("BODY_HOME_AI_URL_FILE")
        if not config:
            raise ValueError("Set BODY_HOME_AI_URL_FILE to a private API base URL file")
        self.base = urlsplit(Path(config).read_text().strip())
        if (self.base.scheme not in ("http", "https") or not self.base.hostname or self.base.username
                or self.base.query or self.base.fragment or not self.base.path.endswith("/")):
            raise ValueError("Invalid Home AI API base URL")
        self.key = key
        self.history = []

    def request(self, path, body, content_type="application/json"):
        if content_type == "application/json":
            body = json.dumps(body).encode()
        transport = HTTPSConnection if self.base.scheme == "https" else HTTPConnection
        connection = transport(self.base.hostname, self.base.port, timeout=45)
        try:
            connection.request("POST", self.base.path + path, body, {
                "Authorization": "Bearer " + self.key,
                "Content-Type": content_type,
            })
            response = connection.getresponse()
            if response.status != 200:
                raise OSError(f"{path} returned HTTP {response.status}")
            return response.read()
        except HTTPException as error:
            raise OSError(f"{path} returned an invalid HTTP response") from error
        finally:
            connection.close()

    def transcribe(self, wav):
        boundary = uuid4().hex
        fields = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\nwhisper-1\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="watcher.wav"\r\n'
            'Content-Type: audio/wav\r\n\r\n'
        )
        return json.loads(self.request(
            "audio/transcriptions", fields.encode() + wav + f"\r\n--{boundary}--\r\n".encode(),
            f"multipart/form-data; boundary={boundary}",
        ))["text"].strip()

    def chat(self, text):
        turn = {"role": "user", "content": text[:1000]}
        response = json.loads(self.request("chat/completions", {
            "model": "qwen3.5-2b",
            "max_tokens": 200,
            "messages": [
                {"role": "system", "content": "用用户的语言简短回答，最多两句话，适合直接朗读。"},
                *self.history, turn,
            ],
        }))
        answer = (response["choices"][0]["message"]["content"] or "").strip()
        if not answer:
            raise ValueError("Empty AI reply")
        self.history = [*self.history, turn, {"role": "assistant", "content": answer}][-8:]
        return answer

    def synthesize(self, text):
        wav = self.request("audio/speech", {
            "model": "kokoro", "input": text, "response_format": "wav",
        })
        pcm = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "wav", "-i", "pipe:0",
             "-f", "s16le", "-ar", "16000", "-ac", "1", "pipe:1"],
            input=wav, capture_output=True, check=True, timeout=15,
        ).stdout
        if len(pcm) < 32:
            raise ValueError("Empty or too short AI audio")
        return pcm
