// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
/*
    tf1coll: the collision traces of build_tf1_ain.py (Collision.trace, .ray, .sweep)
    in C++, for speed. Python decodes the BSP's own collision (brushes with their planes,
    contents and side flags, collision triangles with their bevels, the cell grid and
    its primitive order) and the static props' .phy pieces, and hands them over in
    memory; nothing is converted to another file format. Every result must equal the
    Python code's bit for bit: the arithmetic is in doubles, in the same order.
    test_tf1coll.py replays a map's traces through both.
*/
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <map>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#if defined(_WIN32)
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif

namespace {

const double DIST_EPSILON = 0.03125;
const double GRAZE = 1e-5;
const double PROP_CLOSING = 1e-4;
const double CELL = 256.0;
const double SOLID_EPSILON = 1e-4;
const double SOLID_DIST = 0.03125;

struct V3 { double x[3]; double operator[](int k) const { return x[k]; } double &operator[](int k) { return x[k]; } };
inline V3 sub(const V3 &a, const V3 &b) { return {{a[0] - b[0], a[1] - b[1], a[2] - b[2]}}; }
inline double dot(const V3 &a, const V3 &b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
inline V3 cross(const V3 &a, const V3 &b) {
    return {{a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]}};
}
// Python's sum(n[k] * p[k] for k in range(3)): 0 + a + b + c, left to right.
inline double dot3(const double *n, const double *p) { return n[0] * p[0] + n[1] * p[1] + n[2] * p[2]; }

struct Plane { V3 n; double d; };

struct Piece {                 // a world brush or a prop's convex piece
    V3 lo, hi;
    std::vector<Plane> planes;
    std::vector<uint8_t> sky, nodraw;
    uint32_t contents;
    double scale;
};

struct Tri {
    V3 c[3], lo, hi;
    uint32_t contents;
    bool sky;
    Plane plane;
    std::vector<Plane> bevels;
};

struct Hit {                   // (fraction, sky, normal, index, inside, leave)
    double fraction;
    bool sky;
    const V3 *normal;
    int index;
    bool inside;
    double leave;
};

inline int64_t cellkey(int64_t x, int64_t y) { return (x << 32) ^ (y & 0xffffffff); }

// "Already looked at in this trace", by generation stamps instead of a set per trace.
struct Marks {
    mutable std::vector<uint32_t> mark;
    mutable uint32_t generation = 0;
    void begin(size_t n) const {
        if (mark.size() < n) mark.resize(n, 0);
        if (++generation == 0) { std::fill(mark.begin(), mark.end(), 0u); generation = 1; }
    }
    bool first(int i) const {
        if (mark[(size_t)i] == generation) return false;
        mark[(size_t)i] = generation;
        return true;
    }
};

struct World {
    std::vector<Piece> pieces;
    int world_brushes = 0;
    std::vector<Tri> tris;
    std::unordered_map<int64_t, std::vector<int>> grid, tri_grid;
    std::vector<uint32_t> primitives;          // kind << 16 | index, per world brush then triangle
    bool has_cell_grid = false;
    double cg_size = 0;
    int64_t cg_x0 = 0, cg_y0 = 0, cg_columns = 0, cg_rows = 0;
    std::vector<std::vector<std::pair<uint32_t, std::vector<uint32_t>>>> cell_sets;
    Marks piece_marks, tri_marks;

