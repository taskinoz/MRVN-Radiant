/* -------------------------------------------------------------------------------

   Copyright (C) 2022-2025 MRVN-Radiant and contributors.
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

/*
    Apex Legends Entity Lumps

    This file handles entity-related BSP lumps:
    - Entities lump (0x00): Entity definitions
    - GameLump: Static props and paths
*/

#include "../remap.h"
#include "../bspfile_abstract.h"
#include "../model.h"
#include "../respawn/entity_partitions.h"
#include "../respawn/static_prop_order.h"
#include <cstring>
#include <cmath>
#include <algorithm>

/*
    EntityPartition()
    Where an entity is written: the BSP entity lump (0x00) or one of the
    _env, _fx, _script, _snd, _spawn .ent files.

    Classes seen in retail S0-S3 maps use their retail partition (every class
    sits in exactly one). Other classes fall back to prefix rules.
*/
Respawn::EntPartition ApexLegends::EntityPartition(const entity_t &e) {
    const char *cls = e.valueForKey("classname");
    if (const auto *retail = Respawn::FindRetailEntityClass(Respawn::kApexLegendsEntityClasses, cls)) {
        return retail->partition;
    }
    using P = Respawn::EntPartition;
    // Season 30 only: its client reads them from its own BSP's lump, as retail maps have them.
    if (striEqual(cls, "env_exposure") || striEqual(cls, "exposure_volume")) {
        return P::Bsp;
    }
    if (striEqualPrefix(cls, "light") || striEqualPrefix(cls, "color") || striEqualPrefix(cls, "fog")
     || striEqualPrefix(cls, "env") || striEqualPrefix(cls, "sky")) {
        return P::Env;
    }
    if (striEqualPrefix(cls, "info_particle")) {
        return P::Fx;
    }
    if (striEqualPrefix(cls, "info_target") || striEqualPrefix(cls, "prop_dynamic")
     || striEqualPrefix(cls, "trigger_") || striEqualPrefix(cls, "zipline")
     || striEqualPrefix(cls, "script_") || striEqualPrefix(cls, "func_brush")) {
        return P::Script;
    }
    if (striEqualPrefix(cls, "ambient_generic") || striEqualPrefix(cls, "soundscape_")) {
        return P::Snd;
    }
    if (striEqualPrefix(cls, "info_")) {
        return P::Spawn;
    }
    return P::Bsp;
}

bool ApexLegends::EntityGoesToBSPLump(const entity_t &e) {
    return EntityPartition(e) == Respawn::EntPartition::Bsp;
}

/*
    EntityNeedsInlineCollision()
    Retail keeps collision for triggers and volumes in the entity itself as
    base64 *coll key-value pairs; func_brush and other solid brush entities
    use the BSP model instead.
*/
bool ApexLegends::EntityNeedsInlineCollision(const entity_t &e) {
    const char *cls = e.valueForKey("classname");
    if (const auto *retail = Respawn::FindRetailEntityClass(Respawn::kApexLegendsEntityClasses, cls)) {
        return retail->inlineCollision;
    }
    if (striEqual(cls, "exposure_volume")) {
        return false;  // retail Season 30 ones have a model only
    }
    const std::size_t n = std::strlen(cls);
    return striEqualPrefix(cls, "trigger_") || (n > 7 && striEqual(cls + n - 7, "_volume"));
}

/*
    GameModelName()
    The editor's model browser gives the name of the editor copy, "models/mdl/lamps/desk.obj".
    The game knows the model as "mdl/lamps/desk.rmdl".
*/
static std::string GameModelName(const char *model) {
    std::string name(model);
    if (striEqualPrefix(name.c_str(), "models/"))
        name.erase(0, 7);
    if (striEqualPrefix(name.c_str(), "mdl/") && name.size() > 8 && striEqual(name.c_str() + name.size() - 4, ".obj"))
        name.replace(name.size() - 4, 4, ".rmdl");
    return name;
}

