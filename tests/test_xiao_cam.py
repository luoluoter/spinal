from unittest import TestCase
from unittest.mock import patch

from body.xiao_cam import capture_usb_jpeg


class XIAOCamTest(TestCase):
    def test_serial_capture_waits_for_a_complete_jpeg(self):
        jpeg = b"\xff\xd8" + b"x" * 110 + b"\xff\xd9"
        with patch("body.xiao_cam.serial.Serial") as serial:
            port = serial.return_value.__enter__.return_value
            port.read.side_effect = [b"boot\nFR", b"AME 114\n" + jpeg[:17], jpeg[17:]]
            self.assertEqual(capture_usb_jpeg("/dev/camera"), jpeg)
            self.assertEqual(port.port, "/dev/camera")
            port.open.assert_called_once()
