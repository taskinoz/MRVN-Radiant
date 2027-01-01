/* Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
 * Original Titanfall 2 lightmap baker. Plane encodings and light records were
 * measured from retail Coliseum/Glitch samples; see docs/respawn/RESPAWN_LIGHTING.md.
 *
 * Per page the engine reads:
 *   SKY  A  RGBM: srgb(rgb) * (a/255 * 3.984375 + 0.015625); no sky term
 *   SKY  B  bent sky direction scaled by skyLength(sky visibility): rgb/127 - 1, alpha 255
 *           (TF1: alpha is baked sun occlusion, 0 sunlit, 255 blocked or facing away).
 *           The shader applies the ambient world light through this vector.
 *   RTL  A  four 6-bit slots into an RTL page (63 = unused), page in the top byte;
 *           texels without realtime lights hold 0xffffffff
 *   RTL  B  per-slot visibility, channel N for slot N: sRGB(shadow x spot cone)
 *   RTL  C  half-resolution plane, embedded payloads only (written as zero)
 * RTL pages are 63 int16 hardware-light indices. Hardware indices count world
 * lights excluding ambient (type 5) records.
 *
 * Character light probes (0x65) are 48 bytes: sixteen int16 values in 1/8192
 * units (directional ambient x,y,z,w for each of R,G,B; sky vector xyz; sun
 * visibility), four 0-255 local-light weights, four int16 hardware-light
 * indices (-1 unused; the loader adds its dynamic-light offset) and a zero word.
 * Probes are found through a KD tree (0x67) over references (0x68). Layout from
 * apex-to-titanfall-2's engine analysis, value ranges checked against retail.
 */
#pragma once
#include <cstdio>
#include <chrono>

#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <exception>
#include <functional>
#include <initializer_list>
#include <memory>
#include <stdexcept>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace Respawn::Bake {

