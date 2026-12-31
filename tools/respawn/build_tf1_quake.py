#!/usr/bin/env python3
"""Build a Quake map (E1M1) as a native Titanfall 1 map: a Titanfall Online mod and an R1Delta addon.

Uses the same MAP adapter as the Titanfall 2 port (build_northstar_test_mod.adapt_map)
and the textures build_quake_materials.py converted from LibreQuake (its _col.dds
files and materials.json). Differences from the TF2 build:

- textures become VMT/VTF files shipped with the map (tf1_port_assets.py);
- the map is enclosed in TF1's tools/toolsskybox with a retail 2D sky;
- water, slime and teleporters are see-through, non-solid surfaces with generated
  textures, not the retail Water shader (which needs shader caches from a map VPK);
- spawn points carry TF1's teamnum as well as teamnumber, and the Titanfall 2 menu
  scene anchors are dropped;
- remap compiles with -game titanfallonline, then build_tf1_package.py packages it.

  python tools/respawn/build_tf1_quake.py --map e1m1-original.map \\
      --materials QUAKE_MATERIALS/materials.json --textures QUAKE_MATERIALS/project/assets/texture/quake \\
      --remap install/Release/remap.exe --output NEW_DIR [--flight-profile JSON]

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later. LibreQuake textures
keep their own licence (pass --license to ship its text with the map).
"""
import argparse
import json
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_northstar_test_mod import adapt_map, WATER_MATERIAL, SLIME_MATERIAL  # noqa: E402
from validate_records import validate  # noqa: E402
import tf1_port_assets as tf1  # noqa: E402

LEVEL = 'mp_quake_e1m1'
MOD = 'MRVN.QuakeE1M1'
VERSION = '0.5.0'
QUAKE = 'world/quake/'
# Generated liquid colours (RGBA): Quake's own liquid textures are animated and were not converted.
LIQUIDS = {QUAKE + 'water': (52, 82, 120, 150), QUAKE + 'slime': (70, 120, 40, 170)}

README = '''# Quake E1M1 for Titanfall 1

E1M1 "The Slipgate Complex" from Quake (id Software, 1996), from its released MAP
source, with LibreQuake textures (see LICENSE-LibreQuake.txt). Converted for Titanfall
Online and R1Delta with MRVN-Radiant (tools/respawn/build_tf1_quake.py); parts of the
conversion were written with AI assistance.

Load it with `map {level}`. Pilot-only: no Titans, AI or objectives. Doors, lifts and
triggers are static geometry; water, slime and teleporters are see-through and not solid.
'''


def dds_image(path):
    """The top level of an uncompressed RGBA8 DX10 DDS (build_quake_materials.write_dds)."""
    data = Path(path).read_bytes()
    if data[:4] != b'DDS ' or data[84:88] != b'DX10' or struct.unpack_from('<I', data, 128)[0] not in (28, 29):
        raise ValueError(f'expected an RGBA8 DX10 DDS: {path}')
    height, width = struct.unpack_from('<2I', data, 12)
    return Image.frombytes('RGBA', (width, height), data[148:148 + width * height * 4])


def power_of_two(image):
    """VTFs need power-of-two sides; UVs are normalised, so resizing keeps the mapping."""
    size = tuple(1 << (v - 1).bit_length() for v in image.size)
    return image if size == image.size else image.resize(size, Image.Resampling.NEAREST)


def tf1_map(text, stats):
    """adapt_map output, changed for Titanfall 1 (see the module docstring)."""
    text = text.replace(WATER_MATERIAL, QUAKE + 'water').replace(SLIME_MATERIAL, QUAKE + 'slime')
    text = text.replace('"classname" "worldspawn"\n', f'"classname" "worldspawn"\n"skyname" "{tf1.SKYNAME}"\n', 1)
    text = text.replace('"lightEnvironmentIndex" "*0"\n', '')
    text = re.sub(r'"teamnumber" "(\d)"', r'"teamnum" "\1"\n"teamnumber" "\1"', text)
    blocks = re.findall(r'\{\n"classname" "info_target_clientside"\n[^{}]*\}\n', text)
    for block in blocks:
        text = text.replace(block, '', 1)
    stats['menu_anchors_dropped'] = len(blocks)
    return text


