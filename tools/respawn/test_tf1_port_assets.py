"""Titanfall 1 materials, level pieces and the Quake adapter of the map ports."""
import re
import struct
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import build_tf1_quake
import tf1_port_assets as tf1
from build_northstar_test_mod import SLIME_MATERIAL, WATER_MATERIAL


class VtfTests(unittest.TestCase):
    def header(self, data):
        width, height = struct.unpack_from('<HH', data, 16)
        fmt, mips, low_format, low_width, low_height = struct.unpack_from('<iBiBB', data, 52)
        return width, height, fmt, mips, low_format, low_width, low_height, struct.unpack_from('<H', data, 63)[0]

    def test_opaque_textures_are_dxt1_with_a_retail_header(self):
        data = tf1.vtf_bytes(Image.new('RGBA', (16, 8), (200, 100, 50, 255)))
        self.assertEqual(self.header(data), (16, 8, tf1.DXT1, 5, -1, 0, 0, 1))
        self.assertEqual(struct.unpack_from('<f', data, 48)[0], 1.0)
        # 16x8, 8x4, 4x2, 2x1 and 1x1 in 4x4 blocks of 8 bytes.
        self.assertEqual(len(data), 80 + 8 * (8 + 2 + 1 + 1 + 1))

    def test_see_through_textures_keep_alpha_and_store_the_smallest_mip_first(self):
        image = Image.new('RGBA', (2, 2), (10, 20, 30, 128))
        data = tf1.vtf_bytes(image)
        self.assertEqual(self.header(data)[2:4], (tf1.BGRA8888, 2))
        self.assertTrue(struct.unpack_from('<I', data, 20)[0] & tf1.FLAG_EIGHTBITALPHA)
        self.assertEqual(data[84:], bytes((30, 20, 10, 128)) * 4)
        # Pillow resizes with premultiplied alpha, so the 1x1 level can round by one.
        self.assertTrue(all(abs(a - b) <= 1 for a, b in zip(data[80:84], (30, 20, 10, 128))))

    def test_refuses_sizes_the_engine_cannot_load(self):
        with self.assertRaises(ValueError):
            tf1.vtf_bytes(Image.new('RGBA', (12, 16)))

    def test_material_ships_its_texture_and_a_flat_normal(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            vmt = tf1.write_material(root, 'world/x/glass', Image.new('RGBA', (4, 4), (1, 2, 3, 90)), 'translucent', 'glass')
            text = vmt.read_text()
            self.assertIn('"$translucent" "1"', text)
            self.assertIn('"$bumpmap" "world/x/flat_nml"', text)
            self.assertTrue((root / 'world/x/glass.vtf').is_file())
            self.assertTrue((root / 'world/x/flat_nml.vtf').is_file())


class ShellTests(unittest.TestCase):
    def test_sky_box_encloses_the_build_inside_the_world_limit(self):
        walls = tf1.sky_box((1000, -200), 16384 - 64 - 1000, -2000)
        self.assertEqual(len(walls), 6)
        points = [tuple(map(float, p)) for wall in walls for p in re.findall(r'\( (\S+) (\S+) (\S+) \)', wall)]
        self.assertTrue(all(abs(v) <= 16384 for p in points for v in p))
        self.assertEqual((min(p[2] for p in points), max(p[0] for p in points)), (-2064, 16384))


class QuakeTests(unittest.TestCase):
    def test_the_map_text_is_changed_for_titanfall_1(self):
        source = ('{\n"classname" "worldspawn"\n( 0 0 0 ) ' + WATER_MATERIAL + ' 0\n( 0 0 0 ) ' + SLIME_MATERIAL + ' 0\n}\n'
                  '{\n"classname" "info_spawnpoint_human"\n"teamnumber" "2"\n}\n'
                  '{\n"classname" "info_target_clientside"\n"targetname" "menu_a"\n}\n')
        stats = {}
        text = build_tf1_quake.tf1_map(source, stats)
        self.assertIn(f'"skyname" "{tf1.SKYNAME}"', text)
        self.assertIn('"teamnum" "2"\n"teamnumber" "2"', text)
        self.assertNotIn('info_target_clientside', text)
        self.assertEqual(stats['menu_anchors_dropped'], 1)
        self.assertIn('world/quake/water', text)
        self.assertIn('world/quake/slime', text)

    def test_textures_are_resized_to_powers_of_two(self):
        self.assertEqual(build_tf1_quake.power_of_two(Image.new('RGBA', (24, 64))).size, (32, 64))


if __name__ == '__main__':
    unittest.main()
