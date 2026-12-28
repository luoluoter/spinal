"""Check the finished dock against the v2.1 production STEP pair."""
from pathlib import Path
from math import cos, radians, sin

import build123d as bd

from controller import (
    BUTTON_V, CASE_DEPTH, FLOOR, PIVOT_U, PIVOT_W,
    box, display_dock, rocker_paddle,
)

REFERENCE = Path(__file__).resolve().parents[4] / "port/xiao_s3_lcd147/enclosure/cad/v2.1"
EPS = 0.001


def volume(shape):
    if shape is None:
        return 0.0
    if isinstance(shape, (list, tuple)):
        return sum(volume(item) for item in shape)
    return shape.volume


def check():
    front = bd.import_step(REFERENCE / "front.step")
    cover = bd.import_step(REFERENCE / "battery-cover.step")
    turn = bd.Rot(0, 180, 0)
    # Match the enclosure preview's cover assembly, then place the screen face up.
    face_up = bd.Pos(0, 0, FLOOR + CASE_DEPTH) * turn
    front = face_up * front
    cover = face_up * bd.Pos(0, 0, CASE_DEPTH) * turn * cover
    shells = (front, cover)
    bounds = bd.Compound(children=shells).bounding_box()
    print(f"v2.1 assembled envelope: {bounds.size.X:.2f} × {bounds.size.Y:.2f} × {bounds.size.Z:.2f} mm")
    cradle = display_dock()

    for height in (0, .5, 2, 6, 12, 20):
        for u, v in ((0, 0), (-.25, -.25), (-.25, .25), (.25, -.25), (.25, .25)):
            for shell in shells:
                shifted = bd.Pos(u, v, height) * shell
                assert volume(cradle & shifted) < EPS, (height, u, v)
    print("Insertion samples: 6 heights, centered and ±0.25 mm to either side of both axes")

    corridors = {
        "USB-C": box(-6.65, 6.65, 49.95, 57, 12.3, 17.5),
        "opposite end": box(-6.3, 6.3, -7, .05, 12.3, 21.15),
        "side access": box(14.5, 32, 14, 22, 12.3, 17.4),
    }
    for name, corridor in corridors.items():
        assert volume(cradle & corridor) < EPS, name
    print("Three port access corridors are clear of the dock")

    paddle = bd.Pos(0, BUTTON_V + 2, 0) * bd.Rot(90, 0, 0) * rocker_paddle()
    for angle in (0, 1.5, 3):
        rotation = bd.Pos(PIVOT_U, 0, PIVOT_W) * bd.Rot(0, angle, 0) * bd.Pos(-PIVOT_U, 0, -PIVOT_W)
        moved = rotation * paddle
        assert all(volume(moved & shell) < EPS for shell in shells), angle
        assert volume(moved & cradle) < EPS, angle
    for u in (-5.5, 5.5):
        pad = front & box(u - .18, u + .18, BUTTON_V - .18, BUTTON_V + .18, 16, 24)
        assert volume(pad) > EPS
        assert abs(pad.bounding_box().max.Z - (FLOOR + CASE_DEPTH)) < EPS
        angle = radians(3)
        w = 24.8
        pushed = (u - PIVOT_U) * sin(angle) + (w - PIVOT_W) * (1 - cos(angle))
        print(f"Button u={u:+.1f}: upper tip pad is on the v2.1 button axis, ~{pushed:.2f} mm axial travel at 3°")


if __name__ == "__main__":
    check()