def build(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    materials = json.loads(args.materials.read_text(encoding='utf-8'))['textures']
    stats = {}
    geometry, brushes, spawns = adapt_map(args.map.read_text(encoding='ascii'), stats=stats, materials=materials,
                                          sun=True, shell=tf1.SKY)
    text = tf1_map(geometry, stats)
    used = sorted(set(re.findall(r'\) (\S+) -?[\d.]', text)))
    assets, shipped = out / 'assets', out / 'tf1-assets/materials'
    shader = [tf1.sky_shader(), tf1.trigger_shader(),
              'textures/tools/toolsplayerclip\n{\n $compileflag nodraw\n $contentflag playerclip\n}\n']
    textures = {}
    for name in used:
        if not name.startswith(QUAKE):
            continue
        if name in LIQUIDS:
            image = Image.new('RGBA', (64, 64), LIQUIDS[name])
            shader.append(f'textures/{name}\n{{\n $shadertype LitBumpGeneric\n $compileflag trans\n $contentflag nonsolid\n}}\n')
            kind = 'translucent'
        else:
            source = args.textures / (name[len(QUAKE):] + '_col.dds')
            if not source.is_file():
                raise FileNotFoundError(f'no converted texture for {name}: {source}')
            image = dds_image(source)
            shader.append(f'textures/{name}\n{{\n $shadertype LitBumpGeneric\n}}\n')
            kind = None
        # remap reads the editor image for texture size, so keep the original size there.
        editor = assets / 'textures' / (name + '.png')
        editor.parent.mkdir(parents=True, exist_ok=True)
        image.save(editor)
        tf1.write_material(shipped, name, power_of_two(image), kind)
        textures[name] = list(image.size)
    (assets / 'shaders').mkdir(parents=True, exist_ok=True)
    (assets / 'shaders/quake_tf1.shader').write_text(''.join(shader), encoding='ascii')
    path = out / (LEVEL + '.map')
    path.write_text(text, encoding='ascii')
    with (out / 'compile.log').open('wb') as log:
        subprocess.run([str(args.remap.resolve()), '-game', 'titanfallonline', '-fs_basepath', str(out),
                        '-bsp', str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    report = validate(path.with_suffix('.bsp'))
    (out / 'validation.json').write_text(json.dumps(report, indent=2))
    if report['issues']:
        raise ValueError(report['issues'])
    command = [sys.executable, str(Path(__file__).resolve().with_name('build_tf1_package.py')), '--maps', str(out),
               '--map', LEVEL, '--name', MOD, '--version', VERSION, '--assets', str(out / 'tf1-assets'),
               '--output', str(out / 'tf1-package'),
               '--description', 'Quake E1M1 (LibreQuake textures), converted for Titanfall 1']
    readme = out / 'README.md'
    readme.write_text(README.format(level=LEVEL), encoding='utf-8')
    command += ['--include', str(readme)]
    if args.license:
        licence = out / 'LICENSE-LibreQuake.txt'
        shutil.copyfile(args.license, licence)
        command += ['--include', str(licence)]
    if args.flight_profile:
        command += ['--flight-profile', str(args.flight_profile)]
    with (out / 'package.log').open('wb') as log:
        subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
    manifest = json.loads((out / 'tf1-package/manifest.json').read_text(encoding='utf-8'))
    result = {'level': LEVEL, 'mod': MOD, 'version': VERSION, 'brushes': brushes, 'spawn_entities': spawns,
              'textures': len(textures), **stats, 'missing': manifest.get('missing'),
              'navigation_graph': manifest.get('navigation_graph'), 'package': str(out / 'tf1-package'),
              'engine_verified': False}
    (out / 'conversion.json').write_text(json.dumps(result, indent=2))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--map', type=Path, required=True, help='Original Quake MAP (e1m1-original.map)')
    p.add_argument('--materials', type=Path, required=True, help='build_quake_materials.py materials.json')
    p.add_argument('--textures', type=Path, required=True, help='Folder of its <name>_col.dds files')
    p.add_argument('--remap', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--license', type=Path, help="LibreQuake's docs/COPYING, shipped beside the textures")
    p.add_argument('--flight-profile', type=Path, help='tf1_flight_profile.py output from your own install')
    print(json.dumps(build(p.parse_args()), indent=2))


if __name__ == '__main__':
    main()
