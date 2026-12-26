#!/usr/bin/env python3
"""Write the editor's marker models: simple shapes, drawn here, that show the size and direction of a point.

  python build_editor_models.py

writes OBJ files under install/gamepacks/<game>.game/<game>/models/. The editor looks there last, so
a model of the same name in the game or project folder replaces the marker. Nothing here comes from a game.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
"""
from pathlib import Path

PACKS = Path(__file__).resolve().parents[2] / "install" / "gamepacks"
_SIDES = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))


def box(x0, y0, z0, x1, y1, z1, front=1.0):
    """Eight corners, counter-clockwise from below then above; `front` narrows the +X end."""
    c, h = (y0 + y1) / 2, (y1 - y0) / 2 * front
    return [(x0, y0, z0), (x1, c - h, z0), (x1, c + h, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, c - h, z1), (x1, c + h, z1), (x0, y1, z1)]


def figure(s):
    """A standing figure 72 units tall at s = 1, looking along +X, with an arrow at its feet."""
    parts = [(-5, -10, 3, 5, -2, 34), (-5, 2, 3, 5, 10, 34), (-6, -11, 34, 6, 11, 58), (-4, -16, 32, 4, -11, 57),
             (-4, 11, 32, 4, 16, 57), (-5, -5, 60, 5, 5, 72), (5, -4, 64, 8, 4, 69)]
    return [box(*(v * s for v in p)) for p in parts] + [box(*(v * s for v in (6, -7, 0, 30, 7, 2)), front=0.05)]


MODELS = {
    "models/editor/playerstart.obj": figure(1),
    "models/dev/mp_titan_spawn_start.obj": figure(235 / 72),
    "models/dev/mp_dropship_spawn_start.obj": [
        box(-220, -70, -60, 160, 70, 60), box(160, -70, -60, 280, 70, 40, front=0.4), box(-60, -260, 20, 60, -70, 50),
        box(-60, 70, 20, 60, 260, 50), box(-320, -20, 0, -220, 20, 60), box(-330, -90, 60, -270, 90, 75)],
    "models/editor/droppod.obj": [
        box(-45, -45, 0, 45, 45, 16), box(-40, -40, 16, 40, 40, 150), box(-26, -26, 150, 26, 26, 180),
        box(45, -14, 0, 80, 14, 4, front=0.05)],
    "models/robots/mobile_hardpoint/mobile_hardpoint.obj": [
        box(-48, -48, 0, 48, 48, 12), box(-28, -28, 12, 28, 28, 44), box(-8, -8, 44, 8, 8, 96)],
    "models/signs/flag_base_pole_ctf.obj": [
        box(-24, -24, 0, 24, 24, 6), box(-2, -2, 6, 2, 2, 120), box(2, -1, 78, 58, 1, 118)],
}
USED = {"ApexLegends": ("playerstart", "mp_titan"), "Titanfall1": ("",), "Titanfall2": ("",), "TitanfallOnline": ("",)}


def obj(boxes):
    lines = ["# Marker shape of MRVN-Radiant, tools/respawn/build_editor_models.py"]
    for corners in boxes:
        # The editor's loader takes OBJ files as Y up: it turns (x, z, -y) back into (x, y, z).
        lines += [f"v {x:g} {z:g} {-y + 0:g}" for x, y, z in corners]
    for n in range(len(boxes)):
        lines += ["f " + " ".join(str(n * 8 + i + 1) for i in side) for side in _SIDES]
    return "\n".join(lines) + "\n"


def main():
    for game, names in USED.items():
        for path, boxes in MODELS.items():
            if any(name in path for name in names):
                target = PACKS / f"{game}.game" / game / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(obj(boxes), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
