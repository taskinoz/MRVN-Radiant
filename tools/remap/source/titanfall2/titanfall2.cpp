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
#include "../respawn/lump_versions.h"
#include "../respawn/physics_triangles.h"
#include "../respawn/static_prop_order.h"
#include "../respawn/stage_timer.h"
#include "../respawn/stream_coverage.h"
#include <ctime>
#include <fstream>
#include <set>
#include "mp_menu.h"



/* funcs */
/*
   LoadR2BSPFile()
   loads a titanfall2 bsp file
*/
void LoadR2BSPFile( rbspHeader_t *header, const char *filename ) {
    Titanfall::LoadLumpsAndEntities( header, filename );
    Titanfall::ParseLoadedBSP();
}


/*
   WriteR2BSPFile()
   writes a titanfall2 bsp file and it's .ent files
*/
void WriteR2BSPFile(const char *filename) {
    rbspHeader_t header = ZeroedRecord<rbspHeader_t>();

    /* set up header */
    memcpy(header.ident, g_game->bspIdent, 4);
    header.version = LittleLong(g_game->bspVersion);
    header.mapVersion = 30;
    header.maxLump = 127;

    /* set lump versions (this should be automated maybe) */
    header.lumps[R2_LUMP_PLANES].lumpVer = 1;
    header.lumps[R2_LUMP_TEXTURE_DATA].lumpVer = 1;
    header.lumps[R2_LUMP_LEAF_WATER_DATA].lumpVer = 1;
    header.lumps[R2_LUMP_WORLD_LIGHTS].lumpVer = 3;
    header.lumps[R2_LUMP_WORLD_LIGHT_PARENT_INFOS].lumpVer = 3;
    header.lumps[R2_LUMP_TRICOLL_TRIS].lumpVer = 2;
    header.lumps[R2_LUMP_TRICOLL_NODES].lumpVer = 1;
    header.lumps[R2_LUMP_TRICOLL_HEADERS].lumpVer = 1;
    header.lumps[R2_LUMP_VERTEX_LIT_FLAT].lumpVer = 1;
    header.lumps[R2_LUMP_VERTEX_LIT_BUMP].lumpVer = 1;
    header.lumps[R2_LUMP_LIGHTMAP_HEADERS].lumpVer = 1;

    /* write initial header */
    FILE *file = SafeOpenWrite(filename);
    SafeWrite(file, &header, sizeof(header));    /* overwritten later */

    /* :) */
    {
        char message[64] = REMAP_MOTD;
        SafeWrite(file, &message, sizeof(message));
    }
    {
        char message[64]{};
        strncpy(message, StringOutputStream(64)("Version:        ", Q3MAP_VERSION).c_str(), 63);
        SafeWrite(file, &message, sizeof(message));
    }
    {
        time_t t;
        time(&t);
        char message[64]{};
        strncpy(message, StringOutputStream(64)("Time:           ", asctime(localtime(&t))).c_str(), 63);
        SafeWrite(file, &message, sizeof(message));
    }

    /* Write lumps */

    AddLump(file, header.lumps[R2_LUMP_ENTITIES],          Titanfall::Bsp::entities);
    AddLump(file, header.lumps[R2_LUMP_PLANES],            Titanfall::Bsp::planes);
    AddLump(file, header.lumps[R2_LUMP_TEXTURE_DATA],      Titanfall::Bsp::textureData);
    AddLump(file, header.lumps[R2_LUMP_VERTICES],          Titanfall::Bsp::vertices);
    if (Titanfall2::Bsp::lightingBaked) {
        AddLump(file, header.lumps[R2_LUMP_LIGHTPROBE_PARENT_INFOS], Titanfall2::Bsp::lightprobeParentInfos);
        AddLump(file, header.lumps[R2_LUMP_LIGHTPROBE_BSP_NODES],    Titanfall2::Bsp::lightprobeBspNodes);
        AddLump(file, header.lumps[R2_LUMP_LIGHTPROBE_BSP_REF_IDS],  Titanfall2::Bsp::lightprobeBspRefIds);
        AddLump(file, header.lumps[R2_LUMP_SHADOW_ENVIRONMENTS],   Titanfall2::Bsp::shadowEnvironments);
    }
    AddLump(file, header.lumps[R2_LUMP_MODELS],            Titanfall::Bsp::models);
    AddLump(file, header.lumps[R2_LUMP_VERTEX_NORMALS],    Titanfall::Bsp::vertexNormals);
    AddLump(file, header.lumps[R2_LUMP_ENTITY_PARTITIONS], Titanfall::Bsp::entityPartitions);
    AddLump(file, header.lumps[R2_LUMP_PHYSICS_COLLIDE],   std::vector<int32_t>(Titanfall2::Bsp::physicsCollide.begin(), Titanfall2::Bsp::physicsCollide.end()));
    // GameLump
    {
        header.lumps[R2_LUMP_GAME_LUMP].offset = ftell(file);
        header.lumps[R2_LUMP_GAME_LUMP].length = sizeof(Titanfall2::GameLumpHeader_t)
                                               + sizeof(Titanfall2::GameLumpPathHeader_t)
                                               + sizeof(Titanfall::GameLumpPath_t) * Titanfall2::Bsp::gameLumpPathHeader.numPaths
                                               + sizeof(Titanfall2::GameLumpPropHeader_t)
                                               + sizeof(Titanfall2::GameLumpProp_t) * Titanfall2::Bsp::gameLumpPropHeader.numProps
                                               + sizeof(Titanfall2::GameLumpUnknownHeader_t);

        Titanfall2::Bsp::gameLumpHeader.offset = ftell(file) + sizeof(Titanfall2::GameLumpHeader_t);
        Titanfall2::Bsp::gameLumpHeader.length = sizeof(Titanfall2::GameLumpPathHeader_t)
                                              + sizeof(Titanfall::GameLumpPath_t) * Titanfall2::Bsp::gameLumpPathHeader.numPaths
                                              + sizeof(Titanfall2::GameLumpPropHeader_t)
                                              + sizeof(Titanfall2::GameLumpProp_t) * Titanfall2::Bsp::gameLumpPropHeader.numProps
                                              + sizeof(Titanfall2::GameLumpUnknownHeader_t);

        SafeWrite(file, &Titanfall2::Bsp::gameLumpHeader, sizeof(Titanfall2::GameLumpHeader_t));
        SafeWrite(file, &Titanfall2::Bsp::gameLumpPathHeader, sizeof(Titanfall2::GameLumpPathHeader_t));
        SafeWrite(file, Titanfall::Bsp::gameLumpPaths.data(), sizeof(Titanfall::GameLumpPath_t) * Titanfall::Bsp::gameLumpPaths.size());
        SafeWrite(file, &Titanfall2::Bsp::gameLumpPropHeader, sizeof(Titanfall2::GameLumpPropHeader_t));
        SafeWrite(file, Titanfall2::Bsp::gameLumpProps.data(), sizeof(Titanfall2::GameLumpProp_t) * Titanfall2::Bsp::gameLumpProps.size());
        SafeWrite(file, &Titanfall2::Bsp::gameLumpUnknownHeader, sizeof(Titanfall2::GameLumpUnknownHeader_t));
    }
    AddLump(file, header.lumps[R2_LUMP_PAKFILE],                   Titanfall2::Bsp::pakfile);
    AddLump(file, header.lumps[R2_LUMP_CUBEMAPS],                  Titanfall2::Bsp::cubemaps);
    AddLump(file, header.lumps[R2_LUMP_TEXTURE_DATA_STRING_DATA],  Titanfall::Bsp::textureDataData);
    AddLump(file, header.lumps[R2_LUMP_TEXTURE_DATA_STRING_TABLE], Titanfall::Bsp::textureDataTable);
    if (Titanfall2::Bsp::lightingBaked)
        AddLump(file, header.lumps[R2_LUMP_WORLD_LIGHTS],          Titanfall2::Bsp::worldLights);
    else
        AddLump(file, header.lumps[R2_LUMP_WORLD_LIGHTS],          Titanfall2::Bsp::worldLights_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_VERTEX_UNLIT],              Titanfall::Bsp::vertexUnlitVertices);
    AddLump(file, header.lumps[R2_LUMP_VERTEX_LIT_FLAT],           Titanfall::Bsp::vertexLitFlatVertices);
    AddLump(file, header.lumps[R2_LUMP_VERTEX_LIT_BUMP],           Titanfall::Bsp::vertexLitBumpVertices);
    AddLump(file, header.lumps[R2_LUMP_VERTEX_UNLIT_TS],           Titanfall::Bsp::vertexUnlitTSVertices);
    AddLump(file, header.lumps[R2_LUMP_VERTEX_BLINN_PHONG],        Titanfall::Bsp::vertexBlinnPhongVertices);
    AddLump(file, header.lumps[R2_LUMP_MESH_INDICES],              Titanfall::Bsp::meshIndices);
    AddLump(file, header.lumps[R2_LUMP_MESHES],                    Titanfall::Bsp::meshes);
    AddLump(file, header.lumps[R2_LUMP_MESH_BOUNDS],               Titanfall::Bsp::meshBounds);
    AddLump(file, header.lumps[R2_LUMP_MATERIAL_SORT],             Titanfall::Bsp::materialSorts);
    if (Titanfall2::Bsp::lightingBaked)
        AddLump(file, header.lumps[R2_LUMP_LIGHTMAP_HEADERS],      Titanfall2::Bsp::lightmapHeaders);
    else
        AddLump(file, header.lumps[R2_LUMP_LIGHTMAP_HEADERS],      Titanfall2::Bsp::lightMapHeaders_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_CM_GRID],                   Titanfall::Bsp::cmGrid);
    AddLump(file, header.lumps[R2_LUMP_TRICOLL_TRIS],              Titanfall::Bsp::tricollTriangles);
    AddLump(file, header.lumps[R2_LUMP_TRICOLL_NODES],             Titanfall::Bsp::tricollNodes);
    AddLump(file, header.lumps[R2_LUMP_TRICOLL_HEADERS],           Titanfall::Bsp::tricollHeaders);
    AddLump(file, header.lumps[R2_LUMP_PHYSICS_TRIANGLES],         Respawn::packPhysicsTriangles(Titanfall::Bsp::tricollHulls));
    AddLump(file, header.lumps[R2_LUMP_TRICOLL_BEVEL_STARTS],      Titanfall::Bsp::tricollBevelStarts);
    AddLump(file, header.lumps[R2_LUMP_TRICOLL_BEVEL_INDICES],      Titanfall::Bsp::tricollBevelIndices);
    AddLump(file, header.lumps[R2_LUMP_CM_GRID_CELLS],             Titanfall::Bsp::cmGridCells);
    AddLump(file, header.lumps[R2_LUMP_CM_GEO_SETS],               Titanfall::Bsp::cmGeoSets);
    AddLump(file, header.lumps[R2_LUMP_CM_GEO_SET_BOUNDS],         Titanfall::Bsp::cmGeoSetBounds);
    AddLump(file, header.lumps[R2_LUMP_CM_PRIMITIVES],             Titanfall::Bsp::cmPrimitives);
    AddLump(file, header.lumps[R2_LUMP_CM_PRIMITIVE_BOUNDS],       Titanfall::Bsp::cmPrimitiveBounds);
    AddLump(file, header.lumps[R2_LUMP_CM_UNIQUE_CONTENTS],        Titanfall::Bsp::cmUniqueContents);
    AddLump(file, header.lumps[R2_LUMP_CM_BRUSHES],                Titanfall::Bsp::cmBrushes);
    AddLump(file, header.lumps[R2_LUMP_CM_BRUSH_SIDE_PROPS],       Titanfall::Bsp::cmBrushSideProperties);
    AddLump(file, header.lumps[R2_LUMP_CM_BRUSH_SIDE_PLANES],      Titanfall::Bsp::cmBrushSidePlaneOffsets);
    AddLump(file, header.lumps[R2_LUMP_CM_BRUSH_SIDE_TEX_VECS],    Titanfall::Bsp::cmBrushSideTexVecs);
    if (Titanfall2::Bsp::lightingBaked)
        AddLump(file, header.lumps[R2_LUMP_LIGHTMAP_DATA_SKY],     Titanfall2::Bsp::lightmapDataSky);
    else
        AddLump(file, header.lumps[R2_LUMP_LIGHTMAP_DATA_SKY],     Titanfall2::Bsp::lightMapDataSky_stub);  // stub
    if (Titanfall2::Bsp::lightingBaked) {
        AddLump(file, header.lumps[R2_LUMP_CSM_AABB_NODES],        Titanfall2::Bsp::csmAABBNodes);
        AddLump(file, header.lumps[R2_LUMP_CSM_OBJ_REFERENCES],    Titanfall2::Bsp::csmObjReferences);
    } else
        AddLump(file, header.lumps[R2_LUMP_CSM_AABB_NODES],        Titanfall::Bsp::csmAABBNodes_stub);  // stub
    if (Titanfall2::Bsp::lightingBaked) {
        AddLump(file, header.lumps[R2_LUMP_LIGHTPROBES],           Titanfall2::Bsp::lightprobes);
        AddLump(file, header.lumps[R2_LUMP_LIGHTPROBE_TREE],       Titanfall2::Bsp::lightprobeTree);
        AddLump(file, header.lumps[R2_LUMP_LIGHTPROBE_REFERENCES], Titanfall2::Bsp::lightprobeReferences);
        AddLump(file, header.lumps[R2_LUMP_STATIC_PROP_LIGHTPROBE_INDICES], Titanfall2::Bsp::staticPropLightprobeIndices);
    }
    if (Titanfall2::Bsp::lightingBaked)
        AddLump(file, header.lumps[R2_LUMP_LIGHTMAP_DATA_REAL_TIME_LIGHTS], Titanfall2::Bsp::lightmapDataRtl);
    AddLump(file, header.lumps[R2_LUMP_CELL_BSP_NODES],            Titanfall::Bsp::cellBSPNodes_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_CELLS],                     Titanfall::Bsp::cells_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_PORTALS],                   Titanfall::Bsp::portals_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_PORTAL_VERTICES],           Titanfall::Bsp::portalVertices_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_PORTAL_EDGES],              Titanfall::Bsp::portalEdges_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_PORTAL_VERTEX_EDGES],       Titanfall::Bsp::portalVertexEdges_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_PORTAL_VERTEX_REFERENCES],  Titanfall::Bsp::portalVertexReferences_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_PORTAL_EDGE_REFERENCES],    Titanfall::Bsp::portalEdgeReferences_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_PORTAL_INTERSECT_EDGE],     Titanfall::Bsp::portalIntersectEdges_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_PORTAL_INTERSECT_VERTEX],   Titanfall::Bsp::portalIntersectVertices_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_PORTAL_INTERSECT_HEADER],   Titanfall::Bsp::portalIntersectHeaders_stub);  // stub
    AddLump(file, header.lumps[R2_LUMP_OCCLUSION_MESH_VERTICES],   Titanfall::Bsp::occlusionMeshVertices);
    AddLump(file, header.lumps[R2_LUMP_OCCLUSION_MESH_INDICES],    Titanfall::Bsp::occlusionMeshIndices);
    AddLump(file, header.lumps[R2_LUMP_CELL_AABB_NODES],           Titanfall::Bsp::cellAABBNodes);
    AddLump(file, header.lumps[R2_LUMP_OBJ_REFERENCES],            Titanfall::Bsp::objReferences);
    AddLump(file, header.lumps[R2_LUMP_OBJ_REFERENCE_BOUNDS],      Titanfall::Bsp::objReferenceBounds);
    if (Titanfall2::Bsp::lightingBaked)
        AddLump(file, header.lumps[R2_LUMP_LIGHTMAP_DATA_RTL_PAGE], Titanfall2::Bsp::lightmapRtlPages);
    AddLump(file, header.lumps[R2_LUMP_LEVEL_INFO],                Titanfall::Bsp::levelInfo);
    if (Titanfall2::Bsp::lightingBaked) {
        AddLump(file, header.lumps[R2_LUMP_SHADOW_MESH_OPAQUE_VERTICES], Titanfall2::Bsp::shadowMeshVertices);
        AddLump(file, header.lumps[R2_LUMP_SHADOW_MESH_ALPHA_VERTICES], Titanfall2::Bsp::shadowMeshAlphaVertices);
        AddLump(file, header.lumps[R2_LUMP_SHADOW_MESH_INDICES],   Titanfall2::Bsp::shadowMeshIndices);
        AddLump(file, header.lumps[R2_LUMP_SHADOW_MESHES],         Titanfall2::Bsp::shadowMeshes);
    }

    /* emit bsp size */
    const int size = ftell(file);
    Sys_Printf("Wrote %.1f MB (%d bytes)\n", (float)size / (1024 * 1024), size);

    /* write the completed header */
    for (std::size_t index = 0; index < 128; ++index) {
        if (header.lumps[index].length)
            header.lumps[index].lumpVer = LittleLong(Respawn::generatedLumpVersion(37, index));
    }
    if (fseek(file, 0, SEEK_SET) != 0)
        Error("Cannot seek back to the BSP header; the output is incomplete");
    SafeWrite(file, &header, sizeof(header));

    /* close the file; a failed flush (e.g. a full disk) must not pass silently */
    if (fclose(file) != 0)
        Error("Cannot flush the completed BSP; the output is incomplete");
}


