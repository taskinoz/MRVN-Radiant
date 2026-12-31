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
#include <cstring>
#include <functional>
#include <numeric>
#include <queue>
#include <string>
#include <map>
#include <set>
#include <sstream>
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

// Report a leak: the shortest way from a player spawn to the outside of the world. Maps for
// Respawn's games skip ProcessWorldModel and its flood test, so this is their only one.
// `occupied` is the distance in leaves plus one, as LeakFile expects for its point file.
void ReportLeak(tree_t &tree) {
    static bool done = false;  // the cells can be built twice
    if (done) return;
    done = true;
    std::queue<node_t *> open;
    for (const entity_t &e : entities) {
        if (!e.brushes.empty() || e.patches) continue;
        if (!e.classname_is("info_player_start") && !striEqualPrefix(e.classname(), "info_spawnpoint_")) continue;
        Vector3 origin;
        if (!e.read_keyvalue(origin, "origin")) continue;
        origin.z() += 1;  // off the floor
        node_t *node = tree.headnode;
        while (node->planenum != PLANENUM_LEAF) {
            const auto &plane = mapplanes[node->planenum].plane;
            node = node->children[vector3_dot(origin, plane.normal()) - plane.dist() >= 0 ? 0 : 1];
        }
        if (node->opaque || node->occupied) continue;
        node->occupied = 1; node->occupant = &e;
        open.push(node);
    }
    while (!open.empty()) {
        node_t *leaf = open.front(); open.pop();
        for (const portal_t *p = leaf->portals; p;) {
            const int side = p->nodes[1] == leaf;
            node_t *other = p->nodes[1 - side];
            if (other == &tree.outside_node) {
                other->occupied = leaf->occupied + 1;
                const Vector3 exit = WindingCenter(p->winding);
                Leak_feedback(tree);
                Sys_Warning("A player spawn sees out of the world near ( %g %g %g ). Load the point file in the editor and close the hole\n",
                            exit.x(), exit.y(), exit.z());
                return;
            }
            if (!other->opaque && !other->occupied) { other->occupied = leaf->occupied + 1; open.push(other); }
            p = p->next[side];
        }
    }
}

