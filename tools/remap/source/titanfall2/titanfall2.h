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

#include "../titanfall/titanfall.h"
#include "qmath.h"
#include <array>
#include <cstdint>
#include <memory>
#include <vector>
#include "../remap.h"
#include "../lump_names.h"


void WriteR2EntFiles(const char* filename);

void LoadR2BSPFile( rbspHeader_t *header, const char *filename );
void WriteR2BSPFile(const char* filename);
void CompileR2BSPFile();


/* -------------------------------------------------------------------------------

   abstracted bsp globals

   ------------------------------------------------------------------------------- */


namespace Respawn::Bake { class TriangleMesh; }

namespace Titanfall2 {
    void SetUpGameLump();
    void EmitStaticProp(entity_t &e, int kind);
    // Reads a static prop's model for the light bake (TF1 and TF2): records where its probe
    // goes and, when `shadows`, its collision hulls. `bounds` is the placed model's box.
    bool GameModelBounds(const char *model, const Matrix4 &transform, MinMax &bounds);
    void EmitPropLighting(const char *model, const Matrix4 &transform, const MinMax &bounds,
                          const Vector3 *lightingOrigin, bool shadows);
    // One convex piece of a static prop's collision model, in world space: it shadows
    // lightmap sun and bounce (TF2-13).
    // With `standIn` a drawn model blocks the light instead, and the piece only marks solid space.
    void AddPropOccluderHull(const std::vector<Vector3> &points, const std::vector<std::array<int, 3>> &triangles, bool standIn = false);
    // A static prop's drawn model as a light blocker (Titanfall 1); returns its index.
    Respawn::Bake::Cutout ImageCutout(const image_t &image);
    int AddPropOccluderModel(std::shared_ptr<const Respawn::Bake::TriangleMesh> mesh, const Matrix4 &transform);
    std::size_t PropOccluderHullCount();
    void EmitLevelInfo();
    void CheckWorldIndexBudget(std::size_t firstMesh);
    void EmitVisibility(const entity_t &world);
    // Chooses single- or multi-cell visibility; true when world faces should be split by cell.
    bool PrepareVisibilityCells(const entity_t &world);
    // BuildVisibilityCells with the choice PrepareVisibilityCells made. False: one cell, nothing built.
    bool BuildChosenCells(const entity_t &world, const std::vector<MinMax> &objects,
                          std::vector<std::vector<std::size_t>> &cellObjects, std::vector<MinMax> &cellBounds);
    // Splits faces along the cell BSP last built by BuildVisibilityCells.
    std::function<std::vector<std::pair<std::vector<std::array<double, 3>>, int>>(
        const std::vector<std::array<double, 3>> &, const std::array<double, 3> &)> CellFaceSplitter();
    // Retail mesh cubemap rule: the highest-"priority" envmap_volume containing
    // a point gives its cubemap ("cubemapID", or "target" naming an env_cubemap
    // whose targetname is cubemapNames[i]); -1 when no volume contains it.
    std::function<int(const Vector3 &)> EnvmapVolumeLookup(const std::vector<std::string> &cubemapNames, bool warn = true);
    // The same for Shared::volumeCubemap, before the cubemaps are written; empty without volumes.
    std::function<int(const Vector3 &)> AuthoredVolumeLookup();
    void BuildVisibilityCells(const entity_t &world, const std::vector<MinMax> &objects,
                              std::vector<std::vector<std::size_t>> &cellObjects, std::vector<MinMax> &cellBounds);

    void EmitEntity(const entity_t &e);
    void EmitStubs();

    bool IsLightEntity(const entity_t &e);
    void CollectLight(const entity_t &e);
    void EmitLighting(const entity_t &world);
    void CollectCubemap(const entity_t &e);
    std::function<int(const shaderInfo_t &, const Vector3 &, const Vector3 &)> SideCubemapLookup();
    bool UsesCubemapTF1(const shaderInfo_t &shader);  // its VMT has a value for $envmap or $envmap2
    void EmitCubemaps(const Respawn::Bake::Occluders *occluders, const Respawn::Bake::RadianceGrid *grid);
    void EmitCubemapsTF1(const Respawn::Bake::Occluders *occluders, const Respawn::Bake::RadianceGrid *grid);
    std::vector<uint8_t> CubemapPakfile(const std::string &level, const std::vector<Respawn::Bake::V3> &origins,
                                        const std::vector<float> &cma, const Respawn::Bake::Occluders *occluders,
                                        const Respawn::Bake::RadianceGrid *grid, Respawn::Bake::V3 sky,
                                        const std::vector<Respawn::Bake::Light> &suns);
    Respawn::Bake::V3 CubemapSky(Respawn::Bake::V3 ambient);  // sky colour the cubemaps show
    // Per cubemap: skies[i] and lights[i] light origins[i] (Apex light environments).
    std::vector<uint8_t> CubemapPakfile(const std::string &level, const std::vector<Respawn::Bake::V3> &origins,
                                        const std::vector<float> &cma, const Respawn::Bake::Occluders *occluders,
                                        const Respawn::Bake::RadianceGrid *grid, const std::vector<Respawn::Bake::V3> &skies,
                                        const std::vector<std::vector<Respawn::Bake::Light>> &lights);