struct V3 {
    double x = 0, y = 0, z = 0;
};
inline V3 operator+(V3 a, V3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline V3 operator-(V3 a, V3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline V3 operator*(V3 a, double s) { return {a.x * s, a.y * s, a.z * s}; }
inline V3 operator-(V3 a) { return {-a.x, -a.y, -a.z}; }
inline double dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline V3 cross(V3 a, V3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline double length(V3 a) { return std::sqrt(dot(a, a)); }
inline V3 normalize(V3 a) {
    const double l = length(a);
    return l > 0 ? a * (1.0 / l) : V3{0, 0, 1};
}
inline double luminance(V3 c) { return 0.2126 * c.x + 0.7152 * c.y + 0.0722 * c.z; }
inline V3 vmin(V3 a, V3 b) { return {std::min(a.x, b.x), std::min(a.y, b.y), std::min(a.z, b.z)}; }
inline V3 vmax(V3 a, V3 b) { return {std::max(a.x, b.x), std::max(a.y, b.y), std::max(a.z, b.z)}; }

/* ---------------------------------------------------------------------------
   Encodings
--------------------------------------------------------------------------- */
inline double rgbmMultiplier(std::uint8_t alpha) { return alpha / 255.0 * 3.984375 + 0.015625; }

inline double srgbFromLinear(double v) { return v <= 0.0031308 ? 12.92 * v : 1.055 * std::pow(v, 1 / 2.4) - 0.055; }
inline double linearFromSrgb(double v) { return v <= 0.04045 ? v / 12.92 : std::pow((v + 0.055) / 1.055, 2.4); }

/*
    SKY A: sRGB-encoded RGB times a linear multiplier in alpha. The game samples the plane as
    sRGB. Near coloured static lights the bytes of retail TF1 and TF2 follow the sRGB encoding of
    the light's colour (RMS error 0.004-0.033 on five TF1 maps, 0.16-0.21 for linear), and in
    R5Reloaded linear bytes showed a baked light's colour squared.
*/
inline std::array<std::uint8_t, 4> encodeRGBM(V3 colour) {
    const double r = std::max(0.0, colour.x), g = std::max(0.0, colour.y), b = std::max(0.0, colour.z);
    const double peak = std::max({r, g, b});
    if (!(peak > 0)) return {0, 0, 0, 0};
    // Smallest multiplier that holds the peak keeps the most RGB precision.
    const double wanted = std::ceil((peak - 0.015625) / 3.984375 * 255.0);
    const auto alpha = static_cast<std::uint8_t>(std::clamp(wanted, 0.0, 255.0));
    const double scale = 1.0 / rgbmMultiplier(alpha);
    auto channel = [&](double v) {
        return static_cast<std::uint8_t>(std::round(255.0 * srgbFromLinear(std::clamp(v * scale, 0.0, 1.0))));
    };
    return {channel(r), channel(g), channel(b), alpha};
}

inline V3 decodeRGBM(const std::array<std::uint8_t, 4>& p) {
    const double m = rgbmMultiplier(p[3]);
    return {linearFromSrgb(p[0] / 255.0) * m, linearFromSrgb(p[1] / 255.0) * m, linearFromSrgb(p[2] / 255.0) * m};
}

/*
    RTL B byte of a slot: the sRGB encoding of shadow fraction x spot cone. Retail's
    values cluster at 71, 99, 137, 187 and 224 for 1/16, 1/8, 1/4, 1/2 and 3/4, in all
    four channels, and unshadowed spot texels follow the encoded cone (Township, Stacks
    and Forwardbase Kodai: lighting-survey/vishist.py).
*/
inline std::uint8_t encodeVisibility(double fraction) {
    const double v = std::clamp(fraction, 0.0, 1.0);
    const double e = v <= 0.0031308 ? 12.92 * v : 1.055 * std::pow(v, 1.0 / 2.4) - 0.055;
    return static_cast<std::uint8_t>(std::lround(e * 255.0));
}

inline std::array<std::uint8_t, 4> encodeDirection(V3 d) {
    auto channel = [](double v) {
        return static_cast<std::uint8_t>(std::clamp(std::round((std::clamp(v, -1.0, 1.0) + 1.0) * 127.0), 0.0, 255.0));
    };
    return {channel(d.x), channel(d.y), channel(d.z), 255};
}

inline V3 decodeDirection(const std::array<std::uint8_t, 4>& p) {
    return {p[0] / 255.0 * 2.007874 - 1, p[1] / 255.0 * 2.007874 - 1, p[2] / 255.0 * 2.007874 - 1};
}

constexpr std::uint32_t RtlUnusedTexel = 0xffffffffu;
constexpr std::uint8_t RtlUnusedSlot = 63;
constexpr std::size_t RtlPageSize = 63;

inline std::uint32_t packRtlWord(const std::array<std::uint8_t, 4>& slots, std::uint8_t page) {
    std::uint32_t word = std::uint32_t(page) << 24;
    for (int i = 0; i < 4; ++i) {
        if (slots[i] > 63) throw std::invalid_argument("RTL slot exceeds 6 bits");
        word |= std::uint32_t(slots[i]) << (6 * i);
    }
    return word;
}

/* ---------------------------------------------------------------------------
   Lights
--------------------------------------------------------------------------- */
// Retail falloff is a quadratic through (0,1), (fifty,0.5) and (zero,0).
struct Attenuation { double constant = 1, linear = 0, quadratic = 0; };

inline Attenuation fitAttenuation(double zero, double fifty) {
    if (!(zero > 0) || !(fifty > 0) || !(fifty < zero) || !std::isfinite(zero))
        throw std::invalid_argument("Light falloff needs 0 < fifty-percent < zero-percent distance");
    const double det = zero * fifty * (fifty - zero);
    return {1.0, (0.5 * zero * zero - fifty * fifty) / det, (fifty - 0.5 * zero) / det};
}

enum class LightType : int { Point = 1, Spot = 2, Sun = 3, Ambient = 5 };

struct Light {
    LightType type = LightType::Point;
    V3 origin;
    V3 direction{0, 0, -1};  // direction light travels (spot and sun)
    V3 intensity;            // linear RGB
    double zeroDistance = 0;
    Attenuation attenuation;
    bool sourceAttenuation = false; // baked Source lights: inverse polynomial, normalized at 100 units
    Attenuation sourceCoefficients;
    bool pbrFalloff = false; // "_pbr_falloff" "1": windowed inverse square, intensity x100000
    double cosInner = 1, cosOuter = 0;  // spot cone
    double exponent = 1;  // of the spot cone's fade
    bool realtime = true;   // rendered at runtime; otherwise baked into SKY A
    bool shadowMask = true; // realtime lights only: gets RTL slots with baked shadow masks
    int hardwareIndex = -1; // index among non-ambient world lights
    int environment = -1;   // suns: their light environment; -1 lights every texel
};

inline double falloff(const Light& light, double distance) {
    if (light.type == LightType::Sun) return 1.0;
    if (distance >= light.zeroDistance) return 0.0;
    if (light.sourceAttenuation) {
        const auto& a = light.sourceCoefficients;
        const double reference = a.constant + a.linear * 100.0 + a.quadratic * 10000.0;
        const double denominator = a.constant + a.linear * distance + a.quadratic * distance * distance;
        return reference / std::max(reference, denominator);
    }
    if (light.pbrFalloff) {
        // Titanfall 2's world pixel shader (shdFlags bit 0), with d and the radius in units:
        // max(0, 1 - (d2 / R2)^2)^2 / (d2 + 1). The world-light record stores the entity's
        // intensity times 100000; `intensity` here is the entity's own.
        const double d2 = distance * distance, w = d2 / (light.zeroDistance * light.zeroDistance);
        const double window = std::max(0.0, 1 - w * w);
        return 100000.0 * window * window / (d2 + 1);
    }
    const auto& a = light.attenuation;
    return std::clamp(a.constant + a.linear * distance + a.quadratic * distance * distance, 0.0, 1.0);
}

inline double spotFactor(const Light& light, V3 toSurface) {
    if (light.type != LightType::Spot) return 1.0;
    const double c = dot(light.direction, toSurface);
    if (c <= light.cosOuter) return 0.0;
    if (c >= light.cosInner || light.cosInner <= light.cosOuter) return 1.0;
    // The shaders use t + sel * (t * t - t) with t clamped to 0-1: squared at exponent 2. VRAD takes
    // the power, and treats 0 as 1.
    const double t = (c - light.cosOuter) / (light.cosInner - light.cosOuter);
    return light.exponent == 0 || light.exponent == 1 ? t : std::pow(t, light.exponent);
}

/* ---------------------------------------------------------------------------
   Occluders: convex brushes in a bounding-volume hierarchy
--------------------------------------------------------------------------- */
struct Brush {
    std::vector<std::array<double, 4>> planes;  // outward normal xyz, distance: inside when n.p <= d
    V3 mins, maxs;
    V3 facing;  // a single triangle of a mesh: the side it is seen from; zero for solids
    bool standIn = false;  // a drawn model blocks light in its place (see Occluders::addModels)
};

// A thin closed prism around a triangle, 0.05 units through; no planes when the triangle has no area.
inline Brush trianglePrism(const std::array<V3, 3>& p) {
    Brush prism;
    const V3 across = cross(p[1] - p[0], p[2] - p[0]);
    if (length(across) < 1e-8) return prism;
    const V3 n = normalize(across);
    constexpr double thickness = 0.025;
    prism.mins = vmin(p[0], vmin(p[1], p[2])) - V3{thickness, thickness, thickness};
    prism.maxs = vmax(p[0], vmax(p[1], p[2])) + V3{thickness, thickness, thickness};
    const double d = dot(n, p[0]);
    prism.planes = {{n.x, n.y, n.z, d + thickness}, {-n.x, -n.y, -n.z, -d + thickness}};
    for (int k = 0; k < 3; ++k) {
        const V3 edge = normalize(cross(p[(k + 1) % 3] - p[k], n));
        prism.planes.push_back({edge.x, edge.y, edge.z, dot(edge, p[k])});
    }
    return prism;
}

#include "model_occluders.h"

class Occluders {
    struct Node { V3 mins, maxs; int left = -1, right = -1, first = 0, count = 0; };
    std::vector<Brush> m_brushes;
    std::vector<int> m_order;
    std::vector<Node> m_nodes;
    std::vector<MeshInstance> m_models;
    std::vector<int> m_modelOrder;
    std::vector<Node> m_modelNodes;
    std::shared_ptr<const Occluders> m_sky;

    // The fraction of a -> a + d at which it leaves a box it passes through, at most 1.
    static double boxExit(V3 a, V3 d, V3 mins, V3 maxs) {
        double out = 1;
        const double o[3] = {a.x, a.y, a.z}, along[3] = {d.x, d.y, d.z};
        const double lo[3] = {mins.x, mins.y, mins.z}, hi[3] = {maxs.x, maxs.y, maxs.z};
        for (int i = 0; i < 3; ++i)
            if (std::abs(along[i]) > 1e-12) out = std::min(out, ((along[i] > 0 ? hi[i] : lo[i]) - o[i]) / along[i]);
        return std::clamp(out + 1e-6, 0.0, 1.0);
    }

    /*
        Builds the tree over order[first, first + count) and returns its root. Splits where the
        surface area heuristic expects a ray to test the fewest boxes, over 16 bins per axis; at
        the median when the centres coincide or the tree gets deep, which bounds the traversal
        stacks. `item(i)` has the bounds of element i.
    */
    template<typename Item>
    static int buildTree(std::vector<Node>& nodes, std::vector<int>& order, const Item& item,
                         int first, int count, int leaf, int depth = 0) {
        constexpr V3 none{1e300, 1e300, 1e300};
        Node node{none, none * -1.0};
        V3 low = node.mins, high = node.maxs;  // of the centres, doubled
        for (int i = first; i < first + count; ++i) {
            const auto& box = item(order[i]);
            node.mins = vmin(node.mins, box.mins);
            node.maxs = vmax(node.maxs, box.maxs);
            low = vmin(low, box.mins + box.maxs);
            high = vmax(high, box.mins + box.maxs);
        }
        const int index = static_cast<int>(nodes.size());
        node.first = first;
        node.count = count;
        nodes.push_back(node);
        if (count <= leaf) return index;

        const auto along = [](V3 v, int axis) { return axis == 0 ? v.x : (axis == 1 ? v.y : v.z); };
        const auto centre = [&](int i, int axis) { return along(item(i).mins + item(i).maxs, axis); };
        constexpr int bins = 16;
        const auto bin = [&](int i, int axis) {
            const double from = along(low, axis), size = along(high, axis) - from;
            return std::clamp(static_cast<int>((centre(i, axis) - from) / size * bins), 0, bins - 1);
        };
        struct Bin { V3 mins, maxs; int count = 0; };
        const auto grow = [](Bin& to, const Bin& by) {
            to.mins = vmin(to.mins, by.mins);
            to.maxs = vmax(to.maxs, by.maxs);
            to.count += by.count;
        };
        const auto cost = [](const Bin& b) {
            const V3 d = b.maxs - b.mins;
            return b.count ? (d.x * d.y + d.y * d.z + d.z * d.x) * b.count : 0.0;
        };
        double best = 1e300;
        int bestAxis = -1, bestBin = 0;
        for (int axis = 0; axis < 3 && depth < 64; ++axis) {
            if (!(along(high, axis) - along(low, axis) > 1e-6)) continue;
            std::array<Bin, bins> binned, after;
            binned.fill({none, none * -1.0});
            for (int i = first; i < first + count; ++i)
                grow(binned[bin(order[i], axis)], {item(order[i]).mins, item(order[i]).maxs, 1});
            after[bins - 1] = binned[bins - 1];
            for (int b = bins - 1; b-- > 0;) { after[b] = binned[b]; grow(after[b], after[b + 1]); }
            Bin before{none, none * -1.0};
            for (int b = 0; b + 1 < bins; ++b) {
                grow(before, binned[b]);
                if (!before.count || !after[b + 1].count) continue;
                const double total = cost(before) + cost(after[b + 1]);
                if (total < best) { best = total; bestAxis = axis; bestBin = b; }
            }
        }
        const auto begin = order.begin() + first;
        int half = count / 2;
        if (bestAxis >= 0) {
            half = static_cast<int>(std::partition(begin, begin + count,
                [&](int i) { return bin(i, bestAxis) <= bestBin; }) - begin);
        } else {
            const V3 size = node.maxs - node.mins;
            const int axis = size.x >= size.y && size.x >= size.z ? 0 : (size.y >= size.z ? 1 : 2);
            std::nth_element(begin, begin + half, begin + count,
                             [&](int a, int b) { return centre(a, axis) < centre(b, axis); });
        }
        const int left = buildTree(nodes, order, item, first, half, leaf, depth + 1);
        const int right = buildTree(nodes, order, item, first + half, count - half, leaf, depth + 1);
        nodes[index].left = left;
        nodes[index].right = right;
        return index;
    }

public:
    // `past`, when given, receives a fraction of a -> b at or beyond the blocker.
    bool modelBlocks(V3 a, V3 b, const std::vector<int>* ignore = nullptr, double* past = nullptr) const {
        if (m_modelNodes.empty()) return false;
        int stack[128];
        int top = 0;
        stack[top++] = 0;
        while (top) {
            const Node& node = m_modelNodes[stack[--top]];
            if (!segmentHitsBox(a, b - a, node.mins, node.maxs)) continue;
            if (node.left >= 0) {
                if (top + 2 > 128) throw std::runtime_error("Model hierarchy is too deep");
                stack[top++] = node.left;
                stack[top++] = node.right;
                continue;
            }
            for (int i = node.first; i < node.first + node.count; ++i) {
                const int m = m_modelOrder[i];
                if (ignore && std::find(ignore->begin(), ignore->end(), ~m) != ignore->end()) continue;
                if (segmentHitsBox(a, b - a, m_models[m].mins, m_models[m].maxs) && m_models[m].blocked(a, b)) {
                    if (past) *past = boxExit(a, b - a, m_models[m].mins, m_models[m].maxs);
                    return true;
                }
            }
        }
        return false;
    }

private:
    static bool segmentHitsBox(V3 a, V3 d, V3 mins, V3 maxs) {
        double t0 = 0, t1 = 1;
        const double o[3] = {a.x, a.y, a.z}, dir[3] = {d.x, d.y, d.z};
        const double lo[3] = {mins.x, mins.y, mins.z}, hi[3] = {maxs.x, maxs.y, maxs.z};
        for (int i = 0; i < 3; ++i) {
            if (std::abs(dir[i]) < 1e-12) {
                if (o[i] < lo[i] || o[i] > hi[i]) return false;
                continue;
            }
            double ta = (lo[i] - o[i]) / dir[i], tb = (hi[i] - o[i]) / dir[i];
            if (ta > tb) std::swap(ta, tb);
            t0 = std::max(t0, ta);
            t1 = std::min(t1, tb);
            if (t0 > t1) return false;
        }
        return true;
    }

    static bool segmentHitsBrush(V3 a, V3 b, const Brush& brush) {
        double enter = 0, exit = 1;
        for (const auto& p : brush.planes) {
            const V3 n{p[0], p[1], p[2]};
            const double da = dot(n, a) - p[3], db = dot(n, b) - p[3];
            // Points on a face count as outside, so rays along a face are open.
            constexpr double eps = 1e-6;
            if (da > -eps && db > -eps) return false;
            if (da <= -eps && db <= -eps) continue;
            const double t = da / (da - db);
            if (da > -eps) enter = std::max(enter, t);
            else exit = std::min(exit, t);
            if (enter >= exit) return false;
        }
        // Require a measurable overlap so rays grazing a face are not blocked.
        return (exit - enter) * length(b - a) > 1e-3;
    }

public:
    explicit Occluders(std::vector<Brush> brushes = {}) : m_brushes(std::move(brushes)) {
        m_order.resize(m_brushes.size());
        for (std::size_t i = 0; i < m_order.size(); ++i) m_order[i] = static_cast<int>(i);
        if (!m_brushes.empty())
            buildTree(m_nodes, m_order, [&](int i) -> const Brush& { return m_brushes[i]; }, 0, static_cast<int>(m_brushes.size()), 4);
    }

    // Drawn models that block light in blocked() and end bounce rays. Brushes marked `standIn` then only answer
    // inside() and firstHit(): they are the collision models of the same props.
    void addModels(std::vector<MeshInstance> models) {
        m_models = std::move(models);
        m_modelOrder.resize(m_models.size());
        for (std::size_t i = 0; i < m_modelOrder.size(); ++i) m_modelOrder[i] = static_cast<int>(i);
        m_modelNodes.clear();
        if (!m_models.empty())
            buildTree(m_modelNodes, m_modelOrder, [&](int i) -> const MeshInstance& { return m_models[i]; }, 0, static_cast<int>(m_models.size()), 2);
    }

    // Surfaces where the world ends for sun and sky rays (reachesSky()): brushes and thin prisms.
    void setSky(std::shared_ptr<const Occluders> sky) { m_sky = std::move(sky); }
    const std::shared_ptr<const Occluders>& sky() const { return m_sky; }

    std::size_t size() const { return m_brushes.size(); }
    bool empty() const { return m_brushes.empty(); }
    const Brush& brush(int index) const { return m_brushes[index]; }
    bool hasTriangles() const {
        return std::any_of(m_brushes.begin(), m_brushes.end(), [](const Brush& b) { return dot(b.facing, b.facing) > 0; });
    }
    V3 mins() const { return m_nodes.empty() ? V3{} : m_nodes[0].mins; }
    V3 maxs() const { return m_nodes.empty() ? V3{} : m_nodes[0].maxs; }

    // True when the point lies strictly inside any brush.
    bool inside(V3 point) const {
        if (m_nodes.empty()) return false;
        int stack[128];
        int top = 0;
        stack[top++] = 0;
        while (top) {
            const Node& node = m_nodes[stack[--top]];
            if (point.x < node.mins.x || point.y < node.mins.y || point.z < node.mins.z ||
                point.x > node.maxs.x || point.y > node.maxs.y || point.z > node.maxs.z)
                continue;
            if (node.left < 0) {
                for (int i = node.first; i < node.first + node.count; ++i) {
                    bool within = true;
                    for (const auto& p : m_brushes[m_order[i]].planes)
                        if (p[0] * point.x + p[1] * point.y + p[2] * point.z - p[3] > -1e-3) { within = false; break; }
                    if (within) return true;
                }
            } else if (top + 2 <= 128) {
                stack[top++] = node.left;
                stack[top++] = node.right;
            } else {
                throw std::runtime_error("Occluder hierarchy is too deep");
            }
        }
        return false;
    }

    // First brush hit along a -> b: fraction along the segment and the normal of
    // the face entered. Returns false when nothing is hit. `brushHit` and
    // `planeHit` receive the indices of the brush and plane entered.
    bool firstHit(V3 a, V3 b, double& fraction, V3& normal, int* brushHit = nullptr, int* planeHit = nullptr) const {
        if (m_nodes.empty()) return false;
        const V3 d = b - a;
        double best = 2;
        int stack[128];
        int top = 0;
        stack[top++] = 0;
        while (top) {
            const Node& node = m_nodes[stack[--top]];
            if (!segmentHitsBox(a, d, node.mins, node.maxs)) continue;
            if (node.left < 0) {
                for (int i = node.first; i < node.first + node.count; ++i) {
                    double enter = 0, exit = 1;
                    V3 entered{};
                    int enteredPlane = -1, plane = -1;
                    bool hit = true;
                    for (const auto& pl : m_brushes[m_order[i]].planes) {
                        ++plane;
                        const V3 n{pl[0], pl[1], pl[2]};
                        const double da = dot(n, a) - pl[3], db = dot(n, b) - pl[3];
                        constexpr double eps = 1e-6;
                        if (da > -eps && db > -eps) { hit = false; break; }
                        if (da <= -eps && db <= -eps) continue;
                        const double t = da / (da - db);
                        if (da > -eps) {
                            if (t > enter) { enter = t; entered = n; enteredPlane = plane; }
                        } else {
                            exit = std::min(exit, t);
                        }
                        if (enter >= exit) { hit = false; break; }
                    }
                    if (hit && enter > 0 && enter < best) {
                        best = enter;
                        normal = entered;
                        if (brushHit) *brushHit = m_order[i];
                        if (planeHit) *planeHit = enteredPlane;
                    }
                }
            } else if (top + 2 <= 128) {
                stack[top++] = node.left;
                stack[top++] = node.right;
            } else {
                throw std::runtime_error("Occluder hierarchy is too deep");
            }
        }
        if (best > 1) return false;
        fraction = best;
        return true;
    }

    // A segment's slab test with its reciprocal direction worked out once. It only prunes
    // candidates using their bounds. A conservative fraction pad absorbs round-off;
    // the unchanged plane test still decides whether a candidate blocks the ray.
    struct Ray {
        V3 a, d, inv;
        bool flat[3];
        explicit Ray(V3 from, V3 to) : a(from), d(to - from) {
            const double dir[3] = {d.x, d.y, d.z};
            double r[3];
            for (int i = 0; i < 3; ++i) {
                flat[i] = std::abs(dir[i]) < 1e-12;
                r[i] = flat[i] ? 0.0 : 1.0 / dir[i];
            }
            inv = {r[0], r[1], r[2]};
        }
        // Entry fraction along the segment, or a negative value when the box is missed.
        double enter(V3 mins, V3 maxs) const {
            constexpr double pad = 1e-9;
            double t0 = 0, t1 = 1;
            const double o[3] = {a.x, a.y, a.z}, r[3] = {inv.x, inv.y, inv.z};
            const double lo[3] = {mins.x, mins.y, mins.z}, hi[3] = {maxs.x, maxs.y, maxs.z};
            for (int i = 0; i < 3; ++i) {
                if (flat[i]) {
                    if (o[i] < lo[i] || o[i] > hi[i]) return -1;
                    continue;
                }
                double ta = (lo[i] - o[i]) * r[i], tb = (hi[i] - o[i]) * r[i];
                if (ta > tb) std::swap(ta, tb);
                t0 = std::max(t0, ta - pad);
                t1 = std::min(t1, tb + pad);
                if (t0 > t1) return -1;
            }
            return t0;
        }
    };

    // Brushes that hold the point or have it on a face (within `slack` units).
    std::vector<int> holding(V3 point, double slack = 0.1) const {
        std::vector<int> found;
        for (std::size_t i = 0; i < m_brushes.size(); ++i) {
            const Brush& brush = m_brushes[i];
            if (point.x < brush.mins.x - slack || point.y < brush.mins.y - slack || point.z < brush.mins.z - slack ||
                point.x > brush.maxs.x + slack || point.y > brush.maxs.y + slack || point.z > brush.maxs.z + slack)
                continue;
            bool within = true;
            for (const auto& p : brush.planes)
                if (p[0] * point.x + p[1] * point.y + p[2] * point.z - p[3] > slack) { within = false; break; }
            if (within) found.push_back(static_cast<int>(i));
        }
        return found;
    }

    // Any brush blocking a -> b. Nearer children are searched first, which finds a blocker
    // sooner; the answer is the same in any order. Brushes listed in `ignore` do not block, nor
    // does model m when it lists ~m. `recent` remembers the last blocking brush (-1: none) and tries it
    // first: rays of neighbouring texels to one light mostly end at the same brush.
    bool blocked(V3 a, V3 b, const std::vector<int>* ignore = nullptr, int* recent = nullptr) const {
        return brushBlocks(a, b, ignore, nullptr, recent) || modelBlocks(a, b, ignore);
    }

    // Whether a sun or sky ray gets from `a` to `b`, a point past the world. It ends at the first sky surface, as
    // Source's vrad has it: a room behind another room's sky does not shadow that room.
    bool reachesSky(V3 a, V3 b, const std::vector<int>* ignore = nullptr, int* recent = nullptr) const {
        double fraction = 1;
        if (!brushBlocks(a, b, ignore, &fraction, recent) && !modelBlocks(a, b, ignore, &fraction)) return true;
        // Nearly always the blocker found stands inside the sky, which the short way to it shows at once.
        if (!m_sky || !m_sky->blocked(a, a + (b - a) * fraction)) return false;
        V3 normal;
        return m_sky->firstHit(a, b, fraction, normal) && !blocked(a, a + (b - a) * fraction, ignore);
    }

private:
    bool brushBlocks(V3 a, V3 b, const std::vector<int>* ignore, double* past = nullptr, int* recent = nullptr) const {
        if (m_nodes.empty()) return false;
        const Ray ray(a, b);
        if (ray.enter(m_nodes[0].mins, m_nodes[0].maxs) < 0) return false;
        const auto stops = [&](int index) {
            const Brush& brush = m_brushes[index];
            if (brush.standIn || ray.enter(brush.mins, brush.maxs) < 0 || !segmentHitsBrush(a, b, brush) ||
                (ignore && std::find(ignore->begin(), ignore->end(), index) != ignore->end()))
                return false;
            if (past) *past = boxExit(a, b - a, brush.mins, brush.maxs);
            if (recent) *recent = index;
            return true;
        };
        if (recent && *recent >= 0 && stops(*recent)) return true;
        int stack[128];
        int top = 0;
        stack[top++] = 0;
        while (top) {
            const Node& node = m_nodes[stack[--top]];
            if (node.left < 0) {
                for (int i = node.first; i < node.first + node.count; ++i)
                    if (stops(m_order[i])) return true;
                continue;
            }
            const double tl = ray.enter(m_nodes[node.left].mins, m_nodes[node.left].maxs);
            const double tr = ray.enter(m_nodes[node.right].mins, m_nodes[node.right].maxs);
            if (top + 2 > 128) throw std::runtime_error("Occluder hierarchy is too deep");
            if (tl >= 0 && tr >= 0) {
                // Push the farther child first so the nearer one is searched next.
                stack[top++] = tl <= tr ? node.right : node.left;
                stack[top++] = tl <= tr ? node.left : node.right;
            } else if (tl >= 0) {
                stack[top++] = node.left;
            } else if (tr >= 0) {
                stack[top++] = node.right;
            }
        }
        return false;
    }
};

/* ---------------------------------------------------------------------------
   Charts and bake
--------------------------------------------------------------------------- */
struct Chart {
    std::uint32_t page = 0;
    double constant = -1;  // >= 0: SKY A is this constant (self-lit sky dome), no realtime slots
    V3 albedo{0.5, 0.5, 0.5};  // linear diffuse reflectance, for bounce lighting
    std::vector<V3> positions, normals;
    std::vector<std::array<double, 2>> luxels;  // texel-space coordinates within the page
    std::vector<std::uint32_t> triangles;
};

struct PageSize { std::uint32_t width, height; };

struct Options {
    int ambientSamples = 16;       // sky visibility rays per texel, evenly over the hemisphere
    bool ambientOcclusion = true;  // false: treat the sky as fully visible
    bool ambientFixedPattern = false;  // same rays per texel: bands, not noise, in deep shade
    // SKY A fill = ambient * scale * (0.4 + 0.6 * sky visibility). Off: the engine adds the
    // sky from SKY B, and retail's SKY A holds none of it.
    double ambientScale = 0;
    // Character probes hold this much of the light surfaces send to a point (not the sky's, which
    // the engine adds from the sky vector). Fitted: 0.25 on Stacks, 0.21 on Township.
    double probeBounce = 0.25;
    // Linear part of the harmonics over the direction-weighted mean, at probeBounce 1. Over open
    // ground retail's linear part is exactly -2.0 times the average in every Titanfall map
    // checked, which 4 gives; in Apex it is about -1 (irradiance: 2).
    double probeLinear = 4;
    // Set to collect every visible local light of each probe: hardware index and strength inside the cone.
    std::vector<std::vector<std::pair<std::int16_t, double>>>* probeLights = nullptr;
    // Least share of a spot light's strength that ranks it outside its cone. The engine applies
    // the cone per pixel, so a probe beside a narrow pool can still serve a character in it.
    double probeSpotFloor = 0;
    double minimumSkyVisibility = 0.0; // optional diffuse floor; direct sun shadows are unchanged
    double luxelSize = 16.0;       // world units per texel, for sub-texel shadow samples
    int bounceSamples = 16;        // cosine-weighted gather rays per texel for one diffuse bounce (0: off)
    // Multiplier on gathered indirect light. The gather already returns indirect
    // irradiance in the units of the static lights, so 1 is the physical value
    // (as in the Apex baker). The old default of 3 matched Coliseum's median of
    // nonzero texels; 87% of its atlas is zero and its charted mean is 0.003.
    // Against retail Stacks in game, 3 was 1.8-3.9x too bright (TF2-13).
    double bounceScale = 1.0;
    // Diffuse bounces. Later ones are solved on the radiance grid's cells until they add
    // less than 0.5%, as Source's VRAD iterates (100 by default); 1 keeps a single bounce.
    int bounces = 100;
    double bounceCell = 32.0;      // radiance grid cell size
    double bounceDistance = 0;  // gather ray length; 0: across the whole map, as retail's reach (TF2-13)
    // Fade of the sun's first bounce (0: off). A sunlit texel of side L passes on K / (K + fade)
    // of its light, K = L^3 / 32 * both cosines / distance squared. Fitted, not read from code:
    // retail Titanfall 1 keeps the sun's bounce near a surface and loses it with distance, sooner
    // the smaller the lit texels, while the sky's bounce carries on (RESPAWN_LIGHTING.md).
    double sunBounceFade = 0;
    double rayOffset = 0.5;        // start rays off the surface along its normal
    unsigned threads = 0;          // 0: hardware concurrency
    // Edge-aware smoothing of the sampled (noisy, low-frequency) terms, in texels.
    // Only texels of the same chart with a similar normal are averaged, so chart
    // seams and creases stay sharp. Shadow masks and direct light are not filtered.
    int skyFilterRadius = 1;       // sky visibility and bent direction (0: off)
    int bounceFilterRadius = 2;    // gathered bounce light (0: off)
    // Which lights compete for a texel's four realtime slots. Titanfall 2 gives
    // suns a slot (with a shadow mask) and leaves unshadowed lights out. Titanfall 1
    // never stores the sun (CSM shadows it) and does store unshadowed realtime
    // lights: retail TF1 slots hold flag-14 and flag-30 lights, never the sun.
    bool sunSlots = true;
    // Raw sun value of a probe that does not see the sun. Titanfall 2 draws no sun at all on a
    // prop whose probe holds 0, sunlit or not; its five retail maps checked hold 1 (1/8192) and
    // never 0. Titanfall 1 and Apex hold 0.
    std::int16_t probeNoSun = 0;
    // Titanfall 1: RTL A holds each light's own hardware index, one byte per slot (255: none),
    // so a chart may use any number of lights. Titanfall 2 stores 6-bit slots of a page that
    // lists at most 63 lights.
    bool hardwareSlots = false;
    bool unshadowedSlots = false;
    // Titanfall 1 stores baked sun occlusion in SKY B alpha: 0 sunlit, 255
    // blocked or facing away (analyze_rtl.py: Angel City blocked sun rays
    // give 255 on 96% of texels). Titanfall 2 keeps 255.
    bool sunOcclusionAlpha = false;
    // Light environments. Retail TF2 lights each texel inside a
    // light_environment_volume with that environment's sun (all 36 retail maps;
    // sp_hub_timeshift: 408k texels). `environmentAt` maps a texel position to
    // its environment; suns of other environments skip it, and its sky ambient
    // comes from `environmentAmbients` when listed there. Unset: every sun
    // lights every texel and the bake's ambient applies.
    std::function<int(const V3&)> environmentAt;
    std::unordered_map<int, V3> environmentAmbients;
    // Occluders for the sky visibility rays (SKY B and the ambient fill) when they differ
    // from the bake's: Titanfall 2 bakes sky visibility from the world alone while static
    // props shadow the sun and the bounce (TF2-13). Null: the bake's occluders.
    const Occluders* skyOccluders = nullptr;
    // Surfaces without lightmaps that still pass on bounced light (static props' collision
    // models). They block gather rays, so leaving them out turns them into black bodies.
    struct Reflector { V3 position, normal, albedo; };
    const std::vector<Reflector>* reflectors = nullptr;
};

namespace detail {
inline void parallelFor(std::size_t count, unsigned threads, const std::function<void(std::size_t)>& body);
}

/*
    Outgoing diffuse radiance (albedo x direct irradiance) of lit surfaces, in a
    sparse grid with six bins per cell by surface facing, so gathers read the
    side of a thin wall they actually hit.
*/
class RadianceGrid {
    // `sum`, `sun` (the part of `sum` the sun lights directly), `albedo` and `area` add up over
    // the cell's samples; the first sample places its rays.
    struct Cell { V3 sum, sun, albedo, position, normal; double area = 0, count = 0; };
    std::vector<Cell> m_cells;
    std::unordered_map<std::uint64_t, std::uint32_t> m_index;
    double m_size = 32;

    static int bin(V3 n) {
        const double ax = std::abs(n.x), ay = std::abs(n.y), az = std::abs(n.z);
        if (ax >= ay && ax >= az) return n.x >= 0 ? 0 : 1;
        if (ay >= az) return n.y >= 0 ? 2 : 3;
        return n.z >= 0 ? 4 : 5;
    }
    std::uint64_t key(V3 p, int b, int dx = 0, int dy = 0, int dz = 0) const {
        const auto c = [&](double v, int o) { return std::uint64_t(std::int64_t(std::floor(v / m_size)) + o + (1 << 20)) & 0x1fffff; };
        return (c(p.x, dx) << 43) | (c(p.y, dy) << 22) | (c(p.z, dz) << 1) | 0;
    }
    std::uint64_t binned(std::uint64_t k, int b) const { return k * 6 + std::uint64_t(b); }

public:
    explicit RadianceGrid(double size = 32) : m_size(size) {}
    bool empty() const { return m_cells.empty(); }
    std::size_t size() const { return m_cells.size(); }
    // `sun`: the share of `radiance` that is the sun's; `area`: world area of the texel.
    void add(V3 p, V3 n, V3 radiance, V3 albedo = {}, V3 sun = {}, double area = 0) {
        const auto [it, fresh] = m_index.try_emplace(binned(key(p, 0), bin(n)), std::uint32_t(m_cells.size()));
        if (fresh) {
            m_cells.emplace_back();
            m_cells.back().position = p;
            m_cells.back().normal = n;
        }
        Cell& c = m_cells[it->second];
        c.sum = c.sum + radiance;
        c.albedo = c.albedo + albedo;
        c.sun = c.sun + sun;
        c.area += area;
        c.count += 1;
    }
    // Sunlight of cell `cell` that a gather at `from`, facing `n`, loses to Options::sunBounceFade
    // when its ray lands at `point` on a surface facing `normal`.
    V3 fadedSun(std::int32_t cell, V3 from, V3 n, V3 point, V3 normal, double fade) const {
        if (!(fade > 0) || cell < 0) return {};
        const Cell& c = m_cells[cell];
        if (!(c.area > 0)) return {};
        const V3 way = point - from;
        const double square = std::max(dot(way, way), 1e-6);
        const double cosines = std::max(0.0, dot(way, n)) * std::max(0.0, -dot(way, normal)) / square;
        const double area = c.area / c.count, share = area * std::sqrt(area) / 32 * cosines / square;
        return c.sun * (fade / ((share + fade) * c.count));
    }
    // The cell a gather ray lands in: the one at `p` facing `n`, else its fullest neighbour. -1: none.
    std::int32_t cellAt(V3 p, V3 n) const {
        const int b = bin(n);
        if (const auto it = m_index.find(binned(key(p, 0), b)); it != m_index.end()) return std::int32_t(it->second);
        std::int32_t best = -1;
        for (int dz = -1; dz <= 1; ++dz)
            for (int dy = -1; dy <= 1; ++dy)
                for (int dx = -1; dx <= 1; ++dx) {
                    const auto it = m_index.find(binned(key(p, 0, dx, dy, dz), b));
                    if (it != m_index.end() && (best < 0 || m_cells[it->second].count > m_cells[best].count))
                        best = std::int32_t(it->second);
                }
        return best;
    }
    /*
        Replace each cell's direct radiance by the converged sum of up to `bounces - 1`
        further diffuse bounces, so that one gather from the grid holds them all. The rays
        are traced once; later bounces reuse the cells they hit. Returns the bounces done.
        `trace(p, n, hits, lost)` may add to `lost` the radiance its rays do not carry.
    */
    template <class Trace>
    int solve(int bounces, int samples, Trace&& trace, unsigned threads) {
        if (bounces <= 1 || samples <= 0 || m_cells.empty()) return m_cells.empty() ? 0 : 1;
        const std::size_t count = m_cells.size(), rays = std::size_t(samples);
        std::vector<std::int32_t> hits(count * rays, -1);
        std::vector<V3> lost(count);
        detail::parallelFor(count, threads, [&](std::size_t i) { trace(m_cells[i].position, m_cells[i].normal, &hits[i * rays], lost[i]); });
        std::vector<V3> direct(count), current(count), next(count);
        for (std::size_t i = 0; i < count; ++i) current[i] = direct[i] = m_cells[i].sum * (1.0 / m_cells[i].count);
        int done = 1;
        while (done < bounces) {
            detail::parallelFor(count, threads, [&](std::size_t i) {
                V3 sum = lost[i] * -1.0;
                for (std::size_t k = 0; k < rays; ++k)
                    if (const std::int32_t hit = hits[i * rays + k]; hit >= 0) sum = sum + current[hit];
                const V3 albedo = m_cells[i].albedo * (1.0 / m_cells[i].count);
                const double weight = 1.0 / samples;
                next[i] = direct[i] + V3{albedo.x * sum.x * weight, albedo.y * sum.y * weight, albedo.z * sum.z * weight};
            });
            double change = 0, total = 0;
            for (std::size_t i = 0; i < count; ++i) {
                change += std::abs(luminance(next[i]) - luminance(current[i])) * m_cells[i].count;
                total += luminance(next[i]) * m_cells[i].count;
            }
            current.swap(next);
            ++done;
            if (!(change > total * 0.005)) break;
        }
        for (std::size_t i = 0; i < count; ++i) m_cells[i].sum = current[i] * m_cells[i].count;
        return done;
    }
    // Radiance of surfaces facing `n` near `p`, widening to neighbouring cells.
    bool lookup(V3 p, V3 n, V3& radiance) const {
        const int b = bin(n);
        auto it = m_index.find(binned(key(p, 0), b));
        if (it != m_index.end()) { const Cell& c = m_cells[it->second]; radiance = c.sum * (1.0 / c.count); return true; }
        V3 sum{};
        double count = 0;
        for (int dz = -1; dz <= 1; ++dz)
            for (int dy = -1; dy <= 1; ++dy)
                for (int dx = -1; dx <= 1; ++dx) {
                    auto found = m_index.find(binned(key(p, 0, dx, dy, dz), b));
                    if (found != m_index.end()) { const Cell& c = m_cells[found->second]; sum = sum + c.sum; count += c.count; }
                }
        if (count <= 0) return false;
        radiance = sum * (1.0 / count);
        return true;
    }
};

// Rays of a gather at `start`: calls `hit(k, point, normal)` where ray k lands on a solid.
template <class Hit>
inline void gatherRays(V3 start, V3 n, const Occluders& occluders, int samples, double distance, std::uint32_t seed,
                       bool sphere, Hit&& hit) {
    V3 t, b;
    {
        t = normalize(std::abs(n.z) < 0.9 ? cross(n, {0, 0, 1}) : cross(n, {1, 0, 0}));
        b = cross(n, t);
    }
    const double rotate = (seed & 0xffff) / 65536.0;
    for (int k = 0; k < samples; ++k) {
        V3 dir;
        const double phi = 2 * 3.14159265358979323846 * std::fmod(k * 0.6180339887498949 + rotate, 1.0);
        if (sphere) {
            const double z = 1 - 2 * (k + 0.5) / samples, r = std::sqrt(std::max(0.0, 1 - z * z));
            dir = {r * std::cos(phi), r * std::sin(phi), z};
        } else {
            const double u = (k + 0.5) / samples, r = std::sqrt(u);
            dir = t * (r * std::cos(phi)) + b * (r * std::sin(phi)) + n * std::sqrt(1 - u);
        }
        double fraction;
        V3 hitNormal;
        if (!occluders.firstHit(start, start + dir * distance, fraction, hitNormal)) continue;
        if (occluders.modelBlocks(start, start + dir * (distance * fraction))) continue;  // drawn models reflect nothing
        hit(k, start + dir * (distance * fraction) - dir * 1.0, hitNormal);
    }
}

// Bounced light at a point: cosine-weighted gather from the radiance grid.
inline V3 gatherBounce(V3 start, V3 n, const Occluders& occluders, const RadianceGrid& grid, int samples,
                       double distance, std::uint32_t seed, bool sphere = false, double sunFade = 0) {
    if (samples <= 0 || grid.empty()) return {};
    V3 sum{};
    gatherRays(start, n, occluders, samples, distance, seed, sphere, [&](int, V3 point, V3 normal) {
        V3 radiance;
        if (!grid.lookup(point, normal, radiance)) return;
        sum = sum + radiance;
        if (sunFade > 0) sum = sum - grid.fadedSun(grid.cellAt(point, normal), start, n, point, normal, sunFade);
    });
    if (sunFade > 0) sum = {std::max(sum.x, 0.0), std::max(sum.y, 0.0), std::max(sum.z, 0.0)};
    // Cosine-weighted estimator of irradiance / pi times pi: mean outgoing radiance.
    // A sphere gather averages both hemispheres, so it is doubled to match.
    return sum * ((sphere ? 2.0 : 1.0) / samples);
}

struct Result {
    std::vector<std::uint8_t> sky;   // per page: A then B
    std::vector<std::uint8_t> rtl;   // per page: A, B, then C
    std::vector<std::array<std::int16_t, RtlPageSize>> rtlPages;
    std::size_t chartedTexels = 0, realtimeTexels = 0;
    RadianceGrid bounce;  // direct radiance for probe bounce gathers
};

namespace detail {
struct Sample {
    float px = 0, py = 0, pz = 0, nx = 0, ny = 0, nz = 0;
    float inside = -1e30f;
    std::int32_t chart = -1;
    bool buried = false;  // no point of the texel lies outside solid brushes
};


/*
    Length of SKY B for the open share `u` of the hemisphere: the sine of the cone that covers
    this share, so its square is the light such a cone lets in, as the shader uses it. Fitted to
    five retail TF1 and TF2 maps (RESPAWN_LIGHTING.md, 26 December 2026): half the spread of the
    cube root of a cosine-weighted share.
*/
inline double skyLength(double u) {
    u = std::clamp(u, 0.0, 1.0);
    return std::sqrt(u * (2 - u));
}

inline void parallelFor(std::size_t count, unsigned threads, const std::function<void(std::size_t)>& body) {
    if (!threads) threads = std::max(1u, std::thread::hardware_concurrency());
    threads = static_cast<unsigned>(std::min<std::size_t>(threads, std::max<std::size_t>(count, 1)));
    std::atomic<std::size_t> next{0};
    std::vector<std::thread> pool;
    std::exception_ptr failure;
    std::atomic<bool> failed{false};
    auto worker = [&] {
        try {
            for (std::size_t i; !failed && (i = next.fetch_add(1)) < count;) body(i);
        } catch (...) {
            if (!failed.exchange(true)) failure = std::current_exception();
        }
    };
    for (unsigned t = 1; t < threads; ++t) pool.emplace_back(worker);
    worker();
    for (auto& thread : pool) thread.join();
    if (failure) std::rethrow_exception(failure);
}

inline std::uint32_t hash(std::uint32_t x) {
    x ^= x >> 16; x *= 0x7feb352d; x ^= x >> 15; x *= 0x846ca68b; x ^= x >> 16;
    return x;
}

inline void basis(V3 n, V3& t, V3& b) {
    t = normalize(std::abs(n.z) < 0.9 ? cross(n, {0, 0, 1}) : cross(n, {1, 0, 0}));
    b = cross(n, t);
}

/*
    Texels whose ray origin lies inside a brush (most often where a touching
    brush buries part of a face) would bake black and bleed into their visible
    neighbours through bilinear filtering. Move the sample to the nearest open
    point within the texel's footprint; a texel with none is marked buried and
    later takes its values from visible texels of the same chart.
*/
inline void unbury(std::vector<Sample>& page, const Occluders& occluders, const Options& options, unsigned threads) {
    if (occluders.empty()) return;
    // Meshes are triangles, not solids. A texel sunk into one (a rock standing in another,
    // ground under a second sheet) is buried when most of its rays first meet back faces.
    const bool triangles = occluders.hasTriangles();
    const auto insideMesh = [&](const V3& from, const V3& n) {
        V3 t, b;
        basis(n, t, b);
        int back = 0;
        for (int k = 0; k < 8; ++k) {
            const double u = (k + 0.5) / 8, r = std::sqrt(u), a = 2.39996323 * k;
            const V3 dir = t * (r * std::cos(a)) + b * (r * std::sin(a)) + n * std::sqrt(1 - u);
            double fraction;
            V3 normal;
            int hit = -1;
            if (occluders.firstHit(from, from + dir * 16384.0, fraction, normal, &hit))
                back += dot(occluders.brush(hit).facing, dir) > 0;
        }
        return back >= 5;
    };
    static const double ring[16][2] = {{0.25, 0}, {-0.25, 0}, {0, 0.25}, {0, -0.25},
                                       {0.25, 0.25}, {-0.25, 0.25}, {0.25, -0.25}, {-0.25, -0.25},
                                       {0.5, 0}, {-0.5, 0}, {0, 0.5}, {0, -0.5},
                                       {0.5, 0.5}, {-0.5, 0.5}, {0.5, -0.5}, {-0.5, -0.5}};
    parallelFor(page.size(), threads, [&](std::size_t i) {
        Sample& s = page[i];
        if (s.chart < 0) return;
        const V3 n{s.nx, s.ny, s.nz};
        const V3 pos{s.px, s.py, s.pz};
        if (!occluders.inside(pos + n * options.rayOffset)) {
            s.buried = triangles && insideMesh(pos + n * options.rayOffset, n);
            return;
        }
        V3 t, b;
        basis(n, t, b);
        for (const auto& o : ring) {
            const V3 moved = pos + t * (o[0] * options.luxelSize) + b * (o[1] * options.luxelSize);
            if (!occluders.inside(moved + n * options.rayOffset)) {
                s.px = float(moved.x); s.py = float(moved.y); s.pz = float(moved.z);
                return;
            }
        }
        s.buried = true;
    });
}

/*
    Weighted average over a (2r+1)^2 window of texels that share the centre's
    chart, are not buried and face within ~25 degrees of it. Tent weights keep
    the centre dominant. Deterministic and independent of the thread count.
*/
template <class T>
inline std::vector<T> smooth(const std::vector<T>& values, const std::vector<Sample>& page, std::size_t width,
                             std::size_t height, int radius, unsigned threads) {
    if (radius <= 0) return values;
    std::vector<T> out(values);
    parallelFor(height, threads, [&](std::size_t y) {
        for (std::size_t x = 0; x < width; ++x) {
            const std::size_t i = y * width + x;
            const Sample& c = page[i];
            if (c.chart < 0 || c.buried) continue;
            T sum{};
            double total = 0;
            for (int dy = -radius; dy <= radius; ++dy) {
                const long long yy = static_cast<long long>(y) + dy;
                if (yy < 0 || yy >= static_cast<long long>(height)) continue;
                for (int dx = -radius; dx <= radius; ++dx) {
                    const long long xx = static_cast<long long>(x) + dx;
                    if (xx < 0 || xx >= static_cast<long long>(width)) continue;
                    const std::size_t j = static_cast<std::size_t>(yy) * width + static_cast<std::size_t>(xx);
                    const Sample& o = page[j];
                    if (o.chart != c.chart || o.buried) continue;
                    if (c.nx * o.nx + c.ny * o.ny + c.nz * o.nz < 0.9f) continue;
                    const double w = double(radius + 1 - std::abs(dx)) * double(radius + 1 - std::abs(dy));
                    sum = sum + values[j] * w;
                    total += w;
                }
            }
            if (total > 0) out[i] = sum * (1.0 / total);
        }
    });
    return out;
}

/*
    Give buried texels the bytes of the nearest visible texel of the same chart
    (breadth-first over 4-neighbours), for each listed 4-byte plane.
*/
inline void fillBuried(const std::vector<Sample>& page, std::size_t width, std::size_t height,
                       std::initializer_list<std::uint8_t*> planes) {
    std::vector<std::size_t> frontier;
    std::vector<char> done(page.size(), 0);
    bool any = false;
    for (std::size_t i = 0; i < page.size(); ++i) {
        if (page[i].chart < 0) continue;
        if (page[i].buried) any = true;
        else { done[i] = 1; frontier.push_back(i); }
    }
    if (!any) return;
    while (!frontier.empty()) {
        std::vector<std::size_t> next;
        for (const std::size_t i : frontier) {
            const std::size_t x = i % width, y = i / width;
            const std::size_t around[4] = {x ? i - 1 : i, x + 1 < width ? i + 1 : i,
                                           y ? i - width : i, y + 1 < height ? i + width : i};
            for (const std::size_t j : around) {
                if (done[j] || page[j].chart != page[i].chart || !page[j].buried) continue;
                for (std::uint8_t* plane : planes) std::memcpy(plane + j * 4, plane + i * 4, 4);
                done[j] = 1;
                next.push_back(j);
            }
        }
        frontier.swap(next);
    }
}
}  // namespace detail

/*
    Rasterize charts into per-page texel samples. Texels up to one texel outside a
    triangle are kept (with clamped barycentrics) so bilinear filtering at chart
    edges reads lit values; the packer's gutter keeps charts apart.
*/
inline std::vector<std::vector<detail::Sample>> rasterize(const std::vector<Chart>& charts,
                                                          const std::vector<PageSize>& pages) {
    std::vector<std::vector<detail::Sample>> samples(pages.size());
    for (std::size_t p = 0; p < pages.size(); ++p) {
        if (!pages[p].width || !pages[p].height || pages[p].width % 2 || pages[p].height % 2)
            throw std::invalid_argument("Lightmap pages need nonzero even dimensions");
        samples[p].resize(std::size_t(pages[p].width) * pages[p].height);
    }
    for (std::size_t c = 0; c < charts.size(); ++c) {
        const Chart& chart = charts[c];
        if (chart.page >= pages.size()) throw std::out_of_range("Chart references a missing lightmap page");
        if (chart.positions.size() != chart.normals.size() || chart.positions.size() != chart.luxels.size() ||
            chart.triangles.size() % 3)
            throw std::invalid_argument("Malformed lightmap chart");
        const auto& page = pages[chart.page];
        auto& out = samples[chart.page];
        for (std::size_t t = 0; t < chart.triangles.size(); t += 3) {
            const std::uint32_t i0 = chart.triangles[t], i1 = chart.triangles[t + 1], i2 = chart.triangles[t + 2];
            if (std::max({i0, i1, i2}) >= chart.positions.size()) throw std::out_of_range("Chart index out of range");
            const auto &a = chart.luxels[i0], &b = chart.luxels[i1], &d = chart.luxels[i2];
            const double area2 = (b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0]);
            if (std::abs(area2) < 1e-9) continue;
            // Edge lengths opposite each vertex, to express barycentrics as texel distances.
            const double e0 = std::hypot(d[0] - b[0], d[1] - b[1]);
            const double e1 = std::hypot(d[0] - a[0], d[1] - a[1]);
            const double e2 = std::hypot(b[0] - a[0], b[1] - a[1]);
            const double h0 = std::abs(area2) / std::max(e0, 1e-9);
            const double h1 = std::abs(area2) / std::max(e1, 1e-9);
            const double h2 = std::abs(area2) / std::max(e2, 1e-9);
            const int x0 = std::max(0, int(std::floor(std::min({a[0], b[0], d[0]}) - 1.5)));
            const int y0 = std::max(0, int(std::floor(std::min({a[1], b[1], d[1]}) - 1.5)));
            const int x1 = std::min(int(page.width) - 1, int(std::ceil(std::max({a[0], b[0], d[0]}) + 1.5)));
            const int y1 = std::min(int(page.height) - 1, int(std::ceil(std::max({a[1], b[1], d[1]}) + 1.5)));
            for (int y = y0; y <= y1; ++y) {
                for (int x = x0; x <= x1; ++x) {
                    const double px = x + 0.5, py = y + 0.5;
                    double w1 = ((px - a[0]) * (d[1] - a[1]) - (py - a[1]) * (d[0] - a[0])) / area2;
                    double w2 = ((b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0])) / area2;
                    double w0 = 1 - w1 - w2;
                    const double inside = std::min({w0 * h0, w1 * h1, w2 * h2});
                    if (inside < -1.0) continue;
                    auto& s = out[std::size_t(y) * page.width + x];
                    if (inside <= s.inside) continue;
                    w0 = std::max(0.0, w0); w1 = std::max(0.0, w1); w2 = std::max(0.0, w2);
                    const double sum = w0 + w1 + w2;
                    w0 /= sum; w1 /= sum; w2 /= sum;
                    const V3 pos = chart.positions[i0] * w0 + chart.positions[i1] * w1 + chart.positions[i2] * w2;
                    const V3 nrm = normalize(chart.normals[i0] * w0 + chart.normals[i1] * w1 + chart.normals[i2] * w2);
                    s = {float(pos.x), float(pos.y), float(pos.z), float(nrm.x), float(nrm.y), float(nrm.z),
                         float(inside), std::int32_t(c)};
                }
            }
        }
    }
    return samples;
}

/*
    Bake every page. `ambient` is the sky ambient colour (first light_environment);
    point/spot lights with realtime=false and the ambient go into SKY A; suns and
    realtime point/spot lights receive RTL slots and baked shadow masks.
*/
inline Result bake(const std::vector<Chart>& charts, const std::vector<PageSize>& pages,
                   const std::vector<Light>& lights, V3 ambient, const Occluders& occluders,
                   const Options& options = {}) {
    for (const auto& light : lights)
        if (light.realtime && light.type != LightType::Ambient && light.hardwareIndex < 0)
            throw std::invalid_argument("Realtime light without a hardware index");
    auto stageStarted = std::chrono::steady_clock::now();
    auto lap = [&](const char *stage) {
        const auto now = std::chrono::steady_clock::now();
        std::fprintf(stderr, "[bakepass] %s %.1f\n", stage,
                     std::chrono::duration<double>(now - stageStarted).count());
        stageStarted = now;
    };
    auto samples = rasterize(charts, pages);
    lap("rasterize");
    for (auto& page : samples) detail::unbury(page, occluders, options, options.threads);
    lap("unbury");

    // Scene extent for sky and sun rays.
    V3 lo = occluders.empty() ? V3{1e300, 1e300, 1e300} : occluders.mins();
    V3 hi = occluders.empty() ? V3{-1e300, -1e300, -1e300} : occluders.maxs();
    for (const auto& chart : charts)
        for (const auto& p : chart.positions) { lo = vmin(lo, p); hi = vmax(hi, p); }
    const double far = charts.empty() ? 1.0 : length(hi - lo) * 2 + 1024;

    // Which environment's sun and ambient light a texel (Options::environmentAt).
    auto environmentAt = [&](const V3& p) { return options.environmentAt ? options.environmentAt(p) : -1; };
    auto litBy = [](const Light& light, int environment) {
        return light.type != LightType::Sun || light.environment < 0 || environment < 0 || light.environment == environment;
    };
    auto ambientAt = [&](int environment) {
        const auto found = options.environmentAmbients.find(environment);
        return found != options.environmentAmbients.end() ? found->second : ambient;
    };

    // Solids holding a light's origin do not shadow it. Mappers sink lights into ceilings,
    // floors and lamp models, and retail lights the room from there: ten of Township's
    // ceiling spots sit exactly on a brush face, three of Forwardbase Kodai's inside a
    // cable tray's collision hull (lighting-survey/lightuse.py, lightprops.py).
    std::vector<std::vector<int>> holders(lights.size());
    for (std::size_t l = 0; l < lights.size(); ++l)
        if (lights[l].type == LightType::Point || lights[l].type == LightType::Spot)
            holders[l] = occluders.holding(lights[l].origin);

    // Unshadowed fraction of a texel, 0..255: four sub-texel rays, and sixteen where
    // those disagree (retail's penumbras hold sixteenths).
    // `recent` holds one last blocker per light (Occluders::blocked).
    auto visibility = [&](const detail::Sample& s, std::size_t l, std::vector<int>& recent) {
        const Light& light = lights[l];
        const V3 n{s.nx, s.ny, s.nz};
        const V3 start = V3{s.px, s.py, s.pz} + n * options.rayOffset;
        V3 t, b;
        detail::basis(n, t, b);
        const auto open = [&](double u, double v) {
            const V3 from = start + t * (u * options.luxelSize) + b * (v * options.luxelSize);
            if (light.type == LightType::Sun) return occluders.reachesSky(from, from - light.direction * far, &holders[l], &recent[l]);
            return !occluders.blocked(from, light.origin, &holders[l], &recent[l]);
        };
        const int coarse = open(-0.25, -0.25) + open(0.25, -0.25) + open(-0.25, 0.25) + open(0.25, 0.25);
        if (coarse == 0 || coarse == 4) return static_cast<std::uint8_t>(coarse ? 255 : 0);
        int fine = 0;
        for (int j = 0; j < 4; ++j)
            for (int i = 0; i < 4; ++i) fine += open((i - 1.5) * 0.25, (j - 1.5) * 0.25);
        return static_cast<std::uint8_t>(fine * 255 / 16);
    };

    lap("setup");
    // Pass 1: the realtime lights of each texel's four slots.
    struct Slots {
        std::array<std::int16_t, 4> light{-1, -1, -1, -1};
        std::array<float, 4> score{};
        std::array<std::uint8_t, 4> visible{};
    };
    std::vector<std::vector<Slots>> slots(pages.size());
    // Light of realtime lights that found no slot channel, baked into SKY A (TF2).
    std::vector<std::unordered_map<std::uint32_t, V3>> unslotted(pages.size());
    std::atomic<std::size_t> slottedGroups{0}, bakedGroups{0};
    for (std::size_t p = 0; p < pages.size(); ++p) slots[p].resize(samples[p].size());
    const auto contribution = [&](const Light& light, const V3& at, const V3& n) {
        const V3 toLight = light.origin - at;
        const double d = length(toLight);
        if (d >= light.zeroDistance || d <= 0) return 0.0;
        const V3 l3 = toLight * (1.0 / d);
        return luminance(light.intensity) * falloff(light, d) * std::max(0.0, dot(n, l3)) * spotFactor(light, -l3);
    };
    /*
        Titanfall 2. The shader samples RTL B with a bilinear filter but reads the light
        indices from one texel, so a light must keep its channel across a surface and its
        zero must reach one texel past its edge; otherwise the filter mixes in another
        light's shadow. Retail does exactly that: neighbouring texels that share a light
        hold it in the same channel 99.95-99.99% of the time, and 90-97% of entries with
        visibility 0 touch a lit one (lighting-survey/slotchan.py).

        A light that finds no channel free over the whole surface is baked into SKY A at
        full strength: with the slotted light held fixed, retail's SKY A rises 1:1 with the
        lights missing from the mesh's slots, on meshes whose four channels are taken
        (lighting-survey/dropped3.py, dropped4.py).
    */
    struct Reach { std::uint32_t texel; std::int16_t light; std::uint8_t visible; float score; };
    constexpr double leastScore = 1e-3;
    for (std::size_t p = 0; p < pages.size() && options.sunSlots; ++p) {
        const std::size_t width = pages[p].width, height = pages[p].height;
        std::vector<std::vector<Reach>> rows(height);
        detail::parallelFor(height, options.threads, [&](std::size_t y) {
            std::vector<int> recent(lights.size(), -1);
            for (std::size_t x = 0; x < width; ++x) {
                const std::size_t i = y * width + x;
                const auto& s = samples[p][i];
                if (s.chart < 0 || charts[s.chart].constant >= 0) continue;
                const V3 pos{s.px, s.py, s.pz}, n{s.nx, s.ny, s.nz};
                const int environment = environmentAt(pos);
                for (std::size_t l = 0; l < lights.size(); ++l) {
                    const Light& light = lights[l];
                    if (!light.realtime || light.type == LightType::Ambient || !litBy(light, environment)) continue;
                    if (!(light.shadowMask || (options.unshadowedSlots && light.type != LightType::Sun))) continue;
                    double score;
                    if (light.type == LightType::Sun) score = dot(n, -light.direction) > 0 ? 1.0 : 0.0;
                    else score = contribution(light, pos, n);
                    if (!(score > (light.type == LightType::Sun ? 0.0 : leastScore))) continue;
                    const std::uint8_t visible = visibility(s, l, recent);
                    if (visible)
                        rows[y].push_back({std::uint32_t(i), std::int16_t(l), visible, float(score * visible / 255.0)});
                }
            }
        });
        std::vector<Reach> reach;
        std::size_t total = 0;
        for (const auto& row : rows) total += row.size();
        reach.reserve(total);
        for (auto& row : rows) {
            reach.insert(reach.end(), row.begin(), row.end());
            std::vector<Reach>().swap(row);
        }
        const auto chartOf = [&](const Reach& r) { return samples[p][r.texel].chart; };
        std::sort(reach.begin(), reach.end(), [&](const Reach& a, const Reach& b) {
            const int ca = chartOf(a), cb = chartOf(b);
            if (ca != cb) return ca < cb;
            return a.light != b.light ? a.light < b.light : a.texel < b.texel;
        });
        std::vector<std::size_t> chartStart;
        for (std::size_t i = 0; i < reach.size(); ++i)
            if (!i || chartOf(reach[i]) != chartOf(reach[i - 1])) chartStart.push_back(i);
        chartStart.push_back(reach.size());
        // Charts own disjoint texels, so they can share these page-sized arrays.
        std::vector<std::uint32_t> covered(samples[p].size(), 0);
        std::vector<std::vector<std::pair<std::uint32_t, V3>>> baked(chartStart.size());
        detail::parallelFor(chartStart.size() - 1, options.threads, [&](std::size_t c) {
            struct Group { std::size_t first, last; double sum; bool sun; };
            std::vector<Group> groups;
            for (std::size_t i = chartStart[c]; i < chartStart[c + 1]; ++i) {
                if (i == chartStart[c] || reach[i].light != reach[i - 1].light)
                    groups.push_back({i, i, 0, lights[reach[i].light].type == LightType::Sun});
                groups.back().last = i + 1;
                groups.back().sum += reach[i].score;
            }
            // The sun first (retail always has it in slot 0), then the lights that add most.
            std::stable_sort(groups.begin(), groups.end(), [](const Group& a, const Group& b) {
                return a.sun != b.sun ? a.sun : a.sum > b.sum;
            });
            const int chart = chartOf(reach[chartStart[c]]);
            std::vector<std::uint32_t> border;
            std::size_t placed = 0;
            for (const Group& group : groups) {
                const std::uint32_t stamp = std::uint32_t(group.first + 1);
                border.clear();
                for (std::size_t i = group.first; i < group.last; ++i) covered[reach[i].texel] = stamp;
                for (std::size_t i = group.first; i < group.last; ++i) {
                    const std::ptrdiff_t x = reach[i].texel % width, y = reach[i].texel / width;
                    for (std::ptrdiff_t ny = std::max<std::ptrdiff_t>(0, y - 1); ny <= y + 1 && ny < std::ptrdiff_t(height); ++ny)
                        for (std::ptrdiff_t nx = std::max<std::ptrdiff_t>(0, x - 1); nx <= x + 1 && nx < std::ptrdiff_t(width); ++nx) {
                            const std::size_t j = std::size_t(ny) * width + std::size_t(nx);
                            if (samples[p][j].chart != chart || covered[j] == stamp) continue;
                            covered[j] = stamp;
                            border.push_back(std::uint32_t(j));
                        }
                }
                int channel = -1;
                for (int k = 0; k < 4 && channel < 0 && placed < RtlPageSize; ++k) {
                    bool free = true;
                    for (std::size_t i = group.first; i < group.last && free; ++i) free = slots[p][reach[i].texel].light[k] < 0;
                    for (std::size_t i = 0; i < border.size() && free; ++i) free = slots[p][border[i]].light[k] < 0;
                    if (free) channel = k;
                }
                if (channel < 0) {
                    ++bakedGroups;
                    for (std::size_t i = group.first; i < group.last; ++i) {
                        const Light& light = lights[reach[i].light];
                        const auto& s = samples[p][reach[i].texel];
                        const double scale = light.type == LightType::Sun
                            ? std::max(0.0, dot(V3{s.nx, s.ny, s.nz}, -light.direction)) * reach[i].visible / 255.0
                            : reach[i].score / luminance(light.intensity);
                        baked[c].push_back({reach[i].texel, light.intensity * scale});
                    }
                    continue;
                }
                ++placed;
                ++slottedGroups;
                for (std::size_t i = group.first; i < group.last; ++i) {
                    Slots& out = slots[p][reach[i].texel];
                    out.light[channel] = reach[i].light;
                    out.score[channel] = reach[i].score;
                    out.visible[channel] = reach[i].visible;
                }
                for (const std::uint32_t j : border) slots[p][j].light[channel] = reach[group.first].light;
            }
        });
        for (const auto& chart : baked)
            for (const auto& [texel, colour] : chart) {
                V3& sum = unslotted[p][texel];
                sum = sum + colour;
            }
    }
    if (options.sunSlots)
        std::fprintf(stderr, "[bakepass] realtime lights per chart: %zu in slots, %zu baked into SKY A\n",
                     slottedGroups.load(), bakedGroups.load());

    // Titanfall 1 stores four light indices per texel and no visibility, so nothing is
    // filtered: the four lights with the highest contribution x visibility win.
    for (std::size_t p = 0; p < pages.size() && !options.sunSlots; ++p) {
        detail::parallelFor(pages[p].height, options.threads, [&](std::size_t y) {
            std::vector<int> recent(lights.size(), -1);
            for (std::size_t x = 0; x < pages[p].width; ++x) {
                const std::size_t i = y * pages[p].width + x;
                const auto& s = samples[p][i];
                if (s.chart < 0 || charts[s.chart].constant >= 0) continue;
                const V3 pos{s.px, s.py, s.pz}, n{s.nx, s.ny, s.nz};
                V3 tangent, bitangent;
                detail::basis(n, tangent, bitangent);
                Slots& out = slots[p][i];
                for (std::size_t l = 0; l < lights.size(); ++l) {
                    const Light& light = lights[l];
                    if (!light.realtime || (light.type != LightType::Point && light.type != LightType::Spot)) continue;
                    if (!(light.shadowMask || options.unshadowedSlots)) continue;
                    // Conservative coverage: slots are light indices, so the
                    // engine cannot blend them and a pixel whose texel lacks the
                    // light goes dark. Centre-only scoring cut TF1 spot pools into
                    // texel-sized steps at the cone edge (R1Delta and TFO, 27 Nov
                    // 2026). Covering the texel's own footprint (+-0.5) still left
                    // the steps; native probes showed one texel of dilation
                    // removes them, so score over a +-1 texel neighbourhood.
                    double score = 0;
                    static const double corners[9][2] = {{0, 0}, {-1, -1}, {1, -1}, {-1, 1}, {1, 1},
                                                         {-1, 0}, {1, 0}, {0, -1}, {0, 1}};
                    for (const auto& c : corners)
                        score = std::max(score, contribution(light, pos + tangent * (c[0] * options.luxelSize) +
                                                                    bitangent * (c[1] * options.luxelSize), n));
                    if (!(score > 0)) continue;
                    if (out.light[3] >= 0 && score <= out.score[3]) continue;  // cannot make the top four
                    // Lights that cannot reach the texel give up their slot.
                    const std::uint8_t visible = visibility(s, l, recent);
                    if (!visible) continue;
                    score *= visible / 255.0;
                    // Insert into the sorted top four.
                    for (int k = 0; k < 4; ++k) {
                        if (out.light[k] < 0 || score > out.score[k]) {
                            for (int m = 3; m > k; --m) {
                                out.light[m] = out.light[m - 1];
                                out.score[m] = out.score[m - 1];
                                out.visible[m] = out.visible[m - 1];
                            }
                            out.light[k] = static_cast<std::int16_t>(l);
                            out.score[k] = static_cast<float>(score);
                            out.visible[k] = visible;
                            break;
                        }
                    }
                }
            }
        });
    }

    lap("pass1 slots");
    // Assign one RTL page per chart; pages hold at most 63 hardware lights.
    std::vector<std::unordered_map<int, double>> chartLights(charts.size());
    for (std::size_t p = 0; p < pages.size(); ++p)
        for (std::size_t i = 0; i < samples[p].size(); ++i)
            if (samples[p][i].chart >= 0)
                for (int k = 0; k < 4; ++k)
                    if (slots[p][i].light[k] >= 0)
                        chartLights[samples[p][i].chart][slots[p][i].light[k]] += slots[p][i].score[k];

    Result result;
    std::vector<std::vector<int>> rtlPages;  // light indices per RTL page
    std::vector<int> chartPage(charts.size(), -1);
    std::vector<std::unordered_map<int, int>> chartSlot(charts.size());  // light -> slot within its page
    for (std::size_t c = 0; c < charts.size(); ++c) {
        if (chartLights[c].empty()) continue;
        if (options.hardwareSlots) { chartPage[c] = 0; continue; }
        std::vector<std::pair<int, double>> wanted(chartLights[c].begin(), chartLights[c].end());
        std::sort(wanted.begin(), wanted.end(), [](auto& a, auto& b) { return a.second > b.second; });
        if (wanted.size() > RtlPageSize) wanted.resize(RtlPageSize);
        int chosen = -1;
        for (std::size_t r = 0; r < rtlPages.size() && chosen < 0; ++r) {
            std::size_t missing = 0;
            for (auto& [light, score] : wanted)
                if (std::find(rtlPages[r].begin(), rtlPages[r].end(), light) == rtlPages[r].end()) ++missing;
            if (rtlPages[r].size() + missing <= RtlPageSize) chosen = static_cast<int>(r);
        }
        if (chosen < 0) {
            if (rtlPages.size() >= 255) throw std::runtime_error("More than 255 RTL pages are required");
            chosen = static_cast<int>(rtlPages.size());
            rtlPages.emplace_back();
        }
        auto& page = rtlPages[chosen];
        for (auto& [light, score] : wanted)
            if (std::find(page.begin(), page.end(), light) == page.end()) page.push_back(light);
        chartPage[c] = chosen;
        for (std::size_t s = 0; s < page.size(); ++s) chartSlot[c][page[s]] = static_cast<int>(s);
    }
    if (rtlPages.empty()) rtlPages.emplace_back();
    for (const auto& page : rtlPages) {
        std::array<std::int16_t, RtlPageSize> entries{};
        for (std::size_t s = 0; s < page.size(); ++s)
            entries[s] = static_cast<std::int16_t>(lights[page[s]].hardwareIndex);
        result.rtlPages.push_back(entries);
    }

    // Lay out the output buffers.
    std::size_t skyBytes = 0, rtlBytes = 0;
    std::vector<std::size_t> skyOffset, rtlOffset;
    for (const auto& page : pages) {
        const std::size_t texels = std::size_t(page.width) * page.height;
        skyOffset.push_back(skyBytes);
        rtlOffset.push_back(rtlBytes);
        skyBytes += texels * 8;
        rtlBytes += texels * 8 + texels;  // A, B, then C at half width and height
    }
    result.sky.assign(skyBytes, 0);
    result.rtl.assign(rtlBytes, 0);

    lap("rtl pages");
    // Pass 2: rays and encoding. SKY A is finalised in pass 3 once bounce is known.
    const int ambientSamples = std::max(1, options.ambientSamples);
    std::vector<std::vector<V3>> bakedSky(pages.size());
    RadianceGrid grid(options.bounceCell);
    std::vector<double> texelArea(options.sunBounceFade > 0 ? charts.size() : 0);  // world area of one texel
    for (std::size_t c = 0; c < texelArea.size(); ++c) {
        double world = 0, texels = 0;
        for (std::size_t t = 0; t + 2 < charts[c].triangles.size(); t += 3) {
            const auto i0 = charts[c].triangles[t], i1 = charts[c].triangles[t + 1], i2 = charts[c].triangles[t + 2];
            world += length(cross(charts[c].positions[i1] - charts[c].positions[i0], charts[c].positions[i2] - charts[c].positions[i0]));
            const auto &a = charts[c].luxels[i0], &b = charts[c].luxels[i1], &d = charts[c].luxels[i2];
            texels += std::abs((b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0]));
        }
        texelArea[c] = texels > 1e-9 ? world / texels : 0;
    }
    std::atomic<std::size_t> charted{0}, realtime{0};
    for (std::size_t p = 0; p < pages.size(); ++p) {
        bakedSky[p].resize(samples[p].size());
        // Direct irradiance is consumed in page/texel order after this page's
        // workers join. Keep only one page of scratch, preserving grid sums.
        std::vector<V3> directLight(samples[p].size());
        std::vector<V3> sunLight(options.sunBounceFade > 0 ? samples[p].size() : 0);  // the sun's part of it
        const std::size_t texels = std::size_t(pages[p].width) * pages[p].height;

        // Sky visibility (fraction of evenly spread rays that escape, and the light those let in)
        // and the mean direction of that light, smoothed across each chart before use: 16 rays
        // per texel alone leave visible speckle in SKY A and SKY B.
        std::vector<double> skyFraction(texels, 1.0), skyLight(texels, 1.0);
        std::vector<V3> skyDirection(texels);
        const Occluders& skyOccluders = options.skyOccluders ? *options.skyOccluders : occluders;
        bool skyLit = luminance(ambient) > 0;
        for (const auto& [environment, colour] : options.environmentAmbients)
            skyLit = skyLit || luminance(colour) > 0;
        if (skyLit) {
            detail::parallelFor(pages[p].height, options.threads, [&](std::size_t y) {
                std::vector<int> recent(ambientSamples, -1);
                for (std::size_t x = 0; x < pages[p].width; ++x) {
                    const std::size_t i = y * pages[p].width + x;
                    const auto& s = samples[p][i];
                    if (s.chart < 0 || charts[s.chart].constant >= 0) continue;
                    const V3 n{s.nx, s.ny, s.nz};
                    skyDirection[i] = n;
                    if (!options.ambientOcclusion) continue;
                    const V3 start = V3{s.px, s.py, s.pz} + n * options.rayOffset;
                    V3 t, b;
                    detail::basis(n, t, b);
                    double visible = 0, light = 0;
                    V3 openDirection{};
                    const std::uint32_t seed = detail::hash(std::uint32_t(i * 2654435761u + p));
                    const double rotate = options.ambientFixedPattern ? 0.0 : (seed & 0xffff) / 65536.0;
                    for (int k = 0; k < ambientSamples; ++k) {
                        const double cosine = (k + 0.5) / ambientSamples;
                        const double phi = 2 * 3.14159265358979323846 * std::fmod(k * 0.6180339887498949 + rotate, 1.0);
                        const double r = std::sqrt(1 - cosine * cosine);
                        const V3 dir = t * (r * std::cos(phi)) + b * (r * std::sin(phi)) + n * cosine;
                        if (skyOccluders.reachesSky(start, start + dir * far, nullptr, &recent[k])) {
                            visible += 1;
                            light += 2 * cosine;
                            openDirection = openDirection + dir * cosine;
                        }
                    }
                    skyFraction[i] = visible / ambientSamples;
                    skyLight[i] = light / ambientSamples;
                    skyDirection[i] = visible > 0 ? normalize(openDirection) : n;
                }
            });
            if (options.ambientOcclusion) {
                skyFraction = detail::smooth(skyFraction, samples[p], pages[p].width, pages[p].height,
                                             options.skyFilterRadius, options.threads);
                skyLight = detail::smooth(skyLight, samples[p], pages[p].width, pages[p].height,
                                          options.skyFilterRadius, options.threads);
                skyDirection = detail::smooth(skyDirection, samples[p], pages[p].width, pages[p].height,
                                              options.skyFilterRadius, options.threads);
            }
        }
        std::uint8_t* skyA = result.sky.data() + skyOffset[p];
        std::uint8_t* skyB = skyA + texels * 4;
        std::uint8_t* rtlA = result.rtl.data() + rtlOffset[p];
        std::uint8_t* rtlB = rtlA + texels * 4;
        detail::parallelFor(pages[p].height, options.threads, [&](std::size_t y) {
            std::vector<int> recent(lights.size(), -1);
            for (std::size_t x = 0; x < pages[p].width; ++x) {
                const std::size_t i = y * pages[p].width + x;
                std::uint32_t word = RtlUnusedTexel;
                std::array<std::uint8_t, 4> masks{};
                const auto& s = samples[p][i];
                if (s.chart >= 0 && charts[s.chart].constant >= 0) {
                    charted.fetch_add(1, std::memory_order_relaxed);
                    const double c = charts[s.chart].constant;
                    auto a = encodeRGBM({c, c, c});
                    std::memcpy(skyA + i * 4, a.data(), 4);
                    auto bd = encodeDirection({0, 0, 0});
                    std::memcpy(skyB + i * 4, bd.data(), 4);
                } else if (s.chart >= 0) {
                    charted.fetch_add(1, std::memory_order_relaxed);
                    const V3 pos{s.px, s.py, s.pz}, n{s.nx, s.ny, s.nz};
                    const V3 start = pos + n * options.rayOffset;
                    V3 t, b;
                    detail::basis(n, t, b);
                    V3 baked{};
                    V3 sky = n;  // SKY B: bent sky direction scaled by skyLength(visibility)
                    const int environment = environmentAt(pos);
                    const V3 texelAmbient = ambientAt(environment);

                    // Sky ambient: smoothed visibility of the sky.
                    if (skyLit && luminance(texelAmbient) > 0) {
                        const double fraction = std::max(options.minimumSkyVisibility, skyFraction[i]);
                        const double arriving = std::max(options.minimumSkyVisibility, skyLight[i]);
                        baked = baked + texelAmbient * (options.ambientScale * (0.4 + 0.6 * arriving));
                        directLight[i] = directLight[i] + texelAmbient * arriving;
                        sky = normalize(skyDirection[i]) * detail::skyLength(fraction);
                    }

                    // Static (non-realtime) local lights.
                    for (std::size_t l = 0; l < lights.size(); ++l) {
                        const Light& light = lights[l];
                        if (light.realtime || (light.type != LightType::Point && light.type != LightType::Spot)) continue;
                        const V3 toLight = light.origin - pos;
                        const double d = length(toLight);
                        if (d >= light.zeroDistance || d <= 0) continue;
                        const V3 l3 = toLight * (1.0 / d);
                        const double lambert = dot(n, l3);
                        if (lambert <= 0) continue;
                        double scale = falloff(light, d) * lambert * spotFactor(light, -l3);
                        if (!(scale > 0)) continue;
                        // Four sub-texel rays, as for realtime shadow masks: one ray
                        // from the texel centre leaves stair-stepped shadow edges.
                        scale *= visibility(s, l, recent) / 255.0;
                        if (!(scale > 0)) continue;
                        baked = baked + light.intensity * scale;
                        directLight[i] = directLight[i] + light.intensity * scale;
                    }

                    // Realtime lights that found no slot channel on this surface.
                    if (const auto extra = unslotted[p].find(std::uint32_t(i)); extra != unslotted[p].end()) {
                        baked = baked + extra->second;
                        directLight[i] = directLight[i] + extra->second;
                    }

                    bakedSky[p][i] = baked;
                    auto bd = encodeDirection(sky);
                    if (options.sunOcclusionAlpha) {
                        for (std::size_t l = 0; l < lights.size(); ++l) {
                            const Light& light = lights[l];
                            if (!light.realtime || light.type != LightType::Sun || !litBy(light, environment)) continue;
                            bd[3] = dot(n, -light.direction) <= 0 ? 255
                                  : static_cast<std::uint8_t>(255 - visibility(s, l, recent));
                            break;
                        }
                    }
                    std::memcpy(skyB + i * 4, bd.data(), 4);

                    // Realtime slots and their shadow masks.
                    const int page = chartPage[s.chart];
                    if (page >= 0) {
                        std::array<std::uint8_t, 4> slotIds;
                        slotIds.fill(options.hardwareSlots ? 255 : RtlUnusedSlot);
                        bool used = false;
                        for (int k = 0; k < 4; ++k) {
                            const int l = slots[p][i].light[k];
                            if (l < 0) continue;
                            if (options.hardwareSlots) {
                                if (lights[l].hardwareIndex > 254) continue;
                                slotIds[k] = static_cast<std::uint8_t>(lights[l].hardwareIndex);
                            } else {
                                const auto found = chartSlot[s.chart].find(l);
                                if (found == chartSlot[s.chart].end()) continue;  // dropped by the 63-light page cap
                                // Each light stays in its own channel; empty ones hold slot 63.
                                slotIds[k] = static_cast<std::uint8_t>(found->second);
                            }
                            used = true;
                            const double fraction = slots[p][i].visible[k] / 255.0;
                            // Realtime light reaching the surface, for bounce.
                            const Light& light = lights[l];
                            double reach, cone = 1;
                            if (light.type == LightType::Sun) {
                                reach = std::max(0.0, dot(n, -light.direction));
                            } else {
                                const V3 toLight = light.origin - pos;
                                const double d = length(toLight);
                                const V3 l3 = toLight * (1.0 / std::max(d, 1e-6));
                                cone = spotFactor(light, -l3);
                                reach = falloff(light, d) * std::max(0.0, dot(n, l3)) * cone;
                            }
                            masks[k] = encodeVisibility(fraction * cone);
                            directLight[i] = directLight[i] + light.intensity * (reach * fraction);
                            if (light.type == LightType::Sun && !sunLight.empty())
                                sunLight[i] = sunLight[i] + light.intensity * (reach * fraction);
                        }
                        if (used) {
                            if (options.hardwareSlots) std::memcpy(&word, slotIds.data(), 4);
                            else word = packRtlWord(slotIds, static_cast<std::uint8_t>(page));
                            realtime.fetch_add(1, std::memory_order_relaxed);
                        }
                    }
                    // Without sun slots the sun still lights surfaces (via CSM at
                    // run time); count its shadowed reach here so bounce sees it.
                    if (!options.sunSlots) {
                        for (std::size_t l = 0; l < lights.size(); ++l) {
                            const Light& light = lights[l];
                            if (!light.realtime || light.type != LightType::Sun || !litBy(light, environment)) continue;
                            const double reach = std::max(0.0, dot(n, -light.direction));
                            if (!(reach > 0)) continue;
                            const V3 arriving = light.intensity * (reach * visibility(s, l, recent) / 255.0);
                            directLight[i] = directLight[i] + arriving;
                            if (!sunLight.empty()) sunLight[i] = sunLight[i] + arriving;
                        }
                    }
                }
                for (int k = 0; k < 4; ++k) rtlA[i * 4 + k] = static_cast<std::uint8_t>(word >> (8 * k));
                std::memcpy(rtlB + i * 4, masks.data(), 4);
            }
        });
        for (std::size_t i = 0; i < samples[p].size(); ++i) {
            const auto& s = samples[p][i];
            if (s.chart < 0 || charts[s.chart].constant >= 0 || s.inside < 0 || s.buried) continue;
            const V3 a = charts[s.chart].albedo;
            const V3 e = directLight[i], sun = sunLight.empty() ? V3{} : sunLight[i];
            grid.add({s.px, s.py, s.pz}, {s.nx, s.ny, s.nz}, {a.x * e.x, a.y * e.y, a.z * e.z}, a,
                     {a.x * sun.x, a.y * sun.y, a.z * sun.z}, texelArea.empty() ? 0 : texelArea[s.chart]);
        }
        // All slot references were encoded above; release them before the next
        // page's baked colour and direct-light arrays are allocated.
        std::vector<Slots>().swap(slots[p]);
        std::unordered_map<std::uint32_t, V3>().swap(unslotted[p]);
    }

    // The complete radiance grid is kept even without bounce: cubemaps and
    // probes read it. Pass 3 adds the bounced light to SKY A.
    lap("pass2 direct");
    if (options.reflectors && options.bounceSamples > 0) {
        const auto& surfaces = *options.reflectors;
        std::vector<V3> arriving(surfaces.size());
        std::vector<std::uint8_t> open(surfaces.size(), 0);
        detail::parallelFor(surfaces.size(), options.threads, [&](std::size_t i) {
            std::vector<int> recent(lights.size(), -1);
            const V3 pos = surfaces[i].position, n = surfaces[i].normal;
            // Hidden where it touches the world or another piece.
            if (occluders.inside(pos + n * std::max(1.0, options.rayOffset))) return;
            open[i] = 1;
            detail::Sample s;
            s.px = float(pos.x); s.py = float(pos.y); s.pz = float(pos.z);
            s.nx = float(n.x); s.ny = float(n.y); s.nz = float(n.z);
            const int environment = environmentAt(pos);
            for (std::size_t l = 0; l < lights.size(); ++l) {
                const Light& light = lights[l];
                if (light.type == LightType::Ambient || !litBy(light, environment)) continue;
                const double lit = light.type == LightType::Sun ? luminance(light.intensity) * std::max(0.0, dot(n, -light.direction))
                                                                : contribution(light, pos, n);
                if (!(lit > leastScore)) continue;
                arriving[i] = arriving[i] + light.intensity * (lit / luminance(light.intensity) * visibility(s, l, recent) / 255.0);
            }
            const V3 ambientHere = ambientAt(environment);
            if (luminance(ambientHere) > 0) {
                const Occluders& sky = options.skyOccluders ? *options.skyOccluders : occluders;
                V3 t, b;
                detail::basis(n, t, b);
                constexpr int rays = 8;
                int seen = 0;
                for (int k = 0; k < rays; ++k) {
                    const double u = (k + 0.5) / rays, r = std::sqrt(u), a = 2.39996323 * (k + double(i % 7));
                    const V3 dir = t * (r * std::cos(a)) + b * (r * std::sin(a)) + n * std::sqrt(1 - u);
                    seen += sky.reachesSky(pos + n * options.rayOffset, pos + n * options.rayOffset + dir * far);
                }
                arriving[i] = arriving[i] + ambientHere * std::max(options.minimumSkyVisibility, double(seen) / rays);
            }
        });
        for (std::size_t i = 0; i < surfaces.size(); ++i) {
            if (!open[i]) continue;
            const V3 a = surfaces[i].albedo, e = arriving[i];
            grid.add(surfaces[i].position, surfaces[i].normal, {a.x * e.x, a.y * e.y, a.z * e.z}, a);
        }
        lap("prop reflectors");
    }
    if (options.bounceSamples > 0 && options.bounces > 1) {
        const int done = grid.solve(options.bounces, options.bounceSamples, [&](V3 p, V3 n, std::int32_t* hits, V3& lost) {
            const V3 start = p + n * options.rayOffset;
            gatherRays(start, n, occluders, options.bounceSamples, options.bounceDistance > 0 ? options.bounceDistance : far,
                       detail::hash(std::uint32_t(std::int64_t(p.x * 73 + p.y * 179 + p.z * 283))), false,
                       [&](int k, V3 point, V3 normal) {
                           hits[k] = grid.cellAt(point, normal);
                           lost = lost + grid.fadedSun(hits[k], start, n, point, normal, options.sunBounceFade);
                       });
        }, options.threads);
        std::fprintf(stderr, "[bakepass] %d bounces over %zu cells\n", done, grid.size());
        lap("bounce solve");
    }
    for (std::size_t p = 0; p < pages.size(); ++p) {
        const std::size_t texels = std::size_t(pages[p].width) * pages[p].height;
        std::uint8_t* skyA = result.sky.data() + skyOffset[p];
        std::vector<V3> bounce(texels);
        detail::parallelFor(pages[p].height, options.threads, [&](std::size_t y) {
            for (std::size_t x = 0; x < pages[p].width; ++x) {
                const std::size_t i = y * pages[p].width + x;
                const auto& s = samples[p][i];
                if (s.chart < 0 || charts[s.chart].constant >= 0) continue;
                const V3 n{s.nx, s.ny, s.nz};
                const V3 start = V3{s.px, s.py, s.pz} + n * options.rayOffset;
                bounce[i] = gatherBounce(start, n, occluders, grid, options.bounceSamples, options.bounceDistance > 0 ? options.bounceDistance : far,
                                         detail::hash(std::uint32_t(i * 2246822519u + p)), false, options.sunBounceFade);
            }
        });
        // A few gather rays per texel are noisy; indirect light is smooth, so
        // average it over the chart neighbourhood before encoding.
        bounce = detail::smooth(bounce, samples[p], pages[p].width, pages[p].height,
                                options.bounceFilterRadius, options.threads);
        for (std::size_t i = 0; i < texels; ++i) {
            const auto& s = samples[p][i];
            if (s.chart < 0 || charts[s.chart].constant >= 0) continue;
            auto a = encodeRGBM(bakedSky[p][i] + bounce[i] * options.bounceScale);
            std::memcpy(skyA + i * 4, a.data(), 4);
        }
        // Buried texels copy every plane from visible texels of their chart.
        std::uint8_t* rtlA = result.rtl.data() + rtlOffset[p];
        detail::fillBuried(samples[p], pages[p].width, pages[p].height,
                           {skyA, skyA + texels * 4, rtlA, rtlA + texels * 4});
    }
    result.bounce = std::move(grid);
    result.chartedTexels = charted;
    result.realtimeTexels = realtime;
    lap("pass3 bounce");
    return result;
}

