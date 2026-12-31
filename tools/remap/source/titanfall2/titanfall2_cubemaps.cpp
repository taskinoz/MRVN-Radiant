/* -------------------------------------------------------------------------------

   Copyright (C) 2026 MRVN-Radiant and contributors.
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
    Titanfall 2 cubemaps: the CUBEMAPS lump (0x2A), per-mesh cubemap indices and
    the PAKFILE (0x28) holding materials/maps/<map>/cubemaps.hdr.vtf. Layouts follow
    retail Coliseum, Colony, Glitch, Homestead, Live Fire Stacks and the lobby; see
    docs/respawn/RESPAWN_TF2_LUMPS.md.
*/

#include "../remap.h"
#include "../bspfile_abstract.h"
#include "../respawn/bc6h.h"
#include "../respawn/encoding.h"
#include <cstring>
#include <map>
#include <set>
#include "vfs.h"

using Respawn::Bake::V3;

namespace {

constexpr int FaceSize = 256;   // retail cubemap faces are 256 x 256 with 9 mips
constexpr double MenuDistance = 2048;

struct Pending { V3 origin; bool menu; std::string name; };
std::vector<Pending> pendingCubemaps;

V3 Origin(const entity_t &e) {
    const Vector3 o = e.vectorForKey("origin");
    return {o.x(), o.y(), o.z()};
}

// The level name, from the compiled map's path ("mp_name" for ".../mp_name.map").
std::string LevelName() {
    std::string name = source;
    const std::size_t slash = name.find_last_of("/\\");
    if (slash != std::string::npos) name.erase(0, slash + 1);
    const std::size_t dot = name.find_last_of('.');
    if (dot != std::string::npos) name.erase(dot);
    return name;
}

bool IsMenuAnchor(const entity_t &e) {
    return e.classname_is("info_target_clientside") && striEqualPrefix(e.valueForKey("script_name"), "menu_");
}

// Direction through texel (u, v) in [-1, 1] of a D3D cube face (+X, -X, +Y, -Y, +Z, -Z),
// sampled with Source world vectors: retail faces join seamlessly under this mapping.
V3 FaceDirection(int face, double u, double v) {
    switch (face) {
        case 0: return Respawn::Bake::normalize({1, -v, -u});
        case 1: return Respawn::Bake::normalize({-1, -v, u});
        case 2: return Respawn::Bake::normalize({u, 1, v});
        case 3: return Respawn::Bake::normalize({u, -1, -v});
        case 4: return Respawn::Bake::normalize({u, -v, 1});
        default: return Respawn::Bake::normalize({-u, -v, -1});
    }
}

using Face = std::vector<V3>;  // size x size, row-major

// Surfaces show the bake's radiance grid: albedo times all light arriving, with sun, sky,
// slotted lights and every bounce, in the units the game draws. Without a grid (Apex),
// `directSun` lights hit surfaces directly (albedo 0.5) from each unshadowed light in
// `suns`, which may also hold point and spot lights. The sun's own disc is left out:
// retail cubemaps show none, as the game adds each light's highlight itself.
Face RenderFace(V3 origin, int face, const Respawn::Bake::Occluders *occluders, const Respawn::Bake::RadianceGrid *grid,
                V3 sky, const std::vector<Respawn::Bake::Light> &suns, bool directSun, int RenderSize) {
    Face out(RenderSize * RenderSize);
    constexpr double far = 65536;
    for (int y = 0; y < RenderSize; ++y)
        for (int x = 0; x < RenderSize; ++x) {
            const V3 d = FaceDirection(face, (x + 0.5) / RenderSize * 2 - 1, (y + 0.5) / RenderSize * 2 - 1);
            V3 colour = sky;
            double fraction;
            V3 normal;
            if (occluders && occluders->firstHit(origin, origin + d * far, fraction, normal)) {
                const V3 hit = origin + d * (far * fraction);
                V3 radiance;
                if (grid && grid->lookup(hit + normal * 1.0, normal, radiance)) {
                    out[y * RenderSize + x] = radiance;
                    continue;
                }
                // Surfaces the bake does not light, and every surface without a grid.
                colour = sky * 0.15;
                for (const Respawn::Bake::Light &light : suns) {
                        const bool sun = light.type == Respawn::Bake::LightType::Sun;
                        if (!directSun) continue;
                        double blocked;
                        V3 unused;
                        const V3 from = hit + normal * 1.0;
                        if (sun) {
                            const double ndotl = Respawn::Bake::dot(normal, -light.direction);
                            if (ndotl > 0 && !occluders->firstHit(from, from - light.direction * far, blocked, unused))
                                colour = colour + light.intensity * (0.5 * ndotl);
                            continue;
                        }
                        const V3 toLight = light.origin - from;
                        const double distance = Respawn::Bake::length(toLight);
                        if (distance <= 0 || distance >= light.zeroDistance) continue;
                        const V3 l = toLight * (1.0 / distance);
                        const double ndotl = Respawn::Bake::dot(normal, l);
                        const double scale = ndotl * Respawn::Bake::falloff(light, distance) * Respawn::Bake::spotFactor(light, -l);
                        if (scale > 0 && !occluders->firstHit(from, light.origin, blocked, unused))
                            colour = colour + light.intensity * (0.5 * scale);
                    }
            }
            out[y * RenderSize + x] = colour;
        }
    return out;
}

// Bilinear upsample of a rendered face, then box-filtered mips down to 1 x 1.
std::vector<Face> MipChain(const Face &rendered, int FaceSize = ::FaceSize) {
    const int RenderSize = int(std::lround(std::sqrt(double(rendered.size()))));
    std::vector<Face> mips;
    Face top(FaceSize * FaceSize);
    for (int y = 0; y < FaceSize; ++y)
        for (int x = 0; x < FaceSize; ++x) {
            const double fx = std::clamp((x + 0.5) * RenderSize / FaceSize - 0.5, 0.0, RenderSize - 1.0);
            const double fy = std::clamp((y + 0.5) * RenderSize / FaceSize - 0.5, 0.0, RenderSize - 1.0);
            const int x0 = int(fx), y0 = int(fy), x1 = std::min(x0 + 1, RenderSize - 1), y1 = std::min(y0 + 1, RenderSize - 1);
            const double tx = fx - x0, ty = fy - y0;
            auto at = [&](int px, int py) { return rendered[py * RenderSize + px]; };
            top[y * FaceSize + x] = (at(x0, y0) * (1 - tx) + at(x1, y0) * tx) * (1 - ty) + (at(x0, y1) * (1 - tx) + at(x1, y1) * tx) * ty;
        }
    mips.push_back(std::move(top));
    for (int size = FaceSize / 2; size >= 1; size /= 2) {
        const Face &previous = mips.back();
        Face next(size * size);
        for (int y = 0; y < size; ++y)
            for (int x = 0; x < size; ++x)
                next[y * size + x] = (previous[(2 * y) * size * 2 + 2 * x] + previous[(2 * y) * size * 2 + 2 * x + 1] +
                                      previous[(2 * y + 1) * size * 2 + 2 * x] + previous[(2 * y + 1) * size * 2 + 2 * x + 1]) * 0.25;
        mips.push_back(std::move(next));
    }
    return mips;
}

/*
    The nine mips of a cubemap as retail stores them. The shader samples mip 6 x roughness,
    and mip k holds mip 0 convolved with a power cosine lobe around each direction:
    cos^(2048 / 4^k + 1) within 60 degrees on Titanfall 2 (Township, Kodai, Glitch, Coliseum
    and Relic: 2-9% RMS for mips 1-7, against up to 38% for GGX), and cos^(2048 / 4^k) over
    the hemisphere on Apex Season 3. Fitted to retail's own mips (RESPAWN_LIGHTING.md).
    Titanfall 1's seven mips of a 64 x 64 face hold cos^(2731 / 4^k + 2): 1-6% RMS for
    mips 1-5 on ten maps. The shader picks the mip from log2(exponent / 4 - 2).
*/
enum class Lobe { Titanfall1, Titanfall2, Apex };

std::vector<std::vector<Face>> Prefilter(const std::vector<Face> &top, Lobe lobe) {
    const int FaceSize = int(std::lround(std::sqrt(double(top.at(0).size()))));
    int mipCount = 1;
    while (FaceSize >> mipCount) ++mipCount;
    struct Texel { V3 direction, weighted; double weight; };
    struct Tile { V3 axis; double cosine, sine; std::vector<Texel> texels; };
    std::vector<std::vector<Face>> mips(6, std::vector<Face>(mipCount)), box(6);
    for (int face = 0; face < 6; ++face) {
        box[face] = MipChain(top[face], FaceSize);
        mips[face][0] = top[face];
    }
    std::vector<Tile> tiles;
    int tiled = 0;
    for (int mip = 1; mip < mipCount; ++mip) {
        const int size = FaceSize >> mip, from = FaceSize <= 64 ? FaceSize : std::clamp(size, 32, 128);
        if (from != tiled) {  // the source texels in 8 x 8 tiles, each with a bounding cone
            tiled = from;
            tiles.clear();
            int level = 0;
            while (FaceSize >> level > from) ++level;
            for (int face = 0; face < 6; ++face)
                for (int ty = 0; ty < from; ty += 8)
                    for (int tx = 0; tx < from; tx += 8) {
                        Tile tile;
                        V3 sum{};
                        for (int y = ty; y < ty + 8; ++y)
                            for (int x = tx; x < tx + 8; ++x) {
                                const double u = (x + 0.5) / from * 2 - 1, v = (y + 0.5) / from * 2 - 1;
                                const double weight = std::pow(1 + u * u + v * v, -1.5);  // solid angle
                                const V3 d = FaceDirection(face, u, v);
                                tile.texels.push_back({d, box[face][level][y * from + x] * weight, weight});
                                sum = sum + d;
                            }
                        tile.axis = Respawn::Bake::normalize(sum);
                        tile.cosine = 1;
                        for (const Texel &t : tile.texels) tile.cosine = std::min(tile.cosine, Respawn::Bake::dot(t.direction, tile.axis));
                        tile.sine = std::sqrt(std::max(0.0, 1 - tile.cosine * tile.cosine));
                        tiles.push_back(std::move(tile));
                    }
        }
        const double power = lobe == Lobe::Titanfall1 ? 2731 / std::pow(4.0, mip) + 2
                                                      : 2048 / std::pow(4.0, mip) + (lobe == Lobe::Apex ? 0 : 1);
        // Below 1/2000 of the peak the lobe no longer matters.
        const double edge = std::max(lobe == Lobe::Titanfall2 ? 0.5 : 0.0, std::pow(0.0005, 1 / power));
        const double edgeSine = std::sqrt(1 - edge * edge);
        for (int face = 0; face < 6; ++face) mips[face][mip].resize(size * size);
        Respawn::Bake::detail::parallelFor(std::size_t(6) * size, 0, [&](std::size_t row) {
            const int face = int(row / size), y = int(row % size);
            for (int x = 0; x < size; ++x) {
                const V3 d = FaceDirection(face, (x + 0.5) / size * 2 - 1, (y + 0.5) / size * 2 - 1);
                V3 sum{};
                double total = 0;
                for (const Tile &tile : tiles) {
                    // Skip tiles wholly outside the lobe: beyond its edge plus the tile's own angle.
                    if (Respawn::Bake::dot(d, tile.axis) < edge * tile.cosine - edgeSine * tile.sine) continue;
                    for (const Texel &t : tile.texels) {
                        const double c = Respawn::Bake::dot(d, t.direction);
                        if (c <= edge) continue;
                        const double w = std::pow(c, power);
                        sum = sum + t.weighted * w;
                        total += t.weight * w;
                    }
                }
                mips[face][mip][y * size + x] = total > 0 ? sum * (1 / total) : box[face][mip][y * size + x];
            }
        });
    }
    return mips;
}

// A cubemap's six faces at full size with their prefiltered mips.
std::vector<std::vector<Face>> RenderPrefiltered(V3 origin, const Respawn::Bake::Occluders *occluders, const Respawn::Bake::RadianceGrid *grid,
                                                 V3 sky, const std::vector<Respawn::Bake::Light> &suns, bool directSun, bool apex) {
    std::vector<Face> top(6);
    Respawn::Bake::detail::parallelFor(6, 0, [&](std::size_t face) {
        top[face] = RenderFace(origin, int(face), occluders, grid, sky, suns, directSun, FaceSize);
    });
    return Prefilter(top, apex ? Lobe::Apex : Lobe::Titanfall2);
}

void AppendBlocks(std::vector<uint8_t> &out, const Face &face, int size) {
    for (int by = 0; by < (size + 3) / 4; ++by)
        for (int bx = 0; bx < (size + 3) / 4; ++bx) {
            float pixels[16][3];
            for (int i = 0; i < 16; ++i) {
                const V3 &c = face[std::min(by * 4 + i / 4, size - 1) * size + std::min(bx * 4 + i % 4, size - 1)];
                pixels[i][0] = float(c.x); pixels[i][1] = float(c.y); pixels[i][2] = float(c.z);
            }
            const auto block = Respawn::BC6H::encodeBlock(pixels);
            out.insert(out.end(), block.begin(), block.end());
        }
}

template<class T> void Put(std::vector<uint8_t> &out, T value) {
    const auto *bytes = reinterpret_cast<const uint8_t *>(&value);
    out.insert(out.end(), bytes, bytes + sizeof(T));
}

// VTF 7.5 cube array as retail writes it: BC6H (format 66), 9 mips smallest first,
// then frames (one per cubemap), then the six faces. CMA holds one float per cubemap;
// CRC is left zero, as the game does not check it.
std::vector<uint8_t> BuildVtf(const std::vector<std::vector<std::vector<Face>>> &cubemaps, const std::vector<float> &cma) {
    const uint32_t frames = uint32_t(cubemaps.size());
    const uint32_t cmaSize = frames > 1 ? 4 + 4 * frames : 0;
    const uint32_t imageOffset = 104 + cmaSize;
    std::vector<uint8_t> v;
    v.insert(v.end(), {'V', 'T', 'F', 0});
    Put<uint32_t>(v, 7); Put<uint32_t>(v, 5); Put<uint32_t>(v, 104);
    Put<uint16_t>(v, FaceSize); Put<uint16_t>(v, FaceSize); Put<uint32_t>(v, 0x420C);
    Put<uint16_t>(v, uint16_t(frames)); Put<uint16_t>(v, 0); Put<uint32_t>(v, 0);
    Put<float>(v, 0.2f); Put<float>(v, 0.2f); Put<float>(v, 0.2f); Put<uint32_t>(v, 0);
    Put<float>(v, 1.0f); Put<int32_t>(v, 66); Put<uint8_t>(v, 9); Put<int32_t>(v, -1);
    Put<uint8_t>(v, 0); Put<uint8_t>(v, 0); Put<uint16_t>(v, 1);
    v.insert(v.end(), 3, 0); Put<uint32_t>(v, 3); v.insert(v.end(), 8, 0);
    v.insert(v.end(), {'0', 0, 0, 0}); Put<uint32_t>(v, imageOffset);
    if (frames > 1) { v.insert(v.end(), {'C', 'M', 'A', 0}); Put<uint32_t>(v, 104); }
    else { v.insert(v.end(), {'C', 'M', 'A', 2}); Put<float>(v, cma.empty() ? 1.0f : cma[0]); }
    v.insert(v.end(), {'C', 'R', 'C', 2}); Put<uint32_t>(v, 0);
    if (frames > 1) {
        Put<uint32_t>(v, 4 * frames);
        for (float value : cma) Put<float>(v, value);
    }
    for (int mip = 8; mip >= 0; --mip)
        for (const auto &cubemap : cubemaps)
            for (int face = 0; face < 6; ++face)
                AppendBlocks(v, cubemap[face][mip], std::max(FaceSize >> mip, 1));
    return v;
}

uint32_t Crc32(const std::vector<uint8_t> &data) {
    uint32_t crc = 0xFFFFFFFF;
    for (uint8_t byte : data) {
        crc ^= byte;
        for (int k = 0; k < 8; ++k) crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1)));
    }
    return ~crc;
}

