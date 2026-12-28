#include <set>
#include <string>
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
#include "../model.h"
#include "../bspfile_abstract.h"
#include "titanfall.h"
#include "../respawn/encoding.h"
#include "../respawn/oriented_bounds.h"
#include "../respawn/vector_index.h"

/*
    SurfaceFlags()
    The flags a material gives its texture data, meshes and triangle collision headers;
    retail stores the same bits in all three. The two mesh-only draw bits are left in.
*/
int Titanfall::SurfaceFlags(const shaderInfo_t &shader) {
    int flags = shader.surfaceFlags;
    if (flags & (S_SKY | S_SKY_2D)) return flags;
    if (g_game->bspVersion == 29) {
        // Retail TF1 draws lit-flat vertices only on cheap water tops and unlit-TS
        // only with Refract materials; R1Delta draws both black on ordinary ones. So v29
        // writes other lit-flat surfaces as lit-bump and unlit-TS as unlit.
        const int format = flags & S_VERTEX_UNLIT_TS;
        const bool water = (flags & 0x3008) == 0x3008;
        int replaced = -1;
        if (format == S_VERTEX_UNLIT_TS && !(flags & S_TRANSLUCENT)) replaced = S_VERTEX_UNLIT;
        else if (format == S_VERTEX_LIT_FLAT && !water) replaced = S_VERTEX_LIT_BUMP;
        if (replaced >= 0) {
            static std::set<std::string> warned;
            if (!(shader.compileFlags & C_NODRAW) && warned.insert(shader.shader.c_str()).second)
                Sys_Warning("%s: TF1 does not draw %s vertices here; writing %s\n", shader.shader.c_str(),
                            format == S_VERTEX_UNLIT_TS ? "unlit-TS" : "lit-flat",
                            replaced == S_VERTEX_UNLIT ? "unlit" : "lit-bump");
            flags = (flags & ~S_VERTEX_UNLIT_TS) | replaced;
        }
        if (water) return flags;
        if (shader.vmtFlags >= 0) return flags | shader.vmtFlags;
        if (shader.compileFlags & C_ALPHASHADOW) flags |= S_BUMPMAP;
    } else if (!(shader.compileFlags & C_NODRAW) && (flags & S_VERTEX_UNLIT_TS) == S_VERTEX_LIT_BUMP) {
        flags |= S_BUMPMAP;  // on every lit-bump mesh of 36 retail TF2 maps
    }
    if (shader.compileFlags & (C_TRANSLUCENT | C_DECAL)) flags |= S_TRANSLUCENT;
    return flags;
}

/*
    EmitTextureData()
    Emits texture data and returns its index
*/
uint32_t Titanfall::EmitTextureData(shaderInfo_t shader) {
    std::string  tex;
    try {
        tex = Respawn::textureName(shader.shader.c_str());
    } catch (const std::exception &error) {
        Error("EmitTextureData: \"%s\": %s", shader.shader.c_str(), error.what());
    }
    std::size_t  index;

    for (std::size_t i = 0; i < Titanfall::Bsp::textureData.size(); i++) {
        const auto &td = Titanfall::Bsp::textureData[i];
        const auto offset = Titanfall::Bsp::textureDataTable.at(td.name_index);
        if (Respawn::textureNameEquals(Titanfall::Bsp::textureDataData, offset, tex)) {
            return i;
        }
    }

    // Wasn't already saved, save it
    index = Titanfall::Bsp::textureData.size();

    // Add to Table
    StringOutputStream  data;
    data << tex.c_str();
    std::vector<char>  str = { data.begin(), data.end() + 1 };

    Titanfall::Bsp::textureDataTable.emplace_back(Titanfall::Bsp::textureDataData.size());
    Titanfall::Bsp::textureDataData.insert(Titanfall::Bsp::textureDataData.end(), str.begin(), str.end());

    Titanfall::TextureData_t &td = Titanfall::Bsp::textureData.emplace_back();
    td.name_index = Titanfall::Bsp::textureDataTable.size() - 1;
    td.sizeX = shader.shaderImage->width;
    td.sizeY = shader.shaderImage->height;
    td.visibleX = td.sizeX;
    td.visibleY = td.sizeY;
    td.flags = Titanfall::SurfaceFlags(shader);
    // v29 keeps above/underwater draw participation on MESHES, not the material
    // flags in TEXTURE_DATA. All 1,485 surveyed retail TF1 materials omit them.
    if (g_game->bspVersion == 29) {
        td.flags &= ~(S_MESH_UNKNOWN | S_TF1_UNDERWATER_DRAW);
        td.sizeX = td.visibleX = shader.shaderWidth;
        td.sizeY = td.visibleY = shader.shaderHeight;
    }
    // Retail v29 stores each texture's mean linear colour here (431 of 433 Angel
    // City records are nonzero); retail v37 leaves it zero. Average per pixel in
    // linear space, as Source's vrad does. Credit: r3muxd's R1 patch. A missing
    // texture (the white placeholder image) stays zero rather than claiming 1.0.
    td.reflectivity = Vector3(0, 0, 0);
    const image_t *image = shader.shaderImage;
    if (g_game->bspVersion == 29 && image && image->pixels && image->width > 0 && image->height > 0
        && !strEqual(image->name.c_str(), DEFAULT_IMAGE)) {
        const std::size_t pixels = static_cast<std::size_t>(image->width) * image->height;
        double sum[3] = {0, 0, 0};
        for (std::size_t pixel = 0; pixel < pixels; ++pixel)
            for (unsigned channel = 0; channel < 3; ++channel) {
                const double c = image->pixels[pixel * 4 + channel] / 255.0;
                sum[channel] += c <= 0.04045 ? c / 12.92 : std::pow((c + 0.055) / 1.055, 2.4);
            }
        td.reflectivity = Vector3(sum[0] / pixels, sum[1] / pixels, sum[2] / pixels);
    }

    return index;
}


