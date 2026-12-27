#pragma once

#include "../remap.h"
#include "../model.h"
#include "static_prop_classes.h"

#include <array>
#include <string>
#include <vector>

namespace Respawn {

// The shader of a model's material. Models name materials without "textures/"; a project may
// have written the shader with it. An editor copy of an Apex model names them "path@GUID".
inline const shaderInfo_t *ModelShader(std::string material) {
    if (const std::size_t at = material.rfind('@'); at != std::string::npos) material.resize(at);
    const std::string prefixed = "textures/" + material;
    const shaderInfo_t *second = nullptr;
    for (const shaderInfo_t &info : Span(shaderInfo, numShaderInfo)) {
        if (striEqual(info.shader.c_str(), material.c_str())) return &info;
        if (!second && striEqual(info.shader.c_str(), prefixed.c_str())) second = &info;
    }
    return second;
}

// Retail maps of every game store static props in three runs: opaque (0), some materials
// translucent (1) and all materials translucent (2). The prop lump's header holds the
// index of the first class 2 prop, then of the first class 1 prop. "_remap_prop_class"
// sets the class; otherwise retail models use the class retail maps give them, and other
// models follow their shaders' "$compileflag trans".
template <typename Load>
int StaticPropKind(const entity_t &e, const Load &load) {
    if (e.valueForKey("_remap_prop_class")[0])
        return std::clamp(e.intForKey("_remap_prop_class"), 0, 2);
    std::string model = e.valueForKey("model");
    for (char &c : model)
        c = c == '\\' ? '/' : char(std::tolower(static_cast<unsigned char>(c)));
    if (model.compare(0, 11, "models/mdl/") == 0) model.erase(0, 7);  // an Apex model by its editor path
    const auto find = [&](const auto &table) {
        for (const StaticPropClass &entry : table)
            if (model == entry.model) return entry.kind;
        return 0;
    };
    if (const int kind = g_game->bspVersion == 29 ? find(staticPropClassesTF1)
                       : g_game->bspVersion == 37 ? find(staticPropClassesTF2) : find(staticPropClassesApex))
        return kind;
    std::size_t meshes = 0, translucent = 0;
    for (const AssMeshWalker *mesh : load(model.c_str())) {
        ++meshes;
        const shaderInfo_t *info = ModelShader(mesh->getShaderName());
        translucent += info && (info->compileFlags & C_TRANSLUCENT);
    }
    return !translucent ? 0 : translucent < meshes ? 1 : 2;
}

// The map's static props in the order the prop lump stores them.
template <typename Load>
std::array<std::vector<entity_t *>, 3> StaticPropRuns(const Load &load) {
    std::array<std::vector<entity_t *>, 3> runs;
    for (entity_t &entity : entities)
        if (entity.classname_is("prop_static") && !entity.intForKey("_remap_preview"))
            runs[StaticPropKind(entity, load)].push_back(&entity);
    return runs;
}

inline std::array<std::vector<entity_t *>, 3> StaticPropRuns() {
    return StaticPropRuns([](const char *model) { return LoadModelWalker(model, 0); });
}

} // namespace Respawn
