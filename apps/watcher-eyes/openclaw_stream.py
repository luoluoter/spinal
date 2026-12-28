"""Read the local OpenClaw Gateway's assistant text stream."""
import json
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

SENTENCE = re.compile(r"[。！？!?；;\n]+|(?<!\d)\.(?=\s|$)")
PAUSE = re.compile(r"[，、,：:]")
LOCAL_HTTP = build_opener(ProxyHandler({}))


def stream_reply(session, text, speak_sentence):
    config = json.loads((Path.home() / ".openclaw/openclaw.json").read_text())
    gateway = config["gateway"]
    auth = gateway["auth"]
    token = auth.get("token")
    if gateway.get("bind") != "loopback" or not isinstance(token, str) or not token:
        raise ValueError("Watcher streaming needs a token-authenticated loopback gateway")
    data = {
        "model": "openclaw/watcher",
        "stream": True,
        "messages": [
            {"role": "system", "content": "这是 Watcher 滚轮语音请求。用简洁中文回答，先说结论，使用完整短句。用户让你看眼前、看桌面或描述可见外观时，先用 watcher_vision__look（query 填用户要看的内容）拍摄并分析新照片，依据工具返回回答。视觉工具返回太暗或失败时直接说明，禁止补写画面细节。"},
            {"role": "user", "content": text},
        ],
    }
    request = Request(
        f"http://127.0.0.1:{int(gateway['port'])}/v1/chat/completions",
        json.dumps(data).encode(),
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
         "X-OpenClaw-Session-Key": session},
    )
    try:
        response = LOCAL_HTTP.open(request, timeout=120)
    except HTTPError as error:
        if error.code in (404, 405):
            return None
        raise
    answer = []
    unsaid = ""
    finished = False
    sent_first = False
    with response:
        for line in response:
            if not line.startswith(b"data:"):
                continue
            event = line[5:].strip()
            if event == b"[DONE]":
                finished = True
                break
            frame = json.loads(event)
            if "error" in frame:
                raise ValueError("OpenClaw stream returned an error")
            for choice in frame.get("choices", []):
                delta = choice.get("delta", {}).get("content")
                if isinstance(delta, str):
                    answer.append(delta)
                    unsaid += delta
                minimum = 16 if sent_first else 8
                boundary = next((m.end() for m in SENTENCE.finditer(unsaid)
                                 if len(unsaid[:m.end()].strip()) >= minimum), None)
                if not sent_first and len(unsaid.strip()) >= 22:
                    pause = next((m.end() for m in PAUSE.finditer(unsaid[:36])
                                  if len(unsaid[:m.end()].strip()) >= 10), None)
                    if pause is not None and (boundary is None or pause < boundary):
                        boundary = pause
                if boundary is not None:
                    speak_sentence(unsaid[:boundary].strip())
                    unsaid = unsaid[boundary:]
                    sent_first = True
    result = "".join(answer).strip()
    if not finished or not result:
        raise ValueError("OpenClaw stream ended without a complete reply")
    if unsaid.strip():
        speak_sentence(unsaid.strip())
    return result
