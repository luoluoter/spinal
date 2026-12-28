"""Draw expressive eyes on the Watcher through Body."""
import argparse
from array import array
import base64
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from io import BytesIO
import json
import math
import os
from pathlib import Path
from queue import Queue
import shutil
from threading import Event
import subprocess
from tempfile import TemporaryDirectory
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import wave

from PIL import Image, ImageChops, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pet"))
from openclaw_bridge import ask
from openclaw_stream import stream_reply
from home_ai import HomeAI

SIZE = 412
FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
BACKGROUND = "#060e16"
MINT = "#8dffe0"
MENU_ENTRY = (169, 380, 243, 404)
SETTINGS = (
    ("volume", "音量", "audio.volume@1", 0),
    ("brightness", "亮度", "display.backlight@1", 10),
)


def default_openclaw():
    override = os.environ.get("BODY_WATCHER_OPENCLAW")
    if override:
        return override
    bundled = Path.home() / "miniforge3" / "bin" / "openclaw"
    return shutil.which("openclaw") or (str(bundled) if bundled.is_file() else "openclaw")


def pose(expression, direction, touch, now):
    dx, dy = direction * 26, 0
    opening, left = 1.0, 1.0
    if expression == "idle":
        dx = 9 * math.sin(now * 1.35) + 4 * math.sin(now * .71)
        dy = 5 * math.sin(now * 1.9)
        opening = 1 + .035 * math.sin(now * 2.2)
    elif expression == "thinking":
        dx, dy = 17 * math.sin(now * 1.9), -23 + 4 * math.cos(now * 2.4)
        left = .88
    elif expression == "pressed":
        opening, dy = 1.15, -3
        dx = 4 * math.sin(now * 4)
    elif expression == "speaking":
        # Animate the waveform with a small display patch while audio is in flight.
        opening = 1.04
        dy = -2
    elif expression == "happy":
        opening, dy = .70, -11
    elif expression == "wink":
        left = .07
    elif expression == "blink":
        opening = .07
    if touch:
        dx = max(-28, min(28, (touch[0] - 206) / 5))
        dy = max(-27, min(27, (touch[1] - 190) / 5))
    return dx, dy, opening, left


