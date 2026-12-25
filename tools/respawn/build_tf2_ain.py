#!/usr/bin/env python3
"""Build maps/graphs/<map>.ain (version 57) for a Titanfall 2 map from its BSP and Titan navmesh.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

Titanfall 2's AI walks on navmeshes, but its scripts still ask the AIN file for drop spots:
Attrition starts no soldiers without one, and Titanfall falls back to a spawn point. What they
read are the graph's *script nodes*. CAI_NetworkBuilder::InitScriptNodes (server.dll RVA
0x391040, sha256 a5ca3a25...) makes them from the Titan (large) navmesh: at the centre of
every polygon without flag 2 it drops a box as wide as the Titan and half as tall from half
its height above to 1.5 heights below, and keeps where it lands, at most 4,000. On top of that every script node
has 64 bits, 8 per analysis, one per 45-degree yaw, set by the scripts' own tests
(sh_flightpath.gnut, _replacement_titans_drop.gnut).

Path nodes are left out, as in six of retail's 22 graphs (Coliseum and live fire maps).

  python tools/respawn/build_tf2_ain.py --bsp maps/mp_name.bsp --navmesh maps/navmesh/mp_name_large.nm
  python tools/respawn/build_tf2_ain.py --mod MOD          # every map of a built Northstar mod
  python tools/respawn/build_tf2_ain.py --inspect FILE.ain

Static props count only when --models names a folder with their .mdl files, as for
build_navmesh.py. The dropship bits stay 0 (no zipline drops; retail's mp_crashsite3 has
none either).
"""
import argparse
import json
import struct
import sys
from pathlib import Path

import build_tf1_ain
from build_navmesh import entities
from build_tf1_ain import Collision
from decompile_bsp import collision_owners
from inspect_bsp import FormatError, inspect
from prop_collision import Models, brush_pieces, dot, game_lump_props, model_collision, placement
from tf1_flight import Analysis
from validate_records import load_raw_payload, load_records

VERSION, SCRIPT_VERSION = 57, 21    # AIN_REV in sh_consts.gnut
MAX_SCRIPT_NODES = 4000
TITAN_HEIGHT = 235.0
# The dropped box is as wide as the Titan but half as tall (0x353620 halves maxs.z).
TITAN_MINS, TITAN_MAXS = (-60.0, -60.0, 0.0), (60.0, 60.0, 0.5 * TITAN_HEIGHT)
DROP_MASK = 0x2400B                 # every hull is dropped with it, the Titan's too (0x391184)
POLYGON_DISABLED = 2                # tested at 0x391168
PROP = 0x60                         # primitive kind of a static prop
TILE_HEADER, POLYGON = 104, 48      # bytes, navmesh set version 5
# Bit offsets of the analyses in a multiplayer map (AddAinAnalysisIndex's order).
TITAN_BITS, DOGFIGHT_BITS = 16, (24, 32)
TITAN_DROP = {'mins': (-65, -65, 0), 'maxs': (65, 65, 240), 'mask': 0x20400B}


def polygon_centres(data):
    """(centre, flags) of every polygon of a Titanfall 2 navmesh, in tile order."""
    try:
        magic, version, tiles = struct.unpack_from('<4sii', data)
        if magic != b'TESM' or version != 5:
            raise FormatError('not a Titanfall 2 navmesh (set version 5)')
        at, found = data.index(b'VAND') - 8 if tiles else len(data), []
        for _ in range(tiles):
            _, size = struct.unpack_from('<Ii', data, at)
            at += 8
            header = struct.unpack_from('<4s15i', data, at)
            if header[0] != b'VAND' or size <= 0:
                raise FormatError('bad navmesh tile')
            for k in range(header[6]):
                polygon = at + TILE_HEADER + 12 * header[8] + POLYGON * k
                found.append((struct.unpack_from('<3f', data, polygon + 36), struct.unpack_from('<H', data, polygon + 28)[0]))
            at += size
    except (struct.error, ValueError) as e:
        raise FormatError(f'truncated navmesh: {e}') from e
    return found


