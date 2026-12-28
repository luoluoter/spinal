"""LCD147 two side clips and a bottom tongue."""
import build123d as bd
from cad import model
from lcd147_split_bezel import button_cap, screen_sleeve, screen_window, block, device, painted

def other_side(shape, side):
    return shape if side == 1 else shape.mirror(bd.Plane.YZ)

def side_profile(points, x0, x1):
    with bd.BuildSketch(bd.Plane.YZ.offset(x0)) as section:
        bd.Polygon(*points, align=None)
    return bd.extrude(section.sketch, amount=x1-x0, dir=(1,0,0))

def short_shell():
    part = button_cap()
    part -= block(-14.6,14.6,9.91,14.6,-.1,6.5)
    for side in (-1,1):
        release = side_profile([(4.1,3.3),(10.1,3.3),(10.1,9.45),
                                (4.1,15.30)],12.35,15)
        part -= other_side(release,side)
        with bd.BuildSketch(bd.Plane.XY.offset(3.60)) as arm:
            bd.Polygon((12.70,3.05),(14.30,3.05),(14.02,5.3),
                       (14.02,12.70),(14.63,12.70),(14.63,13.30),
                       (14.02,14.65),(12.65,14.65),(12.65,5.3),align=None)
        blank = bd.extrude(arm.sketch,amount=11.55)
        slope = side_profile([(2.9,3.6),(14.75,3.6),(14.75,4.48),
                              (4.2,14.98),(2.9,14.98)],12.1,14.8)
        part += other_side(blank & slope,side)
    # Open notch in the floor. The raised hook tip overlaps the intact floor edge.
    part -= block(-6.12,6.12,6.71,10.05,-.1,2.6)
    part -= screen_window()
    assert part.is_valid and len(part.solids()) == 1
    return painted(part,"Black button cap with sloped side clips","#25272a")

def bottom_hook():
    # Print the base against the bed, then grow the retaining tip along a steep ramp.
    return side_profile([(6.82,0),(10.75,0),(10.75,3.45),(5.92,3.45),
                         (6.82,1.68)],-5.85,5.85)

def long_shell(with_bottom_hook=True):
    part = screen_sleeve()
    part += block(-13.58,13.58,10.1,14.65,.05,1.7)
    for x in [-10.65,10.65]:
        part += bd.Pos(x,12.25,0)*bd.Cylinder(
            1.5,1.7,align=(bd.Align.CENTER,bd.Align.CENTER,bd.Align.MIN)
        )
    for side in (-1,1):
        guide = side_profile([(9.95,3.31),(15.1,3.31),(15.1,4.77),
                              (9.95,9.52)],12.04,14.10)
        catch = side_profile([(12.45,3.31),(15.14,3.31),(15.14,4.77),
                              (12.45,7.09)],13.75,15)
        part -= other_side(guide+catch,side)
    if with_bottom_hook:
        part += bottom_hook()
    for side in (-1,1):
        with bd.BuildSketch(bd.Plane.XZ.offset(-29)) as ramp:
            bd.Polygon((13.3,4.55),(13.3,7.55),(10.35,7.55),align=None)
        part += other_side(bd.extrude(ramp.sketch,amount=24.72,dir=(0,1,0)),side)
    assert part.is_valid and len(part.solids()) == 1
    return painted(part,"Green screen sleeve with side catches","#397c51")

@model
def short_print():
    return bd.Pos(0,0,15.1)*bd.Rot(X=180)*short_shell()

@model
def long_print():
    return long_shell()

@model
def assembled():
    return bd.Compound(children=[short_shell(),long_shell(),*device(0)])

@model
def exploded():
    return bd.Compound(children=[bd.Pos(0,-14,0)*short_shell(),long_shell(),*device(0)])

if __name__ == "__main__":
    short_print()
    long_print()
    assembled()
    exploded()
