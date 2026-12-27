"""Season 30 prop conversion tests on synthetic data."""
import struct
import unittest
from types import SimpleNamespace

import flowstate_props as fp
from inspect_bsp import FormatError


def s3_bvh():
    """One header, two surfaces, one content mask; each payload is 64 bytes of its own value."""
    props, masks, names = 48, 64, 68
    data = struct.pack('<4i', masks, props, names, 1) + struct.pack('<4i4f', 1, 256, 128, 192, 1, 2, 3, 4)
    data += struct.pack('<H2Bi', 0x10, 69, 0, 0) + struct.pack('<H2Bi', 0, 22, 0, 0) + struct.pack('<i', 2) + b'\0'
    data += bytes(128 - len(data))
    return data + b'\1' * 64 + b'\2' * 64 + b'\3' * 64


class FlowstateProps(unittest.TestCase):
    def test_vertex_group(self):
        mesh = lambda n: (bytes([n]) * 20 * n, n, 20, fp.VERTEX_FLAGS, struct.pack('<3H', 0, 1, 2), 1)  # noqa: E731
        data = fp.vertex_group([(0, [mesh(3), None]), (50, [mesh(4), mesh(5)])])
        self.assertEqual(struct.unpack_from('<4BI', data), (0, 2, 0, 3, 4))
        seen = []
        for level in range(2):
            at = 8 + 8 * level
            count, _, number, _, offset = struct.unpack_from('<4BI', data, at)
            self.assertEqual((count, number), (2, level))
            for m in range(count):
                head = at + 4 + offset + 48 * m
                flags, vertices, stride, bones, index, kinds, vertex, size = struct.unpack_from('<QI2H4I', data, head)
                if not flags:
                    continue
                seen.append(vertices)
                self.assertEqual((flags, stride, bones, kinds), (fp.VERTEX_FLAGS, 20, 1, 3 | 1 << 28))
                self.assertEqual(data[head + 16 + index:head + 22 + index], struct.pack('<3H', 0, 1, 2))
                self.assertEqual(data[head + 24 + vertex:head + 24 + vertex + size], bytes([vertices]) * 20 * vertices)
                self.assertEqual((head + 24 + vertex) % 16, 0)
        self.assertEqual(seen, [3, 4, 5])

    def test_position(self):
        word, = struct.unpack('<Q', fp.pack_position(struct.pack('<3f', -1024, 0.5, 100.25), 0))
        self.assertEqual((word & 0x1fffff, word >> 21 & 0x1fffff, word >> 42), (0, int(1024.5 * 1024), int(2148.25 * 1024)))
        with self.assertRaises(FormatError):
            fp.pack_position(struct.pack('<3f', 1025, 0, 0), 0)

    def test_pack_vertices(self):
        vertex = struct.pack('<3f12s', 1.5, -2, 3, b'normal and u')
        vg = bytearray(0x150 + 72)
        for at, value in ((0x20, (0x150, 1)), (0x40, (0x150 + 72, 48))):
            struct.pack_into('<2Q', vg, at, *value)
        struct.pack_into('<Ii', vg, 0, fp.VG_MAGIC, 1)
        struct.pack_into('<Q3I', vg, 0x150, fp.VERTEX_FLAGS - 1, 0, 24, 2)
        out = fp.pack_vertices(bytes(vg) + 2 * vertex + b'tail')
        self.assertEqual(struct.unpack_from('<Q3I', out, 0x150), (fp.VERTEX_FLAGS, 0, 20, 2))
        self.assertEqual(struct.unpack_from('<Q', out, 0x48)[0], 40)
        self.assertEqual(out[0x198:], 2 * (fp.pack_position(vertex, 0) + vertex[12:]) + bytes(8) + b'tail')  # nothing else moves
        self.assertEqual(fp.pack_vertices(out), out)
        with self.assertRaises(FormatError):
            fp.pack_vertices(bytes(vg) + vertex)

    def test_collision(self):
        data = fp.collision(SimpleNamespace(rmdl=b'xxxx' + s3_bvh(), bvh=4, name='mdl/x.rmdl'))
        masks, props, names, count, kind, nodes, verts, leaves, table, arrays, surfaces, _ = struct.unpack_from('<9i2BH', data)
        self.assertEqual((masks, props, names, count, kind, arrays, surfaces), (72, 56, 76, 1, 1, 1, 2))
        self.assertEqual(struct.unpack_from('<4f', data, 40), (1, 2, 3, 4))
        self.assertEqual([struct.unpack_from('<H2Bi', data, props + 8 * i) for i in range(2)], [(0x10, 0, 0, 0), (0, 1, 0, 0)])
        self.assertEqual([struct.unpack_from('<2BH', data, table + 4 * i) for i in range(2)], [(69, 69, 0), (22, 22, 0)])
        self.assertEqual(struct.unpack_from('<i', data, masks), (2,))
        for at, value in ((verts, 1), (leaves, 2), (nodes, 3)):
            self.assertEqual(data[at:at + 64], bytes([value]) * 64)
        self.assertEqual(nodes % 64, 0)

    def test_strings_have_even_offsets(self):
        w = fp.Writer()
        for field, value in ((0, 'a'), (2, 'bc'), (4, 'a')):
            w.text(field, 0, value)
        w.flush()
        offsets = struct.unpack_from('<3H', w.data)
        self.assertTrue(all(o % 2 == 0 for o in offsets))
        self.assertEqual(offsets[0], offsets[2])

    def test_errors(self):
        with self.assertRaises(FormatError):
            fp.S3Model(b'IDST' + bytes(600), bytes(300))
        for name in ('mdl/X.rmdl', 'models/x.rmdl', 'mdl/x.mdl'):
            with self.assertRaises(FormatError):
                fp.read_files({name: 'x.rmdl'}, None)


if __name__ == '__main__':
    unittest.main()
