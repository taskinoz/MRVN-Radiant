"""Measure TF1/TFO traverse node placement from the user's own retail graphs.

Retail graphs hold, after the entity nodes, a start and an end node for each `traverse`
entity (in entity order) and one link between them for the human hull, 32 for
traversetypes 0-6 and 64 for 7 and up (measured per type). TFO's own builder makes none of them: Respawn's tools
placed them from each traverse animation's start and end. The positions per type, in
the entity's frame (forward, left and, from entities with pitch or roll, up), are game
data; this script measures them from a TFO install and writes a profile that stays local:

    python tf1_traverse_profile.py --dump "D:/Games/Titanfall Online/assets_dump" --output profile.json

build_tf1_ain.py --traverse-profile profile.json then adds the pairs to a map's graph.
"""
import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import build_tf1_ain as b

START, END = 0x800000, 0x1000000


def measure(bsp, graph):
    """Per traversetype: the start and end node offsets (forward, left) in the entity's
    frame, their yaw relative to the entity, and the link's hull-0 move value; for an
    entity with pitch or roll, also its angles and the nodes' horizontal offsets from it
    (rows of 7; untilted rows have 5)."""
    ents = b.entities(bsp, b.inspect(bsp))
    traverses = [e for e in ents if e.get('classname') == 'traverse']
    nodes = graph['nodes']
    first = len(nodes) - 2 * len(traverses)
    moves = {}
    for link in graph['links']:
        if link[3] & ~1:
            moves[(link[0], link[1])] = link[3]
    rows = defaultdict(list)
    for i, ent in enumerate(traverses):
        s, t = first + 2 * i, first + 2 * i + 1
        if not (nodes[s][10] & START and nodes[t][10] & END):
            raise ValueError(f'{bsp.name}: added nodes {s}, {t} are not a traverse pair')
        ox, oy, _ = (float(v) for v in ent['origin'].split())
        pitch, yaw, roll = (float(v) for v in (ent.get('angles', '0 0 0').split() + ['0', '0'])[:3])
        c, n = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))

        def local(k):
            dx, dy = nodes[k][0] - ox, nodes[k][1] - oy
            return round(dx * c + dy * n, 2), round(-dx * n + dy * c, 2)

        def turn(k):
            return round((nodes[k][3] - yaw + 180) % 360 - 180, 1)
        row = (local(s), local(t), turn(s), turn(t), moves.get((s, t), moves.get((t, s), 0)))
        if abs(pitch) > 0.01 or abs(roll) > 0.01:
            row += ((pitch, yaw, roll), tuple((nodes[k][0] - ox, nodes[k][1] - oy) for k in (s, t)))
        rows[int(ent.get('traversetype', '0'))].append(row)
    return rows


def up_offset(row, forward, left, end):
    """The offset along the entity's up axis that puts a tilted traverse's node where retail
    has it, given the type's (forward, left); None if the tilt hides it."""
    m = b.angle_matrix(*row[5])
    dx, dy = row[6][end]
    rx, ry = dx - (m[0][0] * forward + m[0][1] * left), dy - (m[1][0] * forward + m[1][1] * left)
    a, c = m[0][2], m[1][2]
    if a * a + c * c < 1e-4:
        return None
    return (rx * a + ry * c) / (a * a + c * c)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dump', type=Path, required=True, help="a TFO assets_dump (maps/*.bsp, maps/graphs/*.ain)")
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    rows = defaultdict(list)
    maps = []
    for ain in sorted((args.dump / 'maps/graphs').glob('*.ain')):
        bsp = args.dump / 'maps' / f'{ain.stem}.bsp'
        if not bsp.exists():
            continue
        try:
            found = measure(bsp, b.read_graph(ain.read_bytes()))
        except ValueError as error:
            print('skipped', ain.stem, error)
            continue
        maps.append(ain.stem)
        for kind, values in found.items():
            rows[kind] += values
    types = {}
    for kind, values in sorted(rows.items()):
        flat = [v for v in values if len(v) == 5] or [v[:5] for v in values]
        common = Counter(flat).most_common(1)[0]
        spec = {'start': common[0][0], 'end': common[0][1], 'start_yaw': common[0][2],
                'end_yaw': common[0][3], 'move': common[0][4], 'count': len(values), 'agree': common[1]}
        # Respawn's tools turned the offsets by the entity's pitch and roll too (retail
        # mp_boneyard); the up offset shows only on tilted entities, 0 where none is tilted.
        for end, key in ((0, 'start'), (1, 'end')):
            ups = sorted(u for u in (up_offset(v, *spec[key], end) for v in values if len(v) == 7) if u is not None)
            spec[f'{key}_up'] = round(ups[len(ups) // 2], 2) if ups else 0.0
        types[str(kind)] = spec
    args.output.write_text(json.dumps({'maps': maps, 'types': types}, indent=1))
    for kind, t in types.items():
        print(f"type {kind}: {t['agree']} of {t['count']} agree; move {t['move']}")


if __name__ == '__main__':
    main()
