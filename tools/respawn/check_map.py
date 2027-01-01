#!/usr/bin/env python3
"""Find the mistakes that a picture of the game would show, from the BSP alone and in seconds.

Copyright (C) 2027 MRVN-Radiant contributors. GPL-2.0-or-later. Needs numpy and Pillow.

  python tools/respawn/check_map.py maps/mp_x.bsp [more.bsp ...] [--json REPORT.json]

build_map.py runs this after every compile. Each check is a defect that reached the game, and
then the user, more than once (docs/respawn/RESPAWN_PITFALLS.md):

* void    a player at a spawn point can see past the edge of the map. The engine draws nothing
          there, so old frames stay on the screen ("hall of mirrors").
* spawn   a spawn point lies outside the coordinate limit, inside geometry, or over nothing.
* sky     a sky is drawn but the map has no sky_camera; TF1 also needs worldspawn skyname.
* sun     no light_environment, or one that shines upwards.
* cubemap none at all, or stored under another level's name, where the game does not find them.

Static props are not read: a spawn on a prop is listed as "no world floor", and a dome that is a
prop does not close a map. Exit code 1 means that something was found. A clean result is not a
test in the game.
"""
import argparse
import io
import json
import math
import re
import struct
import sys
import zipfile
from pathlib import Path

import numpy as np

from build_minimap import world_triangles
from build_navmesh import entities
from decompile_bsp import payload
from inspect_bsp import FormatError, inspect

LIMITS = {29: 16384.0, 37: 16384.0, 47: 65536.0}  # coordinate limit, units
EYE = 60.0  # units above a pilot's origin
RAYS = 192  # directions looked at from each spawn point
POINTS = 24  # spawn points looked from, spread over the map
VOID = 0.01  # share of the directions that may miss
FLOOR = 512.0  # units: a longer drop than this is no floor
HUMAN = re.compile(r'info_spawnpoint_human(_start)?$|info_player_start$')
PARTS = ('env', 'fx', 'script', 'snd', 'spawn')


def map_entities(bsp, inventory):
    """Every entity of the map: the BSP's own and those of the .ent files beside it."""
    texts = [payload(bsp, inventory, 0).decode('latin-1')]
    parts = (bsp.with_name(f'{bsp.stem}_{part}.ent') for part in PARTS)
    texts += [p.read_text(encoding='latin-1') for p in parts if p.is_file()]
    return [e for text in texts for e in entities(text)]


def vector(text):
    try:
        values = tuple(float(v) for v in text.split())
    except ValueError:
        return None
    return values if len(values) == 3 and all(map(math.isfinite, values)) else None


def spread(points, count):
    """COUNT of the points, each as far from the ones before it as possible."""
    points = np.unique(np.asarray(points, float).reshape(-1, 3), axis=0)
    if len(points) <= count:
        return points
    chosen, distance = [0], np.linalg.norm(points - points[0], axis=1)
    while len(chosen) < count:
        chosen.append(int(distance.argmax()))
        distance = np.minimum(distance, np.linalg.norm(points - points[chosen[-1]], axis=1))
    return points[chosen]


def directions(count):
    """Unit vectors spread evenly over the sphere."""
    k = np.arange(count) + 0.5
    z = 1 - 2 * k / count
    turn = math.pi * (1 + math.sqrt(5)) * k
    flat = np.sqrt(1 - z * z)
    return np.stack((flat * np.cos(turn), flat * np.sin(turn), z), 1)


def front(triangles):
    """(corner, edge, edge, normal) arrays. Drawn triangles are clockwise seen from their front."""
    a, u, v = triangles[:, 0], triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
    return a, u, v, np.cross(v, u)


