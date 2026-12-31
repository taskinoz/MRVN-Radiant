#!/usr/bin/env python3
"""Write world materials for the Season 30 client (R5Flowstate) as an uncompressed RPak v8.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

The pak holds only our own data: textures, material records, pipeline states and the shaders in
flowstate/. The pixel shader of single-layer lit materials is the game's lightmapped sticker shader; the
materials name it, and the depth shaders, by GUID. They live in common.rpak and startup.rpak,
which the client always has loaded (docs/respawn/RESPAWN_FLOWSTATE.md).

The manifest maps each material of the map to its DDS files (BC1-BC7, with mips):

  {"world/mymap/brick": {"albedo": "brick_col.dds", "normal": "brick_nml.dds",
                         "gloss": "brick_gls.dds", "spec": "brick_spc.dds",
                         "ao": "brick_ao.dds", "cavity": "brick_cav.dds", "surface": "concrete"}}

Only albedo is required. Other keys:

  "albedo2"    blend two opaque world layers by vertex alpha. Optional normal2, gloss2,
               spec2, mask (BC4), mask_scale (transition sharpness, at least 1)

  "emissive"   a texture added to the lighting of an opaque material, times "emissive_intensity"
               (1, or three numbers). On the map it is a second layer that remap makes
               ("-overlays", which build_map.py passes); see glow_layers

  "kind"       "opaque" (default);
               "masked": cut out where albedo alpha is below "alpha_test" (0.5);
               "translucent": glass, blended by albedo alpha times "opacity" (1), with
               reflections ($compileflag trans in the shader);
               "unlit": albedo times "intensity" (1, or three numbers), for lamps and signs
  "two_sided"  true to draw back faces as well
  "shadows"    false for an opaque or unlit map material that stays out of the live sun shadow, such as a sky
               dome (its bake is the shader's $compileflag noshadow)
  "model"      true for a material of models (flowstate_props.py) instead of the map; any kind but
               unlit. Masked and translucent ones use only albedo, normal, gloss and spec

  python tools/respawn/flowstate_materials.py --manifest materials.json --output map.rpak
"""
import argparse
import json
import struct
import sys
from pathlib import Path

from build_flowstate_map import MASK, starpak, string_to_guid
from inspect_bsp import FormatError

SHADERS = Path(__file__).resolve().parent / 'flowstate'
# Pixel shaders of the sticker material in common.rpak: opaque pass and colour pass.
PIXEL_SHADERS = (0x8935b8920f6bbf04, 0x251ea71f64f85f7a)
PASSES = ('shadow', 'prepass', 'vsm', 'shadow_tight')
DEPTH = [string_to_guid(f'material/code_private/depth_{n}_wldc.rpak') for n in PASSES]
PREPASS_TWO_SIDED = string_to_guid('material/code_private/depth_prepass_twosided_wldc.rpak')
# Models use a shader set of common.rpak as it is: same textures, opaque and colour pass.
MODEL_SHADERS = 0x95d81cd67987a4d4
MODEL_DEPTH = [string_to_guid(f'material/code_private/depth_{n}_rgdp.rpak') for n in PASSES]
MODEL_DEPTH_TWO_SIDED = string_to_guid('material/code_private/depth_prepass_twosided_rgdp.rpak')
# The same pixel shader for models with bones.
SKINNED_SHADERS = 0x002b984fea157c71
SKINNED_DEPTH = [string_to_guid(f'material/code_private/depth_{n}_sknp.rpak') for n in PASSES]
# Other sets of common.rpak for models: (main pass, colour pass, textures).
FOUR = ('albedo', 'normal', 'gloss', 'spec')
MODEL_SETS = {'opaque': (MODEL_SHADERS, MODEL_SHADERS, (*FOUR, 'ao', 'cavity')),
              'emissive': (0x7c885d4cdc124ded, 0x7c885d4cdc124ded, (*FOUR, 'emissive', 'ao', 'cavity')),
              'masked': (0xda04f2829b6d11e4, 0xd549b17b018094e0, FOUR),
              'translucent': (0x86d74cff9b505e48, 0, FOUR)}
