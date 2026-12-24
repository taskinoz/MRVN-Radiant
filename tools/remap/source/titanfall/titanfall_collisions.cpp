/* -------------------------------------------------------------------------------

   Copyright (C) 2022-2023 MRVN-Radiant and contributors.
   For a list of contributors, see the accompanying CONTRIBUTORS file.

   This file is part of MRVN-Radiant.

   MRVN-Radiant is free software; you can redistribute it and/or modify
   it under the terms of the GNU General Public License as published by
   the Free Software Foundation; either version 2 of the License, or
   (at your option) any later version.

   MRVN-Radiant is distributed in the hope that it will be useful,
   but WITHOUT ANY WARRANTY; without even the implied warranty of
   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
   GNU General Public License for more details.

   You should have received a copy of the GNU General Public License
   along with GtkRadiant; if not, write to the Free Software
   Foundation, Inc., 51 Franklin St, Fifth Floor, Boston, MA  02110-1301  USA

   ------------------------------------------------------------------------------- */

#include "../remap.h"
#include "../bspfile_abstract.h"
#include "titanfall.h"
#include "../respawn/encoding.h"
#include "../respawn/tricoll_partition.h"
#include "../respawn/tricoll_bevel_select.h"
#include "../respawn/convex_brushes.h"
#include "../respawn/oriented_bounds.h"
#include "../respawn/physics_triangles.h"
#include "../respawn/primitive_contents.h"
#include <map>
#include <memory>
#include <numeric>
#include <algorithm>
#include <tuple>

