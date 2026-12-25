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
    Apex Legends Lightmap Implementation

    This file implements lightmap generation for Apex Legends BSPs.
    
    Lightmap format (Type 1, uncompressed HDR):
    - 8 bytes per texel
    - Layout: Each texel stores HDR lighting data
    
    Process:
    1. SetupSurfaceLightmaps() - Allocate UV space for each lit surface
    2. ComputeLightmapLighting() - Ray trace from worldlights to compute lighting
    3. EmitLightmaps() - Encode to HDR format and write to BSP lumps
*/

#include "../remap.h"
#include "../bspfile_abstract.h"
#include "../hiprt_trace.h"
#include "apex_legends.h"
#include "../titanfall2/titanfall2.h"
#include "../respawn/lightbake.h"
#include <atomic>
#include <memory>
#include <algorithm>
#include <cmath>
#include <cfloat>
#include <climits>
#include <map>
#include <set>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <array>
#include <chrono>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

// Quintic smooth hermite interpolation (Perlin's smootherstep)
// Maps [0,1] → [0,1] with zero first and second derivatives at endpoints
// Used by VRAD for smooth light fade-to-zero at radius boundary
static inline float QuinticInterp(float t) {
    t = std::max(0.0f, std::min(1.0f, t));
    return t * t * t * (t * (t * 6.0f - 15.0f) + 10.0f);
}

// Compute light fade factor based on distance and radius
// Returns 1.0 inside the light's range, smoothly fades to 0.0 at radius
// When radius > 0 and we can derive d50 from quadratic_attn:
//   startFade = 0.75 * radius + 0.25 * d50
//   endFade = radius
// This matches VRAD's hard falloff behavior
static inline float ComputeLightFade(float dist, const WorldLight_t &light) {
    // LocalLightFalloff already reaches zero at the radius.
    return (light.radius > 0 && dist >= light.radius) ? 0.0f : 1.0f;
}

// Static point and spot lights (no WORLDLIGHT_FLAG_REALTIME) are baked into
// lightmaps and probe SH. Realtime lights are drawn by the engine through
// RTL slots (lump 0x69) and probe light references instead. This is the
// model verified in-game for Titanfall 2; in S3 tests, static lights given
// only RTL slots did not light surfaces with their colour or falloff.
static inline bool BakeLocalLight(const WorldLight_t &light) {
    return (light.flags & WORLDLIGHT_FLAG_REALTIME) == 0;
}

// Minimum distance clamp to prevent light intensity blowup at very close range
// VRAD uses dist = max(dist, 1.0) to cap attenuation denominator
static constexpr float MIN_LIGHT_DIST = 1.0f;

// Number of jittered sun rays for soft sun shadows (VRAD uses 30)
static constexpr int NUM_SOFT_SUN_RAYS = 16;

// Pre-compute a set of jittered sun ray directions for soft shadows.
// Uses a golden-angle spiral on a cone defined by sunAngularExtent.
// Returns the number of rays that face the normal (NdotL > 0).
static int BuildSoftSunRays(const Vector3 &sunDir, float angularExtent, const Vector3 &normal,
                            Vector3 *outDirs, float *outNdotLs, int maxRays) {
    // Build tangent frame from sunDir
    Vector3 up = (std::fabs(sunDir[2]) < 0.99f) ? Vector3(0, 0, 1) : Vector3(1, 0, 0);
    Vector3 tangent, bitangent;
    tangent = vector3_cross(up, sunDir);
    float tLen = vector3_length(tangent);
    if (tLen < 0.001f) {
        tangent = Vector3(1, 0, 0);
    } else {
        tangent = tangent * (1.0f / tLen);
    }
    bitangent = vector3_cross(sunDir, tangent);

    // Golden angle for good 2D distribution
    const float goldenAngle = 2.399963f; // 2*PI*(1 - 1/phi)
    int count = 0;
    for (int i = 0; i < maxRays; i++) {
        float angle = i * goldenAngle;
        // Radius: sqrt distribution for uniform disk area coverage
        float r = angularExtent * std::sqrt((i + 0.5f) / maxRays);
        float dx = std::cos(angle) * r;
        float dy = std::sin(angle) * r;
        Vector3 dir = sunDir + tangent * dx + bitangent * dy;
        float len = vector3_length(dir);
        if (len > 0.001f) dir = dir * (1.0f / len);

        float ndotl = vector3_dot(normal, dir);
        if (ndotl > 0) {
            outDirs[count] = dir;
            outNdotLs[count] = ndotl;
            count++;
        }
    }
    return count;
}

// Maximum lightmap page dimensions. Retail S0-S3 pages are 1024 texels wide
// with heights trimmed to the used rows (e.g. 1024x968, 1024x896), so pages
// are packed at 1024x1024 and trimmed by TrimLightmapPages().
constexpr uint16_t MAX_LIGHTMAP_WIDTH = 1024;
constexpr uint16_t MAX_LIGHTMAP_HEIGHT = 1024;
// Trimmed page heights are rounded up to this many rows (retail heights are
// multiples of 8).
constexpr int LIGHTMAP_HEIGHT_ALIGN = 8;

// Lightmap texel density (units per texel)
constexpr float LIGHTMAP_SAMPLE_SIZE = 16.0f;

// Minimum allocation size for lightmap rectangles
constexpr int MIN_LIGHTMAP_WIDTH = 4;
constexpr int MIN_LIGHTMAP_HEIGHT = 4;

// Radiosity settings
constexpr int RADIOSITY_BOUNCES = 4;        // Number of light bounces (0 = direct only)
constexpr float RADIOSITY_SCALE = 0.5f;     // Energy retention per bounce
constexpr int RADIOSITY_SAMPLES = 32;       // Hemisphere samples for indirect lighting

// Adaptive supersampling settings (from Source SDK vrad2 ComputeLightmapGradients/BuildSupersampleFaceLights)
constexpr int SUPERSAMPLE_PASSES = 2;                       // Max iterative refinement passes
constexpr float SUPERSAMPLE_GRADIENT_THRESHOLD = 0.0625f;   // Gradient threshold to trigger supersampling
constexpr int SUPERSAMPLE_GRID = 4;                         // 4x4 sub-sample grid per texel

// Ambient occlusion settings for indirect lightmap channel
constexpr int AO_HEMISPHERE_RAYS = 48;            // Hemisphere ray count for sky AO per texel
constexpr float AO_TRACE_DISTANCE = 2048.0f;     // Max trace distance for AO rays
constexpr float INDIRECT_AMBIENT_SCALE = 0.5f;   // Scale factor for sky ambient in indirect channel

// Light probe settings (adapted from Source SDK leaf_ambient_lighting.cpp)
constexpr int LIGHT_PROBE_GRID_SPACING = 256;   // Units between probes on grid
constexpr int LIGHT_PROBE_MIN_SPACING = 96;     // Minimum spacing (retail S3 nearest-neighbour median: 89 World's Edge, 192 Firing Range)
constexpr int LIGHT_PROBE_MAX_PER_AXIS = 64;    // Max probes per axis (prevent explosion)
constexpr int LIGHT_PROBE_MAX_COUNT = -1;       // Maximum total light probes (-1 = unlimited)
constexpr float LIGHT_PROBE_TRACE_DIST = 64000.0f;  // Ray trace distance


// =============================================================================
// SPHERICAL SAMPLING DIRECTIONS (from Source SDK anorms.h)
// 162 uniformly distributed directions for ambient cube sampling
// This provides much better coverage than 8 upward rays
// =============================================================================
constexpr int NUM_SPHERE_NORMALS = 162;

// Pre-computed uniformly distributed unit vectors over sphere (Fibonacci lattice)
static const Vector3 g_SphereNormals[NUM_SPHERE_NORMALS] = {
    // These are 162 uniformly distributed directions over the unit sphere
    // Generated using Fibonacci sphere distribution for optimal coverage
    {-0.525731f, 0.000000f, 0.850651f}, {-0.442863f, 0.238856f, 0.864188f},
    {-0.295242f, 0.000000f, 0.955423f}, {-0.309017f, 0.500000f, 0.809017f},
    {-0.162460f, 0.262866f, 0.951056f}, {0.000000f, 0.000000f, 1.000000f},
    {0.000000f, 0.850651f, 0.525731f}, {-0.147621f, 0.716567f, 0.681718f},
    {0.147621f, 0.716567f, 0.681718f}, {0.000000f, 0.525731f, 0.850651f},
    {0.309017f, 0.500000f, 0.809017f}, {0.525731f, 0.000000f, 0.850651f},
    {0.295242f, 0.000000f, 0.955423f}, {0.442863f, 0.238856f, 0.864188f},
    {0.162460f, 0.262866f, 0.951056f}, {-0.681718f, 0.147621f, 0.716567f},
    {-0.809017f, 0.309017f, 0.500000f}, {-0.587785f, 0.425325f, 0.688191f},
    {-0.850651f, 0.525731f, 0.000000f}, {-0.864188f, 0.442863f, 0.238856f},
    {-0.716567f, 0.681718f, 0.147621f}, {-0.688191f, 0.587785f, 0.425325f},
    {-0.500000f, 0.809017f, 0.309017f}, {-0.238856f, 0.864188f, 0.442863f},
    {-0.425325f, 0.688191f, 0.587785f}, {-0.716567f, 0.681718f, -0.147621f},
    {-0.500000f, 0.809017f, -0.309017f}, {-0.525731f, 0.850651f, 0.000000f},
    {0.000000f, 0.850651f, -0.525731f}, {-0.238856f, 0.864188f, -0.442863f},
    {0.000000f, 0.955423f, -0.295242f}, {-0.262866f, 0.951056f, -0.162460f},
    {0.000000f, 1.000000f, 0.000000f}, {0.000000f, 0.955423f, 0.295242f},
    {-0.262866f, 0.951056f, 0.162460f}, {0.238856f, 0.864188f, 0.442863f},
    {0.262866f, 0.951056f, 0.162460f}, {0.500000f, 0.809017f, 0.309017f},
    {0.238856f, 0.864188f, -0.442863f}, {0.262866f, 0.951056f, -0.162460f},
    {0.500000f, 0.809017f, -0.309017f}, {0.850651f, 0.525731f, 0.000000f},
    {0.716567f, 0.681718f, 0.147621f}, {0.716567f, 0.681718f, -0.147621f},
    {0.525731f, 0.850651f, 0.000000f}, {0.425325f, 0.688191f, 0.587785f},
    {0.864188f, 0.442863f, 0.238856f}, {0.688191f, 0.587785f, 0.425325f},
    {0.809017f, 0.309017f, 0.500000f}, {0.681718f, 0.147621f, 0.716567f},
    {0.587785f, 0.425325f, 0.688191f}, {0.955423f, 0.295242f, 0.000000f},
    {1.000000f, 0.000000f, 0.000000f}, {0.951056f, 0.162460f, 0.262866f},
    {0.850651f, -0.525731f, 0.000000f}, {0.955423f, -0.295242f, 0.000000f},
    {0.864188f, -0.442863f, 0.238856f}, {0.951056f, -0.162460f, 0.262866f},
    {0.809017f, -0.309017f, 0.500000f}, {0.681718f, -0.147621f, 0.716567f},
    {0.850651f, 0.000000f, 0.525731f}, {0.864188f, 0.442863f, -0.238856f},
    {0.809017f, 0.309017f, -0.500000f}, {0.951056f, 0.162460f, -0.262866f},
    {0.525731f, 0.000000f, -0.850651f}, {0.681718f, 0.147621f, -0.716567f},
    {0.681718f, -0.147621f, -0.716567f}, {0.850651f, 0.000000f, -0.525731f},
    {0.809017f, -0.309017f, -0.500000f}, {0.864188f, -0.442863f, -0.238856f},
    {0.951056f, -0.162460f, -0.262866f}, {0.147621f, 0.716567f, -0.681718f},
    {0.309017f, 0.500000f, -0.809017f}, {0.425325f, 0.688191f, -0.587785f},
    {0.442863f, 0.238856f, -0.864188f}, {0.587785f, 0.425325f, -0.688191f},
    {0.688191f, 0.587785f, -0.425325f}, {-0.147621f, 0.716567f, -0.681718f},
    {-0.309017f, 0.500000f, -0.809017f}, {0.000000f, 0.525731f, -0.850651f},
    {-0.525731f, 0.000000f, -0.850651f}, {-0.442863f, 0.238856f, -0.864188f},
    {-0.295242f, 0.000000f, -0.955423f}, {-0.162460f, 0.262866f, -0.951056f},
    {0.000000f, 0.000000f, -1.000000f}, {0.295242f, 0.000000f, -0.955423f},
    {0.162460f, 0.262866f, -0.951056f}, {-0.442863f, -0.238856f, -0.864188f},
    {-0.309017f, -0.500000f, -0.809017f}, {-0.162460f, -0.262866f, -0.951056f},
    {0.000000f, -0.850651f, -0.525731f}, {-0.147621f, -0.716567f, -0.681718f},
    {0.147621f, -0.716567f, -0.681718f}, {0.000000f, -0.525731f, -0.850651f},
    {0.309017f, -0.500000f, -0.809017f}, {0.442863f, -0.238856f, -0.864188f},
    {0.162460f, -0.262866f, -0.951056f}, {0.238856f, -0.864188f, -0.442863f},
    {0.500000f, -0.809017f, -0.309017f}, {0.425325f, -0.688191f, -0.587785f},
    {0.716567f, -0.681718f, -0.147621f}, {0.688191f, -0.587785f, -0.425325f},
    {0.587785f, -0.425325f, -0.688191f}, {0.000000f, -0.955423f, -0.295242f},
    {0.000000f, -1.000000f, 0.000000f}, {0.262866f, -0.951056f, -0.162460f},
    {0.000000f, -0.850651f, 0.525731f}, {0.000000f, -0.955423f, 0.295242f},
    {0.238856f, -0.864188f, 0.442863f}, {0.262866f, -0.951056f, 0.162460f},
    {0.500000f, -0.809017f, 0.309017f}, {0.716567f, -0.681718f, 0.147621f},
    {0.525731f, -0.850651f, 0.000000f}, {-0.238856f, -0.864188f, -0.442863f},
    {-0.500000f, -0.809017f, -0.309017f}, {-0.262866f, -0.951056f, -0.162460f},
    {-0.850651f, -0.525731f, 0.000000f}, {-0.716567f, -0.681718f, -0.147621f},
    {-0.716567f, -0.681718f, 0.147621f}, {-0.525731f, -0.850651f, 0.000000f},
    {-0.500000f, -0.809017f, 0.309017f}, {-0.238856f, -0.864188f, 0.442863f},
    {-0.262866f, -0.951056f, 0.162460f}, {-0.864188f, -0.442863f, 0.238856f},
    {-0.809017f, -0.309017f, 0.500000f}, {-0.688191f, -0.587785f, 0.425325f},
    {-0.681718f, -0.147621f, 0.716567f}, {-0.442863f, -0.238856f, 0.864188f},
    {-0.587785f, -0.425325f, 0.688191f}, {-0.309017f, -0.500000f, 0.809017f},
    {-0.147621f, -0.716567f, 0.681718f}, {-0.425325f, -0.688191f, 0.587785f},
    {0.147621f, -0.716567f, 0.681718f}, {0.309017f, -0.500000f, 0.809017f},
    {0.442863f, -0.238856f, 0.864188f}, {0.587785f, -0.425325f, 0.688191f},
    {0.688191f, -0.587785f, 0.425325f}, {0.864188f, -0.442863f, -0.238856f},
    {0.809017f, -0.309017f, -0.500000f}, {0.688191f, -0.587785f, -0.425325f},
    {-0.681718f, -0.147621f, -0.716567f}, {-0.864188f, -0.442863f, -0.238856f},
    {-0.809017f, -0.309017f, -0.500000f}, {-0.688191f, -0.587785f, -0.425325f},
    {-0.681718f, 0.147621f, -0.716567f}, {-0.850651f, 0.000000f, -0.525731f},
    {-0.587785f, -0.425325f, -0.688191f}, {-0.425325f, -0.688191f, -0.587785f},
    {-0.587785f, 0.425325f, -0.688191f}, {-0.425325f, 0.688191f, -0.587785f},
    {-0.955423f, 0.295242f, 0.000000f}, {-0.951056f, 0.162460f, 0.262866f},
    {-1.000000f, 0.000000f, 0.000000f}, {-0.850651f, 0.000000f, 0.525731f},
    {-0.955423f, -0.295242f, 0.000000f}, {-0.951056f, -0.162460f, 0.262866f},
    {-0.864188f, 0.442863f, -0.238856f}, {-0.951056f, 0.162460f, -0.262866f},
    {-0.809017f, 0.309017f, -0.500000f}, {-0.864188f, -0.442863f, -0.238856f},
    {-0.951056f, -0.162460f, -0.262866f}, {-0.809017f, -0.309017f, -0.500000f},
};

// 6 box directions for ambient cube (+X, -X, +Y, -Y, +Z, -Z)
static const Vector3 g_BoxDirections[6] = {
    {1.0f, 0.0f, 0.0f},   // +X
    {-1.0f, 0.0f, 0.0f},  // -X
    {0.0f, 1.0f, 0.0f},   // +Y
    {0.0f, -1.0f, 0.0f},  // -Y
    {0.0f, 0.0f, 1.0f},   // +Z
    {0.0f, 0.0f, -1.0f},  // -Z
};





// Global radiosity patch data
namespace RadiosityData {
    struct Patch_t {
        Vector3 origin;         // Center of patch
        Vector3 normal;         // Patch normal
        Vector3 reflectivity;   // Surface reflectivity (from texture)
        Vector3 totalLight;     // Accumulated direct + indirect light
        Vector3 directLight;    // Direct lighting only
        float area;             // Patch area in world units
        int meshIndex;          // Which mesh this patch belongs to
        int luxelIndex;         // Which luxel this is
    };
    
    std::vector<Patch_t> patches;
    bool initialized = false;
}


/*
    LightmapRect_t
    Represents a rectangular region in a lightmap atlas
*/
struct LightmapRect_t {
    int x, y;           // Position in atlas
    int width, height;  // Size in texels
    int pageIndex;      // Which lightmap page this is on
};


/*
    SurfaceLightmap_t
    Per-surface lightmap data during building
*/
struct SurfaceLightmap_t {
    int meshIndex;              // Mesh of the BSP (worldspawn's first, then each brush entity's)
    shaderInfo_t *shader = nullptr;
    LightmapRect_t rect;        // Allocated rectangle
    MinMax worldBounds;         // World-space bounds
    Plane3f plane;              // Surface plane
    Vector3 tangent;            // U direction in world space
    Vector3 bitangent;          // V direction in world space
    float uMin, uMax;           // Tangent-space U bounds (for proper UV normalization)
    float vMin, vMax;           // Tangent-space V bounds (for proper UV normalization)
    std::vector<Vector3> luxels;         // Per-texel direct lighting (RGB HDR)
    std::vector<Vector3> indirectLuxels;  // Per-texel indirect/ambient lighting (RGB HDR)
    // Curved charts: the real surface position and normal of every texel.
    // Empty for planar charts, whose texels lie on `plane`.
    std::vector<Vector3> texelPositions, texelNormals;
    bool curved = false;  // texture coordinates come from LightmapBuild::vertexUnwrap
};


// Global state for lightmap building
namespace LightmapBuild {
    std::vector<SurfaceLightmap_t> surfaces;
    std::vector<std::vector<bool>> atlasUsed;  // Per-page usage bitmap
    std::vector<std::vector<int>> vertexSurface;  // Per mesh: vertex index -> surfaces index (-1: none)
    std::vector<std::vector<Vector2>> vertexUnwrap;  // Per mesh: vertex chart coordinates (curved charts)
    int currentPage = 0;
    int pageRowHeight = 0;      // Current row height for simple packing
    int pageCursorX = 0;        // Current X position in row
    int pageCursorY = 0;        // Current Y position (row start)
}


/*
    InitLightmapAtlas
    Initialize a new lightmap atlas page with neutral base lighting.
    
    The engine applies emit_skyambient and emit_skylight dynamically from
    worldLights lump, so lightmaps should be neutral - not pre-baked with
    ambient color. This allows _ambient/_light changes in .ent files to
    take effect immediately in-game.
*/
static void InitLightmapAtlas() {
    ApexLegends::LightmapPage_t page;
    page.width = MAX_LIGHTMAP_WIDTH;
    page.height = MAX_LIGHTMAP_HEIGHT;
    
    // Initialize unallocated texels with neutral ambient values.
    // Official lightmaps use signed exponent byte 0 (multiplier 1.0x) for shadow/ambient.
    // Computed texels overwrite these; unallocated texels stay at neutral.
    // Engine requires non-zero lightmap data to enable lightmap rendering.
    size_t dataSize = page.width * page.height * 8;
    page.pixels.resize(dataSize);
    for (size_t i = 0; i < dataSize; i += 8) {
        // Direct light: neutral gray, signed exp=0 (byte 0, multiplier 1.0x)
        page.pixels[i + 0] = 128;
        page.pixels[i + 1] = 128;
        page.pixels[i + 2] = 128;
        page.pixels[i + 3] = 128;   // signed exp 0 -> 2^0 = 1.0
        // Indirect light: neutral tinted gray, signed exp=0
        page.pixels[i + 4] = 128;
        page.pixels[i + 5] = 128;
        page.pixels[i + 6] = 128;
        page.pixels[i + 7] = 128;   // signed exp 0 -> 2^0 = 1.0
    }
    ApexLegends::Bsp::lightmapPages.push_back(page);
    
    // Initialize usage bitmap
    std::vector<bool> used(MAX_LIGHTMAP_WIDTH * MAX_LIGHTMAP_HEIGHT, false);
    LightmapBuild::atlasUsed.push_back(used);
    
    LightmapBuild::pageCursorX = 0;
    LightmapBuild::pageCursorY = 0;
    LightmapBuild::pageRowHeight = 0;
}

/*
    AllocateLightmapRect
    Simple row-based packing algorithm
    Returns true if allocation succeeded
*/
static bool AllocateLightmapRect(int width, int height, LightmapRect_t &rect) {
    // Ensure we have at least one page
    if (ApexLegends::Bsp::lightmapPages.empty()) {
        InitLightmapAtlas();
    }
    
    // Try to fit in current row
    if (LightmapBuild::pageCursorX + width <= MAX_LIGHTMAP_WIDTH &&
        LightmapBuild::pageCursorY + height <= MAX_LIGHTMAP_HEIGHT) {
        
        rect.x = LightmapBuild::pageCursorX;
        rect.y = LightmapBuild::pageCursorY;
        rect.width = width;
        rect.height = height;
        rect.pageIndex = LightmapBuild::currentPage;
        
        LightmapBuild::pageCursorX += width;
        LightmapBuild::pageRowHeight = std::max(LightmapBuild::pageRowHeight, height);
        
        return true;
    }
    
    // Try to start a new row
    if (width <= MAX_LIGHTMAP_WIDTH &&
        LightmapBuild::pageCursorY + LightmapBuild::pageRowHeight + height <= MAX_LIGHTMAP_HEIGHT) {
        
        LightmapBuild::pageCursorY += LightmapBuild::pageRowHeight;
        LightmapBuild::pageCursorX = 0;
        LightmapBuild::pageRowHeight = 0;
        
        rect.x = 0;
        rect.y = LightmapBuild::pageCursorY;
        rect.width = width;
        rect.height = height;
        rect.pageIndex = LightmapBuild::currentPage;
        
        LightmapBuild::pageCursorX = width;
        LightmapBuild::pageRowHeight = height;
        
        return true;
    }
    
    // Need a new page
    LightmapBuild::currentPage++;
    InitLightmapAtlas();
    
    if (width > MAX_LIGHTMAP_WIDTH || height > MAX_LIGHTMAP_HEIGHT) {
        // Surface is too large - clamp it
        Sys_Warning("Surface too large for lightmap: %dx%d\n", width, height);
        width = std::min(width, (int)MAX_LIGHTMAP_WIDTH);
        height = std::min(height, (int)MAX_LIGHTMAP_HEIGHT);
    }
    
    rect.x = 0;
    rect.y = 0;
    rect.width = width;
    rect.height = height;
    rect.pageIndex = LightmapBuild::currentPage;
    
    LightmapBuild::pageCursorX = width;
    LightmapBuild::pageRowHeight = height;
    
    return true;
}


/*
    ComputeSurfaceBasis
    Compute tangent/bitangent vectors for a planar surface
*/
static void ComputeSurfaceBasis(const Plane3f &plane, Vector3 &tangent, Vector3 &bitangent) {
    Vector3 normal = plane.normal();
    
    // Choose an arbitrary vector not parallel to normal
    Vector3 up(0, 0, 1);
    if (std::abs(vector3_dot(normal, up)) > 0.9f) {
        up = Vector3(1, 0, 0);
    }
    
    // Compute tangent and bitangent
    tangent = vector3_normalised(vector3_cross(up, normal));
    bitangent = vector3_normalised(vector3_cross(normal, tangent));
}


/*
    Lightmap charts
    Shared::MakeMeshes merges every face with the same material into one mesh,
    so a mesh is usually many faces facing different ways. Each chart is a set
    of triangles that is mapped by one planar projection:
      1. triangles sharing a vertex index are one component (a brush winding,
         or a whole patch);
      2. coplanar components that touch are merged into one chart;
      3. a non-planar component (a curved patch) keeps one chart, projected
         along its area-weighted normal.
    Every vertex belongs to exactly one chart.
*/
struct LightmapChart_t {
    std::vector<uint32_t> vertices;
    MinMax  bounds;
    Plane3f plane;
    Vector3 origin, tangent, bitangent;
    float   uMin, uMax, vMin, vMax;
    bool    curved = false;
    std::vector<uint32_t> triangles;  // curved charts only
    std::vector<Vector2> unwrap;      // per vertex: chart coordinates
};

namespace {
struct DisjointSet {
    std::vector<uint32_t> parent;
    explicit DisjointSet(std::size_t n) : parent(n) { for (std::size_t i = 0; i < n; i++) parent[i] = static_cast<uint32_t>(i); }
    uint32_t find(uint32_t x) { while (parent[x] != x) { parent[x] = parent[parent[x]]; x = parent[x]; } return x; }
    void join(uint32_t a, uint32_t b) { a = find(a); b = find(b); if (a != b) parent[b] = a; }
};

int64_t QuantizeLM(float value, float step) {
    return static_cast<int64_t>(std::llround(value / step));
}
}

static std::vector<LightmapChart_t> BuildLightmapCharts(const Shared::Mesh_t &mesh) {
    const std::size_t triangleCount = mesh.triangles.size() / 3;
    DisjointSet components(triangleCount);
    {
        std::vector<int64_t> firstTriangle(mesh.vertices.size(), -1);
        for (std::size_t t = 0; t < triangleCount; t++) {
            for (int k = 0; k < 3; k++) {
                const uint16_t v = mesh.triangles[t * 3 + k];
                if (firstTriangle[v] < 0) firstTriangle[v] = static_cast<int64_t>(t);
                else components.join(static_cast<uint32_t>(firstTriangle[v]), static_cast<uint32_t>(t));
            }
        }
    }

    // Per component: area-weighted normal and planarity.
    struct Component { Vector3 normal{0, 0, 0}; Vector3 firstNormal{0, 0, 0}; Vector3 point{0, 0, 0}; bool planar = true; bool seeded = false; };
    std::map<uint32_t, Component> info;
    for (std::size_t t = 0; t < triangleCount; t++) {
        const Vector3 &a = mesh.vertices[mesh.triangles[t * 3 + 0]].xyz;
        const Vector3 &b = mesh.vertices[mesh.triangles[t * 3 + 1]].xyz;
        const Vector3 &c = mesh.vertices[mesh.triangles[t * 3 + 2]].xyz;
        const Vector3 cross = vector3_cross(b - a, c - a);
        const float length = vector3_length(cross);
        Component &comp = info[components.find(static_cast<uint32_t>(t))];
        if (length < 1e-6f) continue;
        const Vector3 n = cross / length;
        comp.normal += cross;
        if (!comp.seeded) {
            comp.firstNormal = n;
            comp.point = a;
            comp.seeded = true;
        } else if (vector3_dot(n, comp.firstNormal) < 0.9995f
                || std::fabs(vector3_dot(comp.firstNormal, a - comp.point)) > 0.25f) {
            comp.planar = false;
        }
    }

    // Merge coplanar components that share a vertex position.
    DisjointSet charts(triangleCount);
    for (std::size_t t = 0; t < triangleCount; t++) charts.join(components.find(static_cast<uint32_t>(t)), static_cast<uint32_t>(t));
    std::map<std::tuple<int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t>, uint32_t> touching;
    for (std::size_t t = 0; t < triangleCount; t++) {
        const uint32_t root = components.find(static_cast<uint32_t>(t));
        const Component &comp = info[root];
        if (!comp.planar || !comp.seeded) continue;
        const Vector3 n = comp.firstNormal;
        const int64_t nx = QuantizeLM(n.x(), 1e-3f), ny = QuantizeLM(n.y(), 1e-3f), nz = QuantizeLM(n.z(), 1e-3f);
        const int64_t d = QuantizeLM(vector3_dot(n, comp.point), 0.25f);
        for (int k = 0; k < 3; k++) {
            const Vector3 &p = mesh.vertices[mesh.triangles[t * 3 + k]].xyz;
            const auto key = std::make_tuple(nx, ny, nz, d,
                QuantizeLM(p.x(), 0.125f), QuantizeLM(p.y(), 0.125f), QuantizeLM(p.z(), 0.125f));
            auto [it, inserted] = touching.emplace(key, root);
            if (!inserted) charts.join(it->second, root);
        }
    }

    // Gather triangles per chart.
    std::map<uint32_t, std::vector<uint32_t>> chartTriangles;
    for (std::size_t t = 0; t < triangleCount; t++)
        chartTriangles[charts.find(static_cast<uint32_t>(t))].push_back(static_cast<uint32_t>(t));

    std::vector<LightmapChart_t> result;
    std::set<uint32_t> countedComponents;
    for (const auto &[root, triangles] : chartTriangles) {
        LightmapChart_t chart;
        Vector3 normal(0, 0, 0);
        countedComponents.clear();
        std::vector<bool> seen(mesh.vertices.size(), false);
        for (uint32_t t : triangles) {
            const uint32_t component = components.find(t);
            if (countedComponents.insert(component).second) normal += info[component].normal;
            for (int k = 0; k < 3; k++) {
                const uint16_t v = mesh.triangles[t * 3 + k];
                if (!seen[v]) { seen[v] = true; chart.vertices.push_back(v); chart.bounds.extend(mesh.vertices[v].xyz); }
            }
        }
        chart.curved = countedComponents.size() == 1 && !info[*countedComponents.begin()].planar;
        if (chart.curved) chart.triangles = triangles;
        if (vector3_length(normal) < 1e-6f) normal = Vector3(0, 0, 1);
        normal = vector3_normalised(normal);
        // Triangle winding does not say which side is the surface's front;
        // the authored vertex normals (brush side planes) do.
        Vector3 authored(0, 0, 0);
        for (uint32_t v : chart.vertices) authored += mesh.vertices[v].normal;
        if (vector3_dot(authored, normal) < 0.0f) normal = normal * -1.0f;
        // Plane through the chart's centroid (exact for planar charts).
        Vector3 centroid(0, 0, 0);
        for (uint32_t v : chart.vertices) centroid += mesh.vertices[v].xyz;
        centroid /= static_cast<float>(chart.vertices.size());
        chart.plane = Plane3f(normal, vector3_dot(normal, centroid));
        ComputeSurfaceBasis(chart.plane, chart.tangent, chart.bitangent);
        chart.origin = chart.bounds.mins - normal * (vector3_dot(normal, chart.bounds.mins) - chart.plane.dist());
        chart.uMin = chart.vMin = FLT_MAX;
        chart.uMax = chart.vMax = -FLT_MAX;
        // Patches carry an arc-length unwrap (Shared::MakeMeshes). Use it when no
        // triangle flips, so a strongly curved patch does not fold over itself.
        bool unwrapped = chart.curved;
        int orientation = 0;
        for (uint32_t t : chart.triangles) {
            const Shared::Vertex_t *corner[3];
            for (int k = 0; k < 3; k++) corner[k] = &mesh.vertices[mesh.triangles[t * 3 + k]];
            if (vector3_length(vector3_cross(corner[1]->xyz - corner[0]->xyz, corner[2]->xyz - corner[0]->xyz)) < 1e-4f) continue;
            const Vector2 a = corner[1]->lightmapUV - corner[0]->lightmapUV, b = corner[2]->lightmapUV - corner[0]->lightmapUV;
            const float area = a.x() * b.y() - a.y() * b.x();
            const int sign = area > 1e-6f ? 1 : area < -1e-6f ? -1 : 0;
            if (!sign || (orientation && sign != orientation)) unwrapped = false;
            orientation = sign;
        }
        for (uint32_t v : chart.vertices) {
            const Vector3 local = mesh.vertices[v].xyz - chart.origin;
            const float u = unwrapped ? mesh.vertices[v].lightmapUV.x() * Shared::luxelSize : vector3_dot(local, chart.tangent);
            const float w = unwrapped ? mesh.vertices[v].lightmapUV.y() * Shared::luxelSize : vector3_dot(local, chart.bitangent);
            if (chart.curved) chart.unwrap.push_back(Vector2(u, w));
            chart.uMin = std::min(chart.uMin, u); chart.uMax = std::max(chart.uMax, u);
            chart.vMin = std::min(chart.vMin, w); chart.vMax = std::max(chart.vMax, w);
        }
        result.push_back(std::move(chart));
    }
    return result;
}

