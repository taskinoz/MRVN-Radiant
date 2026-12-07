"""Synthetic tests for build_tf1_ain.py; no retail or engine-built graphs needed."""
import math
import struct
import unittest

from build_tf1_ain import (Collision, HULLS, ZONE_INVALID, ZONE_SOLO, generate, prune, read_graph,
                           serialize)


def world(boxes, contents=1):
    """CM_* records for axial brushes given as (mins, maxs)."""
    brushes, sets = [], []
    for i, (lo, hi) in enumerate(boxes):
        origin = [(a + b) / 2 for a, b in zip(lo, hi)]
        extents = [(b - a) / 2 for a, b in zip(lo, hi)]
        brushes.append((*origin, 0, 0, i, *extents, 0))
        sets.append((0, 1, (i << 8) | 0))
    return Collision({85: [(1.0, 0, 0, 1, 1, 0, 0)], 91: [(contents,)], 87: sets, 89: [], 92: brushes,
                      93: [], 1: []})


def nodes(points):
    return [{'origin': tuple(map(float, p)), 'yaw': 0.0} for p in points]


# The engine-built changed-pillar fixture (mp_ares_nav_64d4ee22): floor slab,
# pillar and eight nodes, with the links and hull flags R1Delta wrote.
FLOOR = ((-768, -512, -32), (768, 512, 0))
PILLAR = ((-80, -160, 0), (80, 160, 192))
POINTS = [(-400, 0, 8), (-256, -288, 8), (0, -288, 8), (256, -288, 8),
          (400, 0, 8), (-256, 256, 8), (0, 256, 8), (256, 256, 8)]
ENGINE_LINKS = [(0, 1, [1] * 5), (0, 2, [1, 1, 1, 1, 0]), (0, 5, [1] * 5), (0, 6, [1, 1, 0, 1, 0]),
                (1, 2, [1] * 5), (1, 5, [1] * 5), (2, 3, [1] * 5), (2, 4, [1, 1, 1, 1, 0]),
                (3, 4, [1] * 5), (3, 7, [1] * 5), (4, 6, [1, 1, 0, 1, 0]), (4, 7, [1] * 5),
                (5, 6, [1] * 5), (6, 7, [1] * 5)]


class SweepTests(unittest.TestCase):
    def test_point_and_box_sweeps(self):
        w = world([((0, -64, 0), (32, 64, 128))])
        self.assertAlmostEqual(w.sweep((-100, 0, 10), (100, 0, 10)), 0.5, places=3)
        self.assertEqual(w.sweep((-100, 100, 10), (100, 100, 10)), 1.0)
        # A 16-unit box clips the corner the point misses.
        self.assertLess(w.sweep((-100, 70, 10), (100, 70, 10), (-16, -16, 0), (16, 16, 72)), 1.0)
        self.assertEqual(w.sweep((-100, 70, 10), (100, 70, 10)), 1.0)
        self.assertEqual(w.sweep((10, 0, 10), (10, 0, 10)), 0.0)   # starts inside

    def test_non_blocking_contents_are_ignored(self):
        w = world([((0, -64, 0), (32, 64, 128))], contents=0x10000)   # player clip only
        self.assertEqual(w.brushes, [])