    template <class F> void cells(const double *lo, const double *hi, F f) const {
        int64_t x0 = (int64_t)std::floor(lo[0] / CELL), x1 = (int64_t)std::floor(hi[0] / CELL);
        int64_t y0 = (int64_t)std::floor(lo[1] / CELL), y1 = (int64_t)std::floor(hi[1] / CELL);
        for (int64_t x = x0; x <= x1; ++x)
            for (int64_t y = y0; y <= y1; ++y) f(cellkey(x, y));
    }
};

double box_reach(const V3 &n, const double *mins, const double *maxs) {
    return n[0] * (n[0] > 0 ? mins[0] : maxs[0]) + n[1] * (n[1] > 0 ? mins[1] : maxs[1]) + n[2] * (n[2] > 0 ? mins[2] : maxs[2]);
}

double reach(const V3 &n, const double *mins, const double *maxs) {
    if (!mins[0] && !mins[1] && !mins[2] && !maxs[0] && !maxs[1] && !maxs[2]) return 0.0;
    double radius = std::max(maxs[0] - mins[0], maxs[1] - mins[1]) / 2;
    double half = (maxs[2] - mins[2]) / 2;
    double s = n[0] * (mins[0] + maxs[0]) / 2 + n[1] * (mins[1] + maxs[1]) / 2 + n[2] * (mins[2] + maxs[2]) / 2;
    return s - radius - std::fabs(n[2]) * (half - radius);
}

// prop_contact: (fraction, side) with side -1 for "starts inside"; false for no contact.
bool prop_contact(const std::vector<Plane> &planes, const double *p0, const double *p1, const double *mins,
                  const double *maxs, double stop, double &fraction, int &side_out) {
    bool inside = true, apart = false, have_gap = false;
    double enter = 0.0, leave = 1.0, back = 0.0, gap = 0.0, closing = 0.0;
    int lead = -1, nearest = -1;
    for (size_t side = 0; side < planes.size(); ++side) {
        const V3 &n = planes[side].n;
        double d = planes[side].d - box_reach(n, mins, maxs);
        double a = dot3(n.x, p0) - d;
        double b = dot3(n.x, p1) - d;
        if (!have_gap || b > gap) { have_gap = true; gap = b; nearest = (int)side; closing = a - b; }
        if (a > 0) {
            inside = false;
            if (b > 0) {
                if (std::min(a, b) >= stop) return false;
                apart = true;
            } else if (lead < 0 || a / (a - b) > enter) {
                enter = a / (a - b); lead = (int)side; back = stop / (a - b);
            }
        } else if (b > 0) {
            leave = std::min(leave, a / (a - b));
        }
    }
    if (!have_gap) return false;
    if (inside) { fraction = 0.0; side_out = -1; return true; }
    if (!apart && enter < leave) { fraction = std::max(enter - back, 0.0); side_out = lead; return true; }
    double unit = stop / DIST_EPSILON;
    if (!(0.0 <= gap && gap < stop) || closing <= PROP_CLOSING * unit || (closing <= stop / 10 && gap >= stop * 9 / 10))
        return false;
    fraction = std::max(1.0 - (stop - gap) / closing, 0.0);
    side_out = nearest;
    return true;
}

// ---- triangles (tf1_capsule.py) -------------------------------------------------------

V3 closest_on_triangle(const V3 &p, const V3 &a, const V3 &b, const V3 &c) {
    V3 ab = sub(b, a), ac = sub(c, a), ap = sub(p, a);
    V3 n = cross(ab, ac);
    if (dot(n, n) <= 1e-12) {
        bool have = false;
        double best = 0;
        V3 bestq{};
        const V3 *ss[3] = {&a, &b, &c}, *ee[3] = {&b, &c, &a};
        for (int i = 0; i < 3; ++i) {
            const V3 &s = *ss[i], &e = *ee[i];
            V3 d = sub(e, s);
            double length = dot(d, d);
            double t = length > 1e-12 ? std::min(std::max(dot(sub(p, s), d) / length, 0.0), 1.0) : 0.0;
            V3 q{{s[0] + t * d[0], s[1] + t * d[1], s[2] + t * d[2]}};
            V3 g = sub(p, q);
            if (!have || dot(g, g) < best) { have = true; best = dot(g, g); bestq = q; }
        }
        return bestq;
    }
    double d1 = dot(ab, ap), d2 = dot(ac, ap);
    if (d1 <= 0 && d2 <= 0) return a;
    V3 bp = sub(p, b);
    double d3 = dot(ab, bp), d4 = dot(ac, bp);
    if (d3 >= 0 && d4 <= d3) return b;
    double vc = d1 * d4 - d3 * d2;
    if (vc <= 0 && d1 >= 0 && d3 <= 0) {
        double v = d1 / (d1 - d3);
        return {{a[0] + v * ab[0], a[1] + v * ab[1], a[2] + v * ab[2]}};
    }
    V3 cp = sub(p, c);
    double d5 = dot(ab, cp), d6 = dot(ac, cp);
    if (d6 >= 0 && d5 <= d6) return c;
    double vb = d5 * d2 - d1 * d6;
    if (vb <= 0 && d2 >= 0 && d6 <= 0) {
        double w = d2 / (d2 - d6);
        return {{a[0] + w * ac[0], a[1] + w * ac[1], a[2] + w * ac[2]}};
    }
    double va = d3 * d6 - d5 * d4;
    if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) {
        double w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        return {{b[0] + w * (c[0] - b[0]), b[1] + w * (c[1] - b[1]), b[2] + w * (c[2] - b[2])}};
    }
    double denom = 1.0 / (va + vb + vc);
    double v = vb * denom, w = vc * denom;
    return {{a[0] + ab[0] * v + ac[0] * w, a[1] + ab[1] * v + ac[1] * w, a[2] + ab[2] * v + ac[2] * w}};
}

bool segment_hits_triangle(const V3 &p, const V3 &q, const V3 *tri, double &t_out) {
    const V3 &a = tri[0], &b = tri[1], &c = tri[2];
    V3 ab = sub(b, a), ac = sub(c, a), d = sub(q, p);
    V3 h = cross(d, ac);
    double det = dot(ab, h);
    if (std::fabs(det) < 1e-12) return false;
    double inv = 1.0 / det;
    V3 s = sub(p, a);
    double u = dot(s, h) * inv;
    if (u < 0.0 || u > 1.0) return false;
    V3 qv = cross(s, ab);
    double v = dot(d, qv) * inv;
    if (v < 0.0 || u + v > 1.0) return false;
    double t = dot(ac, qv) * inv;
    if (!(0.0 <= t && t <= 1.0)) return false;
    t_out = t;
    return true;
}

