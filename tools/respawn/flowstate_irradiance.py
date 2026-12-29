"""Resample converted light probes into the two Season 30 irradiance textures.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
"""
import struct

import numpy as np

from inspect_bsp import FormatError

SIZE = (128, 128, 64)  # x, y, z


def nearest_cells(points, low, high, size):
    """Index of the nearest occupied cell, measured in world units.

    Seed one probe per cell, preferring the closest to its centre. The squared
    distance to the nearest seed separates into three one-dimensional passes.
    Process only lines containing seeds, in batches to bound scratch memory.
    """
    step = (high - low) / size
    cells = np.clip(((points - low) / step).astype(int), 0, np.subtract(size, 1))
    offset = points - (low + (cells + .5) * step)
    order = np.argsort(np.sum(offset ** 2, axis=1), kind='stable')
    flat, first = np.unique(np.ravel_multi_index(cells[order].T, size), return_index=True)
    ids = np.full(size, -1, np.int32)
    ids.flat[flat] = order[first]
    costs = np.where(ids >= 0, np.float32(0), np.float32(np.inf))
    for axis, width in enumerate(size):
        lines = np.moveaxis(ids, axis, -1)
        distances = np.moveaxis(costs, axis, -1)
        active = np.argwhere((lines >= 0).any(-1))
        x = np.arange(width, dtype=np.float32) * np.float32(step[axis])
        delta = (x[:, None] - x) ** 2
        for start in range(0, len(active), 128):
            idx = tuple(active[start:start + 128].T)
            scores = distances[idx][:, None, :] + delta
            best = scores.argmin(-1)
            lines[idx] = np.take_along_axis(lines[idx], best, axis=1)
            distances[idx] = np.take_along_axis(scores, best[..., None], axis=-1)[..., 0]
    return ids.T  # z, y, x


def blocks(pixels, hdr):
    """Single-subset BC6H mode 11 (RGB) or BC7 mode 6 (RGBA), with four-bit indices."""
    height, width, channels = pixels.shape
    groups = pixels.reshape(height // 4, 4, width // 4, 4, channels).transpose(0, 2, 1, 3, 4).reshape(-1, 16, channels)
    if hdr:
        # Unsigned BC6H interpolates half-float bit patterns. A 10-bit endpoint
        # decodes to about 31*q + 15, with zero represented exactly.
        groups = groups.clip(0, 65504).astype('<f2').view('<u2').astype(np.float32)
    else:
        groups = np.rint(groups.clip(0, 1) * 255)
    # Pick two actual colours along the widest component, retaining opposite
    # gradients (e.g. red to blue) that channel-wise min/max would lose.
    axis = np.ptp(groups, axis=1).argmax(1)
    row = np.arange(len(groups))
    values = groups[row, :, axis]
    a, b = groups[row, values.argmin(1)], groups[row, values.argmax(1)]
    direction = b - a
    scale = 15 / np.maximum(1, np.sum(direction ** 2, axis=1))
    index = np.rint(np.sum((groups - a[:, None]) * direction[:, None], axis=2) * scale[:, None]).clip(0, 15)
    # The anchor's high bit is implicit zero in both modes.
    flip = index[:, 0] >= 8
    index[flip] = 15 - index[flip]
    endpoints = np.stack((a, b), axis=1).astype(np.uint64)
    endpoints[flip] = endpoints[flip, ::-1]
    # Both formats place 65 bits before the 63 index bits.
    if hdr:
        fields = (endpoints // 31).reshape(-1, 6)
        word = np.full(len(row), 3, np.uint64)
        for i in range(6):
            word |= fields[:, i] << (5 + 10 * i)
        last = fields[:, 5] >> 9
    else:
        fields = endpoints.transpose(0, 2, 1).reshape(-1, 8)
        word = np.full(len(row), 0x40, np.uint64)
        for i in range(8):
            word |= (fields[:, i] >> 1) << (7 + 7 * i)
        # Each endpoint shares one low bit between all four channels.
        parity = ((endpoints & 1).sum(2) >= 2).astype(np.uint64)
        word |= parity[:, 0] << 63
        last = parity[:, 1]
    indices = index.astype(np.uint64)
    tail = last | (indices[:, 0] << 1)
    for i in range(1, 16):
        tail |= indices[:, i] << (4 * i)
    return np.stack((word, tail), axis=1).astype('<u8').tobytes()


def volume(probes, references):
    """Lumps 0x19..0x1b from v52 probes and the v47 reference table."""
    if len(references) % 20 or len(probes) % 44:
        raise FormatError('invalid irradiance probe or reference size')
    if not references:
        return {}
    refs = np.frombuffer(references, dtype=[('xyz', '<3f'), ('probe', '<u4'), ('other', '<u4')])
    points = refs['xyz'].astype(float)
    if not np.isfinite(points).all() or refs['probe'].max() >= len(probes) // 44:
        raise FormatError('invalid irradiance probe reference')
    low, high = points.min(0) - 128, points.max(0) + 128
    width, height, depth = SIZE
    count = width * height * depth
    header = struct.pack('<4I6f8I', 1, *SIZE, *low, *high, 0, 0, count, count, 1, 0, 8 * count, count)
    nearest = refs['probe'][nearest_cells(points, low, high, SIZE)].reshape(-1, width)
    light = np.frombuffer(probes, '<i2').reshape(-1, 22)[:, :16].astype(np.float32) / 8192
    sky = light[:, 12:].copy()
    sky[:, :3] = sky[:, :3] * .5 + .5
    visibility = blocks(sky[nearest], False)
    average = blocks(light[:, 3:12:4][nearest], True)
    harmonics = b''.join(light[:, i:i+4].astype('<f2')[nearest].tobytes() for i in (0, 4, 8))
    return {0x19: header, 0x1a: average + visibility, 0x1b: harmonics + visibility}
