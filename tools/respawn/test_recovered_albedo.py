import tempfile
import unittest
from pathlib import Path

import recovered_albedo as ra


class RecoveredAlbedoTest(unittest.TestCase):
    def test_candidates(self):
        self.assertEqual(list(ra.candidates('world/concrete/dam_concrete_01_dirty_bm')),
                         ['world/concrete/dam_concrete_01_dirty_bm', 'world/concrete',
                          'world/concrete/dam_concrete_01_dirty_bm', 'world/concrete/dam_concrete_01_dirty',
                          'world/concrete/dam_concrete_01', 'world/concrete/dam_concrete'])
        self.assertIn('world/s2s/s2s_painted_metal_bulletholes_01',
                      list(ra.candidates('world/s2s/s2s_painted_metal_01_bullets_bm')))

    def test_match_and_uses(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / 'model_0.obj').write_text('v 0 0 0\nusemtl World/A/b_01_bm\nf 1 1 1\nf 1 1 1\nusemtl x/y\nf 1 1 1\n')
            uses = ra.material_uses(d)
            self.assertEqual(uses, {'world/a/b_01_bm': 2, 'x/y': 1})
            tex = d / 'tex/texture/world/a'
            tex.mkdir(parents=True)
            (tex / 'b_01_col.png').write_bytes(b'')
            found = ra.colour_textures([d / 'tex'])
            self.assertIn('world/a/b_01', found)
            self.assertEqual(ra.match('world/a/b_01_bm', found, {}), found['world/a/b_01'])
            self.assertIsNone(ra.match('x/y', found, {}))

    def test_specular_reflectance(self):
        try:
            import numpy as np
            from PIL import Image
        except ImportError:
            self.skipTest('needs numpy and Pillow')
        with tempfile.TemporaryDirectory() as d:
            col, spc, bare = Path(d) / 'm_col.png', Path(d) / 'm_spc.png', Path(d) / 'n_col.png'
            level = lambda v: round(255 * v ** (1 / 2.2))
            for path, v in ((col, .1), (spc, .5), (bare, .1)):
                Image.fromarray(np.full((8, 8, 3), level(v), np.uint8)).save(path)
            self.assertAlmostEqual(ra.reflectance(col)[0], .1, delta=.005)
            self.assertAlmostEqual(ra.reflectance(col, True)[0], .6, delta=.01)
            self.assertAlmostEqual(ra.reflectance(bare, True)[0], .14, delta=.005)


if __name__ == '__main__':
    unittest.main()
