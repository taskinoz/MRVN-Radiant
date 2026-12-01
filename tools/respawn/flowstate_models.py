#!/usr/bin/env python3
"""Extract the collision models (.rmdl v54) of an R5Flowstate server RPak.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

paks/Win64_server/<map>.rpak is an RPak v8 with a zstd body, which RSX cannot read. Its
models have no vertex data, only what the server needs, and lie whole in the pak, so they
are found by their IDST header. Needs `pip install zstandard`.

  python tools/respawn/flowstate_models.py --rpak mp_name.rpak --output MODELS
  python tools/respawn/build_navmesh.py ... --models MODELS
"""
import argparse
import struct
from pathlib import Path, PurePosixPath

from inspect_bsp import FormatError

HEADER, ZSTD = 128, 0x8000
LIMIT = 1 << 30


def unpack_rpak(data):
    """The pak with its body decompressed; only uncompressed and zstd bodies are read."""
    if len(data) < HEADER or struct.unpack_from('<4sH', data) != (b'RPak', 8):
        raise FormatError('not an RPak v8')
    flags, = struct.unpack_from('<H', data, 6)
    size, = struct.unpack_from('<Q', data, 48)
    if not flags & ZSTD:
        if size != len(data):
            raise FormatError('the pak is compressed, but not with zstd')
        return data
    if not HEADER <= size <= LIMIT:
        raise FormatError('RPak size outside the supported range')
    import zstandard
    body = zstandard.ZstdDecompressor().decompressobj().decompress(data[HEADER:])
    if len(body) != size - HEADER:
        raise FormatError('the pak decompressed to the wrong size')
    return data[:HEADER] + body


def models(pak):
    """(game path, bytes) of every v54 model in a decompressed pak."""
    at = pak.find(b'IDST')
    while at >= 0:
        if at + 84 <= len(pak) and struct.unpack_from('<i', pak, at + 4)[0] == 54:
            name_at, = struct.unpack_from('<i', pak, at + 12)
            length, = struct.unpack_from('<i', pak, at + 80)
            if 0 < length <= len(pak) - at and 0 < name_at < len(pak) - at:
                name = pak[at + name_at:at + name_at + 256].split(b'\0')[0].decode('latin-1').replace('\\', '/')
                path = PurePosixPath(name)
                if name.startswith('mdl/') and '..' not in path.parts and ':' not in name:  # not rigs
                    yield name if path.suffix == '.rmdl' else name + '.rmdl', pak[at:at + length]
        at = pak.find(b'IDST', at + 4)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--rpak', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args(argv)
    count = 0
    for name, data in models(unpack_rpak(args.rpak.read_bytes())):
        target = args.output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        count += 1
    print(f'{count} models')
    return 0 if count else 1


if __name__ == '__main__':
    raise SystemExit(main())