/*
    RasterizeCurvedChart
    Real position and normal of every texel of a curved chart. Texels outside
    the triangles copy their nearest covered neighbour.
*/
static void RasterizeCurvedChart(const Shared::Mesh_t &mesh, const LightmapChart_t &chart, SurfaceLightmap_t &surf) {
    const int width = surf.rect.width, height = surf.rect.height;
    const std::size_t count = (std::size_t)width * height;
    surf.texelPositions.assign(count, Vector3(0, 0, 0));
    surf.texelNormals.assign(count, surf.plane.normal());
    std::vector<uint8_t> covered(count, 0);
    std::unordered_map<uint32_t, Vector2> texel;
    for (std::size_t i = 0; i < chart.vertices.size(); i++) {
        const float u = surf.uMax > surf.uMin ? (chart.unwrap[i].x() - surf.uMin) / (surf.uMax - surf.uMin) : 0.0f;
        const float v = surf.vMax > surf.vMin ? (chart.unwrap[i].y() - surf.vMin) / (surf.vMax - surf.vMin) : 0.0f;
        texel[chart.vertices[i]] = Vector2(u * (width - 1), v * (height - 1));
    }
    for (uint32_t t : chart.triangles) {
        const uint32_t index[3] = {mesh.triangles[t * 3], mesh.triangles[t * 3 + 1], mesh.triangles[t * 3 + 2]};
        const Vector2 a = texel[index[0]], b = texel[index[1]], c = texel[index[2]];
        const double area = double(b.x() - a.x()) * (c.y() - a.y()) - double(b.y() - a.y()) * (c.x() - a.x());
        if (std::fabs(area) < 1e-9) continue;
        const int x0 = std::max(0, (int)std::floor(std::min({a.x(), b.x(), c.x()}))), x1 = std::min(width - 1, (int)std::ceil(std::max({a.x(), b.x(), c.x()})));
        const int y0 = std::max(0, (int)std::floor(std::min({a.y(), b.y(), c.y()}))), y1 = std::min(height - 1, (int)std::ceil(std::max({a.y(), b.y(), c.y()})));
        for (int y = y0; y <= y1; y++) {
            for (int x = x0; x <= x1; x++) {
                const std::size_t i = (std::size_t)y * width + x;
                if (covered[i]) continue;
                const double w1 = ((x - a.x()) * double(c.y() - a.y()) - (y - a.y()) * double(c.x() - a.x())) / area;
                const double w2 = (double(b.x() - a.x()) * (y - a.y()) - double(b.y() - a.y()) * (x - a.x())) / area;
                const double w0 = 1.0 - w1 - w2;
                if (std::min({w0, w1, w2}) < -1e-3) continue;
                const Shared::Vertex_t &p = mesh.vertices[index[0]], &q = mesh.vertices[index[1]], &r = mesh.vertices[index[2]];
                surf.texelPositions[i] = p.xyz * float(w0) + q.xyz * float(w1) + r.xyz * float(w2);
                const Vector3 normal = p.normal * float(w0) + q.normal * float(w1) + r.normal * float(w2);
                if (vector3_length(normal) > 1e-4f) surf.texelNormals[i] = vector3_normalised(normal);
                covered[i] = 1;
            }
        }
    }
    std::vector<std::size_t> queue;
    for (std::size_t i = 0; i < count; i++)
        if (covered[i]) queue.push_back(i);
    if (queue.empty()) {  // smaller than a texel: use the fitted plane
        surf.texelPositions.clear();
        surf.texelNormals.clear();
        return;
    }
    for (std::size_t head = 0; head < queue.size(); head++) {
        const std::size_t i = queue[head];
        const int x = int(i % width), y = int(i / width);
        for (const auto &step : {std::array<int, 2>{1, 0}, {-1, 0}, {0, 1}, {0, -1}}) {
            const int xx = x + step[0], yy = y + step[1];
            if (xx < 0 || yy < 0 || xx >= width || yy >= height) continue;
            const std::size_t j = (std::size_t)yy * width + xx;
            if (covered[j]) continue;
            covered[j] = 1;
            surf.texelPositions[j] = surf.texelPositions[i];
            surf.texelNormals[j] = surf.texelNormals[i];
            queue.push_back(j);
        }
    }
}

/*
    Row-packer dry runs used to keep all of a mesh's charts on one page.
*/
static bool ChartsFit(const std::vector<std::pair<int, int>> &sizes, int x, int y, int rowHeight) {
    for (const auto &[width, height] : sizes) {
        if (width > MAX_LIGHTMAP_WIDTH || height > MAX_LIGHTMAP_HEIGHT) return false;
        if (x + width <= MAX_LIGHTMAP_WIDTH && y + height <= MAX_LIGHTMAP_HEIGHT) {
            x += width;
            rowHeight = std::max(rowHeight, height);
        } else if (y + rowHeight + height <= MAX_LIGHTMAP_HEIGHT) {
            y += rowHeight;
            x = width;
            rowHeight = height;
        } else {
            return false;
        }
    }
    return true;
}

static bool ChartsFitCurrentPage(const std::vector<std::pair<int, int>> &sizes) {
    if (ApexLegends::Bsp::lightmapPages.empty()) return false;
    return ChartsFit(sizes, LightmapBuild::pageCursorX, LightmapBuild::pageCursorY, LightmapBuild::pageRowHeight);
}

static bool ChartsFitEmptyPage(const std::vector<std::pair<int, int>> &sizes) {
    return ChartsFit(sizes, 0, 0, 0);
}


/*
    TrimLightmapPages
    Cut each page down to the rows its surfaces use, rounded up to
    LIGHTMAP_HEIGHT_ALIGN. Must run before any lightmap UV is computed,
    since UVs are normalized by the final page size.
*/
static void TrimLightmapPages() {
    std::vector<int> usedHeight(ApexLegends::Bsp::lightmapPages.size(), 0);
    for (const SurfaceLightmap_t &surf : LightmapBuild::surfaces) {
        int &height = usedHeight[surf.rect.pageIndex];
        height = std::max(height, surf.rect.y + surf.rect.height);
    }
    for (size_t i = 0; i < ApexLegends::Bsp::lightmapPages.size(); i++) {
        ApexLegends::LightmapPage_t &page = ApexLegends::Bsp::lightmapPages[i];
        int height = std::max(usedHeight[i], LIGHTMAP_HEIGHT_ALIGN);
        height = (height + LIGHTMAP_HEIGHT_ALIGN - 1) / LIGHTMAP_HEIGHT_ALIGN * LIGHTMAP_HEIGHT_ALIGN;
        height = std::min(height, (int)page.height);
        page.height = static_cast<uint16_t>(height);
        page.pixels.resize((size_t)page.width * page.height * 8);
        LightmapBuild::atlasUsed[i].resize((size_t)page.width * page.height);
    }
}


/*
    SetupSurfaceLightmaps
    Allocate lightmap space for each lit surface and compute UV mappings

    Takes Shared::meshes of one model. Models are passed in BSP order: the first call
    starts over, the last one trims the pages, after which UVs can be computed.
*/
void ApexLegends::SetupSurfaceLightmaps(bool first, bool last) {
    static int litSurfaces, reducedMeshes;
    if (first) {
        litSurfaces = reducedMeshes = 0;
        LightmapBuild::surfaces.clear();
        LightmapBuild::atlasUsed.clear();
        LightmapBuild::vertexSurface.clear();
        LightmapBuild::vertexUnwrap.clear();
        ApexLegends::Bsp::lightmapPages.clear();
        LightmapBuild::currentPage = 0;
        LightmapBuild::pageCursorX = 0;
        LightmapBuild::pageCursorY = 0;
        LightmapBuild::pageRowHeight = 0;
    }
    const std::size_t firstMesh = LightmapBuild::vertexSurface.size();
    LightmapBuild::vertexSurface.resize(firstMesh + Shared::meshes.size());
    LightmapBuild::vertexUnwrap.resize(firstMesh + Shared::meshes.size());

    for (std::size_t meshIndex = firstMesh; meshIndex < firstMesh + Shared::meshes.size(); meshIndex++) {
        const Shared::Mesh_t &mesh = Shared::meshes[meshIndex - firstMesh];
        // Only process lit surfaces (LIT_BUMP vertex type)
        if (!CHECK_FLAG(mesh.shaderInfo->surfaceFlags, S_VERTEX_LIT_BUMP) || mesh.triangles.size() < 3) {
            continue;
        }

        std::vector<LightmapChart_t> charts = BuildLightmapCharts(mesh);
        if (charts.empty()) {
            continue;
        }
        // Shelf packing in face order wastes whole rows on voxel maps: one tall
        // chart can strand hundreds of short charts beside it. Pack tallest
        // first, preserving order for ties and all chart/vertex associations.
        // Preserve the existing layout at the default density. Coarser bakes
        // opt into the large-map packing path together with their density.
        if (Shared::luxelSize > LIGHTMAP_SAMPLE_SIZE) {
            std::stable_sort(charts.begin(), charts.end(), [](const LightmapChart_t &a, const LightmapChart_t &b) {
                return a.vMax - a.vMin > b.vMax - b.vMin;
            });
        }

        // A mesh record has one lightmap page, so all of its charts must be
        // packed onto the same page. Halve the density until they fit.
        // Use the same worldspawn density as mesh UVs. A fixed 16-unit bake
        // silently defeats _remap_luxelsize on large imported maps, producing
        // multi-gigabyte atlases even when the author requests a coarser bake.
        float sampleSize = Shared::luxelSize;
        std::vector<std::pair<int, int>> sizes;
        for (int attempt = 0; ; attempt++) {
            sizes.clear();
            for (const LightmapChart_t &chart : charts) {
                sizes.emplace_back(
                    std::max(MIN_LIGHTMAP_WIDTH,  (int)std::ceil((chart.uMax - chart.uMin) / sampleSize) + 1),
                    std::max(MIN_LIGHTMAP_HEIGHT, (int)std::ceil((chart.vMax - chart.vMin) / sampleSize) + 1));
            }
            if (ChartsFitCurrentPage(sizes)) {
                break;
            }
            if (ChartsFitEmptyPage(sizes)) {
                if (!ApexLegends::Bsp::lightmapPages.empty()) {
                    LightmapBuild::currentPage++;
                }
                InitLightmapAtlas();
                break;
            }
            sampleSize *= 2.0f;
            if (attempt == 0) {
                reducedMeshes++;
            }
        }

        LightmapBuild::vertexSurface[meshIndex].assign(mesh.vertices.size(), -1);
        for (std::size_t c = 0; c < charts.size(); c++) {
            const LightmapChart_t &chart = charts[c];
            LightmapRect_t rect;
            AllocateLightmapRect(sizes[c].first, sizes[c].second, rect);

            SurfaceLightmap_t surfLM;
            surfLM.meshIndex = static_cast<int>(meshIndex);
            surfLM.shader = mesh.shaderInfo;
            surfLM.rect = rect;
            // worldBounds.mins is the projection origin used to map texels back
            // to world space, so it must lie on the chart's plane.
            surfLM.worldBounds = chart.bounds;
            surfLM.worldBounds.mins = chart.origin;
            surfLM.plane = chart.plane;
            surfLM.tangent = chart.tangent;
            surfLM.bitangent = chart.bitangent;
            surfLM.uMin = chart.uMin;
            surfLM.uMax = chart.uMax;
            surfLM.vMin = chart.vMin;
            surfLM.vMax = chart.vMax;
            surfLM.luxels.resize(rect.width * rect.height, Vector3(0, 0, 0));
            surfLM.indirectLuxels.resize(rect.width * rect.height, Vector3(0, 0, 0));

            const int surfaceIndex = static_cast<int>(LightmapBuild::surfaces.size());
            for (uint32_t vertex : chart.vertices) {
                LightmapBuild::vertexSurface[meshIndex][vertex] = surfaceIndex;
            }
            if (chart.curved) {
                auto &unwrap = LightmapBuild::vertexUnwrap[meshIndex];
                unwrap.resize(mesh.vertices.size(), Vector2(0, 0));
                for (std::size_t i = 0; i < chart.vertices.size(); i++) unwrap[chart.vertices[i]] = chart.unwrap[i];
                surfLM.curved = true;
                RasterizeCurvedChart(mesh, chart, surfLM);
            }
            LightmapBuild::surfaces.push_back(std::move(surfLM));
            litSurfaces++;
        }
    }

    if (!last) return;
    TrimLightmapPages();

    if (litSurfaces > 0) {
        Sys_Printf("  %d lit surfaces (lightmap charts)\n", litSurfaces);
        Sys_Printf("  %d lightmap pages\n", (int)ApexLegends::Bsp::lightmapPages.size());
        if (reducedMeshes > 0) {
            Sys_Printf("  %d meshes used a coarser lightmap density to fit one page\n", reducedMeshes);
        }
    }
}


// =============================================================================
// RADIOSITY / BOUNCE LIGHTING
// Compute indirect illumination from light bouncing off surfaces
// =============================================================================

/*
    InitRadiosityPatches
    Create patches from all lightmap luxels for radiosity computation.
    Now uses actual texture colors for surface reflectivity to enable color bleeding.
*/
static void InitRadiosityPatches() {
    if (RadiosityData::initialized) return;
    
    RadiosityData::patches.clear();
    
    for (const SurfaceLightmap_t &surf : LightmapBuild::surfaces) {
        struct { const shaderInfo_t *shaderInfo; } mesh{surf.shader};
        
        // Get surface reflectivity from texture colors for accurate color bleeding
        Vector3 reflectivity(0.5f, 0.5f, 0.5f);  // Default 50% neutral reflectance
        if (mesh.shaderInfo) {
            // Try to get average color from the shader's texture image
            if (mesh.shaderInfo->averageColor[0] > 0 || 
                mesh.shaderInfo->averageColor[1] > 0 || 
                mesh.shaderInfo->averageColor[2] > 0) {
                // Convert from 0-255 to 0-1 range, clamp to reasonable reflectivity
                reflectivity[0] = std::min(0.9f, mesh.shaderInfo->averageColor[0] / 255.0f);
                reflectivity[1] = std::min(0.9f, mesh.shaderInfo->averageColor[1] / 255.0f);
                reflectivity[2] = std::min(0.9f, mesh.shaderInfo->averageColor[2] / 255.0f);
            } else if (mesh.shaderInfo->color[0] > 0 || 
                       mesh.shaderInfo->color[1] > 0 || 
                       mesh.shaderInfo->color[2] > 0) {
                // Use shader's explicit color as fallback
                reflectivity = mesh.shaderInfo->color;
                // Clamp to valid reflectivity range
                reflectivity[0] = std::min(0.9f, std::max(0.1f, reflectivity[0]));
                reflectivity[1] = std::min(0.9f, std::max(0.1f, reflectivity[1]));
                reflectivity[2] = std::min(0.9f, std::max(0.1f, reflectivity[2]));
            }
        }
        
        for (int y = 0; y < surf.rect.height; y++) {
            for (int x = 0; x < surf.rect.width; x++) {
                RadiosityData::Patch_t patch;
                
                // Compute world position from texel coordinates
                // Normalize texel to [0,1] within the rect, then map to tangent-space bounds
                float normalizedU = (surf.rect.width > 1) ? (float)x / (surf.rect.width - 1) : 0.5f;
                float normalizedV = (surf.rect.height > 1) ? (float)y / (surf.rect.height - 1) : 0.5f;
                float localU = surf.uMin + normalizedU * (surf.uMax - surf.uMin);
                float localV = surf.vMin + normalizedV * (surf.vMax - surf.vMin);
                patch.origin = surf.worldBounds.mins 
                    + surf.tangent * localU 
                    + surf.bitangent * localV
                    + surf.plane.normal() * 0.1f;
                
                patch.normal = surf.plane.normal();
                patch.reflectivity = reflectivity;
                patch.totalLight = Vector3(0, 0, 0);
                patch.directLight = Vector3(0, 0, 0);
                patch.area = Shared::luxelSize * Shared::luxelSize;
                patch.meshIndex = surf.meshIndex;
                patch.luxelIndex = y * surf.rect.width + x;
                
                // For more accurate results, sample texture at this specific luxel position
                // This allows per-texel color variation for detailed color bleeding
                if (mesh.shaderInfo && mesh.shaderInfo->shaderImage && 
                    mesh.shaderInfo->shaderImage->pixels &&
                    mesh.shaderInfo->shaderImage->width > 0 && 
                    mesh.shaderInfo->shaderImage->height > 0) {
                    
                    // Calculate UV at this patch position
                    // Use mesh vertices to find approximate UV for this world position
                    // For now, sample at a normalized UV based on surface position
                    Vector2 texelUV;
                    texelUV[0] = normalizedU;
                    texelUV[1] = normalizedV;
                    
                    Color4f texColor;
                    if (RadSampleImage(mesh.shaderInfo->shaderImage->pixels,
                                      mesh.shaderInfo->shaderImage->width,
                                      mesh.shaderInfo->shaderImage->height,
                                      texelUV, texColor)) {
                        // Use texture color as reflectivity
                        patch.reflectivity[0] = std::min(0.9f, texColor[0] / 255.0f);
                        patch.reflectivity[1] = std::min(0.9f, texColor[1] / 255.0f);
                        patch.reflectivity[2] = std::min(0.9f, texColor[2] / 255.0f);
                    }
                }
                
                RadiosityData::patches.push_back(patch);
            }
        }
    }
    
    RadiosityData::initialized = true;
}


/*
    ComputeFormFactor
    Compute the form factor between two patches (simplified)
    This is the fraction of energy leaving patch A that reaches patch B
*/
static float ComputeFormFactor(const RadiosityData::Patch_t &from, 
                               const RadiosityData::Patch_t &to) {
    Vector3 delta = to.origin - from.origin;
    float distSq = vector3_dot(delta, delta);
    
    if (distSq < 1.0f) return 0.0f;
    
    float dist = std::sqrt(distSq);
    Vector3 dir = delta / dist;
    
    // Cosine of angle from sender
    float cosFrom = vector3_dot(from.normal, dir);
    if (cosFrom <= 0) return 0.0f;
    
    // Cosine of angle to receiver
    float cosTo = vector3_dot(to.normal, -dir);
    if (cosTo <= 0) return 0.0f;
    
    // Form factor: (cos_a * cos_b * area) / (pi * r^2)
    float ff = (cosFrom * cosTo * to.area) / (M_PI * distSq);
    
    return std::min(1.0f, ff);
}

// Forward declaration for TraceRayAgainstMeshes (defined later in file)
static bool TraceRayAgainstMeshes(const Vector3 &origin, const Vector3 &dir, float maxDist);


/*
    GatherRadiosityLight
    Gather indirect light from surrounding patches (one bounce iteration)
*/
static void GatherRadiosityLight(int bounceNum) {
    if (RadiosityData::patches.empty()) return;
    
    Sys_Printf("  Radiosity bounce %d (%zu patches)...\n", bounceNum, RadiosityData::patches.size());
    
    // Store incoming light for this bounce
    std::vector<Vector3> incomingLight(RadiosityData::patches.size(), Vector3(0, 0, 0));
    
    // For each receiving patch
    for (size_t i = 0; i < RadiosityData::patches.size(); i++) {
        RadiosityData::Patch_t &receiver = RadiosityData::patches[i];
        Vector3 gathered(0, 0, 0);
        
        // Sample a subset of sender patches (for performance)
        int sampleStep = std::max(1, static_cast<int>(RadiosityData::patches.size() / RADIOSITY_SAMPLES));
        
        for (size_t j = 0; j < RadiosityData::patches.size(); j += sampleStep) {
            if (i == j) continue;
            
            const RadiosityData::Patch_t &sender = RadiosityData::patches[j];
            
            // Skip if sender has no light to give
            float senderEnergy = sender.totalLight.x() + sender.totalLight.y() + sender.totalLight.z();
            if (senderEnergy < 0.001f) continue;
            
            float ff = ComputeFormFactor(receiver, sender);
            if (ff < 0.0001f) continue;
            
            // Optional: visibility check (expensive but more accurate)
            // For performance, we skip this for most samples
            if ((i + j) % 8 == 0) {
                Vector3 dir = vector3_normalised(sender.origin - receiver.origin);
                float dist = vector3_length(sender.origin - receiver.origin);
                if (TraceRayAgainstMeshes(receiver.origin, dir, dist - 1.0f)) {
                    continue;  // Blocked
                }
            }
            
            // Gather light from sender, modulated by sender's reflectivity
            Vector3 contribution;
            contribution[0] = sender.totalLight[0] * sender.reflectivity[0] * ff;
            contribution[1] = sender.totalLight[1] * sender.reflectivity[1] * ff;
            contribution[2] = sender.totalLight[2] * sender.reflectivity[2] * ff;
            
            gathered = gathered + contribution * static_cast<float>(sampleStep);
        }
        
        incomingLight[i] = gathered * RADIOSITY_SCALE;
    }
    
    // Apply gathered light to patches
    for (size_t i = 0; i < RadiosityData::patches.size(); i++) {
        RadiosityData::patches[i].totalLight = RadiosityData::patches[i].totalLight + incomingLight[i];
    }
}


// Forward declarations for sky environment (defined later with light probe code)
struct SkyEnvironment {
    Vector3 ambientColor;     // Normalized ambient color (0-1)
    float ambientIntensity;   // Ambient brightness (HDR scale)
    Vector3 sunDir;
    Vector3 sunColor;
    float sunIntensity;
    float sunAngularExtent;   // sin(SunSpreadAngle) for soft sun shadows (0 = hard)
    bool valid;
};
static SkyEnvironment GetSkyEnvironment(std::size_t slot = 0);
static void LogSkyEnvironment(const SkyEnvironment &sky);


// =============================================================================
// ADAPTIVE SUPERSAMPLING (adapted from Source SDK vrad2/lightmap.cpp)
// ComputeLightmapGradients / BuildSupersampleFaceLights
// =============================================================================

/*
    TexelLighting_t
    Result of lighting computation at a single point.
*/
struct TexelLighting_t {
    Vector3 direct;
    Vector3 indirect;
};

/*
    ComputeLightingAtPoint
    Compute direct and indirect lighting at an arbitrary world position.
    Extracted from the per-texel loop to enable reuse during supersampling.
*/
static TexelLighting_t ComputeLightingAtPoint(const Vector3 &worldPos, const Vector3 &sampleNormal,
                                              const SkyEnvironment &sky) {
    TexelLighting_t result;
    result.direct = Vector3(0, 0, 0);
    result.indirect = Vector3(1, 1, 1);  // Default: full ambient (1.0 = no occlusion)

    Vector3 directLight(0, 0, 0);
    float aoFactor = 1.0f;

    // Sun: trace shadow ray(s) — soft shadows when SunSpreadAngle > 0
    if (sky.valid) {
        Vector3 sunDir = sky.sunDir * -1.0f;
        if (sky.sunAngularExtent > 0.0f) {
            // Soft sun: multiple jittered rays
            Vector3 softDirs[NUM_SOFT_SUN_RAYS];
            float softNdotLs[NUM_SOFT_SUN_RAYS];
            int numRays = BuildSoftSunRays(sunDir, sky.sunAngularExtent, sampleNormal,
                                           softDirs, softNdotLs, NUM_SOFT_SUN_RAYS);
            if (numRays > 0) {
                float totalContrib = 0.0f;
                Vector3 totalSun(0, 0, 0);
                for (int r = 0; r < numRays; r++) {
                    if (!TraceRayAgainstMeshes(worldPos, softDirs[r], 65536.0f)) {
                        totalSun = totalSun + sky.sunColor * (softNdotLs[r] * sky.sunIntensity);
                        totalContrib += 1.0f;
                    }
                }
                if (totalContrib > 0.0f) {
                    directLight = directLight + totalSun * (1.0f / numRays);
                }
            }
        } else {
            // Hard sun: single ray
            float sunNdotL = vector3_dot(sampleNormal, sunDir);
            if (sunNdotL > 0) {
                if (!TraceRayAgainstMeshes(worldPos, sunDir, 65536.0f)) {
                    directLight = directLight + sky.sunColor * (sunNdotL * sky.sunIntensity);
                }
            }
        }
    }

    // Static point/spot lights with shadow rays
    for (const WorldLight_t &light : ApexLegends::Bsp::worldLights) {
        if (light.type == emit_skyambient || light.type == emit_skylight) continue;
        if (!BakeLocalLight(light)) continue;

        Vector3 lightPos(light.origin[0], light.origin[1], light.origin[2]);
        Vector3 toLight = lightPos - worldPos;
        float dist = vector3_length(toLight);
        if (dist < 0.001f) continue;

        // Smooth fade at radius boundary (VRAD quintic smoothstep)
        float fadeFactor = ComputeLightFade(dist, light);
        if (fadeFactor <= 0.0f) continue;

        // Clamp distance for attenuation evaluation to prevent blowup at close range
        float evalDist = std::max(dist, MIN_LIGHT_DIST);

        if (light.type == emit_point) {
            Vector3 lightDir = toLight / dist;
            float NdotL = vector3_dot(sampleNormal, lightDir);
            if (NdotL > 0) {
                if (TraceRayAgainstMeshes(worldPos, lightDir, dist - 1.0f)) continue;

                float atten = ApexLegends::LocalLightFalloff(light, evalDist);
                directLight = directLight + light.intensity * NdotL * atten * fadeFactor;
            }
        } else if (light.type == emit_spotlight) {
            Vector3 lightDir = toLight / dist;
            float NdotL = vector3_dot(sampleNormal, lightDir);
            if (NdotL > 0) {
                float spotDot = vector3_dot(-lightDir, light.normal);
                if (spotDot > light.stopdot2) {
                    if (TraceRayAgainstMeshes(worldPos, lightDir, dist - 1.0f)) continue;

                    // Cone falloff: interpolate between inner and outer cone
                    float spotAtten = 1.0f;
                    if (spotDot < light.stopdot) {
                        spotAtten = (spotDot - light.stopdot2) / (light.stopdot - light.stopdot2);
                        if (spotAtten > 0 && light.exponent != 0.0f && light.exponent != 1.0f)
                            spotAtten = std::pow(spotAtten, light.exponent);
                    }
                    // Distance attenuation (same formula as point lights)
                    float distAtten = ApexLegends::LocalLightFalloff(light, evalDist);
                    // Multiply by direction cosine (angular distribution)
                    directLight = directLight + light.intensity * NdotL * spotAtten * distAtten * spotDot * fadeFactor;
                }
            }
        }
    }

    // AO: hemisphere ray tracing for ambient occlusion
    if (sky.valid) {
        int hemiRays = 0;
        int unoccluded = 0;
        int step = std::max(1, NUM_SPHERE_NORMALS / AO_HEMISPHERE_RAYS);
        for (int i = 0; i < NUM_SPHERE_NORMALS; i += step) {
            float cosTheta = vector3_dot(g_SphereNormals[i], sampleNormal);
            if (cosTheta <= 0) continue;
            hemiRays++;
            if (!TraceRayAgainstMeshes(worldPos, g_SphereNormals[i], AO_TRACE_DISTANCE)) {
                unoccluded++;
            }
        }
        aoFactor = (hemiRays > 0) ? (float)unoccluded / hemiRays : 1.0f;
        aoFactor = std::pow(aoFactor, 1.5f);
    }

    // Direct channel: sun + point/spot lights + ambient fill (AO-modulated)
    // Values at worldlight scale (intensity/255) for correct encoding
    Vector3 ambientFill = sky.ambientColor * (sky.ambientIntensity * aoFactor);
    result.direct = directLight + ambientFill;

    // Indirect channel: neutral gray modulated by AO (matching official data)
    // Official lightmaps show flat (127,127,127,exp=0) = 0.498 across all texels
    result.indirect = Vector3(0.5f, 0.5f, 0.5f) * aoFactor;

    return result;
}

/*
    ComputeTexelWorldPos
    Compute world-space position for a (potentially sub-texel) coordinate.
*/
static Vector3 TexelNormal(const SurfaceLightmap_t &surf, int x, int y) {
    return surf.texelNormals.empty() ? surf.plane.normal() : surf.texelNormals[(std::size_t)y * surf.rect.width + x];
}

static Vector3 ComputeTexelWorldPos(const SurfaceLightmap_t &surf, float texelX, float texelY) {
    if (!surf.texelPositions.empty()) {
        const int width = surf.rect.width, height = surf.rect.height;
        const float x = std::clamp(texelX, 0.0f, float(width - 1)), y = std::clamp(texelY, 0.0f, float(height - 1));
        const int x0 = int(x), y0 = int(y), x1 = std::min(x0 + 1, width - 1), y1 = std::min(y0 + 1, height - 1);
        const float fx = x - x0, fy = y - y0;
        const auto blend = [&](const std::vector<Vector3> &v) {
            return (v[(std::size_t)y0 * width + x0] * (1 - fx) + v[(std::size_t)y0 * width + x1] * fx) * (1 - fy)
                 + (v[(std::size_t)y1 * width + x0] * (1 - fx) + v[(std::size_t)y1 * width + x1] * fx) * fy;
        };
        return blend(surf.texelPositions) + TexelNormal(surf, int(x + 0.5f), int(y + 0.5f)) * 0.1f;
    }
    float normalizedU = (surf.rect.width > 1) ? texelX / (surf.rect.width - 1) : 0.5f;
    float normalizedV = (surf.rect.height > 1) ? texelY / (surf.rect.height - 1) : 0.5f;
    normalizedU = std::max(0.0f, std::min(1.0f, normalizedU));
    normalizedV = std::max(0.0f, std::min(1.0f, normalizedV));
    float localU = surf.uMin + normalizedU * (surf.uMax - surf.uMin);
    float localV = surf.vMin + normalizedV * (surf.vMax - surf.vMin);
    return surf.worldBounds.mins
        + surf.tangent * localU
        + surf.bitangent * localV
        + surf.plane.normal() * 0.1f;
}

