"""Offline gesture and pixel tests for the image viewer."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/imgview"))
import imgview
from gestures import GestureTracker


class GestureTest(unittest.TestCase):
    def setUp(self):
        self.g = GestureTracker()
        self.t = 100.0

    def feed(self, x, y, phase):
        self.t += 0.1
        return self.g.feed(x, y, phase, self.t)

    def kinds(self, x, y, phase):
        return [a[0] for a in self.feed(x, y, phase)]

    def test_single_tap(self):
        acts = self.kinds(160, 80, 0) + self.kinds(160, 80, 2)
        self.assertIn("tap", acts)
        self.assertNotIn("double_tap", acts)

    def test_double_tap(self):
        self.feed(160, 80, 0)
        self.feed(160, 80, 2)
        self.t += 0.2  # 间隔 < 450ms
        acts = self.kinds(161, 81, 0) + self.kinds(161, 81, 2)
        self.assertIn("double_tap", acts)

    def test_drag_pan(self):
        self.feed(100, 80, 0)
        acts = []
        for i in range(4):
            acts += self.feed(100 + (i + 1) * 5, 80, 1)
        self.feed(120, 80, 2)
        pans = [a for a in acts if a[0] == "pan"]
        self.assertTrue(pans, "拖动应产生 pan 动作")
        total_dx = sum(a[1] for a in pans)
        self.assertAlmostEqual(total_dx, 20, delta=2)

    def test_pinch_zoom_in(self):
        # 两指:第一指落在 130,第二指落在 190(60px 间距)
        self.feed(130, 80, 0)
        self.feed(190, 80, 0)
        acts = self.feed(120, 80, 1) + self.feed(200, 80, 1)
        zooms = [a for a in acts if a[0] == "zoom"]
        self.assertTrue(zooms, "张开双指应产生 zoom")
        self.assertGreater(zooms[-1][1], 1.1)

    def test_third_finger_ignored(self):
        self.feed(100, 80, 0)
        self.feed(200, 80, 0)   # 第二指成立
        acts = self.feed(300, 80, 0)   # 第三指:忽略
        self.assertEqual(acts, [])


class ViewportTest(unittest.TestCase):
    def render(self, **state):
        image = Image.new("RGB", (800, 200), "red")
        image.paste("blue", (400, 0, 800, 200))
        with patch.object(imgview, "IMG", image), patch.object(imgview, "THUMB", [image.resize((400, 100))]), \
                patch.dict(imgview.ST, state):
            return imgview.render_canvas()

    def test_fit_centers_wide_image(self):
        frame = self.render()
        self.assertEqual(frame.size, (320, 172))
        self.assertEqual(frame.getpixel((40, 45)), (8, 10, 16))
        self.assertEqual(frame.getpixel((40, 46)), (255, 0, 0))

    def test_fill_covers_display(self):
        frame = self.render(fill=True)
        self.assertEqual(frame.getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(frame.getpixel((319, 171)), (0, 0, 255))

    def test_thumb_coordinates_select_right_half(self):
        frame = self.render(cx=300, fw=160)
        self.assertEqual(frame.getpixel((40, 86)), (0, 0, 255))

    def test_pan_clips_at_image_edge(self):
        frame = self.render(cx=0, fw=200, fill=True)
        self.assertEqual(frame.getpixel((10, 86)), (255, 0, 0))


if __name__ == "__main__":
    unittest.main()