/* ---------------------------------------------------------------------------
   Character light probes
--------------------------------------------------------------------------- */
struct Probe {
    std::array<std::int16_t, 16> values{};
    std::array<std::uint8_t, 4> weights{};
    std::array<std::int16_t, 4> lights{-1, -1, -1, -1};
    std::uint32_t unused = 0;
};
static_assert(sizeof(Probe) == 48, "Light probes are 48 bytes");

struct ProbeReference {
    float x, y, z;
    std::uint32_t probe;
    std::int32_t cubemap;  // low 16 bits; the rest is uninitialised in retail
};
static_assert(sizeof(ProbeReference) == 20, "Light probe references are 20 bytes");

struct ProbeTree {
    std::vector<std::array<std::uint32_t, 2>> nodes;  // internal: {child << 2 | axis, cut}; leaf: {first << 2 | 3, count}
    std::vector<ProbeReference> references;
};

/*
    Probe positions on a grid over the lit geometry's bounds, skipping points
    inside brushes. Spacing grows until the count fits under `maxProbes`.
*/
inline std::vector<V3> probePositions(const Occluders& occluders, V3 lo, V3 hi, double spacing = 256,
                                      double verticalSpacing = 128, std::size_t maxProbes = 65536) {
    if (!(hi.x >= lo.x && hi.y >= lo.y && hi.z >= lo.z)) return {};
    lo = lo + V3{0, 0, 32};
    hi = hi + V3{0, 0, 128};
    auto count = [&](double s, double vs) {
        return (std::floor((hi.x - lo.x) / s) + 1) * (std::floor((hi.y - lo.y) / s) + 1) *
               (std::floor(std::max(0.0, hi.z - lo.z) / vs) + 1);
    };
    while (count(spacing, verticalSpacing) > double(maxProbes)) {
        spacing *= 1.25;
        verticalSpacing *= 1.25;
    }
    std::vector<V3> points;
    for (double z = lo.z; z <= hi.z; z += verticalSpacing)
        for (double y = lo.y; y <= hi.y; y += spacing)
            for (double x = lo.x; x <= hi.x; x += spacing)
                if (!occluders.inside({x, y, z})) points.push_back({x, y, z});
    return points;
}

