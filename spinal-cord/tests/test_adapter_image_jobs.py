import importlib.util
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase


script = Path(__file__).resolve().parents[2] / "adapters/local-inference/image_jobs.py"
spec = importlib.util.spec_from_file_location("adapter_image_jobs", script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class AdapterImageJobTest(TestCase):
    def test_repeated_request_returns_same_job_after_restart(self):
        submissions = []
        job = {}

        def upstream(url, payload=None, timeout=2):
            if url.endswith("/prompt"):
                submissions.append(payload)
                job["id"] = payload["prompt_id"]
                return {"prompt_id": job["id"]}
            if "/history/" in url:
                return {job["id"]: {
                    "status": {"status_str": "success"},
                    "outputs": {"7": {"images": [{"filename": "x.png", "subfolder": "", "type": "output"}]}},
                }}
            raise AssertionError(url)

        def image(url, timeout):
            return BytesIO(b"\x89PNG\r\n\x1a\npicture")

        with TemporaryDirectory() as directory:
            path = Path(directory) / "jobs.sqlite"
            config = {"port": 8188, "model": "example.safetensors", "jobs_db": str(path)}
            payload = {"prompt": "red circle", "seed": 42}
            before = module.ImageJobs(config, upstream, image)
            self.assertIsNone(before.existing("once", payload))
            job_id = before.submit("once", payload)
            after = module.ImageJobs(config, upstream, image)
            self.assertEqual(after.existing("once", payload), job_id)
            self.assertEqual(after.status(job_id)["state"], "complete")
            self.assertIsNone(after.status("unrelated"))
            with self.assertRaises(ValueError):
                after.existing("once", {**payload, "seed": 99})
            self.assertEqual(len(submissions), 1)