// Stored (uncompressed) files in a ZIP with the "XZP1 0" comment retail uses.
// Offsets are relative to the start of the lump.
std::vector<uint8_t> StoredZip(const std::vector<std::pair<std::string, std::vector<uint8_t>>> &files) {
    std::vector<uint8_t> z, directory;
    for (const auto &[name, data] : files) {
        const uint32_t crc = Crc32(data), size = uint32_t(data.size()), offset = uint32_t(z.size());
        Put<uint32_t>(z, 0x04034B50); Put<uint16_t>(z, 10); Put<uint16_t>(z, 0); Put<uint16_t>(z, 0);
        Put<uint32_t>(z, 0); Put<uint32_t>(z, crc); Put<uint32_t>(z, size); Put<uint32_t>(z, size);
        Put<uint16_t>(z, uint16_t(name.size())); Put<uint16_t>(z, 0);
        z.insert(z.end(), name.begin(), name.end());
        z.insert(z.end(), data.begin(), data.end());
        Put<uint32_t>(directory, 0x02014B50); Put<uint16_t>(directory, 20); Put<uint16_t>(directory, 10);
        Put<uint16_t>(directory, 0); Put<uint16_t>(directory, 0);
        Put<uint32_t>(directory, 0); Put<uint32_t>(directory, crc); Put<uint32_t>(directory, size); Put<uint32_t>(directory, size);
        Put<uint16_t>(directory, uint16_t(name.size())); Put<uint16_t>(directory, 0); Put<uint16_t>(directory, 0);
        Put<uint16_t>(directory, 0); Put<uint16_t>(directory, 0); Put<uint32_t>(directory, 0); Put<uint32_t>(directory, offset);
        directory.insert(directory.end(), name.begin(), name.end());
    }
    const uint32_t start = uint32_t(z.size()), length = uint32_t(directory.size());
    z.insert(z.end(), directory.begin(), directory.end());
    Put<uint32_t>(z, 0x06054B50); Put<uint16_t>(z, 0); Put<uint16_t>(z, 0);
    Put<uint16_t>(z, uint16_t(files.size())); Put<uint16_t>(z, uint16_t(files.size()));
    Put<uint32_t>(z, length); Put<uint32_t>(z, start); Put<uint16_t>(z, 32);
    const char comment[32] = "XZP1 0";
    z.insert(z.end(), comment, comment + 32);
    return z;
}