namespace {
Respawn::VectorIndex vertexIndex(EQUAL_EPSILON), normalIndex(EQUAL_EPSILON);
}

void Titanfall::ClearVertexIndices() {
    vertexIndex.clear();
    normalIndex.clear();
}


/*
    EmitVertex
    Saves a vertex into Titanfall::vertices and returns its index
*/
uint32_t Titanfall::EmitVertex(Vector3 &vertex) {
    const uint32_t found = vertexIndex.find(vertex, Titanfall::Bsp::vertices, VectorCompare);
    if (found != UINT32_MAX)
        return found;

    Titanfall::Bsp::vertices.emplace_back(vertex);
    return (uint32_t)Titanfall::Bsp::vertices.size() - 1;
}


/*
    EmitVertexNormal
    Saves a vertex normal into Titanfall::vertexNormals and returns its index
*/
uint32_t Titanfall::EmitVertexNormal(Vector3 &normal) {
    const uint32_t found = normalIndex.find(normal, Titanfall::Bsp::vertexNormals, VectorCompare);
    if (found != UINT32_MAX)
        return found;

    Titanfall::Bsp::vertexNormals.emplace_back(normal);
    return (uint32_t)Titanfall::Bsp::vertexNormals.size() - 1;
}


void Titanfall::SetupGameLump() {
    Titanfall::Bsp::gameLumpHeader.version = 1;
    memcpy( &Titanfall::Bsp::gameLumpHeader.ident, "prps", 4 );
    Titanfall::Bsp::gameLumpHeader.gameConst = 786432;
}

/*
    EmitOcclusionMeshVertex
    Emits a vertex in occlusion vertices, checks for duplicates
*/
uint16_t Titanfall::EmitOcclusionMeshVertex( Vector3 vertex ) {
    for( std::size_t i = 0; i < Titanfall::Bsp::occlusionMeshVertices.size(); i++ ) {
        if( VectorCompare(vertex, Titanfall::Bsp::occlusionMeshVertices.at(i)) ) {
            return i;
        }
    }

    Titanfall::Bsp::occlusionMeshVertices.emplace_back(vertex);
    return Titanfall::Bsp::occlusionMeshVertices.size() - 1;
}

/*
    EmitOcclusionMeshes
    Emits mesh information for func_occluder
*/
void Titanfall::EmitOcclusionMeshes( const entity_t &entity ) {
    for( const brush_t &brush : entity.brushes ) {
        for( const side_t &side : brush.sides ) {
            // Skip bevels as they have no windings
            if( side.bevel )
                continue;

            // Skip degenerate windings as they contribute no faces
            if( side.winding.size() < 3 )
                continue;

            for (std::size_t i = 0; i < side.winding.size() - 2; i++) {
                for (int j = 0; j < 3; j++) {
                    int vertIndex = (j == 0) ? 0 : i + j;
                    uint16_t index = Titanfall::EmitOcclusionMeshVertex( side.winding.at(vertIndex) );
                    Titanfall::Bsp::occlusionMeshIndices.emplace_back( index );
                }
            }
        }
    }

    for( parseMesh_t *patch = entity.patches; patch != NULL; patch = patch->next ) {
        mesh_t patchMesh = patch->mesh;

        for( int x = 0; x < (patchMesh.width - 1); x++ ) {
            for( int y = 0; y < (patchMesh.height - 1); y++ ) {
                int vertIndex = x + y * patchMesh.width;

                uint16_t index;

                index = Titanfall::EmitOcclusionMeshVertex( patchMesh.verts[vertIndex].xyz );
                Titanfall::Bsp::occlusionMeshIndices.emplace_back( index );
                index = Titanfall::EmitOcclusionMeshVertex( patchMesh.verts[vertIndex + patchMesh.width].xyz );
                Titanfall::Bsp::occlusionMeshIndices.emplace_back( index );
                index = Titanfall::EmitOcclusionMeshVertex( patchMesh.verts[vertIndex + patchMesh.width + 1].xyz );
                Titanfall::Bsp::occlusionMeshIndices.emplace_back( index );

                index = Titanfall::EmitOcclusionMeshVertex( patchMesh.verts[vertIndex].xyz );
                Titanfall::Bsp::occlusionMeshIndices.emplace_back( index );
                index = Titanfall::EmitOcclusionMeshVertex( patchMesh.verts[vertIndex + patchMesh.width + 1].xyz );
                Titanfall::Bsp::occlusionMeshIndices.emplace_back( index );
                index = Titanfall::EmitOcclusionMeshVertex( patchMesh.verts[vertIndex + 1].xyz );
                Titanfall::Bsp::occlusionMeshIndices.emplace_back( index );
            }
        }
    }
}