/*
    ComputeTexelIntensity
    Convert HDR color to perceptual intensity for gradient computation.
    Same formula as Source SDK ComputeLuxelIntensity.
*/
static float ComputeTexelIntensity(const Vector3 &color) {
    float intensity = std::max({color.x(), color.y(), color.z()});
    return std::pow(std::max(0.0f, intensity / 256.0f), 1.0f / 2.2f);
}

/*
    ComputeLightmapGradients
    Compute maximum intensity gradient at each texel from its 8 neighbors.
    Adapted directly from Source SDK vrad2/lightmap.cpp ComputeLightmapGradients.
    High gradients indicate shadow edges or lighting discontinuities that need supersampling.
*/
static void ComputeLightmapGradients(const SurfaceLightmap_t &surf,
                                      const std::vector<float> &intensity,
                                      const std::vector<bool> &processed,
                                      std::vector<float> &gradient) {
    int w = surf.rect.width;
    int h = surf.rect.height;

    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            int idx = y * w + x;
            if (processed[idx]) continue;

            gradient[idx] = 0.0f;
            float val = intensity[idx];

            // Check all 8 neighbors (same as Source SDK)
            if (y > 0) {
                if (x > 0)   gradient[idx] = std::max(gradient[idx], std::abs(val - intensity[(y-1)*w + (x-1)]));
                             gradient[idx] = std::max(gradient[idx], std::abs(val - intensity[(y-1)*w + x]));
                if (x < w-1) gradient[idx] = std::max(gradient[idx], std::abs(val - intensity[(y-1)*w + (x+1)]));
            }
            if (y < h-1) {
                if (x > 0)   gradient[idx] = std::max(gradient[idx], std::abs(val - intensity[(y+1)*w + (x-1)]));
                             gradient[idx] = std::max(gradient[idx], std::abs(val - intensity[(y+1)*w + x]));
                if (x < w-1) gradient[idx] = std::max(gradient[idx], std::abs(val - intensity[(y+1)*w + (x+1)]));
            }
            if (x > 0)   gradient[idx] = std::max(gradient[idx], std::abs(val - intensity[y*w + (x-1)]));
            if (x < w-1) gradient[idx] = std::max(gradient[idx], std::abs(val - intensity[y*w + (x+1)]));
        }
    }
}

/*
    SupersampleTexel
    Resample lighting at a texel using an NxN sub-sample grid.
    Adapted from Source SDK SupersampleLightAtPoint.
    Returns averaged lighting from all valid sub-samples.
*/
static TexelLighting_t SupersampleTexel(const SurfaceLightmap_t &surf, int texelX, int texelY,
                                        const SkyEnvironment &sky) {
    TexelLighting_t total;
    total.direct = Vector3(0, 0, 0);
    total.indirect = Vector3(0, 0, 0);
    int validSamples = 0;

    Vector3 sampleNormal = surf.plane.normal();

    for (int sy = 0; sy < SUPERSAMPLE_GRID; sy++) {
        for (int sx = 0; sx < SUPERSAMPLE_GRID; sx++) {
            // Sub-texel position centered within each grid cell
            float subX = texelX + (sx + 0.5f) / SUPERSAMPLE_GRID;
            float subY = texelY + (sy + 0.5f) / SUPERSAMPLE_GRID;

            Vector3 worldPos = ComputeTexelWorldPos(surf, subX, subY);
            TexelLighting_t sample = ComputeLightingAtPoint(worldPos, sampleNormal, sky);

            total.direct = total.direct + sample.direct;
            total.indirect = total.indirect + sample.indirect;
            validSamples++;
        }
    }

    if (validSamples > 0) {
        float inv = 1.0f / validSamples;
        total.direct = total.direct * inv;
        total.indirect = total.indirect * inv;
    }

    return total;
}


/*
    ComputeLightmapLighting
    Compute lighting for each texel.
    
    The direct lightmap channel bakes sun (emit_skylight) WITH shadow rays,
    creating proper shadow contrast. The indirect channel stores ambient-only
    so shadowed areas appear dark.
    
    Static point/spot lights are baked into both channels with shadow tracing.
    
    Enhanced with:
    - Sun shadow baking (direct channel only)
    - Shadow ray tracing for all static lights
    - Radiosity (bounced indirect lighting)
*/
void ApexLegends::ComputeLightmapLighting() {
    Sys_FPrintf(SYS_VRB, "--- ComputeLightmapLighting ---\n");
    
    // We bake emit_skylight (sun) WITH shadow rays into the direct lightmap channel.
    // The indirect channel gets only ambient/bounce (no sun), so shadowed areas are dark.
    // emit_skyambient brightness is still dynamic from worldLights lump.
    
    if (ApexLegends::Bsp::worldLights.empty()) {
        Sys_Printf("  No worldlights found\n");
    }
    
    // Get sky environment for sun shadow baking
    SkyEnvironment sky = GetSkyEnvironment();
    LogSkyEnvironment(sky);
    
    // Initialize radiosity patches for bounce lighting
    if (RADIOSITY_BOUNCES > 0) {
        InitRadiosityPatches();
    }
    
    int totalTexels = 0;
    int patchIndex = 0;  // Track patch index for radiosity
    
    int totalSurfaces = static_cast<int>(LightmapBuild::surfaces.size());
    int surfacesDone = 0;
    auto lightingStart = std::chrono::high_resolution_clock::now();
    Sys_ProgressBegin("Direct lighting", totalSurfaces);
    
    // Pre-compute sun direction once
    Vector3 sunDir(0, 0, 0);
    if (sky.valid) {
        sunDir = sky.sunDir * -1.0f;
    }
    
    for (SurfaceLightmap_t &surf : LightmapBuild::surfaces) {
        Vector3 sampleNormal = surf.plane.normal();
        int numTexels = surf.rect.width * surf.rect.height;
        
        // ===== Phase 1: Generate all visibility rays for this surface =====
        std::vector<Vector3> rayOrigins;
        std::vector<Vector3> rayDirs;
        std::vector<float>   rayMaxDists;
        
        // Per-texel bookkeeping
        struct TexelRayInfo {
            int firstRayIdx;
            int numSunRays;    // 0, 1, or NUM_SOFT_SUN_RAYS
            int numLightRays;
            int numAoRays;
            float sunNdotL;    // Used for single hard sun ray
            int firstSunNdotLIdx; // Index into sunNdotLs array for soft sun rays
            int firstLightContribIdx;
        };
        std::vector<TexelRayInfo> texelInfo(numTexels);
        std::vector<Vector3> lightContribs;  // pre-computed color per light shadow ray
        std::vector<float> sunNdotLs;        // per-ray NdotL for soft sun shadows
        
        for (int texelIdx = 0; texelIdx < numTexels; texelIdx++) {
            int x = texelIdx % surf.rect.width;
            int y = texelIdx / surf.rect.width;
            Vector3 worldPos = ComputeTexelWorldPos(surf, (float)x, (float)y);
            
            TexelRayInfo &info = texelInfo[texelIdx];
            info.firstRayIdx = static_cast<int>(rayOrigins.size());
            info.numSunRays = 0;
            info.numLightRays = 0;
            info.numAoRays = 0;
            info.sunNdotL = 0;
            info.firstSunNdotLIdx = 0;
            info.firstLightContribIdx = static_cast<int>(lightContribs.size());
            
            // Sun shadow ray(s) — soft shadows when SunSpreadAngle > 0
            if (sky.valid) {
                if (sky.sunAngularExtent > 0.0f) {
                    Vector3 softDirs[NUM_SOFT_SUN_RAYS];
                    float softNdotL[NUM_SOFT_SUN_RAYS];
                    int numRays = BuildSoftSunRays(sunDir, sky.sunAngularExtent, sampleNormal,
                                                   softDirs, softNdotL, NUM_SOFT_SUN_RAYS);
                    if (numRays > 0) {
                        info.firstSunNdotLIdx = static_cast<int>(sunNdotLs.size());
                        for (int r = 0; r < numRays; r++) {
                            rayOrigins.push_back(worldPos);
                            rayDirs.push_back(softDirs[r]);
                            rayMaxDists.push_back(65536.0f);
                            sunNdotLs.push_back(softNdotL[r]);
                        }
                        info.numSunRays = numRays;
                    }
                } else {
                    float ndotl = vector3_dot(sampleNormal, sunDir);
                    info.sunNdotL = ndotl;
                    if (ndotl > 0) {
                        rayOrigins.push_back(worldPos);
                        rayDirs.push_back(sunDir);
                        rayMaxDists.push_back(65536.0f);
                        info.numSunRays = 1;
                    }
                }
            }
            
            // Point/spot light shadow rays
            for (const WorldLight_t &light : ApexLegends::Bsp::worldLights) {
                if (light.type == emit_skyambient || light.type == emit_skylight) continue;
                if (!BakeLocalLight(light)) continue;
                
                Vector3 lightPos(light.origin[0], light.origin[1], light.origin[2]);
                Vector3 toLight = lightPos - worldPos;
                float dist = vector3_length(toLight);
                if (dist < 0.001f) continue;

                // Smooth fade at radius boundary (VRAD quintic smoothstep)
                float fadeFactor = ComputeLightFade(dist, light);
                if (fadeFactor <= 0.0f) continue;

                // Clamp distance for attenuation evaluation to prevent blowup
                float evalDist = std::max(dist, MIN_LIGHT_DIST);

                if (light.type == emit_point) {
                    Vector3 lightDir = toLight / dist;
                    float NdotL = vector3_dot(sampleNormal, lightDir);
                    if (NdotL <= 0) continue;
                    
                    float atten = ApexLegends::LocalLightFalloff(light, evalDist);
                    
                    rayOrigins.push_back(worldPos);
                    rayDirs.push_back(lightDir);
                    rayMaxDists.push_back(dist - 1.0f);
                    lightContribs.push_back(light.intensity * NdotL * atten * fadeFactor);
                    info.numLightRays++;
                    
                } else if (light.type == emit_spotlight) {
                    Vector3 lightDir = toLight / dist;
                    float NdotL = vector3_dot(sampleNormal, lightDir);
                    if (NdotL <= 0) continue;
                    
                    float spotDot = vector3_dot(-lightDir, light.normal);
                    if (spotDot <= light.stopdot2) continue;
                    
                    // Cone falloff: interpolate between inner and outer cone
                    float spotAtten = 1.0f;
                    if (spotDot < light.stopdot) {
                        spotAtten = (spotDot - light.stopdot2) / (light.stopdot - light.stopdot2);
                        if (spotAtten > 0 && light.exponent != 0.0f && light.exponent != 1.0f)
                            spotAtten = std::pow(spotAtten, light.exponent);
                    }
                    // Distance attenuation (same formula as point lights)
                    float distAtten = ApexLegends::LocalLightFalloff(light, evalDist);
                    
                    rayOrigins.push_back(worldPos);
                    rayDirs.push_back(lightDir);
                    rayMaxDists.push_back(dist - 1.0f);
                    // Multiply by direction cosine (angular distribution)
                    lightContribs.push_back(light.intensity * NdotL * spotAtten * distAtten * spotDot * fadeFactor);
                    info.numLightRays++;
                }
            }
            
            // AO hemisphere rays
            if (sky.valid) {
                int step = std::max(1, NUM_SPHERE_NORMALS / AO_HEMISPHERE_RAYS);
                for (int i = 0; i < NUM_SPHERE_NORMALS; i += step) {
                    float cosTheta = vector3_dot(g_SphereNormals[i], sampleNormal);
                    if (cosTheta <= 0) continue;
                    rayOrigins.push_back(worldPos);
                    rayDirs.push_back(g_SphereNormals[i]);
                    rayMaxDists.push_back(AO_TRACE_DISTANCE);
                    info.numAoRays++;
                }
            }
        }
        
        // ===== Phase 2: Batch GPU dispatch =====
        int totalRays = static_cast<int>(rayOrigins.size());
        std::vector<uint8_t> hitResults(totalRays, 0);
        if (totalRays > 0 && HIPRTTrace::IsSceneReady()) {
            HIPRTTrace::BatchTestVisibility(totalRays, rayOrigins.data(), rayDirs.data(),
                                            rayMaxDists.data(), hitResults.data());
        }
        
        // ===== Phase 3: Process results and compute lighting =====
        for (int texelIdx = 0; texelIdx < numTexels; texelIdx++) {
            const TexelRayInfo &info = texelInfo[texelIdx];
            Vector3 directLight(0, 0, 0);
            float aoFactor = 1.0f;
            
            int rayIdx = info.firstRayIdx;
            
            // Sun contribution
            if (info.numSunRays > 0) {
                if (info.numSunRays == 1) {
                    // Hard sun: single ray
                    if (!hitResults[rayIdx]) {
                        directLight = directLight + sky.sunColor * (info.sunNdotL * sky.sunIntensity);
                    }
                    rayIdx++;
                } else {
                    // Soft sun: average multiple jittered rays
                    Vector3 totalSun(0, 0, 0);
                    for (int r = 0; r < info.numSunRays; r++) {
                        if (!hitResults[rayIdx + r]) {
                            float ndotl = sunNdotLs[info.firstSunNdotLIdx + r];
                            totalSun = totalSun + sky.sunColor * (ndotl * sky.sunIntensity);
                        }
                    }
                    directLight = directLight + totalSun * (1.0f / info.numSunRays);
                    rayIdx += info.numSunRays;
                }
            }
            
            // Light contributions
            for (int li = 0; li < info.numLightRays; li++) {
                if (!hitResults[rayIdx]) {
                    directLight = directLight + lightContribs[info.firstLightContribIdx + li];
                }
                rayIdx++;
            }
            
            // AO
            if (info.numAoRays > 0) {
                int unoccluded = 0;
                for (int a = 0; a < info.numAoRays; a++) {
                    if (!hitResults[rayIdx + a]) unoccluded++;
                }
                aoFactor = (float)unoccluded / info.numAoRays;
                aoFactor = std::pow(aoFactor, 1.5f);
            }
            
            Vector3 ambientFill = sky.ambientColor * (sky.ambientIntensity * aoFactor);
            Vector3 finalDirect = directLight + ambientFill;
            Vector3 finalIndirect = Vector3(0.5f, 0.5f, 0.5f) * aoFactor;
            
            int x = texelIdx % surf.rect.width;
            int y = texelIdx / surf.rect.width;
            surf.luxels[y * surf.rect.width + x] = finalDirect;
            surf.indirectLuxels[y * surf.rect.width + x] = finalIndirect;
            
            if (RADIOSITY_BOUNCES > 0 && patchIndex < static_cast<int>(RadiosityData::patches.size())) {
                RadiosityData::patches[patchIndex].directLight = finalDirect;
                RadiosityData::patches[patchIndex].totalLight = finalDirect;
                patchIndex++;
            }
            
            totalTexels++;
        }
        
        surfacesDone++;
        Sys_ProgressUpdate(surfacesDone);
    }
    Sys_ProgressEnd();
    
    // =====================================================
    // ADAPTIVE SUPERSAMPLING (Source SDK style)
    // Detect high-gradient areas and supersample them to
    // smooth shadow edges and lighting discontinuities.
    // Uses batch GPU ray dispatch for performance.
    // =====================================================
    if (SUPERSAMPLE_PASSES > 0) {
        int totalSupersampled = 0;
        
        int ssSubSamples = SUPERSAMPLE_GRID * SUPERSAMPLE_GRID;
        int ssSurfacesDone = 0;
        int ssTotalSurfaces = static_cast<int>(LightmapBuild::surfaces.size());
        Sys_ProgressBegin("Supersampling", ssTotalSurfaces);
        
        for (SurfaceLightmap_t &surf : LightmapBuild::surfaces) {
            int w = surf.rect.width;
            int h = surf.rect.height;
            int numTexels = w * h;
            
            // Compute intensity at each texel for gradient detection
            std::vector<float> intensity(numTexels);
            for (int i = 0; i < numTexels; i++) {
                intensity[i] = ComputeTexelIntensity(surf.luxels[i]);
            }
            
            std::vector<bool> processed(numTexels, false);
            std::vector<float> gradient(numTexels, 0.0f);
            Vector3 sampleNormal = surf.plane.normal();
            
            for (int pass = 0; pass < SUPERSAMPLE_PASSES; pass++) {
                ComputeLightmapGradients(surf, intensity, processed, gradient);
                
                // Identify texels needing supersampling this pass
                std::vector<int> ssTexels;
                for (int i = 0; i < numTexels; i++) {
                    if (processed[i]) continue;
                    if (gradient[i] < SUPERSAMPLE_GRADIENT_THRESHOLD) continue;
                    ssTexels.push_back(i);
                }
                if (ssTexels.empty()) break;
                
                // ===== Phase 1: Generate all rays for all sub-samples =====
                struct SubSampleRayInfo {
                    int firstRayIdx;
                    int numSunRays;
                    int numLightRays;
                    int numAoRays;
                    float sunNdotL;    // Used for single hard sun ray
                    int firstSunNdotLIdx; // Index into sunNdotLs for soft sun
                    int firstLightContribIdx;
                };
                
                int totalSubSamples = static_cast<int>(ssTexels.size()) * ssSubSamples;
                std::vector<SubSampleRayInfo> subInfo(totalSubSamples);
                std::vector<Vector3> rayOrigins;
                std::vector<Vector3> rayDirs;
                std::vector<float>   rayMaxDists;
                std::vector<Vector3> lightContribs;
                std::vector<float> sunNdotLsSS;  // per-ray NdotL for soft sun
                
                // Reserve a rough estimate to avoid excessive reallocation
                int estRaysPerSample = 1 + static_cast<int>(ApexLegends::Bsp::worldLights.size()) + AO_HEMISPHERE_RAYS;
                rayOrigins.reserve(totalSubSamples * estRaysPerSample);
                rayDirs.reserve(totalSubSamples * estRaysPerSample);
                rayMaxDists.reserve(totalSubSamples * estRaysPerSample);
                
                int subIdx = 0;
                for (int texelIdx : ssTexels) {
                    int texelX = texelIdx % w;
                    int texelY = texelIdx / w;
                    
                    for (int sy = 0; sy < SUPERSAMPLE_GRID; sy++) {
                        for (int sx = 0; sx < SUPERSAMPLE_GRID; sx++) {
                            float subX = texelX + (sx + 0.5f) / SUPERSAMPLE_GRID;
                            float subY = texelY + (sy + 0.5f) / SUPERSAMPLE_GRID;
                            Vector3 worldPos = ComputeTexelWorldPos(surf, subX, subY);
                            
                            SubSampleRayInfo &info = subInfo[subIdx];
                            info.firstRayIdx = static_cast<int>(rayOrigins.size());
                            info.numSunRays = 0;
                            info.numLightRays = 0;
                            info.numAoRays = 0;
                            info.sunNdotL = 0;
                            info.firstSunNdotLIdx = 0;
                            info.firstLightContribIdx = static_cast<int>(lightContribs.size());
                            
                            // Sun shadow ray(s) — soft shadows when SunSpreadAngle > 0
                            if (sky.valid) {
                                if (sky.sunAngularExtent > 0.0f) {
                                    Vector3 softDirs[NUM_SOFT_SUN_RAYS];
                                    float softNdotL[NUM_SOFT_SUN_RAYS];
                                    int numRays = BuildSoftSunRays(sunDir, sky.sunAngularExtent, sampleNormal,
                                                                   softDirs, softNdotL, NUM_SOFT_SUN_RAYS);
                                    if (numRays > 0) {
                                        info.firstSunNdotLIdx = static_cast<int>(sunNdotLsSS.size());
                                        for (int r = 0; r < numRays; r++) {
                                            rayOrigins.push_back(worldPos);
                                            rayDirs.push_back(softDirs[r]);
                                            rayMaxDists.push_back(65536.0f);
                                            sunNdotLsSS.push_back(softNdotL[r]);
                                        }
                                        info.numSunRays = numRays;
                                    }
                                } else {
                                    float ndotl = vector3_dot(sampleNormal, sunDir);
                                    info.sunNdotL = ndotl;
                                    if (ndotl > 0) {
                                        rayOrigins.push_back(worldPos);
                                        rayDirs.push_back(sunDir);
                                        rayMaxDists.push_back(65536.0f);
                                        info.numSunRays = 1;
                                    }
                                }
                            }
                            
                            // Point/spot light shadow rays
                            for (const WorldLight_t &light : ApexLegends::Bsp::worldLights) {
                                if (light.type == emit_skyambient || light.type == emit_skylight) continue;
                                if (!BakeLocalLight(light)) continue;
                                
                                Vector3 lightPos(light.origin[0], light.origin[1], light.origin[2]);
                                Vector3 toLight = lightPos - worldPos;
                                float dist = vector3_length(toLight);
                                if (dist < 0.001f) continue;

                                // Smooth fade at radius boundary (VRAD quintic smoothstep)
                                float fadeFactor = ComputeLightFade(dist, light);
                                if (fadeFactor <= 0.0f) continue;

                                // Clamp distance for attenuation evaluation to prevent blowup
                                float evalDist = std::max(dist, MIN_LIGHT_DIST);
                                
                                Vector3 lightDir = toLight / dist;
                                float NdotL = vector3_dot(sampleNormal, lightDir);
                                if (NdotL <= 0) continue;
                                
                                if (light.type == emit_point) {
                                    float atten = ApexLegends::LocalLightFalloff(light, evalDist);
                                    
                                    rayOrigins.push_back(worldPos);
                                    rayDirs.push_back(lightDir);
                                    rayMaxDists.push_back(dist - 1.0f);
                                    lightContribs.push_back(light.intensity * NdotL * atten * fadeFactor);
                                    info.numLightRays++;
                                    
                                } else if (light.type == emit_spotlight) {
                                    float spotDot = vector3_dot(-lightDir, light.normal);
                                    if (spotDot <= light.stopdot2) continue;
                                    
                                    // Cone falloff: interpolate between inner and outer cone
                                    float spotAtten = 1.0f;
                                    if (spotDot < light.stopdot) {
                                        spotAtten = (spotDot - light.stopdot2) / (light.stopdot - light.stopdot2);
                                        if (spotAtten > 0 && light.exponent != 0.0f && light.exponent != 1.0f)
                                            spotAtten = std::pow(spotAtten, light.exponent);
                                    }
                                    // Distance attenuation (same formula as point lights)
                                    float distAtten = ApexLegends::LocalLightFalloff(light, evalDist);
                                    
                                    rayOrigins.push_back(worldPos);
                                    rayDirs.push_back(lightDir);
                                    rayMaxDists.push_back(dist - 1.0f);
                                    // Multiply by direction cosine (angular distribution)
                                    lightContribs.push_back(light.intensity * NdotL * spotAtten * distAtten * spotDot * fadeFactor);
                                    info.numLightRays++;
                                }
                            }
                            
                            // AO hemisphere rays
                            if (sky.valid) {
                                int step = std::max(1, NUM_SPHERE_NORMALS / AO_HEMISPHERE_RAYS);
                                for (int i = 0; i < NUM_SPHERE_NORMALS; i += step) {
                                    float cosTheta = vector3_dot(g_SphereNormals[i], sampleNormal);
                                    if (cosTheta <= 0) continue;
                                    rayOrigins.push_back(worldPos);
                                    rayDirs.push_back(g_SphereNormals[i]);
                                    rayMaxDists.push_back(AO_TRACE_DISTANCE);
                                    info.numAoRays++;
                                }
                            }
                            
                            subIdx++;
                        }
                    }
                }
                
                // ===== Phase 2: Batch GPU dispatch =====
                int totalRays = static_cast<int>(rayOrigins.size());
                std::vector<uint8_t> hitResults(totalRays, 0);
                if (totalRays > 0 && HIPRTTrace::IsSceneReady()) {
                    HIPRTTrace::BatchTestVisibility(totalRays, rayOrigins.data(), rayDirs.data(),
                                                    rayMaxDists.data(), hitResults.data());
                }
                
                // ===== Phase 3: Process results — average sub-samples per texel =====
                subIdx = 0;
                for (int texelIdx : ssTexels) {
                    Vector3 totalDirect(0, 0, 0);
                    Vector3 totalIndirect(0, 0, 0);
                    
                    for (int s = 0; s < ssSubSamples; s++) {
                        const SubSampleRayInfo &info = subInfo[subIdx];
                        Vector3 directLight(0, 0, 0);
                        float aoFactor = 1.0f;
                        int rayIdx = info.firstRayIdx;
                        
                        // Sun
                        if (info.numSunRays > 0) {
                            if (info.numSunRays == 1) {
                                // Hard sun: single ray
                                if (!hitResults[rayIdx]) {
                                    directLight = directLight + sky.sunColor * (info.sunNdotL * sky.sunIntensity);
                                }
                                rayIdx++;
                            } else {
                                // Soft sun: average multiple jittered rays
                                Vector3 totalSun(0, 0, 0);
                                for (int r = 0; r < info.numSunRays; r++) {
                                    if (!hitResults[rayIdx + r]) {
                                        float ndotl = sunNdotLsSS[info.firstSunNdotLIdx + r];
                                        totalSun = totalSun + sky.sunColor * (ndotl * sky.sunIntensity);
                                    }
                                }
                                directLight = directLight + totalSun * (1.0f / info.numSunRays);
                                rayIdx += info.numSunRays;
                            }
                        }
                        
                        // Lights
                        for (int li = 0; li < info.numLightRays; li++) {
                            if (!hitResults[rayIdx]) {
                                directLight = directLight + lightContribs[info.firstLightContribIdx + li];
                            }
                            rayIdx++;
                        }
                        
                        // AO
                        if (info.numAoRays > 0) {
                            int unoccluded = 0;
                            for (int a = 0; a < info.numAoRays; a++) {
                                if (!hitResults[rayIdx + a]) unoccluded++;
                            }
                            aoFactor = (float)unoccluded / info.numAoRays;
                            aoFactor = std::pow(aoFactor, 1.5f);
                        }
                        
                        Vector3 ambientFill = sky.ambientColor * (sky.ambientIntensity * aoFactor);
                        totalDirect = totalDirect + directLight + ambientFill;
                        totalIndirect = totalIndirect + Vector3(0.5f, 0.5f, 0.5f) * aoFactor;
                        
                        subIdx++;
                    }
                    
                    float inv = 1.0f / ssSubSamples;
                    surf.luxels[texelIdx] = totalDirect * inv;
                    surf.indirectLuxels[texelIdx] = totalIndirect * inv;
                    intensity[texelIdx] = ComputeTexelIntensity(surf.luxels[texelIdx]);
                    processed[texelIdx] = true;
                    totalSupersampled++;
                }
            }
            
            ssSurfacesDone++;
            Sys_ProgressUpdate(ssSurfacesDone);
        }
        Sys_ProgressEnd();
    }
    
    // =====================================================
    // RADIOSITY: Compute bounce lighting
    // =====================================================
    if (RADIOSITY_BOUNCES > 0 && !RadiosityData::patches.empty()) {
        Sys_Printf("  Radiosity: %d bounce(s)...\n", RADIOSITY_BOUNCES);
        
        for (int bounce = 1; bounce <= RADIOSITY_BOUNCES; bounce++) {
            GatherRadiosityLight(bounce);
        }
        
        // Apply bounced light back to luxels
        patchIndex = 0;
        for (SurfaceLightmap_t &surf : LightmapBuild::surfaces) {
            for (int y = 0; y < surf.rect.height; y++) {
                for (int x = 0; x < surf.rect.width; x++) {
                    if (patchIndex < static_cast<int>(RadiosityData::patches.size())) {
                        // Add indirect light (total - direct = indirect)
                        Vector3 indirect = RadiosityData::patches[patchIndex].totalLight 
                                         - RadiosityData::patches[patchIndex].directLight;
                        surf.luxels[y * surf.rect.width + x] = 
                            surf.luxels[y * surf.rect.width + x] + indirect;
                        patchIndex++;
                    }
                }
            }
        }
        
        Sys_Printf("  Radiosity complete\n");
    }
}


/*
    EncodeHDRTexel
    Encode a floating-point linear RGB color to ColorRGBExp32 format.
    Matches VRAD's VectorToColorRGBExp32 exactly.
    
    Format (4 bytes): R, G, B mantissa (0-255) + signed exponent byte.
    Engine decode: linear = (mantissa / 255) * 2^(signed_exponent)
    
    Exponent byte is a signed char stored as uint8:
      byte 0   = 2^0   = 1.0x  (neutral)
      byte 1   = 2^1   = 2.0x  (bright)
      byte 8   = 2^8   = 256x  (sun direct)
      byte 255 = 2^-1  = 0.5x  (dim, 0xFF as int8 = -1)
      byte 128 = 2^-128 ≈ 0    (black, 0x80 as int8 = -128)
    
    Mantissa is normalized so max channel falls in 128-255 range.
*/
static void EncodeHDRTexel(const Vector3 &color, uint8_t *out) {
    float r = std::max(0.0f, color.x());
    float g = std::max(0.0f, color.y());
    float b = std::max(0.0f, color.z());
    float maxComponent = std::max({r, g, b});
    
    if (maxComponent < 1e-12f) {
        out[0] = 0; out[1] = 0; out[2] = 0; out[3] = 0;
        return;
    }
    
    // VRAD's VectorToColorRGBExp32: exponent = ceil(log2(max))
    // This puts mantissa values in the 0.5-1.0 range (128-255 as bytes)
    int exponent = (int)std::ceil(std::log2(maxComponent));
    
    // Clamp to signed char range (-128 to 127)
    exponent = std::max(-128, std::min(127, exponent));
    
    // scalar = 2^(-exponent), normalizes max to [0.5, 1.0]
    float scalar = std::pow(2.0f, (float)(-exponent));
    
    out[0] = (uint8_t)std::min(255, std::max(0, (int)(r * scalar * 255.0f + 0.5f)));
    out[1] = (uint8_t)std::min(255, std::max(0, (int)(g * scalar * 255.0f + 0.5f)));
    out[2] = (uint8_t)std::min(255, std::max(0, (int)(b * scalar * 255.0f + 0.5f)));
    out[3] = (uint8_t)(int8_t)exponent;  // Store as signed char → uint8
}

// Encode both direct and indirect channels into 8-byte output
// Both channels use VRAD's ColorRGBExp32 format (signed exponent)
static void EncodeHDRTexelPair(const Vector3 &directColor, const Vector3 &indirectColor, uint8_t *out) {
    EncodeHDRTexel(directColor, out);      // bytes 0-3: direct
    EncodeHDRTexel(indirectColor, out + 4); // bytes 4-7: indirect
}