namespace {
void ClassifyCollisionBrush(brush_t& brush) {
    if (!brush.recoveredContents)
        for (const auto& side : brush.sides)
            if (!side.bevel && side.shaderInfo) brush.contentFlags |= side.shaderInfo->contentFlags;
}

Respawn::CellPlane BrushPlane(const side_t& side) {
    const auto& n = side.plane.normal();
    return {{n[0],n[1],n[2]},side.plane.dist()};
}

bool SameCollisionFace(const side_t& a, const side_t& b) {
    for (int axis = 0; axis < 3; ++axis)
        if (std::abs(a.plane.normal()[axis]-b.plane.normal()[axis]) > 1e-10) return false;
    if (std::abs(a.plane.dist()-b.plane.dist()) > 1e-8) return false;
    if (a.shaderInfo != b.shaderInfo || a.surfaceFlags != b.surfaceFlags || a.compileFlags != b.compileFlags) return false;
    for (int row = 0; row < 2; ++row) for (int axis = 0; axis < 3; ++axis)
        if (a.texMat[row][axis] != b.texMat[row][axis]) return false;
    for (int row = 0; row < 2; ++row) for (int axis = 0; axis < 4; ++axis)
        if (a.vecs[row][axis] != b.vecs[row][axis]) return false;
    return true;
}

// Keep render and IVP source brushes intact. The CM representation can remove
// an internal plane only when the adjacent volumes form one convex brush and
// coincident outer faces have the same material and texture mapping.
// sources[i] lists the entity brushes that collision brush i was built from, so
// VPhysics ledges can name their CM brush as retail does.
std::vector<brush_t> CollisionBrushes(entity_t& entity, std::vector<std::vector<const brush_t*>>& sources) {
    std::vector<brush_t> brushes;
    sources.clear();
    for (auto& brush : entity.brushes) {
        ClassifyCollisionBrush(brush); // EmitPhysicsModel still reads the originals.
        // Render-only brushes ($contentflag nonsolid) block nothing; emitting them
        // would only spend the 16-bit collision brush index.
        if (brush.contentFlags == 0 && !brush.recoveredContents) continue;
        brushes.push_back(brush);
        sources.push_back({&brush});
    }
    if (g_game->bspVersion != 29 && g_game->bspVersion != 37) return brushes;
    std::vector<Respawn::ConvexCellHull> hulls(brushes.size());
    std::vector<shaderInfo_t*> material(brushes.size(),nullptr);
    std::vector<std::size_t> parents(brushes.size());
    std::iota(parents.begin(),parents.end(),std::size_t{0});
    std::map<int,std::vector<std::size_t>> owners;
    for (std::size_t i = 0; i < brushes.size(); ++i) {
        auto& brush = brushes[i];
        bool compatible = brush.contentFlags != 0 && !brush.recoveredContents;
        std::vector<side_t> sides;
        for (const auto& side : brush.sides) if (!side.bevel) {
            sides.push_back(side);
            if (!material[i]) material[i] = side.shaderInfo;
            compatible &= side.planenum >= 0 && side.plane.normal() != g_vector3_identity &&
                          side.shaderInfo && side.shaderInfo == material[i] &&
                          !(side.compileFlags & (C_SKY|C_HINT|C_AREAPORTAL|C_SKIP));
            hulls[i].planes.push_back(BrushPlane(side));
            for (const auto& point : side.winding) hulls[i].points.push_back({point[0],point[1],point[2]});
        }
        if (!compatible || hulls[i].points.empty()) { material[i] = nullptr; continue; }
        brush.sides = std::move(sides);
        for (const auto& side : brush.sides) owners[side.planenum].push_back(i);
    }
    struct Candidate { std::size_t a,b; int plane; };
    std::vector<Candidate> candidates;
    for (const auto& entry : owners) {
        if (entry.first & 1) continue;
        const auto opposite = owners.find(entry.first ^ 1);
        if (opposite == owners.end()) continue;
        for (auto a : entry.second) for (auto b : opposite->second) {
            if (a == b || material[a] != material[b] || brushes[a].contentFlags != brushes[b].contentFlags) continue;
            const auto& x = brushes[a].minmax; const auto& y = brushes[b].minmax;
            bool overlap = true;
            for (int axis = 0; axis < 3; ++axis)
                overlap &= x.mins[axis] <= y.maxs[axis] && y.mins[axis] <= x.maxs[axis];
            if (overlap) candidates.push_back({a,b,entry.first});
        }
    }
    const auto root = [&](std::size_t i) {
        while (parents[i] != i) { parents[i] = parents[parents[i]]; i = parents[i]; }
        return i;
    };
    std::size_t merged = 0, budgetRejected = 0;
    bool changed;
    do {
        changed = false;
        for (const auto& candidate : candidates) {
            const auto a = root(candidate.a), b = root(candidate.b);
            if (a == b) continue;
            auto& first = brushes[a]; auto& second = brushes[b];
            std::size_t sa = first.sides.size(), sb = second.sides.size();
            for (std::size_t i = 0; i < first.sides.size(); ++i)
                if (first.sides[i].planenum == candidate.plane) sa = i;
            for (std::size_t i = 0; i < second.sides.size(); ++i)
                if (second.sides[i].planenum == (candidate.plane ^ 1)) sb = i;
            if (!Respawn::canMergeBrushHulls(hulls[a],sa,hulls[b],sb)) continue;
            std::vector<side_t> sides;
            for (std::size_t i = 0; i < first.sides.size(); ++i) if (i != sa) sides.push_back(first.sides[i]);
            bool compatible = true;
            for (std::size_t i = 0; i < second.sides.size(); ++i) if (i != sb) {
                const auto& side = second.sides[i];
                auto found = std::find_if(sides.begin(),sides.end(),[&](const side_t& previous) { return previous.planenum == side.planenum; });
                if (found == sides.end()) sides.push_back(side);
                else if (!SameCollisionFace(*found,side)) { compatible = false; break; }
            }
            if (!compatible || sides.size() > 255) continue;
            auto bounds = first.minmax; bounds.extend(second.minmax);
            brush_t joined = first;
            joined.sides = std::move(sides);
            if (!CreateBrushWindings(joined)) continue;
            brush_t bounded = joined;
            // The optimization must not make an otherwise representable input
            // exceed the native 8-bit count after edge bevels are generated.
            if (!AddBrushBevels(bounded,6+255)) { ++budgetRejected; continue; }
            joined.minmax = bounds;
            first = std::move(joined);
            // Rebuild only boundary vertices, rather than retaining every
            // internal tile corner and making long strip merges quadratic.
            hulls[a] = {};
            for (const auto& side : first.sides) {
                hulls[a].planes.push_back(BrushPlane(side));
                for (const auto& point : side.winding) hulls[a].points.push_back({point[0],point[1],point[2]});
            }
            hulls[b] = {};
            parents[b] = a;
            sources[a].insert(sources[a].end(), sources[b].begin(), sources[b].end());
            ++merged; changed = true;
        }
    } while (changed);
    if (merged) Sys_Printf("%9zu exact convex collision-brush merges\n",merged);
    if (budgetRejected) Sys_Printf("%9zu collision merges rejected by native bevel-plane budget\n",budgetRejected);
    std::vector<brush_t> result;
    std::vector<std::vector<const brush_t*>> kept;
    for (std::size_t i = 0; i < brushes.size(); ++i) if (root(i) == i) {
        AddBrushBevels(brushes[i]);
        result.push_back(std::move(brushes[i]));
        kept.push_back(std::move(sources[i]));
    }
    sources = std::move(kept);
    return result;
}

// Emits a collision brush and records its CM index for its source brushes.
void EmitCollisionBrush(brush_t& brush, const std::vector<const brush_t*>& sources) {
    Titanfall::EmitBrush(brush);
    for (const brush_t* source : sources)
        Titanfall::Bsp::cmBrushOfSource[source] = uint32_t(Titanfall::Bsp::cmBrushes.size() - 1);
}

using BoundsPoints = std::shared_ptr<const std::vector<Respawn::BoundsPoint>>;

struct PatchCollision {
    MinMax bounds;
    uint16_t header;
    int contents;
    bool modelOnly;
    BoundsPoints points;
};

// A cell's primitives, emitted as geo sets of up to GroupSize nearby primitives.
// Retail geo sets with more than one primitive store the index of their first
// entry in CM_PRIMITIVES (0x59), with per-primitive bounds in 0x5A.
struct PendingPrimitive { MinMax bounds; int index; int contents; uint8_t type; BoundsPoints points; };
constexpr std::size_t GroupSize = 8;

// The shape's own points give a rotated box as in retail. Points that do not span the bounds
// (a brush without windings) are replaced by the bounds' corners.
BoundsPoints ShapePoints(std::vector<Respawn::BoundsPoint> points, const MinMax &bounds) {
    MinMax span;
    for (const Respawn::BoundsPoint &p : points) span.extend(Vector3(p[0], p[1], p[2]));
    bool covers = !points.empty();
    for (int axis = 0; covers && axis < 3; ++axis)
        covers = span.mins[axis] <= bounds.mins[axis] + 0.5f && span.maxs[axis] >= bounds.maxs[axis] - 0.5f;
    if (!covers)
        for (int corner = 0; corner < 8; ++corner)
            points.push_back({corner & 1 ? bounds.maxs[0] : bounds.mins[0], corner & 2 ? bounds.maxs[1] : bounds.mins[1],
                              corner & 4 ? bounds.maxs[2] : bounds.mins[2]});
    return std::make_shared<const std::vector<Respawn::BoundsPoint>>(std::move(points));
}

BoundsPoints BrushPoints(const brush_t &brush, const MinMax &bounds) {
    std::vector<Respawn::BoundsPoint> points;
    for (const side_t &side : brush.sides)
        if (!side.bevel)
            for (const auto &p : side.winding) points.push_back({p[0], p[1], p[2]});
    return ShapePoints(std::move(points), bounds);
}

Titanfall::CMBound_t EncodeRotatedBounds(const std::vector<Respawn::BoundsPoint> &points) {
    Titanfall::CMBound_t bound = ZeroedRecord<Titanfall::CMBound_t>();
    try {
        const Respawn::CollisionBox box = Respawn::collisionBox(points);
        for (int axis = 0; axis < 3; ++axis) {
            bound.origin[axis] = box.origin[axis];
            bound.extents[axis] = box.extents[axis];
        }
        bound.cosine = box.cosine;
        bound.sine = box.sine;
    } catch (const std::exception &error) {
        Error("%s", error.what());
    }
    return bound;
}

Titanfall::CMBound_t EncodeBounds(const MinMax &minmax) {
    Titanfall::CMBound_t bound = ZeroedRecord<Titanfall::CMBound_t>();
    bound.cosine = -32768;
    try {
        for (int axis = 0; axis < 3; ++axis) {
            const auto encoded = Respawn::quantizeBoundsAxis(minmax.mins[axis], minmax.maxs[axis]);
            bound.origin[axis] = encoded.origin;
            bound.extents[axis] = encoded.extent;
        }
    } catch (const std::exception &error) {
        Error("%s", error.what());
    }
    return bound;
}

// Each patch becomes triangle-collision headers of at most MaxTriangles. Headers
// of 1-3 triangles use the loader's node-free path; larger ones carry
// 4 * ((n + 3) / 6) nodes, each holding the header's packed bounds, with
// per-triangle lowest/highest-Z vertex flags. This follows apex-to-titanfall-2's
// native_triangle_collision.py, which verified the flags against all 662,080
// Homestead triangles and tested the node layout in game. Triangles keep their own
// three vertices so the 10-bit base and 7-bit deltas stay in range.
constexpr std::size_t MaxTriangles = 300;

void EmitTricollHeader(const shaderInfo_t &shader, int contents, bool modelOnly,
                       const std::vector<std::array<Vector3, 3>> &triangles,
                       std::size_t firstTriangle, std::size_t triangleCount, std::vector<PatchCollision> &result) {
    if (Titanfall::Bsp::tricollHeaders.size() > 65535)
        Error("Tricoll header index exceeds its collision primitive field");
    PatchCollision out;
    for (std::size_t i = firstTriangle; i < firstTriangle + triangleCount; ++i)
        for (const Vector3 &point : triangles[i]) {
            for (int axis = 0; axis < 3; ++axis)
                if (!std::isfinite(point[axis])) Error("Nonfinite patch collision vertex");
            out.bounds.extend(point);
        }
    out.header = Titanfall::Bsp::tricollHeaders.size();
    out.contents = contents;
    out.modelOnly = modelOnly;
    std::vector<Respawn::BoundsPoint> shape;
    for (std::size_t i = firstTriangle; i < firstTriangle + triangleCount; ++i)
        for (const Vector3 &p : triangles[i]) shape.push_back({p[0], p[1], p[2]});
    out.points = ShapePoints(std::move(shape), out.bounds);
    const uint32_t texture = Titanfall::EmitTextureData(shader);
    if (texture > 32767) Error("Tricoll texture index exceeds its signed 16-bit field");
    Titanfall::TricollHeader_t header = ZeroedRecord<Titanfall::TricollHeader_t>();
    header.texdata = texture;
    header.texinfoFlags = static_cast<int16_t>(Titanfall::SurfaceFlags(shader) & 0xffff);
    // PHYSICS_TRIANGLES (0x46) holds the VPhysics hull of each solid header. An empty
    // lump makes the engine build them, which crashed R1Delta (GOALS.md, TF1-01).
    Respawn::PhysicsHull hull;
    if (contents & Respawn::PhysicsHullContents) {
        std::vector<Respawn::HullPoint> points;
        for (std::size_t i = firstTriangle; i < firstTriangle + triangleCount; ++i)
            for (const Vector3 &p : triangles[i]) points.push_back({p[0], p[1], p[2]});
        try {
            hull = Respawn::buildPhysicsHull(points);
        } catch (const std::exception &error) {
            Error("%s", error.what());
        }
        if (hull.gap > 2)
            Sys_Warning("VPhysics: the hull of triangle header %zu leaves geometry %.1f units outside\n",
                        Titanfall::Bsp::tricollHeaders.size(), hull.gap);
    }
    const std::vector<uint32_t> &prefix = hull.prefix;  // header vertices the hull indexes
    Titanfall::Bsp::tricollHulls.push_back(hull.blob);
    if (triangleCount * 3 + prefix.size() > 1024) Error("Tricoll header exceeds its 10-bit vertex field");
    header.numVerts = static_cast<int16_t>(prefix.size() + triangleCount * 3);
    header.numTris = static_cast<int16_t>(triangleCount);
    header.firstVert = Titanfall::Bsp::vertices.size();
    header.firstTri = Titanfall::Bsp::tricollTriangles.size();
    header.firstNode = Titanfall::Bsp::tricollNodes.size();
    header.org = Vector3(0);
    header.scale = 1;
    for (const uint32_t vertex : prefix)
        Titanfall::Bsp::vertices.push_back(triangles[firstTriangle + vertex / 3][vertex % 3]);
    for (std::size_t i = 0; i < triangleCount; ++i) {
        const auto& triangle = triangles[firstTriangle + i];
        Titanfall::Bsp::vertices.insert(Titanfall::Bsp::vertices.end(), triangle.begin(), triangle.end());
        Titanfall::TricollTriangle_t word = ZeroedRecord<Titanfall::TricollTriangle_t>();
        word.idx0 = static_cast<uint32_t>(prefix.size() + i * 3);
        word.idx1 = 1;
        word.idx2 = 2;
        word.unk = Respawn::triangleZOrder({triangle[0].z(), triangle[1].z(), triangle[2].z()}) << 4;
        Titanfall::Bsp::tricollTriangles.push_back(word);
        Titanfall::Bsp::tricollBevelStarts.push_back(0);
    }
    const std::size_t nodes = triangleCount <= 3 ? 0 : 4 * ((triangleCount + 3) / 6);
    if (nodes) {
        const Titanfall::CMBound_t box = EncodeBounds(out.bounds);
        Titanfall::Bsp::tricollNodes.insert(Titanfall::Bsp::tricollNodes.end(), nodes, box);
    }
    Titanfall::Bsp::tricollHeaders.push_back(header);
    Titanfall::Bsp::tricollHeaderContents.push_back(contents);
    result.push_back(out);
}

std::vector<PatchCollision> EmitPatchCollision(const entity_t &entity) {
    std::vector<PatchCollision> result;
    if (g_game->bspVersion != 37 && g_game->bspVersion != 29) return result;  // TF2 and TF1: same tricoll layouts
    struct TriangleBatch {
        const shaderInfo_t* shader;
        int contents;
        bool modelOnly;
        std::vector<std::array<Vector3,3>> triangles;
    };
    std::vector<TriangleBatch> batches;
    std::map<std::tuple<const shaderInfo_t*, int, bool>, std::size_t> batchIndex;
    std::vector<std::uint32_t> batchSizes;
    std::vector<std::uint32_t> batchOffsets;
    std::uint32_t entityTriangleCount = 0;
    if (!entity.patches) return result;

    // Recovered maps can carry one contents key per patch. Index these once
    // instead of scanning the entity's key list for each patch. Keep the first
    // value for duplicate keys, as entity_t::valueForKey does.
    Respawn::PrimitiveContents contentsOverrides;
    for (const auto& epair : entity.epairs)
        contentsOverrides.add(epair);
    for (const parseMesh_t *patch = entity.patches; patch; patch = patch->next) {
        const shaderInfo_t &shader = *patch->shaderInfo;
        int contents = shader.contentFlags;
        const char *overrideValue = contentsOverrides.find(patch->brushNum);
        if (overrideValue[0]) {
            char *end = nullptr;
            const auto value = std::strtoull(overrideValue, &end, 10);
            if (*end || value > 0xffffffffull) Error("Invalid recovered triangle contents");
            contents = static_cast<int>(value);
        }
        // Respawn shaders encode solidity in contentFlags, unlike Q3's C_SOLID.
        if (!contents || ((shader.compileFlags & C_SKY) && !overrideValue[0])) continue;
        const bool modelOnly = (shader.compileFlags & C_SKY) != 0;
        const mesh_t &mesh = patch->mesh;
        std::vector<std::array<Vector3, 3>> triangles;
        for (int y = 0; y + 1 < mesh.height; ++y) for (int x = 0; x + 1 < mesh.width; ++x) {
            const int first = x + y * mesh.width;
            const Vector3 points[] = {mesh.verts[first].xyz, mesh.verts[first + mesh.width].xyz,
                                      mesh.verts[first + mesh.width + 1].xyz, mesh.verts[first + 1].xyz};
            for (const auto &tri : {std::array<unsigned, 3>{0, 1, 2}, std::array<unsigned, 3>{0, 2, 3}}) {
                if (vector3_length(vector3_cross(points[tri[1]] - points[tri[0]], points[tri[2]] - points[tri[0]])) > 1e-6)
                    triangles.push_back({points[tri[0]], points[tri[1]], points[tri[2]]});
            }
        }
        if (triangles.empty()) continue;
        // Patches sharing material, contents and sky flag share headers, as in
        // retail (Coliseum: 184 headers for 16,632 triangles). One header per
        // patch exhausted TFO's 8192 virtual meshes and TF1's 8192 chainable
        // headers on large maps.
        const auto batchKey = std::make_tuple(&shader, contents, modelOnly);
        auto found = batchIndex.find(batchKey);
        if (found == batchIndex.end()) {
            found = batchIndex.emplace(batchKey, batches.size()).first;
            batches.push_back({&shader, contents, modelOnly, {}});
        }
        auto& target = batches[found->second].triangles;
        target.insert(target.end(), triangles.begin(), triangles.end());
    }
    // Order each batch spatially (Morton order of triangle centroids over the
    // entity bounds) so every header the partitioner cuts from it is compact.
    MinMax entityBounds;
    for (const auto& batch : batches)
        for (const auto& triangle : batch.triangles)
            for (const auto& point : triangle) entityBounds.extend(point);
    for (auto& batch : batches) {
        const auto morton = [&](const std::array<Vector3, 3>& triangle) {
            std::uint64_t code = 0;
            for (int axis = 0; axis < 3; ++axis) {
                const double size = std::max(1e-6, double(entityBounds.maxs[axis]) - entityBounds.mins[axis]);
                const double centre = (double(triangle[0][axis]) + triangle[1][axis] + triangle[2][axis]) / 3;
                const auto cell = static_cast<std::uint64_t>(std::clamp((centre - entityBounds.mins[axis]) / size, 0.0, 1.0) * 1023.0);
                for (int bit = 0; bit < 10; ++bit) code |= ((cell >> bit) & 1ull) << (3 * bit + axis);
            }
            return code;
        };
        std::stable_sort(batch.triangles.begin(), batch.triangles.end(),
                         [&](const auto& a, const auto& b) { return morton(a) < morton(b); });
        if (batch.triangles.size() > 0xffffffffull - entityTriangleCount)
            Error("Entity patch triangle count exceeds 32 bits");
        batchOffsets.push_back(entityTriangleCount);
        batchSizes.push_back(static_cast<std::uint32_t>(batch.triangles.size()));
        entityTriangleCount += static_cast<std::uint32_t>(batch.triangles.size());
    }
    if (!batches.empty()) {
        std::vector<std::uint16_t> precedingCounts;
        for (const auto& header : Titanfall::Bsp::tricollHeaders)
            precedingCounts.push_back(static_cast<std::uint16_t>(header.numTris));
        // Selection runs over the whole entity before material/header cuts, so
        // an edge between patches or materials still gets its bevels.
        std::vector<Respawn::BevelTriangle> entityTriangles;
        entityTriangles.reserve(entityTriangleCount);
        for (const auto& batch : batches)
            for (const auto& triangle : batch.triangles) {
                Respawn::BevelTriangle t;
                for (int k = 0; k < 3; ++k)
                    for (int axis = 0; axis < 3; ++axis) t[k][axis] = triangle[k][axis];
                entityTriangles.push_back(t);
            }
        const std::vector<std::vector<std::uint32_t>> references = Respawn::selectTricollBevels(entityTriangles);
        try {
            const auto chunks = Respawn::partitionTricollBevels(
                g_game->bspVersion == 29 ? 10 : 11, precedingCounts, batchSizes, references, MaxTriangles);
            for (const auto& chunk : chunks) {
                const auto& batch = batches[chunk.batch];
                EmitTricollHeader(*batch.shader, batch.contents, batch.modelOnly, batch.triangles,
                                 chunk.firstTriangle - batchOffsets[chunk.batch], chunk.triangleCount, result);
            }
            std::size_t dropped = 0;
            for (const auto& chunk : chunks) dropped += chunk.droppedReferences;
            if (dropped)
                Sys_Warning("%zu triangle collision bevels dropped: their headers exceed the chain index field\n", dropped);
            for (std::size_t h = 0; h < chunks.size(); ++h) {
                const auto& encoded = chunks[h].bevels;
                auto& header = Titanfall::Bsp::tricollHeaders[precedingCounts.size() + h];
                header.firstBevelIndex = Titanfall::Bsp::tricollBevelIndices.size();
                header.numBevelIndexes = encoded.indexCount;
                Titanfall::Bsp::tricollBevelIndices.insert(Titanfall::Bsp::tricollBevelIndices.end(),
                                                        encoded.words.begin(), encoded.words.end());
                for (std::size_t i = 0; i < chunks[h].triangleCount; ++i) {
                    auto& word = Titanfall::Bsp::tricollTriangles[header.firstTri + i];
                    word.unk = (word.unk & 0xf0u) | encoded.counts[i];
                    Titanfall::Bsp::tricollBevelStarts[header.firstTri + i] = encoded.starts[i];
                }
            }
        } catch (const std::exception& error) {
            Error("%s", error.what());
        }
    }
    return result;
}

// Geo sets for primitive groups. A group of one primitive is stored inline in its
// geo set; a larger group is one CM_PRIMITIVES range, and its geo set word is
// (first << 8) | contents, as in retail, where every primitive in a set shares
// the set's contents. Groups are built once, so primitives are not duplicated.
struct PrimitiveGroup { MinMax bounds; std::vector<PendingPrimitive> members; uint32_t first = 0; uint16_t straddle = 0; };

std::vector<PrimitiveGroup> GroupPrimitives(std::vector<PendingPrimitive> primitives, float cellSize) {
    const auto key = [cellSize](const PendingPrimitive &p) {
        const Vector3 c = (p.bounds.mins + p.bounds.maxs) * 0.5f;
        return std::make_tuple(p.contents, (int64_t)floor(c.x() / cellSize), (int64_t)floor(c.y() / cellSize), c.z());
    };
    std::sort(primitives.begin(), primitives.end(), [&](const PendingPrimitive &a, const PendingPrimitive &b) { return key(a) < key(b); });
    std::vector<PrimitiveGroup> groups;
    for (std::size_t i = 0; i < primitives.size(); ++i) {
        const auto k = key(primitives[i]);
        if (groups.empty() || groups.back().members.size() == GroupSize ||
            std::get<0>(key(groups.back().members.front())) != std::get<0>(k) ||
            std::get<1>(key(groups.back().members.front())) != std::get<1>(k) ||
            std::get<2>(key(groups.back().members.front())) != std::get<2>(k))
            groups.emplace_back();
        PrimitiveGroup &group = groups.back();
        group.members.push_back(primitives[i]);
        group.bounds.extend(primitives[i].bounds.mins);
        group.bounds.extend(primitives[i].bounds.maxs);
    }
    return groups;
}

// Writes each multi-primitive group's CM_PRIMITIVES range.
void AllocateGroups(std::vector<PrimitiveGroup> &groups) {
    for (PrimitiveGroup &group : groups) {
        if (group.members.size() == 1) continue;
        group.first = static_cast<uint32_t>(Titanfall::Bsp::cmPrimitives.size());
        if (group.first + group.members.size() > 65536)
            Error("Collision primitive index exceeds 16 bits");
        for (const PendingPrimitive &p : group.members) {
            if (p.index < 0 || p.index > 65535) Error("Collision shape index exceeds 16 bits");
            Titanfall::CMPrimitive_t &primitive = Titanfall::Bsp::cmPrimitives.emplace_back();
            primitive.uniqueContentsIndex = Titanfall::EmitUniqueContents(p.contents);
            primitive.collisionShapeIndex = p.index;
            primitive.collisionShapeType = p.type;
            Titanfall::Bsp::cmPrimitiveBounds.push_back(EncodeRotatedBounds(*p.points));
        }
    }
}

void EmitGroupGeoSet(const PrimitiveGroup &group) {
    if (group.members.size() == 1) {
        const PendingPrimitive &only = group.members.front();
        if (only.index < 0 || only.index > 65535)
            Error("Collision shape index exceeds 16 bits");
        Titanfall::CMGeoSet_t &set = Titanfall::Bsp::cmGeoSets.emplace_back();
        set.straddleGroup = group.straddle;
        set.primitiveCount = 1;
        set.uniqueContentsIndex = Titanfall::EmitUniqueContents(only.contents);
        set.collisionShapeIndex = only.index;
        set.collisionShapeType = only.type;
        Titanfall::Bsp::cmGeoSetBounds.push_back(EncodeRotatedBounds(*only.points));
        return;
    }
    Titanfall::CMGeoSet_t &set = Titanfall::Bsp::cmGeoSets.emplace_back();
    set.straddleGroup = group.straddle;
    set.primitiveCount = static_cast<uint16_t>(group.members.size());
    set.uniqueContentsIndex = Titanfall::EmitUniqueContents(group.members.front().contents);
    set.collisionShapeIndex = group.first;
    set.collisionShapeType = 0;
    std::vector<Respawn::BoundsPoint> points;
    for (const PendingPrimitive &p : group.members) points.insert(points.end(), p.points->begin(), p.points->end());
    Titanfall::Bsp::cmGeoSetBounds.push_back(EncodeRotatedBounds(points));
}

// Model cells: every primitive belongs to the one cell, so group them directly.
void EmitPrimitiveGroups(std::vector<PendingPrimitive> &pending) {
    std::vector<PrimitiveGroup> groups = GroupPrimitives(pending, 1e30f);
    AllocateGroups(groups);
    for (const PrimitiveGroup &group : groups)
        EmitGroupGeoSet(group);
    pending.clear();
}
} // namespace

