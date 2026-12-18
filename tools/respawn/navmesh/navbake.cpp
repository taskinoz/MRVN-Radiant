// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
/*
    navbake: headless navmesh baker for Titanfall 2 (r2nav, set version 5) and
    Apex Season 3 / R5Flowstate (r5nav, set version 8).

    A shared library (r2navbake, r5navbake) with one call, nb_bake. build_navmesh.py
    decodes the BSP's own collision and hands it over in memory; there is no
    intermediate file. The arrays: 9 floats per triangle (counter-clockwise from its
    walkable side, z up), 9 per blocker (a triangle that only stops jump links, such
    as player clip) and 3 per seed. Ground a seed can walk to is kept, and
    ground it can then jump to if that lies within the bounds of the former (plus
    OutsideMargin). The rest is tagged unlinked and not walkable, so the outside is
    never used; tiles holding nothing else are dropped.

    Recast, Detour and the traverse link search come from Mauler125/r5sdk (zlib
    licence). The line of sight test and the Apex traverse ranges and masks below
    are adapted from its NavEditor (Editor.cpp, zlib licence, altered). Titanfall 2's
    hulls, ranges, masks and polyMap are measured from the retail campaign's files.
*/
#include "Detour/Include/DetourNavMesh.h"
#include "Detour/Include/DetourNavMeshBuilder.h"
#include "Detour/Include/DetourNavMeshQuery.h"
#include "Recast/Include/Recast.h"
#include "Shared/Include/SharedCommon.h"
#include <algorithm>
#include <cfloat>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <numeric>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
// One way of crossing a gap: distance (horizontal in Titanfall 2, straight in Apex),
// elevation and slope limits. "either": one edge overlapping the other is enough.
struct Traverse { int type; float dist[2], elev[2], slope[2]; bool either; };
struct Hull {
    const char *name;
    float radius, height, climb, cell, cellHeight;
    int resolution;               // Apex: cells per tile side
    std::vector<uint32_t> masks;  // traverse types per reachability table
    std::vector<Traverse> traverses;
};
#if DT_NAVMESH_SET_VERSION == 5
// Agent and cell sizes come from the retail files. Traverse limits are the 1st and
// 99th percentiles of their links, pooled over the 11 campaign maps. Types 19 and 20
// repeat 9 and 10 for a few agents and are not made. The masks are checked
// against retail's tables; the small hull's are human, spectre, stalker, frag drone.
const Hull hulls[] = {
    {"small", 16, 72, 12, 8, 2, 1, {0x13F, 0xBFF7E, 0x1BDF7F, 0x1BFFFF}, {
        {1, {8, 125}, {0, 42}, {0, 90}, false}, {2, {32, 140}, {39, 72}, {0, 90}, false},
        {3, {116, 227}, {0, 92}, {0, 90}, false}, {7, {800, 1050}, {0, 93}, {0, 90}, true},
        {8, {28, 171}, {72, 151}, {0, 90}, false}, {9, {19, 276}, {132, 342}, {0, 90}, false},
        {10, {23, 542}, {342, 639}, {0, 90}, false}, {11, {416, 787}, {0, 45}, {0, 90}, true},
        {12, {416, 787}, {48, 597}, {0, 90}, true}, {13, {723, 1017}, {97, 636}, {0, 90}, true},
        {16, {225, 415}, {0, 45}, {0, 90}, false}, {17, {192, 416}, {48, 379}, {0, 90}, true}}},
    {"med_short", 40, 72, 12, 8, 2, 1, {0x1BFFFF}, {
        {1, {8, 167}, {0, 37}, {0, 90}, false}, {2, {38, 173}, {39, 84}, {0, 90}, false},
        {3, {166, 271}, {0, 78}, {0, 90}, false}, {7, {848, 1055}, {0, 93}, {0, 90}, true},
        {8, {71, 234}, {66, 141}, {0, 90}, false}, {9, {57, 282}, {144, 282}, {0, 90}, false},
        {10, {40, 500}, {288, 510}, {0, 90}, false}, {11, {464, 828}, {0, 45}, {0, 90}, true},
        {12, {465, 832}, {48, 491}, {0, 90}, true}, {13, {792, 1015}, {97, 507}, {0, 90}, true},
        {16, {272, 463}, {0, 45}, {0, 90}, false}, {17, {243, 463}, {48, 342}, {0, 90}, true}}},
    {"medium", 48, 150, 15, 8, 2, 1, {0x1BFFFF}, {
        {2, {64, 232}, {0, 195}, {0, 90}, false}, {7, {869, 1024}, {0, 90}, {0, 90}, true},
        {8, {166, 308}, {28, 150}, {0, 90}, false}, {9, {76, 439}, {158, 330}, {0, 90}, false},
        {10, {66, 702}, {338, 636}, {0, 90}, false}, {11, {481, 845}, {0, 45}, {0, 90}, true},
        {12, {481, 847}, {52, 510}, {0, 90}, true}, {13, {792, 1045}, {98, 630}, {0, 90}, true},
        {16, {248, 478}, {0, 45}, {0, 90}, false}, {17, {297, 479}, {52, 270}, {0, 90}, true}}},
    {"large", 60, 225, 80, 15, 2, 1, {0x30}, {}},
};
constexpr int TileCells = 64, RefBits = 22, MinRegion = 8, MergeRegion = 20, MaxEdge = 240, SmallArea = 20;
constexpr float DetailError = 1;
#else
const std::vector<Traverse> apex = {
    {1, {0, 120}, {0, 48}, {0, 67}, false}, {2, {120, 160}, {48, 96}, {5, 78}, false},
    {3, {160, 220}, {0, 128}, {0, 38}, false}, {7, {800, 1220}, {0, 96}, {0, 6.5f}, true},
    {8, {70, 220}, {48, 220}, {19, 84}, false}, {9, {210, 450}, {168, 384}, {27, 87.5f}, false},
    {10, {450, 950}, {384, 950}, {44, 89.5f}, false}, {11, {410, 800}, {0, 56}, {0, 7}, true},
    {12, {640, 930}, {348, 640}, {2.2f, 47}, true}, {13, {810, 1220}, {256, 640}, {5.7f, 58.5f}, true},
    {16, {220, 410}, {0, 104}, {0, 12.5f}, false}, {17, {210, 580}, {104, 416}, {4.6f, 53}, true},
    {20, {210, 450}, {168, 384}, {34, 89}, false}, {21, {450, 860}, {340, 850}, {46, 89}, false}};
