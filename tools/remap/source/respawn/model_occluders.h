// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
/*
    Drawn models as light occluders. The Titanfall 1 bake shadows with a prop's drawn triangles,
    and the holes of cut-out textures (leaves) let light through; Titanfall 2's uses the
    collision model. Included by lightbake.h, inside its namespace's vector types.
*/
#pragma once

struct Cutout {
    int width = 0, height = 0;
    std::vector<std::uint8_t> solid;  // one per texel
    bool at(double u, double v) const {
        u -= std::floor(u);
        v -= std::floor(v);
        const int x = std::min(int(u * width), width - 1), y = std::min(int(v * height), height - 1);
        return solid[std::size_t(y) * width + x] != 0;
    }
};

// Triangles of one model in its own space, shared by every prop that places it.
class TriangleMesh {
    struct Triangle { V3 a, e1, e2; double u[3], v[3]; int cutout; };
    struct Node { V3 mins, maxs; int left = -1, right = -1, first = 0, count = 0; };
    std::vector<Triangle> m_triangles;
    std::vector<Cutout> m_cutouts;
    std::vector<Node> m_nodes;

    int build(int first, int count) {
        Node node;
        node.mins = {1e300, 1e300, 1e300};
        node.maxs = {-1e300, -1e300, -1e300};
        for (int i = first; i < first + count; ++i) {
            const Triangle& t = m_triangles[i];
            for (const V3& p : {t.a, t.a + t.e1, t.a + t.e2}) {
                node.mins = vmin(node.mins, p);
                node.maxs = vmax(node.maxs, p);
            }
        }
        const int index = static_cast<int>(m_nodes.size());
        m_nodes.push_back(node);
        if (count <= 4) {
            m_nodes[index].first = first;
            m_nodes[index].count = count;
            return index;
        }
        const V3 size = node.maxs - node.mins;
        const int axis = size.x >= size.y && size.x >= size.z ? 0 : (size.y >= size.z ? 1 : 2);
        const auto centre = [axis](const Triangle& t) {
            const V3 c = t.a * 3.0 + t.e1 + t.e2;
            return axis == 0 ? c.x : (axis == 1 ? c.y : c.z);
        };
        const int middle = first + count / 2;
        std::nth_element(m_triangles.begin() + first, m_triangles.begin() + middle, m_triangles.begin() + first + count,
                         [&](const Triangle& a, const Triangle& b) { return centre(a) < centre(b); });
        const int left = build(first, middle - first), right = build(middle, first + count - middle);
        m_nodes[index].left = left;
        m_nodes[index].right = right;
        return index;
    }

    static bool meets(V3 a, V3 d, V3 mins, V3 maxs) {
        double t0 = 0, t1 = 1;
        const double o[3] = {a.x, a.y, a.z}, r[3] = {d.x, d.y, d.z};
        const double lo[3] = {mins.x, mins.y, mins.z}, hi[3] = {maxs.x, maxs.y, maxs.z};
        for (int i = 0; i < 3; ++i) {
            if (std::abs(r[i]) < 1e-12) {
                if (o[i] < lo[i] || o[i] > hi[i]) return false;
                continue;
            }
            double ta = (lo[i] - o[i]) / r[i], tb = (hi[i] - o[i]) / r[i];
            if (ta > tb) std::swap(ta, tb);
            t0 = std::max(t0, ta - 1e-9);
            t1 = std::min(t1, tb + 1e-9);
            if (t0 > t1) return false;
        }
        return true;
    }

public:
    int addCutout(Cutout cutout) {
        if (cutout.width <= 0 || cutout.height <= 0 || cutout.solid.size() != std::size_t(cutout.width) * cutout.height)
            throw std::invalid_argument("A cut-out needs one value per texel");
        m_cutouts.push_back(std::move(cutout));
        return static_cast<int>(m_cutouts.size()) - 1;
    }
    // `cutout` is what addCutout returned, or -1 for a solid material.
    void add(const V3 (&p)[3], const double (&uv)[3][2], int cutout = -1) {
        m_triangles.push_back({p[0], p[1] - p[0], p[2] - p[0], {uv[0][0], uv[1][0], uv[2][0]}, {uv[0][1], uv[1][1], uv[2][1]}, cutout});
    }
    void finish() {
        m_nodes.clear();
        if (!m_triangles.empty()) build(0, static_cast<int>(m_triangles.size()));
    }
    std::size_t size() const { return m_triangles.size(); }
    V3 mins() const { return m_nodes.empty() ? V3{} : m_nodes[0].mins; }
    V3 maxs() const { return m_nodes.empty() ? V3{} : m_nodes[0].maxs; }

