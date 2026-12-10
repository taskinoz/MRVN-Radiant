"""Capsule and ray sweeps against triangles, as TF1's triangle collision answers hull traces.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
Original implementation. TFO's own graph builder rests a hull on triangle collision
(patches, meshes) as a vertical capsule would: radius the hull's half width, bottom
at the hull's feet (docs/respawn/RESPAWN_TF1_NAVIGATION.md). Brushes and props
stay boxes.
"""
import math

EDGES = True
EDGE_REACH = 0.5      # a face contact past an edge counts up to this share of the radius (TFO accepted 0.469, rejected 0.600)
BEVEL_SLACK = 0.002   # ... unless the hull is further than this in front of one of the triangle's bevel planes
GAP = 0.01            # TFO's resting heights on triangles sit 0.006-0.012 units clear
GOLDEN = (math.sqrt(5.0) - 1.0) / 2.0


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def closest_on_triangle(p, a, b, c):
    """Closest point to P on triangle ABC (Ericson, Real-Time Collision Detection 5.1.5).
    A degenerate triangle (a wall seen from above) is treated as its three edges."""
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    n = cross(ab, ac)
    if dot(n, n) <= 1e-12:
        best = None
        for s, e in ((a, b), (b, c), (c, a)):
            d = sub(e, s)
            length = dot(d, d)
            t = min(max(dot(sub(p, s), d) / length, 0.0), 1.0) if length > 1e-12 else 0.0
            q = (s[0] + t * d[0], s[1] + t * d[1], s[2] + t * d[2])
            gap = sub(p, q)
            if best is None or dot(gap, gap) < best[0]:
                best = (dot(gap, gap), q)
        return best[1]
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return a
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return b
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        v = d1 / (d1 - d3)
        return (a[0] + v * ab[0], a[1] + v * ab[1], a[2] + v * ab[2])
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return c
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        w = d2 / (d2 - d6)
        return (a[0] + w * ac[0], a[1] + w * ac[1], a[2] + w * ac[2])
    va = d3 * d6 - d5 * d4
    if va <= 0 and d4 - d3 >= 0 and d5 - d6 >= 0:
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return (b[0] + w * (c[0] - b[0]), b[1] + w * (c[1] - b[1]), b[2] + w * (c[2] - b[2]))
    denom = 1.0 / (va + vb + vc)
    v, w = vb * denom, vc * denom
    return (a[0] + ab[0] * v + ac[0] * w, a[1] + ab[1] * v + ac[1] * w, a[2] + ab[2] * v + ac[2] * w)


def segment_segment(p1, q1, p2, q2):
    """Squared distance between segments P1Q1 and P2Q2 (Ericson 5.1.9)."""
    d1, d2, r = sub(q1, p1), sub(q2, p2), sub(p1, p2)
    a, e, f = dot(d1, d1), dot(d2, d2), dot(d2, r)
    if a <= 1e-12 and e <= 1e-12:
        return dot(r, r)
    if a <= 1e-12:
        s, t = 0.0, min(max(f / e, 0.0), 1.0)
    else:
        c = dot(d1, r)
        if e <= 1e-12:
            t, s = 0.0, min(max(-c / a, 0.0), 1.0)
        else:
            b = dot(d1, d2)
            denom = a * e - b * b
            s = min(max((b * f - c * e) / denom, 0.0), 1.0) if denom > 1e-12 else 0.0
            t = (b * s + f) / e
            if t < 0.0:
                t, s = 0.0, min(max(-c / a, 0.0), 1.0)
            elif t > 1.0:
                t, s = 1.0, min(max((b - c) / a, 0.0), 1.0)
    c1 = (p1[0] + d1[0] * s, p1[1] + d1[1] * s, p1[2] + d1[2] * s)
    c2 = (p2[0] + d2[0] * t, p2[1] + d2[1] * t, p2[2] + d2[2] * t)
    d = sub(c1, c2)
    return dot(d, d)


def segment_hits_triangle(p, q, tri):
    """Fraction along PQ where it crosses triangle TRI (either side), or None."""
    a, b, c = tri
    ab, ac = sub(b, a), sub(c, a)
    d = sub(q, p)
    h = cross(d, ac)
    det = dot(ab, h)
    if abs(det) < 1e-12:
        return None
    inv = 1.0 / det
    s = sub(p, a)
    u = dot(s, h) * inv
    if u < 0.0 or u > 1.0:
        return None
    qv = cross(s, ab)
    v = dot(d, qv) * inv
    if v < 0.0 or u + v > 1.0:
        return None
    t = dot(ac, qv) * inv
    return t if 0.0 <= t <= 1.0 else None


