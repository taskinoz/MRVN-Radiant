"""Keep Titanfall Online's memory below 32 GB, so its physics works in every launch.

`Bin/vphysics.dll` resolves the first contact of a falling prop wrongly when bit 35 of
its heap addresses is set: crates sink into or fall through the floor. `Bin/TFO.exe`
allows 64-bit address randomisation (HIGH_ENTROPY_VA), so Windows sets that bit in about
half of all launches. Retail Titanfall.exe does not have the flag and has no bad launches.

This tool clears the flag (and nothing else) in TFO.exe. It keeps the original beside
the game's file as `TFO.exe.mrvn-original`; `revert` puts it back.

Examples:
  python tools/respawn/tfo_address_patch.py --game "D:/Games/Titanfall Online" status
  python tools/respawn/tfo_address_patch.py --game "D:/Games/Titanfall Online" apply
  python tools/respawn/tfo_address_patch.py --game "D:/Games/Titanfall Online" revert
"""
import argparse
import os
import struct
import sys
from pathlib import Path

HIGH_ENTROPY_VA = 0x20


def flags_offset(data):
    """File offset of DllCharacteristics in a 64-bit PE file."""
    if data[:2] != b'MZ' or len(data) < 0x40:
        raise ValueError('not a PE file')
    pe = struct.unpack_from('<I', data, 0x3C)[0]
    if data[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', data, pe + 24)[0] != 0x20B:
        raise ValueError('not a 64-bit PE file')
    return pe + 24 + 70


def is_patched(data):
    return not struct.unpack_from('<H', data, flags_offset(data))[0] & HIGH_ENTROPY_VA


def patched(data):
    result = bytearray(data)
    offset = flags_offset(data)
    flags = struct.unpack_from('<H', data, offset)[0]
    struct.pack_into('<H', result, offset, flags & ~HIGH_ENTROPY_VA)
    return bytes(result)


def replace(path, data):
    """Write a new file and move it in place: a hard link to the old file keeps its content."""
    temporary = path.with_name(path.name + '.mrvn-new')
    temporary.write_bytes(data)
    os.replace(temporary, path)


def run(game, action):
    exe = Path(game) / 'Bin' / 'TFO.exe'
    backup = exe.with_name('TFO.exe.mrvn-original')
    data = exe.read_bytes()
    if action == 'apply' and not is_patched(data):
        replace(backup, data)
        replace(exe, patched(data))
    elif action == 'revert' and is_patched(data):
        if not backup.is_file():
            raise ValueError(f'{backup} is missing')
        original = backup.read_bytes()
        if patched(original) != data:
            raise ValueError('TFO.exe changed since the patch; not replaced')
        replace(exe, original)
        backup.unlink()
    return 'patched' if is_patched(exe.read_bytes()) else 'original'


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--game', required=True, help='Titanfall Online folder')
    parser.add_argument('action', choices=('status', 'apply', 'revert'))
    args = parser.parse_args()
    try:
        print('TFO.exe:', run(args.game, args.action))
    except (OSError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
