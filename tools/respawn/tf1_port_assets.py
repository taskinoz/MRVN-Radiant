#!/usr/bin/env python3
"""Titanfall 1 (v29) materials and level pieces for converted maps (Minecraft, Quake).

The Titanfall 2 converters write RPak materials; Titanfall 1 and Titanfall Online
read loose VMT/VTF files from the mod or addon. This module writes them in the shape
retail uses, so build_tf1_package.py's header check passes:

- VTF 7.2, an 80-byte header, no low-res image (-1, size 0), depth 1 at offset 63,
  bumpmap scale 1, mips stored smallest first. Opaque textures are DXT1 (13), as most
  retail ones are; textures with alpha are BGRA8888 (12) with the 8-bit alpha flag.
- LightmappedGeneric VMTs with $basetexture and $bumpmap, the keys every retail TF1
  world VMT has (a flat normal map stands in for the bump), plus $translucent or
  $alphatest for see-through surfaces.

Kill volumes use retail TF1's trigger_hurt keys (mp_relic, mp_fracture): damage
10000, damageSourceName fall.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later. Writes no game data.
"""
import struct
from pathlib import Path

import numpy as np
from PIL import Image

SKY = 'tools/toolsskybox'
TRIGGER = 'tools/toolstrigger'
# A retail TF1 sky (mp_lagoon, mp_fracture); TFO and R1Delta load it from the base game.
SKYNAME = 'sky_day_clear_hdr'
FLAT_NORMAL = 'flat_nml'

DXT1, BGRA8888 = 13, 12
FLAG_POINTSAMPLE, FLAG_TRILINEAR, FLAG_EIGHTBITALPHA = 0x1, 0x2, 0x2000