/*
    EmitCollisionGrid()
    Emits brushes of entity into bsp
*/
void Titanfall::EmitCollisionGrid( entity_t &e ) {
    std::vector<std::vector<const brush_t*>> sources;
    auto collisionBrushes = CollisionBrushes(e, sources);
    const auto sourcesOf = [&](const brush_t* brush) -> const auto& { return sources.at(std::size_t(brush - collisionBrushes.data())); };
    std::vector<brush_t*> gridBrushes;
    std::vector<brush_t*> modelBrushes;

    MinMax gridSize;
    const auto patches = EmitPatchCollision(e);
    bool gridPatches = false;
    for (const auto &patch : patches) if (!patch.modelOnly) { gridSize.extend(patch.bounds); gridPatches = true; }

    // Sort brushes
    for( brush_t &brush : collisionBrushes ) {
        int skySides = 0;

        for( const side_t &side : brush.sides ) {
            if( side.bevel )
                continue;

            if( CHECK_FLAG(side.shaderInfo->compileFlags,C_SKY) )
                skySides++;
        }

        if( skySides ) {
            modelBrushes.emplace_back( &brush );
            continue;
        }

        gridBrushes.emplace_back( &brush );
        gridSize.extend( brush.minmax );
    }

    //Sys_Warning( "Grid brushes: %li\n", gridBrushes.size() );
    //Sys_Warning( "Model brushes: %li\n", modelBrushes.size() );

    // Emit grid brushes
    // Sky-only or patch-only worlds have no ordinary grid-brush bounds.
    if (gridBrushes.empty() && !gridPatches)
        gridSize.extend(Vector3(0, 0, 0));
    // Other models may already have emitted brushes; only index our own.
    const std::size_t firstBrush = Titanfall::Bsp::cmBrushes.size();
    for( brush_t *brush : gridBrushes )
        EmitCollisionBrush( *brush, sourcesOf(brush) );

    // Worldspawn size
    Vector3 size = gridSize.maxs - gridSize.mins;

    // Choose scale
    // The limit seems to be 128x128, try to use size of 256 or higher
    float scale = 256;
    int x, y;
    x = ceil(size.x() / scale) + 2;
    y = ceil(size.y() / scale) + 2;
    while( x > 128 || y > 128 ) {
        scale += 16;
        x = ceil(size.x() / scale) + 2;
        y = ceil(size.y() / scale) + 2;
    }
    // Every primitive joins a GeoSet group in each cell it touches, and the cell
    // ranges are 16 bits. Large maps with big brushes overflow at the smallest
    // scale, so coarsen the grid until the estimated total fits.
    std::vector<PendingPrimitive> gridPrimitives;
    for (std::size_t index = 0; index < gridBrushes.size(); index++) {
        const Titanfall::CMBrush_t &brush = Titanfall::Bsp::cmBrushes.at(firstBrush + index);
        MinMax bounds;
        bounds.mins = brush.origin - brush.extents;
        bounds.maxs = brush.origin + brush.extents;
        gridPrimitives.push_back({bounds, brush.index, gridBrushes.at(index)->contentFlags, 0,
                                  BrushPoints(*gridBrushes.at(index), bounds)});
    }
    for (const auto &patch : patches)
        if (!patch.modelOnly) gridPrimitives.push_back({patch.bounds, patch.header, patch.contents, 0x40, patch.points});
    const auto estimateGeoSets = [&gridPrimitives](float cellSize) {
        std::size_t total = Titanfall::Bsp::cmGeoSets.size();
        for (const PrimitiveGroup &group : GroupPrimitives(gridPrimitives, cellSize)) {
            const MinMax &b = group.bounds;
            total += (std::size_t)(floor(b.maxs.x() / cellSize) - floor(b.mins.x() / cellSize) + 1) *
                     (std::size_t)(floor(b.maxs.y() / cellSize) - floor(b.mins.y() / cellSize) + 1);
        }
        return total;
    };
    while (estimateGeoSets(scale) > 60000 && scale < 65536) {
        scale *= 1.25f;
        x = ceil(size.x() / scale) + 2;
        y = ceil(size.y() / scale) + 2;
    }
    Sys_FPrintf( SYS_VRB, "       Grid scale is: %f\n", scale );

    Titanfall::CMGrid_t &grid = Titanfall::Bsp::cmGrid.emplace_back();
    grid.scale = scale;
    grid.xOffset = floor(gridSize.mins.x() / grid.scale) - 1;
    grid.yOffset = floor(gridSize.mins.y() / grid.scale) - 1;
    grid.xCount = ceil(size.x() / grid.scale) + 2;
    grid.yCount = ceil(size.y() / grid.scale) + 2;
    grid.brushSidePlaneOffset = 1;  // 1 plane for Cells/Portals

    // Group the grid's primitives once, then give each cell every group it overlaps.
    std::vector<PrimitiveGroup> groups = GroupPrimitives(gridPrimitives, grid.scale);
    AllocateGroups(groups);
    std::vector<std::vector<uint32_t>> cellGroups(std::size_t(grid.xCount) * grid.yCount);
    uint32_t straddling = 0;
    for (uint32_t g = 0; g < groups.size(); ++g) {
        const MinMax &b = groups[g].bounds;
        const int x0 = std::max(0, (int)floor(b.mins.x() / grid.scale) - grid.xOffset);
        const int x1 = std::min(grid.xCount - 1, (int)floor(b.maxs.x() / grid.scale) - grid.xOffset);
        const int y0 = std::max(0, (int)floor(b.mins.y() / grid.scale) - grid.yOffset);
        const int y1 = std::min(grid.yCount - 1, (int)floor(b.maxs.y() / grid.scale) - grid.yOffset);
        // A trace tests a group that lies in several cells once: the engine keeps one stamp per
        // number and skips a geo set whose stamp is current (TFO engine.dll 0x250d76, 0x251405).
        // So every group needs its own number. 0 means "always test".
        if ((x1 > x0 || y1 > y0) && straddling < 65535) groups[g].straddle = static_cast<uint16_t>(++straddling);
        for (int y = y0; y <= y1; ++y)
            for (int x = x0; x <= x1; ++x) cellGroups[std::size_t(y) * grid.xCount + x].push_back(g);
    }

    grid.straddleGroupCount = static_cast<int32_t>(straddling + 1);

    // Make GridCells
    for (int32_t y = 0; y < grid.yCount; y++) {
        for (int32_t x = 0; x < grid.xCount; x++) {
            MinMax cellMinmax;
            cellMinmax.mins = Vector3((x + grid.xOffset) * grid.scale,
                                      (y + grid.yOffset) * grid.scale,
                                       gridSize.mins.z());
            cellMinmax.maxs = Vector3((x + grid.xOffset + 1) * grid.scale,
                                      (y + grid.yOffset + 1) * grid.scale,
                                       gridSize.maxs.z());

            // Sys_Printf("Worldspawn: %f %f %f : %f %f %f\n",
            //            Titanfall::Bsp::models[0].minmax.mins.x(),
            //            Titanfall::Bsp::models[0].minmax.mins.y(),
            //            Titanfall::Bsp::models[0].minmax.mins.z(),
            //            Titanfall::Bsp::models[0].minmax.maxs.x(),
            //            Titanfall::Bsp::models[0].minmax.maxs.y(),
            //            Titanfall::Bsp::models[0].minmax.maxs.z());
            // Sys_Printf("Cell      : %f %f %f : %f %f %f\n",
            //            cellMinmax.mins.x(), cellMinmax.mins.y(), cellMinmax.mins.z(),
            //            cellMinmax.maxs.x(), cellMinmax.maxs.y(), cellMinmax.maxs.z());

            if (Titanfall::Bsp::cmGeoSets.size() > 65535)
                Error("Collision grid-cell start exceeds 16 bits");
            Titanfall::CMGridCell_t &cell = Titanfall::Bsp::cmGridCells.emplace_back();
            cell.start = Titanfall::Bsp::cmGeoSets.size();

            for (uint32_t g : cellGroups[std::size_t(y) * grid.xCount + x])
                EmitGroupGeoSet(groups[g]);

            if (Titanfall::Bsp::cmGeoSets.size() - cell.start > 65535)
                Error("Collision grid-cell count exceeds 16 bits");
            cell.count = Titanfall::Bsp::cmGeoSets.size() - cell.start;
        }
    }

    std::size_t numGeoSets, numPrimitives;
    numGeoSets = Titanfall::Bsp::cmGeoSets.size();
    numPrimitives = Titanfall::Bsp::cmPrimitives.size();
    Sys_FPrintf( SYS_VRB, "       Grid ( %i : %i ) has %li GeoSets and %li Primitives\n", grid.xCount, grid.yCount, numGeoSets, numPrimitives );

    // Emit model brushes
    for( brush_t *brush : modelBrushes )
        EmitCollisionBrush( *brush, sourcesOf(brush) );

    if (Titanfall::Bsp::cmGeoSets.size() > 65535)
        Error("Collision model-cell start exceeds 16 bits");
    Titanfall::CMGridCell_t &cell = Titanfall::Bsp::cmGridCells.emplace_back();
    cell.start = Titanfall::Bsp::cmGeoSets.size();

    std::vector<PendingPrimitive> pending;
    for( std::size_t i = 0; i < modelBrushes.size(); i++ ) {
        Titanfall::CMBrush_t &brush = Titanfall::Bsp::cmBrushes.at(firstBrush + gridBrushes.size() + i);

        MinMax brushMinmax;
        brushMinmax.mins = brush.origin - brush.extents;
        brushMinmax.maxs = brush.origin + brush.extents;

        pending.push_back({brushMinmax, brush.index, modelBrushes.at(i)->contentFlags, 0, BrushPoints(*modelBrushes.at(i), brushMinmax)});
    }
    // Like sky brushes, recovered sky collision belongs to the global world
    // cell. Duplicating map-sized sky triangles into every XY cell overflows
    // native 16-bit cell ranges even for small retail maps.
    for (const auto &patch : patches) if (patch.modelOnly) pending.push_back({patch.bounds, patch.header, patch.contents, 0x40, patch.points});
    EmitPrimitiveGroups(pending);

    numGeoSets = Titanfall::Bsp::cmGeoSets.size() - numGeoSets;
    numPrimitives = Titanfall::Bsp::cmPrimitives.size() - numPrimitives;
    Sys_FPrintf( SYS_VRB, "       Worldspawn model has %li GeoSets and %li Primitives\n", numGeoSets, numPrimitives );

    if (Titanfall::Bsp::cmGeoSets.size() - cell.start > 65535)
        Error("Collision model-cell count exceeds 16 bits");
    cell.count = Titanfall::Bsp::cmGeoSets.size() - cell.start;
}

