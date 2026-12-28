from pathlib import Path
import hashlib
import struct
import subprocess
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "esp32"))
import ota_transport as ota


class TransferTest(unittest.TestCase):
    def test_manifest_and_ordered_data(self):
        app = bytes(range(256)) * 17
        initial = ota.Status(False, 0x10, True, b"a" * 32, b"b" * 32)
        calls = []

        def command(body, op, data=b""):
            calls.append((op, data))
            if op == ota.CHUNK:
                return struct.pack("<I", struct.unpack("<I", data[:4])[0] + len(data) - 4)

        with (patch.object(ota, "command", side_effect=command),
              patch.object(ota, "authorize", side_effect=lambda key, state, op, data=b"": data),
              patch.object(ota, "status", return_value=initial)):
            ota.upload(None, None, initial, app)

        self.assertEqual(calls[0], (ota.BEGIN, struct.pack("<I", len(app)) + hashlib.sha256(app).digest()))
        self.assertEqual(b"".join(data[4:] for op, data in calls if op == ota.CHUNK), app)
        self.assertEqual([op for op, _ in calls[-2:]], [ota.FINISH, ota.REBOOT])

    def test_interrupt_does_not_finish_or_reboot(self):
        initial = ota.Status(False, 0x10, True, b"a" * 32, b"b" * 32)
        with (patch.object(ota, "command", side_effect=[b"", struct.pack("<I", ota.FRAMED_CHUNK_BYTES)]) as send,
              patch.object(ota, "authorize", return_value=b"signature")):
            ota.upload(None, None, initial, b"x" * (ota.FRAMED_CHUNK_BYTES + 1), interrupt=True)
        self.assertEqual([call.args[1] for call in send.call_args_list], [ota.BEGIN, ota.CHUNK])

    def test_mismatched_ack_stops_before_activation(self):
        initial = ota.Status(False, 0x10, True, b"a" * 32, b"b" * 32)
        with (patch.object(ota, "command", side_effect=[b"", struct.pack("<I", 1)]) as send,
              patch.object(ota, "authorize", return_value=b"signature")):
            with self.assertRaises(ota.BodyError):
                ota.upload(None, None, initial, b"x" * 3000)
        self.assertEqual([call.args[1] for call in send.call_args_list], [ota.BEGIN, ota.CHUNK])


class SignatureTest(unittest.TestCase):
    def test_device_challenge_and_operation_are_bound_to_image_digest(self):
        with tempfile.TemporaryDirectory() as folder:
            private, public, signature = (Path(folder) / name for name in ("priv.pem", "pub.pem", "signature"))
            subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey",
                            "-noout", "-out", str(private)], check=True, capture_output=True)
            subprocess.run(["openssl", "ec", "-in", str(private), "-pubout",
                            "-out", str(public)], check=True, capture_output=True)
            initial = ota.Status(False, 0x10, True, b"a" * 32, b"b" * 32)
            manifest = b"c" * 36
            signature.write_bytes(ota.authorize(private, initial, ota.BEGIN, manifest)[36:])
            verify = ["openssl", "dgst", "-sha256", "-verify", str(public), "-signature", str(signature)]
            good = initial.challenge + bytes((ota.BEGIN,)) + manifest
            self.assertEqual(subprocess.run(verify, input=good, capture_output=True).returncode, 0)
            self.assertNotEqual(subprocess.run(verify, input=good[:-1] + b"x",
                                               capture_output=True).returncode, 0)
