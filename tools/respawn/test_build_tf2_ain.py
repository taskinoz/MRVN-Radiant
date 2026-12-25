import struct
import unittest

import build_tf2_ain as ain
from build_tf1_ain import Collision
from inspect_bsp import FormatError
from prop_collision import PHY_BLOCK, brush_pieces


def box(lo, hi):
    points = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    planes = []
    for axis in range(3):
        for sign, side in ((1.0, hi), (-1.0, lo)):
            normal = [0.0, 0.0, 0.0]
            normal[axis] = sign
            planes.append((tuple(normal), sign * side[axis]))
    return points, planes


def world(*boxes):
    out = Collision({}, 37)
    for lo, hi in boxes:
        points, planes = box(lo, hi)
        out.add_brush(points, planes, 1, (0, len(out.brushes)))
    return out


def navmesh(polygons, size_error=0):
    tile = struct.pack('<4s15i', b'VAND', 13, 0, 0, 0, 0, len(polygons), 0, 1, 0, 0, 0, 0, 0, 0, 0).ljust(ain.TILE_HEADER, b'\0')
    tile += bytes(12)
    for centre, flags in polygons:
        tile += bytes(28) + struct.pack('<H', flags) + bytes(6) + struct.pack('<3f', *centre)
    return struct.pack('<4sii', b'TESM', 5, 1) + bytes(40) + struct.pack('<Ii', 1, len(tile) + size_error) + tile


class ScriptNodeTests(unittest.TestCase):
    FLOOR = ((-2000, -2000, -16), (2000, 2000, 0))

    def test_polygons_are_read_in_order(self):
        polygons = [((1.0, 2.0, 3.0), 1), ((4.0, 5.0, 6.0), 3)]
        self.assertEqual(ain.polygon_centres(navmesh(polygons)), polygons)

    def test_a_cut_or_foreign_navmesh_is_refused(self):
        for data in (b'', b'TESM' + struct.pack('<ii', 8, 0), navmesh([((0, 0, 0), 1)])[:-8]):
            with self.assertRaises(FormatError):
                ain.polygon_centres(data)

    def test_nodes_land_on_the_floor(self):
        nodes = ain.script_nodes(world(self.FLOOR), [((0, 0, 12), 1), ((100, 0, 12), 1 | ain.POLYGON_DISABLED), ((200, 0, 12), 0)])
        self.assertEqual(len(nodes), 1)     # a disabled or unreachable polygon gives none
        self.assertAlmostEqual(nodes[0][2], 0.03125, places=3)

    def test_no_floor_or_no_room_gives_no_node(self):
        self.assertEqual(ain.script_nodes(world(((0, 0, -9000), (1, 1, -8999))), [((0, 0, 0), 1)]), [])
        blocked = world(self.FLOOR, ((-200, -200, 100), (200, 200, 150)))
        self.assertEqual(ain.script_nodes(blocked, [((0, 0, 0), 1)]), [])

    def test_the_dropped_box_is_half_the_titans_height(self):
        # From 117.5 to 235 above the polygon: a ceiling at 240 does not matter (retail mp_rise).
        self.assertEqual(len(ain.script_nodes(world(self.FLOOR, ((-200, -200, 240), (200, 200, 300))), [((0, 0, 0), 1)])), 1)

    def test_titanfall_needs_open_sky(self):
        roofed = world(self.FLOOR, ((-500, -500, 600), (500, 500, 616)))
        bits = ain.data_bits(roofed, [(0.0, 0.0, 0.03125), (1500.0, 0.0, 0.03125)], [])
        self.assertEqual([b >> ain.TITAN_BITS & 0xff for b in bits], [0, 0xff])
        self.assertTrue(all(b >> shift & 0xff == 0xff for b in bits for shift in ain.DOGFIGHT_BITS))

    def test_a_hardpoint_blocks_titanfall(self):
        hardpoint = {'classname': 'info_hardpoint', 'origin': (0.0, 0.0, 100.0)}
        self.assertEqual(ain.data_bits(world(self.FLOOR), [(0.0, 0.0, 0.03125)], [hardpoint])[0] >> ain.TITAN_BITS & 0xff, 0)


class GraphTests(unittest.TestCase):
    def test_round_trip(self):
        nodes, bits = [(1.0, 2.0, 3.0), (-4.0, 5.5, 6.0)], [0xffff000000, 0xffffff0000]
        graph = ain.read_graph(ain.serialize(30, 0, nodes, bits))
        self.assertEqual((graph['revision'], graph['trailer'], graph['nodes'], graph['hints']), (30, 21, [], ()))
        self.assertEqual(graph['script_nodes'], [(*n, b) for n, b in zip(nodes, bits)])

    def test_every_byte_is_checked(self):
        data = ain.serialize(1, 0, [(0.0, 0.0, 0.0)], [1])
        for bad in (data + b'\0', data[:-1], struct.pack('<I', 54) + data[4:]):
            with self.assertRaises(ValueError):
                ain.read_graph(bad)


class PropBrushTests(unittest.TestCase):
    def test_stored_planes_and_points(self):
        points, planes = box((-1, -1, 0), (1, 1, 2))
        body = b''.join(struct.pack('<4f', *n, d) for n, d in planes)
        body += struct.pack('<6f4B', *([0.0] * 6), 0, 1, 0, 1)
        body += b''.join(struct.pack('<3f', *p) for p in points)
        head = bytearray(PHY_BLOCK + 8)
        struct.pack_into('<4si', head, 0, b'IDST', 53)
        struct.pack_into('<2i', head, PHY_BLOCK, len(head), 1)
        data = bytes(head) + struct.pack('<5i', 6, 6, 1, 8, 20) + body
        (found, sides, edges), = brush_pieces(data)
        self.assertEqual(found, [tuple(map(float, p)) for p in points])
        self.assertEqual(sides, [(n, float(d)) for n, d in planes])
        self.assertEqual(edges, [(0, 1)])


if __name__ == '__main__':
    unittest.main()
