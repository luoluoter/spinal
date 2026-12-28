"""Acoustic loopback through the existing local Body media capabilities."""
import argparse
import asyncio
import base64
from io import BytesIO
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
import wave

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import numpy as np


async def local_capability(port, organ, name, **arguments):
    # The loopback needs simultaneous play and record. The existing local
    # command endpoint dispatches both through its worker pool.
    command = Path(__file__).resolve().parents[2] / "spinal-cord" / "command.py"
    process = await asyncio.create_subprocess_exec(
        sys.executable, str(command), "--port", str(port), "invoke_capability", "-",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    request = {"organ_id": organ, "capability": name, "arguments": arguments}
    stdout, stderr = await process.communicate(json.dumps(request).encode())
    if process.returncode:
        raise RuntimeError(stderr.decode().strip())
    return json.loads(stdout)["output"]


async def loopback(_session, args):
    target_url = urlsplit(args.mcp)
    if target_url.scheme != "http" or target_url.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("声学回环需要本机脊髓")
    port = target_url.port or 80
    rate = 16000
    frequency = 1010
    t = np.arange(rate // 2) / rate
    samples = (8500 * np.sin(2 * np.pi * frequency * t) * np.hanning(t.size)).astype("<i2")
    wav = BytesIO()
    with wave.open(wav, "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        output.writeframes(samples.tobytes())
    async with asyncio.TaskGroup() as group:
        recording = group.create_task(local_capability(port, args.mic, "audio.record@1", duration_ms=4000))
        await asyncio.sleep(1.2)
        playback = group.create_task(local_capability(port, args.speaker, "audio.play@1",
                                               wav_base64=base64.b64encode(wav.getvalue()).decode()))
    with wave.open(BytesIO(base64.b64decode(recording.result()["wav_base64"])), "rb") as audio:
        pcm = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype(float)
    window = rate // 10
    bins = np.fft.rfftfreq(window, 1 / rate)
    target = np.argmin(np.abs(bins - frequency))
    best_db = -100.0
    detected_windows = 0
    for offset in range(0, pcm.size - window + 1, window // 2):
        spectrum = abs(np.fft.rfft(pcm[offset:offset + window] * np.hanning(window)))
        tone = spectrum[target]
        noise = np.median(spectrum[(bins >= 800) & (bins <= 1250)])
        db = float(20 * np.log10((tone + 1) / (noise + 1)))
        if db >= 22 and tone >= 10000:
            detected_windows += 1
        best_db = max(best_db, db)
    return {"tone_detected": detected_windows >= 3, "matched_windows": detected_windows,
            "best_tone_to_noise_db": round(best_db, 1), "played_ms": playback.result()["played_ms"]}


async def run(args):
    async with streamable_http_client(args.mcp) as (reader, writer, _):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            return await args.handler(session, args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp", default="http://127.0.0.1:8767/mcp")
    commands = parser.add_subparsers(required=True)
    acoustic = commands.add_parser("loopback")
    acoustic.set_defaults(handler=loopback)
    acoustic.add_argument("--mic", default="mac-microphone")
    acoustic.add_argument("--speaker", default="mac-speaker")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(run(args)), ensure_ascii=False))


if __name__ == "__main__":
    main()
