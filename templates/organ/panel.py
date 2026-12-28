"""Minimal in-process organ. The host chooses the destination, never the caller."""
from PIL import Image, ImageDraw


class Panel:
    backend = "pillow"
    organ_id = "demo-panel"

    def __init__(self, destination):
        self.destination = destination

    def describe(self):
        return {"organ_id": self.organ_id, "name": "Virtual panel", "state": "ready",
                "capabilities": [{
                    "id": "panel.write", "available": True, "mode": "sync", "timeout_ms": 2000,
                    "input": {"type": "object", "additionalProperties": False, "required": ["text"],
                              "properties": {"text": {"type": "string", "pattern": "^[ -~]{1,24}$"}}},
                    "output": {"type": "object", "required": ["size"],
                               "properties": {"size": {"const": [320, 172]}}}
                }]}

    def run(self, arguments):
        frame = Image.new("RGB", (320, 172), "#081c21")
        draw = ImageDraw.Draw(frame)
        for x, y in [(50, 52), (160, 35), (270, 52)]:
            draw.line((160, 85, x, y), "#337875", width=2)
            draw.ellipse((x-6, y-6, x+6, y+6), fill="#99f4bf")
        draw.ellipse((149, 74, 171, 96), fill="#ffcc7c")
        draw.text((160, 129), arguments["text"], fill="white", anchor="mm", font_size=20)
        frame.save(self.destination)
        return {"size": list(frame.size)}
