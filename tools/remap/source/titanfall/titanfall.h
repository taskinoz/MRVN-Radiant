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

#include "../bspfile_shared.h"
#include "qmath.h"
#include <array>
#include <cstdint>
#include <unordered_map>
#include "../remap.h"
#include "../lump_names.h"
#include "../respawn/lightbake.h"
#include "../respawn/convex_coverage.h"


void LoadR1BSPFile(rbspHeader_t *header, const char *filename);
void WriteR1BSPFile(const char *filename);
void CompileR1BSPFile();


#define MASK_TEXTURE_DATA 0x01FF
#define MASK_DISCARD 0x4000


namespace Titanfall {
    void         SetupGameLump();
    void         EmitStaticProp(entity_t &e, int kind);
    void         BeginModel(entity_t &entity);
    void         EndModel();
    void         EmitEntity(const entity_t &e);
    void         EmitTriggerBrushPlaneKeyValues(entity_t &e);
    void         EmitPlane(const Plane3 &plane);
    void         EmitEntityPartitions();
    int          SurfaceFlags(const shaderInfo_t &shader);
    uint32_t     EmitTextureData(shaderInfo_t shader);
    void         ClearVertexIndices();
    uint32_t     EmitVertex(Vector3 &vertex);
    uint32_t     EmitVertexNormal(Vector3 &normal);
    void         EmitVertexUnlit(Shared::Vertex_t &vertex);
    void         EmitVertexLitFlat(Shared::Vertex_t &vertex);
    std::vector<std::array<uint32_t, 2>>  MeshTangents(const Shared::Mesh_t &mesh);
    void         EmitVertexLitBump(Shared::Vertex_t &vertex, std::array<uint32_t, 2> tangent);
    void         EmitVertexUnlitTS(Shared::Vertex_t &vertex, std::array<uint32_t, 2> tangent);
    void         EmitVertexBlinnPhong(Shared::Vertex_t &vertex);
    void         EmitMeshes(const entity_t &e);
    uint16_t     EmitOcclusionMeshVertex(Vector3 vertex);
    void         EmitOcclusionMeshes(const entity_t &entity);
    std::size_t  EmitObjReferences(Shared::visNode_t &node);
    void         EmitVisTree();
    uint16_t     EmitMaterialSort(uint32_t index, int offset, int count, int lightmapHeader = -1, int cubemap = -1);
    void         EmitCollisionGrid(entity_t &e);
    void         EmitModelGridCell(entity_t &e);
    void         EmitBrush(brush_t &e);
    int          EmitUniqueContents(int flags);
    void         EmitLevelInfoWorldspawn();
    void         EmitLevelInfo();
    void         EmitStubs();
    void         EmitPhysicsModel(const entity_t &e, int modelIndex);
    void         FinishPhysics();
    void         AssignWaterCells();
    void         EmitExtraEntity(entity_t &e);

    void         LoadLumpsAndEntities( rbspHeader_t *header, const char *filename );
    void         ParseLoadedBSP();
    void         LoadAndParseGameLump( rbspHeader_t *header );
    void         ParseExtraBrushes( entity_t &entity );
    void         ParseWorldspawn( entity_t &entity );
    void         ParseGridCells( entity_t &entity, std::size_t index, std::size_t count );
    void         ParseBrush( entity_t &entity, std::size_t index );
    void         ParsePatch( entity_t &entity, std::size_t index );
    std::vector<Plane3> BuildPlanesFromMinMax( MinMax &minmax );


    /* Lump Structs */
    // 0x02
    struct TextureData_t {
        Vector3   reflectivity;
        uint32_t  name_index;
        uint32_t  sizeX;
        uint32_t  sizeY;
        uint32_t  visibleX;
        uint32_t  visibleY;
        uint32_t  flags;
    };

    // 0x0F
    struct Model_t {
        MinMax minmax;
        uint32_t  firstMesh;
        uint32_t  meshCount;
    };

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

    struct GameLumpPath_t {
        char path[128];
    };

    // sprp v12 after the name table: a u32-counted u16 leaf table (empty in
    // every retail map, so no leaves follow), then placements and two unknown
    // counts with unk1 <= unk0 <= numProps. Retail has no trailing word.
    struct GameLumpPropHeader_t {
        uint32_t leafCount;
        uint32_t numProps;
        uint32_t unk0;
        uint32_t unk1;
    };

