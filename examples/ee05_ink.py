"""Compile an EE05 drawing and check its signatures against a simulated board."""
import argparse
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "spinal-cord/runtime"))
from app_library import AppLibrary, publisher_fingerprint
from app_publish import personal_key, publish

PACKAGES = ROOT / "clients/mobile/.dart_tool/package_config.json"
EXAMPLE = ROOT / "examples/companion.ink"


def compile_ink(source):
    if not shutil.which("dart") or not PACKAGES.is_file():
        raise RuntimeError("Prepare Dart and the mobile packages first. See examples/ee05_ink.md")
    result = subprocess.run(
        ["dart", f"--packages={PACKAGES}", Path(__file__).with_suffix(".dart"), source],
        capture_output=True, text=True,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    compiled = json.loads(result.stdout)
    preview = Image.new("1", (800, 480))
    pen = ImageDraw.Draw(preview)
    for x, y, w, h, black in compiled["shapes"]:
        pen.rectangle((x, y, x + w - 1, y + h - 1), fill=0 if black else 255)
    return base64.b64decode(compiled["elf"], validate=True), preview


def preflight(elf, *, board_firmware=None):
    """Only the board inventory and ownership are simulated. Never call install."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        library = AppLibrary(root / "app-library")
        firmware = (ROOT / "port/xiao_s3_ee05/version.txt").read_text().strip()
        package = publish(SimpleNamespace(
            id="ink-demo", name="Ink demo", description="EE05 offline drawing",
            kind="ee05", app="today", release=1, elf=elf, key=personal_key(root / "profile"),
            firmware=firmware,
        ))
        library.import_bundle(package)
        details, _, _ = library.preflight(
            package["id"], "simulated-ee05", lambda _: "ee05",
            lambda _: dict(boot_id=1, generation=1, apps=[], inventory_complete=True,
                           run_state="idle", active_app=None, child_locked=False),
            lambda *_: firmware if board_firmware is None else board_firmware,
            lambda _: dict(owned=True, hardware_id="020000000001", publisher_epoch=1,
                           publisher_fingerprint=publisher_fingerprint(package["publisher"])),
        )
        return details["confirmation"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path, default=EXAMPLE)
    args = parser.parse_args()
    elf, preview = compile_ink(args.source)
    directory = Path(tempfile.mkdtemp(prefix="spinal-ink-"))
    target = directory / "drawing.elf"
    target.write_bytes(elf)
    preview.save(directory / "preview.png")
    check = preflight(target)
    print("Preview / 画稿预览:", directory / "preview.png")
    print("Xtensa ELF:", target, f"({len(elf)} bytes)")
    print("SHA-256:", check["sha256"])
    print("Signed and verified / 临时签名与验签通过:", check["kind"], check["firmware"], check["app"])
    print("Simulated board only. No device was contacted. / 模拟预检，未连接设备。")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