const Hull hulls[] = {
    {"small", 16, 72, 18, 8, 4, 16, {0x13F, 0x13FF7E, 0x33DF7F, 0x33FFFF, 0x8013F}, apex},
    {"med_short", 40, 72, 18, 8, 4, 8, {0x33FB7}, apex},
    {"medium", 48, 150, 32, 8, 4, 8, {0x33FB2}, apex},
    {"large", 60, 235, 80, 15, 7.5f, 4, {0x30}, apex},
    {"extra_large", 80, 235, 80, 15, 7.5f, 4, {0x30}, apex},
};
constexpr int TileCells = 128, RefBits = 28, MinRegion = 4, MergeRegion = 8, MaxEdge = 0, SmallArea = 120;
constexpr float DetailError = 3;
#endif
constexpr float MaxSlope = 45.573f;  // walkable normals have z >= 0.7
constexpr float AreaUnit = 50;       // of dtPoly::surfaceArea
// Retail Titanfall 2 files say 12 for the small hull, but its agents step 18 and with
// 12 retail Glitch falls apart at its stairs.
constexpr float StepHeight = 18;
float OutsideMargin = 512;

struct Geometry {
    std::vector<float> verts, seeds, walls;  // walls: triangles that stop jump links
    std::vector<int> tris;
    float lo[3], hi[3];
    const rdVec3D *points() const { return reinterpret_cast<const rdVec3D *>(verts.data()); }
};
static_assert(sizeof(rdVec3D) == 12, "packed vectors");

struct Closer { void operator()(FILE *f) const { if (f) std::fclose(f); } };
using File = std::unique_ptr<FILE, Closer>;

Geometry load(const float *tris, uint32_t count, const float *blockers, uint32_t blockerCount, const float *seeds,
              uint32_t seedCount) {
    if (!count || count > 20000000 || blockerCount > 20000000 || seedCount > 100000) throw std::runtime_error("bad triangle or seed count");
    Geometry g;
    g.verts.assign(tris, tris + size_t(count) * 9);
    if (blockerCount) g.walls.assign(blockers, blockers + size_t(blockerCount) * 9);
    if (seedCount) g.seeds.assign(seeds, seeds + size_t(seedCount) * 3);
    for (int k = 0; k < 3; ++k) { g.lo[k] = 1e30f; g.hi[k] = -1e30f; }
    for (size_t i = 0; i < g.verts.size(); ++i) {
        if (!std::isfinite(g.verts[i])) throw std::runtime_error("nonfinite vertex");
        g.lo[i % 3] = std::min(g.lo[i % 3], g.verts[i]);
        g.hi[i % 3] = std::max(g.hi[i % 3], g.verts[i]);
    }
    g.tris.resize(g.verts.size() / 3);
    for (size_t i = 0; i < g.tris.size(); ++i) g.tris[i] = int(i);
    for (float v : g.walls) if (!std::isfinite(v)) throw std::runtime_error("nonfinite vertex");
    g.walls.insert(g.walls.end(), g.verts.begin(), g.verts.end());
    return g;
}

template <class T> using Owned = std::unique_ptr<T, void (*)(T *)>;

