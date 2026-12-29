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
#include "titanfall2.h"
#include "../respawn/lightbake.h"
#include <array>
#include <cmath>
#include <cstring>
#include <map>
#include <memory>

/*
    SetUpGameLump()
*/
void Titanfall2::SetUpGameLump() {
    Titanfall2::Bsp::gameLumpHeader.version = 1;
    memcpy( &Titanfall2::Bsp::gameLumpHeader.ident, "prps", 4 );
    Titanfall2::Bsp::gameLumpHeader.gameConst = 851968;
}

namespace {
// The collision model (PHY) that MDL v53 embeds, found by its header: size 16, id 0, a solid
// count and the MDL's own checksum; or, with `separate`, a .phy file (Titanfall 1). Returns the convex pieces in model space, as
// tools/respawn/tf1_models.py phy_pieces reads them: leaf ledges of each solid's ledge tree,
// IVP metres converted to units with (x, z, -y). Empty when the model has no collision model.
struct PhyPiece {
    std::vector<Vector3> points;
    std::vector<std::array<int, 3>> triangles;
};

std::vector<PhyPiece> ReadPhyPieces(const MemBuffer &file, bool separate) {
    std::vector<PhyPiece> pieces;
    const unsigned char *data = static_cast<const unsigned char *>(static_cast<void *>(file.data()));
    const std::size_t size = file.size();
    auto i32 = [&](std::size_t at, int32_t &out) {
        if (at + 4 > size) return false;
        std::memcpy(&out, data + at, 4);
        return true;
    };
    int32_t checksum = 0;
    std::size_t header = 0;
    if (separate) {
        int32_t length = 0;
        if (!i32(0, length) || length != 16 || size < 16) return pieces;
    }
    else if (size < 16 || std::memcmp(data, "IDST", 4) != 0 || !i32(8, checksum)) return pieces;
    for (std::size_t at = 16; !separate && at + 16 <= size; at += 4) {
        int32_t a, b, solids, sum;
        i32(at, a); i32(at + 4, b); i32(at + 8, solids); i32(at + 12, sum);
        if (a == 16 && b == 0 && solids > 0 && solids < 1024 && sum == checksum) { header = at; break; }
    }
    if (!header && !separate) return pieces;
    int32_t solids = 0;
    i32(header + 8, solids);
    constexpr double ivpToUnits = 1.0 / 0.0254;
    std::size_t p = header + 16;
    for (int32_t solid = 0; solid < solids; ++solid) {
        int32_t solidSize = 0;
        if (!i32(p, solidSize) || solidSize <= 0) break;
        const std::size_t start = p + 4;
        p = start + std::size_t(solidSize);
        if (p > size) break;
        const std::size_t surface = std::memcmp(data + start, "VPHY", 4) == 0 ? start + 28 : start;
        int32_t root = 0, packed = 0;
        if (!i32(surface + 32, root) || !i32(surface + 28, packed)) break;
        const std::size_t end = std::min<std::size_t>(surface + (uint32_t(packed) >> 8), p);
        for (std::size_t node = surface + std::size_t(root); node + 28 <= end; node += 28) {
            int32_t right = 0, ledgeOffset = 0;
            i32(node, right); i32(node + 4, ledgeOffset);
            if (right) continue;  // internal node: its ledge is the hull of its whole subtree
            const std::size_t ledge = node + std::size_t(int64_t(ledgeOffset));
            int32_t pointsOffset = 0;
            if (!i32(ledge, pointsOffset) || ledge + 14 > size) continue;
            int16_t triCount = 0;
            std::memcpy(&triCount, data + ledge + 12, 2);
            if (triCount <= 0 || ledge + 20 + 16 * std::size_t(triCount) > size) continue;
            PhyPiece piece;
            std::map<int, int> index;
            bool ok = true;
            for (int t = 0; t < triCount && ok; ++t) {
                std::array<int, 3> tri{};
                for (int k = 0; k < 3; ++k) {
                    int32_t edge = 0;
                    i32(ledge + 20 + 16 * std::size_t(t) + 4 * std::size_t(k), edge);
                    const int point = int(uint32_t(edge) & 0xFFFF);
                    auto found = index.find(point);
                    if (found == index.end()) {
                        const std::size_t at = ledge + std::size_t(int64_t(pointsOffset)) + 16 * std::size_t(point);
                        if (at + 12 > size) { ok = false; break; }
                        float xyz[3];
                        std::memcpy(xyz, data + at, 12);
                        found = index.emplace(point, int(piece.points.size())).first;
                        piece.points.emplace_back(float(xyz[0] * ivpToUnits), float(xyz[2] * ivpToUnits), float(-xyz[1] * ivpToUnits));
                    }
                    tri[k] = found->second;
                }
                piece.triangles.push_back(tri);
            }
            if (ok && piece.triangles.size() >= 4) pieces.push_back(std::move(piece));
        }
    }
    return pieces;
}

// studiohdr_t's illumination position, where Source samples a model's light. MDL v53 has one
// more word before it than earlier versions.
bool ReadIlluminationPosition(const MemBuffer &file, Vector3 &out) {
    const unsigned char *data = static_cast<const unsigned char *>(static_cast<void *>(file.data()));
    int32_t version = 0;
    if (file.size() < 256 || std::memcmp(data, "IDST", 4) != 0) return false;
    std::memcpy(&version, data + 4, 4);
    if (version < 44 || version > 53) return false;
    float xyz[3];
    std::memcpy(xyz, data + (version == 53 ? 96 : 92), 12);
    if (!std::isfinite(xyz[0]) || !std::isfinite(xyz[1]) || !std::isfinite(xyz[2])) return false;
    out = Vector3(xyz[0], xyz[1], xyz[2]);
    return true;
}

/*
    ReadModelBounds()
    hull_min and hull_max, two vectors after the illumination position. Put through the placement
    they contain retail's own bounds for every prop on wargames, angel_city, corporate and colony
    (TF1) and stacks, township and colony02 (TF2).
*/
bool ReadModelBounds(const MemBuffer &file, MinMax &out) {
    Vector3 unused;
    if (!ReadIlluminationPosition(file, unused)) return false;
    const unsigned char *data = static_cast<const unsigned char *>(static_cast<void *>(file.data()));
    int32_t version;
    float v[6];
    std::memcpy(&version, data + 4, 4);
    std::memcpy(v, data + (version == 53 ? 108 : 104), 24);
    for (int i = 0; i < 6; ++i) if (!std::isfinite(v[i])) return false;
    if (v[0] > v[3] || v[1] > v[4] || v[2] > v[5] || (v[0] == v[3] && v[1] == v[4] && v[2] == v[5])) return false;
    out = MinMax(Vector3(v[0], v[1], v[2]), Vector3(v[3], v[4], v[5]));
    return true;
}

struct PropModel {
    bool hasIllumination = false;
    bool hasBounds = false;
    MinMax bounds;
    Vector3 illumination{0, 0, 0};
    std::vector<PhyPiece> pieces;
    std::shared_ptr<const Respawn::Bake::TriangleMesh> drawn;  // Titanfall 1 only
};

/*
    DrawnModel()
    The model's triangles as light blockers: solid materials, and cut-out ones where their
    texture is solid. Glass and effects block nothing, nor does a material without an image:
    nothing says that it is solid (Angel City's haze shells would shade the whole city).
*/
std::shared_ptr<const Respawn::Bake::TriangleMesh> DrawnModel(const char *model) {
    auto mesh = std::make_shared<Respawn::Bake::TriangleMesh>();
    std::map<const shaderInfo_t *, int> cutouts;
    for (const AssMeshWalker *part : LoadModelWalker(model, 0)) {
        const shaderInfo_t *shader = ShaderInfoForShader(part->getShaderName());
        if (shader->compileFlags & (C_TRANSLUCENT | C_NODRAW)) continue;
        int cutout = -1;
        const image_t *image = shader->shaderImage;
        if (!image || !image->pixels || strEqual(image->name.c_str(), DEFAULT_IMAGE)) continue;
        if ((shader->compileFlags & C_ALPHASHADOW) && image->width > 0 && image->height > 0) {
            const auto [entry, isNew] = cutouts.try_emplace(shader, -1);
            if (isNew) {
                entry->second = mesh->addCutout(Titanfall2::ImageCutout(*image));
            }
            cutout = entry->second;
        }
        part->forEachFace([&](const Vector3 (&xyz)[3], const Vector2 (&st)[3]) {
            Respawn::Bake::V3 p[3];
            double uv[3][2];
            for (int i = 0; i < 3; ++i) {
                p[i] = {xyz[i].x(), xyz[i].y(), xyz[i].z()};
                uv[i][0] = st[i].x();
                uv[i][1] = st[i].y();
            }
            mesh->add(p, uv, cutout);
        });
    }
    mesh->finish();
    return mesh->size() ? mesh : nullptr;
}

const PropModel &LoadPropModel(const char *model) {
    static std::map<std::string, PropModel> cache;
    const auto [entry, isNew] = cache.try_emplace(model);
    PropModel &out = entry->second;
    if (!isNew) return out;
    if (MemBuffer file = vfsLoadFile(model)) {
        out.hasIllumination = ReadIlluminationPosition(file, out.illumination);
        out.hasBounds = ReadModelBounds(file, out.bounds);
        out.pieces = ReadPhyPieces(file, false);
    }
    std::string phy = model;
    if (out.pieces.empty() && phy.size() > 4 && striEqual(phy.c_str() + phy.size() - 4, ".mdl")) {
        phy.replace(phy.size() - 4, 4, ".phy");
        if (MemBuffer file = vfsLoadFile(phy.c_str())) out.pieces = ReadPhyPieces(file, true);
    }
    if (g_game->bspVersion == 29) out.drawn = DrawnModel(model);
    return out;
}
}