MODEL_MASKED_DEPTH = {'shadow': (0x770306c45119d76e, 0x26, 2), 'prepass': (0x770306c45119d76e, 0x06, 15),
                      'vsm': (0x9c6eb498a8dc66af, 0x22, 3), 'shadow_tight': (0x770306c45119d76e, 0x46, 2)}
# common.rpak's depth shader sets that test the albedo alpha, and the raster state of each pass.
MASKED_DEPTH = {'shadow': (0x7b69f3d87cf71a2b, 0x26, 2), 'prepass': (0x7b69f3d87cf71a2b, 0x06, 15),
                'vsm': (0xacd208381ad0d7aa, 0x22, 3), 'shadow_tight': (0x7b69f3d87cf71a2b, 0x46, 2)}
KINDS = ('opaque', 'masked', 'translucent', 'unlit')
# Material flags: alpha tested, two sided, translucent.
MASKED, TWO_SIDED, TRANSLUCENT = 0x10, 0x80, 0x02
NO_CULL = 0x04  # raster bit that culls back faces
# Render target blending: every channel written; or colour over what is behind it.
OPAQUE_BLEND = (0xf0000000,) * 8
TRANSLUCENT_BLEND = (0xf0138286, 0xf0138286, 0xf0008286, 0xf0000000, 0xf0138286, 0, 0x80500002, 0xf0138286)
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
SRGB = {'albedo', 'spec', 'emissive'}
TEXTURE_TYPES = {'albedo': 4, 'emissive': 4, 'normal': 12, 'gloss': 17, 'spec': 13, 'ao': 25, 'cavity': 26}
LAYER_SLOTS = ('albedo', 'normal', 'gloss', 'spec')
SECOND_LAYER = {s + '2': SLOTS[s] for s in LAYER_SLOTS}
STREAM_MIN, STREAM_PAGE, STREAM_MIPS = 16384, 4096, 7  # mips of at least this size are streamed
HEAD, CPU, STREAM = 0, 1, 2  # slabs: records, what the CPU keeps, what is uploaded to the GPU
SLABS = ((0, 16), (1, 64), (3, 16))


class Pak:
    """An uncompressed RPak v8 under construction."""

    def __init__(self, slabs=SLABS):
        self.slabs = slabs
        self.pages, self.pointers, self.assets, self.index = [], [], [], {}
        self.star, self.streams = '', []  # game path of the starpak and what is in it

    def page(self, slab, data, align=16):
        self.pages.append((slab, align, bytes(data)))
        return len(self.pages) - 1

    def asset(self, kind, version, guid, header, cpu=None, pointers=(), uses=(), stream=MASK):
        """pointers: [(page, offset) that hold a page pointer]; uses: [(page, offset) that hold a GUID]."""
        if guid in self.index:
            raise FormatError(f'asset {guid:#x} is defined twice')
        self.pointers += pointers
        self.index[guid] = len(self.assets)
        self.assets.append((kind, version, guid, header, cpu, list(uses), len(self.pages), stream))

    def stream(self, data):
        """Offset in the starpak that data will have."""
        at = STREAM_PAGE + sum(len(item) + -len(item) % STREAM_PAGE for item in self.streams)
        self.streams.append(bytes(data))
        return at

    def guid_at(self, place):
        return struct.unpack_from('<Q', self.pages[place[0]][2], place[1])[0]

    def build(self, stamp=0):
        users = [[] for _ in self.assets]
        for i, asset in enumerate(self.assets):
            for guid in dict.fromkeys(self.guid_at(u) for u in asset[5]):
                if guid in self.index:
                    users[self.index[guid]].append(i)
        rows, uses, dependents = [], [], []
        for (kind, version, guid, header, cpu, used, end, stream), mine in zip(self.assets, users):
            local = sum(self.guid_at(u) in self.index for u in used)
            size = len(self.pages[header][2])
            rows.append(struct.pack('<2Q4I2Q2H6I4s', guid, 0, header, 0, *((cpu, 0) if cpu is not None else (0xffffffff, 0)), stream, MASK,
                                    end, local + 1, len(dependents), len(uses), len(mine), len(used), size, version, kind))
            dependents += mine
            uses += sorted(used)

        def total(slab):
            size = 0
            for s, align, data in self.pages:
                if s == slab:
                    size += -size % align + len(data)
            return size
        streams = self.star.replace('/', '\\').encode('ascii') + b'\0' if self.star else b''
        streams += bytes(-len(streams) % 8)
        body = streams + b''.join(struct.pack('<2IQ', kind, align, total(i)) for i, (kind, align) in enumerate(self.slabs))
        body += b''.join(struct.pack('<3I', slab, align, len(data)) for slab, align, data in self.pages)
        body += b''.join(struct.pack('<2I', *p) for p in sorted(self.pointers)) + b''.join(rows)
        body += b''.join(struct.pack('<2I', *u) for u in uses) + struct.pack(f'<{len(dependents)}I', *dependents)
        body += b''.join(data for _, _, data in self.pages)
        head = bytearray(128)
        struct.pack_into('<4sHHQ', head, 0, b'RPak', 8, 0, stamp)
        struct.pack_into('<Q', head, 24, 128 + len(body))
        struct.pack_into('<Q', head, 48, 128 + len(body))
        struct.pack_into('<6H4I', head, 72, len(streams), 0, len(self.slabs), len(self.pages), 0, 0, len(self.pointers), len(rows), len(uses), len(dependents))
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


