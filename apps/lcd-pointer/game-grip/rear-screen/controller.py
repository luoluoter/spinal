"""LCD147 controller with a perpendicular, player-facing display. All lengths in mm."""
import build123d as bd
from cad import model

CASE_WIDTH, CASE_LENGTH, CASE_DEPTH = 38.0, 52.5, 18.4
CASE_START, CLEARANCE, FLOOR = -1.25, 0.45, 4.0
PIVOT_U, PIVOT_W, BUTTON_V = -23.45, 19.0, 5.0
BODY_DEPTH = 24.0


def box(x0, x1, y0, y1, z0, z1):
    return bd.Pos(x0, y0, z0) * bd.Box(
        x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3
    )


def cylinder(radius, height):
    return bd.Cylinder(radius, height, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))


def plan(points, depth, radius=0):
    with bd.BuildSketch() as sketch:
        bd.Polygon(*points, align=None)
        if radius:
            bd.fillet(sketch.vertices(), radius)
    return bd.extrude(sketch.sketch, amount=depth)


def grip_body():
    # The front is a filled, rounded game-controller shell.
    body = plan(
        [(-28,-35), (-26,5), (-20,23), (25,23), (25,46), (58,50),
         (70,44), (70,28), (65,22), (9,18), (1,-36), (-10,-44), (-24,-44)], BODY_DEPTH, 2,
    )
    body -= box(-30, 25, 24.55, 65, -1, BODY_DEPTH + 1)
    # Eye for the light return elastic, accessible from either printed side.
    body -= bd.Pos(15, 20.8, -1) * cylinder(1.25, BODY_DEPTH + 2)
    # Two blind pilot holes in the dock mating face, across the grip width.
    for y in (4.0, 20.0):
        drill = bd.Pos(37, 36, y) * bd.Rot(0, -90, 0) * cylinder(1.25, 13)
        body -= drill
    return body


def display_dock():
    edge = CASE_WIDTH / 2 + CLEARANCE
    near = CASE_START - CLEARANCE
    far = CASE_START + CASE_LENGTH + CLEARANCE
    part = box(-edge - 3, edge + 3, near - 3, far + 3, 0, FLOOR)
    for side in (-1, 1):
        u0, u1 = sorted((side * edge, side * (edge + 3)))
        part += box(u0, u1, near, far, FLOOR - .2, FLOOR + 10)
        for v in (1.1, 50.8):
            u0, u1 = sorted((side * (edge + 1.6), side * (edge + 8)))
            slot0, slot1 = sorted((side * (edge + 3), side * (edge + 6.3)))
            part += box(u0, u1, v - 3, v + 3, 0, FLOOR) - box(slot0, slot1, v - 1.1, v + 1.1, -1, FLOOR+1)
    for u0, u1 in ((-edge - 2, -8), (8, edge + 2)):
        part += box(u0, u1, near - 3, near + .1, FLOOR - .2, FLOOR + 8)
        part += box(u0, u1, far - .1, far + 3, FLOOR - .2, FLOOR + 8)
    # v2.1 side-access opening, measured in the dock's screen-up frame.
    part -= box(14.0, 30.0, 13.5, 22.5, 11.8, 24.0)
    # Two cheeks straddle the paddle. The cavity between them stays open.
    for v0 in (0, 7.5):
        part += box(-27.4, -edge, v0, v0 + 2.5, 0, 23)
    pin = bd.Pos(PIVOT_U, -1, PIVOT_W) * bd.Rot(-90, 0, 0) * cylinder(1.65, 12)
    part -= pin
    for v in (17.0, 33.0):
        part -= bd.Pos(-11, v, -1) * cylinder(1.65, FLOOR + 2)
        part -= bd.Pos(-11, v, 2) * cylinder(3.15, FLOOR)
    return part


def rocker_paddle():
    lever = plan(
        [(-39,18), (-38,14), (-34,13), (-25,14), (-21,22), (-19,24.8),
         (8,24.8), (8,30.8), (-11,30.8), (-22,27.2), (-28,23.5), (-35,22)],
        4.0, 0.8,
    )
    lever -= bd.Pos(PIVOT_U, PIVOT_W,-1) * cylinder(1.65,6)
    lever -= bd.Pos(-35,18,-1) * cylinder(1.25,6)
    # Fit the adjustable tip in the hole aligned with USR2 on the actual shell.
    for u in (-5.5, 5.5):
        lever -= bd.Pos(u,31.5,2) * bd.Rot(90,0,0) * cylinder(.85,8)
    return lever


@model
def controller():
    part = grip_body()
    part.label, part.color = "Game grip body", "#158c7e"
    return part


@model
def dock():
    part = display_dock()
    part.label, part.color = "Rear-facing LCD147 dock", "#4b7888"
    return part


@model
def rocker():
    part = rocker_paddle()
    part.label, part.color = "Reverse-action finger paddle", "#ff915b"
    return part


def assembly(angle):
    # +X faces the monitor. The LCD face normal points toward the player (-X).
    dock_position = bd.Pos(25,-25,47) * bd.Rot(0,-90,0)
    body = bd.Pos(0,12,0) * bd.Rot(90,0,0) * controller().shape
    cradle = dock_position * dock().shape
    swing = bd.Pos(PIVOT_U,0,PIVOT_W) * bd.Rot(0,angle,0) * bd.Pos(-PIVOT_U,0,-PIVOT_W)
    lever = dock_position * swing * bd.Pos(0, BUTTON_V+2, 0) * bd.Rot(90,0,0) * rocker().shape
    case = dock_position * box(-19,19,CASE_START,CASE_START+CASE_LENGTH,FLOOR,FLOOR+CASE_DEPTH)
    case.label, case.color = "LCD147 enclosure envelope", "#d7e1dd"
    display = dock_position * box(-10.8,10.8,8.2,49.8,FLOOR+CASE_DEPTH,FLOOR+CASE_DEPTH+.18)
    display.label, display.color = "Screen faces the player", "#a4e9d3"
    return bd.Compound(children=[body, cradle, lever, case, display])


@model
def assembled():
    return assembly(0)


@model
def pressed():
    return assembly(3)


if __name__ == "__main__":
    controller()
    dock()
    rocker()
    assembled()
    pressed()
