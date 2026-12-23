/* Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
 * Original TF2 serialization over NetRadiant's existing brush BSP/portal builder.
 * Record facts and retail measurements: docs/respawn/RESPAWN_TRICOLL_PORTALS.md.
 */
#include "../respawn/csg.h"
#include "../remap.h"
#include "../bspfile_shared.h"
#include "titanfall2.h"
#include "../respawn/convex_cells.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <functional>
#include <numeric>
#include <string>
#include <map>
#include <set>
#include <stdexcept>
#include <tuple>
#include <unordered_map>
#include <unordered_set>

namespace {
namespace B = Titanfall::Bsp;
using Key = std::tuple<long long, long long, long long>;
using Pair = std::pair<uint16_t, uint16_t>;

// Set while cells are only wanted if they work. A native limit then throws, and the map
// falls back to one cell; otherwise it stops the compile.
bool g_cellsOptional = false;
// The choice PrepareVisibilityCells made for this map.
bool g_multiCell = false;

struct CellLimit : std::runtime_error { using std::runtime_error::runtime_error; };

[[noreturn]] void CellError(const std::string &message) {
    if (g_cellsOptional) throw CellLimit(message);
    Error("%s", message.c_str());
}

uint32_t PortalPlane(const Plane3f &plane) {
    for (std::size_t i = 0; i < B::planes.size(); ++i) {
        const auto &p = B::planes[i];
        if (p.a == plane.a && p.b == plane.b && p.c == plane.c && p.d == plane.d) return i;
    }
    B::planes.push_back(plane);
    return B::planes.size() - 1;
}

Titanfall::IndexSet_t IndexSet(const std::array<int16_t, 8> &v) {
    return {v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7]};
}

struct PortalGeometry {
    std::map<Key, uint16_t> points;
    std::map<Pair, uint16_t> edges;
    std::vector<std::vector<int16_t>> incident{1};

    uint16_t Vertex(const Vector3 &p) {
        Key key{std::llround(p.x() * 1024.0), std::llround(p.y() * 1024.0), std::llround(p.z() * 1024.0)};
        auto found = points.find(key);
        if (found != points.end()) return found->second;
        if (B::portalVertices_stub.size() > 32767) CellError("Portal vertex index exceeds signed intersection field");
        const uint16_t id = B::portalVertices_stub.size();
        B::portalVertices_stub.push_back(p);
        incident.emplace_back();
        points.emplace(key, id);
        return id;
    }

    uint16_t Edge(uint16_t a, uint16_t b) {
        const Pair key = std::minmax(a, b);
        auto found = edges.find(key);
        uint16_t id;
        if (found == edges.end()) {
            if (edges.size() > 32767) CellError("Portal edge index exceeds signed intersection field");
            id = edges.size();
            edges.emplace(key, id);
            B::portalEdges_stub.push_back(key.first);
            B::portalEdges_stub.push_back(key.second);
            incident[a].push_back(id);
            incident[b].push_back(id);
        } else id = found->second;
        return (id << 1) | (a > b ? 1 : 0);
    }

    Titanfall::Portal_t Polygon(const winding_t &winding, const Plane3f &plane) {
        if (winding.size() < 3 || winding.size() > 255) CellError("Portal polygon vertex count is outside 3..255");
        std::vector<Vector3> points(winding.begin(), winding.end());
        Vector3 area(0);
        for (std::size_t i = 1; i + 1 < points.size(); ++i)
            area += vector3_cross(points[i] - points[0], points[i + 1] - points[0]);
        const double facing = vector3_dot(area, plane.normal());
        if (!std::isfinite(facing) || std::abs(facing) < 1e-8) CellError("Degenerate portal polygon");
        // Retail polygons retain positive plane winding for BOTH directed records.
        if (facing < 0) std::reverse(points.begin(), points.end());
        Titanfall::Portal_t out = ZeroedRecord<Titanfall::Portal_t>();
        out.refCount = points.size();
        if (B::portalVertexReferences_stub.size() + points.size() > 65535) CellError("Portal reference offset exceeds 16 bits");
        out.firstRef = B::portalVertexReferences_stub.size();
        out.plane = PortalPlane(plane);
        std::vector<uint16_t> vertices;
        for (const auto &p : points) vertices.push_back(Vertex(p));
        for (std::size_t i = 0; i < vertices.size(); ++i) {
            const auto previous = vertices[(i + vertices.size() - 1) % vertices.size()];
            if (previous == vertices[i]) CellError("Portal polygon has a collapsed edge");
            B::portalVertexReferences_stub.push_back(vertices[i]);
            // Each reference describes the edge arriving at this polygon vertex.
            B::portalEdgeReferences_stub.push_back(Edge(previous, vertices[i]));
        }
        return out;
    }