/*
    EmitLightmaps
    Convert computed lighting to BSP format and write lumps
    
    Note: SetupSurfaceLightmaps() must be called before this, which happens
    in EmitMeshes() to ensure UV coordinates are available during vertex emission.
*/
// =============================================================================
// LIGHTMAP PLANES (retail encoding)
// =============================================================================
/*
    Retail S3 mp_rr_aqueduct lightmaps (lump 0x62), per page, measured
    21 November 2026, match Titanfall 2's planes (respawn/lightbake.h):
      plane A  RGBM: srgb(rgb) * (a/255 * 3.984375 + 0.015625); every alpha
               value is used and the peak channel sits near 255. It holds
               baked static light; it does not change
               with sun exposure, so the sun is not baked into it.
      plane B  bent sky direction scaled by cbrt(sky visibility),
               rgb/255 * 2.007874 - 1. Alpha is 0 where no sky is seen and
               255 on exposed texels, with intermediate values at simple
               fractions (64, 85, 128, 170, 191): written here as the
               fraction of four sub-texel sun rays that reach the sun.
    The fork wrote RGBE colour into both planes, which the engine read as
    RGBM: lit areas turned into rings with black centres.

    Shadow rays use Respawn::Bake::Occluders built from opaque world brushes
    (sky brushes let rays out), the same structure as the Titanfall 2 baker.
*/
namespace {
std::unique_ptr<Respawn::Bake::Occluders> g_occluders;
// Every visible or sky brush: what seals the playable space (probe placement).
std::unique_ptr<Respawn::Bake::Occluders> g_sealers;
// Light leaving each baked surface, all bounces included: what the cubemaps show.
std::unique_ptr<Respawn::Bake::RadianceGrid> g_radiance;
// Thin closed prisms around static prop triangles (as Titanfall 2 shadows
// recovered meshes), added to the light occluders but not to the sealers.
std::vector<Respawn::Bake::Brush> g_propPrisms;

Respawn::Bake::V3 ToV3(const Vector3 &v) { return {v.x(), v.y(), v.z()}; }
}

void ApexLegends::AddBakeOccluderTriangle(const Vector3 &a, const Vector3 &b, const Vector3 &c) {
    using Respawn::Bake::V3;
    const V3 p[3] = {ToV3(a), ToV3(b), ToV3(c)};
    const V3 cross = Respawn::Bake::cross(p[1] - p[0], p[2] - p[0]);
    if (Respawn::Bake::length(cross) < 1e-8) return;
    const V3 n = Respawn::Bake::normalize(cross);
    constexpr double thickness = 0.025;
    Respawn::Bake::Brush prism;
    prism.mins = Respawn::Bake::vmin(p[0], Respawn::Bake::vmin(p[1], p[2])) - V3{thickness, thickness, thickness};
    prism.maxs = Respawn::Bake::vmax(p[0], Respawn::Bake::vmax(p[1], p[2])) + V3{thickness, thickness, thickness};
    const double d = Respawn::Bake::dot(n, p[0]);
    prism.planes = {{n.x, n.y, n.z, d + thickness}, {-n.x, -n.y, -n.z, -d + thickness}};
    for (int k = 0; k < 3; ++k) {
        const V3 edge = Respawn::Bake::normalize(Respawn::Bake::cross(p[(k + 1) % 3] - p[k], n));
        prism.planes.push_back({edge.x, edge.y, edge.z, Respawn::Bake::dot(edge, p[k])});
    }
    g_propPrisms.push_back(std::move(prism));
}

// Nodraw sides of each world occluder brush, bit per plane. Only filled for
// _remap_preculled worlds, whose solid volumes are hollow: a converter keeps the
// surface blocks and marks every face that touches solid nodraw.
static std::vector<uint64_t> g_hiddenSides;

// True inside the hollow of a preculled world's solid ground: most axis rays
// that hit anything enter a brush through a nodraw side, never visible from air.
static bool InsideCulledSolid(const Vector3 &point, float reach) {
    static const Vector3 directions[] = {{1, 0, 0}, {-1, 0, 0}, {0, 1, 0}, {0, -1, 0}, {0, 0, 1}, {0, 0, -1}};
    int hidden = 0, visible = 0;
    for (const Vector3 &direction : directions) {
        double fraction;
        Respawn::Bake::V3 normal;
        int brush = -1, plane = -1;
        if (!g_occluders->firstHit(ToV3(point), ToV3(point + direction * reach), fraction, normal, &brush, &plane)) continue;
        if (brush < static_cast<int>(g_hiddenSides.size()) && plane >= 0 && plane < 64 && (g_hiddenSides[brush] >> plane & 1)) hidden++;
        else visible++;
    }
    return hidden > visible;
}

// Occluder indices of the static prop triangle prisms (AddBakeOccluderTriangle).
static std::size_t g_propPrismBegin = 0, g_propPrismEnd = 0;

// True inside a closed static prop: along most axis rays the prop's surface is crossed
// an odd number of times before the ray reaches the world or leaves. Parity does not
// depend on which way the triangles wind. Such a probe sees only the inside of the
// prop and bakes black, and the prop then takes its light from it.
static bool InsideStaticProp(const Vector3 &point, float reach) {
    if (g_propPrismBegin == g_propPrismEnd) return false;
    static const Vector3 directions[] = {{1, 0, 0}, {-1, 0, 0}, {0, 1, 0}, {0, -1, 0}, {0, 0, 1}, {0, 0, -1}};
    int odd = 0;
    for (const Vector3 &direction : directions) {
        Vector3 from = point;
        const Vector3 to = point + direction * reach;
        int crossings = 0;
        for (int step = 0; step < 64; step++) {
            double fraction;
            Respawn::Bake::V3 normal;
            int brush = -1;
            if (!g_occluders->firstHit(ToV3(from), ToV3(to), fraction, normal, &brush)) break;
            if (brush < static_cast<int>(g_propPrismBegin) || brush >= static_cast<int>(g_propPrismEnd)) break;
            crossings++;
            from = from + (to - from) * static_cast<float>(fraction) + direction * 0.25f;  // past the 0.05 prism
            if (vector3_dot(to - from, direction) <= 0) break;
        }
        odd += crossings & 1;
    }
    return odd >= 4;
}

void ApexLegends::BuildLightOccluders(const entity_t &world) {
    std::vector<Respawn::Bake::Brush> brushes, sealers;
    const bool preculled = world.boolForKey("_remap_preculled");
    g_hiddenSides.clear();
    for (const brush_t &brush : world.brushes) {
        bool visible = false, sky = false, translucent = false;
        for (const side_t &side : brush.sides) {
            if (side.bevel || !side.shaderInfo) continue;
            const int flags = side.shaderInfo->compileFlags;
            sky |= (flags & C_SKY) != 0;
            translucent |= (flags & (C_TRANSLUCENT | C_ALPHASHADOW)) != 0;
            visible |= (flags & C_NODRAW) == 0;
        }
        if (!visible && !sky) continue;
        Respawn::Bake::Brush out;
        uint64_t hiddenSides = 0;
        for (const side_t &side : brush.sides) {
            if (side.bevel) continue;
            if (out.planes.size() < 64 && side.shaderInfo && (side.shaderInfo->compileFlags & C_NODRAW))
                hiddenSides |= uint64_t(1) << out.planes.size();
            out.planes.push_back({side.plane.normal().x(), side.plane.normal().y(), side.plane.normal().z(), side.plane.dist()});
        }
        out.mins = ToV3(brush.minmax.mins);
        out.maxs = ToV3(brush.minmax.maxs);
        sealers.push_back(out);
        if (!sky && !translucent) {
            brushes.push_back(std::move(out));
            if (preculled) g_hiddenSides.push_back(hiddenSides);
        }
    }
    // World patches occlude like props. Lightmap rays start off the patch's own
    // surface (RasterizeCurvedChart), outside its prisms.
    const std::size_t propTriangles = g_propPrisms.size();
    for (const parseMesh_t *patch = world.patches; patch; patch = patch->next) {
        if (patch->shaderInfo->compileFlags & (C_SKY | C_NODRAW | C_TRANSLUCENT | C_ALPHASHADOW)) continue;
        const mesh_t &grid = patch->mesh;
        for (int y = 0; y + 1 < grid.height; y++) {
            for (int x = 0; x + 1 < grid.width; x++) {
                const int i = x + y * grid.width;
                const Vector3 &a = grid.verts[i].xyz, &b = grid.verts[i + grid.width].xyz;
                const Vector3 &c = grid.verts[i + grid.width + 1].xyz, &d = grid.verts[i + 1].xyz;
                AddBakeOccluderTriangle(a, b, c);
                AddBakeOccluderTriangle(a, c, d);
            }
        }
    }
    Sys_Printf("  %zu occluder brushes, %zu prop and %zu patch triangles for lighting\n", brushes.size(), propTriangles,
               g_propPrisms.size() - propTriangles);
    g_propPrismBegin = brushes.size();
    g_propPrismEnd = g_propPrismBegin + propTriangles;
    brushes.insert(brushes.end(), g_propPrisms.begin(), g_propPrisms.end());
    g_occluders = std::make_unique<Respawn::Bake::Occluders>(std::move(brushes));
    g_sealers = std::make_unique<Respawn::Bake::Occluders>(std::move(sealers));
    HIPRTTrace::SetCpuFallback([](const Vector3 &origin, const Vector3 &dir, float maxDist,
                                  float &outHitDist, Vector3 &outHitNormal) {
        double fraction = 0;
        Respawn::Bake::V3 normal{};
        const Vector3 end = origin + dir * maxDist;
        if (!g_occluders || !g_occluders->firstHit(ToV3(origin), ToV3(end), fraction, normal)) return false;
        outHitDist = static_cast<float>(fraction) * maxDist;
        outHitNormal = Vector3(static_cast<float>(normal.x), static_cast<float>(normal.y), static_cast<float>(normal.z));
        return true;
    });
}

/*
    EmitCubemapPakfile()
    Renders every lump 0x2A cubemap from the light occluders, the sun and the
    sky ambient, and stores materials/maps/<map>/cubemaps.hdr.vtf in the
    PAKFILE in the retail S0-S3 layout (shared with Titanfall 2). Surfaces show
    the bake's radiance grid, in the units the game draws: open ground in the
    retail cubemaps of Kings Canyon, its night version and World's Edge has
    0.18-0.27 of the sun and sky reaching it, an ordinary albedo. CMA is the
    reciprocal of the ambient light at the cubemap, at most 1000: luminance
    (Rec. 709) of the nearest probe's average plus that of the sky ambient times
    the probe's sky vector length. Exact on three retail S3 maps.
*/
void ApexLegends::EmitCubemapPakfile() {
    using Respawn::Bake::V3;
    std::vector<V3> origins;
    for (const CubemapSample_t &cube : ApexLegends::Bsp::cubemaps) {
        origins.push_back({double(cube.origin[0]), double(cube.origin[1]), double(cube.origin[2])});
    }
    if (origins.empty()) return;
    std::vector<Respawn::Bake::Light> suns;
    // No light_environment (an indoor or sealed map): no sky light, so unlit
    // walls reflect black rather than a default sky tint. Each cubemap gets
    // the sun and sky of the light environment holding it.
    const std::size_t slots = std::max<std::size_t>(ApexLegends::LightEnvironmentCount(), 1);
    std::vector<V3> skies(slots, V3{0, 0, 0});
    std::vector<std::vector<Respawn::Bake::Light>> environmentSuns(slots);
    for (std::size_t slot = 0; slot < slots; slot++) {
        const WorldLight_t *ambient = ApexLegends::EnvironmentWorldLight(slot, emit_skyambient);
        if (ambient && ambient->intensity[0] + ambient->intensity[1] + ambient->intensity[2] > 0)
            skies[slot] = {ambient->intensity[0], ambient->intensity[1], ambient->intensity[2]};
        if (const WorldLight_t *light = ApexLegends::EnvironmentWorldLight(slot, emit_skylight)) {
            Respawn::Bake::Light sun;
            sun.type = Respawn::Bake::LightType::Sun;
            sun.direction = {light->normal[0], light->normal[1], light->normal[2]};
            sun.intensity = {light->intensity[0], light->intensity[1], light->intensity[2]};
            environmentSuns[slot].push_back(sun);
        }
    }
    for (const WorldLight_t &light : ApexLegends::Bsp::worldLights) {
        const V3 intensity{light.intensity[0], light.intensity[1], light.intensity[2]};
        if ((light.type == emit_point || light.type == emit_spotlight) && light.radius > 0) {
            // These light only what the radiance grid does not hold (props).
            Respawn::Bake::Light local;
            local.type = light.type == emit_spotlight ? Respawn::Bake::LightType::Spot : Respawn::Bake::LightType::Point;
            local.origin = {light.origin[0], light.origin[1], light.origin[2]};
            local.direction = {light.normal[0], light.normal[1], light.normal[2]};
            // The shared baker's PBR falloff holds the x100000 of the record.
            local.pbrFalloff = (light.flags & WORLDLIGHT_FLAG_PBR) != 0;
            local.intensity = local.pbrFalloff ? intensity * 1e-5 : intensity;
            local.zeroDistance = light.radius;
            local.attenuation = {light.constant_attn, light.linear_attn, light.quadratic_attn};
            local.cosInner = light.stopdot;
            local.cosOuter = light.stopdot2;
            suns.push_back(local);
        }
    }
    std::string level = source;
    const std::size_t slash = level.find_last_of("/\\");
    if (slash != std::string::npos) level.erase(0, slash + 1);
    const std::size_t dot = level.find_last_of('.');
    if (dot != std::string::npos) level.erase(dot);
    std::vector<V3> cubemapSkies;
    std::vector<std::vector<Respawn::Bake::Light>> cubemapLights;
    for (const V3 &origin : origins) {
        const std::size_t slot = std::min(ApexLegends::LightEnvironmentAt(Vector3(float(origin.x), float(origin.y), float(origin.z))), slots - 1);
        cubemapSkies.push_back(skies[slot]);
        cubemapLights.push_back(environmentSuns[slot]);
        cubemapLights.back().insert(cubemapLights.back().end(), suns.begin(), suns.end());
    }
    const auto luminance = [](double r, double g, double b) { return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
    std::vector<float> cma;
    for (std::size_t i = 0; i < origins.size(); i++) {
        const LightProbe_t *nearest = nullptr;
        float best = FLT_MAX;
        for (const LightProbeRef_t &ref : ApexLegends::Bsp::lightprobeReferences) {
            const Vector3 d = ref.origin - Vector3(float(origins[i].x), float(origins[i].y), float(origins[i].z));
            if (const float length = vector3_dot(d, d); length < best && ref.lightProbeIndex < ApexLegends::Bsp::lightprobes.size()) {
                best = length;
                nearest = &ApexLegends::Bsp::lightprobes[ref.lightProbeIndex];
            }
        }
        if (!nearest) { cma.push_back(1.0f); continue; }
        const V3 skyVector{nearest->skyVector[0] / 8192.0, nearest->skyVector[1] / 8192.0, nearest->skyVector[2] / 8192.0};
        const double ambient = luminance(nearest->ambientSH[0][3], nearest->ambientSH[1][3], nearest->ambientSH[2][3]) / 8192
                             + luminance(cubemapSkies[i].x, cubemapSkies[i].y, cubemapSkies[i].z) * Respawn::Bake::length(skyVector);
        cma.push_back(static_cast<float>(1.0 / std::max(ambient, 0.001)));
    }
    // The sky's image is not read. In retail cubemaps its luminance is 2.9 (Kings
    // Canyon), 0.15 (at night) and 0.28 (World's Edge) times the ambient's, so no rule
    // fits: Titanfall 2's stand-in is kept, and worldspawn "_cubemapsky" sets it.
    for (V3 &sky : cubemapSkies) sky = Titanfall2::CubemapSky(sky);
    ApexLegends::Bsp::pakfile = Titanfall2::CubemapPakfile(level, origins, cma,
                                                           g_occluders.get(), g_radiance.get(), cubemapSkies, cubemapLights);
    Sys_Printf("  %zu cubemaps rendered into the PAKFILE (%zu bytes)\n", origins.size(), ApexLegends::Bsp::pakfile.size());
}

static bool OccludersBlocked(const Vector3 &from, const Vector3 &to) {
    return g_occluders && g_occluders->blocked(ToV3(from), ToV3(to));
}

static bool OccludersInside(const Vector3 &point) {
    return g_occluders && g_occluders->inside(ToV3(point));
}

// Between texels a curved chart's position is a chord, which can dip under a
// facet edge. Start such rays above the surface, so it does not shadow itself.
static Vector3 TexelRayStart(const SurfaceLightmap_t &surf, float x, float y, const Vector3 &n, float offset) {
    const Vector3 start = ComputeTexelWorldPos(surf, x, y) + n * offset;
    if (surf.texelPositions.empty() || !g_occluders) return start;
    constexpr float kLift = 4.0f;
    double fraction = 0;
    Respawn::Bake::V3 normal{};
    if (g_occluders->firstHit(ToV3(start), ToV3(start + n * kLift), fraction, normal)) return start + n * float(kLift * fraction + 0.5);
    return start;
}

static void BakeLightmapPlanes(std::vector<std::vector<bool>> &computed) {
    // Each texel takes the sun and ambient of the light environment holding it.
    std::vector<const WorldLight_t *> ambients, suns;
    for (std::size_t slot = 0; slot < std::max<std::size_t>(ApexLegends::LightEnvironmentCount(), 1); slot++) {
        ambients.push_back(ApexLegends::EnvironmentWorldLight(slot, emit_skyambient));
        suns.push_back(ApexLegends::EnvironmentWorldLight(slot, emit_skylight));
    }
    std::vector<const WorldLight_t *> statics, realtimes;
    for (const WorldLight_t &light : ApexLegends::Bsp::worldLights) {
        if (light.type == emit_point || light.type == emit_spotlight) (BakeLocalLight(light) ? statics : realtimes).push_back(&light);
    }
    // Sky rays per texel and the filter radius (texels, 0 = off) that smooths
    // sky visibility within each chart. The ray spiral is offset by a 4x4
    // texel pattern, so a 4x4 block samples 16 interleaved ray sets: a fixed
    // spiral turns occluder edges into jagged bands, a random one into noise.
    // Against a 4096-ray reference, 128 rays and radius 1 err least: wider
    // filters blur contact shadows more than they remove noise.
    int kSkyRays = 128, kSkyFilter = 1;
    entities[0].read_keyvalue(kSkyRays, "_skysamples");
    entities[0].read_keyvalue(kSkyFilter, "_skyfilter");
    kSkyRays = std::clamp(kSkyRays, 1, 4096);
    kSkyFilter = std::clamp(kSkyFilter, 0, 8);
    // Diffuse bounces into plane A, with the Titanfall baker's rules and keys: all
    // light counts, the sky's too, and "_bounces" caps them (default: until they
    // converge). Unscaled: baked and realtime light share plane A's unit.
    float kBounceScale = 1.0f;
    int kBounceRays = 64, kBounceFilter = 2, kBounces = 100;
    constexpr double kBounceDistance = 131072;  // across any map, as in the Titanfall baker
    entities[0].read_keyvalue(kBounceScale, "_bouncescale");
    entities[0].read_keyvalue(kBounceRays, "_bouncesamples");
    entities[0].read_keyvalue(kBounceFilter, "_bouncefilter");
    entities[0].read_keyvalue(kBounces, "_bounces");
    kBounces = std::clamp(kBounces, 1, 1000);
    kBounceRays = std::clamp(kBounceRays, 1, 1024);
    kBounceFilter = std::clamp(kBounceFilter, 0, 8);
    const bool bounce = kBounceScale > 0.0f;
    constexpr float kFar = 65536.0f;

    std::atomic<std::size_t> texels{0}, buried{0};
    const auto started = std::chrono::steady_clock::now();
    // Per surface: 8 bytes per texel and whether it was baked; committed below
    // on one thread (computed is a vector<bool>).
    std::vector<std::vector<std::array<uint8_t, 8>>> results(LightmapBuild::surfaces.size());
    std::vector<std::vector<uint8_t>> baked(LightmapBuild::surfaces.size()), usable(LightmapBuild::surfaces.size());
    std::vector<std::vector<Vector3>> starts(LightmapBuild::surfaces.size()), colours(LightmapBuild::surfaces.size()),
                                      incident(LightmapBuild::surfaces.size());
    static constexpr uint8_t kPattern[16] = {0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5};
    Respawn::Bake::detail::parallelFor(LightmapBuild::surfaces.size(), 0, [&](std::size_t s) {
        const SurfaceLightmap_t &surf = LightmapBuild::surfaces[s];
        results[s].assign((size_t)surf.rect.width * surf.rect.height, {});
        baked[s].assign(results[s].size(), 0);
        const bool curved = !surf.texelNormals.empty();
        constexpr float kRayOffset = 0.5f;
        Vector3 t, b;
        ComputeSurfaceBasis(surf.plane, t, b);
        const int width = surf.rect.width, height = surf.rect.height;
        const std::size_t count = (std::size_t)width * height;
        starts[s].assign(count, Vector3(0, 0, 0));
        usable[s].assign(count, 0);
        colours[s].assign(count, Vector3(0, 0, 0));
        incident[s].assign(count, Vector3(0, 0, 0));
        std::vector<float> fractions(count, 0.0f);
        std::vector<Vector3> bents(count, Vector3(0, 0, 0));

        // Pass 1: ray start per texel and its sky visibility.
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                const std::size_t i = (size_t)y * width + x;
                const Vector3 n = TexelNormal(surf, x, y);
                if (curved) ComputeSurfaceBasis(Plane3f(n, 0), t, b);
                // Start just off the surface; nudge within the texel when the
                // centre is buried in a touching brush.
                Vector3 start = TexelRayStart(surf, (float)x, (float)y, n, kRayOffset);
                if (OccludersInside(start)) {
                    bool freed = false;
                    for (int k = 0; k < 8 && !freed; k++) {
                        const float dx = (k & 1 ? 0.4f : -0.4f) * (k < 4 ? 1.0f : 0.5f);
                        const float dy = (k & 2 ? 0.4f : -0.4f) * (k < 4 ? 1.0f : 0.5f);
                        const Vector3 p = TexelRayStart(surf, x + dx, y + dy, n, kRayOffset);
                        if (!OccludersInside(p)) { start = p; freed = true; }
                    }
                    if (!freed) { buried++; continue; }  // dilation fills it from neighbours
                }
                starts[s][i] = start;
                usable[s][i] = 1;

                // Sky: cosine-weighted hemisphere, golden-angle spiral offset per texel.
                const int cell = kPattern[(y & 3) * 4 + (x & 3)];
                const float jitter = (cell + 0.5f) / 16.0f, rotate = std::fmod(cell * 0.754877666f, 1.0f);
                int open = 0;
                Vector3 bent(0, 0, 0);
                for (int k = 0; k < kSkyRays; k++) {
                    const float u = (k + jitter) / kSkyRays;
                    const float a = 6.28318531f * std::fmod(k * 0.618033989f + rotate, 1.0f);
                    const float r = std::sqrt(u), z = std::sqrt(1.0f - u);
                    const Vector3 dir = t * (r * std::cos(a)) + b * (r * std::sin(a)) + n * z;
                    if (!OccludersBlocked(start, start + dir * kFar)) { open++; bent = bent + dir; }
                }
                fractions[i] = open / float(kSkyRays);
                bents[i] = open ? vector3_normalised(bent) * fractions[i] : Vector3(0, 0, 0);
            }
        }
        // Tent filter over unburied texels of this (planar) chart. Directions are
        // weighted by visibility. Texels that differ a lot only mix when they see
        // each other, so light does not leak through a thin wall on the chart.
        if (kSkyFilter > 0) {
            std::vector<float> fOut(fractions);
            std::vector<Vector3> bOut(bents);
            for (int y = 0; y < height; y++) {
                for (int x = 0; x < width; x++) {
                    const std::size_t i = (size_t)y * width + x;
                    if (!usable[s][i]) continue;
                    float sum = 0.0f, total = 0.0f;
                    Vector3 dir(0, 0, 0);
                    for (int dy = -kSkyFilter; dy <= kSkyFilter; dy++) {
                        const int yy = y + dy;
                        if (yy < 0 || yy >= height) continue;
                        for (int dx = -kSkyFilter; dx <= kSkyFilter; dx++) {
                            const int xx = x + dx;
                            if (xx < 0 || xx >= width) continue;
                            const std::size_t j = (size_t)yy * width + xx;
                            if (!usable[s][j]) continue;
                            if (std::abs(fractions[j] - fractions[i]) > 0.25f && OccludersBlocked(starts[s][i], starts[s][j])) continue;
                            const float w = float(kSkyFilter + 1 - std::abs(dx)) * float(kSkyFilter + 1 - std::abs(dy));
                            sum += fractions[j] * w;
                            dir = dir + bents[j] * w;
                            total += w;
                        }
                    }
                    fOut[i] = sum / total;
                    bOut[i] = dir * (1.0f / total);
                }
            }
            fractions.swap(fOut);
            bents.swap(bOut);
        }

        // Pass 2: sun, local lights and encoding.
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                const std::size_t i = (size_t)y * width + x;
                if (!usable[s][i]) continue;
                const Vector3 start = starts[s][i], n = TexelNormal(surf, x, y);
                const float fraction = fractions[i];
                const Vector3 skyVector = vector3_length(bents[i]) > 1e-6f ? vector3_normalised(bents[i]) * std::cbrt(fraction) : Vector3(0, 0, 0);
                const std::size_t environment = ApexLegends::LightEnvironmentAt(start);
                const WorldLight_t *sun = suns[environment < suns.size() ? environment : 0];
                const WorldLight_t *ambient = ambients[environment < ambients.size() ? environment : 0];

                // Sun: four sub-texel rays.
                float sunVisible = 0.0f;
                if (sun) {
                    const Vector3 toSun = sun->normal * -1.0f;
                    if (vector3_dot(n, toSun) > 0.0f) {
                        int lit = 0;
                        for (int k = 0; k < 4; k++) {
                            const Vector3 p = TexelRayStart(surf, x + (k & 1 ? 0.25f : -0.25f), y + (k & 2 ? 0.25f : -0.25f), n, kRayOffset);
                            if (!OccludersBlocked(p, p + toSun * kFar)) lit++;
                        }
                        sunVisible = lit / 4.0f;
                    }
                }

                // Baked colour: static local lights.
                Vector3 colour(0, 0, 0);
                for (const WorldLight_t *light : statics) {
                    const Vector3 toLight = light->origin - start;
                    const float dist = vector3_length(toLight);
                    if (dist < 1.0f) continue;
                    const Vector3 l = toLight * (1.0f / dist);
                    const float lambert = vector3_dot(n, l);
                    if (lambert <= 0.0f) continue;
                    const float scale = ApexLegends::LocalLightFalloff(*light, dist) * ApexLegends::LocalLightSpot(*light, l * -1.0f) * lambert;
                    if (scale <= 0.0f) continue;
                    if (OccludersBlocked(start, light->origin - l * 1.0f)) continue;
                    colour = colour + light->intensity * scale;
                }
                // Everything reaching the surface, for the bounce and the cubemaps. The
                // engine adds the sky itself, from plane B.
                colours[s][i] = colour;
                {
                    Vector3 total = colour;
                    if (ambient) total = total + ambient->intensity * float(fraction);
                    if (sun && sunVisible > 0.0f) total = total + sun->intensity * (sunVisible * std::max(0.0f, float(vector3_dot(n, sun->normal * -1.0f))));
                    for (const WorldLight_t *light : realtimes) {
                        const Vector3 toLight = light->origin - start;
                        const float dist = vector3_length(toLight);
                        if (dist < 1.0f || (light->radius > 0.0f && dist > light->radius)) continue;
                        const Vector3 l = toLight * (1.0f / dist);
                        const float lambert = vector3_dot(n, l);
                        if (lambert <= 0.0f) continue;
                        const float scale = ApexLegends::LocalLightFalloff(*light, dist) * ApexLegends::LocalLightSpot(*light, l * -1.0f) * lambert;
                        if (scale > 0.0f && !OccludersBlocked(start, light->origin - l * 1.0f)) total = total + light->intensity * scale;
                    }
                    incident[s][i] = total;
                }

                const auto planeA = Respawn::Bake::encodeRGBM(ToV3(colour));
                auto planeB = Respawn::Bake::encodeDirection(ToV3(skyVector));
                planeB[3] = static_cast<uint8_t>(std::lround(sunVisible * 255.0f));
                std::array<uint8_t, 8> &out = results[s][(size_t)y * surf.rect.width + x];
                std::memcpy(out.data(), planeA.data(), 4);
                std::memcpy(out.data() + 4, planeB.data(), 4);
                baked[s][(size_t)y * surf.rect.width + x] = 1;
                texels++;
            }
        }
    });
    // Pass 3: the light leaving each surface, then the bounces gathered from it.
    g_radiance = std::make_unique<Respawn::Bake::RadianceGrid>(32.0);
    {
        Respawn::Bake::RadianceGrid &grid = *g_radiance;
        for (std::size_t s = 0; s < LightmapBuild::surfaces.size(); s++) {
            const SurfaceLightmap_t &surf = LightmapBuild::surfaces[s];
            // Average texture colour, linearised; 0.2 when the material has no
            // editor image (Apex materials usually do not).
            Respawn::Bake::V3 albedo{0.2, 0.2, 0.2};
            const shaderInfo_t *shader = surf.shader;
            if (shader->shaderImage && !strEqual(shader->shaderImage->name.c_str(), DEFAULT_IMAGE)) {
                const Color4f &average = shader->averageColor;
                const float range = std::max({average[0], average[1], average[2]}) > 1.0f ? 255.0f : 1.0f;
                const auto linear = [&](float c) { return std::clamp(std::pow(c / range, 2.2), 0.02, 0.9); };
                if (average[0] + average[1] + average[2] > 0.0f) albedo = {linear(average[0]), linear(average[1]), linear(average[2])};
            }
            for (int y = 0; y < surf.rect.height; y++) {
                for (int x = 0; x < surf.rect.width; x++) {
                    const std::size_t i = (size_t)y * surf.rect.width + x;
                    if (!usable[s][i]) continue;
                    const Vector3 &e = incident[s][i];
                    grid.add(ToV3(starts[s][i]), ToV3(TexelNormal(surf, x, y)), {albedo.x * e.x(), albedo.y * e.y(), albedo.z * e.z()}, albedo);
                }
            }
        }
    }
    if (bounce && g_occluders) {
        Respawn::Bake::RadianceGrid &grid = *g_radiance;
        const int done = grid.solve(kBounces, kBounceRays, [&](Respawn::Bake::V3 p, Respawn::Bake::V3 n, std::int32_t *hits) {
            const uint32_t seed = Respawn::Bake::detail::hash(uint32_t(std::int64_t(p.x * 73 + p.y * 179 + p.z * 283)));
            Respawn::Bake::gatherRays(p, n, *g_occluders, kBounceRays, kBounceDistance, seed, false,
                                      [&](int k, Respawn::Bake::V3 point, Respawn::Bake::V3 normal) { hits[k] = grid.cellAt(point, normal); });
        }, 0);
        Sys_Printf("  %d bounces over %zu radiance cells\n", done, grid.size());
        Respawn::Bake::detail::parallelFor(LightmapBuild::surfaces.size(), 0, [&](std::size_t s) {
            const SurfaceLightmap_t &surf = LightmapBuild::surfaces[s];
            const int width = surf.rect.width, height = surf.rect.height;
            std::vector<Vector3> gathered((size_t)width * height, Vector3(0, 0, 0));
            for (int y = 0; y < height; y++) {
                for (int x = 0; x < width; x++) {
                    const std::size_t i = (size_t)y * width + x;
                    if (!usable[s][i]) continue;
                    const uint32_t seed = uint32_t(std::fmod(kPattern[(y & 3) * 4 + (x & 3)] * 0.754877666, 1.0) * 65536.0);
                    const auto light = Respawn::Bake::gatherBounce(ToV3(starts[s][i]), ToV3(TexelNormal(surf, x, y)), *g_occluders, grid,
                                                                   kBounceRays, kBounceDistance, seed);
                    gathered[i] = Vector3(float(light.x), float(light.y), float(light.z));
                }
            }
            for (int y = 0; y < height; y++) {
                for (int x = 0; x < width; x++) {
                    const std::size_t i = (size_t)y * width + x;
                    if (!usable[s][i]) continue;
                    Vector3 sum(0, 0, 0);
                    float total = 0.0f;
                    for (int yy = std::max(0, y - kBounceFilter); yy <= std::min(height - 1, y + kBounceFilter); yy++) {
                        for (int xx = std::max(0, x - kBounceFilter); xx <= std::min(width - 1, x + kBounceFilter); xx++) {
                            const std::size_t j = (size_t)yy * width + xx;
                            if (!usable[s][j]) continue;
                            // Do not leak through a wall that splits the chart.
                            if (j != i && OccludersBlocked(starts[s][i], starts[s][j])) continue;
                            const float w = float(kBounceFilter + 1 - std::abs(xx - x)) * float(kBounceFilter + 1 - std::abs(yy - y));
                            sum = sum + gathered[j] * w;
                            total += w;
                        }
                    }
                    const auto planeA = Respawn::Bake::encodeRGBM(ToV3(colours[s][i] + sum * (kBounceScale / total)));
                    std::memcpy(results[s][i].data(), planeA.data(), 4);
                }
            }
        });
    }
    for (std::size_t s = 0; s < LightmapBuild::surfaces.size(); s++) {
        const SurfaceLightmap_t &surf = LightmapBuild::surfaces[s];
        ApexLegends::LightmapPage_t &page = ApexLegends::Bsp::lightmapPages[surf.rect.pageIndex];
        for (int y = 0; y < surf.rect.height; y++) {
            for (int x = 0; x < surf.rect.width; x++) {
                const size_t i = (size_t)y * surf.rect.width + x;
                if (!baked[s][i]) continue;
                const int px = surf.rect.x + x, py = surf.rect.y + y;
                std::memcpy(&page.pixels[((size_t)py * page.width + px) * 8], results[s][i].data(), 8);
                computed[surf.rect.pageIndex][(size_t)py * page.width + px] = true;
            }
        }
    }
    const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
    Sys_Printf("  baked %zu lightmap texels (%zu buried) with %zu static lights in %.2fs\n",
               texels.load(), buried.load(), statics.size(), seconds);
}

