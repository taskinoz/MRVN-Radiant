#!/usr/bin/env python3
"""Generate a v54 AIN navigation graph for a v29 (TF1/TFO) map without the engine.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
Original implementation. The layout was decoded from the 17 retail TF1 graphs
and engine-built graphs of MRVN fixtures (docs/respawn/RESPAWN_TF1_NAVIGATION.md).

Scope: ground `info_node` entities and brush collision. Triangle collision
(patches, meshes, static props), hints, traverse links, cover flags and the
fields whose meaning is unknown are not generated; see the doc for each field.
"""
import argparse
import json
import math
from pathlib import Path
import struct
import sys

from entity_text import parse_entities, parse_partition
from inspect_bsp import inspect
from tf1_navigation_crc import calculate
from validate_records import load_records

VERSION = 54
TRAILER = 19          # last int of all 17 retail and every engine-built graph
MAX_LINK = 720.0      # retail link lengths stop at 720 units (3D)
STEP = 18.0
FLOOR_EPSILON = 0.13125  # engine-built: hull 0 offset = floor - origin + 0.13125
FLOOR_SEARCH = 512.0
INLINE = 24.0         # a node this close to a link's segment makes the link redundant
PRUNE_ANGLE = 20.0    # engine-built fixtures keep links 26.6 degrees from a detour
CLUSTER_RADIUS = 384.0
CLUSTER_MAX = 12
# Per hull: half width, height, offset added to the hull 0 floor offset.
# Hull 0 is the human hull, hull 4 the titan hull (atlas bounds +-60 x 235 read
# in game). Hulls 1-3 are estimates that reproduce the engine-built fixture links.
HULLS = ((16.0, 72.0, 0.0), (16.0, 72.0, 20.0), (32.0, 72.0, 38.0), (12.0, 72.0, 0.0), (60.0, 235.0, 0.0))
BLOCKING = 0x1 | 0x2 | 0x8 | 0x20000   # solid, window, grate, monsterclip
ZONE_SOLO, ZONE_INVALID, FIRST_ZONE = 1, 2, 4
NODE_GROUND = 2
NODE_TAIL = '<Bi5h5Bhh8B'  # after origin, yaw and 5 hull floor offsets (9 floats)


class Collision:
    """Convex collision brushes from CM_BRUSHES with a coarse XY grid."""

    CELL = 256.0

    def __init__(self, records):
        base = records[85][0][6] if records[85] else 0
        contents = [c[0] for c in records[91]]
        brush_contents = {}

        def note(word):
            if word >> 24 == 0:
                index = (word >> 8) & 0xffff
                brush_contents[index] = brush_contents.get(index, 0) | contents[word & 0xff]
        for _, count, word in records[87]:
            if count == 1:
                note(word)
            elif count > 1:
                start = (word >> 8) & 0xffff
                for (prim,) in records[89][start:start + count]:
                    note(prim)
        self.brushes = []
        for i, b in enumerate(records[92]):
            if not brush_contents.get(i, 0) & BLOCKING:
                continue
            planes = []
            for axis in range(3):
                for sign in (1, -1):
                    normal = [0.0, 0.0, 0.0]
                    normal[axis] = float(sign)
                    planes.append((tuple(normal), sign * b[axis] + b[axis + 6]))
            for j in range(b[4]):
                offset = b[9] + j
                p = records[1][base + offset - records[93][offset][0]]
                planes.append((tuple(p[:3]), p[3]))
            lo = tuple(b[k] - b[k + 6] for k in range(3))
            hi = tuple(b[k] + b[k + 6] for k in range(3))
            self.brushes.append((lo, hi, planes))
        self.grid = {}
        for index, (lo, hi, _) in enumerate(self.brushes):
            for cell in self._cells(lo, hi):
                self.grid.setdefault(cell, []).append(index)

    def _cells(self, lo, hi):
        c = self.CELL
        for x in range(math.floor(lo[0] / c), math.floor(hi[0] / c) + 1):
            for y in range(math.floor(lo[1] / c), math.floor(hi[1] / c) + 1):
                yield x, y

    def sweep(self, p0, p1, mins=(0.0, 0.0, 0.0), maxs=(0.0, 0.0, 0.0)):
        """Return the fraction of p0->p1 a box travels before touching a brush."""
        lo = [min(p0[k], p1[k]) + mins[k] for k in range(3)]
        hi = [max(p0[k], p1[k]) + maxs[k] for k in range(3)]
        seen, best = set(), 1.0
        for cell in self._cells(lo, hi):
            for index in self.grid.get(cell, ()):
                if index in seen:
                    continue
                seen.add(index)
                blo, bhi, planes = self.brushes[index]
                if any(bhi[k] < lo[k] or blo[k] > hi[k] for k in range(3)):
                    continue
                best = min(best, self._clip(planes, p0, p1, mins, maxs))
        return best

    @staticmethod
    def _clip(planes, p0, p1, mins, maxs):
        enter, leave = -1.0, 1.0
        for n, d in planes:
            # Minkowski expansion of the plane by the box.
            d = d - sum(n[k] * (mins[k] if n[k] > 0 else maxs[k]) for k in range(3))
            a = sum(n[k] * p0[k] for k in range(3)) - d
            b = sum(n[k] * p1[k] for k in range(3)) - d
            if a > -0.01 and b > -0.01:
                return 1.0          # entirely in front of one plane: no contact
            if a <= -0.01 and b <= -0.01:
                continue
            t = a / (a - b)
            if a > b:
                enter = max(enter, t)
            else:
                leave = min(leave, t)
            if enter >= leave:
                return 1.0
        if enter < 0.0:
            return 0.0              # starts inside
        return enter


