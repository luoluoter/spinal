"""Two-piece LCD147 enclosure with internal 402030 battery."""
import build123d as bd
from cad import model
from lcd147_double_latch import bottom_hook, short_shell, long_shell
from lcd147_petg import block, device, painted

EXTRA_DEPTH = 4.7

def round_box(x0,x1,y0,y1,z0,z1,r):
    part=block(x0,x1,y0,y1,z0,z1)
    return bd.fillet(part.edges().filter_by(bd.Axis.Z),r)
def deepen(part, y0, y1, hollow_start, hollow_end):
    lower = part & block(-17,17,-2,57,-1,2.72)
    upper = part & block(-17,17,-2,57,2.65,17)
    outer = round_box(-14.55,14.55,-.8,55.7,-2.1,2.75,.85)
    belt = outer & block(-17,17,y0,y1,-2.15,2.8)
    belt -= block(-13.05,13.05,hollow_start,hollow_end,-2.3,2.9)
    return upper + belt + bd.Pos(0,0,-EXTRA_DEPTH)*lower

def short_body():
    part = deepen(short_shell(),-.8,9.9,1.65,10.0)
    assert part.is_valid and len(part.solids())==1
    return painted(part,"Black button cap","#25272a")

def long_body():
    part = deepen(long_shell(with_bottom_hook=False),10.1,55.7,10.0,53.75)
    part += bd.Pos(0,0,-EXTRA_DEPTH)*bottom_hook()
    # Seal the former external JST opening while leaving the socket accessible inside.
    part += block(13.02,14.55,15.45,26.45,1.7,8.65)
    part -= block(12.75,13.55,17.65,24.9,-1.7,7.85)
    # Shallow locating ribs leave the connector side of the cell open for the lead.
    part += block(-11.45,-10.55,21.4,48.7,-3.18,-2.12)
    part += block(10.55,11.45,27.0,48.7,-3.18,-2.12)
    part += block(-6.7,6.7,51.65,52.55,-3.18,-2.12)
    assert part.is_valid and len(part.solids())==1
    return painted(part,"Green screen sleeve with internal battery space","#397c51")

def battery():
    part=round_box(-10,10,19,51,-2.82,1.18,1.25)
    return painted(part,"402030 pack with envelope for end seal","#becbd1")

@model
def assembled():
    return bd.Compound(children=[short_body(),long_body(),*device(0),battery()])

@model
def battery_layout():
    return bd.Compound(children=[
        bd.Pos(0,-8,0)*short_body(),long_body(),
        *[bd.Pos(0,0,16)*part for part in device(0)],bd.Pos(0,0,9)*battery()
    ])

@model
def short_print():
    return bd.Pos(0,0,15.1)*bd.Rot(X=180)*short_body()

@model
def long_print():
    return bd.Pos(0,0,EXTRA_DEPTH)*long_body()

if __name__=="__main__":
    assembled()
    battery_layout()
    short_print()
    long_print()