    void Finish() {
        // The native edge table represents maximal collinear segments. Brush
        // splits produce overlapping subsegments; retaining those separately
        // can overflow the eight incidence slots even for a simple doorway.
        using Line = std::array<long long, 6>;
        struct Segment { double lo, hi; uint16_t a, b, old; bool reverse; };
        std::map<Line, std::vector<Segment>> lines;
        for (std::size_t e = 0; e < edges.size(); ++e) {
            uint16_t a = B::portalEdges_stub[e * 2], b = B::portalEdges_stub[e * 2 + 1];
            Vector3 d = B::portalVertices_stub[b] - B::portalVertices_stub[a];
            d /= vector3_length(d);
            int axis = 0;
            for (int k = 1; k < 3; ++k) if (std::abs(d[k]) > std::abs(d[axis])) axis = k;
            if (d[axis] < 0) d = -d;
            const Vector3 origin = B::portalVertices_stub[a] - d * vector3_dot(B::portalVertices_stub[a], d);
            Line key;
            for (int k = 0; k < 3; ++k) {
                key[k] = std::llround(d[k] * 1000000.0);
                key[k+3] = std::llround(origin[k] * 1024.0);
            }
            double lo = vector3_dot(B::portalVertices_stub[a], d), hi = vector3_dot(B::portalVertices_stub[b], d);
            bool reverse = lo > hi;
            if (reverse) { std::swap(lo, hi); std::swap(a, b); }
            lines[key].push_back({lo, hi, a, b, static_cast<uint16_t>(e), reverse});
        }
        std::vector<uint16_t> remap(edges.size());
        B::portalEdges_stub.clear();
        for (auto &[line, segments] : lines) {
            std::sort(segments.begin(), segments.end(), [](const Segment &a, const Segment &b) { return a.lo < b.lo; });
            for (std::size_t first = 0; first < segments.size();) {
                std::size_t end = first + 1;
                uint16_t a = segments[first].a, b = segments[first].b;
                double hi = segments[first].hi;
                while (end < segments.size() && segments[end].lo <= hi + 0.001) {
                    if (segments[end].hi > hi) { hi = segments[end].hi; b = segments[end].b; }
                    ++end;
                }
                const uint16_t id = B::portalEdges_stub.size() / 2;
                B::portalEdges_stub.push_back(a); B::portalEdges_stub.push_back(b);
                for (auto i = first; i < end; ++i) remap[segments[i].old] = (id << 1) | segments[i].reverse;
                first = end;
            }
        }
        for (auto &ref : B::portalEdgeReferences_stub) ref = remap[ref >> 1] ^ (ref & 1);
        incident.assign(B::portalVertices_stub.size(), {});
        const std::size_t edgeCount = B::portalEdges_stub.size() / 2;
        // Intersections include T-junctions, not just a polygon's two neighbors.
        // Search along the edge's longest axis, then test the full 3D segment.
        std::array<std::vector<uint16_t>, 3> ordered;
        for (int axis = 0; axis < 3; ++axis) {
            for (std::size_t i = 1; i < B::portalVertices_stub.size(); ++i) ordered[axis].push_back(i);
            std::sort(ordered[axis].begin(), ordered[axis].end(), [axis](uint16_t a, uint16_t b) {
                return B::portalVertices_stub[a][axis] < B::portalVertices_stub[b][axis];
            });
        }
        std::vector<std::vector<uint16_t>> onEdge(edgeCount);
        for (std::size_t e = 0; e < edgeCount; ++e) {
            const Vector3 a = B::portalVertices_stub[B::portalEdges_stub[e * 2]];
            const Vector3 b = B::portalVertices_stub[B::portalEdges_stub[e * 2 + 1]];
            const Vector3 d = b - a;
            const double length2 = vector3_dot(d, d);
            int axis = 0;
            for (int i = 1; i < 3; ++i) if (std::abs(d[i]) > std::abs(d[axis])) axis = i;
            const float lo = std::min(a[axis], b[axis]) - 0.01f;
            const float hi = std::max(a[axis], b[axis]) + 0.01f;
            auto it = std::lower_bound(ordered[axis].begin(), ordered[axis].end(), lo,
                                      [axis](uint16_t v, float x) { return B::portalVertices_stub[v][axis] < x; });
            for (; it != ordered[axis].end() && B::portalVertices_stub[*it][axis] <= hi; ++it) {
                const Vector3 p = B::portalVertices_stub[*it];
                const double t = vector3_dot(p - a, d) / length2;
                if (t < -1e-6 || t > 1.000001) continue;
                const Vector3 projection = a + d * t;
                if (vector3_length(p - projection) > 0.01) continue;
                onEdge[e].push_back(*it);
                auto &list = incident[*it];
                if (std::find(list.begin(), list.end(), e) == list.end()) list.push_back(e);
            }
        }
        // Retail vertex-edge lists hold only edges ending at the vertex (at most
        // five in Angel City, Colony, Glitch and Homestead); edges passing through
        // it as T-junctions are recorded in the intersection tables below.
        std::vector<std::vector<uint16_t>> endpoints(B::portalVertices_stub.size());
        for (std::size_t e = 0; e < edgeCount; ++e)
            for (int k = 0; k < 2; ++k) endpoints[B::portalEdges_stub[e * 2 + k]].push_back(e);
        for (const auto &list : endpoints) {
            if (list.size() > 8) CellError("Portal vertex ends more than eight edges");
            std::array<int16_t, 8> block;
            block.fill(-1);
            std::copy(list.begin(), list.end(), block.begin());
            B::portalVertexEdges_stub.push_back(IndexSet(block));
        }
        for (std::size_t e = 0; e < edgeCount; ++e) {
            std::set<std::pair<int16_t, int16_t>> intersections;
            for (const auto v : onEdge[e]) for (const auto other : incident[v])
                if (other != e) intersections.emplace(other, v);
            Titanfall::IntersectHeader_t header = ZeroedRecord<Titanfall::IntersectHeader_t>();
            header.firstSet = B::portalIntersectEdges_stub.size();
            auto pair = intersections.begin();
            while (pair != intersections.end()) {
                std::array<int16_t, 8> es, vs;
                es.fill(-1); vs.fill(-1);
                for (int slot = 0; slot < 8 && pair != intersections.end(); ++slot, ++pair) {
                    es[slot] = pair->first;
                    vs[slot] = pair->second;
                }
                B::portalIntersectEdges_stub.push_back(IndexSet(es));
                B::portalIntersectVertices_stub.push_back(IndexSet(vs));
                ++header.setCount;
            }
            B::portalIntersectHeaders_stub.push_back(header);
        }
    }
};

void ClearPortals() {
    B::cellBSPNodes_stub.clear(); B::cells_stub.clear(); B::portals_stub.clear(); B::cellBounds.clear();
    B::portalVertices_stub.clear(); B::portalVertices_stub.emplace_back(Vector3(0));
    B::portalVertexReferences_stub.clear(); B::portalEdges_stub.clear(); B::portalEdgeReferences_stub.clear();
    B::portalVertexEdges_stub.clear(); B::portalIntersectHeaders_stub.clear();
    B::portalIntersectEdges_stub.clear(); B::portalIntersectVertices_stub.clear();
}

