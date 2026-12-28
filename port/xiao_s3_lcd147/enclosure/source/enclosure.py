"""LCD147 front shell and battery cover. Both models print exterior-down at Z=0."""
import build123d as bd
from cad import model

PCB_HALF_WIDTH = 12.50
SIDE_CLEARANCE = 0.35
PCB_REAR = 5.61
HOOK_OVERLAP = 0.40
HOOK_CLEARANCE = 0.18
WALL = 1.65
INNER = PCB_HALF_WIDTH + SIDE_CLEARANCE
OUTER = INNER + WALL
COVER_Z = 18.4
COVER_INNER = OUTER + 0.90
LATCH_OUTER = COVER_INNER + 1.20
SHELL_WALL = 1.2
# XY contour, from the wide control end toward the narrow USB-C end.
SHOULDER_PROFILE = [
    (15.7, -1.25), (19.0, 2.05), (19.0, 8.5),
    (18.65, 24.0), (18.65, 28.8), (16.65, 35.5),
    (16.65, 49.6), (15.0, 51.25),
]
SECOND_CATCH_START = 40.5
SECOND_CATCH_END = 45.5
USB_CATCH_INSET = 1.70
PCB_GUIDE_RELIEF = 0.10
EDGE_BEVEL = 1.0
BATTERY_WIDTH = 20.8
BATTERY_LENGTH = 33.6
BATTERY_Y = 27.0
BATTERY_FLOOR = 1.6

# Switch centres and rest faces measured from the Seeed assembly STEP.
USER_BUTTON_Y = 5.0
USER_BUTTON_X = 5.5
USER_SWITCH_Z = 2.915
XIAO_BUTTON_Y = 48.218
XIAO_BUTTON_X = (-5.829, 5.851)
XIAO_SWITCH_Z = 7.677
USER_KEY_PROTRUSION = 0.70
USER_KEY_X = 8.50
USER_KEY_Y = 4.70
USER_POST_HEIGHT = USER_SWITCH_Z - 0.10
XIAO_REST_GAP = 0.53
FLEX_THICKNESS = 0.90
FLEX_SLOT = 0.80


def rounded_window(width, length, radius, center_y, bottom, height):
    with bd.BuildSketch() as sketch:
        bd.RectangleRounded(width, length, radius)
    return bd.Pos(0, center_y, bottom) * bd.extrude(sketch.sketch, amount=height)


def housing_section(z, inset=0):
    outline = SHOULDER_PROFILE + [(-x, y) for x, y in reversed(SHOULDER_PROFILE)]
    with bd.BuildSketch(bd.Plane.XY.offset(z)) as sketch:
        bd.Polygon(*outline, align=None)
        if inset:
            bd.offset(amount=-inset, kind=bd.Kind.INTERSECTION)
    return sketch.sketch


def housing_profile(bottom, height, inset=0):
    return bd.extrude(housing_section(bottom, inset), amount=height)


def bevel_envelope(height):
    # Grow by at most 1 mm over 1.1 mm from the print bed.
    rise = 1.1
    # Preserve material next to the end-mounted switches and screen.
    end_setback = 0.25
    length = SHOULDER_PROFILE[-1][1] - SHOULDER_PROFILE[0][1]
    bed_section = housing_section(0, EDGE_BEVEL).scale(
        (1, (length - 2 * end_setback) / (length - 2 * EDGE_BEVEL), 1),
        about=(0, 25, 0),
    )
    edge = bd.loft([bed_section, housing_section(rise)], ruled=True)
    return edge + housing_profile(rise, height - rise)


def block(x0, x1, y0, y1, z0, z1):
    return bd.Pos(x0, y0, z0) * bd.Box(
        x1 - x0, y1 - y0, z1 - z0,
        align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MIN),
    )


def section(points, y0, y1, side):
    profile = bd.Face(bd.Wire.make_polygon([(side * x, y0, z) for x, z in points]))
    return bd.extrude(profile, amount=y1 - y0, dir=(0, 1, 0))


def flex_button(part, x, y, anchor, beam_width, boss_width, boss_length, height, brace=False):
    """Cut an open U around a flat cantilever and grow its pad in print +Z."""
    side = 1 if x > 0 else -1
    free_end = abs(x) - 1.05
    half_width = beam_width / 2

    def mirrored(lo, hi, y0, y1, z0, z1):
        x0, x1 = sorted((side * lo, side * hi))
        return block(x0, x1, y0, y1, z0, z1)

    part -= mirrored(
        free_end - FLEX_SLOT, anchor,
        y - half_width - FLEX_SLOT, y + half_width + FLEX_SLOT, -0.1, 4,
    )
    part += mirrored(
        free_end, anchor + 0.6, y - half_width, y + half_width, 0, FLEX_THICKNESS,
    )
    part += block(
        x - boss_width / 2, x + boss_width / 2,
        y - boss_length / 2, y + boss_length / 2, FLEX_THICKNESS - 0.12, height,
    )
    if brace:
        # Reinforce the post along the moving beam, clear of the flex slots.
        center = abs(x)
        part += section([
            (center + 0.25, FLEX_THICKNESS - 0.10),
            (center + 3.65, FLEX_THICKNESS - 0.10),
            (center + 0.25, height - 1.20),
        ], y - 0.62, y + 0.62, side)
    return part


