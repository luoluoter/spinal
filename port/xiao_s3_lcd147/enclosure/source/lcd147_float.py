"""Floating screen with four corner guards, integral keys and an open back."""
import build123d as bd
from cad import model
from lcd147_edge_frame import (
    KEY_CENTERS, KEY_FACE_Y, BUTTON_Y, KEY_CLEARANCE, KEY_WIDTH,
    SCREEN_TOP, SWITCH_TOP, rounded_prism, block, painted,
)
from lcd147_ultra import ultra_fitted


def skeleton(independent=False):
    body = rounded_prism(27.5, 54.2, 2.8, 27.35, 8.85, 15.85)
    body = bd.fillet(body.edges().group_by(bd.Axis.Z)[-1], .52)
    body -= rounded_prism(25.5, 51.95, 1.55, 27.325, 7, 14.65)
    body -= rounded_prism(22.55, 42.46, 4.207, 32, 14.5, SCREEN_TOP + .15)
    body -= rounded_prism(21.35, 41.26, 3.607, 32, 15.4, 16)
    # Taper the two bridges into the four corner guards.
    with bd.BuildSketch(bd.Plane.YZ) as opening:
        bd.Polygon((7.6, 7), (7.6, 10), (11.8, 14.55), (43.7, 14.55),
                   (47, 10), (47, 7), align=None)
    body -= bd.extrude(opening.sketch, amount=16, both=True)
    for start, end in [(-1, 2), (53, 56)]:
        body -= block(-8.6, 8.6, start, end, 7, 13.65)
    for side in (-1, 1):
        if independent:
            # Separate the longitudinal spring beams from the corner returns.
            x0, x1 = sorted((side * 12.6, side * 14))
            for lo, hi in ((5.0, 15.4), (39.4, 50.6)):
                body -= block(x0, x1, lo, hi, 8.3, 12.35)
                for y in (lo, hi):
                    if y in (5.0, 50.6):
                        body -= bd.Pos(side * 13.2, y, 11.9) * bd.Rot(Y=90) * bd.Cylinder(.45, 2)
            inner, outer = sorted((side * 12.75, side * 13.75))
            for lo, hi in ((4.7, 15.4), (39.4, 50.9)):
                body += block(inner, outer, lo, hi, 8.85, 11.45)
        for y in ((12.0, 39.4) if independent else (3.55, 47.3)):
            with bd.BuildSketch(bd.Plane.XZ.offset(-y)) as hook:
                bd.Polygon(*[(side*x, z) for x, z in [
                    (13.75, 9.1), (13.75, 7.65), (12.75, 7.65),
                    (12.15, 8.4), (12.15, 8.63), (12.75, 8.63), (12.75, 9.1)
                ]], align=None)
            body += bd.extrude(hook.sketch, amount=3.4, dir=(0, 1, 0))
    for x in KEY_CENTERS:
        width = KEY_WIDTH + 2 * KEY_CLEARANCE
        slot = rounded_prism(width, width, 1, KEY_FACE_Y, 14.4, 16)
        body -= bd.Pos(x, 0, 0) * slot
        tongue = rounded_prism(KEY_WIDTH, KEY_WIDTH, .75, KEY_FACE_Y, 14.95, 15.85)
        tongue += block(-2, 2, 1.6, 3, 14.95, 15.85)
        pad = rounded_prism(6.7, 5.4, 2.65, KEY_FACE_Y, 15.8, 16.45)
        tongue += bd.fillet(pad.edges().group_by(bd.Axis.Z)[-1], .35)
        tip = SWITCH_TOP + .15
        tongue += bd.Pos(0, BUTTON_Y, tip) * bd.Cylinder(
            1.25, 15.1-tip, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        if x < 0:
            tongue -= bd.Pos(0, KEY_FACE_Y, 21.05) * bd.Sphere(5)
        else:
            for dx in (-.9, .9):
                tongue -= bd.Pos(dx, 0, 0) * rounded_prism(.8, 3, .39, KEY_FACE_Y, 16.1, 17)
        body += bd.Pos(x, 0, 0) * tongue
    assert body.is_valid and len(body.solids()) == 1
    return painted(body, "Floating exoskeleton", "#de6838")


@model
def floating():
    board = ultra_fitted().shape.children[-1]
    shell = skeleton()
    for part in board.children:
        for solid in part.solids():
            bounds = solid.bounding_box()
            if bounds.max.Z < 8.85 and bounds.min.X > -12 and bounds.max.X < 12:
                continue
            assert (shell & solid).volume < .001, part.label
    return bd.Compound(children=[shell, board])


@model
def underside():
    return bd.Rot(Y=180) * floating().shape





@model
def spring_fit():
    shell = skeleton(independent=True)
    board = ultra_fitted().shape.children[-1]
    return bd.Compound(children=[shell, board])


@model
def spring_print():
    from bd_materials import plastics
    from bd_materials.processes import fdm
    shell = bd.Pos(0, 27.35, 16.45) * bd.Rot(X=180) * skeleton(independent=True)
    shell.material = plastics.petg(process=fdm(layer_height_mm=.16))
    return shell


if __name__ == "__main__":
    floating()
    underside()
    spring_print()
    spring_fit()
