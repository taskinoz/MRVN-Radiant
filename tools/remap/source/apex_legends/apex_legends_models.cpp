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
    Apex Legends Model Lumps

    This file handles model-related BSP lumps:
    - Models lump (0x0F): Model descriptors
    - Level Info lump (0x7B): Level information
*/

#include "../remap.h"
#include "../bspfile_abstract.h"

/*
    BeginModel
    Begins emitting a model (brush entity) into the BSP
    
    This function initializes a new model entry and sets up surface properties
    for the first model (worldspawn).
*/
void ApexLegends::BeginModel(entity_t &entity) {
    // Clear surface properties for first model (worldspawn)
    if (ApexLegends::Bsp::models.empty()) {
        ApexLegends::Bsp::surfaceProperties.clear();
        
        // Emit a default surface property at index 0 for fallback
        // This ensures there's always at least one valid entry
        ApexLegends::CollSurfProps_t defaultProp;
        defaultProp.surfFlags = 0;
        defaultProp.surfTypeID = 0;  // Default surface type
        defaultProp.contentsIdx = 0; // Will reference CONTENTS_SOLID
        defaultProp.nameOffset = 0;  // Will reference first string in Surface Names
        ApexLegends::Bsp::surfaceProperties.push_back(defaultProp);
    }
    
    ApexLegends::Model_t &model = ApexLegends::Bsp::models.emplace_back();
    model.meshIndex = ApexLegends::Bsp::meshes.size();
    model.bvhNodeIndex = 0;  // Will be set by EmitBVHNode
    model.bvhLeafIndex = 0;  // Will be set by EmitBVHNode
    model.vertexIndex = 0;   // Will be set by EmitBVHNode (packed vertex base)
    model.bvhFlags = 0;      // Will be set by EmitBVHNode
    model.origin[0] = model.origin[1] = model.origin[2] = 0.0f;
    model.scale = 1.0f / 65536.0f;  // Default scale

    // Assign "model" "*N" key for non-worldspawn brush entities
    if (entity.mapEntityNum != 0) {
        char modelValue[16];
        sprintf(modelValue, "*%d", (int)(ApexLegends::Bsp::models.size() - 1));
        entity.setKeyValue("model", modelValue);
    }
}

/*
    SetModelOrigin
    Gives a brush entity without an "origin" one at its centre, on whole units

    Retail writes brush models around the entity's origin. The server also collides with a model
    left in world coordinates, but the client does not: its traces and movement prediction
    pass through (measured in R5Reloaded, 26 December 2026).
*/
void ApexLegends::SetModelOrigin(entity_t &entity) {
    if (entity.valueForKey("origin")[0] || EntityNeedsInlineCollision(entity)) {
        return;
    }
    MinMax bounds;
    for (const brush_t &brush : entity.brushes) {
        for (const side_t &side : brush.sides) {
            for (const Vector3 &point : side.winding) {
                bounds.extend(point);
            }
        }
    }
    if (!bounds.valid()) {
        return;
    }
    const Vector3 centre = bounds.origin();
    modelOrigin = Vector3(std::round(centre.x()), std::round(centre.y()), std::round(centre.z()));
    char value[64];
    snprintf(value, sizeof(value), "%d %d %d", static_cast<int>(modelOrigin.x()), static_cast<int>(modelOrigin.y()),
             static_cast<int>(modelOrigin.z()));
    entity.setKeyValue("origin", value);
    entity.origin = modelOrigin;
}

