from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import hashlib
import io
import json
import struct
import ssl
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import subprocess
import sys

import upgrade
from release_catalog import FORMAT, sign_catalog


class UpgradeEntryTest(TestCase):
    layout = (0x300000, 0x320000, 0x620000, 0x320000)
    identity = "02005e005311"

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        directory = Path(folder.name)
        self.config = directory / "firmware.json"
        self.image = bytearray(208)
        self.image[0] = 0xE9
        self.image[32:36] = b"\x32\x54\xcd\xab"
        project = upgrade.ota.PROJECT
        self.image[80:80 + len(project)] = project
        self.image[176:208] = b"b" * 32
        (directory / "release.bin").write_bytes(self.image)
        self.config.write_text(json.dumps({
            "devices": {"工位屏": {"board": "lcd147", "target": "device:7788",
                                "hardware_id": self.identity, "signing_key": "key.pem"}},
            "releases": [{"board": "lcd147", "layout": self.layout, "image": "release.bin",
                          "version": "2", "sha256": hashlib.sha256(self.image).hexdigest()}],
        }))

    def run_entry(self, identity=None, layout=None, *flags):
        status = upgrade.ota.Status(False, 0x10, True, b"n" * 32, b"a" * 32,
                                    layout or self.layout, identity or self.identity)
        output = io.StringIO()
        with (patch.object(sys, "argv", ["upgrade.py", "--config", str(self.config), *flags]),
              patch.object(upgrade.ota, "open_board", return_value=nullcontext(object())),
              patch.object(upgrade.ota, "status", return_value=status),
              patch.object(upgrade.ota, "perform_update") as write,
              redirect_stdout(output)):
            result = upgrade.main()
        return result, output.getvalue(), write

    def test_default_single_device_and_compatible_release(self):
        result, output, write = self.run_entry()
        self.assertEqual(result, 0)
        self.assertIn("已升级", output)
        self.assertEqual(write.call_args.kwargs["layout"], self.layout)
        self.assertEqual(write.call_args.kwargs["hardware_id"], self.identity)

    def test_check_never_writes(self):
        result, output, write = self.run_entry(None, None, "--check")
        self.assertEqual(result, 0)
        self.assertIn("可用更新", output)
        write.assert_not_called()

    def test_json_check_reports_the_selected_artifact_without_writing(self):
        result, output, write = self.run_entry(None, None, "--check-json")
        self.assertEqual(result, 0)
        report = json.loads(output)
        self.assertEqual(report, {"status": "update_available", "device": "工位屏", "board": "lcd147", "version": "2",
                                  "sha256": hashlib.sha256(self.image).hexdigest()})
        write.assert_not_called()
        result, output, write = self.run_entry("111111111111", None, "--check-json")
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(output), {"status": "device_identity_mismatch"})
        write.assert_not_called()

    def test_expected_version_rejects_a_replaced_release_before_loading_image(self):
        with patch.object(upgrade, "load_image") as load:
            result, output, write = self.run_entry(None, None, "--expected-version", "1")
        self.assertEqual(result, 1)
        self.assertIn("发布版本已变化", output)
        load.assert_not_called()
        write.assert_not_called()
        result, _, write = self.run_entry(None, None, "--expected-version", "2")
        self.assertEqual(result, 0)
        write.assert_called_once()

    def test_wrong_device_never_writes(self):
        result, _, write = self.run_entry("111111111111")
        self.assertEqual(result, 1)
        write.assert_not_called()

    def test_wrong_partition_layout_never_writes(self):
        result, _, write = self.run_entry(None, (0x1a0000, 0x2c0000, 0x460000, 0x2c0000))
        self.assertEqual(result, 1)
        write.assert_not_called()

    def test_corrupted_package_never_writes(self):
        (self.config.parent / "release.bin").write_bytes(b"broken")
        result, _, write = self.run_entry()
        self.assertEqual(result, 1)
        write.assert_not_called()


    def test_semver_catalog_must_match_embedded_version(self):
        catalog = json.loads(self.config.read_text())
        catalog["releases"][0]["version"] = "0.1.0"
        self.image[48:53] = b"0.1.0"
        (self.config.parent / "release.bin").write_bytes(self.image)
        catalog["releases"][0]["sha256"] = hashlib.sha256(self.image).hexdigest()
        self.config.write_text(json.dumps(catalog))
        result, _, write = self.run_entry()
        self.assertEqual(result, 0)
        write.assert_called_once()

        catalog["releases"][0]["version"] = "0.1.1"
        self.config.write_text(json.dumps(catalog))
        result, output, write = self.run_entry()
        self.assertEqual(result, 1)
        self.assertIn("镜像内版本不一致", output)
        write.assert_not_called()

    def prepare_signed_release(self):
        root = self.config.parent
        private_key = root / "publisher.pem"
        public_key = root / "publisher-public.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt",
                        "ec_paramgen_curve:P-256", "-out", str(private_key)], check=True, capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(private_key), "-pubout", "-out", str(public_key)],
                       check=True, capture_output=True)
        config = json.loads(self.config.read_text())
        manifest = root / "catalog.json"
        manifest.write_text(json.dumps({"format": FORMAT, "releases": config["releases"]}))
        signature = root / "catalog.sig"
        sign_catalog(manifest, private_key, signature)
        config["release_catalog"] = {"manifest": manifest.name, "signature": signature.name,
                                     "public_key": public_key.name}
        self.config.write_text(json.dumps(config))
        return config, manifest, signature

    def test_signed_release_requires_pinned_key_and_matching_image(self):
        _, manifest, _ = self.prepare_signed_release()
        root = self.config.parent
        result, _, write = self.run_entry(None, None, "--check")
        self.assertEqual(result, 0)
        write.assert_not_called()
        result, _, write = self.run_entry()
        self.assertEqual(result, 0)
        write.assert_called_once()

        original = manifest.read_bytes()
        manifest.write_bytes(original.replace(b'"version": "2"', b'"version": "9"'))
        with patch.object(upgrade.ota, "open_board") as connect:
            with patch.object(sys, "argv", ["upgrade.py", "--config", str(self.config)]):
                self.assertEqual(upgrade.main(), 1)
        connect.assert_not_called()
        manifest.write_bytes(original)

        (root / "release.bin").write_bytes(b"tampered")
        result, _, write = self.run_entry()
        self.assertEqual(result, 1)
        write.assert_not_called()

    def test_https_release_downloads_only_verified_matching_image(self):
        config, manifest, signature = self.prepare_signed_release()
        root = self.config.parent
        cert, key = root / "tls.pem", root / "tls-key.pem"
        cert_config = root / "tls.conf"
        cert_config.write_text("[req]\ndistinguished_name=dn\nx509_extensions=ext\n"
                               "prompt=no\n[dn]\nCN=localhost\n"
                               "[ext]\nsubjectAltName=DNS:localhost\n")
        subprocess.run(["openssl", "req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-days", "1", "-config", str(cert_config), "-keyout", str(key),
                        "-out", str(cert)], check=True, capture_output=True)
        requests = []
        replies = {"/release/catalog.json": manifest.read_bytes(), "/release/catalog.sig": signature.read_bytes(),
                   "/release/release.bin": bytes(self.image)}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                if self.path == "/release/redirect.bin":
                    self.send_response(302)
                    self.send_header("Location", "/release/release.bin")
                    self.end_headers()
                    return
                data = replies[self.path]
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        base_url = f"https://localhost:{server.server_port}/release"
        config["release_catalog"]["base_url"] = base_url
        self.config.write_text(json.dumps(config))

        with patch.dict(os.environ, {"SSL_CERT_FILE": str(cert), "NO_PROXY": "localhost"}):
            output = io.StringIO()
            with (patch.object(sys, "argv", ["upgrade.py", "--config", str(self.config), "--list-releases"]),
                  patch.object(upgrade.ota, "open_board") as open_board, redirect_stdout(output)):
                self.assertEqual(upgrade.main(), 0)
            open_board.assert_not_called()
            self.assertEqual(json.loads(output.getvalue())["releases"],
                             [{"board": "lcd147", "layout": list(self.layout), "version": "2"}])
            self.assertEqual(requests, ["/release/catalog.json", "/release/catalog.sig"])
            requests.clear()
            result, output, write = self.run_entry(None, None, "--check")
            self.assertEqual(result, 0)
            self.assertIn(hashlib.sha256(self.image).hexdigest(), output)
            write.assert_not_called()
            self.assertEqual(requests, ["/release/catalog.json", "/release/catalog.sig", "/release/release.bin"])
            requests.clear()
            result, output, write = self.run_entry(None, None, "--expected-version", "2",
                                                  "--expected-sha256", "0" * 64)
            self.assertEqual(result, 1)
            self.assertIn("镜像已变化", output)
            write.assert_not_called()
            self.assertEqual(requests, ["/release/catalog.json", "/release/catalog.sig"])
            requests.clear()
            result, _, write = self.run_entry(None, (1, 2, 3, 4), "--check")
            self.assertEqual(result, 1)
            write.assert_not_called()
            self.assertEqual(requests, ["/release/catalog.json", "/release/catalog.sig"])
            requests.clear()
            remote = upgrade.HTTPSReleaseSource(base_url)
            with self.assertRaises(OSError):
                remote.read("redirect.bin", 1024)
            self.assertEqual(requests, ["/release/redirect.bin"])
            with self.assertRaises(ValueError):
                remote.read("release.bin", 100)

    def test_lcd147_ota_chunks_fit_body_frames(self):
        ota = upgrade.ota
        body = ota.Body()
        image = bytes(range(256)) * 12
        written = bytearray()

        def command(target, op, data=b""):
            self.assertIs(target, body)
            self.assertLessEqual(len(data) + 2, ota.PAYLOAD_MAX)
            if op == ota.CHUNK:
                self.assertEqual(struct.unpack_from("<I", data)[0], len(written))
                written.extend(data[4:])
                return struct.pack("<I", len(written))

        with (patch.object(ota, "command", side_effect=command),
              patch.object(ota, "authorize", return_value=b"signature"),
              patch.object(ota, "status", return_value=None)):
            ota.upload(body, None, None, image)
        self.assertEqual(written, image)


