#!/usr/bin/env python3
"""Render LCD147 microphone PCM through the shared Spinal Cord owner."""
import argparse
import base64
from collections import deque
from threading import Event, Thread
import io
import json
import struct
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import numpy as np
from PIL import Image, ImageDraw

HEADER = struct.Struct("!IH")
WINDOW = np.hanning(512)
FREQUENCIES = np.fft.rfftfreq(len(WINDOW), 1 / 16000)
EDGES = np.geomspace(80, 8000, 22)
BINS = np.searchsorted(FREQUENCIES, EDGES)
BANDS = tuple(slice(lo, max(lo + 1, hi)) for lo, hi in zip(BINS, BINS[1:]))
PALETTE = ("#ff4268", "#ff9044", "#ffd84d", "#6aeb78",
           "#39dbe9", "#6487ff", "#ce68ff")


def spectrum(pcm):
    samples = np.frombuffer(pcm, dtype="<i2")[-len(WINDOW):].astype(float)
    magnitude = np.abs(np.fft.rfft((samples - samples.mean()) * WINDOW))
    band_peaks = np.array([magnitude[band].max() for band in BANDS])
    db = 20 * np.log10(np.maximum(band_peaks * 2 / (WINDOW.sum() * 32768), 1e-8))
    return np.clip((db + 62) / 42, 0, 1)


def render(levels, peaks):
    image = Image.new("RGB", (320, 172), "#080c17")
    draw = ImageDraw.Draw(image)
    for y in (24, 56, 88, 120, 152):
        draw.line((6, y, 313, y), fill="#1a2437")
    for index, (level, peak) in enumerate(zip(levels, peaks)):
        x = 5 + index * 15
        color = PALETTE[index // 3]
        top = 152 - max(2, round(128 * level))
        draw.rectangle((x, top, x + 9, 151), fill=color)
        cap = 149 - round(128 * peak)
        if cap < top:
            draw.line((x, cap, x + 9, cap), fill=color, width=2)
    output = io.BytesIO()
    image.save(output, format="PNG", compress_level=1)
    return output.getvalue()


def open_spinal(url, payload=None):
    headers = {"X-Spinal-Command": "1", "Content-Type": "application/json"}
    data = json.dumps(payload).encode() if payload is not None else None
    return urlopen(Request(url, data=data, headers=headers), timeout=10)


def read_audio(source, latest, stop, errors):
    pcm = deque(maxlen=2)
    previous = None
    try:
        with open_spinal(source) as stream:
            while not stop.is_set():
                header = stream.read(HEADER.size)
                if len(header) != HEADER.size:
                    raise RuntimeError("LCD147 音频流已断开")
                sequence, size = HEADER.unpack(header)
                if not size:
                    continue
                chunk = stream.read(size)
                if len(chunk) != 640:
                    raise RuntimeError("LCD147 音频块长度异常")
                if previous is not None and sequence != ((previous + 1) & 0xffffffff):
                    pcm.clear()
                previous = sequence
                pcm.append(chunk)
                if len(pcm) == 2:
                    latest.append(b"".join(pcm))
    except (OSError, RuntimeError) as error:
        errors.append(error)
        stop.set()


def run(base, organ, fps, seconds):
    latest = deque(maxlen=1)
    errors = []
    stop = Event()
    levels = peaks = np.zeros(len(BANDS))
    start = time.monotonic()
    last_frame = start - 1 / fps
    count = 0
    busy_since = None
    source = f"{base}/v1/lcd-input/{quote(organ, safe='')}/audio"
    display = f"{base}/v1/commands/lcd147_display"
    reader = Thread(target=read_audio, args=(source, latest, stop, errors), daemon=True)
    reader.start()
    try:
        while not stop.is_set() and (not seconds or time.monotonic() - start < seconds):
            now = time.monotonic()
            elapsed = now - last_frame
            if elapsed < 1 / fps:
                stop.wait(min(.01, 1 / fps - elapsed))
                continue
            try:
                pcm = latest.pop()
            except IndexError:
                stop.wait(.01)
                continue
            levels = np.maximum(spectrum(pcm), levels * np.exp(-elapsed / .10))
            peaks = np.maximum(levels, peaks - elapsed * .7)
            encoded = base64.b64encode(render(levels, peaks)).decode("ascii")
            last_frame = now
            try:
                with open_spinal(display, {"organ_id": organ, "image_base64": encoded}) as response:
                    result = json.load(response)
            except HTTPError as error:
                if error.code != 409:
                    raise
                busy_since = now if busy_since is None else busy_since
                if now - busy_since >= 2:
                    raise
                error.close()
                continue
            busy_since = None
            if result.get("display") != "acknowledged":
                raise RuntimeError(f"LCD147 未确认显示帧 · {result}")
            count += 1
    finally:
        stop.set()
        reader.join(timeout=.5)
    if errors:
        raise errors[0]
    if not count:
        raise RuntimeError("LCD147 未确认任何显示帧")
    return count


def control_board(base, organ, operation):
    url = f"{base}/v1/commands/lcd147_board_app"
    with open_spinal(url, {"organ_id": organ, "operation": "status"}) as response:
        status = json.load(response)
    if operation == "status":
        print(json.dumps(status, ensure_ascii=False))
        if status.get("child_locked"):
            print("童锁已开启：同时按住两键五秒，松开后按任意键解锁。", file=sys.stderr)
        elif status.get("authorized") is False:
            print("等待设备授权：按住 LCD147 的 USR2 约 1 秒再松开，确认屏幕提示。", file=sys.stderr)
        return
    if status["result"] != "applied":
        raise RuntimeError(f"板载声谱状态不可用 · {status['result']}")
    with open_spinal(url, {"organ_id": organ, "operation": operation,
                           "boot_id": status["boot_id"], "generation": status["generation"]}) as response:
        result = json.load(response)
    if result["result"] == "locked":
        raise RuntimeError("童锁已开启。请同时按住 LCD147 两键五秒，松开后按任意键解锁。")
    if result["result"] == "denied":
        raise RuntimeError("当前会话未授权。按住 LCD147 的 USR2 约 1 秒再松开，确认屏幕提示后重试。")
    if result["result"] != "applied":
        raise RuntimeError(f"板载声谱切换失败 · {result['result']}")
    print(json.dumps(result, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("organ_id")
    parser.add_argument("--spinal", default="http://127.0.0.1:8767")
    parser.add_argument("--board", choices=("status", "activate", "release"), help="走板载应用控制")
    parser.add_argument("--fps", type=int, choices=range(1, 16), default=15)
    parser.add_argument("--seconds", type=float, default=0, help="0 持续运行")
    args = parser.parse_args()
    if args.seconds < 0:
        parser.error("--seconds 必须大于或等于 0")
    try:
        if args.board:
            control_board(args.spinal.rstrip("/"), args.organ_id, args.board)
            return
        frames = run(args.spinal.rstrip("/"), args.organ_id, args.fps, args.seconds)
    except KeyboardInterrupt:
        return
    except HTTPError as error:
        with error:
            detail = error.read(1024).decode(errors="replace")
        parser.exit(1, f"{error.url}: HTTP {error.code} · {detail}\n")
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(f"LCD147 确认 {frames} 帧")


if __name__ == "__main__":
    main()