/*
    EmitObjReferences
    Emits obj references and returns an index to the first one
*/
std::size_t Titanfall::EmitObjReferences(Shared::visNode_t &node) {
    for (Shared::visRef_t &ref : node.refs) {
        Titanfall::ObjReferenceBounds_t &rb = Titanfall::Bsp::objReferenceBounds.emplace_back();
        rb.maxs = ref.minmax.maxs;
        rb.mins = ref.minmax.mins;

        Titanfall::Bsp::objReferences.emplace_back(ref.index);
    }

    return Titanfall::Bsp::objReferences.size() - node.refs.size();
}


/*
    GetTotalVisRefCount
    Calculates the total number of obj refs under a vistree node
*/
std::size_t GetTotalVisRefCount(const Shared::visNode_t &node) {
    std::size_t  count = node.refs.size();

    for (const Shared::visNode_t &n : node.children) {
        count += GetTotalVisRefCount(n);
    }

    return count;
}


/*
    GetTotalVisNodeChildCount
    Calculates the total child count of node
*/
uint16_t GetTotalVisNodeChildCount(Shared::visNode_t node) {
    uint16_t  count = node.children.size();

    for (Shared::visNode_t &n : node.children) {
        count += GetTotalVisNodeChildCount(n);
    }

    return count;
}


/*
    EmitVisNode
    Writes a vis tree node and everything under it.
    A node's subtree must hold one contiguous run of references that starts at its
    objRef, its own first: for a node wholly in view the engine does not visit the
    children but draws objRef .. objRef + totalRefCount (TF2 client.dll +0x2E968B;
    shadows +0x2ED2CC). Every node of the retail TF1 and TF2 maps checked is laid out
    this way. Without it, geometry vanishes in views that contain a whole inner node.
*/
static void EmitVisNode(Shared::visNode_t &node, std::size_t index) {
    const std::size_t firstRef = Titanfall::Bsp::objReferences.size();
    const std::size_t firstChild = Titanfall::Bsp::cellAABBNodes.size();
    const std::size_t total = GetTotalVisRefCount(node);
    if (node.children.size() > 255 || node.refs.size() > 255 ||
        firstRef + total > 65535 || firstChild + node.children.size() > 65535)
        Error("Visibility tree exceeds native count/index fields");
    Titanfall::Bsp::cellAABBNodes.resize(firstChild + node.children.size());

    Titanfall::CellAABBNode_t &bn = Titanfall::Bsp::cellAABBNodes.at(index);
    bn.maxs = node.minmax.maxs;
    bn.mins = node.minmax.mins;
    bn.childCount = node.children.size();
    bn.firstChild = node.children.empty() ? 0 : firstChild;
    bn.objRef = firstRef;
    bn.objRefCount = node.refs.size();
    bn.totalRefCount = total;
    Titanfall::EmitObjReferences(node);

    for (std::size_t i = 0; i < node.children.size(); i++) {
        EmitVisNode(node.children[i], firstChild + i);
    }
}


/*
    EmitVisTree
    Emits vistree
*/
void Titanfall::EmitVisTree() {
    const std::size_t index = Titanfall::Bsp::cellAABBNodes.size();
    Titanfall::Bsp::cellAABBNodes.emplace_back();
    EmitVisNode(Shared::visRoot, index);

    // A world with nothing drawn (only sky faces) leaves the accumulation
    // sentinels. Retail has those only on global roots (cell flag 0x2), so
    // an ordinary cell gets an empty box at the origin instead.
    Titanfall::CellAABBNode_t &root = Titanfall::Bsp::cellAABBNodes.at(index);
    if (root.mins.x() > root.maxs.x()) {
        root.mins = root.maxs = Vector3(0, 0, 0);
    }
}


/*
    EmitVertexUnlit
    Saves a vertex into Titanfall::Bsp::vertexUnlitVertices
*/
void Titanfall::EmitVertexUnlit(Shared::Vertex_t &vertex) {
    Titanfall::VertexUnlit_t &ul = Titanfall::Bsp::vertexUnlitVertices.emplace_back();
    ul.vertexIndex = Titanfall::EmitVertex(vertex.xyz);
    ul.normalIndex = Titanfall::EmitVertexNormal(vertex.normal);
    ul.textureUV   = vertex.textureUV;
    ul.colour      = vertex.colour;
}


/*
    EmitVertexLitFlat
    Saves a vertex into Titanfall::Bsp::vertexLitFlatVertices
*/
void Titanfall::EmitVertexLitFlat(Shared::Vertex_t &vertex) {
    Titanfall::VertexLitFlat_t &lf = Titanfall::Bsp::vertexLitFlatVertices.emplace_back();
    lf.vertexIndex  = Titanfall::EmitVertex(vertex.xyz);
    lf.normalIndex  = Titanfall::EmitVertexNormal(vertex.normal);
    lf.textureUV    = vertex.textureUV;
    lf.colour       = vertex.colour;
    lf.lightmapUV   = vertex.lightmapUV;
    lf.lightmapStep = vertex.lightmapStep;
}


