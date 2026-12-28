"""Otter transcription and reply on the inference host."""
from functools import lru_cache
import json
import os
from threading import Lock
from urllib.request import Request, urlopen

from apps.ear.stt import EarSTT

_inference = Lock()


def enabled():
    return bool(os.environ.get("BODY_PET_STT_MODEL") and os.environ.get("BODY_PET_CHAT_MODEL"))


@lru_cache(maxsize=1)
def recognizer(path):
    return EarSTT(path, language="zh")


def transcribe(pcm):
    with _inference:
        return recognizer(os.environ["BODY_PET_STT_MODEL"]).transcribe_pcm(pcm)


def reply(pcm):
    return chat(transcribe(pcm))


def chat(text):
    if not text:
        return "没听清"
    with _inference:
        request = Request("http://127.0.0.1:11434/api/chat", data=json.dumps({
            "model": os.environ["BODY_PET_CHAT_MODEL"],
            "stream": False,
            "messages": [
                {"role": "system", "content": "你是桌上的电子宠物。只输出简体中文回复，最多10个字，无标点。先想能否只用一个字：肯定用“嗯”，否定用“不”，同意用“好”，询问是否喜欢可用“爱”。只有一个字无法答清时才增加字数。"},
                {"role": "user", "content": text[:500]},
            ],
            "options": {"num_predict": 24, "temperature": 0.2},
        }).encode(), headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=45) as response:
            content = json.load(response)["message"]["content"].strip()
        short = "".join(content.split()).strip("。！？，、!?,.\"“”")
        common = {"是的": "嗯", "好的": "好", "可以": "行", "非常喜欢": "爱",
                  "很喜欢": "爱", "当然喜欢": "爱", "没问题": "行", "知道了": "嗯"}
        return (common.get(short, short)[:10] or "嗯")
