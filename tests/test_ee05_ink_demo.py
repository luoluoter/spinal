"""End-to-end checks for the optional Dart compiler example in the mobile job."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops

from examples import ee05_ink


@unittest.skipUnless(shutil.which("dart") and ee05_ink.PACKAGES.is_file(),
                     "Prepare the mobile compiler with flutter pub get")
class InkDemoTests(unittest.TestCase):
    def test_compile_sign_and_preflight(self):
        elf, preview = ee05_ink.compile_ink(ee05_ink.EXAMPLE)
        self.assertEqual(preview.size, (800, 480))
        self.assertEqual(preview.mode, "1")
        with Image.open(ee05_ink.EXAMPLE.with_suffix(".png")) as expected:
            self.assertIsNone(ImageChops.logical_xor(preview, expected).getbbox())
            # Same RGB565 pixel order as the independent ESP32-S3 probe.
            frame_hash = 2166136261
            for pixel in expected.convert("L").tobytes():
                frame_hash = ((frame_hash ^ (0xffff if pixel else 0)) * 16777619) & 0xffffffff
            self.assertEqual(frame_hash, 0x4c223b45)
        self.assertEqual(elf[16:20], b"\x03\x00\x5e\x00")  # ET_DYN, Xtensa
        with TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp, SPINAL_PROFILE_DIR=tmp):
            target = Path(tmp) / "example.elf"
            target.write_bytes(elf)
            check = ee05_ink.preflight(target)
            self.assertEqual(check["sha256"], sha256(elf).hexdigest())
            self.assertEqual((check["kind"], check["app"]), ("ee05", "today"))
            # The pilot and the RC can share a numeric version without being interchangeable.
            version = check["firmware"]
            other = version.partition("-")[0] if "-" in version else version + "-rc1"
            with self.assertRaisesRegex(ValueError, "固件"):
                ee05_ink.preflight(target, board_firmware=other)
            self.assertEqual(list(Path(tmp).iterdir()), [target])

    def test_custom_drawing_matches_compiler_coordinates(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "edge.ink"
            source.write_text("paper white\nrepeat 2 799 479 rect 0 0 1 1 black\n")
            _, image = ee05_ink.compile_ink(source)
            self.assertEqual(image.getpixel((0, 0)), 0)
            self.assertEqual(image.getpixel((799, 479)), 0)
            self.assertEqual(image.histogram()[0], 2)
            source.write_text("paper white\nrect 799 479 2 1 black\n")
            with self.assertRaisesRegex(RuntimeError, "800 × 480"):
                ee05_ink.compile_ink(source)
