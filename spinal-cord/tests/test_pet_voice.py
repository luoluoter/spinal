import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from lcd_input import LCDInput


class LCDInputTest(unittest.TestCase):
    def test_touch_and_voice_end_after_more_than_one_second(self):
        player = LCDInput()
        body = SimpleNamespace(_touches=[(44, 90, 0)], _audios=[], audio_ctrl=Mock(), drain_buttons=Mock(return_value=[]))
        player.start()
        player.service(body)
        self.assertEqual(player.take_touches(), [(44, 90, 0)])
        self.assertEqual(player.take_touches(), [])
        quiet = struct.pack("<h", 220) * 320
        speech = struct.pack("<h", 900) * 320
        body._audios.extend([quiet] * 6 + [speech] * 6 + [quiet] * 50)
        player.service(body)
        self.assertTrue(player.listening())
        self.assertIsNone(player.result())
        body._audios.append(quiet)
        player.service(body)
        self.assertFalse(player.listening())
        self.assertIn(speech, player.result())
        self.assertEqual([call.args for call in body.audio_ctrl.call_args_list], [(True,), (False,)])
