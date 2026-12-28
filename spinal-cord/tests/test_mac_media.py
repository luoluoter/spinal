from io import BytesIO
import base64
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import wave

from capability_adapters import CapabilityAdapters, CapabilityError
from mac_media import MAC_ADAPTER_VERSION, mac_media_adapters
from server import Registry


class MacMediaTest(TestCase):
    def test_nerve_scan_reports_local_adapter_versions_without_media_capture(self):
        with TemporaryDirectory() as folder, patch("mac_media.sys.platform", "darwin"), patch(
                "mac_media.capture_pcm") as record, patch("mac_media.run_command") as run:
            registry = Registry(Path(folder) / "roles.json")
            entries = {item["organ_id"]: item for item in registry.scan_network()["capability_organs"]}
            for organ in ("mac-camera", "mac-microphone", "mac-speaker"):
                self.assertEqual(entries[organ]["adapter_version"], MAC_ADAPTER_VERSION)
                self.assertNotIn("firmware_version", entries[organ])
            record.assert_not_called()
            run.assert_not_called()

    def test_bounded_capture_and_valid_wav_through_common_dispatch(self):
        with TemporaryDirectory() as folder, patch("mac_media.sys.platform", "darwin"), patch(
                "mac_media.microphone_tool", return_value="xcrun"):
            adapters = CapabilityAdapters(Path(folder) / "adapter-sources.json", mac_media_adapters())
            entry = adapters.list("mac-microphone")[0]
            spec = entry["capabilities"][0]
            self.assertTrue(spec["available"])
            self.assertEqual(entry["verification"], "configured")
            with patch("mac_media.capture_pcm", return_value=b"\x01\x00" * 4000) as capture:
                with self.assertRaisesRegex(CapabilityError, "invalid_input"):
                    adapters.invoke("mac-microphone", spec, {"duration_ms": 9000}, "test")
                capture.assert_not_called()
                result = adapters.invoke("mac-microphone", spec, {"duration_ms": 250}, "test")
                capture.assert_called_once_with("xcrun", 8000, 6.25)
            wav = base64.b64decode(result["output"]["wav_base64"])
            with wave.open(BytesIO(wav), "rb") as audio:
                self.assertEqual(audio.getparams()[:4], (1, 2, 16000, 4000))
            self.assertEqual(adapters.list("mac-microphone")[0]["verification"], "verified")

    def test_speaker_rejects_malformed_audio_before_playback(self):
        with patch("mac_media.sys.platform", "darwin"), patch(
                "mac_media.afplay_path", return_value="afplay"), patch("mac_media.run_command") as play:
            speaker = mac_media_adapters()["mac-speaker"]
            with self.assertRaisesRegex(CapabilityError, "invalid_input"):
                speaker.run({"wav_base64": "aGVsbG8="})
            play.assert_not_called()
            self.assertEqual(speaker.describe()["verification"], "configured")
