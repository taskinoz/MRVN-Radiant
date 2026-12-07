#!/usr/bin/env python3
"""Generate a v54 AIN navigation graph for a v29 (TF1/TFO) map without the engine.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
Original implementation. The layout was decoded from the 17 retail TF1 graphs;
the placement, neighbour and link rules, hull table and trace masks were read
from TFO's own builder (server_local.dll, run with ai_ainRebuildOnMapStart 1)
and checked link for link against graphs it built for MRVN fixtures
(docs/respawn/RESPAWN_TF1_NAVIGATION.md).

Scope: ground `info_node` entities, brush collision and static props (their
.phy). Triangle collision (patches, meshes), hints, traverse nodes, cover and
flight-path bits, and fields whose meaning is unknown are not generated.
"""
import argparse
import io
import json
import math
from pathlib import Path
import struct
import sys
import zipfile

from entity_text import parse_entities, parse_partition
from game_lump import decode_sprp_v12, parse_directory
from inspect_bsp import inspect
from tf1_navigation_crc import calculate
from validate_records import load_records

VERSION = 54
TRAILER = 19          # last int of all 17 retail and every engine-built graph
MAX_LINK = 720.0      # retail link lengths stop at 720 units (3D)
FLOOR_EPSILON = 0.13125  # engine-built: hull 0 offset = floor - origin + 0.13125
FLOOR_SEARCH = 512.0
NEIGHBOUR_DOT = 0.92388  # cos 22.5 degrees
CLUSTER_RADIUS = 384.0
CLUSTER_MAX = 12
# Per hull: half width, height, offset added to the hull 0 floor offset (the
# centred hulls stand on their lowest point), step height. TFO server_local.dll
# fills this table at RVA 0x15e8b0-0x15ea90: HUMAN, SMALL_CENTERED,
# LARGE_CENTERED, OPERATOR, TITAN (the order of the HULL_* names).
HULLS = ((16.0, 72.0, 0.0, 18.0), (20.0, 40.0, 20.0, 18.0), (38.0, 76.0, 38.0, 18.0), (16.0, 32.0, 0.0, 18.0),
         (60.0, 235.0, 0.0, 80.0))
# Trace masks from TFO server_local.dll: the hull table's per-hull mask (solid,
# window, grate and monsterclip; the titan swaps monsterclip for 0x200000) and
# the mask of InitVisibility's line traces (no grate).
MOVE_MASK, TITAN_MASK, VISIBILITY_MASK = 0x2000B, 0x20000B, 0x20003
BLOCKING = MOVE_MASK | TITAN_MASK | VISIBILITY_MASK
PROP_CONTENTS = 0x1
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
        self.brushes, self.contents = [], []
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
            self.contents.append(brush_contents[i])
        self.world_brushes = len(self.brushes)
        self.grid = {}
        for index, (lo, hi, _) in enumerate(self.brushes):
            for cell in self._cells(lo, hi):
                self.grid.setdefault(cell, []).append(index)

    def add_convex(self, points, planes, edges=()):
        """Add a convex piece (static props): its points, outward planes and edges.

        A box sweep against face planes alone reports contact near edges where
        there is none, so supporting planes along each axis and each edge-cross-axis
        direction are added too (the bevels a brush carries).
        """
        lo = tuple(min(q[k] for q in points) for k in range(3))
        hi = tuple(max(q[k] for q in points) for k in range(3))
        bevels = [((1.0, 0.0, 0.0), hi[0]), ((-1.0, 0.0, 0.0), -lo[0]), ((0.0, 1.0, 0.0), hi[1]),
                  ((0.0, -1.0, 0.0), -lo[1]), ((0.0, 0.0, 1.0), hi[2]), ((0.0, 0.0, -1.0), -lo[2])]
        faces = list(planes)
        for a, b in edges:
            e = [points[b][k] - points[a][k] for k in range(3)]
            for axis in range(3):
                n = [0.0, 0.0, 0.0]
                # n = e x unit(axis)
                n[(axis + 1) % 3] = e[(axis + 2) % 3]
                n[(axis + 2) % 3] = -e[(axis + 1) % 3]
                length = math.sqrt(sum(x * x for x in n))
                if length < 1e-6:
                    continue
                for sign in (1.0, -1.0):
                    u = tuple(sign * x / length for x in n)
                    d = sum(u[k] * points[a][k] for k in range(3))
                    if all(sum(u[k] * q[k] for k in range(3)) <= d + 0.01 for q in points) and not any(
                            sum(u[k] * f[0][k] for k in range(3)) > 0.9999 and abs(d - f[1]) < 0.01 for f in faces + bevels):
                        bevels.append((u, d))
        index = len(self.brushes)
        self.brushes.append((lo, hi, bevels + faces))
        self.contents.append(PROP_CONTENTS)
        for cell in self._cells(lo, hi):
            self.grid.setdefault(cell, []).append(index)

    def _cells(self, lo, hi):
        c = self.CELL
        for x in range(math.floor(lo[0] / c), math.floor(hi[0] / c) + 1):
            for y in range(math.floor(lo[1] / c), math.floor(hi[1] / c) + 1):
                yield x, y

    def sweep(self, p0, p1, mins=(0.0, 0.0, 0.0), maxs=(0.0, 0.0, 0.0), props=True, mask=MOVE_MASK):
        """Return the fraction of p0->p1 a box travels before touching a brush in MASK (or a prop)."""
        lo = [min(p0[k], p1[k]) + mins[k] for k in range(3)]
        hi = [max(p0[k], p1[k]) + maxs[k] for k in range(3)]
        seen, best = set(), 1.0
        for cell in self._cells(lo, hi):
            for index in self.grid.get(cell, ()):
                if index in seen or (not props and index >= self.world_brushes) or not self.contents[index] & mask:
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


