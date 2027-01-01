// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
#include "../remap/source/respawn/lightbake.h"
#include "../remap/source/respawn/shadow_casters.h"
#include <iostream>

using namespace Respawn::Bake;

static void require(bool value, const char* why) {
    if (!value) throw std::runtime_error(why);
}

static bool near(double a, double b, double tolerance) { return std::abs(a - b) <= tolerance; }

static Brush box(V3 mins, V3 maxs) {
    return {{{1, 0, 0, maxs.x}, {-1, 0, 0, -mins.x}, {0, 1, 0, maxs.y},
             {0, -1, 0, -mins.y}, {0, 0, 1, maxs.z}, {0, 0, -1, -mins.z}},
            mins, maxs};
}

// A 128x128 floor at z=0 facing up, mapped at 16 units per texel with a 2-texel border.
static Chart floorChart() {
    Chart chart;
    const double corners[4][2] = {{-64, -64}, {64, -64}, {64, 64}, {-64, 64}};
    for (const auto& c : corners) {
        chart.positions.push_back({c[0], c[1], 0});
        chart.normals.push_back({0, 0, 1});
        chart.luxels.push_back({(c[0] + 64) / 16 + 2, (c[1] + 64) / 16 + 2});
    }
    chart.triangles = {0, 1, 2, 0, 2, 3};
    return chart;
}

static std::uint32_t rtlWord(const Result& r, std::size_t texel) {
    std::uint32_t w = 0;
    for (int k = 0; k < 4; ++k) w |= std::uint32_t(r.rtl[texel * 4 + k]) << (8 * k);
    return w;
}

// The ray tree must answer as testing every brush does, with and without the last blocker tried first.
static void checkRayTree() {
    std::uint32_t state = 1;
    const auto random = [&](double from, double to) {
        state = state * 1664525u + 1013904223u;
        return from + (to - from) * (state >> 8) / 16777216.0;
    };
    std::vector<Brush> brushes;
    for (int i = 0; i < 300; ++i) {
        const V3 c{random(-1000, 1000), random(-1000, 1000), random(-200, 200)};
        const V3 h{random(1, 90), random(1, 90), random(1, 90)};
        brushes.push_back(box(c - h, c + h));
    }
    // Equal centres, and sizes that double: neither can be binned evenly.
    for (int i = 1; i <= 40; ++i) brushes.push_back(box(V3{-1, -1, -1} * i, V3{1, 1, 1} * i));
    for (int i = 0; i < 40; ++i) {
        const double s = std::ldexp(1e-3, i / 2);
        brushes.push_back(box({1200 + s, 0, 0}, {1200 + s * 1.5, s, s}));
    }
    brushes[7].standIn = true;
    std::shared_ptr<const Occluders> sky = std::make_shared<Occluders>(std::vector<Brush>{box({-3000, -3000, 900}, {3000, 3000, 1000})});
    Occluders tree(brushes);
    tree.setSky(sky);
    std::vector<Occluders> single;
    for (const Brush& brush : brushes) single.emplace_back(std::vector<Brush>{brush});
    int recent = -1, recentSky = -1, stopped = 0;
    for (int r = 0; r < 4000; ++r) {
        const V3 a{random(-1300, 1300), random(-1100, 1100), random(-300, 300)};
        const V3 b{random(-1300, 1300), random(-1100, 1100), random(-300, 300)};
        const V3 up = a + (b - a) * 0.3 + V3{0, 0, 2000};
        const std::vector<int> ignore{r % int(brushes.size())};
        bool blocked = false, inside = false, open = true;
        double nearest = 2, f = 0, atSky = 1;
        V3 n;
        require(sky->firstHit(a, up, atSky, n), "ray to the sky");
        for (std::size_t i = 0; i < single.size(); ++i) {
            inside = inside || single[i].inside(a);
            if (single[i].firstHit(a, b, f, n)) nearest = std::min(nearest, f);
            if (int(i) == ignore[0]) continue;
            blocked = blocked || single[i].blocked(a, b);
            open = open && !single[i].blocked(a, a + (up - a) * atSky);
        }
        const bool hit = tree.firstHit(a, b, f, n);
        require(hit == (nearest <= 1) && (!hit || f == nearest), "ray tree: first hit");
        require(tree.inside(a) == inside, "ray tree: inside");
        require(tree.blocked(a, b, &ignore) == blocked && tree.blocked(a, b, &ignore, &recent) == blocked, "ray tree: blocked");
        require(tree.reachesSky(a, up, &ignore) == open && tree.reachesSky(a, up, &ignore, &recentSky) == open, "ray tree: sky");
        stopped += blocked;
    }
    require(stopped > 400 && stopped < 3600, "ray tree: rays both open and blocked");
}