// Where an alpha-tested texture is solid.
Respawn::Bake::Cutout Titanfall2::ImageCutout(const image_t &image) {
    Respawn::Bake::Cutout holes;
    holes.width = image.width;
    holes.height = image.height;
    holes.solid.resize(std::size_t(image.width) * image.height);
    for (std::size_t i = 0; i < holes.solid.size(); ++i) holes.solid[i] = image.pixels[i * 4 + 3] >= 128;
    return holes;
}

/*
    GameModelBounds()
    Extends `bounds` by a game model's own box in place, for a model without an editor copy.
*/
bool Titanfall2::GameModelBounds(const char *model, const Matrix4 &transform, MinMax &bounds) {
    const PropModel &loaded = LoadPropModel(model);
    if (!loaded.hasBounds) return false;
    for (int corner = 0; corner < 8; ++corner)
        bounds.extend(matrix4_transformed_point(transform, Vector3(
            (corner & 1 ? loaded.bounds.maxs : loaded.bounds.mins).x(),
            (corner & 2 ? loaded.bounds.maxs : loaded.bounds.mins).y(),
            (corner & 4 ? loaded.bounds.maxs : loaded.bounds.mins).z())));
    return true;
}

/*
    EmitPropLighting()
    Retail bakes a prop's probe at its lighting origin when flag 2 gives one (every such prop on
    29 Titanfall 1 maps), else at the model's illumination position put through the placement
    (props whose probe is not shared with others: angel_city, corporate, colony and wargames in
    TF1, stacks, township and colony02 in TF2). studiomdl's default for that is the model's middle.

    In Titanfall 2 the prop's collision model shadows baked sun and bounce (TF2-13), as Source's
    VRAD does by default, unless the prop is flagged 0x10 (no shadow) or the entity sets
    "disableshadows". Retail's sun masks agree with collision models and not with render meshes:
    Colony's atmosphere shell has no collision model and blocks no sun in retail, a fir's
    collision is its trunk, and a crate's is its box.

    Titanfall 1 uses the drawn model instead (VRAD's -StaticPropPolys and -TextureShadows). On
    Angel City, Fracture and Airbase 98-100% of the texels whose sun ray meets a solid part of
    one are dark in retail, leaves and models without collision included; translucent shells and
    props flagged 0x10 let the sun through. A model that is not in the assets keeps its hulls.
*/
void Titanfall2::EmitPropLighting(const char *model, const Matrix4 &transform, const MinMax &bounds,
                                  const Vector3 *lightingOrigin, bool shadows) {
    const PropModel &loaded = LoadPropModel(model);
    Titanfall2::Bsp::propLightingPoints.push_back(
        lightingOrigin ? *lightingOrigin
        : loaded.hasIllumination ? matrix4_transformed_point(transform, loaded.illumination)
        : (bounds.mins + bounds.maxs) * 0.5f);
    const std::size_t firstHull = Titanfall2::PropOccluderHullCount();
    Titanfall2::Bsp::propModels.push_back(shadows && loaded.drawn ? Titanfall2::AddPropOccluderModel(loaded.drawn, transform) : -1);
    for (const PhyPiece &piece : loaded.pieces) {
        if (!shadows) break;
        std::vector<Vector3> world;
        world.reserve(piece.points.size());
        for (const Vector3 &point : piece.points) world.push_back(matrix4_transformed_point(transform, point));
        Titanfall2::AddPropOccluderHull(world, piece.triangles, loaded.drawn != nullptr);
    }
    Titanfall2::Bsp::propHulls.push_back({firstHull, Titanfall2::PropOccluderHullCount() - firstHull});
}