@model
def lcd147_front():
    # The entire touch glass clears the bezel; six pads seat on bare PCB margins.
    case = housing_profile(-0.4, 1.9)
    case -= rounded_window(21.6, 41.6, 3.5, 29.0, -0.5, 2.1)
    # A rear counterbore clears the touch glass. The front lip sits above it.
    case -= block(-11.70, 11.70, 7.64, 50.32, 0.40, 1.6)
    case -= block(-11.70, 11.70, 50.30, 50.42, 0.66, 1.6)
    # Open-ended microSD access, including room to grip the protruding card.
    case -= block(-6.3, 6.3, -1.35, 1.80, -0.5, 1.6)
    for side in (-1, 1):
        low, high = sorted((side * (INNER + PCB_GUIDE_RELIEF), side * OUTER))
        for start, end in ((-1.25, 10), (22, 30), (37.8, 51.25)):
            case += block(low, high, start, end, 1.35, 10.0)
        for start, end in ((1.0, 3.0), (24.0, 27.0), (44.0, 47.0)):
            a, b = sorted((side * 11.65, side * (INNER + 0.2)))
            case += block(a, b, start, end, 1.35, 4.10)

        # Thin independent arms flex outward. Both hook flanks are sloped.
        tip = PCB_HALF_WIDTH - HOOK_OVERLAP
        shoulder = PCB_REAR + HOOK_CLEARANCE + HOOK_OVERLAP
        case += section([
            (INNER, 0.9), (INNER + 1.05, 0.9),
            (INNER + 1.05, 8.1), (INNER + 0.15, 8.1),
            (tip, shoulder + 0.75), (tip, shoulder),
            (INNER, shoulder - (INNER - tip)),
        ], 31.4, 36.4, side)
        case += section([
            (OUTER - 0.15, 7.20), (OUTER + 0.90, 8.25),
            (OUTER + 0.90, 8.75), (OUTER - 0.15, 9.8),
        ], 4.0, 9.0, side)
        # End stops leave the USB-C plug approach open at the centre.
        for start, end in ((-1.25, -0.40), (50.40, 51.25)):
            a, b = sorted((side * 8.0, side * OUTER))
            case += block(a, b, start, end, 1.35, 6.4)

    # A continuous outer sleeve hides the snap fingers and the board.
    sleeve = housing_profile(1.35, 8.65)
    sleeve -= housing_profile(1.25, 8.85, SHELL_WALL)
    # Keep the sleeve clear of the glass counterbore. Its inner end wall
    # otherwise caps the end of the pocket above an air gap.
    sleeve -= block(-11.7, 11.7, 49.95, 50.42, 1.25, 10.1)
    # The three windows open toward the seam so they print without bridges.
    sleeve -= block(-6.65, 6.65, 49.95, 51.35, 4.9, 10.1)
    sleeve -= block(-6.3, 6.3, -1.35, 0.05, 1.25, 10.1)
    sleeve -= block(-20.1, -14.5, 14.0, 22.0, 5.0, 10.1)
    case += sleeve
    # Tie the PCB rails into the tapered end walls, avoiding narrow traps.
    for side in (-1, 1):
        lo, hi = sorted((side * (OUTER - 0.1), side * 19.0))
        for start, end in ((-1.25, 2.65), (37.8, 51.25)):
            case += block(lo, hi, start, end, 1.35, 10.0)

    for side in (-1, 1):
        lo, hi = sorted((side * 12.55, side * 15.75))
        case -= block(lo, hi, SECOND_CATCH_START - 0.65, SECOND_CATCH_END + 0.65, 6.08, 10.1)
        case += section([
            (12.65, 5.55), (14.30, 5.55), (14.30, 6.02), (13.32, 6.02),
            (12.85, 6.49), (12.85, 7.40), (13.70, 8.25),
            (13.70, 8.75), (12.85, 9.60), (11.45, 9.60), (11.45, 6.75),
        ], SECOND_CATCH_START, SECOND_CATCH_END, side)

    case = bd.Pos(0, 0, 0.4) * case
    for side, outline in ((1, user_key_outline(1)), (-1, user_key_outline(-1))):
        for clearance, bottom in ((0.225, -0.10), (0.625, 1.20)):
            cut = bd.extrude(bd.offset(outline, amount=clearance), amount=2.45 - bottom)
            case -= bd.Pos(side * USER_KEY_X, USER_KEY_Y, bottom) * cut
    case = case & bevel_envelope(10.5)
    case.label = "LCD147 v2.10 front shell"
    assert case.is_valid and len(case.solids()) == 1
    return case


