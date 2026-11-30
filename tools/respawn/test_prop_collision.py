"""Static prop collision tests on synthetic models."""
import itertools
import struct
import tempfile
import unittest
from pathlib import Path

import prop_collision as pc
from inspect_bsp import FormatError


def volume(found):
    return sum(pc.dot(a, pc.cross(b, c)) for _, (a, b, c) in found) / 6


def cube_block(size):
    """A map-collision block holding one cube."""
    points = [tuple(size * v for v in p) for p in itertools.product((0, 1), repeat=3)]
    sides = [(k, v) for k in range(3) for v in (0, 1)]
    planes = [tuple((1 if v else -1) if a == k else 0 for a in range(3)) + (size * v if v else 0,) for k, v in sides]
    on = [{s for s, (k, v) in enumerate(sides) if p[k] == size * v} for p in points]
    edges = []
    for a, b in itertools.combinations(range(8), 2):
        shared = sorted(on[a] & on[b])
        if len(shared) == 2:
            edges.append((shared, (a, b)))
    data = b''.join(struct.pack('<4f', *p) for p in planes)
    data += b''.join(struct.pack('<6f4B', *points[v[0]], *pc.sub(points[v[1]], points[v[0]]), *s, *v) for s, v in edges)
    data += b''.join(struct.pack('<3f', *p) for p in points)
    return struct.pack('<5i', 6, 6, len(edges), 8, 20) + data


def header(version):
    return bytearray(struct.pack('<4si', b'IDST', version) + bytes(0x2cc - 8))


def mdl(tree=True, brushes=True):
    data = header(53)
    if tree:
        struct.pack_into('<4i', data, pc.PERTRI, len(data), 0, 1, 3)
        data += struct.pack('<i6f8i', 2, 0, 0, 0, 10, 10, 10, *[0] * 8)
        data += struct.pack('<6Hi', *[0] * 6, 0) + struct.pack('<4H', 0, 1, 2, 22) + bytes(8 * 11)
        data += struct.pack('<9H', 0, 0, 65535, 0, 65535, 65535, 65535, 0, 65535)  # clockwise from above
    if brushes:
        struct.pack_into('<2i', data, pc.PHY_BLOCK, len(data), 1)
        data += cube_block(10)
    return bytes(data)


def rmdl(kind):
    """Two BVHs: an empty detailed one and one polygon of the given leaf kind."""
    data = header(54)
    root = len(data)
    struct.pack_into('<I', data, pc.APEX_BVH, root)
    node, leaf = 16 + 64 + 4, 16 + 64 + 4 + 128
    data += struct.pack('<4i', 80, 0, 0, 2)
    for first in (0, 1):
        data += struct.pack('<4i4f', 1, node + 64 * first, leaf + 8, leaf, 5, 0, 0, 1 / 65536)
    data += struct.pack('<I', 0x1)
    data += bytes(48) + struct.pack('<4I', 0, 0, 0x11, 0x11)
    data += bytes(48) + struct.pack('<4I', 0, 0, 0x10 | kind, 0x11)
    bits = 11 if kind in (4, 5) else 10
    data += struct.pack('<2I', 0, 1 << bits + 9)
    data += struct.pack('<9h', 0, 0, 0, 0, 8, 0, 8, 0, 0)  # clockwise from above
    return bytes(data)


class PropCollisionTests(unittest.TestCase):
    def test_brushes_win_over_the_triangle_tree(self):
        shape, found = pc.model_collision(mdl())
        self.assertEqual((shape, len(found)), ('brushes', 12))
        self.assertAlmostEqual(volume(found), 1000)

    def test_triangle_tree_without_brushes_is_flipped_to_face_out(self):
        shape, found = pc.model_collision(mdl(brushes=False))
        self.assertEqual((shape, len(found)), ('triangles', 1))
        a, b, c = found[0][1]
        self.assertGreater(pc.cross(pc.sub(b, a), pc.sub(c, a))[2], 0)

    def test_model_without_collision(self):
        self.assertEqual(pc.model_collision(mdl(False, False)), ('none', []))

    def test_apex_uses_the_last_bvh(self):
        shape, found = pc.model_collision(rmdl(5))
        self.assertEqual(shape, 'bvh')
        self.assertEqual(found, [(1, ((5, 0, 0), (13, 0, 0), (5, 8, 0)))])
        quad = pc.model_collision(rmdl(7))[1]
        self.assertEqual(len(quad), 2)

    def test_unknown_leaves_and_truncation_are_errors(self):
        with self.assertRaises(FormatError):
            pc.model_collision(rmdl(10))
        with self.assertRaises(FormatError):
            pc.model_collision(mdl()[:-4])
        with self.assertRaises(FormatError):
            pc.model_collision(b'IDST' + struct.pack('<i', 48) + bytes(800))

    def test_placement_turns_scales_and_moves(self):
        world = pc.placement((0, 90, 0), (100, 0, 5), 2)
        for got, want in zip(world((1, 0, 3)), (100, 2, 11)):
            self.assertAlmostEqual(got, want)

    def test_lump_and_model_lookup(self):
        name = b'models/props/Crate.mdl'.ljust(128, b'\0')
        prop = struct.pack('<7fH', 1, 2, 3, 0, 0, 0, 1, 0) + bytes(34)
        lump = struct.pack('<I4sHHII', 1, b'prps', 0, 13, 0, 0) + struct.pack('<I', 1) + name + struct.pack('<3I', 1, 1, 0) + prop
        props = pc.game_lump_props(lump)
        self.assertEqual((props[0]['model'], props[0]['origin']), ('models/props/Crate.mdl', (1, 2, 3)))
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'any').mkdir()
            (Path(folder) / 'any/crate.mdl').write_bytes(mdl())
            models = pc.Models([folder])
            found = list(models.placed(props[0], 0xeb0280))
            self.assertEqual((len(found), found[0][0]), (12, 0xeb0280))
            self.assertEqual(models.missing, set())
            self.assertEqual(models.triangles('models/none.mdl'), [])
            self.assertEqual(models.missing, {'models/none.mdl'})


if __name__ == '__main__':
    unittest.main()
