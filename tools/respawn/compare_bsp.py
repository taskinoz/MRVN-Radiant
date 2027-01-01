#!/usr/bin/env python3
"""Say what differs between two BSPs: lumps, entities, sky, cubemaps, lights and light level.

Copyright (C) 2027 MRVN-Radiant contributors. GPL-2.0-or-later. Needs numpy and Pillow.

  python tools/respawn/compare_bsp.py OLD.bsp NEW.bsp [--lumps] [--json REPORT.json]

Three questions it answers:

* Did this compiler change alter the output? "identical" ignores the compile time in the header and
  the compiler's command line in worldspawn, and compares the .ent and .bsp_lump files too.
* Is this test copy fit to compare with retail? "not alike" lists what makes a comparison of light or
  reflections worthless: another sky or fog, lights left out, other cubemaps.
* Did the map get brighter since the published build? It decodes the baked sky light as the game's
  shader does (docs/respawn/RESPAWN_LIGHTING.md) and prints the ratio.

Exit code 0: identical. 1: different. 2: a file could not be read.
"""
import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np

from check_map import PARTS, cubemap_levels, map_entities
from decompile_bsp import payload
from inspect_bsp import FormatError, inspect

ENTITIES, CUBEMAPS, PAKFILE, HEADERS, SKY_LIGHT, PROPS = 0x00, 0x2A, 0x28, 0x53, 0x62, 0x23
COMMAND = re.compile(rb'"_q3map2_(cmdline|version)" "[^"]*"\n?')
# What a comparison of light needs to be the same: classes, and the keys that matter. None: all keys.
SURROUNDINGS = {
    'sky_camera': None, 'env_fog_controller': None, 'light_environment': None, 'env_tonemap_controller': None,
    'light_environment_volume': None, 'envmap_volume': None, 'color_correction': None, 'env_cubemap': ('origin',),
}
LIGHTS = re.compile(r'light(_spot|_dynamic)?$|light_environment|env_projectedtexture$')
SKIP = {'editorclass', 'id', 'hammerid'}
BRIGHTER = 1.1  # ratio of the mean light worth a warning; below 1/this is as bad


def digest(data):
    return hashlib.sha256(data).hexdigest()


def numbers(text):
    """The text with its numbers in one spelling: "1.50 0" is "1.5 0"."""
    return ' '.join(f'{float(w):g}' if re.fullmatch(r'-?\d*\.?\d+(e-?\d+)?', w) else w for w in text.split())


def entity_key(entity):
    return tuple(sorted((k, numbers(v)) for k, v in entity.items()
                        if k not in SKIP and not k.startswith('_q3map2')))