namespace {
std::string CleanMaterialName(std::string name) {
    for (char &c : name) c = c == '\\' ? '/' : static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return name;
}

/*
   PropMaterialNames()
   The game's material for each mesh material of a v53 model, by skin: a mesh names a column of the skin table.
 */
std::map<std::string, std::string> PropMaterialNames(const char *model, int skin) {
    std::map<std::string, std::string> out;
    const MemBuffer file = vfsLoadFile(model);
    if (!file) return out;
    const char *data = static_cast<const char *>(file.data());
    const auto number = [&](std::size_t offset) {
        std::int32_t value = -1;
        if (offset + 4 <= file.size()) std::memcpy(&value, data + offset, 4);
        return value;
    };
    if (number(0) != 0x54534449 || number(4) != 53) return out;
    const int textures = number(208), columns = number(224), families = number(228), table = number(232);
    const auto texture = [&](int index) {
        std::string name;
        if (index < 0 || index >= textures) return name;
        const std::size_t record = number(212) + std::size_t(index) * 44;
        for (std::size_t at = record + number(record); at < file.size() && data[at]; ++at) name += data[at];
        return CleanMaterialName(name);
    };
    if (skin >= families) skin = 0;
    for (int i = 0; i < std::min(columns, textures); ++i) {
        const std::size_t offset = std::size_t(table) + (std::size_t(skin) * columns + i) * 2;
        std::uint16_t used = 0;
        if (offset + 2 > file.size()) break;
        std::memcpy(&used, data + offset, 2);
        out[texture(i)] = texture(used);
    }
    return out;
}

/*
   AddStaticProps()
   Adds the BSP's static props to the streaming scene: their materials need records too. Only models in the assets
   are known here; the materials of the others keep their small mips.
 */
void AddStaticProps(Respawn::Stream::Scene &scene, const std::string &bsp) {
    using Respawn::Stream::detail::at;
    using Respawn::Stream::Vec;
    const std::vector<char> lump = Respawn::BspReader(bsp).readLump(0x23);
    if (lump.size() < 24) return;
    const std::size_t paths = at<std::uint32_t>(lump, 20), header = 24 + paths * sizeof(Titanfall::GameLumpPath_t);
    const std::uint32_t count = at<std::uint32_t>(lump, header), firstClear = at<std::uint32_t>(lump, header + 8);
    struct Face {
        std::array<Vector3, 3> points;
        float uvArea;
    };
    struct Mesh {
        std::vector<Face> faces;
        int material;
    };
    std::map<std::pair<int, int>, std::vector<Mesh>> models;
    std::map<std::string, int> known;
    std::set<std::string> missing;
    for (std::uint32_t i = 0; i < count; ++i) {
        const auto prop = at<Titanfall2::GameLumpProp_t>(lump, header + 12 + i * sizeof(Titanfall2::GameLumpProp_t));
        const auto [entry, isNew] = models.try_emplace({prop.modelName, prop.skin});
        if (isNew) {
            const auto path = at<Titanfall::GameLumpPath_t>(lump, 24 + prop.modelName * sizeof(Titanfall::GameLumpPath_t));
            const std::string model(path.path, strnlen(path.path, sizeof(path.path)));
            const auto meshes = LoadModelWalker(model.c_str(), 0);
            if (meshes.empty()) missing.insert(model);
            const auto names = meshes.empty() ? std::map<std::string, std::string>() : PropMaterialNames(model.c_str(), prop.skin);
            for (const AssMeshWalker *mesh : meshes) {
                std::string name = CleanMaterialName(mesh->getShaderName());
                if (const auto found = names.find(name); found != names.end() && !found->second.empty()) name = found->second;
                if (scene.materials.size() == 1024 && !known.count(name)) continue;  // the format's most
                const auto [material, added] = known.emplace(name, static_cast<int>(scene.materials.size()));
                if (added) scene.materials.push_back({name, Respawn::Stream::assetGuid("material/" + name + "_fix.rpak")});
                Mesh &out = entry->second.emplace_back();
                out.material = material->second;
                mesh->forEachFace([&out](const Vector3 (&xyz)[3], const Vector2 (&st)[3]) {
                    const Vector2 u = st[1] - st[0], v = st[2] - st[0];
                    out.faces.push_back({{xyz[0], xyz[1], xyz[2]}, std::abs(static_cast<float>(u.x() * v.y() - u.y() * v.x()))});
                });
            }
        }
        Matrix4 transform(g_matrix4_identity);
        matrix4_transform_by_euler_xyz_degrees(transform, prop.origin, angles_pyr2rpy(prop.angles), Vector3(prop.scale));
        for (const Mesh &mesh : entry->second)
            for (const Face &face : mesh.faces) {
                std::array<Vec, 3> p;
                for (int k = 0; k < 3; ++k) {
                    const Vector3 q = matrix4_transformed_point(transform, face.points[k]);
                    p[k] = {static_cast<float>(q.x()), static_cast<float>(q.y()), static_cast<float>(q.z())};
                }
                if (prop.scale < 0) std::swap(p[1], p[2]);
                const float area = Respawn::Stream::length(Respawn::Stream::cross(p[1] - p[0], p[2] - p[0]));
                scene.triangles.push_back({p[0], p[1], p[2], area > 0 ? std::sqrt(face.uvArea / area) : 0, mesh.material, i >= firstClear});
            }
    }
    if (!missing.empty())
        Sys_Printf("%9zu static prop models are not in the assets: their textures get no streaming data\n", missing.size());
}
}