/*
    EmitModelGridCell()
    Emits brushes of entity into bsp
*/
void Titanfall::EmitModelGridCell( entity_t &e ) {
    std::vector<std::vector<const brush_t*>> sources;
    auto collisionBrushes = CollisionBrushes(e, sources);
    const auto patches = EmitPatchCollision(e);
    std::size_t offset = Titanfall::Bsp::cmBrushes.size();

    for( std::size_t k = 0; k < collisionBrushes.size(); ++k )
        EmitCollisionBrush( collisionBrushes[k], sources[k] );

    if (Titanfall::Bsp::cmGeoSets.size() > 65535)
        Error("Collision model-cell start exceeds 16 bits");
    Titanfall::CMGridCell_t &cell = Titanfall::Bsp::cmGridCells.emplace_back();
    cell.start = Titanfall::Bsp::cmGeoSets.size();

    std::vector<PendingPrimitive> pending;
    std::size_t i = 0;
    for( brush_t &b : collisionBrushes ) {
        Titanfall::CMBrush_t &brush = Titanfall::Bsp::cmBrushes.at(offset + i);

        MinMax brushMinmax;
        brushMinmax.mins = brush.origin - brush.extents;
        brushMinmax.maxs = brush.origin + brush.extents;

        pending.push_back({brushMinmax, brush.index, b.contentFlags, 0, BrushPoints(b, brushMinmax)});

        i++;
    }

    for (const auto &patch : patches) pending.push_back({patch.bounds, patch.header, patch.contents, 0x40, patch.points});
    EmitPrimitiveGroups(pending);
    if (Titanfall::Bsp::cmGeoSets.size() - cell.start > 65535)
        Error("Collision model-cell count exceeds 16 bits");
    cell.count = Titanfall::Bsp::cmGeoSets.size() - cell.start;
}

