/*
    Rotated bounds of meshes (MESH_BOUNDS) and collision shapes (CM_*_BOUNDS) in TF1 and TF2.

    Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
    Original code. Both layouts were worked out from retail maps; see
    docs/respawn/RESPAWN_TF1_LUMPS.md ("Rotated bounds").
*/
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <vector>

namespace Respawn {

using BoundsPoint = std::array<double, 3>;

struct BoundsSphere { BoundsPoint centre{0, 0, 0}; double radius = 0; };

// MESH_BOUNDS: |x - tanYaw * y| <= extents[0] and |y + tanYaw * x| <= extents[1] about the
// centre of the smallest sphere around the mesh. The extents are not divided by sqrt(1 + tanYaw^2).
struct MeshBox { BoundsPoint origin{0, 0, 0}; double radius = 0; BoundsPoint extents{0, 0, 0}; double tanYaw = 0; };

// CM_GEO_SET_BOUNDS and CM_PRIMITIVE_BOUNDS: whole units, with -32768 * cosine and -32768 * sine of
// the yaw: |cx + sy| <= extents[0] and |cy - sx| <= extents[1].
struct CollisionBox { std::array<std::int16_t, 3> origin{0, 0, 0}, extents{0, 0, 0}; std::int16_t cosine = -32768, sine = 0; };

namespace OrientedBounds {
inline double dot(const BoundsPoint &a, const BoundsPoint &b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
inline BoundsPoint sub(const BoundsPoint &a, const BoundsPoint &b) { return {a[0] - b[0], a[1] - b[1], a[2] - b[2]}; }

// Smallest sphere through every given point (one to four); false if they are affinely dependent.
inline bool circumsphere(const std::vector<BoundsPoint> &points, BoundsSphere &out) {
    const std::size_t n = points.size() - 1;
    double m[3][4] = {};
    std::array<BoundsPoint, 3> edges{};
    for (std::size_t i = 0; i < n; ++i) edges[i] = sub(points[i + 1], points[0]);
    for (std::size_t i = 0; i < n; ++i) {
        for (std::size_t j = 0; j < n; ++j) m[i][j] = 2 * dot(edges[i], edges[j]);
        m[i][3] = dot(edges[i], edges[i]);
    }
    for (std::size_t c = 0; c < n; ++c) {
        std::size_t pivot = c;
        for (std::size_t i = c + 1; i < n; ++i) if (std::abs(m[i][c]) > std::abs(m[pivot][c])) pivot = i;
        if (std::abs(m[pivot][c]) <= 1e-9 * (1 + dot(edges[c], edges[c]))) return false;
        for (int k = 0; k < 4; ++k) std::swap(m[c][k], m[pivot][k]);
        for (std::size_t i = 0; i < n; ++i) {
            if (i == c) continue;
            const double f = m[i][c] / m[c][c];
            for (int k = 0; k < 4; ++k) m[i][k] -= f * m[c][k];
        }
    }
    BoundsPoint offset{0, 0, 0};
    for (std::size_t i = 0; i < n; ++i)
        for (int axis = 0; axis < 3; ++axis) offset[axis] += m[i][3] / m[i][i] * edges[i][axis];
    out.centre = {points[0][0] + offset[0], points[0][1] + offset[1], points[0][2] + offset[2]};
    out.radius = std::sqrt(dot(offset, offset));
    return true;
}

// Convex hull in the XY plane, so that extents and edge directions need few points.
inline std::vector<std::array<double, 2>> hull(const std::vector<BoundsPoint> &points) {
    std::vector<std::array<double, 2>> p;
    p.reserve(points.size());
    for (const BoundsPoint &q : points) p.push_back({q[0], q[1]});
    std::sort(p.begin(), p.end());
    p.erase(std::unique(p.begin(), p.end()), p.end());
    if (p.size() < 3) return p;
    std::vector<std::array<double, 2>> h(2 * p.size());
    std::size_t k = 0;
    const auto cross = [](const auto &o, const auto &a, const auto &b) {
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    };
    for (std::size_t i = 0; i < p.size(); ++i) {
        while (k >= 2 && cross(h[k - 2], h[k - 1], p[i]) <= 0) --k;
        h[k++] = p[i];
    }
    for (std::size_t i = p.size() - 1, lower = k + 1; i-- > 0;) {
        while (k >= lower && cross(h[k - 2], h[k - 1], p[i]) <= 0) --k;
        h[k++] = p[i];
    }
    h.resize(k - 1);
    return h;
}
} // namespace OrientedBounds

// The smallest sphere around the points: grow it by the farthest point until none is outside.
inline BoundsSphere smallestSphere(const std::vector<BoundsPoint> &points) {
    using namespace OrientedBounds;
    BoundsSphere sphere;
    if (points.empty()) return sphere;
    std::vector<BoundsPoint> support{points[0]};
    sphere.centre = points[0];
    for (int step = 0; step < 1000; ++step) {
        const BoundsPoint *far = nullptr;
        double farthest = sphere.radius * sphere.radius * (1 + 1e-9) + 1e-7;
        for (const BoundsPoint &p : points) {
            const BoundsPoint d = sub(p, sphere.centre);
            if (const double length = dot(d, d); length > farthest) { farthest = length; far = &p; }
        }
        if (!far) break;
        support.push_back(*far);
        // The new sphere is the smallest one through some of these points that holds them all.
        BoundsSphere best;
        best.radius = std::numeric_limits<double>::infinity();
        std::vector<BoundsPoint> bestSupport;
        for (unsigned mask = 1; mask < 1u << support.size(); ++mask) {
            std::vector<BoundsPoint> chosen;
            for (std::size_t i = 0; i < support.size(); ++i) if (mask >> i & 1) chosen.push_back(support[i]);
            BoundsSphere candidate;
            if (chosen.size() > 4 || !circumsphere(chosen, candidate) || candidate.radius >= best.radius) continue;
            const double limit = candidate.radius * candidate.radius * (1 + 1e-9) + 1e-7;
            if (std::all_of(support.begin(), support.end(), [&](const BoundsPoint &p) {
                    const BoundsPoint d = sub(p, candidate.centre); return dot(d, d) <= limit; })) {
                best = candidate;
                bestSupport = chosen;
            }
        }
        if (bestSupport.empty() || best.radius <= sphere.radius) break;  // rounding: keep the last sphere
        sphere = best;
        support = bestSupport;
    }
    double radius = 0;
    for (const BoundsPoint &p : points) { const BoundsPoint d = sub(p, sphere.centre); radius = std::max(radius, dot(d, d)); }
    sphere.radius = std::sqrt(radius);
    return sphere;
}

// Retail stores the yaw's tangent in steps of 1/126 and takes the box with the smallest floor area.
inline MeshBox meshBox(const std::vector<BoundsPoint> &points) {
    MeshBox box;
    const BoundsSphere sphere = smallestSphere(points);
    box.origin = sphere.centre;
    box.radius = sphere.radius;
    const auto hull = OrientedBounds::hull(points);
    const auto extents = [&](double t) {
        std::array<double, 2> e{0, 0};
        for (const auto &p : hull) {
            const double x = p[0] - box.origin[0], y = p[1] - box.origin[1];
            e[0] = std::max(e[0], std::abs(x - t * y));
            e[1] = std::max(e[1], std::abs(y + t * x));
        }
        return e;
    };
    std::array<double, 2> best = extents(0);
    double area = best[0] * best[1];
    for (int step = -126; step <= 126; ++step) {
        const double t = step / 126.0;
        const auto e = extents(t);
        const double a = e[0] * e[1] / (1 + t * t);
        if (a < area * (1 - 1e-6) - 1e-6) { area = a; best = e; box.tanYaw = t; }
    }
    box.extents = {best[0], best[1], 0};
    for (const BoundsPoint &p : points) box.extents[2] = std::max(box.extents[2], std::abs(p[2] - box.origin[2]));
    return box;
}

// Retail turns a collision box to the edge that gives the smallest floor area, keeps the axes on a
// tie, and rounds the extents up. The spare 0.05 keeps touching traces inside the box.
inline CollisionBox collisionBox(const std::vector<BoundsPoint> &points) {
    if (points.empty()) throw std::runtime_error("Collision bounds need at least one point");
    for (const BoundsPoint &p : points)
        for (const double v : p) if (!std::isfinite(v)) throw std::runtime_error("Collision bounds must be finite and ordered");
    const auto hull = OrientedBounds::hull(points);
    struct Turned { double c = 1, s = 0, lo[2], hi[2]; double area() const { return (hi[0] - lo[0]) * (hi[1] - lo[1]); } };
    const auto turned = [&](double c, double s) {
        Turned t;
        t.c = c; t.s = s;
        for (int i = 0; i < 2; ++i) { t.lo[i] = std::numeric_limits<double>::infinity(); t.hi[i] = -t.lo[i]; }
        for (const auto &p : hull) {
            const double v[2] = {c * p[0] + s * p[1], c * p[1] - s * p[0]};
            for (int i = 0; i < 2; ++i) { t.lo[i] = std::min(t.lo[i], v[i]); t.hi[i] = std::max(t.hi[i], v[i]); }
        }
        return t;
    };
    Turned best = turned(1, 0);
    for (std::size_t i = 0; i < hull.size() && hull.size() > 1; ++i) {
        const auto &a = hull[i], &b = hull[(i + 1) % hull.size()];
        double c = b[0] - a[0], s = b[1] - a[1];
        const double length = std::hypot(c, s);
        if (length < 1e-3) continue;
        c /= length; s /= length;
        // The same box within 45 degrees of the axes.
        if (std::abs(s) > std::abs(c)) { const double t = c; c = s; s = -t; }
        if (c < 0) { c = -c; s = -s; }
        const Turned t = turned(c, s);
        if (t.area() < best.area() * 0.999 - 1e-3) best = t;
    }
    CollisionBox box;
    box.cosine = static_cast<std::int16_t>(-std::lround(best.c * 32768));
    box.sine = static_cast<std::int16_t>(-std::lround(best.s * 32768));
    double lo = points[0][2], hi = lo;
    for (const BoundsPoint &p : points) { lo = std::min(lo, p[2]); hi = std::max(hi, p[2]); }
    const double u = (best.lo[0] + best.hi[0]) / 2, v = (best.lo[1] + best.hi[1]) / 2;
    const double centre[3] = {std::round(best.c * u - best.s * v), std::round(best.s * u + best.c * v), std::round((lo + hi) / 2)};
    // Measure with the stored centre and angle, so that rounding them loses nothing.
    const double c = -box.cosine / 32768.0, s = -box.sine / 32768.0;
    double extent[3] = {0, 0, std::max(centre[2] - lo, hi - centre[2])};
    for (const auto &p : hull) {
        const double x = p[0] - centre[0], y = p[1] - centre[1];
        extent[0] = std::max(extent[0], std::abs(c * x + s * y));
        extent[1] = std::max(extent[1], std::abs(c * y - s * x));
    }
    for (int axis = 0; axis < 3; ++axis) {
        const double e = std::ceil(extent[axis] + 0.05);
        if (centre[axis] < -32768 || centre[axis] > 32767 || e > 32767)
            throw std::runtime_error("Collision bounds exceed the signed 16-bit representation");
        box.origin[axis] = static_cast<std::int16_t>(centre[axis]);
        box.extents[axis] = static_cast<std::int16_t>(e);
    }
    return box;
}

} // namespace Respawn