// CPython 3.10's vector_norm (Modules/mathmodule.c), behind math.hypot and math.dist, for
// finite values given as absolute values with their maximum: libm's hypot can differ from
// it in the last bit.
double vector_norm(int n, const double *vec, double max) {
    if (max == 0.0 || n <= 1) return max;
    const double T27 = 134217729.0;
    double csum = 1.0, frac1 = 0.0, frac2 = 0.0, frac3 = 0.0, x, t, hi, lo, h, oldcsum;
    int max_e;
    std::frexp(max, &max_e);
    if (max_e < -1023) {        // subnormal: CPython rescales; not met by map coordinates
        double s2 = 0.0;
        for (int i = 0; i < n; ++i) s2 += vec[i] * vec[i];
        return std::sqrt(s2);
    }
    double scale = std::ldexp(1.0, -max_e);
    for (int i = 0; i < n; ++i) {
        x = vec[i] * scale;
        t = x * T27;
        hi = t - (t - x);
        lo = x - hi;
        x = hi * hi;
        oldcsum = csum; csum += x; frac1 += (oldcsum - csum) + x;
        x = 2.0 * hi * lo;
        oldcsum = csum; csum += x; frac2 += (oldcsum - csum) + x;
        frac3 += lo * lo;
    }
    h = std::sqrt(csum - 1.0 + (frac1 + frac2 + frac3));
    x = h;
    t = x * T27;
    hi = t - (t - x);
    lo = x - hi;
    x = -hi * hi;
    oldcsum = csum; csum += x; frac1 += (oldcsum - csum) + x;
    x = -2.0 * hi * lo;
    oldcsum = csum; csum += x; frac2 += (oldcsum - csum) + x;
    x = -lo * lo;
    oldcsum = csum; csum += x; frac3 += (oldcsum - csum) + x;
    x = csum - 1.0 + (frac1 + frac2 + frac3);
    return (h + x / (2.0 * h)) / scale;
}

double py_hypot(double x, double y) {
    double v[2] = {std::fabs(x), std::fabs(y)};
    return vector_norm(2, v, std::max(v[0], v[1]));
}

// math.dist for two 3D points.
double py_dist(const double *p, const double *q) {
    double v[3] = {std::fabs(p[0] - q[0]), std::fabs(p[1] - q[1]), std::fabs(p[2] - q[2])};
    double m = 0.0;
    for (double x : v) m = std::max(m, x);
    return vector_norm(3, v, m);
}

struct Clip {
    double enter[2], leave[2];
    bool start_out = false;
    explicit Clip(double best) { enter[0] = 0.0; enter[1] = -1.0; leave[0] = best + 1.1920929e-07; leave[1] = 1.0; }
    bool plane(double inside, double motion) {
        if (motion >= -SOLID_EPSILON) {
            if (inside <= SOLID_EPSILON) return false;
            if (motion * leave[0] > inside * leave[1]) { leave[0] = inside; leave[1] = motion; }
        } else if (inside <= -SOLID_EPSILON) {
            start_out = true;
            double num = inside + SOLID_DIST;
            if (motion * enter[0] < num * enter[1]) { enter[0] = num; enter[1] = motion; }
        }
        return true;
    }
    bool open() const { return leave[1] * enter[0] > enter[1] * leave[0]; }
};

bool xy_near(const V3 &c, const V3 *tri, double r) {
    V3 e0 = sub(tri[1], tri[0]), e1 = sub(tri[2], tri[1]), e2 = sub(tri[0], tri[2]);
    double area = e2[0] * e1[1] - e1[0] * e2[1] + e0[1] * e1[0] - e0[0] * e1[1] + e0[0] * e2[1] - e0[1] * e2[0];
    double sign = area >= 0.0 ? 1.0 : -1.0;
    double r2 = r * r;
    bool inside = true;
    for (int i = 0; i < 3; ++i) {
        const V3 &a = tri[i], &b = tri[(i + 1) % 3];
        double rx = c[0] - a[0], ry = c[1] - a[1];
        double ex = b[0] - a[0], ey = b[1] - a[1];
        double side = (ry * ex - rx * ey) * sign;
        if (side <= 0.0) continue;
        inside = false;
        double along = rx * ex + ry * ey;
        if (along > 0.0) {
            double length2 = ex * ex + ey * ey;
            if (along >= length2) {
                if ((rx - ex) * (rx - ex) + (ry - ey) * (ry - ey) < r2) return true;
            } else if (side * side < length2 * r2) {
                return true;
            }
        } else if (rx * rx + ry * ry < r2) {
            return true;
        }
    }
    return inside;
}

// _xy_interval: returns 0 none, 1 (enter None: start within r), 2 (enter, leave, out)
int xy_interval(const V3 &c, const V3 &d, const V3 *tri, double r, double &enter, double &leave) {
    V3 flat[3];
    for (int i = 0; i < 3; ++i) flat[i] = {{tri[i][0], tri[i][1], 0.0}};
    auto dist2 = [&](double t) {
        V3 p{{c[0] + d[0] * t, c[1] + d[1] * t, 0.0}};
        V3 q = closest_on_triangle(p, flat[0], flat[1], flat[2]);
        return (p[0] - q[0]) * (p[0] - q[0]) + (p[1] - q[1]) * (p[1] - q[1]);
    };
    auto crossing = [&](double radius, bool first, double &out) {
        double r2 = radius * radius;
        double dd = d[0] * d[0] + d[1] * d[1];
        double found[3 * 4];
        int nfound = 0;
        for (int i = 0; i < 3; ++i) {
            const V3 &a = tri[i], &b = tri[(i + 1) % 3];
            double ex = b[0] - a[0], ey = b[1] - a[1];
            double length = py_hypot(ex, ey);
            double rx = c[0] - a[0], ry = c[1] - a[1];
            double bq = rx * d[0] + ry * d[1];
            double disc = bq * bq - dd * (rx * rx + ry * ry - r2);
            if (disc >= 0.0) {
                double root = std::sqrt(disc);
                found[nfound++] = (-bq - root) / dd;
                found[nfound++] = (-bq + root) / dd;
            }
            if (length < 1e-9) continue;
            double nx = ey / length, ny = -ex / length;
            for (double s : {1.0, -1.0}) {
                double h0 = s * (rx * nx + ry * ny);
                double v = s * (d[0] * nx + d[1] * ny);
                if (std::fabs(v) < 1e-12) continue;
                double t = (radius - h0) / v;
                double px = rx + d[0] * t, py = ry + d[1] * t;
                double along = (px * ex + py * ey) / (length * length);
                if (0.0 <= along && along <= 1.0) found[nfound++] = t;
            }
        }
        bool have = false;
        double best = 0;
        for (int k = 0; k < nfound; ++k) {
            double t = found[k];
            if (std::fabs(std::sqrt(dist2(t)) - radius) < 1e-3) {
                if (!have || (first ? t < best : t > best)) { best = t; have = true; }
            }
        }
        if (have) out = best;
        return have;
    };
    double start = std::sqrt(dist2(0.0));
    if (!crossing(r, false, leave)) return 0;
    if (start <= r) return 1;
    if (!crossing(r + SOLID_DIST, true, enter) && !crossing(r, true, enter)) return 0;
    return 2;
}

