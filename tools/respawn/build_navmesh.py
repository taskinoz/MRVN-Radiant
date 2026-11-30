#!/usr/bin/env python3
"""Bake Respawn navmeshes (<map>_<hull>.nm) from a Titanfall 2 or Apex Season 3 BSP.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

Reads the collision the engine uses and runs tools/respawn/navmesh's r2nav (v37) or
r5nav (v47) for each hull. Ground that can be walked, jumped or climbed to from a
spawn point is kept; player clip stops jumps, so they do not leave the playable area. The files go in a Northstar mod's mod/maps/navmesh/ or an
Apex game's maps/navmesh/.

Static prop collision lives in the models: pass the folders that hold them with
--models (.mdl from a VPK, or .rmdl exported from an RPak). Props whose model is not
there are left out and listed. Brush entities are not read. For Apex, only the leaf
kinds remap writes are read, not a retail map's.

  cmake -S tools/respawn/navmesh -B BUILD && cmake --build BUILD --config Release
  python tools/respawn/build_navmesh.py --bsp maps/mp_name.bsp \\
      --tools BUILD/Release --output MOD/mod/maps/navmesh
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
from prop_collision import Models, game_lump_props
from tricoll import triangle_indices
from validate_records import load_raw_payload, load_records

HULLS = ('small', 'med_short', 'medium', 'large', 'extra_large')
GAMES = {37: ('r2nav', HULLS[:4]), 47: ('r5nav', HULLS)}
SOLID = 0x1 | 0x2 | 0x8  # SOLID, WINDOW, GRATE
PLAYER_CLIP, NPC_CLIP, TITAN_CLIP = 0x10000, 0x20000, 0x200000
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


def titanfall2_triangles(records, prop=None):
    """(contents, triangle) of world collision, counter-clockwise from its front.

    prop(index, contents) gives the triangles of a static prop.
    """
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
        elif kind == 0x60 and prop:
            yield from prop(index, contents)
        elif kind == 0x60:
            omitted += 1
        else:
            raise FormatError(f'Unsupported world collision kind {kind:#x}')
    if omitted:
        print(f'note: {omitted} static props are not in the navmesh (no --models)', file=sys.stderr)


def apex_triangles(models, vertices, masks, props, nodes, leaves, packed, prop=None):
    """(contents, triangle) of the worldspawn BVH that remap writes."""
    start, data_start, vertex_start, flags, *origin, scale = struct.unpack_from('<4i4f', models, 0x20)
    words = struct.unpack(f'<{len(leaves) // 4}I', leaves)
    omitted, stack, seen = 0, [0], set()
    while stack:
        node = stack.pop()
        if node in seen:
            raise FormatError('the collision BVH has a loop')
        seen.add(node)
        meta = struct.unpack_from('<4I', nodes, (start + node) * 64 + 48)
        kinds = (meta[2] & 15, meta[2] >> 4 & 15, meta[3] & 15, meta[3] >> 4 & 15)
        for kind, child in zip(kinds, (m >> 8 for m in meta)):
            if kind == 0:
                stack.append(child)
            elif kind in (4, 5):
                at = data_start + child
                header = words[at]
                contents = struct.unpack_from('<I', masks, 4 * props[(header & 0xfff) * 8 + 3])[0]
                base = (header >> 16) << 10
                for word in words[at + 1:at + 2 + (header >> 12 & 15)]:
                    base += word & 0x7ff
                    corners = []
                    for v in (base, base + 1 + (word >> 11 & 0x1ff), base + 1 + (word >> 20 & 0x1ff)):
                        if kind == 4:
                            corners.append(struct.unpack_from('<3f', vertices, (vertex_start + v) * 12))
                        else:
                            raw = struct.unpack_from('<3h', packed, (vertex_start + v) * 6)
                            corners.append(tuple(o + n * 65536 * scale for o, n in zip(origin, raw)))
                    if len(set(corners)) == 3:
                        yield contents, tuple(corners)
            elif kind == 9 and prop:
                yield from prop(words[data_start + child], None)
            elif kind == 9:
                omitted += 1
            elif kind not in (1, 2):
                raise FormatError(f'Unsupported collision leaf kind {kind}')
    if omitted:
        print(f'note: {omitted} static props are not in the navmesh (no --models)', file=sys.stderr)


def geometry(scene, seed_points, mask, reach):
    """NAVG bytes: triangles matching mask, near the seeds' heights, with player clip as blockers."""
    low = min((s[2] for s in seed_points), default=-math.inf) - reach
    high = max((s[2] for s in seed_points), default=math.inf) + reach
    solid, blockers = bytearray(), bytearray()
    for contents, t in scene:
        if contents & (mask | PLAYER_CLIP) and min(p[2] for p in t) >= low and max(p[2] for p in t) <= high:
            target = solid if contents & mask else blockers
            target += struct.pack('<9f', *(v for p in t for v in p))
    count = len(solid) // 36
    if not count:
        raise FormatError('no solid collision triangles')
    head = b'NAVG' + struct.pack('<3I', count, len(blockers) // 36, len(seed_points))
    return head + bytes(solid + blockers) + b''.join(struct.pack('<3f', *s) for s in seed_points), count


def load_scene(bsp, inventory, folders=()):
    """World triangles, and what happened to the static props."""
    lump = lambda index: load_raw_payload(bsp, inventory, index)  # noqa: E731
    models, prop, counts = Models(folders), None, {}
    if folders:
        placements = game_lump_props(lump(0x23))

        def prop(index, contents):
            if index >= len(placements):
                raise FormatError(f'collision names static prop {index} of {len(placements)}')
            found = list(models.placed(placements[index], contents))
            key = 'solid_props' if found else 'props_without_collision'
            counts[key] = counts.get(key, 0) + 1
            return found
    if inventory['version_raw'] == 47:
        scene = list(apex_triangles(*(lump(i) for i in (0x0e, 0x03, 0x10, 0x11, 0x12, 0x13, 0x14)), prop))
    else:
        scene = list(titanfall2_triangles(load_records(bsp, inventory), prop))
    for name in sorted(models.missing):
        print(f'note: no model file for {name}; its props are not in the navmesh', file=sys.stderr)
    return scene, dict(counts, missing_models=sorted(models.missing)) if folders else {}


def build(bsp, tools, output, hulls=None, extra_seeds=(), reach=6000.0, models=()):
    inventory = inspect(bsp)
    if inventory['version_raw'] not in GAMES:
        raise FormatError('navmeshes need a Titanfall 2 (v37) or Apex Season 3 (v47) BSP')
    name, available = GAMES[inventory['version_raw']]
    tool = next((t for t in (tools / f'{name}.exe', tools / name) if t.is_file()), None)
    if not tool:
        raise FormatError(f'{name} is not in {tools}')
    points = sorted({*seeds(bsp, inventory), *(tuple(map(float, s)) for s in extra_seeds)})
    if not points:
        raise FormatError('the map has no spawn points; pass --seed X Y Z')
    scene, props = load_scene(bsp, inventory, models)
    output.mkdir(parents=True, exist_ok=True)
    reports = []
    with tempfile.TemporaryDirectory() as folder:
        for hull in hulls or available:
            mask = SOLID | (TITAN_CLIP if hull == 'large' and name == 'r2nav' else NPC_CLIP)
            data, count = geometry(scene, points, mask, reach)
            path = Path(folder) / f'{hull}.navg'
            path.write_bytes(data)
            target = output / f'{bsp.stem}_{hull}.nm'
            result = subprocess.run([str(tool), str(path), hull, str(target)], capture_output=True, text=True)
            report = {'hull': hull, 'triangles': count, 'seeds_given': len(points), **props}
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
    p.add_argument('--tools', type=Path, required=True, help='folder of r2nav and r5nav')
    p.add_argument('--output', type=Path, required=True, help='folder for the .nm files')
    p.add_argument('--hull', action='append', choices=HULLS, help='only these hulls (default: all)')
    p.add_argument('--seed', nargs=3, type=float, action='append', default=[], metavar=('X', 'Y', 'Z'),
                   help='another point whose ground is reachable')
    p.add_argument('--reach', type=float, default=6000, help='ignore geometry further above or below the spawn points')
    p.add_argument('--models', type=Path, action='append', default=[], metavar='FOLDER',
                   help='folder of .mdl or .rmdl files for static prop collision (repeatable)')
    args = p.parse_args(argv)
    reports = build(args.bsp, args.tools, args.output, args.hull, args.seed, args.reach, args.models)
    print(json.dumps(reports, indent=2))
    return int(any('error' in r for r in reports))


if __name__ == '__main__':
    raise SystemExit(main())
