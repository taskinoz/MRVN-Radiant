#!/usr/bin/env python3
"""Write your own materials, textures and models for R5Reloaded (Apex Season 3) as an RPak v8.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

Takes the manifest of flowstate_materials.py, so one map can use the same file for both games:

  {"world/mymap/brick": {"albedo": "brick_col.dds", "normal": "brick_nml.dds",
                         "gloss": "brick_gls.dds", "spec": "brick_spc.dds", "surface": "concrete"},
   "world/mymap/fence": {"albedo": "fence_col.dds", "kind": "masked", "two_sided": true}}

Kinds: opaque, masked, translucent, unlit; "model": true for the material of a model. Season 3 also
takes "emissive": a texture added to the lighting of an opaque material, times "emissive_intensity"
(1, or three numbers).

Mips above 64 KiB go to a starpak when --starpak is given; the map then needs the .stbsp that remap
writes (docs/respawn/RESPAWN_TEXTURE_STREAMING.md). Without it every mip is resident.

--models is a folder with mdl/NAME.rmdl, .vg and .phy from r5studiomdl (--target s3).

The materials name shader sets of mp_rr_desertlands_64k_x_64k.rpak by GUID, so the level must load
that pak (stage_r5_map.py --own-pak adds it). Nothing from the game is in the output. RePak writes it.

  python tools/respawn/apex_materials.py --manifest materials.json --name mp_mrvn_x_materials \\
      --repak repak.exe --output NEW_FOLDER [--starpak] [--models FOLDER]
"""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess

from build_flowstate_map import string_to_guid
from flowstate_materials import SLOTS, SRGB, check_manifest, check_normal, read_dds, uber_constants
from flowstate_props import pack_vertices
from inspect_bsp import FormatError
from rpak_apex import ApexRPak

SLOT_INDEX = {'albedo': 0, 'normal': 1, 'gloss': 2, 'spec': 3, 'emissive': 4, 'ao': 5, 'cavity': 6}
# Shader sets by the slots past the first four that they read. 'wldc' draws the map, 'rgdp' models, 'sknp' models with bones.
OPAQUE = {'wldc': {(): 0x4b0f3b4cbd009096, ('emissive',): 0x3df3a4b5c11c9b2d, ('ao',): 0x94ab808cfb7edf5c, ('ao', 'cavity'): 0x5265ab7b421d61b1},
          'rgdp': {(): 0x36627716165fc7da, ('emissive',): 0x2a2db3a47af9b3d5, ('ao',): 0x75ab3c79b6cb8ee8, ('ao', 'cavity'): 0x5af500f3c9c15e2c,
                   ('ao', 'emissive'): 0x468a9cf884496adc},
          'sknp': {('ao', 'cavity'): 0x1d9fff314e152725}}
MASKED, GLASS, UNLIT, BLENDED = 0xfc2837c74bbf8e0f, 0x95d38fbf7c157c89, 0x4bb66e658c241d1b, 0x4528ef4273f39c0e
LAYER2 = {'mask': 16, 'albedo2': 22, 'normal2': 23, 'gloss2': 24, 'spec2': 25}  # and 0-3 for the first layer
CUT_DEPTH, CUT_VSM = 0x20fb93c83343ae5c, 0xdd56d96d16400c93
DEPTH_FIELDS = ('$depthShadowMaterial', '$depthPrepassMaterial', '$depthVSMMaterial', '$depthShadowTightMaterial')
PASSES = ('shadow', 'prepass', 'vsm', 'shadow_tight')
ALL, NONE = ['0xf0000000'] * 8, ['0x0'] * 8
BLEND = ['0xf0138286', '0xf0138286', '0xf0008286', '0xf0000000', '0xf0138286', '0x0', '0x80500002', '0x0']
CUT_OUT, TWO_SIDED, NO_CULL = 0x10, 0x80, 0x04
WHITE = struct.pack('<4s7I44x2I4s40x', b'DDS ', 124, 0x1007, 8, 8, 32, 0, 1, 32, 4, b'BC4U') + 4 * bytes((255, 255, 0, 0, 0, 0, 0, 0))
DXGI = {0: 71, 1: 72, 4: 77, 5: 78, 6: 80, 7: 81, 8: 83, 9: 84, 12: 98, 13: 99}


