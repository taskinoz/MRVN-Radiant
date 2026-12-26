/* Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
 * Texture streaming data (STBSP) of Titanfall 2 and Apex Legends maps: docs/respawn/RESPAWN_TEXTURE_STREAMING.md.
 */
#include "../remap.h"
#include "../model.h"
#include "../titanfall/titanfall.h"
#include "../titanfall2/titanfall2.h"
#include "../apex_legends/apex_legends.h"
#include "stream_coverage.h"
#include "streaming.h"

#include <cstddef>
#include <cstdlib>
#include <fstream>
#include <map>
#include <set>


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
   ApexPropMaterial()
   An editor copy made by cast_to_obj.py names its materials NAME@GUID. Other models name the material's path, with
   or without its type (_rgdp is a static prop's usual one).
 */
Respawn::Stream::Material ApexPropMaterial(const std::string &name) {
    if (const std::size_t at = name.rfind('@'); at != std::string::npos && name.size() == at + 17)
        return {name.substr(0, at), std::strtoull(name.c_str() + at + 1, nullptr, 16)};
    const std::string type = name.size() > 5 ? name.substr(name.size() - 5) : "";
    const std::string full = type == "_rgdp" || type == "_rgdc" || type == "_rgdu" ? name : name + "_rgdp";
    return {full, Respawn::Stream::assetGuid("material/" + full + ".rpak")};
}

/*
   AddStaticProps()
   Adds the BSP's static props to the streaming scene: their materials need records too. Only models in the assets
   are known here; the materials of the others keep their small mips.
 */
void AddStaticProps(Respawn::Stream::Scene &scene, const std::string &bsp) {
    const bool apex = scene.version == 47;
    // The placement fields used here are at the same offsets in both games.
    static_assert(offsetof(Titanfall2::GameLumpProp_t, scale) == offsetof(ApexLegends::GameLumpProp_t, scale) &&
                  offsetof(Titanfall2::GameLumpProp_t, modelName) == offsetof(ApexLegends::GameLumpProp_t, modelName) &&
                  offsetof(Titanfall2::GameLumpProp_t, skin) == offsetof(ApexLegends::GameLumpProp_t, skin) &&
                  sizeof(Titanfall2::GameLumpProp_t) == sizeof(ApexLegends::GameLumpProp_t));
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
    std::set<std::string> missing, unnamed;
    for (std::uint32_t i = 0; i < count; ++i) {
        const auto prop = at<Titanfall2::GameLumpProp_t>(lump, header + 12 + i * sizeof(Titanfall2::GameLumpProp_t));
        const auto [entry, isNew] = models.try_emplace({prop.modelName, prop.skin});
        if (isNew) {
            const auto path = at<Titanfall::GameLumpPath_t>(lump, 24 + prop.modelName * sizeof(Titanfall::GameLumpPath_t));
            const std::string model(path.path, strnlen(path.path, sizeof(path.path)));
            const auto meshes = apex ? ApexLegends::LoadEditorModel(model.c_str()) : LoadModelWalker(model.c_str(), 0);
            if (meshes.empty()) missing.insert(model);
            const auto names = meshes.empty() || apex ? std::map<std::string, std::string>() : PropMaterialNames(model.c_str(), prop.skin);
            for (const AssMeshWalker *mesh : meshes) {
                std::string name = CleanMaterialName(mesh->getShaderName());
                if (const auto found = names.find(name); found != names.end() && !found->second.empty()) name = found->second;
                if (name.find("defaultmaterial") != std::string::npos) unnamed.insert(model);  // assimp's, for none
                if (scene.materials.size() == scene.mostMaterials() && !known.count(name)) continue;
                const auto [material, added] = known.emplace(name, static_cast<int>(scene.materials.size()));
                if (added)
                    scene.materials.push_back(apex ? ApexPropMaterial(name)
                                                   : Respawn::Stream::Material{name, Respawn::Stream::assetGuid("material/" + name + "_fix.rpak")});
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
    if (!unnamed.empty())
        Sys_Printf("%9zu static prop models name no materials, so their textures get no streaming data. Convert editor copies"
                   " again with cast_to_obj.py\n", unnamed.size());
}
}


/*
   WriteStreamingData()
   Writes <map>.stbsp beside a finished BSP: which mips of each material are seen from where. Without it
   the game keeps streamed textures, such as nearly all retail ones, at their smallest mips.
 */
bool Respawn::WriteStreamingData(const char *filename) {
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
   Writes the texture streaming data of finished Titanfall 2 and Apex Legends BSPs, for maps that were built or changed elsewhere.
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
        if (!Respawn::WriteStreamingData(bsp.c_str())) failed = 1;
    }
    return failed;
}