std::size_t RefCount(const Shared::visNode_t &node) {
    std::size_t total = node.refs.size();
    for (const auto &child : node.children) total += RefCount(child);
    return total;
}

// Cells are whole BSP subtrees. The TF1/TF2 renderers order cells by a single
// depth-first walk over camera-facing portals and consume each cell's view
// region once (TFO client.dll 0x5e9030, 0x5ea2b0), so the cell graph must have
// a front-to-back order from every viewpoint. Collapsed subtrees keep the BSP's
// order; merging arbitrary neighbours, even into convex cells, can create cycles
// that drop regions and hide on-screen geometry. Leaves are numbered in DFS
// order, so every subtree is a contiguous leaf range.
std::vector<MinMax> CollapseVisibilityCells(node_t *headnode, const std::vector<node_t *>& leaves,
                                           std::unordered_map<const node_t *, std::size_t>& ids,
                                           std::size_t maxCells) {
    const std::size_t count = leaves.size();
    struct Edge { std::size_t other; bool protect; };
    std::vector<std::vector<Edge>> edges(count);
    // Cells carry the water record, so liquid surfaces stay cell boundaries.
    std::vector<char> liquid(count, 0);
    for (std::size_t i = 0; i < count; ++i)
        for (const brush_t &brush : leaves[i]->brushlist)
            for (const side_t &side : brush.sides)
                if (side.shaderInfo && (side.shaderInfo->contentFlags & (CONTENTS_WATER | CONTENTS_SLIME)))
                    liquid[i] = 1;
    for (std::size_t i = 0; i < count; ++i) {
        if (leaves[i]->opaque) continue;
        for (const portal_t *p = leaves[i]->portals; p;) {
            const int side = p->nodes[1] == leaves[i];
            const node_t *other = p->nodes[1 - side];
            if (p->onnode && !other->opaque && ids.count(other))
                edges[i].push_back({ids.at(other), (p->compileFlags & (C_HINT | C_AREAPORTAL)) != 0 ||
                                                   liquid[i] != liquid[ids.at(other)]});
            p = p->next[side];
        }
    }
    struct Info { node_t *node; std::size_t lo, hi; bool connected, guarded, solid; double volume; int left, right; };
    std::vector<Info> info;
    std::vector<std::size_t> parent(count);
    std::iota(parent.begin(), parent.end(), std::size_t{0});
    const std::function<std::size_t(std::size_t)> find = [&](std::size_t x) {
        while (parent[x] != x) { parent[x] = parent[parent[x]]; x = parent[x]; }
        return x;
    };
    std::size_t next = 0;
    const std::function<int(node_t *)> walk = [&](node_t *node) -> int {
        Info here{node, next, next, true, false, false, 0, -1, -1};
        if (node->planenum == PLANENUM_LEAF) {
            here.hi = ++next;
            here.solid = node->opaque;
        } else {
            here.left = walk(node->children[0]);
            here.right = walk(node->children[1]);
            const Info &l = info[here.left], &r = info[here.right];
            here.lo = l.lo; here.hi = r.hi;
            here.guarded = l.guarded || r.guarded;
            here.solid = l.solid || r.solid;
            for (std::size_t i = l.lo; i < l.hi; ++i)
                for (const Edge &e : edges[i])
                    if (e.other >= r.lo && e.other < r.hi) {
                        here.guarded |= e.protect;
                        parent[find(i)] = find(e.other);
                    }
            std::size_t root = SIZE_MAX;
            for (std::size_t i = here.lo; i < here.hi && here.connected; ++i) {
                if (leaves[i]->opaque) continue;
                if (root == SIZE_MAX) root = find(i);
                else here.connected = find(i) == root;
            }
        }
        const Vector3 size = node->minmax.maxs - node->minmax.mins;
        here.volume = double(size.x()) * size.y() * size.z();
        info.push_back(here);
        return int(info.size() - 1);
    };
    const int top = walk(headnode);
    if (next != count) Error("Visibility leaf numbering is not in BSP order");
    // A unit is a leaf or collapsed subtree; count its open-cell contribution.
    std::vector<char> collapsed(info.size(), 0);
    std::vector<std::size_t> units(info.size(), 0);
    const auto collapsible = [&](const Info &n) { return n.left >= 0 && n.connected && !n.guarded; };
    std::size_t cells = 0;
    // Exact pass: subtrees of open, connected leaves are one convex region.
    const std::function<void(int)> exact = [&](int index) {
        Info &n = info[index];
        if (n.left < 0) { units[index] = n.solid ? 0 : 1; return; }
        exact(n.left); exact(n.right);
        units[index] = units[n.left] + units[n.right];
        if (collapsible(n) && !n.solid) { collapsed[index] = 1; units[index] = 1; }
    };
    exact(top);
    cells = units[top];
    // Budget pass: collapse the smallest collapsible subtree whose children are
    // already single units, until the count fits.
    std::size_t budgetMerges = 0;
    bool anySolid = false;
    for (const node_t *leaf : leaves) anySolid |= leaf->opaque;
    if (anySolid) --maxCells;  // solid leaves share one cell, which also takes a mask bit
    while (cells > maxCells) {
        int best = -1;
        for (std::size_t i = 0; i < info.size(); ++i) {
            const Info &n = info[i];
            if (collapsed[i] || !collapsible(n)) continue;
            if (units[n.left] > 1 || units[n.right] > 1 || units[n.left] + units[n.right] < 2) continue;
            if (best < 0 || n.volume < info[best].volume) best = int(i);
        }
        if (best < 0) return {};  // the caller treats more small brushes as detail
        collapsed[best] = 1;
        // Propagate the reduced unit count up the tree.
        cells -= 1;
        units[best] = 1;
        for (std::size_t i = best + 1; i < info.size(); ++i)
            if (info[i].left >= 0 && !collapsed[i]) units[i] = units[info[i].left] + units[info[i].right];
        ++budgetMerges;
    }
    // Assign ids: every leaf takes its highest collapsed ancestor; opaque leaves share one cell.
    std::vector<MinMax> bounds;
    std::size_t opaqueCell = SIZE_MAX;
    std::unordered_map<int, std::size_t> ownerCell;
    const std::function<void(int, int)> assign = [&](int index, int owner) {
        const Info &n = info[index];
        if (owner < 0 && collapsed[index]) owner = index;
        if (n.left >= 0) { assign(n.left, owner); assign(n.right, owner); return; }
        node_t *leaf = n.node;
        std::size_t cell;
        if (leaf->opaque) {
            if (opaqueCell == SIZE_MAX) { opaqueCell = bounds.size(); bounds.emplace_back(); }
            cell = opaqueCell;
        } else if (owner >= 0) {
            auto found = ownerCell.find(owner);
            if (found == ownerCell.end()) {
                found = ownerCell.emplace(owner, bounds.size()).first;
                bounds.emplace_back();
            }
            cell = found->second;
        } else {
            cell = bounds.size(); bounds.emplace_back();
        }
        bounds[cell].extend(leaf->minmax);
        ids[leaf] = cell;
    };
    assign(top, -1);
    Sys_Printf("%9zu cell-budget subtree merges\n", budgetMerges);
    if (bounds.size() >= 65535) CellError("Portal cell count exceeds the sky-sentinel field");
    return bounds;
}

