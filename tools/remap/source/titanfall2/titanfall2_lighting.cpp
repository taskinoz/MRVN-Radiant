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
    Titanfall 2 lighting: world lights, lightmap atlas pages, SKY/RTL planes and
    RTL pages. Record values follow retail Coliseum/Glitch light entities and
    their compiled world lights; see docs/respawn/RESPAWN_LIGHTING.md.
*/

#include "../respawn/stage_timer.h"
#include "../respawn/shadow_casters.h"
#include <set>
#include "../remap.h"
#include "../bspfile_abstract.h"
#include <chrono>
#include <functional>
#include <cstdio>
#include <limits>
#include <map>

namespace {
using Respawn::Bake::V3;
using Respawn::Bake::Light;
using Respawn::Bake::LightType;

// Retail TF2 world-light flags are bits set by entity keys (2,297 of 2,298
// records across six maps, see analyze_rtl.py): 4 legacy falloff or 32
// "_pbr_falloff" "1", +8 realtime, +16 when "realtime_shadows" is 0 or
// absent, +64 for "realtime_shadows" "2". So 28/56 are the usual realtime
// lights, 12/40 and 76/104 the shadowed variants, 4/32 baked, suns 24. The
// "shadow" key does not change them; every realtime light gets RTL slots.
constexpr int32_t FlagLegacyFalloff = 4;
constexpr int32_t FlagPbrFalloff = 32;
constexpr int32_t FlagRealtimeBit = 8;
constexpr int32_t FlagNoRealtimeShadows = 16;
constexpr int32_t FlagDynamicShadows = 64;
constexpr int32_t FlagSun = 24;
// Lights with "_pbr_falloff" "1" store intensity x100000 (Coliseum spotlights).
constexpr double PbrIntensityScale = 100000.0;

constexpr double Pi = 3.14159265358979323846;

bool HasKey(const entity_t &e, const char *key) {
    const char *value = e.valueForKey(key);
    return value && value[0];
}

double DoubleForKey(const entity_t &e, const char *key, double fallback) {
    return HasKey(e, key) ? atof(e.valueForKey(key)) : fallback;
}

/*
    Colour keys use Source-style "_light"/"_ambient" "R G B brightness":
    intensity = (channel / 255) ^ 2.2 * brightness / 255. Quake-style "light"
    brightness with an optional "_color" is accepted as a fallback.
*/
bool ColourForKey(const entity_t &e, const char *key, V3 &intensity) {
    if (!HasKey(e, key))
        return false;
    float c[4] = {255, 255, 255, 200};
    const int n = sscanf(e.valueForKey(key), "%f %f %f %f", &c[0], &c[1], &c[2], &c[3]);
    if (n < 1)
        return false;
    if (n < 3)  // a single value is a brightness
        c[3] = c[0], c[0] = c[1] = c[2] = 255;
    auto channel = [&](float v) { return std::pow(std::max(0.0f, v) / 255.0, 2.2) * c[3] / 255.0; };
    intensity = {channel(c[0]), channel(c[1]), channel(c[2])};
    return true;
}

V3 QuakeColour(const entity_t &e, double brightness) {
    V3 colour{1, 1, 1};
    if (HasKey(e, "_color")) {
        float c[3] = {1, 1, 1};
        if (sscanf(e.valueForKey("_color"), "%f %f %f", &c[0], &c[1], &c[2]) == 3) {
            const float scale = std::max({c[0], c[1], c[2]}) > 1.0f ? 1.0f / 255.0f : 1.0f;
            colour = {std::pow(c[0] * scale, 2.2), std::pow(c[1] * scale, 2.2), std::pow(c[2] * scale, 2.2)};
        }
    }
    // Quake brightness (~200) is far below retail realtime lights, whose
    // "_light" brightness reaches thousands (Glitch: 5100 -> intensity 20).
    // In-game E1M1 (199 dense lights) was fully overexposed at 10x; tune with
    // worldspawn "_lightscale" instead.
    constexpr double QuakeScale = 1.0;
    return colour * (brightness / 255.0 * QuakeScale);
}

/*
    Direction the light travels. "pitch" overrides angles[0] with the opposite
    sign, matching retail: pitch -22.49, yaw -143.64 -> (-0.744, -0.548, -0.382).
*/
V3 DirectionForEntity(const entity_t &e, double defaultPitch) {
    double pitch = defaultPitch, yaw = 0;
    Vector3 angles;
    if (e.read_keyvalue(angles, "angles")) {
        pitch = -angles[0];
        yaw = angles[1];
    } else if (HasKey(e, "angle")) {
        yaw = DoubleForKey(e, "angle", 0);
    }
    if (HasKey(e, "pitch"))
        pitch = DoubleForKey(e, "pitch", pitch);
    const double p = pitch * Pi / 180, y = yaw * Pi / 180;
    return Respawn::Bake::normalize({std::cos(p) * std::cos(y), std::cos(p) * std::sin(y), std::sin(p)});
}

V3 OriginForEntity(const entity_t &e) {
    const Vector3 origin = e.vectorForKey("origin");
    return {origin.x(), origin.y(), origin.z()};
}

/*
    Spotlight direction. A Source-style "target" naming another entity aims the
    spot at that entity's origin and overrides angles/pitch; a missing or
    coincident target falls back to the angles with a warning.
*/
V3 SpotDirection(const entity_t &e) {
    const char *target = e.valueForKey("target");
    if (!strEmpty(target)) {
        if (const entity_t *aim = FindTargetEntity(target)) {
            const V3 delta = OriginForEntity(*aim) - OriginForEntity(e);
            if (Respawn::Bake::length(delta) > 1e-3)
                return Respawn::Bake::normalize(delta);
            Sys_FPrintf(SYS_WRN, "WARNING: %s at %s: target \"%s\" is at the light origin, using angles\n",
                        e.classname(), e.valueForKey("origin"), target);
        } else {
            Sys_FPrintf(SYS_WRN, "WARNING: %s at %s: missing target \"%s\", using angles\n",
                        e.classname(), e.valueForKey("origin"), target);
        }
    }
    return DirectionForEntity(e, -90);
}

Titanfall2::WorldLight_t BaseRecord(const Light &light, int32_t type) {
    Titanfall2::WorldLight_t record = ZeroedRecord<Titanfall2::WorldLight_t>();
    // Vector3's default constructor leaves its components uninitialized even
    // inside an otherwise zero-initialized record. These fields are unused by
    // ambient/point lights and must not contain allocator data.
    record.normal = Vector3(0);
    record.shadowOffset = Vector3(0);
    record.origin = Vector3(light.origin.x, light.origin.y, light.origin.z);
    record.intensity = Vector3(light.intensity.x, light.intensity.y, light.intensity.z);
    record.type = type;
    return record;
}

void SetFalloff(const entity_t &e, Light &light, Titanfall2::WorldLight_t &record, double quakeBrightness) {
    double zero = DoubleForKey(e, "_zero_percent_distance", DoubleForKey(e, "_distance", 0));
    double fifty = DoubleForKey(e, "_fifty_percent_distance", 0);
    if (!(zero > 0)) {
        zero = quakeBrightness > 0 ? quakeBrightness : 300;
        if (!(fifty > 0)) fifty = zero * 0.5;
    }
    if (!(fifty > 0) || fifty >= zero)
        fifty = zero * 0.3;  // retail authoring commonly uses 30%
    light.zeroDistance = zero;
    light.attenuation = Respawn::Bake::fitAttenuation(zero, fifty);
    record.radius = zero;
    record.constantAttn = light.attenuation.constant;
    record.linearAttn = light.attenuation.linear;
    record.quadraticAttn = light.attenuation.quadratic;
}

struct PendingLight {
    Titanfall2::WorldLight_t  record;
    Light                     light;
    int                       environment = 0;  // lightEnvironmentIndex of suns and ambients
};

std::vector<PendingLight> pendingLights;
std::vector<int> bakeLightEnvironments;  // parallel to Titanfall2::Bsp::bakeLights
std::map<int, V3> environmentAmbients;
int environments = 0;

// "*N" -> N; environments without the key are numbered in order.
int EnvironmentIndex(const entity_t &e, int fallback) {
    const char *value = e.valueForKey("lightEnvironmentIndex");
    if (value && value[0] == '*')
        return atoi(value + 1);
    return fallback;
}

// The environment that lights the playable map: the first light_environment no
// light_environment_volume claims. Every retail TF2 MP map has exactly one; 19 of
// 23 put the menu stage at *0 and play at *1 (Angel City, Black Water Canal and
// both Coliseums the other way round). Without volumes, environment 0.
int gameplayEnvironment = -1;
int GameplayEnvironment() {
    if (gameplayEnvironment >= 0)
        return gameplayEnvironment;
    std::set<int> claimed;
    for (const entity_t &e : entities)
        if (e.classname_is("light_environment_volume"))
            claimed.insert(EnvironmentIndex(e, -1));
    int counter = 0;
    gameplayEnvironment = 0;
    for (const entity_t &e : entities) {
        if (!e.classname_is("light_environment"))
            continue;
        const int environment = EnvironmentIndex(e, counter++);
        if (!claimed.count(environment)) {
            gameplayEnvironment = environment;
            break;
        }
    }
    if (gameplayEnvironment != 0)
        Sys_Printf("%9d gameplay light environment\n", gameplayEnvironment);
    return gameplayEnvironment;
}

// Convex light_environment_volume brushes: "*trigger_brush_B_plane_P" "nx ny nz d",
// relative to the entity origin, inside when n.p <= d.
struct EnvironmentVolume {
    int environment;
    std::vector<std::vector<std::array<double, 4>>> brushes;

