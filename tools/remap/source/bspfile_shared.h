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

#pragma once

#include <array>
#include <functional>

#include "remap.h"
#include "respawn/lightmap.h"
#include <set>
#include <map>
#include <string>


/*
    Stores things supported bsp versions share

    If it starts with "bsp" it gets saved in a .bsp
    If it starts with "ent" it gets saved in a .ent
    The rest are just helpers and dont get saved
*/
namespace Shared {
    /* Structs */
    struct Vertex_t {
        Vector3  xyz;
        Vector3  normal;
        Vector2  textureUV;
        Color4b  colour;
        Vector2  lightmapUV;
        Vector2  lightmapStep;
        // TODO: tangentIndices / Quaternion
    };

    struct Mesh_t {
        MinMax                 minmax;
        shaderInfo_t          *shaderInfo;
        int                    lightmapPage = -1;
        bool                   noCollision = false;
        int                    cellKey = -1;  // visibility cell; meshes merge only within one
        int                    cubemap = -1;  // by envmap_volume or brush side; -1: by the mesh's position
        int                    overlayOf = -1;  // a second layer over this mesh, sharing its lightmap ("-overlays")
        std::vector<Vertex_t>  vertices;
        std::vector<uint16_t>  triangles;
    };

    // Optional, for multi-cell maps: splits a brush face (polygon, outward
    // normal) into one piece per visibility cell, returning each piece with its
    // cell. Meshes then merge only within a cell, as retail meshes do (Apex S3:
    // 92-99% of world meshes lie in a single cell), so cells can cull them.
    inline std::function<std::vector<std::pair<std::vector<std::array<double, 3>>, int>>(
        const std::vector<std::array<double, 3>> &, const std::array<double, 3> &)> splitFaceByCells;

    // Optional (Apex): materials drawn again over another one, from the "-overlays" file: material
    // to overlay, both without "textures/". Season 30 has no world shader for glowing parts.
    inline std::map<std::string, std::string> overlays;
    void ReadOverlays(const char *filename);

    // Optional (Titanfall 1 and 2): the cubemap of a flat face, from the whole side's centre and
    // outward normal. Meshes merge only with others of the same cubemap.
    inline std::function<int(const shaderInfo_t &shader, const Vector3 &centre, const Vector3 &normal)> sideCubemap;

    // Optional (Titanfall 2 and Apex): the cubemap of the envmap_volume around a point, or -1. Asked
    // before meshes merge: a merged mesh's centre says nothing about where its parts are.
    inline std::function<int(const Vector3 &point)> volumeCubemap;

    // Where an entity stands: its brushes are kept around its "origin" and turned by its "angles".
    // Lighting needs them where the game shows them. The world and an entity without keys stay put.
    struct Placement_t {
        Vector3  origin = Vector3(0, 0, 0);
        Vector3  axes[3] = {Vector3(1, 0, 0), Vector3(0, 1, 0), Vector3(0, 0, 1)};

        Vector3 direction(const Vector3 &v) const { return axes[0] * v.x() + axes[1] * v.y() + axes[2] * v.z(); }
        Vector3 point(const Vector3 &v) const { return origin + direction(v); }
    };

    struct Island_t {
        MinMax2D  bounds;
        int       mesh;
    };

    struct visRef_t {
        MinMax    minmax;
        uint16_t  index;  // index to mesh / model
        int       cellKey = -1;  // world mesh split to one visibility cell (Mesh_t::cellKey)
        bool      sharedWithWorld = false;  // recovered sky prop also referenced by gameplay
    };

    struct visNode_t {
        MinMax                  minmax;
        std::vector<visNode_t>  children;
        std::vector<visRef_t>   refs;
    };

    /* Vectors */
    inline std::vector<Mesh_t>    meshes;
    inline std::vector<visRef_t>  visRefs;
    inline visNode_t              visRoot;
    inline std::vector<Island_t>  islands;

    /* Lightmaps */
    inline float        luxelSize = 16.0f;       // world units per lightmap texel; worldspawn "_remap_luxelsize"
    inline unsigned     lightmapPageSize = 1024;     // worldspawn "_remap_lightmap_pagesize"
    constexpr unsigned  lightmapGutter = 2;      // texels kept clear around each chart
    inline bool                    lightmapsEnabled = false;  // set by writers that bake lightmaps
    inline bool                    lightmapByMaterial = false;  // worldspawn "_remap_lightmap_by_material"
    inline Respawn::LightmapAtlas  lightmapAtlas;
    /* Functions */
    void MakeMeshes(const entity_t &e);
    Placement_t EntityPlacement(const entity_t &e);
    void PlaceMeshes(const Placement_t &placement);
    bool PropLightingOrigin(const entity_t &e, Vector3 &point);
    void MakeVisReferences();
    visNode_t MakeVisTree(std::vector<Shared::visRef_t> refs, float parentCost);
    void MergeVisTree(Shared::visNode_t &node);
    void MakeLightmapUVs();
}