/*
   WriteStreamingData()
   Writes <map>.stbsp beside a finished BSP: which mips of each material are seen from where. Without it
   the game keeps streamed textures, such as nearly all retail ones, at their smallest mips.
 */
bool Titanfall2::WriteStreamingData(const char *filename) {
    const std::string bsp = filename;
    const std::string base = bsp.substr(0, bsp.size() - std::min<std::size_t>(4, bsp.size()));
    const std::string path = base + ".stbsp";
    remove(path.c_str());  // never leave an older build's file
    try {
        std::string text;
        for (const char *part : {"_env.ent", "_script.ent"}) {
            std::ifstream file(base + part, std::ios::binary);
            text.append(std::istreambuf_iterator<char>(file), {});
        }
        const std::vector<char> own = Respawn::BspReader(bsp).readLump(0);
        text.append(own.begin(), own.end());
        Respawn::Stream::Scene scene = Respawn::Stream::readScene(bsp, text);
        AddStaticProps(scene, bsp);
        if (scene.materials.empty()) return true;  // nothing drawn, nothing to stream
        const std::vector<char> data = Respawn::Stream::encode(scene, Respawn::Stream::coverage(scene));
        std::ofstream out(path, std::ios::binary);
        out.write(data.data(), static_cast<std::streamsize>(data.size()));
        out.close();
        if (!out) throw std::runtime_error("cannot write " + path);
        Sys_Printf("%9zu materials in the texture streaming data (%zu KB)\n", scene.materials.size(), data.size() / 1024);
        return true;
    } catch (const std::exception &error) {
        remove(path.c_str());
        Sys_Warning("No texture streaming data: %s. Streamed textures will look blurred.\n", error.what());
        return false;
    }
}