    bool contains(V3 p) const {
        for (const auto &brush : brushes) {
            bool inside = !brush.empty();
            for (const auto &plane : brush)
                if (plane[0] * p.x + plane[1] * p.y + plane[2] * p.z > plane[3] + 1e-3) { inside = false; break; }
            if (inside)
                return true;
        }
        return false;
    }
};

EnvironmentVolume ParseVolume(const entity_t &e) {
    EnvironmentVolume volume{EnvironmentIndex(e, 1), {}};
    const V3 origin = OriginForEntity(e);
    for (int b = 0;; b++) {
        std::vector<std::array<double, 4>> brush;
        for (int p = 0;; p++) {
            char key[64];
            snprintf(key, sizeof(key), "*trigger_brush_%d_plane_%d", b, p);
            if (!HasKey(e, key))
                break;
            double n[4] = {0, 0, 0, 0};
            sscanf(e.valueForKey(key), "%lf %lf %lf %lf", &n[0], &n[1], &n[2], &n[3]);
            brush.push_back({n[0], n[1], n[2], n[3] + n[0] * origin.x + n[1] * origin.y + n[2] * origin.z});
        }
        if (brush.empty())
            break;
        volume.brushes.push_back(brush);
    }
    return volume;
}
}  // namespace


/*
    EmitLightprobeBsp()
    The probe lookup BSP (0x06, 0x07) over LIGHTPROBE_REFERENCES. Each node is a
    plane and two children: back (n.p - d < 0) first, front second, as retail
    traversal of every reference to its own leaf shows. A leaf word is
    0x80000000 | count << 25 | index: count 0 means one reference `index`,
    otherwise `count` (2-12) reference ids from 0x07 starting at `index`. Retail
    splits along world planes; this uses axis-aligned median splits.
*/
static void EmitLightprobeBsp() {
    auto &nodes = Titanfall2::Bsp::lightprobeBspNodes;
    auto &ids = Titanfall2::Bsp::lightprobeBspRefIds;
    const auto &refs = Titanfall2::Bsp::lightprobeReferences;
    nodes.clear();
    ids.clear();
    if (refs.empty()) return;
    constexpr std::size_t LeafSize = 8;
    std::vector<uint32_t> order(refs.size());
    for (uint32_t i = 0; i < order.size(); ++i) order[i] = i;
    auto position = [&](uint32_t r, int axis) { return axis == 0 ? refs[r].x : (axis == 1 ? refs[r].y : refs[r].z); };
    std::function<uint32_t(std::size_t, std::size_t, int)> build = [&](std::size_t first, std::size_t count, int depth) -> uint32_t {
        if (count <= LeafSize || depth > 40) {
            if (count == 1) return 0x80000000u | order[first];
            const uint32_t start = static_cast<uint32_t>(ids.size());
            const std::size_t kept = std::min<std::size_t>(count, 12);
            ids.insert(ids.end(), order.begin() + first, order.begin() + first + kept);
            if (start > 0xFFFFFF) Error("Light probe BSP reference ids exceed 24 bits");
            return 0x80000000u | uint32_t(kept) << 25 | start;
        }
        double lo[3] = {1e300, 1e300, 1e300}, hi[3] = {-1e300, -1e300, -1e300};
        for (std::size_t i = first; i < first + count; ++i)
            for (int a = 0; a < 3; ++a) { lo[a] = std::min(lo[a], double(position(order[i], a))); hi[a] = std::max(hi[a], double(position(order[i], a))); }
        const int axis = (hi[0] - lo[0] >= hi[1] - lo[1] && hi[0] - lo[0] >= hi[2] - lo[2]) ? 0 : (hi[1] - lo[1] >= hi[2] - lo[2] ? 1 : 2);
        const std::size_t middle = first + count / 2;
        std::nth_element(order.begin() + first, order.begin() + middle, order.begin() + first + count,
                         [&](uint32_t a, uint32_t b) { return position(a, axis) < position(b, axis); });
        float split = position(order[middle], axis);
        // Points equal to the split go front, so the back half must lie strictly below it.
        std::size_t back = first;
        for (std::size_t i = first; i < first + count; ++i)
            if (position(order[i], axis) < split) std::swap(order[i], order[back++]);
        if (back == first || back == first + count) {
            if (count <= 12) return build(first, count, 41);
            back = middle;  // coincident positions: split the list anyway
        }
        const uint32_t index = static_cast<uint32_t>(nodes.size());
        Titanfall2::LightprobeBspNode_t &node = nodes.emplace_back();
        node.normal[axis] = 1.0f;
        node.distance = split;
        const uint32_t backChild = build(first, back - first, depth + 1);
        const uint32_t frontChild = build(back, first + count - back, depth + 1);
        nodes[index].children[0] = backChild;
        nodes[index].children[1] = frontChild;
        return index;
    };
    const uint32_t root = build(0, order.size(), 0);
    if (root & 0x80000000u) {
        // A single leaf still needs a root node; both sides share it.
        Titanfall2::LightprobeBspNode_t &node = nodes.emplace_back();
        node.normal[2] = 1.0f;
        node.children[0] = node.children[1] = root;
    }
}


/*
    EmitCsmTree()
    Cascaded shadow map object tree for one sun: static props (world geometry
    casts through the shadow meshes) in an AABB tree built in light space, where
    z is against the sun, x is horizontal and y = z x x, as fitted from retail
    Colony, Glitch, Homestead and Live Fire Stacks. Nodes use the cell AABB
    layout; references are object ids, as in OBJ_REFERENCES.
*/
static void EmitCsmNode(const Shared::visNode_t &node, std::size_t index) {
    std::size_t total = 0;
    std::function<void(const Shared::visNode_t &)> count = [&](const Shared::visNode_t &n) {
        total += n.refs.size();
        for (const auto &c : n.children) count(c);
    };
    count(node);
    Titanfall::CellAABBNode_t &out = Titanfall2::Bsp::csmAABBNodes.at(index);
    out = {};
    out.mins = node.minmax.mins;
    out.maxs = node.minmax.maxs;
    out.childCount = static_cast<uint8_t>(node.children.size());
    out.totalRefCount = static_cast<uint16_t>(std::min<std::size_t>(total, 65535));
    // Inner nodes too: the engine draws objRef .. objRef + totalRefCount for a node
    // wholly in view, without visiting its children (client.dll +0x2ED2CC).
    out.objRef = static_cast<uint16_t>(Titanfall2::Bsp::csmObjReferences.size());
    if (!node.refs.empty()) {
        out.objRefCount = static_cast<uint8_t>(node.refs.size());
        for (const Shared::visRef_t &ref : node.refs) Titanfall2::Bsp::csmObjReferences.push_back(ref.index);
    }
    if (node.children.empty()) return;
    const std::size_t first = Titanfall2::Bsp::csmAABBNodes.size();
    Titanfall2::Bsp::csmAABBNodes.resize(first + node.children.size());
    Titanfall2::Bsp::csmAABBNodes.at(index).firstChild = static_cast<uint16_t>(first);
    for (std::size_t i = 0; i < node.children.size(); ++i)
        EmitCsmNode(node.children[i], first + i);
}

// Whether sunlight reaches any of 27 points spread over a prop's box grown by 8 units (the
// corners, edge and face centres and the centre). Points inside a brush are skipped.
// The margin fits retail best: 8 units agree on 93.5% (Township) and 96.4% (Stacks) of props,
// 2 units inside the box 92.1% and 95.9%, 24 units 89.9% and 96.6%, 64 units 75.9% and 88.7%.
static bool SunReachesBox(const MinMax &box, const Vector3 &sun, const Respawn::Bake::Occluders &occluders) {
    const Vector3 toSky = vector3_normalised(-sun);
    const double far = 65536.0;
    for (int i = 0; i < 27; ++i) {
        Vector3 p;
        for (int axis = 0; axis < 3; ++axis) {
            const int step = (axis == 0 ? i : axis == 1 ? i / 3 : i / 9) % 3;
            const float lo = box.mins[axis], hi = box.maxs[axis];
            const float margin = 8.0f;
            p[axis] = step == 0 ? lo - margin : step == 1 ? (lo + hi) * 0.5f : hi + margin;
        }
        const V3 from{p.x(), p.y(), p.z()};
        if (occluders.inside(from)) continue;
        const V3 to{p.x() + toSky.x() * far, p.y() + toSky.y() * far, p.z() + toSky.z() * far};
        if (occluders.reachesSky(from, to)) return true;
    }
    return false;
}

static bool EmitCsmTree(const Vector3 &sun, const std::function<bool(const Vector3 &)> &owns,
                        const Respawn::Bake::Occluders *occluders, std::size_t &shaded) {
    if (Titanfall::Bsp::levelInfo.empty()) return false;
    // TF1 and TF2 both number static props from firstSkyMeshIndex rounded up
    // to 64, in cell and CSM references alike.
    const uint32_t shadowPropBase = (Titanfall::Bsp::levelInfo.at(0).firstSkyMeshIndex + 63u) & ~63u;
    const uint32_t visibilityPropBase = shadowPropBase;
    const Vector3 z = vector3_normalised(-sun);
    Vector3 x(sun.y(), -sun.x(), 0);
    x = vector3_length(x) < 1e-4f ? Vector3(1, 0, 0) : vector3_normalised(x);
    const Vector3 y = vector3_cross(z, x);
    std::vector<Shared::visRef_t> refs;
    for (const Shared::visRef_t &ref : Shared::visRefs) {
        if (ref.index < visibilityPropBase) continue;
        // Props flagged 0x10 (Source's STATIC_PROP_NO_SHADOW: foliage, vistas) cast no
        // cascaded shadow: none of thousands is in the tree on ten retail TF2 maps, nor any
        // of 91,054 on 29 TF1 maps.
        const std::size_t prop = ref.index - visibilityPropBase;
        if (g_game->bspVersion == 29 ? prop < Titanfall::Bsp::gameLumpProps.size() && (Titanfall::Bsp::gameLumpProps[prop].flags & 0x10)
                                     : prop < Titanfall2::Bsp::gameLumpProps.size() && (Titanfall2::Bsp::gameLumpProps[prop].flags & 0x10))
            continue;
        if (!owns((ref.minmax.mins + ref.minmax.maxs) * 0.5f)) continue;
        // Retail leaves out props the sun cannot reach: on Live Fire Township and Stacks,
        // 76-90% of the props in the tree have sunlit texels within 96 units, against 7-16%
        // of those left out. The rule is fitted; Respawn's compiler is not shipped. It gives
        // retail's answer for 80-98% of the props on 28 TF1 maps (median 91%).
        if (occluders && !SunReachesBox(ref.minmax, sun, *occluders)) {
            ++shaded;
            continue;
        }
        const uint32_t shadowIndex = shadowPropBase + (ref.index - visibilityPropBase);
        if (shadowIndex > std::numeric_limits<uint16_t>::max())
            Error("Cascaded shadow prop reference exceeds 16 bits");
        Shared::visRef_t &light = refs.emplace_back();
        light.index = static_cast<uint16_t>(shadowIndex);
        for (int corner = 0; corner < 8; ++corner) {
            const Vector3 p((corner & 1) ? ref.minmax.maxs.x() : ref.minmax.mins.x(),
                            (corner & 2) ? ref.minmax.maxs.y() : ref.minmax.mins.y(),
                            (corner & 4) ? ref.minmax.maxs.z() : ref.minmax.mins.z());
            light.minmax.extend(Vector3(vector3_dot(p, x), vector3_dot(p, y), vector3_dot(p, z)));
        }
    }
    if (refs.empty()) return false;
    const Shared::visNode_t root = Shared::MakeVisTree(refs, 1e30f);
    const std::size_t index = Titanfall2::Bsp::csmAABBNodes.size();
    Titanfall2::Bsp::csmAABBNodes.emplace_back();
    EmitCsmNode(root, index);
    if (Titanfall2::Bsp::csmAABBNodes.size() > 65535 || Titanfall2::Bsp::csmObjReferences.size() > 65535)
        Error("Cascaded shadow tree exceeds 16-bit node or reference indices");
    return true;
}


