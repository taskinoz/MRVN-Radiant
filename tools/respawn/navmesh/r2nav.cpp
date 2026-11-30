// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
/*
    r2nav: headless Titanfall 2 navmesh baker.

    usage: r2nav GEOMETRY HULL OUTPUT.nm

    GEOMETRY (little endian, from build_tf2_navmesh.py): "NAVG", u32 triangles,
    u32 seeds, then 9 floats per triangle (counter-clockwise from its walkable
    side, z up) and 3 floats per seed. Polygons that no seed can reach are
    tagged unlinked and not walkable, so roofs and the void are never used; tiles
    holding nothing else are dropped.

    Build steps follow r-ex/r2recast's Sample_TileMesh (Recast and Detour, zlib
    licence). Cell, tile and agent sizes, polygon areas and group tables follow
    retail sp_crashsite's four .nm files.
*/
#include "DetourCommon.h"
#include "DetourNavMesh.h"
#include "DetourNavMeshBuilder.h"
#include "DetourNavMeshQuery.h"
#include "Recast.h"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
struct Hull { const char *name; float radius, height, climb, cell; int tables; };
// Name, radius, height, climb and cell size from retail; 64 cells per tile.
const Hull hulls[] = {
    {"small", 16, 72, 12, 8, 4},
    {"med_short", 40, 72, 12, 8, 1},
    {"medium", 48, 150, 15, 8, 1},
    {"large", 60, 225, 80, 15, 1},
};
constexpr int TileCells = 64;
constexpr float CellHeight = 2, MaxSlope = 45.57f;  // walkable normals have z >= 0.7
constexpr unsigned short Walk = 1, TooSmall = 2, HasNeighbour = 4;
constexpr float AreaUnit = 50, SmallArea = 1000;

struct Geometry { std::vector<float> verts, seeds; std::vector<int> tris; float lo[3], hi[3]; };

struct Closer { void operator()(FILE *f) const { if (f) std::fclose(f); } };
using File = std::unique_ptr<FILE, Closer>;

Geometry load(const char *path) {
    File file(std::fopen(path, "rb"));
    char magic[4];
    uint32_t counts[2];
    if (!file || std::fread(magic, 1, 4, file.get()) != 4 || std::memcmp(magic, "NAVG", 4) || std::fread(counts, 4, 2, file.get()) != 2)
        throw std::runtime_error("not a navigation geometry file");
    if (!counts[0] || counts[0] > 20000000 || counts[1] > 100000) throw std::runtime_error("bad triangle or seed count");
    Geometry g;
    g.verts.resize(size_t(counts[0]) * 9);
    g.seeds.resize(size_t(counts[1]) * 3);
    if (std::fread(g.verts.data(), 4, g.verts.size(), file.get()) != g.verts.size() ||
        std::fread(g.seeds.data(), 4, g.seeds.size(), file.get()) != g.seeds.size())
        throw std::runtime_error("navigation geometry is truncated");
    for (int k = 0; k < 3; ++k) { g.lo[k] = 1e30f; g.hi[k] = -1e30f; }
    for (size_t i = 0; i < g.verts.size(); ++i) {
        if (!std::isfinite(g.verts[i])) throw std::runtime_error("nonfinite vertex");
        g.lo[i % 3] = std::min(g.lo[i % 3], g.verts[i]);
        g.hi[i % 3] = std::max(g.hi[i % 3], g.verts[i]);
    }
    g.tris.resize(g.verts.size() / 3);
    for (size_t i = 0; i < g.tris.size(); ++i) g.tris[i] = int(i);
    return g;
}

template <class T> using Owned = std::unique_ptr<T, void (*)(T *)>;