/*
    Probes where characters stand. Retail probe sets are adaptive, not a grid:
    neighbours are a median 56-58 units apart in Glitch and Angel City (128 in
    Coliseum), a quarter lie within about 60 units of the floor below, and
    almost none share an xy column. This adds, over every upward-facing lit
    triangle, a world-aligned `spacing` lattice (plus each triangle's centre, so
    stair steps and ledges get one) at `heights` above the surface, skipping
    points inside brushes. Lattice cells deduplicate overlapping floors. The
    spacing grows until the count fits under `maxProbes`.
*/
inline std::vector<V3> walkableProbePositions(const std::vector<Chart>& charts, const Occluders& occluders,
                                              double spacing = 64, std::vector<double> heights = {24, 72},
                                              std::size_t maxProbes = 65536) {
    struct Floor { V3 a, b, c; };
    std::vector<Floor> floors;
    for (const Chart& chart : charts) {
        if (chart.constant >= 0) continue;  // self-lit sky shells
        for (std::size_t t = 0; t + 2 < chart.triangles.size(); t += 3) {
            const V3 a = chart.positions[chart.triangles[t]], b = chart.positions[chart.triangles[t + 1]],
                     c = chart.positions[chart.triangles[t + 2]];
            V3 n = cross(b - a, c - a);
            const double len = length(n);
            if (!(len > 1e-9)) continue;
            n = n * (1 / len);
            const V3 shading = chart.normals[chart.triangles[t]];
            if (dot(n, shading) < 0) n = n * -1.0;  // orient by the surface's shading normal
            if (n.z > 0.7) floors.push_back({a, b, c});
        }
    }
    for (;;) {
        std::unordered_set<std::uint64_t> seen;
        std::vector<V3> points;
        auto key = [&](double x, double y, double z) {
            const auto q = [&](double v, double s) { return std::uint64_t(std::int64_t(std::floor(v / s)) + (1 << 20)) & 0x1fffff; };
            return q(x, spacing) | (q(y, spacing) << 21) | (q(z, 24.0) << 42);
        };
        auto add = [&](V3 surface) {
            for (double h : heights) {
                const V3 p = surface + V3{0, 0, h};
                if (!seen.insert(key(p.x, p.y, p.z)).second || occluders.inside(p)) continue;
                if (occluders.blocked(surface + V3{0, 0, 1}, p)) continue;  // a ceiling lower than this layer
                points.push_back(p);
            }
        };
        for (const Floor& f : floors) {
            const V3 lo = vmin(vmin(f.a, f.b), f.c), hi = vmax(vmax(f.a, f.b), f.c);
            const double d = (f.b.y - f.c.y) * (f.a.x - f.c.x) + (f.c.x - f.b.x) * (f.a.y - f.c.y);
            if (std::abs(d) < 1e-9) continue;
            auto lift = [&](double x, double y, V3& out) {
                const double u = ((f.b.y - f.c.y) * (x - f.c.x) + (f.c.x - f.b.x) * (y - f.c.y)) / d;
                const double v = ((f.c.y - f.a.y) * (x - f.c.x) + (f.a.x - f.c.x) * (y - f.c.y)) / d;
                if (u < -1e-6 || v < -1e-6 || u + v > 1 + 1e-6) return false;
                out = f.a * u + f.b * v + f.c * (1 - u - v);
                return true;
            };
            V3 surface;
            for (double y = std::ceil(lo.y / spacing) * spacing; y <= hi.y; y += spacing)
                for (double x = std::ceil(lo.x / spacing) * spacing; x <= hi.x; x += spacing)
                    if (lift(x, y, surface)) add(surface);
            add((f.a + f.b + f.c) * (1.0 / 3));
        }
        if (points.size() <= maxProbes || spacing > 4096) return points;
        spacing *= 1.25;
    }
}

