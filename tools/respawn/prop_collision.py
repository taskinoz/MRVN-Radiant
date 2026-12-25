#!/usr/bin/env python3
"""Static prop collision of Titanfall 2 (.mdl v53) and Apex Season 3 (.rmdl v54) maps.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

Which of a model's collision shapes the engines use was traced in game
(docs/respawn/RESPAWN_NAVMESH.md):
* Titanfall 2: the map-collision brushes when the model has them, for lines, bullets
  and hulls alike; otherwise the per-triangle tree.
* Apex: the last of the model's BVHs (the simple one), never the detailed first one.

Layouts: taskinoz/r2-model-compiler docs/mdl-v53-format.md (MIT) and r-ex/rsx's BVH
notes as used by apex-to-titanfall-2. Independent implementation.

  python tools/respawn/prop_collision.py MODEL [MODEL ...]      # what each model holds
"""
import math
import struct
import sys
from pathlib import Path

from inspect_bsp import FormatError

PERTRI, PHY_BLOCK, APEX_BVH = 0x198, 0x1cc, 0x214  # header offsets


def unpack(data, fmt, at):
    fmt = '<' + fmt
    if at < 0 or at + struct.calcsize(fmt) > len(data):
        raise FormatError('model collision lies outside the file')
    return struct.unpack_from(fmt, data, at)


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def brush_triangles(data, block, count):
    """Triangles of the map-collision block, counter-clockwise from outside."""
    out = []
    for i in range(count):
        at = block + 20 * i
        faces, planes, edges, points, offset = unpack(data, '5i', at)
        if not (0 < faces <= planes <= 256 and 0 < edges <= 256 and 0 < points <= 256):
            raise FormatError('unsupported map-collision piece')
        at += offset
        normals = [unpack(data, '4f', at + 16 * k)[:3] for k in range(faces)]
        at += 16 * planes
        links = [unpack(data, '6f4B', at + 28 * k)[6:] for k in range(edges)]
        verts = [unpack(data, '3f', at + 28 * edges + 12 * k) for k in range(points)]
        for side, n in enumerate(normals):
            loop = sorted({v for link in links if side in link[:2] for v in link[2:]})
            if len(loop) < 3:
                continue
            if loop[-1] >= points:
                raise FormatError('map-collision vertex outside its piece')
            centre = tuple(sum(verts[v][k] for v in loop) / len(loop) for k in range(3))
            u = cross((1, 0, 0) if abs(n[0]) < .9 else (0, 1, 0), n)
            w = cross(n, u)
            loop.sort(key=lambda v: math.atan2(dot(sub(verts[v], centre), w), dot(sub(verts[v], centre), u)))
            out += [(verts[loop[0]], verts[a], verts[b]) for a, b in zip(loop[1:], loop[2:])]
    return out


def brush_pieces(data):
    """The map-collision brushes of a v53 model as phy_pieces gives a PHY's: (points,
    outward planes, edges) in model space. [] when it has none (see tree_triangles). The
    planes are the stored ones: faces first, then the bevels a hull trace needs."""
    if unpack(data, '4si', 0) != (b'IDST', 53):
        raise FormatError('not a Titanfall 2 model')
    block, count = unpack(data, '2i', PHY_BLOCK)
    out = []
    for i in range(count if block else 0):
        at = block + 20 * i
        faces, planes, edges, points, offset = unpack(data, '5i', at)
        if not (0 < faces <= planes <= 256 and 0 < edges <= 256 and 0 < points <= 256):
            raise FormatError('unsupported map-collision piece')
        at += offset
        sides = [unpack(data, '4f', at + 16 * k) for k in range(planes)]
        at += 16 * planes
        links = [unpack(data, '6f4B', at + 28 * k)[8:] for k in range(edges)]
        verts = [unpack(data, '3f', at + 28 * edges + 12 * k) for k in range(points)]
        if any(max(link) >= points for link in links):
            raise FormatError('map-collision vertex outside its piece')
        out.append((verts, [(p[:3], p[3]) for p in sides], sorted(tuple(sorted(e)) for e in links)))
    return out