def eyes(expression="idle", direction=0, touch=None, caption=(), *, shape=None, now=0):
    image = Image.new("RGB", (SIZE, SIZE), BACKGROUND)
    draw = ImageDraw.Draw(image)
    dx, dy, opening, left = shape if shape is not None else pose(expression, direction, touch, now)
    light, shade, accent = {
        "pressed": ("#fff3cb", "#f5ad65", "#ffd48d"),
        "thinking": ("#e6ddff", "#ab91f8", "#c4b3ff"),
    }.get(expression, ("#ddfff6", "#68d9ba", MINT))
    for index, center in enumerate((124, 288)):
        height = max(4, round(69 * opening * (left if index == 0 else 1)))
        top, bottom = 190 - height, 190 + height
        eye = (center - 64, top, center + 64, bottom)
        draw.rounded_rectangle(eye, min(48, height), fill=shade)
        draw.rounded_rectangle((eye[0] + 3, top + 1, eye[2] - 3, bottom - min(9, height // 3)),
                               min(46, height - 1), fill=light)
        pupil = min(32, height - 9)
        if pupil < 8:
            continue
        px = center + round(dx)
        limit = max(0, height - pupil - 8)
        py = 190 + round(max(-limit, min(limit, dy)))
        draw.ellipse((px - pupil, py - pupil, px + pupil, py + pupil), fill="#173d43")
        core = pupil - 5
        draw.ellipse((px - core, py - core, px + core, py + core), fill="#07151d")
        if pupil > 17:
            draw.ellipse((px - 17, py - 20, px - 2, py - 5), fill="#ffffff")
            draw.ellipse((px + 10, py + 9, px + 16, py + 15), fill=accent)
    if expression in ("happy", "touch", "wink"):
        for center in (76, 336):
            draw.rounded_rectangle((center - 15, 267, center + 15, 276), 4, fill="#ff8fa3")
    if expression == "speaking":
        for index in range(5):
            height = round(5 + (20 - abs(index - 2) * 5) * abs(math.sin(now * 7 - index * .62)))
            x = 180 + 12 * index
            draw.rounded_rectangle((x, 282 - height // 2, x + 5, 282 + height // 2), 3, fill=accent)
    elif expression == "thinking":
        for index in range(3):
            lift = 5 if index == direction else 0
            x = 184 + index * 18
            draw.ellipse((x, 279 - lift, x + 8, 287 - lift),
                         fill=accent if lift else "#4c416b")
    elif expression == "pressed":
        width = 9 + round(6 * (1 + math.sin(now * 5)))
        draw.ellipse((206 - width, 279 - width, 206 + width, 279 + width), outline=accent, width=2)
        draw.ellipse((201, 274, 211, 284), fill=accent)
    elif expression == "happy":
        draw.arc((186, 258, 226, 287), 12, 168, fill=accent, width=4)
    else:
        draw.rounded_rectangle((197, 276, 215, 281), 3, fill="#3d8178")
    for index, line in enumerate(caption):
        draw.text((206, 312 + 25 * index), line, font=caption_font(),
                  fill="#eafbf5", anchor="mm")
    return image


@lru_cache(maxsize=1)
def caption_font():
    return ImageFont.truetype(FONT, 20)


def draw_settings(values, selected):
    frame = Image.new("RGB", (SIZE, SIZE), BACKGROUND)
    draw = ImageDraw.Draw(frame)
    font = caption_font()
    draw.text((206, 66), "设置", anchor="mm", font=font, fill=MINT)
    for index, (key, name, _, _) in enumerate(SETTINGS):
        y = 113 + index * 97
        value = values[key]
        draw.rounded_rectangle((66, y, 346, y + 79), 18, fill="#142832",
                               outline=MINT if selected == index else "#304853", width=2)
        draw.text((88, y + 24), name, anchor="lm", font=font, fill="#eafbf5")
        draw.text((322, y + 24), f"{value}%", anchor="rm", font=font, fill=MINT)
        draw.rounded_rectangle((88, y + 49, 322, y + 60), 5, fill="#324953")
        if value:
            draw.rounded_rectangle((88, y + 49, 88 + round(234 * value / 100), y + 60),
                                   5, fill=MINT)
    draw.text((206, 329), "点选项目 · 转滚轮调节", anchor="mm", font=font, fill="#9bb4ba")
    draw.rounded_rectangle((156, 356, 256, 391), 17, fill="#234049")
    draw.text((206, 373), "返回", anchor="mm", font=font, fill="#eafbf5")
    return frame


def settings_hit(x, y):
    if 139 <= x <= 273 and 350 <= y <= 400:
        return "back", None
    if 62 <= x <= 350:
        for index in range(len(SETTINGS)):
            offset = y - (113 + index * 97)
            if 0 <= offset <= 79:
                value = round((x - 88) * 100 / 234) if offset >= 45 else None
                return index, value
    return None, None


def change_setting(organ, values, selected, value):
    key, _, capability, minimum = SETTINGS[selected]
    value = min(100, max(minimum, value))
    if values[key] != value:
        invoke(organ, capability, {"percent": value})
        values[key] = value


def pages(text):
    from textwrap import wrap

    lines = [line for part in text.splitlines() for line in wrap(part, width=12)]
    return [tuple(lines[i:i + 3]) for i in range(0, len(lines), 3)]


def invoke(organ, capability, arguments):
    payload = json.dumps({"organ_id": organ, "capability": capability, "arguments": arguments})
    request = Request("http://127.0.0.1:8767/v1/commands/invoke_capability", payload.encode(),
                      {"Content-Type": "application/json", "X-Spinal-Command": "1"})
    with urlopen(request, timeout=65) as response:
        return json.load(response)["output"]


def draw_frame(organ, old, new):
    arguments = {}
    capability = "display.image@1"
    if old is not None:
        box = ImageChops.difference(old, new).getbbox()
        if box is None:
            return
        # The SPD2010 panel requires both horizontal window boundaries aligned to four pixels.
        left, top, right, bottom = box
        left = left // 4 * 4
        right = (right + 3) // 4 * 4
        new = new.crop((left, top, right, bottom))
        arguments = {"x": left, "y": top}
        capability = "display.patch@1"
    encoded = BytesIO()
    new.save(encoded, "PNG")
    arguments["image_base64"] = base64.b64encode(encoded.getvalue()).decode()
    return invoke(organ, capability, arguments)


class VoiceRequestError(Exception):
    def __init__(self, stage, caption):
        super().__init__(stage)
        self.caption = caption


VOICE_ERRORS = (OSError, ValueError, KeyError, subprocess.SubprocessError)


def voice_request(organ, recording, executable, session, speak_sentence, home_ai=None):
    start = time.monotonic()
    try:
        audio = invoke(organ, "audio.utterance@1", {"recording": recording})
    except VOICE_ERRORS as error:
        raise VoiceRequestError("recording", "录音读取失败") from error
    captured = time.monotonic()
    if home_ai:
        try:
            text = home_ai.transcribe(base64.b64decode(audio["wav_base64"]))
        except VOICE_ERRORS as error:
            raise VoiceRequestError("transcription", "语音转写失败") from error
        if not text:
            raise VoiceRequestError("transcription_empty", "没听清，请重说")
        try:
            answer = home_ai.chat(text)
        except VOICE_ERRORS as error:
            raise VoiceRequestError("chat", "AI 对话失败") from error
        speak_sentence(answer)
        return answer
    try:
        speech = invoke("mac-speech-understanding", "speech.transcribe@1", audio)
        text = speech["text"].strip()
    except VOICE_ERRORS as error:
        raise VoiceRequestError("transcription", "语音转写失败") from error
    if not text:
        with wave.open(BytesIO(base64.b64decode(audio["wav_base64"])), "rb") as clip:
            samples = array("h", clip.readframes(clip.getnframes()))
            if sys.byteorder != "little":
                samples.byteswap()
            duration = round(len(samples) * 1000 / clip.getframerate())
            peak = max(map(abs, samples), default=0)
            print(f"Watcher mic: {duration} ms, peak {peak}/32768", flush=True)
        raise VoiceRequestError("transcription_empty", "没听清，请重说")
    try:
        transcribed = time.monotonic()
        first_sentence = None

        def enqueue(sentence):
            nonlocal first_sentence
            if first_sentence is None:
                first_sentence = time.monotonic()
                print(f"Voice first sentence: {first_sentence - start:.2f}s after recording event", flush=True)
            speak_sentence(sentence)

        answer = stream_reply(session, text, enqueue)
        if answer is None:
            answer = ask(executable, session, recording, text, source="Watcher 滚轮语音")
            enqueue(answer)
        print(f"Voice timing: fetch {captured - start:.2f}s, "
              f"ASR {transcribed - captured:.2f}s, OpenClaw {time.monotonic() - transcribed:.2f}s",
              flush=True)
        return answer
    except VOICE_ERRORS as error:
        raise VoiceRequestError("openclaw", "OpenClaw 请求失败") from error


def speak(organ, text):
    if not text.strip():
        return
    with TemporaryDirectory(prefix="watcher-tts-") as folder:
        aiff = str(Path(folder) / "reply.aiff")
        wav = Path(folder) / "reply.wav"
        subprocess.run(["/usr/bin/say", "-v", "Tingting", "-r", "220", "-o", aiff, "-f", "-"],
                       input=text, text=True, check=True, timeout=60, capture_output=True)
        subprocess.run(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1",
                        aiff, str(wav)], capture_output=True, check=True, timeout=15)
        with wave.open(str(wav), "rb") as source:
            play_wav(organ, source)


def play_home_ai(organ, text, home_ai):
    wav = BytesIO()
    with wave.open(wav, "wb") as destination:
        destination.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        destination.writeframes(home_ai.synthesize(text))
    wav.seek(0)
    with wave.open(wav, "rb") as source:
        play_wav(organ, source)


def play_wav(organ, source):
    total_ms = 0
    # Keep each request within audio.play@1's 12-second limit.
    while source.tell() < source.getnframes():
        remaining = source.getnframes() - source.tell()
        frames = min(remaining, source.getframerate() * 12)
        if 0 < remaining - frames < 16:
            frames -= 16
        packet = BytesIO()
        with wave.open(packet, "wb") as chunk:
            chunk.setparams(source.getparams())
            chunk.writeframes(source.readframes(frames))
        encoded = base64.b64encode(packet.getvalue()).decode()
        for attempt in range(4):
            try:
                output = invoke(organ, "audio.play@1", {"wav_base64": encoded})
                break
            except HTTPError as error:
                # Offline is rejected before playback. Never replay a
                # clip after an ambiguous timeout or upstream error.
                if error.code != 503 or attempt == 3:
                    raise
                error.close()
                time.sleep(.6 * (attempt + 1))
        total_ms += output["duration_ms"]
    print(f"Watcher playback acknowledged {total_ms} ms", flush=True)


def queue_voice_reply(organ, recording, executable, session, speech, home_ai):
    try:
        return voice_request(organ, recording, executable, session, speech.put, home_ai)
    finally:
        speech.put(None)


def play_queued_reply(organ, speech, started, home_ai):
    while (sentence := speech.get()) is not None:
        started.set()
        if home_ai:
            play_home_ai(organ, sentence, home_ai)
        else:
            speak(organ, sentence)


def run(organ, executable, session, home_ai=None):
    cursor = {"cursor": None, "session": None}
    previous = None
    last_logged = None
    current = ("idle", 0, None)
    until = 0.0
    last_frame_at = time.monotonic()
    shape = pose("idle", 0, None, last_frame_at)
    blink_at = last_frame_at + 4
    held = False
    awaiting_audio = 0.0
    replies = []
    page = 0
    worker = ThreadPoolExecutor(max_workers=2)
    pending = None
    playback = None
    speech_started = Event()
    menu = None
    selected = 0
    while True:
        try:
            batch = invoke(organ, "input.events@1", cursor)
            cursor = {key: batch[key] for key in cursor}
            now = time.monotonic()
            if batch["reset"]:
                previous = None
                current = ("idle", 0, None)
                until = 0
                held = False
                awaiting_audio = 0
                menu = None
            if now >= until:
                current = ("idle", 0, None)
            if awaiting_audio and now >= awaiting_audio:
                awaiting_audio = 0
                replies = [("录音未送达", "请按住滚轮重试")]
                page = 0
            if pending is not None and pending.done():
                page = 0
                try:
                    replies = pages(pending.result())
                    print("AI replied" if home_ai else "OpenClaw replied", flush=True)
                    current = ("happy", 0, None)
                    until = now + .45
                except VoiceRequestError as error:
                    replies = [(error.caption,)]
                    cause = error.__cause__
                    detail = f" ({type(cause).__name__})" if cause else ""
                    print(f"Voice request failed at {error}{detail}", flush=True)
                pending = None
            if playback is not None and playback.done():
                try:
                    playback.result()
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                    print(f"Watcher playback failed: {type(error).__name__}", flush=True)
                playback = None
            for event in [] if batch["reset"] else batch["events"]:
                if menu is not None and event["kind"] == "wheel":
                    key = SETTINGS[selected][0]
                    change_setting(organ, menu, selected, menu[key] + event["delta"] * 5)
                    continue
                if event["kind"] == "touch":
                    if menu is not None:
                        if event["phase"] == 2:
                            hit, value = settings_hit(event["x"], event["y"])
                            if hit == "back":
                                menu = None
                            elif hit is not None:
                                selected = hit
                                if value is not None:
                                    change_setting(organ, menu, selected, value)
                        continue
                    left, top, right, bottom = MENU_ENTRY
                    if left - 10 <= event["x"] <= right + 10 and top - 4 <= event["y"] <= bottom:
                        if event["phase"] == 2 and not (held or pending or playback or awaiting_audio):
                            menu = invoke(organ, "device.settings@1", {})
                            selected = 0
                        continue
                if event["kind"] == "button":
                    if event["pressed"] and pending is None and playback is None:
                        menu = None
                        held = True
                        replies = []
                        page = 0
                    elif held:
                        held = False
                        awaiting_audio = now + 20
                elif event["kind"] == "voice" and awaiting_audio and not pending:
                    awaiting_audio = 0
                    if event["recording"]:
                        speech = Queue()
                        speech_started.clear()
                        pending = worker.submit(queue_voice_reply, organ, event["recording"], executable, session, speech, home_ai)
                        playback = worker.submit(play_queued_reply, organ, speech, speech_started, home_ai)
                        print("Voice request started", flush=True)
                    else:
                        replies = [("说话时间太短", "请按住滚轮重试")]
                elif event["kind"] == "wheel":
                    direction = 1 if event["delta"] > 0 else -1
                    page = max(0, min(len(replies) - 1, page + direction))
                    current = ("look", direction, None)
                    until = now + 1.0
                elif event["kind"] == "touch":
                    current = (("touch", 0, (event["x"], event["y"])) if event["phase"] != 2
                               else ("wink", 0, None))
                    until = now + (0.25 if event["phase"] == 2 else 0.9)
            if current[0] == "idle" and now >= blink_at:
                current = ("blink", 0, None)
                until = now + 0.19
                blink_at = now + 4 + math.sin(now) * .9
            presentation = current
            if playback is not None and speech_started.is_set():
                presentation = ("speaking", 0, None)
            elif pending is not None or awaiting_audio:
                presentation = ("thinking", int(now * 1.5) % 3, None)
            elif held:
                presentation = ("pressed", 0, None)
            caption = ("聆听中",) if held else replies[page] if replies else ()
            target = pose(*presentation, now)
            weight = 1 - math.exp(-max(.01, now - last_frame_at) / .075)
            shape = tuple(old + (new - old) * weight for old, new in zip(shape, target))
            last_frame_at = now
            if menu is None:
                frame = eyes(*presentation, caption=caption, shape=shape, now=now)
                if not (held or pending or playback or awaiting_audio):
                    draw = ImageDraw.Draw(frame)
                    draw.rounded_rectangle(MENU_ENTRY, 12, fill="#142832")
                    draw.text((206, 391), "设置", anchor="mm", font=caption_font(), fill=MINT)
            else:
                frame = draw_settings(menu, selected)
            updated = draw_frame(organ, previous, frame)
            if updated is not None and presentation != last_logged:
                last_logged = presentation
                print(f"{presentation[0]} {updated['width']}x{updated['height']}", flush=True)
            previous = frame
        except (OSError, ValueError, KeyError) as error:
            previous = None
            print(f"Watcher unavailable: {type(error).__name__}", flush=True)
            time.sleep(1)
        time.sleep(max(.005, .083 - (time.monotonic() - last_frame_at)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--organ", default="sensecap-watcher")
    parser.add_argument("--openclaw", default=default_openclaw())
    parser.add_argument("--session", default="agent:watcher:voice")
    parser.add_argument("--home-ai", action="store_true", help="Use the Home AI API for voice chat")
    parser.add_argument("--preview", help="Save the idle face as a PNG")
    args = parser.parse_args()
    if args.preview:
        eyes().save(args.preview)
    else:
        home_ai = None
        if args.home_ai:
            key = os.environ.get("AI_API_KEY")
            if not key or not shutil.which("ffmpeg"):
                parser.error("--home-ai requires AI_API_KEY and ffmpeg")
            home_ai = HomeAI(key)
        run(args.organ, args.openclaw, args.session, home_ai)