// Titanfall 1 cubemap VTF, as Angel City's: version 7.5, one face set, mips smallest
// first, faces in D3D order, RGBA8888 (format 0). HDR texels are RGBM like SKY A: the
// world shader (lightmappedgeneric_ps50) reads sRGB colour x (alpha x 3.984375 + 0.015625).
// Half-float texels, although the format of its cubemapdefault, come out nearly black
// (about 1/150 in Titanfall Online). LDR is in gamma space.
std::vector<uint8_t> SourceVtf(const std::vector<std::vector<Face>> &faces, bool hdr) {
    const int size = int(std::lround(std::sqrt(double(faces[0][0].size()))));
    const int mips = int(faces[0].size());
    V3 average{};
    for (const auto &face : faces) for (const V3 &c : face.back()) average = average + c;
    average = average * (1.0 / 6);
    std::vector<uint8_t> v;
    v.insert(v.end(), {'V', 'T', 'F', 0});
    Put<uint32_t>(v, 7); Put<uint32_t>(v, 5); Put<uint32_t>(v, 88);
    Put<uint16_t>(v, uint16_t(size)); Put<uint16_t>(v, uint16_t(size)); Put<uint32_t>(v, hdr ? 0x620C : 0x4000);
    Put<uint16_t>(v, 1); Put<uint16_t>(v, 0); Put<uint32_t>(v, 0);
    Put<float>(v, float(average.x)); Put<float>(v, float(average.y)); Put<float>(v, float(average.z)); Put<uint32_t>(v, 0);
    Put<float>(v, 1.0f); Put<int32_t>(v, 0); Put<uint8_t>(v, uint8_t(mips)); Put<int32_t>(v, -1);
    Put<uint8_t>(v, 0); Put<uint8_t>(v, 0); Put<uint16_t>(v, 1);
    v.insert(v.end(), 3, 0); Put<uint32_t>(v, 1); v.insert(v.end(), 8, 0);
    v.insert(v.end(), {'0', 0, 0, 0}); Put<uint32_t>(v, 88);
    for (int mip = mips - 1; mip >= 0; --mip)
        for (const auto &face : faces)
            for (const V3 &c : face[mip]) {
                if (hdr) {
                    const auto texel = Respawn::Bake::encodeRGBM(c);
                    v.insert(v.end(), texel.begin(), texel.end());
                } else {
                    for (double channel : {c.x, c.y, c.z})
                        Put<uint8_t>(v, uint8_t(std::lround(std::pow(std::clamp(channel, 0.0, 1.0), 1 / 2.2) * 255)));
                    Put<uint8_t>(v, 255);
                }
            }
    return v;
}