void ApexLegends::EmitLightmaps() 
{

    Sys_FPrintf(SYS_VRB, "--- EmitLightmaps ---\n");
    
    // If no lightmaps were generated, create a minimal stub
    if (ApexLegends::Bsp::lightmapPages.empty()) {
        Sys_Printf("  No lit surfaces, creating minimal lightmap stub\n");
        
        LightmapHeader_t header;
        header.type = 1;           // Type 1 = 8 bytes per pixel
        header.compressedType = 0;
        header.tag = 0;
        header.unknown = 0;
        header.width = 256;
        header.height = 256;
        ApexLegends::Bsp::lightmapHeaders.push_back(header);
        
        // Black stub lightmap - engine applies dynamic ambient/sun from worldLights
        // Engine expects PLANAR format: all direct texels first, then all indirect texels
        // Black (all zeros) prevents bright bleed and lets engine handle dynamic lighting
        size_t numTexels = 256 * 256;
        size_t dataSize = numTexels * 8;  // 4 bytes direct + 4 bytes indirect per texel
        ApexLegends::Bsp::lightmapDataSky.resize(dataSize, 0);
        
        return;
    }
    
    // Bake both planes per texel, tracking which pixels were computed.
    std::vector<std::vector<bool>> computedPixels(ApexLegends::Bsp::lightmapPages.size());
    for (size_t p = 0; p < ApexLegends::Bsp::lightmapPages.size(); p++) {
        const auto &pg = ApexLegends::Bsp::lightmapPages[p];
        computedPixels[p].resize((size_t)pg.width * pg.height, false);
    }
    BakeLightmapPlanes(computedPixels);

    // Dilate (pad) lightmap edges to prevent bilinear filtering from
    // sampling neutral unallocated pixels at surface boundaries.
    // 2 passes of 4-neighbor dilation using computed-pixel bitmap.
    for (size_t pi = 0; pi < ApexLegends::Bsp::lightmapPages.size(); pi++) {
        auto &page = ApexLegends::Bsp::lightmapPages[pi];
        auto &computed = computedPixels[pi];
        int w = page.width;
        int h = page.height;
        
        for (int pass = 0; pass < 2; pass++) {
            std::vector<uint8_t> dilated = page.pixels;
            std::vector<bool> newComputed = computed;
            
            for (int y = 0; y < h; y++) {
                for (int x = 0; x < w; x++) {
                    if (computed[(size_t)y * w + x]) continue;  // Already has computed data
                    
                    int off = (y * w + x) * 8;
                    
                    // Check 4 neighbors for a computed pixel to copy from
                    const int dx[] = {-1, 1, 0, 0};
                    const int dy[] = {0, 0, -1, 1};
                    for (int d = 0; d < 4; d++) {
                        int nx = x + dx[d];
                        int ny = y + dy[d];
                        if (nx < 0 || nx >= w || ny < 0 || ny >= h) continue;
                        
                        if (computed[(size_t)ny * w + nx]) {
                            int noff = (ny * w + nx) * 8;
                            memcpy(&dilated[off], &page.pixels[noff], 8);
                            newComputed[(size_t)y * w + x] = true;
                            break;
                        }
                    }
                }
            }
            
            page.pixels = dilated;
            computed = newComputed;
        }
    }
    
    // Create headers and concatenate pixel data in PLANAR format
    // Engine expects: [all direct texels (4 bytes each)] [all indirect texels (4 bytes each)]
    // NOT interleaved per-texel as stored in page.pixels during building
    for (size_t i = 0; i < ApexLegends::Bsp::lightmapPages.size(); i++) {
        const ApexLegends::LightmapPage_t &page = ApexLegends::Bsp::lightmapPages[i];
        
        LightmapHeader_t header;
        header.type = 1;           // Type 1 = 8 bytes per pixel uncompressed HDR
        header.compressedType = 0;
        header.tag = 0;
        header.unknown = 0;
        header.width = page.width;
        header.height = page.height;
        ApexLegends::Bsp::lightmapHeaders.push_back(header);
        
        // Write planar: all direct texels first, then all indirect texels
        size_t numTexels = (size_t)page.width * page.height;
        size_t baseOffset = ApexLegends::Bsp::lightmapDataSky.size();
        ApexLegends::Bsp::lightmapDataSky.resize(baseOffset + numTexels * 8);
        uint8_t *dst = &ApexLegends::Bsp::lightmapDataSky[baseOffset];
        
        // Sub-texture 0 (direct light): bytes 0-3 of each interleaved texel
        for (size_t t = 0; t < numTexels; t++) {
            size_t srcOff = t * 8;
            dst[t * 4 + 0] = page.pixels[srcOff + 0];
            dst[t * 4 + 1] = page.pixels[srcOff + 1];
            dst[t * 4 + 2] = page.pixels[srcOff + 2];
            dst[t * 4 + 3] = page.pixels[srcOff + 3];
        }
        
        // Sub-texture 1 (indirect light): bytes 4-7 of each interleaved texel
        uint8_t *dst2 = dst + numTexels * 4;
        for (size_t t = 0; t < numTexels; t++) {
            size_t srcOff = t * 8;
            dst2[t * 4 + 0] = page.pixels[srcOff + 4];
            dst2[t * 4 + 1] = page.pixels[srcOff + 5];
            dst2[t * 4 + 2] = page.pixels[srcOff + 6];
            dst2[t * 4 + 3] = page.pixels[srcOff + 7];
        }
    }

    Sys_Printf("  %zu lightmap pages, %.1f KB data\n",
               ApexLegends::Bsp::lightmapHeaders.size(),
               ApexLegends::Bsp::lightmapDataSky.size() / 1024.0f);
}

/*
    GetLightmapUV
    Look up the lightmap UV for a vertex position in a specific mesh
    Returns UV in [0,1] range normalized to the lightmap page
*/
bool ApexLegends::GetLightmapUV(int meshIndex, int vertexIndex, const Vector3 &worldPos, Vector2 &outUV) {
    // Find the lightmap chart this vertex belongs to
    int surfaceIndex = -1;
    if (meshIndex >= 0 && meshIndex < static_cast<int>(LightmapBuild::vertexSurface.size())) {
        const std::vector<int> &map = LightmapBuild::vertexSurface[meshIndex];
        if (vertexIndex >= 0 && vertexIndex < static_cast<int>(map.size())) surfaceIndex = map[vertexIndex];
    }
    if (surfaceIndex >= 0) {
        {
            const SurfaceLightmap_t &surf = LightmapBuild::surfaces[surfaceIndex];
            // Calculate local position relative to surface bounds
            Vector3 localPos = worldPos - surf.worldBounds.mins;
            
            // Project onto tangent/bitangent to get local UV
            float localU = vector3_dot(localPos, surf.tangent);
            float localV = vector3_dot(localPos, surf.bitangent);
            if (meshIndex < static_cast<int>(LightmapBuild::vertexUnwrap.size()) && surf.curved) {
                localU = LightmapBuild::vertexUnwrap[meshIndex][vertexIndex].x();
                localV = LightmapBuild::vertexUnwrap[meshIndex][vertexIndex].y();
            }
            
            // Normalize U/V to [0,1] based on actual tangent-space bounds
            // This properly handles surfaces where vertices can be on either side
            // of the tangent/bitangent directions from the world bounds origin
            float uRange = surf.uMax - surf.uMin;
            float vRange = surf.vMax - surf.vMin;
            
            // Avoid division by zero for degenerate surfaces
            float normalizedU = (uRange > 0.001f) ? (localU - surf.uMin) / uRange : 0.0f;
            float normalizedV = (vRange > 0.001f) ? (localV - surf.vMin) / vRange : 0.0f;
            
            // Convert to texel coordinates within the allocated rect (excluding 0.5 border)
            float texelU = normalizedU * (surf.rect.width - 1);
            float texelV = normalizedV * (surf.rect.height - 1);
            
            // Add offset for rect position in atlas and normalize to [0,1]
            const ApexLegends::LightmapPage_t &page = ApexLegends::Bsp::lightmapPages[surf.rect.pageIndex];
            float atlasU = (surf.rect.x + texelU + 0.5f) / page.width;
            float atlasV = (surf.rect.y + texelV + 0.5f) / page.height;
            
            // Clamp to valid range
            outUV.x() = std::max(0.0f, std::min(1.0f, atlasU));
            outUV.y() = std::max(0.0f, std::min(1.0f, atlasV));
            
            return true;
        }
    }
    
    // No lightmap for this mesh - return center of lightmap page
    // This samples from the bright stub lightmap instead of the corner
    // Using 0.5 ensures we sample from the middle where lighting is uniform
    outUV = Vector2(0.5f, 0.5f);
    return false;
}


/*
    GetLightmapOrigin
    Top-left texel of the mesh's lightmap charts on its page (mesh record
    fields [5..6]); 0xFFFF when the mesh has no lightmap.
*/
void ApexLegends::GetLightmapOrigin(int meshIndex, uint16_t &x, uint16_t &y) {
    int minX = INT_MAX, minY = INT_MAX;
    for (const SurfaceLightmap_t &surf : LightmapBuild::surfaces) {
        if (surf.meshIndex != meshIndex) continue;
        minX = std::min(minX, surf.rect.x);
        minY = std::min(minY, surf.rect.y);
    }
    x = minX == INT_MAX ? 0xFFFF : static_cast<uint16_t>(minX);
    y = minY == INT_MAX ? 0xFFFF : static_cast<uint16_t>(minY);
}


/*
    GetLightmapPageIndex
    Get the lightmap page index for a mesh
    Returns 0 (stub page) if mesh has no specific lightmap allocation
    The stub lightmap page always exists with bright neutral lighting
*/
int16_t ApexLegends::GetLightmapPageIndex(int meshIndex) {
    for (const SurfaceLightmap_t &surf : LightmapBuild::surfaces) {
        if (surf.meshIndex == meshIndex) {
            return static_cast<int16_t>(surf.rect.pageIndex);
        }
    }
    // Return 0 (default stub page) for meshes without specific lightmap allocation
    // This ensures all LIT_BUMP meshes have a valid bright lightmap
    return 0;
}


/*
    EmitLightProbes
    Generate light probe data for ambient lighting on a 3D grid
    
    Light probes provide ambient lighting for dynamic entities (players, props).
    Probes are placed on a grid throughout the playable space.
    The engine uses a binary tree to look up probes spatially.
    
    Structure hierarchy:
    - LightProbeParentInfo: Associates probes with brush models (0 = worldspawn)
    - LightProbeTree: Binary tree for spatial lookup
    - LightProbeRef: Spatial reference to a probe
    - LightProbe: Actual ambient data (SH coefficients + static light refs)
*/

// Parse "_light" key format: "R G B brightness" (e.g., "255 252 242 510")
// Returns normalized RGB color (0-1) and brightness multiplier
static bool ParseLightKey(const char *value, Vector3 &outColor, float &outBrightness) {
    if (!value || !value[0]) return false;
    
    float r, g, b, brightness;
    if (sscanf(value, "%f %f %f %f", &r, &g, &b, &brightness) == 4) {
        // sRGB to linear conversion, then normalize to 0-1 range
        outColor[0] = std::pow(r / 255.0f, 2.2f);
        outColor[1] = std::pow(g / 255.0f, 2.2f);
        outColor[2] = std::pow(b / 255.0f, 2.2f);
        outBrightness = brightness;
        return true;
    }
    // Try 3-component format (no brightness)
    if (sscanf(value, "%f %f %f", &r, &g, &b) == 3) {
        outColor[0] = std::pow(r / 255.0f, 2.2f);
        outColor[1] = std::pow(g / 255.0f, 2.2f);
        outColor[2] = std::pow(b / 255.0f, 2.2f);
        outBrightness = 1.0f;
        return true;
    }
    return false;
}

// Sky of one light environment slot, from its light_environment entity and world lights
static SkyEnvironment GetSkyEnvironment(std::size_t slot) {
    SkyEnvironment sky;
    sky.ambientColor = Vector3(0.65f, 0.55f, 0.45f);  // Default warm outdoor
    sky.ambientIntensity = 100.0f / 255.0f;             // Default ambient (worldlight scale)
    sky.sunDir = Vector3(0.5f, 0.5f, -0.707f);        // Default: sun from upper-right
    sky.sunColor = Vector3(1.0f, 0.95f, 0.85f);       // Default warm sunlight
    sky.sunIntensity = 200.0f / 255.0f;                // Default sun (worldlight scale)
    sky.sunAngularExtent = 0.0f;                       // Default: hard sun shadows
    sky.valid = false;
    
    bool foundSkyAmbient = false;
    bool foundSkyLight = false;
    
    // First, try to get data directly from light_environment entity
    // This is more reliable as it reads the raw _light and _ambient keys
    for (const entity_t &entity : entities) {
        if (&entity == ApexLegends::LightEnvironmentEntity(slot)) {
            // Get sun color from _light key (format: "R G B brightness")
            const char *lightValue = entity.valueForKey("_light");
            Vector3 lightColor;
            float brightness;
            if (ParseLightKey(lightValue, lightColor, brightness)) {
                sky.sunColor = lightColor;
                // Divide by 255 to match worldlight scale (same as VRAD's ExportDirectLightsToWorldLights)
                // This keeps sun and point light intensities on the same scale in lightmap baking
                sky.sunIntensity = brightness / 255.0f;
                foundSkyLight = true;
                Sys_Printf("  light_environment _light: %s (intensity=%.4f)\n", lightValue, sky.sunIntensity);
            }
            
            // Get ambient color from _ambient key
            const char *ambientValue = entity.valueForKey("_ambient");
            Vector3 ambientColor;
            float ambientBrightness;
            if (ParseLightKey(ambientValue, ambientColor, ambientBrightness)) {
                sky.ambientColor = ambientColor;
                sky.ambientIntensity = ambientBrightness / 255.0f;
                foundSkyAmbient = true;
                Sys_Printf("  light_environment _ambient: %s (intensity=%.4f)\n", ambientValue, sky.ambientIntensity);
            }
            
            // Parse SunSpreadAngle for soft sun shadows (VRAD behavior)
            float sunSpreadAngle = entity.floatForKey("SunSpreadAngle", "0");
            if (sunSpreadAngle > 0.0f) {
                sky.sunAngularExtent = std::sin(sunSpreadAngle * (float)(M_PI / 180.0));
                Sys_Printf("  SunSpreadAngle: %.1f (extent=%.4f)\n", sunSpreadAngle, sky.sunAngularExtent);
            }

            // Get sun direction from angles or pitch/SunSpreadAngle
            Vector3 angles;
            if (entity.read_keyvalue(angles, "angles")) {
                // Convert angles to direction vector
                float pitch = angles[0] * (M_PI / 180.0f);
                float yaw = angles[1] * (M_PI / 180.0f);
                sky.sunDir[0] = std::cos(yaw) * std::cos(pitch);
                sky.sunDir[1] = std::sin(yaw) * std::cos(pitch);
                sky.sunDir[2] = -std::sin(pitch);
                float len = std::sqrt(sky.sunDir[0]*sky.sunDir[0] + sky.sunDir[1]*sky.sunDir[1] + sky.sunDir[2]*sky.sunDir[2]);
                if (len > 0.001f) {
                    sky.sunDir = sky.sunDir * (1.0f / len);
                }
            }
            
            break;  // this slot's light_environment
        }
    }
    
    // Fallback: try to get data from worldlights if not found in entity
    if (!foundSkyAmbient || !foundSkyLight) {
        for (const WorldLight_t *candidate : {ApexLegends::EnvironmentWorldLight(slot, emit_skyambient),
                                              ApexLegends::EnvironmentWorldLight(slot, emit_skylight)}) {
            if (!candidate) continue;
            const WorldLight_t &light = *candidate;
            if (light.type == 5 && !foundSkyAmbient) {  // emit_skyambient
                float maxIntensity = std::max({light.intensity[0], light.intensity[1], light.intensity[2], 1.0f});
                sky.ambientColor[0] = light.intensity[0] / maxIntensity;
                sky.ambientColor[1] = light.intensity[1] / maxIntensity;
                sky.ambientColor[2] = light.intensity[2] / maxIntensity;
                sky.ambientIntensity = maxIntensity;
                foundSkyAmbient = true;
            }
            if (light.type == 3 && !foundSkyLight) {  // emit_skylight (sun)
                sky.sunDir = Vector3(light.normal[0], light.normal[1], light.normal[2]);
                float len = std::sqrt(sky.sunDir[0]*sky.sunDir[0] + sky.sunDir[1]*sky.sunDir[1] + sky.sunDir[2]*sky.sunDir[2]);
                if (len > 0.001f) {
                    sky.sunDir = sky.sunDir * (1.0f / len);
                }
                float maxIntensity = std::max({light.intensity[0], light.intensity[1], light.intensity[2], 1.0f});
                sky.sunColor[0] = light.intensity[0] / maxIntensity;
                sky.sunColor[1] = light.intensity[1] / maxIntensity;
                sky.sunColor[2] = light.intensity[2] / maxIntensity;
                // Use raw intensity for realistic HDR values
                sky.sunIntensity = maxIntensity;
                foundSkyLight = true;
            }
        }
    }
    
    sky.valid = true;
    
    if (!foundSkyAmbient) {
        Sys_Warning("No emit_skyambient found, using default\n");
    }
    if (!foundSkyLight) {
        Sys_Warning("No emit_skylight found, using default sun direction\n");
    }
    
    return sky;
}

// Simple ray-triangle intersection using Möller–Trumbore algorithm
// Returns true if ray hits triangle, sets t to distance
static bool RayTriangleIntersect(const Vector3 &rayOrigin, const Vector3 &rayDir,
                                  const Vector3 &v0, const Vector3 &v1, const Vector3 &v2,
                                  float &t) {
    const float EPSILON = 0.0001f;
    
    Vector3 edge1 = v1 - v0;
    Vector3 edge2 = v2 - v0;
    Vector3 h = vector3_cross(rayDir, edge2);
    float a = vector3_dot(edge1, h);
    
    if (a > -EPSILON && a < EPSILON)
        return false;  // Ray parallel to triangle
    
    float f = 1.0f / a;
    Vector3 s = rayOrigin - v0;
    float u = f * vector3_dot(s, h);
    
    if (u < 0.0f || u > 1.0f)
        return false;
    
    Vector3 q = vector3_cross(s, edge1);
    float v = f * vector3_dot(rayDir, q);
    
    if (v < 0.0f || u + v > 1.0f)
        return false;
    
    t = f * vector3_dot(edge2, q);
    
    return t > EPSILON;  // Hit in front of ray origin
}

// Fallback brute-force ray tracing (used when HIPRT is not available)
static bool TraceRayAgainstMeshes_Fallback(const Vector3 &origin, const Vector3 &dir, float maxDist) {
    float closestHit = maxDist;
    
    for (const Shared::Mesh_t &mesh : Shared::meshes) {
        // Skip sky surfaces - we want to detect hitting sky as "not blocked"
        if (mesh.shaderInfo && (mesh.shaderInfo->compileFlags & C_SKY))
            continue;
        
        // Quick bounds check
        // Expand bounds slightly for the ray
        MinMax expandedBounds = mesh.minmax;
        expandedBounds.mins -= Vector3(1, 1, 1);
        expandedBounds.maxs += Vector3(1, 1, 1);
        
        // Simple ray-box intersection check for early out
        // Check if origin is inside or ray intersects box
        bool mayIntersect = true;
        for (int axis = 0; axis < 3; axis++) {
            if (origin[axis] < expandedBounds.mins[axis] && dir[axis] <= 0) mayIntersect = false;
            if (origin[axis] > expandedBounds.maxs[axis] && dir[axis] >= 0) mayIntersect = false;
        }
        if (!mayIntersect) continue;
        
        // Test all triangles in mesh
        for (size_t i = 0; i + 2 < mesh.triangles.size(); i += 3) {
            const Vector3 &v0 = mesh.vertices[mesh.triangles[i]].xyz;
            const Vector3 &v1 = mesh.vertices[mesh.triangles[i + 1]].xyz;
            const Vector3 &v2 = mesh.vertices[mesh.triangles[i + 2]].xyz;
            
            float t;
            if (RayTriangleIntersect(origin, dir, v0, v1, v2, t)) {
                if (t < closestHit) {
                    return true;  // Found a hit, ray is blocked
                }
            }
        }
    }
    
    return false;  // No hit, ray reaches destination
}

// Trace a ray against all mesh geometry
// Uses HIPRT BVH acceleration when available, falls back to brute force
// Returns true if something is hit within maxDist
static bool TraceRayAgainstMeshes(const Vector3 &origin, const Vector3 &dir, float maxDist) {
    // Brush occluders (BuildLightOccluders) when available: a BVH, not a scan.
    if (g_occluders) return OccludersBlocked(origin, origin + dir * maxDist);
    // Use HIPRT if scene is ready (much faster - O(log n) vs O(n))
    if (HIPRTTrace::IsSceneReady()) {
        return HIPRTTrace::TestVisibility(origin, dir, maxDist);
    }
    
    // Fallback to brute force ray tracing
    return TraceRayAgainstMeshes_Fallback(origin, dir, maxDist);
}


/*
    ProbeBatchVisibility / ProbeBatchDistance
    Batched probe rays: HIPRT when its scene is ready, else the CPU tracer
    (brush occluders) across threads. Probe placement and lighting used to
    trace only through HIPRT, so builds without it treated every ray as a
    miss: probes landed in the void and sealed rooms saw the sun (APEX-16).
    The CPU distance is bisected to about 1/512 of maxDist; misses are -1.
*/
static void ProbeBatchVisibility(const std::vector<Vector3> &origins, const std::vector<Vector3> &dirs,
                                 const std::vector<float> &maxDists, std::vector<uint8_t> &hits) {
    if (origins.empty()) return;
    if (HIPRTTrace::IsSceneReady()) {
        HIPRTTrace::BatchTestVisibility(static_cast<int>(origins.size()), origins.data(), dirs.data(),
                                        maxDists.data(), hits.data());
        return;
    }
    Respawn::Bake::detail::parallelFor(origins.size(), 0, [&](std::size_t i) {
        hits[i] = TraceRayAgainstMeshes(origins[i], dirs[i], maxDists[i]) ? 1 : 0;
    });
}

static void ProbeBatchDistance(const std::vector<Vector3> &origins, const std::vector<Vector3> &dirs,
                               const std::vector<float> &maxDists, std::vector<float> &dists) {
    if (origins.empty()) return;
    if (HIPRTTrace::IsSceneReady()) {
        HIPRTTrace::BatchTraceRay(static_cast<int>(origins.size()), origins.data(), dirs.data(),
                                  maxDists.data(), dists.data());
        return;
    }
    Respawn::Bake::detail::parallelFor(origins.size(), 0, [&](std::size_t i) {
        float lo = 0.0f, hi = maxDists[i];
        if (!TraceRayAgainstMeshes(origins[i], dirs[i], hi)) { dists[i] = -1.0f; return; }
        for (int step = 0; step < 9; step++) {
            const float mid = 0.5f * (lo + hi);
            (TraceRayAgainstMeshes(origins[i], dirs[i], mid) ? hi : lo) = mid;
        }
        dists[i] = hi;
    });
}

/*
    TraceRayGetSurfaceColor
    Trace a ray and return the color of the hit surface.
    Uses texture sampling when available for accurate color bleeding.
    
    Returns true if a surface was hit, with outColor set to the surface color.
    The color is normalized to 0-1 range for use in radiosity calculations.
*/
static bool TraceRayGetSurfaceColor(const Vector3 &origin, const Vector3 &dir, 
                                    float maxDist, Vector3 &outColor, float &outDist) {
    // Default neutral gray if we can't sample
    outColor = Vector3(0.5f, 0.5f, 0.5f);
    outDist = maxDist;
    
    // Try HIPRT extended trace for UV coordinates
    if (HIPRTTrace::IsSceneReady()) {
        float hitDist;
        Vector3 hitNormal;
        int meshIndex;
        Vector2 hitUV;
        int primID;
        
        if (HIPRTTrace::TraceRayExtended(origin, dir, maxDist, hitDist, hitNormal, 
                                          meshIndex, hitUV, primID)) {
            outDist = hitDist;
            
            // Get the mesh and its shader
            if (meshIndex >= 0 && meshIndex < static_cast<int>(Shared::meshes.size())) {
                const Shared::Mesh_t &mesh = Shared::meshes[meshIndex];
                
                if (mesh.shaderInfo) {
                    // Try to sample the actual texture
                    if (mesh.shaderInfo->shaderImage && 
                        mesh.shaderInfo->shaderImage->pixels &&
                        mesh.shaderInfo->shaderImage->width > 0 && 
                        mesh.shaderInfo->shaderImage->height > 0) {
                        
                        Color4f texColor;
                        if (RadSampleImage(mesh.shaderInfo->shaderImage->pixels,
                                          mesh.shaderInfo->shaderImage->width,
                                          mesh.shaderInfo->shaderImage->height,
                                          hitUV, texColor)) {
                            // Convert from 0-255 to 0-1 range
                            outColor[0] = texColor[0] / 255.0f;
                            outColor[1] = texColor[1] / 255.0f;
                            outColor[2] = texColor[2] / 255.0f;
                            return true;
                        }
                    }
                    
                    // Fall back to shader average color if available
                    if (mesh.shaderInfo->averageColor[0] > 0 || 
                        mesh.shaderInfo->averageColor[1] > 0 || 
                        mesh.shaderInfo->averageColor[2] > 0) {
                        outColor[0] = mesh.shaderInfo->averageColor[0] / 255.0f;
                        outColor[1] = mesh.shaderInfo->averageColor[1] / 255.0f;
                        outColor[2] = mesh.shaderInfo->averageColor[2] / 255.0f;
                        return true;
                    }
                    
                    // Fall back to shader color if set
                    if (mesh.shaderInfo->color[0] > 0 || 
                        mesh.shaderInfo->color[1] > 0 || 
                        mesh.shaderInfo->color[2] > 0) {
                        outColor = mesh.shaderInfo->color;
                        return true;
                    }
                }
            }
            return true;  // Hit something, even if we couldn't get color
        }
        return false;  // No hit
    }
    
    // Fallback: just do visibility check, use neutral color
    if (TraceRayAgainstMeshes_Fallback(origin, dir, maxDist)) {
        return true;
    }
    return false;
}


// =============================================================================
// SOURCE SDK STYLE LIGHT PROBE COMPUTATION
// Adapted from leaf_ambient_lighting.cpp
// =============================================================================

/*
    ComputeAmbientFromSphericalSamples
    Sample lighting from 162 directions and accumulate into 6-sided ambient cube.
    This is the core of Source SDK's ambient lighting computation.
    
    The 6-sided cube stores lighting from each major axis direction:
    - cube[0] = +X, cube[1] = -X
    - cube[2] = +Y, cube[3] = -Y  
    - cube[4] = +Z, cube[5] = -Z
    
    Enhanced with texture color sampling for accurate color bleeding.
*/
/*
    ProbeSkyBounce
    Scale for the probes' neutral bounce term: the share of the probe's sphere
    rays that reach sky, doubled and capped at 1 (an open yard sees about half
    sky and keeps full bounce). A sealed room gets none. The old fixed bounce
    gave every probe in sealed, unlit rooms SH DC 0.12, so characters were lit
    in the dark (APEX-16, S3 client, 28 Nov 2026).
*/
static float ProbeSkyBounce(const std::vector<uint8_t> &dirHits, size_t probe) {
    int open = 0;
    for (int d = 0; d < NUM_SPHERE_NORMALS; d++)
        if (!dirHits[probe * NUM_SPHERE_NORMALS + d]) open++;
    return std::min(1.0f, 2.0f * open / NUM_SPHERE_NORMALS);
}