IVP_TO_UNITS = 39.3701  # IVP metres to inches


def phy_pieces(data):
    """Convex pieces of every solid in a PHY, as (points, outward planes, edges) in model space.

    The same compact-surface walk as source_engine.Model.phy: leaves of the ledge
    tree are the collision pieces; IVP stores metres with Y down.
    """
    header, _, solids, _ = struct.unpack_from('<4i', data)
    p, pieces = header, []
    for _ in range(solids):
        size, = struct.unpack_from('<i', data, p)
        start = p + 4
        p = start + size
        surface = start + 28 if data[start:start + 4] == b'VPHY' else start
        root, = struct.unpack_from('<i', data, surface + 32)
        end = surface + (struct.unpack_from('<I', data, surface + 28)[0] >> 8)
        for node in range(surface + root, min(end, p) - 27, 28):
            right, ledge_offset = struct.unpack_from('<ii', data, node)
            if right:
                continue
            ledge = node + ledge_offset
            points_offset, _, _, tri_count = struct.unpack_from('<iiih', data, ledge)
            tris = [[e & 0xFFFF for e in struct.unpack_from('<3I', data, ledge + 20 + 16 * t)] for t in range(tri_count)]
            pts = {}
            for i in {i for tri in tris for i in tri}:
                x, y, z = struct.unpack_from('<3f', data, ledge + points_offset + 16 * i)
                pts[i] = (x * IVP_TO_UNITS, z * IVP_TO_UNITS, -y * IVP_TO_UNITS)
            if not pts:
                continue
            centre = tuple(sum(q[k] for q in pts.values()) / len(pts) for k in range(3))
            planes = []
            for a, b, c in tris:
                u = [pts[b][k] - pts[a][k] for k in range(3)]
                v = [pts[c][k] - pts[a][k] for k in range(3)]
                n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
                length = math.sqrt(sum(x * x for x in n))
                if length < 1e-6:
                    continue
                n = tuple(x / length for x in n)
                d = sum(n[k] * pts[a][k] for k in range(3))
                if sum(n[k] * centre[k] for k in range(3)) > d:
                    n, d = tuple(-x for x in n), -d
                planes.append((n, d))
            if len(planes) >= 4:
                order = {i: k for k, i in enumerate(pts)}
                edges = sorted({tuple(sorted((order[t[x]], order[t[(x + 1) % 3]]))) for t in tris for x in range(3)})
                pieces.append((list(pts.values()), planes, edges))
    return pieces


def angle_matrix(pitch, yaw, roll):
    """Source AngleMatrix: columns are forward, left, up."""
    sp, cp = math.sin(math.radians(pitch)), math.cos(math.radians(pitch))
    sy, cy = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
    sr, cr = math.sin(math.radians(roll)), math.cos(math.radians(roll))
    return ((cp * cy, sr * sp * cy - cr * sy, cr * sp * cy + sr * sy),
            (cp * sy, sr * sp * sy + cr * cy, cr * sp * sy - sr * cy),
            (-sp, sr * cp, cr * cp))