// The "$envmap"/"$envmap2" keys of a TF1 material's VMT that have a value.
// Materials whose VMT cannot be found get no cubemap.
bool UsesEnvmap(const std::string &texture, std::vector<std::string> &keys) {
    std::string path = "materials/" + texture + ".vmt";
    std::replace(path.begin(), path.end(), '\\', '/');
    keys.clear();
    const MemBuffer file = vfsLoadFile(path.c_str());
    if (!file) return false;
    const std::string text(file.data(), file.size());
    std::vector<std::string> tokens;
    std::size_t at = 0;
    while ((at = text.find('"', at)) != std::string::npos) {
        const std::size_t end = text.find('"', at + 1);
        if (end == std::string::npos) break;
        tokens.push_back(text.substr(at + 1, end - at - 1));
        at = end + 1;
    }
    for (std::size_t i = 0; i + 1 < tokens.size(); ++i) {
        std::string key = tokens[i];
        std::transform(key.begin(), key.end(), key.begin(), [](unsigned char c) { return char(std::tolower(c)); });
        if ((key == "$envmap" || key == "$envmap2") && !tokens[i + 1].empty())
            keys.push_back(tokens[i]);
    }
    return !keys.empty();
}

}  // namespace


bool Titanfall2::UsesCubemapTF1(const shaderInfo_t &shader) {
    static std::map<std::string, bool> known;
    const std::string name = Respawn::textureName(shader.shader.c_str());
    const auto found = known.find(name);
    if (found != known.end()) return found->second;
    std::vector<std::string> keys;
    return known[name] = UsesEnvmap(name, keys);
}