static bool IsSkyMesh(std::size_t index) {
    return (Titanfall::Bsp::meshes.at(index).flags & S_SKY) ||
           (Titanfall::Bsp::meshCompileFlags.at(index) & C_SKY);
}


// The triangles of a world mesh as thin prisms.
static void AddMeshPrisms(std::size_t index, std::vector<Respawn::Bake::Brush> &out) {
    const Titanfall::Mesh_t &mesh = Titanfall::Bsp::meshes.at(index);
    const int32_t base = Titanfall::Bsp::materialSorts.at(mesh.materialOffset).vertexOffset;
    for (uint32_t t = 0; t < mesh.triCount; ++t) {
        std::array<V3, 3> points;
        for (int k = 0; k < 3; ++k) {
            const std::size_t v = base + Titanfall::Bsp::meshIndices.at(mesh.triOffset + t * 3 + k);
            uint32_t position;
            switch (mesh.flags & 0x600) {
                case S_VERTEX_LIT_BUMP: position = Titanfall::Bsp::vertexLitBumpVertices.at(v).vertexIndex; break;
                case S_VERTEX_UNLIT:    position = Titanfall::Bsp::vertexUnlitVertices.at(v).vertexIndex; break;
                case S_VERTEX_UNLIT_TS: position = Titanfall::Bsp::vertexUnlitTSVertices.at(v).vertexIndex; break;
                default:                position = Titanfall::Bsp::vertexLitFlatVertices.at(v).vertexIndex; break;
            }
            const Vector3 &p = Titanfall::Bsp::vertices.at(position);
            points[k] = {p.x(), p.y(), p.z()};
        }
        Respawn::Bake::Brush prism = Respawn::Bake::trianglePrism(points);
        if (!prism.planes.empty()) out.push_back(std::move(prism));
    }
}


