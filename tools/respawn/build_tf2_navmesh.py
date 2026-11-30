#!/usr/bin/env python3
"""Bake Titanfall 2 navmeshes (<map>_{small,med_short,medium,large}.nm) from a v37 BSP.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

Reads the solid brushes and triangle collision the engine collides with, so any
compiled map works, and runs tools/respawn/navmesh/r2nav for each hull. Ground
connected to a spawn point is kept; roofs and the outside of the map are tagged
unlinked. Ship the files in a Northstar mod as mod/maps/navmesh/.

Static prop collision (it lives in the models) and brush entities are not read,
and there are no jump links, so AI treats separate levels as unreachable.

  cmake -S tools/respawn/navmesh -B BUILD && cmake --build BUILD --config Release
  python tools/respawn/build_tf2_navmesh.py --bsp maps/mp_name.bsp \\
      --tool BUILD/Release/r2nav.exe --output MOD/mod/maps/navmesh
"""
import argparse
import json
import math
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from inspect_bsp import FormatError, inspect
from port_tf2_to_apex import collision_owners, brush_triangles
from tricoll import triangle_indices
from validate_records import load_raw_payload, load_records

HULLS = ('small', 'med_short', 'medium', 'large')
SOLID = 0x1 | 0x2 | 0x8  # SOLID, WINDOW, GRATE
NPC_CLIP, TITAN_CLIP = 0x20000, 0x200000
SEED_CLASS = re.compile(r'info_spawnpoint_|info_player_start$')


def entities(text):
    for block in re.findall(r'\{([^{}]*)\}', text):
        yield dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', block))


def seeds(bsp, inventory):
    """Origins of spawn points in the BSP and its .ent partitions."""
    texts = [load_raw_payload(bsp, inventory, 0).decode('latin-1')]
    texts += [p.read_text(encoding='latin-1') for p in sorted(bsp.parent.glob(bsp.stem + '_*.ent'))]
    found = set()
    for text in texts:
        for ent in entities(text):
            if SEED_CLASS.match(ent.get('classname', '')):
                try:
                    origin = tuple(float(v) for v in ent.get('origin', '').split())
                except ValueError:
                    continue
                if len(origin) == 3 and all(math.isfinite(v) for v in origin):
                    found.add(origin)
    return sorted(found)


def triangles(records):
    """(contents, triangle) of world collision, counter-clockwise from its front."""
    omitted = 0
    for (kind, index), contents in collision_owners(records)[0].items():
        if kind == 0:
            for t in brush_triangles(records, index):
                yield contents, t
        elif kind == 0x40:
            h = records[69][index]
            for word, in records[66][h[7]:h[7] + h[4]]:
                a, b, c = (tuple(records[3][h[6] + v]) for v in triangle_indices(word))
                if len({a, b, c}) == 3:
                    yield contents, (a, c, b)  # front normal is cross(v2 - v0, v1 - v0)
        elif kind == 0x60:
            omitted += 1
        else:
            raise FormatError(f'Unsupported world collision kind {kind:#x}')
    if omitted:
        print(f'note: {omitted} static prop collision records are not in the navmesh', file=sys.stderr)


def geometry(scene, seed_points, mask, reach):
    """NAVG bytes: triangles matching mask, near the seeds' heights."""
    low = min((s[2] for s in seed_points), default=-math.inf) - reach
    high = max((s[2] for s in seed_points), default=math.inf) + reach
    out, count = bytearray(), 0
    for contents, t in scene:
        if contents & mask and min(p[2] for p in t) >= low and max(p[2] for p in t) <= high:
            out += struct.pack('<9f', *(v for p in t for v in p))
            count += 1
    if not count:
        raise FormatError('no solid collision triangles')
    head = b'NAVG' + struct.pack('<2I', count, len(seed_points))
    return head + bytes(out) + b''.join(struct.pack('<3f', *s) for s in seed_points), count


def build(bsp, tool, output, hulls=HULLS, extra_seeds=(), reach=6000.0):
    inventory = inspect(bsp)
    if inventory['version_raw'] != 37:
        raise FormatError('Titanfall 2 navmeshes need a v37 BSP')
    records = load_records(bsp, inventory)
    points = sorted({*seeds(bsp, inventory), *(tuple(map(float, s)) for s in extra_seeds)})
    if not points:
        raise FormatError('the map has no spawn points; pass --seed X Y Z')
    scene = list(triangles(records))
    output.mkdir(parents=True, exist_ok=True)
    reports = []
    with tempfile.TemporaryDirectory() as folder:
        for hull in hulls:
            mask = SOLID | NPC_CLIP | (TITAN_CLIP if hull == 'large' else 0)
            data, count = geometry(scene, points, mask, reach)
            path = Path(folder) / f'{hull}.navg'
            path.write_bytes(data)
            target = output / f'{bsp.stem}_{hull}.nm'
            result = subprocess.run([str(tool), str(path), hull, str(target)], capture_output=True, text=True)
            report = {'hull': hull, 'triangles': count, 'seeds_given': len(points)}
            if result.returncode:
                target.unlink(missing_ok=True)
                report['error'] = result.stderr.strip()
            else:
                report.update(json.loads(result.stdout.strip().splitlines()[-1]), bytes=target.stat().st_size)
            reports.append(report)
    return reports


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--bsp', type=Path, required=True)
    p.add_argument('--tool', type=Path, required=True, help='r2nav executable')
    p.add_argument('--output', type=Path, required=True, help='folder for the .nm files')
    p.add_argument('--hull', action='append', choices=HULLS, help='only these hulls (default: all)')
    p.add_argument('--seed', nargs=3, type=float, action='append', default=[], metavar=('X', 'Y', 'Z'),
                   help='another point whose ground is reachable')
    p.add_argument('--reach', type=float, default=6000, help='ignore geometry further above or below the spawn points')
    args = p.parse_args(argv)
    reports = build(args.bsp, args.tool, args.output, args.hull or HULLS, args.seed, args.reach)
    print(json.dumps(reports, indent=2))
    return int(any('error' in r for r in reports))


if __name__ == '__main__':
    raise SystemExit(main())