def mips(image, smallest=1):
    """Box-filtered RGBA levels of a PIL image, largest first, down to `smallest` pixels."""
    levels = [image.convert('RGBA')]
    while max(levels[-1].size) > smallest:
        w, h = (max(1, v // 2) for v in levels[-1].size)
        levels.append(levels[-1].resize((w, h), Image.Resampling.BOX))
    return levels


def vtf_bytes(image, alpha=None, point_sample=False):
    """A retail-shaped VTF 7.2 of a PIL image. `alpha` None keeps alpha only if any pixel uses it."""
    from build_minecraft_ports import bc1_level  # numpy BC1 encoder shared with the TF2 builder
    image = image.convert('RGBA')
    width, height = image.size
    if width & (width - 1) or height & (height - 1):
        raise ValueError(f'VTF needs power-of-two sizes, not {width}x{height}')
    if alpha is None:
        alpha = image.getextrema()[3][0] < 255
    # Down to 1x1 like retail; DXT1 stores levels below 4x4 as one padded block.
    levels = mips(image)
    if alpha:
        payload = [np.asarray(level)[..., [2, 1, 0, 3]].tobytes() for level in levels]
        fmt, flags = BGRA8888, FLAG_EIGHTBITALPHA
    else:
        payload = [bc1_level(*level.size, level.tobytes()) for level in levels]
        fmt, flags = DXT1, 0
    if point_sample:
        flags |= FLAG_POINTSAMPLE
    reflectivity = (np.asarray(image, np.float32)[..., :3].mean((0, 1)) / 255) ** 2.2
    header = bytearray(80)
    struct.pack_into('<4s3I', header, 0, b'VTF\0', 7, 2, 80)
    struct.pack_into('<HHIHH', header, 16, width, height, flags, 1, 0)
    struct.pack_into('<3f', header, 32, *map(float, reflectivity))
    struct.pack_into('<f', header, 48, 1.0)
    struct.pack_into('<iBiBB', header, 52, fmt, len(levels), -1, 0, 0)
    struct.pack_into('<H', header, 63, 1)
    return bytes(header) + b''.join(reversed(payload))


def write_vtf(path, image, **options):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(vtf_bytes(image, **options))


def vmt_text(base, kind=None, surfaceprop='default', bump=None):
    """A LightmappedGeneric VMT. `kind` is None, 'translucent' or 'cutout'."""
    lines = ['"LightmappedGeneric"', '{', f'\t"$basetexture" "{base}"', f'\t"$surfaceprop" "{surfaceprop}"']
    if bump:
        lines.append(f'\t"$bumpmap" "{bump}"')
    if kind == 'translucent':
        lines.append('\t"$translucent" "1"')
    elif kind == 'cutout':
        lines.append('\t"$alphatest" "1"')
    return '\n'.join(lines + ['}', ''])


def write_material(materials, name, image, kind=None, surfaceprop='default', point_sample=False):
    """materials/<name>.vmt and .vtf under `materials`; the bump is <folder>/flat_nml."""
    folder = name.rsplit('/', 1)[0]
    bump = folder + '/' + FLAT_NORMAL
    flat = Path(materials) / (bump + '.vtf')
    if not flat.exists():
        write_vtf(flat, Image.new('RGBA', (16, 16), (128, 128, 255, 255)), alpha=False)
    write_vtf(Path(materials) / (name + '.vtf'), image, alpha=kind is not None, point_sample=point_sample)
    vmt = Path(materials) / (name + '.vmt')
    vmt.write_text(vmt_text(name, kind, surfaceprop, bump), encoding='ascii')
    return vmt


def keyvalues(keys):
    return '{\n' + ''.join(f'"{k}" "{v}"\n' for k, v in keys.items())


def box_faces(lo, hi, material):
    """An axis-aligned brush in Quake MAP syntax, every face `material`."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    faces = (((x0, y0, z1), (x0, y1, z1), (x1, y1, z1)), ((x0, y1, z0), (x0, y0, z0), (x1, y0, z0)),
             ((x0, y0, z0), (x0, y1, z0), (x0, y1, z1)), ((x1, y1, z0), (x1, y0, z0), (x1, y0, z1)),
             ((x1, y0, z0), (x0, y0, z0), (x0, y0, z1)), ((x0, y1, z0), (x1, y1, z0), (x1, y1, z1)))
    text = ''.join(' '.join('( %g %g %g )' % p for p in face) + f' {material} 0 0 0 1 1 0 0 0\n' for face in faces)
    return '{\n' + text + '}\n'


def sky_box(centre, radius, base, thickness=64, material=SKY):
    """Six brushes that seal `radius` around `centre`, from `base` up to `radius` above it."""
    lo = (centre[0] - radius, centre[1] - radius, base)
    hi = (centre[0] + radius, centre[1] + radius, base + radius)
    walls = []
    for axis in range(3):
        for low in (True, False):
            a, b = [v - thickness for v in lo], [v + thickness for v in hi]
            a[axis], b[axis] = (lo[axis] - thickness, lo[axis]) if low else (hi[axis], hi[axis] + thickness)
            walls.append(box_faces(a, b, material))
    return walls


def kill_trigger(lo, hi, index, material=TRIGGER):
    """A retail-style TF1 death volume (trigger_hurt, as mp_relic's)."""
    return keyvalues({'classname': 'trigger_hurt', 'targetname': f'mrvn_kill_{index}', 'StartDisabled': '0',
                      'nodmgforce': '1', 'damageSourceName': 'fall', 'damagemodel': '0', 'damagecap': '20',
                      'damage': '10000', 'spawnflags': '4099'}) + box_faces(lo, hi, material) + '}\n'


def trigger_shader(material=TRIGGER):
    # remap has no trigger contents: a trigger entity's brushes stay solid, which only
    # the trigger itself uses (remap ignores the older surfaceparm lines).
    return f'textures/{material}\n{{\n $shadertype UnlitGeneric\n $compileflag nodraw\n}}\n'


def sky_shader(material=SKY):
    return f'textures/{material}\n{{\n $shadertype UnlitGeneric\n $compileflag sky\n $surfaceflag sky\n}}\n'


def tf1_spawn_keys(team):
    """Keys TF1 spawn points carry: teamnum (TF1) and teamnumber (what remap and TF2 read)."""
    return {'teamnum': str(team), 'teamnumber': str(team), 'ignoreGamemode': '1', 'gamemode_tdm': '1'}
