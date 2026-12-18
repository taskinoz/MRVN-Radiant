"""tf1coll (C++) against build_tf1_ain.Collision (Python): every trace and sweep must agree
bit for bit. The unit tests use synthetic worlds; run as a script on a real map to replay
many traces through both and time them:

    python test_tf1coll.py MAP.bsp [MODEL_ROOT ...] [--count N]
"""
import argparse
import math
import random
import sys
import time
import unittest

import build_tf1_ain as b
import tf1coll
from test_build_tf1_ain import cube_piece, world

def hull_boxes():
    """A line, the AI hulls' sizes and the placement slice."""
    boxes = [((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)), ((-16.0, -16.0, 0.0), (16.0, 16.0, 72.0)),
             ((-15.0, -15.0, 0.0), (15.0, 15.0, 36.0)), ((-60.0, -60.0, 0.0), (60.0, 60.0, 245.0)),
             ((-8.0, -8.0, 0.0), (8.0, 8.0, 8.0)), ((-32.0, -32.0, 0.0), (32.0, 32.0, 2.0))]
    return boxes


def compare(test, w, native, rng, count, centre, spread):
    """COUNT random traces and sweeps around CENTRE; returns the number compared."""
    boxes = hull_boxes()
    masks = [b.MOVE_MASK, b.SAFETY_MASK, 1, 0xffffffff]
    for i in range(count):
        p0 = tuple(centre[k] + rng.uniform(-spread, spread) for k in range(3))
        if rng.random() < 0.3:
            p1 = tuple(p0[k] + rng.choice((-1, 0, 1)) * rng.uniform(0, spread) * (k < 2) for k in range(3))
        else:
            p1 = tuple(centre[k] + rng.uniform(-spread, spread) for k in range(3))
        if rng.random() < 0.05:
            p1 = p0
        mins, maxs = rng.choice(boxes)
        mask = rng.choice(masks)
        flags = dict(triangles=rng.random() > 0.1, brushes=rng.random() > 0.1, props=rng.random() > 0.1)
        want = w.trace(p0, p1, mins, maxs, mask, **flags)
        got = native.trace(p0, p1, mins, maxs, mask, **flags)
        if want.get('normal') is not None:
            want['normal'] = tuple(want['normal'])
        test(want, got, (i, p0, p1, mins, maxs, mask, flags))
        sw_props, sw_tri = rng.random() > 0.2, rng.random() > 0.2
        want = w.sweep(p0, p1, mins, maxs, props=sw_props, mask=mask, triangles=sw_tri)
        got = native.sweep(p0, p1, mins, maxs, sw_props, mask, sw_tri)
        test(want, got, ('sweep', i, p0, p1, mins, maxs, mask, sw_props, sw_tri))
    return count


def synthetic():
    w = world([((-512, -512, -64), (512, 512, 0)), ((-80, -160, 0), (80, 160, 192)),
               ((200, 200, 0), (260, 300, 96)), ((-400, 100, 0), (-300, 400, 300))],
              contents=[1, 1, 0x4000, 1], cells=[(0, 4), (0, 4)])
    # a slanted side on the pillar, nodraw on one of its sides
    lo, hi, planes = w.brushes[1]
    w.brushes[1] = (lo, hi, planes + [((0.6, 0.0, 0.8), 120.0)])
    w.sky[1] = w.sky[1] + [True]
    w.nodraw[1] = [False, True, False, False, False, False, False]
    w.add_triangle([(-300, -300, 0), (-100, -300, 0), (-200, -100, 120)], 1)
    w.add_triangle([(300, -300, 40), (100, -300, 0), (200, -100, 0)], 1, sky=True)
    w.primitives += [(b.PRIMITIVE_TRIANGLES, 7)] * 2
    w.world_brushes = len(w.brushes)
    for origin, angles, scale in (((300, 0, 0), (0, 30, 0), 1.0), ((-200, -200, 120), (10, 45, 5), 1.7),
                                  ((0, 300, 0), (0, 0, 0), 0.5)):
        b.add_props(w, [('cube', origin, angles, scale)], {'cube': [cube_piece(32.0)]}, [])
    return w