// solid_sweep: true with (fraction, inside, leave), false for None.
bool solid_sweep(const V3 &c, const V3 &d, double r, double ez, const Tri &t, double &fraction, bool &inside, double &leave_out) {
    const V3 &normal = t.plane.n;
    double dist = t.plane.d;
    Clip clip(1.0);
    double cap = ez - r;
    double expand = r + std::fabs(normal[2]) * cap;
    double height = dot(normal, c) - dist;
    double motion = dot(normal, d);
    bool ok;
    if (motion < -SOLID_EPSILON)
        ok = clip.plane(height + expand, -motion) && clip.plane(expand - height, motion);
    else if (motion > SOLID_EPSILON)
        ok = clip.plane(expand - height, motion) && clip.plane(expand + height, -motion);
    else
        ok = std::fabs(height) - SOLID_EPSILON < expand;
    if (!ok || !clip.open()) return false;
    if (d[0] == 0.0 && d[1] == 0.0) {
        if (!xy_near(c, t.c, r)) return false;
    } else {
        double enter = 0, leave = 0;
        int span = xy_interval(c, d, t.c, r, enter, leave);
        if (!span) return false;
        if (leave * clip.leave[1] < clip.leave[0]) { clip.leave[0] = leave; clip.leave[1] = 1.0; }
        if (span == 2) {
            clip.start_out = true;
            if (enter > clip.enter[0] / clip.enter[1]) { clip.enter[0] = -enter; clip.enter[1] = -1.0; }
        }
        if (!clip.open()) return false;
    }
    for (int i = 0; i < 3; ++i) {
        const V3 &a = t.c[i];
        V3 m = cross(normal, sub(t.c[(i + 1) % 3], a));
        double length = std::sqrt(dot(m, m)) + 1.17549435e-38;
        m = {{m[0] / length, m[1] / length, m[2] / length}};
        if (!clip.plane(py_hypot(m[0], m[1]) * r + std::fabs(m[2]) * ez - dot(m, sub(c, a)), dot(m, d))) return false;
    }
    double top = std::max(std::max(t.c[0][2], t.c[1][2]), t.c[2][2]) + ez;
    double bottom = std::min(std::min(t.c[0][2], t.c[1][2]), t.c[2][2]) - ez;
    if (!clip.plane(top - c[2], d[2]) || !clip.plane(c[2] - bottom, -d[2]) || !clip.open()) return false;
    for (const Plane &b : t.bevels)
        if (!clip.plane(r + std::fabs(b.n[2]) * cap - (dot(b.n, c) - b.d), dot(b.n, d))) return false;
    if (!clip.open()) return false;
    if (clip.start_out) {
        fraction = clip.enter[0] / clip.enter[1]; inside = false; leave_out = clip.leave[0] / clip.leave[1];
    } else {
        fraction = 0.0; inside = true; leave_out = clip.leave[0] / clip.leave[1];
    }
    return true;
}

struct TriHit { double fraction; bool inside, sky; double leave; int index; };

void triangle_hits(const World &w, const double *p0, const double *p1, const double *mins, const double *maxs,
                   uint32_t mask, const double *lo, const double *hi, std::vector<TriHit> &out) {
    bool point = !mins[0] && !mins[1] && !mins[2] && !maxs[0] && !maxs[1] && !maxs[2];
    double radius = std::max(std::max(maxs[0], maxs[1]), std::max(-mins[0], -mins[1]));
    w.tri_marks.begin(w.tris.size());
    w.cells(lo, hi, [&](int64_t key) {
        auto it = w.tri_grid.find(key);
        if (it == w.tri_grid.end()) return;
        for (int index : it->second) {
            if (!w.tri_marks.first(index)) continue;
            const Tri &t = w.tris[index];
            if (!(t.contents & mask)) continue;
            bool outside = false;
            for (int k = 0; k < 3; ++k)
                if (t.hi[k] < lo[k] - radius || t.lo[k] > hi[k] + radius) { outside = true; break; }
            if (outside) continue;
            if (point) {
                double along = -(t.plane.n[0] * (p1[0] - p0[0]) + t.plane.n[1] * (p1[1] - p0[1]) + t.plane.n[2] * (p1[2] - p0[2]));
                if (along <= 0.0) continue;
                double tt;
                V3 a{{p0[0], p0[1], p0[2]}}, b{{p1[0], p1[1], p1[2]}};
                if (segment_hits_triangle(a, b, t.c, tt))
                    out.push_back({tt, false, t.sky, 1.0, index});   // the crossing, no step back
                continue;
            }
            V3 centre{{p0[0] + (mins[0] + maxs[0]) / 2, p0[1] + (mins[1] + maxs[1]) / 2, p0[2] + (mins[2] + maxs[2]) / 2}};
            V3 delta{{p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]}};
            double fraction, leave;
            bool inside;
            if (solid_sweep(centre, delta, (maxs[0] - mins[0]) / 2, (maxs[2] - mins[2]) / 2, t, fraction, inside, leave))
                out.push_back({inside ? (leave >= 1.0 ? 0.0 : 1.0) : fraction, inside, t.sky, leave, index});
        }
    });
}

