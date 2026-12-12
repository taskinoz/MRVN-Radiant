"""Synthetic tests for TF1 triangle collision (tf1_capsule), flight bits (tf1_flight) and
the flight profile parser; no game data needed. The expected numbers are the rules
measured against TFO-built graphs (docs/respawn/RESPAWN_TF1_NAVIGATION.md)."""
import math
import unittest

import tf1_capsule
from tf1_capsule import face_accepts, front_plane
from tf1_flight import Analysis
from tf1_flight_profile import parse
from test_build_tf1_ain import world

HUMAN = ((-16.0, -16.0, 0.0), (16.0, 16.0, 72.0))


def facing(corners, up=True):
    """CORNERS ordered so the triangle's collision face points up (or down)."""
    normal, _ = front_plane(corners)
    return corners if (normal[2] > 0) == up else (corners[0], corners[2], corners[1])


def slope_world():
    """One big triangle rising 0.75 units per unit of x, facing up."""
    w = world([])
    w.add_triangle(facing(((-1024.0, -1024.0, -768.0), (1024.0, -1024.0, 768.0), (-1024.0, 1024.0, -768.0))), 1)
    return w


class CapsuleTests(unittest.TestCase):
    def test_hull_rests_on_a_slope_as_a_capsule(self):
        w = slope_world()
        t = w.sweep((0.0, -600.0, 200.0), (0.0, -600.0, -300.0), *HUMAN)
        # A box would stand 16 * 0.75 = 12 above the slope; TFO's 16-radius capsule 16 * (1.25 - 1),
        # then 1/32 short along the face normal.
        self.assertAlmostEqual(200.0 - 500.0 * t, 16.0 * 0.25 + tf1_capsule.SOLID_DIST / 0.8, places=3)

    def test_low_hull_is_a_sphere_at_its_feet(self):
        w = slope_world()
        t = w.sweep((0.0, -600.0, 200.0), (0.0, -600.0, -300.0), (-64.0, -64.0, 0.0), (64.0, 64.0, 97.0))
        self.assertAlmostEqual(200.0 - 500.0 * t, 64.0 * 0.25 + tf1_capsule.SOLID_DIST / 0.8, places=3)

    def test_triangles_collide_from_the_front_only(self):
        w = slope_world()
        self.assertLess(w.trace((0.0, 0.0, 100.0), (0.0, 0.0, -100.0))['fraction'], 1.0)
        self.assertEqual(w.trace((0.0, 0.0, -100.0), (0.0, 0.0, 100.0))['fraction'], 1.0)

    def test_overlap_from_behind_is_start_solid(self):
        w = slope_world()
        behind = w.trace((0.0, 0.0, -20.0), (0.0, 0.0, -40.0), *HUMAN)
        self.assertTrue(behind['start_solid'])
        self.assertEqual(behind['fraction'], 0.0)

    def test_overlap_from_the_front_moving_away_does_not_count(self):
        w = world([])
        w.add_triangle(facing(((-512.0, -512.0, 100.0), (512.0, -512.0, 100.0), (-512.0, 512.0, 100.0)), up=False), 1)
        # A hull whose top pokes into a downward-facing roof, moving down: free.
        self.assertEqual(w.sweep((-100.0, -100.0, 40.0), (-100.0, -100.0, -100.0), *HUMAN), 1.0)
        # Moving sideways under it: blocked at once.
        self.assertEqual(w.sweep((-100.0, -100.0, 40.0), (-50.0, -100.0, 40.0), *HUMAN), 0.0)

    def test_contact_past_an_edge_counts_up_to_half_the_radius(self):
        tri = ((0.0, 0.0, 0.0), (0.0, 100.0, 0.0), (100.0, 0.0, 0.0))
        normal, _ = front_plane(tri)
        self.assertGreater(normal[2], 0.0)
        self.assertTrue(face_accepts((20.0, 20.0, 0.0), tri, normal, 16.0))       # inside
        self.assertTrue(face_accepts((-7.0, 50.0, 0.0), tri, normal, 16.0))       # 7 past an edge
        self.assertFalse(face_accepts((-9.0, 50.0, 0.0), tri, normal, 16.0))      # 9 past it
        self.assertFalse(face_accepts((-3.0, -3.0, 0.0), tri, normal, 16.0))      # a vertex region

    def test_bevel_plane_stops_the_reach_past_a_ridge(self):
        # A flat triangle whose x = 0 edge is a ridge: the neighbour beyond it slopes
        # down at 45 degrees, and its plane is this triangle's bevel.
        tri = ((0.0, 0.0, 0.0), (0.0, 100.0, 0.0), (100.0, 0.0, 0.0))
        normal, _ = front_plane(tri)
        s = math.sqrt(0.5)
        ridge = ((-s, 0.0, s), 0.0)
        self.assertTrue(face_accepts((-7.0, 50.0, 0.0), tri, normal, 16.0))
        self.assertFalse(face_accepts((-7.0, 50.0, 0.0), tri, normal, 16.0, [ridge]))
        self.assertTrue(face_accepts((20.0, 20.0, 0.0), tri, normal, 16.0, [ridge]))     # inside: bevels unused
        # A neighbour sloping up (a valley) does not stop it.
        self.assertTrue(face_accepts((-7.0, 50.0, 0.0), tri, normal, 16.0, [((s, 0.0, s), 0.0)]))

    def test_a_peak_stops_the_hull_at_its_height(self):
        w = world([])
        # A triangle whose highest point is a vertex at (0, 0, 50), falling away steeply:
        # the triangle solid's height slab stops the box 1/32 above it.
        w.add_triangle(facing(((0.0, 0.0, 50.0), (-200.0, 300.0, -400.0), (-200.0, -300.0, -400.0))), 1)
        t = w.sweep((0.0, 0.0, 200.0), (0.0, 0.0, 0.0), *HUMAN)
        self.assertAlmostEqual(200.0 - 200.0 * t, 50.0 + tf1_capsule.SOLID_DIST, places=4)

    def test_the_edge_planes_hold_a_hull_as_a_cylinder(self):
        # The same peak, as engine.dll's edge planes see it: a hull that hangs past the
        # peak by its full width still lands on it (a sphere would slide off and sink).
        w = world([])
        w.add_triangle(facing(((0.0, 0.0, 50.0), (200.0, 300.0, -400.0), (200.0, -300.0, -400.0))), 1)
        t = w.sweep((-15.0, 0.0, 200.0), (-15.0, 0.0, 0.0), *HUMAN)
        self.assertAlmostEqual(200.0 - 200.0 * t, 50.0 + tf1_capsule.SOLID_DIST, places=4)

    def test_a_wall_seen_from_above_is_its_edges(self):
        # A vertical triangle projects to a line in XY; retail maps have them.
        q = tf1_capsule.closest_on_triangle((5.0, 3.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (10.0, 0.0, 0.0))
        self.assertEqual(q, (5.0, 0.0, 0.0))
        w = world([])
        w.add_triangle(facing(((0.0, 0.0, 0.0), (0.0, 0.0, 64.0), (64.0, 0.0, 0.0))), 1)
        w.sweep((-40.0, -30.0, 32.0), (40.0, 30.0, 32.0), *HUMAN)


def analysis(points, w):
    nodes = [{'origin': p, 'offsets': [0.0] * 5} for p in points]
    return Analysis(nodes, [], w, [], None)


class FlightTests(unittest.TestCase):
    def test_nearest_node_is_the_nearest_origin_in_3d(self):
        a = analysis([(0.0, 0.0, 0.0), (100.0, 0.0, 300.0)], world([]))
        self.assertEqual(a.nearest_node((60.0, 0.0, 0.0)), 0)
        self.assertEqual(a.nearest_node((60.0, 0.0, 200.0)), 1)
        self.assertEqual(a.nearest_node((0.0, 800.0, 0.0)), -1)     # outside the 720-unit box

    def test_nearest_node_reuses_recent_answers(self):
        # The engine keeps its last 32 answers and reuses one for any position within 24 units.
        a = analysis([(0.0, 0.0, 0.0), (100.0, 0.0, 0.0)], world([]))
        self.assertEqual(a.nearest_node((45.0, 0.0, 0.0)), 0)
        self.assertEqual(a.nearest_node((60.0, 0.0, 0.0)), 0)
        for i in range(32):
            a.nearest_node((0.0, 0.0, 100.0 + 24.0 * i))
        self.assertEqual(a.nearest_node((60.0, 0.0, 0.0)), 1)

    def test_neighbours_past_the_first_skip_traverse_links(self):
        # Hull bytes 32 and 64 (traverses) lack bit 0, the one GetNeighborNodes tests.
        nodes = [{'origin': (float(i), 0.0, 0.0), 'offsets': [0.0] * 5} for i in range(4)]
        a = Analysis(nodes, [(0, 1, [64, 0, 0, 0, 0]), (1, 2, [64, 0, 0, 0, 0]), (1, 3, [1] * 5)], world([]), [], None)
        self.assertEqual(a.neighbour_nodes(0), [0, 1, 3])
        self.assertEqual(a.neighbour_nodes(0, count=2), [0, 1])

    def test_edge_differences_are_truncated(self):
        a = analysis([(0.0, 0.0, 0.0)], world([((-512, -512, -32), (512, 512, 0))]))
        # Corners hit the floor 24.57 below: the script's integer abs() makes 4 x 24 = 96.
        self.assertTrue(a.edges_flat((0.0, 0.0, 24.6)))
        self.assertFalse(a.edges_flat((0.0, 0.0, 25.2)))     # 4 x 25 = 100

    def test_neighbours_follow_links_breadth_first(self):
        nodes = [{'origin': (float(i), 0.0, 0.0), 'offsets': [0.0] * 5} for i in range(5)]
        links = [(0, 1, [0, 1, 1, 1, 1]), (1, 2, [1, 1, 1, 1, 1]), (1, 3, [0, 1, 1, 1, 1]), (2, 4, [1] * 5)]
        a = Analysis(nodes, links, world([]), [], None)
        # Any hull's link leaves the start node; after that only human links.
        self.assertEqual(a.neighbour_nodes(0), [0, 1, 2, 4])

    def test_dropship_rules_skip_spectre_nodes(self):
        # mp/_goblin_dropship.nut: no zipline target on an IsSpectreNode node (flag 0x2000000).
        floor = world([((-512, -512, -32), (512, 512, 0))])
        nodes = [{'origin': (0.0, 0.0, 0.0), 'offsets': [0.0] * 5},
                 {'origin': (64.0, 0.0, 0.0), 'offsets': [0.0] * 5, 'flags': 0x2000000}]
        a = Analysis(nodes, [(0, 1, [1] * 5)], floor, [], None)
        self.assertEqual(list(a.deploy_nodes((0.0, 0.0, 300.0), (90.0, 0.0, 0.0))), [0])
        a.nodes[0]['flags'] = 0x2000000
        self.assertIsNone(a.deploy_nodes((0.0, 0.0, 300.0), (90.0, 0.0, 0.0)))


class ProfileTests(unittest.TestCase):
    EVENTS = [
        'FLIGHT CONST ANALYSIS_STEPS 8', 'FLIGHT SOLDIER -16 -16 0 16 16 72',
        'FLIGHT CALLIN models/d.mdl 700', 'FLIGHT INDEX models/d.mdl fly 0',
        'FLIGHT ANALYSIS models/d.mdl fly mask=131083 iterator=2 hull=0 mins=-1 -1 0 maxs=1 1 2 points=1',
        'FLIGHT POINT models/d.mdl fly 0 1 2 3 0 90 0', 'FLIGHT PREVIEW models/d.mdl fly 4 5 6 0 0 0',
        'FLIGHT ATTACH models/d.mdl fly left 0 RopeA 7 8 9 0 0 0',
        'FLIGHT ANALYSIS models/g.mdl pt_zipline_slide_idle mask=1 iterator=1 hull=-1 mins=none maxs=none points=0',
        'FLIGHT TITAN yaw=0 impact=5.0 offset=0.5 1 -7 mins=-60 -60 0 maxs=60 60 235 mask=35667979',
        'FLIGHT NEAREST 1 2 3 4', 'FLIGHT DONE']

    def test_parse(self):
        profile, nodes, nearest = parse(self.EVENTS)
        analysis_ = profile['analyses']['models/d.mdl fly']
        self.assertEqual(analysis_['iterator'], 2)
        self.assertEqual(analysis_['points'][0]['angles'], [0.0, 90.0, 0.0])
        self.assertEqual(analysis_['attach']['left'][0]['name'], 'RopeA')
        self.assertIn('models/g.mdl pt_zipline_slide_idle', profile['analyses'])
        self.assertEqual(profile['titan']['0']['offset'], [0.5, 1.0, -7.0])
        self.assertEqual(nearest, [{'pos': [1.0, 2.0, 3.0], 'node': 4}])

    def test_script_error_is_raised(self):
        with self.assertRaises(ValueError):
            parse(self.EVENTS + ['FLIGHT ERROR the index is out of range'])


if __name__ == '__main__':
    unittest.main()