/*
    EmitVertexLitBump
    Saves a vertex into Titanfall::Bsp::vertexLitBumpVertices
*/
void Titanfall::EmitVertexLitBump(Shared::Vertex_t &vertex, std::array<uint32_t, 2> tangent) {
    Titanfall::VertexLitBump_t &lv = Titanfall::Bsp::vertexLitBumpVertices.emplace_back();
    lv.vertexIndex  = Titanfall::EmitVertex(vertex.xyz);
    lv.normalIndex  = Titanfall::EmitVertexNormal(vertex.normal);
    lv.textureUV    = vertex.textureUV;
    lv.colour       = vertex.colour;
    lv.lightmapUV   = vertex.lightmapUV;
    lv.lightmapStep = vertex.lightmapStep;
    lv.tangentIndex[0] = tangent[0];
    lv.tangentIndex[1] = tangent[1];
}


/*
    EmitVertexUnlitTS
    Saves a vertex into Titanfall::Bsp::vertexUnlitTSVertices
*/
void Titanfall::EmitVertexUnlitTS(Shared::Vertex_t &vertex, std::array<uint32_t, 2> tangent) {
    Titanfall::VertexUnlitTS_t &ul = Titanfall::Bsp::vertexUnlitTSVertices.emplace_back();
    ul.vertexIndex = Titanfall::EmitVertex(vertex.xyz);
    ul.normalIndex = Titanfall::EmitVertexNormal(vertex.normal);
    ul.textureUV   = vertex.textureUV;
    ul.colour      = vertex.colour;
    ul.tangentIndex[0] = tangent[0];
    ul.tangentIndex[1] = tangent[1];
}


/*
    EmitVertexBlinnPhong
    Saves a vertex into Titanfall::Bsp::vertexBlinnPhongVertices
*/
void Titanfall::EmitVertexBlinnPhong(Shared::Vertex_t &vertex) {
    Titanfall::VertexBlinnPhong_t &bp = Titanfall::Bsp::vertexBlinnPhongVertices.emplace_back();
    bp.vertexIndex = Titanfall::EmitVertex(vertex.xyz);
    bp.normalIndex = Titanfall::EmitVertexNormal(vertex.normal);
    bp.textureUV   = vertex.textureUV;
    bp.colour      = vertex.colour;
    bp.lightmapUV  = vertex.lightmapUV;
    // TODO: tangentQuaternion
}


/*
    MeshTangents()
    Tangent references for normal-mapped vertices, as retail Coliseum/Glitch
    store them: the vertex-normal index of a unit tangent along +dP/du with the
    normal component removed, and bit 31 set when the bitangent runs against
    +dP/dv. The second tangent word is always zero. Apex keeps only the first
    word (checked on canyonlands and desertlands). Titanfall 1 (Angel City and
    the TFO lobby) instead stores two plain indices: the tangent, then the
    bitangent cross(normal, tangent) flipped to follow +dP/dv.
*/
std::vector<std::array<uint32_t, 2>> Titanfall::MeshTangents(const Shared::Mesh_t &mesh) {
    std::vector<Vector3>  du(mesh.vertices.size(), Vector3(0, 0, 0)), dv(mesh.vertices.size(), Vector3(0, 0, 0));
    for (std::size_t i = 0; i + 2 < mesh.triangles.size(); i += 3) {
        const uint16_t  t[3] = {mesh.triangles[i], mesh.triangles[i + 1], mesh.triangles[i + 2]};
        const Shared::Vertex_t &a = mesh.vertices.at(t[0]), &b = mesh.vertices.at(t[1]), &c = mesh.vertices.at(t[2]);
        const Vector3  e1 = b.xyz - a.xyz, e2 = c.xyz - a.xyz;
        const Vector2  d1 = b.textureUV - a.textureUV, d2 = c.textureUV - a.textureUV;
        const float  det = d1.x() * d2.y() - d1.y() * d2.x();
        if (std::fabs(det) < 1e-12f)
            continue;
        const Vector3  s = (e1 * d2.y() - e2 * d1.y()) / det;
        const Vector3  u = (e2 * d1.x() - e1 * d2.x()) / det;
        for (uint16_t k : t) {
            du[k] += s;
            dv[k] += u;
        }
    }

    std::vector<std::array<uint32_t, 2>>  words;
    for (std::size_t i = 0; i < mesh.vertices.size(); i++) {
        const Vector3  n = mesh.vertices[i].normal;
        Vector3  tangent = du[i] - n * static_cast<float>(vector3_dot(n, du[i]));
        if (vector3_length(tangent) < 1e-6) {  // no usable UV gradient
            const Vector3  axis = std::fabs(n.z()) < 0.9f ? Vector3(0, 0, 1) : Vector3(0, 1, 0);
            tangent = vector3_cross(axis, n);
        }
        tangent = vector3_normalised(tangent);
        const bool  mirrored = vector3_dot(vector3_cross(n, tangent), dv[i]) < 0;
        if (g_game->bspVersion == 29) {
            Vector3  bitangent = vector3_cross(n, tangent) * (mirrored ? -1.0f : 1.0f);
            words.push_back({Titanfall::EmitVertexNormal(tangent), Titanfall::EmitVertexNormal(bitangent)});
        } else {
            words.push_back({Titanfall::EmitVertexNormal(tangent) | (mirrored ? 0x80000000u : 0u), 0u});
        }
    }
    return words;
}