// One tile's Detour data, or null when nothing is walkable there.
unsigned char *buildTile(rcContext &ctx, const Geometry &g, const std::vector<int> &tris, const Hull &hull,
                         int tx, int ty, const float *bmin, const float *bmax, int &size) {
    rcConfig c{};
    c.cs = hull.cell;
    c.ch = CellHeight;
    c.walkableSlopeAngle = MaxSlope;
    c.walkableHeight = int(std::ceil(hull.height / c.ch));
    c.walkableClimb = int(std::floor(hull.climb / c.ch));
    c.walkableRadius = int(std::ceil(hull.radius / c.cs));
    c.maxEdgeLen = int(240 / c.cs);
    c.maxSimplificationError = 1.3f;
    c.minRegionArea = 8 * 8;
    c.mergeRegionArea = 20 * 20;
    c.maxVertsPerPoly = DT_VERTS_PER_POLYGON;
    c.tileSize = TileCells;
    c.borderSize = c.walkableRadius + 3;
    c.width = c.height = c.tileSize + c.borderSize * 2;
    c.detailSampleDist = c.cs * 6;
    c.detailSampleMaxError = c.ch;
    rcVcopy(c.bmin, bmin);
    rcVcopy(c.bmax, bmax);
    for (int k = 0; k < 2; ++k) { c.bmin[k] -= c.borderSize * c.cs; c.bmax[k] += c.borderSize * c.cs; }
    const int count = int(tris.size() / 3), vertexCount = int(g.verts.size() / 3);
    const auto check = [](bool ok, const char *what) { if (!ok) throw std::runtime_error(std::string("Recast failed: ") + what); };

    Owned<rcHeightfield> solid(rcAllocHeightfield(), rcFreeHeightField);
    check(solid && rcCreateHeightfield(&ctx, *solid, c.width, c.height, c.bmin, c.bmax, c.cs, c.ch), "heightfield");
    std::vector<unsigned char> areas(count, 0);
    rcMarkWalkableTriangles(&ctx, c.walkableSlopeAngle, g.verts.data(), vertexCount, tris.data(), count, areas.data());
    check(rcRasterizeTriangles(&ctx, g.verts.data(), vertexCount, tris.data(), areas.data(), count, *solid, c.walkableClimb), "rasterize");
    rcFilterLowHangingWalkableObstacles(&ctx, c.walkableClimb, *solid);
    rcFilterLedgeSpans(&ctx, c.walkableHeight, c.walkableClimb, *solid);
    rcFilterWalkableLowHeightSpans(&ctx, c.walkableHeight, *solid);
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
    for (int i = 0; i < mesh->npolys; ++i) { mesh->areas[i] = 0; mesh->flags[i] = Walk; }
    dtNavMeshCreateParams p;
    std::memset(&p, 0, sizeof(p));
    p.verts = mesh->verts;
    p.vertCount = mesh->nverts;
    p.polys = mesh->polys;
    p.polyAreas = mesh->areas;
    p.polyFlags = mesh->flags;
    p.polyCount = mesh->npolys;
    p.nvp = mesh->nvp;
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
    rcVcopy(p.bmin, mesh->bmin);
    rcVcopy(p.bmax, mesh->bmax);
    p.cs = c.cs;
    p.ch = c.ch;
    p.buildBvTree = true;
    unsigned char *data = nullptr;
    check(dtCreateNavMeshData(&p, &data, &size), "Detour tile");
    return data;
}

const dtMeshTile *tileAt(const dtNavMesh &mesh, int i) {
    const dtMeshTile *tile = mesh.getTile(i);
    return tile && tile->header && tile->dataSize ? tile : nullptr;
}

template <class F> void eachPoly(const dtNavMesh &mesh, F function) {
    for (int i = 0; i < mesh.getMaxTiles(); ++i) {
        dtMeshTile *tile = const_cast<dtMeshTile *>(tileAt(mesh, i));
        for (int j = 0; tile && j < tile->header->polyCount; ++j) function(*tile, tile->polys[j], mesh.getPolyRefBase(tile) | dtPolyRef(j));
    }
}

void write(const void *data, size_t size, FILE *file) {
    if (std::fwrite(data, 1, size, file) != size) throw std::runtime_error("cannot write the navmesh");
}

