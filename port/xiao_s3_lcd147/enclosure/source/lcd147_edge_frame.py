"""Open-back LCD147 edge frame aligned to the R4 0.25 mm reference."""
from pathlib import Path
import sys

import build123d as bd
from cad import model

sys.path.insert(0, str(Path(__file__).parent / "end-split"))
from lcd147_petg import block, device, painted


PCB_TOP = 10.30
SCREEN_TOP = 15.30
SWITCH_TOP = 12.30
BUTTON_Y = 7.0
KEY_FACE_Y = 5.9
KEY_CENTERS = (-5.5, 5.5)
KEY_WIDTH = 7.4
KEY_CLEARANCE = 0.25
FRAME_TOP = 15.85


def rounded_prism(width, length, radius, center_y, bottom, top):
    with bd.BuildSketch(bd.Plane.XY.offset(bottom)) as sketch:
        with bd.Locations((0, center_y)):
            bd.RectangleRounded(width, length, radius)
    return bd.extrude(sketch.sketch, amount=top - bottom)


def frame_body():
    frame = rounded_prism(28.6, 56.5, 1.35, 27.45, 6.05, FRAME_TOP)
    frame -= block(-13.07, 13.07, 1.25, 54.65, 5.95, 14.05)

    # Keep the new narrow overlap, using R4's calibrated glass stack height.
    frame -= rounded_prism(22.65, 42.56, 4.26, 32, 13.85, SCREEN_TOP + 0.15)
    frame -= rounded_prism(21.35, 41.26, 3.607, 32, SCREEN_TOP + 0.14, 16.0)
    for x in KEY_CENTERS:
        guide_width = KEY_WIDTH + 2 * KEY_CLEARANCE
        frame -= bd.Pos(x, 0, 0) * rounded_prism(
            guide_width, guide_width, 0.75 + KEY_CLEARANCE, KEY_FACE_Y, 13.9, 16.0,
        )

    # In the R4 orientation the battery socket is left and the power switch right.
    # Open the full R4 side-port span through the wall for direct access.
    frame -= block(-7.1, 7.1, 53.6, 56, 3.68, 8.98)
    frame -= block(-15, -8.7, 16.5, 25.6, 5.9, 9.63)
    frame -= block(8.7, 15, 16.5, 25.6, 5.9, 10.45)

    # Small rear-facing hooks support the PCB at clear sections of its edges.
    for side in (-1, 1):
        for y in (12, 33):
            with bd.BuildSketch(bd.Plane.XZ.offset(-y)) as hook:
                bd.Polygon(
                    (side * 13.19, 7.4),
                    (side * 12.05, 8.66),
                    (side * 13.19, 8.66),
                    align=None,
                )
            frame += bd.extrude(hook.sketch, amount=3.2, dir=(0, 1, 0))

    assert frame.is_valid and len(frame.solids()) == 1
    return painted(frame, "LCD147 open-back edge frame", "#345f58")


@model
def lcd147_edge_frame():
    return frame_body()


def key_cap(x, label):
    pad = rounded_prism(KEY_WIDTH, KEY_WIDTH, 0.75, KEY_FACE_Y, 13.95, 17.0)
    shoulder = rounded_prism(8.65, 8.65, 1.15, KEY_FACE_Y, 13.25, 14.0)
    tip = SWITCH_TOP + 0.15
    stem = bd.Pos(0, BUTTON_Y, tip) * bd.Cylinder(
        1.25, 13.55 - tip, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    cap = bd.Pos(x, 0, 0) * (pad + shoulder + stem)
    assert cap.is_valid and len(cap.solids()) == 1
    return painted(cap, label, "#bdc9be")


@model
def lcd147_edge_frame_assembly():
    hardware = []
    for part in device(0):
        if part.label in {"Touch display", "User button"}:
            continue
        if part.label in {"JST PH battery socket", "Side switch body", "Side switch tab"}:
            part = painted(part.mirror(bd.Plane.YZ), part.label, part.color)
        if part.label == "Side switch tab":
            part = painted(
                block(11.95, 12.95, 19.7, 22.3, 7.65, 8.75),
                "Side switch tab", "#53caca",
            )
        hardware.append(part)

    glass = painted(
        rounded_prism(22.05, 41.96, 3.957, 32, PCB_TOP, SCREEN_TOP),
        "Touch glass", "#202935",
    )
    switches = [
        painted(
            bd.Pos(x, BUTTON_Y, PCB_TOP) * bd.Cylinder(
                1.6, SWITCH_TOP - PCB_TOP,
                align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
            ),
            f"PCB switch {label}", "#adb5bd",
        )
        for x, label in zip(KEY_CENTERS, ("L1", "R2"))
    ]
    return bd.Compound(children=[
        lcd147_edge_frame().shape,
        *hardware,
        glass,
        *switches,
        key_cap(KEY_CENTERS[0], "L1"),
        key_cap(KEY_CENTERS[1], "R2"),
    ])


if __name__ == "__main__":
    lcd147_edge_frame_assembly()
