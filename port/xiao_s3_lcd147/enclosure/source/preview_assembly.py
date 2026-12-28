"""Preview v2.10 with the Seeed reference STEP and a nominal battery envelope."""
import os
from pathlib import Path

import build123d as bd
from cad import model
from enclosure import BATTERY_FLOOR, BATTERY_Y, COVER_Z, USER_KEY_X, USER_KEY_Y, USER_KEY_PROTRUSION, block

HERE = Path(__file__).resolve().parent.parent / "cad"


def components(cover_offset=0):
    parts = bd.import_step(HERE / "v2.10" / "front-and-keys.step").solids()
    shell = max(parts, key=lambda part: part.volume)
    shell.label = "Rounded front shell"
    shell.color = bd.Color("#364859")
    stocks = sorted(
        (part for part in parts if part is not shell),
        key=lambda part: part.bounding_box().center().Y,
    )
    keys = []
    for side, stock, name in zip((1, -1), stocks, ("Capsule", "Rounded bar")):
        print_y = 2 if side == 1 else 8
        key = bd.Pos(-24, -print_y, 0) * stock
        key.label = f"{name} user key"
        key.color = bd.Color("#758DA3")
        keys.append(bd.Pos(side * USER_KEY_X, USER_KEY_Y, 0.01 - USER_KEY_PROTRUSION) * key)
    shell = bd.Compound(children=[shell, *keys])
    cover = bd.import_step(HERE / "v2.9" / "battery-cover.step")
    cover.label = "Snap-on rear cover"
    cover.color = bd.Color("#364859")
    reference = bd.import_step(os.environ["LCD147_REFERENCE_STEP"])
    # The vendor STEP includes an optional straight-out plug and pigtail.
    # Show the actual board socket; the battery harness is not modeled.
    board = bd.Pos(0, 0, 4.50) * bd.Compound(children=[
        part for part in reference.children if part.label != "WAFER-PH2_0-2P_SMD_H_IN"
    ])
    board.label = "Seeed LCD147 reference"
    battery = block(-10, 10, BATTERY_Y - 16, BATTERY_Y + 16, BATTERY_FLOOR + 0.2, BATTERY_FLOOR + 4.2)
    battery.label = "402030 battery envelope"
    battery.color = bd.Color("#C1C5CE")
    mount = bd.Pos(0, 0, COVER_Z + cover_offset) * bd.Rot(0, 180, 0)
    return shell, board, mount * cover, mount * battery


@model
def assembled():
    return bd.Rot(0, 180, 0) * bd.Compound(children=components())


@model
def exploded():
    shell, board, cover, battery = components(16)
    return bd.Compound(children=[shell, board, cover, bd.Pos(0, 0, -6) * battery])


if __name__ == "__main__":
    assembled()
    exploded()
