#!/usr/bin/env python3
"""Package a compiled Apex Season 3 BSP (v47) as an R5Flowstate map mod.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

The server half is the v47 BSP in a VPK. The client half is a v52 BSP whose header, lumps
and entity files are `wrap` assets of two uncompressed RPaks (docs/respawn/RESPAWN_FLOWSTATE.md).
The compiler's cubemaps become `cube` assets streamed from a starpak.
The map's materials come from --materials (flowstate_materials.py) or --map-rpak, an RPak v8
built for the Season 30 client; its name inside the mod becomes <map>.rpak. A navmesh folder beside the BSP is packaged too.

  remap -game apexlegends -bsp box.map
  python tools/respawn/build_flowstate_map.py --bsp box.bsp --mod-id Author.MyMap --name box \\
      --materials materials.json --output NEW_DIRECTORY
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

from inspect_bsp import FormatError
from game_lump import parse_directory
from pack_vpk import pack_files

PARTITIONS = ('env', 'fx', 'script', 'snd', 'spawn')
LUMPS = 128
PROBES, RTL, PAKFILE, MAP_REVISION = 0x65, 0x69, 0x28, 30
TREES = (0x63, 0x77)  # shadow and visibility trees
CUBEMAPS, CUBEMAP_SCALES, CUBE_FACE, CUBE_MIPS = 0x2a, 0x2b, 256, 9
PROBE_V47, PROBE_V52 = 48, 44
PROBE_REFERENCES, WORLD_LIGHTS = 0x68, 0x36
SURFACE_NAMES = 0x0f
# The client frees these once the level has started (as in Flowstate's own maps).
TEMPORARY = {0x00, 0x02, 0x04, 0x0e, 0x18, 0x19, 0x1a, 0x1b, 0x23, 0x2a, 0x2b, 0x36, 0x53, 0x55, 0x66, 0x7a, 0x7b, 0x7d}
# The lumps of Flowstate's own server BSPs; the rest is for drawing.
SERVER = {*range(0x04), *range(0x0e, 0x14), 0x18, 0x23, 0x25, 0x27, 0x36, 0x50, 0x52, 0x55, 0x6a, 0x6b, 0x77, 0x78, 0x79, 0x7b}
MASK = (1 << 64) - 1
PAGE = 0x10000


def string_to_guid(text):
    """GUID of an asset path; '/' and '\\\\' are the same and case does not matter."""
    data, value, at = text.encode('ascii') + b'\0', 0, 0
    while True:
        piece = data[at:at + 4]
        end = piece.find(b'\0')
        piece = piece if end < 0 else piece[:end]
        word = int.from_bytes(piece.replace(b'\\', b'/'), 'little') & 0xDFDFDFDF
        mixed = ((0xFB8C4D96501 * word & MASK) >> 24) + 0x633D5F1 * value & MASK
        if end >= 0:
            return mixed - 0xAE502812AA7333 * (at + end) & MASK
        value = mixed >> 61 ^ mixed
        at += 4


def starpak(items):
    """(file bytes, [offset]) of streamed items, each padded to 4096 bytes."""
    data, rows = bytearray(struct.pack('<4sI', b'SRPk', 1) + b'\xcb' * 4088), []
    for item in items:
        rows.append((len(data), len(item) + -len(item) % 4096))
        data += item + bytes(-len(item) % 4096)
    return bytes(data) + b''.join(struct.pack('<2Q', *r) for r in rows) + struct.pack('<Q', len(rows)), [r[0] for r in rows]


def oodle_stored(data):
    """data as uncompressed Oodle blocks (256 KB, the first one restarts the decoder)."""
    return b''.join(bytes((0xcc if at == 0 else 0x4c, 6)) + data[at:at + 0x40000] for at in range(0, len(data), 0x40000))


def mean_luminance(blocks):
    """Mean luminance of one-texel mips: BC6H blocks of remap's mode 11 (10-bit endpoints)."""
    total = 0.0
    for at in range(0, len(blocks), 16):
        word = int.from_bytes(blocks[at:at + 16], 'little')
        if word & 31 != 3:
            raise FormatError('unexpected BC6H mode')
        for shift, weight in ((5, .2126), (15, .7152), (25, .0722)):
            x = word >> shift & 1023
            x = 0 if x == 0 else 0xffff if x == 1023 else (x << 16) + 0x8000 >> 10
            total += weight * struct.unpack('<e', struct.pack('<H', x * 31 >> 6))[0]
    return total / (len(blocks) // 16)


def cubemaps(pakfile):
    """[(BC6H bytes: mips largest first, six faces each; mean luminance; CMA)] of remap's PAKFILE lump."""
    with zipfile.ZipFile(io.BytesIO(pakfile)) as archive:
        names = [n for n in archive.namelist() if n.endswith('/cubemaps.hdr.vtf')]
        if len(names) != 1:
            return []
        vtf = archive.read(names[0])
    width, height, _, frames = struct.unpack_from('<2HIH', vtf, 16)
    resources = {bytes(vtf[80 + 8 * i:83 + 8 * i]): 84 + 8 * i for i in range(struct.unpack_from('<I', vtf, 68)[0])}
    if not {b'0\0\0', b'CMA'} <= set(resources):
        raise FormatError('unexpected cubemap VTF')
    scales = resources[b'CMA']  # one value is in the resource itself
    scales = struct.unpack_from(f'<{frames}f', vtf, scales if frames == 1 else struct.unpack_from('<I', vtf, scales)[0] + 4)
    at, sizes = struct.unpack_from('<I', vtf, resources[b'0\0\0'])[0], [max(CUBE_FACE >> m, 4) ** 2 for m in range(CUBE_MIPS)]
    if (vtf[:4], width, height, vtf[56]) != (b'VTF\0', CUBE_FACE, CUBE_FACE, CUBE_MIPS) or at + 6 * frames * sum(sizes) != len(vtf):
        raise FormatError('unexpected cubemap VTF')
    mips = [[] for _ in range(frames)]
    for size in reversed(sizes):  # the VTF has the smallest mip first, then frames, then faces
        for frame in range(frames):
            mips[frame].insert(0, vtf[at:at + 6 * size])
            at += 6 * size
    return [(b''.join(m), mean_luminance(m[-1]), scale) for m, scale in zip(mips, scales)]


def cube_assets(level, cubes):
    """([(GUID, 40-byte header, starpak offset)], starpak bytes)."""
    stored = [oodle_stored(data) for data, _, _ in cubes]
    pak, offsets = starpak(stored)
    return [(string_to_guid(f'cubemap/maps/{level}/cubemap_{i}.rpak'),
             struct.pack('<16x2H4If', CUBE_FACE, CUBE_FACE, i, len(item) + -len(item) % 4096, len(data), 3, mean), at)
            for i, ((data, mean, _), item, at) in enumerate(zip(cubes, stored, offsets))], pak


def wrap_rpak(files, stamp=0, cubes=(), star='', *, r2_paths=False):
    """An uncompressed RPak v8 of `wrap` assets, and `cube` assets streamed from the starpak at path star.

    files: [(game path, bytes)]."""
    headers, pointers, assets = bytearray(), [], []
    pages = [[0, 8, None], [1, 64, bytearray()]]  # (slab, alignment, data); paths and small files share page 1
    for path, data in files:
        name = (('r2/' if r2_paths else '') + path).replace('/', '\\').encode('ascii') + b'\0'
        folder = name.find(b'\\') + 1
        # S31 keeps the full path for the GUID but indexes a shorter logical name.
        size = len(name[:-1].removesuffix(b'.client')) if r2_paths else len(name)
        filename = name.rfind(b'\\') + 1 if r2_paths else folder
        if not data or len(name) > 255:
            raise FormatError(f'cannot wrap {path}')
        shared = next((i for i in range(len(pages) - 1, 0, -1) if len(pages[i][2]) + len(name) < PAGE), None)
        if shared is None:
            pages.append([1, 64, bytearray()])
            shared = len(pages) - 1
        name_at = len(pages[shared][2])
        pages[shared][2] += name + bytes(-(name_at + len(name)) % 64)
        page = shared if len(pages[shared][2]) + len(data) <= PAGE else len(pages)
        if page == len(pages):
            pages.append([1, 64, bytearray()])
        at = len(pages[page][2])
        pages[page][2] += data + bytes(-(at + len(data)) % 64)
        guid, header = string_to_guid(path), len(headers)
        pointers += [(0, header), (0, header + 8)]
        headers += struct.pack('<4I3I6H', shared, name_at, page, at, guid & 0xffffffff, len(data), len(data), size, folder, filename, 4, 64, 255)
        assets.append(struct.pack('<2Q4I2Q2H5II4s', guid, 0, 0, header, page, at, MASK, MASK, max(page, shared) + 1, 1,
                                  0, 0, 0, 0, 40, 7, b'wrap'))
    for guid, header, at in cubes:
        assets.append(struct.pack('<2Q4I2Q2H5II4s', guid, 0, 0, len(headers), 0xffffffff, 0, at, MASK, 1, 1, 0, 0, 0, 0, 40, 2, b'cube'))
        headers += header
    streams = star.replace('/', '\\').encode('ascii') + b'\0' if cubes else b''
    streams += bytes(-len(streams) % 8)
    pages[0][2] = headers
    total = lambda slab: sum(len(p[2]) + -len(p[2]) % p[1] for p in pages if p[0] == slab)  # noqa: E731
    body = streams + b''.join(struct.pack('<IIQ', slab, align, total(slab)) for slab, align in ((0, 8), (1, 64)))
    body += b''.join(struct.pack('<3I', slab, align, len(data)) for slab, align, data in pages)
    body += b''.join(struct.pack('<2I', *p) for p in pointers) + b''.join(assets) + b''.join(bytes(p[2]) for p in pages)
    head = bytearray(128)
    struct.pack_into('<4sHHQ', head, 0, b'RPak', 8, 0, stamp)
    struct.pack_into('<Q', head, 24, 128 + len(body))
    struct.pack_into('<Q', head, 48, 128 + len(body))
    struct.pack_into('<6H4I', head, 72, len(streams), 0, 2, len(pages), 0, 0, len(pointers), len(assets), 0, 0)
    return bytes(head) + body


def read_bsp(path):
    """{lump: bytes} of a v47 BSP with its lumps inside, as remap writes it."""
    data = path.read_bytes()
    if len(data) < 16 + 16 * LUMPS or struct.unpack_from('<4sI', data) != (b'rBSP', 47):
        raise FormatError('not an Apex Season 3 (v47) BSP')
    lumps = {}
    for i in range(LUMPS):
        at, size, version, _ = struct.unpack_from('<4I', data, 16 + 16 * i)
        if at + size > len(data):
            raise FormatError(f'lump {i:#x} lies outside the BSP')
        if version:
            raise FormatError(f'lump {i:#x} has version {version}')
        if size:
            lumps[i] = data[at:at + size]
    return lumps


def server_bsp(path, lumps=None):
    """Keep the Season 3 server payloads and rebuild their aligned directory."""
    if lumps is None:
        lumps = read_bsp(path)
    with path.open('rb') as stream:
        out = bytearray(stream.read(16 + 16 * LUMPS))
    for i in range(LUMPS):
        payload = lumps.get(i, b'') if i in SERVER else b''
        if i == 0x23 and payload:
            old_base = struct.unpack_from('<I', out, 16 + 16 * i)[0]
            entries = parse_directory(payload, old_base)
            payload = bytearray(payload)
            for j, entry in enumerate(entries):
                if entry['name'] != 'sprp' or entry['version'] != 47 or entry['flags']:
                    raise FormatError('server BSP requires unencoded Apex v47 static props')
                if entry['offset']:
                    # GAME_LUMP's inner directory uses BSP-absolute offsets.
                    struct.pack_into('<I', payload, 12 + 16 * j,
                                     len(out) + entry['relative_offset'])
        size = len(payload)
        struct.pack_into('<2I', out, 16 + 16 * i, len(out) if size else 0, size)
        out += payload + bytes(-size % 4)
    return bytes(out)


def season30_probes(probes, references, world_lights):
    """Season 30 probe records (44 bytes) from Season 3's (48).

    Season 3 links static lights from its probes; retail Season 30 maps link realtime lights
    only and hold the static ones' direct light in the harmonics (average 1/4 of its strength,
    gradient 1/2). A linked static light moves there. The links' weights say the probe sees it.
    """
    lights = []  # by hardware index: the world lights without the sky ambients
    for at in range(0, len(world_lights) // 112 * 112, 112):
        x, y, z, r, g, b, nx, ny, nz = struct.unpack_from('<9f', world_lights, at)
        kind, = struct.unpack_from('<i', world_lights, at + 0x34)
        inner, outer, exponent, radius, constant, linear, quadratic, flags = struct.unpack_from('<7fi', world_lights, at + 0x3c)
        if kind != 5:
            lights.append((kind, (x, y, z), (r, g, b), (nx, ny, nz), inner, outer, exponent, radius, constant, linear, quadratic, flags))
    origins = {}
    for x, y, z, index, _, _ in struct.iter_unpack('<3fIhH', references[:len(references) // 20 * 20]):
        origins[index] = (x, y, z)
    out = bytearray()
    for n in range(len(probes) // PROBE_V47):
        record = probes[n * PROBE_V47:n * PROBE_V47 + PROBE_V52]
        weights, links = record[32:36], struct.unpack_from('<4H', record, 36)
        static = [k for k in range(4) if weights[k] and links[k] < len(lights) and lights[links[k]][0] in (1, 2)
                  and not lights[links[k]][11] & 8]
        if not static or n not in origins:
            out += record
            continue
        values = [v / 8192 for v in struct.unpack_from('<12h', record)]
        for k in static:
            kind, origin, colour, normal, inner, outer, exponent, radius, constant, linear, quadratic, flags = lights[links[k]]
            delta = [a - b for a, b in zip(origin, origins[n])]
            distance = math.sqrt(sum(v * v for v in delta))
            if distance < 1 or radius > 0 and distance >= radius:
                continue
            toward = [v / distance for v in delta]
            if flags & 0x20:  # remap's LocalLightFalloff
                window = max(0.0, 1 - (distance / radius) ** 4) ** 2 if radius > 0 else 1.0
                scale = window / (distance * distance + 1)
            else:
                scale = min(max(constant + linear * distance + quadratic * distance * distance, 0.0), 1.0)
            if kind == 2:
                cosine = -sum(a * b for a, b in zip(toward, normal))
                cone = 1.0 if cosine >= inner else max(0.0, (cosine - outer) / (inner - outer)) if inner > outer else 0.0
                scale *= cone ** exponent if exponent > 0 else cone
            scale *= weights[k] / 255
            for channel in range(3):
                for axis in range(3):
                    values[channel * 4 + axis] += colour[channel] * scale * toward[axis] / 2
                values[channel * 4 + 3] += colour[channel] * scale / 4
        kept = [k for k in range(4) if weights[k] and k not in static]
        out += struct.pack('<12h', *(min(max(round(v * 8192), -32768), 32767) for v in values)) + record[24:32]
        out += bytes([weights[k] for k in kept] + [0] * (4 - len(kept)))
        out += struct.pack('<4H', *([links[k] for k in kept] + [0xffff] * (4 - len(kept))))
    return bytes(out)


def client_lumps(lumps, irradiance_volume=False):
    """(v52 lump bytes, v52 header lengths) from v47 lumps."""
    out = {i: data for i, data in lumps.items() if i != PAKFILE}  # cubemaps are RPak assets in Season 30
    if PROBES in out:
        data = out[PROBES]
        if len(data) % PROBE_V47:
            raise FormatError('unexpected light probe size')
        out[PROBES] = season30_probes(data, lumps.get(PROBE_REFERENCES, b''), lumps.get(WORLD_LIGHTS, b''))
        if irradiance_volume and out.get(PROBE_REFERENCES):  # 27 MiB that the client skips by default
            from flowstate_irradiance import volume
            out.update(volume(out[PROBES], out[PROBE_REFERENCES]))
    for tree in TREES:
        # v47 indices are 22 bits under two flag bits; v52 reads 24 bits and has no flags.
        data = bytearray(out.get(tree, b''))
        if len(data) % 32:
            raise FormatError('unexpected tree node size')
        for at in range(12, len(data), 16):
            struct.pack_into('<I', data, at, struct.unpack_from('<I', data, at)[0] & 0x3fffffff)
        if data:
            out[tree] = bytes(data)
    if PAKFILE in lumps and CUBEMAPS in out:
        scales = [scale for _, _, scale in cubemaps(lumps[PAKFILE])]  # the VTF's CMA: reciprocal ambient
        if len(scales) == len(out[CUBEMAPS]) // 16:
            out[CUBEMAP_SCALES] = struct.pack(f'<{len(scales)}f', *scales)
    lengths = {i: len(data) for i, data in out.items()}
    if RTL in out:
        # The header counts 6.5 bytes per texel, the file holds the first 6.
        if len(out[RTL]) * 2 % 13:
            raise FormatError('unexpected realtime lightmap size')
        out[RTL] = out[RTL][:len(out[RTL]) * 12 // 13]
    return out, lengths


def client_header(lengths):
    at, table = 16 + 16 * LUMPS, b''
    for i in range(LUMPS):
        size = lengths.get(i, 0)
        table += struct.pack('<4I', at if size else 0, size, 0, 0)
        at += size + -size % 4
    return struct.pack('<4s2H2I', b'rBSP', 52, 1, MAP_REVISION, LUMPS - 1) + table


def client_paks(level, lumps, partitions, irradiance_volume=False):
    """(permanent, temporary) wrap file lists of the client BSP."""
    data, lengths = client_lumps(lumps, irradiance_volume)
    permanent, temporary = [(f'maps/{level}.bsp', client_header(lengths))], []
    for i in sorted(data):
        target = temporary if i in TEMPORARY else permanent
        target.append((f'maps/{level}.bsp.{i:04X}.bsp_lump.client', data[i]))
    temporary += [(f'maps/{level}_{part}.ent', text) for part, text in partitions.items()]
    return permanent, temporary


def validate_client_files(level, permanent, temporary, partitions):
    """Check the v52 virtual BSP against the files that will be wrapped."""
    base = f'maps/{level}.bsp'
    files = dict(permanent + temporary)
    if len(files) != len(permanent) + len(temporary):
        raise FormatError('duplicate client wrap path')
    header = files.get(base, b'')
    if len(header) != 16 + 16 * LUMPS or struct.unpack_from('<4s2H2I', header) != (
            b'rBSP', 52, 1, MAP_REVISION, LUMPS - 1):
        raise FormatError('invalid Flowstate client BSP header')
    expected = {base: False}
    at = len(header)
    for index in range(LUMPS):
        offset, size, version, flags = struct.unpack_from('<4I', header, 16 + index * 16)
        if offset != (at if size else 0) or version or flags:
            raise FormatError(f'invalid client lump {index:#x} layout')
        if not size:
            continue
        name = f'{base}.{index:04X}.bsp_lump.client'
        expected[name] = index in TEMPORARY
        length = size * 12 // 13 if index == RTL else size
        if len(files.get(name, b'')) != length:
            raise FormatError(f'wrong client payload length for {name}')
        at += size + -size % 4
    for part in partitions:
        expected[f'maps/{level}_{part}.ent'] = True
    if set(files) != set(expected) or any(not expected[path] for path, _ in temporary) or any(
            expected[path] for path, _ in permanent):
        raise FormatError('client wrap names or lifetime do not match the BSP')


def entity_partitions(bsp, lumps):
    """The .ent files that the partition lump names, beside the BSP."""
    names = lumps.get(0x18, b'').split(b'\0')[0].decode('ascii', 'replace').split()[1:]
    found = {}
    for part in names:
        if part not in PARTITIONS:
            raise FormatError(f'unknown entity partition {part}')
        path = bsp.with_name(f'{bsp.stem}_{part}.ent')
        if not path.is_file():
            raise FormatError(f'{path.name} is missing')
        found[part] = path.read_bytes()
    return found


def material_pak(manifest_path, level, lumps, own_models=(), minimap=None, *, stream_assets=()):
    """(map pak, starpak) from a flowstate_materials manifest that covers every material the map draws.

    own_models: folders with Season 3 models under mdl/, converted as those the manifest names."""
    import flowstate_materials
    from r5_dependencies import mesh_materials
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    models = manifest.pop('models', {})
    names = mesh_materials(*(lumps.get(i, b'') for i in (0x50, 0x52, 0x02, SURFACE_NAMES)))
    layers = flowstate_materials.glow_layers(manifest)
    missing = sorted(n for n in names if n not in manifest and n not in layers.values())
    if missing:  # the client crashes on a material it cannot find
        raise FormatError(f'{manifest_path.name} has no entry for {", ".join(missing)}')
    unlit = {i for i in range(len(lumps.get(0x50, b'')) // 28) if struct.unpack_from('<I', lumps[0x50], 28 * i + 24)[0] & 0x600 == 0x400}
    if unlit:  # nothing is drawn, and with nothing behind it old frames stay
        print(f'warning: {len(unlit)} meshes have UnlitGeneric vertices, which the Season 30 client does not draw with these materials: '
              'use "$shadertype LitBumpGeneric" in the shader, also for "kind": "unlit"', file=sys.stderr)
    dark = sorted(n for n in names if n in layers and layers[n] not in names)
    if dark:
        print(f'warning: {", ".join(dark)} will not glow: compile the map with remap -overlays (build_map.py does), one line '
              f'"material material_glow" for each', file=sys.stderr)
    import flowstate_props
    files = flowstate_props.read_files(models, manifest_path.parent)
    for folder in own_models:
        found = {path.relative_to(folder).as_posix(): path for path in sorted((folder / 'mdl').rglob('*.rmdl'))}
        if not found:
            raise FormatError(f'{folder} has no mdl/*.rmdl')
        files.update(flowstate_props.read_files(found, folder))
    return flowstate_materials.build_pak(manifest, manifest_path.parent, level, files, f'paks/Win64/{level}.starpak', minimap, stream_assets=stream_assets)


def build_mod(bsp, mod_id, name, output, map_rpak=None, starpaks=(), server_rpak=None, title=None, playlist='survival_dev', materials=None, loadscreen=None,
              own_models=(), minimap=False, version='1.0.0', description=None, dependencies=(), irradiance_volume=False):
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise FormatError('expected a numeric major.minor.patch version')
    if not re.fullmatch(r'[A-Za-z0-9]+\.[A-Za-z0-9]+', mod_id) or not re.fullmatch(r'[a-z0-9]+', name):
        raise FormatError('the mod id must be Author.Mod and the name lowercase letters and digits')
    slug = mod_id.lower().replace('.', '_')
    level, title = f'mp_{slug}__{name}', title or name
    description = description or title
    if any(c in title + description for c in '"\r\n'):
        raise FormatError('the title and description must each be one plain line')
    lumps = read_bsp(bsp)
    partitions = entity_partitions(bsp, lumps)
    picture = None
    if minimap:
        if not materials:
            raise FormatError('a Flowstate minimap needs a materials manifest')
        from build_minimap import flowstate_overview
        picture, overview = flowstate_overview(bsp, level, own_models)
    stream = b''
    if materials:
        map_rpak, stream = material_pak(materials, level, lumps, own_models, picture)
    elif own_models:
        raise FormatError('own models need a materials manifest that holds their materials')
    output.mkdir(parents=True, exist_ok=False)
    mod = output / mod_id.replace('.', '-')

    def put(relative, data):
        path = mod / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))

    if stream:
        put(f'paks/Win64/{level}.starpak', stream)
    permanent, temporary = client_paks(level, lumps, partitions, irradiance_volume)
    validate_client_files(level, permanent, temporary, partitions)
    if minimap:
        permanent.append((f'resource/overviews/{level}.txt', overview))
    cubes, stream = cube_assets(level, cubemaps(lumps[PAKFILE])) if PAKFILE in lumps else ([], b'')
    star = f'paks/Win64/{level}_client_perm.starpak'
    put(f'paks/Win64/{level}_client_perm.rpak', wrap_rpak(permanent, 0, cubes, star))
    if cubes:
        put(star, stream)
    put(f'paks/Win64/{level}_client_temp.rpak', wrap_rpak(temporary))
    put(f'paks/Win64/{level}.rpak', map_rpak if isinstance(map_rpak, bytes) else map_rpak.read_bytes() if map_rpak else wrap_rpak([]))
    put(f'paks/Win64_server/{level}.rpak', server_rpak.read_bytes() if server_rpak else wrap_rpak([]))
    if loadscreen:
        from PIL import Image
        import flowstate_loadscreen
        put(f'paks/Win64/{level}_loadscreen.rpak', flowstate_loadscreen.build_pak(Image.open(loadscreen), level))
    for path in starpaks:
        put(f'paks/Win64/{path.name}', path.read_bytes())
    members = {f'maps/{level}.bsp': server_bsp(bsp, lumps), **{f'maps/{level}_{part}.ent': text for part, text in partitions.items()}}
    pack_files(members, mod / 'vpk', f'server_{level}.bsp.pak000')
    for path in sorted((bsp.parent / 'navmesh').glob(f'{bsp.stem}_*.nm')):
        put(f'maps/navmesh/{level}{path.name[len(bsp.stem):]}', path.read_bytes())
    put('mod.vdf', f'''"mod"
{{
	"author"		"{mod_id.split('.')[0]}"
	"name"			"{title}"
	"id"			"{mod_id}"
	"description"	"{description}"
	"version"		"{version}"
	"realm"			"both"

	"Maps"
	{{
		"{level}"	"1"
	}}

	"LocalizationFiles"
	{{
		"resource/{slug}__english.txt"	"1"
	}}

	"LocalizationOverrides"
	{{
		"{level}"	"1"
	}}
}}
''')
    put(f'resource/{slug}__english.txt', f'"lang"\n{{\n\t"Language" "english"\n\t"Tokens"\n\t{{\n\t\t"{level}" "{title}"\n\t}}\n}}\n')
    put('manifest.json', json.dumps({'name': mod_id.split('.')[1], 'version_number': version, 'website_url': '',
                                     'description': description or title, 'dependencies': list(dependencies)}, indent=2))
    screen = '                force_level_loadscreen                  1\n' if loadscreen else ''
    put('playlists_r5_patch.txt', f'''playlists
{{
    Playlists
    {{
        {slug}
        {{
            inherit {playlist}
            vars
            {{
                for_mod                                 "{mod_id}"
                r5f_mode_title                          "{title}"
                name                                    "{title}"
                map_name                                "{title}"
                loot_drones_spawn_count                 0
                loot_drones_vault_key_count             0
                disable_minimap                         {int(not minimap)}
{screen}            }}
            gamemodes {{ survival {{ maps {{
                {level}       1
            }} }} }}
        }}
    }}
}}
''')
    files = sorted(p.relative_to(mod).as_posix() for p in mod.rglob('*') if p.is_file())
    return {'mod': str(mod), 'level': level, 'playlist': slug, 'cubemaps': len(cubes), 'minimap': bool(minimap),
            'client_lumps': sum(path.endswith('.bsp_lump.client') for path, _ in permanent + temporary),
            'files': files}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--bsp', type=Path, required=True)
    p.add_argument('--mod-id', required=True, help='Author.Mod')
    p.add_argument('--name', required=True, help='the map becomes mp_<author>_<mod>__<name>')
    p.add_argument('--output', type=Path, required=True, help='new directory for the mod folder')
    p.add_argument('--map-rpak', type=Path, help='RPak v8 with the map\'s Season 30 materials')
    p.add_argument('--starpak', type=Path, action='append', default=[], help='streaming file of --map-rpak (repeatable)')
    p.add_argument('--server-rpak', type=Path, help='RPak with the server models (default: an empty one)')
    p.add_argument('--materials', type=Path, help='flowstate_materials.py manifest; replaces --map-rpak')
    p.add_argument('--loadscreen', type=Path, help='1920x1080 image for the loading screen')
    p.add_argument('--title')
    p.add_argument('--minimap', action='store_true', help='draw and pack the minimap (needs --materials)')
    p.add_argument('--irradiance-volume', action='store_true',
                   help='add the volume of baked light for models (27 MiB); the client reads it only with mod_irradiance_volume_quality above 0')
    args = p.parse_args(argv)
    if args.materials and args.map_rpak:
        p.error('--materials replaces --map-rpak')
    print(json.dumps(build_mod(args.bsp, args.mod_id, args.name, args.output, args.map_rpak, args.starpak, args.server_rpak, args.title,
                               materials=args.materials, loadscreen=args.loadscreen, minimap=args.minimap,
                               irradiance_volume=args.irradiance_volume), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