/*
    EmitShadowEnvironments()
    One shadow environment per light environment, each owning the opaque and
    alpha-tested world shadow meshes and the light-space tree of static props
    inside its light_environment_volume; the gameplay environment owns the rest.
    Retail splits casters this way: sp_hub_timeshift's three environments own 13,
    16 and 16 shadow meshes, and every MP menu stage owns one. A sun casts
    cascaded shadows only from its own environment's casters (TF2-32: without
    them a volume's region drew no sun shadows in Northstar, 6 December 2026).
    Only triangles the sun reaches are casters, as in retail (shadow_casters.h);
    worldspawn "_remap_all_shadow_casters" "1" keeps the hidden ones.
*/
static void EmitShadowEnvironments(const Respawn::Bake::Occluders *occluders, bool allCasters) {
    std::map<int, Vector3> suns;  // environment -> sun direction
    for (std::size_t i = 0; i < Titanfall2::Bsp::worldLights.size(); i++)
        if (Titanfall2::Bsp::worldLights[i].type == 3)
            suns.emplace(bakeLightEnvironments[i], Titanfall2::Bsp::worldLights[i].normal);
    if (suns.empty())
        return;
    if (g_game->bspVersion == 29 && !Titanfall::Bsp::levelInfo.empty()) {
        const auto gameplaySun = suns.find(GameplayEnvironment());
        if (gameplaySun != suns.end())
            Titanfall::Bsp::levelInfo.front().unk2 = gameplaySun->second;
    }

    // The environment a caster belongs to: the light_environment_volume around
    // its bounds centre (if that environment has a sun), else gameplay.
    std::vector<EnvironmentVolume> volumes;
    for (const entity_t &e : entities)
        if (e.classname_is("light_environment_volume"))
            volumes.push_back(ParseVolume(e));
    const int fallback = GameplayEnvironment();
    auto environmentOf = [&](const Vector3 &c) {
        const V3 p{c.x(), c.y(), c.z()};
        for (const EnvironmentVolume &volume : volumes)
            if (suns.count(volume.environment) && volume.contains(p))
                return volume.environment;
        return fallback;
    };
    auto meshEnvironment = [&](uint32_t m) { const MinMax &box = Titanfall::Bsp::meshBoxes.at(m); return environmentOf((box.mins + box.maxs) * 0.5f); };

    // Shadow meshes from the world model's opaque meshes (before decals,
    // translucent and sky), position-only with mesh-local 16-bit indices.
    const Titanfall::Model_t &world = Titanfall::Bsp::models.at(0);
    const uint32_t opaqueEnd = Titanfall::Bsp::levelInfo.empty() ? world.meshCount
                             : std::min(world.meshCount, Titanfall::Bsp::levelInfo[0].firstDecalMeshIndex);
    std::map<std::array<float, 3>, uint16_t> lookup;
    Titanfall2::ShadowMesh_t *current = nullptr;
    auto flush = [&]() { current = nullptr; lookup.clear(); };
    // Water never casts, in retail either (0x8 is Source's SURF_WARP).
    auto castsOpaque = [&](uint32_t m, int environment) {
        const Titanfall::Mesh_t &mesh = Titanfall::Bsp::meshes.at(m);
        return !IsSkyMesh(m) && !(mesh.flags & (S_TRANSLUCENT | 0x8)) &&
               !(Titanfall::Bsp::meshCompileFlags.at(m) & C_ALPHASHADOW) && meshEnvironment(m) == environment;
    };
    auto castsAlpha = [&](uint32_t m, int environment) {
        return !IsSkyMesh(m) && meshEnvironment(m) == environment && (Titanfall::Bsp::meshCompileFlags.at(m) & C_ALPHASHADOW);
    };
    // Which casters' triangles the sun reaches, over the opaque ones of the same environment.
    std::map<uint32_t, std::vector<char>> sunlit;
    std::size_t hidden = 0;
    auto findSunlit = [&](int environment, const Vector3 &sun) {
        sunlit.clear();
        if (allCasters) return;
        std::vector<std::array<V3, 3>> opaque, alpha;
        std::vector<std::pair<uint32_t, uint32_t>> owners, alphaOwners;
        for (uint32_t m = world.firstMesh; m < world.firstMesh + world.meshCount; m++) {
            const bool solid = m < world.firstMesh + opaqueEnd && castsOpaque(m, environment);
            if (!solid && !castsAlpha(m, environment)) continue;
            const Titanfall::Mesh_t &mesh = Titanfall::Bsp::meshes.at(m);
            const int32_t base = Titanfall::Bsp::materialSorts.at(mesh.materialOffset).vertexOffset;
            sunlit[m].assign(mesh.triCount, 0);
            for (uint32_t t = 0; t < mesh.triCount; t++) {
                std::array<V3, 3> triangle;
                for (int k = 0; k < 3; k++) {
                    const std::size_t v = base + Titanfall::Bsp::meshIndices.at(mesh.triOffset + t * 3 + k);
                    uint32_t position;
                    switch (mesh.flags & 0x600) {
                        case S_VERTEX_LIT_BUMP: position = Titanfall::Bsp::vertexLitBumpVertices.at(v).vertexIndex; break;
                        case S_VERTEX_UNLIT:    position = Titanfall::Bsp::vertexUnlitVertices.at(v).vertexIndex; break;
                        case S_VERTEX_UNLIT_TS: position = Titanfall::Bsp::vertexUnlitTSVertices.at(v).vertexIndex; break;
                        default:                position = Titanfall::Bsp::vertexLitFlatVertices.at(v).vertexIndex; break;
                    }
                    const Vector3 &p = Titanfall::Bsp::vertices.at(position);
                    triangle[k] = {p.x(), p.y(), p.z()};
                }
                (solid ? opaque : alpha).push_back(triangle);
                (solid ? owners : alphaOwners).emplace_back(m, t);
            }
        }
        const Respawn::Bake::TriangleSet set(opaque, occluders ? occluders->sky() : nullptr);
        const V3 toSun{-sun.x(), -sun.y(), -sun.z()};
        const unsigned threads = static_cast<unsigned>(std::max(1, numthreads));
        auto test = [&](const std::vector<std::array<V3, 3>> &triangles, const std::vector<std::pair<uint32_t, uint32_t>> &from) {
            Respawn::Bake::detail::parallelFor(triangles.size(), threads, [&](std::size_t i) {
                if (set.reached(triangles[i], toSun)) sunlit.at(from[i].first)[from[i].second] = 1;
            });
        };
        test(opaque, owners);
        test(alpha, alphaOwners);
        for (const auto &[m, lit] : sunlit) hidden += std::count(lit.begin(), lit.end(), 0);
    };
    auto isSunlit = [&](uint32_t m, uint32_t t) { return allCasters || sunlit.at(m)[t]; };
    auto emitOpaque = [&](int environment) {
    flush();
    for (uint32_t m = world.firstMesh; m < world.firstMesh + opaqueEnd; m++) {
        if (!castsOpaque(m, environment))
            continue;
        const Titanfall::Mesh_t &mesh = Titanfall::Bsp::meshes.at(m);
        const int32_t base = Titanfall::Bsp::materialSorts.at(mesh.materialOffset).vertexOffset;
        for (uint32_t t = 0; t < mesh.triCount; t++) {
            if (!isSunlit(m, t)) continue;
            if (!current || lookup.size() + 3 > 65535) {
                flush();
                Titanfall2::Bsp::shadowMeshes.push_back({static_cast<uint32_t>(Titanfall2::Bsp::shadowMeshVertices.size()), 0, 1, -1});
                current = &Titanfall2::Bsp::shadowMeshes.back();
            }
            for (int k = 0; k < 3; k++) {
                const std::size_t v = base + Titanfall::Bsp::meshIndices.at(mesh.triOffset + t * 3 + k);
                uint32_t position;
                switch (mesh.flags & 0x600) {
                    case S_VERTEX_LIT_BUMP: position = Titanfall::Bsp::vertexLitBumpVertices.at(v).vertexIndex; break;
                    case S_VERTEX_UNLIT:    position = Titanfall::Bsp::vertexUnlitVertices.at(v).vertexIndex; break;
                    case S_VERTEX_UNLIT_TS: position = Titanfall::Bsp::vertexUnlitTSVertices.at(v).vertexIndex; break;
                    default:                position = Titanfall::Bsp::vertexLitFlatVertices.at(v).vertexIndex; break;
                }
                const Vector3 &p = Titanfall::Bsp::vertices.at(position);
                const std::array<float, 3> key{p.x(), p.y(), p.z()};
                auto found = lookup.find(key);
                if (found == lookup.end()) {
                    found = lookup.emplace(key, static_cast<uint16_t>(Titanfall2::Bsp::shadowMeshVertices.size() - current->vertexOffset)).first;
                    Titanfall2::Bsp::shadowMeshVertices.push_back(p);
                }
                Titanfall2::Bsp::shadowMeshIndices.push_back(found->second);
            }
            current->triangleCount++;
        }
    }
    };

    // Alpha-tested casters ("surfaceparm alphashadow"): position and texture UV in
    // SHADOW_MESH_ALPHA_VERTICES (0x7D), one shadow mesh per material sort so the
    // engine can test the sort's texture alpha. Their indices follow the opaque ones.
    auto emitAlpha = [&](int environment) {
    std::map<uint16_t, std::vector<uint32_t>> alphaMeshes;  // material sort -> meshes
    for (uint32_t m = world.firstMesh; m < world.firstMesh + world.meshCount; m++)
        if (castsAlpha(m, environment))
            alphaMeshes[Titanfall::Bsp::meshes.at(m).materialOffset].push_back(m);
    for (const auto &[sort, meshes] : alphaMeshes) {
        Titanfall2::ShadowMesh_t *alpha = nullptr;
        std::map<std::array<float, 5>, uint16_t> alphaLookup;
        for (uint32_t m : meshes) {
            const Titanfall::Mesh_t &mesh = Titanfall::Bsp::meshes.at(m);
            const int32_t base = Titanfall::Bsp::materialSorts.at(mesh.materialOffset).vertexOffset;
            for (uint32_t t = 0; t < mesh.triCount; t++) {
                if (!isSunlit(m, t)) continue;
                if (!alpha || alphaLookup.size() + 3 > 65535) {
                    alphaLookup.clear();
                    Titanfall2::Bsp::shadowMeshes.push_back({static_cast<uint32_t>(Titanfall2::Bsp::shadowMeshAlphaVertices.size()), 0, 0,
                                                             static_cast<int16_t>(sort)});
                    alpha = &Titanfall2::Bsp::shadowMeshes.back();
                }
                for (int k = 0; k < 3; k++) {
                    const std::size_t v = base + Titanfall::Bsp::meshIndices.at(mesh.triOffset + t * 3 + k);
                    uint32_t position;
                    Vector2 uv;
                    switch (mesh.flags & 0x600) {
                        case S_VERTEX_LIT_BUMP: position = Titanfall::Bsp::vertexLitBumpVertices.at(v).vertexIndex; uv = Titanfall::Bsp::vertexLitBumpVertices.at(v).textureUV; break;
                        case S_VERTEX_UNLIT:    position = Titanfall::Bsp::vertexUnlitVertices.at(v).vertexIndex; uv = Titanfall::Bsp::vertexUnlitVertices.at(v).textureUV; break;
                        case S_VERTEX_UNLIT_TS: position = Titanfall::Bsp::vertexUnlitTSVertices.at(v).vertexIndex; uv = Titanfall::Bsp::vertexUnlitTSVertices.at(v).textureUV; break;
                        default:                position = Titanfall::Bsp::vertexLitFlatVertices.at(v).vertexIndex; uv = Titanfall::Bsp::vertexLitFlatVertices.at(v).textureUV; break;
                    }
                    const Vector3 &p = Titanfall::Bsp::vertices.at(position);
                    const std::array<float, 5> key{p.x(), p.y(), p.z(), uv.x(), uv.y()};
                    auto found = alphaLookup.find(key);
                    if (found == alphaLookup.end()) {
                        found = alphaLookup.emplace(key, static_cast<uint16_t>(Titanfall2::Bsp::shadowMeshAlphaVertices.size() - alpha->vertexOffset)).first;
                        Titanfall2::Bsp::shadowMeshAlphaVertices.push_back(key);
                    }
                    Titanfall2::Bsp::shadowMeshIndices.push_back(found->second);
                }
                alpha->triangleCount++;
            }
        }
    }
    };

    // Each environment's casters are one contiguous range of shadow meshes, in
    // environment order (retail: the menu stage at *0 owns mesh 0, gameplay the rest).
    const float big = std::numeric_limits<float>::max();
    int32_t expected = 0;
    std::size_t shaded = 0;
    for (const auto &[environment, normal] : suns) {
        if (environment != expected)
            Sys_FPrintf(SYS_WRN, "WARNING: light environment indices should be consecutive from 0 (found %d)\n", environment);
        expected++;
        const int32_t firstMesh = static_cast<int32_t>(Titanfall2::Bsp::shadowMeshes.size());
        findSunlit(environment, normal);
        emitOpaque(environment);
        emitAlpha(environment);
        const int32_t lastMesh = static_cast<int32_t>(Titanfall2::Bsp::shadowMeshes.size());
        const int32_t firstNode = static_cast<int32_t>(Titanfall2::Bsp::csmAABBNodes.size());
        const int32_t firstRef = static_cast<int32_t>(Titanfall2::Bsp::csmObjReferences.size());
        const int env = environment;
        if (!EmitCsmTree(normal, [&](const Vector3 &c) { return environmentOf(c) == env; }, occluders, shaded)) {
            Titanfall::CellAABBNode_t &root = Titanfall2::Bsp::csmAABBNodes.emplace_back();
            root = {};
            const float extent = g_game->bspVersion == 29 ? 0.0f : big;
            root.mins = Vector3(extent, extent, extent);
            root.maxs = Vector3(-extent, -extent, -extent);
        }
        Titanfall2::Bsp::shadowEnvironments.push_back({firstNode, firstRef, firstMesh,
                                                       static_cast<int32_t>(Titanfall2::Bsp::csmAABBNodes.size()),
                                                       static_cast<int32_t>(Titanfall2::Bsp::csmObjReferences.size()), lastMesh, normal});
    }
    if (hidden) Sys_Printf("%9zu triangles left out of the shadow meshes: no sunlight reaches them\n", hidden);
    if (shaded) Sys_Printf("%9zu static props left out of the cascaded shadow tree: no sunlight reaches them\n", shaded);
}


/*
    IsLightEntity()
*/
bool Titanfall2::IsLightEntity(const entity_t &e) {
    // Other light_* classes (Quake torches, fluoros, globes) bake as point lights.
    return e.classname_is("light") || (e.classname_prefixed("light_") && !e.classname_is("light_environment_volume"));
}


