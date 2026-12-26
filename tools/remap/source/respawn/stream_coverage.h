/* Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
 * Titanfall 2 and Apex Legends texture streaming data (STBSP v8.0 and v8.1), computed from a finished BSP.
 *
 * The game streams a world material's large mips only where <map>.stbsp says they are seen; without
 * records a streamed texture stays at its resident mips (docs/respawn/RESPAWN_TEXTURE_STREAMING.md).
 *
 * The file is a grid of 128-unit columns, grouped in pages of 4x4. Each column holds up to 512 records:
 * material index (10 bits), mip bin (6 bits) and coverage (16 bits, times the page's scale), the most
 * covered first. materialsystem_dx11.dll reads a record as
 *     mip = bin + stream_bsp_bucket_bias + log2(texture width) + log2(256 tan(fov/2) / (4096 view width))
 * so a bin is log2 of the UV step per pixel on a 256-pixel, 90-degree view, plus 12.
 * Apex Season 3 (r5apex.exe) uses the same formula; its v8.1 has 12 bits for the material and 4 for the bin.
 * Respawn's own tool ("rstream") is not in the game. Rounding to the nearest bin is fitted to its files;
 * the viewpoints are this project's own.
 */
#pragma once

#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "bsp_reader.h"

namespace Respawn::Stream {

struct Vec {
    float x = 0, y = 0, z = 0;
    float operator[](int i) const { return i == 0 ? x : i == 1 ? y : z; }
};
inline Vec operator+(Vec a, Vec b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline Vec operator-(Vec a, Vec b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline Vec operator*(Vec a, float s) { return {a.x * s, a.y * s, a.z * s}; }
inline float dot(Vec a, Vec b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline Vec cross(Vec a, Vec b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline float length(Vec a) { return std::sqrt(dot(a, a)); }

// Vertices run clockwise seen from the drawn side, as in the BSP.
struct Triangle {
    Vec a, b, c;
    float texels = 0;   // UV per world unit: the square root of the UV area over the world area
    int material = -1;  // -1: the sky, which shows the 3D sky room
    bool seeThrough = false;
};

struct Material {
    std::string name;
    std::uint64_t guid = 0;
};

struct Scene {
    std::vector<Triangle> triangles;
    std::vector<Material> materials;
    Vec mins, maxs;  // of the world model
    bool hasSkyRoom = false;
    Vec skyCamera;
    unsigned version = 37;  // of the BSP

    unsigned materialBits() const { return version == 47 ? 12 : 10; }
    std::size_t mostMaterials() const { return std::size_t{1} << materialBits(); }
};

struct Record {
    int material, bin;
    float coverage;
};

struct Hit {
    float distance = std::numeric_limits<float>::infinity();
    int triangle = -1;
};

class Bvh {
    struct Node {
        Vec lo, hi;
        int left = 0, first = 0, count = 0;
    };
    struct Ready {  // Moeller-Trumbore
        Vec a, e1, e2, normal;
        int id;
    };
    std::vector<Node> m_nodes;
    std::vector<Ready> m_items;

    static void grow(Vec& lo, Vec& hi, Vec p) {
        lo = {std::min(lo.x, p.x), std::min(lo.y, p.y), std::min(lo.z, p.z)};
        hi = {std::max(hi.x, p.x), std::max(hi.y, p.y), std::max(hi.z, p.z)};
    }

    void build(int node, int first, int count) {
        constexpr float big = std::numeric_limits<float>::max();
        Vec lo{big, big, big}, hi{-big, -big, -big}, clo = lo, chi = hi;
        for (int i = first; i < first + count; ++i) {
            const Ready& t = m_items[i];
            for (Vec p : {t.a, t.a + t.e1, t.a + t.e2}) grow(lo, hi, p);
            grow(clo, chi, centre(t));
        }
        m_nodes[node].lo = lo - Vec{0.01f, 0.01f, 0.01f};
        m_nodes[node].hi = hi + Vec{0.01f, 0.01f, 0.01f};
        const Vec size = chi - clo;
        const int axis = size.x >= size.y && size.x >= size.z ? 0 : size.y >= size.z ? 1 : 2;
        if (count <= 4 || size[axis] <= 0) {
            m_nodes[node].first = first;
            m_nodes[node].count = count;
            return;
        }
        const int half = count / 2;
        std::nth_element(m_items.begin() + first, m_items.begin() + first + half, m_items.begin() + first + count,
                         [axis](const Ready& a, const Ready& b) { return centre(a)[axis] < centre(b)[axis]; });
        const int left = static_cast<int>(m_nodes.size());
        m_nodes.resize(m_nodes.size() + 2);
        m_nodes[node].left = left;
        build(left, first, half);
        build(left + 1, first + half, count - half);
    }

    static Vec centre(const Ready& t) { return t.a + (t.e1 + t.e2) * (1 / 3.0f); }

public:
    explicit Bvh(const std::vector<Triangle>& triangles) {
        for (std::size_t i = 0; i < triangles.size(); ++i) {
            const Triangle& t = triangles[i];
            const Vec e1 = t.b - t.a, e2 = t.c - t.a, n = cross(e2, e1);
            if (length(n) > 0) m_items.push_back({t.a, e1, e2, n, static_cast<int>(i)});
        }
        if (m_items.empty()) return;
        m_nodes.reserve(m_items.size());
        m_nodes.resize(1);
        build(0, 0, static_cast<int>(m_items.size()));
    }

    // Calls visit(distance, triangle) for each front face within `reach`; visit returns the new reach.
    template<class Visit>
    void trace(Vec origin, Vec dir, float reach, Visit&& visit) const {
        if (m_nodes.empty()) return;
        const auto inverse = [](float d) { return std::abs(d) > 1e-12f ? 1 / d : (d < 0 ? -1e12f : 1e12f); };
        const Vec inv{inverse(dir.x), inverse(dir.y), inverse(dir.z)};
        const auto enter = [&](const Node& n) {
            float t0 = 0, t1 = reach;
            for (int i = 0; i < 3; ++i) {
                float a = (n.lo[i] - origin[i]) * inv[i], b = (n.hi[i] - origin[i]) * inv[i];
                if (a > b) std::swap(a, b);
                t0 = std::max(t0, a);
                t1 = std::min(t1, b);
            }
            return t0 <= t1 ? t0 : std::numeric_limits<float>::infinity();
        };
        std::array<int, 96> stack;
        int top = 0;
        stack[top++] = 0;
        while (top) {
            const Node& node = m_nodes[stack[--top]];
            if (enter(node) >= reach) continue;
            if (node.count) {
                for (int i = node.first; i < node.first + node.count; ++i) {
                    const Ready& t = m_items[i];
                    if (dot(t.normal, dir) >= 0) continue;
                    const Vec p = cross(dir, t.e2);
                    const float det = dot(t.e1, p);
                    if (std::abs(det) < 1e-12f) continue;
                    const Vec s = origin - t.a;
                    const float u = dot(s, p) / det;
                    if (u < -1e-5f || u > 1 + 1e-5f) continue;
                    const Vec q = cross(s, t.e1);
                    const float v = dot(dir, q) / det;
                    if (v < -1e-5f || u + v > 1 + 1e-5f) continue;
                    const float distance = dot(t.e2, q) / det;
                    if (distance > 1e-3f && distance < reach) reach = visit(distance, t.id);
                }
            } else {
                const float left = enter(m_nodes[node.left]), right = enter(m_nodes[node.left + 1]);
                const int near = left <= right ? node.left : node.left + 1, far = left <= right ? node.left + 1 : node.left;
                if (std::max(left, right) < reach) stack[top++] = far;
                if (std::min(left, right) < reach) stack[top++] = near;
            }
        }
    }
};

struct Options {
    int faceSize = 0;           // rays per cube face edge; 0 chooses 6 to 16 by the number of cells
    float cell = 128;           // the grid the game's files use
    int maxHeights = 6;         // viewpoints above one another in a column
    std::size_t maxRecords = 512;
    unsigned threads = 0;
};

constexpr int kBins = 16;

// Average over the sphere of what is seen from `eye`: coverage by material and bin, see-through layers included.
class Viewer {
    struct Ray {
        Vec dir;
        float weight;  // share of the sphere
        float slant;   // of the pixel's plane: distance along the ray to depth
    };
    const Scene& m_scene;
    const Bvh& m_bvh;
    std::vector<Ray> m_rays;
    std::vector<std::vector<std::pair<int, float>>> m_sky;  // per ray: material * kBins + bin, weight

    static float footprint(float depth) { return depth * 2 / 256; }

    template<class Add>
    bool cast(Vec eye, const Ray& ray, Add&& add) const {
        std::array<Hit, 8> layers;
        std::size_t count = 0;
        Hit solid;
        m_bvh.trace(eye, ray.dir, 1e9f, [&](float distance, int id) {
            if (m_scene.triangles[id].seeThrough) {
                if (count < layers.size()) layers[count++] = {distance, id};
                return solid.distance;
            }
            solid = {distance, id};
            return distance;
        });
        const auto emit = [&](const Hit& hit) {
            const Triangle& t = m_scene.triangles[hit.triangle];
            const float step = t.texels * footprint(hit.distance * ray.slant);
            const int bin = step > 0 ? static_cast<int>(std::floor(std::log2(step) + 12.5f)) : 0;
            add(t.material * kBins + std::clamp(bin, 0, kBins - 1), ray.weight);
        };
        for (std::size_t i = 0; i < count; ++i)
            if (layers[i].distance < solid.distance && m_scene.triangles[layers[i].triangle].material >= 0) emit(layers[i]);
        if (solid.triangle < 0 || m_scene.triangles[solid.triangle].material < 0) return false;
        emit(solid);
        return true;
    }

public:
    Viewer(const Scene& scene, const Bvh& bvh, int faceSize) : m_scene(scene), m_bvh(bvh) {
        double total = 0;
        for (int face = 0; face < 6; ++face)
            for (int y = 0; y < faceSize; ++y)
                for (int x = 0; x < faceSize; ++x) {
                    const float u = (x + 0.5f) * 2 / faceSize - 1, v = (y + 0.5f) * 2 / faceSize - 1;
                    const float sign = face % 2 ? -1.0f : 1.0f;
                    Vec d = face / 2 == 0 ? Vec{sign, u, v} : face / 2 == 1 ? Vec{u, sign, v} : Vec{u, v, sign};
                    const float l = length(d);
                    m_rays.push_back({d * (1 / l), 1 / (l * l * l), 1 / l});
                    total += 1 / (l * l * l);
                }
        for (Ray& ray : m_rays) ray.weight = static_cast<float>(ray.weight / total);
        if (!scene.hasSkyRoom) return;
        m_sky.resize(m_rays.size());
        for (std::size_t i = 0; i < m_rays.size(); ++i)
            cast(scene.skyCamera, m_rays[i], [&](int key, float weight) { m_sky[i].push_back({key, weight}); });
    }

    void look(Vec eye, std::vector<float>& sum) const {
        std::fill(sum.begin(), sum.end(), 0.0f);
        for (std::size_t i = 0; i < m_rays.size(); ++i)
            if (!cast(eye, m_rays[i], [&](int key, float weight) { sum[key] += weight; }) && !m_sky.empty())
                for (const auto& [key, weight] : m_sky[i]) sum[key] += weight;
    }
};

struct Grid {
    int x0 = 0, y0 = 0, columns = 0, rows = 0;  // in cells; whole pages
    std::vector<std::vector<Record>> cells;
};

// Eye heights in the column at (x, y): standing on every floor, and halfway up tall spaces.
inline std::vector<float> viewHeights(const Scene& scene, const Bvh& bvh, float x, float y, int most) {
    std::vector<std::pair<float, bool>> faces;  // height, floor (else ceiling)
    const float top = scene.maxs.z + 16, bottom = scene.mins.z - 16;
    for (const bool down : {true, false})
        bvh.trace({x, y, down ? top : bottom}, {0, 0, down ? -1.0f : 1.0f}, top - bottom, [&](float distance, int id) {
            if (!scene.triangles[id].seeThrough && scene.triangles[id].material >= 0)
                faces.push_back({down ? top - distance : bottom + distance, down});
            return top - bottom;
        });
    std::sort(faces.begin(), faces.end());
    std::vector<float> eyes;
    for (std::size_t i = 0; i < faces.size(); ++i) {
        if (!faces[i].second) continue;
        std::size_t next = i + 1;
        while (next < faces.size() && faces[next].second && faces[next].first - faces[i].first < 48) ++next;
        const float floor = faces[next - 1].first, ceiling = next < faces.size() ? faces[next].first : top;
        i = next - 1;
        if (ceiling - floor < 40) continue;
        eyes.push_back(floor + std::min(60.0f, (ceiling - floor) * 0.75f));
        if (ceiling - floor > 640) eyes.push_back((floor + ceiling) / 2);
    }
    if (static_cast<int>(eyes.size()) > most) {
        std::vector<float> some;
        for (int i = 0; i < most; ++i) some.push_back(eyes[i * (eyes.size() - 1) / std::max(1, most - 1)]);
        eyes = some;
    }
    return eyes;
}

inline Grid coverage(const Scene& scene, const Options& options = {}) {
    if (scene.materials.size() > scene.mostMaterials()) throw std::runtime_error("Too many drawn materials for the streaming data");
    const Bvh bvh(scene.triangles);
    Grid grid;
    const auto page = [&](float v, bool up) {
        const float p = v / options.cell / 4;
        return static_cast<int>(up ? std::ceil(p) : std::floor(p)) * 4;
    };
    grid.x0 = page(scene.mins.x, false);
    grid.y0 = page(scene.mins.y, false);
    grid.columns = std::max(4, page(scene.maxs.x, true) - grid.x0);
    grid.rows = std::max(4, page(scene.maxs.y, true) - grid.y0);
    if (grid.columns > 1024 || grid.rows > 1024) throw std::runtime_error("World bounds are too large for the streaming data");
    grid.cells.resize(static_cast<std::size_t>(grid.columns) * grid.rows);
    // About 200 million rays, or the smallest size. Up to 20,000 cells get all 16.
    const int affordable = static_cast<int>(std::sqrt(2e8 / 6 / options.maxHeights / static_cast<double>(grid.cells.size())));
    const Viewer viewer(scene, bvh, options.faceSize ? options.faceSize : std::clamp(affordable, 6, 16));

    const unsigned count = options.threads ? options.threads : std::max(1u, std::thread::hardware_concurrency());
    std::atomic<std::size_t> next{0};
    const auto work = [&] {
        std::vector<float> sum(scene.materials.size() * kBins), most(sum.size());
        for (std::size_t i; (i = next++) < grid.cells.size();) {
            const float x = (grid.x0 + static_cast<int>(i % grid.columns) + 0.5f) * options.cell;
            const float y = (grid.y0 + static_cast<int>(i / grid.columns) + 0.5f) * options.cell;
            if (x < scene.mins.x - options.cell || y < scene.mins.y - options.cell || x > scene.maxs.x + options.cell ||
                y > scene.maxs.y + options.cell)
                continue;
            std::vector<std::array<float, 3>> eyes;
            for (const auto& [dx, dy] : {std::pair{0.0f, 0.0f}, {-0.3f, -0.3f}, {0.3f, 0.3f}, {-0.3f, 0.3f}, {0.3f, -0.3f}}) {
                const float ex = x + dx * options.cell, ey = y + dy * options.cell;
                for (float z : viewHeights(scene, bvh, ex, ey, options.maxHeights)) {
                    bool known = false;
                    for (const auto& e : eyes) known |= std::abs(e[2] - z) < 48;
                    if (!known && static_cast<int>(eyes.size()) < options.maxHeights) eyes.push_back({ex, ey, z});
                }
            }
            std::fill(most.begin(), most.end(), 0.0f);
            for (const auto& e : eyes) {
                viewer.look({e[0], e[1], e[2]}, sum);
                for (std::size_t k = 0; k < sum.size(); ++k) most[k] = std::max(most[k], sum[k]);
            }
            std::vector<Record>& cell = grid.cells[i];
            for (std::size_t k = 0; k < most.size(); ++k)
                if (most[k] > 0) cell.push_back({static_cast<int>(k / kBins), static_cast<int>(k % kBins), most[k]});
            std::stable_sort(cell.begin(), cell.end(), [](const Record& a, const Record& b) { return a.coverage > b.coverage; });
            if (cell.size() > options.maxRecords) cell.resize(options.maxRecords);
        }
    };
    std::vector<std::thread> threads;
    for (unsigned i = 1; i < count; ++i) threads.emplace_back(work);
    work();
    for (std::thread& t : threads) t.join();

    // A place without a floor of its own (over a pit, on a prop) uses the nearest column that has one.
    std::vector<std::size_t> front;
    std::vector<int> source(grid.cells.size(), -1);
    for (std::size_t i = 0; i < grid.cells.size(); ++i)
        if (!grid.cells[i].empty()) { source[i] = static_cast<int>(i); front.push_back(i); }
    for (int step = 0; step < 8 && !front.empty(); ++step) {
        std::vector<std::size_t> later;
        for (std::size_t i : front) {
            const int cx = static_cast<int>(i % grid.columns), cy = static_cast<int>(i / grid.columns);
            for (const auto& [dx, dy] : {std::pair{1, 0}, {-1, 0}, {0, 1}, {0, -1}}) {
                const int nx = cx + dx, ny = cy + dy;
                if (nx < 0 || ny < 0 || nx >= grid.columns || ny >= grid.rows) continue;
                const std::size_t n = static_cast<std::size_t>(ny) * grid.columns + nx;
                if (source[n] >= 0) continue;
                source[n] = source[i];
                grid.cells[n] = grid.cells[source[i]];
                later.push_back(n);
            }
        }
        front = std::move(later);
    }
    return grid;
}

inline std::vector<char> encode(const Scene& scene, const Grid& grid) {
    std::string strings;
    std::vector<char> infos, columns, payload;
    const auto put = [](std::vector<char>& out, const auto& value) {
        const char* p = reinterpret_cast<const char*>(&value);
        out.insert(out.end(), p, p + sizeof(value));
    };
    for (const Material& material : scene.materials) {
        put(infos, static_cast<std::uint32_t>(strings.size()));
        put(infos, std::uint32_t{scene.version == 47 ? 0x7FFFFFFFu : 0});  // as in retail; not decoded
        put(infos, material.guid);
        put(infos, std::uint64_t{0});
        strings += material.name;
        strings += '\0';
    }
    float smallest = std::numeric_limits<float>::min();
    for (int y = 0; y < grid.rows; y += 4)
        for (int x = 0; x < grid.columns; x += 4) {
            const std::uint64_t at = payload.size();
            float top = 0;
            for (int i = 0; i < 16; ++i)
                for (const Record& r : grid.cells[static_cast<std::size_t>(y + i / 4) * grid.columns + x + i % 4])
                    top = std::max(top, r.coverage);
            const float scale = top > 0 ? top / 65535 : smallest;
            for (int i = 0; i < 16; ++i) {
                const auto& cell = grid.cells[static_cast<std::size_t>(y + i / 4) * grid.columns + x + i % 4];
                put(payload, static_cast<std::uint16_t>(cell.size()));
                for (const Record& r : cell) {
                    put(payload, static_cast<std::uint16_t>(r.material | r.bin << scene.materialBits()));
                    put(payload, static_cast<std::uint16_t>(std::clamp(std::lround(r.coverage / scale), 1L, 65535L)));
                }
            }
            put(columns, at);
            put(columns, static_cast<std::uint32_t>(payload.size() - at));
            put(columns, scale);
            for (int v : {grid.x0 + x, grid.y0 + y, grid.x0 + x + 4, grid.y0 + y + 4}) put(columns, static_cast<std::int16_t>(v));
            payload.resize((payload.size() + 7) / 8 * 8);
        }
    // Retail's physical order: infos, two empty tables, names, columns, payload.
    constexpr std::uint64_t headerSize = 392;
    const std::uint64_t names = headerSize + infos.size(), cols = names + strings.size(), data = cols + columns.size();
    std::vector<char> out;
    put(out, std::uint32_t{0xCB00CBB5});
    put(out, std::uint32_t{scene.version == 47 ? 0x10008u : 8});  // 8.1 or 8.0
    for (int v : {grid.x0, grid.y0, grid.columns, grid.rows, 4}) put(out, static_cast<std::int32_t>(v));
    put(out, 128.0f);
    put(out, 128.0f);
    out.resize(168);
    for (const auto& [offset, count] : {std::pair<std::uint64_t, std::uint64_t>{names, strings.size()}, {headerSize, infos.size() / 24},
                                        {names, 0}, {names, 0}, {cols, columns.size() / 24}, {data, payload.size()}}) {
        put(out, offset);
        put(out, count);
    }
    out.resize(headerSize);
    out.insert(out.end(), infos.begin(), infos.end());
    out.insert(out.end(), strings.begin(), strings.end());
    out.insert(out.end(), columns.begin(), columns.end());
    out.insert(out.end(), payload.begin(), payload.end());
    return out;
}

// RTech::StringToGuid: the hash that names RPak assets.
inline std::uint64_t assetGuid(const std::string& path) {
    std::uint64_t hash = 0;
    for (std::size_t at = 0;; at += 4) {
        std::uint32_t word = 0;
        std::size_t length = 0;
        for (; length < 4 && at + length < path.size(); ++length)
            word |= std::uint32_t(static_cast<unsigned char>(path[at + length] == '\\' ? '/' : path[at + length])) << (8 * length);
        const std::uint64_t mixed = ((0xFB8C4D96501ull * (word & 0xDFDFDFDFu)) >> 24) + 0x633D5F1ull * hash;
        if (length < 4) return mixed - 0xAE502812AA7333ull * (at + length);
        hash = mixed >> 61 ^ mixed;
    }
}

namespace detail {
template<class T>
T at(const std::vector<char>& data, std::size_t offset) {
    if (offset + sizeof(T) > data.size()) throw std::runtime_error("BSP record outside its lump");
    T value;
    std::memcpy(&value, data.data() + offset, sizeof(T));
    return value;
}
}

// Drawn world meshes of a Titanfall 2 (v37) or Apex Legends Season 3 (v47) BSP. `entities` is the text of any entity file that may hold the sky_camera.
inline Scene readScene(const std::string& path, const std::string& entities) {
    using detail::at;
    BspReader bsp(path);
    const unsigned version = bsp.header().version;
    const bool apex = version == 47;
    if ((version != 37 && !apex) || bsp.header().bigEndian)
        throw std::runtime_error("Streaming data is written for Titanfall 2 (v37) and Apex Season 3 (v47) BSPs only");
    const auto lump = [&](std::size_t i) { return bsp.readLump(i); };
    const auto points = lump(0x03), textures = lump(0x02), strings = lump(apex ? 0x0F : 0x2B), table = apex ? std::vector<char>() : lump(0x2C), meshes = lump(0x50), sorts = lump(0x52),
               indices = lump(0x4F), models = lump(0x0E);
    const std::array<std::vector<char>, 4> pools{lump(0x48), lump(0x49), lump(0x47), lump(0x4A)};
    const std::array<std::size_t, 4> strides = apex ? std::array<std::size_t, 4>{20, 32, 20, 24} : std::array<std::size_t, 4>{36, 44, 20, 28};
    Scene scene;
    scene.version = version;
    scene.mins = {at<float>(models, 0), at<float>(models, 4), at<float>(models, 8)};
    scene.maxs = {at<float>(models, 12), at<float>(models, 16), at<float>(models, 20)};
    std::map<std::string, int> known;
    const std::size_t meshCount = meshes.size() / 28;
    for (std::size_t m = 0; m < meshCount; ++m) {
        const auto first = at<std::uint32_t>(meshes, m * 28);
        const auto count = at<std::uint16_t>(meshes, m * 28 + 4);
        const auto sort = at<std::uint16_t>(meshes, m * 28 + 22);
        const auto flags = at<std::uint32_t>(meshes, m * 28 + 24);
        if (flags & 0x40000) continue;  // tool triggers are never drawn
        const auto texture = at<std::uint16_t>(sorts, sort * std::size_t{12});
        const auto base = at<std::int32_t>(sorts, sort * std::size_t{12} + 8);
        int material = -1;
        const std::size_t data = texture * std::size_t{apex ? 16u : 36u};
        if (!((flags | at<std::uint32_t>(textures, data + (apex ? 12 : 32))) & 0x6)) {
            const auto start = apex ? at<std::uint32_t>(textures, data) : at<std::uint32_t>(table, at<std::uint32_t>(textures, data + 12) * std::size_t{4});
            std::string name;
            for (std::size_t i = start; at<char>(strings, i); ++i) {
                const char c = strings[i];
                name += c == '\\' ? '/' : c >= 'A' && c <= 'Z' ? static_cast<char>(c + 32) : c;
            }
            const auto [it, added] = known.emplace(name, static_cast<int>(scene.materials.size()));
            if (added) scene.materials.push_back({name, assetGuid("material/" + name + (apex ? "_wldc.rpak" : "_wld.rpak"))});
            material = it->second;
        }
        const std::size_t kind = flags >> 9 & 3;
        for (std::size_t i = 0; i < count; ++i) {
            std::array<Vec, 3> p;
            std::array<std::array<float, 2>, 3> uv;
            for (std::size_t k = 0; k < 3; ++k) {
                const std::size_t vertex = (base + at<std::uint16_t>(indices, (first + i * 3 + k) * 2)) * strides[kind];
                const std::size_t position = at<std::uint32_t>(pools[kind], vertex) * std::size_t{12};
                p[k] = {at<float>(points, position), at<float>(points, position + 4), at<float>(points, position + 8)};
                uv[k] = {at<float>(pools[kind], vertex + 8), at<float>(pools[kind], vertex + 12)};
            }
            const float area = length(cross(p[1] - p[0], p[2] - p[0]));
            const float uvArea = std::abs((uv[1][0] - uv[0][0]) * (uv[2][1] - uv[0][1]) - (uv[1][1] - uv[0][1]) * (uv[2][0] - uv[0][0]));
            scene.triangles.push_back({p[0], p[1], p[2], area > 0 ? std::sqrt(uvArea / area) : 0, material, (flags & 0x30) != 0});
        }
    }
    // The 3D sky room: the origin of the first sky_camera.
    for (std::size_t open = entities.find('{'); open != std::string::npos; open = entities.find('{', open + 1)) {
        const std::string block = entities.substr(open, entities.find('}', open) - open);
        if (block.find("\"sky_camera\"") == std::string::npos) continue;
        const std::size_t key = block.find("\"origin\" \"");
        if (key == std::string::npos) continue;
        std::istringstream origin(block.substr(key + 10, block.find('"', key + 10) - key - 10));
        if (origin >> scene.skyCamera.x >> scene.skyCamera.y >> scene.skyCamera.z) scene.hasSkyRoom = true;
        break;
    }
    return scene;
}
}