/*
    EmitMeshes()
    writes the mesh list to the bsp
*/
void Titanfall::EmitMeshes(const entity_t &e) {
    // ALSO: TextureData, TextureDataStringData, TextureDataStringTable, MaterialSort,
    // -- VertexReservedX, Vertices, VertexNormals & MeshBounds
    // NOTE: we don't actually build meshes from const entity_t &e
    // -- Shared::meshes has every mesh from brushes & patches built & merged before EmitMeshes get called

    const Shared::Placement_t placement = Shared::EntityPlacement(e);  // light entities where they stand

    // Emit Bsp::meshes
    for (const Shared::Mesh_t &mesh : Shared::meshes) {
        if (mesh.vertices.empty() || mesh.vertices.size() > 65536 || mesh.triangles.size() / 3 > 65535)
            Error("Mesh vertex or triangle count exceeds its 16-bit field");
        const int surfaceFlags = Titanfall::SurfaceFlags(*mesh.shaderInfo);
        Titanfall::Mesh_t &m = Titanfall::Bsp::meshes.emplace_back();
        Titanfall::Bsp::meshCompileFlags.push_back(mesh.shaderInfo->compileFlags);
        Titanfall::Bsp::meshShaders.push_back(mesh.shaderInfo);
        m.flags = surfaceFlags;
        if (g_game->bspVersion != 29) m.cubemap = int8_t(mesh.cubemap);  // see Titanfall2::EmitCubemaps
        // Engine surface/decal queries iterate through this index inclusively.
        m.vertexCount = mesh.vertices.size() - 1;
        m.triOffset = Titanfall::Bsp::meshIndices.size();
        m.triCount = mesh.triangles.size() / 3;

        int vertexOffset = 0;

        if (CHECK_FLAG(surfaceFlags, S_VERTEX_UNLIT_TS)) {
            m.vertexType = 3;
            vertexOffset = Titanfall::Bsp::vertexUnlitTSVertices.size();
        } else if (CHECK_FLAG(surfaceFlags,S_VERTEX_LIT_BUMP)) {
            m.vertexType = 2;
            vertexOffset = Titanfall::Bsp::vertexLitBumpVertices.size();
        } else if (CHECK_FLAG(surfaceFlags, S_VERTEX_UNLIT)) {
            m.vertexType = 1;
            vertexOffset = Titanfall::Bsp::vertexUnlitVertices.size();
        } else {
            m.vertexType = 0;
            vertexOffset = Titanfall::Bsp::vertexLitFlatVertices.size();
        }

        // Keep the pool selector separate from the serialized v29 enum:
        // surveyed TF1 meshes use 0=unlit, 1=lit-flat, 2=lit-bump. Pool flags
        // still select the same vertex streams; changing this byte must not
        // alter lightmap eligibility or tangent generation.
        const uint8_t vertexFormat = m.vertexType;
        if (g_game->bspVersion == 29 && m.vertexType < 2)
            m.vertexType ^= 1;

        // Emit texture related structs
        uint32_t  textureIndex = Titanfall::EmitTextureData(*mesh.shaderInfo);
        // Lit meshes sample the lightmap page their material sort points at.
        const bool  baked = Shared::lightmapsEnabled && (vertexFormat == 0 || vertexFormat == 2)
                         && mesh.lightmapPage >= 0;
        // TF1 keeps the cubemap on the material sort: the engine loads the sort's material as
        // maps/<map>/<texture>_<x>_<y>_<z>, from its cubemap's origin (TFO engine.dll 0x196b50),
        // so a texture seen by several cubemaps needs a sort for each.
        int cubemap = -1;
        if (g_game->bspVersion == 29 && Shared::lightmapsEnabled && Titanfall2::UsesCubemapTF1(*mesh.shaderInfo)) {
            cubemap = mesh.cubemap;
            if (cubemap < 0)  // curved, or no authored cubemap: EmitCubemapsTF1 places one
                cubemap = Shared::sideCubemap ? Shared::sideCubemap(*mesh.shaderInfo, placement.point(
                                                    (mesh.minmax.mins + mesh.minmax.maxs) * 0.5f), Vector3(0, 0, 0)) : 0;
        }
        m.materialOffset = Titanfall::EmitMaterialSort(textureIndex, vertexOffset, mesh.vertices.size(),
                                                       baked ? mesh.lightmapPage : -1, cubemap);
        int materialSortOffset = Titanfall::Bsp::materialSorts.at(m.materialOffset).vertexOffset;
        // Both surface queries and triangle indices add the material-sort base.
        m.vertexOffset = vertexOffset - materialSortOffset;
        MinMax  aabb;
        for (int k = 0; k < 4; ++k) m.styles[k] = 255;
        if (baked) {
            // The texels that bilinear sampling touches, as in retail (36,366 meshes on six maps).
            m.styles[0] = 0;
            for (int axis = 0; axis < 2; ++axis) {
                float lo = mesh.vertices.front().lightmapUV[axis], hi = lo;
                for (const Shared::Vertex_t &v : mesh.vertices) { lo = std::min(lo, v.lightmapUV[axis]); hi = std::max(hi, v.lightmapUV[axis]); }
                const int first = std::max(0, static_cast<int>(std::floor(lo - 0.5f)));
                m.luxelOrigin[axis] = static_cast<int16_t>(first);
                m.luxelExtents[axis] = static_cast<uint8_t>(std::clamp(static_cast<int>(std::ceil(hi - 0.5f)) - first, 0, 255));
            }
        } else {
            for (int axis = 0; axis < 2; ++axis) { m.luxelOrigin[axis] = -1; m.luxelExtents[axis] = 255; }
        }

        // Save vertices and vertexnormals
        const std::vector<std::array<uint32_t, 2>>  tangents = (vertexFormat == 2 || vertexFormat == 3)
                                              ? Titanfall::MeshTangents(mesh) : std::vector<std::array<uint32_t, 2>>();
        for (std::size_t i = 0; i < mesh.vertices.size(); i++) {
            Shared::Vertex_t  vertex = mesh.vertices.at(i);

            aabb.extend(vertex.xyz);

            if (CHECK_FLAG(surfaceFlags, S_VERTEX_UNLIT_TS)) {
                Titanfall::EmitVertexUnlitTS(vertex, tangents.at(i));
            } else if (CHECK_FLAG(surfaceFlags, S_VERTEX_LIT_BUMP)) {
                Titanfall::EmitVertexLitBump(vertex, tangents.at(i));
            } else if (CHECK_FLAG(surfaceFlags, S_VERTEX_UNLIT)) {
                Titanfall::EmitVertexUnlit(vertex);
            } else {
                Titanfall::EmitVertexLitFlat(vertex);
            }
        }

        // Save triangles
        for (uint16_t triangle : mesh.triangles) {
            // The pool offset can exceed 16 bits; indices are relative to the sort.
            const int index = triangle + vertexOffset - materialSortOffset;
            if (index < 0 || index > 65535)
                Error("Mesh index exceeds the 16-bit material-sort range");
            Titanfall::Bsp::meshIndices.emplace_back(index);
        }
        // The runtime reads triangles in pairs: like retail (Angel City, Homestead),
        // follow odd-sized meshes with a degenerate triangle so every mesh starts on
        // a six-index boundary. Unpadded, grenade decals read the next mesh's indices
        // and crashed at engine.dll+0xae8d3. triCount keeps the real count.
        if (m.triCount & 1) {
            const uint16_t last = Titanfall::Bsp::meshIndices.back();
            Titanfall::Bsp::meshIndices.insert(Titanfall::Bsp::meshIndices.end(), 3, last);
        }

        // Save MeshBounds
        Titanfall::MeshBounds_t &mb = Titanfall::Bsp::meshBounds.emplace_back();
        std::vector<Respawn::BoundsPoint> points;
        for (const Shared::Vertex_t &v : mesh.vertices) points.push_back({v.xyz[0], v.xyz[1], v.xyz[2]});
        const Respawn::MeshBox box = Respawn::meshBox(points);
        // Single precision may round down; the engine culls by these.
        const auto up = [](double value) { return static_cast<float>(value * (1 + 1e-6) + 1e-4); };
        mb.origin = Vector3(box.origin[0], box.origin[1], box.origin[2]);
        mb.extents = Vector3(up(box.extents[0]), up(box.extents[1]), up(box.extents[2]));
        mb.radius = up(box.radius);
        mb.tanYaw = static_cast<float>(box.tanYaw);
        Titanfall::Bsp::meshBoxes.push_back(aabb);

        if (baked) {
            Respawn::Bake::Chart &chart = Titanfall::Bsp::lightmapCharts.emplace_back();
            chart.page = mesh.lightmapPage;
            // Textured sky (e.g. Quake sky faces drawn as world geometry) glows
            // at a constant level instead of being lit, like a sky dome.
            if (CHECK_FLAG(mesh.shaderInfo->compileFlags, C_SKY))
                chart.constant = 1.0;
            // Bounce albedo: the texture's average colour, linearised and kept to a
            // plausible diffuse range (q3map2 averages 0-255 pixels, or a 0-1 colour).
            // A shader without an image averages the white placeholder's pixels; it
            // takes 0.1 instead, the mean colour of retail's world materials (0.076-0.131
            // on four TF2 maps, by faces). An explicit shader colour still counts.
            const Color4f &average = mesh.shaderInfo->averageColor;
            const float range = std::max({average[0], average[1], average[2]}) > 1.0f ? 255.0f : 1.0f;
            const bool placeholder = range > 1.0f && (!mesh.shaderInfo->shaderImage ||
                                     strEqual(mesh.shaderInfo->shaderImage->name.c_str(), DEFAULT_IMAGE));
            if (!placeholder && average[0] + average[1] + average[2] > 0.0f) {
                auto linear = [&](float c) { return std::clamp(std::pow(c / range, 2.2), 0.02, 0.9); };
                chart.albedo = {linear(average[0]), linear(average[1]), linear(average[2])};
            } else {
                chart.albedo = {0.1, 0.1, 0.1};
            }
            for (const Shared::Vertex_t &vertex : mesh.vertices) {
                const Vector3 point = placement.point(vertex.xyz), normal = placement.direction(vertex.normal);
                chart.positions.push_back({point.x(), point.y(), point.z()});
                chart.normals.push_back({normal.x(), normal.y(), normal.z()});
                chart.luxels.push_back({vertex.lightmapUV.x(), vertex.lightmapUV.y()});
            }
            chart.triangles.assign(mesh.triangles.begin(), mesh.triangles.end());
            Titanfall::Bsp::lightmapVertexRanges.push_back({vertexFormat == 2, static_cast<std::size_t>(vertexOffset),
                                                           mesh.vertices.size(), static_cast<std::uint32_t>(mesh.lightmapPage)});
        }
    }
}