/*
    CollectCubemap()
    Records an env_cubemap; the entity itself is not written, as in retail maps
*/
void Titanfall2::CollectCubemap(const entity_t &e) {
    pendingCubemaps.push_back({Origin(e), false, e.valueForKey("targetname")});
}


/*
    EnvmapVolumeLookup()
    Retail meshes take their cubemap from envmap_volume brush entities: the
    highest "priority" volume containing the mesh's bounds centre wins, and
    meshes outside every volume fall back to the nearest cubemap. On seven
    retail TF2 maps this reproduces 80.3% of mesh cubemap indices (Angel City
    94%, Colony 95%); nearest-centre alone matches 29%.
*/
std::function<int(const Vector3 &)> Titanfall2::EnvmapVolumeLookup(const std::vector<std::string> &cubemapNames, bool warn) {
    struct Volume {
        int cubemap;
        float priority;
        std::vector<std::vector<Plane3>> brushes;
    };
    std::vector<Volume> volumes;
    for (const entity_t &e : entities) {
        if (!e.classname_is("envmap_volume")) continue;
        int cubemap = -1;
        if (e.valueForKey("cubemapID")[0]) {
            cubemap = e.intForKey("cubemapID");
        } else if (e.valueForKey("target")[0]) {
            for (std::size_t i = 0; i < cubemapNames.size(); ++i)
                if (!cubemapNames[i].empty() && striEqual(cubemapNames[i].c_str(), e.valueForKey("target"))) cubemap = int(i);
        }
        if (cubemap < 0 || cubemap >= int(cubemapNames.size())) {
            if (warn) Sys_Warning("envmap_volume at %s names no compiled cubemap (cubemapID or target); ignored\n", e.valueForKey("origin"));
            continue;
        }
        Volume volume{cubemap, e.floatForKey("priority"), {}};
        for (const brush_t &brush : e.brushes) {
            std::vector<Plane3> planes;
            for (const side_t &side : brush.sides) planes.push_back(side.plane);
            volume.brushes.push_back(std::move(planes));
        }
        // Decompiled maps keep the volume as "*trigger_brush_B_plane_P" "nx ny nz d" keys,
        // relative to the entity's origin.
        const Vector3 at = e.vectorForKey("origin");
        for (int b = 0; e.brushes.empty(); ++b) {
            std::vector<Plane3> planes;
            for (int s = 0;; ++s) {
                char key[64];
                snprintf(key, sizeof(key), "*trigger_brush_%d_plane_%d", b, s);
                double x, y, z, d;
                if (std::sscanf(e.valueForKey(key), "%lf %lf %lf %lf", &x, &y, &z, &d) != 4) break;
                planes.push_back(Plane3(x, y, z, d + x * at.x() + y * at.y() + z * at.z()));
            }
            if (planes.empty()) break;
            volume.brushes.push_back(std::move(planes));
        }
        if (volume.brushes.empty()) {
            if (warn) Sys_Warning("envmap_volume at %s has no brushes; ignored\n", e.valueForKey("origin"));
            continue;
        }
        volumes.push_back(std::move(volume));
    }
    return [volumes](const Vector3 &point) {
        int best = -1;
        float priority = 0;
        for (const Volume &volume : volumes) {
            bool inside = false;
            for (const auto &brush : volume.brushes) {
                inside = true;
                for (const Plane3 &plane : brush)
                    if (vector3_dot(plane.normal(), point) - plane.dist() > 0.01) { inside = false; break; }
                if (inside) break;
            }
            if (inside && (best < 0 || volume.priority > priority)) { best = volume.cubemap; priority = volume.priority; }
        }
        return best;
    };
}


std::function<int(const Vector3 &)> Titanfall2::AuthoredVolumeLookup() {
    bool volumes = false;
    std::vector<std::string> names;  // CUBEMAPS order: env_cubemap in entity order
    for (const entity_t &e : entities) {
        volumes |= e.classname_is("envmap_volume");
        if (e.classname_is("env_cubemap")) names.push_back(e.valueForKey("targetname"));
    }
    if (!volumes || names.empty()) return {};
    return EnvmapVolumeLookup(names, false);  // EmitCubemaps gives the warnings
}


/*
    SideCubemapLookup()
    A flat face's cubemap, as Source picks it (cubemap.cpp, Cubemap_FindClosestCubemap in
    Valve's public Source SDK): the closest to the side's centre among those in front of its
    plane, else the closest of all. That includes the menu stage's, which retail uses too.
    On retail maps without volumes it raises flat meshes' matches from 14% to 93% (Glitch)
    and 56% to 83-86% (Township, Rise). A zero normal asks for the closest of all. Empty
    without authored cubemaps. On Titanfall 1 only envmapped materials get one.
*/
std::function<int(const shaderInfo_t &, const Vector3 &, const Vector3 &)> Titanfall2::SideCubemapLookup() {
    std::vector<Vector3> origins;  // CUBEMAPS order: env_cubemap in entity order, whole units
    for (const entity_t &e : entities)
        if (e.classname_is("env_cubemap")) {
            const Vector3 o = e.vectorForKey("origin");
            origins.push_back(Vector3(std::round(o.x()), std::round(o.y()), std::round(o.z())));
        }
    if (origins.empty() || origins.size() > 127) return {};
    return [origins](const shaderInfo_t &shader, const Vector3 &centre, const Vector3 &normal) {
        int best = -1;
        if (g_game->bspVersion == 29 && !UsesCubemapTF1(shader)) return best;
        double distance = 1e300;
        for (const bool front : {true, false}) {
            for (std::size_t i = 0; i < origins.size(); ++i) {
                const Vector3 delta = origins[i] - centre;
                if (front && vector3_dot(delta, normal) < 0) continue;
                if (const double d = vector3_length(delta); d < distance) { distance = d; best = int(i); }
            }
            if (best >= 0) break;
        }
        return best;
    };
}


