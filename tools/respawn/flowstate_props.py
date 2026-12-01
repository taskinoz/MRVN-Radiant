#!/usr/bin/env python3
"""Convert Season 3 static props (r5studiomdl, RMDL + VG) to the Season 30 client's `mdl_` 20.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

The server keeps the Season 3 model. Only static props are converted: one bone, no animation,
no physics. Field meanings follow RSX; every constant below is the same in all 196 static props
of the Season 30 Firing Range (docs/respawn/RESPAWN_FLOWSTATE.md).

Name the compiled model in the manifest of build_flowstate_map.py --materials, as "models": {"mdl/mymap/crate.rmdl": "crate.rmdl"}:

  r5studiomdl --target s3 --material-guid MATERIAL=GUID --material-type MATERIAL=rgdp -o crate.rmdl crate.qc

GUID is string_to_guid('material/<MATERIAL>_rgdp.rpak'); MATERIAL has a "model": true entry in the manifest.
"""
import struct

from build_flowstate_map import starpak, string_to_guid
from inspect_bsp import FormatError

HEADER = 244
IDENTITY = 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0
BVH_ALIGN = 64
VG_MAGIC = 0x47567430
STATIC_PROP = 0x10
# Vertex layout of the game's rigid prop shaders: packed position, normal frame, one float UV.
VERTEX_FLAGS = 0x02000a42
VERTEX_MASK = 0x0f00071f  # parts of it that take space or name a stream


def pack_position(data, at):
    """21, 21 and 22 bits in 1/1024 inch."""
    out = 0
    for value, offset, bits, shift in zip(struct.unpack_from('<3f', data, at), (1024, 1024, 2048), (21, 21, 22), (0, 21, 42)):
        fixed = round((value + offset) * 1024)
        if not 0 <= fixed < 1 << bits:
            raise FormatError('model vertices must be within 1024 units of the origin (2048 in height)')
        out |= fixed << shift
    return struct.pack('<Q', out)


class S3Model:
    """The parts of a Season 3 studio model (v54, `mdl_` 10) and its VG revision 1 that props need."""

    def __init__(self, rmdl, vg):
        self.rmdl, self.vg = rmdl, vg
        if len(rmdl) < 0x224 or rmdl[:4] != b'IDST' or self.i(4) != 54 or self.i(0x50) != len(rmdl):
            raise FormatError('not a Season 3 model')
        if len(vg) < 0xe0 or struct.unpack_from('<Ii', vg) != (VG_MAGIC, 1):
            raise FormatError('not a Season 3 vertex group file')
        self.flags = self.i(0x9c)
        self.name = self.text(self.i(12))
        if not self.flags & STATIC_PROP or self.i(0xa0) != 1:
            raise FormatError(f'{self.name}: only static props can be converted ($staticprop)')
        bone = self.i(0xa4)
        pose = self.get('12f', bone + 0x54)
        if any(abs(a - b) > 1e-4 for a, b in zip(pose, IDENTITY)):
            raise FormatError(f'{self.name}: the root bone is not at the origin')
        self.illum, self.hull, self.view = self.get('3f', 0x60), self.get('6f', 0x6c), self.get('6f', 0x84)
        self.mass, self.contents = self.get('fi', 0x150)
        self.surface = self.text(self.i(0x13c))
        self.materials = [self.get('Q', p + 4)[0] for p in self.span(self.i(0xd4), self.i(0xd0), 12)]
        slots, families, table = self.get('3i', 0xe0)
        self.skins = [list(self.get(f'{slots}h', table + 2 * slots * f)) for f in range(families)]
        self.parts = []
        for p in self.span(self.i(0xf0), self.i(0xec), 16):
            models = []
            for q in self.span(p + self.i(p + 12), self.i(p + 4), 0x88):
                models.append([(self.i(r), self.i(r + 32), self.get('3f', r + 36)) for r in self.span(q + self.i(q + 0x50), self.i(q + 0x4c), 0x5c)])
            self.parts.append((self.text(p + self.i(p)), self.i(p + 8), models))
        self.fade = self.get('f', 0x16c)[0]
        self.bvh, self.bvh_detail = self.get('ih', 0x214)

    def get(self, fmt, at):
        if at < 0 or at + struct.calcsize('<' + fmt) > len(self.rmdl):
            raise FormatError('truncated model')
        return struct.unpack_from('<' + fmt, self.rmdl, at)

    def i(self, at):
        return self.get('i', at)[0]

    def span(self, at, count, stride):
        if not 0 <= count <= 4096:
            raise FormatError('unreasonable model table')
        return range(at, at + count * stride, stride)

    def text(self, at):
        end = self.rmdl.find(b'\0', at)
        if at < 0 or end < 0:
            raise FormatError('bad string in the model')
        return self.rmdl[at:end].decode('ascii')

    def lods(self):
        """[(switch distance, [(vertex bytes, vertex count, stride, flags, indices)])], empty meshes as None."""
        vg = self.vg
        (io, _), (vo, _), (mo, mc), (lo, lc) = (struct.unpack_from('<2Q', vg, at) for at in (0x30, 0x40, 0x20, 0x70))
        out = []
        for i in range(lc):
            first, count, switch = struct.unpack_from('<2Hf', vg, lo + 8 * i)
            meshes = []
            for m in range(first, first + count):
                if m >= mc:
                    raise FormatError('bad LOD in the vertex group file')
                flags, offset, stride, n = struct.unpack_from('<Q3I', vg, mo + 72 * m)
                start, indices = struct.unpack_from('<2i', vg, mo + 72 * m + 32)
                if not flags:
                    meshes.append(None)
                    continue
                if flags & VERTEX_MASK & ~3 != VERTEX_FLAGS & VERTEX_MASK & ~3 or (flags & 3, stride) not in ((1, 24), (2, 20)):
                    raise FormatError(f'{self.name}: vertex layout {flags:#x} (one UV and no colours are supported)')
                body = vg[vo + offset:vo + offset + stride * n]
                index = vg[io + 2 * start:io + 2 * (start + indices)]
                if len(body) != stride * n or len(index) != 2 * indices or indices % 3:
                    raise FormatError('truncated vertex group file')
                if flags & 3 == 1:
                    body = b''.join(pack_position(body, at) + body[at + 12:at + 24] for at in range(0, len(body), 24))
                meshes.append((body, n, 20, VERTEX_FLAGS, index))
            out.append((switch, meshes))
        return out