// `direct`, if given, blocks the sun and local lights in place of `occluders` (the world with its
// static props), and `ignore` lists per point the brushes of `direct` that do not: a prop's own.
inline std::vector<Probe> bakeProbes(const std::vector<V3>& points, const std::vector<Light>& lights, V3 ambient,
                                     const Occluders& occluders, const Options& options = {},
                                     const RadianceGrid* bounce = nullptr, const Occluders* direct = nullptr,
                                     const std::vector<std::vector<int>>* ignore = nullptr) {
    if (!direct) direct = &occluders;
    if (ignore && ignore->size() != points.size()) throw std::invalid_argument("One ignore list per probe is needed");
    V3 lo = occluders.empty() ? V3{} : occluders.mins(), hi = occluders.empty() ? V3{} : occluders.maxs();
    for (const V3& p : points) { lo = vmin(lo, p); hi = vmax(hi, p); }
    const double far = length(hi - lo) * 2 + 1024;
    // Upper-hemisphere sky directions (golden-angle spiral, cosine weighted).
    std::vector<V3> sky;
    for (int k = 0; k < 64; ++k) {
        const double z = std::sqrt((k + 0.5) / 64), r = std::sqrt(1 - z * z), a = k * 2.39996323;
        sky.push_back({r * std::cos(a), r * std::sin(a), z});
    }
    // One ray from the probe decides whether it sees the sun or a light. Retail's sun value is
    // 0 or 1 on 98-100% of probes (eight TF1 and four TF2 maps). On four TF1 maps none of the
    // lights behind world geometry is linked, 7-9% of those behind a prop's collision model and
    // 86-97% of those in the clear, at any strength. The sky vector below ignores props, as there.
    auto sees = [&](std::size_t probe, V3 to, const std::vector<int>* holder = nullptr, bool sun = false) {
        const auto open = [&](const std::vector<int>* skip) {
            return sun ? direct->reachesSky(points[probe], to, skip) : !direct->blocked(points[probe], to, skip);
        };
        const std::vector<int>* own = ignore ? &(*ignore)[probe] : nullptr;
        if (own && !own->empty() && holder && !holder->empty()) {
            std::vector<int> both = *own;
            both.insert(both.end(), holder->begin(), holder->end());
            return open(&both);
        }
        return open(own && !own->empty() ? own : holder);
    };
    std::vector<std::vector<int>> holders(lights.size());  // see bake()
    for (std::size_t l = 0; l < lights.size(); ++l)
        if (lights[l].type == LightType::Point || lights[l].type == LightType::Spot)
            holders[l] = direct->holding(lights[l].origin);
    const Light* sun = nullptr;
    for (const Light& light : lights)
        if (light.type == LightType::Sun && light.realtime) { sun = &light; break; }

    std::vector<Probe> probes(points.size());
    detail::parallelFor(points.size(), options.threads, [&](std::size_t i) {
        const V3 p = points[i];
        double visible = 0;
        V3 bent{};
        for (const V3& d : sky)
            if (occluders.reachesSky(p, p + d * far)) { visible += 1; bent = bent + d; }
        const double fraction = std::max(options.minimumSkyVisibility, visible / sky.size());
        const V3 direction = visible > 0 ? normalize(bent) : V3{};
        // First-order harmonics of the light arriving from surfaces: its mean over the sphere,
        // and probeLinear times its mean weighted by direction, which points away from the sky,
        // towards lit ground. Full-sphere gathers are noisy: 32 rays let neighbouring
        // probes 64 units apart differ 6-fold beside a light (E1M1), so take 8x the texel count.
        V3 fill{}, linear[3]{};
        if (bounce && !bounce->empty() && options.bounceSamples > 0) {
            const int rays = options.bounceSamples * 8;
            gatherRays(p, {0, 0, 1}, occluders, rays, options.bounceDistance > 0 ? options.bounceDistance : far, detail::hash(std::uint32_t(i * 3266489917u)), true,
                       [&](int, V3 point, V3 normal) {
                V3 radiance;
                if (!bounce->lookup(point, normal, radiance)) return;
                const V3 from = normalize(point - p);
                fill = fill + radiance;
                linear[0] = linear[0] + from * radiance.x;
                linear[1] = linear[1] + from * radiance.y;
                linear[2] = linear[2] + from * radiance.z;
            });
            const double scale = options.probeBounce * options.bounceScale / rays;
            fill = fill * scale;
            for (V3& l : linear) l = l * (options.probeLinear * scale);
        } else {
            // Without bounce, a little of the sky colour keeps shaded characters from going black.
            fill = ambient * (0.04 * (0.4 + 0.6 * fraction));
        }

        Probe& probe = probes[i];
        // Up to four visible local lights, strongest first. Retail links baked
        // lights too (about 70% of references in TF1 Angel City and TF2 Angel
        // City/Colony02): characters get no lightmap, so this is the only way
        // a baked light reaches them.
        struct Pick { double score; int light; };
        Pick picks[4] = {{0, -1}, {0, -1}, {0, -1}, {0, -1}};
        for (std::size_t l = 0; l < lights.size(); ++l) {
            const Light& light = lights[l];
            if (light.type != LightType::Point && light.type != LightType::Spot) continue;
            const V3 toLight = light.origin - p;
            const double d = length(toLight);
            if (d >= light.zeroDistance || d < 1) continue;
            const double cone = spotFactor(light, toLight * (-1.0 / d));
            const double strength = falloff(light, d) * std::max({light.intensity.x, light.intensity.y, light.intensity.z});
            const double score = strength * std::max(options.probeSpotFloor, cone);
            const bool collect = options.probeLights && strength * cone > 0;
            if (!(score > picks[3].score) && !collect) continue;
            if (!sees(i, light.origin, &holders[l])) continue;
            if (collect) (*options.probeLights)[i].emplace_back(static_cast<std::int16_t>(light.hardwareIndex), strength * cone);
            if (!(score > picks[3].score)) continue;
            picks[3] = {score, static_cast<int>(l)};
            std::sort(picks, picks + 4, [](const Pick& a, const Pick& b) { return a.score > b.score; });
        }
        for (int k = 0; k < 4; ++k) {
            if (picks[k].light < 0) continue;
            // Retail weights are 255 on 99.4% of references.
            probe.weights[k] = 255;
            probe.lights[k] = static_cast<std::int16_t>(lights[picks[k].light].hardwareIndex);
        }

        auto fixed = [](double v) {
            return static_cast<std::int16_t>(std::clamp(std::round(v * 8192), -32768.0, 32767.0));
        };
        const double c[3] = {fill.x, fill.y, fill.z};
        for (int ch = 0; ch < 3; ++ch) {
            probe.values[ch * 4 + 0] = fixed(linear[ch].x);
            probe.values[ch * 4 + 1] = fixed(linear[ch].y);
            probe.values[ch * 4 + 2] = fixed(linear[ch].z);
            probe.values[ch * 4 + 3] = fixed(c[ch]);
        }
        const V3 skyVector = direction * std::cbrt(fraction);
        probe.values[12] = fixed(skyVector.x);
        probe.values[13] = fixed(skyVector.y);
        probe.values[14] = fixed(skyVector.z);
        probe.values[15] = sun && sees(i, p - sun->direction * far, nullptr, true) ? fixed(1.0) : options.probeNoSun;
    });
    return probes;
}