/*
   StreamMain()
   Writes the texture streaming data of finished Titanfall 2 BSPs, for maps that were built or changed elsewhere.
 */
int StreamMain(Args &args) {
    if (args.empty()) {
        Sys_Printf("Usage: remap -stream <map.bsp> [map2.bsp ...]\n");
        return -1;
    }
    int failed = 0;
    while (!args.empty()) {
        const std::string bsp = args.takeFront();
        Sys_Printf("%s\n", bsp.c_str());
        if (!Titanfall2::WriteStreamingData(bsp.c_str())) failed = 1;
    }
    return failed;
}


/*
   CompileR2BSPFile()
   Compiles a Titanfall 2 bsp file and sorts entities into ent files
*/
void CompileR2BSPFile() {
    Titanfall::ClearVertexIndices();
    ExpandMPMenuPrefabs();
    Titanfall2::SetUpGameLump();

    // Bake lightmaps only for maps that place lights; others keep the unlit stubs.
    Shared::lightmapsEnabled = false;
    for (const entity_t &entity : entities) {
        if (Titanfall2::IsLightEntity(entity)) {
            Shared::lightmapsEnabled = true;
            break;
        }
    }
    // Large maps fit their lightmaps on fewer, bigger pages.
    if (!entities.empty() && entities[0].intForKey("_remap_lightmap_pagesize") > 0)
        Shared::lightmapPageSize = std::min(4096, entities[0].intForKey("_remap_lightmap_pagesize"));
    if (Shared::lightmapsEnabled)
        Shared::lightmapAtlas.reset(Shared::lightmapPageSize, Shared::lightmapPageSize, Shared::lightmapGutter);
    const entity_t *world = nullptr;

    // Cell/Portal planes
    Titanfall::Bsp::planes.emplace_back(Plane3f(0, 1, 0, 0));
    // TODO: set cmGrid.brushSidePlaneOffset here

    // Multi-cell maps keep each world mesh inside one visibility cell, so cells
    // can cull them, as retail does (TF2 1.3 cells per mesh): build the cell
    // graph first and split world faces along it (Shared::splitFaceByCells).
    // "_vis_nosplit" "1" keeps merged meshes.
    const std::size_t planeCount = Titanfall::Bsp::planes.size();
    if (!entities.empty() && Titanfall2::PrepareVisibilityCells(entities[0])) {
        Shared::splitFaceByCells = Titanfall2::CellFaceSplitter();  // keeps its own plane copies
        // Drop the portal planes again so the plane lump keeps its usual order
        // (collision planes first): with them here, Northstar created none of
        // the _spawn.ent entities (TF2-31). The final graph re-adds them.
        Titanfall::Bsp::planes.resize(planeCount);
    }

    Shared::sideCubemap = Titanfall2::SideCubemapLookup();
    REMAP_STAGE("CompileR2BSPFile (total)");
    for (entity_t &entity : entities) {
        const char *pszClassname = entity.classname();

        if (entity.intForKey("_remap_preview")) continue; // editor-only recovered mesh proxy

        #define ENT_IS(classname) striEqual(pszClassname, classname)
        #define ENT_IS_PREFIX(classname) striEqualPrefix(pszClassname, classname)

        // NOTE: entities' classnames are editorclasses until we call EmitEntity
        if (Titanfall2::IsLightEntity(entity))
            Titanfall2::CollectLight(entity);
        if (entity.classname_is("env_cubemap"))
            Titanfall2::CollectCubemap(entity);

        if (ENT_IS("worldspawn")) { // "worldspawn" is most of the map, should always be the 1st entity
            world = &entity;
            Titanfall::BeginModel(entity);

            { REMAP_STAGE("MakeMeshes (world)"); Shared::MakeMeshes(entity); }
            { REMAP_STAGE("MakeVisReferences"); Shared::MakeVisReferences(); }

            const std::size_t firstMesh = Titanfall::Bsp::meshes.size();
            { REMAP_STAGE("EmitMeshes (world)"); Titanfall::EmitMeshes(entity); }
            Titanfall2::CheckWorldIndexBudget(firstMesh);

            { REMAP_STAGE("EmitCollisionGrid"); Titanfall::EmitCollisionGrid(entity); }

            Titanfall::EmitLevelInfoWorldspawn();

            // Sky meshes render separately; their indices must not be treated
            // as ordinary world/prop objects by the cell AABB traversal.
            const uint32_t firstSky = Titanfall::Bsp::levelInfo.back().firstSkyMeshIndex;
            Shared::visRefs.erase(std::remove_if(Shared::visRefs.begin(), Shared::visRefs.end(),
                [firstSky](const Shared::visRef_t &ref) { return ref.index >= firstSky; }), Shared::visRefs.end());

            Titanfall::EndModel();
        /* props for gamelump */
        } else if (ENT_IS("prop_static")) { // Compile as static props into gamelump
            continue; // Don't emit as entity
        } else if (ENT_IS("func_occluder")) {
            Titanfall::EmitOcclusionMeshes( entity );
            continue; // Don't emit as entity
        } else {
            // TODO: Some entities may not support keyvalue brush definitions, test
            if( g_bExternalModels && ENT_IS_PREFIX("trigger_") ) {
                Titanfall::EmitTriggerBrushPlaneKeyValues(entity);
            } else {
                if( entity.brushes.size() || entity.patches || entity.valueForKey("_remap_mesh")[0] ) {
                    Titanfall::BeginModel(entity);
                    Shared::MakeMeshes(entity);
                    Titanfall::EmitMeshes(entity);
                    Titanfall::EmitModelGridCell(entity);
                    Titanfall::EndModel();
                }
            }
        }

        Titanfall2::EmitEntity(entity);

        #undef ENT_IS
    }

    // Static props go in by class, so they wait until the other entities are done.
    {
        const auto runs = Respawn::StaticPropRuns();
        for (int kind = 0; kind < 3; ++kind)
            for (entity_t *prop : runs[kind])
                Titanfall2::EmitStaticProp(*prop, kind);
        if (!runs[1].empty() || !runs[2].empty())
            Sys_Printf("%9zu static props with translucent parts, %zu translucent\n", runs[1].size(), runs[2].size());
    }

    Titanfall::ClearVertexIndices(); // Geometry is complete; release lookup caches before lighting.

    // Write entity partitions we used
    Titanfall::EmitEntityPartitions();

    // Build the default visibility tree; selective cells distribute these same refs.
    { REMAP_STAGE("MakeVisTree"); Shared::visRoot = Shared::MakeVisTree(Shared::visRefs, 1e30f); }
    if (Shared::visRefs.empty()) {
        // A sky-only scene has no ordinary objects, but still needs finite
        // cell access bounds. Do not reinsert sky meshes as object references.
        Shared::visRoot.minmax = Titanfall::Bsp::models.at(0).minmax;
    }
    //Shared::MergeVisTree(Shared::visRoot);
    if (!world) Error("TF2 BSP requires worldspawn");

    // Emit level info
    Titanfall2::EmitLevelInfo();

    if (Shared::lightmapsEnabled && world) {
        REMAP_STAGE("EmitLighting");
        Titanfall2::EmitLighting(*world);
    }
    if (!Titanfall2::Bsp::lightingBaked) {
        REMAP_STAGE("EmitCubemaps");
        Titanfall2::EmitCubemaps(nullptr, nullptr);
    }

    // Emit lumps we dont generate yet, but need for the map to load
    { REMAP_STAGE("EmitStubs"); Titanfall2::EmitStubs(); Titanfall::EmitStubs(); }
    // Replace shared legacy portal placeholders only after EmitStubs initializes them.
    { REMAP_STAGE("EmitVisibility"); Titanfall2::EmitVisibility(*world); }
}


