/* Copyright (C) 2026 MRVN-Radiant contributors. SPDX-License-Identifier: GPL-2.0-or-later */
#pragma once

#include "lightbake.h"
#include <array>
#include <cstdint>
#include <vector>

/*
    Which triangles the sun reaches.

    Retail's shadow meshes hold only those: on nine Titanfall 1 and two Titanfall 2 maps
    82-99% of the opaque world triangles the sun can see are in them, and 0.4-2% of those
    it cannot see (dev map mp_box 7%). On three Apex Season 3 maps it is 87-97% and 1-4%. A hidden triangle adds nothing to a shadow map, since
    whatever hides it is nearer the sun. A triangle seen from behind counts too.
*/
namespace Respawn::Bake {

class TriangleSet {
    struct Vec { float x, y, z; };
    struct Node { Vec mins, maxs; std::uint32_t first, count; };  // count 0: children first, first + 1
    std::vector<std::array<Vec, 3>> m_triangles;
    std::vector<Node> m_nodes;
    std::shared_ptr<const Occluders> m_sky;

    static Vec sub(Vec a, Vec b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
    static Vec cross(Vec a, Vec b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
    static float dot(Vec a, Vec b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
    static float axis(const Vec& v, int i) { return i == 0 ? v.x : i == 1 ? v.y : v.z; }

    void build(std::size_t node, std::uint32_t first, std::uint32_t count) {
        Vec lo{1e30f, 1e30f, 1e30f}, hi{-1e30f, -1e30f, -1e30f}, clo = lo, chi = hi;
        const auto grow = [](Vec& a, Vec& b, Vec p) {
            a = {std::min(a.x, p.x), std::min(a.y, p.y), std::min(a.z, p.z)};
            b = {std::max(b.x, p.x), std::max(b.y, p.y), std::max(b.z, p.z)};
        };
        const auto sum = [](const std::array<Vec, 3>& t) {
            return Vec{t[0].x + t[1].x + t[2].x, t[0].y + t[1].y + t[2].y, t[0].z + t[1].z + t[2].z};
        };
        for (std::uint32_t i = first; i < first + count; ++i) {
            for (const Vec& p : m_triangles[i]) grow(lo, hi, p);
            grow(clo, chi, sum(m_triangles[i]));
        }
        m_nodes[node] = {lo, hi, first, count};
        if (count <= 4) return;
        const Vec size = sub(chi, clo);
        const int split = size.x >= size.y && size.x >= size.z ? 0 : size.y >= size.z ? 1 : 2;
        const std::uint32_t half = count / 2;
        std::nth_element(m_triangles.begin() + first, m_triangles.begin() + first + half, m_triangles.begin() + first + count,
                         [&](const auto& a, const auto& b) { return axis(sum(a), split) < axis(sum(b), split); });
        const std::size_t children = m_nodes.size();
        m_nodes.resize(children + 2);
        m_nodes[node].first = static_cast<std::uint32_t>(children);
        m_nodes[node].count = 0;
        build(children, first, half);
        build(children + 1, first + half, count - half);
    }

    // A ray ends at the first sky surface, as in Occluders::reachesSky().
    bool open(Vec origin, Vec direction) const {
        float at = 0;
        if (clear(origin, direction, 1e30f, &at)) return true;
        const V3 from{origin.x, origin.y, origin.z}, along = V3{direction.x, direction.y, direction.z} * 131072.0;
        if (!m_sky || !m_sky->blocked(from, from + along * std::min(1.0, (at + 0.1) / 131072.0))) return false;
        double fraction;
        V3 normal;
        return m_sky->firstHit(from, from + along, fraction, normal) && clear(origin, direction, float(fraction * 131072.0));
    }

    // Whether no triangle lies within `limit` units; if one does, `hit` receives its distance.
    bool clear(Vec origin, Vec direction, float limit, float* hit = nullptr) const {
        if (m_nodes.empty()) return true;
        std::uint32_t stack[96];
        int top = 0;
        stack[top++] = 0;
        while (top) {
            const Node& node = m_nodes[stack[--top]];
            float enter = 0, leave = limit;
            bool missed = false;
            for (int i = 0; i < 3 && !missed; ++i) {
                const float o = axis(origin, i), d = axis(direction, i), lo = axis(node.mins, i), hi = axis(node.maxs, i);
                if (std::fabs(d) < 1e-9f) {
                    missed = o < lo || o > hi;
                    continue;
                }
                const float a = (lo - o) / d, b = (hi - o) / d;
                enter = std::max(enter, std::min(a, b));
                leave = std::min(leave, std::max(a, b));
            }
            if (missed || enter > leave + 1e-3f) continue;
            if (!node.count) {
                if (top + 2 > 96) return true;  // never drop a caster over a degenerate tree
                stack[top++] = node.first;
                stack[top++] = node.first + 1;
                continue;
            }
            for (std::uint32_t i = node.first; i < node.first + node.count; ++i) {
                const auto& t = m_triangles[i];
                const Vec e = sub(t[1], t[0]), f = sub(t[2], t[0]), p = cross(direction, f);
                const float det = dot(e, p);
                if (std::fabs(det) < 1e-9f) continue;
                const Vec s = sub(origin, t[0]);
                const float u = dot(s, p) / det;
                if (u < 0 || u > 1) continue;
                const Vec q = cross(s, e);
                const float v = dot(direction, q) / det;
                if (v < 0 || u + v > 1) continue;
                const float at = dot(f, q) / det;
                if (at > 0 && at < limit) {
                    if (hit) *hit = at;
                    return false;
                }
            }
        }
        return true;
    }

public:
    explicit TriangleSet(const std::vector<std::array<V3, 3>>& triangles, std::shared_ptr<const Occluders> sky = {})
        : m_sky(std::move(sky)) {
        m_triangles.reserve(triangles.size());
        for (const auto& t : triangles) {
            std::array<Vec, 3> f;
            for (int k = 0; k < 3; ++k) f[k] = {float(t[k].x), float(t[k].y), float(t[k].z)};
            m_triangles.push_back(f);
        }
        if (m_triangles.empty()) return;
        m_nodes.reserve(m_triangles.size() * 2);
        m_nodes.resize(1);
        build(0, 0, static_cast<std::uint32_t>(m_triangles.size()));
    }

    // Whether a ray from `p` gets out towards `toSun`.
    bool openFrom(V3 p, V3 toSun) const {
        const V3 n = normalize(toSun);
        return open({float(p.x), float(p.y), float(p.z)}, {float(n.x), float(n.y), float(n.z)});
    }

    // Whether a ray from any sampled point of `t` gets out towards `toSun`. Samples: the
    // centre and points just inside the corners, then an even spread, one per 32 x 32 units
    // (at least 16, at most 1024). Stops at the first that does.
    bool reached(const std::array<V3, 3>& t, V3 toSun) const {
        const V3 n = normalize(toSun);
        const Vec direction{float(n.x), float(n.y), float(n.z)};
        const V3 e = t[1] - t[0], f = t[2] - t[0];
        const auto lit = [&](double u, double v) {
            const V3 p = t[0] + e * u + f * v + n * 0.1;
            return open({float(p.x), float(p.y), float(p.z)}, direction);
        };
        if (lit(1.0 / 3, 1.0 / 3) || lit(0.01, 0.01) || lit(0.98, 0.01) || lit(0.01, 0.98)) return true;
        const double area = 0.5 * length(Respawn::Bake::cross(e, f));
        const int count = static_cast<int>(std::clamp(area / 1024.0, 16.0, 1024.0));
        for (int i = 1; i <= count; ++i) {
            double u = std::fmod(0.5 + i * 0.7548776662466927, 1.0), v = std::fmod(0.5 + i * 0.5698402909980532, 1.0);
            if (u + v > 1) { u = 1 - u; v = 1 - v; }
            if (lit(0.005 + u * 0.985, 0.005 + v * 0.985)) return true;
        }
        return false;
    }
};

}  // namespace Respawn::Bake