// _engine_order: rank of each BSP primitive (kind << 16 | index) along the way.
void engine_order(const World &w, const double *p0, const double *p1, double half, std::unordered_map<uint32_t, int> &order) {
    if (!w.has_cell_grid) return;
    double size = w.cg_size;
    int64_t first[2] = {w.cg_x0, w.cg_y0}, count[2] = {w.cg_columns, w.cg_rows};
    bool moving = p0[0] != p1[0] || p0[1] != p1[1];
    std::vector<int64_t> spans[2];
    for (int axis = 0; axis < 2; ++axis) {
        int64_t lo = (int64_t)std::floor((std::min(p0[axis], p1[axis]) - half - DIST_EPSILON) / size) - first[axis];
        int64_t hi = (int64_t)std::floor((std::max(p0[axis], p1[axis]) + half + DIST_EPSILON) / size) - first[axis];
        for (int64_t v = std::max<int64_t>(lo, 0); v <= std::min(hi, count[axis] - 1); ++v) spans[axis].push_back(v);
        if (moving && p0[axis] >= p1[axis]) std::reverse(spans[axis].begin(), spans[axis].end());
    }
    double dx = p1[0] - p0[0], dy = p1[1] - p0[1];
    std::vector<std::pair<int64_t, int64_t>> path;
    for (int64_t y : spans[1])
        for (int64_t x : spans[0]) path.push_back({x, y});
    if (moving && path.size() != 4 && std::min(spans[0].size(), spans[1].size()) > 1 && half < size * std::sqrt(0.5)) {
        int major = std::fabs(dx) > std::fabs(dy) ? 0 : 1;
        double along = major == 0 ? dx : dy, across = major == 0 ? dy : dx;
        double start[2] = {p0[0] / size - (double)w.cg_x0, p0[1] / size - (double)w.cg_y0};
        double spread = (0.5 * std::fabs(across) + py_hypot(dx, dy) * (half + 0.046875) / size) / std::fabs(along);
        path.clear();
        for (int64_t u : spans[major]) {
            double middle = ((double)u + 0.5 - start[major]) * across / along + start[1 - major];
            double lo = std::floor(middle - spread), hi = std::floor(middle + spread);
            for (int64_t v : spans[1 - major])
                if (lo <= (double)v && (double)v <= hi) path.push_back(major == 0 ? std::make_pair(u, v) : std::make_pair(v, u));
        }
    }
    std::unordered_set<uint32_t> seen;
    auto visit = [&](int64_t cell) {
        const auto &sets = w.cell_sets[(size_t)cell];
        std::vector<size_t> take;
        for (size_t k = 0; k < sets.size(); ++k)
            if (!sets[k].first || !seen.count(sets[k].first)) take.push_back(k);
        for (size_t k : take) seen.insert(sets[k].first);
        for (size_t k : take)
            for (uint32_t word : sets[k].second) {
                uint32_t key = ((word >> 24) << 16) | ((word >> 8) & 0xffff);
                if (!order.count(key)) order.emplace(key, (int)order.size());
            }
    };
    for (auto &c : path) visit(c.second * w.cg_columns + c.first);
    visit(w.cg_columns * w.cg_rows);
}

void in_order(const World &w, std::vector<Hit> &hits, const double *p0, const double *p1, double half,
              bool line, double &best_out, bool &all_solid_out, int &surface_out) {
    std::unordered_map<uint32_t, int> order;
    engine_order(w, p0, p1, half, order);
    int none = (int)order.size();
    auto rank = [&](const Hit &h) {
        if (h.index < (int)w.primitives.size()) {
            auto it = order.find(w.primitives[h.index]);
            return std::make_pair(it == order.end() ? none : it->second, h.index);
        }
        return std::make_pair(none, h.index);
    };
    std::vector<size_t> idx(hits.size());
    for (size_t k = 0; k < idx.size(); ++k) idx[k] = k;
    std::stable_sort(idx.begin(), idx.end(), [&](size_t a, size_t b) { return rank(hits[a]) < rank(hits[b]); });
    double best = 1.0, left = 0.0;
    bool all_solid = false;
    int surface = -1;
    for (size_t k : idx) {
        const Hit &h = hits[k];
        bool brush = h.index < w.world_brushes;
        if (!h.inside) {
            // A line's triangle hit counts only at or past the furthest exit (0x2b4b10).
            if (h.fraction < best && (brush ? h.fraction > left : !line || h.fraction >= left)) {
                best = h.fraction;
                if (h.fraction > left) surface = (int)k;
            }
            continue;
        }
        double leave = std::min(h.leave, best);
        if (!brush) best = 0.0;
        if (leave >= 1.0) {
            all_solid = true; best = 0.0; left = 1.0;
        } else if (!all_solid && leave > left) {
            left = leave;
            if (left > best) best = 1.0;
        }
    }
    best_out = best; all_solid_out = all_solid; surface_out = surface;
}

}  // namespace