void WriteAccessNode(const Shared::visNode_t &node, std::size_t index, const MinMax &bounds) {
    if (node.children.size() > 255 || node.refs.size() > 255 || RefCount(node) > 65535 ||
        B::objReferences.size() + node.refs.size() > 65535 ||
        B::cellAABBNodes.size() + node.children.size() > 65535)
        CellError("Cell access tree exceeds native count/index fields");
    Titanfall::CellAABBNode_t out = ZeroedRecord<Titanfall::CellAABBNode_t>();
    out.mins = bounds.mins; out.maxs = bounds.maxs;
    out.childCount = node.children.size(); out.objRefCount = node.refs.size();
    out.totalRefCount = RefCount(node);
    out.objRef = B::objReferences.size();
    for (const auto &ref : node.refs) {
        Titanfall::ObjReferenceBounds_t rb = ZeroedRecord<Titanfall::ObjReferenceBounds_t>();
        rb.mins = ref.minmax.mins; rb.maxs = ref.minmax.maxs;
        B::objReferenceBounds.push_back(rb); B::objReferences.push_back(ref.index);
    }
    out.firstChild = B::cellAABBNodes.size();
    if (node.children.empty()) out.firstChild = 0;
    const std::size_t first = B::cellAABBNodes.size();
    B::cellAABBNodes.resize(first + node.children.size());
    B::cellAABBNodes[index] = out;
    for (std::size_t i = 0; i < node.children.size(); ++i)
        WriteAccessNode(node.children[i], first + i, node.children[i].minmax);
}
} // namespace

// The shared cell of opaque leaves in the graph BuildVisibilityCells last built (-1: none).
static long long g_solidCell = -1;

/*
    CellFaceSplitter()
    Clips a face down the cell BSP (Titanfall::Bsp::cellBSPNodes_stub, as
    BuildVisibilityCells emitted it: children[0], the front, at `child`, the
    back at `child + 1`). A face lying on a node's plane goes to the side its
    normal faces, like Source's vbsp. Returns each piece with its cell.
*/
std::function<std::vector<std::pair<std::vector<std::array<double, 3>>, int>>(
    const std::vector<std::array<double, 3>> &, const std::array<double, 3> &)> Titanfall2::CellFaceSplitter() {
    const std::vector<Titanfall::CellBspNode_t> nodes = B::cellBSPNodes_stub;
    const long long solid = g_solidCell;
    std::vector<Respawn::Csg::Plane> planes(nodes.size());
    for (std::size_t i = 0; i < nodes.size(); ++i) {
        if (nodes[i].plane < 0) continue;
        const Plane3f &p = B::planes[nodes[i].plane];
        planes[i] = {{p.a, p.b, p.c}, p.d};
    }
    return [nodes, planes, solid](const Respawn::Csg::Polygon &face, const Respawn::Csg::Point &normal) {
        std::vector<std::pair<Respawn::Csg::Polygon, int>> out;
        constexpr double eps = 0.1;
        // The cell holding a point (front side on the plane, as the engine).
        auto cellAt = [&](const Respawn::Csg::Point &point) {
            std::size_t n = 0;
            while (nodes[n].plane >= 0)
                n = Respawn::Csg::dot(planes[n].normal, point) - planes[n].dist >= 0 ? nodes[n].child : nodes[n].child + 1;
            return static_cast<long long>(nodes[n].child);
        };
        std::function<void(const Respawn::Csg::Polygon &, std::size_t)> walk = [&](const Respawn::Csg::Polygon &poly, std::size_t n) {
            if (nodes[n].plane < 0) {
                long long cell = nodes[n].child;
                // The shared cell of solid leaves must stay empty. A piece that
                // lands there (on a solid boundary) belongs to the open cell just
                // in front of it. If that is solid too, the piece faces the sealed
                // outside and no view can reach it: drop it, as vbsp does.
                if (cell == solid) {
                    Respawn::Csg::Point centre{0, 0, 0};
                    for (const auto &p : poly) for (int a = 0; a < 3; ++a) centre[a] += p[a] / poly.size();
                    for (int a = 0; a < 3; ++a) centre[a] += normal[a];
                    cell = cellAt(centre);
                    if (cell == solid) return;
                }
                out.emplace_back(poly, static_cast<int>(cell));
                return;
            }
            const Respawn::Csg::Plane &plane = planes[n];
            bool coplanar = true;
            for (const auto &point : poly)
                if (std::abs(Respawn::Csg::dot(plane.normal, point) - plane.dist) > eps) { coplanar = false; break; }
            if (coplanar) {
                walk(poly, Respawn::Csg::dot(plane.normal, normal) > 0 ? nodes[n].child : nodes[n].child + 1);
                return;
            }
            Respawn::Csg::Polygon front, back;
            Respawn::Csg::split(poly, plane, eps, front, back);
            if (!front.empty()) walk(front, nodes[n].child);
            if (!back.empty()) walk(back, nodes[n].child + 1);
        };
        if (nodes.empty()) out.emplace_back(face, -1);
        else walk(face, 0);
        return out;
    };
}