/*
    CollectLight()
    Converts a light entity into world-light records for EmitLighting
*/
void Titanfall2::CollectLight(const entity_t &e) {
    try {
        if (e.classname_is("light_environment")) {
            const V3 origin = OriginForEntity(e);
            const int environment = EnvironmentIndex(e, environments++);
            const bool gameplay = environment == GameplayEnvironment();
            PendingLight ambient;
            ambient.environment = environment;
            ambient.light.type = LightType::Ambient;
            ambient.light.origin = origin;
            if (ColourForKey(e, "_ambient", ambient.light.intensity)) {
                ambient.record = BaseRecord(ambient.light, 5);
                pendingLights.push_back(ambient);
                environmentAmbients[environment] = ambient.light.intensity;
                if (gameplay)
                    Titanfall2::Bsp::ambient = ambient.light.intensity;
            }

            PendingLight sun;
            sun.environment = environment;
            sun.light.type = LightType::Sun;
            sun.light.origin = origin;
            sun.light.direction = DirectionForEntity(e, -90);
            if (!ColourForKey(e, "_light", sun.light.intensity))
                sun.light.intensity = {1, 1, 1};
            // Every sun is realtime: texels inside a light_environment_volume get
            // that environment's sun slot, the rest the gameplay sun (TF2-32).
            // Probes and cubemaps outside the volumes see only the gameplay sun
            // (Titanfall2::Bsp::gameplayLights).
            sun.light.realtime = true;
            sun.light.environment = environment;
            sun.record = BaseRecord(sun.light, 3);
            sun.record.normal = Vector3(sun.light.direction.x, sun.light.direction.y, sun.light.direction.z);
            sun.record.flags = FlagSun;
            pendingLights.push_back(sun);
            return;
        }

        // Retail world lights never use the style field (style 0 in all 3,123
        // records of six v37 maps), so switchable/flicker styles have no
        // record form. Bake them as constant lights and say so.
        const int style = e.intForKey("_style", "style");
        if (style != 0)
            Sys_FPrintf(SYS_WRN, "WARNING: %s at %s has style %d; Respawn world lights have no light styles, baking it as a constant light\n",
                        e.classname(), e.valueForKey("origin"), style);

        const bool spot = e.classname_is("light_spot");
        PendingLight pending;
        Light &light = pending.light;
        light.type = spot ? LightType::Spot : LightType::Point;
        light.origin = OriginForEntity(e);
        light.realtime = !HasKey(e, "realtime") || e.intForKey("realtime") != 0;
        double quakeBrightness = 0;
        if (!ColourForKey(e, "_light", light.intensity)) {
            quakeBrightness = DoubleForKey(e, "light", 300);
            light.intensity = QuakeColour(e, quakeBrightness);
        }
        pending.record = BaseRecord(light, spot ? 2 : 1);
        const bool pbr = HasKey(e, "_pbr_falloff") && e.intForKey("_pbr_falloff") == 1;
        SetFalloff(e, light, pending.record, quakeBrightness);
        light.pbrFalloff = pbr;
        if (HasKey(e, "_source_attenuation")) {
            if (light.realtime) throw std::invalid_argument("Source attenuation requires a baked light");
            double c = 0, l = 0, q = 0;
            if (sscanf(e.valueForKey("_source_attenuation"), "%lf %lf %lf", &c, &l, &q) != 3 ||
                !std::isfinite(c) || !std::isfinite(l) || !std::isfinite(q) || c < 0 || l < 0 || q < 0 || c + l + q <= 0)
                throw std::invalid_argument("Invalid Source attenuation coefficients");
            light.sourceAttenuation = true;
            light.sourceCoefficients = {c, l, q};
        }
        pending.record.flags = pbr ? FlagPbrFalloff : FlagLegacyFalloff;
        if (light.realtime) {
            const int shadows = HasKey(e, "realtime_shadows") ? e.intForKey("realtime_shadows") : 0;
            pending.record.flags |= FlagRealtimeBit;
            if (shadows == 0) pending.record.flags |= FlagNoRealtimeShadows;
            if (shadows == 2) pending.record.flags |= FlagDynamicShadows;
        }

        if (spot) {
            // As VRAD's ParseLightSpot: an inner cone of 0 means 10 degrees and the outer cone is
            // at least the inner, with no upper limit. All 17,956 retail TF1 and TF2 spots with
            // one light at their origin follow it; many have a 90-degree cone.
            double outer = DoubleForKey(e, "_cone", 45);
            double inner = DoubleForKey(e, "_inner_cone", outer * 0.5);
            if (inner == 0) inner = 10;
            outer = std::max(outer, inner);
            light.direction = SpotDirection(e);
            light.cosOuter = std::cos(outer * Pi / 180);
            light.cosInner = std::cos(inner * Pi / 180);
            pending.record.normal = Vector3(light.direction.x, light.direction.y, light.direction.z);
            pending.record.stopdot = light.cosInner;
            pending.record.stopdot2 = light.cosOuter;
            light.exponent = DoubleForKey(e, "_exponent", 1);
            pending.record.exponent = light.exponent;
        } else {
            pending.record.normal = Vector3(1, 0, 0);
        }
        // The record's last floats are the entity's "_emitter_radius" and
        // "_specular_intensity" (the middle one is 0): all 218 point and spot lights of
        // retail Township and 127 of Stacks match their keys. Retail spots are mostly
        // 0.05-0.5; writing 1 gave every spot full specular on glossy floors (TF2-13).
        // Without the key, spots keep 1 and points 0, as before.
        pending.record.emitterRadius = float(DoubleForKey(e, "_emitter_radius", 0));
        pending.record.specularIntensity = float(DoubleForKey(e, "_specular_intensity", spot ? 1 : 0));
        pendingLights.push_back(pending);
    } catch (const std::exception &error) {
        Sys_FPrintf(SYS_WRN, "WARNING: Skipping %s at %s: %s\n", e.classname(), e.valueForKey("origin"), error.what());
    }
}


namespace {
// Convex pieces of static props' collision models, as brushes.
std::vector<Respawn::Bake::Brush> g_propOccluders;
// Titanfall 1: the props' drawn models, which block light in place of those pieces.
std::vector<Respawn::Bake::MeshInstance> g_propModels;
// Their triangles, for the light they bounce back.
struct PropTriangle { V3 a, b, c, normal; };
std::vector<PropTriangle> g_propTriangles;

// A panel set into a wall has its illumination position inside the wall, where a probe is black and
// so is the prop. Retail has light on most such props (116 on Stacks; Fracture has 571 that were
// black only in remap, 157 with this). Take the nearest free point; retail's own rule is not
// known. Unchanged when none is within 64 units.
Respawn::Bake::V3 OutsideWorld(Respawn::Bake::V3 p, const Respawn::Bake::Occluders &world) {
    using Respawn::Bake::V3;
    const bool triangles = world.hasTriangles();
    const auto buried = [&](V3 from) {
        if (world.inside(from)) return true;
        if (!triangles) return false;
        // Inside the shell of a recovered mesh most rays first meet back faces.
        int back = 0;
        for (int k = 0; k < 16; ++k) {
            const double z = 1 - (2 * k + 1) / 16.0, r = std::sqrt(1 - z * z), a = 2.39996323 * k;
            const V3 dir{r * std::cos(a), r * std::sin(a), z};
            double fraction;
            V3 normal;
            int hit = -1;
            if (world.firstHit(from, from + dir * 16384.0, fraction, normal, &hit))
                back += Respawn::Bake::dot(world.brush(hit).facing, dir) > 0;
        }
        return back >= 9;
    };
    if (!buried(p)) return p;
    for (double distance = 2; distance <= 64; distance *= 1.41421356)
        for (int corner = 1; corner <= 3; corner++)  // along axes, then edges, then corners
            for (int z = 1; z >= -1; z--)
                for (int y = -1; y <= 1; y++)
                    for (int x = -1; x <= 1; x++) {
                        if (x * x + y * y + z * z != corner) continue;
                        const V3 way = V3{double(x), double(y), double(z)} * (1 / std::sqrt(corner)), q = p + way * distance;
                        if (buried(q)) continue;
                        return buried(q + way * 4) ? q : q + way * 4;  // clear of the surface itself
                    }
    return p;
}

// Points every ~`spacing` units over the triangles, each standing for the same area; wider
// apart on maps with huge props (Forwardbase Kodai's rocks would take 6 million).
std::vector<Respawn::Bake::Options::Reflector> PropReflectors(double spacing, double albedo) {
    constexpr double most = 1000000;
    double total = 0;
    for (const PropTriangle &t : g_propTriangles)
        total += 0.5 * Respawn::Bake::length(Respawn::Bake::cross(t.b - t.a, t.c - t.a));
    spacing = std::max(spacing, std::sqrt(total / most));
    std::vector<Respawn::Bake::Options::Reflector> out;
    double owed = 0;  // area not yet given a point, so small triangles still count
    for (const PropTriangle &t : g_propTriangles) {
        const double area = 0.5 * Respawn::Bake::length(Respawn::Bake::cross(t.b - t.a, t.c - t.a)) / (spacing * spacing);
        owed += area;
        const int points = static_cast<int>(owed);
        owed -= points;
        for (int i = 0; i < points; i++) {
            // R2 sequence folded into the triangle.
            double u = std::fmod(0.5 + (i + 1) * 0.7548776662466927, 1.0), v = std::fmod(0.5 + (i + 1) * 0.5698402909980532, 1.0);
            if (u + v > 1) { u = 1 - u; v = 1 - v; }
            out.push_back({t.a + (t.b - t.a) * u + (t.c - t.a) * v, t.normal, {albedo, albedo, albedo}});
        }
    }
    return out;
}
}

/*
    WorldCutouts()
    The world's alpha-tested faces (grates, fences) as light blockers. Fitted to retail:
    Titanfall 2's sun masks follow the holes. Texels behind grates and fences keep 10-55% of
    the sun on nine maps, most of them partly lit. Titanfall 1's shade as if solid: on 28 maps a
    ray through a hole of a grate or fence is as dark (0.9-1.0) as one through the metal, except
    for textures that are mostly empty (Angel City's sails, 13% solid: 0.27; Fracture's hanging
    wires: 0.17), whose holes count.
*/
static std::shared_ptr<const Respawn::Bake::TriangleMesh> WorldCutouts() {
    auto out = std::make_shared<Respawn::Bake::TriangleMesh>();
    if (Titanfall::Bsp::models.empty()) return nullptr;
    const bool tf1 = g_game->bspVersion == 29;
    std::map<const shaderInfo_t *, int> cutouts;  // -1: solid, -2: blocks nothing
    const auto &model = Titanfall::Bsp::models.at(0);
    const uint32_t end = Titanfall::Bsp::levelInfo.empty() ? model.meshCount
        : std::min(model.meshCount, Titanfall::Bsp::levelInfo[0].firstDecalMeshIndex);
    for (uint32_t m = model.firstMesh; m < model.firstMesh + end; ++m) {
        const auto &mesh = Titanfall::Bsp::meshes.at(m);
        const int flags = Titanfall::Bsp::meshCompileFlags.at(m);
        if (!(flags & C_ALPHASHADOW) || (flags & (C_TRANSLUCENT | C_NODRAW)) || (mesh.flags & S_TRANSLUCENT) || IsSkyMesh(m)) continue;
        const shaderInfo_t *shader = Titanfall::Bsp::meshShaders.at(m);
        const auto [entry, isNew] = cutouts.try_emplace(shader, -1);
        if (isNew) {
            const image_t *image = shader->shaderImage;
            if (image && image->pixels && image->width > 0 && image->height > 0 && !strEqual(image->name.c_str(), DEFAULT_IMAGE)) {
                Respawn::Bake::Cutout holes = Titanfall2::ImageCutout(*image);
                const auto solid = std::count(holes.solid.begin(), holes.solid.end(), std::uint8_t(1));
                if (!tf1 || solid * 4 < std::ptrdiff_t(holes.solid.size())) entry->second = out->addCutout(std::move(holes));
            } else if (!tf1) entry->second = -2;  // nothing says where it is solid
        }
        if (entry->second == -2) continue;
        const auto base = Titanfall::Bsp::materialSorts.at(mesh.materialOffset).vertexOffset;
        for (uint32_t t = 0; t < mesh.triCount; ++t) {
            V3 points[3];
            double uv[3][2];
            for (int k = 0; k < 3; ++k) {
                const auto v = base + Titanfall::Bsp::meshIndices.at(mesh.triOffset + t * 3 + k);
                const auto take = [&](const auto &vertex) {
                    const auto &xyz = Titanfall::Bsp::vertices.at(vertex.vertexIndex);
                    points[k] = {xyz.x(), xyz.y(), xyz.z()};
                    uv[k][0] = vertex.textureUV.x();
                    uv[k][1] = vertex.textureUV.y();
                };
                switch (mesh.flags & 0x600) {
                    case S_VERTEX_LIT_BUMP: take(Titanfall::Bsp::vertexLitBumpVertices.at(v)); break;
                    case S_VERTEX_UNLIT: take(Titanfall::Bsp::vertexUnlitVertices.at(v)); break;
                    case S_VERTEX_UNLIT_TS: take(Titanfall::Bsp::vertexUnlitTSVertices.at(v)); break;
                    default: take(Titanfall::Bsp::vertexLitFlatVertices.at(v)); break;
                }
            }
            out->add(points, uv, entry->second);
        }
    }
    out->finish();
    return out->size() ? out : nullptr;
}