def static_props(bsp, inventory, model_roots):
    """Solid static props as (model, origin, angles, scale), and each model's PHY pieces (None: not found)."""
    with bsp.open('rb') as stream:
        def payload(index):
            entry = inventory['lumps'][index]
            stream.seek(entry['offset'])
            return stream.read(entry['length'])
        game, pak = payload(35), payload(40)
    if not game:
        return [], {}
    entries = [e for e in parse_directory(game, inventory['lumps'][35]['offset']) if e['name'] == 'sprp']
    if not entries:
        return [], {}
    start = entries[0]['relative_offset'] or 0
    sprp = decode_sprp_v12(game[start:start + entries[0]['length']])
    names = [n.split(b'\0', 1)[0].decode('ascii', 'replace').replace('\\', '/').lower() for n in sprp['model_names']]
    archive = None
    if pak:
        try:
            archive = zipfile.ZipFile(io.BytesIO(pak))
        except zipfile.BadZipFile:
            archive = None
    packed = {i.filename.lower(): i for i in archive.infolist()} if archive else {}

    def read(name):
        if name in packed:
            return archive.read(packed[name])
        for root in model_roots:
            if (Path(root) / name).is_file():
                return (Path(root) / name).read_bytes()
        return None
    collision, props = {}, []
    for prop in sprp['placements']:
        if prop[9] != 6 or prop[6] >= len(names):   # SOLID_VPHYSICS only
            continue
        model = names[prop[6]]
        if model not in collision:
            data = read(model[:-4] + '.phy') if model.endswith('.mdl') else None
            collision[model] = phy_pieces(data) if data else None
        props.append((model, prop[0:3], prop[3:6], prop[28] or 1.0))
    return props, collision


def add_props(world, props, collision, warnings):
    for model in sorted({m for m, *_ in props if collision[m] is None}):
        warnings.append(f'{model}: no .phy found; its placements do not block links')
    for model, origin, angles, scale in props:
        if not collision[model]:
            continue
        m = angle_matrix(*angles)
        for points, planes, edges in collision[model]:
            moved = [tuple(sum(m[r][k] * q[k] for k in range(3)) * scale + origin[r] for r in range(3)) for q in points]
            turned = []
            for n, d in planes:
                wn = tuple(sum(m[r][k] * n[k] for k in range(3)) for r in range(3))
                turned.append((wn, d * scale + sum(wn[k] * origin[k] for k in range(3))))
            world.add_convex(moved, turned, edges)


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


def hull_mask(width, height):
    return TITAN_MASK if (width, height) == HULLS[-1][:2] else MOVE_MASK


def place(nodes, world, warnings):
    """Per hull, drop the hull's box from the node origin to the floor (InitGroundNodePosition).

    The stored offset is the box's resting height minus the origin, plus 0.1 and the
    trace's 0.03125 epsilon, plus the lift of a centred hull. A box that starts in
    solid stays at the origin (offset 0.1 plus lift) and the node still links: in
    engine-built graphs titans start in props beside them and walk away over them.
    """
    for i, node in enumerate(nodes):
        x, y, z = node['origin']
        node['feet'], node['offsets'], node['valid'] = [], [], []
        for w, h, lift, _ in HULLS:
            t = world.sweep((x, y, z), (x, y, z - FLOOR_SEARCH), (-w, -w, 0.0), (w, w, h), mask=hull_mask(w, h))
            if t >= 1.0:
                node['feet'].append(None)
                node['offsets'].append(lift)
                node['valid'].append(False)
                continue
            foot = z - FLOOR_SEARCH * t
            node['feet'].append(foot)
            node['offsets'].append(foot - z + lift + (0.1 if t == 0.0 else FLOOR_EPSILON))
            node['valid'].append(True)
        node['floor'] = node['feet'][0]
        if not any(node['valid']):
            warnings.append(f'node {i}: no floor within {FLOOR_SEARCH:g} units; left unusable')


