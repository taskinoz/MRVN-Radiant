#!/usr/bin/env python3
"""Write world materials for the Season 30 client (R5Flowstate) as an uncompressed RPak v8.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

The pak holds only our own data: textures, material records, pipeline states and one vertex
shader (flowstate/world_vs.hlsl). The pixel shader is the game's own lit, lightmapped sticker
shader; the materials name it, and the depth materials, by GUID. They live in common.rpak and
startup.rpak, which the client always has loaded (docs/respawn/RESPAWN_FLOWSTATE.md).

The manifest maps each material of the map to its DDS files (BC1-BC7, with mips):

  {"world/mymap/brick": {"albedo": "brick_col.dds", "normal": "brick_nml.dds",
                         "gloss": "brick_gls.dds", "spec": "brick_spc.dds",
                         "ao": "brick_ao.dds", "cavity": "brick_cav.dds", "surface": "concrete"}}

Only albedo is required. Albedo alpha is not used.

  python tools/respawn/flowstate_materials.py --manifest materials.json --output map.rpak
"""
import argparse
import json
import struct
from pathlib import Path

from build_flowstate_map import MASK, string_to_guid
from inspect_bsp import FormatError

SHADER = Path(__file__).resolve().parent / 'flowstate/world_vs.dxil'
# Pixel shaders of the sticker material in common.rpak: opaque pass and colour pass.
PIXEL_SHADERS = (0x8935b8920f6bbf04, 0x251ea71f64f85f7a)
DEPTH = [string_to_guid(f'material/code_private/depth_{n}_wldc.rpak') for n in ('shadow', 'prepass', 'vsm', 'shadow_tight')]
# Slots of the pixel shader, with common.rpak's neutral textures for those left out.
SLOTS = {'albedo': None, 'normal': 0x8c9647619e10e9a6, 'gloss': 0xc26aaaff2b114147, 'spec': 0x556001e2ebafd73e,
         'ao': 0x8970c8d83d7162e0, 'cavity': 0x6728f40e4272bd7d}
# Vertex attributes: position, packed normal, compressed texture and lightmap coordinates;
# and the interpolants of the pixel shaders above.
VERTEX_FLAGS, INTERPOLANTS = 0x79000201, 0x4230042100d01
INPUT_LAYOUT = b''.join(struct.pack('<BB', len(n), i) + n for n, i in ((b'POSITION', 0), (b'NORMAL', 0), (b'TEXCOORD', 0), (b'TEXCOORD', 1)))
# DXGI format: (Respawn format, bytes per block)
DXGI = {71: (0, 8), 72: (1, 8), 77: (4, 16), 78: (5, 16), 80: (6, 8), 81: (7, 8), 83: (8, 16), 84: (9, 16), 98: (12, 16), 99: (13, 16)}
FOURCC = {b'DXT1': 71, b'DXT5': 77, b'ATI1': 80, b'BC4U': 80, b'ATI2': 83, b'BC5U': 83}
SRGB = {'albedo', 'spec'}
HEAD, CPU, STREAM = 0, 1, 2  # slabs: records, what the CPU keeps, what is uploaded to the GPU
SLABS = ((0, 16), (1, 64), (3, 16))


class Pak:
    """An uncompressed RPak v8 under construction."""

    def __init__(self):
        self.pages, self.pointers, self.assets, self.index = [], [], [], {}

    def page(self, slab, data, align=16):
        self.pages.append((slab, align, bytes(data)))
        return len(self.pages) - 1

    def asset(self, kind, version, guid, header, cpu=None, pointers=(), uses=()):
        """pointers: [(page, offset) that hold a page pointer]; uses: [(page, offset) that hold a GUID]."""
        if guid in self.index:
            raise FormatError(f'asset {guid:#x} is defined twice')
        self.pointers += pointers
        self.index[guid] = len(self.assets)
        self.assets.append((kind, version, guid, header, cpu, list(uses), len(self.pages)))

    def guid_at(self, place):
        return struct.unpack_from('<Q', self.pages[place[0]][2], place[1])[0]

    def build(self, stamp=0):
        users = [[] for _ in self.assets]
        for i, asset in enumerate(self.assets):
            for guid in dict.fromkeys(self.guid_at(u) for u in asset[5]):
                if guid in self.index:
                    users[self.index[guid]].append(i)
        rows, uses, dependents = [], [], []
        for (kind, version, guid, header, cpu, used, end), mine in zip(self.assets, users):
            local = sum(self.guid_at(u) in self.index for u in used)
            size = len(self.pages[header][2])
            rows.append(struct.pack('<2Q4I2Q2H6I4s', guid, 0, header, 0, *((cpu, 0) if cpu is not None else (0xffffffff, 0)), MASK, MASK,
                                    end, local + 1, len(dependents), len(uses), len(mine), len(used), size, version, kind))
            dependents += mine
            uses += sorted(used)

        def total(slab):
            size = 0
            for s, align, data in self.pages:
                if s == slab:
                    size += -size % align + len(data)
            return size
        body = b''.join(struct.pack('<2IQ', kind, align, total(i)) for i, (kind, align) in enumerate(SLABS))
        body += b''.join(struct.pack('<3I', slab, align, len(data)) for slab, align, data in self.pages)
        body += b''.join(struct.pack('<2I', *p) for p in sorted(self.pointers)) + b''.join(rows)
        body += b''.join(struct.pack('<2I', *u) for u in uses) + struct.pack(f'<{len(dependents)}I', *dependents)
        body += b''.join(data for _, _, data in self.pages)
        head = bytearray(128)
        struct.pack_into('<4sHHQ', head, 0, b'RPak', 8, 0, stamp)
        struct.pack_into('<Q', head, 24, 128 + len(body))
        struct.pack_into('<Q', head, 48, 128 + len(body))
        struct.pack_into('<6H4I', head, 72, 0, 0, len(SLABS), len(self.pages), 0, 0, len(self.pointers), len(rows), len(uses), len(dependents))
        return bytes(head) + body