/*
    BuildVisibilityCells()
    The cell and portal graph shared by Titanfall 2
    and Apex Legends, whose cell, cell BSP and portal records are identical:
    fills the Titanfall::Bsp *_stub cell/portal lumps and planes, and returns
    each cell's bounds and the indices of the `objects` (bounds) that overlap it.
*/
void Titanfall2::BuildVisibilityCells(const entity_t &world, const std::vector<MinMax> &objects,
                                      std::vector<std::vector<std::size_t>> &cellObjects, std::vector<MinMax> &cellBounds) {
    ClearPortals();
    PortalGeometry geometry;
    cellBounds.clear();
    // Respawn's parser intentionally bypasses Q3 SetBrushContents. Classify a
    // local copy for the inherited BSP routines using Respawn shader contents.
    // Small brushes (trim, pillars) split space into many cells without dividing
    // visibility. If the BSP-ordered cells exceed the native budget, brushes whose
    // middle dimension is under "_vis_detail" units become detail, raising it until they fit.
    entity_t structural;
    tree_t tree{};
    std::vector<node_t *> leaves;
    std::unordered_map<const node_t *, std::size_t> ids;
    const float requested = world.floatForKey("_vis_detail");
    std::vector<float> thresholds{requested};
    for (float step : {16.f, 24.f, 32.f, 48.f, 64.f, 96.f, 128.f, 192.f, 256.f, 384.f, 512.f})
        if (step > requested) thresholds.push_back(step);
    // Voxel maps don't fit even at the coarsest step. When cells are optional, find that
    // out before trying the steps between.
    const bool probe = g_cellsOptional && thresholds.size() > 2;
    if (probe) thresholds.insert(thresholds.begin() + 1, thresholds.back());
    for (std::size_t attempt = 0; attempt < thresholds.size(); ++attempt) {
        const float visDetail = thresholds[attempt];
        if (attempt) {
            FreeTree(tree);
            structural.brushes.clear(); leaves.clear(); ids.clear();
        }
        for (const auto &source : world.brushes) {
            auto &brush = structural.brushes.emplace_back(source);
            int contents = 0, flags = 0;
            for (const auto &side : brush.sides) {
                if (side.shaderInfo) contents |= side.shaderInfo->contentFlags;  // bevel sides have none
                flags |= side.compileFlags;
            }
            brush.detail = (flags & C_DETAIL) || (contents & CONTENTS_DETAIL);
            const Vector3 size = source.minmax.maxs - source.minmax.mins;
            // Thin in two axes (pillars, trim), not one (walls, floors).
            float dims[3] = {size.x(), size.y(), size.z()};
            std::sort(dims, dims + 3);
            if (dims[1] < visDetail) brush.detail = true;
            // Sky always bounds a cell (it becomes a sky aperture), even when its
            // editor shader is see-through: Apex's tools/toolsskybox is %trans.
            brush.opaque = (flags & C_SKY) || (!(flags & C_TRANSLUCENT) && (contents & CONTENTS_SOLID));
            brush.compileFlags = flags;
        }
        facelist_t faces = MakeStructuralBSPFaceList(structural.brushes);
        if (faces.empty()) CellError("_viewportals requires structural world brushes");
        tree = FaceBSP(faces);
        for (const MinMax &box : objects) tree.minmax.extend(box);
        MakeTreePortals(tree);
        FilterStructuralBrushesIntoTree(structural, tree);
        std::function<void(node_t *)> collect = [&](node_t *node) {
            if (node->planenum == PLANENUM_LEAF) {
                ids.emplace(node, leaves.size()); leaves.push_back(node);
            } else { collect(node->children[0]); collect(node->children[1]); }
        };
        collect(tree.headnode);
        // Open regions no point entity can see into (sealed hollows inside
        // geometry) become solid, like the outside after a leak test: each
        // would otherwise need a cell of its own. Reachability follows portals,
        // i.e. visual connection, so areas behind glass or player clip stay open.
        // Maps without point entities keep every region.
        {
            std::vector<node_t *> stack;
            for (const entity_t &e : entities) {
                if (&e == &world || !e.brushes.empty() || e.patches) continue;
                Vector3 origin;
                if (!e.read_keyvalue(origin, "origin")) continue;
                node_t *node = tree.headnode;
                while (node->planenum != PLANENUM_LEAF) {
                    const auto &plane = mapplanes[node->planenum].plane;
                    node = node->children[vector3_dot(origin, plane.normal()) - plane.dist() >= 0 ? 0 : 1];
                }
                if (!node->opaque) stack.push_back(node);
            }
            if (!stack.empty()) {
                std::unordered_set<const node_t *> reached(stack.begin(), stack.end());
                while (!stack.empty()) {
                    node_t *leaf = stack.back(); stack.pop_back();
                    for (const portal_t *p = leaf->portals; p;) {
                        const int side = p->nodes[1] == leaf;
                        node_t *other = p->nodes[1 - side];
                        if (p->onnode && !other->opaque && ids.count(other) && reached.insert(other).second) stack.push_back(other);
                        p = p->next[side];
                    }
                }
                std::size_t sealed = 0;
                for (node_t *leaf : leaves)
                    if (!leaf->opaque && !reached.count(leaf)) { leaf->opaque = true; ++sealed; }
                if (sealed) Sys_Printf("%9zu sealed open regions no entity can see made solid\n", sealed);
            }
        }
        // Two sentinel cells occupy the last two bits of the native fixed masks.
        cellBounds = CollapseVisibilityCells(tree.headnode, leaves, ids, Respawn::MaxVisibilityCells);
        if (probe && attempt == 1) {
            if (cellBounds.empty()) break;
            cellBounds.clear();
            continue;
        }
        if (!cellBounds.empty()) {
            if (visDetail > requested)
                Sys_Warning("Visibility cells fit the native budget only with brushes thinner than %g units in two axes as detail "
                            "(worldspawn \"_vis_detail\" %g)\n", visDetail, visDetail);
            break;
        }
    }
    if (cellBounds.empty())
        CellError("Visibility needs more than " + std::to_string(Respawn::MaxVisibilityCells) + " cells even with brushes under "
                  + std::to_string(static_cast<int>(thresholds.back())) + " units as detail; mark small brushes detail");
    // Each sealed sky room (the open region around a sky_camera) becomes one
    // cell, placed after the others, as in every retail TF1/TF2 map with a 3D
    // sky. The skybox view draws only the sky_camera's cell, so a room split
    // over several cells loses everything outside the camera's cell.
    {
        auto leafAt = [&](const Vector3 &point) {
            node_t *node = tree.headnode;
            while (node->planenum != PLANENUM_LEAF) {
                const auto &plane = mapplanes[node->planenum].plane;
                node = node->children[vector3_dot(point, plane.normal()) - plane.dist() >= 0 ? 0 : 1];
            }
            return node;
        };
        std::vector<const node_t *> spawns;
        for (const entity_t &e : entities) {
            Vector3 origin;
            if ((e.classname_is("info_player_start") || striEqualPrefix(e.classname(), "info_spawnpoint_human"))
                && e.read_keyvalue(origin, "origin"))
                spawns.push_back(leafAt(origin + Vector3(0, 0, 16)));
        }
        std::vector<std::size_t> roomOf(cellBounds.size(), SIZE_MAX);
        std::size_t rooms = 0;
        for (const entity_t &e : entities) {
            Vector3 origin;
            if (!e.classname_is("sky_camera") || !e.read_keyvalue(origin, "origin")) continue;
            node_t *start = leafAt(origin);
            if (start->opaque || !ids.count(start) || roomOf[ids.at(start)] != SIZE_MAX) continue;
            std::unordered_set<const node_t *> reached{start};
            std::vector<node_t *> stack{start};
            while (!stack.empty()) {
                node_t *leaf = stack.back(); stack.pop_back();
                for (const portal_t *p = leaf->portals; p;) {
                    const int side = p->nodes[1] == leaf;
                    node_t *other = p->nodes[1 - side];
                    if (p->onnode && !other->opaque && ids.count(other) && reached.insert(other).second) stack.push_back(other);
                    p = p->next[side];
                }
            }
            if (std::any_of(spawns.begin(), spawns.end(), [&](const node_t *s) { return reached.count(s) != 0; })) {
                Sys_Warning("sky_camera '%s' shares open space with the player spawns; seal its sky room so it "
                            "becomes one visibility cell\n", e.valueForKey("targetname"));
                continue;
            }
            for (const node_t *leaf : reached) roomOf[ids.at(leaf)] = rooms;
            ++rooms;
        }
        if (rooms) {
            std::vector<std::size_t> remap(cellBounds.size());
            std::vector<MinMax> bounds;
            for (std::size_t c = 0; c < cellBounds.size(); ++c)
                if (roomOf[c] == SIZE_MAX) { remap[c] = bounds.size(); bounds.push_back(cellBounds[c]); }
            const std::size_t firstRoom = bounds.size();
            bounds.resize(firstRoom + rooms);
            for (std::size_t c = 0; c < cellBounds.size(); ++c)
                if (roomOf[c] != SIZE_MAX) { remap[c] = firstRoom + roomOf[c]; bounds[remap[c]].extend(cellBounds[c]); }
            for (auto &entry : ids) entry.second = remap[entry.second];
            Sys_Printf("%9zu sky rooms merged into %zu visibility cells (%zu cells before)\n", rooms, rooms, cellBounds.size());
            cellBounds = std::move(bounds);
        }
    }
    B::cells_stub.resize(cellBounds.size());
    B::cellBSPNodes_stub.resize(1);
    std::function<void(const node_t *, std::size_t)> emitTree = [&](const node_t *node, std::size_t index) {
        if (node->planenum == PLANENUM_LEAF) B::cellBSPNodes_stub[index] = {-1, static_cast<uint32_t>(ids.at(node))};
        else {
            const uint32_t first = B::cellBSPNodes_stub.size();
            B::cellBSPNodes_stub.resize(first + 2);
            B::cellBSPNodes_stub[index] = {static_cast<int32_t>(PortalPlane(mapplanes[node->planenum].plane)), first};
            emitTree(node->children[0], first); emitTree(node->children[1], first + 1);
        }
    };
    emitTree(tree.headnode, 0);
    std::vector<std::vector<Titanfall::Portal_t>> outgoing(cellBounds.size());
    std::unordered_set<const portal_t *> visited;
    for (auto *leaf : leaves) for (const portal_t *p = leaf->portals; p;) {
        const int side = p->nodes[1] == leaf;
        const portal_t *next = p->next[side];
        if (p->onnode && p->winding.size() >= 3 && visited.insert(p).second) {
            const bool free0 = !p->nodes[0]->opaque, free1 = !p->nodes[1]->opaque;
            // The split plane's flags come from one face on it; a plane shared by
            // a solid ceiling and a sky ceiling may carry the solid one's. Also
            // accept the sky brush filtered into the opaque leaf behind the portal.
            const auto skyLeaf = [](const node_t *leaf) {
                for (const brush_t &b : leaf->brushlist) if (b.compileFlags & C_SKY) return true;
                return false;
            };
            const bool sky = (p->compileFlags & C_SKY) ||
                             (free0 != free1 && skyLeaf(free0 ? p->nodes[1] : p->nodes[0]));
            const bool regular = free0 && free1 && ids.at(p->nodes[0]) != ids.at(p->nodes[1]);
            const bool aperture = sky && (free0 != free1);
            if (regular || aperture) {
                auto portal = geometry.Polygon(p->winding, p->plane.plane);
                for (int from = 0; from < 2; ++from) if (!p->nodes[from]->opaque) {
                    portal.isReversed = from;
                    const bool destinationOpaque = p->nodes[1 - from]->opaque;
                    portal.type = destinationOpaque ? 1 : 0;
                    portal.cell = destinationOpaque ? cellBounds.size() + 1 : ids.at(p->nodes[1 - from]);
                    outgoing[ids.at(p->nodes[from])].push_back(portal);
                }
            }
        }
        p = next;
    }
    for (std::size_t i = 0; i < cellBounds.size(); ++i) {
        if (B::portals_stub.size() + outgoing[i].size() > 65535) CellError("Portal record count exceeds 16 bits");
        Titanfall::Cell_t cell = ZeroedRecord<Titanfall::Cell_t>();
        cell.firstPortal = B::portals_stub.size(); cell.portalCount = outgoing[i].size();
        cell.flags = 1; cell.leafWaterData = -1;
        for (const auto &p : outgoing[i]) { if (p.type == 1) cell.flags |= 4; B::portals_stub.push_back(p); }
        B::cells_stub[i] = cell;
    }
    geometry.Finish();
    // Each object goes to every non-opaque cell its bounds overlap.
    // Opaque leaves share one cell (CollapseVisibilityCells).
    g_solidCell = -1;
    for (const node_t *leaf : leaves)
        if (leaf->opaque) { g_solidCell = static_cast<long long>(ids.at(leaf)); break; }
    cellObjects.assign(cellBounds.size(), {});
    std::function<void(const node_t *, std::size_t)> distribute = [&](const node_t *node, std::size_t object) {
        if (node->planenum == PLANENUM_LEAF) {
            if (!node->opaque) cellObjects[ids.at(node)].push_back(object);
            return;
        }
        const MinMax &box = objects[object];
        const auto &plane = mapplanes[node->planenum].plane;
        const Vector3 center = (box.mins + box.maxs) * 0.5f;
        const Vector3 extent = (box.maxs - box.mins) * 0.5f;
        const double d = vector3_dot(center, plane.normal()) - plane.dist();
        double radius = 0;
        for (int a = 0; a < 3; ++a) radius += std::abs(plane.normal()[a] * extent[a]);
        if (d + radius >= -0.01) distribute(node->children[0], object);
        if (d - radius <= 0.01) distribute(node->children[1], object);
    };
    for (std::size_t i = 0; i < objects.size(); ++i) distribute(tree.headnode, i);
    for (auto &list : cellObjects) {
        std::sort(list.begin(), list.end());
        list.erase(std::unique(list.begin(), list.end()), list.end());
    }
    Sys_Printf("%9zu visibility cells from %zu BSP leaves, %zu directed portals, %zu portal edges\n",
               cellBounds.size(), leaves.size(), B::portals_stub.size(), B::portalEdges_stub.size() / 2);
    FreeTree(tree);
}