// One tile's Detour data, or null when nothing is walkable there.
unsigned char *buildTile(rcContext &ctx, const Geometry &g, const std::vector<int> &tris, const Hull &hull,
                         int tx, int ty, const rdVec3D &bmin, const rdVec3D &bmax, int &size) {
    rcConfig c{};
    c.cs = hull.cell;
    c.ch = hull.cellHeight;
    c.walkableSlopeAngle = MaxSlope;
    c.walkableHeight = int(std::ceil(hull.height / c.ch));
    c.walkableClimb = int(std::floor(std::max(hull.climb, StepHeight) / c.ch));
    c.walkableRadius = int(std::ceil(hull.radius / c.cs));
    c.maxEdgeLen = int(MaxEdge / c.cs);
    c.maxSimplificationError = 1.3f;
    c.minRegionArea = MinRegion * MinRegion;
    c.mergeRegionArea = MergeRegion * MergeRegion;
    c.maxVertsPerPoly = RD_VERTS_PER_POLYGON;
    c.tileSize = TileCells;
    c.borderSize = c.walkableRadius + 3;
    c.width = c.height = c.tileSize + c.borderSize * 2;
    c.detailSampleDist = c.cs * 6;
    c.detailSampleMaxError = c.ch * DetailError;
    const float border = c.borderSize * c.cs;
    c.bmin.init(bmin.x - border, bmin.y - border, bmin.z);
    c.bmax.init(bmax.x + border, bmax.y + border, bmax.z);
    const int count = int(tris.size() / 3), vertexCount = int(g.verts.size() / 3);
    const auto check = [](bool ok, const char *what) { if (!ok) throw std::runtime_error(std::string("Recast failed: ") + what); };

    Owned<rcHeightfield> solid(rcAllocHeightfield(), rcFreeHeightField);
    check(solid && rcCreateHeightfield(&ctx, *solid, c.width, c.height, &c.bmin, &c.bmax, c.cs, c.ch), "heightfield");
    std::vector<unsigned char> areas(count, 0);
    rcMarkWalkableTriangles(&ctx, c.walkableSlopeAngle, g.points(), vertexCount, tris.data(), count, areas.data(), false);
    check(rcRasterizeTriangles(&ctx, g.points(), vertexCount, tris.data(), areas.data(), count, *solid, c.walkableClimb), "rasterize");
    rcFilterLowHangingWalkableObstacles(&ctx, c.walkableClimb, *solid);
    rcFilterLedgeSpans(&ctx, c.walkableHeight, c.walkableClimb, false, *solid);
    rcFilterWalkableLowHeightSpans(&ctx, c.walkableHeight, *solid);
    if (!rcGetHeightFieldSpanCount(&ctx, *solid)) return nullptr;
    Owned<rcCompactHeightfield> compact(rcAllocCompactHeightfield(), rcFreeCompactHeightfield);
    check(compact && rcBuildCompactHeightfield(&ctx, c.walkableHeight, c.walkableClimb, *solid, *compact), "compact heightfield");
    check(rcErodeWalkableArea(&ctx, c.walkableRadius, *compact), "erode");
    check(rcBuildDistanceField(&ctx, *compact), "distance field");
    check(rcBuildRegions(&ctx, *compact, c.borderSize, c.minRegionArea, c.mergeRegionArea), "regions");
    Owned<rcContourSet> contours(rcAllocContourSet(), rcFreeContourSet);
    check(contours && rcBuildContours(&ctx, *compact, c.maxSimplificationError, c.maxEdgeLen, *contours), "contours");
    if (!contours->nconts) return nullptr;
    Owned<rcPolyMesh> mesh(rcAllocPolyMesh(), rcFreePolyMesh);
    check(mesh && rcBuildPolyMesh(&ctx, *contours, c.maxVertsPerPoly, *mesh), "polygons");
    if (!mesh->npolys) return nullptr;
    Owned<rcPolyMeshDetail> detail(rcAllocPolyMeshDetail(), rcFreePolyMeshDetail);
    check(detail && rcBuildPolyMeshDetail(&ctx, *mesh, *compact, c.detailSampleDist, c.detailSampleMaxError, *detail), "detail mesh");
    for (int i = 0; i < mesh->npolys; ++i) { mesh->areas[i] = DT_POLYAREA_GROUND; mesh->flags[i] = DT_POLYFLAGS_WALK; }
    dtNavMeshCreateParams p;
    std::memset(static_cast<void *>(&p), 0, sizeof(p));
    p.verts = mesh->verts;
    p.vertCount = mesh->nverts;
    p.polys = mesh->polys;
    p.polyAreas = mesh->areas;
    p.polyFlags = mesh->flags;
    p.surfAreas = mesh->surfa;
    p.polyCount = mesh->npolys;
    p.nvp = mesh->nvp;
    p.cellResolution = hull.resolution;
    p.detailMeshes = detail->meshes;
    p.detailVerts = detail->verts;
    p.detailVertsCount = detail->nverts;
    p.detailTris = detail->tris;
    p.detailTriCount = detail->ntris;
    p.walkableHeight = hull.height;
    p.walkableRadius = hull.radius;
    p.walkableClimb = hull.climb;
    p.tileX = tx;
    p.tileY = ty;
    p.bmin = mesh->bmin;
    p.bmax = mesh->bmax;
    p.cs = c.cs;
    p.ch = c.ch;
    p.buildBvTree = true;
    unsigned char *data = nullptr;
    check(dtCreateNavMeshData(&p, &data, &size), "Detour tile");
    return data;
}

dtMeshTile *tileAt(dtNavMesh &mesh, int i) {
    dtMeshTile *tile = mesh.getTile(i);
    return tile && tile->header && tile->dataSize ? tile : nullptr;
}

template <class F> void eachPoly(dtNavMesh &mesh, F function) {
    for (int i = 0; i < mesh.getMaxTiles(); ++i) {
        dtMeshTile *tile = tileAt(mesh, i);
        for (int j = 0; tile && j < tile->header->polyCount; ++j) function(*tile, tile->polys[j], mesh.getPolyRefBase(tile) | dtPolyRef(j));
    }
}

