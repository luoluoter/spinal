"""Submit one approved ComfyUI workflow and track its native job ID."""
import base64
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import time
from urllib.parse import urlencode
from uuid import uuid4


class ImageJobs:
    id = "image.generate@1"
    timeout = 8
    mode = "job"
    input = {
        "type": "object", "additionalProperties": False, "required": ["prompt", "seed"],
        "properties": {"prompt": {"type": "string", "minLength": 1, "maxLength": 1000},
                       "seed": {"type": "integer", "minimum": 0, "maximum": 4_294_967_295}},
    }
    output = {
        "type": "object", "additionalProperties": False, "required": ["job_id"],
        "properties": {"job_id": {"type": "string", "pattern": "^[0-9a-f-]{36}$"}},
    }
    job_output = {
        "type": "object", "additionalProperties": False, "required": ["mime_type", "image_base64"],
        "properties": {"mime_type": {"const": "image/png"},
                       "image_base64": {"type": "string", "minLength": 1, "maxLength": 2_400_000}},
    }

    def __init__(self, config, json_request, get_image):
        self.url = f"http://127.0.0.1:{int(config['port'])}"
        self.model = config["model"]
        self.json_request = json_request
        self.get_image = get_image
        self.path = Path(config["jobs_db"])
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        self.path.chmod(0o600)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                request_id TEXT PRIMARY KEY, args_hash TEXT NOT NULL, job_id TEXT UNIQUE NOT NULL,
                created REAL NOT NULL)""")

    def ready(self):
        with self.get_image(self.url + "/system_stats", timeout=1):
            pass
        # This endpoint is an array in ComfyUI.
        return self.model in self.json_request(self.url + "/models/checkpoints")

    def queue(self):
        return self.json_request(self.url + "/queue")

    def existing(self, request_id, arguments):
        args_hash = sha256(json.dumps(arguments, sort_keys=True).encode()).hexdigest()
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT args_hash, job_id FROM jobs WHERE request_id=?", (request_id,)).fetchone()
        if row is not None and row[0] != args_hash:
            raise ValueError("request ID already used with different input")
        return row[1] if row else None

    def submit(self, request_id, arguments):
        args_hash = sha256(json.dumps(arguments, sort_keys=True).encode()).hexdigest()
        job_id = str(uuid4())
        # On an uncertain upstream response, keep the ID. Never resubmit blindly.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO jobs VALUES (?, ?, ?, ?)", (request_id, args_hash, job_id, time.time()))
        reply = self.json_request(self.url + "/prompt", {
            "prompt_id": job_id, "prompt": workflow(self.model, arguments["prompt"], arguments["seed"]),
        }, timeout=self.timeout)
        if reply.get("prompt_id") != job_id:
            raise ValueError("ComfyUI did not confirm the submitted job ID")
        return job_id

    def status(self, job_id):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT created FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            return None
        job = {"job_id": job_id, "capability": self.id, "model": self.model}
        result = self.json_request(self.url + "/history/" + job_id).get(job_id)
        if result:
            if result["status"]["status_str"] != "success":
                return {**job, "state": "failed"}
            image = result["outputs"]["7"]["images"][0]
            query = urlencode({key: image[key] for key in ("filename", "subfolder", "type")})
            with self.get_image(self.url + "/view?" + query, timeout=3) as response:
                png = response.read(1_800_001)
            if len(png) > 1_800_000 or not png.startswith(b"\x89PNG\r\n\x1a\n"):
                return {**job, "state": "failed"}
            return {**job, "state": "complete", "output": {
                "mime_type": "image/png", "image_base64": base64.b64encode(png).decode("ascii"),
            }}
        queue = self.queue()
        for field, state in (("queue_running", "running"), ("queue_pending", "queued")):
            if any(item[1] == job_id for item in queue[field]):
                return {**job, "state": state}
        return {**job, "state": "submitted" if time.time() - row[0] < 10 else "unknown"}


def workflow(model, prompt, seed):
    """Fixed, locally reviewed SDXL text-to-image graph."""
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": model}},
        "2": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 1}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": "watermark, text, blurry"}},
        "5": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["3", 0], "negative": ["4", 0], "latent_image": ["2", 0],
            "seed": seed, "steps": 12, "cfg": 6, "sampler_name": "dpmpp_2m", "scheduler": "karras", "denoise": 1.0,
        }},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "spinal-body"}},
    }
