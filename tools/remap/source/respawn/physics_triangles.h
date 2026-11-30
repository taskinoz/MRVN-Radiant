// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <limits>
#include <map>
#include <set>
#include <stdexcept>
#include <utility>
#include <vector>

// TF1 and TF2 PHYSICS_TRIANGLES (lump 0x46): Source's packed virtual-mesh hulls, one per
// TRICOLL header. Native counterpart of tools/respawn/physics_triangles.py; the
// layout is in docs/respawn/RESPAWN_TF1_LUMPS.md ("PHYSICS_TRIANGLES decoded").
// Hulls are equivalent to retail's IVP hulls, not byte-identical.
namespace Respawn {

using HullPoint = std::array<double, 3>;
using HullTriangle = std::array<int, 3>;

constexpr std::size_t MaxPackedHullFaces = 170;       // engine: 3 * faces <= 512
constexpr int PhysicsHullContents = 0x1 | 0x2 | 0x8;  // SOLID | WINDOW | GRATE, as retail

namespace Hull {

// Coordinates are whole 1/1024 units, so orientation tests are exact and the
// hull always closes. Coordinates up to 2^17 units leave differences in 29 bits.
using Point = std::array<std::int64_t, 3>;
constexpr double Scale = 1024.0;

inline Point sub(const Point& a, const Point& b) { return {a[0] - b[0], a[1] - b[1], a[2] - b[2]}; }
inline Point cross(const Point& a, const Point& b) {
    return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
}

// dot(n, d): exact sign, and the value as a double.
struct Side { int sign; double value; };
inline Side side(const Point& n, const Point& d) {
    constexpr std::int64_t Split = std::int64_t(1) << 30;
    std::int64_t high = 0, low = 0;
    for (int i = 0; i < 3; ++i) {
        const std::int64_t h = n[i] >> 30;
        high += h * d[i];
        low += (n[i] - h * Split) * d[i];
    }
    const std::int64_t carry = low >> 30;
    high += carry;
    low -= carry * Split;  // now 0 <= low < Split
    return {high < 0 ? -1 : high > 0 || low > 0 ? 1 : 0, double(high) * double(Split) + double(low)};
}
inline double length(const Point& n) {
    return std::sqrt(double(n[0]) * double(n[0]) + double(n[1]) * double(n[1]) + double(n[2]) * double(n[2]));
}

// Double-sided polygon for coplanar points. The two sides use different diagonals.
inline std::vector<HullTriangle> flat(const std::vector<Point>& q, const Point& normal, double tolerance) {
    int drop = 0;
    for (int k = 1; k < 3; ++k)
        if (std::llabs(normal[k]) > std::llabs(normal[drop])) drop = k;
    const int a = drop == 0 ? 1 : 0, b = drop == 2 ? 1 : 2;
    using Point2 = std::array<std::int64_t, 3>;  // two coordinates and the point index
    std::vector<Point2> points;
    for (std::size_t i = 0; i < q.size(); ++i) points.push_back({q[i][a], q[i][b], std::int64_t(i)});
    std::sort(points.begin(), points.end());
    const auto turn = [](const Point2& o, const Point2& u, const Point2& v) {
        return (u[0] - o[0]) * (v[1] - o[1]) - (u[1] - o[1]) * (v[0] - o[0]);
    };
    const auto chain = [&]() {
        std::vector<Point2> out;
        for (const Point2& p : points) {
            while (out.size() >= 2 && turn(out[out.size() - 2], out.back(), p) <= 0) out.pop_back();
            out.push_back(p);
        }
        out.pop_back();
        return out;
    };
    std::vector<Point2> ring = chain();
    std::reverse(points.begin(), points.end());
    const std::vector<Point2> upper = chain();
    ring.insert(ring.end(), upper.begin(), upper.end());
    for (bool changed = true; changed && ring.size() > 3;) {
        changed = false;
        for (std::size_t k = 0; k < ring.size() && !changed; ++k) {
            const Point2 o = ring[(k + ring.size() - 1) % ring.size()], v = ring[(k + 1) % ring.size()];
            if (double(turn(o, ring[k], v)) <= tolerance * std::hypot(double(v[0] - o[0]), double(v[1] - o[1]))) {
                ring.erase(ring.begin() + k);
                changed = true;
            }
        }
    }
    if (ring.size() < 3) return {};
    if ((normal[drop] > 0) == (drop == 1)) std::reverse(ring.begin(), ring.end());
    std::vector<int> front, back;
    for (const Point2& p : ring) front.push_back(int(p[2]));
    back = {front[1], front[0]};
    back.insert(back.end(), front.rbegin(), front.rend() - 2);
    std::vector<HullTriangle> out;
    for (const auto& r : {front, back})
        for (std::size_t i = 1; i + 1 < r.size(); ++i) out.push_back({r[0], r[i], r[i + 1]});
    return out;
}

}  // namespace Hull

// Outward counter-clockwise triangles (indices into points) of the convex hull.
// Points less than eps outside are skipped. Empty for collinear input.
inline std::vector<HullTriangle> convexHull(const std::vector<HullPoint>& points, double eps) {
    using namespace Hull;
    const int count = int(points.size());
    if (count < 3) return {};
    std::vector<Point> q;
    for (const HullPoint& p : points) {
        Point out;
        for (int k = 0; k < 3; ++k) {
            if (!(std::fabs(p[k]) <= 131072.0)) throw std::runtime_error("Physics hull vertex is outside the world");
            out[k] = std::llround(p[k] * Scale);
        }
        q.push_back(out);
    }
    const double tolerance = eps * Scale;
    const auto farthest = [&](const auto& measure) {
        std::pair<int, double> best{0, -1.0};
        for (int i = 0; i < count; ++i)
            if (const double m = measure(i); m > best.second) best = {i, m};
        return best;
    };
    const int i0 = int(std::min_element(q.begin(), q.end()) - q.begin());
    int i1 = farthest([&](int i) { return length(sub(q[i], q[i0])); }).first;
    const Point axis = sub(q[i1], q[i0]);
    if (length(axis) <= tolerance) return {};
    const auto widest = farthest([&](int i) { return length(cross(axis, sub(q[i], q[i0]))); });
    int i2 = widest.first;
    if (widest.second <= tolerance * length(axis)) return {};
    const Point normal = cross(axis, sub(q[i2], q[i0]));
    const auto tallest = farthest([&](int i) { return std::fabs(side(normal, sub(q[i], q[i0])).value); });
    const int i3 = tallest.first;
    if (tallest.second <= tolerance * length(normal)) return flat(q, normal, tolerance);

    struct Face { HullTriangle v; Point n; double size; std::vector<int> outside; };
    std::map<int, Face> faces;
    std::map<std::pair<int, int>, int> edgeFace;
    int nextId = 0;
    const auto add = [&](int a, int b, int c) {
        const Point n = cross(sub(q[b], q[a]), sub(q[c], q[a]));
        faces[nextId] = Face{{a, b, c}, n, length(n), {}};
        edgeFace[{a, b}] = edgeFace[{b, c}] = edgeFace[{c, a}] = nextId;
        return nextId++;
    };
    const auto sideOf = [&](const Face& f, int i) { return side(f.n, sub(q[i], q[f.v[0]])); };
    const auto enqueue = [&](int i, const std::vector<int>& ids) {
        int best = -1;
        double far = tolerance;
        for (const int id : ids) {
            const Face& f = faces.at(id);
            const Side s = sideOf(f, i);
            if (s.sign > 0 && s.value / f.size > far) { best = id; far = s.value / f.size; }
        }
        if (best >= 0) faces.at(best).outside.push_back(i);
        return best >= 0;
    };
    if (side(normal, sub(q[i3], q[i0])).sign > 0) std::swap(i1, i2);
    std::vector<int> ids{add(i0, i1, i2), add(i0, i3, i1), add(i1, i3, i2), add(i2, i3, i0)};
    for (int i = 0; i < count; ++i)
        if (i != i0 && i != i1 && i != i2 && i != i3) enqueue(i, ids);
    for (;;) {
        const auto found = std::find_if(faces.begin(), faces.end(), [](const auto& f) { return !f.second.outside.empty(); });
        if (found == faces.end()) {
            // A point can be outside a face it was never queued on.
            ids.clear();
            for (const auto& f : faces) ids.push_back(f.first);
            bool any = false;
            for (int i = 0; i < count; ++i) any = enqueue(i, ids) || any;
            if (!any) break;
            continue;
        }
        const Face& start = found->second;
        int apex = start.outside.front();
        for (const int i : start.outside)
            if (sideOf(start, i).value > sideOf(start, apex).value) apex = i;
        std::set<int> visible{found->first};
        std::vector<int> stack{found->first};
        while (!stack.empty()) {
            const HullTriangle v = faces.at(stack.back()).v;
            stack.pop_back();
            for (int k = 0; k < 3; ++k) {
                const int other = edgeFace.at({v[(k + 1) % 3], v[k]});
                if (!visible.count(other) && sideOf(faces.at(other), apex).sign > 0) {
                    visible.insert(other);
                    stack.push_back(other);
                }
            }
        }
        std::vector<std::pair<int, int>> horizon;
        std::vector<int> orphans;
        for (const int id : visible) {
            const Face& f = faces.at(id);
            for (int k = 0; k < 3; ++k)
                if (!visible.count(edgeFace.at({f.v[(k + 1) % 3], f.v[k]}))) horizon.push_back({f.v[k], f.v[(k + 1) % 3]});
            for (const int i : f.outside)
                if (i != apex) orphans.push_back(i);
        }
        for (const int id : visible) {
            const HullTriangle v = faces.at(id).v;
            for (int k = 0; k < 3; ++k) edgeFace.erase({v[k], v[(k + 1) % 3]});
            faces.erase(id);
        }
        std::sort(horizon.begin(), horizon.end());
        ids.clear();
        for (const auto& edge : horizon) ids.push_back(add(edge.first, edge.second, apex));
        for (const int i : orphans) enqueue(i, ids);
    }
    std::vector<HullTriangle> out;
    for (const auto& f : faces) out.push_back(f.second.v);
    return out;
}

// Largest distance of any point outside the hull's face planes, taken both from
// the header's positions and rounded as VPhysics stores them (float metres). A
// sliver face whose plane does not survive rounding shows up as a large distance.
inline double hullGap(const std::vector<HullPoint>& points, const std::vector<HullTriangle>& triangles) {
    double worst = 0;
    for (const bool metres : {false, true}) {
        std::vector<HullPoint> stored;
        for (const HullPoint& p : points) {
            HullPoint out;
            for (int k = 0; k < 3; ++k) out[k] = metres ? double(float(p[k] * 0.0254)) / 0.0254 : p[k];
            stored.push_back(out);
        }
        for (const HullTriangle& t : triangles) {
            const HullPoint &p = stored[t[0]], &r = stored[t[1]], &s = stored[t[2]];
            const HullPoint u{r[0] - p[0], r[1] - p[1], r[2] - p[2]}, v{s[0] - p[0], s[1] - p[1], s[2] - p[2]};
            const HullPoint n{u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]};
            const double size = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
            if (!(size > 0)) return std::numeric_limits<double>::infinity();
            for (const HullPoint& q : stored)
                worst = std::max(worst, (n[0] * (q[0] - p[0]) + n[1] * (q[1] - p[1]) + n[2] * (q[2] - p[2])) / size);
        }
    }
    return worst;
}