template <class F> void eachLink(const dtMeshTile &tile, const dtPoly &poly, F function) {
    for (unsigned l = poly.firstLink; l != DT_NULL_LINK; l = tile.links[l].next) function(tile.links[l]);
}

// Any-hit segment tests against the collision.
class Tracer {
    struct Node { float lo[3], hi[3]; int first, count; };  // count 0: children at first and first + 1
    const std::vector<float> &walls;
    std::vector<int> order;
    std::vector<Node> nodes;

    void build(int index, int first, int count) {
        Node n{{FLT_MAX, FLT_MAX, FLT_MAX}, {-FLT_MAX, -FLT_MAX, -FLT_MAX}, first, count};
        for (int i = first; i < first + count; ++i)
            for (int k = 0; k < 9; ++k) {
                const float v = walls[size_t(order[i]) * 9 + k];
                n.lo[k % 3] = std::min(n.lo[k % 3], v);
                n.hi[k % 3] = std::max(n.hi[k % 3], v);
            }
        if (count > 8) {
            int axis = 0;
            for (int k = 1; k < 3; ++k) if (n.hi[k] - n.lo[k] > n.hi[axis] - n.lo[axis]) axis = k;
            const auto middle = [&](int t) { const float *v = &walls[size_t(t) * 9]; return v[axis] + v[3 + axis] + v[6 + axis]; };
            const int half = count / 2;
            std::nth_element(order.begin() + first, order.begin() + first + half, order.begin() + first + count,
                             [&](int a, int b) { return middle(a) < middle(b); });
            n.first = int(nodes.size());
            n.count = 0;
            nodes.resize(nodes.size() + 2);
            nodes[index] = n;
            build(n.first, first, half);
            build(n.first + 1, first + half, count - half);
            return;
        }
        nodes[index] = n;
    }

public:
    explicit Tracer(const std::vector<float> &triangles) : walls(triangles), order(triangles.size() / 9), nodes(1) {
        std::iota(order.begin(), order.end(), 0);
        build(0, 0, int(order.size()));
    }

    bool hit(const rdVec3D &from, const rdVec3D &to) const {
        const double o[3] = {from.x, from.y, from.z}, d[3] = {double(to.x) - from.x, double(to.y) - from.y, double(to.z) - from.z};
        int stack[64], depth = 0;
        stack[depth++] = 0;
        while (depth) {
            const Node &n = nodes[stack[--depth]];
            double t0 = 0, t1 = 1;
            bool miss = false;
            for (int k = 0; k < 3 && !miss; ++k) {
                if (std::fabs(d[k]) < 1e-9) { miss = o[k] < n.lo[k] || o[k] > n.hi[k]; continue; }
                double a = (n.lo[k] - o[k]) / d[k], b = (n.hi[k] - o[k]) / d[k];
                if (a > b) std::swap(a, b);
                t0 = std::max(t0, a - 1e-6);
                t1 = std::min(t1, b + 1e-6);
                miss = t0 > t1;
            }
            if (miss) continue;
            if (!n.count) { stack[depth++] = n.first; stack[depth++] = n.first + 1; continue; }
            for (int i = n.first; i < n.first + n.count; ++i) {
                const float *v = &walls[size_t(order[i]) * 9];
                const double e1[3] = {double(v[3]) - v[0], double(v[4]) - v[1], double(v[5]) - v[2]};
                const double e2[3] = {double(v[6]) - v[0], double(v[7]) - v[1], double(v[8]) - v[2]};
                const double p[3] = {d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0]};
                const double det = e1[0] * p[0] + e1[1] * p[1] + e1[2] * p[2];
                if (std::fabs(det) < 1e-9) continue;
                const double s[3] = {o[0] - v[0], o[1] - v[1], o[2] - v[2]};
                const double u = (s[0] * p[0] + s[1] * p[1] + s[2] * p[2]) / det;
                if (u < 0 || u > 1) continue;
                const double q[3] = {s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2], s[0] * e1[1] - s[1] * e1[0]};
                const double w = (d[0] * q[0] + d[1] * q[1] + d[2] * q[2]) / det;
                if (w < 0 || u + w > 1) continue;
                const double t = (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2]) / det;
                if (t >= 0 && t <= 1) return true;
            }
        }
        return false;
    }
};

// Jump, climb and gap links between polygon edges.
struct Linker {
    const Hull &hull;
    const Tracer &tracer;
    std::map<std::pair<dtPolyRef, dtPolyRef>, unsigned> pairs;