class GraphTests(unittest.TestCase):
    def test_engine_built_fixture_links(self):
        graph = generate(nodes(POINTS), world([FLOOR, PILLAR]))
        self.assertEqual(graph['links'], ENGINE_LINKS)
        self.assertEqual(graph['warnings'], [])
        self.assertEqual([count for _, count in graph['zones']], [1] * 5)
        # Hull 0 sits 0.13125 above the floor: the engine-built offset -7.86875.
        data = serialize(6, 1916430116, graph)
        parsed = read_graph(data)
        self.assertAlmostEqual(parsed['nodes'][0][4], -7.86875, places=5)
        self.assertEqual([round(v - parsed['nodes'][0][4], 3) for v in parsed['nodes'][0][4:9]],
                         [0.0, 20.0, 38.0, 0.0, 0.0])
        self.assertEqual(parsed['crc'], 1916430116)
        self.assertEqual(parsed['trailer'], 19)
        self.assertEqual([l[:2] for l in parsed['links']], [l[:2] for l in ENGINE_LINKS])

    def test_clusters_and_cluster_links(self):
        graph = generate(nodes(POINTS), world([FLOOR, PILLAR]))
        parsed = read_graph(serialize(6, 0, graph))
        owner = [n[21] for n in parsed['nodes']]
        for index, group in enumerate(parsed['clusters']):
            self.assertTrue(all(owner[n] == index for n in group['nodes']))
            centre = [sum(POINTS[n][k] for n in group['nodes']) / len(group['nodes']) for k in range(3)]
            self.assertTrue(all(abs(a - b) < 1e-3 for a, b in zip(centre, group['centre'])))
        for a, b, dist, *_ in parsed['cluster_links']:
            self.assertAlmostEqual(dist, math.dist(parsed['clusters'][a]['centre'], parsed['clusters'][b]['centre']),
                                   places=2)
            self.assertIn(parsed['cluster_links'].index((a, b, dist, *_)), parsed['clusters'][a]['links'])

    def test_wall_splits_zones_and_unusable_nodes(self):
        wall = ((-16, -512, 0), (16, 512, 256))
        ceiling = ((500, -100, 100), (700, 100, 132))
        points = [(-200, 0, 8), (-100, 0, 8), (100, 0, 8), (200, 0, 8), (0, 0, 300), (600, 0, 8)]
        graph = generate(nodes(points), world([FLOOR, wall, ceiling]))
        crossing = [l for l in graph['links'] if (points[l[0]][0] < 0) != (points[l[1]][0] < 0)]
        self.assertEqual(crossing, [])
        human, titan = graph['zones'][0][0], graph['zones'][len(HULLS) - 1][0]
        self.assertEqual(graph['zones'][0][1], 2)
        self.assertEqual(human[0], human[1])
        self.assertNotEqual(human[1], human[2])
        self.assertEqual(human[2], human[5])               # walks under the 100-unit ceiling
        self.assertEqual(titan[5], ZONE_INVALID)           # a 235-unit titan does not fit there
        self.assertEqual(graph['nodes'][4]['floor'], 256.0)
        self.assertEqual(human[4], ZONE_SOLO)              # the wall top has no walkable way down

    def test_node_without_floor_warns(self):
        graph = generate(nodes([(0, 0, 8), (5000, 0, 8)]), world([FLOOR]))
        self.assertEqual(len(graph['warnings']), 1)
        self.assertEqual(graph['zones'][0][0][1], ZONE_INVALID)

    def test_prune_keeps_per_hull_connectivity(self):
        pos = [(0, 0, 0), (100, 10, 0), (200, 0, 0)]
        links = [(0, 1, [1, 1, 1, 1, 1]), (0, 2, [1, 1, 1, 1, 1]), (1, 2, [1, 1, 1, 1, 0])]
        # The detour lacks hull 4, so the long link stays.
        self.assertEqual(prune(pos, links), links)
        links[2] = (1, 2, [1] * 5)
        self.assertEqual(prune(pos, links), [links[0], links[2]])

    def test_read_graph_rejects_trailing_and_truncated_data(self):
        data = serialize(6, 0, generate(nodes(POINTS), world([FLOOR, PILLAR])))
        with self.assertRaisesRegex(ValueError, 'after the AIN trailer'):
            read_graph(data + b'\0')
        with self.assertRaisesRegex(ValueError, 'truncated'):
            read_graph(data[:-3])
        with self.assertRaisesRegex(ValueError, 'version'):
            read_graph(struct.pack('<I', 57) + data[4:])


if __name__ == '__main__':
    unittest.main()