def user_key(outline, name, side):
    # Print outside face down. The tapered shoulder retains the key in the bezel.
    stem = bd.Pos(0, 0, -USER_KEY_PROTRUSION) * bd.extrude(
        outline, amount=1.00 + USER_KEY_PROTRUSION,
    )
    flange = bd.offset(outline, amount=0.40)
    key = stem + bd.loft([
        bd.Pos(0, 0, 0.95) * outline,
        bd.Pos(0, 0, 1.39) * flange,
    ], ruled=True)
    key += bd.Pos(0, 0, 1.38) * bd.extrude(flange, amount=0.42)
    offset_x = side * (USER_BUTTON_X - USER_KEY_X)
    offset_y = USER_BUTTON_Y - USER_KEY_Y
    key += block(
        offset_x - 0.70, offset_x + 0.70,
        offset_y - 0.65, offset_y + 0.65, 1.72, USER_POST_HEIGHT,
    )
    key = bd.Pos(0, 0, USER_KEY_PROTRUSION) * key
    key.label = f"LCD147 v2.10 {name} user key"
    assert key.is_valid and len(key.solids()) == 1
    return key


def user_key_outline(side):
    return bd.RectangleRounded(9.0, 2.90, 1.44 if side == 1 else 0.55)


@model
def lcd147_capsule_key():
    return user_key(user_key_outline(1), "capsule", 1)


@model
def lcd147_bar_key():
    return user_key(user_key_outline(-1), "rounded bar", -1)


@model
def lcd147_battery_cover():
    # The skirt forms a continuous rear perimeter. The four independent
    # snap fingers extend below its edge, leaving space to flex outward.
    skirt_height = 7.65
    cover = housing_profile(0, skirt_height)
    cover -= housing_profile(BATTERY_FLOOR, skirt_height - BATTERY_FLOOR + 0.1, SHELL_WALL)
    for side in (-1, 1):
        for start, end, inset in (
            (4.35, 8.65, 0), (SECOND_CATCH_START + 0.35, SECOND_CATCH_END - 0.35, USB_CATCH_INSET),
        ):
            tip_z = 11.90 if inset else 12.20
            tip_x = COVER_INNER - (0.30 if inset else 0)
            cover += section([
                (COVER_INNER, 1.4), (LATCH_OUTER, 1.4),
                (LATCH_OUTER, tip_z), (tip_x, tip_z),
                (OUTER + 0.15, 11.45), (OUTER + 0.15, 10.65),
                (COVER_INNER, 9.90),
            ], start, end, side).translate((-side * inset, 0, 0))
        lo, hi = sorted((side * BATTERY_WIDTH / 2, side * (BATTERY_WIDTH / 2 + 1.25)))
        cover += block(lo, hi, 13.0, 43.8, 1.4, 5.85)
    # The 12 mm gap is inside the case for routing the battery lead.
    y0 = BATTERY_Y - BATTERY_LENGTH / 2
    y1 = BATTERY_Y + BATTERY_LENGTH / 2
    for x0, x1 in ((-11.65, -6.0), (6.0, 11.65)):
        cover += block(x0, x1, y0 - 1.25, y0, 1.4, 5.85)
    cover += block(-11.65, 11.65, y1, y1 + 1.25, 1.4, 5.85)
    for x in XIAO_BUTTON_X:
        cover = flex_button(
            cover, x, XIAO_BUTTON_Y, 13.0, 2.15, 1.15, 1.25,
            COVER_Z - XIAO_SWITCH_Z - XIAO_REST_GAP, brace=True,
        )
    # The locating tongues key into the front sleeve in X and Y.
    # Their shoulders join the skirt below the seam and taper into the sleeve.
    guides = bd.loft([
        housing_section(5.65, 0.95),
        housing_section(7.90, 1.42),
        housing_section(9.15, 1.65),
    ], ruled=True) - bd.loft([
        housing_section(5.65, 1.20),
        housing_section(7.60, 3.00),
        housing_section(9.25, 3.00),
    ], ruled=True)
    for start, end, inner, outer in (
        (-1.3, 1.5, 9.5, 12.65), (11.0, 13.0, 14.0, 20.0), (48.5, 51.3, 9.5, 12.65),
    ):
        for side in (-1, 1):
            lo, hi = sorted((side * inner, side * outer))
            cover += guides & block(lo, hi, start, end, 5.60, 9.25)
    # Lift the lid by its edge above the USB-C opening. The catch ramps
    # let the hidden fingers deflect outward into the enclosed clearance.
    y_end = 51.25
    grip = bd.Face(bd.Wire.make_polygon([
        (-6.5, y_end + 0.1, 7.7), (-6.5, y_end - 1.3, 7.7),
        (-6.5, y_end + 0.1, 6.3),
    ]))
    cover -= bd.extrude(grip, amount=13.0, dir=(1, 0, 0))
    cover = cover & bevel_envelope(12.3)
    cover.label = "LCD147 v2.9 wraparound battery cover"
    assert cover.is_valid and len(cover.solids()) == 1
    return cover


@model
def lcd147_front_print_layout():
    shell = lcd147_front().shape
    capsule_key = lcd147_capsule_key().shape
    bar_key = lcd147_bar_key().shape
    return bd.Compound(children=[
        shell, bd.Pos(24, 2, 0) * capsule_key, bd.Pos(24, 8, 0) * bar_key,
    ])


if __name__ == "__main__":
    lcd147_front()
    lcd147_capsule_key()
    lcd147_bar_key()
    lcd147_battery_cover()
    lcd147_front_print_layout()