/*
    Cell flag 0x2 marks a 3D skybox cell: retail TF1 Angel City and Colony
    flag exactly the cells holding their sky_cameras (value 3, the last two
    cells), and no others. Without it R1Delta draws only the 2D sky.
*/
static void MarkSkyCameraCells() {
    const auto &nodes = B::cellBSPNodes_stub;
    for (const entity_t &e : entities) {
        if (!e.classname_is("sky_camera")) continue;
        Vector3 origin;
        if (!e.read_keyvalue(origin, "origin")) continue;
        std::size_t n = 0;
        while (n < nodes.size() && nodes[n].plane >= 0) {
            const Plane3f &p = B::planes[nodes[n].plane];
            n = p.a * origin.x() + p.b * origin.y() + p.c * origin.z() - p.d >= 0 ? nodes[n].child : nodes[n].child + 1;
        }
        if (n >= nodes.size() || nodes[n].child >= B::cells_stub.size()) continue;
        Titanfall::Cell_t &cell = B::cells_stub[nodes[n].child];
        if (B::cells_stub.size() == 1) {
            Sys_Warning("sky_camera at (%g %g %g): a 3D skybox needs its own visibility cell, and this map "
                        "has only one; allow cells (_viewportals) and seal the sky room\n", origin.x(), origin.y(), origin.z());
            continue;
        }
        cell.flags |= 2;
        Sys_Printf("%9s sky_camera '%s' in visibility cell %u\n", "", e.valueForKey("targetname"), nodes[n].child);
    }
}

