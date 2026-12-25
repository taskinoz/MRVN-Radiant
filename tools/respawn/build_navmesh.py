#!/usr/bin/env python3
"""Bake Respawn navmeshes (<map>_<hull>.nm) from a Titanfall 2 or Apex Season 3 BSP.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

Reads the collision the engine uses straight from the BSP and hands it, in memory, to
tools/respawn/navmesh's r2navbake (v37) or r5navbake (v47) library for each hull; no
other file format is written on the way. Ground that can be walked, jumped or climbed to from a
spawn point is kept; player clip stops jumps, so they do not leave the playable area.
The files go in a Northstar mod's mod/maps/navmesh/ (--mod adds them to a built mod)
or an Apex game's maps/navmesh/.

Static prop collision lives in the models: pass the folders that hold them with
--models (.mdl from a VPK, or .rmdl exported from an RPak). Props whose model is not
there are left out and listed. Brush entities are not read.

  cmake -S tools/respawn/navmesh -B BUILD && cmake --build BUILD --config Release
  python tools/respawn/build_navmesh.py --bsp maps/mp_name.bsp \\
      --tools BUILD/Release --output MOD/mod/maps/navmesh
"""
import argparse
from array import array
import ctypes
import json
import math
import re
import struct
import sys
from pathlib import Path

from inspect_bsp import FormatError, inspect
from port_tf2_to_apex import collision_owners, brush_triangles
from prop_collision import Models, bvh_leaf_triangles, game_lump_props
from tricoll import triangle_indices
from validate_records import load_raw_payload, load_records

HULLS = ('small', 'med_short', 'medium', 'large', 'extra_large')
GAMES = {37: ('r2navbake', HULLS[:4]), 47: ('r5navbake', HULLS)}
SOLID = 0x1 | 0x2 | 0x8  # SOLID, WINDOW, GRATE
PLAYER_CLIP, NPC_CLIP, TITAN_CLIP = 0x10000, 0x20000, 0x200000
SEED_CLASS = re.compile(r'info_spawnpoint_(?!combatrange_)|info_player_start$')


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


def facing_up(a, b, c):
    """World triangle collision is two-sided in both engines (traced in game)."""
    return (a, b, c) if (b[0] - a[0]) * (c[1] - a[1]) > (b[1] - a[1]) * (c[0] - a[0]) else (a, c, b)


def titanfall2_triangles(records, prop=None):
    """(contents, triangle) of world collision.

    Brush faces are counter-clockwise from outside; other triangles are turned to face up.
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
                t = tuple(tuple(records[3][h[6] + v]) for v in triangle_indices(word))
                if len(set(t)) == 3:
                    yield contents, facing_up(*t)
        elif kind == 0x60 and prop:
            yield from prop(index, contents)
        elif kind == 0x60:
            omitted += 1
        else:
            raise FormatError(f'Unsupported world collision kind {kind:#x}')
    if omitted:
        print(f'note: {omitted} static props are not in the navmesh (no --models)', file=sys.stderr)


def apex_triangles(models, vertices, masks, props, nodes, leaves, packed, prop=None):
    """(contents, triangle) of the worldspawn BVH of a v47 BSP, remap's or retail."""
    start, data_start, vertex_start, flags, *frame = struct.unpack_from('<4i4f', models, 0x20)
    omitted = 0

    def contents(index):
        return struct.unpack_from('<I', masks, 4 * index)[0]

    for what, mask, found in bvh_leaf_triangles(leaves, 4 * data_start, vertices, 12 * vertex_start, packed, 6 * vertex_start, frame, nodes, 64 * start,
                                             lambda index: None, lambda mask, header: contents(props[(header & 0xfff) * 8 + 3])):
        if what == 'tri':
            yield mask, facing_up(*found)
        elif prop:
            # Retail sets the top bit. A prop's 0x8 parts (godrays, decals, casings) stop nothing.
            yield from ((c & ~0x8, t) for c, t in prop(found & 0x7fffffff, None))
        else:
            omitted += 1
    if omitted:
        print(f'note: {omitted} static props are not in the navmesh (no --models)', file=sys.stderr)


def geometry(scene, seed_points, mask, reach):
    """(solid, blockers, count): float arrays of 9 per triangle, those matching MASK and those
    of player clip only (they stop jumps), near the seeds' heights."""
    low = min((s[2] for s in seed_points), default=-math.inf) - reach
    high = max((s[2] for s in seed_points), default=math.inf) + reach
    solid, blockers = array('f'), array('f')
    for contents, t in scene:
        if contents & (mask | PLAYER_CLIP) and min(p[2] for p in t) >= low and max(p[2] for p in t) <= high:
            (solid if contents & mask else blockers).extend(v for p in t for v in p)
    count = len(solid) // 9
    if not count:
        raise FormatError('no solid collision triangles')
    return solid, blockers, count


def baker(tools, name):
    """The navbake library NAME (r2navbake, r5navbake) in the folder TOOLS."""
    for path in (tools / f'{name}.dll', tools / f'{name}.so', tools / f'lib{name}.so'):
        if path.is_file():
            lib = ctypes.CDLL(str(path.resolve()))
            floats = ctypes.POINTER(ctypes.c_float)
            lib.nb_bake.argtypes = [floats, ctypes.c_uint32, floats, ctypes.c_uint32, floats, ctypes.c_uint32,
                                    ctypes.c_char_p, ctypes.c_char_p, ctypes.c_float, ctypes.c_char_p, ctypes.c_int]
            lib.nb_bake.restype = ctypes.c_int
            return lib
    return None


