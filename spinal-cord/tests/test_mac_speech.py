from io import BytesIO
import base64
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
import wave

from capability_adapters import CapabilityError
from mac_speech import APPLE, WHISPER, transcribe


class MacSpeechTests(unittest.TestCase):
    def setUp(self):
        buffer = BytesIO()
        with wave.open(buffer, "wb") as clip:
            clip.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            clip.writeframes(b"\x00\x00" * 1600)
        self.arguments = {"wav_base64": base64.b64encode(buffer.getvalue()).decode()}
        self.providers = [(APPLE, Path("/apple"), "zh-CN"), (WHISPER, Path("/python"), None)]

    @patch("mac_speech.subprocess.run")
    def test_apple_success_including_silence_does_not_trigger_fallback(self, run):
        run.return_value.stdout = b""
        self.assertEqual(transcribe(self.providers, self.arguments), ({"text": ""}, APPLE))
        run.assert_called_once()

    @patch("mac_speech.subprocess.run")
    def test_apple_timeout_returns_actual_fallback_model(self, run):
        run.side_effect = [subprocess.TimeoutExpired("apple", 12),
                           subprocess.CompletedProcess([], 0, b'{"text":"ok"}')]
        self.assertEqual(transcribe(self.providers, self.arguments), ({"text": "ok"}, WHISPER))
        self.assertEqual(run.call_count, 2)

    @patch("mac_speech.subprocess.run")
    def test_invalid_wav_does_not_start_either_provider(self, run):
        with self.assertRaises(CapabilityError) as error:
            transcribe(self.providers, {"wav_base64": "AAAA"})
        self.assertEqual(error.exception.code, "invalid_input")
        run.assert_not_called()
