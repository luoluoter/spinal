"""Offline Whisper worker. Read a normalized WAV from stdin and emit JSON."""
import json
import resource
import sys
import wave
from io import BytesIO

import numpy as np
from faster_whisper import WhisperModel


def main():
    with wave.open(BytesIO(sys.stdin.buffer.read()), "rb") as wav:
        pcm = wav.readframes(wav.getnframes())
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    model = WhisperModel("base", device="cpu", compute_type="int8",
                         cpu_threads=4, local_files_only=True)
    segments, _ = model.transcribe(audio, vad_filter=True)
    transcript = "".join(segment.text for segment in segments).strip()
    print(json.dumps({"text": transcript, "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
