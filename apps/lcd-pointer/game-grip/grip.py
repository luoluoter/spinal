"""Printable LCD147 controller grip and a removable switch paddle, in millimetres."""
import build123d as bd
from cad import model

CASE_WIDTH = 38.0
CASE_LENGTH = 52.5
CASE_DEPTH = 18.4
CLEARANCE = 0.45
FLOOR = 4.0
CASE_END = -1.25
BUTTON_Y = 5.0
BUTTON_X = 5.5
PADDLE_X = 24.0
PADDLE_FACE = FLOOR + CASE_DEPTH + 0.45
MOUNT_Y = (-1.0, 11.0)


def box(x0, x1, y0, y1, z0, z1):
    return bd.Pos(x0, y0, z0) * bd.Box(
        x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3
    )


def hole(x, y, radius, height):
    return bd.Pos(x, y, -1) * bd.Cylinder(
        radius, height, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
    )


def profile(points, height):
    with bd.BuildSketch() as sketch:
        bd.Polygon(*points, align=None)
        bd.fillet(sketch.vertices(), 3.5)
    return bd.extrude(sketch.sketch, amount=height)


def cradle_shape():
    width = CASE_WIDTH / 2 + CLEARANCE
    front = CASE_END - CLEARANCE
    rear = CASE_END + CASE_LENGTH + CLEARANCE
    # Broad open controller silhouette. The large opening also provides room for fingers.
    body = profile(
        [(-27, 4), (23, 4), (26, -17), (12, -79), (-17, -85),
         (-28, -68), (-18, -26), (-28, -15)], 22
    )
    loop = profile([(-14, -14), (14, -14), (13, -40), (1, -57), (-11, -48)], 27)
    body -= bd.Pos(0, 0, -1) * loop
    # The handle drops from the long side, so the screen stays in landscape.
    body = bd.Pos(-19, 18, 0) * bd.Rot(0, 0, -90) * body
    body -= box(-width, width, front, rear, FLOOR, 26)
    body += box(-width - 3, width + 3, front - 3, rear + 3, 0, FLOOR)
    for side in (-1, 1):
        x0, x1 = sorted((side * width, side * (width + 3)))
        body += box(x0, x1, front, rear, FLOOR - .2, FLOOR + 11)
        # Through slots take a thin elastic keeper at each end of the tray.
        for y in (1.1, 50.8):
            x0, x1 = sorted((side * (width + 1.4), side * (width + 8.0)))
            ear = box(x0, x1, y - 3.0, y + 3.0, 0, FLOOR)
            slot_x0, slot_x1 = sorted((side * (width + 3.0), side * (width + 6.2)))
            body += ear - box(slot_x0, slot_x1, y - 1.1, y + 1.1, -1, FLOOR + 1)
        # Raised paddle mounting pads on both sides. Use the side that reaches USR2.
        x0, x1 = sorted((side * (width - 0.1), side * (width + 9)))
        body += box(x0, x1, -5, 15, 0, PADDLE_FACE)
        for y in MOUNT_Y:
            body -= hole(side * PADDLE_X, y, 1.4, PADDLE_FACE + 2)
    for x0, x1 in ((-width - 2, -8), (8, width + 2)):
        body += box(x0, x1, rear - .1, rear + 3, FLOOR - .3, FLOOR + 9)
        body += box(x0, x1, front - 3, front + .1, FLOOR - .3, FLOOR + 9)
    return body


def paddle_shape():
    # Local origin sits at the outer mount. Rotate the paddle 180 degrees for the other side.
    flange = box(-4, 4, -9, 9, 0, 2.8)
    arm = box(3.5, PADDLE_X - BUTTON_X + 2.4, -3.0, 3.0, 0, 1.8)
    paddle = flange + arm
    for y in (-6, 6):
        paddle -= hole(0, y, 1.65, 5)
    return paddle - hole(PADDLE_X - BUTTON_X, 0, 0.85, 4)


@model
def grip():
    part = cradle_shape()
    part.label = "Game grip with LCD147 cradle"
    part.color = "#139c9c"
    return part


@model
def paddle():
    part = paddle_shape()
    part.label = "Finger paddle"
    part.color = "#ffab42"
    return part


@model
def assembled():
    mount = grip().shape
    button = bd.Pos(-PADDLE_X, BUTTON_Y, PADDLE_FACE) * paddle().shape
    button.label = "USR2 finger paddle"
    case = box(-CASE_WIDTH / 2, CASE_WIDTH / 2, CASE_END,
               CASE_END + CASE_LENGTH, FLOOR, FLOOR + CASE_DEPTH)
    case.label = "LCD147 envelope"
    case.color = "#384e70"
    screen = box(-10.8, 10.8, 8.2, 49.8, FLOOR + CASE_DEPTH, FLOOR + CASE_DEPTH + .15)
    screen.label = "Touchscreen"
    screen.color = "#99dde9"
    return bd.Compound(children=[mount, button, case, screen])


if __name__ == "__main__":
    grip()
    paddle()
    assembled()