    // Retail v12 placements put the model index straight after the angles.
    struct GameLumpProp_t {
        Vector3 origin;
        Vector3 angles;
        int16_t modelName;
        int16_t firstLeaf;
        int16_t numLeaves;
        int8_t  solid;
        int8_t  flags;
        int16_t skin;
        int16_t envCubemap;
        float   fadeMinDist;
        float   fadeMaxDist;
        Vector3 lightingOrigin;
        float   forcedFadeScale;
        int8_t  cpuLevel[2];
        int8_t  gpuLevel[2];
        int32_t diffuseModulation;
        int32_t disableX360;
        float   scale;
        int32_t collisionFlagsAdd;
        int32_t collisionFlagsRemove;
    };
    static_assert(sizeof(GameLumpProp_t) == 84, "TF1 sprp v12 placements are 84 bytes");

    // 0x42
    struct TricollTriangle_t{
        uint32_t idx0 : 10; // base vertex
        uint32_t idx1 : 7;  // positive delta from base
        uint32_t idx2 : 7;  // positive delta from base
        uint32_t unk : 8;   // edge/bevel flags, retained by readers
    };
    static_assert(sizeof(TricollTriangle_t) == 4, "Packed tricoll words are 4 bytes");

    // 0x45
    struct TricollHeader_t {
        int16_t flags;
        int16_t texinfoFlags;
        int16_t texdata;
        int16_t numVerts;
        int16_t numTris;
        uint16_t numBevelIndexes;
        int32_t firstVert;
        int32_t firstTri;
        int32_t firstNode;
        int32_t firstBevelIndex;
        Vector3 org;
        float scale;
    };
    static_assert(sizeof(TricollHeader_t) == 44, "Tricoll headers are 44 bytes");

    // 0x47
    struct VertexUnlit_t {
        uint32_t  vertexIndex;
        uint32_t  normalIndex;
        Vector2   textureUV;
        Color4b   colour;
    };

    // 0x48
    struct VertexLitFlat_t {
        uint32_t  vertexIndex;
        uint32_t  normalIndex;
        Vector2   textureUV;
        Color4b   colour;
        Vector2   lightmapUV;
        Vector2   lightmapStep;
    };

    // 0x49
    struct VertexLitBump_t {
        uint32_t  vertexIndex;
        uint32_t  normalIndex;
        Vector2   textureUV;
        Color4b   colour;
        Vector2   lightmapUV;
        Vector2   lightmapStep;
        uint32_t  tangentIndex[2];  // S & T
    };

    // 0x4A
    struct VertexUnlitTS_t {
        uint32_t  vertexIndex;
        uint32_t  normalIndex;
        Vector2   textureUV;
        Color4b   colour;
        uint32_t  tangentIndex[2];  // S & T
    };

    // 0x4B
    struct VertexBlinnPhong_t {
        uint32_t  vertexIndex;
        uint32_t  normalIndex;
        Vector2   textureUV;
        Color4b   colour;
        Vector2   lightmapUV;
        float     tangentQuaternion[4];
    };

    // 0x50
    struct Mesh_t {
        uint32_t  triOffset;
        uint16_t  triCount;
        uint16_t  vertexOffset;  // relative to material-sort vertexOffset
        uint16_t  vertexCount;   // last local vertex index (inclusive)
        uint8_t   vertexType;
        int8_t    cubemap;       // CUBEMAPS index, -1 for unlit meshes
        // Source's dface_t fields: light styles (255 = none), and the lightmap texels the mesh
        // samples: first texel and size minus one. All ones on a mesh without a lightmap.
        uint8_t   styles[4];
        int16_t   luxelOrigin[2];
        uint8_t   luxelExtents[2];
        uint16_t  materialOffset;
        uint32_t  flags;
    };

    // 0x51
    struct MeshBounds_t {
        Vector3   origin;
        float     radius;
        Vector3   extents;
        float     tanYaw;
    };

    // 0x52
    struct MaterialSort_t {
        int16_t  textureData;
        int16_t  lightmapHeader;
        int16_t  cubemap;
        uint16_t vertexSpan;  // v29: last minus first local vertex across this sort
        int32_t  vertexOffset;
    };

    // 0x55
    struct CMGrid_t {
        float     scale;
        int32_t   xOffset;
        int32_t   yOffset;
        int32_t   xCount;
        int32_t   yCount;
        int32_t   straddleGroupCount;
        uint32_t  brushSidePlaneOffset;
    };

    // 0x56
    struct CMGridCell_t {
        uint16_t  start;
        uint16_t  count;
    };

    // 0x57
    struct CMGeoSet_t {
        uint16_t  straddleGroup;
        uint16_t  primitiveCount;
        uint32_t  uniqueContentsIndex : 8;
        uint32_t  collisionShapeIndex : 16;
        uint32_t  collisionShapeType : 8;
    };