// The open leaves connected to the one at `point`, and whether they reach the outside of the world.
std::vector<const node_t *> OpenRegion(const tree_t &tree, const Vector3 &point, bool *outside) {
    const node_t *node = tree.headnode;
    while (node->planenum != PLANENUM_LEAF) {
        const auto &plane = mapplanes[node->planenum].plane;
        node = node->children[vector3_dot(point, plane.normal()) - plane.dist() >= 0 ? 0 : 1];
    }
    if (node->opaque) return {};
    std::vector<const node_t *> region{node};
    std::unordered_set<const node_t *> seen{node};
    for (std::size_t i = 0; i < region.size(); ++i)
        for (const portal_t *p = region[i]->portals; p;) {
            const int side = p->nodes[1] == region[i];
            const node_t *other = p->nodes[1 - side];
            if (other == &tree.outside_node) *outside = true;
            else if (!other->opaque && seen.insert(other).second) region.push_back(other);
            p = p->next[side];
        }
    return region;
}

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
    // The client's clipper knows corners by their index. Two cuts give the same corner a
    // little apart, and nearly equal edges then make it lose what is behind an opening.
    // Eight retail TF1 maps have no two corners closer than 0.0118 units; ours were 0.0002.
    static constexpr double Weld = 0.02;
    std::map<Key, std::vector<uint16_t>> points;  // by cubes of Weld units
    std::map<Pair, uint16_t> edges;
    std::vector<std::vector<int16_t>> incident{1};

    uint16_t Vertex(const Vector3 &p) {
        std::array<long long, 3> cube;
        for (int k = 0; k < 3; ++k) cube[k] = std::floor(p[k] / Weld);
        double nearest = Weld;
        int same = -1;
        for (int i = 0; i < 27; ++i) {
            const auto found = points.find(Key{cube[0] + i % 3 - 1, cube[1] + i / 3 % 3 - 1, cube[2] + i / 9 - 1});
            if (found == points.end()) continue;
            for (const uint16_t id : found->second) {
                const double distance = vector3_length(B::portalVertices_stub[id] - p);
                if (distance < nearest) { nearest = distance; same = id; }
            }
        }
        if (same >= 0) return same;
        if (B::portalVertices_stub.size() > 32767) CellError("Portal vertex index exceeds signed intersection field");
        const uint16_t id = B::portalVertices_stub.size();
        B::portalVertices_stub.push_back(p);
        incident.emplace_back();
        points[Key{cube[0], cube[1], cube[2]}].push_back(id);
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

    // A sliver that welding leaves without an area gives a polygon of no corners.
    template<class Winding>
    Titanfall::Portal_t Polygon(const Winding &winding, const Plane3f &plane) {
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
        std::vector<uint16_t> vertices;
        for (const auto &p : points) {
            const uint16_t v = Vertex(p);
            if (vertices.empty() || (vertices.back() != v && vertices.front() != v)) vertices.push_back(v);
        }
        if (vertices.size() < 3) return out;
        out.refCount = vertices.size();
        if (B::portalVertexReferences_stub.size() + points.size() > 65535) CellError("Portal reference offset exceeds 16 bits");
        out.firstRef = B::portalVertexReferences_stub.size();
        out.plane = PortalPlane(plane);
        for (std::size_t i = 0; i < vertices.size(); ++i) {
            const auto previous = vertices[(i + vertices.size() - 1) % vertices.size()];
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
// With `acrossWalls` a merged subtree may hold leaves that only connect outside it, such
// as the rooms on both sides of a wall. It is still convex, so the order holds; the engine
// then draws both rooms when it sees one. Separate regions (a sky room) never merge.
std::vector<MinMax> CollapseVisibilityCells(node_t *headnode, const std::vector<node_t *>& leaves,
                                           std::unordered_map<const node_t *, std::size_t>& ids,
                                           std::size_t maxCells, bool acrossWalls, const MinMax &world) {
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
    struct Info { node_t *node; std::size_t lo, hi; bool connected, guarded, solid; double volume; int left, right; bool sameRegion; };
    std::vector<Info> info;
    // The region of open space each leaf is in, over the whole map.
    std::vector<std::size_t> region(count, SIZE_MAX);
    for (std::size_t first = 0, regions = 0; first < count; ++first) {
        if (leaves[first]->opaque || region[first] != SIZE_MAX) continue;
        std::vector<std::size_t> stack{first};
        region[first] = regions;
        while (!stack.empty()) {
            const std::size_t i = stack.back(); stack.pop_back();
            for (const Edge &e : edges[i])
                if (region[e.other] == SIZE_MAX) { region[e.other] = regions; stack.push_back(e.other); }
        }
        ++regions;
    }
    std::vector<std::size_t> parent(count);
    std::iota(parent.begin(), parent.end(), std::size_t{0});
    const std::function<std::size_t(std::size_t)> find = [&](std::size_t x) {
        while (parent[x] != x) { parent[x] = parent[parent[x]]; x = parent[x]; }
        return x;
    };
    std::size_t next = 0;
    const std::function<int(node_t *)> walk = [&](node_t *node) -> int {
        Info here{node, next, next, true, false, false, 0, -1, -1, true};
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
            std::size_t only = SIZE_MAX;
            for (std::size_t i = here.lo; i < here.hi && here.sameRegion; ++i) {
                if (leaves[i]->opaque) continue;
                if (only == SIZE_MAX) only = region[i];
                else here.sameRegion = region[i] == only;
            }
        }
        // Only the part inside the brushes' bounds: the tree also covers the objects, which the
        // pass that splits the meshes doesn't know yet, and both passes must merge alike.
        here.volume = 1;
        for (int a = 0; a < 3; ++a)
            here.volume *= std::max(0.f, std::min(node->minmax.maxs[a], world.maxs[a]) - std::max(node->minmax.mins[a], world.mins[a]));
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
    std::vector<int> above(info.size(), -1);
    for (std::size_t i = 0; i < info.size(); ++i)
        if (info[i].left >= 0) above[info[i].left] = above[info[i].right] = int(i);
    using Candidate = std::pair<double, int>;  // volume, index
    std::priority_queue<Candidate, std::vector<Candidate>, std::greater<Candidate>> candidates;
    std::vector<char> queued(info.size(), 0);
    const auto consider = [&](int i) {
        const Info &n = info[i];
        if (queued[i] || collapsed[i] || n.left < 0 || n.guarded || !(acrossWalls ? n.sameRegion : n.connected)) return;
        if (units[n.left] != 1 || units[n.right] != 1) return;
        queued[i] = 1;
        candidates.emplace(n.volume, i);
    };
    for (std::size_t i = 0; i < info.size(); ++i) consider(int(i));
    while (cells > maxCells) {
        if (candidates.empty()) return {};  // the caller merges across walls or treats more small brushes as detail
        const int best = candidates.top().second;
        candidates.pop();
        collapsed[best] = 1;
        cells -= 1;
        units[best] = 1;
        // Carry the reduced unit count up the tree.
        for (int i = above[best]; i >= 0; i = above[i]) { units[i] -= 1; consider(i); }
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

// An opening between two cells, or from one cell to the sky (the solid side is not open).
struct Opening {
    std::vector<DoubleVector3> points;
    Plane3f plane;
    std::array<std::size_t, 2> cell;  // in front of and behind the plane; SIZE_MAX when solid
};

double PolygonArea(const std::vector<DoubleVector3> &points) {
    DoubleVector3 area(0, 0, 0);
    for (std::size_t i = 1; i + 1 < points.size(); ++i)
        area += vector3_cross(points[i] - points[0], points[i + 1] - points[0]);
    return vector3_length(area) * 0.5;
}

// The convex hull of coplanar points, without points along its sides.
std::vector<DoubleVector3> ConvexHull(std::vector<DoubleVector3> points, const Plane3f &plane) {
    int drop = 0;
    for (int k = 1; k < 3; ++k) if (std::abs(plane.normal()[k]) > std::abs(plane.normal()[drop])) drop = k;
    const int u = (drop + 1) % 3, v = (drop + 2) % 3;
    std::sort(points.begin(), points.end(), [u, v](const DoubleVector3 &a, const DoubleVector3 &b) {
        return a[u] != b[u] ? a[u] < b[u] : a[v] < b[v];
    });
    std::vector<DoubleVector3> hull;
    const auto chain = [&](auto begin, auto end) {
        const std::size_t base = hull.size();
        for (auto it = begin; it != end; ++it) {
            while (hull.size() >= base + 2) {
                const DoubleVector3 &a = hull[hull.size() - 2], &b = hull.back();
                const double du = (*it)[u] - a[u], dv = (*it)[v] - a[v];
                const double cross = (b[u] - a[u]) * dv - (b[v] - a[v]) * du;
                if (cross > 0.01 * std::sqrt(du * du + dv * dv)) break;
                hull.pop_back();
            }
            hull.push_back(*it);
        }
        hull.pop_back();
    };
    chain(points.begin(), points.end());
    chain(points.rbegin(), points.rend());
    return hull;
}

// The BSP cuts one opening into many pieces. Join pieces that make up a convex polygon.
// With `around`, one opening goes around all pieces in the same plane between the same two
// cells, such as the windows of a wall. That can only show more, never less.
std::vector<Opening> JoinOpenings(const std::vector<Opening> &pieces, bool around) {
    using Group = std::tuple<float, float, float, float, std::size_t, std::size_t>;
    std::map<Group, std::vector<Opening>> groups;
    for (const Opening &piece : pieces) {
        Opening opening = piece;
        opening.points = ConvexHull(piece.points, piece.plane);
        if (opening.points.size() < 3) opening.points = piece.points;
        groups[{piece.plane.a, piece.plane.b, piece.plane.c, piece.plane.d, piece.cell[0], piece.cell[1]}].push_back(std::move(opening));
    }
    std::vector<Opening> out;
    for (auto &[key, list] : groups) {
        if (around && list.size() > 1) {
            std::vector<DoubleVector3> all;
            for (const Opening &opening : list) all.insert(all.end(), opening.points.begin(), opening.points.end());
            all = ConvexHull(std::move(all), list[0].plane);
            if (all.size() >= 3) { list.resize(1); list[0].points = std::move(all); }
        }
        for (bool joined = true; joined;) {
            joined = false;
            for (std::size_t i = 0; i < list.size(); ++i) {
                for (std::size_t j = i + 1; j < list.size();) {
                    std::vector<DoubleVector3> both = list[i].points;
                    both.insert(both.end(), list[j].points.begin(), list[j].points.end());
                    both = ConvexHull(std::move(both), list[i].plane);
                    const double sum = PolygonArea(list[i].points) + PolygonArea(list[j].points);
                    if (both.size() < 3 || PolygonArea(both) > sum * 1.00001 + 0.01) { ++j; continue; }
                    list[i].points = std::move(both);
                    list.erase(list.begin() + j);
                    joined = true;
                }
            }
        }
        out.insert(out.end(), list.begin(), list.end());
    }
    return out;
}

// The client keeps the view through each open portal in one pool of 4,092 blocks of 64
// bytes (TFO client.dll 0x5e7710, TF2 0x2e71b4) until the cell behind it is drawn. A portal
// that finds the pool full is skipped with all that is behind it: a town lost buildings and
// sky. Views gain corners as cells pass them on, so the openings of a map must take less.
// Measured in TFO on that town, seen from above: openings of 4,000 blocks overflow the pool,
// 2,000 fill it to 2,568 and 1,000 to 855. Retail Angel City, Rise and Boneyard reach 1,642.
constexpr std::size_t ViewPoolBlocks = 2000, MostViewBlocks = 2500;

// The BSP that cells are made from is first cut on this grid. The render grid of 1,024 units
// split open air into boxes that could only merge after the rooms below them had.
constexpr int VisibilityGrid = 4096;

std::size_t ViewBlocks(const std::vector<Opening> &openings) {
    std::size_t blocks = 0;
    for (const Opening &opening : openings) blocks += (20 * (opening.points.size() + 2) + 71) / 64;
    return blocks;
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
    std::unordered_map<const node_t *, std::size_t> ids, leafIds;
    const float requested = world.floatForKey("_vis_detail");
    if (world.valueForKey("_vis_structural_prefix")[0])
        Sys_Printf("Visibility structural prefix: %s\n", world.valueForKey("_vis_structural_prefix"));
    std::vector<float> thresholds{requested};
    for (float step : {16.f, 24.f, 32.f, 48.f, 64.f, 96.f, 128.f, 192.f, 256.f, 384.f, 512.f})
        if (step > requested) thresholds.push_back(step);
    // Maps of many rooms, such as a town, don't fit even then: merge across walls instead,
    // which keeps the walls as occluders.
    // Voxel maps don't fit even at the coarsest step. When cells are optional, find that
    // out before trying the steps between.
    const bool probe = g_cellsOptional && thresholds.size() > 2;
    if (probe) thresholds.insert(thresholds.begin() + 1, thresholds.back());
    const std::size_t acrossWalls = thresholds.size();  // attempts from here on
    MinMax brushBounds;
    std::vector<MinMax> skyRooms;  // the open space around each sky_camera
    for (float step : {requested, 64.f, 512.f})
        if (step >= requested) thresholds.push_back(step);
    for (std::size_t attempt = 0; attempt < thresholds.size(); ++attempt) {
        const float visDetail = thresholds[attempt];
        if (attempt) {
            FreeTree(tree);
            structural.brushes.clear(); leaves.clear(); ids.clear();
        }
        for (const auto &source : world.brushes) {
            // A recovered scene may supply a separate conservative set of
            // visibility walls. Render/collision brushes remain in their native
            // lumps, but must not subdivide the structural portal tree.
            const char *visibilityPrefix = world.valueForKey("_vis_structural_prefix");
            if (visibilityPrefix[0] && std::none_of(source.sides.begin(), source.sides.end(),
                [&](const auto &side) {
                    return side.shaderInfo && std::strncmp(side.shaderInfo->shader.c_str(),
                        visibilityPrefix, std::strlen(visibilityPrefix)) == 0;
                })) continue;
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
            // The walls of a sky room stay: without one its cell becomes the space around the map.
            if (dims[1] < visDetail && std::none_of(skyRooms.begin(), skyRooms.end(), [&](const MinMax &room) {
                    return room.test(source.minmax); }))
                brush.detail = true;
            // Sky always bounds a cell (it becomes a sky aperture), even when its
            // editor shader is see-through: Apex's tools/toolsskybox is %trans.
            brush.opaque = (flags & C_SKY) || (!(flags & C_TRANSLUCENT) && (contents & CONTENTS_SOLID));
            brush.compileFlags = flags;
        }
        if (world.valueForKey("_vis_structural_prefix")[0])
            Sys_Printf("%9zu explicit visibility brushes\n", structural.brushes.size());
        facelist_t faces = MakeStructuralBSPFaceList(structural.brushes);
        if (faces.empty()) CellError("_viewportals requires structural world brushes");
        // Cells never span a water surface, so split along those first: a surface split
        // late would keep every subtree around the water from merging.
        std::unordered_set<int> surfaces;
        for (const brush_t &brush : structural.brushes) for (const side_t &side : brush.sides)
            if (side.shaderInfo && (side.shaderInfo->contentFlags & (CONTENTS_WATER | CONTENTS_SLIME))
                && !side.winding.empty() && std::abs(mapplanes[side.planenum].plane.c) > 0.7)
                surfaces.insert(side.planenum & ~1);
        for (face_t &face : faces) if (surfaces.count(face.planenum)) face.priority += 1000;
        const std::array<int, 3> grid{blockSize[0], blockSize[1], blockSize[2]};
        std::fill(blockSize, blockSize + 3, VisibilityGrid);
        // Respawn bypasses ProcessWorldModel, which normally applies this key.
        // Leaving the default 1024 grid forces thousands of artificial regions
        // in large recovered scenes, even with very few structural walls.
        if (world.valueForKey("_blocksize")[0]) {
            int sizes[3]{};
            const int count = std::sscanf(world.valueForKey("_blocksize"), "%d %d %d", &sizes[0], &sizes[1], &sizes[2]);
            if (count < 1) Error("Invalid visibility _blocksize");
            for (int axis = 0; axis < 3; ++axis) {
                const int size = count == 3 ? sizes[axis] : sizes[0];
                if (size < 0) Error("Visibility _blocksize must be nonnegative");
                blockSize[axis] = size;
            }
        }
        tree = FaceBSP(faces);
        std::copy(grid.begin(), grid.end(), blockSize);
        brushBounds = tree.minmax;
        for (const MinMax &box : objects) tree.minmax.extend(box);
        MakeTreePortals(tree);
        FilterStructuralBrushesIntoTree(structural, tree);
        std::function<void(node_t *)> collect = [&](node_t *node) {
            if (node->planenum == PLANENUM_LEAF) {
                ids.emplace(node, leaves.size()); leaves.push_back(node);
            } else { collect(node->children[0]); collect(node->children[1]); }
        };
        collect(tree.headnode);
        if (!attempt) {  // later attempts turn thin brushes into detail
            ReportLeak(tree);
            for (const entity_t &e : entities) {
                Vector3 origin;
                if (!e.classname_is("sky_camera") || !e.read_keyvalue(origin, "origin")) continue;
                bool outside = false;
                MinMax room;
                for (const node_t *leaf : OpenRegion(tree, origin, &outside)) room.extend(leaf->minmax);
                if (outside || !room.valid()) continue;
                room.mins -= Vector3(1); room.maxs += Vector3(1);
                skyRooms.push_back(room);
            }
        }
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
        leafIds = ids;
        // Two sentinel cells occupy the last two bits of the native fixed masks.
        cellBounds = CollapseVisibilityCells(tree.headnode, leaves, ids, Respawn::MaxVisibilityCells,
                                             attempt >= acrossWalls, brushBounds);
        if (probe && attempt == 1) {
            if (cellBounds.empty()) { attempt = acrossWalls - 1; continue; }
            cellBounds.clear();
            continue;
        }
        if (!cellBounds.empty()) {
            if (attempt >= acrossWalls)
                Sys_Printf("  visibility cells merged across walls to fit the native budget\n");
            if (visDetail > requested)
                Sys_Warning("Visibility cells fit the native budget only with brushes thinner than %g units in two axes as detail "
                            "(worldspawn \"_vis_detail\" %g)\n", visDetail, visDetail);
            break;
        }
    }
    if (cellBounds.empty())
        CellError("Visibility needs more than " + std::to_string(Respawn::MaxVisibilityCells) + " cells even with brushes under "
                  + std::to_string(static_cast<int>(thresholds.back())) + " units as detail; mark small brushes detail");
    std::vector<Opening> openings;
    std::size_t cellLimit = 0, tooFew = 4;
    for (;;) {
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
    std::vector<Opening> pieces;
    std::unordered_set<const portal_t *> visited;
    for (auto *leaf : leaves) for (const portal_t *p = leaf->portals; p; p = p->next[p->nodes[1] == leaf]) {
        if (!p->onnode || p->winding.size() < 3 || !visited.insert(p).second) continue;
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
        if (!regular && !(sky && free0 != free1)) continue;
        pieces.push_back({{p->winding.begin(), p->winding.end()}, Plane3f(p->plane.plane),
                          {free0 ? ids.at(p->nodes[0]) : SIZE_MAX, free1 ? ids.at(p->nodes[1]) : SIZE_MAX}});
    }
    openings = JoinOpenings(pieces, false);
    std::size_t blocks = ViewBlocks(openings);
    if (blocks > ViewPoolBlocks) {
        openings = JoinOpenings(pieces, true);
        blocks = ViewBlocks(openings);
    }
    // Worldspawn "_vis_cells" asks for fewer cells.
    const std::size_t wanted = std::max(0, world.intForKey("_vis_cells"));
    if (blocks <= ViewPoolBlocks && (!wanted || cellBounds.size() <= wanted)) break;
    // Fewer cells have fewer openings. Hints and water surfaces stop some merges, so
    // `tooFew` cells can be out of reach: then take the fewest there are.
    cellLimit = cellBounds.size() * std::clamp(double(ViewPoolBlocks) / blocks, 0.5, 0.98);
    if (wanted) cellLimit = std::min(cellLimit, wanted);
    const auto reached = ids;
    std::vector<MinMax> fewer;
    while (true) {
        if (cellLimit <= tooFew) cellLimit = (tooFew + cellBounds.size()) / 2;
        if (cellLimit <= tooFew) break;
        ids = leafIds;
        fewer = CollapseVisibilityCells(tree.headnode, leaves, ids, cellLimit, true, brushBounds);
        if (!fewer.empty()) break;
        tooFew = cellLimit;
    }
    if (fewer.empty()) {
        if (blocks > MostViewBlocks) {
            const char *problem = "Visibility cells have more openings than the engine may be able to follow in one view";
            if (g_cellsOptional) CellError(problem);
            Sys_Warning("%s: parts of the map can vanish in open views\n", problem);
        }
        ids = reached;
        break;
    }
    cellBounds = std::move(fewer);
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
    for (const Opening &opening : openings) {
        auto portal = geometry.Polygon(opening.points, opening.plane);
        if (!portal.refCount) continue;
        for (int from = 0; from < 2; ++from) if (opening.cell[from] != SIZE_MAX) {
            const bool sky = opening.cell[1 - from] == SIZE_MAX;
            portal.isReversed = from;
            portal.type = sky ? 1 : 0;
            portal.cell = sky ? cellBounds.size() + 1 : opening.cell[1 - from];
            outgoing[opening.cell[from]].push_back(portal);
        }
    }
    for (std::size_t i = 0; i < cellBounds.size(); ++i) {
        if (B::portals_stub.size() + outgoing[i].size() > 65535) CellError("Portal record count exceeds 16 bits");
        Titanfall::Cell_t cell = ZeroedRecord<Titanfall::Cell_t>();
        cell.firstPortal = B::portals_stub.size(); cell.portalCount = outgoing[i].size();
        cell.leafWaterData = -1;
        for (const auto &p : outgoing[i]) { if (p.type == 1) cell.flags |= Titanfall::CellSky; B::portals_stub.push_back(p); }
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


// The cell an entity stands in, or nullptr.
static Titanfall::Cell_t *CellOf(const entity_t &e) {
    const auto &nodes = B::cellBSPNodes_stub;
    Vector3 origin;
    if (!e.read_keyvalue(origin, "origin")) return nullptr;
    std::size_t n = 0;
    while (n < nodes.size() && nodes[n].plane >= 0) {
        const Plane3f &p = B::planes[nodes[n].plane];
        n = p.a * origin.x() + p.b * origin.y() + p.c * origin.z() - p.d >= 0 ? nodes[n].child : nodes[n].child + 1;
    }
    return n < nodes.size() && nodes[n].child < B::cells_stub.size() ? &B::cells_stub[nodes[n].child] : nullptr;
}

/*
    Retail sets CellBackdrop on rooms that see only sky and connect to nothing: dropship
    intro scenery, TF2's menu stage. Not where players spawn: from such a cell the game
    draws no cloud shadows (light_environment "cloudmask") and no func_occluder.
*/
static void MarkBackdropCells() {
    std::vector<const Titanfall::Cell_t *> played;
    for (const entity_t &e : entities)
        if (striEqualPrefix(e.classname(), "info_spawnpoint") || e.classname_is("info_player_start"))
            if (const auto *cell = CellOf(e)) played.push_back(cell);
    if (played.empty()) return;
    for (auto &cell : B::cells_stub) {
        const auto first = B::portals_stub.begin() + cell.firstPortal;
        if (cell.portalCount && std::find(played.begin(), played.end(), &cell) == played.end()
            && std::all_of(first, first + cell.portalCount, [](const auto &p) { return p.type == 1; }))
            cell.flags |= Titanfall::CellBackdrop;
    }
}

/*
    Retail TF1 Angel City and Colony flag exactly the cells holding their
    sky_cameras (value 3, the last two cells) as 3D skybox cells, and no others.
    Without it R1Delta draws only the 2D sky.
*/
static void MarkSkyCameraCells() {
    for (const entity_t &e : entities) {
        if (!e.classname_is("sky_camera")) continue;
        Titanfall::Cell_t *found = CellOf(e);
        if (!found) continue;
        Titanfall::Cell_t &cell = *found;
        if (B::cells_stub.size() == 1) {
            Sys_Warning("sky_camera at (%g %g %g): a 3D skybox needs its own visibility cell, and this map "
                        "has only one; allow cells (_viewportals) and seal the sky room\n",
                        e.vectorForKey("origin").x(), e.vectorForKey("origin").y(), e.vectorForKey("origin").z());
            continue;
        }
        cell.flags = (cell.flags & ~Titanfall::CellBackdrop) | Titanfall::CellSky | Titanfall::CellSkybox;
        Sys_Printf("%9s sky_camera '%s' in visibility cell %d\n", "", e.valueForKey("targetname"), int(found - B::cells_stub.data()));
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
    Retail maps have many visibility cells, so maps (Apex too) get them whenever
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
        Sys_Printf("  one gameplay cell: the brushes are a recovered map's collision, not its visible walls\n");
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

bool Titanfall2::BuildChosenCells(const entity_t &world, const std::vector<MinMax> &objects,
                                  std::vector<std::vector<std::size_t>> &cellObjects, std::vector<MinMax> &cellBounds) {
    if (!g_multiCell) return false;
    const std::size_t planeCount = B::planes.size();
    g_cellsOptional = !world.valueForKey("_viewportals")[0];
    try {
        BuildVisibilityCells(world, objects, cellObjects, cellBounds);
    }
    catch (const CellLimit &limit) {
        OneCell(limit, planeCount);
        return false;
    }
    MarkBackdropCells();
    MarkSkyCameraCells();
    g_cellsOptional = false;
    return true;
}

static void EmitCells(const entity_t &world);

// decompile_bsp keeps only the splits separating sky rooms. Children are
// implicit in breadth-first order, so a MAP cannot introduce a cycle.
static void EmitRecoveredRooms(const entity_t &world, int rooms) {
    if (rooms < 1 || rooms >= int(Respawn::MaxVisibilityCells)) Error("Invalid recovered sky room count");
    auto &nodes = B::cellBSPNodes_stub;
    nodes.resize(1);
    B::cells_stub.resize(rooms + 1, {0, B::cells_stub.front().portalCount, Titanfall::CellSky | Titanfall::CellSkybox, -1});
    for (auto &portal : B::portals_stub) portal.cell = rooms + 2;
    for (std::size_t i = 0; i < nodes.size(); ++i) {
        const std::string key = "_remap_sky_node_" + std::to_string(i);
        std::istringstream input(world.valueForKey(key.c_str()));
        Plane3f p;
        if (input >> p.a >> p.b >> p.c >> p.d) {
            if (!input.eof() || nodes.size() >= 65535 || !std::isfinite(p.d)
                || !(std::abs(p.a*p.a + p.b*p.b + p.c*p.c - 1) < 0.001f))
                Error("Invalid recovered sky plane %s", key.c_str());
            nodes[i] = {static_cast<int32_t>(PortalPlane(p)), static_cast<uint32_t>(nodes.size())};
            nodes.resize(nodes.size() + 2);
        } else {
            std::istringstream leaf(world.valueForKey(key.c_str()));
            uint32_t cell;
            if (!(leaf >> cell) || !leaf.eof() || cell > uint32_t(rooms)) Error("Invalid recovered sky leaf %s", key.c_str());
            nodes[i] = {-1, cell};
        }
    }
    std::vector<std::vector<Shared::visRef_t>> refs(rooms + 1);
    for (const auto &ref : Shared::visRefs) {
        if (ref.cellKey > rooms) Error("Object references missing recovered sky room");
        refs[std::max(0, ref.cellKey)].push_back(ref);
        if (ref.sharedWithWorld && ref.cellKey > 0) refs[0].push_back(ref);
    }
    B::cellAABBNodes.resize(refs.size());
    for (std::size_t i = 0; i < refs.size(); ++i) {
        const auto access = Shared::MakeVisTree(std::move(refs[i]), 1e30f);
        MinMax bounds = access.minmax;
        if (bounds.mins.x() > bounds.maxs.x()) bounds.mins = bounds.maxs = Vector3(0);
        else if (i) {
            bounds.mins = Vector3(-std::numeric_limits<float>::infinity());
            bounds.maxs = Vector3(std::numeric_limits<float>::infinity());
        }
        WriteAccessNode(access, i, bounds);
    }
    Sys_Printf("%9d recovered sky rooms beside one gameplay cell\n", rooms);
}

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
    Titanfall::Cell_t cell{0, 0, Titanfall::CellSky, -1};
    for (const brush_t &brush : world.brushes) for (const side_t &side : brush.sides) {
        if (side.bevel || side.winding.size() < 3 || !(side.compileFlags & C_SKY)) continue;
        auto portal = geometry.Polygon(side.winding, mapplanes[side.planenum].plane);
        portal.type = 1; portal.cell = 2;
        B::portals_stub.push_back(portal);
    }
    if (B::portals_stub.size() > 65535) Error("Sky portal count exceeds 16 bits");
    cell.portalCount = B::portals_stub.size();
    B::cells_stub.push_back(cell);
    if (!world.valueForKey("_viewportals")[0] && world.valueForKey("_remap_mesh")[0] && world.valueForKey("_remap_sky_rooms")[0])
        EmitRecoveredRooms(world, world.intForKey("_remap_sky_rooms"));
    else {
        B::cellBSPNodes_stub.push_back({-1, 0});
        MarkSkyCameraCells();  // warns: a single cell can't hold a 3D sky
        Titanfall::EmitVisTree();
    }
    geometry.Finish();
}

static void EmitCells(const entity_t &world) {
    std::vector<MinMax> boxes;
    for (const auto &ref : Shared::visRefs) boxes.push_back(ref.minmax);
    std::vector<std::vector<std::size_t>> cellObjects;
    std::vector<MinMax> cellBounds;
    Titanfall2::BuildVisibilityCells(world, boxes, cellObjects, cellBounds);
    MarkBackdropCells();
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
