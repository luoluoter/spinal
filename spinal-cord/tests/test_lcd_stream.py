import asyncio
from struct import unpack
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase

from starlette.applications import Starlette

from apps.lcd_pointer_view import LCDTrackpad
from lcd_input import LCDInput
from lcd_stream import HEADER, mount_lcd_stream


class Device:
    def __init__(self):
        self._touches = []
        self._audios = []
        self.microphone_commands = []
        self.buttons = []

    def drain_buttons(self):
        events, self.buttons = self.buttons, []
        return events

    def audio_ctrl(self, enabled):
        self.microphone_commands.append(enabled)


class LCDStreamTests(TestCase):
    def test_audio_drops_old_frames_and_releases_the_microphone(self):
        owner, device = LCDInput(), Device()
        stream = owner.open_stream("audio")
        owner.service(device)
        self.assertEqual(device.microphone_commands, [True])
        with self.assertRaises(ValueError):
            owner.start()
        owner.record_display(.12)
        device._audios.extend(bytes([index]) * 640 for index in range(10))
        owner.service(device)
        frame = stream.read()
        self.assertEqual(HEADER.unpack_from(frame), (3, 640))
        self.assertEqual(frame[HEADER.size:], bytes([2]) * 640)
        owner.close_stream("audio", stream)
        self.assertIsNone(stream.read())
        stats = owner.audio_stats()
        self.assertFalse(stats["active"])
        self.assertEqual(stats["metrics"]["dropped_before_send"], 2)
        self.assertEqual(stats["metrics"]["max_display_ms"], 120)
        with self.assertRaises(ValueError):
            owner.open_stream("audio")
        owner.service(device)
        self.assertEqual(device.microphone_commands, [True, False])
        owner.open_stream("audio")

    def test_touch_fans_out_without_draining_existing_consumer(self):
        owner, device = LCDInput(), Device()
        stream = owner.open_stream("touch")
        device._touches.append((44, 90, 0))
        owner.service(device)
        self.assertEqual(unpack("!IH", stream.read()[:HEADER.size]), (1, 5))
        self.assertEqual(owner.take_touches(), [(44, 90, 0)])
        self.assertFalse(device.microphone_commands)
        owner.disconnect()
        self.assertIsNone(stream.read())

    def test_pointer_claim_excludes_legacy_touch_only_until_release(self):
        owner, device = LCDInput(), Device()
        claim = owner.open_stream("touch", exclusive=True)
        device._touches.append((44, 90, 0))
        owner.service(device)
        self.assertEqual(HEADER.unpack_from(claim.read()), (1, 5))
        self.assertEqual(owner.take_touches(), [])
        owner.close_stream("touch", claim)
        device._touches.append((12, 24, 0))
        owner.service(device)
        self.assertEqual(owner.take_touches(), [(12, 24, 0)])

    def test_trackpad_claim_draws_buttons_and_trail_and_restores_touch(self):
        owner, device = LCDInput(LCDTrackpad), Device()
        claim = owner.open_stream("touch", trackpad=True)
        self.assertTrue(owner.trackpad_active())
        initial = owner.trackpad_frame()
        self.assertEqual(initial.shape, (172, 320))
        self.assertIsNone(owner.trackpad_frame())
        device._touches.extend([(24, 70, 0), (85, 74, 1)])
        owner.service(device)
        owner.trackpad.last_draw = 0
        trail = owner.trackpad_frame()
        self.assertNotEqual(int(initial[74, 85]), int(trail[74, 85]))
        self.assertEqual(owner.take_touches(), [])
        owner.close_stream("touch", claim)
        self.assertFalse(owner.trackpad_active())
        self.assertIsNone(owner.trackpad_frame())
        device._touches.append((24, 70, 0))
        owner.service(device)
        self.assertEqual(owner.take_touches(), [(24, 70, 0)])

    def test_portrait_keeps_touch_and_button_events_separate(self):
        owner, device = LCDInput(LCDTrackpad), Device()
        stream = owner.open_stream("touch", trackpad=True, portrait=True)
        initial = owner.trackpad_frame()
        device._touches.append((10, 160, 0))
        device.buttons = [(2, 1, None), (1, 1, None), (1, 0, None)]
        owner.service(device)
        self.assertEqual(stream.read()[HEADER.size:], bytes((10, 0, 160, 0, 0)))
        for button in (b"\x02\x01", b"\x01\x01", b"\x01\x00"):
            self.assertEqual(stream.read()[HEADER.size:], button)
        owner.trackpad.last_draw = 0
        updated = owner.trackpad_frame()
        self.assertEqual(updated.shape, (172, 320))
        self.assertNotEqual(updated[160, 10], initial[160, 10])
        self.assertFalse(owner.take_touches())


class LCDStreamRouteTests(IsolatedAsyncioTestCase):
    async def test_client_disconnect_releases_stream(self):
        owner, device = LCDInput(), Device()
        app = Starlette()
        mount_lcd_stream(app, SimpleNamespace(lcd_input=lambda _: owner))
        disconnect = asyncio.Event()
        events = []

        async def receive():
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            events.append(message)
            if message["type"] == "http.response.start":
                owner.service(device)
                device._audios.append(bytes(640))
                owner.service(device)
            elif message.get("body"):
                disconnect.set()

        await asyncio.wait_for(app({
            "type": "http", "http_version": "1.1", "asgi": {"spec_version": "2.3"},
            "method": "GET", "scheme": "http", "path": "/v1/lcd-input/lcd/audio",
            "query_string": b"", "headers": [(b"x-spinal-command", b"1")],
            "server": ("127.0.0.1", 8767), "client": ("127.0.0.1", 10000),
        }, receive, send), timeout=2)
        self.assertEqual(events[0]["status"], 200)
        self.assertEqual(HEADER.unpack_from(events[1]["body"]), (1, 640))
        owner.service(device)
        self.assertEqual(device.microphone_commands, [True, False])