def dds(data, srgb):
    """The same mips with a DX10 header that says whether they are sRGB."""
    kind, width, height, mips = read_dds(data, srgb)
    head = struct.pack('<4s7I44x', b'DDS ', 124, 0xA1007, height, width, len(mips[0]), 0, len(mips))
    head += struct.pack('<2I4s5I', 32, 4, b'DX10', 0, 0, 0, 0, 0) + struct.pack('<5I', 0x401008, 0, 0, 0, 0)
    return head + struct.pack('<5I', DXGI[kind], 3, 0, 1, 0) + b''.join(mips), width, height, [len(m) for m in mips]


def constants(*args, emissive=(0, 0, 0), mask_scale=None):
    """Season 3's buffer is the Season 30 one up to offset 528 and then shorter."""
    data = bytearray(uber_constants(*args)[:528])
    struct.pack_into('<3f', data, 372, *emissive)
    if mask_scale is not None:  # what the retail two-layer materials of this shader set hold
        struct.pack_into('<f', data, 140, mask_scale)
        struct.pack_into('<3f', data, 388, *[0.038] * 3)
        struct.pack_into('<4f', data, 404, *[1.0] * 4)
        struct.pack_into('<3f', data, 432, *[0.038] * 3)
        struct.pack_into('<4f', data, 480, 1.0, struct.unpack_from('<f', data, 484)[0], 0.5, 1 / 6)
    return bytes(data) + struct.pack('<f3I', 10, 0x80000000, 0xffffffff, 0xffffffff)


def record(name, size, surface, shaders, textures, slots, flags, flags2=0x100000, depth_state=0x17, raster=6, blend=ALL, kind='wldc', depth=None, colpass='0x0', depth_only=False):
    spec = dict(name=name, width=size[0], height=size[1], depth=0, glueFlags=hex(flags), glueFlags2=hex(flags2),
                blendStates=blend, blendStateMask='0x5' if blend is BLEND else '0x4', depthStencilFlags=hex(depth_state), rasterizerFlags=hex(raster),
                uberBufferFlags=0, features='0xac1a5d6f' if depth_only else '0x1f5a92bd', samplers='0x1d' if depth_only else '0x1d0300',
                surfaceProp=surface, surfaceProp2='', shaderType=kind, shaderSet=hex(shaders), textureSlotCount=slots)
    spec['$textures'] = {str(k): v for k, v in textures.items()}
    spec.update(zip(DEPTH_FIELDS, depth or ('0x0',) * 4))
    spec['$colpassMaterial'] = colpass
    return spec


def code_depth(kind, two_sided, shadows=True):
    """The game's own depth materials for solid surfaces, by GUID: RePak would look for a named one in our files.
    Without shadows only the prepass is left."""
    return ['0x0' if n != 'prepass' and not shadows else hex(string_to_guid(f'material/code_private/depth_{"prepass_twosided" if two_sided and n == "prepass" else n}_{kind}.rpak')) for n in PASSES]