/*
    EmitCubemaps()
    Places default cubemaps when none were authored, assigns the nearest cubemap
    to every lit mesh, renders each cubemap from the bake and writes the pakfile
*/
// CMA: the reciprocal of the ambient light at the cubemap, at most 1000. Exact to seven
// digits on seven retail multiplayer maps and sp_crashsite: the luminance (Rec. 601) of the
// nearest probe's average plus that of the sky ambient times the probe's sky vector length.
static float AmbientReciprocal(V3 origin, const std::vector<Respawn::Bake::ProbeReference> &references,
                               const std::vector<Respawn::Bake::Probe> &probes, V3 sky) {
    const Respawn::Bake::Probe *nearest = nullptr;
    double best = 1e300;
    for (const Respawn::Bake::ProbeReference &ref : references) {
        const V3 d = V3{ref.x, ref.y, ref.z} - origin;
        if (const double length = Respawn::Bake::dot(d, d); length < best && ref.probe < probes.size()) {
            best = length;
            nearest = &probes[ref.probe];
        }
    }
    if (!nearest) return 1.0f;
    const auto luminance = [](double r, double g, double b) { return 0.299 * r + 0.587 * g + 0.114 * b; };
    const auto &v = nearest->values;
    const double skyLength = std::sqrt(double(v[12]) * v[12] + double(v[13]) * v[13] + double(v[14]) * v[14]) / 8192;
    const double ambient = luminance(v[3], v[7], v[11]) / 8192 + luminance(sky.x, sky.y, sky.z) * skyLength;
    return static_cast<float>(1.0 / std::max(ambient, 0.001));
}

static std::vector<std::size_t> PlaceCubemaps() {
    std::vector<V3> menuAnchors;
    for (const entity_t &e : entities)
        if (IsMenuAnchor(e)) menuAnchors.push_back(Origin(e));
    if (pendingCubemaps.empty()) {
        // Retail maps place one cubemap at the menu stage and the rest in play.
        if (!menuAnchors.empty())
            pendingCubemaps.push_back({menuAnchors.front() + V3{0, 0, 64}, true});
        V3 sum{};
        int count = 0;
        for (const entity_t &e : entities)
            if (e.classname_prefixed("info_spawnpoint_human")) { sum = sum + Origin(e); ++count; }
        V3 play{};
        if (count) {
            play = sum * (1.0 / count) + V3{0, 0, 64};
        } else if (!Titanfall::Bsp::models.empty()) {
            const auto &bounds = Titanfall::Bsp::models[0].minmax;
            play = V3{bounds.mins.x() + bounds.maxs.x(), bounds.mins.y() + bounds.maxs.y(), bounds.mins.z() + bounds.maxs.z()} * 0.5;
        }
        pendingCubemaps.push_back({play, false});
    }
    for (Pending &cubemap : pendingCubemaps)
        for (const V3 &anchor : menuAnchors)
            if (Respawn::Bake::length(cubemap.origin - anchor) < MenuDistance) cubemap.menu = true;
    if (pendingCubemaps.size() > 127)
        Error("%zu cubemaps exceed the per-mesh index range (127)", pendingCubemaps.size());

    for (const Pending &cubemap : pendingCubemaps)
        Titanfall2::Bsp::cubemaps.push_back({int32_t(std::lround(cubemap.origin.x)), int32_t(std::lround(cubemap.origin.y)),
                                             int32_t(std::lround(cubemap.origin.z)), 0});

    std::vector<std::size_t> gameplay;
    for (std::size_t i = 0; i < pendingCubemaps.size(); ++i)
        if (!pendingCubemaps[i].menu) gameplay.push_back(i);
    if (gameplay.empty())
        for (std::size_t i = 0; i < pendingCubemaps.size(); ++i) gameplay.push_back(i);
    return gameplay;
}

// A Titanfall 1 cubemap: six 64 x 64 faces with their prefiltered mips, from four times
// as many samples a side.
static std::vector<std::vector<Face>> RenderCubemapTF1(V3 origin, const Respawn::Bake::Occluders *occluders,
                                                       const Respawn::Bake::RadianceGrid *grid, V3 sky) {
    std::vector<Face> top(6);
    Respawn::Bake::detail::parallelFor(6, 0, [&](std::size_t face) {
        top[face] = MipChain(RenderFace(origin, int(face), occluders, grid, sky, {}, false, 256), 256)[2];
    });
    return Prefilter(top, Lobe::Titanfall1);
}

/*
    CubemapSky()
    The visible sky is the level's sky image, which remap does not read. On 23 retail
    Titanfall 2 multiplayer maps the sky in the cubemaps has 0.6 (quartiles 0.5-0.8) of the
    ambient's luminance, with about half its saturation: a fitted stand-in. Worldspawn
    "_cubemapsky" "r g b" gives the sky's own linear colour.
*/
V3 Titanfall2::CubemapSky(V3 ambient) {
    const double grey = Respawn::Bake::luminance(ambient);
    V3 visible = (ambient + V3{grey, grey, grey}) * 0.3;
    if (const char *key = entities[0].valueForKey("_cubemapsky"); key[0]) {
        V3 c{};
        if (std::sscanf(key, "%lf %lf %lf", &c.x, &c.y, &c.z) == 3) visible = c;
        else Sys_Warning("worldspawn _cubemapsky (%s) is not three numbers; ignored\n", key);
    }
    return visible;
}