// KD tree over probe positions: leaves of at most eight references.
inline ProbeTree buildProbeTree(std::vector<V3> points, double margin = 0) {
    ProbeTree tree;
    if (points.empty()) return tree;
    // TF1's engine (TFO engine.dll RVA 0x194220; not TF2's) searches the tree only inside the box around all references. Anywhere else, such as
    // between the lowest probe and the floor below it, it takes the highest reference's probe (open
    // sky). Retail's sky room and menu stage stretch that box far past the play space. `margin` adds
    // a reference beyond two opposite corners, to the nearest probe below and the highest one above.
    std::vector<std::uint32_t> probe(points.size());
    for (std::size_t i = 0; i < probe.size(); ++i) probe[i] = static_cast<std::uint32_t>(i);
    if (margin > 0) {
        V3 lo = points[0], hi = points[0];
        for (const V3& p : points) { lo = vmin(lo, p); hi = vmax(hi, p); }
        lo = lo - V3{margin, margin, margin};
        hi = hi + V3{margin, margin, margin};
        std::uint32_t nearest = 0, highest = 0;
        for (const std::uint32_t i : probe) {
            const V3 d = points[i] - lo, e = points[nearest] - lo;
            if (dot(d, d) < dot(e, e)) nearest = i;
            if (points[i].z > points[highest].z) highest = i;
        }
        points.push_back(lo); probe.push_back(nearest);
        points.push_back(hi); probe.push_back(highest);
    }
    std::vector<std::uint32_t> ids(points.size());
    for (std::size_t i = 0; i < ids.size(); ++i) ids[i] = static_cast<std::uint32_t>(i);
    tree.nodes.push_back({0, 0});
    auto coord = [&](std::uint32_t id, int axis) {
        return axis == 0 ? points[id].x : axis == 1 ? points[id].y : points[id].z;
    };
    std::function<void(std::size_t, std::size_t, std::size_t)> emit = [&](std::size_t node, std::size_t first, std::size_t count) {
        if (count <= 8) {
            const auto start = static_cast<std::uint32_t>(tree.references.size());
            for (std::size_t i = first; i < first + count; ++i) {
                const V3& p = points[ids[i]];
                tree.references.push_back({float(p.x), float(p.y), float(p.z), probe[ids[i]], 0});
            }
            tree.nodes[node] = {(start << 2) | 3u, static_cast<std::uint32_t>(count)};
            return;
        }
        V3 lo{1e300, 1e300, 1e300}, hi{-1e300, -1e300, -1e300};
        for (std::size_t i = first; i < first + count; ++i) { lo = vmin(lo, points[ids[i]]); hi = vmax(hi, points[ids[i]]); }
        const V3 extent = hi - lo;
        const int axis = extent.x >= extent.y && extent.x >= extent.z ? 0 : (extent.y >= extent.z ? 1 : 2);
        std::stable_sort(ids.begin() + first, ids.begin() + first + count,
                         [&](std::uint32_t a, std::uint32_t b) { return coord(a, axis) < coord(b, axis); });
        const std::size_t middle = count / 2;
        const float cut = static_cast<float>((coord(ids[first + middle - 1], axis) + coord(ids[first + middle], axis)) / 2);
        std::uint32_t cutBits;
        std::memcpy(&cutBits, &cut, 4);
        const auto child = static_cast<std::uint32_t>(tree.nodes.size());
        tree.nodes.push_back({0, 0});
        tree.nodes.push_back({0, 0});
        tree.nodes[node] = {(child << 2) | static_cast<std::uint32_t>(axis), cutBits};
        emit(child, first, middle);
        emit(child + 1, first + middle, count - middle);
    };
    emit(0, 0, points.size());
    return tree;
}

}  // namespace Respawn::Bake