std::size_t Titanfall2::PropOccluderHullCount() { return g_propOccluders.size(); }

int Titanfall2::AddPropOccluderModel(std::shared_ptr<const Respawn::Bake::TriangleMesh> mesh, const Matrix4 &transform) {
    const auto axis = [&](const Vector3 &way) {
        const Vector3 v = matrix4_transformed_direction(transform, way);
        return V3{v.x(), v.y(), v.z()};
    };
    const Vector3 at = matrix4_transformed_point(transform, Vector3(0, 0, 0));
    const V3 axes[3] = {axis(Vector3(1, 0, 0)), axis(Vector3(0, 1, 0)), axis(Vector3(0, 0, 1))};
    g_propModels.emplace_back(std::move(mesh), V3{at.x(), at.y(), at.z()}, axes);
    return static_cast<int>(g_propModels.size()) - 1;
}

void Titanfall2::AddPropOccluderHull(const std::vector<Vector3> &points, const std::vector<std::array<int, 3>> &triangles, bool standIn) {
    if (points.size() < 4 || triangles.size() < 4) return;
    Respawn::Bake::Brush hull;
    hull.standIn = standIn;
    hull.mins = {1e300, 1e300, 1e300};
    hull.maxs = {-1e300, -1e300, -1e300};
    V3 centre{};
    std::vector<V3> p;
    p.reserve(points.size());
    for (const Vector3 &q : points) {
        const V3 v{q.x(), q.y(), q.z()};
        p.push_back(v);
        centre = centre + v;
        hull.mins = Respawn::Bake::vmin(hull.mins, v);
        hull.maxs = Respawn::Bake::vmax(hull.maxs, v);
    }
    centre = centre * (1.0 / p.size());
    std::vector<PropTriangle> faces;
    for (const auto &t : triangles) {
        if (t[0] < 0 || t[1] < 0 || t[2] < 0 || std::size_t(std::max({t[0], t[1], t[2]})) >= p.size()) return;
        const V3 cross = Respawn::Bake::cross(p[t[1]] - p[t[0]], p[t[2]] - p[t[0]]);
        if (Respawn::Bake::length(cross) < 1e-9) continue;
        V3 n = Respawn::Bake::normalize(cross);
        if (Respawn::Bake::dot(n, p[t[0]] - centre) < 0) n = n * -1.0;
        hull.planes.push_back({n.x, n.y, n.z, Respawn::Bake::dot(n, p[t[0]])});
        faces.push_back({p[t[0]], p[t[1]], p[t[2]], n});
    }
    if (hull.planes.size() < 4) return;
    g_propOccluders.push_back(std::move(hull));
    g_propTriangles.insert(g_propTriangles.end(), faces.begin(), faces.end());
}