struct PhysicsHull {
    std::vector<std::uint8_t> blob;     // empty: no hull (collinear triangles)
    std::vector<std::uint32_t> prefix;  // vertices the header must repeat first, or empty
    double gap = 0;                     // how far a vertex lies outside, in units
};

// Pack the hull of a header's vertices. A packed hull reaches 256 consecutive
// header vertices, so when its vertices lie further apart the header must start
// with copies of them: `prefix` lists those vertices and the blob indexes the copies.
inline PhysicsHull buildPhysicsHull(const std::vector<HullPoint>& vertices) {
    PhysicsHull result;
    std::map<HullPoint, std::uint32_t> firstAt;
    std::vector<HullPoint> points;
    std::vector<std::uint32_t> source;
    double extent = 0;
    for (std::size_t i = 0; i < vertices.size(); ++i) {
        for (const double c : vertices[i]) extent = std::max(extent, std::fabs(c));
        if (firstAt.emplace(vertices[i], std::uint32_t(i)).second) {
            points.push_back(vertices[i]);
            source.push_back(std::uint32_t(i));
        }
    }
    double eps = std::max(1e-3, extent * 1e-6);
    std::vector<HullTriangle> triangles;
    // Coarsen until the hull packs and its planes hold; else keep the tightest.
    result.gap = std::numeric_limits<double>::infinity();
    for (;; eps *= 1.25) {
        const std::vector<HullTriangle> candidate = convexHull(points, eps);
        if (candidate.empty()) break;
        if (candidate.size() > MaxPackedHullFaces) continue;
        const double gap = hullGap(points, candidate);
        if (gap < result.gap || triangles.empty()) {
            result.gap = gap;
            triangles = candidate;
        }
        if (result.gap <= std::max(0.05, 2 * eps)) break;
    }
    if (triangles.empty()) return {};
    std::set<int> used;
    for (const auto& t : triangles) used.insert(t.begin(), t.end());
    const std::uint32_t low = source[*used.begin()], high = source[*used.rbegin()];
    std::map<int, int> index;
    int base = int(std::min<std::uint32_t>(low, 255));
    if (high - base <= 255) {
        for (const int i : used) index[i] = int(source[i]) - base;
    } else {
        base = 0;
        for (const int i : used) {
            index[i] = int(result.prefix.size());
            result.prefix.push_back(source[i]);
        }
    }
    // Edges in first-use order; the first face using an edge walks it v0 -> v1.
    std::map<std::pair<int, int>, int> edgeIndex;
    std::vector<std::pair<int, int>> edges;
    std::vector<std::array<int, 4>> faces;
    std::vector<HullPoint> normals;
    for (const auto& t : triangles) {
        std::array<int, 4> face{};
        for (int k = 0; k < 3; ++k) {
            const int a = t[k], b = t[(k + 1) % 3];
            const auto reverse = edgeIndex.find({b, a});
            if (reverse != edgeIndex.end()) face[k] = reverse->second;
            else {
                edgeIndex[{a, b}] = face[k] = int(edges.size());
                edges.push_back({index.at(a), index.at(b)});
            }
        }
        faces.push_back(face);
        const HullPoint &p = points[t[0]], &r = points[t[1]], &s = points[t[2]];
        const HullPoint u{r[0] - p[0], r[1] - p[1], r[2] - p[2]}, v{s[0] - p[0], s[1] - p[1], s[2] - p[2]};
        HullPoint n{u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]};
        const double size = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
        for (double& c : n) c = size > 0 ? c / size : 0;
        normals.push_back(n);
    }
    if (edges.size() * 2 != faces.size() * 3) throw std::runtime_error("Physics hull is not closed");
    // pierce: the face most nearly opposite.
    for (std::size_t f = 0; f < faces.size(); ++f) {
        double best = std::numeric_limits<double>::infinity();
        for (std::size_t g = 0; g < faces.size(); ++g) {
            const double d = normals[f][0] * normals[g][0] + normals[f][1] * normals[g][1] + normals[f][2] * normals[g][2];
            if (g != f && d < best) { best = d; faces[f][3] = int(g); }
        }
    }
    const auto put = [&](std::size_t value) { result.blob.push_back(static_cast<std::uint8_t>(value)); };
    put(1); put(0); put(0); put(0);
    put(faces.size()); put(faces.size()); put(edges.size()); put(edges.size()); put(std::size_t(base));
    for (const auto& face : faces)
        for (const int value : face) put(std::size_t(value));
    for (const auto& edge : edges) { put(std::size_t(edge.first)); put(std::size_t(edge.second)); }
    return result;
}

// u16 count, u16 size[count] (0xffff: none), then the blobs.
inline std::vector<std::uint8_t> packPhysicsTriangles(const std::vector<std::vector<std::uint8_t>>& blobs) {
    std::vector<std::uint8_t> out;
    if (blobs.empty()) return out;
    if (blobs.size() > 0xffff) throw std::runtime_error("PHYSICS_TRIANGLES holds at most 65535 headers");
    const auto put = [&](std::size_t value) {
        out.push_back(static_cast<std::uint8_t>(value));
        out.push_back(static_cast<std::uint8_t>(value >> 8));
    };
    put(blobs.size());
    for (const auto& blob : blobs) put(blob.empty() ? 0xffff : blob.size());
    for (const auto& blob : blobs) out.insert(out.end(), blob.begin(), blob.end());
    return out;
}

}  // namespace Respawn
