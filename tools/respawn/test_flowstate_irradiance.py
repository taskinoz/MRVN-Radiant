import struct
import unittest
from unittest.mock import patch

import numpy as np

import build_flowstate_map as fs
import flowstate_irradiance as iv
from inspect_bsp import FormatError


class IrradianceTests(unittest.TestCase):
    def test_distance_uses_world_scale(self):
        size = (8, 4, 4)
        step = np.array([4, 1, 2])
        seeds = np.array([[1, 0, 1], [5, 1, 2], [7, 3, 0]])
        ids = iv.nearest_cells((seeds + .5) * step, np.zeros(3), size * step, size)
        for point in np.ndindex(size):
            scores = np.sum(((seeds - point) * step) ** 2, axis=1)
            self.assertEqual(scores[ids[point[::-1]]], scores.min())

    @patch.object(iv, 'SIZE', (4, 4, 4))
    def test_client_volume(self):
        def probe(value):
            return struct.pack('<16h16x', *([0, 0, -4096, value] * 3), 0, 0, 8192, 8192)
        data = probe(8192) + probe(2048)
        refs = b''.join(struct.pack('<3fI4x', x, 0, 0, i) for x, i in ((-256, 1), (256, 0)))
        source = {fs.PROBES: data, fs.PROBE_REFERENCES: refs}
        self.assertNotIn(25, fs.client_lumps(source)[0])  # off by default: 27 MiB the client skips
        lumps, lengths = fs.client_lumps(source, True)
        self.assertEqual([lengths[n] for n in range(25, 28)], [72, 128, 1600])
        self.assertEqual(struct.unpack('<4I6f8I', lumps[25]), (1, 4, 4, 4, -384, -128, -128, 384, 128, 128, 0, 0, 64, 64, 1, 0, 512, 64))
        self.assertEqual(lumps[26][64:], lumps[27][1536:])
        self.assertEqual(lumps[26][64] & 127, 64)
        self.assertEqual(lumps[26][0] & 31, 3)
        self.assertEqual(struct.unpack_from('<4e', lumps[27]), (0, 0, -.5, .25))
        self.assertEqual(struct.unpack_from('<4e', lumps[27], 1024 + 3 * 8), (0, 0, -.5, 1))
        for bad in (refs[:-1], struct.pack('<3fI4x', 0, 0, 0, 2), struct.pack('<3fI4x', 0, float('nan'), 0, 0)):
            with self.assertRaises(FormatError):
                iv.volume(bytes(44), bad)

    def test_anchor_swap(self):
        pixels = np.zeros((4, 4, 3), np.float32)
        pixels[0, 0] = 1
        bits = int.from_bytes(iv.blocks(pixels, True), 'little')
        self.assertEqual(bits >> 65 & 7, 0)
        self.assertEqual(bits >> 68 & 15, 15)
        self.assertEqual(bits >> 5 & 1023, 0x3c00 // 31)