def read_dds(data, srgb):
    """(Respawn format, width, height, [mip bytes, largest first])."""
    if len(data) < 128 or data[:4] != b'DDS ':
        raise FormatError('not a DDS file')
    height, width = struct.unpack_from('<2I', data, 12)
    mips, code, at = max(struct.unpack_from('<I', data, 28)[0], 1), bytes(data[84:88]), 128
    if code == b'DX10':
        dxgi, dimension, _, count = struct.unpack_from('<4I', data, 128)
        at = 148
        if dimension != 3 or count != 1:
            raise FormatError('only single 2D textures are supported')
    else:
        dxgi = FOURCC.get(code, 0)
    if srgb and dxgi in (71, 77, 98):
        dxgi += 1
    if dxgi not in DXGI:
        raise FormatError('the texture must be BC1, BC3, BC4, BC5 or BC7')
    if not width or not height or width % 4 or height % 4 or max(width, height) > 4096:
        raise FormatError('texture sizes must be multiples of 4, at most 4096')
    kind, block = DXGI[dxgi]
    out = []
    for m in range(mips):
        size = max(((width >> m) + 3) // 4, 1) * max(((height >> m) + 3) // 4, 1) * block
        if at + size > len(data):
            raise FormatError('truncated DDS file')
        out.append(data[at:at + size])
        at += size
    return kind, width, height, out


def add_texture(pak, guid, data, srgb):
    kind, width, height, mips = read_dds(data, srgb)
    body = b''.join(m + bytes(-len(m) % 16) for m in reversed(mips))
    header = struct.pack('<8x3HH4BI2B30x', kind, width, height, 0, 1, 0, 0, 0, len(body), len(mips), 0)
    pak.asset(b'txtr', 10, guid, pak.page(HEAD, header), pak.page(STREAM, body))
    return width, height


def uber_constants():
    """CBufUberStatic: neutral values, as in the game's plain world materials."""
    data = bytearray(592)
    for i in range(5):
        struct.pack_into('<6f', data, 24 * i, 1, 0, 0, 1, 0, 0)  # texture transforms
    for at, *values in ((120, 1, 1, 1, 1, 1 / 6), (144, 1), (164, 1), (180, 10000), (192, 1.778), (204, 1), (212, .9, 10), (320, 1),
                        (340, .5, 1, 1), (356, 1, 1, 1, 1), (388, .037972, .037972, .037972, 1), (448, 1), (456, 1),
                        (528, 1, 1, 1, 1, 1, 1, 10)):
        struct.pack_into(f'<{len(values)}f', data, at, *values)
    struct.pack_into('<7I', data, 564, *[0xffffffff] * 5, 1, 0x3e)
    return bytes(data)


def add_vertex_shader(pak, guid, code):
    code_page = pak.page(CPU, code)
    layout = pak.page(CPU, INPUT_LAYOUT)
    table = pak.page(CPU, struct.pack('<6I', code_page, 0, len(code), len(INPUT_LAYOUT), layout, 0))
    reserved = pak.page(CPU, bytes(24))
    flags = pak.page(CPU, struct.pack('<2Q', VERTEX_FLAGS, INTERPOLANTS))
    last = pak.page(CPU, bytes(4))
    header = pak.page(HEAD, struct.pack('<8x8B2I2I2I2I', 1, 0xff, 0, 0, 0, 0, 0, 0, reserved, 0, flags, 0, 0, 0, last, 0))
    pak.asset(b'shdr', 21, guid, header, table, [(table, 0), (table, 16), (header, 16), (header, 24), (header, 40)])


def add_shader_set(pak, guid, vertex, pixel):
    header = pak.page(HEAD, struct.pack('<16x3H42x2Q', len(SLOTS), len(SLOTS), 3, vertex, pixel))
    pak.asset(b'shds', 15, guid, header, uses=[(header, 64), (header, 72)])


def add_snapshot(pak, guid, shaders, depth_state):
    # Eight render targets that write every channel, the depth state, back-face culling.
    header = pak.page(HEAD, struct.pack('<8I2H2H8xQ8x', *[0xf0000000] * 8, 0, 0, depth_state, 6, shaders))
    pak.asset(b'msnp', 1, guid, header, uses=[(header, 48)])


def add_material(pak, guid, name, surface, textures, size, shaders, snapshot, colour_pass):
    strings = name.encode('ascii') + b'\0' + surface.encode('ascii') + b'\0'
    at = len(strings) + -len(strings) % 8
    count = len(textures)
    data = strings + bytes(at - len(strings)) + struct.pack(f'<{count}Q', *textures) + bytes(8 * count)
    page = pak.page(CPU, data, 64)
    uber = uber_constants()
    cpu = len(pak.pages)
    pak.page(STREAM, struct.pack('<4I', cpu, 16, len(uber), 3) + uber, 8)
    header = struct.pack('<Q2Q2I2IQ4QQQ2I2I', 0, snapshot, guid, page, 0, page, len(name) + 1, 0, *DEPTH, colour_pass, shaders,
                         page, at, page, at + 8 * count)
    header += struct.pack('<4HIIII2I', 0, *size, 0, 0x001d0300, 0, 0x1f5a92bd, 0x72000000, 0x00100000, 0x00000100)
    header += bytes(156 - len(header)) + struct.pack('<HBBIf', 0, 7, 0, 0, 1.0)
    h = pak.page(HEAD, header + bytes(200 - len(header)))
    pointers = [(h, 24), (h, 32), (h, 96), (h, 104), (cpu, 0)]
    uses = [(page, at + 8 * i) for i in range(count)] + [(h, 8)] + [(h, 48 + 8 * i) for i in range(4)] + ([(h, 80)] if colour_pass else []) + [(h, 88)]
    pak.asset(b'matl', 23, guid, h, cpu, pointers, uses)


def check_manifest(manifest):
    for name, entry in manifest.items():
        if not isinstance(entry, dict) or name != name.lower() or not name.isascii() or '\\' in name or not name:
            raise FormatError(f'bad material entry {name!r}')
        unknown = set(entry) - set(SLOTS) - {'surface'}
        if unknown or 'albedo' not in entry:
            raise FormatError(f'{name}: albedo is missing or {sorted(unknown)} is unknown')


def build_pak(manifest, root, namespace):
    """manifest: {material: {slot: DDS path}}; namespace makes our shader GUIDs unique."""
    check_manifest(manifest)
    own = lambda what: string_to_guid(f'{namespace}/{what}.rpak')  # noqa: E731
    pak, textures = Pak(), {}
    vertex = own('shader/world_vs')
    add_vertex_shader(pak, vertex, SHADER.read_bytes())
    sets = []
    for label, pixel, depth_state in (('world', PIXEL_SHADERS[0], 0x17), ('world_colpass', PIXEL_SHADERS[1], 0x05)):
        shaders, snapshot = own(f'shaderset/{label}'), own(f'material_snapshot/{label}')
        add_shader_set(pak, shaders, vertex, pixel)
        add_snapshot(pak, snapshot, shaders, depth_state)
        sets.append((shaders, snapshot))
    for name, entry in sorted(manifest.items()):
        guids, size = [], None
        for slot, default in SLOTS.items():
            if slot not in entry:
                guids.append(default)
                continue
            path = (root / entry[slot]).resolve()
            key = (path, slot in SRGB)
            if key not in textures:
                guid = own(f'texture/{len(textures)}')
                textures[key] = guid, add_texture(pak, guid, path.read_bytes(), key[1])
            guids.append(textures[key][0])
            size = size or textures[key][1]
        surface = entry.get('surface', 'default')
        colour = string_to_guid(f'material/{name}_colpass_wldc.rpak')
        add_material(pak, colour, f'{name}_colpass', surface, guids, size, *sets[1], 0)
        add_material(pak, string_to_guid(f'material/{name}_wldc.rpak'), name, surface, guids, size, *sets[0], colour)
    return pak.build()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--namespace', default='mrvn', help='unique to the map; part of the GUIDs of its textures')
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args(argv)
    data = build_pak(json.loads(args.manifest.read_text(encoding='utf-8')), args.manifest.parent, args.namespace)
    args.output.write_bytes(data)
    print(f'{args.output}: {len(data)} bytes')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