def bake(lib, solid, blockers, seed_points, hull, target, outside):
    """Run the baker on the arrays; returns its report (dict) or raises FormatError."""
    def pointer(values):
        data = (ctypes.c_float * max(len(values), 1)).from_buffer(values if len(values) else array('f', [0.0]))
        return ctypes.cast(data, ctypes.POINTER(ctypes.c_float))
    seeds = array('f', (v for s in seed_points for v in s))
    message = ctypes.create_string_buffer(4096)
    status = lib.nb_bake(pointer(solid), len(solid) // 9, pointer(blockers), len(blockers) // 9, pointer(seeds),
                         len(seed_points), hull.encode(), str(target).encode('utf-8'), outside, message, len(message))
    text = message.value.decode('utf-8', 'replace')
    if status:
        raise FormatError(text)
    return json.loads(text)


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


def build(bsp, tools, output, hulls=None, extra_seeds=(), reach=6000.0, models=(), outside=512.0):
    inventory = inspect(bsp)
    if inventory['version_raw'] not in GAMES:
        raise FormatError('navmeshes need a Titanfall 2 (v37) or Apex Season 3 (v47) BSP')
    name, available = GAMES[inventory['version_raw']]
    lib = baker(Path(tools), name)
    if lib is None:
        raise FormatError(f'{name} is not in {tools}')
    points = sorted({*seeds(bsp, inventory), *(tuple(map(float, s)) for s in extra_seeds)})
    if not points:
        raise FormatError('the map has no spawn points; pass --seed X Y Z')
    scene, props = load_scene(bsp, inventory, models)
    output.mkdir(parents=True, exist_ok=True)
    reports = []
    for hull in hulls or available:
        mask = SOLID | (TITAN_CLIP if hull == 'large' and name == 'r2navbake' else NPC_CLIP)
        solid, blockers, count = geometry(scene, points, mask, reach)
        target = output / f'{bsp.stem}_{hull}.nm'
        report = {'hull': hull, 'triangles': count, 'seeds_given': len(points), **props}
        try:
            report.update(bake(lib, solid, blockers, points, hull, target, outside), bytes=target.stat().st_size)
        except FormatError as e:
            target.unlink(missing_ok=True)
            report['error'] = f'navbake: {e}'
        reports.append(report)
    return reports


def add_to_mod(mod, tools, models=()):
    """Bake navmeshes, and the AIN graph made from them, for the maps of a Northstar mod
    folder (the one with mod.json), in place.

    A hull without room to stand at a spawn point is reported and left out.
    """
    maps = sorted((mod / 'mod/maps').glob('*.bsp'))
    if not maps:
        raise FormatError(f'{mod} has no mod/maps/*.bsp')
    reports = {}
    for bsp in maps:
        reports[bsp.stem] = build(bsp, tools, mod / 'mod/maps/navmesh', models=models)
        for r in reports[bsp.stem]:
            print(f"{bsp.stem} {r['hull']} navmesh: {r.get('error') or str(r['reachable']) + ' polygons'}", file=sys.stderr)
        if all('error' in r for r in reports[bsp.stem]):
            raise FormatError(f'no navmesh of {bsp.stem} could be baked')
    # The scripts look for Titan and drop pod spots in the AIN, which is made from the Titan navmesh.
    import build_tf2_ain
    for name, graph in build_tf2_ain.add_to_mod(mod, models).items():
        print(f"{name} graph: {graph.get('skipped') or str(graph['script_nodes']) + ' script nodes'}", file=sys.stderr)
    return reports


def add_arguments(parser):
    """The options of a port builder that packages navmeshes."""
    parser.add_argument('--navmesh-tools', type=Path, metavar='FOLDER',
                        help='folder of r2navbake (tools/respawn/navmesh): add navmeshes to the mod')
    parser.add_argument('--navmesh-models', type=Path, action='append', default=[], metavar='FOLDER',
                        help='folder of .mdl files for static prop collision (repeatable)')


def package(mod, args):
    """Add navmeshes when the builder was given --navmesh-tools; returns the reports."""
    tools = getattr(args, 'navmesh_tools', None)
    return add_to_mod(mod, tools, getattr(args, 'navmesh_models', ())) if tools else None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--bsp', type=Path)
    source.add_argument('--mod', type=Path, help='a built Northstar mod folder: add navmeshes for its maps to it')
    p.add_argument('--tools', type=Path, required=True, help='folder of the r2navbake and r5navbake libraries')
    p.add_argument('--output', type=Path, help='folder for the .nm files (with --bsp)')
    p.add_argument('--hull', action='append', choices=HULLS, help='only these hulls (default: all)')
    p.add_argument('--seed', nargs=3, type=float, action='append', default=[], metavar=('X', 'Y', 'Z'),
                   help='another point whose ground is reachable')
    p.add_argument('--reach', type=float, default=6000, help='ignore geometry further above or below the spawn points')
    p.add_argument('--outside', type=float, default=512,
                   help='how far past the bounds of walkable ground islands reached by jumping are kept; raise it on voxel terrain')
    p.add_argument('--models', type=Path, action='append', default=[], metavar='FOLDER',
                   help='folder of .mdl or .rmdl files for static prop collision (repeatable)')
    args = p.parse_args(argv)
    if args.mod:
        if args.output or args.hull or args.seed or args.outside != 512:
            p.error('--mod takes neither --output, --hull, --seed nor --outside')
        print(json.dumps(add_to_mod(args.mod, args.tools, args.models), indent=2))
        return 0
    if not args.output:
        p.error('--bsp needs --output')
    reports = build(args.bsp, args.tools, args.output, args.hull, args.seed, args.reach, args.models, args.outside)
    print(json.dumps(reports, indent=2))
    return int(any('error' in r for r in reports))


if __name__ == '__main__':
    raise SystemExit(main())
