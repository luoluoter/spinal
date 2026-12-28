from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase

from runtime_release import INSTALLED_RELEASE, RECEIPT_ARCHIVE, REQUIRED
from runtime_release import check_update, extract_verified_candidate, package_commit, publish, read_file, review_commit, stage


class RuntimeReleaseTest(TestCase):
    def test_package_uses_committed_runtime_files_and_excludes_private_configuration(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            git = ["git", "-C", str(repo)]
            subprocess.run([*git, "init", "-q"], check=True)
            app_assets = ("spinal-cord/backup.command", "spinal-cord/restore.command", "spinal-cord/HIPPOCAMPUS.md",
                          "spinal-cord/runtime/profile_vault.sh", "spinal-cord/runtime/hippocampus.mjs", "spinal-cord/runtime/profile_vault.py",
                          "apps/projects.json", "AGENTS.md", "START.html", "THIRD_PARTY_NOTICES.md", "spinal-cord/install.py",
                          "apps/ear/ear.py", "apps/price-tag/workflow.json", "adapters/macos/Recorder.swift",
                          "adapters/macos/transcribe.py", "adapters/macos/AppleTranscriber.swift",
                          "ganglions/lan/spinal-ganglion.service", "adapters/recamera/av_worker.py")
            private_files = ("spinal-cord/runtime/roles.json", "result.json", "apps/ear/ear_guard.sh")
            for name in (*REQUIRED, *app_assets, *private_files):
                file = repo / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text('{"price-tag": "Price tag", "ear": "Ear"}' if name == "apps/projects.json" else "committed")
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                            "commit", "-qm", "fixture"], check=True)
            (repo / REQUIRED[0]).write_text("unreviewed")
            (repo / "spinal-cord/runtime/secret.py").write_text("untracked")
            key, public = root / "publisher.pem", root / "publisher-public.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt",
                            "ec_paramgen_curve:P-256", "-out", str(key)], check=True, capture_output=True)
            subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(public)],
                           check=True, capture_output=True)
            release, staged = root / "release", root / "staged"
            review = review_commit(repo, "HEAD")
            self.assertEqual(review["files"], sorted((*REQUIRED, *app_assets)))
            report = package_commit(repo, review["commit"], "1.2.3", release, key)
            self.assertEqual(report["commit"], review["commit"])
            self.assertEqual(report["files"], len(review["files"]))
            stage("1.2.3", lambda name, limit: read_file(release / name, limit), public, staged)
            self.assertEqual((staged / REQUIRED[0]).read_text(), "committed")
            for name in app_assets:
                self.assertEqual((staged / name).read_bytes(), (repo / name).read_bytes())
            for name in private_files:
                self.assertFalse((staged / name).exists(), name)
            self.assertFalse((staged / "spinal-cord/runtime/secret.py").exists())
            receipt = staged / INSTALLED_RELEASE
            digest = sha256((receipt / RECEIPT_ARCHIVE).read_bytes()).hexdigest()
            (staged / REQUIRED[0]).write_text("local edit after staging")
            pristine = root / "preflight"
            extract_verified_candidate(receipt, public, "1.2.3", digest, pristine)
            self.assertEqual((pristine / REQUIRED[0]).read_text(), "committed")
            (receipt / RECEIPT_ARCHIVE).write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "signed digest"):
                extract_verified_candidate(receipt, public, "1.2.3", digest, root / "rejected")

    def test_signed_runtime_staging_rejects_modified_and_unsafe_artifacts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            key, public = root / "publisher.pem", root / "publisher-public.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                            "-out", str(key)], check=True, capture_output=True)
            subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(public)],
                           check=True, capture_output=True)

            def package(name, extra=None, version="1.2.3"):
                source = root / f"{name}.tar.gz"
                with tarfile.open(source, "w:gz") as archive:
                    for filename in (*REQUIRED, *((extra,) if extra else ())):
                        data = b"fixture"
                        member = tarfile.TarInfo(filename)
                        member.size = len(data)
                        archive.addfile(member, BytesIO(data))
                output = root / name
                publish(version, source, output, key)
                return output

            release = package("release")
            reads = []

            def read(name, limit):
                reads.append(name)
                return read_file(release / name, limit)

            with self.assertRaisesRegex(ValueError, "requested version"):
                stage("1.2.4", read, public, root / "wrong-version")
            self.assertEqual(reads, ["runtime.json", "runtime.sig"])
            manifest = (release / "runtime.json").read_bytes()
            (release / "runtime.json").write_bytes(manifest + b" ")
            reads.clear()
            with self.assertRaisesRegex(ValueError, "signature"):
                stage("1.2.3", read, public, root / "unsigned")
            self.assertEqual(reads, ["runtime.json", "runtime.sig"])
            (release / "runtime.json").write_bytes(manifest)

            output = root / "runtime"
            reads.clear()
            with self.assertRaisesRegex(ValueError, "changed after update check"):
                stage("1.2.3", read, public, output, "0" * 64)
            self.assertEqual(reads, ["runtime.json", "runtime.sig"])
            self.assertFalse(output.exists())
            self.assertEqual(stage("1.2.3", read, public, output)["version"], "1.2.3")
            self.assertEqual((output / REQUIRED[0]).read_bytes(), b"fixture")
            reads.clear()
            self.assertEqual(check_update(output, read, public)["status"], "up_to_date")
            self.assertEqual(reads, ["runtime.json", "runtime.sig"])
            self.assertEqual(check_update(root, read, public)["status"], "version_unknown")
            for name, version, expected in (
                ("newer", "1.3.0", "update_available"), ("older", "1.2.2", "older_release"),
                ("preview", "1.3.0-rc.1", "review_release"),
            ):
                candidate = package(name, version=version)
                def metadata_only(filename, limit):
                    self.assertIn(filename, ("runtime.json", "runtime.sig"))
                    return read_file(candidate / filename, limit)
                self.assertEqual(check_update(output, metadata_only, public)["status"], expected)
            with self.assertRaises(FileExistsError):
                stage("1.2.3", read, public, output)
            archive = release / "release.tar.gz"
            content = archive.read_bytes()
            archive.write_bytes(content[:-1] + bytes((content[-1] ^ 1,)))
            with self.assertRaisesRegex(ValueError, "digest"):
                stage("1.2.3", read, public, root / "modified")
            self.assertFalse((root / "modified").exists())

            release = package("unsafe", "../outside")
            with self.assertRaisesRegex(ValueError, "unsupported entries"):
                stage("1.2.3", read, public, root / "unsafe-target")
            self.assertFalse((root / "outside").exists())
            self.assertFalse((root / "unsafe-target").exists())