def vertex_group(lods):
    """VG revision 4: one group with every LOD."""
    data = bytearray(struct.pack('<4BI', 0, len(lods), 0, (1 << len(lods)) - 1, 4) + bytes(8 * len(lods)))
    for level, (_, meshes) in enumerate(lods):
        head = len(data)
        struct.pack_into('<4BI', data, 8 + 8 * level, len(meshes), 0, level, 0, head - (12 + 8 * level))
        data += bytes(48 * len(meshes))
        for m, mesh in enumerate(meshes):
            if mesh is None:
                continue
            at = head + 48 * m
            body, count, stride, flags, index = mesh
            index_at = len(data)
            data += index + bytes(-(len(data) + len(index)) % 16)
            vertex_at = len(data)
            data += body + bytes(-len(body) % 16)
            end = len(data)
            struct.pack_into('<QI2H8I', data, at, flags, count, stride, 1, index_at - (at + 16), len(index) // 2 | 1 << 28,
                             vertex_at - (at + 24), len(body), end - (at + 32), 0, end - (at + 40), 0)
    return bytes(data)


def collision(model):
    """The collision tree: same nodes, leaves and vertices; surface types moved to a table of their own."""
    data = model.rmdl[model.bvh:]
    masks, props, names, count = struct.unpack_from('<4i', data)
    headers = [struct.unpack_from('<4i4f', data, 16 + 32 * h) for h in range(count)]
    surfaces = [struct.unpack_from('<H2Bi', data, at) for at in range(props, masks, 8)]
    mask_count = (names - masks) // 4
    if not 0 < count <= 64 or not 0 < len(surfaces) <= 255 or not 0 < mask_count <= 255:
        raise FormatError(f'{model.name}: unexpected collision header')
    new_props = 16 + 40 * count
    new_masks = new_props + 8 * len(surfaces)
    new_names = new_masks + 4 * mask_count
    # Names up to the first payload.
    first = min(min(h[1:4]) for h in headers)
    text = data[names:first]
    text = text.rstrip(b'\0') + b'\0'
    data_at = new_names + len(text) + -len(text) % 4
    out = bytearray(struct.pack('<4i', new_masks, new_props, new_names, count) + bytes(40 * count))
    for i, (flags, _, mask, name) in enumerate(surfaces):
        out += struct.pack('<H2Bi', flags, i, mask, name)
    out += data[masks:names] + text
    out += bytes(data_at - len(out)) + b''.join(struct.pack('<2BH', kind, kind, 0) for _, kind, _, _ in surfaces)
    # Each payload ends where the next one starts.
    edges = sorted({v for h in headers for v in h[1:4]} | {len(data)})
    end = lambda at: edges[edges.index(at) + 1]  # noqa: E731
    for h, (kind, nodes, verts, leaves, *place) in enumerate(headers):
        at = []
        for start, align in ((verts, 4), (leaves, 4), (nodes, BVH_ALIGN)):
            out += bytes(-len(out) % align)
            at.append(len(out))
            out += data[start:end(start)]
        struct.pack_into('<5i2BH4f', out, 16 + 40 * h, kind, at[2], at[0], at[1], data_at, 1, len(surfaces), 0, *place)
    return bytes(out)


