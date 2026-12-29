"""Release provenance, channel isolation and package identity, without credentials or devices."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from tools import release
import app_update_manifest as android


class PublicReleaseTest(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.apk = self.folder / release.APK
        self.apk.write_bytes(b"preview")
        self.site = "https://example.org/docs/"
        self.url = self.site + "downloads/Spinal-64.apk"

    def test_only_matching_main_builds(self):
        run = dict(path=".github/workflows/clients.yml", head_sha="revision",
                   conclusion="success", head_branch="main", event="workflow_dispatch")
        release.verify_run(run, "clients.yml", "revision")
        for change in (dict(head_sha="other"), dict(event="pull_request"), dict(head_branch="other"),
                       dict(path="another.yml"), dict(conclusion="cancelled")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                release.verify_run({**run, **change}, "clients.yml", "revision")

    def test_downloaded_artifact_must_match_receipt_and_contain_one_named_asset(self):
        archive = self.folder / "artifact.zip"
        dest = self.folder / "download"
        with ZipFile(archive, "w") as bundle:
            bundle.writestr("Spinal.dmg", b"app")
        digest = "sha256:" + release.sha256(archive)
        with self.assertRaises(ValueError):
            release.extract_artifact(archive, "sha256:incorrect", "Spinal.dmg", dest)
        with self.assertRaises(ValueError):
            release.extract_artifact(archive, digest, "Spinal.apk", dest)
        release.extract_artifact(archive, digest, "Spinal.dmg", dest)
        self.assertEqual(dest.read_bytes(), b"app")
        with ZipFile(archive, "a") as bundle:
            bundle.writestr("../unexpected", b"file")
        with self.assertRaises(ValueError):
            release.extract_artifact(archive, "sha256:" + release.sha256(archive), "Spinal.dmg", dest)

    def test_interrupted_archive_restarts_without_partial_bytes(self):
        archive = self.folder / "bundle.zip"

        def transfer(cmd, *, check, stdout):
            if stdout.tell() != 0:
                self.fail("transfer did not restart")
            if download.call_count == 1:
                stdout.write(b"interrupted transfer")
                raise subprocess.CalledProcessError(1, cmd)
            stdout.write(b"complete")

        with patch("subprocess.run", side_effect=transfer) as download:
            release.fetch_archive("example/spinal", {"id": 123}, archive)
        self.assertEqual(archive.read_bytes(), b"complete")

    def test_first_and_later_previews_use_the_same_signature_checks(self):
        current = release.PREVIEW_ID, "64", "0.3.14"
        old = release.PREVIEW_ID, "63", "0.3.13"
        with patch.object(android, "package", return_value=current) as info, \
                patch.object(android, "certificates", return_value={"preview"}) as cert:
            initial, previous = android.release_info(None, self.apk, self.url, None)
            self.assertEqual(initial["versionCode"], 64)
            self.assertIsNone(previous)
            info.side_effect = [current, old]
            self.assertEqual(android.release_info(None, self.apk, self.url, self.apk), (initial, "63"))
            for baseline in (current, (old[0], "65", "0.3.15"), ("pilot", *old[1:])):
                info.side_effect = [current, baseline]
                with self.assertRaises(ValueError):
                    android.release_info(None, self.apk, self.url, self.apk)
            info.side_effect = [current, old]
            cert.side_effect = [{"preview"}, {"pilot"}]
            with self.assertRaises(ValueError):
                android.release_info(None, self.apk, self.url, self.apk)
            info.side_effect = None
            cert.side_effect = None
            cert.return_value = set()
            with self.assertRaises(ValueError):
                android.release_info(None, self.apk, self.url, None)

    def test_pages_uses_versioned_same_origin_bytes_only(self):
        (self.folder / release.VIDEO).write_bytes(b"tour")
        manifest = self.folder / "android.json"
        sums = self.folder / "SHA256SUMS"
        target = self.folder / "downloads"

        def write(app=release.PREVIEW_ID, url=self.url):
            manifest.write_text(json.dumps({"versionCode": 64, "applicationId": app, "apk": url,
                                            "size": self.apk.stat().st_size, "sha256": release.sha256(self.apk)}))
            sums.write_text(release.checksums(self.folder, (release.APK, release.VIDEO, "android.json")))

        for config in (dict(app="pilot"), dict(url="https://other.invalid/Spinal-64.apk")):
            write(**config)
            with self.assertRaises(ValueError):
                release.stage_pages(self.folder, self.site, target)
        write()
        self.apk.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            release.stage_pages(self.folder, self.site, target)
        self.assertFalse(target.exists())
        self.apk.write_bytes(b"preview")
        release.stage_pages(self.folder, self.site, target)
        self.assertEqual({f.name for f in target.iterdir()}, {"Spinal-64.apk", release.VIDEO, "android.json"})
        self.assertEqual((target / "Spinal-64.apk").read_bytes(), self.apk.read_bytes())
        for url in ("http://example.org", "https://user@example.org", "https://example.org/#name"):
            with self.assertRaises(ValueError):
                release.channel(url)