// ---- C interface -------------------------------------------------------------------------

struct TraceOut {
    double fraction;
    double end[3];
    double normal[3];
    int32_t has_normal, start_solid, all_solid, hit_sky, prop;
};

API double tc_hypot(double x, double y) { return py_hypot(x, y); }   // for the parity test
API double tc_dist(const double *p, const double *q) { return py_dist(p, q); }

// port_tf2_to_apex.brush_faces: the faces of the convex solid n.p <= d (PLANES: n, d per
// plane), each plane's square cut by the others, in Python's arithmetic order. Writes per
// plane its corner count (0: no face) to COUNTS and the corners, 3 doubles each, to
// POINTS (room for n * (n + 4) corners). Returns the number of corners written.
API int tc_brush_faces(const double *planes, int n, const double *lo, const double *hi, int *counts, double *points) {
    double center[3], reach = py_dist(lo, hi) + 16;
    for (int k = 0; k < 3; ++k) center[k] = (lo[k] + hi[k]) / 2;
    int written = 0;
    std::vector<std::array<double, 3>> poly, out;
    for (int k = 0; k < n; ++k) {
        const double *nk = planes + 4 * k, d = planes[4 * k + 3];
        counts[k] = 0;
        int axis = 0;
        for (int i = 1; i < 3; ++i) if (std::fabs(nk[i]) > std::fabs(nk[axis])) axis = i;
        double up[3] = {0., 0., 0.};
        up[(axis + 1) % 3] = 1.;
        double u[3] = {nk[1] * up[2] - nk[2] * up[1], nk[2] * up[0] - nk[0] * up[2], nk[0] * up[1] - nk[1] * up[0]};
        double size = std::sqrt(0.0 + u[0] * u[0] + u[1] * u[1] + u[2] * u[2]);
        for (double &x : u) x = x / size * reach;
        double v[3] = {nk[1] * u[2] - nk[2] * u[1], nk[2] * u[0] - nk[0] * u[2], nk[0] * u[1] - nk[1] * u[0]};
        double off = d - (0.0 + nk[0] * center[0] + nk[1] * center[1] + nk[2] * center[2]);
        double base[3];
        for (int i = 0; i < 3; ++i) base[i] = center[i] + nk[i] * off;
        poly.clear();
        const double st[4][2] = {{-1, -1}, {1, -1}, {1, 1}, {-1, 1}};
        for (auto &c : st) poly.push_back({base[0] + c[0] * u[0] + c[1] * v[0], base[1] + c[0] * u[1] + c[1] * v[1],
                                           base[2] + c[0] * u[2] + c[1] * v[2]});
        for (int j = 0; j < n; ++j) {
            if (j == k) continue;
            const double *m = planes + 4 * j, e = planes[4 * j + 3];
            if (0.0 + nk[0] * m[0] + nk[1] * m[1] + nk[2] * m[2] > .999999 && std::fabs(d - e) < .02) {
                if (j < k) { poly.clear(); break; }
                continue;
            }
            std::vector<double> sides(poly.size());
            double most = 0;
            for (size_t i = 0; i < poly.size(); ++i) {
                sides[i] = (0.0 + m[0] * poly[i][0] + m[1] * poly[i][1] + m[2] * poly[i][2]) - e;
                most = i ? std::max(most, sides[i]) : sides[i];
            }
            if (most <= .01) continue;
            out.clear();
            for (size_t i = 0; i < poly.size(); ++i) {
                double a = sides[i], b = sides[(i + 1) % poly.size()];
                const auto &q = poly[i], &r = poly[(i + 1) % poly.size()];
                if (a <= .01) out.push_back(q);
                if ((a <= .01) != (b <= .01) && std::fabs(a - b) > 1e-12) {
                    double f = std::min(1., std::max(0., a / (a - b)));
                    out.push_back({q[0] + f * (r[0] - q[0]), q[1] + f * (r[1] - q[1]), q[2] + f * (r[2] - q[2])});
                }
            }
            poly.swap(out);
            if (poly.size() < 3) break;
        }
        int kept = 0;
        for (size_t i = 0; i < poly.size(); ++i) {
            const auto &prev = poly[(i + poly.size() - 1) % poly.size()];
            if (py_dist(poly[i].data(), prev.data()) > .001) {
                for (int c = 0; c < 3; ++c) points[3 * (written + kept) + c] = poly[i][c];
                ++kept;
            }
        }
        if (kept >= 3) { counts[k] = kept; written += kept; }
    }
    return written;
}
API void *tc_create() { return new World(); }
API void tc_destroy(void *h) { delete (World *)h; }

