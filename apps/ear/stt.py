"""stt.py — 本地 STT 引擎封装(faster-whisper,CPU int8)。

引擎与模型都在本机(faster-whisper 1.2.1 + Systran/faster-whisper-base 已缓存)。
首次调用加载模型(~3-5s),之后常驻。输入 = 16k/16bit/mono PCM 字节。
"""

import io
import os
import wave


class EarSTT:
    def __init__(self, model_size="base", language=None, cpu_threads=4):
        from faster_whisper import WhisperModel  # 延迟导入:不用 STT 的场景零开销

        self.language = language  # None = 自动检测;zh/en 明确指定更快更稳
        self.model = WhisperModel(
            model_size, device="cpu", compute_type="int8", cpu_threads=cpu_threads
        )

    def transcribe_pcm(self, pcm: bytes) -> str:
        """16k/16bit/mono PCM → 文本。静音/极短返回空串。
        直接喂 float32 数组:绕开 PyAV 文件解码(本机 av 版本与 fw 1.2.1 不兼容),
        也省一次磁盘写读。"""
        import array
        import numpy as np

        a = array.array("h")
        a.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
        audio = (np.asarray(a, dtype=np.float32)) / 32768.0
        segs, _info = self.model.transcribe(audio, language=self.language, vad_filter=False)
        return "".join(s.text for s in segs).strip()

    def transcribe_wav(self, path: str) -> str:
        """WAV 路径版(测试/调试;要求 16k/16bit/mono)。"""
        import wave

        with wave.open(path, "rb") as w:
            assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2), \
                "需要 16k/16bit/mono"
            return self.transcribe_pcm(w.readframes(w.getnframes()))

    @staticmethod
    def _write_wav(pcm: bytes) -> str:
        path = "/tmp/ear_utt.wav"
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm)
        return path


def wav_bytes_to_pcm(wav_path: str) -> bytes:
    """工具:WAV(16k/16bit/mono)→ 裸 PCM(调试/测试用)。"""
    with wave.open(wav_path, "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, \
            "需要 16k/16bit/mono"
        return w.readframes(w.getnframes())
