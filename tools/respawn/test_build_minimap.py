import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

import build_minimap as m
import stage_r5_map
from build_tf1_package import vtf_issues
from inspect_bsp import FormatError
from tf1_materials import vtf_mips


def floor(x0, y0, x1, y1, z):
    """Two triangles facing up, clockwise from above like the game's."""
    a, b, c, d = (x0, y0, z), (x0, y1, z), (x1, y1, z), (x1, y0, z)
    return [(a, b, c), (a, c, d)]


def world(*floors):
    return np.array([t for f in floors for t in floor(*f)], float)


class MinimapTests(unittest.TestCase):
    def test_only_surfaces_facing_up_are_drawn(self):
        ground = world((0, 0, 512, 512, 0))
        ceiling = world((0, 0, 512, 512, 300))[:, ::-1]
        faces, normal = m.upward(np.concatenate((ground, ceiling)))
        self.assertEqual(len(faces), 2)
        np.testing.assert_allclose(normal, [(0, 0, 1)] * 2)

    def test_the_highest_surface_wins_and_large_triangles_have_no_seam(self):
        tris = world((0, 0, 100, 100, 5), (20, 20, 40, 40, 50))
        depth, value = m.raster(tris[:, :, :2], tris[:, :, 2], np.array([1, 1, 2, 2.]), 100, 100)
        self.assertTrue(np.isfinite(depth).all())
        self.assertEqual(depth[30, 30], 50)
        self.assertEqual((value == 2).sum(), 400)
        self.assertEqual(depth[60, 30], 5)

    def test_north_is_up_and_west_is_left(self):
        tris = world((0, 0, 1024, 1024, 0), (0, 768, 256, 1024, 400))  # a block in the north west
        image = np.asarray(m.draw(tris, (0, 1024, 1024), 64)).astype(int)
        self.assertGreater(image[8, 8].sum(), image[8, 56].sum() + 100)
        self.assertGreater(image[8, 8].sum(), image[56, 8].sum() + 100)

    def test_the_area_leaves_out_a_sky_room_and_distant_scenery(self):
        play, sky = (0, 0, 4096, 2048, 0), (12000, 12000, 13000, 13000, 0)
        left, top, size = m.playable(world(play, sky), [(200, 200, 0), (3900, 1900, 0)])
        self.assertAlmostEqual(size, 4096, delta=2 * m.CELL)
        self.assertAlmostEqual(left, 0, delta=m.CELL)
        self.assertAlmostEqual(top, 1024 + 2048, delta=m.CELL)
        left, top, size = m.playable(world((-15000, -15000, 15000, 15000, 0)), [(0, 0, 0)])
        self.assertAlmostEqual(size, 2 * m.MARGIN)
        with self.assertRaises(FormatError):
            m.playable(world(play), [])

    def test_a_roof_over_the_whole_map_is_left_out(self):
        ground, block, roof = (0, 0, 1024, 1024, 0), (0, 0, 256, 256, 100), (-64, -64, 1088, 1088, 600)
        area, points = (0, 1024, 1024), [(500, 500, 8)]
        self.assertEqual(len(m.below_roof(world(ground, block, roof), area, points)), 4)
        self.assertEqual(len(m.below_roof(world(ground, block), area, points)), 4)  # the ground itself stays
        self.assertEqual(len(m.below_roof(world(ground, (0, 0, 400, 400, 600)), area, points)), 4)  # and a building

    def test_overview_text_of_each_game(self):
        text = m.overview('mp_x', (-2048, 1024, 4096), 37)
        self.assertIn('minimap overviews\\mp_x', text)
        self.assertIn('pos_x -2048\n\tpos_y 1024\n\tscale 4\n', text)
        self.assertIn('scale 1\n', m.overview('mp_x', (0, 0, 4096), 47))
        self.assertIn('material vgui/minimaps/mp_x\n', m.overview('mp_x', (0, 0, 1024), 29))

    def test_vtf_has_a_retail_shaped_header(self):
        data = m.vtf(Image.new('RGB', (64, 64), (200, 100, 50)))
        self.assertEqual(vtf_issues(data), [])
        fmt, width, height, levels = vtf_mips(data)
        self.assertEqual((fmt, width, height, len(levels)), (13, 64, 64, 7))
        self.assertEqual([len(raw) for _, _, raw in levels], [2048, 512, 128, 32, 8, 8, 8])

    def test_stager_refuses_a_minimap_of_another_level(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, 'no minimap of mp_mrvn_x'):
                stage_r5_map.build_package(Path(folder) / 'a.bsp', Path(folder) / 'out', 'mp_mrvn_x', minimap=Path(folder))
            with self.assertRaisesRegex(ValueError, 'RePak'):
                stage_r5_map.build_package(Path(folder) / 'a.bsp', Path(folder) / 'out', 'mp_mrvn_x', loadscreen='x.png')


if __name__ == '__main__':
    unittest.main()