class Writer:
    def __init__(self):
        self.data, self.texts = bytearray(HEADER), []

    def align(self, size):
        self.data += bytes(-len(self.data) % size)
        return len(self.data)

    def text(self, field, base, value):
        """Store a string later and its offset from base at field."""
        self.texts.append((field, base, value.encode('ascii') + b'\0'))

    def flush(self):
        done = {}
        for field, base, value in self.texts:
            if value not in done:
                self.align(2)  # odd offsets mean something else
                done[value] = len(self.data)
                self.data += value
            self.put('H', field, done[value] - base)
        self.texts = []

    def put(self, fmt, at, *values):
        struct.pack_into('<' + fmt, self.data, at, *values)


def convert(rmdl, vg, name):
    """(Season 30 studio data, vertex group data, [(offset of a material GUID)], S3Model)."""
    model = S3Model(rmdl, vg)
    lods = model.lods()
    if not lods or len(lods) > 8:
        raise FormatError(f'{model.name}: {len(lods)} LODs')
    group = vertex_group(lods)
    group += bytes(-len(group) % 16)
    w = Writer()
    put = w.put
    put('2I', 0, model.flags | (0x10000 if model.flags & 2 else 0), string_to_guid(name) & 0xffffffff)
    stem = name[:-5] if name.endswith('.rmdl') else name
    put('33s', 10, stem[-32:].encode('ascii'))
    put('fI', 44, model.mass, model.contents)
    put('B', 54, 1)
    put('15f', 56, *model.illum, *model.hull, *model.view)
    put('H', 116, 1)  # one bone
    bone = w.align(4)
    put('H', 118, bone)
    w.data += struct.pack('<I2B3H', 1, 0, 0, 0, 0, 0)
    w.text(bone + 6, bone, model.surface)
    w.text(bone + 10, bone, 'static_prop')
    hitboxes = w.align(4)
    put('H', 52, hitboxes)
    w.data += struct.pack('<4H', 0, 0, 8, 0)
    w.text(hitboxes, hitboxes, 'default')
    put('H', 174, w.align(4))  # bones by name: just the one
    w.data += bytes(4)
    # One sequence of one frame, as every prop has.
    sequence = w.align(4)
    put('2H', 122, 1, sequence)
    w.data += struct.pack('<2HI2h2H6f', 0, 0, 0x80000, -1, 0, 0, 0x74, *model.view)
    w.data += struct.pack('<2H2h16x2f8x16H', 0, 0x74, -1, -1, 0.2, 0.2, 0x74, 3, 0x101, 0, 0, 0x74, 0, 0, 0x74, 0, 0, 0, 0, 0, 0xa8, 0)
    w.data += struct.pack('<4H', 0xa8, 0, 0x78, 0)
    w.text(sequence, sequence, 'ref')
    w.text(sequence + 2, sequence, '')
    animation = sequence + 120
    w.data += struct.pack('<fIIH', 30, 0, 1, 0)
    w.data += bytes(animation + 48 - len(w.data))
    w.text(animation + 12, animation, '@ref')
    # Body parts, models, meshes.
    parts = w.align(4)
    put('2H', 154, len(model.parts), parts)
    w.data += bytes(16 * len(model.parts))
    total = sum(len(models) for _, _, models in model.parts)
    models_at = len(w.data)
    w.data += bytes(12 * total)
    meshes_at = len(w.data)
    k = mesh_count = 0
    for p, (part, base, models) in enumerate(model.parts):
        at = parts + 16 * p
        put('2H3I', at, 0, models_at + 12 * k - at, base, len(models), len(w.data) - at)
        w.text(at, at, part)
        for meshes in models:
            here = models_at + 12 * k
            put('5H', here, 0, len(meshes), len(meshes), 0, len(w.data) - here)
            w.text(here, here, '')
            for material, number, centre in meshes:
                w.data += struct.pack('<2HI3f', material, number, 0, *centre)
                mesh_count += 1
            k += 1
    put('H', 172, mesh_count)
    if any(len(meshes) != mesh_count for _, meshes in lods):
        raise FormatError(f'{model.name}: mesh count differs between the model and its vertex group file')
    textures = w.align(8)
    put('2H', 144, len(model.materials), textures)
    w.data += b''.join(struct.pack('<Q', m) for m in model.materials)
    put('3H', 148, len(model.skins[0]), len(model.skins), len(w.data))
    for family in model.skins:
        w.data += struct.pack(f'<{len(family)}H', *family)
    for field in (132, 142, 160, 164):  # empty tables
        put('H', field, w.align(4))
    put('2H', 136, parts, parts)
    values = w.align(4)
    put('H', 168, values)
    w.data += b'mdlkeyvalue{prop_data{base ""}}\n\0'
    w.text(8, 0, name)
    w.text(166, 0, model.surface)
    w.flush()
    put('H', 216, w.align(4))
    w.data += bytes(4)  # source file name
    bones = w.align(8)
    put('H', 120, bones)
    w.data += struct.pack('<hHIB7x', -1, 0, 0x00ffff00, 255 if model.bvh > 0 and model.bvh_detail > 0 else 0)
    linear = len(w.data)
    put('2H', 218, linear, 0)
    put('H', 176, linear - 4)
    w.data += struct.pack('<9H2x', 1, 20, 24, 28, 40, 84, 96, 56, 72)
    w.data += struct.pack('<Ii3f4f4f3f3f12f', 0x00ffff00, 0xffff, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, *IDENTITY)
    levels = len(w.data)
    put('4H', 196, 0, 1, levels - 200, len(lods))
    w.data += struct.pack(f'<{len(lods)}f', *(switch for switch, _ in lods))
    put('H', 196, len(w.data) - 196)
    w.data += struct.pack('<3i4B', 0, len(group), len(group), 0, 0, len(lods), (1 << len(lods)) - 1)
    put('f', 204, model.fade)
    end = w.align(16)
    put('H', 214, end)
    put('H', 228, end)
    if model.bvh > 0:
        at = w.align(BVH_ALIGN)
        put('2H', 230, at, model.bvh_detail & 0xff)
        w.data += collision(model)
        w.align(BVH_ALIGN)
    if len(w.data) > 0xffff and end > 0xffff:
        raise FormatError(f'{model.name}: too many materials or skins')
    return bytes(w.data), group, [textures + 8 * i for i in range(len(model.materials))], model


