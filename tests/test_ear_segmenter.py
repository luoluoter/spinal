"""ear VAD 分段器单测:静音/语音/静音 → 恰好一段;极短咔哒被丢弃。"""
import math
import unittest

import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "ear"))

from segmenter import Segmenter, rms16  # noqa: E402


def tone_20ms(freq=440, amp=8000):
    out = bytearray()
    for i in range(320):
        out += int(amp * math.sin(2 * math.pi * freq * i / 16000)).to_bytes(
            2, "little", signed=True)
    return bytes(out)


SIL = bytes(640)


class TestSegmenter(unittest.TestCase):
    def setUp(self):
        self.seg = Segmenter(speech_threshold=2000, silence_ms=600, min_speech_ms=400)

    def test_two_utterances(self):
        segs = []
        segs += self.seg.feed(SIL * 20)
        for _ in range(30):  # 600ms 语音
            segs += self.seg.feed(tone_20ms())
        segs += self.seg.feed(SIL * 40)  # 800ms 静音 → 切段
        segs += self.seg.feed(SIL * 20)
        for _ in range(25):  # 500ms 语音
            segs += self.seg.feed(tone_20ms())
        segs += self.seg.feed(SIL * 60)
        self.assertEqual(len(segs), 2)
        self.assertGreater(rms16(tone_20ms()), 3000)

    def test_click_ignored(self):
        for _ in range(3):  # 60ms 咔哒
            self.seg.feed(tone_20ms())
        for _ in range(50):  # 1s 静音
            self.seg.feed(SIL)
        self.assertFalse(self.seg.state == "speech")
        self.assertEqual(self.seg.buf, bytearray())

    def test_chunk_size_independent(self):
        """任意块大小都计时正确(20ms 块与 800ms 块混喂,结果一致)。"""
        segs = []
        segs += self.seg.feed(SIL * 20)
        segs += self.seg.feed(tone_20ms() * 30)
        segs += self.seg.feed(SIL * 40)
        self.assertEqual(len(segs), 1)


if __name__ == "__main__":
    unittest.main()