/*
    EmitMaterialSort()
    Tries to create a material sort of the last texture
*/
uint16_t Titanfall::EmitMaterialSort(uint32_t index, int offset, int count, int lightmapHeader, int cubemap) {
    if (index > 32767)
        Error("Material-sort texture index exceeds its signed 16-bit field");
    /* Check if the material sort we need already exists */
    std::size_t pos = 0;
    for (Titanfall::MaterialSort_t &ms : Titanfall::Bsp::materialSorts) {
        if (ms.textureData == index && ms.lightmapHeader == lightmapHeader
         && (g_game->bspVersion != 29 || ms.cubemap == cubemap)
         && offset >= ms.vertexOffset && offset - ms.vertexOffset + count <= 65536) {
            if (g_game->bspVersion == 29)
                ms.vertexSpan = std::max(ms.vertexSpan, static_cast<uint16_t>(offset - ms.vertexOffset + count - 1));
            return pos;
        }

        pos++;
    }

    if (pos > 65535)
        Error("Material-sort index exceeds 16 bits");
    Titanfall::MaterialSort_t &ms = Titanfall::Bsp::materialSorts.emplace_back();
    ms.textureData = index;
    ms.lightmapHeader = lightmapHeader;
    // TF2 material sorts all store 0 and meshes carry the cubemap; TF1 sorts
    // without cubemap data store -1, as the TFO lobby does.
    ms.cubemap = g_game->bspVersion == 29 ? cubemap : 0;
    ms.vertexSpan = g_game->bspVersion == 29 ? count - 1 : 0;
    ms.vertexOffset = offset;

    return pos;
}

