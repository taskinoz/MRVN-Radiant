#!/usr/bin/env python3
"""Turn an ARES `flight_profile` report into the profile build_tf1_ain.py reads.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

The TF1 AIN flight bits come from `_flightpath_shared.nut`, which measures the
dropship, titan and drop pod animations of the game's models. Those numbers come
from the user's own install: run the ARES TFO harness once with
`{"flight_profile": true}` on any map, then

    tf1_flight_profile.py ARES_REPORT.json --output .local/respawn/tf1_flight_profile.json

The profile is game-derived data: keep it local, do not ship it.
"""
import argparse
import json
from pathlib import Path
import re
import sys

DROPSHIP = 'models/vehicle/goblin_dropship/goblin_dropship.mdl'
ATLAS = 'models/titans/atlas/atlas_titan.mdl'
DROPPOD = 'models/vehicle/droppod_fireteam/droppod_fireteam.mdl'
ZIPLINE_IDLE = 'pt_zipline_slide_idle'


def floats(text):
    return [float(v) for v in text.split()]


def parse(events):
    """Profile dict from FLIGHT events; also returns the per-node rows the engine logged."""
    profile = {'constants': {}, 'indices': {}, 'analyses': {}, 'callin': {}, 'titan': {}}
    nodes, nearest = [], []
    for event in events:
        if not event.startswith('FLIGHT '):
            continue
        kind, _, rest = event[7:].partition(' ')
        if kind == 'CONST':
            name, value = rest.split()
            profile['constants'][name] = float(value) if '.' in value else int(value)
        elif kind == 'SOLDIER':
            v = floats(rest)
            profile['soldier'] = {'mins': v[:3], 'maxs': v[3:]}
        elif kind == 'CALLIN':
            model, offset = rest.split()
            profile['callin'][model] = float(offset)
        elif kind == 'INDEX':
            model, anim, index = rest.split()
            profile['indices'][f'{model} {anim}'] = int(index)
        elif kind == 'ANALYSIS':
            m = re.match(r'(\S+) (\S+) mask=(-?\d+) iterator=(\S+(?: : \S+\))?) hull=(-?\d+) mins=(none|\S+ \S+ \S+) '
                         r'maxs=(none|\S+ \S+ \S+) points=(\d+)', rest)
            if not m:
                raise ValueError(f'unreadable analysis line: {rest[:120]}')
            model, anim, mask, iterator, hull, mins, maxs, _ = m.groups()
            profile['analyses'][f'{model} {anim}'] = {
                'model': model, 'anim': anim, 'mask': int(mask),
                'iterator': int(iterator) if iterator.isdigit() else None, 'hull': int(hull),
                'mins': None if mins == 'none' else floats(mins), 'maxs': None if maxs == 'none' else floats(maxs),
                'points': [], 'preview': None, 'attach': {'left': [], 'right': []}}
        elif kind == 'POINT':
            model, anim, i, *v = rest.split()
            a = profile['analyses'][f'{model} {anim}']
            assert int(i) == len(a['points'])
            a['points'].append({'origin': list(map(float, v[:3])), 'angles': list(map(float, v[3:6]))})
        elif kind == 'PREVIEW':
            model, anim, *v = rest.split()
            profile['analyses'][f'{model} {anim}']['preview'] = {'origin': list(map(float, v[:3])),
                                                                  'angles': list(map(float, v[3:6]))}
        elif kind == 'ATTACH':
            model, anim, side, i, name, *v = rest.split()
            attach = profile['analyses'][f'{model} {anim}']['attach'][side]
            assert int(i) == len(attach)
            attach.append({'name': name, 'origin': list(map(float, v[:3])), 'angles': list(map(float, v[3:6]))})
        elif kind == 'TITAN':
            m = re.match(r'yaw=(\S+) impact=(\S+) offset=(\S+ \S+ \S+) mins=(\S+ \S+ \S+) maxs=(\S+ \S+ \S+) mask=(-?\d+)', rest)
            yaw, impact, offset, mins, maxs, mask = m.groups()
            profile['titan'][str(int(float(yaw)))] = {'impact': float(impact), 'offset': floats(offset),
                                                      'mins': floats(mins), 'maxs': floats(maxs), 'mask': int(mask)}
        elif kind == 'NODE':
            m = re.match(r'(\d+) spectre=(\S+) pos=(\S+ \S+ \S+) titan=(\S+ \S+ \S+) bits=([01]{64}) neighbors=(.*)', rest)
            i, spectre, pos, titan, bits, near = m.groups()
            nodes.append({'index': int(i), 'spectre': spectre == 'true', 'pos': floats(pos), 'titan': floats(titan),
                          'bits': bits, 'neighbors': [int(v) for v in near.split()]})
        elif kind == 'NEAREST':
            *pos, node = rest.split()
            nearest.append({'pos': list(map(float, pos)), 'node': int(node)})
        elif kind == 'ERROR':
            raise ValueError('the flight profile script failed: ' + rest)
    keep = {key: a for key, a in profile['analyses'].items()
            if key in profile['indices'] or a['anim'] == ZIPLINE_IDLE}
    profile['analyses'] = keep
    for key in profile['indices']:
        if key not in keep:
            raise ValueError(f'profile lacks the analysis {key}')
    if not profile['titan']:
        raise ValueError('profile lacks the titan hotdrop offset')
    return profile, nodes, nearest


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('report', type=Path, help='report.json of an ARES TFO run with flight_profile')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--nodes', type=Path, help='also write the engine node rows (bits, neighbours, nearest)')
    args = parser.parse_args()
    events = json.loads(args.report.read_text(encoding='utf-8-sig'))['events']
    profile, nodes, nearest = parse(events)
    args.output.write_text(json.dumps(profile, indent=1))
    if args.nodes:
        args.nodes.write_text(json.dumps({'nodes': nodes, 'nearest': nearest}, indent=1))
    print(json.dumps({'analyses': sorted(profile['analyses']), 'nodes': len(nodes)}, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
