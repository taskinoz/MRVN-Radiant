"""Original synthetic shader containers; no game shaders and no compiler needed."""
from pathlib import Path
import struct
import tempfile
import unittest

from build_tf1_shader import pack, shader_issues, unpack
from tf1_assets import material_files


def dxbc(kind, body=b''):
    """A DXBC container with one program chunk: KIND 0 is a pixel shader, 1 a vertex shader."""
    chunk = b'SHEX' + struct.pack('<III', 8 + len(body), kind << 16 | 0x40, 2) + body
    size = 36 + len(chunk)
    return b'DXBC' + bytes(16) + struct.pack('<IIII', 1, size, 1, 36) + chunk


class ShaderFileTests(unittest.TestCase):
    def test_round_trip_and_layout(self):
        shaders = [dxbc(0), dxbc(0, b'abcd')]
        data = pack(shaders)
        self.assertEqual(unpack(data), dict(enumerate(shaders)))
        self.assertEqual(struct.unpack_from('<iii', data), (6, 2, 2))
        self.assertEqual(struct.unpack_from('<II', data, 36), (0xffffffff, len(data)))

    def test_bad_files(self):
        data = pack([dxbc(0)])
        self.assertEqual(shader_issues('glow_ps40', data), [])
        self.assertEqual(shader_issues('glow_vs40', data), ['holds a ps shader'])
        self.assertTrue(shader_issues('Glow', data))
        for broken in (b'', b'DXBC', data[:-4], data + b'x', bytes([5]) + data[1:]):
            self.assertTrue(shader_issues('glow_ps40', broken), broken[:8])
        packed = bytearray(data)
        packed[51] = packed[51] & 0x3f | 0x40  # another way of packing the block
        self.assertEqual(shader_issues('glow_ps40', bytes(packed)), ['compressed .vcs block'])
        with self.assertRaises(ValueError):
            pack([b'not a shader'])

    def test_materials_bring_their_shaders(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'materials').mkdir()
            (root / 'shaders/fxc').mkdir(parents=True)
            (root / 'materials/a.vmt').write_text('screenspace_general { "$pixshader" "Glow" }')
            (root / 'shaders/fxc/glow_ps40.vcs').write_bytes(pack([dxbc(0)]))
            self.assertEqual(sorted(material_files(root, ['a'])['files']),
                             ['materials/a.vmt', 'shaders/fxc/glow_ps40.vcs'])


if __name__ == '__main__':
    unittest.main()
