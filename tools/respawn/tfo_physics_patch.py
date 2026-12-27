"""Fix Titanfall Online's physics, which lets props fall through floors in about half of launches.

The IVP manager in `Bin/vphysics.dll` keeps a stack of phases and marks an empty one with
index -1. Several functions read the top entry without checking for that, and get the high
half of the pointer stored before the stack. Its bit 3 is bit 35 of a heap address, which
Windows randomises in this game; when it is set, new contacts are handled as if a phase
were active and the prop sinks.

The patch starts the index at 0 instead, so an empty stack reads a zeroed entry: four bytes
in the constructor. The fix is R1Delta's (src/engine/vphysics/physics_manager.cpp).

It keeps the original beside the game's file as `vphysics.dll.mrvn-original`; `revert`
puts it back.

Examples:
  python tools/respawn/tfo_physics_patch.py --game "D:/Games/Titanfall Online" status
  python tools/respawn/tfo_physics_patch.py --game "D:/Games/Titanfall Online" apply
  python tools/respawn/tfo_physics_patch.py --game "D:/Games/Titanfall Online" revert
"""
import argparse
import os
import sys
from pathlib import Path

EMPTY = bytes.fromhex('c78600011400')  # mov dword ptr [rsi+140100h], ...
STOCK = EMPTY + b'\xff\xff\xff\xff'
FIXED = EMPTY + bytes(4)


def is_patched(data):
    counts = data.count(STOCK), data.count(FIXED)
    if data[:2] != b'MZ' or sorted(counts) != [0, 1]:
        raise ValueError('not a vphysics.dll this tool knows')
    return counts == (0, 1)


def replace(path, data):
    """Write a new file and move it in place: a hard link to the old file keeps its content."""
    temporary = path.with_name(path.name + '.mrvn-new')
    temporary.write_bytes(data)
    os.replace(temporary, path)


def run(game, action):
    dll = Path(game) / 'Bin' / 'vphysics.dll'
    backup = dll.with_name('vphysics.dll.mrvn-original')
    data = dll.read_bytes()
    done = is_patched(data)
    if action == 'apply' and not done:
        replace(backup, data)
        replace(dll, data.replace(STOCK, FIXED))
    elif action == 'revert' and done:
        replace(dll, data.replace(FIXED, STOCK))
        backup.unlink(missing_ok=True)
    return 'patched' if is_patched(dll.read_bytes()) else 'original'


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--game', required=True, help='Titanfall Online folder')
    parser.add_argument('action', choices=('status', 'apply', 'revert'))
    args = parser.parse_args()
    try:
        print('vphysics.dll:', run(args.game, args.action))
    except (OSError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