    static unsigned char type(void *user, float dist, float elevation, float slope, bool baseOverlaps, bool landOverlaps) {
        const Hull &hull = static_cast<Linker *>(user)->hull;
        uint32_t allowed = 0;
        for (uint32_t m : hull.masks) allowed |= m;
#if DT_NAVMESH_SET_VERSION == 5
        dist = std::sqrt(std::max(0.f, dist * dist - elevation * elevation));
#endif
        unsigned char best = DT_NULL_TRAVERSE_TYPE;
        float bestScore = FLT_MAX;
        for (const Traverse &t : hull.traverses) {
            const auto outside = [](float v, const float *r) { return v < r[0] || v > r[1]; };
            if (!(allowed >> t.type & 1) || outside(dist, t.dist) || outside(elevation, t.elev) || outside(slope, t.slope)) continue;
            if (t.either ? !(baseOverlaps || landOverlaps) : !(baseOverlaps && landOverlaps)) continue;
            const auto off = [](float v, const float *r) { return std::fabs(v - (r[0] + r[1]) / 2); };
            const float score = off(dist, t.dist) + off(elevation, t.elev) + off(slope, t.slope);
            if (score < bestScore) { bestScore = score; best = static_cast<unsigned char>(t.type); }
        }
        return best;
    }

    static bool clear(void *user, const rdVec3D *low, const rdVec3D *high, const rdVec2D *lowNorm, const rdVec2D *highNorm,
                      float height, float radius, float slope) {
        const Linker &self = *static_cast<Linker *>(user);
        const auto hit = [&](const rdVec3D &a, const rdVec3D &b) { return self.tracer.hit(a, b); };
        // The edges must face each other.
        const float dx = high->x - low->x, dy = high->y - low->y;
        if (dx * lowNorm->x + dy * lowNorm->y < 0 || dx * highNorm->x + dy * highNorm->y >= 0) return false;
        // The navmesh ends a radius short of the ledge: move the upper point out over it.
        const float ledge = radius * 2 + 4;
        const float offset = rdCalcLedgeSpanOffsetAmount(ledge, slope, rdCalcMaxLOSAngle(ledge, self.hull.cellHeight));
        rdVec3D top(high->x, high->y, high->z);
        if (offset > 0) {
            top.init(high->x + highNorm->x * offset, high->y + highNorm->y * offset, high->z);
            if (hit(*high, top)) return false;
        }
        if (hit(top, *low)) return false;
        const auto above = [](const rdVec3D &p, float up) { return rdVec3D(p.x, p.y, p.z + up); };
        // Flat links need standing room along the way.
        if (std::fabs(rdCalcSlopeAngle(low, high)) < MaxSlope) {
            const float span = rdVdist(low, &top);
            for (float f : {0.5f, 0.25f, 0.75f}) {
                if (f != 0.5f && span < 100) break;
                const rdVec3D p(low->x + (top.x - low->x) * f, low->y + (top.y - low->y) * f, low->z + (top.z - low->z) * f);
                if (hit(p, above(p, height))) return false;
            }
        }
        // Traverse animations reach well above a standing agent at both ends.
        return !hit(above(top, height * 2), top) && !hit(above(*low, height * 2), *low);
    }

    static std::pair<dtPolyRef, dtPolyRef> key(dtPolyRef a, dtPolyRef b) { return a < b ? std::make_pair(a, b) : std::make_pair(b, a); }
    static unsigned *find(void *user, dtPolyRef a, dtPolyRef b) {
        auto &pairs = static_cast<Linker *>(user)->pairs;
        const auto it = pairs.find(key(a, b));
        return it == pairs.end() ? nullptr : &it->second;
    }
    static int add(void *user, dtPolyRef a, dtPolyRef b, unsigned bit) {
        return static_cast<Linker *>(user)->pairs.emplace(key(a, b), bit).second ? 0 : 1;
    }

    void connect(dtNavMesh &mesh) {
        if (hull.traverses.empty()) return;
        dtTraverseLinkConnectParams p{};
        p.getTraverseType = &type;
        p.traverseLinkInLOS = &clear;
        p.findPolyLink = &find;
        p.addPolyLink = &add;
        p.userData = this;
        p.minEdgeOverlap = RD_EPS;
        p.maxPortalAlign = 0.5f;
        p.singlePortalPerPair = DT_NAVMESH_SET_VERSION == 5;  // as in retail
        for (int i = 0; i < mesh.getMaxTiles(); ++i) {
            const dtMeshTile *tile = tileAt(mesh, i);
            if (!tile) continue;
            // A full tile or one without neighbours reports failure; its links so far stand.
            for (bool neighbours : {false, true}) {
                p.linkToNeighbor = neighbours;
                mesh.connectTraverseLinks(mesh.getTileRef(tile), p);
            }
        }
    }
};

struct Sets {
    std::vector<int> parent;
    explicit Sets(int n) : parent(n) { std::iota(parent.begin(), parent.end(), 0); }
    int find(int a) { while (parent[a] != a) a = parent[a] = parent[parent[a]]; return a; }
    void join(int a, int b) { parent[find(a)] = find(b); }
};

void write(const void *data, size_t size, FILE *file) {
    if (std::fwrite(data, 1, size, file) != size) throw std::runtime_error("cannot write the navmesh");
}

