#pragma once

#include "../remap.h"
#include "../model.h"
#include "static_prop_classes.h"

#include <array>
#include <string>
#include <vector>

namespace Respawn {

// Retail TF1 and TF2 maps store static props in three runs: opaque (0), some materials
// translucent (1) and all materials translucent (2). The prop lump's header holds the
// index of the first class 2 prop, then of the first class 1 prop. "_remap_prop_class"
// sets the class; otherwise retail models use the class retail maps give them, and other
// models follow their shaders' "$compileflag trans".
inline int StaticPropKind(const entity_t &e) {
    if (e.valueForKey("_remap_prop_class")[0])
        return std::clamp(e.intForKey("_remap_prop_class"), 0, 2);
    std::string model = e.valueForKey("model");
    for (char &c : model)
        c = c == '\\' ? '/' : char(std::tolower(static_cast<unsigned char>(c)));
    const auto find = [&](const auto &table) {
        for (const StaticPropClass &entry : table)
            if (model == entry.model) return entry.kind;
        return 0;
    };
    if (const int kind = g_game->bspVersion == 29 ? find(staticPropClassesTF1) : find(staticPropClassesTF2))
        return kind;
    std::size_t meshes = 0, translucent = 0;
    for (const AssMeshWalker *mesh : LoadModelWalker(model.c_str(), 0)) {
        ++meshes;
        const std::string shader = std::string("textures/") + mesh->getShaderName();
        for (const shaderInfo_t &info : Span(shaderInfo, numShaderInfo)) {
            if (striEqual(info.shader.c_str(), shader.c_str())) {
                translucent += (info.compileFlags & C_TRANSLUCENT) != 0;
                break;
            }
        }
    }
    return !translucent ? 0 : translucent < meshes ? 1 : 2;
}

// The map's static props in the order the prop lump stores them.
inline std::array<std::vector<entity_t *>, 3> StaticPropRuns() {
    std::array<std::vector<entity_t *>, 3> runs;
    for (entity_t &entity : entities)
        if (entity.classname_is("prop_static") && !entity.intForKey("_remap_preview"))
            runs[StaticPropKind(entity)].push_back(&entity);
    return runs;
}

} // namespace Respawn
