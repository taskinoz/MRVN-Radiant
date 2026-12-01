"""Navmesh front-end tests without game assets or the r2nav executable."""
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import build_navmesh as nav
from inspect_bsp import FormatError

TRI = ((0.0, 0.0, 0.0), (64.0, 0.0, 0.0), (0.0, 64.0, 0.0))
HIGH = tuple((x, y, 9000.0) for x, y, _ in TRI)


class NavmeshTests(unittest.TestCase):
    def test_geometry_filters_contents_and_height(self):
        scene = [(1, TRI), (0x10000, TRI), (0x20000, TRI), (1, HIGH)]
        data, count = nav.geometry(scene, [(0.0, 0.0, 8.0)], nav.SOLID | nav.NPC_CLIP, 6000.0)
        self.assertEqual(count, 2)  # far geometry is left out and player clip only blocks jumps
        self.assertEqual(data[:4], b'NAVG')
        self.assertEqual(struct.unpack_from('<3I', data, 4), (2, 1, 1))
        self.assertEqual(len(data), 16 + 3 * 36 + 12)
        self.assertEqual(struct.unpack_from('<9f', data, 16), tuple(v for p in TRI for v in p))

    def test_geometry_without_solids_is_rejected(self):
        with self.assertRaises(FormatError):
            nav.geometry([(0x10000, TRI)], [(0.0, 0.0, 0.0)], nav.SOLID, 100.0)

    def test_seeds_come_from_entities_and_partitions(self):
        with tempfile.TemporaryDirectory() as folder:
            bsp = Path(folder) / 'mp_x.bsp'
            (Path(folder) / 'mp_x_spawn.ent').write_text(
                '{\n"classname" "info_spawnpoint_titan"\n"origin" "1 2 3"\n}\n'
                '{\n"classname" "info_target"\n"origin" "9 9 9"\n}\n'
                '{\n"classname" "info_spawnpoint_combatrange_target"\n"origin" "8 8 8"\n}\n'
                '{\n"classname" "info_spawnpoint_human"\n"origin" "nan 0 0"\n}\n')
            text = b'{\n"classname" "info_player_start"\n"origin" "4 5 6"\n}\n\0'
            with mock.patch.object(nav, 'load_raw_payload', return_value=text):
                self.assertEqual(nav.seeds(bsp, None), [(1.0, 2.0, 3.0), (4.0, 5.0, 6.0)])

    def test_triangle_collision_is_two_sided_so_it_faces_up(self):
        records = {69: [(0, 0, 0, 3, 1, 0, 0, 0)], 66: [(0,)], 3: list(TRI)}
        with mock.patch.object(nav, 'collision_owners', return_value=({(0x40, 0): 1}, None)), \
                mock.patch.object(nav, 'triangle_indices', side_effect=[(0, 1, 2), (0, 2, 1)]):
            self.assertEqual([list(nav.titanfall2_triangles(records)) for _ in range(2)], [[(1, TRI)]] * 2)

    def test_add_to_mod_keeps_the_hulls_that_bake(self):
        with tempfile.TemporaryDirectory() as folder:
            mod = Path(folder)
            (mod / 'mod/maps').mkdir(parents=True)
            with self.assertRaises(FormatError):
                nav.add_to_mod(mod, mod)
            (mod / 'mod/maps/mp_x.bsp').touch()
            good, bad = {'hull': 'small', 'reachable': 5}, {'hull': 'large', 'error': 'no seed'}
            with mock.patch.object(nav, 'build', return_value=[good, bad]) as build:
                self.assertEqual(nav.add_to_mod(mod, mod), {'mp_x': [good, bad]})
                self.assertEqual(build.call_args.args[2], mod / 'mod/maps/navmesh')
            with mock.patch.object(nav, 'build', return_value=[bad]), self.assertRaises(FormatError):
                nav.add_to_mod(mod, mod)

    def test_unknown_collision_is_an_error(self):
        with mock.patch.object(nav, 'collision_owners', return_value=({(0x20, 0): 1}, None)):
            with self.assertRaises(FormatError):
                list(nav.titanfall2_triangles({}))

    def apex(self, kind, child=0):
        model = struct.pack('<6f2i4i4f', *[0] * 8, 1, 2, 3, 0, 8.0, 0.0, 0.0, 1 / 65536)
        node = bytes(48) + struct.pack('<4I', child << 8, 0, kind | 1 << 4, 1 | 1 << 4)
        leaves = struct.pack('<4I', 0, 0, 1 | 0 << 12, 7 << 29 | 1 << 20)
        props = bytes(8) + struct.pack('<HBBI', 0, 0, 1, 0)
        masks = struct.pack('<2I', 0, 0x10001)
        vertices = bytes(36) + b''.join(struct.pack('<3f', *p) for p in TRI)
        packed = bytes(18) + b''.join(struct.pack('<3h', *map(int, p)) for p in TRI)
        return list(nav.apex_triangles(model, vertices, masks, props, bytes(64) + node, leaves, packed))

    def test_apex_float_and_packed_triangles(self):
        self.assertEqual(self.apex(4), [(0x10001, TRI)])
        moved = [(x + 8, y, z) for x, y, z in TRI]
        self.assertEqual(self.apex(5), [(0x10001, tuple(moved))])

    def test_apex_props_are_skipped_and_unknown_leaves_rejected(self):
        self.assertEqual(self.apex(9), [])
        with self.assertRaises(FormatError):
            self.apex(10)
        self.assertEqual(self.apex(0), [])  # nodes are read once, as models share them


if __name__ == '__main__':
    unittest.main()
