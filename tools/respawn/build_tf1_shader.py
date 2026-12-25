#!/usr/bin/env python3
"""Compile your own HLSL into a shader file Titanfall 1 and Titanfall Online load (.vcs).

  python tools/respawn/build_tf1_shader.py glow_ps40.hlsl glow_vs40.hlsl --output ASSETS

writes ASSETS/shaders/fxc/glow_ps40.vcs and glow_vs40.vcs. The end of the file name
(_ps40, _vs40, _ps50 ...) gives the shader model. A material uses them by name:

  "screenspace_general"
  {
      "$pixshader"      "glow"
      "$vertexshader"   "glow"
      "$basetexture"    "mrvn/my_texture"
      "$depthTest"      "1"
      "$writeDepth"     "1"
      "$cull"           "1"
  }

The game adds _ps40 and _vs40 to the names itself. Depth test and culling are off unless
the material turns them on. `build_tf1_package.py --assets ASSETS` ships the files and
checks each material's shaders: R1Delta loads them from the addon, Titanfall Online only
from Data/platform/shaders/fxc in the game folder. Use names nobody else will use.
shaders/example_ps40.hlsl and example_vs40.hlsl show the inputs and constants.
Needs fxc.exe from the Windows SDK. Contains no game shaders.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
"""
import argparse
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

NAME = re.compile(r'[a-z0-9_]+_(ps|vs)(40|41|50)')
END = 0xffffffff
UNPACKED = 0x80000000


def pack(shaders):
    """A version 6 .vcs with one static combo; SHADERS are its dynamic combos (DXBC).

    Header (28 bytes): version, all combos, dynamic combos, flags, centroid mask, number of
    records with the end record, checksum. Then the records {static combo, offset}, a count of
    duplicate combos, and per static combo a block: size with the top two bits telling how it
    is packed (2 = not packed), then {dynamic combo, size, DXBC} and an end mark."""
    if not shaders or any(s[:4] != b'DXBC' or struct.unpack_from('<I', s, 24)[0] != len(s) for s in shaders):
        raise ValueError('expected compiled DXBC shaders')
    body = b''.join(struct.pack('<II', i, len(s)) + s for i, s in enumerate(shaders))
    if len(body) >= 1 << 30:
        raise ValueError('shader too large')
    start = 28 + 2 * 8 + 4
    block = struct.pack('<I', UNPACKED | len(body)) + body + struct.pack('<I', END)
    header = struct.pack('<iiiIIII', 6, len(shaders), len(shaders), 0, 0, 2, zlib.crc32(body))
    return header + struct.pack('<IIIII', 0, start, END, start + len(block), 0) + block


def stage(dxbc):
    """'ps' or 'vs' (or another number) from a DXBC program chunk; None without one."""
    count, = struct.unpack_from('<I', dxbc, 28)
    for at in struct.unpack_from(f'<{count}I', dxbc, 32):
        if dxbc[at:at+4] in (b'SHEX', b'SHDR'):
            kind = struct.unpack_from('<I', dxbc, at + 8)[0] >> 16
            return {0: 'ps', 1: 'vs'}.get(kind, kind)
    return None


def shader_issues(name, data):
    """Problems in a shipped .vcs called NAME, as short strings (empty when fine)."""
    if not (match := NAME.fullmatch(name)):
        return ['the name must be lower case and end in _ps40, _vs40 ...']
    try:
        shaders = unpack(data)
        if not shaders:
            return ['holds no shader']
        wrong = {stage(s) for s in shaders.values()} - {match[1]}
    except (ValueError, struct.error) as error:
        return [str(error)]
    return [f'holds a {k} shader' for k in sorted(map(str, wrong))]


def unpack(data):
    """{combo: DXBC} of a .vcs whose blocks are not compressed."""
    if len(data) < 32:
        raise ValueError('not a version 6 .vcs')
    version, total, dynamic, _, _, count, _ = struct.unpack_from('<iiiIIII', data)
    if version != 6 or not 2 <= count <= 1 << 20 or 28 + 8 * count + 4 > len(data):
        raise ValueError('not a version 6 .vcs')
    records = [struct.unpack_from('<II', data, 28 + 8 * i) for i in range(count)]
    if records[-1] != (END, len(data)):
        raise ValueError('.vcs end record does not match the file size')
    shaders = {}
    for (static, at), (_, stop) in zip(records, records[1:]):
        while at + 4 <= stop:
            size, = struct.unpack_from('<I', data, at)
            at += 4
            if size == END:
                break
            if size >> 30 != 2:
                raise ValueError('compressed .vcs block')
            finish = at + (size & 0x3fffffff)
            if finish > stop:
                raise ValueError('.vcs block out of range')
            while at < finish:
                combo, length = struct.unpack_from('<II', data, at)
                shaders[static * dynamic + combo] = data[at+8:at+8+length]
                at += 8 + length
    if any(s[:4] != b'DXBC' for s in shaders.values()):
        raise ValueError('.vcs holds something other than DXBC')
    return shaders


def find_fxc():
    if (found := shutil.which('fxc')):
        return Path(found)
    kits = Path('C:/Program Files (x86)/Windows Kits/10/bin')
    tools = sorted(kits.glob('10.*/x64/fxc.exe'), key=lambda p: [int(n) for n in p.parts[-3].split('.')])
    if not tools:
        raise ValueError('fxc.exe not found: install the Windows SDK or pass --fxc')
    return tools[-1]


def compile_hlsl(source, fxc, entry='main'):
    if not (match := NAME.fullmatch(source.stem)):
        raise ValueError(f'{source.name}: name it like glow_ps40.hlsl or glow_vs40.hlsl (lower case)')
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / 'out.cso'
        done = subprocess.run([str(fxc), '/nologo', '/O3', '/T', f'{match[1]}_{match[2][0]}_{match[2][1]}',
                               '/E', entry, '/Fo', str(out), str(source)], capture_output=True, text=True)
        if done.returncode or not out.is_file():
            raise ValueError(f'{source.name}: {(done.stderr or done.stdout).strip()}')
        return out.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', type=Path, nargs='+', help='HLSL files named *_ps40.hlsl, *_vs40.hlsl ...')
    parser.add_argument('--output', type=Path, required=True, help='assets folder; files go to shaders/fxc/ in it')
    parser.add_argument('--entry', default='main')
    parser.add_argument('--fxc', type=Path)
    args = parser.parse_args()
    fxc = args.fxc or find_fxc()
    built = {source.stem: pack([compile_hlsl(source, fxc, args.entry)]) for source in args.source}
    folder = args.output / 'shaders' / 'fxc'
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in built.items():
        (folder / f'{name}.vcs').write_bytes(data)
        print(folder / f'{name}.vcs', len(data), 'bytes')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f'error: {error}')
