import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import bootstrap


def esp32s3_image(project=None):
    image = bytearray(112)
    image[0] = 0xe9
    image[12] = 9
    if project:
        image[32:36] = b"\x32\x54\xcd\xab"
        image[80:80 + len(project)] = project
    return bytes(image)


def partition_table(factory_offset):
    table = b"".join([
        bootstrap.PARTITION.pack(0x50aa, 1, 2, 0x9000, 0x6000, b"nvs", 0),
        bootstrap.PARTITION.pack(0x50aa, 1, 0, 0xf000, 0x2000, b"otadata", 0),
        bootstrap.PARTITION.pack(0x50aa, 0, 0, factory_offset, 0x100000, b"factory", 0),
    ])
    return (table + b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(table).digest()).ljust(0xc00, b"\xff")


class BootstrapTest(unittest.TestCase):
    def test_writer_rejects_a_changed_manifest_before_accessing_board(self):
        with patch.object(bootstrap, "load_package", return_value=({"board": "ee05"}, {})), \
                patch.object(bootstrap, "install_blank") as install:
            with self.assertRaisesRegex(ValueError, "changed after confirmation"):
                bootstrap.flash_package("ee05", Path("package"), Path("key.pem"), Path("/dev/null"),
                                        confirm=lambda: True, expected_manifest_sha256="0" * 64)
            install.assert_not_called()

    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.images = {
            "bootloader": esp32s3_image(),
            "partition-table": partition_table(0x20000),
            "otadata": b"\xff" * 8192,
            "app": esp32s3_image(b"body_xiao_s3_ee05"),
        }
        self.build = self.root / "flasher_args.json"
        self.release = self.root / "release"
        self.key = self.root / "private.pem"
        self.public = self.root / "public.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt",
                        "ec_paramgen_curve:P-256", "-out", str(self.key)], check=True)
        subprocess.run(["openssl", "pkey", "-in", str(self.key),
                        "-pubout", "-out", str(self.public)], check=True)

    def save_build(self):
        build = {
            "extra_esptool_args": {"chip": "esp32s3"},
            "flash_settings": {"flash_mode": "dio", "flash_size": "16MB", "flash_freq": "80m"},
            "flash_files": {},
        }
        for role, offset in bootstrap.OFFSETS.items():
            filename = "body_xiao_s3_ee05.bin" if role == "app" else f"{role}.bin"
            (self.root / filename).write_bytes(self.images[role])
            build[role] = {"offset": hex(offset), "file": filename, "encrypted": "false"}
            build["flash_files"][hex(offset)] = filename
        self.build.write_text(json.dumps(build))

    def test_signed_plan_binds_board_and_image_contents(self):
        self.save_build()
        bootstrap.publish("ee05", self.build, self.release, self.key)
        self.assertEqual(bootstrap.plan("ee05", self.release, self.public),
                         bootstrap.describe("ee05", self.images))
        with self.assertRaisesRegex(ValueError, "different board"):
            bootstrap.plan("lcd147", self.release, self.public)
        (self.release / "app.bin").write_bytes(esp32s3_image(b"body_xiao_s3_lcd147"))
        with self.assertRaisesRegex(ValueError, "manifest and images disagree"):
            bootstrap.plan("ee05", self.release, self.public)

    def test_renamed_application_for_other_board_is_rejected(self):
        self.images["app"] = esp32s3_image(b"body_xiao_s3_lcd147")
        self.save_build()
        with self.assertRaisesRegex(ValueError, "Embedded application project"):
            bootstrap.publish("ee05", self.build, self.release, self.key)
        self.assertFalse(self.release.exists())

    def test_stage_authenticates_metadata_before_reading_any_images(self):
        self.save_build()
        bootstrap.publish("ee05", self.build, self.release, self.key)
        destination = self.root / "download"
        calls = []

        def read(name, limit):
            calls.append(name)
            return bootstrap.read_limited(self.release / name, limit)

        with self.assertRaisesRegex(ValueError, "different board"):
            bootstrap.stage("lcd147", read, destination, self.public)
        self.assertEqual(calls, ["manifest.json", "manifest.sig"])
        self.assertFalse(destination.exists())

        expected = bootstrap.stage("ee05", read, destination, self.public)
        self.assertEqual(bootstrap.plan("ee05", destination, self.public), expected)
        with self.assertRaises(FileExistsError):
            bootstrap.stage("ee05", read, destination, self.public)
        self.assertEqual(bootstrap.plan("ee05", destination, self.public), expected)

    def test_checksummed_partition_table_cannot_overlap_user_settings(self):
        self.images["partition-table"] = partition_table(0x9000)
        self.save_build()
        with self.assertRaisesRegex(ValueError, "overlapping flash partition"):
            bootstrap.publish("ee05", self.build, self.release, self.key)
        self.assertFalse(self.release.exists())

    def test_write_requires_full_blank_read_and_confirmation(self):
        api = MagicMock()
        device = api.detect_chip.return_value.__enter__.return_value
        device.CHIP_NAME = "ESP32-S3"
        device.secure_download_mode = False
        device.get_secure_boot_enabled.return_value = False
        device.get_flash_encryption_enabled.return_value = False
        api.detect_flash_size.return_value = "16MB"
        confirm = MagicMock(return_value=True)
        port = Path("/dev/fixture")
        for tail in (b"", b"\0"):
            with self.subTest(tail=tail):
                api.read_flash.return_value = b"\xff" * ((16 << 20) - 1) + tail
                with self.assertRaisesRegex(ValueError, "not fully blank"):
                    bootstrap.install_blank(api, "ee05", port, self.images, confirm)
        confirm.assert_not_called()
        api.write_flash.assert_not_called()

        api.read_flash.return_value = b"\xff" * (16 << 20)
        confirm.return_value = False
        with self.assertRaisesRegex(ValueError, "cancelled"):
            bootstrap.install_blank(api, "ee05", port, self.images, confirm)
        api.write_flash.assert_not_called()

        confirm.return_value = True
        bootstrap.install_blank(api, "ee05", port, self.images, confirm)
        flash = api.run_stub.return_value
        regions = sorted((offset, self.images[role]) for role, offset in bootstrap.OFFSETS.items())
        api.read_flash.assert_called_with(flash, 0, 16 << 20)
        api.write_flash.assert_called_once_with(flash, regions)
        api.verify_flash.assert_called_once_with(flash, regions)
