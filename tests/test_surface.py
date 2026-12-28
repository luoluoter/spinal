"""test_surface — host-side SDK framebuffer:色彩锚点/裁剪/线格式。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "sdk", "py"))

from body.surface import Surface, clip, rgb565  # noqa: E402


class SurfaceTest(unittest.TestCase):
    def test_rgb565_anchors(self):
        self.assertEqual(rgb565(0, 0, 0), 0x0000)
        self.assertEqual(rgb565(255, 255, 255), 0xFFFF)
        self.assertEqual(rgb565(216, 168, 87), 0xDD4A)  # 木板色手算锚点

    def test_clip(self):
        self.assertEqual(clip(-2, -2, 5, 5, 10, 10), (0, 0, 3, 3))
        self.assertEqual(clip(8, 8, 5, 5, 10, 10), (8, 8, 2, 2))
        self.assertEqual(clip(-5, 0, 3, 3, 10, 10), (0, 0, -2, 3))  # 全出界→负宽

    def test_fill_and_rect_bytes_row_major_le(self):
        s = Surface(4, 2)
        s.set(0, 0, 0xBEEF)
        b = s.rect_bytes(0, 0, 4, 2)
        self.assertEqual(len(b), 16)
        self.assertEqual(b[:4], b"\xef\xbe\x00\x00")  # 小端低字节在前

    def test_get_bounds_symmetric_with_set(self):
        s = Surface(4, 4)
        s.fill(0, 0, 4, 4, 0x1234)
        self.assertEqual(s.get(0, 0), 0x1234)
        self.assertEqual(s.get(-1, 0), 0)
        self.assertEqual(s.get(4, 0), 0)
        self.assertEqual(s.get(0, 4), 0)


if __name__ == "__main__":
    unittest.main()