/*
    EmitLighting()
    Bakes lightmaps for every recorded chart and fills the lighting lumps
*/
void Titanfall2::EmitLighting(const entity_t &world) {
    Sys_Printf("--- EmitLighting ---\n");
    const auto started = std::chrono::steady_clock::now();

    // Retail TF2 order (all 36 retail maps, 5 December 2026): ambients, suns,
    // realtime spots, realtime points, then baked spots and baked points.
    // Hardware indices skip ambients.
    // Retail TF1 puts every realtime light before the baked ones (unshadowed
    // spots, shadowed spots, points), because its lightmap stores realtime light
    // slots as one-byte hardware indices (Angel City: 200 realtime of 676).
    const bool tf1 = g_game->bspVersion == 29;
    std::stable_sort(pendingLights.begin(), pendingLights.end(), [tf1](const PendingLight &a, const PendingLight &b) {
        auto rank = [tf1](const PendingLight &p) {
            const LightType t = p.light.type;
            if (t == LightType::Ambient) return 0;
            if (t == LightType::Sun) return 1;
            if (!tf1) return (p.light.realtime ? 2 : 4) + (t == LightType::Spot ? 0 : 1);
            if (!p.light.realtime) return t == LightType::Spot ? 5 : 6;
            // Flag-14 spots ("realtime_shadows" 1/2) precede flag-30 spots.
            if (t == LightType::Spot) return (p.record.flags & FlagNoRealtimeShadows) ? 3 : 2;
            return 4;
        };
        return rank(a) < rank(b);
    });
    // Worldspawn "_lightscale" scales every point and spot light.
    const double lightScale = HasKey(world, "_lightscale") ? DoubleForKey(world, "_lightscale", 1) : 1.0;
    if (lightScale != 1.0)
        Sys_Printf("%9.2f light scale\n", lightScale);
    int hardware = 0, pastByte = 0;
    for (PendingLight &pending : pendingLights) {
        if (pending.light.type == LightType::Point || pending.light.type == LightType::Spot) {
            pending.light.intensity = pending.light.intensity * lightScale;
            pending.record.intensity = Vector3(pending.light.intensity.x, pending.light.intensity.y, pending.light.intensity.z);
            // PBR-falloff lights store intensity x100000 (Coliseum spotlights).
            if (pending.record.flags & FlagPbrFalloff)
                pending.record.intensity = pending.record.intensity * static_cast<float>(PbrIntensityScale);
        }
        if (pending.light.type != LightType::Ambient)
            pending.light.hardwareIndex = hardware++;
        // TF1 texels name a realtime light in one byte, so lights past index 254 are baked.
        if (tf1 && pending.light.realtime && pending.light.hardwareIndex > 254) {
            pending.light.realtime = false;
            pending.record.flags &= ~(8 | 16);
            ++pastByte;
        }
        Titanfall2::Bsp::worldLights.push_back(pending.record);
        Titanfall2::Bsp::bakeLights.push_back(pending.light);
        bakeLightEnvironments.push_back(pending.environment);
    }
    if (pastByte)
        Sys_Warning("%d realtime lights past the 255 Titanfall 1 can address are baked instead\n", pastByte);
    Titanfall2::Bsp::gameplayLights = Titanfall2::Bsp::bakeLights;
    for (std::size_t i = 0; i < Titanfall2::Bsp::gameplayLights.size(); i++)
        if (Titanfall2::Bsp::gameplayLights[i].type == LightType::Sun && bakeLightEnvironments[i] != GameplayEnvironment())
            Titanfall2::Bsp::gameplayLights[i].realtime = false;
    // LEVEL_INFO's sun vector is the last sun record's normal (five TF1 and
    // eight TF2 retail maps). Without a sun the placeholder stays.
    for (auto light = Titanfall2::Bsp::worldLights.rbegin(); light != Titanfall2::Bsp::worldLights.rend(); ++light)
        if (light->type == 3) {
            if (!Titanfall::Bsp::levelInfo.empty()) Titanfall::Bsp::levelInfo.back().unk2 = light->normal;
            break;
        }

    // Opaque, non-sky world brushes cast shadows; sky brushes let sun and sky rays out.
    // A recovered scene (_remap_mesh) draws its imported triangles; its brushes are only
    // collision, thicker than what is seen, so they cast no light shadows.
    const bool recovered = world.valueForKey("_remap_mesh")[0] != 0;
    std::vector<Respawn::Bake::Brush> brushes, skySurfaces;
    for (const brush_t &brush : world.brushes) {
        if (recovered) break;
        bool visible = false, sky = false, translucent = false;
        for (const side_t &side : brush.sides) {
            if (side.bevel || !side.shaderInfo)
                continue;
            const int flags = side.shaderInfo->compileFlags;
            sky |= (flags & C_SKY) != 0;
            // Alpha-tested surfaces would shadow as solid boxes here; WorldCutouts() adds their faces.
            translucent |= (flags & (C_TRANSLUCENT | C_ALPHASHADOW)) != 0;
            visible |= (flags & C_NODRAW) == 0;
        }
        if (!sky && (!visible || translucent))
            continue;
        Respawn::Bake::Brush &out = (sky ? skySurfaces : brushes).emplace_back();
        // Supplemental collision planes do not define visible brush faces and
        // can have only a float planenum, leaving side.plane at zero. Feeding
        // that zero plane to the segment test makes the brush cast no shadow.
        for (const side_t &side : brush.sides) {
            if (side.bevel) continue;
            out.planes.push_back({side.plane.normal().x(), side.plane.normal().y(), side.plane.normal().z(), side.plane.dist()});
        }
        out.mins = {brush.minmax.mins.x(), brush.minmax.mins.y(), brush.minmax.mins.z()};
        out.maxs = {brush.minmax.maxs.x(), brush.minmax.maxs.y(), brush.minmax.maxs.z()};
    }
    if (recovered) {
        // A recovered scene's visible detail may have only triangle collision.
        // Thin closed triangle prisms let the existing convex BVH shadow these
        // surfaces without inventing render brushes or moving the recovered mesh.
        const auto &model = Titanfall::Bsp::models.at(0);
        const uint32_t opaqueEnd = Titanfall::Bsp::levelInfo.empty() ? model.meshCount
            : std::min(model.meshCount, Titanfall::Bsp::levelInfo[0].firstDecalMeshIndex);
        for (uint32_t m = model.firstMesh; m < model.firstMesh + opaqueEnd; ++m) {
            const auto &mesh = Titanfall::Bsp::meshes.at(m);
            if (IsSkyMesh(m) || (mesh.flags & S_TRANSLUCENT)) continue;
            if (Titanfall::Bsp::meshCompileFlags.at(m) & (C_ALPHASHADOW | C_TRANSLUCENT)) continue;
            const auto base = Titanfall::Bsp::materialSorts.at(mesh.materialOffset).vertexOffset;
            for (uint32_t t = 0; t < mesh.triCount; ++t) {
                std::array<V3, 3> points;
                V3 facing{};
                for (int k = 0; k < 3; ++k) {
                    const auto v = base + Titanfall::Bsp::meshIndices.at(mesh.triOffset + t*3 + k);
                    uint32_t p, normal;
                    const auto take = [&](const auto &vertex) { p = vertex.vertexIndex; normal = vertex.normalIndex; };
                    switch (mesh.flags & 0x600) {
                        case S_VERTEX_LIT_BUMP: take(Titanfall::Bsp::vertexLitBumpVertices.at(v)); break;
                        case S_VERTEX_UNLIT: take(Titanfall::Bsp::vertexUnlitVertices.at(v)); break;
                        case S_VERTEX_UNLIT_TS: take(Titanfall::Bsp::vertexUnlitTSVertices.at(v)); break;
                        default: take(Titanfall::Bsp::vertexLitFlatVertices.at(v)); break;
                    }
                    const auto &seen = Titanfall::Bsp::vertexNormals.at(normal);
                    facing = facing + V3{seen.x(), seen.y(), seen.z()};
                    const auto &xyz = Titanfall::Bsp::vertices.at(p);
                    points[k] = {xyz.x(),xyz.y(),xyz.z()};
                }
                Respawn::Bake::Brush prism = Respawn::Bake::trianglePrism(points);
                if (prism.planes.empty()) continue;
                const V3 n{prism.planes[0][0], prism.planes[0][1], prism.planes[0][2]};
                prism.facing = Respawn::Bake::dot(n, facing) < 0 ? n * -1.0 : n;
                brushes.push_back(std::move(prism));
            }
        }
    }
    // Static props shadow the sun masks and the bounce in lightmaps, as retail's do, but not
    // the sky visibility (SKY B and the ambient fill). Retail Live Fire Stacks, texels that
    // props darken most in remap: sun mask 0.07 (remap with props 0.02, without 0.65), SKY A
    // 0.23 (0.05, 0.37), sky factor 0.62 (0.08, 0.68). TF2-13. Probes see the
    // sun and local lights past the props too, except a prop's own; cubemaps keep the world only.
    std::vector<Respawn::Bake::Brush> withProps = brushes;
    const std::size_t firstPropHull = brushes.size();
    withProps.insert(withProps.end(), g_propOccluders.begin(), g_propOccluders.end());
    const std::size_t propPieces = g_propOccluders.size();
    std::vector<Respawn::Bake::Brush>().swap(g_propOccluders);
    // Sun and sky rays end at the sky, so a room beyond a sky shell does not shadow the one inside it.
    for (uint32_t m = 0; m < Titanfall::Bsp::models.at(0).meshCount; ++m)
        if (IsSkyMesh(Titanfall::Bsp::models[0].firstMesh + m)) AddMeshPrisms(Titanfall::Bsp::models[0].firstMesh + m, skySurfaces);
    const auto skyShell = std::make_shared<const Respawn::Bake::Occluders>(std::move(skySurfaces));
    Respawn::Bake::Occluders lightmapOccluders(std::move(withProps));
    lightmapOccluders.setSky(skyShell);
    if (!g_propModels.empty()) Sys_Printf("%9zu static props shadow lightmap sun and bounce with their drawn model\n", g_propModels.size());
    if (const auto cutouts = WorldCutouts()) {
        Sys_Printf("%9zu alpha-tested world triangles shadow lightmap sun and bounce\n", cutouts->size());
        const V3 axes[3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
        g_propModels.emplace_back(cutouts, V3{}, axes);  // last: probes name the props' own models by index
    }
    lightmapOccluders.addModels(std::move(g_propModels));
    g_propModels.clear();
    Respawn::Bake::Occluders occluders(std::move(brushes));
    occluders.setSky(skyShell);
    Sys_Printf("%9zu static prop collision pieces shadow lightmap sun and bounce\n", propPieces);

    // Page sizes: used area rounded up to a power of two, as retail pages are.
    std::vector<Respawn::Bake::PageSize> pages;
    for (const Respawn::LightmapPageExtent &used : Shared::lightmapAtlas.used()) {
        auto round = [](std::uint32_t v) { std::uint32_t p = 16; while (p < v) p <<= 1; return p; };
        pages.push_back({round(used.width), round(used.height)});
    }
    if (pages.empty())
        pages.push_back({16, 16});
    for (const Respawn::Bake::PageSize &page : pages)
        Titanfall2::Bsp::lightmapHeaders.push_back({1, static_cast<uint16_t>(page.width), static_cast<uint16_t>(page.height)});

    // Normalize vertex lightmap UVs now that page sizes are final.
    for (const Titanfall::Bsp::LightmapVertexRange &range : Titanfall::Bsp::lightmapVertexRanges) {
        const Respawn::Bake::PageSize &page = pages.at(range.page);
        const Vector2 scale(1.0f / page.width, 1.0f / page.height);
        for (std::size_t i = range.first; i < range.first + range.count; i++) {
            Vector2 &uv = range.bump ? Titanfall::Bsp::vertexLitBumpVertices.at(i).lightmapUV
                                     : Titanfall::Bsp::vertexLitFlatVertices.at(i).lightmapUV;
            uv = Vector2(uv.x() * scale.x(), uv.y() * scale.y());
        }
    }

    Respawn::Bake::Options options;
    // Honour the compiler-wide CPU budget for both TF1 and TF2 baking.
    options.threads = static_cast<unsigned>(std::max(1, numthreads));
    if (!tf1) options.probeNoSun = 1;
    if (tf1) {
        options.sunSlots = false;
        options.hardwareSlots = true;
        options.unshadowedSlots = true;
        options.sunOcclusionAlpha = true;
        options.sunBounceFade = 1.0 / 16384;  // not checked in Titanfall 2, whose level is right without it
    }
    options.luxelSize = Shared::luxelSize;
    // Authored outdoor test yards can opt out of sampled sky occlusion while
    // retaining realtime light shadow masks. Keep the existing default bake.
    if (HasKey(world, "_skyocclusion"))
        options.ambientOcclusion = DoubleForKey(world, "_skyocclusion", 1) > 0;
    if (HasKey(world, "_skyminvisibility")) {
        const double minimum = DoubleForKey(world, "_skyminvisibility", 0);
        if (!std::isfinite(minimum)) Error("Minimum sky visibility must be finite");
        options.minimumSkyVisibility = std::clamp(minimum, 0.0, 1.0);
    }
    if (HasKey(world, "_skyfixedpattern"))
        options.ambientFixedPattern = DoubleForKey(world, "_skyfixedpattern", 0) > 0;
    if (HasKey(world, "_skysamples")) {
        const double samples = DoubleForKey(world, "_skysamples", 16);
        if (!std::isfinite(samples)) Error("Sky sample count must be finite");
        options.ambientSamples = static_cast<int>(std::clamp(samples, 1.0, 256.0));
    }
    // Worldspawn "_bounces" caps the diffuse bounces (default: until they converge).
    if (HasKey(world, "_bounces"))
        options.bounces = static_cast<int>(std::clamp(DoubleForKey(world, "_bounces", 100), 1.0, 1000.0));
    // Worldspawn "_bouncescale" scales the indirect light (0 disables it).
    if (HasKey(world, "_bouncescale")) {
        options.bounceScale = DoubleForKey(world, "_bouncescale", 1);
        if (options.bounceScale <= 0)
            options.bounceSamples = 0;
    }
    // Worldspawn "_sunbouncefade" sets how soon the sun's bounce fades with distance (0: never).
    if (HasKey(world, "_sunbouncefade")) {
        const double fade = DoubleForKey(world, "_sunbouncefade", options.sunBounceFade);
        if (!std::isfinite(fade) || fade < 0) Error("_sunbouncefade must be finite and nonnegative");
        options.sunBounceFade = fade;
    }
    // Quality and level overrides. "_ambientscale" adds a flat share of the sky colour to
    // SKY A (default 0, as in retail: the engine adds the sky itself). Ray counts trade compile time for less noise; the filter radii
    // (texels, 0 = off) smooth sky visibility and bounce within each chart.
    if (HasKey(world, "_ambientscale")) {
        const double scale = DoubleForKey(world, "_ambientscale", options.ambientScale);
        if (!std::isfinite(scale) || scale < 0) Error("_ambientscale must be finite and nonnegative");
        options.ambientScale = scale;
    }
    if (HasKey(world, "_bouncesamples") && options.bounceSamples > 0) {
        const double samples = DoubleForKey(world, "_bouncesamples", 16);
        if (!std::isfinite(samples)) Error("Bounce sample count must be finite");
        options.bounceSamples = static_cast<int>(std::clamp(samples, 1.0, 256.0));
    }
    if (HasKey(world, "_skyfilter"))
        options.skyFilterRadius = static_cast<int>(std::clamp(DoubleForKey(world, "_skyfilter", 1), 0.0, 8.0));
    if (HasKey(world, "_bouncefilter"))
        options.bounceFilterRadius = static_cast<int>(std::clamp(DoubleForKey(world, "_bouncefilter", 2), 0.0, 8.0));
    // Texels inside a light_environment_volume take that environment's sun and
    // ambient; the rest the gameplay environment's (TF2-32).
    std::vector<EnvironmentVolume> volumes;
    for (const entity_t &e : entities)
        if (e.classname_is("light_environment_volume"))
            volumes.push_back(ParseVolume(e));
    if (!volumes.empty()) {
        const int gameplay = GameplayEnvironment();
        options.environmentAt = [volumes, gameplay](const V3 &p) {
            for (const EnvironmentVolume &volume : volumes)
                if (volume.contains(p))
                    return volume.environment;
            return gameplay;
        };
        options.environmentAmbients.insert(environmentAmbients.begin(), environmentAmbients.end());
    }
    options.skyOccluders = &occluders;
    // "_albedoscale" multiplies the world's reflectance, taken from its images.
    if (HasKey(world, "_albedoscale")) {
        const double scale = std::max(0.0, DoubleForKey(world, "_albedoscale", 1));
        for (Respawn::Bake::Chart &chart : Titanfall::Bsp::lightmapCharts) {
            chart.albedo.x = std::min(0.95, chart.albedo.x * scale);
            chart.albedo.y = std::min(0.95, chart.albedo.y * scale);
            chart.albedo.z = std::min(0.95, chart.albedo.z * scale);
        }
    }
    // The light props bounce back. Retail's reflect none, they only absorb: fitted on Angel City,
    // Fracture and Airbase (Titanfall 1), Township, Stacks, Colony and Kodai (Titanfall 2).
    const double propAlbedo = std::clamp(DoubleForKey(world, "_propalbedo", 0), 0.0, 0.95);
    const auto reflectors = PropReflectors(std::max(16.0, double(Shared::luxelSize)), propAlbedo);
    std::vector<PropTriangle>().swap(g_propTriangles);
    if (!reflectors.empty()) {  // also at 0: a ray that ends on a prop must not find the light of the ground beside it
        options.reflectors = &reflectors;
        Sys_Printf("%9zu points on static props bounce light\n", reflectors.size());
    }
    Respawn::Bake::Result result;
    try {
        REMAP_STAGE("  lightmap bake");
        result = Respawn::Bake::bake(Titanfall::Bsp::lightmapCharts, pages, Titanfall2::Bsp::bakeLights,
                                     Titanfall2::Bsp::ambient, lightmapOccluders, options);
    } catch (const std::exception &error) {
        Error("Lightmap bake failed: %s", error.what());
    }
    Titanfall2::Bsp::lightmapDataSky = std::move(result.sky);
    Titanfall2::Bsp::lightmapDataRtl = std::move(result.rtl);
    Titanfall2::Bsp::lightmapRtlPages = std::move(result.rtlPages);
    Titanfall2::Bsp::lightingBaked = true;

    // Character light probes over the lit geometry, found through a KD tree.
    V3 lo{1e30, 1e30, 1e30}, hi{-1e30, -1e30, -1e30};
    for (const Respawn::Bake::Chart &chart : Titanfall::Bsp::lightmapCharts)
        for (const V3 &p : chart.constant >= 0 ? std::vector<V3>() : chart.positions) {  // skip self-lit sky shells
            lo = Respawn::Bake::vmin(lo, p);
            hi = Respawn::Bake::vmax(hi, p);
        }
    std::vector<V3> probePoints;
    try {
        { REMAP_STAGE("  probe grid positions"); probePoints = Respawn::Bake::probePositions(occluders, lo, hi); }
        // Dense probes where characters stand, as retail places them; the grid covers open air.
        std::vector<V3> walkable;
        { REMAP_STAGE("  walkable probe positions"); walkable = Respawn::Bake::walkableProbePositions(Titanfall::Bsp::lightmapCharts, occluders); }
        probePoints.insert(probePoints.end(), walkable.begin(), walkable.end());
        // Inside a prop's collision model a probe would see no light at all.
        probePoints.erase(std::remove_if(probePoints.begin(), probePoints.end(),
                                         [&](const V3 &p) { return lightmapOccluders.inside(p); }), probePoints.end());
        Sys_Printf("%9zu walkable-surface light probes\n", walkable.size());
        REMAP_STAGE("  probe bake");
        Titanfall2::Bsp::lightprobes = Respawn::Bake::bakeProbes(probePoints, Titanfall2::Bsp::gameplayLights,
                                                                  Titanfall2::Bsp::ambient, occluders, options,
                                                                  &result.bounce, &lightmapOccluders);
    } catch (const std::exception &error) {
        Error("Light probe bake failed: %s", error.what());
    }
    // Other environments: probes around client scene anchors (the menu stage)
    // inside their light_environment_volume, lit by that environment's sun and
    // ambient plus nearby realtime lights.
    std::size_t stageProbes = 0;
    for (const entity_t &volumeEntity : entities) {
        if (!volumeEntity.classname_is("light_environment_volume"))
            continue;
        const EnvironmentVolume volume = ParseVolume(volumeEntity);
        std::vector<V3> stage;
        for (const entity_t &anchor : entities) {
            if (!anchor.classname_is("info_target_clientside") || !striEqualPrefix(anchor.valueForKey("script_name"), "menu_"))
                continue;
            const V3 a = OriginForEntity(anchor);
            if (!volume.contains(a))
                continue;
            for (double z = 0; z <= 192; z += 64)
                for (double y = -128; y <= 128; y += 64)
                    for (double x = -128; x <= 128; x += 64)
                        stage.push_back({a.x + x, a.y + y, a.z + z});
        }
        if (stage.empty())
            continue;
        std::vector<Light> stageLights = Titanfall2::Bsp::bakeLights;
        for (std::size_t i = 0; i < stageLights.size(); i++)
            if (stageLights[i].type == LightType::Sun)
                stageLights[i].realtime = bakeLightEnvironments[i] == volume.environment;
        const auto found = environmentAmbients.find(volume.environment);
        const V3 stageAmbient = found != environmentAmbients.end() ? found->second : V3{};
        try {
            const auto baked = Respawn::Bake::bakeProbes(stage, stageLights, stageAmbient, occluders, options, nullptr, &lightmapOccluders);
            Titanfall2::Bsp::lightprobes.insert(Titanfall2::Bsp::lightprobes.end(), baked.begin(), baked.end());
            probePoints.insert(probePoints.end(), stage.begin(), stage.end());
            stageProbes += stage.size();
        } catch (const std::exception &error) {
            Error("Light environment %d probe bake failed: %s", volume.environment, error.what());
        }
    }

    // Retail places one probe per static prop first, at its lighting origin, then
    // the environment's own probes. The parent record's range covers only the
    // latter, but the KD tree indexes every probe by absolute index. 0x66 maps
    // each prop to its probe.
    std::vector<V3> propPoints;  // see EmitPropLighting
    for (const Vector3 &p : Titanfall2::Bsp::propLightingPoints)
        propPoints.push_back(OutsideWorld({p.x(), p.y(), p.z()}, occluders));
    std::vector<std::vector<int>> ownHulls(propPoints.size());
    for (std::size_t i = 0; i < propPoints.size(); ++i)
        for (std::size_t h = 0; h < Titanfall2::Bsp::propHulls.at(i)[1]; ++h)
            ownHulls[i].push_back(static_cast<int>(firstPropHull + Titanfall2::Bsp::propHulls[i][0] + h));
    for (std::size_t i = 0; i < propPoints.size(); ++i)
        if (Titanfall2::Bsp::propModels.at(i) >= 0) ownHulls[i].push_back(~Titanfall2::Bsp::propModels[i]);
    try {
        REMAP_STAGE("  prop probe bake");
        auto propProbes = Respawn::Bake::bakeProbes(propPoints, Titanfall2::Bsp::gameplayLights, Titanfall2::Bsp::ambient,
                                                    occluders, options, &result.bounce, &lightmapOccluders, &ownHulls);
        Titanfall2::Bsp::lightprobes.insert(Titanfall2::Bsp::lightprobes.begin(), propProbes.begin(), propProbes.end());
    } catch (const std::exception &error) {
        Error("Static prop light probe bake failed: %s", error.what());
    }
    Titanfall2::Bsp::staticPropLightprobeIndices.clear();
    for (uint32_t i = 0; i < propPoints.size(); ++i)
        Titanfall2::Bsp::staticPropLightprobeIndices.push_back(i);
    const uint32_t propProbeCount = static_cast<uint32_t>(propPoints.size());
    probePoints.insert(probePoints.begin(), propPoints.begin(), propPoints.end());

    Respawn::Bake::ProbeTree tree;
    { REMAP_STAGE("  probe tree"); tree = Respawn::Bake::buildProbeTree(probePoints, g_game->bspVersion == 29 ? 1024 : 0); }
    Titanfall2::Bsp::lightprobeTree = std::move(tree.nodes);
    Titanfall2::Bsp::lightprobeReferences = std::move(tree.references);
    EmitLightprobeBsp();
    Titanfall2::Bsp::lightprobeParentInfos.push_back({0, propProbeCount,
                                                      static_cast<uint32_t>(Titanfall2::Bsp::lightprobes.size()) - propProbeCount,
                                                      0, static_cast<uint32_t>(Titanfall2::Bsp::lightprobeReferences.size()),
                                                      0, static_cast<uint32_t>(Titanfall2::Bsp::lightprobeTree.size())});

    { REMAP_STAGE("  shadow environments"); EmitShadowEnvironments(&occluders, world.intForKey("_remap_all_shadow_casters") != 0); }
    {
        REMAP_STAGE("  cubemaps");
        if (g_game->bspVersion == 29)
            EmitCubemapsTF1(&occluders, &result.bounce);
        else
            EmitCubemaps(&occluders, &result.bounce);
    }

    const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
    Sys_Printf("%9zu world lights (%d hardware)\n", Titanfall2::Bsp::worldLights.size(), hardware);
    Sys_Printf("%9zu occluding brushes\n", occluders.size());
    Sys_Printf("%9zu lightmap pages, %zu charts\n", pages.size(), Titanfall::Bsp::lightmapCharts.size());
    Sys_Printf("%9zu lit texels, %zu with realtime lights, %zu RTL pages\n", result.chartedTexels,
               result.realtimeTexels, Titanfall2::Bsp::lightmapRtlPages.size());
    Sys_Printf("%9zu light probes (%zu for other environments), %zu tree nodes\n", Titanfall2::Bsp::lightprobes.size(),
               stageProbes, Titanfall2::Bsp::lightprobeTree.size());
    Sys_Printf("%9zu shadow environments, %zu shadow meshes (%zu triangles)\n", Titanfall2::Bsp::shadowEnvironments.size(),
               Titanfall2::Bsp::shadowMeshes.size(), Titanfall2::Bsp::shadowMeshIndices.size() / 3);
    Sys_Printf("%9.1f seconds baking\n", seconds);
}