// The tile as stored, with a shorter link array. Titanfall 2 adds a polyMap: bit j of row i is set when polygons
// i and j are connected on foot inside the tile (this matches every retail pair).
std::vector<unsigned char> tileBytes(dtNavMesh &mesh, const dtMeshTile &tile) {
    std::vector<unsigned char> out(tile.data, tile.data + tile.dataSize);
    const size_t linkAt = reinterpret_cast<const unsigned char *>(tile.links) - tile.data;
    // Detour reserves many more links than are made; keep as many spare as used.
    int used = 0;
    for (int i = 0; i < tile.header->polyCount; ++i)
        for (unsigned l = tile.polys[i].firstLink; l != DT_NULL_LINK; l = tile.links[l].next) used = std::max(used, int(l) + 1);
    const int kept = std::min(used * 2 + 8, tile.header->maxLinkCount);
    if (kept > used) reinterpret_cast<dtLink *>(out.data() + linkAt)[kept - 1].next = DT_NULL_LINK;
    out.erase(out.begin() + linkAt + size_t(kept) * sizeof(dtLink), out.begin() + linkAt + size_t(tile.header->maxLinkCount) * sizeof(dtLink));
    reinterpret_cast<dtMeshHeader *>(out.data())->maxLinkCount = kept;
#if DT_NAVMESH_SET_VERSION == 5
    const int polys = tile.header->polyCount, words = (polys + 31) / 32;
    const dtPolyRef base = mesh.getPolyRefBase(&tile);
    Sets sets(polys);
    for (int i = 0; i < polys; ++i)
        eachLink(tile, tile.polys[i], [&](const dtLink &link) {
            if (!link.hasTraverseType() && link.ref - base < dtPolyRef(polys)) sets.join(i, int(link.ref - base));
        });
    std::vector<uint32_t> map(size_t(polys) * words, 0);
    for (int i = 0; i < polys; ++i)
        for (int j = 0; j < polys; ++j)
            if (sets.find(i) == sets.find(j)) map[size_t(i) * words + j / 32] |= 1u << (j % 32);
    reinterpret_cast<dtMeshHeader *>(out.data())->polyMapCount = words;
    const unsigned char *bytes = reinterpret_cast<const unsigned char *>(map.data());
    out.insert(out.begin() + linkAt, bytes, bytes + map.size() * 4);
#else
    (void)mesh;
#endif
    return out;
}