    // 0x59
    struct CMPrimitive_t {
        uint32_t  uniqueContentsIndex : 8;
        uint32_t  collisionShapeIndex : 16;
        uint32_t  collisionShapeType : 8;
    };

    // 0x58 & 0x5A
    struct CMBound_t {
        BasicVector3<int16_t>  origin;
        int16_t                cosine;  // -32768 * cosine of the box's yaw, see oriented_bounds.h
        BasicVector3<int16_t>  extents;
        int16_t                sine;
    };

    // 0x5C
    struct CMBrush_t {
        Vector3   origin;
        uint8_t   nonDiscardPlaneCount;
        uint8_t   planeCount;
        uint16_t  index;
        Vector3   extents;
        uint32_t  sidePlaneIndex;
    };

    // 0x5F
    struct CMBrushSideTexVec_t {
        Vector3  s_axis;
        float    s_offset;
        Vector3  t_axis;
        float    t_offset;
    };

    // 0x6A
    struct CellBspNode_t {
        int32_t   plane;  // -1 if child is a Cell
        uint32_t  child;
    };

    // 0x6B. Flags checked on 17 TF1, 6 TF2 and 3 Apex retail maps.
    constexpr uint16_t CellSky = 1;       // has a sky portal; also set on sky_camera cells
    constexpr uint16_t CellSkybox = 2;    // holds a sky_camera
    constexpr uint16_t CellBackdrop = 4;  // set-apart scenery room; no cloud shadows or occluders in view
    struct Cell_t {
        uint16_t  portalCount;
        uint16_t  firstPortal;
        uint16_t  flags;
        int16_t   leafWaterData;  // -1 for none
    };

    // 0x24: one per water volume; cells reference it
    struct LeafWaterData_t {
        float     surfaceZ;
        float     minZ;
        int32_t   textureData;  // the surface's material
    };
    static_assert(sizeof(LeafWaterData_t) == 12, "Leaf water data is 12 bytes");

    // 0x6C
    struct Portal_t {
        uint8_t   isReversed;
        uint8_t   type;  // TODO: PortalType enum
        uint8_t   refCount;
        uint8_t   padding;
        uint16_t  firstRef;
        uint16_t  cell;
        uint32_t  plane;
    };

    // 0x6F, 0x72 & 0x73
    struct IndexSet_t {  // typedef int16_t[8]?
        int16_t a, b, c, d, e, f, g, h;
    };

    // 0x74
    struct IntersectHeader_t {
        uint32_t  firstSet;
        uint32_t  setCount;
    };

    // 0x77
    struct CellAABBNode_t {
        Vector3   mins;
        uint8_t   childCount;
        uint8_t   objRefCount;
        uint16_t  totalRefCount;
        Vector3   maxs;
        uint16_t  firstChild;
        uint16_t  objRef;
    };

    // 0x7B
    struct LevelInfo_t {
        uint32_t  firstDecalMeshIndex;
        uint32_t  firstTransMeshIndex;
        uint32_t  firstSkyMeshIndex;
        uint32_t  propCount;
        Vector3   unk2;
    };

    // 0x79
    struct ObjReferenceBounds_t {
        Vector3   mins;
        uint32_t  zero0;
        Vector3   maxs;
        uint32_t  zero1;
    };

    namespace Ent {
        inline std::vector<char>      env;
        inline std::vector<char>      fx;
        inline std::vector<char>      script;
        inline std::vector<char>      snd;
        inline std::vector<char>      spawn;
        inline std::vector<char>      extra;
        inline std::vector<entity_t>  entities;
    }