// Drops a partly built automatic cell graph.
static void OneCell(const CellLimit &limit, std::size_t planeCount) {
    ClearPortals();
    B::planes.resize(planeCount);
    g_cellsOptional = g_multiCell = false;
    Sys_Printf("  one visibility cell: %s\n", limit.what());
}

/*
    PrepareVisibilityCells()
    Retail maps have many visibility cells, so Titanfall 1 and 2 maps get them whenever
    their structural brushes allow it. Worldspawn "_viewportals" "0" keeps one cell; "1"
    requires cells and stops the compile when they can't be built. Without the key, maps
    that can't have them (no brushes, or a graph over a native limit, as blocky voxel maps
    need) fall back to one cell. So do recovered maps (decompile_bsp.py): they draw an
    imported mesh, and their brushes are rough collision that parts of the mesh lie inside,
    so as walls they hid floors and the sky (mp_lf_stacks in Northstar). Runs before the
    world is meshed.
*/
bool Titanfall2::PrepareVisibilityCells(const entity_t &world) {
    const bool chosen = world.valueForKey("_viewportals")[0] != 0;
    const bool split = !world.intForKey("_vis_nosplit");
    g_multiCell = !chosen || world.intForKey("_viewportals");
    if (!g_multiCell || (chosen && !split)) return false;
    if (!chosen && world.valueForKey("_remap_mesh")[0]) {
        g_multiCell = false;
        Sys_Printf("  one visibility cell: the brushes are a recovered map's collision, not its visible walls\n");
        return false;
    }
    if (!chosen) {
        // Only opaque structural brushes divide space.
        const bool structural = std::any_of(world.brushes.begin(), world.brushes.end(), [](const brush_t &brush) {
            int contents = 0, flags = 0;
            for (const side_t &side : brush.sides) {
                if (side.shaderInfo) contents |= side.shaderInfo->contentFlags;
                flags |= side.compileFlags;
            }
            return !(flags & C_DETAIL) && !(contents & CONTENTS_DETAIL)
                && ((flags & C_SKY) || (!(flags & C_TRANSLUCENT) && (contents & CONTENTS_SOLID)));
        });
        if (!structural) {
            g_multiCell = false;
            Sys_Printf("  one visibility cell: the map has no structural brushes\n");
            return false;
        }
    }
    std::vector<std::vector<std::size_t>> cellObjects;
    std::vector<MinMax> cellBounds;
    const std::size_t planeCount = B::planes.size();
    g_cellsOptional = !chosen;
    try {
        BuildVisibilityCells(world, {}, cellObjects, cellBounds);
    }
    catch (const CellLimit &limit) {
        OneCell(limit, planeCount);
        return false;
    }
    g_cellsOptional = false;
    if (!split) B::planes.resize(planeCount);
    return split;
}

