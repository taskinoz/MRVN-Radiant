"""Bounds and reference checks for the lumps of an Apex Season 3 BSP (rBSP 47).

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

validate_records.py runs this for a v47 file, with embedded lumps (remap) or
.bsp_lump files (retail). Every rule here holds for retail Season 3 maps; what
differs there is a warning. Lumps that are not understood are named in the
report's "unchecked", and a version other than 0 is an error, so an unknown
layout is never passed over in silence.
"""
from pathlib import Path
import struct

import numpy as np

HEADER = 16 + 128 * 16
MAP_REVISION = 30
f3 = ('<f4', 3)
CELL_NODE = [('mins', *f3), ('a', '<u4'), ('maxs', *f3), ('b', '<u4')]
UV2 = ('<f4', 2)
RECORDS = {
    0x01: [('plane', '<f4', 4)],
    0x02: [('name', '<u4'), ('size', '<u4', 2), ('flags', '<u4')],
    0x03: [('p', *f3)],
    0x04: [('model', '<u4'), ('cubemap', '<u4'), ('zero', '<u4'), ('ref', '<u4'), ('refs', '<u4'), ('node', '<u4'), ('nodes', '<u4')],
    0x05: [('begin', '<u4', 3), ('end', '<u4', 3), ('dir', *f3)],
    0x0E: [('mins', *f3), ('maxs', *f3), ('mesh', '<i4'), ('meshes', '<i4'), ('node', '<i4'), ('leaf', '<i4'),
           ('vertex', '<i4'), ('flags', '<i4'), ('origin', *f3), ('scale', '<f4')],
    0x10: [('mask', '<u4')],
    0x11: [('flags', '<u2'), ('type', 'u1'), ('mask', 'u1'), ('name', '<u4')],
    0x12: [('bounds', '<i2', 24), ('meta', '<u4', 4)],
    0x13: [('word', '<u4')],
    0x14: [('p', '<i2', 3)],
    0x1E: [('n', *f3)],
    0x25: [('total', '<u4')],
    0x26: [('total', '<u4')],
    0x27: [('dist', '<u2')],
    0x2A: [('origin', '<i4', 3), ('guid', '<u4')],
    0x36: [('origin', *f3), ('intensity', *f3), ('normal', *f3), ('shadow', '<i4', 2), ('bias', '<f4', 2), ('type', '<i4'), ('style', '<i4'),
           ('cone', '<f4', 7), ('flags', '<i4'), ('texdata', '<i4'), ('owner', '<i4'), ('extra', '<f4', 3)],
    0x37: [('view', '<f4', (3, 4)), ('origin', *f3), ('direction', *f3), ('model', '<u2'), ('light', '<u2')],
    0x47: [('p', '<u4'), ('n', '<u4'), ('uv', *UV2), ('colour', '<i4')],
    0x48: [('p', '<u4'), ('n', '<u4'), ('uv', *UV2), ('colour', '<i4')],
    0x49: [('p', '<u4'), ('n', '<u4'), ('uv', *UV2), ('colour', '<i4'), ('uv1', *UV2), ('tangent', '<u4')],
    0x4A: [('p', '<u4'), ('n', '<u4'), ('uv', *UV2), ('colour', '<i4', 2)],
    0x4B: [('p', '<u4'), ('n', '<u4'), ('uv', *UV2), ('uv1', *UV2)],
    0x4F: [('i', '<u2')],
    0x50: [('index', '<u4'), ('triangles', '<u2'), ('unknown', '<u2', 8), ('sort', '<u2'), ('flags', '<u4')],
    0x51: [('centre', *f3), ('radius', '<f4'), ('extent', *f3), ('tangent', '<f4')],
    0x52: [('texture', '<u2'), ('lightmap', '<i2'), ('unknown', '<u2', 2), ('vertex', '<u4')],
    0x53: [('type', 'u1'), ('compressed', 'u1'), ('tag', 'u1'), ('unknown', 'u1'), ('w', '<u2'), ('h', '<u2')],
    0x55: [('light', '<u4')],
    0x63: CELL_NODE,
    0x64: [('ref', '<u4')],
    0x65: [('sh', '<i2', 12), ('sky', '<i2', 3), ('sun', '<i2'), ('weight', 'u1', 4), ('light', '<u2', 4), ('zero', '<u4')],
    0x66: [('probe', '<u4')],
    0x67: [('tag', '<u4'), ('value', '<u4')],
    0x68: [('origin', *f3), ('probe', '<u4'), ('cubemap', '<i2'), ('zero', '<i2')],
    0x75: [('p', *f3)],
    0x76: [('i', '<u2')],
    0x77: CELL_NODE,
    0x78: [('ref', '<u4')],
    0x79: [('mins', *f3), ('a', '<u4'), ('maxs', *f3), ('b', '<u4')],
    0x7A: [('light', '<u2', 63)],
    0x7B: [('n', '<i4', 5), ('sun', *f3), ('models', '<i4')],
    0x7C: [('p', *f3)],
    0x7D: [('p', *f3), ('uv', *UV2)],
    0x7E: [('i', '<u2')],
    0x7F: [('vertex', '<u4'), ('triangles', '<u4'), ('type', '<u2'), ('sort', '<u2')],
}
# Cells and portals have Titanfall 2's records; tricoll/portal checks read them as tuples.
PORTAL_RECORDS = {1: '4f', 106: 'iI', 107: '3Hh', 108: '4B2HI', 109: '3f', 110: '2H', 111: '8h', 112: 'H', 113: 'H',
                  114: '8h', 115: '8h', 116: '2I'}