void run(const char *input, const char *hullName, const char *output) {
    const Hull *hull = nullptr;
    for (const Hull &h : hulls) if (!std::strcmp(h.name, hullName)) hull = &h;
    if (!hull) throw std::runtime_error("unknown hull (small, med_short, medium, large)");
    const Geometry g = load(input);
    const float span = hull->cell * TileCells;
    const int width = std::max(1, int(std::ceil((g.hi[0] - g.lo[0]) / span))), height = std::max(1, int(std::ceil((g.hi[1] - g.lo[1]) / span)));
    int tileBits = 8;
    while ((1 << tileBits) < width * height) ++tileBits;
    if (tileBits > 14) throw std::runtime_error("the map needs too many navmesh tiles");
    dtNavMeshParams params{};
    // Titanfall 2 counts tiles from the +x, -y corner.
    params.orig[0] = g.hi[0];
    params.orig[1] = g.lo[1];
    params.orig[2] = g.lo[2];
    params.tileWidth = params.tileHeight = span;
    params.maxTiles = 1 << tileBits;
    params.maxPolys = 1 << (22 - tileBits);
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
            const float lo[3] = {g.hi[0] - (x + 1) * span, g.lo[1] + y * span, g.lo[2]};
            // Headroom above the highest surface, so its polygons survive.
            const float hi[3] = {g.hi[0] - x * span, g.lo[1] + (y + 1) * span, g.hi[2] + hull->height};
            int size = 0;
            unsigned char *data = buildTile(ctx, g, tris, *hull, x, y, lo, hi, size);
            if (!data) continue;
            if (dtStatusFailed(mesh->addTile(data, size, DT_TILE_FREE_DATA, 0, nullptr))) {
                dtFree(data);
                throw std::runtime_error("cannot add a navmesh tile");
            }
            ++tiles;
        }
    }
    if (!tiles) throw std::runtime_error("nothing is walkable for this hull");

    // Islands of linked polygons.
    std::map<dtPolyRef, int> island;
    std::vector<std::vector<dtPolyRef>> islands;
    eachPoly(*mesh, [&](dtMeshTile &, dtPoly &, dtPolyRef first) {
        if (island.count(first)) return;
        std::vector<dtPolyRef> members{first};
        island[first] = int(islands.size());
        for (size_t i = 0; i < members.size(); ++i) {
            const dtMeshTile *tile;
            const dtPoly *poly;
            mesh->getTileAndPolyByRefUnsafe(members[i], &tile, &poly);
            for (unsigned int l = poly->firstLink; l != DT_NULL_LINK; l = tile->links[l].next)
                if (island.emplace(tile->links[l].ref, int(islands.size())).second) members.push_back(tile->links[l].ref);
        }
        islands.push_back(std::move(members));
    });
    // Keep islands a seed stands on (or, without seeds, all of them).
    std::vector<char> keep(islands.size(), g.seeds.empty());
    Owned<dtNavMeshQuery> query(dtAllocNavMeshQuery(), dtFreeNavMeshQuery);
    if (!query || dtStatusFailed(query->init(mesh.get(), 2048))) throw std::runtime_error("cannot create a navmesh query");
    dtQueryFilter filter;
    filter.setIncludeFlags(0xffff);
    const float extents[3] = {hull->radius * 2 + 16, hull->radius * 2 + 16, 80};
    int placed = 0;
    for (size_t s = 0; s < g.seeds.size(); s += 3) {
        dtPolyRef ref = 0;
        float nearest[3];
        if (dtStatusSucceed(query->findNearestPoly(&g.seeds[s], extents, &filter, &ref, nearest)) && ref) {
            keep[island.at(ref)] = 1;
            ++placed;
        }
    }
    if (!g.seeds.empty() && !placed) throw std::runtime_error("no seed point is on the navmesh of this hull");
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
    std::vector<int> group(islands.size(), 1);
    int groups = 2;
    for (size_t i = 0; i < islands.size(); ++i) if (keep[i]) group[i] = groups++;
    std::vector<int> groupArea(groups, 0);
    int kept = 0, total = 0;
    eachPoly(*mesh, [&](dtMeshTile &tile, dtPoly &poly, dtPolyRef ref) {
        double area = 0;
        for (int k = 0; k < poly.vertCount; ++k) {
            const float *a = &tile.verts[poly.verts[k] * 3], *b = &tile.verts[poly.verts[(k + 1) % poly.vertCount] * 3];
            area += double(a[0]) * b[1] - double(b[0]) * a[1];
        }
        area = std::fabs(area) / 2;
        const int id = group[island.at(ref)];
        poly.disjointSetId = static_cast<unsigned short>(id);
        poly.unk = static_cast<unsigned short>(std::min(65535.0, area / AreaUnit));
        poly.flags = 0;
        if (id >= 2) {
            poly.flags = Walk;
            if (area < SmallArea) poly.flags |= TooSmall;
            for (unsigned int l = poly.firstLink; l != DT_NULL_LINK; l = tile.links[l].next)
                if (tile.links[l].side != 0xff) poly.flags |= HasNeighbour;
            groupArea[id] += poly.unk;
            ++kept;
        }
        ++total;
    });

    File file(std::fopen(output, "wb"));
    if (!file) throw std::runtime_error("cannot open the output");
    const int header[3] = {'M' << 24 | 'S' << 16 | 'E' << 8 | 'T', 5, tiles};
    write(header, sizeof(header), file.get());
    const int words = (groups + 31) / 32;
    params.disjointPolyGroupCount = groups;
    params.reachabilityTableSize = groups * words * 4;
    params.reachabilityTableCount = hull->tables;
    static_assert(sizeof(params) == 40, "navmesh parameters");
    write(&params, sizeof(params), file.get());
    for (int i = 0; i < mesh->getMaxTiles(); ++i) {
        const dtMeshTile *tile = tileAt(*mesh, i);
        if (!tile) continue;
        const uint32_t ref = static_cast<uint32_t>(mesh->getTileRef(tile));
        write(&ref, 4, file.get());
        write(&tile->dataSize, 4, file.get());
        write(tile->data, tile->dataSize, file.get());
    }
    write(groupArea.data(), groupArea.size() * 4, file.get());
    // Reachability per traversal type: no jumps, so each group reaches itself.
    std::vector<uint32_t> table(size_t(groups) * words, 0);
    for (int i = 0; i < groups; ++i) table[size_t(i) * words + i / 32] |= 1u << (i % 32);
    for (int t = 0; t < hull->tables; ++t) write(table.data(), table.size() * 4, file.get());
    if (std::fclose(file.release())) throw std::runtime_error("cannot flush the navmesh");
    std::printf("{\"hull\": \"%s\", \"tiles\": %d, \"polygons\": %d, \"reachable\": %d, \"groups\": %d, \"seeds\": %d}\n",
                hull->name, tiles, total, kept, groups - 2, placed);
}
}

int main(int argc, char **argv) {
    if (argc != 4) { std::fprintf(stderr, "usage: r2nav GEOMETRY HULL OUTPUT.nm\n"); return 2; }
    try { run(argv[1], argv[2], argv[3]); }
    catch (const std::exception &e) { std::fprintf(stderr, "r2nav: %s\n", e.what()); return 1; }
    return 0;
}