std::string run(const Geometry &g, const char *hullName, const char *output) {
    const Hull *hull = nullptr;
    for (const Hull &h : hulls) if (!std::strcmp(h.name, hullName)) hull = &h;
    if (!hull) throw std::runtime_error("unknown hull for this game");
    const float span = hull->cell * TileCells;
    const int width = std::max(1, int(std::ceil((g.hi[0] - g.lo[0]) / span))), height = std::max(1, int(std::ceil((g.hi[1] - g.lo[1]) / span)));
    int tileBits = 8;
    while ((1 << tileBits) < width * height) ++tileBits;
    if (tileBits > RefBits - 8) throw std::runtime_error("the map needs too many navmesh tiles");
    dtNavMeshParams params{};
    // Respawn counts tiles from the +x, -y corner.
    params.orig.init(g.hi[0], g.lo[1], g.lo[2]);
    params.tileWidth = params.tileHeight = span;
    params.maxTiles = 1 << tileBits;
    params.maxPolys = 1 << (RefBits - tileBits);
    Owned<dtNavMesh> mesh(dtAllocNavMesh(), dtFreeNavMesh);
    if (!mesh || dtStatusFailed(mesh->init(&params))) throw std::runtime_error("cannot create the navmesh");

    // Triangles per tile, with the border every tile rasterizes.
    const float border = (std::ceil(hull->radius / hull->cell) + 4) * hull->cell;
    std::vector<std::vector<int>> bins(size_t(width) * height);
    for (size_t t = 0; t < g.tris.size(); t += 3) {
        float lo[2] = {1e30f, 1e30f}, hi[2] = {-1e30f, -1e30f};
        for (int k = 0; k < 3; ++k)
            for (int a = 0; a < 2; ++a) {
                lo[a] = std::min(lo[a], g.verts[(t + k) * 3 + a]);
                hi[a] = std::max(hi[a], g.verts[(t + k) * 3 + a]);
            }
        const auto clampTo = [](float v, int n) { return std::min(n - 1, std::max(0, int(std::floor(v)))); };
        const int x0 = clampTo((g.hi[0] - hi[0] - border) / span, width), x1 = clampTo((g.hi[0] - lo[0] + border) / span, width);
        const int y0 = clampTo((lo[1] - border - g.lo[1]) / span, height), y1 = clampTo((hi[1] + border - g.lo[1]) / span, height);
        for (int y = y0; y <= y1; ++y)
            for (int x = x0; x <= x1; ++x)
                for (int k = 0; k < 3; ++k) bins[size_t(y) * width + x].push_back(int(t) + k);
    }
    rcContext ctx(false);
    int tiles = 0;
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            const auto &tris = bins[size_t(y) * width + x];
            if (tris.empty()) continue;
            const rdVec3D lo(g.hi[0] - (x + 1) * span, g.lo[1] + y * span, g.lo[2]);
            // Headroom above the highest surface, so its polygons survive.
            const rdVec3D hi(g.hi[0] - x * span, g.lo[1] + (y + 1) * span, g.hi[2] + hull->height);
            int size = 0;
            unsigned char *data = buildTile(ctx, g, tris, *hull, x, y, lo, hi, size);
            if (!data) continue;
            dtTileRef ref = 0;
            if (dtStatusFailed(mesh->addTile(data, size, DT_TILE_FREE_DATA, 0, &ref)) || dtStatusFailed(mesh->connectTile(ref)))
                throw std::runtime_error("cannot add a navmesh tile");
            ++tiles;
        }
    }
    if (!tiles) throw std::runtime_error("nothing is walkable for this hull");
    const Tracer tracer(g.walls);
    Linker linker{*hull, tracer, {}};
    linker.connect(*mesh);

    // Islands of polygons connected on foot.
    std::map<dtPolyRef, int> island;
    int islands = 0;
    eachPoly(*mesh, [&](dtMeshTile &, dtPoly &, dtPolyRef first) {
        if (!island.emplace(first, islands).second) return;
        std::vector<dtPolyRef> members{first};
        for (size_t i = 0; i < members.size(); ++i) {
            const dtMeshTile *tile;
            const dtPoly *poly;
            mesh->getTileAndPolyByRefUnsafe(members[i], &tile, &poly);
            eachLink(*tile, *poly, [&](const dtLink &link) {
                if (!link.hasTraverseType() && island.emplace(link.ref, islands).second) members.push_back(link.ref);
            });
        }
        ++islands;
    });
    // Keep islands a seed stands on (or, without seeds, all of them).
    std::vector<char> keep(islands, g.seeds.empty());
    Owned<dtNavMeshQuery> query(dtAllocNavMeshQuery(), dtFreeNavMeshQuery);
    if (!query || dtStatusFailed(query->init(mesh.get(), 2048))) throw std::runtime_error("cannot create a navmesh query");
    dtQueryFilter filter;
    const rdVec3D extents(hull->radius * 2 + 16, hull->radius * 2 + 16, 80);
    int placed = 0;
    for (size_t s = 0; s < g.seeds.size(); s += 3) {
        dtPolyRef ref = 0;
        rdVec3D nearest;
        if (dtStatusSucceed(query->findNearestPoly(reinterpret_cast<const rdVec3D *>(&g.seeds[s]), &extents, &filter, &ref, &nearest)) && ref) {
            keep[island.at(ref)] = 1;
            ++placed;
        }
    }
    if (!g.seeds.empty() && !placed) throw std::runtime_error("no seed point is on the navmesh of this hull");
    // Then those that can be jumped to without leaving that ground's bounds: a climb over
    // the perimeter wall would otherwise bring in the scenery outside.
    struct Box { float lo[2] = {FLT_MAX, FLT_MAX}, hi[2] = {-FLT_MAX, -FLT_MAX}; };
    std::vector<Box> boxes(islands);
    Box play;
    std::vector<std::pair<int, int>> jumps;
    eachPoly(*mesh, [&](dtMeshTile &tile, dtPoly &poly, dtPolyRef ref) {
        const int id = island.at(ref);
        for (int k = 0; k < poly.vertCount; ++k)
            for (int a = 0; a < 2; ++a) {
                const float v = tile.verts[poly.verts[k]][a];
                for (Box *box : {&boxes[id], keep[id] ? &play : &boxes[id]}) {
                    box->lo[a] = std::min(box->lo[a], v);
                    box->hi[a] = std::max(box->hi[a], v);
                }
            }
        eachLink(tile, poly, [&](const dtLink &link) { if (link.hasTraverseType()) jumps.emplace_back(id, island.at(link.ref)); });
    });
    const auto inside = [&](const Box &b) {
        for (int a = 0; a < 2; ++a) if (b.lo[a] < play.lo[a] - OutsideMargin || b.hi[a] > play.hi[a] + OutsideMargin) return false;
        return true;
    };
    for (bool more = true; more;) {
        more = false;
        for (const auto &jump : jumps)
            if (keep[jump.first] && !keep[jump.second] && inside(boxes[jump.second])) keep[jump.second] = more = true;
    }
    // Forget links to anything else. What each table's agents reach uses the ones left.
    std::vector<Sets> reach(hull->masks.size(), Sets(islands));
    eachPoly(*mesh, [&](dtMeshTile &tile, dtPoly &poly, dtPolyRef ref) {
        for (unsigned *l = &poly.firstLink; *l != DT_NULL_LINK;) {
            const dtLink &link = tile.links[*l];
            const int a = island.at(ref), b = island.at(link.ref);
            if (link.hasTraverseType() && !(keep[a] && keep[b])) { *l = link.next; continue; }
            for (size_t t = 0; link.hasTraverseType() && t < hull->masks.size(); ++t)
                if (hull->masks[t] >> link.getTraverseType() & 1) reach[t].join(a, b);
            l = &tile.links[*l].next;
        }
    });
    // Tiles without any reachable ground are not needed.
    for (int i = 0; i < mesh->getMaxTiles(); ++i) {
        const dtMeshTile *tile = tileAt(*mesh, i);
        if (!tile) continue;
        bool used = false;
        for (int j = 0; j < tile->header->polyCount; ++j) used |= keep[island.at(mesh->getPolyRefBase(tile) | dtPolyRef(j))] != 0;
        if (used) continue;
        mesh->removeTile(mesh->getTileRef(tile), nullptr, nullptr);
        --tiles;
    }
    // Groups 0 (none) and 1 (unlinked) are reserved.
    std::vector<int> group(islands, 1), member(2, -1);
    for (int i = 0; i < islands; ++i)
        if (keep[i]) { group[i] = int(member.size()); member.push_back(i); }
    const int groups = int(member.size());
    if (groups > 65535) throw std::runtime_error("too many separate areas");
    std::vector<int> groupArea(groups, 0);
    std::map<int, int> made;
    int kept = 0, total = 0;
    eachPoly(*mesh, [&](dtMeshTile &tile, dtPoly &poly, dtPolyRef ref) {
        const int id = group[island.at(ref)];
        double area = 0;
        for (int k = 0; k < poly.vertCount; ++k) {
            const rdVec3D &a = tile.verts[poly.verts[k]], &b = tile.verts[poly.verts[(k + 1) % poly.vertCount]];
            area += double(a.x) * b.y - double(b.x) * a.y;
        }
        poly.groupId = static_cast<unsigned short>(id);
        poly.surfaceArea = static_cast<unsigned short>(std::min(65535.0, std::fabs(area) / 2 / AreaUnit));
#if DT_NAVMESH_SET_VERSION >= 7
        poly.unk1 = poly.unk2 = 0xffff;
#endif
        poly.flags = 0;
        ++total;
        if (id < 2) return;
        poly.flags = DT_POLYFLAGS_WALK;
        if (poly.surfaceArea < SmallArea) poly.flags |= DT_POLYFLAGS_TOO_SMALL;
        eachLink(tile, poly, [&](const dtLink &link) {
            if (link.hasTraverseType()) ++made[link.getTraverseType()];
            else if (link.side != 0xff) poly.flags |= DT_POLYFLAGS_HAS_NEIGHBOUR;
        });
        groupArea[id] += poly.surfaceArea;
        ++kept;
    });

    File file(std::fopen(output, "wb"));
    if (!file) throw std::runtime_error("cannot open the output");
    const int header[3] = {DT_NAVMESH_SET_MAGIC, DT_NAVMESH_SET_VERSION, tiles};
    write(header, sizeof(header), file.get());
    const int words = (groups + 31) / 32;
    params.polyGroupCount = groups;
    params.traverseTableSize = groups * words * 4;
    params.traverseTableCount = int(hull->masks.size());
    static_assert(sizeof(params) == (DT_NAVMESH_SET_VERSION == 5 ? 40 : 44), "navmesh parameters");
    write(&params, sizeof(params), file.get());
    for (int i = 0; i < mesh->getMaxTiles(); ++i) {
        const dtMeshTile *tile = tileAt(*mesh, i);
        if (!tile) continue;
        const uint32_t ref = static_cast<uint32_t>(mesh->getTileRef(tile));
        const std::vector<unsigned char> data = tileBytes(*mesh, *tile);
        const int size = int(data.size());
        write(&ref, 4, file.get());
        write(&size, 4, file.get());
        write(data.data(), data.size(), file.get());
    }
