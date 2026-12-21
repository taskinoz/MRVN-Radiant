#!/usr/bin/env python3
"""Package an experimental remap -game apexlegends_s31 client. No server or retail files."""
import argparse
from pathlib import Path
import re
import struct
import zipfile

import build_flowstate_map as fs
from inspect_bsp import FormatError, HEADER_SIZE, S31_CLIENT, inspect

TEMPORARY = fs.TEMPORARY | {0x37, 0x50, 0x51, 0x52}


def validate_directory(report):
    """Check the virtual image independently of the physical sidecar sizes."""
    if (report['version_raw'], report['byte_order'], report['size'], report['revision']) != (
            S31_CLIENT, 'little', HEADER_SIZE, 30):
        raise FormatError('expected a streamed rBSP 54.1 client header, revision 30')
    for issue in report['issues']:
        if issue['severity'] == 'error':
            raise FormatError(f"lump {issue.get('lump')}: {issue['message']}")
    cursor = HEADER_SIZE
    for row in sorted(report['lumps'], key=lambda r: (r['offset'], r['length'])):
        length = row['length']
        expected = cursor if length or row['offset'] else 0
        if row['offset'] != expected or row['version'] or row['fourcc']:
            raise FormatError(f"invalid virtual entry {row['index']:#x}")
        cursor += (length + 3) & ~3


def validate_records(rows, lumps):
    for index, stride in ((0x2a, 24), (0x53, 8), (0x63, 32), (0x65, 44), (0x77, 32)):
        if len(lumps.get(index, b'')) % stride:
            raise FormatError(f'invalid stride for lump {index:#x}')
    if len(lumps.get(0x2b, b'')) * 6 != len(lumps.get(0x2a, b'')):
        raise FormatError('cubemap scale count mismatch')
    props = lumps.get(0x23, b'')
    if len(props) < 20 or struct.unpack_from('<I4sHHII', props) != (
            1, b'prps', 0, 54, rows[0x23]['offset'] + 20, len(props) - 20):
        raise FormatError('invalid static prop directory or relocation')
    pixels = sum(w * h for w, h in struct.iter_unpack('<4xHH', lumps.get(0x53, b'')))
    if len(lumps.get(0x69, b'')) != pixels * 6:
        raise FormatError('RTL lightmaps do not cover the declared pages')


def cube_assets(level, cubes):
    """Convert the compiler's mip-major BC6H chain to six contiguous face chains."""
    sizes = [max(fs.CUBE_FACE >> mip, 4) ** 2 for mip in range(fs.CUBE_MIPS)]
    for i, (data, mean, _) in enumerate(cubes):
        if len(data) != 6 * sum(sizes):
            raise FormatError('unexpected BC6H cubemap size')
        faces = [bytearray() for _ in range(6)]
        pos = 0
        for size in sizes:
            for face in faces:
                face.extend(data[pos:pos + size])
                pos += size
        payload = fs.oodle_stored(b''.join(faces))
        header = struct.pack('<16x2H3I2Hf4I', fs.CUBE_FACE, fs.CUBE_FACE, i,
                             (len(payload) + 4095) & ~4095, len(data), 3, fs.CUBE_MIPS,
                             mean, sum(sizes), 0, 1, 0)
        guid = fs.string_to_guid(f'cubemap/maps/{level}/cubemap_{i}.rpak')
        yield b'cube', 3, guid, header, payload


def build(bsp, materials, output):
    level = bsp.stem
    if not re.fullmatch(r'mp_[a-z0-9_]+', level) or bsp.suffix != '.bsp':
        raise FormatError('expected mp_<level>.bsp')
    report = inspect(bsp)
    validate_directory(report)
    lumps = {}
    perm, temp = [(f'maps/{bsp.name}', bsp.read_bytes())], []
    for row in report['lumps']:
        if not row['length']:
            continue
        i = row['index']
        path = bsp.with_name(f'{bsp.name}.{i:04X}.bsp_lump.client')
        lumps[i] = path.read_bytes()
        (temp if i in TEMPORARY else perm).append((f'maps/{path.name}', lumps[i]))
    validate_records(report['lumps'], lumps)
    for part, text in fs.entity_partitions(bsp, lumps).items():
        if not text.startswith(b'ENTITIES02 num_models='):
            raise FormatError(f'invalid Apex entity header in {part}')
        temp.append((f'maps/{level}_{part}.ent', text))
    count = len(lumps.get(0x2a, b'')) // 24
    cubes = fs.cubemaps(bsp.with_suffix('.bsp.cubemaps.zip').read_bytes()) if count else []
    if len(cubes) != count:
        raise FormatError('baked cubemap count mismatch')
    pak, star = fs.material_pak(materials, level, lumps, stream_assets=cube_assets(level, cubes))
    files = {f'{level}.rpak': pak, f'{level}_client_perm.rpak': fs.wrap_rpak(perm, r2_paths=True),
             f'{level}_client_temp.rpak': fs.wrap_rpak(temp, r2_paths=True)}
    if star:
        files[f'{level}.starpak'] = star
    output.mkdir(parents=True, exist_ok=False)
    dest = output / 'paks' / 'Win64'
    dest.mkdir(parents=True)
    for name, data in files.items():
        (dest / name).write_bytes(data)
    return len(perm), len(temp), count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bsp', type=Path, required=True)
    parser.add_argument('--materials', type=Path, required=True, help='MRVN DDS material manifest')
    parser.add_argument('--output', type=Path, required=True, help='new staging directory')
    args = parser.parse_args()
    try:
        perm, temp, cubes = build(args.bsp, args.materials, args.output)
    except (OSError, ValueError, struct.error, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    print(f'Experimental 54.1 client, {perm} permanent files, {temp} temporary files, {cubes} cubemaps')


if __name__ == '__main__':
    main()