// Worldspawn "_cubemapscale" multiplies the whole image.
static double CubemapScale() {
    const char *key = entities[0].valueForKey("_cubemapscale");
    return key[0] ? std::atof(key) : 1.0;
}

static void ScaleCubemap(std::vector<std::vector<Face>> &faces, double scale) {
    if (scale == 1) return;
    for (auto &face : faces)
        for (Face &mip : face)
            for (V3 &c : mip) c = c * scale;
}

void Titanfall2::EmitCubemaps(const Respawn::Bake::Occluders *occluders, const Respawn::Bake::RadianceGrid *grid) {
    const std::vector<std::size_t> gameplay = PlaceCubemaps();

    // Lit meshes take the cubemap of the envmap_volume around them, or that of their
    // brush side, or (curved) the nearest gameplay cubemap; unlit ones (sky, self-lit) none.
    std::vector<std::string> names;
    for (const Pending &cubemap : pendingCubemaps) names.push_back(cubemap.name);
    const auto volumeCubemap = Titanfall2::EnvmapVolumeLookup(names);
    for (std::size_t m = 0; m < Titanfall::Bsp::meshes.size(); ++m) {
        Titanfall::Mesh_t &mesh = Titanfall::Bsp::meshes[m];
        if ((mesh.flags & 0x600) == S_VERTEX_UNLIT || (mesh.flags & S_SKY)) { mesh.cubemap = -1; continue; }
        if (mesh.cubemap >= 0) continue;  // by volume or brush side, chosen before meshes merged
        const MinMax &box = Titanfall::Bsp::meshBoxes.at(m);
        const Vector3 c = (box.mins + box.maxs) * 0.5f;
        double best = 1e300;
        for (std::size_t i : gameplay) {
            const double d = Respawn::Bake::length(pendingCubemaps[i].origin - V3{c.x(), c.y(), c.z()});
            if (d < best) { best = d; mesh.cubemap = int8_t(i); }
        }
    }

    // Models reflect the cubemap that their probe reference names, by the same rule
    // (mp_glitch, without volumes: the nearest one for all 73,760 references).
    for (Respawn::Bake::ProbeReference &ref : Titanfall2::Bsp::lightprobeReferences) {
        if (const int volume = volumeCubemap(Vector3(ref.x, ref.y, ref.z)); volume >= 0) { ref.cubemap = volume; continue; }
        double best = 1e300;
        for (std::size_t i = 0; i < pendingCubemaps.size(); ++i) {
            const double d = Respawn::Bake::length(pendingCubemaps[i].origin - V3{ref.x, ref.y, ref.z});
            if (d < best) { best = d; ref.cubemap = int32_t(i); }
        }
    }
    // A static prop names the cubemap of its own probe, whose index is the prop's. No prop of six
    // retail maps has none (0xffff); 93-99% have that of the probe nearest them.
    for (const Respawn::Bake::ProbeReference &ref : Titanfall2::Bsp::lightprobeReferences)
        if (ref.probe < Titanfall2::Bsp::gameLumpProps.size() && Titanfall2::Bsp::gameLumpProps[ref.probe].envCubemap == 0xffff)
            Titanfall2::Bsp::gameLumpProps[ref.probe].envCubemap = static_cast<uint16_t>(ref.cubemap);

    // Each cubemap sees the bake's lit surfaces and the first environment's sky.
    std::vector<Respawn::Bake::Light> suns;
    for (const Respawn::Bake::Light &light : Titanfall2::Bsp::gameplayLights)
        if (light.realtime) suns.push_back(light);  // suns, plus realtime point/spot lights
    const V3 sky = Titanfall2::Bsp::ambient.x + Titanfall2::Bsp::ambient.y + Titanfall2::Bsp::ambient.z > 0
        ? Titanfall2::Bsp::ambient : V3{0, 0, 0};  // no light_environment: no sky light
    const V3 visibleSky = CubemapSky(sky);
    const double cubemapScale = CubemapScale();
    std::vector<std::vector<std::vector<Face>>> rendered(pendingCubemaps.size());
    std::vector<float> cma;
    for (std::size_t i = 0; i < pendingCubemaps.size(); ++i) {
        rendered[i] = RenderPrefiltered(pendingCubemaps[i].origin, occluders, grid, visibleSky, suns, false, false);
        ScaleCubemap(rendered[i], cubemapScale);
        cma.push_back(AmbientReciprocal(pendingCubemaps[i].origin, Titanfall2::Bsp::lightprobeReferences,
                                        Titanfall2::Bsp::lightprobes, sky));
    }
    const std::string name = "materials/maps/" + LevelName() + "/cubemaps.hdr.vtf";
    Titanfall2::Bsp::pakfile = StoredZip({{name, BuildVtf(rendered, cma)}});
    Sys_Printf("%9zu cubemaps (%zu at the menu stage)\n", pendingCubemaps.size(), pendingCubemaps.size() - gameplay.size());
}