def entities(bsp, inventory):
    """Lump 0 entities, then the declared partitions in order (the engine's order)."""
    with bsp.open('rb') as stream:
        def payload(index):
            entry = inventory['lumps'][index]
            stream.seek(entry['offset'])
            return stream.read(entry['length'])
        lump, declaration = payload(0), payload(24)
    result = list(parse_entities(lump.rstrip(b'\0').decode('utf-8', errors='surrogateescape')))
    names = declaration.rstrip(b'\0').decode('ascii').split()
    for name in names[1:]:
        result += parse_partition(bsp.with_name(f'{bsp.stem}_{name}.ent').read_bytes())
    return [dict((k.casefold(), v) for k, v in pairs) for pairs in result]


def find_nodes(ents):
    nodes = []
    for ent in ents:
        cls = ent.get('classname', '')
        if not cls.startswith('info_node'):
            continue
        if cls != 'info_node':
            raise ValueError(f'unsupported node class {cls}: only ground info_node is generated')
        origin = tuple(float(v) for v in ent.get('origin', '0 0 0').split())
        yaw = float((ent.get('angles', '0 0 0').split() + ['0', '0'])[1])
        nodes.append({'origin': origin, 'yaw': yaw})
    if not nodes:
        raise ValueError('map has no info_node entities')
    if len(nodes) > 32767:
        raise ValueError('more than 32767 nodes')
    return nodes


def place(nodes, world, warnings):
    for i, node in enumerate(nodes):
        x, y, z = node['origin']
        start = (x, y, z + 2.0)
        end = (x, y, z - FLOOR_SEARCH)
        t = world.sweep(start, end)
        if t >= 1.0:
            warnings.append(f'node {i}: no brush floor within {FLOOR_SEARCH:g} units; left unusable')
            node['floor'] = None
            node['valid'] = [False] * len(HULLS)
            continue
        node['floor'] = start[2] + (end[2] - start[2]) * t
        node['valid'] = []
        for w, h, _ in HULLS:
            stand = (x, y, node['floor'] + 1.0)
            node['valid'].append(world.sweep(stand, stand, (-w, -w, 0.0), (w, w, h - 1.0)) >= 1.0)