    // 0x36, version 3
    struct WorldLight_t {
        Vector3   origin;
        Vector3   intensity;
        Vector3   normal;
        Vector3   shadowOffset;
        int32_t   viscluster;
        int32_t   type;
        int32_t   style;
        float     stopdot;   // spot inner cone cosine
        float     stopdot2;  // spot outer cone cosine
        float     exponent;
        float     radius;
        float     constantAttn;
        float     linearAttn;
        float     quadraticAttn;
        int32_t   flags;
        int32_t   textureData;
        int32_t   parent;
        float     emitterRadius;      // "_emitter_radius" (point/spot; 0 for environments)
        float     unknown;            // 0 on every retail light read
        float     specularIntensity;  // "_specular_intensity" (point/spot; 0 for environments)
    };
    static_assert(sizeof(WorldLight_t) == 112, "R2 v3 world lights are 112 bytes");

    // 0x53
    struct LightmapHeader_t {
        uint32_t  type;
        uint16_t  width;
        uint16_t  height;
    };
    static_assert(sizeof(LightmapHeader_t) == 8, "Lightmap headers are 8 bytes");

    // 0x04: the probes, references and KD-tree nodes of one parent (the world)
    struct LightprobeParentInfo_t {
        int32_t   unknown;
        uint32_t  firstProbe;
        uint32_t  probeCount;
        uint32_t  firstReference;
        uint32_t  referenceCount;
        uint32_t  firstTreeNode;
        uint32_t  treeNodeCount;
    };
    static_assert(sizeof(LightprobeParentInfo_t) == 28, "Light probe parent infos are 28 bytes");

    // 0x05: per light environment, [first, last) ranges of CSM AABB nodes, CSM object
    // references and shadow meshes, plus that environment's sun direction.
    struct ShadowEnvironment_t {
        int32_t   firstCsmAabbNode;
        int32_t   firstCsmObjReference;
        int32_t   firstShadowMesh;
        int32_t   lastCsmAabbNode;
        int32_t   lastCsmObjReference;
        int32_t   lastShadowMesh;
        Vector3   sunNormal;
    };
    static_assert(sizeof(ShadowEnvironment_t) == 36, "Shadow environments are 36 bytes");

    // 0x7F: opaque meshes index SHADOW_MESH_OPAQUE_VERTICES (0x7C) with mesh-local
    // uint16 indices (0x7E); each mesh's indices follow the previous mesh's.
    struct ShadowMesh_t {
        uint32_t  vertexOffset;
        uint32_t  triangleCount;
        int16_t   opaque;
        int16_t   materialSort;
    };
    static_assert(sizeof(ShadowMesh_t) == 12, "Shadow meshes are 12 bytes");

    // 0x06: light probe lookup BSP node; see EmitLightprobeBsp.
    struct LightprobeBspNode_t {
        float     normal[3] = {0, 0, 0};
        float     distance = 0;
        uint32_t  children[2] = {0, 0};  // back, front; bit 31 marks a leaf
    };
    static_assert(sizeof(LightprobeBspNode_t) == 24, "Light probe BSP nodes are 24 bytes");

    // 0x2A: env_cubemap origins; the textures are frames of the pakfile's cubemaps.hdr.vtf.
    struct Cubemap_t {
        int32_t   origin[3];
        uint32_t  unknown;   // 0 in every surveyed map
    };
    static_assert(sizeof(Cubemap_t) == 16, "Cubemaps are 16 bytes");

    // 0x23
    // GameLump is the only lump which isn't just a vector
    // The order in which these structs were defined is the order in which both our and the respawn compiler saves them
    struct GameLumpHeader_t {
        uint32_t  version;   // Always 1
        char      ident[4];  // "prps"
        uint32_t  gameConst; // r1: 786432; r2: 851968
        uint32_t  offset;
        uint32_t  length;
    };