def escapes(triangles, origins, rays):
    """Whether each ray misses the front of every triangle. Large triangles go first: the sky
    shell stops most rays, so the many small ones meet few."""
    a, u, v, n = front(triangles)
    order = np.argsort(-(n * n).sum(1))
    a, u, v, n = a[order], u[order], v[order], n[order]
    left, at = np.arange(len(origins)), 0
    while at < len(a) and len(left):
        step = max(256, (1 << 20) // len(left))
        part = slice(at, at + step)
        o, d = origins[left], rays[left]
        offset = o[:, None] - a[part]
        cross = np.cross(offset, d[:, None])
        facing = d @ n[part].T
        with np.errstate(divide='ignore', invalid='ignore'):
            s = (cross * v[part]).sum(2) / facing
            t = -(cross * u[part]).sum(2) / facing
            along = -(offset * n[part]).sum(2) / facing
            hit = (facing < 0) & (along > 0) & (s >= -1e-4) & (t >= -1e-4) & (s + t <= 1 + 1e-4)
        left = left[~hit.any(1)]
        at += step
    missed = np.zeros(len(origins), bool)
    missed[left] = True
    return missed


class Surroundings:
    """The first drawn surface from a point along the axes."""

    def __init__(self, triangles):
        self.triangles = triangles
        self.low = [triangles[:, :, axis].min(1) for axis in range(3)]
        self.high = [triangles[:, :, axis].max(1) for axis in range(3)]

    def over(self, point):
        """For each axis, the triangles that a line through POINT along it can meet."""
        spans = [(self.low[axis] <= point[axis]) & (self.high[axis] >= point[axis]) for axis in range(3)]
        return [self.triangles[spans[(axis + 1) % 3] & spans[(axis + 2) % 3]] for axis in range(3)]

    def embedded(self, point):
        """Whether POINT is inside geometry: nearly every surface around it turns its back to it."""
        point, backs = np.asarray(point, float), 0
        for axis, near in enumerate(self.over(point)):
            backs += sum(not nearest(near, point, axis, sign)[1] for sign in (1, -1))
        return backs >= 5

    def drop(self, point):
        """Distance to the first surface below."""
        point = np.asarray(point, float)
        return nearest(self.over(point)[2], point, 2, -1)[0]


def nearest(triangles, point, axis, sign):
    """(distance, whether its front was hit) of the first triangle from POINT along an axis."""
    a, u, v, n = front(triangles)
    ray = np.zeros(3)
    ray[axis] = sign
    cross = np.cross(point - a, ray)
    with np.errstate(divide='ignore', invalid='ignore'):
        facing = n[:, axis] * sign
        s, t = (cross * v).sum(1) / facing, -(cross * u).sum(1) / facing
        along = -((point - a) * n).sum(1) / facing
        hit = (facing != 0) & (along >= 0) & (s >= -1e-4) & (t >= -1e-4) & (s + t <= 1 + 1e-4)
    if not hit.any():
        return math.inf, True
    along, facing = along[hit], facing[hit]
    first = along.min()
    return float(first), bool((facing[along <= first + 0.01] < 0).any())


def sun_pitch(entity):
    """Degrees a light_environment looks down by. `pitch` is measured upwards and wins over `angles`."""
    try:
        if 'pitch' in entity:
            return -float(entity['pitch'])
    except ValueError:
        return 0.0
    return (vector(entity.get('angles', '')) or (0.0,))[0]


def cubemap_levels(data):
    """Names of the levels that the cubemaps in the BSP's archive belong to."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [n.replace('\\', '/').lower().split('/') for n in archive.namelist()]
    except zipfile.BadZipFile:
        return set()
    return {n[2] for n in names if n[:2] == ['materials', 'maps'] and len(n) == 4 and n[3].endswith('.vtf')}


def describe(points):
    shown = ', '.join('(' + ' '.join(f'{v:g}' for v in p) + ')' for p in points[:3])
    return shown + (f' and {len(points) - 3} more' if len(points) > 3 else '')


def main_side(mean):
    axis = int(np.abs(mean).argmax())
    return (('east', 'west'), ('north', 'south'), ('up', 'down'))[axis][int(mean[axis] < 0)]


def check(bsp, level=None):
    """{'problems': [{'check', 'message'}], 'facts': {...}} for a BSP."""
    bsp = Path(bsp)
    level = (level or bsp.stem).lower()
    inventory = inspect(bsp)
    version = inventory['version_raw']
    if version not in LIMITS:
        raise FormatError(f'unsupported BSP version {version}')
    problems = []

    def problem(kind, message):
        problems.append({'check': kind, 'message': message})

    ents = map_entities(bsp, inventory)
    classes = [e.get('classname', '') for e in ents]
    origins = {vector(e.get('origin', '')) for e in ents if HUMAN.match(e.get('classname', ''))}
    spawns = sorted(p for p in origins if p)
    drawn, full = world_triangles(bsp, inventory), world_triangles(bsp, inventory, sky=True)
    facts = {'version': version, 'entities': len(ents), 'spawns': len(spawns), 'triangles': len(drawn),
             'sky_triangles': len(full) - len(drawn), 'sky_cameras': classes.count('sky_camera'),
             'cubemaps': len(payload(bsp, inventory, 0x2A)) // 16}

    limit = LIMITS[version]
    outside = [p for p in spawns if max(map(abs, p)) >= limit]
    if outside:
        problem('spawn', f'{len(outside)} spawn points are beyond the coordinate limit of {limit:g}: {describe(outside)}')
    if not spawns:
        problem('spawn', 'the map has no human spawn points')
    elif len(full):
        inside = [p for p in spawns if p not in outside]
        around = Surroundings(full)
        buried = [p for p in inside if around.embedded(np.add(p, (0, 0, EYE)))]
        if buried:
            problem('spawn', f'{len(buried)} of {len(spawns)} spawn points are inside geometry: {describe(buried)}')
        clear = [p for p in inside if p not in buried]
        bare = [p for p in clear if around.drop(np.add(p, (0, 0, 8))) > FLOOR]
        facts['spawns_without_world_floor'] = len(bare)
        if bare:
            problem('spawn', f'{len(bare)} of {len(spawns)} spawn points have no world floor within {FLOOR:g} units '
                             f'(props are not read): {describe(bare)}')
        places = spread(clear, POINTS)
        if len(places):
            look = directions(RAYS)
            missed = escapes(full, np.repeat(places + (0, 0, EYE), RAYS, 0), np.tile(look, (len(places), 1)))
            missed = missed.reshape(len(places), RAYS)
            share = missed.mean(1)
            worst = int(share.argmax())
            facts['void'] = round(float(share[worst]), 4)
            if share[worst] > VOID:
                problem('void', f'from {int((share > VOID).sum())} of {len(places)} spawn points looked from, up to '
                                f'{100 * share[worst]:.0f}% of the view has nothing drawn, so old frames stay there '
                                f'(worst at {describe([tuple(places[worst])])}, mostly {main_side(look[missed[worst]].mean(0))}). '
                                'Close the map with sky brushes, unless a dome that is a prop closes it')

    open_sky = facts['sky_triangles'] or facts.get('void', 0) > VOID  # else the drawn world closes the map
    if version in (29, 37) and facts['sky_triangles'] and not facts['sky_cameras']:
        problem('sky', 'the map draws a sky but has no sky_camera')
    if version == 47 and open_sky and not facts['sky_cameras']:
        problem('sky', 'no sky_camera: sky pixels keep old frames in Apex')
    if version == 29 and open_sky and not any(e.get('classname') == 'worldspawn' and e.get('skyname') for e in ents):
        problem('sky', 'worldspawn has no skyname, so Titanfall 1 draws a black sky')

    suns = [sun_pitch(e) for e in ents if e.get('classname') == 'light_environment']
    facts['sun_pitch'] = suns
    if not suns:
        problem('sun', 'the map has no light_environment')
    elif min(suns) <= 0:
        problem('sun', f'a light_environment does not shine down (it looks down by {min(suns):g} degrees). Set "pitch" to a negative number')

    if not facts['cubemaps']:
        problem('cubemap', 'the map has no cubemaps')
    levels = cubemap_levels(payload(bsp, inventory, 0x28))
    if levels and level not in levels:
        problem('cubemap', f'the cubemaps are stored for {", ".join(sorted(levels))}, so the game does not find them for {level}')
    return {'path': str(bsp), 'level': level, 'problems': problems, 'facts': facts}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('bsp', nargs='+', type=Path)
    parser.add_argument('--level', help='name the map gets in the game, if the file is called something else')
    parser.add_argument('--json', type=Path, help='also write the reports to this file')
    args = parser.parse_args(argv)
    reports = []
    for path in args.bsp:
        try:
            report = check(path, args.level)
        except (OSError, FormatError, ValueError, struct.error) as error:
            report = {'path': str(path), 'problems': [{'check': 'read', 'message': str(error)}], 'facts': {}}
        reports.append(report)
        print(f'{path}: {len(report["problems"]) or "no"} problems found')
        for item in report['problems']:
            print(f'  {item["check"]}: {item["message"]}')
        print('  ' + ', '.join(f'{k} {v}' for k, v in report['facts'].items()))
    if args.json:
        args.json.write_text(json.dumps(reports, indent=2) + '\n', encoding='utf-8')
    return int(any(r['problems'] for r in reports))


if __name__ == '__main__':
    sys.exit(main())
