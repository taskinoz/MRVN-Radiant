import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tfo_address_patch as tool


def image(flags):
    data = bytearray(0x200)
    data[:2] = b'MZ'
    struct.pack_into('<I', data, 0x3C, 0x80)
    data[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<H', data, 0x80 + 24, 0x20B)
    struct.pack_into('<H', data, 0x80 + 24 + 70, flags)
    return bytes(data)


class AddressPatch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.game = Path(folder.name)
        (self.game / 'Bin').mkdir()
        self.exe = self.game / 'Bin/TFO.exe'
        self.exe.write_bytes(image(0x8160))

    def test_apply_and_revert(self):
        link = self.game / 'link.exe'
        os.link(self.exe, link)
        self.assertEqual(tool.run(self.game, 'status'), 'original')
        self.assertEqual(tool.run(self.game, 'apply'), 'patched')
        self.assertEqual(self.exe.read_bytes(), image(0x8140))
        self.assertEqual(link.read_bytes(), image(0x8160))
        self.assertEqual(tool.run(self.game, 'apply'), 'patched')
        self.assertEqual(tool.run(self.game, 'revert'), 'original')
        self.assertEqual(self.exe.read_bytes(), image(0x8160))
        self.assertEqual([p.name for p in self.exe.parent.iterdir()], ['TFO.exe'])

    def test_refuses_other_files(self):
        tool.run(self.game, 'apply')
        self.exe.write_bytes(image(0x8140) + b'new')
        with self.assertRaises(ValueError):
            tool.run(self.game, 'revert')
        with self.assertRaises(ValueError):
            tool.is_patched(b'text' * 100)


if __name__ == '__main__':
    unittest.main()
