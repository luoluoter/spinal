from io import BytesIO
from unittest import TestCase
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image

from body.client import PIXEL_BUDGET, rle16
from lcd_display import LCDDisplay, decode_lcd_png


class LCDDisplayTest(TestCase):
    def test_decode_dimensions_and_rgb565(self):
        png = BytesIO()
        Image.new("RGB", (320, 172), (255, 0, 0)).save(png, format="PNG")
        self.assertEqual(int(decode_lcd_png(png.getvalue())[0, 0]), 0xf800)
        png = BytesIO()
        Image.new("RGB", (10, 10)).save(png, format="PNG")
        with self.assertRaisesRegex(ValueError, "320"):
            decode_lcd_png(png.getvalue())

    def test_acknowledged_frame_followed_by_dirty_rect_and_static_keepalive(self):
        body = MagicMock()
        body.canvas.return_value = [42]
        display = LCDDisplay(body)
        pixels = np.arange(172 * 320, dtype="<u2").reshape(172, 320)
        with patch("lcd_display.time.sleep"):
            display.draw(pixels)
        body.begin_frame.assert_called_once_with(320, 172)
        body.end_frame.assert_called_once()
        body.drain_rets.assert_called_once_with([42], timeout=1)
        covered = np.zeros(pixels.shape, dtype=bool)
        for index, call in enumerate(body.canvas.call_args_list):
            x, y, width, height, data = call.args
            tile = covered[y:y + height, x:x + width]
            if index:
                self.assertTrue(tile.any())
            self.assertLessEqual(len(rle16(data) if call.kwargs["codec"] else data), PIXEL_BUDGET)
            self.assertTrue(call.kwargs["batch"])
            tile[:] = True
        self.assertTrue(covered.all())
        changed = pixels.copy()
        changed[30:32, 40:43] = 0xffff
        body.reset_mock()
        display.draw(changed)
        body.begin_frame.assert_called_once_with(320, 172)
        body.canvas.assert_called_once_with(40, 30, 3, 2, b"\xff" * 12, codec=1, batch=True)
        body.end_frame.assert_called_once()
        body.drain_rets.assert_called_once_with([42], timeout=1)
        body.reset_mock()
        display.draw(changed.copy())
        body.canvas.assert_called_once_with(0, 0, 1, 1, b"\x00\x00", codec=1, batch=True)