    struct GameLumpPathHeader_t {
        uint32_t numPaths;
    };

    struct GameLumpPropHeader_t {
        uint32_t numProps;
        uint32_t unk0;
        uint32_t unk1;
    };

    struct GameLumpProp_t {
        Vector3 origin;
        Vector3 angles;
        float   scale;
        uint16_t modelName;
        uint8_t solid; // size: 1
        uint8_t flags; // size: 1
        uint16_t skin; // size: 2
        uint16_t envCubemap; // 0xffff means none
        float   fade_scale;
        Vector3 unk; // lighting_origin ?
        int8_t  cpu_level[2]; // -1, -1
        int8_t  gpu_level[2]; // -1, -1
        uint8_t diffuse_modulation[4]; // RGBA
        uint16_t collision_flags[2]; // add/remove masks; semantics remain incomplete
    };
    static_assert(sizeof(GameLumpProp_t) == 64, "TF2 sprp v13 placements are 64 bytes");

    struct GameLumpUnknownHeader_t {
        uint32_t unknown;
    };

    namespace Bsp {
        inline GameLumpHeader_t                   gameLumpHeader;
        inline GameLumpPathHeader_t               gameLumpPathHeader;
        inline std::vector<Titanfall::GameLumpPath_t>        gameLumpPaths;
        inline GameLumpPropHeader_t               gameLumpPropHeader;
        inline std::vector<GameLumpProp_t>        gameLumpProps;
        inline GameLumpUnknownHeader_t            gameLumpUnknownHeader;
        /* Lighting, filled by EmitLighting */
        inline bool                                   lightingBaked = false;
        inline std::vector<WorldLight_t>             worldLights;
        inline std::vector<LightmapHeader_t>         lightmapHeaders;
        inline std::vector<uint8_t>                  lightmapDataSky;
        inline std::vector<uint8_t>                  lightmapDataRtl;
        inline std::vector<std::array<int16_t, 63>>  lightmapRtlPages;
        inline std::vector<LightprobeParentInfo_t>   lightprobeParentInfos;
        inline std::vector<ShadowEnvironment_t>      shadowEnvironments;
        inline std::vector<Titanfall::CellAABBNode_t>  csmAABBNodes;
        inline std::vector<uint16_t>                 csmObjReferences;  // 0x64: object ids, as OBJ_REFERENCES
        inline std::vector<Vector3>                  shadowMeshVertices;
        inline std::vector<uint16_t>                 shadowMeshIndices;
        inline std::vector<std::array<float, 5>>     shadowMeshAlphaVertices;  // 0x7D: position, texture UV
        inline std::vector<ShadowMesh_t>             shadowMeshes;
        inline std::vector<Respawn::Bake::Probe>     lightprobes;
        inline std::vector<Cubemap_t>                cubemaps;
        inline std::vector<LightprobeBspNode_t>      lightprobeBspNodes;
        inline std::vector<uint32_t>                 lightprobeBspRefIds;
        inline std::vector<uint32_t>                 staticPropLightprobeIndices;  // 0x66, per static prop
        inline std::vector<Vector3>                  propLightingPoints;  // probe position per static prop (not a lump)
        inline std::vector<std::array<std::size_t, 2>>  propHulls;    // per static prop: first collision hull and count (not a lump)
        inline std::vector<int>                         propModels;   // per static prop: its drawn model among the light blockers, or -1 (not a lump)
        inline std::vector<uint8_t>                  pakfile;
        inline std::vector<std::array<uint32_t, 2>>  lightprobeTree;
        inline std::vector<Respawn::Bake::ProbeReference>  lightprobeReferences;
        inline std::vector<Respawn::Bake::Light>     bakeLights;      // parallel to worldLights
        // bakeLights with only the gameplay environment's sun realtime, for probes and cubemaps
        inline std::vector<Respawn::Bake::Light>     gameplayLights;
        inline Respawn::Bake::V3                     ambient;         // first light_environment

        /* Stubs */
        // 0x1D: retail TF2 has no world physics model, only the terminating
        // header (model index -1, sizes 0), as in every surveyed map.
        inline const std::array<int32_t, 4>  physicsCollide = { -1, -1, 0, 0 };
        inline std::vector<uint8_t>  worldLights_stub;
        inline std::vector<uint8_t>  lightMapHeaders_stub;
        inline std::vector<uint8_t>  lightMapDataSky_stub;
    }
}