def materials(manifest):
    """{material: entry} -> [(asset path, record, constants, {slot: DDS key})]; textures are named by slot for now."""
    out = []
    for name, entry in manifest.items():
        layers = isinstance(entry, dict) and set(entry) & {*LAYER2, 'mask_scale'}
        if layers and (entry.get('model') or entry.get('kind', 'opaque') != 'opaque' or 'albedo2' not in entry
                       or set(entry) & {'ao', 'cavity', 'emissive'}):
            raise FormatError(f'{name}: a two-layer material needs "albedo2" and is an opaque map material without ao, cavity or emissive')
    check_manifest({n: {k: v for k, v in e.items() if k not in LAYER2 and k != 'mask_scale'} if isinstance(e, dict) else e
                    for n, e in manifest.items()}, model_kinds=('opaque',))
    for name, entry in sorted(manifest.items()):
        kind, model = entry.get('kind', 'opaque'), bool(entry.get('model'))
        kind_of = 'sknp' if entry.get('model') == 'animated' else 'rgdp' if model else 'wldc'
        surface = entry.get('surface', 'default')
        two = TWO_SIDED if entry.get('two_sided') else 0
        raster = 2 if two else 6
        base = 0x56000020 if model else 0x72000000
        tint, glow = (v if isinstance(v, list) else [v] * 3 for v in (entry.get('intensity', 1), entry.get('emissive_intensity', 1)))
        buffer = constants(entry.get('opacity', 1), entry.get('alpha_test', 0.5) if kind == 'masked' else 0, tint,
                           emissive=glow if 'emissive' in entry else (0, 0, 0),
                           mask_scale=entry.get('mask_scale', 1) if 'albedo2' in entry else None)
        path = lambda n: f'material/{n}_{kind_of}.rpak'  # noqa: B023,E731
        plain = {SLOT_INDEX[s]: s for s in ('albedo', 'normal', 'gloss', 'spec')}
        add = lambda n, *a, **k: out.append((path(n), entry, record(n, (0, 0), surface, *a, kind=kind_of, **k), buffer))  # noqa: B023,E731
        if kind == 'translucent':
            add(name, GLASS, plain, 4, base | 2 | two, depth_state=7, raster=raster, blend=BLEND)
            continue
        if kind == 'unlit':
            depth = code_depth(kind_of, two, entry.get('shadows', True))
            for suffix, state in (('_colpass', 5), ('', 0x17)):
                add(name + suffix, UNLIT, {0: 'albedo'}, 1, 0x10000000 | two, 0x100020, state, raster, depth=depth,
                    colpass='0x0' if suffix else path(name + '_colpass'))
            continue
        extra = tuple(s for s in ('ao', 'cavity', 'emissive') if s in entry or kind_of == 'sknp' and s != 'emissive')
        if kind == 'masked':
            extra = ()
            depth = []
            for label, rasters in zip(PASSES, (0x26, 6, 2, 0x46)):
                depth_name = f'depth/{name}_{label}'
                add(depth_name, CUT_VSM if label == 'vsm' else CUT_DEPTH, {0: 'albedo'}, 1, 0x10200000 | CUT_OUT | (TWO_SIDED if label == 'vsm' else two), 0,
                    raster=rasters & ~NO_CULL if two else rasters, blend=ALL if label == 'vsm' else NONE, depth_only=True)
                depth.append(path(depth_name))
        else:
            depth = code_depth(kind_of, two, entry.get('shadows', True))
        while extra not in OPAQUE[kind_of]:  # no shader set reads them all: lamps matter most, cavity least
            extra = tuple(s for s in extra if s != ('cavity' if 'cavity' in extra else 'ao'))
        sets = OPAQUE[kind_of][extra]
        slots = {**plain, **{SLOT_INDEX[s]: s for s in extra}}
        if 'albedo2' in entry:
            sets = BLENDED
            slots.update({index: slot for slot, index in LAYER2.items()})
        count = max(slots) + 1
        add(name + '_colpass', sets, slots, count, base | two, depth_state=5, raster=raster, depth=depth)
        add(name, MASKED if kind == 'masked' else sets, slots, count, base | two | (CUT_OUT if kind == 'masked' else 0), raster=raster, depth=depth,
            colpass=path(name + '_colpass'))
    return out