def light_level(bsp, inventory):
    """{'mean', 'median', 'p95'} of the baked sky light, linear, or None when there is none to read."""
    headers = np.frombuffer(payload(bsp, inventory, HEADERS), np.dtype([('type', '<u4'), ('w', '<u2'), ('h', '<u2')]))
    data = payload(bsp, inventory, SKY_LIGHT)
    sizes = [int(h['w']) * int(h['h']) * 4 for h in headers]
    if not data or len(data) != 2 * sum(sizes):  # plane A (colour), then plane B, for each page
        return None
    at, values = 0, []
    for size in sizes:
        texels = np.frombuffer(data, 'u1', size, at).reshape(-1, 4)
        texels = texels[texels[:, :3].any(1)]  # unused parts of a page are black
        texels = texels[::max(1, len(texels) // 200000)].astype(np.float32) / 255
        colour = np.where(texels[:, :3] <= 0.04045, texels[:, :3] / 12.92, ((texels[:, :3] + 0.055) / 1.055) ** 2.4)
        values.append((colour @ np.float32((0.2126, 0.7152, 0.0722))) * (texels[:, 3] * 3.984375 + 0.015625))
        at += 2 * size
    values = np.concatenate(values) if values else np.zeros(0)
    if not len(values):
        return None
    return {'mean': float(values.mean()), 'median': float(np.median(values)), 'p95': float(np.percentile(values, 95))}


def without_offset(data):
    """A GAME_LUMP without the position in the file that its one entry holds."""
    return data[:12] + bytes(4) + data[16:] if data[:4] == b'\1\0\0\0' and len(data) >= 20 else data


def read(bsp):
    """Everything about one map that the comparison uses."""
    bsp = Path(bsp)
    inventory = inspect(bsp)
    lumps = {}
    for entry in inventory['lumps']:
        data = payload(bsp, inventory, entry['index'])
        if entry['index'] == ENTITIES:
            data = COMMAND.sub(b'', data)
        if entry['index'] == PROPS:
            data = without_offset(data)
        if data:
            lumps[entry['index']] = (entry['name'] or f'0x{entry["index"]:02X}', len(data), digest(data), entry['version'])
    files = {}
    for part in PARTS:
        path = bsp.with_name(f'{bsp.stem}_{part}.ent')
        if path.is_file():
            files[part] = digest(path.read_bytes())
    props = without_offset(payload(bsp, inventory, PROPS))
    return {'path': str(bsp), 'version': inventory['version_raw'], 'lumps': lumps, 'files': files,
            'entities': map_entities(bsp, inventory), 'light': light_level(bsp, inventory),
            'cubemaps': len(payload(bsp, inventory, CUBEMAPS)) // 16, 'props': digest(props),
            'cubemap_levels': sorted(cubemap_levels(payload(bsp, inventory, PAKFILE))), 'level': bsp.stem.lower()}


def surroundings(data):
    found = collections.defaultdict(collections.Counter)
    for entity in data['entities']:
        name = entity.get('classname', '')
        if name in SURROUNDINGS:
            keys = SURROUNDINGS[name]
            found[name][tuple(kv for kv in entity_key(entity) if keys is None or kv[0] in keys)] += 1
    return found


def compare(old, new):
    """The differences between two read() results."""
    report = {'old': old['path'], 'new': new['path'], 'lumps': [], 'files': [], 'entities': {}, 'not_alike': []}
    if old['version'] != new['version']:
        report['not_alike'].append(f'BSP version {old["version"]} and {new["version"]}')
    for index in sorted(old['lumps'].keys() | new['lumps'].keys()):
        a, b = old['lumps'].get(index), new['lumps'].get(index)
        if a != b:
            report['lumps'].append({'index': index, 'name': (a or b)[0], 'old_bytes': a[1] if a else 0, 'new_bytes': b[1] if b else 0})
    report['files'] = [part for part in PARTS if old['files'].get(part) != new['files'].get(part)]

    before, after = (collections.Counter(entity_key(e) for e in d['entities']) for d in (old, new))
    changed = collections.defaultdict(lambda: [0, 0])
    for side, rest in enumerate((before - after, after - before)):
        for key, count in rest.items():
            changed[dict(key).get('classname', '?')][side] += count
    report['entities'] = {name: {'only_old': a, 'only_new': b} for name, (a, b) in sorted(changed.items())}

    here, there = surroundings(old), surroundings(new)
    for name in SURROUNDINGS:
        if here[name] != there[name]:
            a, b = sum(here[name].values()), sum(there[name].values())
            report['not_alike'].append(f'{name}: {a} and {b}' if a != b else f'{name}: other keys or places')
    lights = [collections.Counter(entity_key(e) for e in d['entities'] if LIGHTS.match(e.get('classname', ''))) for d in (old, new)]
    if lights[0] != lights[1]:
        report['not_alike'].append(f'lights: {sum((lights[0] - lights[1]).values())} only in the old map, '
                                   f'{sum((lights[1] - lights[0]).values())} only in the new')
    if old['cubemaps'] != new['cubemaps']:
        report['not_alike'].append(f'cubemaps: {old["cubemaps"]} and {new["cubemaps"]}')
    for side in (old, new):
        if side['cubemap_levels'] and side['level'] not in side['cubemap_levels']:
            report['not_alike'].append(f'{side["path"]}: its cubemaps are stored for {", ".join(side["cubemap_levels"])}, '
                                       f'so the game does not find them for {side["level"]}')
    if old['props'] != new['props']:
        report['not_alike'].append('static props: another list or placement')
    a, b = old['light'], new['light']
    if a and b:
        report['light'] = {'old': a, 'new': b, 'ratio': b['mean'] / a['mean'] if a['mean'] else None}
        ratio = report['light']['ratio']
        if ratio and not 1 / BRIGHTER <= ratio <= BRIGHTER:
            report['not_alike'].append(f'baked sky light: the new map has {ratio:.2f} times the old mean')
    elif bool(a) != bool(b):
        report['not_alike'].append('baked sky light: only one map has any')
    report['identical'] = not (report['lumps'] or report['files'] or old['version'] != new['version'])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('old', type=Path)
    parser.add_argument('new', type=Path)
    parser.add_argument('--lumps', action='store_true', help='list every lump that differs, not only the first ten')
    parser.add_argument('--json', type=Path, help='also write the report to this file')
    args = parser.parse_args(argv)
    try:
        report = compare(read(args.old), read(args.new))
    except (OSError, FormatError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if report['identical']:
        print('identical (apart from the compile time and the recorded command line)')
        return 0
    lumps = report['lumps']
    print(f'different: {len(lumps)} lumps' + (f', .ent files {", ".join(report["files"])}' if report['files'] else ''))
    for lump in lumps if args.lumps else lumps[:10]:
        print(f'  {lump["index"]:#04x} {lump["name"]}: {lump["old_bytes"]:,} -> {lump["new_bytes"]:,} bytes')
    if len(lumps) > 10 and not args.lumps:
        print(f'  and {len(lumps) - 10} more (--lumps lists them)')
    for name, count in report['entities'].items():
        print(f'  entity {name}: {count["only_old"]} only in the old map, {count["only_new"]} only in the new')
    if report.get('light'):
        light = report['light']
        print('  baked sky light, linear: ' + ', '.join(f'{k} {light["old"][k]:.4f} -> {light["new"][k]:.4f}' for k in ('mean', 'median', 'p95')))
    if report['not_alike']:
        print('NOT ALIKE. A comparison of light, reflections or colour between these two measures this as well:')
        for line in report['not_alike']:
            print(f'  {line}')
    else:
        print('alike in sky, fog, lights, cubemaps, props and light level')
    return 1


if __name__ == '__main__':
    sys.exit(main())