/*
    EmitLevelInfoWorldspawn()
*/
void Titanfall::EmitLevelInfoWorldspawn() {
    Titanfall::LevelInfo_t &li = Titanfall::Bsp::levelInfo.emplace_back();

    // Mest indicies
    li.firstDecalMeshIndex = 0;
    for (Shared::Mesh_t &mesh : Shared::meshes) {
        if (CHECK_FLAG(mesh.shaderInfo->compileFlags, C_DECAL)) { break; }
            li.firstDecalMeshIndex++;
    }

    // TODO: start from firstDecalMeshIndex
    li.firstTransMeshIndex = 0;
    for (Shared::Mesh_t &mesh : Shared::meshes) {
        if (CHECK_FLAG(mesh.shaderInfo->compileFlags, C_TRANSLUCENT)) { break; }
            li.firstTransMeshIndex++;
    }

    // TODO: start from firstTransMeshIndex
    li.firstSkyMeshIndex = 0;
    for (Shared::Mesh_t &mesh : Shared::meshes) {
        if (CHECK_FLAG(mesh.shaderInfo->compileFlags, C_SKY) && CHECK_FLAG(mesh.shaderInfo->surfaceFlags, S_SKY)) { break; }
            li.firstSkyMeshIndex++;
    }

    if( li.firstTransMeshIndex > li.firstSkyMeshIndex )
        li.firstTransMeshIndex = li.firstSkyMeshIndex;

    if( li.firstDecalMeshIndex > li.firstTransMeshIndex )
        li.firstDecalMeshIndex = li.firstTransMeshIndex;
}

