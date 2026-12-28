"""Mac Camera app state backed by the registered Spinal Cord organs."""
import json
import os
from pathlib import Path
from threading import Lock
from tempfile import NamedTemporaryFile
from uuid import uuid4

from camera import describe_jpeg


class CameraApp:
    def __init__(self, state_file, discover, capture, photos=None):
        self.state_file = state_file
        self.discover = discover
        self.capture = capture
        self.photos = photos or Path.home() / "Pictures" / "Body Camera"
        self.lock = Lock()
        self.binding = (json.loads(state_file.read_text()).get("organ_id")
                        if state_file.is_file() else None)

    def state(self):
        with self.lock:
            bound = self.binding
        return {"organ_id": bound, "candidates": self.discover()}

    def _bind(self, organ_id):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile("w", dir=self.state_file.parent, delete=False) as pending:
            json.dump({"organ_id": organ_id}, pending)
        try:
            os.replace(pending.name, self.state_file)
        finally:
            Path(pending.name).unlink(missing_ok=True)
        self.binding = organ_id

    def pair(self, organ_id):
        if not any(row["organ_id"] == organ_id and row["available"]
                   for row in self.discover()):
            raise ValueError("请选择可用的镜头器官")
        with self.lock:
            describe_jpeg(self.capture(organ_id))
            self._bind(organ_id)
        return self.state()

    def unpair(self):
        with self.lock:
            self._bind(None)
        return self.state()

    def frame(self, save=False):
        with self.lock:
            if not self.binding:
                raise ValueError("请先添加镜头")
            image, dimensions = describe_jpeg(self.capture(self.binding))
            if not save:
                return image
            self.photos.mkdir(parents=True, exist_ok=True)
            name = f"BODY-{uuid4().hex[:12]}.jpg"
            with NamedTemporaryFile(dir=self.photos, delete=False) as pending:
                pending.write(image)
            try:
                os.replace(pending.name, self.photos / name)
            finally:
                Path(pending.name).unlink(missing_ok=True)
            return {"saved": name, "path": str(self.photos / name),
                    "width": dimensions[0], "height": dimensions[1]}
