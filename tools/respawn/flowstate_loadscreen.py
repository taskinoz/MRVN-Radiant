#!/usr/bin/env python3
"""Write a level's loading screen for the Season 30 client (R5Flowstate).

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

The pak holds one `uiia` asset, ui_image/loadscreens/<level>_widescreen: the image cut into
32x32 pixel tiles that overlap by one pixel, each 64 BC1 blocks in Morton order.

  python tools/respawn/flowstate_loadscreen.py --image shot.png --level mp_author_mod__map --output LEVEL_loadscreen.rpak
"""
import argparse
import struct
from pathlib import Path

import numpy as np
from PIL import Image

from build_flowstate_map import string_to_guid
from build_minecraft_ports import bc1_block_encode
from flowstate_materials import Pak
from inspect_bsp import FormatError

SIZE = 1920, 1080
TILE, STEP = 32, 31
BC1_TILE = 0x40  # opcode of a tile table entry; the low 24 bits are its offset from the table
MORTON = [tuple(sum((i >> (2 * k + axis) & 1) << k for k in range(3)) for axis in (0, 1)) for i in range(64)]  # (x, y) of block i


def tiles(pixels):
    """BC1 tiles of an RGB image, row by row."""
    height, width = pixels.shape[:2]
    down, across = (height + 29) // STEP, (width + 29) // STEP
    pixels = np.pad(pixels, ((0, down * STEP + 1 - height), (0, across * STEP + 1 - width), (0, 0)), 'edge')
    out = []
    for y in range(down):
        for x in range(across):
            tile = pixels[y * STEP:y * STEP + TILE, x * STEP:x * STEP + TILE]
            out.append(np.stack([tile[4 * by:4 * by + 4, 4 * bx:4 * bx + 4] for bx, by in MORTON]).reshape(64, 16, 3))
    return [bc1_block_encode(tile) for tile in out]


def add_image(pak, image, name, slabs):
    """Add a tiled uiia asset to a map or a standalone loading screen pak."""
    pixels = np.asarray(image.convert('RGB'), np.uint8)
    width, height = image.size
    data = tiles(pixels)
    table = 4 * len(data)
    page = len(pak.pages) + 1
    body = bytes(32) + struct.pack('<4H4I8x', width, height, width, height, page, 64, 0, 0)
    body += b''.join(struct.pack('<I', BC1_TILE << 24 | (table + 512 * i)) for i in range(len(data))) + b''.join(data)
    uv = -0.0, -0.0, 1, 1, -0.5 / width, -0.5 / height, 1 + 1 / width, 1 + 1 / height
    header = pak.page(slabs[0], struct.pack('<2I2i8B2HI8f', 0, 0, -1, -1, 0, 0, 0xc3, 0, 0, 0, 0xff, 0xff, width, height, 0, *uv))
    cpu = pak.page(slabs[1], body)
    pak.asset(b'uiia', 2, string_to_guid(f'ui_image/{name}.rpak'), header, cpu, [(cpu, 40)])


def build_pak(image, level):
    if image.size != SIZE:
        raise FormatError(f'the loading screen must be {SIZE[0]}x{SIZE[1]} pixels')
    pak = Pak(((64, 16), (67, 16)))
    add_image(pak, image, f'loadscreens/{level}_widescreen', (0, 1))
    return pak.build()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--image', type=Path, required=True)
    p.add_argument('--level', required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args(argv)
    args.output.write_bytes(build_pak(Image.open(args.image), args.level))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
