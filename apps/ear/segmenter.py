"""segmenter.py — 语音活动检测(VAD)分段器:把连续 PCM 流切成"一句话"。

纯算法,零依赖,可宿主单测。输入 = 16k/16bit/mono 的 PCM 块(任意大小),
输出 = 完整语句的字节段。规则(全部可调):
  - 块 RMS > speech_threshold  → 疑似说话
  - 连续 speech 且总时长 ≥ min_speech_ms → 确认成句
  - 之后 RMS < threshold 持续 silence_ms → 语句结束,产出
  - 语句最长 max_ms,防止环境噪声把段拖到无限长
  - 结尾附 silence_ms 的静音(给 STT 留尾音,否则最后一个字会被截)
"""

CHUNK_MS = 20  # 与固件 mic 缓冲一致(320 样本 @16k)


def rms16(pcm: bytes) -> int:
    """16bit LE PCM 块的 RMS。空块返回 0。"""
    import array

    a = array.array("h")
    a.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if not a:
        return 0
    acc = 0
    for s in a:
        acc += s * s
    return int((acc / len(a)) ** 0.5) if a else 0


class Segmenter:
    def __init__(self, speech_threshold=2000, silence_ms=600, min_speech_ms=400,
                 max_ms=20000, tail_ms=300, pre_ms=1500):
        self.threshold = speech_threshold
        self.silence_ms = silence_ms
        self.min_speech_ms = min_speech_ms
        self.max_ms = max_ms
        self.tail_ms = tail_ms
        self.pre_max = int(pre_ms * 32)  # 16k*2B = 32B/ms:说话前的上下文窗口
        self._reset()

    def _reset(self):
        self.state = "idle"
        self.buf = bytearray()
        self.speech_ms = 0
        self.silence_run = 0
        self.total_ms = 0
        self.pre = bytearray()  # 窗口轮转:句前上下文,随新句种子进段

    def feed(self, pcm: bytes):
        """喂一块 PCM。时长按实际字节数算(16k/16bit → 2B/ms),块大小不限。
        产出:list[bytes](0 或 1 条完整语句)。"""
        out = []
        level = rms16(pcm)
        speaking = level > self.threshold
        chunk_ms = max(1, round(len(pcm) / 2 / 16000 * 1000))

        if self.state == "idle":
            self.pre += pcm
            if len(self.pre) > self.pre_max:
                del self.pre[:len(self.pre) - self.pre_max]
            if speaking:
                self.state = "speech"
                self.buf = bytes(self.pre) + bytes(pcm)  # 窗口轮转:句前 1.5s 一并进段
                self.speech_ms = chunk_ms
                self.total_ms = chunk_ms
                self.pre = bytearray()
        elif self.state == "speech":
            self.buf += pcm
            self.total_ms += chunk_ms
            if speaking:
                self.speech_ms += chunk_ms
                self.silence_run = 0
            else:
                self.silence_run += chunk_ms
            end = self.silence_run >= self.silence_ms or self.total_ms >= self.max_ms
            if end:
                # 静音窗一到就结算:够 min_speech 出段,不够(咔哒/环境噪声)直接丢弃
                if self.speech_ms >= self.min_speech_ms:
                    out.append(bytes(self.buf + bytes(self.tail_ms)))  # 尾音垫
                self._reset()
        return out