static void ComputeAmbientFromSphericalSamples(const Vector3 &position, 
                                                const SkyEnvironment &sky,
                                                Vector3 lightBoxColor[6]) {
    // Initialize cube to zero
    for (int i = 0; i < 6; i++) {
        lightBoxColor[i] = Vector3(0, 0, 0);
    }
    
    // Sample lighting from 162 uniformly distributed directions
    Vector3 radcolor[NUM_SPHERE_NORMALS];
    
    for (int i = 0; i < NUM_SPHERE_NORMALS; i++) {
        const Vector3 &dir = g_SphereNormals[i];
        radcolor[i] = Vector3(0, 0, 0);
        
        // Trace ray in this direction with offset to avoid self-intersection
        Vector3 rayOrigin = position + dir * 2.0f;
        
        Vector3 surfaceColor;
        float hitDist;
        if (!TraceRayGetSurfaceColor(rayOrigin, dir, LIGHT_PROBE_TRACE_DIST, surfaceColor, hitDist)) {
            // Ray reached sky - add sky contribution (normalized 0-1 range)
            // Probes use normalized colors; SH conversion handles final scaling
            
            // Sky ambient contribution (uniform from all directions)
            radcolor[i] = radcolor[i] + sky.ambientColor;
            
            // Sun contribution (directional, only if facing sun)
            float sunDot = vector3_dot(dir, sky.sunDir * -1.0f);
            if (sunDot > 0) {
                radcolor[i] = radcolor[i] + sky.sunColor * sunDot;
            }
            
            // Additional hemisphere sky gradient (brighter toward zenith)
            float upDot = dir[2];  // Z is up
            if (upDot > 0) {
                radcolor[i] = radcolor[i] + sky.ambientColor * (upDot * 0.5f);
            }
        } else {
            // Ray hit geometry - use surface color for bounce lighting
            Vector3 bounceColor;
            bounceColor[0] = sky.ambientColor[0] * surfaceColor[0];
            bounceColor[1] = sky.ambientColor[1] * surfaceColor[1];
            bounceColor[2] = sky.ambientColor[2] * surfaceColor[2];
            
            // Distance falloff - closer surfaces contribute more
            float distFactor = 1.0f;
            if (hitDist < 512.0f) {
                distFactor = 1.0f + (512.0f - hitDist) / 512.0f * 0.5f;
            }
            
            // Normalized bounce (0-1 range)
            radcolor[i] = bounceColor * (0.4f * distFactor);
        }
    }
    
    // Accumulate samples into 6-sided ambient cube
    // Each cube side gets contribution from directions facing that side
    for (int j = 0; j < 6; j++) {
        float totalWeight = 0.0f;
        
        for (int i = 0; i < NUM_SPHERE_NORMALS; i++) {
            float weight = vector3_dot(g_SphereNormals[i], g_BoxDirections[j]);
            if (weight > 0) {
                totalWeight += weight;
                lightBoxColor[j] = lightBoxColor[j] + radcolor[i] * weight;
            }
        }
        
        // Normalize by total weight
        if (totalWeight > 0.0f) {
            lightBoxColor[j] = lightBoxColor[j] * (1.0f / totalWeight);
        }
    }
    
    // Add contribution from point lights (emit_surface lights)
    // Similar to Source SDK's AddEmitSurfaceLights
    for (const WorldLight_t &light : ApexLegends::Bsp::worldLights) {
        // Skip non-point lights
        if (light.type == emit_skyambient || light.type == emit_skylight) {
            continue;
        }
        
        // Check visibility to this light
        Vector3 lightPos(light.origin[0], light.origin[1], light.origin[2]);
        Vector3 delta = lightPos - position;
        float distSq = vector3_dot(delta, delta);
        
        if (distSq < 1.0f) continue;  // Too close
        
        float dist = std::sqrt(distSq);
        Vector3 dirToLight = delta * (1.0f / dist);
        
        // Check if light is blocked (with offset to avoid self-intersection)
        Vector3 shadowOrigin = position + dirToLight * 2.0f;
        if (TraceRayAgainstMeshes(shadowOrigin, dirToLight, dist - 4.0f)) {
            continue;  // Light is occluded
        }
        
        // Distance attenuation (matching VRAD formula used in lightmap baking)
        float evalDist = std::max(dist, 1.0f);
        float falloff = ApexLegends::LocalLightFalloff(light, evalDist);
        
        // Light intensity - use raw intensity (VRAD-scale)
        Vector3 lightColor = light.intensity;
        
        // Add to appropriate cube sides based on direction
        for (int i = 0; i < 6; i++) {
            float weight = vector3_dot(dirToLight, g_BoxDirections[i]);
            if (weight > 0) {
                lightBoxColor[i] = lightBoxColor[i] + lightColor * (weight * falloff);
            }
        }
    }
}

// Helper to clamp float to int16 range before casting
static int16_t ClampToInt16(float value) {
    return static_cast<int16_t>(std::clamp(value, -32768.0f, 32767.0f));
}

/*
    ConvertCubeToSphericalHarmonics
    Convert 6-sided ambient cube to L1 spherical harmonics format used by Apex.
    
    Apex uses 4 coefficients per color channel:
    - [0] = X gradient (difference between +X and -X)
    - [1] = Y gradient (difference between +Y and -Y)
    - [2] = Z gradient (difference between +Z and -Z)
    - [3] = DC (average/constant term)
    
    Based on official map analysis:
    - DC values typically range from 0 to 3500 for normally lit areas
    - Gradient values range from -3500 to +3500
    - Input cube colors should be in 0-1 normalized range
*/
static void ConvertCubeToSphericalHarmonics(const Vector3 lightBoxColor[6], LightProbe_t &probe) {

    const float shScale = 8192.0f;
    
    for (int channel = 0; channel < 3; channel++) {
        // Extract color components for this channel from each cube side
        float posX = lightBoxColor[0][channel];  // +X
        float negX = lightBoxColor[1][channel];  // -X
        float posY = lightBoxColor[2][channel];  // +Y
        float negY = lightBoxColor[3][channel];  // -Y
        float posZ = lightBoxColor[4][channel];  // +Z
        float negZ = lightBoxColor[5][channel];  // -Z
        
        // DC term = average of all sides
        float dc = (posX + negX + posY + negY + posZ + negZ) / 6.0f;
        
        // Directional gradients (difference between opposite sides)
        // These encode the directional variation in lighting
        float gradX = (posX - negX) * 0.5f;
        float gradY = (posY - negY) * 0.5f;
        float gradZ = (posZ - negZ) * 0.5f;
        
        // Store in probe (scale to int16 range)
        probe.ambientSH[channel][0] = ClampToInt16(gradX * shScale);  // X gradient
        probe.ambientSH[channel][1] = ClampToInt16(gradY * shScale);  // Y gradient
        probe.ambientSH[channel][2] = ClampToInt16(gradZ * shScale);  // Z gradient
        probe.ambientSH[channel][3] = ClampToInt16(dc * shScale);     // DC (ambient)
    }
}

/*
    IsPositionInsideSolid
    Check if a position is inside solid geometry using 6-directional ray tests.
*/
static bool IsPositionInsideSolid(const Vector3 &pos, float testDist = 32.0f) {
    // Trace in all 6 cardinal directions - if all hit nearby, we're inside solid
    // Use small offset to avoid false positives from nearby surfaces
    float offset = 2.0f;
    bool hitPosX = TraceRayAgainstMeshes(pos + Vector3(offset, 0, 0), Vector3(1, 0, 0), testDist);
    bool hitNegX = TraceRayAgainstMeshes(pos + Vector3(-offset, 0, 0), Vector3(-1, 0, 0), testDist);
    bool hitPosY = TraceRayAgainstMeshes(pos + Vector3(0, offset, 0), Vector3(0, 1, 0), testDist);
    bool hitNegY = TraceRayAgainstMeshes(pos + Vector3(0, -offset, 0), Vector3(0, -1, 0), testDist);
    bool hitPosZ = TraceRayAgainstMeshes(pos + Vector3(0, 0, offset), Vector3(0, 0, 1), testDist);
    bool hitNegZ = TraceRayAgainstMeshes(pos + Vector3(0, 0, -offset), Vector3(0, 0, -1), testDist);
    
    return hitPosX && hitNegX && hitPosY && hitNegY && hitPosZ && hitNegZ;
}

/*
    GetDistanceToNearestSurface
    Returns approximate distance to nearest geometry in any direction.
    Also returns push direction to move away from surfaces.
*/
static float GetDistanceToNearestSurface(const Vector3 &pos, Vector3 &outPushDir) {
    float minDist = FLT_MAX;
    outPushDir = Vector3(0, 0, 0);
    
    // Test cardinal directions
    const Vector3 testDirs[6] = {
        Vector3(1, 0, 0), Vector3(-1, 0, 0),
        Vector3(0, 1, 0), Vector3(0, -1, 0),
        Vector3(0, 0, 1), Vector3(0, 0, -1)
    };
    
    for (int i = 0; i < 6; i++) {
        const Vector3 &dir = testDirs[i];
        float offset = 2.0f;
        
        // Use HIPRT for precise distance if available
        if (HIPRTTrace::IsSceneReady()) {
            float hitDist;
            Vector3 hitNormal;
            int meshIndex;
            if (HIPRTTrace::TraceRay(pos + dir * offset, dir, 512.0f, hitDist, hitNormal, meshIndex)) {
                if (hitDist < minDist) {
                    minDist = hitDist;
                    outPushDir = dir * -1.0f;  // Push away from nearest surface
                }
            }
        } else {
            // Fallback: binary search to find approximate distance
            for (float testDist = 16.0f; testDist <= 512.0f; testDist *= 2.0f) {
                if (TraceRayAgainstMeshes(pos + dir * offset, dir, testDist)) {
                    if (testDist < minDist) {
                        minDist = testDist;
                        outPushDir = dir * -1.0f;
                    }
                    break;
                }
            }
        }
    }
    
    return minDist;
}

/*
    PushProbeAwayFromSurfaces
    Move probe position to maintain minimum distance from geometry.
*/
static Vector3 PushProbeAwayFromSurfaces(const Vector3 &pos, float minDistance) {
    Vector3 result = pos;
    
    // Iteratively push away from surfaces
    for (int iter = 0; iter < 4; iter++) {
        Vector3 pushDir;
        float nearestDist = GetDistanceToNearestSurface(result, pushDir);
        
        if (nearestDist >= minDistance) {
            break;  // Far enough from surfaces
        }
        
        // Push position away from nearest surface
        float pushAmount = minDistance - nearestDist + 8.0f;  // Extra padding
        result = result + pushDir * pushAmount;
    }
    
    return result;
}

/*
    GenerateProbePositionsVoronoi
    Generate light probe positions using Voronoi spatial binning.

    Algorithm:
    1. Collect seed points: geometry surface samples + floor-traced positions
    2. Batch GPU solid rejection of all seeds
    3. 3D Voronoi spatial binning: partition world into cubic cells, centroid per cell
    4. Validate: batch solid rejection + surface push + minimum spacing filter
*/
static void GenerateProbePositionsVoronoi(const MinMax &worldBounds,
                                          std::vector<Vector3> &probePositions) {
    Sys_Printf("  Generating Voronoi probe positions...\n");
    auto startTime = std::chrono::high_resolution_clock::now();

    constexpr float PROBE_ELEVATION     = 64.0f;   // Height above surface samples
    constexpr float MIN_SURFACE_DIST    = 64.0f;   // Minimum distance from geometry
    constexpr float SOLID_TEST_DIST     = 32.0f;   // Ray length for inside-solid test
    constexpr float FLOOR_GRID_SPACING  = 96.0f;   // Grid spacing for floor probes
    constexpr float FLOOR_PROBE_HEIGHT  = 64.0f;   // Height above detected floors

    const Vector3 cardinalDirs[6] = {
        Vector3(1,0,0), Vector3(-1,0,0),
        Vector3(0,1,0), Vector3(0,-1,0),
        Vector3(0,0,1), Vector3(0,0,-1)
    };

    // =========================================================================
    // Step 1: Collect seed points from geometry and floor traces
    // =========================================================================
    std::vector<Vector3> seeds;
    seeds.reserve(65536);

    // Tight bounds from non-sky geometry
    MinMax meshBounds;
    for (const Shared::Mesh_t &mesh : Shared::meshes) {
        if (mesh.shaderInfo && (mesh.shaderInfo->compileFlags & C_SKY))
            continue;
        meshBounds.extend(mesh.minmax.mins);
        meshBounds.extend(mesh.minmax.maxs);
    }
    if (!meshBounds.valid()) meshBounds = worldBounds;

    // Geometry surface samples: subsampled vertices + face centers, elevated
    for (const Shared::Mesh_t &mesh : Shared::meshes) {
        if (mesh.shaderInfo && (mesh.shaderInfo->compileFlags & C_SKY))
            continue;

        for (size_t v = 0; v < mesh.vertices.size(); v += 4) {
            seeds.push_back(mesh.vertices[v].xyz + Vector3(0, 0, PROBE_ELEVATION));
        }
        for (size_t t = 0; t + 2 < mesh.triangles.size(); t += 3) {
            Vector3 center = (mesh.vertices[mesh.triangles[t]].xyz +
                              mesh.vertices[mesh.triangles[t+1]].xyz +
                              mesh.vertices[mesh.triangles[t+2]].xyz) * (1.0f / 3.0f);
            seeds.push_back(center + Vector3(0, 0, PROBE_ELEVATION));
        }
    }

    // Floor-traced grid probes (integrated into seeds, not bolted on later)
    {
        Vector3 meshSize = meshBounds.maxs - meshBounds.mins;
        int gridX = std::clamp((int)std::ceil(meshSize[0] / FLOOR_GRID_SPACING), 1, 256);
        int gridY = std::clamp((int)std::ceil(meshSize[1] / FLOOR_GRID_SPACING), 1, 256);

        for (int iy = 0; iy < gridY; iy++) {
            for (int ix = 0; ix < gridX; ix++) {
                float posX = meshBounds.mins[0] + (ix + 0.5f) * (meshSize[0] / gridX);
                float posY = meshBounds.mins[1] + (iy + 0.5f) * (meshSize[1] / gridY);

                // Trace downward from top of mesh bounds to find floor
                Vector3 rayStart(posX, posY, meshBounds.maxs[2] - 8.0f);
                float maxTrace = meshSize[2] + 16.0f;

                // Every floor down the column, top to bottom (upward-facing
                // hits outside solid brushes); the top floor alone missed
                // lower storeys.
                Vector3 origin = rayStart;
                float reach = maxTrace;
                for (int floors = 0; floors < 16 && reach > 0.0f; floors++) {
                    float hitDist;
                    Vector3 hitNormal;
                    int meshIdx;
                    if (!HIPRTTrace::TraceRay(origin, Vector3(0, 0, -1), reach, hitDist, hitNormal, meshIdx)) break;
                    const float floorZ = origin[2] - hitDist;
                    if (hitNormal[2] > 0.1f && !OccludersInside(Vector3(posX, posY, floorZ + 1.0f)))
                        seeds.push_back(Vector3(posX, posY, floorZ + FLOOR_PROBE_HEIGHT));
                    origin[2] = floorZ - 1.0f;
                    while (origin[2] > meshBounds.mins[2] && OccludersInside(origin)) origin[2] -= 8.0f;
                    reach = origin[2] - meshBounds.mins[2] + 8.0f;
                }
            }
        }
    }

    Sys_FPrintf(SYS_VRB, "    Collected %zu seed points\n", seeds.size());

    if (seeds.empty()) {
        probePositions.push_back((worldBounds.mins + worldBounds.maxs) * 0.5f);
        Sys_Printf("  No seeds, using world center\n");
        return;
    }

    // =========================================================================
    // Step 2: Batch solid rejection of all seeds
    // =========================================================================
    std::vector<Vector3> validSeeds;
    {
        size_t N = seeds.size();
        size_t totalRays = N * 6;
        std::vector<Vector3> rayOrigins(totalRays);
        std::vector<Vector3> rayDirs(totalRays);
        std::vector<float>   rayMaxDists(totalRays, SOLID_TEST_DIST);

        for (size_t i = 0; i < N; i++) {
            for (int d = 0; d < 6; d++) {
                size_t idx = i * 6 + d;
                rayOrigins[idx] = seeds[i] + cardinalDirs[d] * 2.0f;
                rayDirs[idx] = cardinalDirs[d];
            }
        }

        std::vector<uint8_t> hits(totalRays, 0);
        ProbeBatchVisibility(rayOrigins, rayDirs, rayMaxDists, hits);

        validSeeds.reserve(N);
        for (size_t i = 0; i < N; i++) {
            size_t base = i * 6;
            bool allHit = hits[base] && hits[base+1] && hits[base+2] &&
                          hits[base+3] && hits[base+4] && hits[base+5];
            if (!allHit) validSeeds.push_back(seeds[i]);
        }
    }
    seeds.clear();

    Sys_FPrintf(SYS_VRB, "    %zu seeds passed solid rejection\n", validSeeds.size());

    if (validSeeds.empty()) {
        probePositions.push_back((worldBounds.mins + worldBounds.maxs) * 0.5f);
        return;
    }

    // =========================================================================
    // Step 3: 3D Voronoi spatial binning
    // Partition world into cubic cells of GRID_SPACING size. Each seed is
    // assigned to its enclosing cell (nearest Voronoi site on a regular lattice).
    // Each occupied cell produces one probe at the centroid of its seeds.
    // This is O(N) — no iterative clustering needed.
    // =========================================================================
    const float cellSize = (float)LIGHT_PROBE_GRID_SPACING;

    struct CellAccum {
        Vector3 sum;
        int count;
    };
    std::unordered_map<uint64_t, CellAccum> cellMap;
    cellMap.reserve(validSeeds.size() / 2);

    // Hash function: pack (ix, iy, iz) into uint64_t
    // Using signed grid coords with offset to handle negative positions
    auto cellKey = [&](int ix, int iy, int iz) -> uint64_t {
        uint64_t ux = (uint64_t)(uint32_t)(ix + 32768);
        uint64_t uy = (uint64_t)(uint32_t)(iy + 32768);
        uint64_t uz = (uint64_t)(uint32_t)(iz + 32768);
        return (ux << 40) | (uy << 20) | uz;
    };

    for (const Vector3 &seed : validSeeds) {
        int ix = (int)std::floor(seed[0] / cellSize);
        int iy = (int)std::floor(seed[1] / cellSize);
        int iz = (int)std::floor(seed[2] / cellSize);
        uint64_t key = cellKey(ix, iy, iz);

        auto it = cellMap.find(key);
        if (it != cellMap.end()) {
            it->second.sum = it->second.sum + seed;
            it->second.count++;
        } else {
            cellMap[key] = { seed, 1 };
        }
    }
    validSeeds.clear();

    // Extract centroids from occupied cells
    std::vector<Vector3> centroids;
    centroids.reserve(cellMap.size());
    for (auto &[key, cell] : cellMap) {
        centroids.push_back(cell.sum * (1.0f / cell.count));
    }
    cellMap.clear();

    Sys_FPrintf(SYS_VRB, "    Voronoi binning: %zu cells occupied (cell size %.0f)\n",
               centroids.size(), cellSize);

    // =========================================================================
    // Step 4: Validate centroids — solid rejection + surface push + min spacing
    // =========================================================================
    Sys_FPrintf(SYS_VRB, "    Validating %zu centroids...\n", centroids.size());

    // Batch solid rejection
    std::vector<Vector3> validCentroids;
    {
        size_t M = centroids.size();
        size_t totalRays = M * 6;
        std::vector<Vector3> rayOrigins(totalRays);
        std::vector<Vector3> rayDirs(totalRays);
        std::vector<float>   rayMaxDists(totalRays, SOLID_TEST_DIST);

        for (size_t i = 0; i < M; i++) {
            for (int d = 0; d < 6; d++) {
                size_t idx = i * 6 + d;
                rayOrigins[idx] = centroids[i] + cardinalDirs[d] * 2.0f;
                rayDirs[idx] = cardinalDirs[d];
            }
        }

        std::vector<uint8_t> hits(totalRays, 0);
        ProbeBatchVisibility(rayOrigins, rayDirs, rayMaxDists, hits);

        validCentroids.reserve(M);
        for (size_t i = 0; i < M; i++) {
            size_t base = i * 6;
            bool allHit = hits[base] && hits[base+1] && hits[base+2] &&
                          hits[base+3] && hits[base+4] && hits[base+5];
            if (!allHit) validCentroids.push_back(centroids[i]);
        }
    }
    centroids.clear();

    Sys_FPrintf(SYS_VRB, "    %zu passed solid rejection\n", validCentroids.size());

    // Batch push away from surfaces (iterative closest-hit)
    {
        std::vector<bool> converged(validCentroids.size(), false);

        for (int iter = 0; iter < 4; iter++) {
            std::vector<size_t> active;
            for (size_t i = 0; i < validCentroids.size(); i++) {
                if (!converged[i]) active.push_back(i);
            }
            if (active.empty()) break;

            size_t nRays = active.size() * 6;
            std::vector<Vector3> rayOrigins(nRays);
            std::vector<Vector3> rayDirs(nRays);
            std::vector<float>   rayMaxDists(nRays, 512.0f);

            for (size_t a = 0; a < active.size(); a++) {
                for (int d = 0; d < 6; d++) {
                    size_t idx = a * 6 + d;
                    rayOrigins[idx] = validCentroids[active[a]] + cardinalDirs[d] * 2.0f;
                    rayDirs[idx] = cardinalDirs[d];
                }
            }

            std::vector<float> hitDists(nRays, -1.0f);
            ProbeBatchDistance(rayOrigins, rayDirs, rayMaxDists, hitDists);

            for (size_t a = 0; a < active.size(); a++) {
                size_t posIdx = active[a];
                float nearest = FLT_MAX;
                int nearDir = -1;
                for (int d = 0; d < 6; d++) {
                    float dist = hitDists[a * 6 + d];
                    if (dist >= 0 && dist < nearest) { nearest = dist; nearDir = d; }
                }
                if (nearest >= MIN_SURFACE_DIST) {
                    converged[posIdx] = true;
                } else if (nearDir >= 0) {
                    float push = MIN_SURFACE_DIST - nearest + 8.0f;
                    validCentroids[posIdx] = validCentroids[posIdx] + cardinalDirs[nearDir] * (-push);
                }
            }
        }
    }

    // Final solid re-check + minimum spacing filter
    std::vector<Vector3> finalPositions;
    {
        size_t P = validCentroids.size();
        size_t totalRays = P * 6;
        std::vector<Vector3> rayOrigins(totalRays);
        std::vector<Vector3> rayDirs(totalRays);
        std::vector<float>   rayMaxDists(totalRays, 24.0f);

        for (size_t i = 0; i < P; i++) {
            for (int d = 0; d < 6; d++) {
                size_t idx = i * 6 + d;
                rayOrigins[idx] = validCentroids[i] + cardinalDirs[d] * 2.0f;
                rayDirs[idx] = cardinalDirs[d];
            }
        }

        std::vector<uint8_t> hits(totalRays, 0);
        ProbeBatchVisibility(rayOrigins, rayDirs, rayMaxDists, hits);

        // Void: an axis ray leaves the map without meeting a sealing (visible
        // or sky) brush. Remap keeps faces that look into the void, so seeds
        // above roofs and behind outer walls came back as probes (APEX-16: 56
        // of 72). A map that leaks everywhere keeps them all, with a warning.
        // Sealed means no player spawn sees out (a leak test); with no spawns,
        // a majority of void probes is taken as a leak.
        std::vector<uint8_t> inVoid(P, 0);
        if (g_sealers && !g_sealers->empty()) {
            const float reach = 2.0f * vector3_length(worldBounds.maxs - worldBounds.mins) + 1024.0f;
            auto seesOut = [&](const Vector3 &point) {
                for (int d = 0; d < 6; d++)
                    if (!g_sealers->blocked(ToV3(point), ToV3(point + cardinalDirs[d] * reach))) return true;
                return false;
            };
            Respawn::Bake::detail::parallelFor(P, 0, [&](std::size_t i) { inVoid[i] = seesOut(validCentroids[i]); });
            int spawns = 0, leakingSpawns = 0;
            for (const entity_t &entity : entities) {
                const char *classname = entity.classname();
                if (!striEqual(classname, "info_player_start") && !striEqualPrefix(classname, "info_spawnpoint_"))
                    continue;
                Vector3 origin;
                if (!entity.read_keyvalue(origin, "origin")) continue;
                spawns++;
                leakingSpawns += seesOut(origin + Vector3(0, 0, 32)) ? 1 : 0;
            }
            const size_t voidCount = std::count(inVoid.begin(), inVoid.end(), 1);
            if (leakingSpawns || (!spawns && voidCount * 2 > P)) {
                if (spawns)
                    Sys_Warning("map is not sealed (%d of %d spawns see out); keeping %zu probe positions outside it\n",
                                leakingSpawns, spawns, voidCount);
                else
                    Sys_Warning("map has no spawns and %zu of %zu probe positions see out of it; keeping them\n",
                                voidCount, P);
                std::fill(inVoid.begin(), inVoid.end(), 0);
            } else if (voidCount) {
                Sys_FPrintf(SYS_VRB, "    Dropped %zu probe positions outside the sealed map\n", voidCount);
            }
        }
        // Inside a wall, or on its outer face: the wall itself blocks every ray, so the
        // void test above does not see it. A pushed or averaged position can end there.
        if (g_occluders) {
            size_t buried = 0;
            for (size_t i = 0; i < P; i++) {
                if (inVoid[i]) continue;
                bool inside = OccludersInside(validCentroids[i]);
                for (int d = 0; d < 6 && !inside; d++) inside = OccludersInside(validCentroids[i] + cardinalDirs[d]);
                if (inside) { inVoid[i] = 1; buried++; }
            }
            if (buried) Sys_FPrintf(SYS_VRB, "    Dropped %zu probe positions inside walls\n", buried);
        }
        // Probes in hollow ground are black and would light nearby models.
        if (!g_hiddenSides.empty() && g_occluders) {
            const float reach = vector3_length(worldBounds.maxs - worldBounds.mins);
            std::vector<uint8_t> culled(P, 0);
            Respawn::Bake::detail::parallelFor(P, 0, [&](std::size_t i) { culled[i] = InsideCulledSolid(validCentroids[i], reach); });
            for (size_t i = 0; i < P; i++) inVoid[i] |= culled[i];
            Sys_Printf("  %zu probe positions inside preculled solid dropped\n", size_t(std::count(culled.begin(), culled.end(), 1)));
        }

        // Probes inside a static prop are black and would light the prop itself.
        if (g_occluders && g_propPrismEnd > g_propPrismBegin) {
            const float reach = vector3_length(worldBounds.maxs - worldBounds.mins);
            std::vector<uint8_t> inside(P, 0);
            Respawn::Bake::detail::parallelFor(P, 0, [&](std::size_t i) { inside[i] = !inVoid[i] && InsideStaticProp(validCentroids[i], reach); });
            for (size_t i = 0; i < P; i++) inVoid[i] |= inside[i];
            Sys_Printf("  %zu probe positions inside static props dropped\n", size_t(std::count(inside.begin(), inside.end(), 1)));
        }

        finalPositions.reserve(P);
        const float minSpacingSq = (float)(LIGHT_PROBE_MIN_SPACING * LIGHT_PROBE_MIN_SPACING);

        for (size_t i = 0; i < P; i++) {
            size_t base = i * 6;
            bool allHit = hits[base] && hits[base+1] && hits[base+2] &&
                          hits[base+3] && hits[base+4] && hits[base+5];
            if (allHit || inVoid[i]) continue;

            bool tooClose = false;
            for (const Vector3 &existing : finalPositions) {
                Vector3 delta = validCentroids[i] - existing;
                if (vector3_dot(delta, delta) < minSpacingSq) { tooClose = true; break; }
            }
            if (!tooClose) finalPositions.push_back(validCentroids[i]);
        }
    }

    auto elapsed = std::chrono::duration<double>(
        std::chrono::high_resolution_clock::now() - startTime).count();
    probePositions = std::move(finalPositions);
    Sys_Printf("  %zu Voronoi probe positions (%.2fs)\n",
               probePositions.size(), elapsed);
}

/*
    AssignStaticLightsToProbe
    Fills a probe's light references, sky vector and sun visibility (layout
    as in TF2, retail S3 and the R5 SDK's dlightprobe_t):
    - up to four realtime lights (static lights are baked into the SH; retail
      also references static lights, which is not reproduced), strongest first by falloff * cone * intensity * visibility, stored as
      hardware light indices with their visibility as the 1-255 weight;
    - values 12-14: average unoccluded upper-hemisphere direction scaled by
      cbrt(fraction of sky seen); value 15: fraction of the sun seen.
    Visibility is averaged over a character-sized set of points around the
    probe, since a probe lights a whole character.
*/
// Every retail S3 probe reference names a cubemap: here that of the envmap_volume around
// it, else the nearest one it can see, else the nearest (-1 without cubemaps).
static int16_t NearestCubemap(const Vector3 &probePos) {
    static const auto volumeCubemap = Titanfall2::EnvmapVolumeLookup(ApexLegends::CubemapNames());
    if (const int volume = volumeCubemap(probePos); volume >= 0) return static_cast<int16_t>(volume);
    int16_t nearest = -1, seen = -1;
    float nearestDist = FLT_MAX, seenDist = FLT_MAX;
    for (std::size_t i = 0; i < ApexLegends::Bsp::cubemaps.size(); i++) {
        const CubemapSample_t &cube = ApexLegends::Bsp::cubemaps[i];
        const Vector3 delta = Vector3(float(cube.origin[0]), float(cube.origin[1]), float(cube.origin[2])) - probePos;
        const float dist = vector3_length(delta);
        if (dist < nearestDist) { nearestDist = dist; nearest = static_cast<int16_t>(i); }
        if (dist < seenDist && (dist < 1.0f || !TraceRayAgainstMeshes(probePos, delta * (1.0f / dist), dist))) {
            seenDist = dist;
            seen = static_cast<int16_t>(i);
        }
    }
    return seen >= 0 ? seen : nearest;
}

static const Vector3 kProbeJitter[8] = {
    Vector3(12, 0, 20), Vector3(-12, 0, 20), Vector3(0, 12, 20), Vector3(0, -12, 20),
    Vector3(12, 0, -20), Vector3(-12, 0, -20), Vector3(0, 12, -20), Vector3(0, -12, -20)};

static float ProbeVisibility(const Vector3 &probePos, const Vector3 &target, bool directional) {
    int open = 0;
    for (const Vector3 &jitter : kProbeJitter) {
        const Vector3 from = probePos + jitter;
        Vector3 dir = directional ? target : target - from;
        float dist = directional ? 65536.0f : vector3_length(dir);
        if (dist < 1.0f) { open++; continue; }
        dir = dir * (1.0f / (directional ? vector3_length(dir) : dist));
        if (!TraceRayAgainstMeshes(from, dir, directional ? dist : dist - 2.0f)) open++;
    }
    return open / 8.0f;
}