def walkable(world, a, b, hull):
    w, h, _ = hull
    pa = (a['origin'][0], a['origin'][1], a['floor'] + STEP)
    pb = (b['origin'][0], b['origin'][1], b['floor'] + STEP)
    if world.sweep(pa, pb, (-w, -w, 0.0), (w, w, h - STEP)) < 1.0:
        return False
    length = math.dist(pa[:2], pb[:2])
    steps = max(1, int(length // 16))
    for k in range(1, steps):
        f = k / steps
        p = tuple(pa[j] + (pb[j] - pa[j]) * f for j in range(3))
        # Ground under the hull's centre within a step below the interpolated floor.
        if world.sweep(p, (p[0], p[1], p[2] - 2 * STEP - 1.0)) >= 1.0:
            return False
    return True


def build_links(nodes, world):
    links = []
    pos = [n['origin'] for n in nodes]
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            if math.dist(pos[i], pos[j]) > MAX_LINK or nodes[i]['floor'] is None or nodes[j]['floor'] is None:
                continue
            if redundant(pos, i, j):
                continue
            hulls = [int(nodes[i]['valid'][h] and nodes[j]['valid'][h] and walkable(world, nodes[i], nodes[j], HULLS[h]))
                     for h in range(len(HULLS))]
            if any(hulls):
                links.append((i, j, hulls))
    return prune(pos, links)


def prune(pos, links):
    """Drop a link that two shorter links through a node at nearly the same angle replace.

    The detour must allow every hull the link allows, so connectivity per hull is
    unchanged. Keeps the degree near retail (at most 14 links per node).
    """
    table = {(i, j): hulls for i, j, hulls in links}

    def hulls_of(a, b):
        return table.get((min(a, b), max(a, b)))

    def angle(at, a, b):
        u = [pos[a][k] - pos[at][k] for k in range(3)]
        v = [pos[b][k] - pos[at][k] for k in range(3)]
        cos = sum(x * y for x, y in zip(u, v)) / (math.hypot(*u) * math.hypot(*v))
        return math.degrees(math.acos(max(-1.0, min(1.0, cos))))
    neighbours = {}
    for i, j, _ in links:
        neighbours.setdefault(i, set()).add(j)
        neighbours.setdefault(j, set()).add(i)
    # Longest first, so a removed long link never serves as another's detour.
    kept = []
    for i, j, hulls in sorted(links, key=lambda l: -math.dist(pos[l[0]], pos[l[1]])):
        length = math.dist(pos[i], pos[j])
        replaced = False
        for k in neighbours[i] & neighbours[j]:
            first, second = hulls_of(i, k), hulls_of(k, j)
            if (math.dist(pos[i], pos[k]) < length and math.dist(pos[k], pos[j]) < length and
                    all(a <= min(b, c) for a, b, c in zip(hulls, first, second)) and
                    min(angle(i, j, k), angle(j, i, k)) < PRUNE_ANGLE):
                replaced = True
                break
        if replaced:
            del table[(i, j)]
            neighbours[i].discard(j)
            neighbours[j].discard(i)
        else:
            kept.append((i, j, hulls))
    return sorted(kept)


def redundant(pos, i, j):
    a, b = pos[i], pos[j]
    ab = [b[k] - a[k] for k in range(3)]
    length2 = sum(v * v for v in ab)
    for k, p in enumerate(pos):
        if k in (i, j):
            continue
        t = sum((p[m] - a[m]) * ab[m] for m in range(3)) / length2
        if 0.0 < t < 1.0:
            closest = [a[m] + ab[m] * t for m in range(3)]
            if math.dist(closest, p) < INLINE:
                return True
    return False


def zones(nodes, links):
    result = []
    for h in range(len(HULLS)):
        parent = list(range(len(nodes)))

        def root(v):
            while parent[v] != v:
                parent[v] = parent[parent[v]]
                v = parent[v]
            return v
        linked = set()
        for i, j, hulls in links:
            if hulls[h]:
                parent[root(i)] = root(j)
                linked.update((i, j))
        ids, zone = {}, []
        for i, node in enumerate(nodes):
            if not node['valid'][h]:
                zone.append(ZONE_INVALID)
            elif i not in linked:
                zone.append(ZONE_SOLO)
            else:
                zone.append(ids.setdefault(root(i), FIRST_ZONE + len(ids)))
        result.append((zone, len(ids)))
    return result


def clusters(nodes, links):
    neighbours = {i: [] for i in range(len(nodes))}
    for i, j, _ in links:
        neighbours[i].append(j)
        neighbours[j].append(i)
    owner = [-1] * len(nodes)
    groups = []
    for seed in range(len(nodes)):
        if owner[seed] >= 0:
            continue
        members, queue = [seed], [seed]
        owner[seed] = len(groups)
        while queue and len(members) < CLUSTER_MAX:
            for n in neighbours[queue.pop(0)]:
                if (owner[n] < 0 and len(members) < CLUSTER_MAX and
                        math.dist(nodes[n]['origin'], nodes[seed]['origin']) <= CLUSTER_RADIUS):
                    owner[n] = len(groups)
                    members.append(n)
                    queue.append(n)
        groups.append(sorted(members))
    centres = [tuple(sum(nodes[m]['origin'][k] for m in g) / len(g) for k in range(3)) for g in groups]
    pairs, order = {}, []
    for i, j, _ in links:      # discovery order over sorted links, as in engine-built graphs
        a, b = sorted((owner[i], owner[j]))
        if a != b and (a, b) not in pairs:
            pairs[(a, b)] = len(order)
            order.append((a, b))
    return owner, groups, centres, order


def generate(nodes, world):
    """Place nodes, link them and group them; returns what serialize() writes."""
    warnings = []
    place(nodes, world, warnings)
    links = build_links(nodes, world)
    zone_table = zones(nodes, links)
    owner, groups, centres, cluster_links = clusters(nodes, links)
    return {'nodes': nodes, 'links': links, 'zones': zone_table, 'owner': owner, 'clusters': groups,
            'centres': centres, 'cluster_links': cluster_links, 'warnings': warnings}


def serialize(revision, crc, graph):
    nodes, zone_table, owner = graph['nodes'], graph['zones'], graph['owner']
    out = bytearray(struct.pack('<4I', VERSION, revision, crc, len(nodes)))
    for i, node in enumerate(nodes):
        base = (node['floor'] - node['origin'][2] + FLOOR_EPSILON) if node['floor'] is not None else 0.0
        out += struct.pack('<9f', *node['origin'], node['yaw'], *(base + hull[2] for hull in HULLS))
        # Unknown bytes copy the engine-built fixtures: 1,10,10,10,1 and no cover bits.
        out += struct.pack(NODE_TAIL, NODE_GROUND, 0, *(zone_table[h][0][i] for h in range(len(HULLS))),
                           1, 10, 10, 10, 1, owner[i], -1, 0, 0, 255, 255, 0, 0, 0, 0)
    out += struct.pack('<I', len(graph['links']))
    for i, j, hulls in graph['links']:
        out += struct.pack('<hhB5B', i, j, 0, *hulls)
    out += struct.pack('<%di' % len(nodes), *([0] * len(nodes)))
    out += struct.pack('<h', 0)                     # hint records
    for _, count in zone_table:                     # zone reachability: each zone reaches itself
        bits = count * count
        words = (bits + 31) // 32
        value = sum(1 << (z * count + z) for z in range(count))
        out += struct.pack('<ihh', count, bits, words)
        out += struct.pack('<%dI' % words, *((value >> (32 * k)) & 0xffffffff for k in range(words)))
    centres, cluster_links = graph['centres'], graph['cluster_links']
    out += struct.pack('<i', len(graph['clusters']))
    for index, (members, centre) in enumerate(zip(graph['clusters'], centres)):
        mine = [k for k, pair in enumerate(cluster_links) if index in pair]
        out += struct.pack('<iB3fi', index, 0, *centre, len(members))
        out += struct.pack('<%dh' % len(members), *members)
        out += struct.pack('<i', len(mine)) + struct.pack('<%dh' % len(mine), *mine)
        out += struct.pack('<B', 1)
    out += struct.pack('<i', len(cluster_links))
    for a, b in cluster_links:
        out += struct.pack('<hhf3B', a, b, math.dist(centres[a], centres[b]), 0, 1, 1)
    out += struct.pack('<i', TRAILER)
    return bytes(out)


def read_graph(data):
    """Parse a v54 AIN completely; raises ValueError unless every byte is consumed."""
    offset = 0

    def take(fmt):
        nonlocal offset
        values = struct.unpack_from('<' + fmt, data, offset)
        offset += struct.calcsize('<' + fmt)
        return values
    try:
        version, revision, crc, count = take('4I')
        if version != VERSION:
            raise ValueError(f'AIN version {version}, expected {VERSION}')
        nodes = [take(NODE_TAIL[1:].replace('B', '9fB', 1)) for _ in range(count)]
        links = [take('hhB5B') for _ in range(take('I')[0])]
        per_node = take('%di' % count)
        hints = [take('4fi') for _ in range(take('h')[0])]
        hull_zones = []
        for _ in HULLS:
            zone_count, bits, words = take('ihh')
            hull_zones.append((zone_count, bits, take('%dI' % words)))
        groups = []
        for _ in range(take('i')[0]):
            index, flag, x, y, z, members = take('iB3fi')
            group_nodes = take('%dh' % members)
            group_links = take('%dh' % take('i')[0])
            groups.append({'index': index, 'flag': flag, 'centre': (x, y, z), 'nodes': group_nodes,
                           'links': group_links, 'tail': take('B')[0]})
        cluster_links = [take('hhf3B') for _ in range(take('i')[0])]
        trailer, = take('i')
    except struct.error as exc:
        raise ValueError(f'truncated AIN: {exc}') from exc
    if offset != len(data):
        raise ValueError(f'{len(data) - offset} bytes after the AIN trailer')
    return {'version': version, 'revision': revision, 'crc': crc, 'nodes': nodes, 'links': links,
            'per_node': per_node, 'hints': hints, 'hull_zones': hull_zones, 'clusters': groups,
            'cluster_links': cluster_links, 'trailer': trailer}


def build(bsp):
    bsp = Path(bsp)
    inventory = inspect(bsp)
    if inventory['version_raw'] != 29:
        raise ValueError('AIN v54 graphs are for v29 (TF1/TFO) maps')
    nodes = find_nodes(entities(bsp, inventory))
    world = Collision(load_records(bsp, inventory))
    graph = generate(nodes, world)
    crc = calculate(bsp)
    data = serialize(crc['revision'], crc['entity_crc'], graph)
    report = {'nodes': len(nodes), 'links': len(graph['links']), 'clusters': len(graph['clusters']),
              'zones': [count for _, count in graph['zones']], 'collision_brushes': len(world.brushes),
              'revision': crc['revision'], 'entity_crc': crc['entity_crc'], 'warnings': graph['warnings']}
    return data, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bsp', type=Path, nargs='?')
    parser.add_argument('--output', type=Path, help='default: graphs/<map>.ain beside the BSP')
    parser.add_argument('--force', action='store_true', help='replace an existing graph')
    parser.add_argument('--inspect', type=Path, metavar='AIN', help='parse a graph and print its counts')
    args = parser.parse_args()
    if args.inspect:
        g = read_graph(args.inspect.read_bytes())
        print(json.dumps({'revision': g['revision'], 'crc': g['crc'], 'nodes': len(g['nodes']),
                          'links': len(g['links']), 'hints': len(g['hints']),
                          'zones': [z[0] for z in g['hull_zones']], 'clusters': len(g['clusters']),
                          'cluster_links': len(g['cluster_links']), 'trailer': g['trailer']}, indent=2))
        return 0
    if args.bsp is None:
        parser.error('give a BSP to generate from, or --inspect AIN')
    data, report = build(args.bsp)
    output = args.output or args.bsp.parent / 'graphs' / (args.bsp.stem + '.ain')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('wb' if args.force else 'xb') as stream:
        stream.write(data)
    report['output'] = str(output)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