// A world brush or prop piece. PLANES: 4 doubles each. Prop pieces (after all world brushes)
// pass nodraw NULL. KIND/INDEX: the BSP primitive (world brushes only, else -1).
API void tc_add_piece(void *h, const double *lo, const double *hi, int nplanes, const double *planes,
                      const uint8_t *sky, const uint8_t *nodraw, uint32_t contents, double scale, int kind, int index) {
    World &w = *(World *)h;
    Piece p;
    for (int k = 0; k < 3; ++k) { p.lo[k] = lo[k]; p.hi[k] = hi[k]; }
    for (int i = 0; i < nplanes; ++i) p.planes.push_back({{{planes[4 * i], planes[4 * i + 1], planes[4 * i + 2]}}, planes[4 * i + 3]});
    p.sky.assign(sky, sky + nplanes);
    if (nodraw) p.nodraw.assign(nodraw, nodraw + nplanes); else p.nodraw.assign(nplanes, 0);
    p.contents = contents;
    p.scale = scale;
    int i = (int)w.pieces.size();
    w.pieces.push_back(std::move(p));
    if (kind >= 0) w.primitives.push_back(((uint32_t)kind << 16) | (uint32_t)index);
    w.cells(lo, hi, [&](int64_t key) { w.grid[key].push_back(i); });
}

API void tc_set_world_brushes(void *h, int n) { ((World *)h)->world_brushes = n; }

// One collision triangle: 9 corner doubles, its front plane (4), bevel planes (4 each).
API void tc_add_triangle(void *h, const double *corners, const double *plane, int nbevels, const double *bevels,
                         uint32_t contents, int sky, int kind, int index) {
    World &w = *(World *)h;
    Tri t;
    for (int i = 0; i < 3; ++i)
        for (int k = 0; k < 3; ++k) t.c[i][k] = corners[3 * i + k];
    for (int k = 0; k < 3; ++k) {
        t.lo[k] = std::min(std::min(t.c[0][k], t.c[1][k]), t.c[2][k]);
        t.hi[k] = std::max(std::max(t.c[0][k], t.c[1][k]), t.c[2][k]);
    }
    t.plane = {{{plane[0], plane[1], plane[2]}}, plane[3]};
    for (int i = 0; i < nbevels; ++i) t.bevels.push_back({{{bevels[4 * i], bevels[4 * i + 1], bevels[4 * i + 2]}}, bevels[4 * i + 3]});
    t.contents = contents;
    t.sky = sky != 0;
    int i = (int)w.tris.size();
    w.tris.push_back(std::move(t));
    w.primitives.push_back(((uint32_t)kind << 16) | (uint32_t)index);
    w.cells(w.tris[i].lo.x, w.tris[i].hi.x, [&](int64_t key) { w.tri_grid[key].push_back(i); });
}

// The BSP's cell grid: SIZE, first x/y, columns, rows; then per cell (columns * rows + 1)
// its sets: COUNTS[cell] sets, each (id, word count, words...) in SETS.
API void tc_set_cell_grid(void *h, double size, int64_t x0, int64_t y0, int64_t columns, int64_t rows,
                          const uint32_t *counts, const uint32_t *sets) {
    World &w = *(World *)h;
    w.has_cell_grid = true;
    w.cg_size = size; w.cg_x0 = x0; w.cg_y0 = y0; w.cg_columns = columns; w.cg_rows = rows;
    size_t n = (size_t)(columns * rows + 1), p = 0;
    w.cell_sets.assign(n, {});
    for (size_t c = 0; c < n; ++c)
        for (uint32_t s = 0; s < counts[c]; ++s) {
            uint32_t id = sets[p++], words = sets[p++];
            std::vector<uint32_t> list(sets + p, sets + p + words);
            p += words;
            w.cell_sets[c].push_back({id, std::move(list)});
        }
}

