"""Synthetic tests for build_tf1_ain.py; no retail or engine-built graphs needed."""
import functools
import math
import struct
import unittest
from unittest import mock

import build_tf1_ain
from build_tf1_ain import traverse_nodes as find_traverse_nodes  # noqa: E402
from build_tf1_ain import (_beside, FLOOR_EPSILON, Collision, HULLS, ZONE_INVALID, ZONE_SOLO, add_props, angle_matrix,
                           brush_volumes, enclosure, inside_volumes, find_nodes, find_traverses, fits, generate, ground_move, hull_mask, neighbours, place, prop_contact, reach, read_graph,
                           serialize, spectre_areas, stand, traverse_tilts, usable_hulls, zones)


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
    def test_standing_entities(self):
        stand = build_tf1_ain.is_standing_entity
        self.assertTrue(stand({'classname': 'npc_turret_mega'}))
        self.assertTrue(stand({'classname': 'prop_physics'}))
        self.assertTrue(stand({'classname': 'prop_physics', 'spawnflags': '1'}))
        self.assertTrue(stand({'classname': 'prop_physics', 'spawnflags': '5'}))      # debris blocks in game
        self.assertTrue(stand({'classname': 'prop_control_panel', 'solid': '6'}))
        self.assertTrue(stand({'classname': 'prop_dynamic', 'solid': '6', 'clientside': '0'}))
        self.assertFalse(stand({'classname': 'prop_dynamic', 'solid': '6', 'clientside': '1'}))
        self.assertFalse(stand({'classname': 'prop_dynamic', 'solid': '8', 'clientside': '0'}))
        self.assertFalse(stand({'classname': 'prop_dynamic', 'solid': '0'}))
        self.assertFalse(stand({'classname': 'info_node'}))

    def test_server_removes_small_physics_props(self):
        import struct
        b = build_tf1_ain
        header = bytearray(b'IDST' + bytes(200))
        struct.pack_into('<6f', header, 104, -14.5, -14.9, -0.2, 14.6, 15.0, 30.3)  # a low cone
        cone = b.mdl_hull(bytes(header))
        self.assertEqual(cone[0][0], -14.5)
        self.assertIsNone(b.mdl_hull(b'IDSQ'))
        barrel = ((-15.8, -15.5, -0.3), (15.8, 16.0, 47.9))
        physics = {'classname': 'prop_physics'}
        self.assertTrue(b.server_removes(physics, cone))                       # 29.8 cubed < 30 cubed
        self.assertFalse(b.server_removes(physics, barrel))
        self.assertTrue(b.server_removes(dict(physics, scale='0.6'), barrel))
        self.assertFalse(b.server_removes(dict(physics, spawnflags='8193'), cone))  # forced server side
        self.assertFalse(b.server_removes(dict(physics, physicsmode='1'), cone))
        self.assertTrue(b.server_removes(dict(physics, physicsmode='3'), barrel))
        self.assertFalse(b.server_removes(physics, None))                      # model not found
        self.assertFalse(b.server_removes({'classname': 'prop_dynamic'}, cone))

    def test_entity_props_find_models(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        b = build_tf1_ain
        ents = [{'classname': 'npc_turret_mega', 'model': 'models/t.mdl', 'origin': '1 2 3', 'angles': '0 90 0'},
                {'classname': 'prop_physics', 'model': 'models/lamp.mdl', 'origin': '0 0 0', 'scale': '0.5'},
                {'classname': 'prop_physics', 'model': 'models/retail.mdl', 'origin': '0 0 0'},
                {'classname': 'prop_dynamic', 'model': 'models/t.mdl', 'clientside': '1'}]
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / 'models').mkdir()
            (Path(root) / 'models/t.phy').write_bytes(b'phy')
            (Path(root) / 'models/lamp.mdl').write_bytes(b'mdl')
            bsp = Path(root) / 'map.bsp'
            bsp.write_bytes(b'')
            with mock.patch.object(b, 'entities', return_value=ents), \
                    mock.patch.object(b, 'phy_pieces', return_value=[cube_piece(8.0)]):
                props, collision = b.entity_props(bsp, {'lumps': {40: {'offset': 0, 'length': 0}}}, [root])
        self.assertEqual([p[0] for p in props], ['models/t.mdl', 'models/lamp.mdl', 'models/retail.mdl'])
        self.assertEqual(props[0][1:], ((1.0, 2.0, 3.0), (0.0, 90.0, 0.0), 1.0, b.ENTITY_CONTENTS))
        self.assertEqual(props[1][3], 0.5)
        self.assertEqual(len(collision['models/t.mdl']), 1)
        self.assertEqual(collision['models/lamp.mdl'], [])    # found, no .phy: no collision
        self.assertIsNone(collision['models/retail.mdl'])     # not found: load_world warns

    def test_entities_meet_only_the_safety_rays(self):
        import tf1_flight
        b = build_tf1_ain
        self.assertTrue(b.ENTITY_CONTENTS & b.SAFETY_MASK)
        for mask in (b.MOVE_MASK, b.TITAN_MASK, b.VISIBILITY_MASK, b.FLOOR_MASK, tf1_flight.EDGE_MASK,
                     *(hull_mask(*h[:2]) for h in HULLS)):
            self.assertFalse(b.ENTITY_CONTENTS & mask, hex(mask))
        w = world([((-512, -512, -32), (512, 512, 0))])
        add_props(w, [('turret', (128.0, 0.0, 0.0), (0.0, 0.0, 0.0), 1.0, b.ENTITY_CONTENTS)],
                  {'turret': [cube_piece(32.0)]}, [])
        ray = ((0.0, 0.0, 32.0), (512.0, 0.0, 32.0))
        self.assertLess(w.trace(*ray, mask=b.SAFETY_MASK)['fraction'], 0.5)
        self.assertEqual(w.trace(*ray, mask=b.MOVE_MASK)['fraction'], 1.0)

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

    def test_prop_contact_follows_vphysics(self):
        # A hull 1/32 or less from a prop: only one still closing when its sweep ends is held.
        cube = [((1.0, 0.0, 0.0), 8.0), ((-1.0, 0.0, 0.0), 8.0), ((0.0, 1.0, 0.0), 8.0),
                ((0.0, -1.0, 0.0), 8.0), ((0.0, 0.0, 1.0), 8.0), ((0.0, 0.0, -1.0), 8.0)]
        hull = ((-16, -16, 0), (16, 16, 72))

        def meet(p0, p1, planes=cube):
            return prop_contact(planes, p0, p1, *hull, 1 / 32)
        fraction, side = meet((-100, 0, 0), (100, 0, 0))
        self.assertEqual(side, 1)
        self.assertAlmostEqual(fraction, (76 - 1 / 32) / 200)
        self.assertIsNone(meet((-100, 24.02, 0), (100, 24.02, 0)))      # slides past at a steady gap
        self.assertIsNone(meet((0, 24.02, 0), (0, 60, 0)))              # leaves
        self.assertEqual(meet((0, 24.02, 0), (0, 24.005, 0)), (0.0, 2))  # ends nearer
        self.assertEqual(meet((0, 0, 0), (100, 0, 0)), (0.0, None))     # starts inside
        # A face leaning out below ends at an edge: past the edge the hull is free, short of it held.
        lean = math.hypot(1.0, 0.008)
        leaning = cube[2:] + [((1 / lean, 0.0, 0.008 / lean), 8.0 / lean), ((1.0, 0.0, 0.0), 8.005)]
        start = (24.02, 0.0, 0.5)
        self.assertIsNone(meet(start, (24.02, 0.0, -5.0), leaning))
        self.assertIsNotNone(meet(start, (24.02, 0.0, -0.4), leaning))

    def test_props_meet_only_what_the_world_leaves_of_a_trace(self):
        points = [(x, y, z) for x in (-8, 8) for y in (-8, 8) for z in (40, 56)]
        planes = [((0.0, 0.0, 1.0), 56.0), ((0.0, 0.0, -1.0), -40.0)]
        hull = ((-16, -16, 0), (16, 16, 16))
        for boxes, top in (([FLOOR], 56.0), ([((-64, -64, 60), (64, 64, 70))], 70.0)):
            w = world(boxes)
            w.add_convex(points, planes)
            t = w.trace((0, 0, 100), (0, 0, 0), *hull)
            self.assertAlmostEqual(t['end'][2], top + 1 / 32, places=4)
            self.assertEqual(bool(t.get('prop')), top == 56.0)
        # Held by the world at once, it still starts inside a prop (mp_airbase node 1668's titan).
        w = world([FLOOR])
        w.add_convex([(x, y, z) for x in (-8, 8) for y in (-8, 8) for z in (0, 16)],
                     [((0.0, 0.0, 1.0), 16.0), ((0.0, 0.0, -1.0), 0.0)])
        self.assertTrue(w.trace((0, 0, 0.01), (0, 0, -100), *hull)['start_solid'])

    def test_stacked_nodes_need_the_final_height_check(self):
        w = world([FLOOR])
        hull = HULLS[0]
        self.assertFalse(ground_move(w, (0, 0, FLOOR_EPSILON), (0, 0, 144 + FLOOR_EPSILON), hull, hull_mask(*hull[:2])))
        self.assertTrue(ground_move(w, (0, 0, FLOOR_EPSILON), (0, 0, 10 + FLOOR_EPSILON), hull, hull_mask(*hull[:2])))

    def test_floor_slice_lands_under_a_ceiling_but_not_beside_a_wall(self):
        # InitGroundNodePosition drops a 16-unit slice of each hull from 1 above the node.
        # (The ceiling is thin: the human hull's drop leaves it before reaching the floor.)
        w = world([FLOOR, ((-100, -100, 76), (100, 100, 90)), ((300, -100, 0), (400, 100, 200))])
        points = nodes([(0, 0, 8), (290, 0, 8)])
        place(points, w, [])
        self.assertAlmostEqual(points[0]['offsets'][0], -8 + FLOOR_EPSILON)   # head in the ceiling
        self.assertAlmostEqual(points[1]['offsets'][0], 0.1)                  # side in the wall
        self.assertAlmostEqual(points[1]['offsets'][1], 20.1)                 # centred hull: plus its lift

    def test_wide_slice_reaches_no_higher_than_its_top(self):
        # A titan's slice is 120 wide and 16 tall. As a sphere it reached 120 up and
        # started in sloped brushes above retail nodes; engine.dll pushes a plane out by
        # r + |n_z| (ez - r) from the centre, which stops at the box's top and bottom.
        slice_mins, slice_maxs = (-60, -60, 0), (60, 60, 16)
        self.assertAlmostEqual(reach((0, 0, -1), slice_mins, slice_maxs), -16)
        self.assertAlmostEqual(reach((0, 0, 1), slice_mins, slice_maxs), 0)
        self.assertAlmostEqual(reach((0.6, 0, -0.8), slice_mins, slice_maxs), -0.8 * 8 - 60 + 0.8 * 52)
        # A tall hull is still a capsule: on a 0.8 slope it reaches r / 0.8 - r further down.
        self.assertAlmostEqual(reach((0.6, 0, 0.8), (-16, -16, 0), (16, 16, 72)), 0.8 * 36 - 16 - 0.8 * 20)

    def test_floor_slice_ignores_titan_clip(self):
        # Placement traces with 0x2400B for every hull: a titan inside titan clip
        # (0x200000, in its move mask) still drops to the floor (retail mp_boneyard).
        w = world([FLOOR, ((-200, -200, 0), (200, 200, 64))], contents=[1, 0x300000])
        points = nodes([(0, 0, 8)])
        place(points, w, [])
        self.assertAlmostEqual(points[0]['offsets'][4], -8 + FLOOR_EPSILON)
        self.assertTrue(w.sweep((0, 0, 9), (0, 0, -100), (-60, -60, 0), (60, 60, 16), mask=hull_mask(*HULLS[4][:2])) == 0.0)

    def test_titan_in_titan_clip_under_a_ceiling_does_not_fit(self):
        # Retail mp_airbase nodes 25 and 27: the titan stands in an 8-unit titan clip slab.
        # The engine's node check tries the hull a step higher, where the ceiling stops it.
        slab, ceiling = ((-400, -400, 0), (400, 400, 8)), ((-400, -400, 300), (400, 400, 320))
        feet, titan = (0.0, 0.0, FLOOR_EPSILON), HULLS[4]
        mask = hull_mask(*titan[:2])
        self.assertTrue(fits(world([FLOOR, slab], contents=[1, 0x300000]), feet, titan, mask))
        low = world([FLOOR, slab, ceiling], contents=[1, 0x300000, 1])
        self.assertFalse(fits(low, feet, titan, mask))
        self.assertTrue(fits(low, feet, HULLS[0], hull_mask(*HULLS[0][:2])))

    def test_walk_stops_at_a_gap(self):
        # The floor is probed every 16 units: a 100-unit pit ends the human's walk (his hull
        # spans 32), a 16-unit slot does not.
        left = ((-400, -200, -300), (0, 200, 0))
        human, a, b = HULLS[0], (-200.0, 0.0, FLOOR_EPSILON), (300.0, 0.0, FLOOR_EPSILON)
        for gap, ok in ((16, True), (100, False)):
            w = world([left, ((gap, -200, -300), (500, 200, 0))])
            self.assertEqual(ground_move(w, a, b, human, hull_mask(*human[:2])), ok)

    def test_standing_takes_both_quarters_of_a_diagonal(self):
        human = HULLS[0]
        mask, feet = hull_mask(*human[:2]), (0.0, 0.0, FLOOR_EPSILON)
        one = ((1, 1, -32), (64, 64, 0))
        self.assertFalse(stand(world([one]), feet, human, mask))
        self.assertTrue(stand(world([one, ((-64, -64, -32), (-1, -1, 0))]), feet, human, mask))
        self.assertFalse(stand(world([one, ((1, -64, -32), (64, -1, 0))]), feet, human, mask))

    def test_stand_check_uses_the_previous_links_steepness(self):
        # ComputeConnection sets the NPC's steep flag after the checks at the nodes, so a node
        # whose ground is 1.5 steps down only passes once a steep link was tested before it.
        human = HULLS[0]
        w = world([((-300, -300, -32), (100, 300, 0)), ((300, -300, -59), (900, 300, -27))])
        def at(x, z):
            return {'origin': (x, 0.0, z), 'feet': [z] * 5, 'valid': [True] + [False] * 4}
        points = [at(0.0, 0.0), at(20.0, 15.0), at(400.0, 0.0), at(500.0, 0.0)]
        self.assertEqual([r[0] for r in usable_hulls(points, [(2, 3)], w)], [False])
        self.assertEqual([r[0] for r in usable_hulls(points, [(0, 1), (2, 3)], w)], [True, False])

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

    def test_clusters_join_the_nearest_centre_and_fill_holes(self):
        # 1 is too far from 0 and starts a cluster; 2 and 3 join the nearer of the two
        points = [(-450, 0, 8), (450, 0, 8), (-100, 0, 8), (350, 0, 8)]
        graph = generate(nodes(points), world([FLOOR]))
        self.assertEqual(graph['clusters'], [[0, 2], [1, 3]])
        # node 0 moves to a nearer centre in the second pass: the last member fills its place
        found = build_tf1_ain.clusters
        with mock.patch.object(build_tf1_ain, 'cluster_pair', lambda w, a, b: math.dist(a['origin'], b['origin']) < 500):
            line = [{'origin': (x, 0.0, 0.0)} for x in (0.0, 400.0, 450.0, -100.0)]
            owner, groups, centres = found(line, [(0, 3, [1, 0, 0, 0, 0])], None)
        self.assertEqual(groups, [[2, 1], [3, 0]])
        self.assertEqual(owner, [1, 0, 0, 1])
        self.assertEqual(centres[0], (425.0, 0.0, 0.0))

    def test_cluster_line_and_one_way_walk(self):
        # a 36-unit platform: a human can drop off it, not climb it
        points = [(-200, 0, 44), (200, 0, 8)]
        w = world([FLOOR, ((-512, -512, 0), (0, 512, 36))])
        around = nodes(points)
        build_tf1_ain.place(around, w, [])
        self.assertFalse(build_tf1_ain.cluster_pair(w, around[1], around[0]))
        # a wall low enough to see over with a raised end, but not along the plain line
        around = nodes([(-200, 0, 8), (200, 0, 8)])
        w = world([FLOOR, ((-8, -512, 0), (8, 512, 48))])
        build_tf1_ain.place(around, w, [])
        self.assertTrue(build_tf1_ain.visible(w, *around))
        self.assertFalse(build_tf1_ain.visible(w, *around, raises=build_tf1_ain.SIGHT_PLAIN))
        self.assertFalse(build_tf1_ain.cluster_pair(w, *around))
        # a link only other hulls can take keeps its nodes apart
        with mock.patch.object(build_tf1_ain, 'cluster_pair', lambda *a: True):
            self.assertEqual(build_tf1_ain.clusters(around, [(0, 1, [0, 0, 0, 0, 1])], w)[1], [[0], [1]])

    def test_clusters_split_closed_neighbours_and_take_the_later_of_two(self):
        with mock.patch.object(build_tf1_ain, 'cluster_pair', lambda w, a, b: math.dist(a['origin'], b['origin']) < 300):
            group = lambda xs, closed=(): build_tf1_ain.clusters([{'origin': (x, 0.0, 0.0)} for x in xs], [], None,
                                                                closed=closed)[1]
            self.assertEqual(group((0.0, 100.0)), [[0, 1]])           # never neighbours: no link needed
            self.assertEqual(group((0.0, 100.0), {(0, 1)}), [[0], [1]])
            self.assertEqual(group((-200.0, 200.0, 0.0)), [[0], [1, 2]])
        # a 36-unit platform: neighbours, but a human can only drop off it
        graph = generate(nodes([(-200, 0, 44), (200, 0, 8)]), world([FLOOR, ((-512, -512, 0), (0, 512, 36))]))
        self.assertEqual(graph['clusters'], [[0], [1]])

    def test_cluster_joins(self):
        # members 0, 1 and 2 share a cluster but only 1 and 2 are linked: 0 gets a human link
        around = nodes([(0, 0, 8), (200, 0, 8), (300, 0, 8)])
        w = world([FLOOR])
        build_tf1_ain.place(around, w, [])
        self.assertEqual(build_tf1_ain.join_clusters(around, [(1, 2, [1] * 5)], [[0, 1, 2]], w), [(0, 1)])
        self.assertEqual(build_tf1_ain.join_clusters(around, [(0, 1, [1] * 5), (1, 2, [1] * 5)], [[0, 1, 2]], w), [])

    def test_link_order_and_cluster_links(self):
        walk, drop, climb = [1] * 5, [32, 0, 0, 0, 0], [64, 0, 0, 0, 0]
        links = [(0, 1, walk), (0, 2, climb), (0, 3, drop)]
        ordered = build_tf1_ain.order_links(links, {(0, 2): (0, 2, 1), (0, 3): (3, 0, 4)}, [(1, 0)])
        self.assertEqual([(i, j, way) for i, j, _, way in ordered],
                         [(0, 2, 0), (0, 1, 0), (1, 0, 0), (3, 0, 255)])
        centres = [(0.0, 0.0, 0.0), (500.0, 0.0, 0.0), (250.0, 20.0, 0.0)]
        groups = [[0], [1], [2], ]
        leaving = []
        pairs = build_tf1_ain.cluster_links([(0, 1, walk, 0), (0, 2, walk, 0), (2, 1, walk, 0)], [0, 1, 2], groups,
                                            centres, leaving)
        # 2 lies on the way from 1 to 0, seen from 1 when it is done, and 2 is joined to 0 both
        # ways: the longer 0-1 is redundant
        self.assertEqual(pairs, [(0, 1, 1, 1, 1), (0, 2, 0, 1, 1), (1, 2, 0, 1, 1)])
        self.assertEqual(leaving, [[0, 1], [0, 2], [1, 2]])
        # 2-1 one way only: 1 has no way to 2, so nothing is redundant
        pairs = build_tf1_ain.cluster_links([(0, 1, walk, 0), (0, 2, walk, 0), (2, 1, drop, 255)], [0, 1, 2], groups, centres)
        self.assertEqual(pairs, [(0, 1, 0, 1, 1), (0, 2, 0, 1, 1), (2, 1, 0, 32, 0)])

    def test_respawn_qsort_leaves_long_lists_unsorted(self):
        # The builder's distance comparator never answers "less": up to 8 sort, longer may not
        greater = lambda a, b: a > b
        self.assertEqual(build_tf1_ain._qsort([5, 3, 8, 1, 7, 2, 6, 4], greater), [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(build_tf1_ain._qsort([9, 3, 8, 1, 7, 2, 6, 4, 5, 0], greater), [0, 2, 1, 3, 4, 5, 6, 7, 8, 9])
        # the nearest of ten candidate clusters is passed over for a farther one
        self.assertEqual(build_tf1_ain._qsort([2, 0, 1, 3, 4, 5, 6, 7, 8, 9], greater)[0], 2)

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
        self.assertEqual(titan[5], ZONE_INVALID)           # a 235-unit titan does not fit under it (retail: 2)
        self.assertEqual(titan[4], ZONE_SOLO)              # alone on top of the wall, but it fits there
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

    def test_nodeid_spectre_flag_and_traverses_are_written_as_tfo_does(self):
        # TFO's rebuild of retail mp_boneyard: per-node table = nodeid, spawnflag
        # 0x100000 -> node flag 0x2000000, one record per traverse entity.
        ents = [{'classname': 'info_node', 'origin': '0 0 1', 'nodeid': '1'},
                {'classname': 'info_node', 'origin': '64 0 1', 'nodeid': '1', 'spawnflags': '1048576'},
                {'classname': 'traverse', 'origin': '-94 -532 168', 'angles': '0 19.5 0', 'traversetype': '2'}]
        points = find_nodes(ents)
        graph = generate(points, world([FLOOR]))
        graph['hints'] = find_traverses(ents)
        g = read_graph(serialize(1, 2, graph))
        self.assertEqual(list(g['per_node']), [1, 1])
        # plus retail's 0x4000000 on all that walks to the spectre node
        self.assertEqual([n[10] for n in g['nodes']], [0x4000000, 0x6000000])
        self.assertEqual(g['hints'], [(-94.0, -532.0, 168.0, 19.5, 2)])

    def test_traverse_profile_adds_a_node_pair_on_the_floor(self):
        # Retail graphs: start and end node per traverse, in the entity's frame, dropped
        # to the floor, and one human link with the type's move value (32 for types 0-7).
        w = world([((-64, -64, -32), (32, 64, 64)), ((32, -64, -32), (256, 64, 0))])
        profile = {'types': {'2': {'start': [4, 0], 'end': [100, 0], 'start_yaw': 0, 'end_yaw': 0, 'move': 32}}}
        warnings = []
        added, pairs = find_traverse_nodes(find_traverses(
            [{'classname': 'traverse', 'origin': '0 0 64', 'angles': '0 0 0', 'traversetype': '2'},
             {'classname': 'traverse', 'origin': '0 0 64', 'angles': '0 0 0', 'traversetype': '99'}]),
            profile, w, 2, warnings)
        # 1/32 above the floor, as retail's (0.03 above).
        self.assertEqual([n['origin'] for n in added], [(4, 0, 64.03125), (100, 0, 0.03125)])
        self.assertEqual([(n['nodeid'], n['flags']) for n in added], [(2, 0x800000), (3, 0x1000000)])
        self.assertEqual(pairs, [(0, 1, [32, 0, 0, 0, 0], 2)])
        self.assertEqual(len(warnings), 1)
        graph = generate(nodes([(-32, 0, 65), (200, 0, 1)]) + added, w, extra_links=[(2, 3, [32, 0, 0, 0, 0], 2)])
        self.assertIn((2, 3, [32, 0, 0, 0, 0]), graph['links'])
        # Both nodes name their hint record; every other node holds -1 (all 17 retail graphs).
        self.assertEqual([n[22] for n in read_graph(serialize(1, 2, graph))['nodes']], [-1, -1, 0, 0])

    def test_traverse_node_yaw_and_skipped_hints(self):
        w = world([((-512, -512, -32), (512, 512, 0))])
        profile = {'types': {'0': {'start': [0, 0], 'end': [50, 0], 'start_yaw': 0, 'end_yaw': -180, 'move': 32}}}
        ents = [{'classname': 'traverse', 'origin': '0 0 64', 'angles': '0 0 0', 'traversetype': t} for t in ('99', '0')]
        added, _ = find_traverse_nodes(find_traverses(ents), profile, w, 1, [])
        self.assertEqual([(n['yaw'], n['hint']) for n in added], [(0, 1), (180, 1)])

    def test_tilted_traverse_turns_its_offsets(self):
        # Retail mp_boneyard: a traverse with pitch places its nodes with the entity's whole
        # rotation, the animation's up offset included.
        w = world([((-512, -512, -32), (512, 512, 0))])
        profile = {'types': {'1': {'start': [0, 0], 'end': [100, 0], 'start_yaw': 0, 'end_yaw': 0, 'move': 32,
                                   'start_up': 0, 'end_up': -40}}}
        ents = [{'classname': 'traverse', 'origin': '0 0 64', 'angles': '10 90 0', 'traversetype': '1'}]
        added, _ = find_traverse_nodes(find_traverses(ents), profile, w, 1, [], traverse_tilts(ents))
        pitch = math.radians(10)
        self.assertAlmostEqual(added[1]['origin'][0], 0.0, places=6)
        self.assertAlmostEqual(added[1]['origin'][1], 100 * math.cos(pitch) - 40 * math.sin(pitch), places=4)

    def test_spectre_area(self):
        # Retail flag 0x4000000: what both the human and the spectre hull walk to from a
        # spectre node; traverses, and links only one of the two hulls has, do not count.
        nodes = [{'flags': 0} for _ in range(6)]
        nodes[1]['flags'] = 0x2000000
        links = [(0, 1, [1, 1, 0, 1, 0]), (1, 2, [1, 0, 0, 1, 0]), (2, 3, [64, 0, 0, 0, 0]),
                 (2, 4, [1, 0, 0, 0, 0]), (2, 5, [0, 1, 0, 1, 0])]
        self.assertEqual(spectre_areas(nodes, links), [0, 1, 2])
        self.assertEqual(spectre_areas([{} for _ in nodes], links), [])

    def test_cover_side_nodes(self):
        # CAI_Node::GetPosition: a hull stands 1.5 hull widths to the left (hinttype 98) or
        # right (99) of a cover node (mp_boneyard 1671: 48 units for the human hull).
        ents = [{'classname': 'info_node_cover_left', 'hinttype': '98', 'origin': '0 0 0', 'angles': '0 90 0'},
                {'classname': 'info_node_cover_right', 'hinttype': '99', 'origin': '0 0 0', 'angles': '0 90 0'},
                {'classname': 'info_node_cover_stand', 'hinttype': '100', 'origin': '0 0 0', 'angles': '0 90 0'}]
        left, right, stand_node = find_nodes(ents)
        for node, want in ((left, -48.0), (right, 48.0), (stand_node, 0.0)):
            self.assertAlmostEqual(_beside(node, 0)[0], want, places=6)
            self.assertAlmostEqual(_beside(node, 0)[1], 0.0, places=6)
        self.assertAlmostEqual(_beside(left, 4)[0], -180.0, places=6)

    def test_traverse_zones_as_retail(self):
        # All 17 retail graphs: walk links join zones in node order; a traverse of type 4 or
        # 5 only lets its start's zone reach its end's, for every hull; other types join
        # the human hull's zones.
        valid = [{'valid': [True] * 5} for _ in range(6)]
        walk = [1, 1, 1, 1, 1]
        links = [(0, 1, walk), (2, 3, walk), (4, 5, walk), (1, 2, [32, 0, 0, 0, 0]), (3, 4, [64, 0, 0, 0, 0])]
        (human, *rest), reach = zones(valid, links, {(1, 2): (1, 2, 5), (3, 4): (4, 3, 9)})
        self.assertEqual(human, ([4, 4, 5, 5, 5, 5], 2))
        self.assertEqual(reach[0], {(0, 1)})
        self.assertEqual(rest[0], ([4, 4, 5, 5, 6, 6], 3))
        self.assertEqual(reach[1], {(0, 1)})
        # reachability is closed over chains of one-way traverses
        (human, *_), reach = zones(valid, links, {(1, 2): (1, 2, 4), (3, 4): (3, 4, 5)})
        self.assertEqual(human, ([4, 4, 5, 5, 6, 6], 3))
        self.assertEqual(reach[0], {(0, 1), (0, 2), (1, 2)})

    def test_indoor_area_brushes_contain_nodes(self):
        # Retail node flag 0x80000: inside a trigger_indoor_area brush (17 retail maps).
        # Cells: the 1x1 grid's, model 0's, then brush model 1's.
        records = {85: [(1.0, 0, 0, 1, 1, 0, 0)], 86: [(0, 1), (0, 1), (1, 1)], 87: [(0, 1, 0), (0, 1, 1 << 8)], 89: [],
                   92: [(0, 0, 0, 0, 0, 0, 512, 512, 8, 0), (0, 0, 64, 0, 0, 0, 100, 100, 64, 0)], 93: [], 1: []}
        ents = [{'classname': 'trigger_indoor_area', 'model': '*1', 'origin': '50 0 0'},
                {'classname': 'trigger_multiple', 'model': '*0'}]
        volumes = brush_volumes(records, ents, 'trigger_indoor_area')
        self.assertEqual(len(volumes), 1)
        self.assertTrue(inside_volumes((140, 0, 1), volumes))     # moved by the entity's origin
        self.assertFalse(inside_volumes((-60, 0, 1), volumes))
        self.assertFalse(inside_volumes((0, 0, 140), volumes))

    def test_node_high_above_the_floor_drops_to_half_a_step_above_it(self):
        # InitGroundNodePosition: more than 64 above the floor, the node moves to 9 above
        # the human hull's landing (retail and TFO-built graphs; human offset then -8.9).
        w = world([FLOOR])
        high, low = nodes([(0, 0, 100), (200, 0, 60)])
        place([high, low], w, [])
        self.assertAlmostEqual(high['origin'][2], 0.03125 + 9.0, places=4)
        self.assertAlmostEqual(high['offsets'][0], -8.9, places=3)
        self.assertEqual(low['origin'][2], 60)

    def test_node_drop_leaves_the_brush_it_starts_in_before_landing(self):
        # Retail mp_airbase: a node in a titan clip brush with a plate inside it lands on
        # the floor below both: a brush it enters before leaving the one it starts in is no hit.
        w = world([FLOOR, ((-128, -128, 272), (128, 128, 288)), ((-100, -100, 282), (100, 100, 286))],
                  [1, 0x230000, 0x10000008])
        node = nodes([(0, 0, 286)])[0]
        place([node], w, [])
        self.assertAlmostEqual(node['origin'][2], 0.03125 + 9.0, places=4)

    def test_start_in_triangles_depends_on_their_order(self):
        # engine.dll's state: a triangle the hull starts in forgets the hits before it and
        # keeps those after it, if it is left later than all before; else the hull is stuck.
        w = world([FLOOR])
        inside = lambda index, leave: (1.0, False, None, index, True, leave)
        hit = lambda index, at: (at, False, None, index, False, 1.0)
        answer = lambda *hits: w._in_order(hits, (0, 0, 0), (100, 0, 0), 16.0)[:2]
        self.assertEqual(answer(hit(1, 0.5), inside(2, 0.2)), (1.0, False))
        self.assertEqual(answer(inside(1, 0.2), hit(2, 0.5)), (0.5, False))
        self.assertEqual(answer(inside(1, 0.2), inside(2, 0.1)), (0.0, False))
        self.assertEqual(answer(inside(1, 0.1), inside(2, 0.2)), (1.0, False))
        self.assertEqual(answer(inside(1, 1.0)), (0.0, True))

    def test_hull_order_follows_the_grid_in_the_direction_of_travel(self):
        w = world([FLOOR])
        w.cell_grid = (256.0, -1, 0, 2, 1)
        w.cell_sets = [[(0, [0x100])], [(7, [0x200]), (7, [0x100])], [(7, [0x400]), (0, [0x300])]]
        order = lambda *way: [index for _, index in w._engine_order(*way, 16.0)]
        self.assertEqual(order((-100, 100, 0), (100, 100, 0)), [1, 2, 3])
        self.assertEqual(order((100, 100, 0), (-100, 100, 0)), [2, 1, 3])
        self.assertEqual(order((100, 100, 0), (100, 100, -50)), [2, 1, 3])

    def test_floor_slice_stops_on_an_edge_it_only_just_meets(self):
        # Retail mp_nest2 and mp_outpost_207: a step exactly beside the slice holds it, as
        # the trace's 1/32 reach does; without a floor the offset has no 0.1.
        w = world([FLOOR, ((16, -100, 0), (200, 100, 4))])
        points = nodes([(0, 0, 8), (5000, 0, 8)])
        place(points, w, [])
        self.assertAlmostEqual(points[0]['offsets'][0], -4 + FLOOR_EPSILON)
        self.assertAlmostEqual(points[1]['offsets'][2], 38 + 1 - 384)

    def test_node_drop_inside_a_prop_meets_no_props(self):
        # Retail mp_boneyard node 1568: inside pipe props above a catwalk of floor-panel
        # props, it drops to the ground; without the pipes it lands on the catwalk.
        for inside, want in ((True, 0.03125 + 9.0), (False, 200.03125 + 9.0)):
            w = world([FLOOR])
            props = [('models/panel.mdl', (0.0, 0.0, 180.0), (0.0, 0.0, 0.0), 1.0)]
            if inside:
                props.append(('models/pipe.mdl', (0.0, 0.0, 280.0), (0.0, 0.0, 0.0), 1.0))
            add_props(w, props, {'models/panel.mdl': [cube_piece(10.0)], 'models/pipe.mdl': [cube_piece(30.0)]}, [])
            node = nodes([(0, 0, 300)])[0]
            place([node], w, [])
            self.assertAlmostEqual(node['origin'][2], want, places=3)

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

    def test_worker_processes_link_cover_nodes_alike(self):
        # a post between the nodes; the cover node's hulls step 48 units out and walk past it
        points, boxes = nodes([(-200, 0, 8), (200, 0, 8)]), [FLOOR, ((-8, -20, 0), (8, 20, 40))]
        for p in points:
            p['side'] = (0.0, 1.0)
        one = generate([dict(p) for p in points], world(boxes))['links']
        with mock.patch.object(build_tf1_ain, 'PARALLEL_PAIRS', 1):
            many = generate([dict(p) for p in points], world(boxes), 2, functools.partial(world, boxes))['links']
        self.assertEqual(one[0][2][0], 1)
        self.assertEqual(many, one)

    def test_static_prop_blocks_walking_and_visibility(self):
        w = world([FLOOR])
        props = [('models/box.mdl', (0.0, 0.0, 0.0), (0.0, 45.0, 0.0), 1.0)]
        add_props(w, props, {'models/box.mdl': [cube_piece(60.0)]}, [])
        lo, hi, _ = w.brushes[-1]
        self.assertAlmostEqual(hi[0], 60.0 * 2 ** 0.5, places=3)   # turned 45 degrees about z
        graph = generate(nodes([(-200, 0, 8), (200, 0, 8), (-200, 400, 8), (200, 400, 8)]), w)
        self.assertNotIn((0, 1), [l[:2] for l in graph['links']])   # through the prop
        self.assertEqual(len(graph['links']), 5)
        self.assertNotIn(1, neighbours(graph['nodes'], w)[0])   # 120 units tall: also from raised ends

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

    def test_enclosure_bytes(self):
        # Retail node bytes 16 and 20 (human, titan), the builder's safety values: 16 level rays
        # of 1300 and one of 260 up. Nothing near: 0; a closed closet with a roof: the most.
        floor = ((-4000, -4000, -32), (4000, 4000, 0))
        node = {'origin': (0.0, 0.0, 8.0)}
        self.assertEqual(enclosure(world([floor]), node, 0), 0.0)
        closet = [((-96, -96, 0), (-64, 96, 400)), ((64, -96, 0), (96, 96, 400)),
                  ((-96, -96, 0), (96, -64, 400)), ((-96, 64, 0), (96, 96, 400)), ((-96, -96, 100), (96, 96, 120))]
        self.assertGreater(enclosure(world([floor] + closet), node, 0), 12.0)
        # a ceiling the human's rays start inside: they run on from where they leave it
        self.assertEqual(enclosure(world([floor, ((-64, -64, 70), (64, 64, 90))]), node, 0), 0.0)
        # ... and count as closed where they never leave it
        self.assertAlmostEqual(enclosure(world([floor, ((-4000, -4000, 70), (4000, 4000, 90))]), node, 0), 8 * 0.775)
        # a wall 400 away closes 3 of the 8 directions; a low one only the human's lower rays
        wall, low = ((400, -4000, 0), (416, 4000, 400)), ((400, -4000, 0), (416, 4000, 60))
        # 6 of the titan's 16 rays: 2 x (0.775 * (1 - 340/1300) ** 3 + 2 * 0.775 * (1 - 481/1300) ** 3)
        self.assertAlmostEqual(enclosure(world([floor, wall]), node, 4), 1.40, places=2)
        self.assertEqual(enclosure(world([floor, low]), node, 4), 0.0)
        self.assertGreater(enclosure(world([floor, low]), node, 0), 0.5)
        indoor = {'enclosed': (2.0, 0.0), 'flags': build_tf1_ain.NODE_INDOOR}
        self.assertEqual(build_tf1_ain.safety_byte(indoor, 0), 2)       # 2.4
        self.assertEqual(build_tf1_ain.safety_byte({'enclosed': (2.1, 0.0), 'flags': build_tf1_ain.NODE_INDOOR}, 0), 3)
        some = [{'enclosed': (v, 0.0)} for v in (1.0, 9.0, 4.0, 5.0)]
        self.assertEqual(build_tf1_ain.cluster_safety(some, [0, 1, 2, 3], [4] * 4), 5)   # (4 + 5) / 2, rounded up
        self.assertEqual(build_tf1_ain.cluster_safety(some, [0, 1, 2], [4] * 4), 4)
        graph = generate(nodes([(-100, 0, 8), (100, 0, 8), (3900, 3900, 8)]), world([floor, wall]))
        back = read_graph(serialize(6, 0, graph))
        self.assertEqual([n[17:20] for n in back['nodes']], [(10, 10, 10)] * 3)
        self.assertEqual((back['nodes'][2][16], back['nodes'][2][20]), (0, 0))     # no links
        human = sorted(build_tf1_ain.safety_byte(graph['nodes'][k], 0) for k in (0, 1))
        self.assertEqual(back['clusters'][0]['tail'], math.floor(sum(human) / 2 + 0.5))
        self.assertGreater(back['clusters'][0]['tail'], 0)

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
