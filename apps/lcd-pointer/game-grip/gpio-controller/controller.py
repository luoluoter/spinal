"""LCD147 detachable arcade controller. Dimensions in mm."""
import build123d as bd
from cad import model

WIDTH, LENGTH, DEPTH = 38.0, 52.5, 18.4
CLEARANCE = 0.45
MOUNT_X = (-12, 12)


def box(x, y, z, origin):
    return bd.Pos(*origin) * bd.Box(x, y, z)


def hole(radius, height, x, y, z):
    return bd.Pos(x, y, z) * bd.Cylinder(radius, height)


@model
def dock():
    width, length = WIDTH + 2 * CLEARANCE, LENGTH + 2 * CLEARANCE
    part = box(length + 6, width + 6, 4, (0, 0, 2))
    for side in (-1, 1):
        part += box(length + 6, 3, 10, (0, side * (width / 2 + 1.5), 8))
        for y in (-15, 15):
            part += box(3, 9, 8, (side * (length / 2 + 1.5), y, 7))
    # Two strap channels near the end stops, clear of the mounting screws.
    for x in (-22, 22):
        part -= box(4.5, width + 7, 2, (x, 0, 2))
    for x in MOUNT_X:
        part -= hole(1.65, 6, x, 0, 2)
        part -= hole(3.2, 2, x, 0, 3.1)
    part.label, part.color = "LCD147 dock", "#38b6a4"
    return part


@model
def grip():
    with bd.BuildSketch() as outline:
        bd.RectangleRounded(39, 29, 10)
    part = bd.extrude(outline.sketch, amount=80)
    part += box(4, 30, 10, (17.5, 0, 75))
    # Solid arcade shell above the removable LCD, with a rounded nose.
    part += box(21, 24, 27, (-5, 0, 89.5))
    with bd.BuildSketch(bd.Plane.XY.offset(98)) as upper:
        with bd.Locations((23, 0)):
            bd.RectangleRounded(88, 30, 8)
    part += bd.extrude(upper.sketch, amount=17)
    # Open shelf for a lever microswitch and its wires. The switch mounts
    # with a narrow cable tie through the cross slot.
    part -= box(10, 13, 19, (17, 0, 45))
    part -= box(3, 32, 4, (10.8, 0, 45))
    for x in MOUNT_X:
        part -= bd.Pos(16, x, 75) * bd.Rot(0, 90, 0) * bd.Cylinder(1.25, 12)
    part.label, part.color = "Arcade grip", "#247bb0"
    return part


@model
def assembled():
    # Dock width is vertical, and its screen normal points toward the monitor.
    mount = bd.Pos(19.5, 0, 75) * bd.Rot(0, 0, 90) * bd.Rot(90, 0, 0)
    handle = grip().shape
    cradle = mount * dock().shape
    lcd = mount * box(LENGTH, WIDTH, DEPTH, (0, 0, 4 + DEPTH / 2))
    lcd.label, lcd.color = "LCD147 enclosure envelope", "#e4eaf0"
    switch = box(7, 12, 13, (17, 0, 45))
    nose = box(0.4, 13, 9, (67.2, 0, 106.5))
    nose.label, nose.color = "Painted arcade accent", "#ff8d36"
    switch.label, switch.color = "Microswitch envelope", "#fb9d4a"
    for part in (handle, cradle, lcd, switch):
        assert part.is_valid and len(part.solids()) == 1
    for first, second in ((handle, cradle), (cradle, lcd), (handle, switch)):
        overlap = first.intersect(second)
        assert sum(solid.volume for shape in overlap or [] for solid in shape.solids()) < 0.01
    return bd.Compound(children=[handle, cradle, lcd, switch, nose])


if __name__ == "__main__":
    grip()
    dock()
    assembled()