class CameraWireTest(TestCase):
    def test_legacy_jpeg_is_delimited_before_ota_ack(self):
        ota = upgrade.ota
        jpeg = b"\xff\xd8OTA 300100\nnot-an-ack\xff\xd9"
        ack = bytes((ota.OTA, ota.INFO, 0, 1))
        stream = (b"FRAME " + str(len(jpeg)).encode() + b"\n" + jpeg +
                  b"\nOTA " + ack.hex().encode() + b"\n")
        decoder = ota.CameraWire()
        events = [event for byte in stream for event in decoder.feed(bytes((byte,)))]
        self.assertEqual(events, [(ota.JPEG_EVENT, jpeg), (ota.FTYPE_EVENT, ack)])


    def test_camera_partition_fingerprint_can_use_different_sizes(self):
        layout = (0x1A0000, 0x2C0000, 0x460000, 0x2C0000)
        status = upgrade.ota.Status(False, 0x10, True, b"n" * 32, b"a" * 32, layout, "a" * 12)
        release = {"board": "xiao-cam", "layout": layout, "version": "camera-release"}
        self.assertEqual(upgrade.choose_release([release], status, "xiao-cam"), release)
        with self.assertRaises(ValueError):
            upgrade.choose_release([release], status, "lcd147")

    def test_open_trial_keeps_the_verified_session_open(self):
        from contextlib import contextmanager

        ota = upgrade.ota
        identity = "a" * 12
        build = b"b" * 32
        opened = []

        @contextmanager
        def connect(target, board_type):
            opened.append((target, board_type))
            try:
                yield "camera-session"
            finally:
                opened.pop()

        pending = ota.Status(True, 0x11, False, b"n" * 32, build, (), identity)
        with (patch.object(ota, "open_board", side_effect=connect),
              patch.object(ota, "status", return_value=pending)):
            with ota.open_trial("/dev/camera", build, identity, "xiao-cam") as (session, state):
                self.assertEqual(opened, [("/dev/camera", "xiao-cam")])
                self.assertEqual(session, "camera-session")
                self.assertTrue(state.pending)
        self.assertEqual(opened, [])