    namespace Bsp {
        inline std::vector<char>                  entities;
        inline std::vector<Plane3f>               planes;
        inline std::vector<TextureData_t>         textureData;
        inline std::vector<Vector3>               vertices;
        inline std::vector<Model_t>               models;
        inline std::vector<char>                  entityPartitions;
        inline std::vector<Vector3>               vertexNormals;
        inline GameLumpHeader_t                   gameLumpHeader;
        inline GameLumpPathHeader_t               gameLumpPathHeader;
        inline std::vector<GameLumpPath_t>        gameLumpPaths;
        inline GameLumpPropHeader_t               gameLumpPropHeader;
        inline std::vector<GameLumpProp_t>        gameLumpProps;
        inline std::vector<char>                  textureDataData;
        inline std::vector<uint32_t>              textureDataTable;
        inline std::vector<TricollTriangle_t>     tricollTriangles;
        inline std::vector<TricollHeader_t>       tricollHeaders;
        inline std::vector<int>                   tricollHeaderContents;  // not written; drives keydata vtric entries
        inline std::vector<std::vector<uint8_t>>  tricollHulls;  // one packed VPhysics hull per header, or empty
        inline std::vector<uint16_t>              tricollBevelStarts;
        inline std::vector<uint32_t>              tricollBevelIndices;
        inline std::vector<CMBound_t>             tricollNodes;  // 0x44: packed header bounds, see EmitPatchCollision
        inline std::vector<VertexUnlit_t>         vertexUnlitVertices;
        inline std::vector<VertexLitFlat_t>       vertexLitFlatVertices;
        inline std::vector<VertexLitBump_t>       vertexLitBumpVertices;
        inline std::vector<VertexUnlitTS_t>       vertexUnlitTSVertices;
        inline std::vector<VertexBlinnPhong_t>    vertexBlinnPhongVertices;
        inline std::vector<uint16_t>              meshIndices;
        inline std::vector<Mesh_t>                meshes;
        inline std::vector<int>                   meshCompileFlags;
        inline std::vector<const shaderInfo_t *>  meshShaders;  // beside meshCompileFlags
        inline std::vector<MeshBounds_t>          meshBounds;
        inline std::vector<MinMax>                meshBoxes;  // not a lump: each mesh's axis-aligned box
        inline std::vector<MaterialSort_t>        materialSorts;
        inline std::vector<CMGrid_t>              cmGrid;
        inline std::vector<CMGridCell_t>          cmGridCells;
        inline std::vector<CMGeoSet_t>            cmGeoSets;
        inline std::vector<CMBound_t>             cmGeoSetBounds;
        inline std::vector<CMPrimitive_t>         cmPrimitives;
        inline std::vector<CMBound_t>             cmPrimitiveBounds;
        inline std::vector<uint16_t>              cmBrushSideProperties;
        inline std::vector<int32_t>               cmUniqueContents;
        inline std::vector<CMBrush_t>             cmBrushes;
        // CM brush index of each entity brush, written as VPhysics ledge client data.
        inline std::unordered_map<const brush_t*, uint32_t> cmBrushOfSource;
        inline std::vector<uint16_t>              cmBrushSidePlaneOffsets;
        inline std::vector<CMBrushSideTexVec_t>   cmBrushSideTexVecs;
        inline std::vector<Vector3>               occlusionMeshVertices;
        inline std::vector<uint16_t>              occlusionMeshIndices;
        inline std::vector<CellAABBNode_t>        cellAABBNodes;
        inline std::vector<MinMax>                cellBounds;  // each cell's own volume; access roots can be larger
        inline std::vector<uint16_t>              objReferences;
        inline std::vector<ObjReferenceBounds_t>  objReferenceBounds;
        inline std::vector<LevelInfo_t>           levelInfo;  // Only one entry! used a vector to keep load / save code simple

        inline std::vector<uint8_t>  physicsCollide;  // VPhysics models, see titanfall_physics.cpp
        inline std::vector<LeafWaterData_t>  leafWaterData;
        inline std::vector<std::vector<Respawn::CoverageSolid>> leafWaterVolumes;  // compiler-only, parallel to leafWaterData

        // Stubs
        inline std::vector<uint8_t>  physicsCollide_stub;
        inline std::vector<uint8_t>  worldLights_stub;
        inline std::vector<uint8_t>  lightmapHeaders_stub;

        // Lightmap bake inputs, recorded by EmitMeshes when Shared::lightmapsEnabled
        struct LightmapVertexRange {
            bool           bump;   // vertexLitBumpVertices, otherwise vertexLitFlatVertices
            std::size_t    first;
            std::size_t    count;
            std::uint32_t  page;
        };
        inline std::vector<Respawn::Bake::Chart>  lightmapCharts;
        inline std::vector<LightmapVertexRange>   lightmapVertexRanges;
        inline std::vector<uint8_t>  lightMapDataSky_stub;
        inline std::vector<uint8_t>  csmAABBNodes_stub;
        inline std::vector<CellBspNode_t>      cellBSPNodes_stub;
        inline std::vector<Cell_t>             cells_stub;
        inline std::vector<Portal_t>           portals_stub;
        inline std::vector<Vector3>            portalVertices_stub;
        inline std::vector<uint16_t>           portalVertexReferences_stub;
        inline std::vector<uint16_t>           portalEdges_stub;
        inline std::vector<uint16_t>           portalEdgeReferences_stub;
        inline std::vector<IndexSet_t>         portalVertexEdges_stub;
        inline std::vector<IntersectHeader_t>  portalIntersectHeaders_stub;
        inline std::vector<IndexSet_t>         portalIntersectVertices_stub;
        inline std::vector<IndexSet_t>         portalIntersectEdges_stub;
    }
}