/*
    EmitStaticProp()
    Emits a static prop
*/
void Titanfall2::EmitStaticProp(entity_t &e, int kind) {
    const char *model = e.valueForKey("model");
    int pathIdx = -1;
    MinMax minmax;
    if (std::strlen(model) >= 128)
        Error("Static prop model path exceeds the 127-byte sprp name limit");

    std::vector<const AssMeshWalker*> meshes = LoadModelWalker( model, 0 );
    // Game-only models need no editor copy: "_cullradius" around the origin bounds them, or
    // the box in the game's .mdl when that is in the assets.
    const float cullRadius = e.floatForKey("_cullradius");
    MinMax modelBox;
    if(meshes.empty() && cullRadius <= 0.0f && !GameModelBounds(model, g_matrix4_identity, modelBox)) {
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
        if (Titanfall::Bsp::gameLumpPaths.size() > 65535)
            Error("Static prop model index exceeds the unsigned 16-bit sprp field");
        Titanfall2::Bsp::gameLumpPathHeader.numPaths++;
        Titanfall::GameLumpPath_t &path = Titanfall::Bsp::gameLumpPaths.emplace_back();
        strncpy(path.path, model, 127);
        pathIdx = Titanfall::Bsp::gameLumpPaths.size() - 1;
    }

    Titanfall2::Bsp::gameLumpPropHeader.numProps++;
    // First translucent prop, then first prop with any translucent material (props arrive in that order).
    Titanfall2::Bsp::gameLumpPropHeader.unk0 += kind < 2;
    Titanfall2::Bsp::gameLumpPropHeader.unk1 += kind < 1;
    Titanfall2::GameLumpProp_t &prop = Titanfall2::Bsp::gameLumpProps.emplace_back();
    Vector3 origin;
    Vector3 angles(0);
    if(!e.read_keyvalue(origin, "origin")) {
        origin.x() = 0.0f;
        origin.y() = 0.0f;
        origin.z() = 0.0f;
    }
    if(!e.read_keyvalue(angles, "angles") && !e.read_keyvalue(angles.y(), "angle")) {
        angles.x() = 0.0f;
        angles.y() = 0.0f;
        angles.z() = 0.0f;
    }

    prop.origin = origin;
    prop.angles = angles;
    for (int axis = 0; axis < 3; ++axis)
        if (!std::isfinite(origin[axis]) || !std::isfinite(angles[axis]))
            Error("Static prop origin and angles must be finite");
    float scale = 1.0f;
    e.read_keyvalue(scale, "modelscale");
    Vector3 vectorScale;
    if (e.read_keyvalue(vectorScale, "modelscale_vec")) {
        if (vectorScale.x() != vectorScale.y() || vectorScale.x() != vectorScale.z())
            Error("TF2 sprp v13 stores only a uniform model scale");
        scale = vectorScale.x();
    }
    if (!std::isfinite(scale) || scale == 0.0f)
        Error("Static prop model scale must be finite and nonzero");
    prop.scale = scale;
    prop.modelName = pathIdx;
    prop.solid = 6;
    // Retail's most common value for props with collision. 0x54, the default until 25 December
    // 2026, is for skybox vistas: its 0x10 kept every prop from casting a sun shadow.
    prop.flags = 4;
    if (e.valueForKey("solid")[0])
        prop.solid = e.intForKey("solid");
    if (e.valueForKey("flags")[0])
        prop.flags = e.intForKey("flags");
    // Source's STATIC_PROP_NO_SHADOW, which keeps a prop out of the cascaded shadow tree.
    if (e.intForKey("disableshadows"))
        prop.flags |= 0x10;
    const int skin = e.intForKey("skin");
    if (skin < 0 || skin > 65535)
        Error("Static prop skin exceeds its unsigned 16-bit sprp field");
    prop.skin = skin;
    prop.envCubemap = 0xffff;
    prop.fade_scale = -1.0f;
    prop.cpu_level[0] = -1.0f;
    prop.cpu_level[1] = -1.0f;
    prop.gpu_level[0] = -1.0f;
    prop.gpu_level[1] = -1.0f;
    prop.unk.x() = 1.0f;
    prop.unk.y() = 0.0f;
    prop.unk.z() = 0.0f;
    std::fill(std::begin(prop.diffuse_modulation), std::end(prop.diffuse_modulation), 255);
    if (e.valueForKey("_remap_prop_fade_scale")[0]) {
        prop.fade_scale = e.floatForKey("_remap_prop_fade_scale");
        if (!std::isfinite(prop.fade_scale)) Error("Nonfinite recovered prop fade scale");
    }
    auto unsignedField = [&](const char *name, uint16_t &field) {
        if (!e.valueForKey(name)[0]) return;
        const int value = e.intForKey(name);
        if (value < 0 || value > 65535) Error("Recovered prop field exceeds 16 bits: %s", name);
        field = value;
    };
    unsignedField("_remap_prop_cubemap", prop.envCubemap);
    int channels[4];
    if (e.valueForKey("_remap_prop_rgba")[0]) {
        if (sscanf(e.valueForKey("_remap_prop_rgba"), "%d %d %d %d", &channels[0], &channels[1], &channels[2], &channels[3]) != 4)
            Error("Malformed recovered prop RGBA");
        for (int i = 0; i < 4; ++i) {
            if (channels[i] < 0 || channels[i] > 255) Error("Recovered prop RGBA exceeds byte range");
            prop.diffuse_modulation[i] = channels[i];
        }
    }
    if (e.valueForKey("_remap_prop_levels")[0]) {
        if (sscanf(e.valueForKey("_remap_prop_levels"), "%d %d %d %d", &channels[0], &channels[1], &channels[2], &channels[3]) != 4)
            Error("Malformed recovered prop CPU/GPU levels");
        for (int i = 0; i < 4; ++i) if (channels[i] < -128 || channels[i] > 127) Error("Recovered prop level exceeds signed byte range");
        prop.cpu_level[0] = channels[0]; prop.cpu_level[1] = channels[1];
        prop.gpu_level[0] = channels[2]; prop.gpu_level[1] = channels[3];
    }
    unsignedField("_remap_prop_collision_add", prop.collision_flags[0]);
    unsignedField("_remap_prop_collision_remove", prop.collision_flags[1]);
    if (e.valueForKey("lightingorigin")[0]) prop.flags |= 2;
    if (prop.flags & 2) {
        Shared::PropLightingOrigin(e, prop.unk);
        for (int axis = 0; axis < 3; ++axis) if (!std::isfinite(prop.unk[axis])) Error("Nonfinite enabled prop lighting origin");
    }

    if (meshes.empty() && cullRadius > 0.0f) {
        minmax.extend(origin - Vector3(cullRadius, cullRadius, cullRadius));
        minmax.extend(origin + Vector3(cullRadius, cullRadius, cullRadius));
    }
    // Use the same pitch/yaw/roll conversion as the existing model compiler.
    // Visibility must enclose the rotated, scaled placement, not its untransformed mesh.
    Matrix4 transform(g_matrix4_identity);
    matrix4_transform_by_euler_xyz_degrees(transform, origin, angles_pyr2rpy(angles), Vector3(scale));
    if (meshes.empty() && cullRadius <= 0.0f) GameModelBounds(model, transform, minmax);
    for ( const auto mesh : meshes )
    {
        mesh->forEachFace( [&minmax, &transform]( const Vector3 ( &xyz )[3], const Vector2 ( &st )[3] ){
            minmax.extend(matrix4_transformed_point(transform, xyz[0]));
            minmax.extend(matrix4_transformed_point(transform, xyz[1]));
            minmax.extend(matrix4_transformed_point(transform, xyz[2]));
		} );
    }

    Titanfall2::EmitPropLighting(model, transform, minmax, prop.flags & 2 ? &prop.unk : nullptr, !(prop.flags & 0x10));

    Shared::visRef_t &ref = Shared::visRefs.emplace_back();

    if (e.valueForKey("_remap_sky_room")[0] && !entities[0].valueForKey("_viewportals")[0]) {
        ref.cellKey = e.intForKey("_remap_sky_room");
        ref.sharedWithWorld = e.boolForKey("_remap_sky_shared");
    }
    ref.minmax = minmax;
    // TF2's object namespace reserves whole 64-entry blocks for non-sky world
    // meshes. Sky/submodel meshes do not occupy object-reference slots. Using
    // meshCount here made mp_box resolve props as invalid render instances.
    const uint32_t propBase = (Titanfall::Bsp::levelInfo.at(0).firstSkyMeshIndex + 63u) & ~63u;
    const std::size_t object = propBase + Titanfall2::Bsp::gameLumpProps.size() - 1;
    if (object > 65535) Error("TF2 static prop object reference exceeds 16 bits");
    ref.index = object;
}

/*
    EmitLevelInfo()
*/
void Titanfall2::EmitLevelInfo() {
    Titanfall::LevelInfo_t &li = Titanfall::Bsp::levelInfo.back();

    li.propCount = Titanfall2::Bsp::gameLumpPropHeader.numProps;
    // Placeholder sun vector; EmitLighting replaces it with the last sun's normal.
    li.unk2 = { 0.1, 0.8, -0.6 };
}