int main() {
    try {
        checkRayTree();
        // Encodings measured from retail maps.
        for (double v : {0.004, 0.02, 0.2, 1.0, 3.5}) {
            const V3 d = decodeRGBM(encodeRGBM({v, v * 0.5, v * 0.25}));
            require(near(d.x, v, v * 0.02 + 0.0002) && near(d.z, v * 0.25, v * 0.02 + 0.0002), "RGBM round trip");
        }
        // Spot fade between the cones: linear at exponents 0 and 1, squared at 2.
        Light cone;
        cone.type = LightType::Spot;
        cone.direction = {0, 0, -1};
        cone.cosInner = 1;
        cone.cosOuter = 0;
        const V3 slant{std::sqrt(0.75), 0, -0.5};
        require(near(spotFactor(cone, slant), 0.5, 1e-9), "Spot fade is linear in the cosine");
        cone.exponent = 0;
        require(near(spotFactor(cone, slant), 0.5, 1e-9), "Exponent 0 is linear");
        cone.exponent = 2;
        require(near(spotFactor(cone, slant), 0.25, 1e-9), "Exponent 2 is squared");
        // Bytes are sRGB: half the peak is byte 188, not 128.
        const auto half = encodeRGBM({0.015625, 0.015625 / 2, 0});
        require(half[3] == 0 && half[0] == 255 && half[1] == 188, "SKY A colour is sRGB-encoded");
        require(encodeRGBM({0, 0, 0}) == std::array<std::uint8_t, 4>{0, 0, 0, 0}, "Black encodes as zero");
        const V3 up = decodeDirection(encodeDirection({0, 0, 1}));
        require(near(up.x, 0, 0.01) && near(up.z, 1, 0.01), "Direction round trip");
        require(packRtlWord({0, 63, 63, 63}, 0) == 0x00ffffc0u, "Retail one-light RTL word");
        require(packRtlWord({1, 63, 63, 63}, 0) == 0x00ffffc1u, "Retail second-slot RTL word");

        // Coliseum light records: (zero, fifty) -> attenuation.
        const auto a = fitAttenuation(300, 90);
        require(near(a.linear, -0.006508, 1e-6) && near(a.quadratic, 1.0582e-5, 1e-8), "Coliseum point falloff");
        const auto b = fitAttenuation(350, 105);
        require(near(b.linear, -0.005578, 1e-6) && near(b.quadratic, 7.77e-6, 1e-8), "Coliseum spot falloff");
        Light probe; probe.zeroDistance = 300; probe.attenuation = a;
        require(near(falloff(probe, 90), 0.5, 1e-9) && falloff(probe, 300) == 0, "Falloff endpoints");

        // Occlusion.
        Occluders cube({box({-10, -10, -10}, {10, 10, 10})});
        require(cube.blocked({-20, 0, 0}, {20, 0, 0}), "Segment through brush is blocked");
        require(!cube.blocked({-20, 20, 0}, {20, 20, 0}), "Segment beside brush is open");
        require(!cube.blocked({-20, 10, 0}, {20, 10, 0}), "Grazing segment is open");
        require(!cube.blocked({0, 0, 11}, {0, 0, 50}), "Segment above brush is open");

        // A roof over the x<0 half of the floor shadows the sun there.
        std::vector<Brush> brushes{box({-200, -200, 100}, {0, 200, 116})};
        Occluders scene(brushes);
        Light sun;
        sun.type = LightType::Sun;
        sun.direction = {0, 0, -1};
        sun.intensity = {3, 3, 3};
        sun.hardwareIndex = 0;
        Light point;
        point.type = LightType::Point;
        point.origin = {0, 0, 1000};  // far beyond its zero distance
        point.intensity = {1, 1, 1};
        point.zeroDistance = 200;
        point.attenuation = fitAttenuation(200, 60);
        point.hardwareIndex = 1;
        Options options;
        options.ambientScale = 0.04;  // off by default
        options.threads = 2;
        const std::vector<PageSize> pages{{16, 16}};
        const Result r = bake({floorChart()}, pages, {sun, point}, {0.8, 0.8, 0.8}, scene, options);

        // Reducing the worker budget changes scheduling, not baked bytes.
        const std::vector<V3> budgetProbePoints{{-48, 0, 32}, {48, 0, 32}, {0, 0, 150}};
        const auto referenceProbes = bakeProbes(budgetProbePoints, {sun, point}, {.8,.8,.8}, scene, options, &r.bounce);
        for (unsigned workers : {1u, 4u}) {
            Options budget = options;
            budget.threads = workers;
            const Result same = bake({floorChart()}, pages, {sun, point}, {.8,.8,.8}, scene, budget);
            require(same.sky == r.sky && same.rtl == r.rtl && same.rtlPages == r.rtlPages &&
                    same.chartedTexels == r.chartedTexels && same.realtimeTexels == r.realtimeTexels,
                    "Worker count must preserve lightmap bytes and references");
            const auto probes = bakeProbes(budgetProbePoints, {sun, point}, {.8,.8,.8}, scene, budget, &same.bounce);
            for (std::size_t i = 0; i < probes.size(); ++i)
                require(probes[i].values == referenceProbes[i].values && probes[i].weights == referenceProbes[i].weights &&
                        probes[i].lights == referenceProbes[i].lights && probes[i].unused == referenceProbes[i].unused,
                        "Worker count must preserve character probe records");
        }

        require(r.sky.size() == 16 * 16 * 8 && r.rtl.size() == 16 * 16 * 9, "Plane sizes match retail layout");
        require(r.rtlPages.size() == 1 && r.rtlPages[0][0] == 0, "Sun occupies the first RTL page entry");
        // Floor texels 2..9 cover world -64..64; texel 3 is under the roof, texel 8 is not.
        auto texel = [](int x, int y) { return std::size_t(y) * 16 + x; };
        const std::size_t shaded = texel(3, 8), edge = texel(5, 8), lit = texel(8, 8), empty = texel(0, 15);
        // The sun's slot covers the lit texels and one texel around them, as in retail.
        require(rtlWord(r, lit) == 0x00ffffc0u, "Sunlit floor texel references the sun");
        require(rtlWord(r, edge) == 0x00ffffc0u, "Shadowed texel beside a lit one references the sun");
        require(rtlWord(r, shaded) == RtlUnusedTexel, "Texel deep in shadow has no sun slot");
        require(rtlWord(r, empty) == RtlUnusedTexel, "Unused texels are 0xffffffff");
        const std::uint8_t* rtlB = r.rtl.data() + 16 * 16 * 4;
        require(rtlB[edge * 4] == 0 && rtlB[shaded * 4] == 0, "Roofed texels are shadowed");
        require(rtlB[lit * 4] == 255, "Open texel sees the sun");
        const std::uint8_t* skyA = r.sky.data();
        const std::array<std::uint8_t, 4> shadedSky{skyA[shaded * 4], skyA[shaded * 4 + 1], skyA[shaded * 4 + 2], skyA[shaded * 4 + 3]};
        const std::array<std::uint8_t, 4> litSky{skyA[lit * 4], skyA[lit * 4 + 1], skyA[lit * 4 + 2], skyA[lit * 4 + 3]};
        require(decodeRGBM(litSky).x > decodeRGBM(shadedSky).x, "Roof reduces sky ambient");
        // Fill is ambient * scale * (0.4 + 0.6 * visibility); some hemisphere rays
        // from the open texel still reach the roof.
        const double open = decodeRGBM(litSky).x / (0.8 * options.ambientScale);
        require(open > 0.76 && open < 1.01, "Open sky fill uses ambient * scale * (0.4 + 0.6 * visibility)");
        require(decodeRGBM(shadedSky).x >= 0.8 * options.ambientScale * 0.39, "Fill keeps its 40% floor");
        // SKY B: bent sky direction scaled by the sine of the cone that covers the open share.
        require(near(detail::skyLength(0.5), 0.8660254, 1e-6) && detail::skyLength(0) == 0 && detail::skyLength(1) == 1, "Sky vector length");
        const std::uint8_t* skyB = r.sky.data() + 16 * 16 * 4;
        auto skyVector = [&](std::size_t i) {
            return decodeDirection({skyB[i * 4], skyB[i * 4 + 1], skyB[i * 4 + 2], skyB[i * 4 + 3]});
        };
        require(length(skyVector(lit)) > length(skyVector(shaded)) + 0.03, "Roof shortens the sky vector");
        require(skyVector(lit).z > 0.5 && length(skyVector(lit)) <= 1.01, "Open sky vector points up");
        require(skyVector(shaded).x > 0, "Roofed sky vector bends towards the open side");
        require(r.chartedTexels >= 64, "Floor covers its texels");

        // Imported Source torch lights attenuate inversely, not with a broad fade.
        {
            Light torch;
            torch.zeroDistance = 2048;
            torch.sourceAttenuation = true;
            torch.sourceCoefficients = {0, 0, 1};
            require(near(falloff(torch, 100), 1.0, 1e-12), "Source reference distance");
            require(near(falloff(torch, 200), 0.25, 1e-12), "Source inverse-square attenuation");
            require(near(falloff(torch, 1000), 0.01, 1e-12), "Source distant torches do not flood rooms");
            require(falloff(torch, 0) == 1.0 && falloff(torch, 2048) == 0.0, "Source near cap and finite range");
            torch.sourceCoefficients = {0, 1, 0};
            require(near(falloff(torch, 200), 0.5, 1e-12), "Source linear attenuation");
        }
        // A diffuse visibility floor brightens shade without erasing sun shadows.
        {
            Options fill = options;
            fill.minimumSkyVisibility = 1.0;
            const Result soft = bake({floorChart()}, pages, {sun, point}, {.8, .8, .8}, scene, fill);
            const auto* directions = soft.sky.data() + 16 * 16 * 4;
            const V3 v = decodeDirection({directions[shaded * 4], directions[shaded * 4 + 1],
                                          directions[shaded * 4 + 2], directions[shaded * 4 + 3]});
            require(length(v) > .98, "Ambient floor retains sky contribution beneath roof");
            require(soft.rtl == r.rtl, "Ambient floor preserves direct sun shadow masks");
        }

        // An unscaled static light lands in SKY A instead of RTL.
        Light lamp = point;
        lamp.origin = {0, 0, 50};
        lamp.realtime = false;
        const Result s = bake({floorChart()}, pages, {lamp}, {0, 0, 0}, Occluders(), options);
        const std::array<std::uint8_t, 4> centre{s.sky[texel(6, 6) * 4], s.sky[texel(6, 6) * 4 + 1],
                                                 s.sky[texel(6, 6) * 4 + 2], s.sky[texel(6, 6) * 4 + 3]};
        require(decodeRGBM(centre).x > 0.3, "Static light is baked into SKY A");
        require(rtlWord(s, texel(6, 6)) == RtlUnusedTexel, "Static light takes no RTL slot");

        // A self-lit (sky dome) chart gets a constant SKY A and no realtime slots.
        Chart glowing = floorChart();
        glowing.constant = 0.8;
        const Result g = bake({glowing}, pages, {sun, point}, {0.8, 0.8, 0.8}, scene, options);
        const std::array<std::uint8_t, 4> glow{g.sky[shaded * 4], g.sky[shaded * 4 + 1], g.sky[shaded * 4 + 2], g.sky[shaded * 4 + 3]};
        require(near(decodeRGBM(glow).x, 0.8, 0.02) && rtlWord(g, shaded) == RtlUnusedTexel, "Constant chart is self-lit");

        // RTL B is the sRGB encoding of shadow x spot cone.
        {
            require(encodeVisibility(0) == 0 && encodeVisibility(1) == 255, "Visibility range");
            require(encodeVisibility(0.0625) == 71 && encodeVisibility(0.25) == 137 && encodeVisibility(0.75) == 225,
                    "Visibility is sRGB encoded");
            Light spot;
            spot.type = LightType::Spot;
            spot.origin = {8, 8, 48};
            spot.direction = {0, 0, -1};
            spot.intensity = {1, 1, 1};
            spot.zeroDistance = 300;
            spot.attenuation = fitAttenuation(300, 90);
            spot.cosOuter = 0.5;
            spot.cosInner = 0.99;
            spot.hardwareIndex = 0;
            const Result m = bake({floorChart()}, pages, {spot}, {0, 0, 0}, Occluders(), options);
            const std::uint8_t* visible = m.rtl.data() + 256 * 4;
            // Texel (8, 6) is centred 32 units from the axis, 48 below the spot.
            const double c = 48 / std::sqrt(48.0 * 48.0 + 32.0 * 32.0);
            require(visible[texel(6, 6) * 4] == 255, "Texel on the spot's axis is fully lit");
            require(near(visible[texel(8, 6) * 4], encodeVisibility((c - 0.5) / 0.49), 1), "Spot cone is baked into RTL B");

            // A light on a brush face, or inside the brush, still lights the room.
            const Occluders ceiling({box({-64, -64, 48}, {64, 64, 64})});
            const Result f = bake({floorChart()}, pages, {spot}, {0, 0, 0}, ceiling, options);
            require(f.rtl == m.rtl, "Light on a ceiling face is not blocked by the ceiling");
            require(ceiling.holding(spot.origin).size() == 1 && ceiling.holding({0, 0, 40}).empty(), "Holding brushes");
            require(ceiling.blocked({0, 0, 0}, {0, 0, 56}), "The ceiling still blocks other rays");
        }

        // Lights keep one channel over a chart; one that finds none free goes to SKY A.
        {
            std::vector<Light> lamps;
            for (int i = 0; i < 5; ++i) {
                Light lamp = point;
                lamp.origin = {double(i * 16 - 32), 0, 60};
                lamp.intensity = {1.0 + (4 - i), 1.0 + (4 - i), 1.0 + (4 - i)};
                lamp.zeroDistance = 400;
                lamp.attenuation = fitAttenuation(400, 120);
                lamp.hardwareIndex = i;
                lamps.push_back(lamp);
            }
            const Result five = bake({floorChart()}, pages, lamps, {0, 0, 0}, Occluders(), options);
            const std::uint32_t word = rtlWord(five, texel(6, 6));
            for (int y = 2; y < 10; ++y)
                for (int x = 2; x < 10; ++x) require(rtlWord(five, texel(x, y)) == word, "Channels are constant over the chart");
            for (int k = 0; k < 4; ++k)
                require(five.rtlPages[word >> 24][(word >> (6 * k)) & 0x3f] == k, "The four strongest lights keep slots");
            Light weakest = lamps[4];
            weakest.realtime = false;
            const Result alone = bake({floorChart()}, pages, {weakest}, {0, 0, 0}, Occluders(), options);
            require(five.sky == alone.sky && decodeRGBM({five.sky[texel(6, 6) * 4], five.sky[texel(6, 6) * 4 + 1],
                                                         five.sky[texel(6, 6) * 4 + 2], five.sky[texel(6, 6) * 4 + 3]}).x > 0.1,
                    "The fifth light is baked into SKY A like a static light");
        }

        // Bounces converge to the closed-box sum: albedo a in a sealed box with uniform
        // emission e has radiance e / (1 - a) everywhere.
        {
            const Occluders sealed({box({-80, -80, -80}, {80, 80, -64}), box({-80, -80, 64}, {80, 80, 80}),
                                    box({-80, -80, -64}, {-64, 80, 64}), box({64, -80, -64}, {80, 80, 64}),
                                    box({-64, -80, -64}, {64, -64, 64}), box({-64, 64, -64}, {64, 80, 64})});
            RadianceGrid closed(32);
            for (double u = -56; u < 64; u += 16)
                for (double v = -56; v < 64; v += 16)
                    for (double side : {-1.0, 1.0}) {
                        closed.add({side * 64, u, v}, {-side, 0, 0}, {.1, .1, .1}, {.6, .6, .6});
                        closed.add({u, side * 64, v}, {0, -side, 0}, {.1, .1, .1}, {.6, .6, .6});
                        closed.add({u, v, side * 64}, {0, 0, -side}, {.1, .1, .1}, {.6, .6, .6});
                    }
            const auto trace = [&](V3 p, V3 n, std::int32_t* hits, V3&) {
                gatherRays(p + n * 0.5, n, sealed, 32, 1000, 0, false,
                           [&](int k, V3 point, V3 normal) { hits[k] = closed.cellAt(point, normal); });
            };
            const int done = closed.solve(100, 32, trace, 2);
            V3 radiance;
            require(done > 5 && closed.lookup({0, 0, -64}, {0, 0, 1}, radiance), "Bounces are iterated");
            require(near(radiance.x, 0.25, 0.01), "Bounces converge to e / (1 - albedo)");
        }

        // The sun's share of a cell fades by K / (K + fade), K = side^3 / 32 * cosines /
        // distance squared; the rest of its light does not.
        {
            RadianceGrid grid(32);
            grid.add({0, 0, 0}, {0, 0, 1}, {3, 3, 3}, {.5, .5, .5}, {2, 2, 2}, 1024);
            const std::int32_t cell = grid.cellAt({0, 0, 0}, {0, 0, 1});
            const auto lost = [&](double height, double fade) {
                return grid.fadedSun(cell, {0, 0, height}, {0, 0, -1}, {0, 0, 0}, {0, 0, 1}, fade).x;
            };
            require(lost(160, 0) == 0, "No fade leaves the sun's bounce alone");
            require(near(lost(160, 0.04), 1, 1e-9), "Half the sun's bounce is left where K equals the fade");
            require(lost(16, 0.04) < 0.02 && lost(1600, 0.04) > 1.97, "The sun's bounce fades with distance");
        }

        // Titanfall 1 slot mode: the sun never takes a slot, unshadowed realtime
        // lights do, and the sun still reaches the bounce irradiance.
        {
            Light lamp;
            lamp.type = LightType::Point;
            lamp.origin = {0, 0, 40};
            lamp.intensity = {1, 1, 1};
            lamp.zeroDistance = 300;
            lamp.attenuation = fitAttenuation(300, 90);
            lamp.shadowMask = false;  // TF2 "shadow 0": no TF2 slot
            lamp.hardwareIndex = 1;
            const Result tf2 = bake({floorChart()}, pages, {sun, lamp}, {0.8, 0.8, 0.8}, scene, options);
            Options tf1Options = options;
            tf1Options.sunSlots = false;
            tf1Options.unshadowedSlots = true;
            const Result tf1 = bake({floorChart()}, pages, {sun, lamp}, {0.8, 0.8, 0.8}, scene, tf1Options);
            const std::size_t centre = texel(6, 6);
            require(tf2.rtlPages[0][0] == 0 && (rtlWord(tf2, centre) & 0x3f) == 0, "TF2 mode: sun in slot 0");
            const std::uint32_t word = rtlWord(tf1, centre);
            require(word != RtlUnusedTexel && tf1.rtlPages[word >> 24][word & 0x3f] == 1,
                    "TF1 mode: the unshadowed lamp takes slot 0");
            require(((word >> 6) & 0x3f) == RtlUnusedSlot, "TF1 mode: the sun takes no slot");
            // Unused page entries are zero-filled, so check the first entry: the
            // only page lists the lamp (hardware 1), not the sun (hardware 0).
            require(tf1.rtlPages.size() == 1 && tf1.rtlPages[0][0] == 1, "TF1 mode: no RTL page lists the sun");
            // Bounce still sees the sun: compare a wall lit only by the sunlit floor.
            Chart wall;
            const double corners[4][3] = {{64, -64, 0}, {64, 64, 0}, {64, 64, 128}, {64, -64, 128}};
            for (const auto& c : corners) {
                wall.positions.push_back({c[0], c[1], c[2]});
                wall.normals.push_back({-1, 0, 0});
                wall.luxels.push_back({(c[1] + 64) / 16 + 2, c[2] / 16 + 2});
            }
            wall.triangles = {0, 1, 2, 0, 2, 3};
            wall.page = 1;
            Chart lit = floorChart();
            lit.albedo = {0.8, 0.8, 0.8};
            const Occluders room({box({-64, -64, -16}, {64, 64, 0}), box({64, -64, -16}, {80, 64, 128})});
            const std::vector<PageSize> two{{16, 16}, {16, 16}};
            Options o = tf1Options;
            o.bounceSamples = 32;
            const Result w = bake({lit, wall}, two, {sun}, {0, 0, 0}, room, o);
            const std::size_t i = 16 * 16 * 8 + texel(6, 6) * 4;
            require(decodeRGBM({w.sky[i], w.sky[i + 1], w.sky[i + 2], w.sky[i + 3]}).x > 0.2,
                    "TF1 mode: sunlit floor still bounces onto the wall");
        }

        // Titanfall 1 stores hardware light indices, not slots of a 63-light page, so a weak
        // light keeps its texels however many stronger lights share the chart.
        {
            std::vector<Light> many;
            // One small lamp over each luxel of the floor, so all 64 win a slot; the page
            // has room for 63 and drops the weakest.
            for (int k = 0; k < 64; ++k) {
                Light lamp;
                lamp.type = LightType::Point;
                const bool weak = k == 63;
                lamp.origin = {-56.0 + 16 * (k % 8), -56.0 + 16 * (k / 8), 4};
                const double power = weak ? 0.2 : 1;
                lamp.intensity = {power, power, power};
                lamp.zeroDistance = 12;
                lamp.attenuation = fitAttenuation(12, 6);
                lamp.shadowMask = false;
                lamp.hardwareIndex = weak ? 200 : k + 1;
                many.push_back(lamp);
            }
            Options o = options;
            o.sunSlots = false;
            o.unshadowedSlots = true;
            auto holds = [&](const Result& r, int index, bool hardware) {
                for (int y = 0; y < 16; ++y) for (int x = 0; x < 16; ++x) {
                    const std::uint32_t word = rtlWord(r, texel(x, y));
                    if (word == RtlUnusedTexel) continue;
                    for (int k = 0; k < 4; ++k) {
                        const int slot = hardware ? (word >> (8 * k)) & 0xff : (word >> (6 * k)) & 0x3f;
                        if (hardware ? slot == index
                                     : slot != RtlUnusedSlot && r.rtlPages[word >> 24][slot] == index) return true;
                    }
                }
                return false;
            };
            const Result paged = bake({floorChart()}, pages, many, {0, 0, 0}, Occluders(), o);
            require(!holds(paged, 200, false), "Slot page: the 64th light of a chart is dropped");
            o.hardwareSlots = true;
            const Result direct = bake({floorChart()}, pages, many, {0, 0, 0}, Occluders(), o);
            require(holds(direct, 200, true), "TF1 hardware slots: no 63-light limit per chart");
        }

        // Realtime slot margin: a texel takes a light's slot when the light reaches
        // anywhere within +-1 texel of its centre. Slot indices cannot be blended,
        // so centre-only scoring cut TF1/TFO/Apex spot pools into texel steps.
        // The spot below lights a 30-unit disc: the texel centred at x=24 is
        // inside it, x=40 is outside but next to a lit texel, x=56 is two away.
        {
            Light spot;
            spot.type = LightType::Spot;
            spot.origin = {0, 8, 48};
            spot.direction = {0, 0, -1};
            spot.intensity = {1, 1, 1};
            spot.zeroDistance = 300;
            spot.attenuation = fitAttenuation(300, 90);
            spot.cosOuter = 48 / std::sqrt(48.0 * 48.0 + 30.0 * 30.0);
            spot.cosInner = 0.99;
            spot.shadowMask = false;
            spot.hardwareIndex = 1;
            Options tf1Options = options;
            tf1Options.sunSlots = false;
            tf1Options.unshadowedSlots = true;
            const Result m = bake({floorChart()}, pages, {spot}, {0, 0, 0}, Occluders(), tf1Options);
            auto hasSpot = [&](int x) {
                const std::uint32_t word = rtlWord(m, texel(x, 6));
                return word != RtlUnusedTexel && (word & 0x3f) != RtlUnusedSlot &&
                       m.rtlPages[word >> 24][word & 0x3f] == 1;
            };
            require(hasSpot(7), "Slot margin: texel inside the cone takes the spot");
            require(hasSpot(8), "Slot margin: texel one step outside the cone keeps the spot");
            require(!hasSpot(9), "Slot margin: texel two steps outside the cone takes no slot");
        }

        // A block resting on the x<0 half of the floor buries those texels. They
        // must not bake black: they copy the nearest visible texel, so bilinear
        // filtering at the block's foot reads lit values.
        {
            const Occluders blocked({box({-64, -64, -16}, {64, 64, 0}), box({-64, -64, 0}, {0, 64, 64})});
            const Result rb = bake({floorChart()}, pages, {sun}, {0.8, 0.8, 0.8}, blocked, options);
            auto skyB = [&](std::size_t i) {
                return decodeDirection({rb.sky[256 * 4 + i * 4], rb.sky[256 * 4 + i * 4 + 1], rb.sky[256 * 4 + i * 4 + 2], 255});
            };
            const std::size_t buried = texel(3, 6), open = texel(8, 6);
            require(length(skyB(open)) > 0.8, "Open floor texel sees the sky");
            require(length(skyB(buried)) > 0.5, "Buried texel takes a visible neighbour's sky, not black");
            const std::uint8_t* rtlB = rb.rtl.data() + 256 * 4;
            require(rtlB[buried * 4] > 0, "Buried texel's sun mask is filled from a lit neighbour");
        }

        // Chart-aware smoothing: noise within a chart drops, other charts and
        // creases are untouched.
        {
            std::vector<detail::Sample> page(16 * 16);
            std::vector<double> noisy(page.size());
            for (std::size_t i = 0; i < page.size(); ++i) {
                page[i].nz = 1;
                page[i].chart = (i % 16) < 8 ? 0 : 1;
                noisy[i] = (detail::hash(std::uint32_t(i)) & 1) ? 1.0 : 0.0;
            }
            page[texel(12, 12)].nz = 0; page[texel(12, 12)].nx = 1;  // a crease texel
            const auto smoothed = detail::smooth(noisy, page, 16, 16, 2, 2);
            auto spread = [&](const std::vector<double>& v) {
                double mean = 0, var = 0;
                for (int y = 2; y < 14; ++y) for (int x = 2; x < 6; ++x) mean += v[texel(x, y)];
                mean /= 48;
                for (int y = 2; y < 14; ++y) for (int x = 2; x < 6; ++x) var += (v[texel(x, y)] - mean) * (v[texel(x, y)] - mean);
                return var / 48;
            };
            require(spread(smoothed) < spread(noisy) * 0.25, "Smoothing reduces in-chart noise");
            require(smoothed[texel(12, 12)] == noisy[texel(12, 12)], "A texel facing elsewhere is not blended");
            // Chart 0's right edge only averages chart-0 texels.
            double edge = 0, total = 0;
            for (int dy = -2; dy <= 2; ++dy) for (int dx = -2; dx <= 0; ++dx) {
                const double w = double(3 - std::abs(dx)) * double(3 - std::abs(dy));
                edge += noisy[texel(7 + dx, 8 + dy)] * w; total += w;
            }
            require(near(smoothed[texel(7, 8)], edge / total, 1e-12), "Smoothing stays inside the chart");
        }

        // Bounce: a wall facing -x beside a sunlit floor gets light only via the floor.
        {
            Chart wall;
            const double corners[4][3] = {{64, -64, 0}, {64, 64, 0}, {64, 64, 128}, {64, -64, 128}};
            for (const auto& c : corners) {
                wall.positions.push_back({c[0], c[1], c[2]});
                wall.normals.push_back({-1, 0, 0});
                wall.luxels.push_back({(c[1] + 64) / 16 + 2, c[2] / 16 + 2});
            }
            wall.triangles = {0, 1, 2, 0, 2, 3};
            wall.page = 1;
            Chart lit = floorChart();
            lit.albedo = {0.8, 0.8, 0.8};
            const Occluders room({box({-64, -64, -16}, {64, 64, 0}), box({64, -64, -16}, {80, 64, 128})});
            const std::vector<PageSize> two{{16, 16}, {16, 16}};
            auto wallSkyA = [&](int bounceSamples) {
                Options o = options;
                o.bounceSamples = bounceSamples;
                const Result w = bake({lit, wall}, two, {sun}, {0, 0, 0}, room, o);
                const std::size_t i = 16 * 16 * 8 + texel(6, 6) * 4;  // page 1, SKY A
                return decodeRGBM({w.sky[i], w.sky[i + 1], w.sky[i + 2], w.sky[i + 3]}).x;
            };
            require(wallSkyA(0) < 1e-6, "Without bounce the side wall gets no sun");
            const double bounced = wallSkyA(32);
            require(bounced > 0.2 && bounced < 3.0, "Sunlit floor bounces light onto the wall");
        }

        // Probes: one under the roof, one in the open next to a realtime point light.
        require(cube.inside({0, 0, 0}) && !cube.inside({0, 0, 20}), "Point-in-brush test");
        Light lamp2 = point;
        lamp2.origin = {200, 0, 80};
        const std::vector<V3> probePoints{{-100, 0, 50}, {150, 0, 50}};
        const auto probes = bakeProbes(probePoints, {sun, lamp2}, {0.8, 0.8, 0.8}, scene, options);
        require(probes[0].values[15] == 0 && probes[1].values[15] == 8192, "Probe sun visibility");
        Options noSun = options;
        noSun.probeNoSun = 1;
        const auto marked = bakeProbes(probePoints, {sun, lamp2}, {0.8, 0.8, 0.8}, scene, noSun);
        require(marked[0].values[15] == 1 && marked[1].values[15] == 8192, "Probe without sun holds 1 in Titanfall 2");
        require(probes[1].values[14] > probes[0].values[14], "Open probe sky vector is longer upwards");
        require(probes[1].lights[0] == 1 && probes[1].weights[0] == 255 && probes[1].lights[1] == -1, "Probe local light link");
        require(probes[0].lights[0] == -1, "Out-of-range light is not linked");
        Light bakedLamp = lamp2;
        bakedLamp.realtime = false;
        const auto bakedProbes = bakeProbes(probePoints, {sun, bakedLamp}, {0.8, 0.8, 0.8}, scene, options);
        require(bakedProbes[1].lights[0] == 1 && bakedProbes[1].weights[0] == 255,
                "Baked local lights are linked as in retail");
        require(probes[1].values[3] > 0 && probes[1].values[3] < 8192, "Ambient W term in fixed point");
        // A static prop hides the sun and a light from a probe but not the sky, and never from its own.
        {
            const std::vector<V3> one{{0, 0, 100}};
            Light high = point;
            high.origin = {0, 0, 180};
            const Occluders ground({box({-256, -256, -16}, {256, 256, 0})});
            const Occluders props({box({-256, -256, -16}, {256, 256, 0}), box({-40, -40, 90}, {40, 40, 120})});
            const std::vector<std::vector<int>> own{{1}};
            Light down = sun;
            down.direction = {0, 0, -1};
            const auto open = bakeProbes(one, {down, high}, {}, ground, options);
            const auto hidden = bakeProbes(one, {down, high}, {}, ground, options, nullptr, &props);
            const auto self = bakeProbes(one, {down, high}, {}, ground, options, nullptr, &props, &own);
            require(open[0].values[15] == 8192 && open[0].lights[0] == 1, "Probe in the open");
            require(hidden[0].values[15] == 0 && hidden[0].lights[0] == -1, "Props hide the sun and lights from a probe");
            require(hidden[0].values[14] == open[0].values[14], "Props do not hide the sky from a probe");
            require(self[0].values == open[0].values && self[0].lights == open[0].lights, "A prop does not hide its own probe");
        }
        // Shadow casters: triangles the sun reaches, from either side.
        {
            using Triangle = std::array<V3, 3>;
            const Triangle roof{V3{-64, -64, 128}, V3{64, -64, 128}, V3{0, 64, 128}};
            const Triangle under{V3{-32, -32, 0}, V3{32, -32, 0}, V3{0, 16, 0}};
            const Triangle wide{V3{-512, -512, 0}, V3{512, -512, 0}, V3{0, 512, 0}};
            const TriangleSet set({roof, under, wide});
            const V3 up{0, 0, 1};
            require(set.reached(roof, up) && set.reached(roof, {0, 0, -1}) == false, "Roof faces the sun; the floor hides it from below");
            require(!set.reached(under, up) && set.reached(wide, up), "Only the wide floor reaches past the roof");
            require(set.reached(under, {1, 0, 0.5}), "A low sun gets under the roof");
            require(TriangleSet({}).reached(under, up), "Nothing hides a lone triangle");
            // Sun and sky rays end at the first sky surface: what lies beyond hides nothing, what lies before does.
            const auto sky = [](double z) {
                std::vector<Brush> shell{trianglePrism({V3{-900, -900, z}, V3{900, -900, z}, V3{0, 900, z}})};
                return std::make_shared<const Occluders>(std::move(shell));
            };
            require(TriangleSet({roof, under}, sky(64)).reached(under, up), "A roof beyond the sky hides nothing");
            require(!TriangleSet({roof, under}, sky(256)).reached(under, up), "A roof below the sky still hides");
            Occluders room({box({-64, -64, 128}, {64, 64, 136})});
            require(!room.reachesSky({0, 0, 1}, {0, 0, 4096}), "Blocked without a sky");
            room.setSky(sky(64));
            require(room.reachesSky({0, 0, 1}, {0, 0, 4096}) && room.blocked({0, 0, 1}, {0, 0, 4096}), "Only sun and sky rays end at the sky");
            room.setSky(sky(256));
            require(!room.reachesSky({0, 0, 1}, {0, 0, 4096}), "A block below the sky still hides it");
        }

        // Probes hold only light from surfaces (the engine adds the sky): mean x probeBounce, and
        // probeLinear times the direction-weighted mean, pointing at the lit floor.
        {
            const Occluders floor({box({-512, -512, -16}, {512, 512, 0})});
            RadianceGrid lit(32);
            for (double x = -496; x < 512; x += 16)
                for (double y = -496; y < 512; y += 16) lit.add({x, y, 0}, {0, 0, 1}, {2, 1, 0}, {.5, .5, .5});
            Options gather = options;
            gather.bounceSamples = 32;
            gather.bounceDistance = 4096;
            const auto low = bakeProbes({{0, 0, 8}}, {}, {5, 5, 5}, floor, gather, &lit);
            const auto& v = low[0].values;
            // Nearly a full lower hemisphere of radiance (2, 1, 0): mean half, z moment -1/4.
            require(near(v[3] / 8192.0, 2 * 0.5 * gather.probeBounce, 0.03), "Probe average is the bounced light");
            require(near(v[2] / 8192.0, -2 * 0.25 * gather.probeLinear * gather.probeBounce, 0.05), "Probe linear part points at the floor");
            require(near(v[7] * 2, v[3], 2) && v[11] == 0, "Probe colour follows the surfaces, not the sky");

            // By default bounce rays cross the whole map: from 3000 units up the floor still shows.
            gather.bounceDistance = Options{}.bounceDistance;
            const auto high = bakeProbes({{0, 0, 3000}}, {}, {5, 5, 5}, floor, gather, &lit);
            require(high[0].values[3] > 0, "Bounce rays reach past 2048 units");
        }

        // "_pbr_falloff": the pixel shader's windowed inverse square, with the record's x100000.
        {
            Light pbr;
            pbr.pbrFalloff = true;
            pbr.zeroDistance = 400;
            require(near(falloff(pbr, 100), 100000 * std::pow(1 - 1.0 / 256, 2) / 10001, 1e-6), "PBR falloff at 100 units");
            require(falloff(pbr, 399) < 0.001 && falloff(pbr, 400) == 0, "PBR falloff reaches zero at the radius");
        }

        // KD tree: every probe referenced once, leaves of at most eight, cuts separate children.
        std::vector<V3> cloud;
        for (int i = 0; i < 300; ++i)
            cloud.push_back({double((i * 37) % 101), double((i * 59) % 89), double((i * 13) % 17)});
        const ProbeTree tree = buildProbeTree(cloud);
        std::vector<int> seen(cloud.size(), 0);
        for (const auto& ref : tree.references) seen.at(ref.probe)++;
        require(std::all_of(seen.begin(), seen.end(), [](int n) { return n == 1; }), "Each probe referenced once");
        std::function<void(std::uint32_t, std::vector<std::uint32_t>&)> collect = [&](std::uint32_t node, std::vector<std::uint32_t>& out) {
            const auto& n = tree.nodes.at(node);
            if ((n[0] & 3) == 3) {
                require(n[1] >= 1 && n[1] <= 8, "Leaf size");
                for (std::uint32_t i = 0; i < n[1]; ++i) out.push_back((n[0] >> 2) + i);
                return;
            }
            std::vector<std::uint32_t> left, right;
            collect(n[0] >> 2, left);
            collect((n[0] >> 2) + 1, right);
            float cut;
            std::memcpy(&cut, &n[1], 4);
            auto axisOf = [&](std::uint32_t r) {
                const auto& ref = tree.references[r];
                return (n[0] & 3) == 0 ? ref.x : (n[0] & 3) == 1 ? ref.y : ref.z;
            };
            for (auto r : left) require(axisOf(r) <= cut, "Left subtree lies below the cut");
            for (auto r : right) require(axisOf(r) >= cut, "Right subtree lies above the cut");
            out.insert(out.end(), left.begin(), left.end());
            out.insert(out.end(), right.begin(), right.end());
        };
        std::vector<std::uint32_t> all;
        collect(0, all);
        require(all.size() == cloud.size(), "Tree covers every reference");
        // With a margin the references' box reaches past the cloud; the far ones reuse real probes.
        const ProbeTree wide = buildProbeTree(cloud, 1024);
        require(wide.references.size() == cloud.size() + 2, "Two references beyond the cloud");
        float low = 0, high = 0;
        std::uint32_t top = 0;
        for (const auto& ref : wide.references) {
            require(ref.probe < cloud.size(), "Far references reuse real probes");
            low = std::min({low, ref.x, ref.y, ref.z});
            if (ref.z > high) { high = ref.z; top = ref.probe; }
        }
        require(low == -1024 && high == 1040 && cloud[top].z == 16, "The box grows by the margin, the highest probe stays on top");

        // Drawn models: a 2x2 sheet whose texture is solid only at u < 0.5, scaled and turned.
        {
            auto sheet = std::make_shared<TriangleMesh>();
            const int leaf = sheet->addCutout({2, 1, {1, 0}});
            const V3 a[3] = {{0, 0, 0}, {2, 0, 0}, {2, 2, 0}}, b[3] = {{0, 0, 0}, {2, 2, 0}, {0, 2, 0}};
            const double ua[3][2] = {{0, 0}, {1, 0}, {1, 1}}, ub[3][2] = {{0, 0}, {1, 1}, {0, 1}};
            sheet->add(a, ua, leaf);
            sheet->add(b, ub, leaf);
            sheet->finish();
            // Model x runs along world y, y along -x, all ten times larger.
            const V3 axes[3] = {{0, 10, 0}, {-10, 0, 0}, {0, 0, 10}};
            Brush hull = box({-20, 0, 40}, {0, 20, 60});
            hull.standIn = true;
            Occluders scene({hull});
            require(!scene.blocked({-10, 5, 0}, {-10, 5, 100}), "A stand-in brush blocks no light");
            require(scene.inside({-10, 10, 50}), "A stand-in brush is still solid");
            scene.addModels({MeshInstance(sheet, {0, 0, 50}, axes)});
            require(scene.blocked({-10, 5, 0}, {-10, 5, 100}), "The solid half of the sheet blocks");
            require(scene.blocked({-10, 5, 100}, {-10, 5, 0}), "It blocks from the other side too");
            require(!scene.blocked({-10, 15, 0}, {-10, 15, 100}), "The hole lets light through");
            require(!scene.blocked({-10, 25, 0}, {-10, 25, 100}), "Beside the sheet is open");
            require(!scene.blocked({-10, 5, 0}, {-10, 5, 49}), "A segment that ends before the sheet is open");
            require(!scene.blocked({-10, 5, 50}, {-10, 5, 100}), "A ray that starts on the sheet leaves it");
            // Below a ceiling, a gather ray that a drawn model stops brings nothing.
            const auto rays = [&](V3 from) {
                Occluders room({box({-100, -100, 100}, {100, 100, 110})});
                room.addModels({MeshInstance(sheet, {0, 0, 50}, axes)});
                int found = 0;
                gatherRays(from, {0, 0, 1}, room, 64, 1000, 1, false, [&](int, V3, V3) { ++found; });
                return found;
            };
            require(rays({-10, 5, 49.5}) < 10 && rays({-10, 5, 51}) > 30, "A drawn model stops bounced light");
            const std::vector<int> own{~0};
            require(!scene.blocked({-10, 5, 0}, {-10, 5, 100}, &own), "A model can be ignored");
        }

        std::cout << "Lightmap bake tests passed\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