/*
    EmitEntity()
    Saves an entity into its partition (see EntityPartition()).
*/
void ApexLegends::EmitEntity(const entity_t &e) {
    StringOutputStream data;
    data << "{\n";
    for (const epair_t& pair : e.epairs) {
        const bool copy = striEqual(pair.key.c_str(), "model") && striEqualPrefix(pair.value.c_str(), "models/mdl/");
        const std::string value = copy ? GameModelName(pair.value.c_str()) : std::string(pair.value.c_str());
        data << "\"" << pair.key.c_str() << "\" \"" << value.c_str() << "\"\n";
    }
    data << "}\n";

    std::vector<char> str = { data.begin(), data.end() };
    auto append = [&](std::vector<char> &out) { out.insert(out.end(), str.begin(), str.end()); };
    switch (EntityPartition(e)) {
        case Respawn::EntPartition::Env:    append(Titanfall::Ent::env); break;
        case Respawn::EntPartition::Fx:     append(Titanfall::Ent::fx); break;
        case Respawn::EntPartition::Script: append(Titanfall::Ent::script); break;
        case Respawn::EntPartition::Snd:    append(Titanfall::Ent::snd); break;
        case Respawn::EntPartition::Spawn:  append(Titanfall::Ent::spawn); break;
        case Respawn::EntPartition::Bsp:    append(Titanfall::Bsp::entities); break;
    }
}

/*
    EmitStaticProp()
    Emits a static prop into the GameLump

    Static props are compiled into the GameLump section of the BSP.
    Each prop references a model path and has position/rotation data.
*/
/*
    LoadEditorModel()
    Game models (mdl/....rmdl) cannot be read directly. Try the name as given,
    then an editor copy under models/ and with an .obj extension, e.g.
    "mdl/containers/barrel.rmdl" -> "models/mdl/containers/barrel.obj".
    The game lump still records the name from the entity.
*/
std::vector<const AssMeshWalker*> ApexLegends::LoadEditorModel(const char *model) {
    const std::string name(model);
    std::vector<std::string> candidates{name, "models/" + name};
    const std::size_t dot = name.find_last_of('.');
    const std::size_t slash = name.find_last_of("/\\");
    if (dot != std::string::npos && (slash == std::string::npos || dot > slash)) {
        const std::string obj = name.substr(0, dot) + ".obj";
        candidates.push_back(obj);
        candidates.push_back("models/" + obj);
    }
    for (const std::string &candidate : candidates) {
        // Skip missing candidates quietly; the importer reports each failed open.
        if (vfsGetFileCount(candidate.c_str()) == 0) {
            continue;
        }
        std::vector<const AssMeshWalker*> meshes = LoadModelWalker(candidate.c_str(), 0);
        if (!meshes.empty()) {
            if (candidate != name)
                Sys_FPrintf(SYS_VRB, "  Using editor copy %s for %s\n", candidate.c_str(), model);
            return meshes;
        }
    }
    return {};
}

