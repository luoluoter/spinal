"""Restricted reCamera audio and white-light worker. One JSON request over SSH."""
import array
import base64
import fcntl
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import wave

RATE = 16_000
LED = Path("/sys/class/leds/white/brightness")
MAX_LED = LED.with_name("max_brightness")
TRIGGER = LED.with_name("trigger")
MAX_WAV = 161_024


def record(directory, duration):
    path = directory / "recording.wav"
    frames = max(1, duration * RATE // 1000)
    subprocess.run(["arecord", "-q", "-D", "hw:0,0", "-r", str(RATE), "-f", "S16_LE",
                    "-c", "1", "--samples", str(frames), str(path)],
                   check=True, timeout=duration / 1000 + 3)
    return {"mime_type": "audio/wav", "wav_base64": base64.b64encode(path.read_bytes()).decode(),
            "duration_ms": duration, "sample_rate": RATE, "channels": 1}


def brightness(value):
    LED.write_text(str(value))
    observed = int(LED.read_text())
    if observed != value:
        raise OSError("white light did not retain requested brightness")
    return observed


def play(directory, args):
    data = base64.b64decode(args["wav_base64"], validate=True)
    if len(data) > MAX_WAV:
        raise ValueError("WAV too large")
    with wave.open(io.BytesIO(data), "rb") as audio:
        frames = audio.getnframes()
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, RATE):
            raise ValueError("need 16 kHz mono PCM16 WAV")
        samples = array.array("h", audio.readframes(frames))
    if not 0 < frames <= RATE * 5 or len(samples) != frames:
        raise ValueError("invalid WAV duration or length")
    source = directory / "greeting.wav"
    source.write_bytes(data)
    duration = (frames * 1000 + RATE // 2) // RATE
    if not args.get("sync_light", False):
        subprocess.run(["aplay", "-q", "-D", "hw:1,0", str(source)], check=True, timeout=8)
        return {"played_ms": duration}

    original = int(LED.read_text())
    maximum = int(MAX_LED.read_text())
    if TRIGGER.exists() and "[none]" not in TRIGGER.read_text().split():
        raise ValueError("white light is managed by a device trigger")
    step = RATE * 2 // 5
    levels = [sum(abs(s) for s in samples[i:i + step]) / len(samples[i:i + step])
              for i in range(0, frames, step)]
    threshold = max(1, max(levels) * .34)
    changes = []
    with subprocess.Popen(["aplay", "-q", "-D", "hw:1,0", str(source)]) as player:
        previous = original
        start = time.monotonic()
        try:
            for i, level in enumerate(levels):
                time.sleep(max(0, start + i * .4 - time.monotonic()))
                if player.poll() is not None:
                    break
                value = maximum if level >= threshold else 0
                if value != previous:
                    previous = brightness(value)
                    changes.append(previous)
            if player.wait(timeout=3):
                raise OSError("reCamera playback failed")
        finally:
            if player.poll() is None:
                player.kill()
                player.wait()
            brightness(original)
    return {"played_ms": duration, "light_levels": changes, "restored_brightness": original}


def main():
    with tempfile.TemporaryDirectory(prefix="spinal-recamera-") as tmp:
        request = json.loads(sys.stdin.buffer.read(225_001))
        operation = request["operation"]
        args = request.get("arguments", {})
        if operation == "probe":
            return {"record": bool(shutil.which("arecord") and Path("/dev/snd/pcmC0D0c").exists()),
                    "play": bool(shutil.which("aplay") and Path("/dev/snd/pcmC1D0p").exists()),
                    "light": os.access(LED, os.R_OK | os.W_OK)}
        # Independent capture and output locks allow recording while greeting plays.
        resource = "capture" if operation == "record" else "output"
        lock_dir = Path.home() / ".spinal-recamera"
        lock_dir.mkdir(mode=0o700, exist_ok=True)
        with (lock_dir / (resource + ".lock")).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if operation == "record":
                duration = args["duration_ms"]
                if type(duration) is not int or not 250 <= duration <= 6000:
                    raise ValueError("invalid capture duration")
                return record(Path(tmp), duration)
            if operation == "play":
                return play(Path(tmp), args)
            if operation == "light" and type(args["enabled"]) is bool:
                return {"brightness": brightness(int(MAX_LED.read_text()) if args["enabled"] else 0)}
            raise ValueError("unknown operation")


if __name__ == "__main__":
    try:
        if os.environ.get("SSH_ORIGINAL_COMMAND"):
            raise ValueError("only the JSON worker is allowed")
        print(json.dumps({"output": main()}))
    except BlockingIOError:
        print(json.dumps({"error": "busy"}))
    except (ValueError, TypeError, KeyError, EOFError, wave.Error, OverflowError):
        print(json.dumps({"error": "invalid_input"}))
    except (OSError, subprocess.SubprocessError):
        print(json.dumps({"error": "upstream_error"}))