static void AssignStaticLightsToProbe(const Vector3 &probePos, LightProbe_t &probe) {
    struct Pick { float score; std::size_t light; float visible; };
    std::vector<Pick> picks;
    for (std::size_t i = 0; i < ApexLegends::Bsp::worldLights.size(); i++) {
        const WorldLight_t &light = ApexLegends::Bsp::worldLights[i];
        if (light.type != emit_point && light.type != emit_spotlight) continue;
        if (BakeLocalLight(light)) continue;  // static lights are in the probe SH
        const Vector3 delta = probePos - light.origin;
        const float dist = vector3_length(delta);
        if (dist < 1.0f) continue;
        const float strength = std::max({light.intensity[0], light.intensity[1], light.intensity[2]});
        // The spot cone ranks lights but doesn't gate them: the engine applies
        // the cone per pixel, and a probe just outside a narrow cone still
        // serves characters standing in the pool (APEX-16: 25-degree spots
        // linked no probe at all).
        const float spot = ApexLegends::LocalLightSpot(light, delta * (1.0f / dist));
        const float score = ApexLegends::LocalLightFalloff(light, dist) * std::max(spot, 0.05f) * strength;
        if (score <= 0.0f) continue;
        picks.push_back({score, i, 0.0f});
    }
    std::sort(picks.begin(), picks.end(), [](const Pick &a, const Pick &b) { return a.score > b.score; });

    int slot = 0;
    for (Pick &pick : picks) {
        if (slot == 4) break;
        pick.visible = ProbeVisibility(probePos, ApexLegends::Bsp::worldLights[pick.light].origin, false);
        if (pick.visible <= 0.0f) continue;
        probe.staticLightIndexes[slot] = static_cast<uint16_t>(ApexLegends::HardwareLightIndex(pick.light));
        probe.staticLightFlags[slot] = static_cast<uint8_t>(std::clamp<int>(std::lround(pick.visible * 255.0f), 1, 255));
        slot++;
    }
    for (; slot < 4; slot++) {
        probe.staticLightIndexes[slot] = 0xFFFF;
        probe.staticLightFlags[slot] = 0;
    }

    // Sky vector: cosine-weighted golden-angle spiral over the upper hemisphere.
    int visible = 0;
    Vector3 bent(0, 0, 0);
    for (int k = 0; k < 64; k++) {
        const float z = std::sqrt((k + 0.5f) / 64.0f), r = std::sqrt(1.0f - z * z), a = k * 2.39996323f;
        const Vector3 dir(r * std::cos(a), r * std::sin(a), z);
        if (!TraceRayAgainstMeshes(probePos, dir, 65536.0f)) { visible++; bent = bent + dir; }
    }
    const float fraction = visible / 64.0f;
    const Vector3 skyVector = visible ? vector3_normalised(bent) * std::cbrt(fraction) : Vector3(0, 0, 0);
    for (int k = 0; k < 3; k++) probe.skyVector[k] = ClampToInt16(skyVector[k] * 8192.0f);

    float sun = 0.0f;
    if (const WorldLight_t *light = ApexLegends::EnvironmentWorldLight(ApexLegends::LightEnvironmentAt(probePos), emit_skylight))
        sun = ProbeVisibility(probePos, light->normal * -1.0f, true);
    probe.sunVisibility = ClampToInt16(sun * 8192.0f);
    probe.padding = 0;
}

/*
    CompressProbeList
    Remove redundant probes that can be reconstructed from neighbors.
    Adapted from Source SDK's CompressAmbientSampleList.
*/
struct ProbeCandidate {
    Vector3 pos;
    Vector3 cube[6];
    bool keep;
};

static void CompressProbeList(std::vector<ProbeCandidate> &candidates, 
                               int maxProbes = 1024) {
    if (candidates.size() <= (size_t)maxProbes) return;
    
    Sys_FPrintf(SYS_VRB, "    Compressing %zu probes to %d...\n", candidates.size(), maxProbes);
    
    // Mark all as kept initially
    for (auto &c : candidates) c.keep = true;
    
    // Iteratively remove least valuable probes
    while (true) {
        size_t keptCount = 0;
        for (const auto &c : candidates) {
            if (c.keep) keptCount++;
        }
        
        if (keptCount <= (size_t)maxProbes) break;
        
        // Find the probe with smallest color difference from its nearest neighbor
        float minDiff = FLT_MAX;
        size_t minIdx = 0;
        
        for (size_t i = 0; i < candidates.size(); i++) {
            if (!candidates[i].keep) continue;
            
            // Find nearest neighbor
            float nearestDist = FLT_MAX;
            float colorDiff = 0;
            
            for (size_t j = 0; j < candidates.size(); j++) {
                if (i == j || !candidates[j].keep) continue;
                
                Vector3 delta = candidates[j].pos - candidates[i].pos;
                float dist = vector3_dot(delta, delta);
                
                if (dist < nearestDist) {
                    nearestDist = dist;
                    
                    // Compute color difference between cubes
                    colorDiff = 0;
                    for (int k = 0; k < 6; k++) {
                        for (int c = 0; c < 3; c++) {
                            float diff = std::abs(candidates[i].cube[k][c] - 
                                                   candidates[j].cube[k][c]);
                            colorDiff = std::max(colorDiff, diff);
                        }
                    }
                }
            }
            
            // Score: small distance + small color diff = redundant
            float score = (1.0f / (nearestDist + 1.0f)) * (1.0f - colorDiff);
            
            if (score < minDiff || (score == minDiff && colorDiff < 0.01f)) {
                minDiff = score;
                minIdx = i;
            }
        }
        
        candidates[minIdx].keep = false;
    }
    
    // Remove non-kept probes
    std::vector<ProbeCandidate> kept;
    for (auto &c : candidates) {
        if (c.keep) kept.push_back(c);
    }
    candidates = kept;
    
    Sys_FPrintf(SYS_VRB, "    Kept %zu probes after compression\n", candidates.size());
}

// Legacy function for logging (called once to print sky info)
static void LogSkyEnvironment(const SkyEnvironment &sky) {
    Sys_FPrintf(SYS_VRB, "    Sun direction: (%.2f, %.2f, %.2f)\n", sky.sunDir[0], sky.sunDir[1], sky.sunDir[2]);
    Sys_FPrintf(SYS_VRB, "    Sun intensity: %.2f, color: (%.2f, %.2f, %.2f)\n", sky.sunIntensity, sky.sunColor[0], sky.sunColor[1], sky.sunColor[2]);
    Sys_FPrintf(SYS_VRB, "    Ambient color: (%.2f, %.2f, %.2f)\n", sky.ambientColor[0], sky.ambientColor[1], sky.ambientColor[2]);
}


/*
    BuildLightProbeTreeRecursive
    Recursively builds a KD-tree for spatial lightprobe lookup.
    
    The tree uses axis-aligned splits to partition probes into leaves.
    Each leaf can contain up to MAX_PROBES_PER_LEAF probes.
    The split axis cycles through X(0), Y(1), Z(2).
    
    Tree node format:
    - tag: (index << 2) | type
      - type 0/1/2: internal node, split on X/Y/Z axis, index = child node index
      - type 3: leaf node, index = first probe ref index
    - value: split coordinate (float) for internal, ref count (uint32) for leaf
*/
constexpr int MAX_PROBES_PER_LEAF = 4;  // Max probes per leaf node (official maps use 1-4)

struct ProbeRefRange {
    uint32_t start;
    uint32_t count;
};

// Forward declaration for recursive building
static void BuildLightProbeTreeRecursiveFill(
    std::vector<uint32_t> &refIndices,
    uint32_t start, uint32_t count,
    int depth,
    uint32_t nodeIndex);

static uint32_t BuildLightProbeTreeRecursive(
    std::vector<uint32_t> &refIndices,  // Indices into lightprobeReferences (will be reordered)
    uint32_t start, uint32_t count,      // Range in refIndices to process
    int depth)
{
    // Get references for bounds calculation
    const auto &refs = ApexLegends::Bsp::lightprobeReferences;
    
    // If few enough probes, create a leaf
    if (count <= MAX_PROBES_PER_LEAF || depth > 20) {
        LightProbeTree_t leaf;
        leaf.tag = (start << 2) | 3;  // type 3 = leaf
        leaf.refCount = count;
        
        uint32_t nodeIndex = static_cast<uint32_t>(ApexLegends::Bsp::lightprobeTree.size());
        ApexLegends::Bsp::lightprobeTree.push_back(leaf);
        return nodeIndex;
    }
    
    // Calculate bounds of probes in this range
    Vector3 mins(FLT_MAX, FLT_MAX, FLT_MAX);
    Vector3 maxs(-FLT_MAX, -FLT_MAX, -FLT_MAX);
    
    for (uint32_t i = start; i < start + count; i++) {
        const Vector3 &pos = refs[refIndices[i]].origin;
        mins[0] = std::min(mins[0], pos[0]);
        mins[1] = std::min(mins[1], pos[1]);
        mins[2] = std::min(mins[2], pos[2]);
        maxs[0] = std::max(maxs[0], pos[0]);
        maxs[1] = std::max(maxs[1], pos[1]);
        maxs[2] = std::max(maxs[2], pos[2]);
    }
    
    // Choose split axis - use the longest axis for best balance
    Vector3 extents = maxs - mins;
    int splitAxis = 0;
    if (extents[1] > extents[0] && extents[1] >= extents[2]) splitAxis = 1;
    else if (extents[2] > extents[0] && extents[2] > extents[1]) splitAxis = 2;
    
    // Choose split position - median of probe positions on this axis
    std::vector<float> axisValues;
    axisValues.reserve(count);
    for (uint32_t i = start; i < start + count; i++) {
        axisValues.push_back(refs[refIndices[i]].origin[splitAxis]);
    }
    std::sort(axisValues.begin(), axisValues.end());
    float splitValue = axisValues[count / 2];
    
    // Partition probes around split plane
    // Move all probes <= splitValue to left side
    uint32_t leftCount = 0;
    for (uint32_t i = start; i < start + count; i++) {
        if (refs[refIndices[i]].origin[splitAxis] <= splitValue) {
            std::swap(refIndices[start + leftCount], refIndices[i]);
            leftCount++;
        }
    }
    
    // Handle edge case where all probes are on one side
    if (leftCount == 0) leftCount = 1;
    if (leftCount == count) leftCount = count - 1;
    
    uint32_t rightCount = count - leftCount;
    
    // Reserve this internal node
    uint32_t nodeIndex = static_cast<uint32_t>(ApexLegends::Bsp::lightprobeTree.size());
    ApexLegends::Bsp::lightprobeTree.push_back(LightProbeTree_t{});  // Placeholder
    
    // CRITICAL: Children must be consecutive in the array!
    // Left child at index childIdx, right child at childIdx+1
    // Reserve both slots NOW before recursing
    uint32_t childIdx = static_cast<uint32_t>(ApexLegends::Bsp::lightprobeTree.size());
    ApexLegends::Bsp::lightprobeTree.push_back(LightProbeTree_t{});  // Left child placeholder
    ApexLegends::Bsp::lightprobeTree.push_back(LightProbeTree_t{});  // Right child placeholder
    
    // Fill in this node first (we know child indices now)
    LightProbeTree_t &node = ApexLegends::Bsp::lightprobeTree[nodeIndex];
    node.tag = (childIdx << 2) | splitAxis;  // type 0/1/2 = X/Y/Z split
    
    // Store split value as float
    union {
        float f;
        uint32_t i;
    } conv;
    conv.f = splitValue;
    node.refCount = conv.i;  // refCount field holds splitValue for internal nodes
    
    // Now recursively fill the children
    BuildLightProbeTreeRecursiveFill(refIndices, start, leftCount, depth + 1, childIdx);
    BuildLightProbeTreeRecursiveFill(refIndices, start + leftCount, rightCount, depth + 1, childIdx + 1);
    
    return nodeIndex;
}

// Version that fills a pre-allocated node slot
static void BuildLightProbeTreeRecursiveFill(
    std::vector<uint32_t> &refIndices,
    uint32_t start, uint32_t count,
    int depth,
    uint32_t nodeIndex)
{
    const auto &refs = ApexLegends::Bsp::lightprobeReferences;
    
    // If few enough probes, create a leaf
    if (count <= MAX_PROBES_PER_LEAF || depth > 20) {
        LightProbeTree_t &leaf = ApexLegends::Bsp::lightprobeTree[nodeIndex];
        leaf.tag = (start << 2) | 3;  // type 3 = leaf
        leaf.refCount = count;
        return;
    }
    
    // Calculate bounds
    Vector3 mins(FLT_MAX, FLT_MAX, FLT_MAX);
    Vector3 maxs(-FLT_MAX, -FLT_MAX, -FLT_MAX);
    
    for (uint32_t i = start; i < start + count; i++) {
        const Vector3 &pos = refs[refIndices[i]].origin;
        mins[0] = std::min(mins[0], pos[0]);
        mins[1] = std::min(mins[1], pos[1]);
        mins[2] = std::min(mins[2], pos[2]);
        maxs[0] = std::max(maxs[0], pos[0]);
        maxs[1] = std::max(maxs[1], pos[1]);
        maxs[2] = std::max(maxs[2], pos[2]);
    }
    
    // Choose split axis
    Vector3 extents = maxs - mins;
    int splitAxis = 0;
    if (extents[1] > extents[0] && extents[1] >= extents[2]) splitAxis = 1;
    else if (extents[2] > extents[0] && extents[2] > extents[1]) splitAxis = 2;
    
    // Choose split position (median)
    std::vector<float> axisValues;
    axisValues.reserve(count);
    for (uint32_t i = start; i < start + count; i++) {
        axisValues.push_back(refs[refIndices[i]].origin[splitAxis]);
    }
    std::sort(axisValues.begin(), axisValues.end());
    float splitValue = axisValues[count / 2];
    
    // Partition probes
    uint32_t leftCount = 0;
    for (uint32_t i = start; i < start + count; i++) {
        if (refs[refIndices[i]].origin[splitAxis] <= splitValue) {
            std::swap(refIndices[start + leftCount], refIndices[i]);
            leftCount++;
        }
    }
    
    if (leftCount == 0) leftCount = 1;
    if (leftCount == count) leftCount = count - 1;
    uint32_t rightCount = count - leftCount;
    
    // Reserve child slots (consecutive pair)
    uint32_t childIdx = static_cast<uint32_t>(ApexLegends::Bsp::lightprobeTree.size());
    ApexLegends::Bsp::lightprobeTree.push_back(LightProbeTree_t{});  // Left
    ApexLegends::Bsp::lightprobeTree.push_back(LightProbeTree_t{});  // Right
    
    // Fill this node
    LightProbeTree_t &node = ApexLegends::Bsp::lightprobeTree[nodeIndex];
    node.tag = (childIdx << 2) | splitAxis;
    
    union { float f; uint32_t i; } conv;
    conv.f = splitValue;
    node.refCount = conv.i;
    
    // Recurse
    BuildLightProbeTreeRecursiveFill(refIndices, start, leftCount, depth + 1, childIdx);
    BuildLightProbeTreeRecursiveFill(refIndices, start + leftCount, rightCount, depth + 1, childIdx + 1);
}

/*
    BuildLightProbeTree
    Builds the spatial lookup tree for lightprobes.
    This is a KD-tree that allows efficient nearest-probe lookup.
*/
static void BuildLightProbeTree() {
    ApexLegends::Bsp::lightprobeTree.clear();
    
    uint32_t numRefs = static_cast<uint32_t>(ApexLegends::Bsp::lightprobeReferences.size());
    
    if (numRefs == 0) {
        // No probes - create empty leaf
        LightProbeTree_t leaf;
        leaf.tag = (0 << 2) | 3;
        leaf.refCount = 0;
        ApexLegends::Bsp::lightprobeTree.push_back(leaf);
        return;
    }
    
    // Create index array for sorting
    std::vector<uint32_t> refIndices(numRefs);
    for (uint32_t i = 0; i < numRefs; i++) {
        refIndices[i] = i;
    }
    
    // Build tree recursively
    BuildLightProbeTreeRecursive(refIndices, 0, numRefs, 0);
    
    // Reorder lightprobeReferences to match the tree's expected order
    std::vector<LightProbeRef_t> reorderedRefs(numRefs);
    for (uint32_t i = 0; i < numRefs; i++) {
        reorderedRefs[i] = ApexLegends::Bsp::lightprobeReferences[refIndices[i]];
    }
    ApexLegends::Bsp::lightprobeReferences = std::move(reorderedRefs);
    
    Sys_FPrintf(SYS_VRB, "    Built KD-tree with %zu nodes for %u probes\n", 
               ApexLegends::Bsp::lightprobeTree.size(), numRefs);
}


/*
    EmitSingleLightProbe
    Creates a minimal single light probe at world center.
    Used when -nolightprobes or -singlelightprobe is specified
    to skip the expensive GPU ray tracing probe generation.
*/
void ApexLegends::EmitSingleLightProbe() {
    Sys_FPrintf(SYS_VRB, "--- EmitSingleLightProbe ---\n");
    
    ApexLegends::Bsp::lightprobes.clear();
    ApexLegends::Bsp::lightprobeReferences.clear();
    ApexLegends::Bsp::lightprobeTree.clear();
    ApexLegends::Bsp::lightprobeParentInfos.clear();
    ApexLegends::Bsp::staticPropLightprobeIndices.clear();
    
    // Calculate world center from meshes
    MinMax worldBounds;
    for (const Shared::Mesh_t &mesh : Shared::meshes) {
        worldBounds.extend(mesh.minmax.mins);
        worldBounds.extend(mesh.minmax.maxs);
    }
    if (!worldBounds.valid()) {
        worldBounds.extend(Vector3(-1024, -1024, -512));
        worldBounds.extend(Vector3(1024, 1024, 512));
    }
    Vector3 center = (worldBounds.mins + worldBounds.maxs) * 0.5f;
    
    // Create a default probe with neutral ambient
    LightProbe_t probe;
    memset(&probe, 0, sizeof(probe));
    probe.staticLightIndexes[0] = 0xFFFF;
    probe.staticLightIndexes[1] = 0xFFFF;
    probe.staticLightIndexes[2] = 0xFFFF;
    probe.staticLightIndexes[3] = 0xFFFF;
    probe.staticLightFlags[0] = 0x00;
    probe.staticLightFlags[1] = 0x00;
    probe.staticLightFlags[2] = 0x00;
    probe.staticLightFlags[3] = 0x00;
    // Neutral outdoor probe: open sky straight up, sun fully visible.
    probe.skyVector[0] = 0;
    probe.skyVector[1] = 0;
    probe.skyVector[2] = 8192;
    probe.sunVisibility = 8192;
    probe.padding = 0;
    
    // Set neutral ambient SH (DC term only, small positive value)
    // SH coefficient [3] is the DC (average) term, scale is 8192
    for (int ch = 0; ch < 3; ch++) {
        probe.ambientSH[ch][0] = 0;  // X gradient
        probe.ambientSH[ch][1] = 0;  // Y gradient
        probe.ambientSH[ch][2] = 0;  // Z gradient
        probe.ambientSH[ch][3] = 512; // DC (small neutral ambient)
    }
    
    ApexLegends::Bsp::lightprobes.push_back(probe);
    
    // Create probe reference
    LightProbeRef_t ref;
    ref.origin = center;
    ref.lightProbeIndex = 0;
    ref.cubemapID = NearestCubemap(center);
    ref.padding = 0;
    ApexLegends::Bsp::lightprobeReferences.push_back(ref);
    
    // Build minimal tree (single leaf)
    LightProbeTree_t leaf;
    leaf.tag = (0 << 2) | 3;  // index 0, type 3 = leaf
    leaf.refCount = 1;
    ApexLegends::Bsp::lightprobeTree.push_back(leaf);
    
    // Create parent info for worldspawn
    LightProbeParentInfo_t info;
    info.brushIdx = 0;
    info.cubemapIdx = 0;
    info.unused = 0;
    info.firstLightProbeRef = 0;
    info.lightProbeTreeHead = 0;
    info.lightProbeTreeNodeCount = 1;
    info.lightProbeRefCount = 1;
    ApexLegends::Bsp::lightprobeParentInfos.push_back(info);
    
    Sys_Printf("  1 light probe (stub)\n");
    
    // Populate static prop lightprobe indices (all point to single probe)
    const uint32_t numStaticProps = ApexLegends::Bsp::gameLumpPropHeader.numStaticProps;
    if (numStaticProps > 0) {
        ApexLegends::Bsp::staticPropLightprobeIndices.resize(numStaticProps, 0);
        Sys_FPrintf(SYS_VRB, "  %u static prop lightprobe indices (all -> probe 0)\n", numStaticProps);
    }
}