@unittest.skipIf(tf1coll.library() is None, 'tf1coll not built (cmake -S tools/respawn/tf1coll)')
class Tf1CollTests(unittest.TestCase):
    def same(self, want, got, what):
        self.assertEqual(want, got, what)

    def test_hypot_matches_python(self):
        rng = random.Random(1)
        lib = tf1coll.library()
        for _ in range(200000):
            x = rng.uniform(-1, 1) * 10 ** rng.uniform(-6, 5)
            y = rng.uniform(-1, 1) * 10 ** rng.uniform(-6, 5)
            self.assertEqual(lib.tc_hypot(x, y), math.hypot(x, y), (x, y))

    def test_dist_matches_python(self):
        rng = random.Random(4)
        lib = tf1coll.library()
        for _ in range(100000):
            p = [rng.uniform(-1, 1) * 10 ** rng.uniform(-3, 4.5) for _ in range(3)]
            q = [rng.uniform(-1, 1) * 10 ** rng.uniform(-3, 4.5) for _ in range(3)]
            self.assertEqual(lib.tc_dist(tf1coll._doubles(p), tf1coll._doubles(q)), math.dist(p, q))

    def test_brush_faces_match_python(self):
        from port_tf2_to_apex import _brush_faces_python
        rng = random.Random(5)
        for _ in range(500):
            lo = [rng.uniform(-3000, 3000) for _ in range(3)]
            hi = [v + rng.uniform(1, 600) for v in lo]
            planes = [(*n, s * (hi[a] if s > 0 else -lo[a])) for a in range(3) for s in (-1, 1)
                      for n in [[float(s) if k == a else 0.0 for k in range(3)]]]
            centre = [(x + y) / 2 for x, y in zip(lo, hi)]
            for _ in range(rng.randrange(0, 6)):
                n = [rng.uniform(-1, 1) for _ in range(3)]
                size = math.sqrt(sum(x * x for x in n))
                n = [x / size for x in n]
                planes.append((*n, sum(x * y for x, y in zip(n, centre)) + rng.uniform(-50, 300)))
            if rng.random() < 0.2:
                planes.append(planes[rng.randrange(len(planes))])     # the same plane twice
            want = [((tuple(p)), q) for p, q in _brush_faces_python(planes, lo, hi)]
            self.assertEqual(tf1coll.brush_faces(planes, lo, hi), want)

    def test_synthetic_world(self):
        w = synthetic()
        native = tf1coll.Native(w)
        compare(self.same, w, native, random.Random(2), 3000, (0, 0, 60), 600)


def replay(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument('bsp')
    parser.add_argument('roots', nargs='*')
    parser.add_argument('--count', type=int, default=3000)
    args = parser.parse_args(argv)
    start = time.perf_counter()
    w, _ = b.load_world(args.bsp, args.roots)
    w._native = None        # load_world hands the world to tf1coll; compare against Python
    print(f'decoded in {time.perf_counter() - start:.1f} s: {w.world_brushes} world brushes, '
          f'{len(w.brushes) - w.world_brushes} prop pieces, {len(w.tris)} triangles')
    start = time.perf_counter()
    native = tf1coll.Native(w)
    print(f'handed to tf1coll in {time.perf_counter() - start:.1f} s')
    nodes = b.find_nodes(b.entities(__import__('pathlib').Path(args.bsp),
                                     b.inspect(__import__('pathlib').Path(args.bsp))))
    rng = random.Random(3)
    bad = []

    def test(want, got, what):
        if want != got:
            bad.append((what, want, got))
    for _ in range(args.count // 100):
        centre = rng.choice(nodes)['origin']
        compare(test, w, native, rng, 100, centre, 400)
    print(f'{args.count} traces and sweeps: {len(bad)} differ')
    for what, want, got in bad[:10]:
        print(' ', what, '\n    python', want, '\n    native', got)
    # timing on the same calls
    calls = []
    for _ in range(2000):
        centre = rng.choice(nodes)['origin']
        p0 = tuple(centre[k] + rng.uniform(-300, 300) for k in range(3))
        p1 = tuple(centre[k] + rng.uniform(-300, 300) for k in range(3))
        calls.append((p0, p1) + rng.choice(hull_boxes()))
    for name, fn in (('python', w.trace), ('native', native.trace)):
        start = time.perf_counter()
        for p0, p1, mins, maxs in calls:
            fn(p0, p1, mins, maxs, b.MOVE_MASK)
        print(f'{name}: {(time.perf_counter() - start) / len(calls) * 1e6:.1f} us per trace')
    return 1 if bad else 0


if __name__ == '__main__':
    if len(sys.argv) > 1 and not sys.argv[1].startswith('-'):
        sys.exit(replay(sys.argv[1:]))
    unittest.main()