def front_plane(tri):
    """The face the engine collides with: clockwise seen from the front, so the
    normal is (C-A) x (B-A). Returns (unit normal, distance) or None if degenerate."""
    n = cross(sub(tri[2], tri[0]), sub(tri[1], tri[0]))
    length = math.sqrt(dot(n, n))
    if length < 1e-9:
        return None
    n = (n[0] / length, n[1] / length, n[2] / length)
    return n, dot(n, tri[0])


def face_accepts(point, tri, normal, radius, bevels=()):
    """Whether a contact POINT on the face plane counts: inside the triangle, or past
    one edge, within that edge's span and at most EDGE_REACH * RADIUS from it (TFO
    resolves edges conservatively and vertices exactly). Past an edge, the hull's
    sphere (RADIUS above POINT) must also not be in front of any of BEVELS, the planes
    of the triangles the BSP lists as this one's bevels (TRICOLL_BEVEL_INDICES): on
    retail terrain the contact then stops at the ridge, while a triangle without
    bevels keeps the full reach."""
    past = False
    for i in range(3):
        a, b = tri[i], tri[(i + 1) % 3]
        edge = sub(b, a)
        outward = cross(normal, edge)      # points out of a clockwise front face
        rel = sub(point, a)
        out = dot(outward, rel)
        if out <= 0.0:
            continue
        length2 = dot(edge, edge)
        along = dot(rel, edge) / length2
        if along < 0.0 or along > 1.0:
            return False                   # a vertex region
        if out / math.sqrt(dot(outward, outward)) > radius * EDGE_REACH:
            return False
        past = True
        # Past an edge but within the strip: still check the other edges' vertex regions.
    if past and bevels:
        centre = tuple(point[k] + normal[k] * (radius + GAP) for k in range(3))
        if any(dot(n, centre) - d > radius + GAP + BEVEL_SLACK for n, d in bevels):
            return False
    return True


def edge_sweep(p0, d, bottom, top, radius, a, b):
    """First fraction where the vertical capsule touches edge AB, or None."""
    def gap(t):
        x, y, z = p0[0] + d[0] * t, p0[1] + d[1] * t, p0[2] + d[2] * t
        return math.sqrt(segment_segment((x, y, z + bottom), (x, y, z + top), a, b)) - radius
    return first_contact(gap, math.sqrt(dot(d, d)))


def first_contact(gap, travel=None):
    """First t in [0, 1] where the convex GAP(t) reaches 0, or None. The gap shrinks
    by at most TRAVEL (the distance moved) over the sweep, so a larger start gap is a miss."""
    start = gap(0.0)
    if start <= 0.0:
        return 0.0
    if travel is not None and start > travel:
        return None
    lo, hi = 0.0, 1.0
    x1, x2 = hi - GOLDEN * (hi - lo), lo + GOLDEN * (hi - lo)
    f1, f2 = gap(x1), gap(x2)
    for _ in range(40):
        if f1 <= 0.0 or f2 <= 0.0:
            break
        if f1 < f2:
            hi, x2, f2 = x2, x1, f1
            x1 = hi - GOLDEN * (hi - lo)
            f1 = gap(x1)
        else:
            lo, x1, f1 = x1, x2, f2
            x2 = lo + GOLDEN * (hi - lo)
            f2 = gap(x2)
    end = x1 if f1 <= 0.0 else x2 if f2 <= 0.0 else 1.0 if gap(1.0) <= 0.0 else None
    if end is None:
        return None
    lo, hi = 0.0, end
    for _ in range(40):
        mid = (lo + hi) / 2
        if gap(mid) > 0.0:
            lo = mid
        else:
            hi = mid
    return lo


def vertex_sweep(p0, d, bottom, top, radius, vertex):
    """First fraction where the vertical capsule touches VERTEX, or None."""
    def gap(t):
        x, y, z = p0[0] + d[0] * t, p0[1] + d[1] * t, p0[2] + d[2] * t
        h = min(max(vertex[2], z + bottom), z + top)
        return math.sqrt((vertex[0] - x) ** 2 + (vertex[1] - y) ** 2 + (vertex[2] - h) ** 2) - radius
    return first_contact(gap, math.sqrt(dot(d, d)))