static void EmitCells(const entity_t &world);

void Titanfall2::EmitVisibility(const entity_t &world) {
    ClearPortals();
    if (g_multiCell) {
        const std::size_t planeCount = B::planes.size();
        g_cellsOptional = !world.valueForKey("_viewportals")[0];
        try {
            EmitCells(world);
            g_cellsOptional = false;
            return;
        }
        catch (const CellLimit &limit) {
            // The world mesh is already split along the cells, which one cell can hold too.
            OneCell(limit, planeCount);
            B::cellAABBNodes.clear(); B::objReferences.clear(); B::objReferenceBounds.clear();
        }
    }
    PortalGeometry geometry;
    // One actual cell, no fabricated portal quad. Sky apertures come from authored
    // sky brush faces.
    B::cellBSPNodes_stub.push_back({-1, 0});
    Titanfall::Cell_t cell{0, 0, 1, -1};
    for (const brush_t &brush : world.brushes) for (const side_t &side : brush.sides) {
        if (side.bevel || side.winding.size() < 3 || !(side.compileFlags & C_SKY)) continue;
        auto portal = geometry.Polygon(side.winding, mapplanes[side.planenum].plane);
        portal.type = 1; portal.cell = 2;
        B::portals_stub.push_back(portal);
    }
    if (B::portals_stub.size() > 65535) Error("Sky portal count exceeds 16 bits");
    cell.portalCount = B::portals_stub.size();
    if (cell.portalCount) cell.flags |= 4;
    B::cells_stub.push_back(cell);
    MarkSkyCameraCells();  // warns: a single cell can't hold a 3D sky
    Titanfall::EmitVisTree();
    geometry.Finish();
}

static void EmitCells(const entity_t &world) {
    std::vector<MinMax> boxes;
    for (const auto &ref : Shared::visRefs) boxes.push_back(ref.minmax);
    std::vector<std::vector<std::size_t>> cellObjects;
    std::vector<MinMax> cellBounds;
    Titanfall2::BuildVisibilityCells(world, boxes, cellObjects, cellBounds);
    MarkSkyCameraCells();
    // One access root per cell, followed by each root's geometric child tree.
    // World meshes split along the cells (Shared::splitFaceByCells) belong to
    // their own cell only, as retail meshes mostly do; portals make them visible
    // from elsewhere. Other references go to every cell they overlap.
    std::vector<std::vector<Shared::visRef_t>> references(cellBounds.size());
    auto ownCell = [&](const Shared::visRef_t &ref) {
        return ref.cellKey >= 0 && static_cast<std::size_t>(ref.cellKey) < cellBounds.size() ? ref.cellKey : -1;
    };
    for (std::size_t i = 0; i < cellBounds.size(); ++i)
        for (std::size_t object : cellObjects[i])
            if (ownCell(Shared::visRefs[object]) < 0) references[i].push_back(Shared::visRefs[object]);
    for (const Shared::visRef_t &ref : Shared::visRefs)
        if (const int cell = ownCell(ref); cell >= 0) references[cell].push_back(ref);
    B::cellAABBNodes.clear(); B::cellAABBNodes.resize(cellBounds.size());
    B::cellBounds = cellBounds;
    B::objReferences.clear(); B::objReferenceBounds.clear();
    for (std::size_t i = 0; i < cellBounds.size(); ++i) {
        auto& refs = references[i];
        std::sort(refs.begin(), refs.end(), [](const auto& a, const auto& b) { return a.index < b.index; });
        refs.erase(std::unique(refs.begin(), refs.end(), [](const auto& a, const auto& b) { return a.index == b.index; }), refs.end());
        const auto access = Shared::MakeVisTree(std::move(references[i]), 1e30f);
        // The renderer frustum-culls each access node by its bounds before its
        // references, and retail roots enclose every object they reference
        // (Angel City, Relic: no exceptions). Referenced meshes often reach
        // outside the cell, so a root must cover them as well as the cell.
        MinMax rootBounds = cellBounds[i];
        if (access.minmax.mins.x() <= access.minmax.maxs.x()) rootBounds.extend(access.minmax);
        WriteAccessNode(access, i, rootBounds);
    }
}
