"""Measure TF1/TFO traverse node placement from the user's own retail graphs.

Retail graphs hold, after the entity nodes, a start and an end node for each `traverse`
entity (in entity order) and one link between them for the human hull, 32 for
traversetypes 0-6 and 64 for 7 and up (measured per type). TFO's own builder makes none of them: Respawn's tools
placed them from each traverse animation's start and end. The positions per type, in
the entity's frame, are game data; this script measures them from a TFO install and
writes a profile that stays local:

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
    frame, their yaw relative to the entity, and the link's hull-0 move value."""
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
        yaw = float(ent.get('angles', '0 0 0').split()[1])
        c, n = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))

        def local(k):
            dx, dy = nodes[k][0] - ox, nodes[k][1] - oy
            return round(dx * c + dy * n, 2), round(-dx * n + dy * c, 2)

        def turn(k):
            return round((nodes[k][3] - yaw + 180) % 360 - 180, 1)
        rows[int(ent.get('traversetype', '0'))].append(
            (local(s), local(t), turn(s), turn(t), moves.get((s, t), moves.get((t, s), 0))))
    return rows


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
        common = Counter(values).most_common(1)[0]
        types[str(kind)] = {'start': common[0][0], 'end': common[0][1], 'start_yaw': common[0][2],
                            'end_yaw': common[0][3], 'move': common[0][4], 'count': len(values), 'agree': common[1]}
    args.output.write_text(json.dumps({'maps': maps, 'types': types}, indent=1))
    for kind, t in types.items():
        print(f"type {kind}: {t['agree']} of {t['count']} agree; move {t['move']}")


if __name__ == '__main__':
    main()
