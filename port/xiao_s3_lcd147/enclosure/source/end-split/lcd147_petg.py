"""Concept mock-up. Board geometry and fit are nominal."""
import build123d as bd
from cad import model

def block(x0, x1, y0, y1, z0, z1):
    return bd.Pos(x0, y0, z0) * bd.Box(
        x1-x0, y1-y0, z1-z0, align=(bd.Align.MIN,)*3
    )

def painted(part, label, color):
    part.label = label
    part.color = color
    return part

def shell_body():
    shell = block(-15.5, 15.5, 0, 55, 0, 1.6)
    shell += block(-15.5, -13, 0, 55, 1.5, 14.8)
    shell += block(13, 15.5, 18, 55, 1.5, 14.8)
    shell += block(-15.5, 15.5, 53.5, 55, 1.5, 14.8)
    shell -= block(-7, 7, 53, 56, 2.6, 10)
    for low, high in [(-13.1, -11.6), (11.6, 13.1)]:
        shell += block(low, high, 18, 53.7, 7.4, 8.6)
        shell += block(low, high, 18, 53.7, 10.55, 11.75)
    # Free side spring bends outward. Its rear root joins the right wall.
    shell += block(13.85, 15.3, 1.0, 19, 8.5, 11.5)
    with bd.BuildSketch(bd.Plane.XY.offset(8.5)) as hook:
        bd.Polygon((12.0, 1.9), (14.1, 0.5), (14.1, 2.8), (12.0, 2.8), align=None)
    shell += bd.extrude(hook.sketch, amount=3)
    # Left-side relief runs to the entry so the switch clears during insertion.
    shell -= block(-14.3, -8.0, -0.1, 25.6, 6.7, 9.65)
    shell -= block(-16, -14.2, 15.8, 26.0, 5.8, 10.7)
    # Right-side JST port gives the plug a straight approach and finger space.
    shell -= block(9.4, 16, 15.5, 26.5, 2.2, 8.6)
    assert shell.is_valid and len(shell.solids()) == 1
    return painted(shell, "One-piece PETG shell", "#e88b36")

def device(offset):
    parts = [
        painted(block(-12.5,12.5,3,53.2,8.75,10.3), "PCB envelope", "#237265"),
        painted(block(-10.7,10.7,10.4,51.5,10.3,13.7), "Touch display", "#1b2536"),
        painted(block(-4.5,4.5,47.5,53.3,3.7,8.6), "USB-C", "#abb6bf"),
        painted(block(-8,8,37,47,3.2,8.74), "Rear module envelope", "#183643"),
    ]
    # Simplified component envelopes mapped from the Seeed STEP to this mock-up.
    socket = block(1.21,9.81,16.85,24.75,3.205,8.74)
    socket -= block(5.6,10.0,17.9,23.7,3.9,8.4)
    parts.append(painted(socket, "JST PH battery socket", "#f6eee0"))
    slider_body = block(-11.95,-8.255,17.05,24.95,7.205,8.95)
    slider_tab = block(-13.65,-11.95,19.7,22.3,7.65,9.155)
    pcb = parts[0]
    slider_body -= pcb
    slider_tab -= pcb
    parts.extend([
        painted(slider_body, "Side switch body", "#8b949f"),
        painted(slider_tab, "Side switch tab", "#53caca"),
    ])
    for x in [-5.5,5.5]:
        button = bd.Pos(x,7,10.3) * bd.Cylinder(1.6,1.25,align=(bd.Align.CENTER,bd.Align.CENTER,bd.Align.MIN))
        parts.append(painted(button, "User button", "#c5ccd3"))
    for part in parts:
        part.move(bd.Location((0,offset,0)))
    return parts

@model
def sliding_in():
    return bd.Compound(children=[shell_body(), *device(-30)])

@model
def seated():
    return bd.Compound(children=[shell_body(), *device(0)])

if __name__ == "__main__":
    sliding_in()
    seated()
