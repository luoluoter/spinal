"""On-demand access to macOS default media devices."""
import base64
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock
import wave

from camera import describe_jpeg
from capability_adapters import CapabilityError


MAC_ADAPTER_VERSION = "1.0.0"
RECORD_RATE = 16_000
MAX_AUDIO_MS = 5_000
MAX_AUDIO_BYTES = 1_000_000
MAX_AUDIO_BASE64 = ((MAX_AUDIO_BYTES + 2) // 3) * 4
MAX_IMAGE_BASE64 = 2_650_000


def shape(**properties):
    return {"type": "object", "additionalProperties": False, "required": list(properties),
            "properties": properties}


def ffmpeg_path():
    return shutil.which("ffmpeg") or next((
        str(path) for path in (Path("/opt/homebrew/bin/ffmpeg"), Path("/usr/local/bin/ffmpeg"))
        if path.is_file()
    ), None)


def run_command(command, timeout):
    try:
        return subprocess.run(command, capture_output=True, check=True, timeout=timeout).stdout
    except subprocess.TimeoutExpired as error:
        raise CapabilityError("timeout", "macOS 媒体操作超时") from error
    except (subprocess.CalledProcessError, OSError) as error:
        raise CapabilityError("offline", "请检查 macOS 媒体权限和默认设备") from error


@lru_cache(maxsize=1)
def built_in_camera():
    name = run_command(["/usr/bin/xcrun", "swift", "-e", """
import AVFoundation
if let camera = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .unspecified) {
    print(camera.localizedName)
}
"""], 30).decode().strip()
    if not name:
        raise CapabilityError("offline", "未找到 Mac 机载摄像头")
    return name


def camera(tool, arguments):
    source = built_in_camera() if arguments.get("built_in") else "default"
    jpeg, (width, height) = describe_jpeg(run_command([
        tool, "-nostdin", "-loglevel", "error", "-f", "avfoundation", "-framerate", "30",
        "-pixel_format", "nv12", "-i", f"{source}:none", "-frames:v", "1",
        "-c:v", "mjpeg", "-f", "image2pipe", "pipe:1",
    ], 8))
    return {"mime_type": "image/jpeg", "jpeg_base64": base64.b64encode(jpeg).decode("ascii"),
            "width": width, "height": height}


def microphone_tool():
    tool = Path("/usr/bin/xcrun")
    return str(tool) if tool.is_file() else None


def recorder_binary(tool):
    source = Path(__file__).resolve().parents[2] / "adapters/macos/Recorder.swift"
    version = sha256(source.read_bytes()).hexdigest()[:16]
    cache = Path.home() / "Library/Caches/Spinal Cord"
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = cache / f"audio-recorder-{version}"
    if not target.is_file():
        with TemporaryDirectory(prefix="build-recorder-", dir=cache) as folder:
            candidate = Path(folder) / "recorder"
            try:
                run_command([tool, "swiftc", str(source), "-o", str(candidate)], 30)
            except CapabilityError as error:
                raise CapabilityError(error.code, "需要 macOS Command Line Tools 构建录音助手") from error
            candidate.replace(target)
    return target


def capture_pcm(tool, expected_bytes, timeout):
    recorder = recorder_binary(tool)
    seconds = expected_bytes / (RECORD_RATE * 2)
    with TemporaryDirectory(prefix="spinal-microphone-") as folder:
        path = Path(folder) / "clip.wav"
        run_command([str(recorder), f"{seconds + .05:.3f}", str(path)], timeout)
        with wave.open(str(path), "rb") as audio:
            if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (RECORD_RATE, 1, 2):
                raise CapabilityError("upstream_error", "录音助手返回了不兼容的 PCM 格式")
            pcm = audio.readframes(expected_bytes // 2)
        if len(pcm) != expected_bytes:
            raise CapabilityError("upstream_error", "麦克风没有返回完整录音")
        return pcm


def record(tool, arguments):
    duration = arguments["duration_ms"]
    expected_bytes = duration * RECORD_RATE // 1000 * 2
    pcm = capture_pcm(tool, expected_bytes, duration / 1000 + 6)
    wav = BytesIO()
    with wave.open(wav, "wb") as output:
        output.setparams((1, 2, RECORD_RATE, 0, "NONE", "not compressed"))
        output.writeframes(pcm)
    return {"mime_type": "audio/wav", "wav_base64": base64.b64encode(wav.getvalue()).decode("ascii"),
            "duration_ms": duration, "sample_rate": RECORD_RATE, "channels": 1}


def play(tool, arguments):
    try:
        data = base64.b64decode(arguments["wav_base64"], validate=True)
        if not 1 <= len(data) <= MAX_AUDIO_BYTES:
            raise ValueError("invalid WAV size")
        with wave.open(BytesIO(data), "rb") as audio:
            frames = audio.getnframes()
            duration = round(frames * 1000 / audio.getframerate())
            if not 1 <= duration <= MAX_AUDIO_MS or audio.getnchannels() not in (1, 2):
                raise ValueError("invalid WAV duration or channels")
            if len(audio.readframes(frames)) != frames * audio.getsampwidth() * audio.getnchannels():
                raise ValueError("incomplete WAV")
    except (ValueError, EOFError, wave.Error) as error:
        raise CapabilityError("invalid_input", "需要完整的 PCM WAV，时长不超过 5 秒") from error
    with TemporaryDirectory(prefix="spinal-speaker-") as directory:
        path = Path(directory) / "clip.wav"
        path.write_bytes(data)
        run_command([tool, "-v", "0.20", str(path)], duration / 1000 + 5)
    return {"played_ms": duration}


def afplay_path():
    return "/usr/bin/afplay" if Path("/usr/bin/afplay").is_file() else None


class MacMedia:
    def __init__(self, organ_id, name, backend, capability, tool_path, operation, input_schema, output_schema,
                 timeout_ms=12_000):
        self.organ_id = organ_id
        self.name = name
        self.backend = backend
        self.tool_path = tool_path
        self.operation = operation
        self.spec = {"id": capability, "input": input_schema, "output": output_schema,
                     "mode": "sync", "timeout_ms": timeout_ms}
        self.lock = Lock()
        self.verified = None

    def describe(self):
        available = self.tool_path() is not None
        return {"organ_id": self.organ_id, "name": self.name, "origin": "host",
                "transport": self.backend, "adapter_version": MAC_ADAPTER_VERSION,
                "state": "ready" if available else "offline",
                "verification": ("unavailable" if not available or self.verified is False else
                                 "verified" if self.verified else "configured"),
                "capabilities": [{**self.spec, "available": available}]}

    def run(self, arguments):
        tool = self.tool_path()
        if not tool:
            raise CapabilityError("offline", f"{self.name}缺少系统工具")
        if not self.lock.acquire(blocking=False):
            raise CapabilityError("busy", f"{self.name}正在运行")
        try:
            result = self.operation(tool, arguments)
            self.verified = True
            return result
        except CapabilityError as error:
            if error.code != "invalid_input":
                self.verified = False
            raise
        except (OSError, ValueError, wave.Error, EOFError) as error:
            self.verified = False
            raise CapabilityError("upstream_error", f"{self.name}返回无效媒体") from error
        finally:
            self.lock.release()


def mac_media_adapters():
    if sys.platform != "darwin":
        return {}
    media = (
        MacMedia("mac-camera", "Mac 默认摄像头", "AVFoundation", "camera.capture@1", ffmpeg_path, camera,
                 {**shape(built_in={"type": "boolean"}), "required": []},
                 shape(mime_type={"const": "image/jpeg"},
                                jpeg_base64={"type": "string", "maxLength": MAX_IMAGE_BASE64},
                                width={"type": "integer"}, height={"type": "integer"})),
        MacMedia("mac-microphone", "Mac 默认麦克风", "AVFoundation", "audio.record@1", microphone_tool, record,
                 shape(duration_ms={"type": "integer", "minimum": 250, "maximum": MAX_AUDIO_MS}),
                 shape(mime_type={"const": "audio/wav"}, wav_base64={"type": "string"},
                       duration_ms={"type": "integer"}, sample_rate={"const": RECORD_RATE},
                       channels={"const": 1}), timeout_ms=45_000),
        MacMedia("mac-speaker", "Mac 默认扬声器", "Core Audio", "audio.play@1", afplay_path, play,
                 shape(wav_base64={"type": "string", "minLength": 1, "maxLength": MAX_AUDIO_BASE64}),
                 shape(played_ms={"type": "integer"})),
    )
    return {item.organ_id: item for item in media}


def mac_camera_frame(adapters):
    adapter = adapters.get("mac-camera")
    if not adapter:
        raise CapabilityError("offline", "本机摄像头适配器需要 macOS")
    frame = adapter.run({})
    return base64.b64decode(frame["jpeg_base64"]), (frame["width"], frame["height"])