def tree_triangles(data, at, nodes, leaves, points):
    """Triangles of the per-triangle tree (stored clockwise from outside)."""
    version, *bounds = unpack(data, 'i6f', at)
    if version != 2:
        return []
    low, high = bounds[:3], bounds[3:]
    leaf_at = at + 60 + 20 * nodes
    point_at = leaf_at + 112 * leaves
    if min(nodes, leaves, points) < 0 or point_at + 6 * points > len(data):
        raise FormatError('per-triangle collision lies outside the file')
    verts = [tuple(l + q / 65535 * (h - l) for q, l, h in zip(struct.unpack_from('<3H', data, point_at + 6 * i), low, high))
             for i in range(points)]
    out = []
    for i in range(leaves):
        base, = unpack(data, 'i', leaf_at + 112 * i + 12)
        for j in range(12):
            ids = [base + v for v in unpack(data, '3H', leaf_at + 112 * i + 16 + 8 * j)]
            if min(ids) < 0 or max(ids) >= points:
                raise FormatError('per-triangle vertex outside the file')
            t = tuple(verts[v] for v in ids)
            if len(set(t)) == 3:
                out.append((t[0], t[2], t[1]))
    return out


def bvh_leaf_triangles(leaves, leaf_base, floats, float_base, packed, packed_base, frame, nodes, node_base, node_contents, surface):
    """('tri', contents, triangle) and ('prop', contents, word) of an Apex BVH's leaves.

    The arguments are byte buffers and offsets. node_contents(index) gives the contents a
    node's or compound's mask index stands for, surface(contents, header) those of one
    polygon leaf. Triangles keep their stored winding.
    """
    def local(i, buffer=packed, at=packed_base, frame=frame, signed=True):
        raw = unpack(buffer, '3h' if signed else '3H', at + 6 * i)
        return tuple(o + n * 65536 * frame[3] for o, n in zip(frame, raw))

    def polygons(at, quad, vertex, contents):
        header, = unpack(leaves, 'I', at)
        contents = surface(contents, header)
        base, bits = (header >> 16) << 10, 10 if quad else 11
        for word in unpack(leaves, f'{(header >> 12 & 15) + 1}I', at + 4):
            base += word & (1 << bits) - 1
            a, b, c = vertex(base), vertex(base + 1 + (word >> bits & 511)), vertex(base + 1 + (word >> bits + 9 & 511))
            found = [(a, b, c)]
            if quad:
                found.append((b, tuple(y + z - x for x, y, z in zip(a, b, c)), c))
            for t in found:
                if len(set(t)) == 3:
                    yield 'tri', contents, t

    def leaf(kind, at, contents):
        if kind in (1, 2):
            return
        if kind == 3:
            number, = unpack(leaves, 'I', at)
            if number > 256:
                raise FormatError('unsupported compound collision leaf')
            cursor = at + 4 + 4 * number
            for i in range(number):
                mask, child, words = unpack(leaves, 'BBH', at + 4 + 4 * i)
                yield from leaf(child, cursor, node_contents(mask))
                cursor += 4 * words
        elif kind in (4, 6):
            yield from polygons(at, kind == 6, lambda i: unpack(floats, '3f', float_base + 12 * i), contents)
        elif kind in (5, 7):
            yield from polygons(at, kind == 7, local, contents)
        elif kind == 8:
            points, faces, triangle_sets, quad_sets, *hull = unpack(leaves, '4B4f', at)
            cursor = at + 20 + (6 * points + 3 * faces + 3) // 4 * 4
            for quad in [False] * triangle_sets + [True] * quad_sets:
                yield from polygons(cursor, quad, lambda i: local(i, leaves, at + 20, hull, False), contents)
                cursor += 4 + 4 * ((unpack(leaves, 'I', cursor)[0] >> 12 & 15) + 1)
        elif kind == 9:
            yield 'prop', contents, unpack(leaves, 'I', at)[0]
        else:
            raise FormatError(f'unsupported collision leaf kind {kind}')

    stack, seen = [0], set()
    while stack:
        node = stack.pop()
        if node in seen:
            continue  # models share nodes
        seen.add(node)
        meta = unpack(nodes, '4I', node_base + 64 * node + 48)
        contents = node_contents(meta[0] & 255)
        for kind, child in zip((meta[2] & 15, meta[2] >> 4 & 15, meta[3] & 15, meta[3] >> 4 & 15), (m >> 8 for m in meta)):
            if kind == 0:
                stack.append(child)
            else:
                yield from leaf(kind, leaf_base + 4 * child, contents)


def apex_triangles(data, root):
    """(contents, triangle) of the last BVH of an rmdl (stored clockwise from outside)."""
    masks, _, _, count = unpack(data, '4i', root)
    if not 0 < count <= 4096:
        raise FormatError('unsupported rmdl BVH count')
    flags, node_at, vert_at, leaf_at, *frame = unpack(data, '4i4f', root + 16 + 32 * (count - 1))
    out = []
    for what, contents, t in bvh_leaf_triangles(data, root + leaf_at, data, root + vert_at, data, root + vert_at, frame, data, root + node_at,
                                                lambda i: unpack(data, 'I', root + masks + 4 * i)[0], lambda c, header: c):
        if what != 'tri':
            raise FormatError('a model holds a static prop')
        out.append((contents, (t[0], t[2], t[1])))
    return out