def walkable(world, a, b, hull):
    index = HULLS.index(hull)
    w, h, _, step = hull
    pa = (a['origin'][0], a['origin'][1], a['feet'][index] + step)
    pb = (b['origin'][0], b['origin'][1], b['feet'][index] + step)
    mask = hull_mask(w, h)
    if world.sweep(pa, pb, (-w, -w, 0.0), (w, w, h - step), mask=mask) < 1.0:
        return False
    length = math.dist(pa[:2], pb[:2])
    steps = max(1, int(length // 16))
    for k in range(1, steps):
        f = k / steps
        p = tuple(pa[j] + (pb[j] - pa[j]) * f for j in range(3))
        # Ground under the hull's centre within a step below the interpolated floor.
        if world.sweep(p, (p[0], p[1], p[2] - 2 * step - 1.0), mask=mask) >= 1.0:
            return False
    return True


def neighbours(nodes, world):
    """Per node, the visible nodes the engine considers linking (CAI_NetworkBuilder::InitNeighbors).

    A node within MAX_LINK with a clear line between the origins is a neighbour,
    unless a closer neighbour lies within 22.5 degrees of the same direction
    (dot > NEIGHBOUR_DOT, read from TFO server_local.dll at RVA 0x64427c).
    """
    pos = [n['origin'] for n in nodes]
    visible = [set() for _ in nodes]
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            if math.dist(pos[i], pos[j]) <= MAX_LINK and world.sweep(pos[i], pos[j], props=False, mask=VISIBILITY_MASK) >= 1.0:
                visible[i].add(j)
                visible[j].add(i)
    result = []
    for i in range(len(nodes)):
        keep = set()
        for j in visible[i]:
            dj = math.dist(pos[i], pos[j])
            uj = [(pos[j][m] - pos[i][m]) / dj for m in range(3)]
            shadowed = False
            for k in visible[i]:
                dk = math.dist(pos[i], pos[k])
                if k == j or dk >= dj:
                    continue
                if sum(uj[m] * (pos[k][m] - pos[i][m]) / dk for m in range(3)) > NEIGHBOUR_DOT:
                    shadowed = True
                    break
            if not shadowed:
                keep.add(j)
        result.append(keep)
    return result


def build_links(nodes, world):
    """Link mutual neighbours that some hull can walk between (matches the engine-built graphs)."""
    links = []
    near = neighbours(nodes, world)
    for i in range(len(nodes)):
        for j in sorted(near[i]):
            if j <= i or i not in near[j]:
                continue
            hulls = [int(nodes[i]['valid'][h] and nodes[j]['valid'][h] and walkable(world, nodes[i], nodes[j], HULLS[h]))
                     for h in range(len(HULLS))]
            if any(hulls):
                links.append((i, j, hulls))
    return links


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
        out += struct.pack('<9f', *node['origin'], node['yaw'], *node['offsets'])
        # Unknown bytes as TFO's own builder writes them (CAI_Node's constructor sets 10;
        # TFORevive's graphs agree), and no cover bits.
        out += struct.pack(NODE_TAIL, NODE_GROUND, 0, *(zone_table[h][0][i] for h in range(len(HULLS))),
                           10, 10, 10, 10, 10, owner[i], -1, 0, 0, 255, 255, 0, 0, 0, 0)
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
        out += struct.pack('<B', 0)                 # 0 in TFO-built and TFORevive graphs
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


def build(bsp, model_roots=()):
    """Generate a graph for BSP. Static prop collision comes from each model's .phy,
    looked up in the BSP pakfile, then MODEL_ROOTS, then beside the map (<mod>/ and
    <mod>/assets/ for a BSP in <mod>/maps/)."""
    bsp = Path(bsp)
    inventory = inspect(bsp)
    if inventory['version_raw'] != 29:
        raise ValueError('AIN v54 graphs are for v29 (TF1/TFO) maps')
    nodes = find_nodes(entities(bsp, inventory))
    world = Collision(load_records(bsp, inventory))
    roots = list(model_roots) + [bsp.parent.parent, bsp.parent.parent / 'assets']
    props, collision = static_props(bsp, inventory, roots)
    prop_warnings = []
    add_props(world, props, collision, prop_warnings)
    graph = generate(nodes, world)
    graph['warnings'][:0] = prop_warnings
    crc = calculate(bsp)
    data = serialize(crc['revision'], crc['entity_crc'], graph)
    report = {'nodes': len(nodes), 'links': len(graph['links']), 'clusters': len(graph['clusters']),
              'zones': [count for _, count in graph['zones']], 'collision_brushes': world.world_brushes,
              'static_props': len(props), 'prop_pieces': len(world.brushes) - world.world_brushes,
              'revision': crc['revision'], 'entity_crc': crc['entity_crc'], 'warnings': graph['warnings']}
    return data, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bsp', type=Path, nargs='?')
    parser.add_argument('--output', type=Path, help='default: graphs/<map>.ain beside the BSP')
    parser.add_argument('--force', action='store_true', help='replace an existing graph')
    parser.add_argument('--inspect', type=Path, metavar='AIN', help='parse a graph and print its counts')
    parser.add_argument('--models', type=Path, action='append', default=[], metavar='DIR',
                        help='folder holding models/*.phy for static props (repeatable); the BSP pakfile, '
                             '<mod>/ and <mod>/assets/ beside a <mod>/maps/ BSP are always searched')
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
    data, report = build(args.bsp, args.models)
    output = args.output or args.bsp.parent / 'graphs' / (args.bsp.stem + '.ain')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('wb' if args.force else 'xb') as stream:
        stream.write(data)
    report['output'] = str(output)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