def hull_sweep(p0, p1, bottom, top, radius, tri, plane, bevels=()):
    """Sweep a vertical capsule (axis BOTTOM..TOP above the moving point, RADIUS) from
    P0 to P1 against one-sided triangle TRI with front PLANE and bevel planes BEVELS,
    as TFO's builder does. Returns (fraction, started_inside) or None."""
    normal, dist = plane
    d = sub(p1, p0)
    # Never within RADIUS of the plane, on one side throughout: no contact.
    heights = [dot(normal, (p[0], p[1], p[2] + z)) - dist for p in (p0, p1) for z in (bottom, top)]
    if min(heights) > radius or max(heights) < -radius:
        return None
    axis, nearest, distance = closest_to_axis(p0, bottom, top, tri)
    if distance < radius - 1e-6:
        # Overlapping from behind is start-solid. From the front it is a hit at
        # once, unless the hull moves away from the face.
        behind = dot(normal, axis) - dist
        foot = (axis[0] - normal[0] * behind, axis[1] - normal[1] * behind, axis[2] - normal[2] * behind)
        if behind < 0.0 and face_accepts(foot, tri, normal, 0.0):
            return 0.0, True
        return None if dot(normal, d) > 1e-9 else (0.0, False)
    best = None
    approach = dot(normal, d)
    if approach < 0.0:
        # The axis point that reaches the plane first.
        if normal[2] > 1e-9:
            lift = bottom
        elif normal[2] < -1e-9:
            lift = top
        else:
            centre_z = (tri[0][2] + tri[1][2] + tri[2][2]) / 3.0
            lift = min(max(centre_z - p0[2], bottom), top)
        q0 = (p0[0], p0[1], p0[2] + lift)
        s0 = dot(normal, q0) - dist
        if s0 >= radius:
            t = (s0 - radius - GAP) / -approach
            if 0.0 <= t <= 1.0:
                q = (q0[0] + d[0] * t, q0[1] + d[1] * t, q0[2] + d[2] * t)
                contact = (q[0] - normal[0] * (radius + GAP), q[1] - normal[1] * (radius + GAP),
                           q[2] - normal[2] * (radius + GAP))
                if face_accepts(contact, tri, normal, radius, bevels):
                    best = t
    for vertex in tri:
        t = vertex_sweep(p0, d, bottom, top, radius, vertex)
        if t is not None and (best is None or t < best):
            best = t
    if EDGES:
        for i in range(3):
            t = edge_sweep(p0, d, bottom, top, radius, tri[i], tri[(i + 1) % 3])
            if t is not None and (best is None or t < best):
                best = t
    return None if best is None else (best, False)


SOLID_EPSILON = 1e-4    # engine.dll's plane tolerance in the triangle clip
SOLID_DIST = 0.03125    # ... and how far short of a plane an entering trace stops


class _Clip:
    """Cyrus-Beck clip with fractions kept as numerator / denominator, as engine.dll does."""

    def __init__(self, best):
        self.enter = (0.0, -1.0)
        self.leave = (best + 1.1920929e-07, 1.0)
        self.start_out = False

    def plane(self, inside, motion):
        """INSIDE: expansion minus the start's distance (positive: behind the plane);
        MOTION: the plane normal dotted with the sweep. False: no contact."""
        if motion >= -SOLID_EPSILON:
            if inside <= SOLID_EPSILON:
                return False
            if motion * self.leave[0] > inside * self.leave[1]:
                self.leave = (inside, motion)
        elif inside <= -SOLID_EPSILON:
            self.start_out = True
            num = inside + SOLID_DIST
            if motion * self.enter[0] < num * self.enter[1]:
                self.enter = (num, motion)
        return True

    def open(self):
        return self.leave[1] * self.enter[0] > self.enter[1] * self.leave[0]