    // Whether a triangle, seen from either side, lies on a .. a + d; not within `nearest` of the start.
    bool blocked(V3 a, V3 d, double nearest) const {
        if (m_nodes.empty()) return false;
        int stack[128], top = 0;
        stack[top++] = 0;
        while (top) {
            const Node& node = m_nodes[stack[--top]];
            if (!meets(a, d, node.mins, node.maxs)) continue;
            if (node.left >= 0) {
                if (top + 2 > 128) throw std::runtime_error("Triangle hierarchy is too deep");
                stack[top++] = node.left;
                stack[top++] = node.right;
                continue;
            }
            for (int i = node.first; i < node.first + node.count; ++i) {
                const Triangle& t = m_triangles[i];
                const V3 h = cross(d, t.e2);
                const double det = dot(t.e1, h);
                if (std::abs(det) < 1e-14) continue;
                const V3 s = a - t.a, q = cross(s, t.e1);
                const double u = dot(s, h) / det, v = dot(d, q) / det, at = dot(t.e2, q) / det;
                if (u < 0 || v < 0 || u + v > 1 || at <= nearest || at > 1) continue;
                if (t.cutout >= 0) {
                    const double w = 1 - u - v;
                    if (!m_cutouts[t.cutout].at(t.u[0] * w + t.u[1] * u + t.u[2] * v, t.v[0] * w + t.v[1] * u + t.v[2] * v)) continue;
                }
                return true;
            }
        }
        return false;
    }
};

// A placed model: `toModel` turns a direction in the world into the model's space.
struct MeshInstance {
    std::shared_ptr<const TriangleMesh> mesh;
    V3 origin;
    V3 toModel[3];  // rows
    V3 mins, maxs;  // in the world

    // `axes` are the model's x, y and z in the world, with the scale.
    MeshInstance(std::shared_ptr<const TriangleMesh> model, V3 at, const V3 (&axes)[3]) : mesh(std::move(model)), origin(at) {
        const double det = dot(axes[0], cross(axes[1], axes[2]));
        if (!(std::abs(det) > 1e-12)) throw std::invalid_argument("A placed model needs a scale");
        toModel[0] = cross(axes[1], axes[2]) * (1 / det);
        toModel[1] = cross(axes[2], axes[0]) * (1 / det);
        toModel[2] = cross(axes[0], axes[1]) * (1 / det);
        mins = {1e300, 1e300, 1e300};
        maxs = {-1e300, -1e300, -1e300};
        const V3 lo = mesh->mins(), hi = mesh->maxs();
        for (int i = 0; i < 8; ++i) {
            const V3 p = at + axes[0] * (i & 1 ? hi.x : lo.x) + axes[1] * (i & 2 ? hi.y : lo.y) + axes[2] * (i & 4 ? hi.z : lo.z);
            mins = vmin(mins, p);
            maxs = vmax(maxs, p);
        }
    }
    bool blocked(V3 a, V3 b) const {
        const auto turn = [&](V3 p) { return V3{dot(toModel[0], p), dot(toModel[1], p), dot(toModel[2], p)}; };
        return mesh->blocked(turn(a - origin), turn(b - a), 0.05 / std::max(length(b - a), 1e-9));
    }
};
