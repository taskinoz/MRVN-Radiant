// SPDX-License-Identifier: GPL-2.0-or-later
// Experimental streamed Apex client. See docs/respawn/RESPAWN_APEX_S31.md.
#include "../remap.h"
#include "../bspfile_abstract.h"
#include "../respawn/bsp_reader.h"
#include <climits>
#include <filesystem>
#include <fstream>

namespace {
using Bytes = std::vector<char>;

// Directory offsets describe a virtual monolithic image, in cooker order.
constexpr int order[] = {
    0x02,0x01,0x0e,0x0f,0x10,0x11,0x12,0x13,0x14,0x15,0x16,0x39,0x3b,
    0x6a,0x6b,0x6c,0x6d,0x6e,0x6f,0x70,0x71,0x72,0x73,0x74,0x75,0x76,0x77,
    0x25,0x27,0x78,0x79,0x7b,0x7c,0x7d,0x7e,0x7f,0x63,0x26,0x64,0x05,
    0x00,0x18,0x03,0x47,0x48,0x49,0x4a,0x4f,0x50,0x51,0x52,0x53,0x62,
    0x61,0x69,0x7a,0x1e,0x67,0x68,0x65,0x66,0x04,0x19,0x1a,0x1b,0x2a,
    0x2b,0x36,0x37,0x55,0x2c,0x2d,0x2e,0x2f,0x30,0x5f,0x60,0x23
};

void convert(int id, Bytes& data, size_t offset) {
    switch (id) {
    case R5_LUMP_GAME_LUMP: {
        ApexLegends::GameLumpHeader_t props;
        if (data.size() < sizeof(props)) throw std::runtime_error("Truncated static props");
        memcpy(&props, data.data(), sizeof(props));
        props.gameConst = 54u << 16;
        props.offset = uint32_t(offset + sizeof(props));
        memcpy(data.data(), &props, sizeof(props));
        break;
    }
    case R5_LUMP_CUBEMAPS: {
        // Preserve XYZ. The new fields are not RPak GUIDs. Default them to zero.
        if (data.size() % 16) throw std::runtime_error("Invalid cubemap stride");
        Bytes samples(data.size() / 16 * 24);
        for (size_t i = 0; i < data.size() / 16; ++i)
            memcpy(samples.data() + i * 24, data.data() + i * 16, 12);
        data.swap(samples);
        break;
    }
    case R5_LUMP_CSM_AABB_NODES:
    case R5_LUMP_CELL_AABB_NODES:
        if (data.size() % 32) throw std::runtime_error("Invalid AABB stride");
        for (size_t i = 15; i < data.size(); i += 16)
            data[i] &= 0x3f; // strip v47 flags from each little-endian child word
        break;
    case R5_LUMP_LIGHTPROBES:
        if (data.size() % 48) throw std::runtime_error("Invalid probe stride");
        for (size_t i = 0; i < data.size() / 48; ++i)
            memmove(data.data() + i * 44, data.data() + i * 48, 44);
        data.resize(data.size() / 48 * 44);
        break;
    }
}

void compactRTL(Bytes& data) {
    // Only the virtual length includes the trailing BC4 plane of each page.
    size_t src = 0, dst = 0;
    for (const auto& page : ApexLegends::Bsp::lightmapHeaders) {
        const size_t pixels = size_t(page.width) * page.height;
        const size_t bytes = pixels * 13 / 2;
        if (!pixels || pixels % 2 || bytes > data.size() - src)
            throw std::runtime_error("Invalid RTL page dimensions");
        memmove(data.data() + dst, data.data() + src, pixels * 6);
        src += bytes;
        dst += pixels * 6;
    }
    if (src != data.size()) throw std::runtime_error("RTL page count mismatch");
    data.resize(dst);
}

void writeFile(const std::string& path, const char *bytes, size_t length) {
    std::ofstream file(path, std::ios::binary);
    file.write(bytes, length);
    file.close();
    if (!file) throw std::runtime_error("Cannot write " + path);
}
} // namespace

void WriteR5Client54(const char *filename, const char *staging) {
    static_assert(sizeof(rbspHeader_t) == Respawn::HeaderSize);
    rbspHeader_t header = {{'r','B','S','P'}, 54 | (1 << 16), 30, 127, {}};
    size_t cursor = sizeof(header);
    std::vector<std::pair<std::string, std::string>> files;
    auto stage = [&](const std::string& path, const Bytes& data) {
        files.emplace_back(staging + path.substr(strlen(filename)), path);
        writeFile(files.back().first, data.data(), data.size());
    };
    try {
        {
            Respawn::BspReader input(staging);
            for (int id : order) {
                Bytes data;
                if (id == 0x2b)
                    data.resize(header.lumps[R5_LUMP_CUBEMAPS].length / 24 * 4);
                else if (input.header().lumps[id].length)
                    data = input.readLump(id, INT_MAX);
                // The cooker records the cursor even for empty arrays. The
                // two optional directory-only entries are absent when unused.
                if (data.empty()) {
                    if (id != 0x39 && id != 0x3b)
                        header.lumps[id].offset = int(cursor);
                    continue;
                }
                convert(id, data, cursor);
                if (cursor + data.size() > INT_MAX) throw std::runtime_error("Virtual BSP exceeds 2 GiB");
                header.lumps[id] = {int(cursor), int(data.size()), 0, 0};
                cursor += (data.size() + 3) & ~size_t(3);
                if (id == R5_LUMP_LIGHTMAP_DATA_REAL_TIME_LIGHTS) compactRTL(data);
                stage(Respawn::sidecarPath(filename, id, true, true), data);
            }
            for (int i = 0; i < 128; ++i) {
                if (i != R5_LUMP_PAKFILE && input.header().lumps[i].length && !header.lumps[i].length)
                    throw std::runtime_error("Unhandled lump " + std::to_string(i));
            }
            if (input.header().lumps[R5_LUMP_PAKFILE].length)
                stage(std::string(filename) + ".cubemaps.zip", input.readLump(R5_LUMP_PAKFILE, INT_MAX));
        }
        writeFile(staging, reinterpret_cast<const char*>(&header), sizeof(header));
        for (const auto& file : files)
            std::filesystem::rename(file.first, file.second);
        std::filesystem::rename(staging, filename);
        Sys_Printf("Experimental rBSP 54.1 client: %zu companion files\n", files.size());
    } catch (const std::exception& e) {
        for (const auto& file : files) std::remove(file.first.c_str());
        std::remove(staging);
        Error("Writing rBSP 54.1: %s", e.what());
    }
}