def model_collision(data):
    """(shape name, [(contents or None, triangle)]) in model space, counter-clockwise from outside."""
    ident, version = unpack(data, '4si', 0)
    if ident != b'IDST':
        raise FormatError('not a model')
    if version == 53:
        tree, nodes, leaves, points = unpack(data, '4i', PERTRI)
        block, count = unpack(data, '2i', PHY_BLOCK)
        if block and count > 0:
            return 'brushes', [(None, t) for t in brush_triangles(data, block, count)]
        if tree and points:
            return 'triangles', [(None, t) for t in tree_triangles(data, tree, nodes, leaves, points)]
        return 'none', []
    if version == 54:
        root, = unpack(data, 'I', APEX_BVH)
        return ('bvh', apex_triangles(data, root)) if root else ('none', [])
    raise FormatError(f'unsupported model version {version}')


def placement(angles, origin, scale):
    """Function from model to world space (Source AngleMatrix: pitch, yaw, roll)."""
    (sp, cp), (sy, cy), (sr, cr) = ((math.sin(math.radians(a)), math.cos(math.radians(a))) for a in angles)
    rows = ((cp * cy, sr * sp * cy - cr * sy, cr * sp * cy + sr * sy),
            (cp * sy, sr * sp * sy + cr * cy, cr * sp * sy - sr * cy),
            (-sp, sr * cp, cr * cp))
    return lambda p: tuple(dot(r, p) * scale + o for r, o in zip(rows, origin))


class Models:
    """Model files under one or more folders, by game path or else by file name."""

    def __init__(self, folders):
        self.paths, self.names, self.loaded, self.missing = {}, {}, {}, set()
        for folder in folders:
            for path in sorted(Path(folder).rglob('*')):
                if path.suffix.lower() in ('.mdl', '.rmdl') and path.is_file():
                    self.paths.setdefault(path.relative_to(folder).as_posix().lower(), path)
                    self.names.setdefault(path.name.lower(), []).append(path)

    def find(self, name):
        name = name.replace('\\', '/').lower()
        same = self.names.get(name.rsplit('/', 1)[-1], [])
        return self.paths.get(name) or self.paths.get('models/' + name) or (same[0] if len(same) == 1 else None)

    def triangles(self, name):
        if name not in self.loaded:
            path = self.find(name)
            if path is None:
                self.missing.add(name)
            self.loaded[name] = model_collision(path.read_bytes())[1] if path else []
        return self.loaded[name]

    def placed(self, prop, contents=None):
        """(contents, world triangle) of one placement; contents overrides the model's."""
        world = placement(prop['angles'], prop['origin'], prop['scale'])
        for own, t in self.triangles(prop['model']):
            yield own if contents is None else contents, tuple(map(world, t))


def game_lump_props(data):
    """Placements (model, origin, angles, scale) of a Titanfall 2 or Apex GAME_LUMP."""
    count, ident = unpack(data, 'I4s', 0)
    if count != 1 or ident != b'prps':
        raise FormatError('unsupported game lump')
    number, = unpack(data, 'I', 20)
    at = 24 + 128 * number
    names = [unpack(data, '128s', 24 + 128 * i)[0].split(b'\0')[0].decode('latin-1') for i in range(number)]
    placed, = unpack(data, 'I', at)
    out = []
    for i in range(placed):
        row = unpack(data, '7fH', at + 12 + 64 * i)
        if row[7] >= number or not all(map(math.isfinite, row[:7])):
            raise FormatError(f'bad static prop {i}')
        out.append({'model': names[row[7]], 'origin': row[:3], 'angles': row[3:6], 'scale': row[6]})
    return out


def main(paths):
    for path in paths:
        shape, found = model_collision(Path(path).read_bytes())
        points = [p for _, t in found for p in t]
        # Six times the signed volume: positive when closed shapes are wound outwards.
        volume = sum(dot(a, cross(b, c)) for _, (a, b, c) in found)
        box = [[round(f(p[k] for p in points), 1) for k in range(3)] for f in (min, max)] if points else None
        print(f'{Path(path).name}: {shape}, {len(found)} triangles, bounds {box}, volume {volume / 6:.0f}')


if __name__ == '__main__':
    main(sys.argv[1:])