// Source's "thin" flag on a brush side. Retail sets it on the sides whose shortest edge is at
// most 16 units: 99.1 to 100% of 19,222 sides with a face on three maps. The engine only hands it
// out with a brush's planes (TFO engine.dll 0x25165f), next to the bevel flag.
static uint16_t ThinSide(const side_t &side) {
    if (side.bevel || side.winding.size() < 3) return 0;
    for (std::size_t i = 0; i < side.winding.size(); ++i) {
        const auto &a = side.winding[i], &b = side.winding[(i + 1) % side.winding.size()];
        const double length = std::hypot(double(a[0]) - b[0], double(a[1]) - b[1], double(a[2]) - b[2]);
        if (length > 0.1 && length <= 16.01) return 0x8000;  // shorter edges are duplicated points
    }
    return 0;
}

/*
    EmitBrushSideProperty()
    Returns a brush side property for the side's texture. The texture index
    has 14 bits below the bevel and thin flags: traces mask it with 0x3fff in both games
    (TFO engine.dll 0x2451f1, TF2 engine.dll 0x128c52).
*/
static uint16_t EmitBrushSideProperty(const shaderInfo_t &shader) {
    const uint32_t texture = Titanfall::EmitTextureData(shader);
    if (texture > 0x3fff)
        Error("Collision side texture index %u exceeds its 14-bit field", texture);
    return texture;
}