/*
   CheckWorldIndexBudget()
   Warns when the world model may exceed the retail engine's index capacity
*/
void Titanfall2::CheckWorldIndexBudget(std::size_t firstMesh) {
    // The retail engine compares the world indices it submits in one frame
    // against 0x300000. Odd triangle counts are padded to pairs; this per-mesh
    // estimate is inherited research, see docs/respawn/RESPAWN_GRAVEMIND.md and
    // tools/respawn/audit_tf2_budget.py. It counts every mesh as visible: 13 of
    // 36 retail maps exceed it in total (sp_beacon_spoke0 1.41x, mp_eden 1.17x)
    // and rely on visibility, so it only matters for a map without portals.
    constexpr std::uint64_t capacity = 0x300000;
    // It also stops at 2,048 batches (+0xB7304): runs of visible meshes, in file
    // order, with one vertex type, material sort and light mask. Light masks are set
    // at run time, so this counts the fewest batches a full view can need.
    constexpr std::size_t batchCapacity = 0x800;
    std::size_t batches = 0;
    std::pair<int, int> previous = {-1, -1};
    std::uint64_t padded = 0;
    for (std::size_t i = firstMesh; i < Titanfall::Bsp::meshes.size(); i++) {
        const std::uint64_t triangles = Titanfall::Bsp::meshes[i].triCount;
        padded += 3 * (triangles + (triangles & 1));
        const std::pair<int, int> batch = {int(Titanfall::Bsp::meshes[i].flags & 0x600),
                                           int(Titanfall::Bsp::meshes[i].materialOffset)};
        batches += batch != previous;
        previous = batch;
    }

    Sys_Printf("%9llu estimated padded world indices (%.2f%% of retail capacity)\n",
               (unsigned long long)padded, 100.0 * padded / capacity);
    if (padded > capacity)
        Sys_FPrintf(SYS_WRN, "WARNING: World model has more indices than Titanfall 2 draws in one frame (%llu); "
                    "it needs visibility cells (_viewportals) so no view submits them all\n", (unsigned long long)capacity);
    Sys_Printf("%9zu draw batches with the whole world in view\n", batches);
    if (batches > batchCapacity)
        Sys_FPrintf(SYS_WRN, "WARNING: World model needs more draw batches than Titanfall 2 allows in one view (%zu); "
                    "meshes past the limit are not drawn\n", batchCapacity);
}