def drop(world, point):
    """Where the Titan's hull lands at POINT, or None (the test at 0x391193-0x3911bb)."""
    x, y, z = point
    result = world.trace((x, y, z + 0.5 * TITAN_HEIGHT), (x, y, z - 1.5 * TITAN_HEIGHT), TITAN_MINS, TITAN_MAXS, DROP_MASK)
    return None if result['start_solid'] or result['fraction'] == 1.0 else result['end']


def script_nodes(world, polygons):
    """Polygons without any flag are ground build_navmesh.py found no way to (a roof, the
    top of the sky shell); retail's all have one."""
    found = [drop(world, centre) for centre, flags in polygons if flags and not flags & POLYGON_DISABLED]
    return [p for p in found if p is not None]


def load_world(bsp, inventory, folders, warnings):
    records = load_records(bsp, inventory)
    world = Collision(records, 37)
    models, collision, triangles = Models(folders), {}, {}
    placed = game_lump_props(load_raw_payload(bsp, inventory, 0x23))
    for name in sorted({p['model'] for p in placed}):
        path = models.find(name)
        if path is None:
            warnings.append(f'{name}: no model file; its props are left out')
            collision[name] = []
            continue
        data = path.read_bytes()
        collision[name] = brush_pieces(data)
        if not collision[name]:
            triangles[name] = [t for _, t in model_collision(data)[1]]
    # Only the props the map's collision lists stop anything.
    count = 0
    for (kind, index), contents in sorted(collision_owners(records)[0].items()):
        if kind != PROP or index >= len(placed):
            continue
        p, count = placed[index], count + 1
        move, turn = (placement(p['angles'], at, scale) for at, scale in ((p['origin'], p['scale']), ((0, 0, 0), 1.0)))
        for points, planes, _ in collision[p['model']]:
            moved = []
            for normal, distance in planes:
                normal = turn(normal)
                moved.append((normal, distance * p['scale'] + dot(normal, p['origin'])))
            world.add_brush([move(q) for q in points], moved, contents, (PROP, index))
        for t in triangles.get(p['model'], ()):
            before = len(world.tris)
            world.add_triangle([move(q) for q in t], contents)
            world.primitives += [(PROP, index)] * (len(world.tris) - before)
    world.use_native()
    return world, count


def data_bits(world, nodes, blockers):
    """The 64 bits of each node. The Titan's follow _replacement_titans_drop.gnut's
    TitanFindDropNodes with the impact point taken as the node itself (the animation's
    offset is game data); the dogfights are flown high above, so all their yaws are allowed."""
    analysis = Analysis([], [], world, blockers, None)
    titan = dict(TITAN_DROP)
    sky = sum(0xff << shift for shift in DOGFIGHT_BITS)
    out = []
    for origin in nodes:
        allowed = analysis.titan(titan, origin, 0.0)    # without an offset every yaw is the same
        out.append(sky | (0xff << TITAN_BITS if allowed else 0))
    return out


def serialize(revision, crc, nodes, bits):
    out = bytearray(struct.pack('<4I', VERSION, revision, crc, 0))
    out += struct.pack('<Ih', 0, 0)                         # links, traverse records
    out += struct.pack('<ihh', 0, 0, 0) * 5                 # zones of each hull
    out += struct.pack('<3i', 0, 0, SCRIPT_VERSION)         # clusters, cluster links
    out += struct.pack('<i', len(nodes))
    for origin, value in zip(nodes, bits):
        out += struct.pack('<3fQ', *origin, value)
    return bytes(out + struct.pack('<i', 0))                # hints


def read_graph(data):
    """Parse a v57 graph completely: build_tf1_ain's fields plus script_nodes and hints."""
    if len(data) < 4 or struct.unpack_from('<I', data)[0] != VERSION:
        raise FormatError('not a version 57 AIN')
    graph, at = build_tf1_ain.parse_graph(data)
    try:
        count, = struct.unpack_from('<i', data, at)
        nodes = [struct.unpack_from('<3fQ', data, at + 4 + 20 * k) for k in range(count)]
        at += 4 + 20 * count
        hints, = struct.unpack_from('<i', data, at)
        graph.update(script_nodes=nodes, hints=struct.unpack_from(f'<{hints}h', data, at + 4))
    except struct.error as e:
        raise FormatError(f'truncated AIN: {e}') from e
    if at + 4 + 2 * hints != len(data):
        raise FormatError(f'{len(data) - at - 4 - 2 * hints} bytes after the hints')
    return graph


