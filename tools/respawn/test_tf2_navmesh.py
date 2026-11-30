"""Navmesh front-end tests without game assets or the r2nav executable."""
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import build_tf2_navmesh as nav
from inspect_bsp import FormatError

TRI = ((0.0, 0.0, 0.0), (64.0, 0.0, 0.0), (0.0, 64.0, 0.0))
HIGH = tuple((x, y, 9000.0) for x, y, _ in TRI)


class NavmeshTests(unittest.TestCase):
    def test_geometry_filters_contents_and_height(self):
        scene = [(1, TRI), (0x10000, TRI), (0x20000, TRI), (1, HIGH)]
        data, count = nav.geometry(scene, [(0.0, 0.0, 8.0)], nav.SOLID | nav.NPC_CLIP, 6000.0)
        self.assertEqual(count, 2)  # player clip and far geometry are left out
        self.assertEqual(data[:4], b'NAVG')
        self.assertEqual(struct.unpack_from('<2I', data, 4), (2, 1))
        self.assertEqual(len(data), 12 + 2 * 36 + 12)
        self.assertEqual(struct.unpack_from('<9f', data, 12), tuple(v for p in TRI for v in p))

    def test_geometry_without_solids_is_rejected(self):
        with self.assertRaises(FormatError):
            nav.geometry([(0x10000, TRI)], [(0.0, 0.0, 0.0)], nav.SOLID, 100.0)

    def test_seeds_come_from_entities_and_partitions(self):
        with tempfile.TemporaryDirectory() as folder:
            bsp = Path(folder) / 'mp_x.bsp'
            (Path(folder) / 'mp_x_spawn.ent').write_text(
                '{\n"classname" "info_spawnpoint_titan"\n"origin" "1 2 3"\n}\n'
                '{\n"classname" "info_target"\n"origin" "9 9 9"\n}\n'
                '{\n"classname" "info_spawnpoint_human"\n"origin" "nan 0 0"\n}\n')
            text = b'{\n"classname" "info_player_start"\n"origin" "4 5 6"\n}\n\0'
            with mock.patch.object(nav, 'load_raw_payload', return_value=text):
                self.assertEqual(nav.seeds(bsp, None), [(1.0, 2.0, 3.0), (4.0, 5.0, 6.0)])

    def test_triangle_collision_is_wound_from_its_front(self):
        records = {69: [(0, 0, 0, 3, 1, 0, 0, 0)], 66: [(0,)], 3: list(TRI)}
        with mock.patch.object(nav, 'collision_owners', return_value=({(0x40, 0): 1}, None)), \
                mock.patch.object(nav, 'triangle_indices', return_value=(0, 1, 2)):
            self.assertEqual(list(nav.triangles(records)), [(1, (TRI[0], TRI[2], TRI[1]))])

    def test_unknown_collision_is_an_error(self):
        with mock.patch.object(nav, 'collision_owners', return_value=({(0x20, 0): 1}, None)):
            with self.assertRaises(FormatError):
                list(nav.triangles({}))


if __name__ == '__main__':
    unittest.main()
