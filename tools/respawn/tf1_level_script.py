#!/usr/bin/env python3
"""Write the level scripts a Titanfall 1 / Titanfall Online map needs, from its entities.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
Original scripts; nothing is copied from the game.

The game ends every match with an evac dropship. Its script stops the server ("level.evacNode not
set") on a map that names no place for it, so the level script either names them or turns the evac off.
Naming follows retail maps (info_target entities):
  escape_node<N>, evac_location<N> or evac_point<N>   where the dropship hovers
  spec_cam<N>                                         the spectators' view of node N
  spacenode, intro_spacenode or end_spacenode         where the ship comes from and leaves to
Megaturrets need their client script, or the client stops with a script error.
"""
import argparse
import math
from pathlib import Path
import re

from entity_text import parse_entities, parse_partition
from inspect_bsp import inspect
from lighting import payload

NODE = re.compile(r'(escape_node|evac_location|evac_point)_?0*(\d+)', re.IGNORECASE)
SPACE = ('spacenode', 'intro_spacenode', 'end_spacenode')
TURRETS = {'npc_turret_mega': 'client/objects/cl_ai_turret',
           'npc_turret_mega_bb': 'client/objects/cl_ai_turret_bb'}


def vector(text):
    values = [float(v) for v in (text or '0 0 0').split()]
    if len(values) != 3 or not all(map(math.isfinite, values)):
        raise ValueError(f'not a position or angle: {text!r}')
    return values


def map_entities(bsp, files=()):
    """Every entity as a dict: the BSP's own and those of its _*.ent partitions."""
    raw = payload(bsp, inspect(bsp), 0)[0] or b''
    found = parse_entities(raw.decode('latin-1'))
    for path in files:
        if path.suffix.lower() == '.ent':
            found += parse_partition(path.read_bytes())
    return [dict(pairs) for pairs in found]


def default_camera(node):
    """Behind and above the ship, looking at it, for a node without a spec_cam."""
    x, y, z = vector(node.get('origin'))
    yaw = math.radians(vector(node.get('angles'))[1])
    return [x - 700 * math.cos(yaw), y - 700 * math.sin(yaw), z + 300], [20.0, math.degrees(yaw), 0.0]


def evac(entities):
    """(nodes, space, warnings): nodes are (name, camera origin, camera angles)."""
    named = {}
    for entity in entities:
        if entity.get('targetname') and entity.get('origin'):
            named.setdefault(entity['targetname'].lower(), entity)
    nodes, warnings = [], []
    for name, entity in named.items():
        match = NODE.fullmatch(name)
        if not match:
            continue
        camera = named.get(f'spec_cam{int(match[2])}')
        origin, angles = ((vector(camera['origin']), vector(camera.get('angles'))) if camera
                          else default_camera(entity))
        nodes.append((int(match[2]), entity['targetname'], origin, angles))
    nodes.sort()
    if not nodes:
        return [], None, warnings
    space = next((named[name] for name in SPACE if name in named), None)
    if space is None:
        # Retail flies the ship into the room of the 3D sky.
        space = next((e for e in entities if e.get('classname') == 'sky_camera' and e.get('origin')), None)
        warnings.append('no spacenode: the evac ship comes from ' + ('the sky_camera' if space else 'above its node'))
    if space is None:
        node = named[nodes[0][1].lower()]
        x, y, z = vector(node['origin'])
        space = {'origin': f'{x} {y} {z + 1000}', 'angles': node.get('angles')}
    return [row[1:] for row in nodes], (vector(space['origin']), vector(space.get('angles'))), warnings


def squirrel_vector(values):
    return 'Vector( ' + ', '.join(f'{v:.3f}' for v in values) + ' )'


def level_scripts(entities, map_name):
    """({path below the mod: text}, warnings)"""
    nodes, space, warnings = evac(entities)
    lines = [f'// Level script of {map_name}, written by MRVN-Radiant (tf1_level_script.py).', '',
             'function EntitiesDidLoad()', '{']
    if nodes:
        lines += ['\tif ( !EvacEnabled() )', '\t\treturn', '']
        lines += [f'\tEvac_AddLocation( "{name}", {squirrel_vector(origin)}, {squirrel_vector(angles)} )'
                  for name, origin, angles in nodes]
        lines += [f'\tEvac_SetSpaceNode( CreateScriptRef( {squirrel_vector(space[0])}, {squirrel_vector(space[1])} ) )',
                  '\tEvac_SetupDefaultVDUs()']
    else:
        warnings.append('no escape_node<N>: matches end without the evac dropship')
        lines.append('\tlevel.evacEnabled = false  // the map has no escape_node<N>')
    scripts = {f'scripts/vscripts/mp/{map_name}.nut': '\n'.join(lines + ['}', ''])}
    classes = {entity.get('classname') for entity in entities}
    includes = [script for name, script in TURRETS.items() if name in classes]
    if includes:
        scripts[f'scripts/vscripts/client/levels/cl_{map_name}.nut'] = '\n'.join(
            [f'// Client level script of {map_name}, written by MRVN-Radiant (tf1_level_script.py).', '',
             'function main()', '{'] +
            [f'\tIncludeFileAllowMultipleLoads( "{script}" )' for script in includes] + ['}', ''])
    return scripts, warnings


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('bsp', type=Path)
    p.add_argument('--output', type=Path, required=True, help='mod or asset folder; scripts/vscripts/ goes below it')
    p.add_argument('--force', action='store_true', help='replace existing scripts')
    args = p.parse_args()
    files = sorted(args.bsp.parent.glob(args.bsp.stem + '_*.ent'))
    scripts, warnings = level_scripts(map_entities(args.bsp, files), args.bsp.stem)
    for relative in scripts:
        if (args.output / relative).exists() and not args.force:
            p.error(f'{args.output / relative} exists (--force replaces it)')
    for relative, text in scripts.items():
        (args.output / relative).parent.mkdir(parents=True, exist_ok=True)
        (args.output / relative).write_bytes(text.encode('utf-8'))
        print(args.output / relative)
    for warning in warnings:
        print('warning: ' + warning)


if __name__ == '__main__':
    main()