#if DT_NAVMESH_SET_VERSION == 5
    write(groupArea.data(), groupArea.size() * 4, file.get());
#endif
    // Which groups each kind of agent can get between. Titanfall 2 leaves the reserved rows empty.
    const int first = DT_NAVMESH_SET_VERSION == 5 ? 2 : 0;
    for (size_t t = 0; t < hull->masks.size(); ++t) {
        std::vector<uint32_t> table(size_t(groups) * words, 0);
        for (int a = first; a < groups; ++a)
            for (int b = first; b < groups; ++b)
                if (a == b || (a > 1 && b > 1 && reach[t].find(member[a]) == reach[t].find(member[b])))
                    table[size_t(a) * words + b / 32] |= 1u << (b % 32);
        write(table.data(), table.size() * 4, file.get());
    }
    if (std::fclose(file.release())) throw std::runtime_error("cannot flush the navmesh");
    std::string kinds;
    for (const auto &m : made) kinds += (kinds.empty() ? "\"" : ", \"") + std::to_string(m.first) + "\": " + std::to_string(m.second);
    char report[512];
    std::snprintf(report, sizeof(report), "{\"hull\": \"%s\", \"tiles\": %d, \"polygons\": %d, \"reachable\": %d, \"groups\": %d, \"seeds\": %d, \"traverses\": {%s}}",
                  hull->name, tiles, total, kept, groups - 2, placed, kinds.c_str());
    return report;
}
}

#if defined(_WIN32)
#define NAVBAKE_API extern "C" __declspec(dllexport)
#else
#define NAVBAKE_API extern "C" __attribute__((visibility("default")))
#endif

// Bake HULL's navmesh to OUTPUT. Returns 0 and a JSON report in MESSAGE, or 1 and the error.
NAVBAKE_API int nb_bake(const float *tris, uint32_t count, const float *blockers, uint32_t blockerCount, const float *seeds,
                        uint32_t seedCount, const char *hull, const char *output, float outside, char *message, int size) {
    std::string text;
    int status = 0;
    try {
        OutsideMargin = outside;
        text = run(load(tris, count, blockers, blockerCount, seeds, seedCount), hull, output);
    } catch (const std::exception &e) {
        text = e.what();
        status = 1;
    }
    if (size > 0) {
        std::strncpy(message, text.c_str(), size_t(size) - 1);
        message[size - 1] = 0;
    }
    return status;
}
