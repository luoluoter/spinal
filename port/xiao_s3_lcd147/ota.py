"""Compatibility entry point for the shared device upgrade tool."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().parents[1] / "esp32" / "ota_transport.py"),
                   run_name="__main__")
