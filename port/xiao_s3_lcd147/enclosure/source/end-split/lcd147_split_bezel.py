"""LCD147 axial split with a U-shaped lap and underside screw retention."""
import build123d as bd
from cad import model
import os
from pathlib import Path
from lcd147_petg import block, device, painted

SEAM = 10.1
HALF_WIDTH = 14.55
LAP_END = 14.45

def blank():
    outer = block(-HALF_WIDTH,HALF_WIDTH,-0.8,55.7,0,15.1)
    return bd.fillet(outer.edges(),0.85)

def drill(x,y,z,r,h):
    return bd.Pos(x,y,z)*bd.Cylinder(r,h,align=(bd.Align.CENTER,bd.Align.CENTER,bd.Align.MIN))

def near_screen_bezel(clearance=0):
    # Step the division back on both side rails, matching the marked split.
    with bd.BuildSketch(bd.Plane.XY.offset(14.0-clearance)) as outline:
        bd.Polygon(
            (-16,9.55), (16,9.55), (16,14.05+clearance),
            (11.15-clearance,14.05+clearance), (9.75-clearance,11.75+clearance),
            (-9.75+clearance,11.75+clearance), (-11.15+clearance,14.05+clearance),
            (-16,14.05+clearance), align=None
        )
    return bd.extrude(outline.sketch,amount=1.35+clearance)

def screen_window():
    # Seeed 0145A00CTP outer glass measures 22.05 × 41.96 mm, R3.957.
    clearance = 0.30
    with bd.BuildSketch(bd.Plane.XY.offset(14.0)) as window:
        with bd.Locations((0,32.0)):
            bd.RectangleRounded(22.05+2*clearance,41.96+2*clearance,3.957+clearance)
    return bd.extrude(window.sketch,amount=1.3)

def button_cap():
    cap=blank() & block(-16,16,-2,SEAM-.2,-1,16)
    cap-=block(-13.05,13.05,1.65,SEAM+.2,1.65,13.66)
    for x in [-5.5,5.5]:
        for a,b in [(-3.3,-2.48),(2.48,3.3)]:
            cap-=block(x+a,x+b,1.9,SEAM,13.5,15.2)
        cap+=block(x-1.1,x+1.1,6.8,9.2,12.04,13.8)
    cap += blank() & near_screen_bezel()
    # Release the two button tips while the fixed outside rails carry the lip.
    cap -= block(-8.9,8.9,9.25,10.0,13.55,15.3)
    cap -= screen_window()
    # Clear a fitted microSD card behind the closed end wall.
    cap -= block(-6.0,6.0,.40,2.0,6.75,8.55)
    # The U-shaped lap runs through the bottom and up both side walls.
    cap+=block(-13.4,13.4,SEAM-.38,LAP_END,1.12,2.4)
    for lo,hi in [(-13.4,-12.1),(12.1,13.4)]:
        cap+=block(lo,hi,SEAM-.38,LAP_END,2.15,6.45)
    for x in [-10.65,10.65]:
        cap+=drill(x,12.25,2.15,1.95,2.05)
        cap-=drill(x,12.25,1.0,.83,3.05)
    assert cap.is_valid and len(cap.solids())==1
    return painted(cap,"Slim button cap and continuous U lap","#25272a")

def screen_sleeve():
    sleeve=blank() & block(-16,16,SEAM,57,-1,16)
    sleeve-=block(-13.05,13.05,SEAM-.1,53.75,1.65,14.0)
    # Raised lip above the glass, with the screen sliding underneath.
    sleeve-=screen_window()
    sleeve-=near_screen_bezel(.22)
    # The receptacle mouth is at y=54.394 on this project's datum.
    # Recess the local end face to 54.15, leaving the corners as bumpers.
    sleeve-=block(-5.0,5.0,53.35,57,3.95,8.92)
    sleeve-=block(-7.1,7.1,54.15,57,2.8,10.0)
    sleeve-=block(9.25,16,15.5,26.4,2.05,8.6)
    sleeve-=block(-13.95,-8.1,SEAM-.1,25.6,6.85,9.65)
    # Keep two underbelly pads at the screws; the surrounding lap is recessed.
    sleeve-=block(-13.62,13.62,SEAM-.1,LAP_END+.22,.89,2.6)
    for lo,hi in [(-13.62,-11.88),(11.88,13.62)]:
        sleeve-=block(lo,hi,SEAM-.1,LAP_END+.22,2.4,6.68)
    for x in [-10.65,10.65]:
        sleeve+=drill(x,12.25,0,2.15,1.10)
        sleeve-=drill(x,12.25,-.1,1.10,1.27)
    for a,b in [(-13.21,-10.35),(10.35,13.21)]:
        sleeve+=block(a,b,29,53.74,7.4,8.75)
    assert sleeve.is_valid and len(sleeve.solids())==1
    return painted(sleeve,"Slim screen sleeve with matching lap pocket","#397c51")

@model
def assembled():
    return bd.Compound(children=[button_cap(),screen_sleeve(),*device(0)])

def hardware_body():
    reference = bd.import_step(Path(os.environ["LCD147_REFERENCE_STEP"]))
    filtered_labels = {"WAFER-PH2_0-2P_SMD_H_IN", "TF-123-ARP9H15_WCARD"}
    hardware = bd.Compound(children=[
        part for part in reference.children if part.label not in filtered_labels
    ])
    hardware = bd.Pos(0,3,10.3) * hardware.mirror(bd.Plane.XY)
    return painted(hardware, "Seeed reference assembly", "#508579")

@model
def official_fit():
    return bd.Compound(children=[button_cap(), screen_sleeve(), hardware_body()])

@model
def cap_removed():
    return bd.Compound(children=[
        bd.Pos(0,-14,0)*button_cap(), screen_sleeve(), hardware_body()
    ])

if __name__=="__main__":
    assembled()
    if os.environ.get("LCD147_REFERENCE_STEP"):
        official_fit()
        cap_removed()