def _xy_near(c, tri, r):
    """Whether C's XY is within R of triangle TRI's XY outline (engine.dll's test before a
    vertical sweep)."""
    e0, e1, e2 = sub(tri[1], tri[0]), sub(tri[2], tri[1]), sub(tri[0], tri[2])
    area = e2[0] * e1[1] - e1[0] * e2[1] + e0[1] * e1[0] - e0[0] * e1[1] + e0[0] * e2[1] - e0[1] * e2[0]
    sign = 1.0 if area >= 0.0 else -1.0
    r2 = r * r
    inside = True
    for i in range(3):
        a, b = tri[i], tri[(i + 1) % 3]
        rx, ry = c[0] - a[0], c[1] - a[1]
        ex, ey = b[0] - a[0], b[1] - a[1]
        side = (ry * ex - rx * ey) * sign
        if side <= 0.0:
            continue
        inside = False
        along = rx * ex + ry * ey
        if along > 0.0:
            length2 = ex * ex + ey * ey
            if along >= length2:
                if (rx - ex) ** 2 + (ry - ey) ** 2 < r2:
                    return True
            elif side * side < length2 * r2:
                return True
        elif rx * rx + ry * ry < r2:
            return True
    return inside


def _xy_interval(c, d, tri, r):
    """engine.dll 0x2b5ec0 for a sweep that moves in XY: the times along C + t D when C's
    XY is within R of triangle TRI's XY outline, entering at R + SOLID_DIST (along the
    edge normal or from the vertex) and leaving at R. Returns (enter, leave, started_out),
    enter None when the start is within R, or None if the disc never reaches it."""
    def dist2(t):
        p = (c[0] + d[0] * t, c[1] + d[1] * t, 0.0)
        q = closest_on_triangle(p, *[(v[0], v[1], 0.0) for v in tri])
        return (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2

    def crossing(radius, first):
        """First (or last) t where the XY distance equals RADIUS, solved per feature."""
        r2 = radius * radius
        dd = d[0] * d[0] + d[1] * d[1]
        found = []
        for i in range(3):
            a, b = tri[i], tri[(i + 1) % 3]
            ex, ey = b[0] - a[0], b[1] - a[1]
            length = math.hypot(ex, ey)
            # vertex circle
            rx, ry = c[0] - a[0], c[1] - a[1]
            bq = rx * d[0] + ry * d[1]
            disc = bq * bq - dd * (rx * rx + ry * ry - r2)
            if disc >= 0.0:
                root = math.sqrt(disc)
                for t in ((-bq - root) / dd, (-bq + root) / dd):
                    found.append(t)
            if length < 1e-9:
                continue
            nx, ny = ey / length, -ex / length      # either side; both lines are tried
            for s in (1.0, -1.0):
                h0 = s * (rx * nx + ry * ny)
                v = s * (d[0] * nx + d[1] * ny)
                if abs(v) < 1e-12:
                    continue
                t = (radius - h0) / v
                px, py = rx + d[0] * t, ry + d[1] * t
                along = (px * ex + py * ey) / (length * length)
                if 0.0 <= along <= 1.0:
                    found.append(t)
        good = [t for t in found if abs(math.sqrt(dist2(t)) - radius) < 1e-3]
        if not good:
            return None
        return min(good) if first else max(good)

    start = math.sqrt(dist2(0.0))
    leave = crossing(r, False)
    if leave is None:
        return None
    if start <= r:
        return None, leave, False
    enter = crossing(r + SOLID_DIST, True)
    if enter is None:
        enter = crossing(r, True)
    if enter is None:
        return None
    return enter, leave, True


def solid_sweep(c, d, r, ez, tri, plane, bevels=(), best=1.0):
    """TFO engine.dll's hull trace against one collision triangle (RVA 0x2b66e0), for the
    sweep of a box centred on C (half width R, half height EZ) by D. See solid_drop; a
    sweep that moves in XY replaces the XY test with _xy_interval. Returns (fraction,
    started_inside, all_solid) or None."""
    normal, dist = plane
    clip = _Clip(best)
    cap = ez - r
    expand = r + abs(normal[2]) * cap
    height = dot(normal, c) - dist
    motion = dot(normal, d)
    if motion < -SOLID_EPSILON:
        ok = clip.plane(height + expand, -motion) and clip.plane(expand - height, motion)
    elif motion > SOLID_EPSILON:
        ok = clip.plane(expand - height, motion) and clip.plane(expand + height, -motion)
    else:
        ok = abs(height) - SOLID_EPSILON < expand
    if not ok or not clip.open():
        return None
    if d[0] == 0.0 and d[1] == 0.0:
        if not _xy_near(c, tri, r):
            return None
    else:
        span = _xy_interval(c, d, tri, r)
        if span is None:
            return None
        enter, leave, out = span
        if leave * clip.leave[1] < clip.leave[0]:
            clip.leave = (leave, 1.0)
        if out:
            clip.start_out = True
            if enter > clip.enter[0] / clip.enter[1]:
                clip.enter = (-enter, -1.0)
        if not clip.open():
            return None
    for i in range(3):
        a = tri[i]
        m = cross(normal, sub(tri[(i + 1) % 3], a))
        length = math.sqrt(dot(m, m)) + 1.17549435e-38
        m = (m[0] / length, m[1] / length, m[2] / length)
        if not clip.plane(math.hypot(m[0], m[1]) * r + abs(m[2]) * ez - dot(m, sub(c, a)), dot(m, d)):
            return None
    top = max(v[2] for v in tri) + ez
    bottom = min(v[2] for v in tri) - ez
    if not clip.plane(top - c[2], d[2]) or not clip.plane(c[2] - bottom, -d[2]) or not clip.open():
        return None
    for n, dd in bevels:
        if not clip.plane(r + abs(n[2]) * cap - (dot(n, c) - dd), dot(n, d)):
            return None
    if not clip.open():
        return None
    if clip.start_out:
        return clip.enter[0] / clip.enter[1], False, False
    return 0.0, True, clip.leave[0] >= clip.leave[1]


def solid_drop(c, drop, r, ez, tri, plane, bevels=(), best=1.0):
    """TFO engine.dll's hull trace against one collision triangle (RVA 0x2b66e0, bevels
    0x2b5080), for a vertical sweep from centre C down by DROP. The hull is the trace
    box: half width R, half height EZ. The triangle is a convex solid: its face as a
    two-sided slab expanded by R + |nz| (EZ - R), three edge planes (each through an edge,
    perpendicular to the face) expanded as a cylinder, R |m_xy| + EZ |mz|, the slab of
    its height +/- EZ, and the planes of its bevel triangles, expanded like the face.
    Returns the fraction where the trace stops (SOLID_DIST short of the entering plane),
    0.0 if it starts inside, or None."""
    if not _xy_near(c, tri, r):
        return None
    normal, dist = plane
    clip = _Clip(best)
    cap = ez - r
    expand = r + abs(normal[2]) * cap
    height = dot(normal, c) - dist
    motion = -normal[2] * drop
    if motion < -SOLID_EPSILON:
        ok = clip.plane(height + expand, -motion) and clip.plane(expand - height, motion)
    elif motion > SOLID_EPSILON:
        ok = clip.plane(expand - height, motion) and clip.plane(expand + height, -motion)
    else:
        ok = abs(height) - SOLID_EPSILON < expand
    if not ok or not clip.open():
        return None
    for i in range(3):
        a = tri[i]
        m = cross(normal, sub(tri[(i + 1) % 3], a))
        length = math.sqrt(dot(m, m)) + 1.17549435e-38
        m = (m[0] / length, m[1] / length, m[2] / length)
        if not clip.plane(math.hypot(m[0], m[1]) * r + abs(m[2]) * ez - dot(m, sub(c, a)), -m[2] * drop):
            return None
    top = max(v[2] for v in tri) + ez
    bottom = min(v[2] for v in tri) - ez
    if not clip.plane(top - c[2], -drop) or not clip.plane(c[2] - bottom, drop) or not clip.open():
        return None
    for n, d in bevels:
        if not clip.plane(r + abs(n[2]) * cap - (dot(n, c) - d), -n[2] * drop):
            return None
    if not clip.open():
        return None
    return clip.enter[0] / clip.enter[1] if clip.start_out else 0.0


def closest_to_axis(p, bottom, top, tri):
    """Closest points between the vertical axis P+BOTTOM..P+TOP and TRI, and their distance."""
    def at(z):
        q = (p[0], p[1], p[2] + z)
        c = closest_on_triangle(q, *tri)
        return math.sqrt(dot(sub(q, c), sub(q, c))), q, c
    lo, hi = bottom, top
    for _ in range(60):
        if hi - lo < 1e-4:
            break
        m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if at(m1)[0] <= at(m2)[0]:
            hi = m2
        else:
            lo = m1
    distance, q, c = min(at(lo), at(hi), at(bottom), at(top))
    return q, c, distance