/*
   EmitEntity()
   Saves an entity into it's corresponding .ent file or the lump in the .bsp
*/
void Titanfall2::EmitEntity(const entity_t &e) {
    // temporary enums
    #define ENT_BSP     0
    #define ENT_ENV     1
    #define ENT_FX      2
    #define ENT_SCRIPT  3
    #define ENT_SND     4
    #define ENT_SPAWN   5

    int dest = ENT_BSP;  // deferred write
    const char *classname = e.classname();
    // An entity from a compiled map already has its game class; the editor class
    // it was placed as is what decides the file.
    if (const char *editorclass = e.valueForKey("editorclass"); editorclass[0])
        classname = editorclass;
    entity_t e2 = (entity_t)e;  // stripping const so we can make changes

    // NOTE: key string compares also exist as methods but we really need to unroll all those function calls
    // -- resist the urge to optimise all these string compares, there are more important jobs to do.
    #define ENT_IS(x)          striEqual(classname, x)
    #define ENT_STARTS(x)      striEqualPrefix(classname, x)
    #define EDITORCLASS(x, y)  if (ENT_IS(y)) { e2.setKeyValue("classname", x); e2.setKeyValue("editorclass", y); }
    // Compiled into CUBEMAPS; retail entity files have no env_cubemap.
    if (ENT_IS("env_cubemap"))
        return;
    // NOTE: we test for script entities last, as it's the most complex & edge-case ridden
    // TODO: filter out editor only entities (e.g. prop_static, env_cubemap, info_lightprobe, light (static worldlights), etc.)
    // !!! and make sure those entities still get used for the appropriate lumps !!!
    // bsp
    if (ENT_IS("env_soundscape_triggerable")
      ||ENT_IS("env_wind")
      ||ENT_IS("envmap_volume")
      ||ENT_IS("fog_volume")
      ||ENT_IS("func_wallrun_curve")
      ||ENT_IS("func_window_hint")
      ||ENT_IS("info_intermission")
      ||ENT_IS("info_lightprobe")
      ||ENT_IS("info_spawnpoint_flag")
      ||ENT_IS("info_teleport_destination")
      ||ENT_IS("prop_dynamic_clientside")
      ||ENT_IS("prop_exfil_panel")
      ||ENT_IS("trigger_indoor_area")
      ||ENT_IS("trigger_no_grapple")
      ||ENT_IS("trigger_out_of_bounds")
      ||ENT_IS("water_lod_control")
      ||ENT_IS("worldspawn")) {
        dest = ENT_BSP;
        /* editorclass conversion */
        EDITORCLASS("prop_dynamic", "prop_dynamic_clientside")
    }
    // env
    else if (ENT_IS("color_correction")
     || ENT_IS("env_fog_controller")
     || ENT_STARTS("light")
     || ENT_IS("sky_camera")
     || ENT_IS("stream_hint_point")) {
        dest = ENT_ENV;
    // fx
    } else if (ENT_IS("beam_spotlight")
            || ENT_STARTS("info_target_fx")
            || ENT_STARTS("info_particle_system")) {
        dest = ENT_FX;
        /* editorclass conversion */
        EDITORCLASS("info_particle_system", "info_particle_system_clientside")
        else EDITORCLASS("info_target", "info_target_fx")
        else EDITORCLASS("info_target_clientside", "info_target_fx_clientside")
    // snd
    // Every trigger_soundscape in 23 retail maps (462) is in _snd, unlike other triggers.
    } else if (ENT_IS("ambient_generic")
            || ENT_IS("trigger_soundscape")) {
        dest = ENT_SND;
    // spawn
    } else if (ENT_IS("info_frontline")
            || (ENT_STARTS("info_spawnpoint_") && !ENT_IS("info_spawnpoint_checkpoint"))) {
        dest = ENT_SPAWN;
        /* editorclass conversion */
        EDITORCLASS("info_spawnpoint_marvin", "info_spawnpoint_megaturret")
    // script
    #define EC_it(x)  else EDITORCLASS("info_target", "info_" #x)
    } else if (ENT_STARTS("info_")) {
        dest = ENT_SCRIPT;
        /* editorclass conversion */
        EDITORCLASS("info_node", "info_node_spectre")
        EC_it("airdrop_event")
        EC_it("attrition_bank")
        EC_it("attrition_camp")
        EC_it("bomb_mode_base")
        EC_it("bomb_mode_bomb")
        EC_it("bomb_mode_pilot_defuse_point")
        EC_it("dropship_deploy_position")
        EC_it("fd_ai_position")
        EC_it("fd_battery_port")
        EC_it("fd_harvester")
        EC_it("fd_mode_model")
        EC_it("fd_route_node")
        EC_it("fd_smoke_screen")
        EC_it("fd_turret_site")
        EC_it("fw_camp")
        EC_it("fw_team_tower")
        EC_it("fw_turret_site")
        EC_it("lts_bomb_site")
        EC_it("move_animation")
        EC_it("move_target")
        EC_it("pet_titan_start")
        EC_it("potential_threat_target")
        EC_it("spawnpoint_checkpoint")
        EC_it("startpoint")
        #define EC_sr_i(x)  else EDITORCLASS("script_ref", "info_" #x)
        EC_sr_i("atcoop_weapon_chest")
        EC_sr_i("don_panel")
        EC_sr_i("fw_battery_port")
        EC_sr_i("fw_foundation_plate")
        EC_sr_i("fw_sonar_site")
        EC_sr_i("fw_titan_barricade")
        EC_sr_i("pve_guard_spawn")
        EC_sr_i("pve_patrol_spawn")
        EC_sr_i("speedball_flag")
        #undef ED_sr_i
    // script
    } else if (ENT_STARTS("mp_")) {
        dest = ENT_SCRIPT;
        /* editorclass conversion */
        #define EC_it_mp(x)  else EDITORCLASS("info_target", "mp_" #x)
        EDITORCLASS("info_target", "mp_titanweapon_leadwall")
        EC_it_mp("titanweapon_meteor")
        EC_it_mp("titanweapon_particle_accelerator")
        EC_it_mp("titanweapon_rocketeer_rocketstream")
        EC_it_mp("titanweapon_sniper")
        EC_it_mp("titanweapon_sticky_40mm")
        else if (ENT_STARTS("mp_weapon_")) {
            EDITORCLASS("info_target", "mp_weapon_alternator_smg")
            EC_it_mp("weapon_arc_launcher")
            EC_it_mp("weapon_autopistol")
            EC_it_mp("weapon_car")
            EC_it_mp("weapon_defender")
            EC_it_mp("weapon_dmr")
            EC_it_mp("weapon_doubletake")
            EC_it_mp("weapon_epg")
            EC_it_mp("weapon_esaw")
            EC_it_mp("weapon_frag_drone")
            EC_it_mp("weapon_frag_grenade")
            EC_it_mp("weapon_g2")
            EC_it_mp("weapon_grenade_electric_smoke")
            EC_it_mp("weapon_grenade_emp")
            EC_it_mp("weapon_grenade_gravity")
            EC_it_mp("weapon_hemlok")
            EC_it_mp("weapon_hemlok_smg")
            EC_it_mp("weapon_lmg")
            EC_it_mp("weapon_lstar")
            EC_it_mp("weapon_mastiff")
            EC_it_mp("weapon_mgl")
            EC_it_mp("weapon_pulse_lmg")
            EC_it_mp("weapon_r97")
            EC_it_mp("weapon_rocket_launcher")
            EC_it_mp("weapon_rspn101")
            EC_it_mp("weapon_satchel")
            EC_it_mp("weapon_semipistol")
            EC_it_mp("weapon_shotgun")
            EC_it_mp("weapon_shotgun_pistol")
            EC_it_mp("weapon_smr")
            EC_it_mp("weapon_sniper")
            EC_it_mp("weapon_softball")
            EC_it_mp("weapon_thermite_grenade")
            EC_it_mp("weapon_vinson")
            EC_it_mp("weapon_wingman")
            #undef EC_it_mp
        }
    // script
    } else if (ENT_STARTS("npc_")) {
        dest = ENT_SCRIPT;
        /* editorclass conversion */
        #define EC_npc(x, y)  else EDITORCLASS("npc_" x, "npc_" x y)
        EDITORCLASS("npc_drone", "npc_mrvn_drone")
        EC_npc("dropship", "soldiers")
        else EDITORCLASS("npc_soldier", "npc_shield_captain_imc")
        else if (ENT_STARTS("npc_soldier_")) {
            EDITORCLASS("npc_soldier", "npc_soldier_hero_sarah")
            EC_npc("soldier", "imc_antititan")
            EC_npc("soldier", "imc_lmg")
            EC_npc("soldier", "imc_rifle")
            EC_npc("soldier", "imc_shotgun")
            EC_npc("soldier", "imc_sidearm")
            EC_npc("soldier", "imc_smg")
            EC_npc("soldier", "imc_sniper")
            EC_npc("soldier", "militia")
        } else EDITORCLASS("npc_soldier", "npc_specialist_imc")
        else if (ENT_STARTS("npc_spectre_")) {
            EDITORCLASS("npc_spectre", "npc_spectre_antititan")
            EC_npc("spectre", "lmg")
            EC_npc("spectre", "rifle")
            EC_npc("spectre", "shotgun")
            EC_npc("spectre", "smg")
            EC_npc("spectre", "sniper")
        } else if (ENT_STARTS("npc_stalker_")) {
            EDITORCLASS("npc_stalker", "npc_stalker_crawling")
            EC_npc("stalker", "crawling_mossy")
            EC_npc("stalker", "zombie")
            EC_npc("stalker", "zombie_mossy")
        } else if (ENT_STARTS("npc_titan_")) {
            EDITORCLASS("npc_titan", "npc_titan_atlas_stickybomb")
            EC_npc("titan", "atlas_tracker")
            EC_npc("titan", "hero_sarah")
            EC_npc("titan", "ogre_meteor")
            EC_npc("titan", "ogre_minigun")
            EC_npc("titan", "stryder_leadwall")
            EC_npc("titan", "stryder_rocketeer")
            EC_npc("titan", "stryder_sniper")
            EC_npc("titan", "vanguard")
        }
        EC_npc("turret_sentry", "plasma")
        #undef EC_npc
        else EDITORCLASS("prop_dynamic", "npc_spectre_rack_wall")
    // script
    } else if (ENT_STARTS("script_")) {
        dest = ENT_SCRIPT;
        /* editorclass conversion */
        EDITORCLASS("prop_dynamic", "script_crane")
        EC_it("script_crane_cargo")
        EC_it("script_drone_platform_despawn")
        EC_it("script_drone_platform_spawn")
        EC_it("script_mover_path")
        #undef EC_it
        else EDITORCLASS("prop_dynamic", "script_door")
        else EDITORCLASS("prop_dynamic", "script_drone_platform_large")
        else EDITORCLASS("prop_dynamic", "script_switch")
        else EDITORCLASS("script_marvin_job", "script_marvin_drone_job")
        else EDITORCLASS("script_mover_lightweight", "script_collectible")
        else EDITORCLASS("script_mover_lightweight", "script_rotator")
        else EDITORCLASS("script_mover_lightweight", "script_soundeffect")
        #define EC_sr_s(x)  else EDITORCLASS("script_ref", "script_" x)
        EC_sr_s("battery_generator")
        EC_sr_s("bird_alert")
        EC_sr_s("combatpath_enemy_reinforce")
        EC_sr_s("combatpath_friendlygoal")
        EC_sr_s("combatpath_spawnposition_imc")
        EC_sr_s("combatpath_spawnposition_mil")
        EC_sr_s("frontier_zone")
        EC_sr_s("pickup_ammo")
        EC_sr_s("pickup_health")
        EC_sr_s("pickup_health_large")
        EC_sr_s("pickup_weapon")
        EC_sr_s("power_up_other")
        EC_sr_s("titan_battery")
        #undef EC_sr_s
    // script
    } else if (ENT_STARTS("trigger_")) {
        dest = ENT_SCRIPT;
        /* editorclass conversion */
        #define EC_tm(x)  else EDITORCLASS("trigger_multiple", "trigger_" x)
        EDITORCLASS("trigger_multiple", "trigger_checkpoint")
        EC_tm("checkpoint_forced")
        EC_tm("checkpoint_safe")
        EC_tm("checkpoint_silent")
        EC_tm("checkpoint_to_safe_spots")
        EC_tm("deadly_fog")
        EC_tm("death_fall")
        EC_tm("flag_clear")
        EC_tm("flag_set")
        EC_tm("flag_touching")
        EC_tm("friendly")
        EC_tm("friendly_follow")
        EC_tm("fw_territory")
        EC_tm("level_transition")
        EC_tm("mp_spawn_zone")
        EC_tm("quickdeath")
        EC_tm("quickdeath_checkpoint")
        EC_tm("spawn")
        EC_tm("teleporter")
        #undef EC_tm
    // script
    } else if (ENT_IS("assault_assaultpoint")
            || ENT_STARTS("func_brush")
            || ENT_IS("move_rope")
            || ENT_IS("path_track")
            || ENT_STARTS("prop_")
            || ENT_IS("traverse")
            || ENT_IS("toy_arc_switch")) {
        dest = ENT_SCRIPT;
        /* editorclass conversion */
        EDITORCLASS("func_brush", "func_brush_fw_territory_border")
        else EDITORCLASS("func_brush", "func_brush_navmesh_separator")
        else EDITORCLASS("prop_script", "toy_arc_switch")
        else EDITORCLASS("trigger_multiple", "checkpoint_disabled_volume")
    } else {
        dest = ENT_BSP;  // anything we missed should still ship
    }
    #undef ENT_IS
    #undef ENT_STARTS
    #undef EDITORCLASS

    // TODO: general entity edits (e.g. float angle (Yaw) -> float[3] angles (Pitch Yaw Roll))

    // write
    StringOutputStream data;
    data << "{\n";
    for (const epair_t &pair : e2.epairs) {  // e2 to get editorclass changes
        if (striEqualPrefix(pair.key.c_str(), "_remap_")) continue;
        data << "\"" << pair.key.c_str() << "\" \"" << pair.value.c_str() << "\"\n";
    }
    data << "}\n";

    std::vector<char> str = { data.begin(), data.end() };

    #define ENT_APPEND(x)  Titanfall::Ent::x.insert(Titanfall::Ent::x.end(), str.begin(), str.end()); break
    switch (dest) {
        case ENT_BSP:
            Titanfall::Bsp::entities.insert(Titanfall::Bsp::entities.end(), str.begin(), str.end()); break;
        case ENT_ENV:
            ENT_APPEND(env);
        case ENT_FX:
            ENT_APPEND(fx);
        case ENT_SCRIPT:
            ENT_APPEND(script);
        case ENT_SND:
            ENT_APPEND(snd);
        case ENT_SPAWN:
            ENT_APPEND(spawn);
        // NOTE: default should never be hit
    }
    #undef ENT_APPEND
    #undef ENT_BSP
    #undef ENT_ENV
    #undef ENT_FX
    #undef ENT_SCRIPT
    #undef ENT_SND
    #undef ENT_SPAWN
}


