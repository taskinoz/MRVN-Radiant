import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tfo_physics_patch as tool

STOCK = b'MZ' + b'code' * 8 + tool.STOCK + b'more'


class PhysicsPatch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.game = Path(folder.name)
        (self.game / 'Bin').mkdir()
        self.dll = self.game / 'Bin/vphysics.dll'
        self.dll.write_bytes(STOCK)

    def test_apply_and_revert(self):
        link = self.game / 'link.dll'
        os.link(self.dll, link)
        self.assertEqual(tool.run(self.game, 'status'), 'original')
        self.assertEqual(tool.run(self.game, 'apply'), 'patched')
        data = self.dll.read_bytes()
        self.assertEqual(len(data), len(STOCK))
        self.assertEqual(sum(a != b for a, b in zip(data, STOCK)), 4)
        self.assertEqual(link.read_bytes(), STOCK)
        self.assertEqual(self.dll.with_name('vphysics.dll.mrvn-original').read_bytes(), STOCK)
        self.assertEqual(tool.run(self.game, 'apply'), 'patched')
        self.assertEqual(tool.run(self.game, 'revert'), 'original')
        self.assertEqual(self.dll.read_bytes(), STOCK)
        self.assertEqual([p.name for p in self.dll.parent.iterdir()], ['vphysics.dll'])

    def test_refuses_other_files(self):
        for data in (b'MZ' + b'code' * 8, STOCK + tool.FIXED, STOCK[2:]):
            self.dll.write_bytes(data)
            with self.assertRaises(ValueError):
                tool.run(self.game, 'apply')
            self.assertEqual(self.dll.read_bytes(), data)


if __name__ == '__main__':
    unittest.main()
