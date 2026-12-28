"""R4-aligned spring frame. All coordinates in mm, screen facing +Z."""
import os
import build123d as bd
from cad import model
from lcd147_edge_frame import (
    KEY_CENTERS, KEY_FACE_Y, SCREEN_TOP, SWITCH_TOP, KEY_CLEARANCE, KEY_WIDTH,
    rounded_prism, painted, block, key_cap,
)


def rim():
    shell = rounded_prism(27.5, 54.2, 2.8, 27.35, 8.85, 15.85)
    shell = bd.fillet(shell.edges().group_by(bd.Axis.Z)[-1], 0.55)
    shell -= rounded_prism(25.5, 51.95, 1.55, 27.325, 7, 14)
    shell -= rounded_prism(22.55, 42.46, 4.207, 32, 13.8, SCREEN_TOP + .15)
    shell -= rounded_prism(21.35, 41.26, 3.607, 32, 15.4, 16)
    guide = KEY_WIDTH + 2 * KEY_CLEARANCE
    for x in KEY_CENTERS:
        shell -= bd.Pos(x, 0, 0) * rounded_prism(guide, guide, 1, KEY_FACE_Y, 13.8, 16)
    shell -= block(-7.1, 7.1, 53, 56, 3, 9.4)
    shell -= block(-15, -9, 15.5, 26.1, 3, 9.63)
    shell -= block(9, 15, 16.5, 25.6, 3, 10.45)
    for side in (-1, 1):
        for y in (11, 39):
            # Isolate a flexible tab with two through slots.
            for edge in (y - .55, y + 4):
                shell -= block(*sorted((side * 12.6, side * 14)), edge, edge + .55, 7, 13.7)
            with bd.BuildSketch(bd.Plane.XZ.offset(-y)) as tab:
                bd.Polygon(*[(side * x, z) for x, z in [
                    (13.75, 9.1), (13.75, 7.65), (12.75, 7.65),
                    (12.15, 8.4), (12.15, 8.63), (12.75, 8.63), (12.75, 9.1)
                ]], align=None)
            shell += bd.extrude(tab.sketch, amount=4, dir=(0, 1, 0))
    assert shell.is_valid and len(shell.solids()) == 1
    return painted(shell, "Ultra rim", "#28645e")


@model
def ultra_fitted():
    path = os.environ["LCD147_REFERENCE_STEP"]
    source = bd.import_step(path)
    parts = []
    for index, part in enumerate(source.children):
        name = part.label
        if name.endswith(("_H_IN", "_WCARD")) or "silkscreen" in name or "soldermask" in name:
            continue
        item = bd.Pos(0, 3, 10.3) * bd.Rot(Y=180) * part
        color = "#a4acb3"
        if name.endswith("_PCB"):
            color = "#176751"
        elif name.endswith("_pad"):
            color = "#d5ac56"
        elif name.startswith("WAFER"):
            color = "#efe7d2"
        elif name == "0145A00CTP":
            item = bd.Pos(0, 0, SCREEN_TOP - item.bounding_box().max.Z) * item
            color = "#192431"
        elif name.startswith("TS-1080"):
            item = bd.Pos(0, -1, SWITCH_TOP - item.bounding_box().max.Z) * item
        parts.append(painted(item, f"{index} {name}", color))
    frame = rim()
    keys = []
    for x, legend in zip(KEY_CENTERS, ("L1", "R2")):
        key = key_cap(x, legend) - block(-11, 11, 0, 11, 16.45, 18)
        key = bd.fillet(key.edges().group_by(bd.Axis.Z)[-1], .3)
        keys.append(painted(key, legend, "#d2ddd5"))
    for key in keys:
        assert (frame & key).volume < .001
    for part in parts:
        limits = part.bounding_box()
        for plastic in [frame, *keys]:
            if plastic.bounding_box().min.Z > limits.max.Z:
                continue
            for solid in part.solids():
                bounds = solid.bounding_box()
                if bounds.max.Z < 8.85 and bounds.min.X > -12 and bounds.max.X < 12:
                    continue
                assert (plastic & solid).volume < .001, (part.label, plastic.label)
    return bd.Compound(children=[frame, *keys, bd.Compound(children=parts, label="Seeed R4 board")])


if __name__ == "__main__":
    ultra_fitted()


@model
def tide_fitted():
    """Tactile key pair and scalloped rails on the calibrated Ultra assembly."""
    frame, left, right, board = ultra_fitted().shape.children
    # The shallow arch removes material only from the rear edge between clips.
    for side in (-1, 1):
        arch = bd.Pos(side * 13.25, 32.2, -7.35) * bd.Rot(Y=90) * bd.Cylinder(17.25, 2)
        frame -= arch
        for i in range(-2, 3):
            # Small flutes on the outer surface leave at least 0.82 mm of wall.
            flute = bd.Pos(side * 14.07, 32.2 + i * 1.65, 12.1) * bd.Rot(X=24) * bd.Cylinder(.5, 3.25)
            frame -= flute
    left -= bd.Pos(-5.5, KEY_FACE_Y, 21.05) * bd.Sphere(5)
    for dx in (-.92, .92):
        right -= bd.Pos(5.5 + dx, 0, 0) * rounded_prism(
            .86, 4.05, .42, KEY_FACE_Y, 16.03, 17
        )
    for part in (frame, left, right):
        assert part.is_valid and len(part.solids()) == 1
    return bd.Compound(children=[
        painted(frame, "Tide frame", "#273f58"),
        painted(left, "L1 scoop", "#ef914c"),
        painted(right, "R2 twin grooves", "#b8d5db"),
        board,
    ])


if __name__ == "__main__":
    tide_fitted()