/*
    EmitStaticProp()
    Emits a static prop
*/
void Titanfall::EmitStaticProp(entity_t &e, int kind) {
    const char *model = e.valueForKey("model");
    int16_t pathIdx = -1;
    MinMax minmax;
    if (std::strlen(model) >= 128)
        Error("Static prop model path exceeds the 127-byte sprp name limit");

    std::vector<const AssMeshWalker*> meshes = LoadModelWalker( model, 0 );
    // As for TF2: a model without an editor copy is bounded by "_cullradius", or by its .mdl.
    const float cullRadius = e.floatForKey("_cullradius");
    MinMax modelBox;
    if(meshes.empty() && cullRadius <= 0.0f && !Titanfall2::GameModelBounds(model, g_matrix4_identity, modelBox)) {
        Sys_Warning("Failed to load model: %s\n", model);
        return;
    }

    Sys_Printf("Emitting static prop: %s\n", model);

    for(std::size_t i = 0; i < Titanfall::Bsp::gameLumpPaths.size(); i++) {
        Titanfall::GameLumpPath_t &path = Titanfall::Bsp::gameLumpPaths.at(i);

        if(!string_compare_nocase(path.path, model)) {
            pathIdx = i;
            break;
        }
    }

    if(pathIdx == -1) {
        Titanfall::Bsp::gameLumpPathHeader.numPaths++;
        Titanfall::GameLumpPath_t &path = Titanfall::Bsp::gameLumpPaths.emplace_back();
        strncpy(path.path, model, 127);
        pathIdx = Titanfall::Bsp::gameLumpPaths.size() - 1;
    }

    Titanfall::Bsp::gameLumpPropHeader.numProps++;
    // First translucent prop, then first prop with any translucent material (props arrive in that order).
    Titanfall::Bsp::gameLumpPropHeader.unk0 += kind < 2;
    Titanfall::Bsp::gameLumpPropHeader.unk1 += kind < 1;
    Titanfall::GameLumpProp_t &prop = Titanfall::Bsp::gameLumpProps.emplace_back();
    Vector3 origin;
    Vector3 angles;
    if(!e.read_keyvalue(origin, "origin")) {
        origin.x() = 0.0f;
        origin.y() = 0.0f;
        origin.z() = 0.0f;
    }
    if(!e.read_keyvalue(angles, "angles")) {
        angles = Vector3(0);
        e.read_keyvalue(angles.y(), "angle");
    }

    prop.origin = origin;
    prop.angles = angles;
    float scale = 1.0f;
    e.read_keyvalue(scale, "modelscale");
    Vector3 vectorScale;
    if (e.read_keyvalue(vectorScale, "modelscale_vec")) {
        if (vectorScale.x() != vectorScale.y() || vectorScale.x() != vectorScale.z())
            Error("TF1 sprp v12 stores only a uniform model scale");
        scale = vectorScale.x();
    }
    if (!std::isfinite(scale) || scale == 0.0f)
        Error("Static prop model scale must be finite and nonzero");
    prop.scale = scale;
    prop.modelName = pathIdx;
    // Keys as for TF2 props. Retail TF1 uses solid 6 (its collision model) and 0, flags 4 and
    // 0x14 (no shadow), and one distance for both fades or -1.
    prop.solid = e.valueForKey("solid")[0] ? e.intForKey("solid") : 6;
    prop.flags = e.valueForKey("flags")[0] ? e.intForKey("flags") : 4;
    if (e.intForKey("disableshadows"))
        prop.flags |= 0x10;
    const int skin = e.intForKey("skin");
    if (skin < 0 || skin > 32767)
        Error("Static prop skin exceeds its signed 16-bit sprp field");
    prop.skin = skin;
    // Defaults every Angel City placement uses: fades -1, no CPU/GPU level
    // limits, white diffuse modulation, forced fade scale 1, cubemap 0.
    prop.fadeMinDist = -1.0f;
    prop.fadeMaxDist = -1.0f;
    prop.envCubemap = 0;
    prop.forcedFadeScale = 1.0f;
    prop.diffuseModulation = -1;
    prop.lightingOrigin = origin;
    e.read_keyvalue(prop.fadeMinDist, "fademindist");
    e.read_keyvalue(prop.fadeMaxDist, "fademaxdist");
    e.read_keyvalue(prop.forcedFadeScale, "fadescale");
    if (!std::isfinite(prop.fadeMinDist) || !std::isfinite(prop.fadeMaxDist) || !std::isfinite(prop.forcedFadeScale))
        Error("Static prop fade distances must be finite");
    // When the second is set, the first replaces the prop's solid contents (see build_tf1_ain.py).
    prop.collisionFlagsAdd = e.intForKey("_remap_prop_collision_add");
    prop.collisionFlagsRemove = e.intForKey("_remap_prop_collision_remove");
    if (e.valueForKey("lightingorigin")[0]) prop.flags |= 2;
    if (prop.flags & 2) {
        Shared::PropLightingOrigin(e, prop.lightingOrigin);
        for (int axis = 0; axis < 3; ++axis)
            if (!std::isfinite(prop.lightingOrigin[axis])) Error("Nonfinite enabled prop lighting origin");
    }

    // Visibility must enclose the rotated placement, not its untransformed mesh.
    Matrix4 transform(g_matrix4_identity);
    matrix4_transform_by_euler_xyz_degrees(transform, origin, angles_pyr2rpy(angles), Vector3(scale));
    if (meshes.empty() && cullRadius <= 0.0f) Titanfall2::GameModelBounds(model, transform, minmax);
    if (meshes.empty() && cullRadius > 0.0f) {
        minmax.extend(origin - Vector3(cullRadius, cullRadius, cullRadius));
        minmax.extend(origin + Vector3(cullRadius, cullRadius, cullRadius));
    }
    for ( const auto mesh : meshes )
    {
        mesh->forEachFace( [&minmax, &transform]( const Vector3 ( &xyz )[3], const Vector2 ( &st )[3] ){
            minmax.extend(matrix4_transformed_point(transform, xyz[0]));
            minmax.extend(matrix4_transformed_point(transform, xyz[1]));
            minmax.extend(matrix4_transformed_point(transform, xyz[2]));
        } );
    }

    Titanfall2::EmitPropLighting(model, transform, minmax, prop.flags & 2 ? &prop.lightingOrigin : nullptr, !(prop.flags & 0x10));

    Shared::visRef_t &ref = Shared::visRefs.emplace_back();

    ref.minmax = minmax;
    // Static props follow the world meshes in the cell object namespace, from
    // firstSkyMeshIndex rounded up to 64 (all 17 retail TF1 maps; TF2 does the
    // same). Starting at meshCount, as before, the engine never drew them.
    const uint32_t propBase = (Titanfall::Bsp::levelInfo.at(0).firstSkyMeshIndex + 63u) & ~63u;
    const std::size_t object = propBase + Titanfall::Bsp::gameLumpProps.size() - 1;
    if (object > 65535) Error("TF1 static prop object reference exceeds 16 bits");
    ref.index = object;
}

/*
    EmitLevelInfo()
*/
void Titanfall::EmitLevelInfo() {
    Titanfall::LevelInfo_t &li = Titanfall::Bsp::levelInfo.back();

    li.propCount = Titanfall::Bsp::gameLumpPropHeader.numProps;
    // Placeholder sun vector; EmitLighting replaces it with the last sun's normal.
    li.unk2 = { 0.1, 0.8, -0.6 };
}