def add_model(pak, name, rmdl, vg, stream_offset):
    """Add a converted model to a flowstate_materials Pak; returns its vertex data for the starpak."""
    from flowstate_materials import CPU, HEAD
    data, group, textures, model = convert(rmdl, vg, name)
    body = pak.page(CPU, data, 64)
    strings = pak.page(CPU, name.encode('ascii') + b'\0')
    stream = pak.page(CPU, group + bytes(-len(group) % 4096))
    cpu = pak.page(CPU, struct.pack('<QiI', 0, 0, len(data)))
    size = len(group) + -len(group) % 4096
    head = pak.page(HEAD, struct.pack('<2I2I8x2I8x2I6f24x', body, 0, strings, 0, stream, 0, 0, size, *model.hull))
    pak.asset(b'mdl_', 20, string_to_guid(name), head, cpu, [(head, 0), (head, 8), (head, 24)], [(body, at) for at in textures], stream_offset)
    return group


def model_stream(files):
    """(starpak bytes, {name: offset}) of the vertex data of {name: (rmdl, vg)}."""
    items = []
    for name, (rmdl, vg) in sorted(files.items()):
        _, group, _, _ = convert(rmdl, vg, name)
        items.append(group + bytes(-len(group) % 4096))
    data, offsets = starpak(items)
    return data, dict(zip(sorted(files), offsets))


def read_files(manifest, root):
    out = {}
    for name, path in manifest.items():
        if name != name.lower() or not name.startswith('mdl/') or not name.endswith('.rmdl'):
            raise FormatError(f'bad model name {name!r}')
        path = (root / path).resolve()
        out[name] = path.read_bytes(), path.with_suffix('.vg').read_bytes()
    return out