def build(bsp, navmesh, models=()):
    inventory = inspect(bsp)
    if inventory['version_raw'] != 37:
        raise FormatError('version 57 graphs are for Titanfall 2 (v37) maps')
    warnings = []
    polygons = polygon_centres(Path(navmesh).read_bytes())
    world, props = load_world(bsp, inventory, models, warnings)
    nodes = script_nodes(world, polygons)
    if len(nodes) > MAX_SCRIPT_NODES:
        warnings.append(f'{len(nodes)} script nodes; the engine holds {MAX_SCRIPT_NODES}, the rest are left out')
        nodes = nodes[:MAX_SCRIPT_NODES]
    if not nodes:
        raise FormatError('no Titan stands anywhere on this navmesh; no graph written')
    texts = [load_raw_payload(bsp, inventory, 0).decode('latin-1')]
    texts += [p.read_text('latin-1') for p in sorted(bsp.parent.glob(f'{bsp.stem}_*.ent'))]
    ents = [dict(e) for t in texts for e in entities(t)]
    blockers = [dict(e, origin=tuple(map(float, e.get('origin', '0 0 0').split()))) for e in ents
                if e.get('classname') in ('info_hardpoint', 'info_spawnpoint_flag')]
    bits = data_bits(world, nodes, blockers)
    revision = inventory['revision']
    return serialize(revision, 0, nodes, bits), {
        'polygons': len(polygons), 'script_nodes': len(nodes),
        'titan_nodes': sum(b >> TITAN_BITS & 0xff != 0 for b in bits), 'props': props, 'warnings': warnings}


def add_to_mod(mod, models=()):
    """Write mod/maps/graphs/<map>.ain for every map of MOD that has a Titan navmesh."""
    maps, reports = Path(mod) / 'mod' / 'maps', {}
    for bsp in sorted(maps.glob('*.bsp')):
        navmesh = maps / 'navmesh' / f'{bsp.stem}_large.nm'
        if not navmesh.is_file():
            reports[bsp.stem] = {'skipped': 'no Titan navmesh'}
            continue
        try:
            data, reports[bsp.stem] = build(bsp, navmesh, models)
        except FormatError as e:
            reports[bsp.stem] = {'skipped': str(e)}
            continue
        (maps / 'graphs').mkdir(exist_ok=True)
        (maps / 'graphs' / f'{bsp.stem}.ain').write_bytes(data)
    return reports


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--bsp', type=Path)
    parser.add_argument('--navmesh', type=Path, help='the <map>_large.nm; default: navmesh/ beside the BSP')
    parser.add_argument('--output', type=Path, help='default: graphs/<map>.ain beside the BSP')
    parser.add_argument('--mod', type=Path, help='a built Northstar mod (the folder with mod.json)')
    parser.add_argument('--models', type=Path, action='append', default=[], metavar='DIR')
    parser.add_argument('--inspect', type=Path, metavar='AIN')
    args = parser.parse_args(argv)
    if args.inspect:
        g = read_graph(args.inspect.read_bytes())
        report = {'revision': g['revision'], 'nodes': len(g['nodes']), 'links': len(g['links']), 'clusters': len(g['clusters']),
                  'script_nodes': len(g['script_nodes']), 'hints': len(g['hints']), 'script_version': g['trailer']}
    elif args.mod:
        report = add_to_mod(args.mod, args.models)
    elif args.bsp:
        data, report = build(args.bsp, args.navmesh or args.bsp.parent / 'navmesh' / f'{args.bsp.stem}_large.nm', args.models)
        output = args.output or args.bsp.parent / 'graphs' / f'{args.bsp.stem}.ain'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
        report['output'] = str(output)
    else:
        parser.error('give --bsp, --mod or --inspect')
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (FormatError, OSError) as e:
        sys.exit(f'error: {e}')
