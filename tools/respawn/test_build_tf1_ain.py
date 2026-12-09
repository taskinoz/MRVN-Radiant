"""Synthetic tests for build_tf1_ain.py; no retail or engine-built graphs needed."""
import math
import struct
import unittest

from build_tf1_ain import (FLOOR_EPSILON, Collision, HULLS, ZONE_INVALID, ZONE_SOLO, add_props, angle_matrix,
                           find_nodes, generate, ground_move, hull_mask, neighbours, place, read_graph, serialize)


def world(boxes, contents=1, cells=None):
    """CM_* records for axial brushes given as (mins, maxs); CONTENTS is one value or one per box.
    CELLS, if given, is CM_GRID_CELLS (the 1x1 grid's cell, then one per BSP model)."""
    per_box = contents if isinstance(contents, (list, tuple)) else [contents] * len(boxes)
    brushes, sets = [], []
    for i, (lo, hi) in enumerate(boxes):
        origin = [(a + b) / 2 for a, b in zip(lo, hi)]
        extents = [(b - a) / 2 for a, b in zip(lo, hi)]
        brushes.append((*origin, 0, 0, i, *extents, 0))
        sets.append((0, 1, (i << 8) | i))
    records = {85: [(1.0, 0, 0, 1, 1, 0, 0)], 91: [(c,) for c in per_box], 87: sets, 89: [], 92: brushes,
               93: [], 1: []}
    if cells is not None:
        records[86] = cells
    return Collision(records)


def slope(angle):
    """One world brush whose top is a plane through the origin rising ANGLE degrees along +x."""
    w = world([((-256, -256, -512), (256, 256, 512))])
    lo, hi, planes = w.brushes[0]
    a = math.radians(angle)
    w.brushes[0] = (lo, hi, planes + [((-math.sin(a), 0.0, math.cos(a)), 0.0)])
    w.sky[0] = w.sky[0] + [False]
    return w