void ApexLegends::EmitStaticProp(entity_t &e, int kind) {
    const char *model = e.valueForKey("model");
    int16_t pathIdx = -1;
    MinMax minmax;

    std::vector<const AssMeshWalker*> meshes = LoadEditorModel( model );
    if(meshes.empty()) {
        Sys_Warning("Failed to load model: %s (no editor copy found)\n", model);
        return;
    }

    const std::string gameName = GameModelName(model);  // Apex game lump paths start at "mdl/"
    const char *lumpPath = gameName.c_str();

    Sys_FPrintf(SYS_VRB, "  Emitting static prop: %s\n", lumpPath);

    // Find existing path or add new one
    for(std::size_t i = 0; i < ApexLegends::Bsp::gameLumpPaths.size(); i++) {
        Titanfall::GameLumpPath_t &path = ApexLegends::Bsp::gameLumpPaths.at(i);

        if(!string_compare_nocase(path.path, lumpPath)) {
            pathIdx = i;
            break;
        }
    }

    if(pathIdx == -1) {
        ApexLegends::Bsp::gameLumpPathHeader.numPaths++;
        Titanfall::GameLumpPath_t &path = ApexLegends::Bsp::gameLumpPaths.emplace_back();
        strncpy(path.path, lumpPath, 127);
        path.path[127] = '\0';
        pathIdx = ApexLegends::Bsp::gameLumpPaths.size() - 1;
    }

    // Props arrive by class: opaque (0), partly translucent (1), translucent (2). The two runs
    // of the header overlap in the partly translucent ones, which the client draws in both passes.
    ApexLegends::Bsp::gameLumpPropHeader.numStaticProps++;
    ApexLegends::Bsp::gameLumpPropHeader.numOpaqueProps += kind < 2;
    ApexLegends::Bsp::gameLumpPropHeader.firstTransProp += kind < 1;

    ApexLegends::GameLumpProp_t &prop = ApexLegends::Bsp::gameLumpProps.emplace_back();
    memset(&prop, 0, sizeof(prop));

    Vector3 origin;
    Vector3 angles;
    if(!e.read_keyvalue(origin, "origin")) {
        origin.x() = 0.0f;
        origin.y() = 0.0f;
        origin.z() = 0.0f;
    }
    if(!e.read_keyvalue(angles, "angles")) {
        angles.x() = 0.0f;
        angles.y() = 0.0f;
        angles.z() = 0.0f;
    }

    prop.origin = origin;
    prop.angles = angles;

    // floatForKey/intForKey treat all arguments as key names, not defaults
    float scale = e.floatForKey("modelscale");
    if (scale == 0.0f) scale = 1.0f;
    prop.scale = scale;

    prop.modelName = pathIdx;

    // An explicit "solid" "0" is a prop without collision, as 40% of the retail ones are
    const int solid = e.valueForKey("solid")[0] ? e.intForKey("solid") : 6;  // Default: SOLID_VPHYSICS
    prop.solid = (uint8_t)solid;

    prop.flags = (uint8_t)e.intForKey("staticPropFlags") | 0x04;  // Bit 2 always set (engine requires for staticPropFlags 0x40)
    prop.skin = (uint16_t)e.intForKey("skin");
    prop.envCubemap = 0;            // set with the prop's light probe

    float fadeDist = e.floatForKey("fademindist");
    if (fadeDist == 0.0f) fadeDist = -1.0f;  // -1 = engine calculates default
    prop.fadeDist = fadeDist;
    // Flag 2: lit from a point of its own. Props that name the same point share one light probe.
    prop.lightingOrigin = origin;
    prop.flags &= ~0x02;
    if (Shared::PropLightingOrigin(e, prop.lightingOrigin)) prop.flags |= 0x02;
    if (e.intForKey("disableshadows")) prop.flags |= 0x10;  // retail keeps these out of the sun's shadow tree
    prop.diffuseModulation[0] = 255;  // R
    prop.diffuseModulation[1] = 255;  // G
    prop.diffuseModulation[2] = 255;  // B
    prop.diffuseModulation[3] = 255;  // A
    prop.precompiledWind = 0;         // No wind
    prop.setDressLevel = 0;           // Default LOD level

    // Compute world-space AABB for collision BVH integration
    // World bounds for every prop (visibility and CSM trees); collision is
    // registered only for solid props.
    {
        // Compute local-space AABB from model mesh vertices
        MinMax localBounds;
        localBounds.mins = Vector3( FLT_MAX,  FLT_MAX,  FLT_MAX);
        localBounds.maxs = Vector3(-FLT_MAX, -FLT_MAX, -FLT_MAX);

        for (const AssMeshWalker* mesh : meshes) {
            mesh->forEachFace([&](const Vector3 (&xyz)[3], const Vector2 (&)[3]) {
                for (int i = 0; i < 3; i++) {
                    localBounds.mins.x() = std::min(localBounds.mins.x(), xyz[i].x());
                    localBounds.mins.y() = std::min(localBounds.mins.y(), xyz[i].y());
                    localBounds.mins.z() = std::min(localBounds.mins.z(), xyz[i].z());
                    localBounds.maxs.x() = std::max(localBounds.maxs.x(), xyz[i].x());
                    localBounds.maxs.y() = std::max(localBounds.maxs.y(), xyz[i].y());
                    localBounds.maxs.z() = std::max(localBounds.maxs.z(), xyz[i].z());
                }
            });
        }

        if (localBounds.mins.x() <= localBounds.maxs.x()) {
            // Build rotation matrix from Source engine angles (pitch, yaw, roll)
            // R = Rz(yaw) * Ry(pitch) * Rx(roll)
            const float sp = std::sin(degrees_to_radians(angles.x()));
            const float cp = std::cos(degrees_to_radians(angles.x()));
            const float sy = std::sin(degrees_to_radians(angles.y()));
            const float cy = std::cos(degrees_to_radians(angles.y()));
            const float sr = std::sin(degrees_to_radians(angles.z()));
            const float cr = std::cos(degrees_to_radians(angles.z()));

            // Rotation matrix rows (Source AngleMatrix convention)
            // row0: forward
            // row1: right
            // row2: up
            float m[3][3];
            m[0][0] = cp * cy;                     m[0][1] = cp * sy;                     m[0][2] = -sp;
            m[1][0] = sr * sp * cy + cr * (-sy);    m[1][1] = sr * sp * sy + cr * cy;      m[1][2] = sr * cp;
            m[2][0] = cr * sp * cy + (-sr) * (-sy); m[2][1] = cr * sp * sy + (-sr) * cy;   m[2][2] = cr * cp;

            // Transform 8 AABB corners to world space and compute world AABB
            MinMax worldBounds;
            worldBounds.mins = Vector3( FLT_MAX,  FLT_MAX,  FLT_MAX);
            worldBounds.maxs = Vector3(-FLT_MAX, -FLT_MAX, -FLT_MAX);

            for (int corner = 0; corner < 8; corner++) {
                Vector3 local(
                    (corner & 1) ? localBounds.maxs.x() : localBounds.mins.x(),
                    (corner & 2) ? localBounds.maxs.y() : localBounds.mins.y(),
                    (corner & 4) ? localBounds.maxs.z() : localBounds.mins.z()
                );

                // Apply scale
                local *= scale;

                // Apply rotation then translation
                Vector3 world(
                    m[0][0] * local.x() + m[1][0] * local.y() + m[2][0] * local.z() + origin.x(),
                    m[0][1] * local.x() + m[1][1] * local.y() + m[2][1] * local.z() + origin.y(),
                    m[0][2] * local.x() + m[1][2] * local.y() + m[2][2] * local.z() + origin.z()
                );

                worldBounds.mins.x() = std::min(worldBounds.mins.x(), world.x());
                worldBounds.mins.y() = std::min(worldBounds.mins.y(), world.y());
                worldBounds.mins.z() = std::min(worldBounds.mins.z(), world.z());
                worldBounds.maxs.x() = std::max(worldBounds.maxs.x(), world.x());
                worldBounds.maxs.y() = std::max(worldBounds.maxs.y(), world.y());
                worldBounds.maxs.z() = std::max(worldBounds.maxs.z(), world.z());
            }

            // The prop's triangles block baked light, unless the entity opts out
            // with "disableshadows" (the Source key).
            if (!e.intForKey("disableshadows")) {
                const auto toWorld = [&](const Vector3 &p) {
                    const Vector3 local = p * scale;
                    return Vector3(m[0][0] * local.x() + m[1][0] * local.y() + m[2][0] * local.z() + origin.x(),
                                   m[0][1] * local.x() + m[1][1] * local.y() + m[2][1] * local.z() + origin.y(),
                                   m[0][2] * local.x() + m[1][2] * local.y() + m[2][2] * local.z() + origin.z());
                };
                std::vector<ApexLegends::BakeTriangle_t> triangles;
                for (const AssMeshWalker* mesh : meshes) {
                    // Glass, effects, foliage and grates let light through: the retail Firing Range is
                    // sunlit through a god-ray model.
                    std::string material = mesh->getShaderName();
                    const shaderInfo_t *shader = Respawn::ModelShader(material);
                    if (shader) material = shader->shader.c_str();
                    else if (const std::size_t at = material.rfind('@'); at != std::string::npos) material.resize(at);
                    shader = ShaderInfoForShader(material.c_str());  // loads its image
                    if (shader->compileFlags & (C_TRANSLUCENT | C_ALPHASHADOW | C_NODRAW | C_NOSHADOW)) continue;
                    mesh->forEachFace([&](const Vector3 (&xyz)[3], const Vector2 (&)[3]) {
                        triangles.push_back({toWorld(xyz[0]), toWorld(xyz[1]), toWorld(xyz[2]), shader});
                    });
                }
                ApexLegends::AddBakeProp(triangles);
            }

            uint32_t propIndex = static_cast<uint32_t>(ApexLegends::Bsp::gameLumpProps.size() - 1);
            if (prop.solid != 0) ApexLegends::AddCollisionStaticProp(propIndex, prop.solid, worldBounds);
            ApexLegends::Bsp::staticPropShadowBounds.emplace_back(propIndex, worldBounds);
        }
    }
}

/*
    SetupGameLump()
    Initializes the GameLump header data
*/
void ApexLegends::SetupGameLump() {
    ApexLegends::Bsp::gameLumpHeader.version = 1;
    memcpy(ApexLegends::Bsp::gameLumpHeader.ident, "prps", 4);
    ApexLegends::Bsp::gameLumpHeader.gameConst = 3080192;  // 0x002F0000 = bspVersion(47) << 16

    ApexLegends::Bsp::gameLumpPathHeader.numPaths = 0;

    ApexLegends::Bsp::gameLumpPropHeader.numStaticProps = 0;
    ApexLegends::Bsp::gameLumpPropHeader.numOpaqueProps = 0;
    ApexLegends::Bsp::gameLumpPropHeader.firstTransProp = 0;
}