void ApexLegends::EmitLightProbes() {
    Sys_FPrintf(SYS_VRB, "--- EmitLightProbes ---\n");
    
    ApexLegends::Bsp::lightprobes.clear();
    ApexLegends::Bsp::lightprobeReferences.clear();
    ApexLegends::Bsp::lightprobeTree.clear();
    ApexLegends::Bsp::lightprobeParentInfos.clear();
    ApexLegends::Bsp::staticPropLightprobeIndices.clear();
    
    // One sky per light environment; each probe uses the one holding it.
    std::vector<SkyEnvironment> skies;
    for (std::size_t slot = 0; slot < std::max<std::size_t>(ApexLegends::LightEnvironmentCount(), 1); slot++)
        skies.push_back(GetSkyEnvironment(slot));
    LogSkyEnvironment(skies[0]);
    
    // Calculate world bounds from all meshes
    MinMax worldBounds;
    for (const Shared::Mesh_t &mesh : Shared::meshes) {
        worldBounds.extend(mesh.minmax.mins);
        worldBounds.extend(mesh.minmax.maxs);
    }
    
    if (!worldBounds.valid()) {
        worldBounds.extend(Vector3(-1024, -1024, -512));
        worldBounds.extend(Vector3(1024, 1024, 512));
    }
    
    // Collect probe positions - either from entities or generate grid
    std::vector<Vector3> probePositions;
    
    for (const entity_t &entity : entities) {
        const char *classname = entity.classname();
        if (striEqual(classname, "info_lightprobe")) {
            Vector3 origin;
            if (entity.read_keyvalue(origin, "origin")) {
                probePositions.push_back(origin);
            }
        }
    }
    
    size_t manualProbeCount = probePositions.size();
    if (manualProbeCount > 0) {
        Sys_Printf("  %zu manual info_lightprobe entities\n", manualProbeCount);
    }
    
    // Always generate Voronoi-based probes, combining with any manual ones
    Sys_FPrintf(SYS_VRB, "    Generating Voronoi-based placement...\n");
    std::vector<Vector3> generatedPositions;
    GenerateProbePositionsVoronoi(worldBounds, generatedPositions);
    
    // Add generated probes, but skip any too close to manual probes
    constexpr float MANUAL_PROBE_EXCLUSION_RADIUS = 48.0f;
    size_t skippedNearManual = 0;
    
    for (const Vector3 &genPos : generatedPositions) {
        bool tooCloseToManual = false;
        for (size_t i = 0; i < manualProbeCount; i++) {
            Vector3 delta = genPos - probePositions[i];
            if (vector3_dot(delta, delta) < MANUAL_PROBE_EXCLUSION_RADIUS * MANUAL_PROBE_EXCLUSION_RADIUS) {
                tooCloseToManual = true;
                skippedNearManual++;
                break;
            }
        }
        if (!tooCloseToManual) {
            probePositions.push_back(genPos);
        }
    }
    
    if (manualProbeCount > 0) {
        Sys_Printf("  %zu manual + %zu generated probes\n", 
                   manualProbeCount, generatedPositions.size() - skippedNearManual);
    }
    
    // Ensure we have at least one probe
    if (probePositions.empty()) {
        Vector3 center = (worldBounds.mins + worldBounds.maxs) * 0.5f;
        probePositions.push_back(center);
        Sys_Printf("  No probes - using world center fallback\n");
    }
    
    // Create base probe template with correct default values
    // Based on analysis of official Apex Legends BSP files
    LightProbe_t baseProbe;
    memset(&baseProbe, 0, sizeof(baseProbe));
    baseProbe.staticLightIndexes[0] = 0xFFFF;
    baseProbe.staticLightIndexes[1] = 0xFFFF;
    baseProbe.staticLightIndexes[2] = 0xFFFF;
    baseProbe.staticLightIndexes[3] = 0xFFFF;
    // staticLightFlags: 0xFF for each valid light slot, 0x00 for unused
    // Template starts with no valid lights - AssignNearestLights will set these
    baseProbe.staticLightFlags[0] = 0x00;
    baseProbe.staticLightFlags[1] = 0x00;
    baseProbe.staticLightFlags[2] = 0x00;
    baseProbe.staticLightFlags[3] = 0x00;
    // Sky vector, sun visibility and light references are filled per probe
    // by AssignStaticLightsToProbe.
    
    // Count non-sky worldlights for point light shadow rays
    std::vector<size_t> pointLightIndices;
    for (size_t li = 0; li < ApexLegends::Bsp::worldLights.size(); li++) {
        const WorldLight_t &light = ApexLegends::Bsp::worldLights[li];
        if (light.type == emit_skyambient || light.type == emit_skylight) continue;
        // Realtime lights reach characters through probe light references
        // (AssignStaticLightsToProbe) instead of SH.
        if (!BakeLocalLight(light)) continue;
        pointLightIndices.push_back(li);
    }
    
    // Compute per-probe lighting using batch GPU dispatch
    Sys_Printf("  Computing lighting for %zu probes (%zu point lights)...\n", probePositions.size(), pointLightIndices.size());
    auto probeLightStart = std::chrono::high_resolution_clock::now();
    
    std::vector<ProbeCandidate> candidates;
    candidates.reserve(probePositions.size());
    
    size_t numProbes = probePositions.size();
    size_t numPointLights = pointLightIndices.size();
    
    // ===== Phase 1: Batch all 162-direction visibility rays for all probes =====
    Sys_FPrintf(SYS_VRB, "    Phase 1: Generating %zu direction rays (%zu probes x 162 dirs)...\n",
               numProbes * NUM_SPHERE_NORMALS, numProbes);
    
    size_t totalDirRays = numProbes * NUM_SPHERE_NORMALS;
    std::vector<Vector3> dirRayOrigins(totalDirRays);
    std::vector<Vector3> dirRayDirs(totalDirRays);
    std::vector<float>   dirRayMaxDists(totalDirRays, LIGHT_PROBE_TRACE_DIST);
    
    for (size_t p = 0; p < numProbes; p++) {
        const Vector3 &pos = probePositions[p];
        for (int d = 0; d < NUM_SPHERE_NORMALS; d++) {
            size_t idx = p * NUM_SPHERE_NORMALS + d;
            dirRayOrigins[idx] = pos + g_SphereNormals[d] * 2.0f;
            dirRayDirs[idx] = g_SphereNormals[d];
        }
    }
    
    // Batch visibility test (hit = geometry, miss = sky)
    std::vector<uint8_t> dirHits(totalDirRays, 0);
    ProbeBatchVisibility(dirRayOrigins, dirRayDirs, dirRayMaxDists, dirHits);
    
    {
        auto now = std::chrono::high_resolution_clock::now();
        double elapsed = std::chrono::duration<double>(now - probeLightStart).count();
        Sys_FPrintf(SYS_VRB, "    Phase 1 complete: %zu direction rays dispatched (%.2fs)\n", totalDirRays, elapsed);
    }
    
    // ===== Phase 2: Batch closest-hit for rays that hit geometry (need distance) =====
    // Collect indices of rays that hit
    std::vector<size_t> hitRayIndices;
    hitRayIndices.reserve(totalDirRays / 2);
    for (size_t i = 0; i < totalDirRays; i++) {
        if (dirHits[i]) hitRayIndices.push_back(i);
    }
    
    Sys_FPrintf(SYS_VRB, "    Phase 2: %zu rays hit geometry, getting distances...\n", hitRayIndices.size());
    
    // Batch closest-hit for hit rays to get distance (for distance falloff)
    std::vector<float> hitDistances(totalDirRays, -1.0f);
    if (!hitRayIndices.empty() && HIPRTTrace::IsSceneReady()) {
        size_t numHitRays = hitRayIndices.size();
        std::vector<Vector3> hitRayOrigins(numHitRays);
        std::vector<Vector3> hitRayDirections(numHitRays);
        std::vector<float>   hitRayMaxDists(numHitRays, LIGHT_PROBE_TRACE_DIST);
        std::vector<float>   hitRayDists(numHitRays, -1.0f);
        
        for (size_t i = 0; i < numHitRays; i++) {
            hitRayOrigins[i] = dirRayOrigins[hitRayIndices[i]];
            hitRayDirections[i] = dirRayDirs[hitRayIndices[i]];
        }
        
        HIPRTTrace::BatchTraceRay(static_cast<int>(numHitRays), hitRayOrigins.data(),
                                   hitRayDirections.data(), hitRayMaxDists.data(), hitRayDists.data());
        
        // Map distances back to the full array
        for (size_t i = 0; i < numHitRays; i++) {
            hitDistances[hitRayIndices[i]] = hitRayDists[i];
        }
    } else if (!hitRayIndices.empty()) {
        // CPU: only the bounce falloff (< 512 units) needs a distance; bisect it.
        Respawn::Bake::detail::parallelFor(hitRayIndices.size(), 0, [&](std::size_t i) {
            const size_t r = hitRayIndices[i];
            float lo = 0.0f, hi = 512.0f;
            if (!TraceRayAgainstMeshes(dirRayOrigins[r], dirRayDirs[r], hi)) {
                hitDistances[r] = hi;
                return;
            }
            for (int step = 0; step < 8; step++) {
                const float mid = 0.5f * (lo + hi);
                (TraceRayAgainstMeshes(dirRayOrigins[r], dirRayDirs[r], mid) ? hi : lo) = mid;
            }
            hitDistances[r] = hi;
        });
    }
    
    {
        auto now = std::chrono::high_resolution_clock::now();
        double elapsed = std::chrono::duration<double>(now - probeLightStart).count();
        Sys_FPrintf(SYS_VRB, "    Phase 2 complete (%.2fs)\n", elapsed);
    }
    
    // ===== Phase 3: Batch point light shadow rays for all probes =====
    // Pre-compute per-probe per-light ray data
    struct ProbeLightRayInfo {
        Vector3 dirToLight;
        float dist;
        float falloff;
        Vector3 lightColor;
    };
    
    std::vector<Vector3> lightRayOrigins;
    std::vector<Vector3> lightRayDirs;
    std::vector<float>   lightRayMaxDists;
    std::vector<size_t>  lightRayProbeIdx;  // which probe this ray belongs to
    std::vector<ProbeLightRayInfo> lightRayInfos;
    
    if (numPointLights > 0) {
        Sys_FPrintf(SYS_VRB, "    Phase 3: Generating point light shadow rays (%zu probes x %zu lights)...\n",
                   numProbes, numPointLights);
        
        lightRayOrigins.reserve(numProbes * numPointLights);
        lightRayDirs.reserve(numProbes * numPointLights);
        lightRayMaxDists.reserve(numProbes * numPointLights);
        lightRayProbeIdx.reserve(numProbes * numPointLights);
        lightRayInfos.reserve(numProbes * numPointLights);
        
        for (size_t p = 0; p < numProbes; p++) {
            const Vector3 &pos = probePositions[p];
            
            for (size_t li : pointLightIndices) {
                const WorldLight_t &light = ApexLegends::Bsp::worldLights[li];
                Vector3 lightPos(light.origin[0], light.origin[1], light.origin[2]);
                Vector3 delta = lightPos - pos;
                float distSq = vector3_dot(delta, delta);
                
                if (distSq < 1.0f) continue;
                
                float dist = std::sqrt(distSq);
                Vector3 dirToLight = delta * (1.0f / dist);
                
                lightRayOrigins.push_back(pos + dirToLight * 2.0f);
                lightRayDirs.push_back(dirToLight);
                lightRayMaxDists.push_back(dist - 4.0f);
                lightRayProbeIdx.push_back(p);
                
                ProbeLightRayInfo info;
                info.dirToLight = dirToLight;
                info.dist = dist;
                
                // Distance attenuation (VRAD formula)
                float evalDist = std::max(dist, 1.0f);
                info.falloff = ApexLegends::LocalLightFalloff(light, evalDist)
                             * ApexLegends::LocalLightSpot(light, dirToLight * -1.0f);
                info.lightColor = light.intensity;
                lightRayInfos.push_back(info);
            }
        }
        
        // Batch dispatch
        std::vector<uint8_t> lightHits(lightRayOrigins.size(), 0);
        ProbeBatchVisibility(lightRayOrigins, lightRayDirs, lightRayMaxDists, lightHits);
        
        // Store hit results for Phase 4 processing
        // We'll use the lightHits vector directly in Phase 4
        // (swap into a member variable for use below)
        lightRayOrigins.clear(); // free memory, we have lightHits and lightRayInfos
        lightRayDirs.clear();
        lightRayMaxDists.clear();
        
        // Process point light contributions per probe
        // Build per-probe light box contributions
        std::vector<std::array<Vector3, 6>> probeLightContribs(numProbes);
        for (size_t p = 0; p < numProbes; p++) {
            for (int i = 0; i < 6; i++) probeLightContribs[p][i] = Vector3(0, 0, 0);
        }
        
        for (size_t r = 0; r < lightRayInfos.size(); r++) {
            if (lightHits[r]) continue;  // Light is occluded
            
            size_t probeIdx = lightRayProbeIdx[r];
            const ProbeLightRayInfo &info = lightRayInfos[r];
            
            // The L1 projection of a light from one direction: average 1/4, gradient 1/2
            // (ConvertCubeToSphericalHarmonics takes the faces' mean and half differences).
            for (int i = 0; i < 6; i++) {
                const float weight = 0.25f + 0.5f * vector3_dot(info.dirToLight, g_BoxDirections[i]);
                probeLightContribs[probeIdx][i] = probeLightContribs[probeIdx][i] + info.lightColor * (weight * info.falloff);
            }
        }

        // One bounce: what the static lights reach where the probe's rays land, albedo 0.5.
        if (g_occluders) {
            float boxWeights[6] = {};
            for (int j = 0; j < 6; j++)
                for (int d = 0; d < NUM_SPHERE_NORMALS; d++)
                    boxWeights[j] += std::max(static_cast<float>(vector3_dot(g_SphereNormals[d], g_BoxDirections[j])), 0.0f);
            Respawn::Bake::detail::parallelFor(numProbes, 0, [&](std::size_t p) {
                for (int d = 0; d < NUM_SPHERE_NORMALS; d++) {
                    const size_t ray = p * NUM_SPHERE_NORMALS + d;
                    if (!dirHits[ray]) continue;
                    double fraction = 0;
                    Respawn::Bake::V3 hitNormal{};
                    const Vector3 from = dirRayOrigins[ray], end = from + dirRayDirs[ray] * LIGHT_PROBE_TRACE_DIST;
                    if (!g_occluders->firstHit(ToV3(from), ToV3(end), fraction, hitNormal)) continue;
                    const Vector3 normal(float(hitNormal.x), float(hitNormal.y), float(hitNormal.z));
                    const Vector3 hit = from + (end - from) * float(fraction) + normal * 1.0f;
                    Vector3 radiance(0, 0, 0);
                    for (size_t li : pointLightIndices) {
                        const WorldLight_t &light = ApexLegends::Bsp::worldLights[li];
                        const Vector3 delta = light.origin - hit;
                        const float dist = vector3_length(delta);
                        if (dist < 1.0f) continue;
                        const Vector3 l = delta * (1.0f / dist);
                        const float scale = 0.5f * vector3_dot(normal, l) * ApexLegends::LocalLightFalloff(light, dist)
                                          * ApexLegends::LocalLightSpot(light, l * -1.0f);
                        const float strength = std::max({light.intensity[0], light.intensity[1], light.intensity[2]});
                        if (scale * strength < 1e-3f || TraceRayAgainstMeshes(hit, l, dist - 2.0f)) continue;
                        radiance = radiance + light.intensity * scale;
                    }
                    for (int j = 0; j < 6; j++) {
                        const float weight = vector3_dot(g_SphereNormals[d], g_BoxDirections[j]);
                        if (weight > 0) probeLightContribs[p][j] = probeLightContribs[p][j] + radiance * (weight / boxWeights[j]);
                    }
                }
            });
        }
        
        {
            auto now = std::chrono::high_resolution_clock::now();
            double elapsed = std::chrono::duration<double>(now - probeLightStart).count();
            Sys_FPrintf(SYS_VRB, "    Phase 3 complete: %zu light shadow rays (%.2fs)\n", lightRayInfos.size(), elapsed);
        }
        
        // ===== Phase 4: Assemble final ambient cubes from all data =====
        Sys_FPrintf(SYS_VRB, "    Phase 4: Assembling %zu probe ambient cubes...\n", numProbes);
        
        for (size_t p = 0; p < numProbes; p++) {
            ProbeCandidate candidate;
            candidate.pos = probePositions[p];
            candidate.keep = true;
            const SkyEnvironment &sky = skies[std::min(ApexLegends::LightEnvironmentAt(probePositions[p]), skies.size() - 1)];
            
            // Compute radcolor from direction ray results
            Vector3 radcolor[NUM_SPHERE_NORMALS];
            
            for (int d = 0; d < NUM_SPHERE_NORMALS; d++) {
                size_t rayIdx = p * NUM_SPHERE_NORMALS + d;
                const Vector3 &dir = g_SphereNormals[d];
                radcolor[d] = Vector3(0, 0, 0);
                
                if (!dirHits[rayIdx]) {
                    // Sky contribution
                    radcolor[d] = radcolor[d] + sky.ambientColor * 0.5f;
                    
                    float sunDot = vector3_dot(dir, sky.sunDir * -1.0f);
                    if (sunDot > 0) {
                        radcolor[d] = radcolor[d] + sky.sunColor * (sunDot * 0.5f);
                    }
                    
                    float upDot = dir[2];
                    if (upDot > 0) {
                        radcolor[d] = radcolor[d] + sky.ambientColor * (upDot * 0.3f);
                    }
                } else {
                    // Geometry hit - use neutral bounce color (surface color requires extended trace)
                    float hitDist = hitDistances[rayIdx];
                    float distFactor = 1.0f;
                    if (hitDist >= 0 && hitDist < 512.0f) {
                        distFactor = 1.0f + (512.0f - hitDist) / 512.0f * 0.5f;
                    }
                    
                    radcolor[d] = sky.ambientColor * (0.5f * 0.4f * distFactor * ProbeSkyBounce(dirHits, p));
                }
            }
            
            // Accumulate into 6-sided ambient cube
            for (int j = 0; j < 6; j++) {
                float totalWeight = 0.0f;
                candidate.cube[j] = Vector3(0, 0, 0);
                
                for (int d = 0; d < NUM_SPHERE_NORMALS; d++) {
                    float weight = vector3_dot(g_SphereNormals[d], g_BoxDirections[j]);
                    if (weight > 0) {
                        totalWeight += weight;
                        candidate.cube[j] = candidate.cube[j] + radcolor[d] * weight;
                    }
                }
                
                if (totalWeight > 0.0f) {
                    candidate.cube[j] = candidate.cube[j] * (1.0f / totalWeight);
                }
                
                // Add point light contributions
                candidate.cube[j] = candidate.cube[j] + probeLightContribs[p][j];
            }
            
            candidates.push_back(candidate);
        }
    } else {
        // No point lights - simpler path using only direction rays
        for (size_t p = 0; p < numProbes; p++) {
            ProbeCandidate candidate;
            candidate.pos = probePositions[p];
            candidate.keep = true;
            const SkyEnvironment &sky = skies[std::min(ApexLegends::LightEnvironmentAt(probePositions[p]), skies.size() - 1)];
            
            Vector3 radcolor[NUM_SPHERE_NORMALS];
            
            for (int d = 0; d < NUM_SPHERE_NORMALS; d++) {
                size_t rayIdx = p * NUM_SPHERE_NORMALS + d;
                const Vector3 &dir = g_SphereNormals[d];
                radcolor[d] = Vector3(0, 0, 0);
                
                if (!dirHits[rayIdx]) {
                    radcolor[d] = radcolor[d] + sky.ambientColor * 0.5f;
                    float sunDot = vector3_dot(dir, sky.sunDir * -1.0f);
                    if (sunDot > 0) {
                        radcolor[d] = radcolor[d] + sky.sunColor * (sunDot * 0.5f);
                    }
                    float upDot = dir[2];
                    if (upDot > 0) {
                        radcolor[d] = radcolor[d] + sky.ambientColor * (upDot * 0.3f);
                    }
                } else {
                    float hitDist = hitDistances[rayIdx];
                    float distFactor = 1.0f;
                    if (hitDist >= 0 && hitDist < 512.0f) {
                        distFactor = 1.0f + (512.0f - hitDist) / 512.0f * 0.5f;
                    }
                    radcolor[d] = sky.ambientColor * (0.5f * 0.4f * distFactor * ProbeSkyBounce(dirHits, p));
                }
            }
            
            for (int j = 0; j < 6; j++) {
                float totalWeight = 0.0f;
                candidate.cube[j] = Vector3(0, 0, 0);
                
                for (int d = 0; d < NUM_SPHERE_NORMALS; d++) {
                    float weight = vector3_dot(g_SphereNormals[d], g_BoxDirections[j]);
                    if (weight > 0) {
                        totalWeight += weight;
                        candidate.cube[j] = candidate.cube[j] + radcolor[d] * weight;
                    }
                }
                
                if (totalWeight > 0.0f) {
                    candidate.cube[j] = candidate.cube[j] * (1.0f / totalWeight);
                }
            }
            
            candidates.push_back(candidate);
        }
    }
    
    {
        auto now = std::chrono::high_resolution_clock::now();
        double elapsed = std::chrono::duration<double>(now - probeLightStart).count();
        Sys_Printf("  Computed %zu probes in %.2fs\n", probePositions.size(), elapsed);
    }
    
    // Compress probe list if we have too many (Source SDK style optimization)
    // Remove redundant probes that can be reconstructed from neighbors
    //CompressProbeList(candidates, LIGHT_PROBE_MAX_COUNT);
    
    // Optional floor, a fraction of the sky ambient: probes sealed from the sky
    // are black, and so would every model near them be.
    const float probeFloor = entities.empty() ? 0.0f : entities[0].floatForKey("_remap_probe_floor", "0");
    if (probeFloor > 0.0f) {
        for (ProbeCandidate &candidate : candidates) {
            const SkyEnvironment &sky = skies[std::min(ApexLegends::LightEnvironmentAt(candidate.pos), skies.size() - 1)];
            for (Vector3 &side : candidate.cube)
                for (int axis = 0; axis < 3; axis++)
                    side[axis] = std::max(side[axis], sky.ambientColor[axis] * probeFloor);
        }
    }

    // Convert candidates to final probe data
    for (const ProbeCandidate &candidate : candidates) {
        LightProbe_t probe = baseProbe;
        
        // Convert 6-sided cube to spherical harmonics
        ConvertCubeToSphericalHarmonics(candidate.cube, probe);
        
        // Assign static worldlight indices for entity lighting
        // This finds the most influential lights at this probe's position
        AssignStaticLightsToProbe(candidate.pos, probe);
        
        ApexLegends::Bsp::lightprobes.push_back(probe);
        
        // Create probe reference
        LightProbeRef_t ref;
        ref.origin = candidate.pos;
        ref.lightProbeIndex = static_cast<uint32_t>(ApexLegends::Bsp::lightprobes.size() - 1);
        ref.cubemapID = NearestCubemap(candidate.pos);
        ref.padding = 0;
        ApexLegends::Bsp::lightprobeReferences.push_back(ref);
    }
    
    // Build spatial lookup tree (KD-tree)
    // This is required for proper probe lookup - a single leaf doesn't work
    // for maps with probes spread over large distances
    BuildLightProbeTree();
    
    // Create parent info for worldspawn
    LightProbeParentInfo_t info;
    info.brushIdx = 0;
    info.cubemapIdx = 0;
    info.unused = 0;
    info.firstLightProbeRef = 0;
    info.lightProbeTreeHead = 0;
    info.lightProbeTreeNodeCount = static_cast<uint32_t>(ApexLegends::Bsp::lightprobeTree.size());
    info.lightProbeRefCount = static_cast<uint32_t>(ApexLegends::Bsp::lightprobeReferences.size());
    ApexLegends::Bsp::lightprobeParentInfos.push_back(info);
    
    Sys_Printf("  %zu light probes, %zu refs, %zu tree nodes\n", 
               ApexLegends::Bsp::lightprobes.size(),
               ApexLegends::Bsp::lightprobeReferences.size(),
               ApexLegends::Bsp::lightprobeTree.size());
    
    // Count probes with static lights assigned
    size_t probesWithLights = 0;
    for (const auto &probe : ApexLegends::Bsp::lightprobes) {
        if (probe.staticLightIndexes[0] != 0xFFFF) {
            probesWithLights++;
        }
    }
    Sys_FPrintf(SYS_VRB, "  %zu probes with static lights\n", probesWithLights);

    // Populate static prop lightprobe indices (lump 0x66)
    // One entry per static prop, pointing to the light probe nearest the middle of its
    // bounds (its origin is usually on the floor, under or inside the prop).
    std::vector<Vector3> propCentres;
    for (const ApexLegends::GameLumpProp_t &prop : ApexLegends::Bsp::gameLumpProps) propCentres.push_back(prop.origin);
    for (const auto &[propIndex, bounds] : ApexLegends::Bsp::staticPropShadowBounds)
        if (propIndex < propCentres.size() && bounds.valid()) propCentres[propIndex] = (bounds.mins + bounds.maxs) * 0.5f;
    const uint32_t numStaticProps = ApexLegends::Bsp::gameLumpPropHeader.numStaticProps;
    if (numStaticProps > 0 && !ApexLegends::Bsp::lightprobeReferences.empty()) {
        ApexLegends::Bsp::staticPropLightprobeIndices.resize(numStaticProps);
        for (uint32_t i = 0; i < numStaticProps; i++) {
            const Vector3 &centre = propCentres[i];
            // Find nearest light probe reference by distance
            float bestDistSq = FLT_MAX;
            uint32_t bestIdx = 0;
            for (uint32_t j = 0; j < ApexLegends::Bsp::lightprobeReferences.size(); j++) {
                const LightProbeRef_t &ref = ApexLegends::Bsp::lightprobeReferences[j];
                float dx = ref.origin[0] - centre.x();
                float dy = ref.origin[1] - centre.y();
                float dz = ref.origin[2] - centre.z();
                float distSq = dx*dx + dy*dy + dz*dz;
                if (distSq < bestDistSq) {
                    bestDistSq = distSq;
                    bestIdx = ref.lightProbeIndex;
                }
            }
            ApexLegends::Bsp::staticPropLightprobeIndices[i] = bestIdx;
        }
        Sys_FPrintf(SYS_VRB, "  %u static prop lightprobe indices\n", numStaticProps);
    }
    
    // Export probe positions for visualization in Radiant
    if (!ApexLegends::Bsp::lightprobeReferences.empty()) {
        // Write .probes file (simple XYZ format, one probe per line)
        const auto probesFilename = StringStream(source, ".probes");
        FILE *probesFile = fopen(probesFilename, "w");
        if (probesFile) {
            Sys_FPrintf(SYS_VRB, "    Writing probe positions to %s\n", probesFilename.c_str());
            
            // Header comment
            fprintf(probesFile, "# Light probe positions exported by remap\n");
            fprintf(probesFile, "# Format: X Y Z [R G B] (RGB is average ambient color, optional)\n");
            fprintf(probesFile, "# Total probes: %zu\n", ApexLegends::Bsp::lightprobeReferences.size());
            
            for (size_t i = 0; i < ApexLegends::Bsp::lightprobeReferences.size(); i++) {
                const LightProbeRef_t &ref = ApexLegends::Bsp::lightprobeReferences[i];
                
                // Get the probe's ambient color from spherical harmonics (DC term)
                float r = 0.5f, g = 0.5f, b = 0.5f;  // default gray
                if (ref.lightProbeIndex < ApexLegends::Bsp::lightprobes.size()) {
                    const LightProbe_t &probe = ApexLegends::Bsp::lightprobes[ref.lightProbeIndex];
                    // SH DC term is the average ambient - extract from coefficient 3 (not 0!)
                    // ambientSH[channel][coefficient] where channel 0=R, 1=G, 2=B
                    // Coefficients: [0]=X gradient, [1]=Y gradient, [2]=Z gradient, [3]=DC
                    // Scale back from int16 range using the same scale factor (8192)
                    r = std::min(1.0f, std::max(0.0f, (float)probe.ambientSH[0][3] / 8192.0f));
                    g = std::min(1.0f, std::max(0.0f, (float)probe.ambientSH[1][3] / 8192.0f));
                    b = std::min(1.0f, std::max(0.0f, (float)probe.ambientSH[2][3] / 8192.0f));
                }
                
                fprintf(probesFile, "%.2f %.2f %.2f %.3f %.3f %.3f\n", 
                        ref.origin[0], ref.origin[1], ref.origin[2],
                        r, g, b);
            }
            
            fclose(probesFile);
            Sys_FPrintf(SYS_VRB, "    Probe positions exported for Radiant visualization\n");
        } else {
            Sys_Warning("Could not write probe file: %s\n", probesFilename.c_str());
        }
    }
}


/*
    EmitRealTimeLightmaps
    Writes lumps 0x69 (LIGHTMAP_DATA_REAL_TIME_LIGHTS) and 0x7A (RTL pages).

    Decoded from retail S0 Canyonlands and S3 Aqueduct. For every lightmap
    page, in page order:
      A  uint32 per texel: four 6-bit slots (bits 0-23, 63 = unused) and an
         RTL page index (bits 24-31); 0x00FFFFFF where no light reaches;
      B  two BC5 textures, page-sized: (slot 0, slot 1) then (slot 2, slot 3),
         each channel the slot's shadow visibility 0-255 (0 when unused);
      C  one BC4 texture, almost all zero in retail; written as zero.
    That is 6.5 bytes per texel; the external .bsp_lump copy omits C (6.0).
    Each RTL page (lump 0x7A) is 63 uint16 hardware light indices (world
    index minus ambients), zero-filled; retail page values resolve to lights
    within range of the texel 99.96% of the time under this reading. Retail
    lists static lights in its pages too; here only realtime lights get
    slots, since static lights are baked into the lightmap.
*/
namespace {
void EncodeBC4Block(const uint8_t values[16], uint8_t out[8]) {
    uint8_t lo = 255, hi = 0;
    for (int t = 0; t < 16; t++) {
        lo = std::min(lo, values[t]);
        hi = std::max(hi, values[t]);
    }
    out[0] = hi;
    out[1] = lo;
    uint64_t bits = 0;
    if (hi != lo) {
        // e0 > e1: eight-value mode. Code 0 = e0, 1 = e1, 2..7 interpolate.
        int palette[8] = {hi, lo};
        for (int i = 1; i <= 6; i++) palette[i + 1] = ((7 - i) * hi + i * lo) / 7;
        for (int t = 0; t < 16; t++) {
            int best = 0, bestError = 256;
            for (int code = 0; code < 8; code++) {
                const int error = std::abs(palette[code] - values[t]);
                if (error < bestError) { bestError = error; best = code; }
            }
            bits |= static_cast<uint64_t>(best) << (3 * t);
        }
    }
    for (int k = 0; k < 6; k++) out[2 + k] = static_cast<uint8_t>(bits >> (8 * k));
}

// Appends a page-sized block texture: BC4 when `second` is null (all zero
// when `first` is null too), BC5 otherwise (each block: BC4 first, BC4 second).
void AppendBlockTexture(std::vector<uint8_t> &out, int width, int height,
                        const std::vector<uint8_t> *first, const std::vector<uint8_t> *second) {
    uint8_t values[16];
    uint8_t block[8];
    auto encode = [&](const std::vector<uint8_t> *channel, int bx, int by) {
        for (int t = 0; t < 16; t++) {
            const int x = std::min(bx * 4 + (t & 3), width - 1);
            const int y = std::min(by * 4 + (t >> 2), height - 1);
            values[t] = channel ? (*channel)[(size_t)y * width + x] : 0;
        }
        EncodeBC4Block(values, block);
        out.insert(out.end(), block, block + 8);
    };
    for (int by = 0; by < (height + 3) / 4; by++) {
        for (int bx = 0; bx < (width + 3) / 4; bx++) {
            encode(first, bx, by);
            if (second) encode(second, bx, by);
        }
    }
}
}

void ApexLegends::EmitRealTimeLightmaps() {
    Sys_FPrintf(SYS_VRB, "--- EmitRealTimeLightmaps ---\n");
    ApexLegends::Bsp::lightmapDataRealTimeLights.clear();
    ApexLegends::Bsp::lightmapDataRTLPage.clear();

    std::vector<std::size_t> localLights;
    for (std::size_t i = 0; i < ApexLegends::Bsp::worldLights.size(); i++) {
        const WorldLight_t &light = ApexLegends::Bsp::worldLights[i];
        if ((light.type == emit_point || light.type == emit_spotlight) && !BakeLocalLight(light)) localLights.push_back(i);
    }

    const std::size_t pageCount = ApexLegends::Bsp::lightmapHeaders.size();
    struct PageData { int width, height; std::vector<uint32_t> slots; std::vector<uint8_t> visibility[4]; };
    std::vector<PageData> pages(pageCount);
    for (std::size_t p = 0; p < pageCount; p++) {
        PageData &page = pages[p];
        page.width = ApexLegends::Bsp::lightmapHeaders[p].width;
        page.height = ApexLegends::Bsp::lightmapHeaders[p].height;
        page.slots.assign((size_t)page.width * page.height, 0x00FFFFFFu);
        for (auto &channel : page.visibility) channel.assign((size_t)page.width * page.height, 0);
    }

    std::vector<std::vector<std::size_t>> rtlPages;  // world light indices, at most 63 each
    std::size_t litTexels = 0, assignedSlots = 0, droppedLights = 0;

    struct TexelPick { std::size_t light; float score; uint8_t visible; };
    for (const SurfaceLightmap_t &surf : LightmapBuild::surfaces) {
        if (localLights.empty() || surf.rect.pageIndex < 0 || surf.rect.pageIndex >= (int)pageCount) continue;
        PageData &page = pages[surf.rect.pageIndex];
        // Lights whose radius can reach this chart at all.
        Vector3 lo(FLT_MAX, FLT_MAX, FLT_MAX), hi(-FLT_MAX, -FLT_MAX, -FLT_MAX);
        for (const Vector3 &corner : {ComputeTexelWorldPos(surf, 0, 0), ComputeTexelWorldPos(surf, surf.rect.width - 1, 0),
                                      ComputeTexelWorldPos(surf, 0, surf.rect.height - 1),
                                      ComputeTexelWorldPos(surf, surf.rect.width - 1, surf.rect.height - 1)}) {
            for (int k = 0; k < 3; k++) { lo[k] = std::min(lo[k], corner[k]); hi[k] = std::max(hi[k], corner[k]); }
        }
        for (const Vector3 &p : surf.texelPositions)
            for (int k = 0; k < 3; k++) { lo[k] = std::min(lo[k], p[k]); hi[k] = std::max(hi[k], p[k]); }
        std::vector<std::size_t> candidates;
        for (std::size_t index : localLights) {
            const WorldLight_t &light = ApexLegends::Bsp::worldLights[index];
            float distSq = 0.0f;
            for (int k = 0; k < 3; k++) {
                const float d = std::max({lo[k] - light.origin[k], 0.0f, light.origin[k] - hi[k]});
                distSq += d * d;
            }
            if (light.radius > 0.0f && distSq >= light.radius * light.radius) continue;
            candidates.push_back(index);
        }
        if (candidates.empty()) continue;

        // Per texel: the four strongest lights that see it.
        std::vector<std::array<TexelPick, 4>> texelPicks((size_t)surf.rect.width * surf.rect.height);
        std::vector<int> texelCounts(texelPicks.size(), 0);
        std::map<std::size_t, float> chartScore;
        for (int y = 0; y < surf.rect.height; y++) {
            for (int x = 0; x < surf.rect.width; x++) {
                const size_t t = (size_t)y * surf.rect.width + x;
                const Vector3 normal = TexelNormal(surf, x, y);
                std::vector<TexelPick> found;
                for (std::size_t index : candidates) {
                    const WorldLight_t &light = ApexLegends::Bsp::worldLights[index];
                    // Reach over the texel and its eight neighbours (+-1 texel).
                    // Slots are light indices the engine cannot blend, so scoring
                    // only inside the texel cut spot pools into texel steps at the
                    // cone edge (S3 client, 27 Nov 2026; same fix as TF1, see
                    // respawn/lightbake.h pass 1).
                    float score = 0.0f;
                    for (int s = 0; s < 9; s++) {
                        const Vector3 pos = ComputeTexelWorldPos(surf, x + float(s % 3 - 1), y + float(s / 3 - 1));
                        const Vector3 toLight = light.origin - pos;
                        const float dist = vector3_length(toLight);
                        if (dist < 1.0f) continue;
                        const Vector3 dir = toLight * (1.0f / dist);
                        const float facing = vector3_dot(normal, dir);
                        if (facing <= 0.0f) continue;
                        const float reach = ApexLegends::LocalLightFalloff(light, dist) * ApexLegends::LocalLightSpot(light, dir * -1.0f);
                        score = std::max(score, reach * facing);
                    }
                    if (score <= 0.0f) continue;
                    // 2x2 samples over the texel footprint for soft visibility
                    // (shadowing only; the cone and falloff are the shader's).
                    int open = 0;
                    for (int s = 0; s < 4; s++) {
                        const Vector3 pos = ComputeTexelWorldPos(surf, x + ((s & 1) ? 0.25f : -0.25f), y + ((s & 2) ? 0.25f : -0.25f));
                        const Vector3 toLight = light.origin - pos;
                        const float dist = vector3_length(toLight);
                        if (dist < 1.0f) { open++; continue; }
                        const Vector3 dir = toLight * (1.0f / dist);
                        if (vector3_dot(normal, dir) <= 0.0f) continue;
                        const Vector3 start = TexelRayStart(surf, x + ((s & 1) ? 0.25f : -0.25f), y + ((s & 2) ? 0.25f : -0.25f), normal, 1.0f);
                        if (!TraceRayAgainstMeshes(start, dir, std::max(0.0f, dist - 2.0f))) open++;
                    }
                    if (open == 0 || score <= 0.0f) continue;
                    const float strength = std::max({light.intensity[0], light.intensity[1], light.intensity[2]});
                    found.push_back({index, score * strength * open / 4.0f, static_cast<uint8_t>(std::lround(open * 255.0f / 4.0f))});
                }
                std::sort(found.begin(), found.end(), [](const TexelPick &a, const TexelPick &b) { return a.score > b.score; });
                const int count = std::min<int>(4, (int)found.size());
                for (int k = 0; k < count; k++) {
                    texelPicks[t][k] = found[k];
                    chartScore[found[k].light] += found[k].score;
                }
                texelCounts[t] = count;
            }
        }
        if (chartScore.empty()) continue;

        // A texel's slots index one RTL page, so a chart's lights share a page.
        std::vector<std::pair<std::size_t, float>> chartLights(chartScore.begin(), chartScore.end());
        std::sort(chartLights.begin(), chartLights.end(), [](const auto &a, const auto &b) { return a.second > b.second; });
        if (chartLights.size() > 63) {
            droppedLights += chartLights.size() - 63;
            chartLights.resize(63);
        }
        int pageIndex = -1;
        for (std::size_t p = 0; p < rtlPages.size() && pageIndex < 0; p++) {
            std::size_t missing = 0;
            for (const auto &[index, score] : chartLights)
                if (std::find(rtlPages[p].begin(), rtlPages[p].end(), index) == rtlPages[p].end()) missing++;
            if (rtlPages[p].size() + missing <= 63) pageIndex = static_cast<int>(p);
        }
        if (pageIndex < 0) {
            if (rtlPages.size() >= 256) {
                Sys_Warning("More than 256 RTL pages needed; remaining charts get no realtime lights\n");
                continue;
            }
            rtlPages.emplace_back();
            pageIndex = static_cast<int>(rtlPages.size() - 1);
        }
        std::vector<std::size_t> &rtlPage = rtlPages[pageIndex];
        for (const auto &[index, score] : chartLights)
            if (std::find(rtlPage.begin(), rtlPage.end(), index) == rtlPage.end()) rtlPage.push_back(index);

        for (int y = 0; y < surf.rect.height; y++) {
            for (int x = 0; x < surf.rect.width; x++) {
                const size_t t = (size_t)y * surf.rect.width + x;
                const size_t texel = (size_t)(surf.rect.y + y) * page.width + (surf.rect.x + x);
                uint32_t packed = 0x00FFFFFFu | (static_cast<uint32_t>(pageIndex) << 24);
                int slot = 0;
                for (int k = 0; k < texelCounts[t]; k++) {
                    const auto it = std::find(rtlPage.begin(), rtlPage.end(), texelPicks[t][k].light);
                    if (it == rtlPage.end()) continue;  // dropped from an over-full chart
                    const uint32_t position = static_cast<uint32_t>(it - rtlPage.begin());
                    packed = (packed & ~(63u << (6 * slot))) | (position << (6 * slot));
                    page.visibility[slot][texel] = texelPicks[t][k].visible;
                    slot++;
                    assignedSlots++;
                }
                page.slots[texel] = packed;
                if (slot) litTexels++;
            }
        }
    }

    // Lump 0x69: per page A, B (two BC5), C (BC4).
    std::vector<uint8_t> &data = ApexLegends::Bsp::lightmapDataRealTimeLights;
    for (PageData &page : pages) {
        const uint8_t *slots = reinterpret_cast<const uint8_t *>(page.slots.data());
        data.insert(data.end(), slots, slots + page.slots.size() * 4);
        AppendBlockTexture(data, page.width, page.height, &page.visibility[0], &page.visibility[1]);
        AppendBlockTexture(data, page.width, page.height, &page.visibility[2], &page.visibility[3]);
        AppendBlockTexture(data, page.width, page.height, nullptr, nullptr);
    }

    // Lump 0x7A: 63 hardware light indices per page; keep one page even when empty.
    if (rtlPages.empty()) rtlPages.emplace_back();
    for (const std::vector<std::size_t> &rtlPage : rtlPages) {
        for (int slot = 0; slot < 63; slot++) {
            const uint16_t value = slot < (int)rtlPage.size()
                ? static_cast<uint16_t>(ApexLegends::HardwareLightIndex(rtlPage[slot])) : 0;
            ApexLegends::Bsp::lightmapDataRTLPage.push_back(static_cast<uint8_t>(value & 0xFF));
            ApexLegends::Bsp::lightmapDataRTLPage.push_back(static_cast<uint8_t>(value >> 8));
        }
    }

    Sys_Printf("  %zu realtime lights, %zu RTL pages, %zu texels with realtime lights, %zu slots\n",
               localLights.size(), rtlPages.size(), litTexels, assignedSlots);
    if (droppedLights) {
        Sys_Warning("%zu chart lights dropped: a chart can reference at most 63 lights\n", droppedLights);
    }
}
