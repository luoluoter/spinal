"""Opt-in Mac speech understanding region for the local Spinal Cord host."""
import base64
from io import BytesIO
import json
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
import wave

from capability_adapters import CapabilityError
from mac_media import MacMedia, shape


MAX_WAV_BYTES = 1_000_000
WORKER = Path(__file__).resolve().parents[2] / "adapters/macos/transcribe.py"
WHISPER = "Systran/faster-whisper-base"
APPLE = "Apple SpeechTranscriber"
ORGAN_ID = "mac-speech-understanding"


def supported_host():
    return sys.platform == "darwin" and platform.machine() == "arm64"


def decode_clip(data):
    try:
        raw = base64.b64decode(data, validate=True)
        if len(raw) > MAX_WAV_BYTES:
            raise ValueError("oversized WAV")
        with wave.open(BytesIO(raw), "rb") as clip:
            if (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) != (1, 2, 16_000):
                raise ValueError("unsupported WAV format")
            frames = clip.getnframes()
            if not 1 <= frames <= 30 * 16_000 or len(clip.readframes(frames)) != frames * 2:
                raise ValueError("invalid WAV length")
        return raw
    except (ValueError, EOFError, wave.Error) as error:
        raise CapabilityError("invalid_input", "需要完整的 16 kHz 单声道 16-bit PCM WAV（最多 30 秒）") from error


def transcribe(providers, arguments):
    wav = decode_clip(arguments["wav_base64"])
    failure = None
    error_code = "offline"
    for model, executable, locale in providers:
        try:
            if model == APPLE:
                with TemporaryDirectory(prefix="spinal-speech-") as directory:
                    path = Path(directory) / "clip.wav"
                    path.write_bytes(wav)
                    result = subprocess.run([str(executable), locale, str(path)], capture_output=True,
                                            check=True, timeout=12)
                return {"text": result.stdout.decode("utf-8").strip()}, model
            result = subprocess.run([str(executable), str(WORKER)], input=wav, capture_output=True,
                                    check=True, timeout=42)
            text = json.loads(result.stdout)["text"]
            if not isinstance(text, str):
                raise ValueError("invalid transcript")
            return {"text": text}, model
        except subprocess.TimeoutExpired as error:
            failure, error_code = error, "timeout"
        except (subprocess.CalledProcessError, OSError, ValueError, KeyError, TypeError) as error:
            failure, error_code = error, "offline"
    raise CapabilityError(error_code, "本机语音转写失败，请重新运行声音脑区 Skill 的探测") from failure


class MacSpeech(MacMedia):
    def run_with_model(self, arguments):
        return super().run(arguments)


def configured_executable(config, name):
    value = config.get(name)
    if isinstance(value, str) and Path(value).is_absolute():
        return Path(value)
    return None


def mac_speech_adapters(settings):
    if not supported_host():
        return {}
    try:
        config = json.loads(settings.with_name("mac-speech.json").read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(config, dict):
        return {}

    apple = configured_executable(config, "apple")
    python = configured_executable(config, "python")
    locale = config.get("locale", "zh-CN")
    providers = []
    if apple and isinstance(locale, str) and locale:
        providers.append((APPLE, apple, locale))
    if python:
        providers.append((WHISPER, python, None))
    if not providers:
        return {}

    def available_providers():
        return [provider for provider in providers if provider[1].is_file()
                and (provider[0] == APPLE or WORKER.is_file())] or None

    adapter = MacSpeech(
        ORGAN_ID, "声音文字理解", "本机推理", "speech.transcribe@1",
        available_providers,
        transcribe,
        shape(wav_base64={"type": "string", "minLength": 1, "maxLength": ((MAX_WAV_BYTES + 2) // 3) * 4}),
        shape(text={"type": "string"}), timeout_ms=57_000,
    )
    return {ORGAN_ID: adapter}


TTS_ORGAN_ID = "mac-speech-synthesis"
SAY = Path("/usr/bin/say")
AFCONVERT = Path("/usr/bin/afconvert")


def synthesize(voice, arguments):
    text = arguments["text"].strip()
    if not text:
        raise CapabilityError("invalid_input", "请输入要合成的文字")
    with TemporaryDirectory(prefix="spinal-tts-") as directory:
        audio = Path(directory) / "speech.aiff"
        wav = Path(directory) / "speech.wav"
        command = [str(SAY), "-o", str(audio), "-f", "-"]
        if voice != "system-default":
            command.extend(("-v", voice))
        try:
            subprocess.run(command,
                           input=text.encode(), capture_output=True, check=True, timeout=20)
            subprocess.run([str(AFCONVERT), "-f", "WAVE", "-d", "LEI16@16000", "-c", "1",
                            str(audio), str(wav)], capture_output=True, check=True, timeout=5)
        except subprocess.TimeoutExpired as error:
            raise CapabilityError("timeout", "本机语音合成超时") from error
        except (OSError, subprocess.CalledProcessError) as error:
            raise CapabilityError("offline", "请检查配置的 macOS 语音是否已安装") from error
        with wave.open(str(wav), "rb") as clip:
            duration_ms = clip.getnframes() * 1000 // clip.getframerate()
        if not 0 < duration_ms <= 12_000:
            raise CapabilityError("invalid_input", "每段语音最多 12 秒，请缩短文字")
        return {"wav_base64": base64.b64encode(wav.read_bytes()).decode("ascii"),
                "mime_type": "audio/wav", "duration_ms": duration_ms}


def mac_tts_adapters(settings):
    if sys.platform != "darwin":
        return {}
    try:
        voice = json.loads(settings.with_name("mac-tts.json").read_text())["voice"]
    except FileNotFoundError:
        voice = "system-default"
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    if not isinstance(voice, str) or not voice.strip():
        return {}
    adapter = MacMedia(
        TTS_ORGAN_ID, "语音合成", "本机推理", "speech.synthesize@1",
        lambda: voice if SAY.is_file() and AFCONVERT.is_file() else None,
        synthesize, shape(text={"type": "string", "minLength": 1, "maxLength": 200}),
        shape(wav_base64={"type": "string"}, mime_type={"const": "audio/wav"},
              duration_ms={"type": "integer", "minimum": 1, "maximum": 12_000}),
        timeout_ms=26_000,
    )
    return {TTS_ORGAN_ID: adapter}