RAW = {0x00: 'entity text', 0x0F: 'names', 0x18: 'partition declaration', 0x23: 'static props', 0x28: 'zip',
       0x61: 'lightmap size', 0x62: 'lightmap size', 0x69: 'lightmap size'}
# Vertex pool by the vertex type bits of the mesh flags.
VERTEX_TYPE = 0x600
POOLS = {0x000: 0x48, 0x200: 0x49, 0x400: 0x47, 0x600: 0x4A}


class Lumps:
    def __init__(self, path, inventory):
        self.issues, self.unchecked, self.data, self.base = [], [], {}, {}
        self.path = Path(path)
        raw = self.path.read_bytes()
        for index, entry in enumerate(inventory['lumps']):
            outside = next((v for v in entry['external_files'] if v['variant'] == 'default'), None)
            length = outside['size'] if outside else entry['length']
            if not length:
                continue
            if entry['version'] or entry['fourcc']:
                self.error(index, None, f"unsupported lump version {entry['version']}" if entry['version'] else 'compressed lump')
                continue
            if outside:
                data = Path(outside['path']).read_bytes()
            elif entry['offset'] < HEADER or entry['offset'] + length > len(raw):
                # Retail server archives leave client lumps out (APEX-04).
                self.issue('warning', index, None, 'lump is neither in the file nor beside it')
                continue
            else:
                data = raw[entry['offset']:entry['offset'] + length]
            self.data[index], self.base[index] = data, entry['offset']
            if index not in RECORDS and index not in RAW and index not in PORTAL_RECORDS:
                self.unchecked.append(index)
        self.records = {}
        for index, layout in RECORDS.items():
            kind = np.dtype(layout)
            data = self.data.get(index, b'')
            if len(data) % kind.itemsize:
                self.error(index, None, f'length {len(data)} is not complete {kind.itemsize}-byte records')
                data = data[:len(data) // kind.itemsize * kind.itemsize]
            self.records[index] = np.frombuffer(data, kind)

    def __getitem__(self, index):
        return self.records[index]

    def has(self, *indices):
        """False when a lump these need was left out of the archive."""
        return all(i in self.data for i in indices)

    def issue(self, severity, index, record, message):
        self.issues.append({'severity': severity, 'lump': index, 'record': record, 'message': message})

    def error(self, index, record, message):
        self.issue('error', index, record, message)

    def every(self, index, good, message, severity='error'):
        """Report the first record where GOOD is false, with the number of them."""
        good = np.asarray(good, bool)
        if len(good) and good.ndim > 1:
            good = good.reshape(len(good), -1).all(axis=1)
        if len(good) and not good.all():
            bad = np.flatnonzero(~good)
            self.issue(severity, index, int(bad[0]), f'{message} ({len(bad)} of {len(good)})')


def within(first, count, size):
    """Runs FIRST..FIRST+COUNT inside SIZE items."""
    first, count = np.asarray(first, np.int64), np.asarray(count, np.int64)
    return (first >= 0) & (count >= 0) & (first + count <= size)


def check_finite(l):
    for index, records in l.records.items():
        for name in records.dtype.names:
            if index != 0x77 and records.dtype[name].base.kind == 'f':
                l.every(index, np.isfinite(records[name]), f'{name} is not finite')


def check_names(l):
    names = l.data.get(0x0F, b'')
    raw = np.frombuffer(names, 'u1')
    if len(names) and names[-1]:
        l.error(0x0F, None, 'the last name is not terminated')
    for index in (0x02, 0x11):
        start = l[index]['name'].astype(np.int64)
        l.every(index, start < len(names), 'name offset outside the names')
        start = start[start < len(names)]
        l.every(index, (start == 0) | (raw[start - 1] == 0) if len(raw) else [], 'name offset is not the start of a name', 'warning')


def check_meshes(l):
    meshes, sorts, indices = l[0x50], l[0x52], l[0x4F]['i']
    l.every(0x52, sorts['texture'] < len(l[0x02]), 'texture outside TEXTURE_DATA')
    if l.has(0x53):
        l.every(0x52, sorts['lightmap'] < len(l[0x53]), 'lightmap page does not exist')
    if len(l[0x51]) != len(meshes):
        l.error(0x51, None, f'{len(l[0x51])} bounds for {len(meshes)} meshes')
    l.every(0x50, meshes['sort'] < len(sorts), 'material sort does not exist')
    inside = within(meshes['index'], meshes['triangles'].astype(np.int64) * 3, len(indices))
    l.every(0x50, inside, 'triangles outside MESH_INDICES')
    if not l.has(0x4F, 0x52):
        return
    kinds = meshes['flags'] & VERTEX_TYPE
    for i in np.flatnonzero(inside & (meshes['sort'] < len(sorts)) & (meshes['triangles'] > 0)):
        first = int(meshes['index'][i])
        run = indices[first:first + int(meshes['triangles'][i]) * 3]
        pool = POOLS[int(kinds[i])]
        if int(sorts['vertex'][meshes['sort'][i]]) + int(run.max()) >= len(l[pool]):
            l.error(0x50, int(i), f'vertex outside lump {pool:#x}')
            break
    for pool in (0x47, 0x48, 0x49, 0x4A, 0x4B):
        l.every(pool, l[pool]['p'] < len(l[0x03]), 'position outside VERTICES')
        l.every(pool, l[pool]['n'] < len(l[0x1E]), 'normal outside VERTEX_NORMALS')
    l.every(0x49, (l[0x49]['tangent'] & 0x7FFFFFFF) < len(l[0x1E]), 'tangent outside VERTEX_NORMALS')


def check_models(l, prop_count):
    models = l[0x0E]
    if not len(models):
        l.error(0x0E, None, 'no world model')
    l.every(0x0E, within(models['mesh'], models['meshes'], len(l[0x50])), 'meshes outside MESHES')
    l.every(0x0E, within(models['node'], 0, len(l[0x12]) + 1), 'collision node outside BVH_NODES')
    l.every(0x0E, within(models['leaf'], 0, len(l[0x13]) + 1), 'collision leaf outside BVH_LEAF_DATA')
    packed = models['flags'] & 1 == 1
    l.every(0x0E, within(models['vertex'], 0, np.where(packed, len(l[0x14]), len(l[0x03])) + 1), 'collision vertex outside its lump')
    if len(l[0x7B]) != 1:
        l.error(0x7B, None, f'{len(l[0x7B])} LEVEL_INFO records')
        return
    level = l[0x7B][0]
    # One past the last model with meshes or collision; trigger models follow.
    used = np.flatnonzero((models['meshes'] > 0) | (models['node'] > 0))
    count = int(used[-1]) + 1 if len(used) else 1
    if level['models'] != count:
        l.issue('warning', 0x7B, 0, f"LEVEL_INFO counts {level['models']} models, {count} hold meshes or collision")
    decal, translucent, sky, first_prop, props = level['n'].tolist()
    if len(models) and not 0 <= decal <= translucent <= sky <= models['meshes'][0]:
        l.error(0x7B, 0, 'world mesh category ranges are not ordered')
    if first_prop != (sky + 63) // 64 * 64:
        l.error(0x7B, 0, f'props start at object {first_prop}, not at the first multiple of 64 after {sky} meshes')
    if props != prop_count and l.has(0x23):
        l.error(0x7B, 0, f'LEVEL_INFO says {props} props, the game lump holds {prop_count}')
    for lump in (0x64, 0x78):
        ref = l[lump]['ref'].astype(np.int64)
        l.every(lump, (ref < sky) | ((ref >= first_prop) & (ref < first_prop + props)),
                'object reference is neither a world mesh nor a prop')


def cyclic(parents, children):
    """Take away nodes without a parent until none is left; a cycle never goes."""
    names, edges = np.unique(np.concatenate((parents, children)), return_inverse=True)
    parents, children = edges[:len(parents)], edges[len(parents):]
    children = children[np.argsort(parents, kind='stable')]
    counts = np.bincount(parents, minlength=len(names))
    first = np.cumsum(counts) - counts
    waiting = np.bincount(children, minlength=len(names))
    ready, removed = np.flatnonzero(waiting == 0), 0
    while len(ready):
        removed += len(ready)
        run = counts[ready]
        targets = children[np.repeat(first[ready] - np.cumsum(run) + run, run) + np.arange(run.sum())]
        targets, hits = np.unique(targets, return_counts=True)
        waiting[targets] -= hits
        ready = targets[waiting[targets] == 0]
    return removed != len(names)


def check_collision(l):
    """Walk each model's collision tree: children exist, no node is its own descendant, leaves lie in the leaf data.

    Retail trees give about one node in twelve a second parent, always without a cycle.
    """
    nodes, leaves, masks = l[0x12], len(l[0x13]), len(l[0x10])
    l.every(0x11, l[0x11]['mask'] < masks, 'contents mask does not exist')
    if not len(nodes):
        return
    meta = nodes['meta']
    index = (meta >> 8).astype(np.int64)
    kind = np.stack([meta[:, 2] & 15, meta[:, 2] >> 4 & 15, meta[:, 3] & 15, meta[:, 3] >> 4 & 15], axis=1)
    mask = meta[:, 0] & 255
    l.every(0x12, mask < masks, 'contents mask does not exist')
    # 0 node, 1 none, 3 bundle, 4 to 7 triangles, 8 hull, 9 static prop, 10 height field
    l.every(0x12, kind <= 10, 'unknown child type')
    # Retail fills an unused slot with the tree's bounds inside out, so that no ray enters it.
    boxes = nodes['bounds'].reshape(-1, 3, 2, 4)
    inverted = (boxes[:, :, 0] > boxes[:, :, 1]).any(axis=1)
    l.every(0x12, (kind != 1) | inverted | (kind == 1).all(axis=1)[:, None], 'unused child slot has a box a ray can enter', 'warning')
    contents, leaf_words = np.resize(l[0x10]['mask'], 256), l[0x13]['word']  # 256: any index is safe
    if (contents[l[0x11]['mask']] & 1).any():
        l.issue('warning', 0x11, None, 'surface with the solid bit (0x1), which no retail map uses')
    seen, done = np.zeros(len(nodes), bool), set()
    for m, model in enumerate(l[0x0E]):
        root, leaf = int(model['node']), int(model['leaf'])
        if (root, leaf) in done:
            continue
        done.add((root, leaf))
        front, reached, parents, children = np.array([root], np.int64), [], [], []
        while len(front):
            if front.max() >= len(nodes):
                l.error(0x12, None, f'model {m}: child node does not exist')
                break
            seen[front] = True
            reached.append(front)
            kinds, targets = kind[front], index[front]
            at = targets[(kinds >= 3) & (kinds != 9)]
            if len(at) and at.max() + leaf >= leaves:
                l.error(0x12, None, f'model {m}: leaf outside BVH_LEAF_DATA')
                break
            below = targets[kinds == 0] + root
            # A trace skips a node whose contents it does not match, so a node holds all below it (all retail nodes).
            rows, slots = np.nonzero((kinds >= 4) & (kinds <= 7))
            surface = leaf_words[targets[rows, slots] + leaf] & 0x7FF
            if len(surface) and surface.max() < len(l[0x11]):
                hidden = np.flatnonzero(contents[l[0x11]['mask'][surface]] & ~contents[mask[front[rows]]])
                if len(hidden):
                    l.issue('warning', 0x12, int(front[rows[hidden[0]]]), 'node hides contents of its triangles')
            rows = np.nonzero(kinds == 0)[0]
            if len(below) and below.max() < len(nodes) and (contents[mask[below]] & ~contents[mask[front[rows]]]).any():
                l.issue('warning', 0x12, None, f'model {m}: node hides contents of its children')
            parents.append(front[np.nonzero(kinds == 0)[0]])
            children.append(below)
            front = np.unique(below)
            if len(front) and front[-1] < len(nodes):
                front = front[~seen[front]]
        else:
            if cyclic(np.concatenate(parents), np.concatenate(children)):
                l.error(0x12, None, f'model {m}: a node is its own descendant')
        for rows in reached:
            seen[rows] = False


def check_props(l):
    """Static prop count of the game lump; paths, props and parents must fill it exactly."""
    data, base = l.data.get(0x23, b''), l.base.get(0x23, 0)
    if not data:
        return 0
    if len(data) < 40:
        l.error(0x23, None, 'truncated game lump')
        return 0
    entries, name, _, offset, length = struct.unpack_from('<I4s3I', data)
    if (entries, name) != (1, b'prps'):
        l.error(0x23, None, f'unsupported game lump {name!r} ({entries} entries)')
        return 0
    if offset != base + 20 or length + 20 != len(data):
        l.issue('warning' if offset != base + 20 else 'error', 0x23, None, f'game lump entry covers {offset}+{length}, not the lump')
    paths = struct.unpack_from('<I', data, 20)[0]
    at = 24 + paths * 128
    if at + 12 > len(data):
        l.error(0x23, None, 'prop paths run past the lump')
        return 0
    count, first, second = struct.unpack_from('<3I', data, at)
    at += 12
    if at + count * 64 + 4 > len(data):
        l.error(0x23, None, 'props run past the lump')
        return 0
    props = np.frombuffer(data, np.dtype([('origin', *f3), ('angles', *f3), ('scale', '<f4'), ('path', '<u2'), ('solid', 'u1'),
                                          ('flags', 'u1'), ('skin', '<u2'), ('cubemap', '<i2'), ('rest', 'V28')]), count, at)
    l.every(0x23, props['path'] < paths, 'prop model does not exist')
    l.every(0x23, np.isfinite(props['origin']) & np.isfinite(props['angles']), 'prop placement is not finite')
    l.every(0x23, props['scale'] > 0, 'prop scale is not positive')
    if l.has(0x2A):
        l.every(0x23, props['cubemap'] < len(l[0x2A]), 'prop cubemap does not exist')
    if not second <= first <= count:
        l.error(0x23, None, f'prop counts {count}, {first}, {second} are not in falling order')
    at += count * 64
    parents = struct.unpack_from('<I', data, at)[0]
    if at + 4 + parents * 64 != len(data):
        l.error(0x23, None, f'{len(data) - at - 4} bytes for {parents} parented props')
    else:
        rows = np.frombuffer(data, '<u4', offset=at + 4).reshape(-1, 16)
        l.every(0x23, (rows[:, 12] < len(l[0x0E])) & (rows[:, 13] < count), 'parented prop refers to nothing')
    return count


def check_tree(l, nodes_lump, refs_lump, totals_lump):
    """Object trees 0x77 and 0x63, and the number of references below each node."""
    nodes, refs = l[nodes_lump], len(l[refs_lump])
    children, first = nodes['a'] & 255, (nodes['a'] >> 8 & 0x3FFFFF).astype(np.int64)
    own, start = nodes['b'] & 255, (nodes['b'] >> 8 & 0x3FFFFF).astype(np.int64)
    # Flat meshes come out up to 0.02 inside out in retail, and 0x77 has one leaf with infinite bounds.
    l.every(nodes_lump, ~(np.isnan(nodes['mins']) | np.isnan(nodes['maxs'])), 'bounds are not a number')
    l.every(nodes_lump, (nodes['mins'] <= nodes['maxs'] + 0.02).all(axis=1) | ((own == 0) & (children == 0)), 'inverted bounds')
    l.every(nodes_lump, (children == 0) | within(first, children, len(nodes)), 'children outside the tree')
    l.every(nodes_lump, (children == 0) | (first > np.arange(len(nodes))), 'children come before their parent')
    l.every(nodes_lump, (own == 0) | within(start, own, refs), f'references outside lump {refs_lump:#x}')
    if not l.has(totals_lump) or any(i['lump'] == nodes_lump and i['severity'] == 'error' for i in l.issues):
        return
    # The lump ends with the last node that has children, or a few leaves later.
    totals, inner = l[totals_lump]['total'], np.flatnonzero(children)
    if len(totals) > len(nodes) or (len(inner) and inner[-1] >= len(totals)):
        l.error(totals_lump, None, f'{len(totals)} totals for {len(nodes)} nodes')
        return
    below, one_run = own.astype(np.int64), np.ones(len(nodes), bool)
    for i in inner[::-1].tolist():
        child = slice(first[i], first[i] + children[i])
        counts = below[child]
        # Children in reference order: the run is unbroken when each starts where the last one ended.
        runs = start[child][counts > 0]
        order, counts = np.argsort(runs, kind='stable'), counts[counts > 0]
        position = start[i] + below[i] + np.cumsum(counts[order]) - counts[order]
        one_run[i] = (runs[order] == position).all()
        below[i] += counts.sum()
    l.every(nodes_lump, one_run | (below == 0), "subtree references are not one run from the node's first reference")
    l.every(totals_lump, totals == below[:len(totals)], 'total differs from the references in the subtree')
    l.every(totals_lump, (totals == 0) | (own[:len(totals)] == 0) | within(start[:len(totals)], totals, refs),
            'references of the subtree run past the lump')


def check_enclosed(l):
    """The engine culls a node by its bounds before it draws the node's references."""
    nodes, bounds = l[0x77], l[0x79]
    own, start = (nodes['b'] & 255).astype(np.int64), (nodes['b'] >> 8 & 0x3FFFFF).astype(np.int64)
    node = np.repeat(np.arange(len(nodes)), own)
    ref = np.repeat(start - np.cumsum(own) + own, own) + np.arange(own.sum())
    outside = ((bounds['mins'][ref] < nodes['mins'][node] - 1) | (bounds['maxs'][ref] > nodes['maxs'][node] + 1)).any(axis=1)
    good = np.ones(len(nodes), bool)
    good[node[outside]] = False
    l.every(0x77, good, 'node does not enclose its object references')


def check_shadows(l):
    meshes = l[0x7F]
    indices, at = l[0x7E]['i'], 0
    opaque, alpha = len(l[0x7C]), len(l[0x7D])
    # Type 2: only seen on four empty meshes of an environment without a tree (mp_rr_canyonlands_mu1).
    l.every(0x7F, (meshes['type'] <= 1) | ((meshes['type'] == 2) & (meshes['triangles'] == 0)), 'unknown shadow mesh type')
    l.every(0x7F, (meshes['type'] != 0) | (meshes['sort'] < len(l[0x52])), 'alpha shadow mesh has no material')
    for i, mesh in enumerate(meshes):
        count = int(mesh['triangles']) * 3
        if at + count > len(indices):
            l.error(0x7F, i, 'triangles outside SHADOW_MESH_INDICES')
            break
        if count and int(mesh['vertex']) + int(indices[at:at + count].max()) >= (alpha if mesh['type'] == 0 else opaque):
            l.error(0x7F, i, 'vertex outside its shadow vertex lump')
            break
        at += count
    else:
        if at != len(indices):
            l.error(0x7E, None, f'{len(indices) - at} indices belong to no shadow mesh')
    environments = l[0x05]
    if len(environments):
        l.every(0x05, (environments['begin'] <= environments['end']) &
                (environments['end'] <= [len(l[0x63]), len(l[0x64]), len(meshes)]), 'range outside the shadow lumps')


def check_parented_lights(l):
    """Lights that move with a brush model: the light's view matrix and origin relative to the model."""
    rows, lights = l[0x37], l[0x36]
    l.every(0x37, rows['model'] < len(l[0x0E]), 'brush model does not exist')
    l.every(0x37, rows['light'] < len(lights), 'light does not exist')
    turn, origin = rows['view'][:, :, :3], rows['origin'][:, :, None]
    l.every(0x37, np.abs(turn @ turn.transpose(0, 2, 1) - np.eye(3)) < 1e-3, 'view matrix is not a rotation')
    l.every(0x37, np.abs((turn @ origin)[:, :, 0] + rows['view'][:, :, 3]) < 0.05, 'view matrix is not at the light')
    known = rows[rows['light'] < len(lights)]
    l.every(0x37, np.abs(lights['normal'][known['light']] - known['direction']) < 1e-3, 'direction differs from the light')


def check_lights(l):
    lights = l[0x36]
    l.every(0x36, (lights['type'] >= 0) & (lights['type'] <= 5), 'unknown light type')
    l.every(0x55, l[0x55]['light'] < len(lights), 'tweakable light does not exist')
    probes, refs, tree = len(l[0x65]), l[0x68], l[0x67]
    if not l.has(0x65):
        return
    if len(l[0x37]):
        check_parented_lights(l)
    used = l[0x65]['light']
    l.every(0x65, (used == 0xFFFF) | (used < max(len(lights), 1)), 'probe light does not exist')
    l.every(0x66, l[0x66]['probe'] < probes, 'static prop probe does not exist')
    l.every(0x68, refs['probe'] < probes, 'probe does not exist')
    if l.has(0x2A):
        l.every(0x68, refs['cubemap'] < len(l[0x2A]), 'cubemap does not exist')
    kind, target = tree['tag'] & 3, (tree['tag'] >> 2).astype(np.int64)
    parents = l[0x04]
    l.every(0x04, within(parents['ref'], parents['refs'], len(refs)), 'probe references outside the lump')
    l.every(0x04, within(parents['node'], parents['nodes'], len(tree)), 'probe tree outside the lump')
    unused = (parents['model'] == 0xFFFFFFFF) & (parents['refs'] == 0) & (parents['nodes'] == 0)
    l.every(0x04, unused | (parents['model'] < len(l[0x0E])), 'brush model does not exist')
    l.every(0x67, (kind != 3) | within(target, tree['value'], len(refs)), 'leaf outside the probe references')
    l.every(0x67, (kind == 3) | within(target, 2, len(tree)), 'children outside the probe tree')


def check_lightmaps(l):
    pages = l[0x53]
    l.every(0x53, (pages['w'] > 0) & (pages['h'] > 0), 'empty lightmap page')
    texels = int((pages['w'].astype(np.int64) * pages['h']).sum())
    # 0x61 is a BC7 copy, only with header flag 8; .bsp_lump files of 0x69 leave its last plane out.
    for lump, sizes in ((0x61, (2,)), (0x62, (8,)), (0x69, (6, 6.5))):
        if l.has(lump) and len(l.data[lump]) not in [texels * size for size in sizes]:
            l.error(lump, None, f'{len(l.data[lump])} bytes for {texels} texels')
    if l.has(0x53, 0x62) and l.has(0x61) != bool((pages['compressed'] & 8).any()):
        l.error(0x53, None, 'header flag 8 and the BC7 lightmap copy do not go together')
    # Hardware indices skip the ambients (type 5); unused entries are 0.
    hardware = int((l[0x36]['type'] != 5).sum())
    l.every(0x7A, l[0x7A]['light'] < max(hardware, 1), 'real-time light does not exist')


def check(path, inventory):
    """(issues, counts, unchecked lumps, portal records as tuples, LEVEL_INFO model count) of a v47 file."""
    l = Lumps(path, inventory)
    if inventory['revision'] != MAP_REVISION:
        l.error(None, None, f"map revision {inventory['revision']}, Season 3 has {MAP_REVISION}")
    check_finite(l)
    check_names(l)
    prop_count = check_props(l)
    check_meshes(l)
    check_models(l, prop_count)
    if len(l[0x0E]):
        world = l[0x0E][0]
        first, count = int(world['mesh']), int(world['meshes'])
        if first >= 0 and 0 <= count <= len(l[0x50]) - first:
            indices = 3 * int(l[0x50]['triangles'][first:first + count].sum(dtype=np.uint64))
            if indices > 9437184:
                l.issue('warning', 0x50, None,
                        f'World has {indices} indices. Check portal culling against the Season 3 per-view limit of 9437184.')
    check_collision(l)
    check_tree(l, 0x77, 0x78, 0x25)
    check_tree(l, 0x63, 0x64, 0x26)
    check_shadows(l)
    check_lights(l)
    check_lightmaps(l)
    if l.has(0x79) and len(l[0x79]) != len(l[0x78]):
        l.error(0x79, None, f'{len(l[0x79])} bounds for {len(l[0x78])} object references')
    elif l.has(0x79) and not any(i['lump'] == 0x77 and i['severity'] == 'error' for i in l.issues):
        check_enclosed(l)
    if len(l[0x75]):
        l.every(0x76, l[0x76]['i'] < len(l[0x75]), 'vertex outside OCCLUSION_MESH_VERTICES')
    # Constant in every retail map looked at.
    for index, name, value in ((0x04, 'zero', 0), (0x53, 'type', 1), (0x65, 'zero', 0), (0x79, 'a', 0), (0x79, 'b', 0)):
        l.every(index, l[index][name] == value, f'{name} is not {value}')
    l.every(0x7F, (l[0x7F]['type'] != 1) | (l[0x7F]['sort'] == 0xFFFF), 'opaque shadow mesh has a material')
    portal = {}
    for index, layout in PORTAL_RECORDS.items():
        size, data = struct.calcsize('<' + layout), l.data.get(index, b'')
        if len(data) % size:
            l.error(index, None, f'length {len(data)} is not complete {size}-byte records')
        portal[index] = list(struct.iter_unpack('<' + layout, data[:len(data) // size * size]))
    if len(portal[107]) > len(l[0x77]):
        l.error(0x77, None, f"{len(portal[107])} cells need a root each, there are {len(l[0x77])} nodes")
    counts = {str(i): len(r) for i, r in l.records.items()}
    counts.update((str(i), len(r)) for i, r in portal.items())
    return l.issues, counts, l.unchecked, portal, int(l[0x7B]['models'][0]) if len(l[0x7B]) else 0