/*
    EmitStubs
    Fills out all the nessesary lumps we dont generate so the map at least boots and we can noclip around
*/
void Titanfall2::EmitStubs() {
    {  // World Lights
        constexpr std::array<uint8_t, 1008> data = {
            0x00, 0x00, 0xC0, 0x42, 0x00, 0x00, 0x10, 0x42, 0x00, 0x80, 0x82, 0x43, 0xCE, 0xCC, 0x4C, 0x3E,
            0xCE, 0xCC, 0x4C, 0x3E, 0xCE, 0xCC, 0x4C, 0x3E, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x05, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0xDF, 0x00, 0xC0, 0xC2, 0x99, 0xFB, 0x0F, 0xC2, 0x00, 0x80, 0x82, 0x43, 0xCE, 0xCC, 0x4C, 0x3E,
            0xCE, 0xCC, 0x4C, 0x3E, 0xCE, 0xCC, 0x4C, 0x3E, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x05, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0xC0, 0x42, 0x00, 0x00, 0x10, 0x42, 0x00, 0x80, 0x82, 0x43, 0x00, 0x00, 0x80, 0x40,
            0x00, 0x00, 0x80, 0x40, 0x00, 0x00, 0x80, 0x40, 0x1D, 0xBF, 0xAB, 0xBE, 0x92, 0x8B, 0x06, 0x3F,
            0xFC, 0x25, 0x48, 0xBF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0xDF, 0x00, 0xC0, 0xC2, 0x99, 0xFB, 0x0F, 0xC2, 0x00, 0x80, 0x82, 0x43, 0x00, 0x00, 0x80, 0x40,
            0x00, 0x00, 0x80, 0x40, 0x00, 0x00, 0x80, 0x40, 0xC7, 0xEB, 0x8B, 0x3E, 0xEB, 0xD3, 0x05, 0xBF,
            0x62, 0xB7, 0x4E, 0xBF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0xC2, 0x00, 0x00, 0x60, 0xC1, 0x00, 0x00, 0xC2, 0x42, 0x3A, 0x19, 0x00, 0x46,
            0x4B, 0x16, 0xC3, 0x46, 0xF6, 0x55, 0x08, 0x47, 0x22, 0xD1, 0x18, 0x3E, 0x41, 0x84, 0x52, 0xBF,
            0x41, 0x91, 0x0C, 0xBF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xB2, 0x8F, 0x70, 0x3F,
            0x43, 0x1D, 0xAF, 0x3E, 0x00, 0x00, 0x80, 0x3F, 0x00, 0x00, 0x48, 0x43, 0x00, 0x00, 0x80, 0x3F,
            0x65, 0xF0, 0x1F, 0xBC, 0x8F, 0xBA, 0xC7, 0x37, 0x68, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x80, 0x3F,
            0x00, 0x00, 0x18, 0xC2, 0x00, 0x00, 0x85, 0x43, 0x00, 0x00, 0x8E, 0x43, 0xA5, 0x7B, 0x20, 0x47,
            0x27, 0x68, 0xF4, 0x47, 0x7E, 0xCD, 0x2A, 0x48, 0x26, 0x86, 0x6A, 0x3E, 0xD4, 0x96, 0x2B, 0xBF,
            0x60, 0xB5, 0x34, 0xBF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xB2, 0x8F, 0x70, 0x3F,
            0x43, 0x1D, 0xAF, 0x3E, 0x00, 0x00, 0x80, 0x3F, 0x00, 0x00, 0xAF, 0x43, 0x00, 0x00, 0x80, 0x3F,
            0x98, 0xC9, 0xB6, 0xBB, 0x63, 0x6F, 0x02, 0x37, 0x38, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x80, 0x3F,
            0x00, 0x00, 0x2A, 0x43, 0x00, 0x00, 0x56, 0x43, 0x00, 0x00, 0xB4, 0xC2, 0x34, 0x9D, 0xA4, 0x3E,
            0xC6, 0x6B, 0xE7, 0x3E, 0x00, 0xFF, 0xFE, 0x3E, 0x92, 0x2A, 0xB6, 0xBE, 0x60, 0x46, 0x13, 0xBF,
            0x07, 0x8C, 0x3C, 0x3F, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xB2, 0x8F, 0x70, 0x3F,
            0x43, 0x1D, 0xAF, 0x3E, 0x00, 0x00, 0x80, 0x3F, 0x00, 0x00, 0xC8, 0x43, 0x00, 0x00, 0x80, 0x3F,
            0x54, 0xA9, 0xF9, 0xB8, 0x8F, 0xBA, 0xC7, 0xB6, 0x1C, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x80, 0x3F,
            0x00, 0x00, 0x98, 0xC1, 0x00, 0x00, 0xD8, 0x41, 0x00, 0x00, 0x98, 0xC1, 0x01, 0x40, 0x1C, 0x47,
            0x3C, 0x95, 0xDF, 0x46, 0x06, 0x81, 0x88, 0x46, 0x64, 0xF5, 0x1F, 0x3F, 0xD0, 0x05, 0xFD, 0x3E,
            0x2B, 0xBD, 0x1A, 0x3F, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x7D, 0x1B, 0x44, 0x3F,
            0xBA, 0x8D, 0x24, 0x3F, 0x00, 0x00, 0x80, 0x3F, 0x00, 0x00, 0x96, 0x43, 0x00, 0x00, 0x80, 0x3F,
            0xE3, 0x70, 0x26, 0xB9, 0x63, 0x89, 0x31, 0xB7, 0x38, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x80, 0x3F,
            0x00, 0x00, 0x92, 0xC2, 0x00, 0x00, 0x4C, 0xC3, 0x00, 0x00, 0x80, 0x41, 0x01, 0x50, 0x43, 0x48,
            0x05, 0xD1, 0x04, 0x48, 0x47, 0xA1, 0xAA, 0x47, 0xEE, 0x1C, 0x0B, 0x3F, 0xD0, 0xB3, 0x32, 0x3F,
            0x14, 0xBD, 0xEE, 0x3E, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x7D, 0x1B, 0x44, 0x3F,
            0xBA, 0x8D, 0x24, 0x3F, 0x00, 0x00, 0x80, 0x3F, 0x00, 0x00, 0x5E, 0x43, 0x00, 0x00, 0x80, 0x3F,
            0x94, 0xEB, 0x60, 0xB9, 0xB5, 0x1A, 0xA2, 0xB7, 0x38, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x80, 0x3F
        };
        Titanfall2::Bsp::worldLights_stub = { data.begin(), data.end() };
    }
    {  // LightMap Headers
        constexpr std::array<uint8_t, 8> data = {
            0x01, 0x00, 0x00, 0x00, 0x00, 0x02, 0x80, 0x00
        };
        Titanfall2::Bsp::lightMapHeaders_stub = { data.begin(), data.end() };
    }
    {  // LightMap Data Sky
        for (std::size_t i = 0; i < 524288; i++) {
            Titanfall2::Bsp::lightMapDataSky_stub.emplace_back(0);
        }
    }
}