/*
    EmitBrush()
    Emits a brush into bsp
*/
void Titanfall::EmitBrush(brush_t &brush) {
    ClassifyCollisionBrush(brush);

    if (Titanfall::Bsp::cmBrushes.size() > 65535)
        Error("Collision brush index exceeds 16 bits");
    Titanfall::CMBrush_t &b = Titanfall::Bsp::cmBrushes.emplace_back();

    b.extents = brush.minmax.extents();
    b.origin = brush.minmax.origin();
    b.index = Titanfall::Bsp::cmBrushes.size() - 1;
    b.planeCount = 0;
    b.nonDiscardPlaneCount = 0;
    // All brushes need this prefix, including boxes after non-axial brushes.
    // It also locates the side properties at 6 * brush.index + sidePlaneIndex.
    b.sidePlaneIndex = Titanfall::Bsp::cmBrushSidePlaneOffsets.size();

    std::vector<side_t>  axialSides;
    std::vector<side_t>  cuttingSides;
    for (const side_t &side : brush.sides) {
        Vector3 normal = side.plane.normal();
        SnapNormal(normal);
        if ((normal[0] == -1.0f || normal[0] == 1.0f || (normal[0] == 0.0f && normal[1] == 0.0f)
          || normal[1] == -1.0f || normal[1] == 1.0f || (normal[1] == 0.0f && normal[2] == 0.0f)
          || normal[2] == -1.0f || normal[2] == 1.0f || (normal[2] == 0.0f && normal[0] == 0.0f)) && !side.bevel) {
            // Axial
            axialSides.emplace_back(side);
        }
        // Not Axial
        cuttingSides.emplace_back(side);
    }

    // -X +X -Y +Y -Z +Z
    // Retail Glitch/Angel City brushes discard axial slots on the side their
    // cutting planes face; that only agrees with negative-first ordering.
    // Sloped brushes can have missing axial faces; these must have null shaders.
    side_t sortedAxialSides[6]{};
    sortedAxialSides[0].plane=Plane3(-1, 0, 0, 0);
    sortedAxialSides[1].plane=Plane3(+1, 0, 0, 0);
    sortedAxialSides[2].plane=Plane3(0, -1, 0, 0);
    sortedAxialSides[3].plane=Plane3(0, +1, 0, 0);
    sortedAxialSides[4].plane=Plane3(0, 0, -1, 0);
    sortedAxialSides[5].plane=Plane3(0, 0, +1, 0);
    // The bsp brushes are AABBs + cutting planes
    // Surface flags are indexed first for AABB ( first 6 planes ) then for the rest
    // Radiant brushes are made purely of planes so we dont have a guarantee that we'll get the
    // Axial ones which define the AABB, that's why we first sort them
    for (const side_t &side : axialSides) {
        Vector3 normal = side.plane.normal();
        SnapNormal(normal);

        if (normal[0] == -1.0f) {
            sortedAxialSides[0] = side;
        } else if (normal[0] == 1.0f) {
            sortedAxialSides[1] = side;
        }

        if (normal[1] == -1.0f) {
            sortedAxialSides[2] = side;
        } else if (normal[1] == 1.0f) {
            sortedAxialSides[3] = side;
        }

        if (normal[2] == -1.0f) {
            sortedAxialSides[4] = side;
        } else if (normal[2] == 1.0f) {
            sortedAxialSides[5] = side;
        }
    }

    for (int i = 0; i < 6; i++) {
        side_t side = sortedAxialSides[i];
        if (side.shaderInfo != nullptr) {
            Titanfall::Bsp::cmBrushSideProperties.emplace_back(EmitBrushSideProperty(*side.shaderInfo) | ThinSide(side));
        } else {
            Titanfall::Bsp::cmBrushSideProperties.emplace_back(MASK_DISCARD);
            // TODO: ensure BrushSideProperty indexes tools/toolsnodraw
            // -- either always emit nodraw as the first TextureData, or EmitTextureData here & now
        }

        Vector3  s_axis, t_axis;
        ComputeAxisBase(side.plane.normal(), s_axis, t_axis);
        auto &tv = Titanfall::Bsp::cmBrushSideTexVecs.emplace_back();
        tv.s_axis = s_axis;  tv.s_offset = side.texMat[0][2];
        tv.t_axis = t_axis;  tv.t_offset = side.texMat[1][2];
    }

    const shaderInfo_t* fallbackShader = nullptr;
    for (const auto& side : brush.sides)
        if (!side.bevel && side.shaderInfo) { fallbackShader = side.shaderInfo; break; }
    const bool nativeBevels = g_game->bspVersion == 29 || g_game->bspVersion == 37;
    for (int pass = 0; pass < (nativeBevels ? 2 : 1); ++pass) {
        for (const side_t& side : cuttingSides) {
            if (side.bevel != (pass != 0)) continue;
            const Plane3 plane = side.plane.normal() != g_vector3_identity ? side.plane : Plane3(mapplanes[side.planenum].plane);
            Vector3 normal = plane.normal();
            SnapNormal(normal);
            if (normal[0] == -1.0f || normal[0] == 1.0f || (normal[0] == 0.0f && normal[1] == 0.0f)
                || normal[1] == -1.0f || normal[1] == 1.0f || (normal[1] == 0.0f && normal[2] == 0.0f)
                || normal[2] == -1.0f || normal[2] == 1.0f || (normal[2] == 0.0f && normal[0] == 0.0f)) continue;
            if (b.planeCount == 255) {
                // Bevels only smooth hull traces; drop what does not fit rather than fail.
                if (pass == 0) Error("Collision brush has more than 255 non-axial sides");
                static std::size_t droppedBevels = 0;
                if (droppedBevels++ == 0) Sys_Warning("Collision brush exceeds 255 non-axial sides with bevels; extra bevels dropped\n");
                continue;
            }
            Titanfall::EmitPlane(plane);
            ++b.planeCount;
            const auto* shader = side.shaderInfo ? side.shaderInfo : fallbackShader;
            const uint16_t property = shader ? EmitBrushSideProperty(*shader) : 0;
            Titanfall::Bsp::cmBrushSideProperties.push_back(property | (side.bevel ? MASK_DISCARD : ThinSide(side)));
            Titanfall::Bsp::cmBrushSidePlaneOffsets.push_back(0);
            auto& tv = Titanfall::Bsp::cmBrushSideTexVecs.emplace_back();
            ComputeAxisBase(normal,tv.s_axis,tv.t_axis);
            tv.s_offset = side.shaderInfo ? side.texMat[0][2] : 0;
            tv.t_offset = side.shaderInfo ? side.texMat[1][2] : 0;
        }
        if (pass == 0) b.nonDiscardPlaneCount = b.planeCount;
    }
    if (b.planeCount) b.sidePlaneIndex = Titanfall::Bsp::cmBrushSidePlaneOffsets.size() - b.planeCount;

}

/*
    EmitUniqueContents()
    Emits collision flags and returns index to them
*/
int Titanfall::EmitUniqueContents(int flags) {
    for( int i = 0; i < Titanfall::Bsp::cmUniqueContents.size(); i++ ) {
        if( Titanfall::Bsp::cmUniqueContents.at(i) == flags )
            return i;
    }

    if (Titanfall::Bsp::cmUniqueContents.size() >= 256)
        Error("Collision contents index exceeds 8 bits");
    Titanfall::Bsp::cmUniqueContents.emplace_back( flags );

    return Titanfall::Bsp::cmUniqueContents.size() - 1;
}
