"""LCD147 touchpad UI, rendered on the device owner's existing display path."""
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont


BUTTON_TOP = 120
MIDPOINT = 160


class LCDTrackpad:
    def __init__(self, *, portrait=False):
        self.portrait = portrait
        self.button_states = {}
        self.last_draw = 0.0
        self.last_view = None
        self.points = []
        self.pressed = None
        self.last_touch = 0.0
        self.font = ImageFont.load_default()

    def button(self, button, down):
        if down:
            self.button_states[button] = time.monotonic()
        else:
            self.button_states.pop(button, None)

    def feed(self, x, y, phase):
        if self.portrait:
            x, y = y, 319 - x
            if phase == 0:
                self.points = []
            if phase in (0, 1, 2):
                self.points = (self.points + [(x, y)])[-6:]
            self.last_touch = time.monotonic()
            return
        if phase == 0:
            self.pressed = "left" if y >= BUTTON_TOP and x < MIDPOINT else (
                "right" if y >= BUTTON_TOP else "pad")
            self.points = []
        if self.pressed == "pad" and y < BUTTON_TOP:
            self.points = (self.points + [(x, max(24, y))])[-6:]
        if phase == 2:
            self.pressed = None
        self.last_touch = time.monotonic()

    def frame(self):
        now = time.monotonic()
        if now - self.last_draw < .10:
            return None
        trail = self.points if now - self.last_touch < .25 else []
        buttons = tuple(button for button in (2, 1)
                        if button in self.button_states and now - self.button_states[button] < 3)
        view = (buttons if self.portrait else self.pressed, tuple(trail))
        if view == self.last_view:
            return None
        self.last_view = view
        self.last_draw = now

        image = self._portrait_image(trail, buttons) if self.portrait else self._landscape_image(trail)
        rgb = np.asarray(image, dtype=np.uint16)
        red, green, blue = rgb.transpose(2, 0, 1)
        return ((red >> 3) << 11 | (green >> 2) << 5 | blue >> 3).astype("<u2")

    def _portrait_image(self, trail, buttons):
        image = Image.new("RGB", (172, 320), "#0b1220")
        draw = ImageDraw.Draw(image)
        for x in range(14, 170, 18):
            for y in range(24, 320, 18):
                draw.point((x, y), fill="#34516b")
        draw.text((15, 7), "L", font=self.font, fill="#83f5dc" if 2 in buttons else "#7890a6")
        draw.text((151, 7), "R", font=self.font, fill="#83f5dc" if 1 in buttons else "#7890a6")
        for i, (x, y) in enumerate(trail):
            radius = 2 + i
            draw.ellipse((x-radius, y-radius, x+radius, y+radius),
                         fill="#7ce9ef" if i == len(trail)-1 else "#31708a")
        return image.rotate(-90, expand=True)

    def _landscape_image(self, trail):
        image = Image.new("RGB", (320, 172), "#0b1220")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((7, 5, 312, 113), radius=10, fill="#121f33", outline="#34516b")
        draw.text((16, 12), "LCD147 TRACKPAD", font=self.font, fill="#d0e4f5")
        draw.text((238, 12), "MAC MOUSE", font=self.font, fill="#77d7b5")
        for x in range(25, 307, 18):
            for y in range(34, 108, 18):
                draw.point((x,y), fill="#45627b")
        for i, (x, y) in enumerate(trail):
            x, y = min(305, max(13, x)), min(105, max(28, y))
            radius = 2 + i
            draw.ellipse((x-radius, y-radius, x+radius, y+radius),
                         fill="#7ce9ef" if i == len(trail)-1 else "#31708a")
        for i, key in enumerate(("left", "right")):
            x = 7 + i * MIDPOINT
            active = self.pressed == key
            draw.rounded_rectangle((x, BUTTON_TOP, x+145, 165), radius=9,
                                   fill="#70ddd6" if active else "#1c3450",
                                   outline="#86efe9" if active else "#375872")
            draw.text((x+72, 143), key.upper() + " CLICK", anchor="mm", font=self.font,
                      fill="#081923" if active else "#e2eff8")
        return image