def average(mips):
    """Mean red and green of a BC5 texture, 0-255, from the first texel of its smallest mip."""
    out = []
    for at in (0, 8):
        a, b, index = mips[-1][at], mips[-1][at + 1], mips[-1][at + 2] & 7
        steps = 7 if a > b else 5
        out.append((a, b)[index] if index < 2 else ((steps + 1 - index) * a + (index - 1) * b) / steps if index <= steps else 255 * (index - 6))
    return out


def check_normal(data, path):
    """Say so when a normal map went through an sRGB to linear conversion: its flat 128 is then 55."""
    kind, _, _, mips = read_dds(data, False)
    if kind == 8 and max(average(mips)) < 90:
        print(f'warning: {path} is not a usable normal map: its average is {average(mips)[0]:.0f} {average(mips)[1]:.0f} instead of 128 128. '
              'Surfaces would reflect the wrong way. Convert it with texconv --ignore-srgb', file=sys.stderr)


def streamed_mips(mips):
    """How many of the largest mips are streamed, as retail does: all big ones that fill whole pages."""
    count = 0
    while count < min(len(mips) - 1, STREAM_MIPS) and len(mips[count]) >= STREAM_MIN and len(mips[count]) % STREAM_PAGE == 0:
        count += 1
    return count


def add_texture(pak, guid, data, srgb, slot='albedo'):
    kind, width, height, mips = read_dds(data, srgb)
    count = streamed_mips(mips) if pak.star else 0
    top, mips = mips[:count], mips[count:]
    body = b''.join(m + bytes(-len(m) % 16) for m in reversed(mips))
    # Streamed mips are stored largest first, the others smallest first. Uncompressed ones still
    # give their size in pages; the bytes from 48 rank them.
    pages = [len(m) // STREAM_PAGE - 1 for m in top] + [0] * (7 - count)
    header = struct.pack('<8x3HH4BI6BH7H2x8B', kind, width, height, 0, 1, 0, 0, 0, sum(map(len, top)) or len(body), len(mips), count, 0, bool(count), 0,
                         TEXTURE_TYPES[slot], 0, *pages, *([0x30] * count + [0] * (8 - count)))
    at = pak.stream(b''.join(top)) if count else MASK
    pak.asset(b'txtr', 10, guid, pak.page(HEAD, header), pak.page(STREAM, body), stream=at)
    return width, height


def uber_constants(opacity=1, alpha_test=0, tint=(1, 1, 1), emissive=(0, 0, 0)):
    """CBufUberStatic: neutral values, as in the game's plain world materials."""
    data = bytearray(592)
    for i in range(5):
        struct.pack_into('<6f', data, 24 * i, 1, 0, 0, 1, 0, 0)  # texture transforms
    for at, *values in ((120, 1, 1, 1, 1, 1 / 6), (144, opacity), (164, 1), (180, 10000), (188, alpha_test), (192, 1.778), (204, 1), (212, .9, 10), (320, 1),
                        (340, .5, 1, 1), (356, *tint, 1), (372, *emissive), (388, .037972, .037972, .037972, 1), (448, 1), (456, 1),
                        (528, 1, 1, 1, 1, 1, 1, 10)):
        struct.pack_into(f'<{len(values)}f', data, at, *values)
    struct.pack_into('<7I', data, 564, *[0xffffffff] * 5, 1, 0x3e)
    return bytes(data)


def add_vertex_shader(pak, guid, code, layers=False):
    code_page = pak.page(CPU, code)
    inputs = INPUT_LAYOUT.replace(b'\x08\0TEXCOORD', b'\x05\0COLOR\x08\0TEXCOORD') if layers else INPUT_LAYOUT
    layout = pak.page(CPU, inputs)
    table = pak.page(CPU, struct.pack('<6I', code_page, 0, len(code), len(inputs), layout, 0))
    reserved = pak.page(CPU, bytes(24))
    flags = pak.page(CPU, struct.pack('<2Q', VERTEX_FLAGS | (0x10 if layers else 0), INTERPOLANTS))
    last = pak.page(CPU, bytes(4))
    header = pak.page(HEAD, struct.pack('<8x8B2I2I2I2I', 1, 0xff, 0, 0, 0, 0, 0, 0, reserved, 0, flags, 0, 0, 0, last, 0))
    pak.asset(b'shdr', 21, guid, header, table, [(table, 0), (table, 16), (header, 16), (header, 24), (header, 40)])


def add_pixel_shader(pak, guid, code, opaque):
    code_page = pak.page(CPU, code)
    table = pak.page(CPU, struct.pack('<4I', code_page, 0, len(code), 0))
    reserved = pak.page(CPU, bytes(64))
    flags = pak.page(CPU, struct.pack('<2Q', INTERPOLANTS, 0))
    last = pak.page(CPU, bytes(4))
    header = pak.page(HEAD, struct.pack('<8x8B2I2I2I2I', 0, 0xff, opaque, 0, 0, 0, 0, 0, reserved, 0, flags, 0, 1, 0, last, 0))
    pak.asset(b'shdr', 21, guid, header, table, [(table, 0), (header, 16), (header, 24), (header, 40)])


def add_shader_set(pak, guid, vertex, pixel, count=len(SLOTS)):
    header = pak.page(HEAD, struct.pack('<16x3H42x2Q', count, count, 3, vertex, pixel))
    pak.asset(b'shds', 15, guid, header, uses=[(header, 64), (header, 72)])


def add_snapshot(pak, guid, shaders, depth_state, raster=6, blend=OPAQUE_BLEND, stage=0):
    header = pak.page(HEAD, struct.pack('<8I2H2HI4xQ8x', *blend, blend is TRANSLUCENT_BLEND, 0, depth_state, raster, stage, shaders))
    pak.asset(b'msnp', 1, guid, header, uses=[(header, 48)])


def add_material(pak, guid, name, surface, textures, size, shaders, snapshot, colour_pass=0, flags=0, depth=DEPTH, constants=None, depth_only=False, model=False):
    """model: False for the map, True for props, 'animated' for models with bones."""
    strings = name.encode('ascii') + b'\0' + surface.encode('ascii') + b'\0'
    at = len(strings) + -len(strings) % 8
    count = len(textures)
    data = strings + bytes(at - len(strings)) + struct.pack(f'<{count}Q', *textures) + bytes(8 * count)
    page = pak.page(CPU, data, 64)
    uber = constants or uber_constants()
    cpu = len(pak.pages)
    pak.page(STREAM, struct.pack('<4I', cpu, 16, len(uber), 1 if depth_only else 3) + uber, 8)
    header = struct.pack('<Q2Q2I2IQ4QQQ2I2I', 0, snapshot, guid, page, 0, page, len(name) + 1, 0, *depth, colour_pass, shaders,
                         page, at, page, at + 8 * count)
    if depth_only:
        header += struct.pack('<4HIIII2I', 0, *size, 0, 0x0000001d, 0, 0xac1a5d6f, 0x10200000 | flags, 0, 0x0000ff00)
    else:
        header += struct.pack('<4HIIII2I', 0, *size, 0, 0x001d0300, 0, 0x1f5a92bd, (0x56000020 if model else 0x72000000) | flags, 0x00100000, 0x00100100 if model else 0x00000100)
    header += bytes(156 - len(header)) + struct.pack('<HBBIf', 0, 4 if model == 'animated' else 1 if model else 7, 0, 0, 1.0)
    h = pak.page(HEAD, header + bytes(200 - len(header)))
    pointers = [(h, 24), (h, 32), (h, 96), (h, 104), (cpu, 0)]
    uses = [(page, at + 8 * i) for i in range(count)] + [(h, 8)] + [(h, 48 + 8 * i) for i in range(4) if depth[i]] + ([(h, 80)] if colour_pass else []) + [(h, 88)]
    pak.asset(b'matl', 23, guid, h, cpu, pointers, uses)


def glow_layers(manifest):
    """{material: layer} of the map's materials whose glow remap must draw over them."""
    return {name: f'{name}_glow' for name, entry in manifest.items() if isinstance(entry, dict) and 'emissive' in entry and not entry.get('model')}


def check_manifest(manifest, model_kinds=('opaque', 'masked', 'translucent')):
    for name, entry in manifest.items():
        if not isinstance(entry, dict) or name != name.lower() or not name.isascii() or '\\' in name or not name:
            raise FormatError(f'bad material entry {name!r}')
        if set(entry) & {*SECOND_LAYER, 'mask', 'mask_scale'}:
            if ('albedo2' not in entry or entry.get('model') or entry.get('kind', 'opaque') != 'opaque'
                    or set(entry) & {'ao', 'cavity', 'emissive'}):
                raise FormatError(f'{name}: two layers need albedo2 and an opaque world material without ao, cavity or emissive')
            scale = entry.get('mask_scale', 1)
            if type(scale) not in (int, float) or not 1 <= scale <= 3.4e38:
                raise FormatError(f'{name}: mask_scale must be a finite float of at least 1')
        unknown = set(entry) - set(SLOTS) - set(SECOND_LAYER) - {'mask', 'mask_scale', 'surface', 'model', 'kind', 'two_sided',
                                                                 'alpha_test', 'opacity', 'intensity', 'emissive', 'emissive_intensity', 'shadows'}
        if unknown or 'albedo' not in entry:
            raise FormatError(f'{name}: albedo is missing or {sorted(unknown)} is unknown')
        kind = entry.get('kind', 'opaque')
        if kind not in KINDS:
            raise FormatError(f'{name}: kind must be one of {", ".join(KINDS)}')
        if entry.get('model') and kind not in model_kinds:
            raise FormatError(f'{name}: model materials can only be {", ".join(model_kinds)}')
        if entry.get('model') not in (None, False, True, 'animated') or entry.get('model') == 'animated' and (
                kind != 'opaque' or 'emissive' in entry or entry.get('two_sided')):
            raise FormatError(f'{name}: "model" is true, or "animated" for models with bones; those are only opaque and one-sided')
        if 'emissive' in entry and kind != 'opaque' or 'emissive_intensity' in entry and 'emissive' not in entry:
            raise FormatError(f'{name}: only opaque materials can have an emissive texture, and emissive_intensity needs one')
        if 'shadows' in entry and (not isinstance(entry['shadows'], bool) or entry.get('model') or kind not in ('opaque', 'unlit')):
            raise FormatError(f'{name}: shadows is true or false, and only for opaque and unlit map materials')
        for key, owner in (('alpha_test', 'masked'), ('opacity', 'translucent'), ('intensity', 'unlit')):
            if key in entry and kind != owner:
                raise FormatError(f'{name}: {key} is only for {owner} materials')


def build_pak(manifest, root, namespace, models=None, star='', minimap=None, *, stream_assets=()):
    """(pak, starpak) of manifest: {material: {slot: DDS path}}; namespace makes our shader GUIDs unique.

    models: {name: (RMDL, VG) or (RMDL, VG, rig)}. star is the game path of the starpak; without it nothing is streamed."""
    check_manifest(manifest)
    own = lambda what: string_to_guid(f'{namespace}/{what}.rpak')  # noqa: E731
    pak, textures = Pak(), {}
    pak.star = star
    vertex = own('shader/world_vs')
    add_vertex_shader(pak, vertex, (SHADERS / 'world_vs.dxil').read_bytes())

    def pipeline(label, pixel, depth_state, raster=6, blend=OPAQUE_BLEND, vs=vertex, count=len(SLOTS)):
        """(shader set, snapshot) of our vertex shader and a pixel shader: a GUID or a file in flowstate/."""
        if isinstance(pixel, str):
            guid = own(f'shader/{pixel}')
            if guid not in pak.index:
                add_pixel_shader(pak, guid, (SHADERS / f'{pixel}.dxil').read_bytes(), blend is OPAQUE_BLEND)
            pixel = guid
        shaders = own(f'shaderset/{label}')
        if shaders not in pak.index:
            add_shader_set(pak, shaders, vs, pixel, count)
        snapshot = own(f'material_snapshot/{label}_{depth_state:x}_{raster:x}')
        if snapshot not in pak.index:
            add_snapshot(pak, snapshot, shaders, depth_state, raster, blend)
        return shaders, snapshot

    def masked_depth(name, surface, texture, size, constants, flags, model=False):
        """The depth materials of a masked material: the same cut-out in the prepass and in shadows."""
        guids = []
        for label in PASSES:
            shaders, raster, stage = (MODEL_MASKED_DEPTH if model else MASKED_DEPTH)[label]
            raster &= ~NO_CULL if flags & TWO_SIDED else ~0
            snapshot = own(f'material_snapshot/{"model_" if model else ""}depth_{label}_{raster:x}')
            if snapshot not in pak.index:
                add_snapshot(pak, snapshot, shaders, 0x17, raster, OPAQUE_BLEND if label == 'vsm' else (0,) * 8, stage)
            path = f'depth/{name}_{label}'
            guid = string_to_guid(f'material/{path}_{"rgdp" if model else "wldc"}.rpak')
            add_material(pak, guid, path, surface, [texture], size, shaders, snapshot, 0, flags | (TWO_SIDED if label == 'vsm' else 0),
                         (0,) * 4, constants, True, model)
            guids.append(guid)
        return guids
    for name, entry in sorted(manifest.items()):
        guids, size = {}, None
        for slot, default in {**SLOTS, 'emissive': None, **SECOND_LAYER, 'mask': SLOTS['ao']}.items():
            if slot not in entry:
                guids[slot] = default
                continue
            path = (root / entry[slot]).resolve()
            usage = 'ao' if slot == 'mask' else slot.removesuffix('2')
            key = (path, usage)
            if key not in textures:
                guid = own(f'texture/{len(textures)}')
                data = path.read_bytes()
                if usage == 'normal':
                    check_normal(data, path)
                textures[key] = guid, add_texture(pak, guid, data, usage in SRGB, usage)
            guids[slot] = textures[key][0]
            size = size or textures[key][1]
        emissive, layer = guids['emissive'], list(guids.values())[:len(SLOTS)]
        surface = entry.get('surface', 'default')
        kind = entry.get('kind', 'opaque')
        tint = entry.get('intensity', 1)
        tint = tint if isinstance(tint, list) else [tint] * 3
        glow = entry.get('emissive_intensity', 1)
        glow = glow if isinstance(glow, list) else [glow] * 3
        constants = uber_constants(entry.get('opacity', 1), entry.get('alpha_test', 0.5) if kind == 'masked' else 0, tint, glow if emissive else (0, 0, 0))
        flags = (TWO_SIDED if entry.get('two_sided') else 0) | {'masked': MASKED, 'translucent': TRANSLUCENT}.get(kind, 0)
        raster = 2 if flags & TWO_SIDED else 6
        if entry.get('model'):
            label = 'emissive' if emissive else kind
            main, colpass, slots = MODEL_SETS[label]
            depth = [*MODEL_DEPTH[:1], MODEL_DEPTH_TWO_SIDED if flags else MODEL_DEPTH[1], *MODEL_DEPTH[2:]]
            if kind == 'masked':
                depth = masked_depth(name, surface, guids['albedo'], size, constants, flags, True)
            passes, blend = ((colpass, '_colpass', 0x05), (main, '', 0x17)), OPAQUE_BLEND
            if kind == 'translucent':
                depth, passes, blend = (0,) * 4, ((main, '', 0x07),), TRANSLUCENT_BLEND
            family = 'rgdp'
            if entry['model'] == 'animated':
                label, family, depth = 'animated', 'sknp', SKINNED_DEPTH
                passes = [(SKINNED_SHADERS, *rest) for _, *rest in passes]
            colour = 0
            for shaders, suffix, depth_state in passes:
                snapshot = own(f'material_snapshot/model_{label}_{depth_state:x}_{raster:x}')
                if snapshot not in pak.index:
                    add_snapshot(pak, snapshot, shaders, depth_state, raster, blend)
                guid = string_to_guid(f'material/{name}{suffix}_{family}.rpak')
                add_material(pak, guid, name + suffix, surface, [guids[s] for s in slots], size, shaders, snapshot, colour,
                             flags & ~MASKED if suffix else flags, depth, constants, model=entry['model'])
                colour = guid
            continue
        if emissive:
            add_material(pak, string_to_guid(f'material/{name}_glow_wldc.rpak'), f'{name}_glow', surface, [emissive, *layer[1:]], size,
                         *pipeline('glow', 'world_glow_ps', 0x07, raster, TRANSLUCENT_BLEND), 0, TRANSLUCENT | flags, (0,) * 4, uber_constants(tint=glow))
        guid = string_to_guid(f'material/{name}_wldc.rpak')
        if kind == 'translucent':
            add_material(pak, guid, name, surface, layer, size, *pipeline('glass', 'world_glass_ps', 0x07, raster, TRANSLUCENT_BLEND),
                         0, flags, (0,) * 4, constants)
            continue
        depth = list(DEPTH)
        if kind == 'masked':
            depth = masked_depth(name, surface, guids['albedo'], size, constants, flags)
        elif flags & TWO_SIDED:
            depth[1] = PREPASS_TWO_SIDED
        if not entry.get('shadows', True):
            depth = [0, depth[1], 0, 0]
        labels = ('unlit', 'unlit') if kind == 'unlit' else ('world', 'world_colpass')
        pixels = ('world_unlit_ps',) * 2 if kind == 'unlit' else PIXEL_SHADERS
        vs = vertex
        if 'albedo2' in entry:
            vs = own('shader/world_layers_vs')
            if vs not in pak.index:
                add_vertex_shader(pak, vs, (SHADERS / 'world_layers_vs.dxil').read_bytes(), layers=True)
            labels, pixels = ('layers',) * 2, ('world_layers_ps',) * 2
            layer = [guids[s] for s in (*LAYER_SLOTS, *SECOND_LAYER, 'mask')]
            constants = bytearray(constants)
            struct.pack_into('<f4xf', constants, 140, entry.get('mask_scale', 1), 'mask' in entry)
        colour = string_to_guid(f'material/{name}_colpass_wldc.rpak')
        add_material(pak, colour, f'{name}_colpass', surface, layer, size, *pipeline(labels[1], pixels[1], 0x05, raster, vs=vs, count=len(layer)), 0,
                     flags & ~MASKED, depth, constants)
        add_material(pak, guid, name, surface, layer, size, *pipeline(labels[0], pixels[0], 0x17, raster, vs=vs, count=len(layer)), colour, flags, depth, constants)
    if models:
        import flowstate_props
        if not star:
            raise FormatError('models need a starpak')
        for name, files in sorted(models.items()):
            flowstate_props.add_model(pak, name, *files)
    if minimap is not None:
        from flowstate_loadscreen import add_image
        pak.slabs += ((64, 16), (67, 16))
        add_image(pak, minimap, f'overviews/{namespace}', (3, 4))
    if not pak.streams:
        pak.star = ''
    for kind, version, guid, header, payload in stream_assets:
        if not star:
            raise FormatError('streamed assets need a starpak path')
        pak.asset(kind, version, guid, pak.page(HEAD, header), stream=pak.stream(payload))
    if not pak.streams:
        pak.star = ''
    return pak.build(), starpak(pak.streams)[0] if pak.streams else b''


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--namespace', default='mrvn', help='unique to the map; part of the GUIDs of its textures')
    p.add_argument('--starpak', default='', help='game path of the starpak, paks/Win64/<level>.starpak; it is written beside the output. Without it every mip stays in memory')
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args(argv)
    data, stream = build_pak(json.loads(args.manifest.read_text(encoding='utf-8')), args.manifest.parent, args.namespace, star=args.starpak)
    args.output.write_bytes(data)
    if stream:
        (args.output.parent / Path(args.starpak).name).write_bytes(stream)
    print(f'{args.output}: {len(data)} bytes')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