// Collision.trace. FLAGS: 1 triangles, 2 brushes, 4 props.
API void tc_trace(void *h, const double *p0, const double *p1, const double *mins, const double *maxs, uint32_t mask,
                  int flags, TraceOut *out) {
    const World &w = *(const World *)h;
    bool triangles = flags & 1, brushes = flags & 2, props = flags & 4;
    double lo[3], hi[3];
    for (int k = 0; k < 3; ++k) {
        lo[k] = std::min(p0[k], p1[k]) + mins[k] - 1.0;
        hi[k] = std::max(p0[k], p1[k]) + maxs[k] + 1.0;
    }
    double fraction = 1.0;
    bool start_solid = false, all_solid = false, hit_sky = false, prop = false;
    const V3 *normal = nullptr;
    w.piece_marks.begin(w.pieces.size());
    std::vector<Hit> hits;
    std::vector<int> pieces;
    bool started = false;
    bool line = mins[0] == maxs[0] && mins[1] == maxs[1] && mins[2] == maxs[2];
    w.cells(lo, hi, [&](int64_t key) {
        auto it = w.grid.find(key);
        if (it == w.grid.end()) return;
        for (int index : it->second) {
            if (!(w.pieces[index].contents & mask)) continue;
            if (!(index >= w.world_brushes ? props : brushes)) continue;
            if (!w.piece_marks.first(index)) continue;
            const Piece &pc = w.pieces[index];
            bool outside = false;
            for (int k = 0; k < 3; ++k)
                if (pc.hi[k] < lo[k] || pc.lo[k] > hi[k]) { outside = true; break; }
            if (outside) continue;
            if (index >= w.world_brushes) { pieces.push_back(index); continue; }
            double enter = -1.0, leave = 1.0;
            int lead = -1;
            bool start_out = false, end_out = false, broke = false;
            for (size_t side = 0; side < pc.planes.size(); ++side) {
                const V3 &n = pc.planes[side].n;
                double d = pc.planes[side].d - reach(n, mins, maxs);
                double a = dot3(n.x, p0) - d;
                double b = dot3(n.x, p1) - d;
                start_out |= a > 0;
                end_out |= b > 0;
                if (a > 0 && (b >= DIST_EPSILON || b >= a)) { broke = true; break; }
                if (a <= 0 && b <= 0) continue;
                if (a > b) {
                    double f = (a - DIST_EPSILON) / (a - b);
                    if (f > enter) { enter = f; lead = (int)side; }
                } else {
                    leave = std::min(leave, a / (a - b));
                }
            }
            if (broke) continue;
            if (!start_out) {
                started = true;
                hits.push_back({0.0, false, nullptr, index, true, end_out ? leave : 1.0});
                continue;
            }
            if (line && lead >= 0 && pc.nodraw[lead] && (mask & pc.contents) == 1) continue;
            if (enter < leave + GRAZE && enter > -1.0 && enter < 1.0)
                hits.push_back({std::max(enter, 0.0), lead >= 0 && pc.sky[lead] != 0, lead >= 0 ? &pc.planes[lead].n : nullptr,
                                index, false, 1.0});
        }
    });
    if (triangles) {
        std::vector<TriHit> th;
        triangle_hits(w, p0, p1, mins, maxs, mask, lo, hi, th);
        for (const TriHit &t : th) {
            started |= t.inside;
            hits.push_back({t.fraction, t.sky, nullptr, w.world_brushes + t.index, t.inside, t.leave});
        }
    }
    if (started) {
        start_solid = true;
        int surface;
        in_order(w, hits, p0, p1, maxs[0], line, fraction, all_solid, surface);
        if (surface >= 0) { hit_sky = hits[surface].sky; normal = hits[surface].normal; }
    } else {
        for (const Hit &h : hits)
            if (h.fraction < fraction) { fraction = h.fraction; hit_sky = h.sky; normal = h.normal; }
    }
    // engine.dll TraceRay (0x2543d0) returns after the world when it started in solid.
    if (start_solid) pieces.clear();
    std::sort(pieces.begin(), pieces.end());
    for (int index : pieces) {
        double reached = fraction;
        const Piece &pc = w.pieces[index];
        double end[3] = {p0[0] + (p1[0] - p0[0]) * reached, p0[1] + (p1[1] - p0[1]) * reached, p0[2] + (p1[2] - p0[2]) * reached};
        double f;
        int side;
        if (!prop_contact(pc.planes, p0, end, mins, maxs, DIST_EPSILON * pc.scale, f, side)) continue;
        if (side < 0) {
            start_solid = all_solid = true;
            fraction = 0.0;
        } else if (f * reached < reached) {
            fraction = f * reached;
            hit_sky = pc.sky[side] != 0;
            normal = &pc.planes[side].n;
            prop = true;
        }
    }
    out->fraction = fraction;
    for (int k = 0; k < 3; ++k) out->end[k] = p0[k] + (p1[k] - p0[k]) * fraction;
    out->has_normal = normal != nullptr;
    for (int k = 0; k < 3; ++k) out->normal[k] = normal ? (*normal)[k] : 0.0;
    out->start_solid = start_solid; out->all_solid = all_solid; out->hit_sky = hit_sky; out->prop = prop;
}

namespace {
double clip(const std::vector<Plane> &planes, const double *p0, const double *p1, const double *mins, const double *maxs, bool rounded) {
    double enter = -1.0, leave = 1.0;
    for (const Plane &pl : planes) {
        double d = pl.d - (rounded ? reach(pl.n, mins, maxs) : box_reach(pl.n, mins, maxs));
        double a = dot3(pl.n.x, p0) - d;
        double b = dot3(pl.n.x, p1) - d;
        if (a > -0.01 && b > -0.01) return 1.0;
        if (a <= -0.01 && b <= -0.01) continue;
        double t = a / (a - b);
        if (a > b) enter = std::max(enter, t); else leave = std::min(leave, t);
        if (enter >= leave) return 1.0;
    }
    if (enter < 0.0) return 0.0;
    return enter;
}
}  // namespace

// Collision.sweep. FLAGS: 1 triangles, 4 props; TRIANGLE_VISIBILITY is assumed on.
API double tc_sweep(void *h, const double *p0, const double *p1, const double *mins, const double *maxs, uint32_t mask, int flags) {
    const World &w = *(const World *)h;
    bool triangles = flags & 1, props = flags & 4;
    double lo[3], hi[3];
    for (int k = 0; k < 3; ++k) {
        lo[k] = std::min(p0[k], p1[k]) + mins[k];
        hi[k] = std::max(p0[k], p1[k]) + maxs[k];
    }
    w.piece_marks.begin(w.pieces.size());
    double best = 1.0;
    w.cells(lo, hi, [&](int64_t key) {
        auto it = w.grid.find(key);
        if (it == w.grid.end()) return;
        for (int index : it->second) {
            if ((!props && index >= w.world_brushes) || !(w.pieces[index].contents & mask)) continue;
            if (!w.piece_marks.first(index)) continue;
            const Piece &pc = w.pieces[index];
            bool outside = false;
            for (int k = 0; k < 3; ++k)
                if (pc.hi[k] < lo[k] || pc.lo[k] > hi[k]) { outside = true; break; }
            if (outside) continue;
            best = std::min(best, clip(pc.planes, p0, p1, mins, maxs, index < w.world_brushes));
        }
    });
    if (triangles) {
        std::vector<TriHit> th;
        triangle_hits(w, p0, p1, mins, maxs, mask, lo, hi, th);
        for (const TriHit &t : th) best = std::min(best, t.fraction);
    }
    return best;
}