/*
    EmitCubemapsTF1()
    Titanfall 1 cubemaps, as Source 1 and retail Angel City do them: one
    c<x>_<y>_<z>.vtf/.hdr.vtf pair per cubemap plus cubemapdefault, and a patch
    VMT for each envmapped material and cubemap pointing $envmap at it. EmitMeshes
    gave each envmapped material a sort per cubemap that its faces choose.
*/
void Titanfall2::EmitCubemapsTF1(const Respawn::Bake::Occluders *occluders, const Respawn::Bake::RadianceGrid *grid) {
    const bool authored = !pendingCubemaps.empty();
    const std::vector<std::size_t> gameplay = PlaceCubemaps();
    const V3 ambient = Titanfall2::Bsp::ambient;  // below zero: no light_environment, so no sky light
    const V3 sky = ambient.x + ambient.y + ambient.z > 0 ? CubemapSky(ambient) : V3{0, 0, 0};
    const std::string folder = "maps/" + LevelName() + "/";
    auto suffix = [](const int32_t (&o)[3]) {
        return std::to_string(o[0]) + "_" + std::to_string(o[1]) + "_" + std::to_string(o[2]);
    };
    std::vector<std::string> stems;
    std::vector<std::pair<std::string, std::vector<uint8_t>>> files;
    for (std::size_t i = 0; i < pendingCubemaps.size(); ++i) {
        stems.push_back(folder + "c" + suffix(Titanfall2::Bsp::cubemaps[i].origin));
        std::vector<std::vector<Face>> hdr = RenderCubemapTF1(pendingCubemaps[i].origin, occluders, grid, sky), ldr;
        ScaleCubemap(hdr, CubemapScale());
        for (const std::vector<Face> &face : hdr) ldr.emplace_back(face.begin() + 1, face.end());  // from 32 x 32 down
        files.push_back({"materials/" + stems.back() + ".hdr.vtf", SourceVtf(hdr, true)});
        files.push_back({"materials/" + stems.back() + ".vtf", SourceVtf(ldr, false)});
        if (i == gameplay.front()) {  // the default is the first gameplay cubemap
            files.push_back({"materials/" + folder + "cubemapdefault.hdr.vtf", files[files.size() - 2].second});
            files.push_back({"materials/" + folder + "cubemapdefault.vtf", files[files.size() - 2].second});
        }
    }

    auto textureName = [](int16_t index) -> std::string {
        const auto &texture = Titanfall::Bsp::textureData.at(index);
        return &Titanfall::Bsp::textureDataData.at(Titanfall::Bsp::textureDataTable.at(texture.name_index));
    };
    std::set<std::pair<int16_t, int16_t>> patches;
    std::size_t envmapped = 0;
    std::vector<std::string> keys;
    for (Titanfall::MaterialSort_t &sort : Titanfall::Bsp::materialSorts) {
        if (sort.cubemap < 0) continue;
        if (!authored) sort.cubemap = int16_t(gameplay.front());
        patches.insert({sort.textureData, sort.cubemap});
        ++envmapped;
    }
    for (const auto &[textureIndex, cubemap] : patches) {
        const std::string name = textureName(textureIndex);
        UsesEnvmap(name, keys);
        std::string patched = name;
        std::replace(patched.begin(), patched.end(), '\\', '/');
        std::transform(patched.begin(), patched.end(), patched.begin(), [](unsigned char ch) { return char(std::tolower(ch)); });
        patched = "materials/" + folder + patched + "_" + suffix(Titanfall2::Bsp::cubemaps[cubemap].origin) + ".vmt";
        std::string text = "\"patch\"\n{\n\t\"include\"\t\t\"materials/" + name + ".vmt\"\n\t\"replace\"\n\t{\n";
        for (const std::string &key : keys) text += "\t\t\"" + key + "\"\t\t\"" + stems[cubemap] + "\"\n";
        text += "\t}\n}\n";
        files.push_back({patched, std::vector<uint8_t>(text.begin(), text.end())});
    }
    Titanfall2::Bsp::pakfile = StoredZip(files);
    Sys_Printf("%9zu cubemaps, %zu envmapped material sorts\n", pendingCubemaps.size(), envmapped);
}


/*
    CubemapPakfile()
    Renders cubemaps at `origins` and returns a PAKFILE lump holding
    materials/maps/<level>/cubemaps.hdr.vtf: VTF 7.5, BC6H (format 66), 256 x 256
    faces with 9 mips, one frame per cubemap and a CMA value each. Apex S0-S3
    ship the same layout. Surfaces the radiance grid does not hold are lit by the lights.
*/
std::vector<uint8_t> Titanfall2::CubemapPakfile(const std::string &level, const std::vector<V3> &origins,
                                                const std::vector<float> &cma, const Respawn::Bake::Occluders *occluders,
                                                const Respawn::Bake::RadianceGrid *grid, V3 sky,
                                                const std::vector<Respawn::Bake::Light> &suns) {
    return CubemapPakfile(level, origins, cma, occluders, grid, std::vector<V3>(origins.size(), sky),
                          std::vector<std::vector<Respawn::Bake::Light>>(origins.size(), suns));
}

std::vector<uint8_t> Titanfall2::CubemapPakfile(const std::string &level, const std::vector<V3> &origins,
                                                const std::vector<float> &cma, const Respawn::Bake::Occluders *occluders,
                                                const Respawn::Bake::RadianceGrid *grid, const std::vector<V3> &skies,
                                                const std::vector<std::vector<Respawn::Bake::Light>> &lights) {
    std::vector<std::vector<std::vector<Face>>> rendered(origins.size());
    for (std::size_t i = 0; i < origins.size(); ++i) {
        rendered[i] = RenderPrefiltered(origins[i], occluders, grid, skies.at(i), lights.at(i), occluders != nullptr, true);
        ScaleCubemap(rendered[i], CubemapScale());
    }
    return StoredZip({{"materials/maps/" + level + "/cubemaps.hdr.vtf", BuildVtf(rendered, cma)}});
}
