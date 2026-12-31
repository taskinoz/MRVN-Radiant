"""The parts of build_apex_coliseum.py that need no game file."""
import unittest

import numpy as np

import build_apex_coliseum as c


def chart(points, material='world/x/tile'):
    return dict(material=material, vertices=[[*p, 0, 0, 1, 0, 0, 255, 255, 255, 255, 0, 0] for p in points], indices=list(range(len(points))))


class ColiseumTests(unittest.TestCase):
    def test_only_the_arena_is_kept(self):
        near, far = [(0, 0, 0), (9, 0, 0), (0, 9, 0)], [(0, 0, -7300), (9, 0, -7300), (0, 9, -7300)]
        got = c.crop([chart(far+near), chart(far), chart(near, 'tools/skybox')])
        self.assertEqual([(m['material'], len(m['vertices']), m['indices']) for m in got], [(c.PREFIX+'tile', 3, [0, 1, 2])])

    def test_panorama_faces_inwards_and_does_not_wrap(self):
        centre = np.array(c.SKY_ROOM, float)
        for sign in (1, -1):
            for mesh in c.unlit(c.ball(c.SKY_ROOM, 120), 'm', c.SKY_ROOM, sign):
                self.assertEqual(c.facing(mesh), sign)
                rows = np.array(mesh['vertices']).reshape(-1, 3, 14)
                self.assertLessEqual(np.ptp(rows[:, :, 6], axis=1).max(), .5)
                self.assertTrue(np.all(np.sum((centre-rows[:, :, :3])*rows[:, :, 3:6], axis=2) > 0))

    def test_refined_triangles_cover_the_same_surface_without_gaps(self):
        # Corners rounded first: neighbours must share them exactly, as the triangles of a model do.
        ball = [[[round(v, 3)+0. for v in p] for p in t] for t in c.ball((0, 0, 0), 900, 6, 12)]
        got = c.refine(ball, (0, 0, 0))
        area = lambda ts: sum(np.linalg.norm(np.cross(np.subtract(b, a), np.subtract(d, a))) for a, b, d in ts)  # noqa: E731
        self.assertAlmostEqual(area(got)/area(ball), 1, 6)
        self.assertGreater(len(got), len(ball))
        edges = {}
        for t in got:
            for a, b in zip(t, t[1:]+t[:1]):
                edges[tuple(sorted((a, b)))] = edges.get(tuple(sorted((a, b))), 0)+1
        self.assertEqual(set(edges.values()), {2})

    def test_the_dome_lets_the_sun_through(self):
        text = c.shaders({'world/a/dome': dict(kind='unlit', surface='glass'), 'world/a/net': dict(kind='masked', surface='metal')})
        dome, net = text.split('textures/world/a/')[1:]
        self.assertIn('$compileflag noshadow', dome)
        self.assertIn('LitBumpGeneric', dome)  # the Season 30 client draws nothing with UnlitGeneric vertices
        self.assertIn('$compileflag alphashadow', net)

    def test_shell_surrounds_the_box(self):
        self.assertEqual(len(c.shell((-1, -1, -1), (1, 1, 1), 'sky')), 6)


if __name__ == '__main__':
    unittest.main()
