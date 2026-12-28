import base64
from collections import deque
import importlib.util
from io import BytesIO
from pathlib import Path
import struct
from threading import Lock
import unittest
import wave
import zlib
from unittest.mock import patch

from PIL import Image

path = Path(__file__).resolve().parents[2] / "adapters/sensecap-watcher/server.py"
spec = importlib.util.spec_from_file_location("watcher_adapter", path)
watcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watcher)

flash_spec = importlib.util.spec_from_file_location("watcher_himax_flash", path.with_name("flash_himax.py"))
flash = importlib.util.module_from_spec(flash_spec)
flash_spec.loader.exec_module(flash)


class WatcherAdapterTests(unittest.TestCase):
    def test_image_is_centered_and_encoded_as_canvas_pixels(self):
        image = BytesIO()
        Image.new("RGB", (412, 206), (255, 0, 0)).save(image, format="PNG")
        canvas = watcher.rgb565(base64.b64encode(image.getvalue()))
        self.assertEqual(len(canvas), 412 * 412 * 2)
        self.assertEqual(struct.unpack_from("<H", canvas, 0), (0,))
        self.assertEqual(struct.unpack_from("<H", canvas, 103 * 412 * 2), (0xF800,))

    def test_canvas_uses_compressed_panel_order_only_when_advertised(self):
        device = watcher.WatcherBody.__new__(watcher.WatcherBody)
        watcher.Body.__init__(device)
        pixels = b"\x00\xf8" * (412 * 32)
        for mask, expected_count in [(1, 32), (5, 1)]:
            device.caps = (None, 0, 412, 412, mask)
            with patch.object(device, "_send_canvas") as send, patch.object(device, "drain_rets"):
                device.draw(pixels, 0, 0, 412, 32)
                self.assertEqual(send.call_count, expected_count)
                _, _, width, rows, codec, payload = send.call_args.args
                self.assertEqual(width, 412)
                if mask == 5:
                    self.assertEqual((rows, codec), (32, 2))
                    self.assertEqual(zlib.decompress(payload), b"\xf8\x00" * (412 * 32))
                else:
                    self.assertEqual((rows, codec, payload), (1, 0, pixels[:824]))

    def test_input_is_forwarded_between_canvas_acknowledgements(self):
        connection = watcher.Connection.__new__(watcher.Connection)
        connection.event_lock = Lock()
        connection.events = deque(maxlen=3)
        connection.cursor = 0
        connection.session = "test-session"
        device = watcher.WatcherBody.__new__(watcher.WatcherBody)
        watcher.Body.__init__(device)
        device.receive = connection.publish
        frames = [
            (watcher.FTYPE_EVENT, b"\x30" + struct.pack("<i", -4)),
            (watcher.FTYPE_EVENT, b"\x04\x01\x01"),
            (watcher.FTYPE_EVENT, b"\x02" + struct.pack("<HHB", 12, 34, 0)),
            (0x43, b"\x01" + struct.pack("<HB", 7, 0)),
        ]
        with patch.object(watcher.Body, "_recv_frame", side_effect=frames):
            self.assertEqual(device.drain_rets([7]), {7: 0})
        events = connection.read_events(0, "test-session")
        self.assertFalse(events["reset"])
        self.assertEqual([event["kind"] for event in events["events"]], ["wheel", "button", "touch"])
        self.assertEqual(events["events"][0]["delta"], -4)
        self.assertEqual(connection.read_events(3, "test-session")["events"], [])
        connection.publish("button", button="wheel", pressed=False)
        self.assertTrue(connection.read_events(0, "test-session")["reset"])

    def test_audio_is_available_once_after_a_complete_capture(self):
        connection = watcher.Connection.__new__(watcher.Connection)
        connection.event_lock = Lock()
        connection.events = deque(maxlen=3)
        connection.cursor = 0
        connection.session = "test-session"
        connection.audio = None
        device = watcher.WatcherBody.__new__(watcher.WatcherBody)
        device.recorded = connection.recorded
        device.pcm = None
        frames = [(watcher.FTYPE_EVENT, b"\x33")]
        frames.extend([(watcher.FTYPE_EVENT, b"\x34" + bytes(640))] * 15)
        frames.append((watcher.FTYPE_EVENT, b"\x35\x00"))
        with patch.object(watcher.Body, "_recv_frame", side_effect=frames):
            for _ in frames:
                device._recv_frame(1)
        event = connection.read_events(0, "test-session")["events"][0]
        self.assertEqual(event["kind"], "voice")
        data = connection.take_audio(event["recording"])
        with wave.open(BytesIO(base64.b64decode(data["wav_base64"]))) as wav:
            self.assertEqual((wav.getnchannels(), wav.getframerate(), wav.getnframes()), (1, 16000, 4800))
        with self.assertRaises(ValueError):
            connection.take_audio(event["recording"])

    def test_app_message_does_not_interrupt_the_sdk_frame_pump(self):
        device = watcher.WatcherBody.__new__(watcher.WatcherBody)
        watcher.Body.__init__(device)
        payload = b"\x3f\x01" + struct.pack("<I", 8) + b"ELF heartbeat"
        with patch.object(device, "receive", create=True) as publish:
            with patch.object(watcher.Body, "_recv_frame", return_value=(watcher.FTYPE_EVENT, payload)):
                device._pump(1)
        publish.assert_called_once_with("app_message", app="heartbeat", message_sequence=8, text="ELF heartbeat")

    def test_speaker_pcm_is_framed_and_acknowledged_in_order(self):
        device = watcher.WatcherBody.__new__(watcher.WatcherBody)
        watcher.Body.__init__(device)
        device.caps = (None, 3, 412, 412, 1)
        pcm = bytes(640) + b"\x12\x34"
        wav = BytesIO()
        with wave.open(wav, "wb") as output:
            output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            output.writeframes(pcm)
        decoded = watcher.decode_audio(base64.b64encode(wav.getvalue()))
        with patch.object(device, "_send_frame") as send, patch.object(device, "wait_ret", side_effect=[(1, 0), (2, 0)]) as ack:
            device.play(decoded)
        self.assertEqual([args.args for args in send.call_args_list], [
            (watcher.FTYPE_CMD, b"\x36\x01\x00" + pcm[:640]),
            (watcher.FTYPE_CMD, b"\x36\x02\x00" + pcm[640:]),
        ])
        self.assertEqual(ack.call_count, 2)

    def test_buffered_playback_declares_length_and_waits_for_completion(self):
        device = watcher.WatcherBody.__new__(watcher.WatcherBody)
        watcher.Body.__init__(device)
        device.caps = (None, 0x4003, 412, 412, 1)
        pcm = b"\x12\x34" * 322
        acknowledgements = []
        def capture_acks(seqs, *, timeout):
            acknowledgements.append((list(seqs), timeout))
        with patch.object(device, "_send_frame") as send, patch.object(device, "drain_rets", side_effect=capture_acks):
            device.play(pcm)
        self.assertEqual([call.args[1] for call in send.call_args_list], [
            struct.pack("<BHI", 0x3d, 1, len(pcm)),
            struct.pack("<BH", 0x36, 2) + pcm[:640],
            struct.pack("<BH", 0x36, 3) + pcm[640:],
        ])
        self.assertEqual(acknowledgements[-1][0], [3])
        self.assertGreater(acknowledgements[-1][1], 3)

    def test_camera_requires_matching_request_and_a_complete_jpeg(self):
        image = BytesIO()
        Image.new("RGB", (12, 8), "green").save(image, format="JPEG")
        raw = image.getvalue()
        device = watcher.WatcherBody.__new__(watcher.WatcherBody)
        watcher.Body.__init__(device)
        frames = [(watcher.FTYPE_EVENT, b"\x37" + struct.pack("<HIH", 1, len(raw), 0)),
                  (watcher.FTYPE_EVENT, b"\x38" + raw[:250]),
                  (watcher.FTYPE_EVENT, b"\x38" + raw[250:])]
        with patch.object(device, "_recv_frame", side_effect=frames), patch.object(device, "_send_frame") as send:
            output = device.snapshot()
        send.assert_called_once_with(watcher.FTYPE_CMD, b"\x37\x01\x00")
        self.assertEqual((output["width"], output["height"]), (12, 8))
        self.assertEqual(base64.b64decode(output["jpeg_base64"]), raw)

    def test_handshake_skips_input_and_short_hello_frames(self):
        device = watcher.WatcherBody.__new__(watcher.WatcherBody)
        frames = [(watcher.FTYPE_EVENT, b"\x04\x01\x00"),
                  (watcher.FTYPE_EVENT, b"\x01"),
                  (watcher.FTYPE_EVENT, b"\x01" + bytes(8) + struct.pack("<IHHB", 0x1f03, 412, 412, 1))]
        with patch.object(watcher.Body, "_recv_frame", side_effect=frames):
            device._wait_hello(1)
        self.assertEqual(device.caps[1:], (0x1f03, 412, 412, 1))

    def test_model_flash_refuses_unknown_existing_slot_without_rollback(self):
        gateway = unittest.mock.Mock()
        gateway.call.return_value = {
            "active_model": 4, "preferred_model": 0,
            "models": [{"id": 4, "address": flash.CUSTOM_OFFSET, "size": 0}],
        }
        with patch.object(flash, "maintenance") as maintenance:
            with self.assertRaisesRegex(ValueError, "requires its known previous artifact"):
                flash.install(gateway, "/dev/example", b"x" * 128, None)
        maintenance.assert_not_called()

    def test_board_app_names_follow_the_installed_mask(self):
        connection = watcher.Connection.__new__(watcher.Connection)
        connection.lock = Lock()
        connection.body = unittest.mock.Mock(caps=(None, 0x10000, 412, 412, 1))
        connection.body.board_app.return_value = {"result": "applied", "active": 2, "installed_mask": 0b11}
        listed = connection.app({"operation": "list"})
        self.assertEqual(connection.body.board_app.call_args.kwargs["app"], 1)
        self.assertEqual((listed["apps"], listed["active_app"]), (["heartbeat", "canvas"], "canvas"))
        connection.app({"operation": "stop", "app": "canvas", "boot_id": 7, "generation": 3})
        self.assertEqual(connection.body.board_app.call_args.args, ("release",))
        self.assertEqual(connection.body.board_app.call_args.kwargs["app"], 2)
        self.assertEqual(connection.body.board_app.call_args.kwargs["expected"], {"boot_id": 7, "generation": 3})
        connection.body.board_app.return_value = {"result": "applied", "active": 0, "installed_mask": 1}
        state = connection.app({"operation": "status"})
        self.assertEqual((state["apps"], state["active_app"]), (["heartbeat"], None))

    def test_install_and_metrics_reach_the_selected_app(self):
        connection = watcher.Connection.__new__(watcher.Connection)
        connection.lock = Lock()
        connection.body = unittest.mock.Mock(caps=(None, 0x10000, 412, 412, 1))
        connection.body.board_app.return_value = {"generation": 5, "unload_us": 1, "load_us": 2, "ready_us": 3,
                                                  "first_flush_us": 4}
        timings = connection.app({"operation": "metrics", "app": "canvas"})
        self.assertEqual(connection.body.board_app.call_args.args, ("metrics",))
        self.assertEqual(timings["first_flush_us"], 4)
        connection.body.install_board_app.return_value = {"result": "applied", "active": 0, "installed_mask": 1}
        connection.app({"operation": "install", "app": "canvas", "boot_id": 1, "generation": 0,
                        "package_base64": base64.b64encode(b"elf").decode(),
                        "manifest_base64": base64.b64encode(b"manifest").decode()})
        call = connection.body.install_board_app.call_args
        self.assertEqual((call.args[0], call.kwargs["app"], call.kwargs["manifest"]), (b"elf", 2, b"manifest"))

    def test_busy_display_keeps_the_connection(self):
        connection = watcher.Connection.__new__(watcher.Connection)
        connection.lock = Lock()
        connection.event_lock = Lock()
        connection.events = deque(maxlen=3)
        connection.body = unittest.mock.Mock(playback_ack=None)
        connection.body.draw.side_effect = watcher.CanvasBusy("canvas busy (status=2)")
        with self.assertRaises(watcher.SpeakerBusy):
            connection.draw((b"", 0, 0, 412, 412))
        self.assertIsNotNone(connection.body)
        connection.body.draw.side_effect = watcher.BodyError("connection closed")
        with self.assertRaises(watcher.BodyError):
            connection.draw((b"", 0, 0, 412, 412))
        self.assertIsNone(connection.body)


if __name__ == "__main__":
    unittest.main()