def cube_piece(half):
    """A PHY-style convex piece: an axial cube's points, outward planes and edges."""
    points = [(x, y, z) for x in (-half, half) for y in (-half, half) for z in (0.0, 2 * half)]
    planes = [((1.0, 0.0, 0.0), half), ((-1.0, 0.0, 0.0), half), ((0.0, 1.0, 0.0), half),
              ((0.0, -1.0, 0.0), half), ((0.0, 0.0, 1.0), 2 * half), ((0.0, 0.0, -1.0), 0.0)]
    edges = [(a, b) for a in range(8) for b in range(a + 1, 8)
             if sum(points[a][k] != points[b][k] for k in range(3)) == 1]
    return points, planes, edges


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

    def test_hull_rests_on_a_slope_like_a_capsule(self):
        for angle in (15, 30, 50):
            w = slope(angle)
            t = w.trace((0, 0, 100), (0, 0, -50), (-16, -16, 0), (16, 16, 72))
            # The engine's offsets: 16 * (sec - 1) above the floor under the centre.
            self.assertAlmostEqual(t['end'][2], 16 * (1 / math.cos(math.radians(angle)) - 1), delta=0.05)
            w.rounded = False      # script traces sweep a box, which rests on its corner
            t = w.trace((0, 0, 100), (0, 0, -50), (-16, -16, 0), (16, 16, 72))
            self.assertAlmostEqual(t['end'][2], 16 * math.tan(math.radians(angle)), delta=0.05)

    def test_steep_link_climbs_past_the_step_height(self):
        # 16 units along a 50-degree ramp rise 19; CheckStep's climb is 18. On a steep
        # link the engine keeps the partial climb, so the walk still succeeds.
        w = slope(50)
        hull = HULLS[0]
        rest = 16 * (1 / math.cos(math.radians(50)) - 1) + FLOOR_EPSILON
        rise = math.tan(math.radians(50))
        a, b = (-64.0, 0.0, -64 * rise + rest), (64.0, 0.0, 64 * rise + rest)
        mask = hull_mask(hull[0], hull[1])
        self.assertTrue(ground_move(w, a, b, hull, mask))
        self.assertTrue(ground_move(w, b, a, hull, mask))

    def test_box_grazing_an_edge_is_blocked(self):
        # A 16-unit box passing a brush corner at exactly 16*sqrt(2): the float32 engine
        # meets it (e1m1: two diagonals past door frames that TFO did not link).
        w = world([((0, -100, -50), (100, 0, 50))])
        hull = ((-16, -16, 0), (16, 16, 32))
        self.assertLess(w.trace((-30, 2, 0), (-2, 30, 0), *hull)['fraction'], 1.0)
        self.assertEqual(w.trace((-31, 2, 0), (-3, 30, 0), *hull)['fraction'], 1.0)

    def test_stacked_nodes_need_the_final_height_check(self):
        w = world([FLOOR])
        hull = HULLS[0]
        self.assertFalse(ground_move(w, (0, 0, FLOOR_EPSILON), (0, 0, 144 + FLOOR_EPSILON), hull, hull_mask(*hull[:2])))
        self.assertTrue(ground_move(w, (0, 0, FLOOR_EPSILON), (0, 0, 10 + FLOOR_EPSILON), hull, hull_mask(*hull[:2])))

    def test_floor_slice_lands_under_a_ceiling_but_not_beside_a_wall(self):
        # InitGroundNodePosition drops a 16-unit slice of each hull from 1 above the node.
        w = world([FLOOR, ((-100, -100, 40), (100, 100, 64)), ((300, -100, 0), (400, 100, 200))])
        points = nodes([(0, 0, 8), (290, 0, 8)])
        place(points, w, [])
        self.assertAlmostEqual(points[0]['offsets'][0], -8 + FLOOR_EPSILON)   # head in the ceiling
        self.assertAlmostEqual(points[1]['offsets'][0], 0.1)                  # side in the wall
        self.assertAlmostEqual(points[1]['offsets'][1], 20.1)                 # centred hull: plus its lift

    def test_floor_slice_ignores_titan_clip(self):
        # Placement traces with 0x2400B for every hull: a titan inside titan clip
        # (0x200000, in its move mask) still drops to the floor (retail mp_boneyard).
        w = world([FLOOR, ((-200, -200, 0), (200, 200, 64))], contents=[1, 0x300000])
        points = nodes([(0, 0, 8)])
        place(points, w, [])
        self.assertAlmostEqual(points[0]['offsets'][4], -8 + FLOOR_EPSILON)
        self.assertTrue(w.sweep((0, 0, 9), (0, 0, -100), (-60, -60, 0), (60, 60, 16), mask=hull_mask(*HULLS[4][:2])) == 0.0)

    def test_brush_entities_do_not_collide(self):
        # Geo sets listed only by a brush entity's model cell (retail: map-sized trigger
        # volumes) are not world collision; the grid's and model 0's cells are.
        boxes = [((-10, -10, -10), (10, 10, 10)), ((100, -10, -10), (120, 10, 10)), ((-5000, -5000, -5000), (5000, 5000, 5000))]
        w = world(boxes, cells=[(0, 1), (1, 1), (2, 1)])
        self.assertEqual(w.world_brushes, 2)
        self.assertEqual(world(boxes).world_brushes, 3)     # no cell list: every brush

    def test_non_blocking_contents_are_ignored(self):
        w = world([((0, -64, 0), (32, 64, 128))], contents=0x10000)   # player clip only
        self.assertEqual(w.sweep((-100, 0, 10), (100, 0, 10)), 1.0)    # NPCs walk through it
        self.assertLess(w.trace((-100, 0, 10), (100, 0, 10), mask=0x10000)['fraction'], 1.0)
        self.assertEqual(world([((0, -64, 0), (32, 64, 128))], contents=0x20).brushes, [])   # water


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
        self.assertEqual(titan[5], ZONE_SOLO)              # a 235-unit titan cannot walk under it
        # starts in the ceiling brush but leaves it going down: lands on the floor (TFO, e1m1)
        self.assertAlmostEqual(graph['nodes'][5]['offsets'][4], 0.0 - 8 + FLOOR_EPSILON)
        self.assertEqual(graph['nodes'][4]['floor'], 256.0)
        self.assertEqual(human[4], ZONE_SOLO)              # the wall top has no walkable way down

    def test_cover_and_safe_hint_nodes_are_ground_nodes(self):
        ents = [{'classname': c, 'origin': f'{i} 0 0'} for i, c in enumerate(
            ['info_node', 'info_node_cover_stand', 'info_node_cover_crouch', 'info_node_cover_left',
             'info_node_cover_right', 'info_node_safe_hint', 'info_target'])]
        self.assertEqual([n['origin'][0] for n in find_nodes(ents)], [0, 1, 2, 3, 4, 5])
        with self.assertRaises(ValueError):
            find_nodes(ents + [{'classname': 'info_node_air', 'origin': '0 0 0'}])

    def test_node_without_floor_warns(self):
        graph = generate(nodes([(0, 0, 8), (5000, 0, 8)]), world([FLOOR]))
        self.assertEqual(len(graph['warnings']), 1)
        self.assertEqual(graph['zones'][0][0][1], ZONE_INVALID)

    def test_closer_neighbour_in_the_same_direction_hides_a_node(self):
        # 2 lies within 22.5 degrees behind 1 as seen from 0; 3 is off to the side.
        near = neighbours(nodes([(0, 0, 8), (100, 0, 8), (300, 30, 8), (100, 200, 8)]), world([FLOOR]))
        self.assertEqual(near[0], {1, 3})
        self.assertIn(2, near[1])

    def test_grates_block_walking_but_not_visibility(self):
        grate = ((-16, -512, 0), (16, 512, 256))
        w = world([FLOOR, grate], contents=[1, 0x8])
        graph = generate(nodes([(-100, 0, 8), (100, 0, 8)]), w)
        self.assertEqual(graph['links'], [])
        self.assertEqual(neighbours(graph['nodes'], w)[0], {1})

    def test_static_prop_blocks_walking_but_not_visibility(self):
        w = world([FLOOR])
        props = [('models/box.mdl', (0.0, 0.0, 0.0), (0.0, 45.0, 0.0), 1.0)]
        add_props(w, props, {'models/box.mdl': [cube_piece(60.0)]}, [])
        lo, hi, _ = w.brushes[-1]
        self.assertAlmostEqual(hi[0], 60.0 * 2 ** 0.5, places=3)   # turned 45 degrees about z
        graph = generate(nodes([(-200, 0, 8), (200, 0, 8), (-200, 400, 8), (200, 400, 8)]), w)
        self.assertNotIn((0, 1), [l[:2] for l in graph['links']])   # through the prop
        self.assertEqual(len(graph['links']), 5)
        self.assertIn(1, neighbours(graph['nodes'], w)[0])

    def test_tilted_prop_gets_supporting_edge_bevels(self):
        w = world([FLOOR])
        add_props(w, [('models/box.mdl', (0.0, 0.0, 100.0), (30.0, 45.0, 20.0), 1.0)],
                  {'models/box.mdl': [cube_piece(40.0)]}, [])
        _, _, planes = w.brushes[-1]
        self.assertGreater(len(planes), 12)   # 6 axial, 6 faces, and edge bevels
        corners = [tuple(round(c, 3) for c in q) for q in (w.brushes[-1][0], w.brushes[-1][1])]
        self.assertTrue(all(corners[0][k] < corners[1][k] for k in range(3)))
        # Every plane supports the piece: its centre lies inside all of them.
        centre = [(a + b) / 2 for a, b in zip(*corners)]
        self.assertTrue(all(sum(n[k] * centre[k] for k in range(3)) < d for n, d in planes))

    def test_missing_prop_collision_warns(self):
        warnings = []
        add_props(world([FLOOR]), [('models/x.mdl', (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 1.0)], {'models/x.mdl': None},
                  warnings)
        self.assertEqual(len(warnings), 1)

    def test_angle_matrix_matches_source(self):
        m = angle_matrix(0.0, 90.0, 0.0)
        forward = tuple(round(m[r][0], 6) for r in range(3))
        self.assertEqual(forward, (0.0, 1.0, 0.0))
        m = angle_matrix(90.0, 0.0, 0.0)               # positive pitch looks down
        self.assertEqual(tuple(round(m[r][0], 6) for r in range(3)), (0.0, 0.0, -1.0))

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