/*
    EndModel
    Ends emitting a model into the BSP
    
    This function finalizes the model by setting the mesh count and
    computing the model bounds from its mesh bounds. A brush entity whose collision is the
    model's has its brushes in them too, as in retail: nodraw ones make no mesh.
*/
void ApexLegends::EndModel(const entity_t &entity) {
    ApexLegends::Model_t &model = ApexLegends::Bsp::models.back();
    model.meshCount = ApexLegends::Bsp::meshes.size() - model.meshIndex;

    // Only include mesh bounds for meshes belonging to this model
    for( int32_t i = model.meshIndex; i < model.meshIndex + model.meshCount; i++ ) {
        Titanfall::MeshBounds_t &meshBounds = ApexLegends::Bsp::meshBounds.at(i);
        model.minmax.extend(meshBounds.origin - meshBounds.extents);
        model.minmax.extend(meshBounds.origin + meshBounds.extents);
    }
    if (entity.mapEntityNum != 0 && !EntityNeedsInlineCollision(entity)) {
        for (const brush_t &brush : entity.brushes) {
            for (const side_t &side : brush.sides) {
                for (const Vector3 &point : side.winding) {
                    model.minmax.extend(point - modelOrigin);
                }
            }
        }
    }
}

/*
    EmitLevelInfo
    Emits apex level info
    
    Level info contains global level data including:
    - Various unknown fields
    - Model count
    - Sun direction vector (from light_environment)
*/
void ApexLegends::EmitLevelInfo() {
    ApexLegends::LevelInfo_t &li = ApexLegends::Bsp::levelInfo.emplace_back();

    // First decal mesh, first transparent mesh, world object count. MakeMeshes
    // sorts world meshes opaque, decal, transparent, sky. A blended mesh left in
    // the opaque range draws before the scene behind it (retail S0-S3 keep every
    // glass mesh between the second and third values).
    uint32_t totalMeshes = static_cast<uint32_t>(Shared::meshes.size());
    uint32_t firstDecal = 0, firstTranslucent = 0;
    for (const Shared::Mesh_t &mesh : Shared::meshes) {
        const int flags = mesh.shaderInfo->compileFlags;
        const bool sky = (flags & C_SKY) && (mesh.shaderInfo->surfaceFlags & S_SKY);
        const bool decal = !sky && (flags & C_DECAL);
        const bool translucent = !sky && !decal && (flags & C_TRANSLUCENT);
        if (!sky && !decal && !translucent) firstDecal++;
        if (!sky && !translucent) firstTranslucent++;
    }
    li.unk0 = firstDecal;
    li.unk1 = firstTranslucent;
    li.unk2 = totalMeshes;

    // firstPropObjID: aligned up to 64 from numWorldObjIDs
    uint32_t firstPropObjID = (totalMeshes + 63) & ~63u;
    uint32_t numPropObjIDs = static_cast<uint32_t>(ApexLegends::Bsp::gameLumpProps.size());
    li.unk3 = firstPropObjID;
    li.unk4 = numPropObjIDs;

    // Find the last light_environment entity and extract sun direction for unk5
    // unk5 is the sun direction vector used by the engine
    Vector3 sunDir(0.0f, 0.0f, -1.0f);  // Default: straight down
    for (const entity_t& e : entities) {
        if (striEqual(e.classname(), "light_environment")) {
            // Get sun direction from angles
            // light_environment uses "angles" key with format "pitch yaw roll"
            // or separate "pitch" key. The pitch key seems to be the primary one.
            Vector3 angles = e.vectorForKey("angles");
            float pitch = e.floatForKey("pitch", "0");
            // If pitch key exists, it takes precedence (and is often the negative)
            if (e.valueForKey("pitch")) {
                angles[0] = -pitch;  // pitch key is negative of the actual pitch
            }
            sunDir = ApexLegends::vector3_from_angles(angles);
        }
    }
    li.unk5[0] = sunDir.x();
    li.unk5[1] = sunDir.y();
    li.unk5[2] = sunDir.z();

    li.modelCount = 0;
    // Retail counts up to the last model with meshes or collision; the trigger
    // models after it have neither (five Season 3 maps).
    for( std::size_t i = 0; i < ApexLegends::Bsp::models.size(); i++ ) {
        const Model_t &model = ApexLegends::Bsp::models[i];
        if( i == 0 || model.meshCount || model.bvhNodeIndex )
            li.modelCount = static_cast<int32_t>( i + 1 );
    }
}
