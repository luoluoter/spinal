"""Compatibility entry point for publishing a Watcher cloud OTA update."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "esp32"))
from publish_cloud_ota import main

if __name__ == "__main__":
    main("sensecap-watcher")