def build(manifest, root, name, output, repak, starpak=False, models=()):
    """Write output/NAME.rpak (and NAME.starpak); returns the pak's path."""
    output.mkdir(parents=True)
    assets = output / 'source'
    files, seen = [], {}

    def texture(slot, path):
        key = (path.resolve(), slot.rstrip('2') in SRGB or slot == 'emissive')
        if key not in seen:
            asset = f'texture/{name}/{len(seen)}.rpak'
            data = path.read_bytes()
            if slot.rstrip('2') == 'normal':
                check_normal(data, path)
            data, width, height, sizes = dds(data, key[1])
            target = (assets / asset).with_suffix('.dds')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            if starpak and len(sizes) > 1:
                # Smallest first, without the last mip. RePak would put mips above 1 MiB in a second, optional file.
                layout = ['mandatory' if s > 65536 else 'permanent' for s in reversed(sizes[:-1])]
                target.with_suffix('.json').write_text(json.dumps({'streamLayout': layout}), encoding='utf-8')
            files.append({'_type': 'txtr', '_path': asset, **({} if starpak else {'$disableStreaming': True})})
            seen[key] = asset, (width, height)
        return seen[key]

    white, grey = output / 'white.dds', output / 'grey.dds'  # the game has no neutral occlusion, cavity or mask texture
    white.write_bytes(WHITE)
    grey.write_bytes(WHITE[:128] + 4 * bytes((128, 128, 0, 0, 0, 0, 0, 0)))
    records = materials(manifest)
    for path, entry, spec, buffer in records:
        slots = {}
        for index, slot in spec['$textures'].items():
            own = root / entry[slot] if slot in entry else {'ao': white, 'cavity': white, 'mask': grey}.get(slot)
            slots[index] = texture(slot, own)[0] if own else hex(SLOTS[slot.rstrip('2')])
        spec['$textures'] = slots
        spec['width'], spec['height'] = texture('albedo', root / entry['albedo'])[1]
        target = assets / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.with_suffix('.json').write_text(json.dumps(spec, indent=1), encoding='utf-8')
        target.with_suffix('.uber').write_bytes(buffer)
        files.append({'_type': 'matl', '_path': path})
    ours = {string_to_guid(path) for path, entry, _, _ in records if entry.get('model')}
    for folder in models:
        found = sorted((folder / 'mdl').rglob('*.rmdl'))
        if not found:
            raise FormatError(f'{folder} has no mdl/*.rmdl')
        for model in found:
            relative = model.relative_to(folder)
            (assets / relative).parent.mkdir(parents=True, exist_ok=True)
            for part in ('.rmdl', '.vg', '.phy'):
                if model.with_suffix(part).is_file():
                    shutil.copyfile(model.with_suffix(part), (assets / relative).with_suffix(part))
            data = model.read_bytes()
            slots, table = struct.unpack_from('<2i', data, 0xd0)
            if ours & {struct.unpack_from('<Q', data, table + 12 * n + 4)[0] for n in range(slots)}:
                (assets / relative).with_suffix('.vg').write_bytes(pack_vertices(model.with_suffix('.vg').read_bytes()))
            rigs = {}
            if model.with_suffix('.assetset').is_file() and model.with_suffix('.rrig').is_file():
                import flowstate_rigs
                rig, data, sequences = flowstate_rigs.rig_files(model, relative.as_posix())
                for path, body in ((rig, data), *sequences):
                    (assets / path).parent.mkdir(parents=True, exist_ok=True)
                    (assets / path).write_bytes(body)
                files.append({'_type': 'arig', '_path': rig, '$sequences': [path for path, _ in sequences]})
                rigs = {'$animrigs': [rig]}
            files.append({'_type': 'mdl_', '_path': relative.as_posix(), **rigs})
    config = dict(version=8, name=name, assetsDir=str(assets.resolve()), outputDir=str(output.resolve()), keepDevOnly=True, compressLevel=0,
                  hasDynamicLibrary=False, files=files)
    if starpak or models:
        config['streamFileMandatory'] = f'paks/Win64/{name}.starpak'
    job = output / 'repak.json'
    job.write_text(json.dumps(config, indent=1), encoding='utf-8')
    with (output / 'repak.log').open('wb') as log:
        result = subprocess.run([str(Path(repak).resolve()), str(job.resolve())], cwd=output, stdout=log, stderr=subprocess.STDOUT)
    pak = output / f'{name}.rpak'
    if result.returncode or not pak.is_file():
        raise FormatError(f'RePak failed; see {output / "repak.log"}')
    missing = set(manifest) - {n for _, n in ApexRPak(pak).materials()}
    if missing:
        raise FormatError(f'RePak left out {sorted(missing)}')
    return pak


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--name', required=True, help='name of the pak; it must contain the level name for stage_r5_map.py')
    p.add_argument('--repak', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True, help='new folder')
    p.add_argument('--starpak', action='store_true', help='stream mips above 64 KiB from NAME.starpak')
    p.add_argument('--models', type=Path, action='append', default=[], help='folder with mdl/*.rmdl, .vg and .phy (repeatable)')
    args = p.parse_args(argv)
    pak = build(json.loads(args.manifest.read_text(encoding='utf-8')), args.manifest.parent, args.name, args.output, args.repak, args.starpak, args.models)
    print(f'{pak}: {pak.stat().st_size} bytes')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
