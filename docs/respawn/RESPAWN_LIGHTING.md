# Respawn lighting research and tools

For Titanfall 2, `remap` now bakes lightmaps whenever a map places light
entities (see [Compiler bake](#compiler-bake-titanfall-2)). The output matches the
retail layout and passes structural checks. It also writes character light
probes, one diffuse bounce into SKY A, and CSM shadow meshes, and baked maps
play in Northstar. Titanfall 1 shares the bake (see
[RESPAWN_TF1_LUMPS.md](RESPAWN_TF1_LUMPS.md)). Maps without lights, and the Apex
writer, still emit placeholder records with atlas index `-1`.

On 24 November 2026 a freshly rebuilt compiler (`remap.exe` SHA-256
`6daec3b2309802af6ecfd17d2635a8a7e693b07d59325094c2dd1fcebf81ff94`) produced a
roof/sun/realtime-light fixture and a separate one-light-class-per-room fixture
with an unlit control. Both loaded, rendered, traced and shut down cleanly in the
isolated Northstar harness profile; every supported local-light class rendered
above the zero-ambient control. The captured evidence and its limits are recorded
in [SOW_TF2.md](SOW_TF2.md); these are native load/render checks, not shader-level
channel validation or brightness parity.

The later one-hash integration build
(`b0a8064905996b3b2790cee1df12fcf59aae212c9fc6b66301d6ca2370098110`) passed the
full compiler suite and replayed those three TF2 fixtures with identical lump
payload hashes; only BSP header timestamps differ. That is compiler-output
evidence, not a new native session. The native captures above remain bound to
`6daec3b2…`.

## Attribution

Binary schema facts were checked against **snake-biscuits/bsp_tool** commit
`655627ea8704353ac14bd753df8ca05c15838eda`:

- `bsp_tool/branches/respawn/titanfall.py`: lightmap headers, lit vertices,
  material-sort linkage and original Titanfall world lights.
- `bsp_tool/branches/respawn/titanfall2.py`: v2/v3 world lights and RTL pages;
  the original research credits RoyalBlue and other contributors in that source.
- `bsp_tool/lightmaps/titanfall.py` and `titanfall2.py`: stored atlas-plane layouts.

The upstream repository is GPL-3.0. It is an ignored local research checkout,
not imported or distributed by these tools. The implementation here is original
GPL-2.0-or-later code using documented binary facts; no upstream implementation
was copied. The existing NetRadiant lighting infrastructure remains credited by
its original source notices. Local map archives were read through the pinned
`pg9182/tf2vpk` tool already credited in [RESPAWN_SOURCES.md](RESPAWN_SOURCES.md).
No retail map assets are added to the repository or distributed in the tools.

The SKY A/B encoding and the light-probe layout follow the
[apex-to-titanfall-2](https://github.com/taskinoz/apex-to-titanfall-2) converter
(commit `89fbcaa`): its `LIGHTING.md`, `CHARACTER_LIGHTING.md`,
`bake_phase_lighting.cpp`, `apply_baked_lighting.py` and
`build_character_lighting.py`. That project reverse-engineered the shipped world
pixel shader and the engine's probe loader, and checked its Phase Runner bake in
the game client. MRVN-Radiant reimplements the documented encodings; no
converter code is copied, and no retail probe data is reused.

## Findings checked against local maps

Additional conversion-project observations from Gravemind are recorded with
document revisions and verification scope in [RESPAWN_GRAVEMIND.md](RESPAWN_GRAVEMIND.md).
They provide candidate SKY encoding, RTL hardware-light remapping and character
probe/menu-stage behavior. These shader semantics have not yet been independently
validated by the MRVN-Radiant lighting tools; raw atlas previews remain raw.

`LIGHTMAP_HEADERS` is lump 83, record version 1, with 8-byte `uint32 type,
uint16 width, uint16 height` records. The tested R2 headers all have type 1.
Material sorts store a signed lightmap-header index, with `-1` meaning no atlas.
Lit flat/bump vertices contain a two-float lightmap UV and another two-float
step field. Channel names below describe byte planes, not shader semantics.

| Map / representation | Pages | SKY bytes | RTL bytes | Observed layout |
| --- | ---: | ---: | ---: | --- |
| TF2 Coliseum, effective external | 2 | 1,572,864 | 1,572,864 | SKY 8, RTL 8 bytes/header texel |
| TF2 Coliseum, embedded | 2 | 1,572,864 | 1,769,472 | SKY 8, RTL 9 bytes/header texel |
| TF2 Glitch, effective external | 3 | 25,165,824 | 25,165,824 | SKY 8, RTL 8 bytes/header texel |
| TF2 Glitch, embedded | 3 | 25,165,824 | 28,311,552 | SKY 8, RTL 9 bytes/header texel |
| TF1 Angel City, effective | 6 | 38,797,312 | 19,398,656 | SKY 8, RTL 4 bytes/header texel |
| E1M1 0.2.0 compiler output | 1 | 524,288 | 0 | Missing RTL data, no atlas-bound material sorts |

The observed R2 SKY layout is A/B, each `width*height*4` bytes. Embedded RTL
is A/B at full dimensions followed by C at half width and half height. Effective
default RTL sidecars have only A/B. Byte totals and dimensions match independently
in both retail R2 maps. These observations do not establish whether planes store
irradiance, direction, masks, RGB exponents, or other shader-specific information.
Alpha must not be assumed to mean transparency. The PNG exports make RGB opaque
and provide a separate alpha visualization, retaining exact raw `.rgba` bytes.

Coliseum has 12 v3 world lights; Glitch has 459. R2 v3 records are 112 bytes,
v2 records 108 bytes, and the original v1 format is 100 bytes. The inspector
decodes origin, intensity, direction, shadow offset, type/style, spotlight
parameters, radius, attenuation, flags and references without discarding the
unknown tail. The writer presently supports explicit **v3 point lights only**.
Brightness calibration and runtime flags remain experimental.

The compiler's E1M1 bump UV range was `[-192,192]`, while Coliseum and Angel City
UV ranges are inside `(0,1)`. The old inactive packing helper also had integer
division setting its scale to zero, edited a mesh copy, and appended row-vector
elements while retaining references into that vector. It has been replaced with
a bounded, tested shelf packer that rejects oversized/nonfinite rectangles,
reserves gutters and updates mesh references. **The native packing call stays
disabled until atlas emission and material-sort references are integrated**;
this change alone does not activate native lighting.

## Inspection and exact plane export

Python 3.10+, standard library only. Paths below are examples from this checkout.
Outputs must be new paths; retail inputs are read-only.

```powershell
python tools/respawn/lighting.py inspect .local/respawn/samples/tf2-coliseum/maps/mp_coliseum.bsp --export .local/respawn/lighting-research/coliseum --json .local/respawn/lighting-research/coliseum.json
python tools/respawn/lighting.py inspect .local/respawn/samples/tf2-coliseum/maps/mp_coliseum.bsp --embedded --json .local/respawn/lighting-research/coliseum-embedded.json
```

The default uses default external-lump overrides, matching the existing reader.
`--embedded` inspects internal payloads for comparison. Client-specific variants
are not selected. Typed support is gated to little-endian BSP v29/v37 and known
record versions. Apex formats are deliberately rejected until season-specific
lighting layouts are established. Reports expose missing planes, partial records,
invalid atlas references, sizes, hashes, UV ranges and raw channel ranges.

## Offline reference bake

```powershell
python tools/respawn/bake_direct.py .local/respawn/northstar-e1m1-0.2.0/compile/mp_quake_e1m1.bsp --quake-map .local/respawn/map-trials/e1m1-tf2/e1m1.map --output .local/respawn/lighting-research/e1m1-direct
```

Alternatively use `--lights authored-lights.json`. Each light supplies `origin`,
linear RGB `intensity`, positive `radius`, and optional nonnegative attenuation
`[constant, linear, quadratic]` (not all zero). The evaluator uses Lambert cosine
and `1/(constant+linear*d+quadratic*d*d)`, with a 0.25-unit normal offset for rays.
Occlusion uses a bounds hierarchy and exact convex-brush clipping, including
non-axial planes. All collision brushes are opaque occluders; glass and liquid
behavior are not modeled. Only a single static world model is accepted.

The E1M1 run converted 198 Quake point lights and baked 22,291 unique position /
normal samples over 13,738 triangles, with 31,419 visible and 147,960 blocked
rays. Runtime was approximately 30 seconds on this workstation. Outputs:

- `samples.csv`: linear RGB reference samples and visible/blocked ray counts.
- `direct.gltf` / `direct.bin`: geometry with diagnostic vertex colours, using
  `KHR_materials_unlit` so viewer illumination does not alter the reference.
- `lights.json`: explicit experimental Quake-to-tool conversion.
- `bake.json`: parameters, counts and limitations.

This is a vertex-sampled direct-light reference, **not a lightmap atlas bake**.
Large triangles interpolate coarsely. There is no GI, sky transport, material
albedo, spot/area lighting, dynamic-object shadowing, probes, or runtime CSM.
Quake brightness normalization and the diagnostic Reinhard display curve are
explicit experimental choices, not engine-calibrated conversions.

## Authored world-light records

```powershell
python tools/respawn/lighting.py write-lights .local/respawn/northstar-e1m1-0.2.0/compile/mp_quake_e1m1.bsp .local/respawn/lighting-research/e1m1-direct/lights.json .local/respawn/lighting-research/e1m1-authored-lights.bsp
```

The append-only writer preserves offsets and every unrelated lump, including
absolute GAME_LUMP offsets. It refuses external-sidecar inputs, existing outputs,
wrong BSP versions and invalid light parameters. It replaces WORLD_LIGHTS with
v3 point records and clears obsolete world-light parent information. This does
not build the page/light, probe, shadow or realtime-mask relationships needed by
a complete runtime lighting pipeline. The resulting file is an engine experiment.

## Controlled shader-plane probes

```powershell
python tools/respawn/lighting.py write-atlas-probe .local/respawn/northstar-e1m1-0.2.0/compile/mp_quake_e1m1.bsp .local/respawn/lighting-research/e1m1-probe-sky-a.bsp --plane sky-a --rgba 128 128 128 255
```

Planes are `sky-a`, `sky-b`, `rtl-a`, `rtl-b`, `rtl-c`. The writer fills one plane
with the chosen raw bytes, zeros the others, emits a type-1 header and full R2
internal plane sizes, binds lit material sorts to header 0, and makes all lit
vertices sample its centre. It emits an all-`-1` RTL light-index page. It refuses
already atlas-bound inputs and mixed lit/unlit sorts. This is a uniform calibration
probe, **not UV unwrapping or spatial lighting**. Geometry and collision stay intact.
Engine behavior has not been tested; the same size alone does not prove encoding.

For an engine experiment, rebuild a complete Northstar test package with the
chosen candidate BSP and matching entity partitions, keeping its loose and VPK
members identical. Restart between tests; record byte values, plane, screenshot,
console debug settings, Northstar log, BSP hash and frame conditions. First
compare zero planes against single RGB/alpha changes. Do not interpret a white
or dark screen as a successful bake. No installed mod is changed by these tools.

## Compiler bake (Titanfall 2)

Implemented in `tools/remap/source/respawn/lightbake.h` (tested by
`tools/respawn/lightbake_tests.cpp`) and `titanfall2/titanfall2_lighting.cpp`.

### Plane semantics measured from retail Coliseum and Glitch

- **RTL A:** four 6-bit slots, then the RTL page number in the top byte. Slot 63
  is unused. Texels without realtime lights are `0xffffffff`. Coliseum uses only
  `0x00ffffc0` and `0x00ffffc1`.
- **RTL B:** channel *N* is the shadow visibility for slot *N*. The average
  visibility of used slots is 207–235.
- **RTL pages (0x7A):** 63 int16 hardware-light indices, with unused entries
  zero-filled. Hardware indices count world lights excluding type 5 (ambient).
  Coliseum's slot 0 is hardware light 0, its gameplay sun.
- **Which lights get slots:** retail flags are key bit fields
  (`analyze_rtl.py`, 2,297/2,298 records across six maps): 4 legacy falloff or
  32 `_pbr_falloff 1`, +8 realtime, +16 when `realtime_shadows` is 0 or absent,
  +64 when it is 2. Suns are 24. Every realtime local light can take an RTL
  slot; baked lights (no +8) never do. `"shadow" "0"` no longer removes slots
  or changes flags.
- **RTL C:** nearly all zero in retail and written as zero here.
- **SKY B:** alpha is 255 on every charted TF2 retail texel; TF1 instead stores
  baked sun occlusion there (0 sunlit, 255 blocked or facing away). The converter's shader
  analysis identifies RGB as a world-space bent sky vector. The shader applies
  the ambient world light through it, so the vector's length carries sky
  visibility. Retail's mean length of about 0.78 is consistent with this.
- **SKY A:** small values, with a decoded p95 of about 0.03–0.07, warm-tinted
  under a cool sky ambient. Retail probably includes bounce lighting here. The
  converter's client-checked bake writes only a small fill.
- **Tangents:** bump-lit (0x49) and tangent-space unlit (0x4A) vertices store
  the vertex-normal index of a unit tangent along +dP/du, with the normal
  removed. Bit 31 is set when cross(normal, tangent) points against +dP/dv. The
  second word is 0. Coliseum agrees on 100% of checked triangles and Glitch on
  99.3%. Apex Season 3 keeps the first word only, with the same meaning
  ([notes](RESPAWN_APEX_S3.md#vertex-colour-and-tangents-27-december-2026)).
- **Light probes:** the layout is given in `lightbake.h`. Retail values are
  directional ambient with W around 0.004–0.035 (p95 0.13), sun visibility as a
  0–1 fraction, weights that are 255 on 99.4% of references, and small hardware
  light indices. About 70% of references are baked local lights. The
  parent record (0x04) is (first probe, probe count, first reference, reference
  count, tree nodes); Glitch's 16,183 + 32,085 probes match its probe lump size.

### World lights from `*_env.ent` keys

- **Intensity:** `(channel/255)^2.2 * brightness/255`, from `_light` /
  `_ambient` "R G B brightness". This matches every Coliseum record checked.
- **Attenuation:** the quadratic through (0, 1),
  (`_fifty_percent_distance`, 0.5) and (`_zero_percent_distance`, 0). For
  example, 300/90 gives `[1, -0.006508, 1.06e-5]`, as stored. Radius is the zero
  distance.
- **Direction:** pitch from `pitch` (or `-angles[0]`) and yaw from `angles[1]`,
  giving `(cos p cos y, cos p sin y, sin p)`. Spot `stopdot`/`stopdot2` are the
  cosines of `_inner_cone`/`_cone`.
- **Order:** ambient (5), suns (3), spots (2), points (1).
- **LEVEL_INFO:** the writer copies the last sun record's normal into
  `unk2`, matching the sampled retail maps; a map with no sun keeps the
  placeholder.
- **Brightness in practice:** Glitch's short-range realtime points use
  `_light "255 175 94 5100"`, which gives intensity 20 over 150 units. Even so,
  E1M1's 199 closely spaced Quake lights at a ×10 scale overexposed the whole map
  in-game. Quake-style `"light"` values are therefore used unscaled (about 0.8
  for 200), which gives Quake-like pools of light (harness captures, 12
  October). A worldspawn `_lightscale` key multiplies every point and spot
  light. The earlier "flat" report came from the old 0.2.1 build, which had no
  baked lights.
- **Last three floats (v3, +100):** `_emitter_radius`, 0, `_specular_intensity`
  for every point and spot light; 0 for environment lights. About 29,000 lights on
  the 36 retail maps match their keys (one differs on Relic;
  `lighting-survey/wl_keys.py`, `results/wl_keys.txt`). The shader's hardware-light
  record carries the same values (`emitterRadius`, `specularIntensity`). remap wrote
  1 for every spot until 19 December 2026, where retail spots mostly use 0.05-0.5;
  without the key, spots still get 1 and points 0.
- **`_pbr_falloff 1`:** these lights store intensity ×100000. The writer emits
  that scale and flag 32 (baked), 40, 56 or 104 as appropriate, after applying
  `_lightscale` to the underlying intensity.

### What the compiler does

1. Brush faces and patches are unwrapped at 16 units per texel. Patches use
   their row and column arc length. Islands are packed tallest first into
   1024² shelf pages with a 2-texel gutter. Islands larger than a page are
   cut on a page-sized grid in lightmap space, each tile its own mesh at full
   resolution (cuts add vertices where grid lines cross the island's edges);
   they used to be shrunk as a whole. Page sizes are rounded up to powers of two, as retail pages are.
2. Lit material sorts point at their page, and vertex UVs are normalised to it.
3. In each chart, the four realtime lights with the highest contribution ×
   visibility get slots, one channel for the whole chart; the rest are baked into SKY A. A sun keeps its slot only where it reaches the texel or one
   of its eight neighbours in the same chart, as retail does (TF2 only; see
   [Sun slots and prop shadows](#sun-slots-and-prop-shadows-20-december-2026)).
   Lights behind walls give up their slot. In TF2 and Apex each chart gets one RTL page
   holding at most 63 lights. TF1 has no pages: its texels hold hardware light indices.
4. Shadow masks, and static (`realtime 0`) lights, average four sub-texel
   rays against opaque, non-sky world brushes and, in TF1 and TF2, the collision models of
   static props not flagged `0x10` (see
   [What static props shadow](#what-static-props-shadow-in-retail-20-december-2026-later)).
   Sun and sky rays end at the first sky surface ([why](#sun-rays-end-at-the-sky-28-december-2026)). A texel whose ray origin is inside a brush is first moved
   within its footprint; if it stays buried it copies a visible texel of its
   chart (see [Bake quality](#bake-quality-18-november-2026)).
5. SKY B is the bent sky direction × ∛(sky visibility), using 16
   cosine-weighted rays (`_skysamples`) against the world alone (static props do not
   shadow retail's sky visibility), smoothed within the chart. SKY A holds static
   lights and bounced light, in
   [sRGB](#sky-a-is-srgb-encoded-24-december-2026-later). It has no sky term;
   `_ambientscale` (default 0) adds a flat one.
6. Character probes sit where characters stand, plus a coarse grid for open
   air. Retail probe sets are adaptive (neighbours a median 56–58 units apart in
   Glitch and Angel City, 128 in Coliseum; a quarter within about 60 units of the
   floor; almost none share an xy column; Glitch has 73,760). Over every
   upward-facing lit triangle, a world-aligned 64-unit lattice plus the
   triangle's centre get probes 24 and 72 units above the surface, unless inside
   a brush or under a lower ceiling. The coarse 256 × 256 × 128 grid fills open
   air. Each set's spacing grows past 65,536 probes. E1M1 went from 1,180 to
   6,824 probes (25% within 24 units of the floor, median 56; neighbours a
   median 48 apart) and still loads in Northstar. In third person
   (`thirdperson`, with cheats), the TF1 E1M1 build in TFO showed the character
   nearly black at two of four positions with grid probes and lit like its
   surroundings with walkable probes; TF2 in Northstar looked alike with both.
   `tfo_harness.py` takes `"view_commands": ["thirdperson"]` for this. Each
   probe gets directional ambient, a bent sky vector, sun visibility (0 or 1) from
   one ray, and the strongest four local lights with one clear ray (realtime or baked,
   at weight 255 as in retail). A KD tree with leaves
   of at most 8 indexes them; the optional probe BSP accelerator (0x06/0x07) is
   left empty, since the converter found the engine falls back to the KD tree.
7. Quake/Valve 220 brush faces (the editor's `quake3` brush type) now get their
   texture UVs from st vectors. Previously every brush face had zero UVs. Bump
   and TS-unlit vertices get tangents.

**Light environments and the menu stage.** Surfaces bake against environment 0.
How the menu stage is lit:
- **Environment index:** `light_environment` entities carry
  `"lightEnvironmentIndex" "*N"`.
- **Stage probes:** a `light_environment_volume` (convex
  `*trigger_brush_B_plane_P` planes relative to its origin) that contains
  `info_target_clientside` menu anchors gets a probe grid around them
  (±128 × ±128, 0–192, 64-unit spacing). Those probes use that environment's sun
  and ambient plus nearby realtime lights.
- **Coliseum's rig:** this mirrors retail Coliseum. Its stage probes see the menu
  sun and link several menu spotlights at weight 255.
- **Spotlight flags:** flags come from entity keys, not `"shadow"`: 4 legacy
  falloff or 32 PBR, +8 realtime, +16 when `realtime_shadows` is 0 or absent,
  +64 when it is 2. All realtime lights can take RTL slots and be linked from
  probes; baked lights are probe-only.
- **PBR lights:** `_pbr_falloff 1` records store intensity ×100000 after
  `_lightscale`.
- **Entity routing:** Titanfall 2 entities now go through `Titanfall2::EmitEntity`,
  which writes lights and environments to `_env.ent`, as retail does. Previously
  they all went into the BSP entity lump through the Titanfall 1 router.

### Verification so far

- **Lit regression fixture** (`compiler_regression.py`): world-light
  order/flags, plane sizes and page binding are correct. The roof's sun shadow
  falls on the correct side and reaches past the roof edge. Realtime point and
  spot lights get slots, the static light lands in SKY A, and the roof reduces
  sky ambient. Probe lumps are consistent, probes link to the nearby realtime
  light (never the static one), and probe sun visibility follows the roof.
  Compiled tangents follow the retail direction and handedness convention.
- **TF2 alpha-shadow and environment-volume regressions**
  (`compiler_regression.py`): an opaque caster and an alpha-tested caster emit
  separate opaque/alpha shadow meshes while the compile-only sky shell stays
  out of both streams. A two-environment fixture gives the stage and gameplay
  disjoint local-light probe links and empty stage shadow-mesh ranges. Native
  1.31.13 harness runs loaded both maps cleanly; the environment-volume run
  showed a clear warm/cool player-colour split, while the alpha run's shadow
  contrast stayed near the capture noise floor. See
  `.local/respawn/tf2-alpha-shadow-20261124/native-run/native-evidence.json` and
  `.local/respawn/tf2-env-volume-20261124/native-run/native-evidence.json`.
- **Quake E1M1** (198 lights): one 1024² page and 8 RTL pages. Bake time is
  about 0.3 s. Mask averages are 224–236. Lit vs unlit agrees with the
  independent Python vertex reference on 82.6% of vertices; that reference used
  a longer, different falloff. The structural inspector and record validator
  report no issues.

### Shadow environments (0x05) and shadow meshes

Retail Coliseum has one 36-byte `SHADOW_ENVIRONMENTS` record per light
environment: `[first, last)` CSM AABB nodes, CSM object references and shadow
meshes, then that environment's sun normal. Coliseum has two empty CSM roots
(min = +FLT_MAX, max = −FLT_MAX). The compiler writes the same layout:
- **Gameplay (environment 0)** owns the shadow meshes. These are position-only
  copies of the world model's opaque meshes, with mesh-local uint16 indices.
- **Other environments** own none.

Sky meshes never cast these shadows. Ported sky domes can have the compiler's
`sky` flag without the runtime sky surface flag; they remain visible but are
excluded from the shadow meshes. Otherwise the dome can cast a hard shadow
across the playable map, as seen on Surf Beginner.

Without these records, the menu stage's characters cast shadows into gameplay
in-game. That was not fixed by moving the stage.

For Titanfall 1 and Titanfall Online (v29), mark cutout casters with
`$compileflag alphashadow`. The compiler emits a separate UV-bearing shadow
stream. (It also set 0x800, then read as an alpha-test bit; it is the `$bumpmap` bit, TF1-02.) If no
preview image is available, expose the native material and its `$basetexture`
under the compiler's mounted `materials/` tree (VMT and VTF, including any
VMT Patch includes). The compiler reads the VTF dimensions to scale the UVs
and populate texture metadata. It does not decode VTF alpha for baked lighting
or package the assets for the runtime.

### Bounce lighting

SKY A now includes one diffuse bounce:
1. Each texel's direct irradiance is recorded: realtime lights and the sun
   (scaled by their baked shadow masks), static lights and sky ambient times sky
   visibility.
2. Outgoing radiance (albedo × direct irradiance) is splatted into a sparse
   32-unit grid. Each cell has six bins by surface facing, so a gather reads the
   side of a thin wall it actually hit.
3. Each texel casts 16 cosine-weighted rays to the first brush hit and averages
   the radiance stored there.

Albedo is the shader's average texture colour, linearised and clamped to
0.02–0.9. Probes gather the same grid over the full sphere. The bounce scale
defaulted to 3, which brought E1M1's SKY A (median 0.0032 → 0.0215, p90 0.0069 → 0.057) into
retail Coliseum's range; that target was a misreading, and the default is now 1
(see the Stacks rebake below). Worldspawn `_bouncescale` overrides it, and 0 turns
bounce off. Harness captures show darker walls lifted: in the `start-back` view,
near-black pixels dropped from 43% to 36%.

### Bake quality (18 November 2026)

Released custom maps showed harsh, splotchy lighting. Ray counts were not the
cause: the Minecraft and Source port builders already use 128–256 sky rays.
Decoding the released atlases found three defects, now fixed:

- **Buried texels.** CSG keeps partly buried faces whole, so texels under a
  touching brush started their rays inside it and baked black. Bilinear
  filtering bled that onto the visible face, giving regular dark dots and
  dark seams at wall feet. Such texels are now nudged within their footprint
  or, if fully buried, copy every plane from a visible texel of their chart.
  They are left out of the bounce grid.
- **Speckle.** Sky visibility and bounce came from 16 rays per texel with no
  filtering. Both are now smoothed with a tent filter that only averages
  texels of the same chart facing within ~25°: 3×3 for sky (`_skyfilter`),
  5×5 for bounce (`_bouncefilter`); 0 turns either off. Shadow masks and
  direct light are not filtered.
- **Stair-stepped static-light shadows.** Static lights used one ray from the
  texel centre; they now use the four sub-texel rays of realtime masks.

Uma, same map and settings: the 90th percentile of the neighbour-to-neighbour
change in sky visibility fell from 1.00 (a full on/off jump) to 0.15; retail
Glitch, Angel City, Relic and Coliseum range 0.08–0.55. Bake time went from
49.8 to 52.2 s. New worldspawn keys: `_ambientscale`, `_bouncesamples`,
`_skyfilter`, `_bouncefilter`.

**Fill level (superseded 24 December 2026: the default is now 0).** The 0.04 fill was calibrated on
Coliseum, which is the dim outlier in retail. Decoded SKY A medians: Coliseum
0.014, Angel City 0.082, Relic 0.054, Glitch 0.176, Colony 0.169. Released
ports sit at 0.013–0.030, and the Minecraft ports also turn bounce off, so
shade gets a much dimmer fill than in most retail maps. Raising
`_ambientscale` or `_bouncescale` per map is supported. The default is
unchanged until in-game captures confirm the right level.

**TF1 SKY A is sRGB, not linear.** r3muxd's contributed R1 patch encodes SKY A RGB as
sRGB. This section used to reject that by comparing map medians. The patch was right, for
TF1, TF2 and Apex: see [the proof](#sky-a-is-srgb-encoded-24-december-2026-later).

**TF1 texture reflectivity** is now written. Retail v29 TEXTURE_DATA stores
each texture's mean linear colour (431 of 433 Angel City records are nonzero),
while v37 leaves it zero. Missing textures keep zero. This follows r3muxd's R1
patch.

**The rest of that patch is not merged.** It was written against an
unpublished tree, and four files fail to apply even to upstream `main`. Its
R1 lighting, tricoll, physics and visibility code duplicates this branch's.
It also stops with an error on `light_environment`, `prop_static`, styled or
targeted lights, lit-bump materials and rotated brush models, which every
custom map uses. Two smaller pieces were taken: the reflectivity above, and
checked `fseek`/`fclose` results in the BSP writers, so a failed flush on a
full disk is now an error rather than a silently truncated file.

### Hidden brush faces

Respawn writers emit brush faces directly, so `respawn/csg.h` removes faces
hidden by other solid, visible, non-translucent brushes:
- faces lying entirely inside another brush, or flush against it facing in, are
  removed;
- coplanar faces facing the same way, which z-fight, are trimmed, and the later
  brush keeps the shared area;
- partly buried faces are kept whole, because depth testing hides the buried
  part and trimming would only fragment them.

In E1M1 this removes 2,238 faces and trims 272, cutting it from 13,610 to
10,898 triangles. It also fixed the z-fighting light fixture.

Bevel sides have no `side.plane` (it stays zeroed); occluders must read
`mapplanes[side.planenum]`. With zero-normal planes every point counted as "on
the plane", so whole faces came back as extra fragments, drawing up to three
copies of a face (492 duplicated triangles in E1M1, fixed in a2a3533).

### Index padding

The runtime reads world triangles in pairs. Retail six-aligns every mesh and
follows each odd-sized one with a degenerate triangle (Angel City: all 1,097 odd
meshes). Without that, a grenade's decal projection read the next mesh's indices
and crashed at `engine.dll+0xae8d3`, the address apex-to-titanfall-2 also
recorded. `validate_records.py` now enforces the rule.

## Rebake against retail (Coliseum, 3 December 2026)

remap recompiled retail `mp_coliseum` from its recovered scene (`decompile_bsp.py
compile`: same 10,992 render triangles, collision and props) and rebaked the light. Both
it and the byte-identical retail BSP loaded in Northstar 1.31.10 as new levels with the
same mod layout (Coliseum's paks aliased, its VPK models copied loose; local only), and
were captured from the same overhead camera with exposure fixed at 1
(`compare_lighting.py`, sRGB mean absolute error, 0.02 limit):

| Region of the frame | Rebake vs retail BSP | Same BSP twice |
| --- | --- | --- |
| Top band | 0.0055 (luminance 0.2195 vs 0.2187) | 0.0020 |
| Bottom band | 0.0089 (0.1452 vs 0.1392) | 0.0015 |
| Left band | 0.0064 (0.1636 vs 0.1591) | 0.0018 |
| Centre, over a spawn point | 0.0210 | 0.0014 |

Sun- and sky-lit floor is within 0.4-4.3% of retail luminance. The centre differs in a
round patch around the spawn point under the camera, most likely the player standing
there; it is excluded rather than explained.

**Spot-lit menu stage.** The same two builds from five cameras in Coliseum's menu stage,
whose characters and titans are lit by its realtime spots and light environment: 0.003-0.019
error, luminance within 0.6%, less than each build's own change between two captures two
seconds apart (0.010-0.049; the stage animates and has drifting particles). No measurable
difference for spot-lit models (`spots-summary.json`, `spots-compare.png`, `capture_poses.py`,
`measure_spots.py`).

**Load the reference the same way.** The retail BSP loaded under a new name is 25% darker
than retail Coliseum loaded as `mp_coliseum` (luminance 0.173 vs 0.233 in the centre;
0.0475-0.0737 error), presumably per-level settings keyed to the name. Loading a loose
`mp_coliseum` from a mod crashed the NVIDIA driver while the client mounted Coliseum's own
VPK (`nvwgf2umx.dll`, materialsystem texture creation), so the comparison uses new names
for both. Evidence: `.local/respawn/four-gates-20261201/rebake-summary.json`,
`*-measurement.json`, `rebake-compare.png`; scripts `build_colrecomp_mod.py`,
`capture_mod.py` and `measure_recompiled.py` in `.local/respawn/flowstate-map/`.

## Rebake against retail (Stacks, 3 December 2026)

The same method on `mp_lf_stacks` (`recompile_retail.py`, `capture_parity.py`,
`measure_parity.py`; seven cameras, five looking down). Stacks is open to the sky and
crowded with props, so the sun dominates. Mean sRGB error per camera against the
byte-identical BSP, both under new names (repeat captures of either build: 0.001-0.006):

| Build | Error | Seen |
| --- | --- | --- |
| First rebake | 0.11-0.20 | no sun shadows, props unevenly lit |
| + gameplay environment | 0.14-0.27 | shadows appear; everything darker |
| + tool brushes nodraw | 0.22-0.33 | shadows match; far too bright |
| + placeholder albedo 0.5 (default bounce 3) | 0.19-0.34 | 1.5-4x retail luminance |
| `_bouncescale 0.2`, before the albedo fix | 0.05-0.11 | close; brighter specular |

**Gameplay environment.** remap took environment 0 as the playable map's: its ambient
filled the world, its sun was the realtime one and it owned the shadow meshes and CSM
tree. Nineteen of 23 retail TF2 MP maps number the menu stage *0 and play *1; only
Angel City, Black Water Canal and the two Coliseums put play at *0. In all 23, exactly
one environment has no `light_environment_volume`. remap now picks that one
(`GameplayEnvironment()`), and the regression case `tf2-env-menu-first` fails on the old
build. World-light order already matched retail.

**Tool brushes.** The decompiler wrote `toolsclip`, `toolsnodraw` and the other
collision-only materials as plain lit shaders, so their 301 brushes, including the
player-clip ceilings over the play space, shadowed the bake. The sun mask was 0 on 97%
of texels (retail: mean 194 of 255). They are now `$compileflag nodraw`. Recovered
render meshes still occlude as triangle prisms, and render and collision comparisons
are unchanged.

**Placeholder albedo.** Bounce albedo is the texture's average colour. A shader
without an image averaged the white placeholder (0.9 after clamping), which is every
material in a recovered scene. It now keeps the neutral 0.5, as the Apex baker does.

**Bounce strength (5 December).** (The SKY A figures here and in every section up to
24 December 2026 decode the colour as linear. It is
[sRGB](#sky-a-is-srgb-encoded-24-december-2026-later), so they are too high for retail.) RGBM,
rgb/255 × (1/64 + a/64), with each page storing plane A then plane B. The earlier
Coliseum figure (0.014) and the 26 November table were medians of *nonzero* texels:

| Retail map | Zero texels | Nonzero median | Charted mean |
| --- | --- | --- | --- |
| Coliseum | 87% | 0.014 | 0.003 |
| Fracture | 31% | 0.038 | 0.059 |
| Angel City | 15% | 0.049 | 0.073 |
| Colony | 21% | 0.169 | 0.311 |
| Stacks | 21% | 0.205 | 0.338 |

(Linear luminance. The older note gave Angel City 0.082; this extract reads 0.049.)
The bounce default of 3 was tuned against that Coliseum figure. The gather returns
irradiance in the units of the static lights already in SKY A, so the default is now 1,
as in the Apex baker. Stacks in game, frame luminance against retail per camera:

| `_bouncescale` | SKY A mean | Error | Luminance vs retail |
| --- | --- | --- | --- |
| 3 (old default) | 1.56 | 0.19-0.35 | 1.75-3.87x |
| 1 (new default) | 0.64 | 0.09-0.23 | 1.40-2.50x |
| 0.5 | 0.41 | 0.06-0.14 | 1.19-1.72x |
| 0 | 0.18 | 0.021-0.055 | 0.97-1.14x |

Bounce off matches retail best, although its SKY A is about half of retail's. So some
other term remap writes is brighter than retail's (the SKY B ambient or the sun), and
bounce cannot be tuned further until that is found. The rest of the difference is
brighter specular on floors and crates (cubemaps). Recovered scenes use albedo 0.5;
darker real textures would bounce less.

**Models are needed for the bake.** Stacks' 68 prop models live in its own VPK, which
remap does not read; Coliseum's come from `mp_common`. `extract_map_models.py` copies
them into the project's `assets/models/` for this local test. Most of the difference
above was not from props.

Evidence: `.local/respawn/parity/mp_lf_stacks/` (`capture-*`, `measure-*` per build;
`-b0`, `-b0.5`, `-b1` and `-albedo-b3` are the bounce series,
`variants/`), scripts in `.local/respawn/flowstate-map/` (`bake_variants.py` reports
SKY A per worldspawn setting).

## All 36 retail TF2 maps (5 December 2026)

Coliseum and Stacks are small, so every retail TF2 map was surveyed: 23 MP and 13 SP
(`.local/respawn/lighting-survey/`: `extract_all.py`, `survey.py`, `envrule.py`,
`summarize.py`; `summary.csv` has every column). SKY A is sampled on up to 120,000
charted texels per page; luminance is linear.

| Map | Pages | Sun / ambient (gameplay) | SKY A mean | Up / side / down | SKY B length | Texels with a sun slot |
| --- | --- | --- | --- | --- | --- | --- |
| mp_angel_city | 5 | 3.61 / 0.83 | 0.164 | 0.14 / 0.18 / 0.18 | 0.52 | 26% |
| mp_black_water_canal | 7 | 6.24 / 0.74 | 0.149 | 0.16 / 0.13 / 0.25 | 0.63 | 34% |
| mp_coliseum | 2 | 2.61 / 0.73 | 0.003 | 0.00 / 0.00 / 0.00 | 0.92 | 41% |
| mp_colony02 | 3 | 6.38 / 0.72 | 0.288 | 0.21 / 0.36 / 0.37 | 0.56 | 34% |
| mp_complex3 | 4 | 4.34 / 1.20 | 0.205 | 0.21 / 0.21 / 0.18 | 0.44 | 17% |
| mp_crashsite3 | 5 | 6.96 / 1.06 | 0.104 | 0.13 / 0.10 / 0.09 | 0.46 | 9% |
| mp_drydock | 6 | 4.76 / 0.82 | 0.131 | 0.14 / 0.13 / 0.10 | 0.55 | 24% |
| mp_eden | 5 | 5.50 / 0.94 | 0.247 | 0.30 / 0.27 / 0.12 | 0.64 | 25% |
| mp_forwardbase_kodai | 7 | 6.95 / 1.18 | 0.239 | 0.23 / 0.24 / 0.24 | 0.65 | 27% |
| mp_glitch | 3 | 2.76 / 0.80 | 0.302 | 0.28 / 0.32 / 0.28 | 0.65 | 31% |
| mp_grave | 4 | 7.35 / 0.68 | 0.124 | 0.10 / 0.14 / 0.17 | 0.62 | 32% |
| mp_homestead | 5 | 6.66 / 0.84 | 0.187 | 0.17 / 0.18 / 0.29 | 0.72 | 33% |
| mp_lf_deck | 3 | 5.68 / 1.16 | 0.196 | 0.18 / 0.19 / 0.24 | 0.39 | 21% |
| mp_lf_meadow | 3 | 4.06 / 1.28 | 0.109 | 0.10 / 0.13 / 0.09 | 0.55 | 20% |
| mp_lf_stacks | 2 | 4.06 / 1.56 | 0.337 | 0.41 / 0.29 / 0.33 | 0.57 | 26% |
| mp_lf_township | 3 | 5.50 / 1.16 | 0.138 | 0.13 / 0.14 / 0.16 | 0.45 | 15% |
| mp_lf_traffic | 2 | 5.50 / 0.87 | 0.294 | 0.31 / 0.28 / 0.27 | 0.60 | 22% |
| mp_lf_uma | 4 | 4.83 / 1.45 | 0.207 | 0.18 / 0.21 / 0.25 | 0.38 | 13% |
| mp_relic02 | 7 | 3.93 / 0.58 | 0.200 | 0.22 / 0.18 / 0.24 | 0.46 | 20% |
| mp_rise | 6 | 3.85 / 0.95 | 0.261 | 0.34 / 0.22 / 0.35 | 0.28 | 13% |
| mp_thaw | 2 | 4.92 / 1.51 | 0.285 | 0.24 / 0.30 / 0.32 | 0.47 | 24% |
| mp_wargames | 3 | 0.08 / 0.04 | 0.417 | 0.48 / 0.40 / 0.29 | 0.53 | 33% |
| sp_beacon | 9 | 5.21 / 1.46 | 0.209 | 0.25 / 0.19 / 0.22 | 0.50 | 16% |
| sp_beacon_spoke0 | 12 | 8.38 / 0.34 | 0.105 | 0.13 / 0.11 / 0.07 | 0.19 | 5% |
| sp_boomtown | 11 | 4.98 / 0.00 | 0.236 | 0.39 / 0.19 / 0.27 | 0.20 | 13% |
| sp_boomtown_end | 11 | 4.92 / 0.33 | 0.117 | 0.23 / 0.08 / 0.09 | 0.23 | 6% |
| sp_boomtown_start | 6 | 3.98 / 1.64 | 0.188 | 0.39 / 0.12 / 0.13 | 0.24 | 3% |
| sp_crashsite | 6 | 7.24 / 0.44 | 0.099 | 0.12 / 0.10 / 0.06 | 0.55 | 14% |
| sp_hub_timeshift | 9 | 1.06 / 0.15 | 0.204 | 0.26 / 0.18 / 0.19 | 0.46 | 28% |
| sp_s2s | 9 | 5.43 / 0.81 | 0.196 | 0.25 / 0.17 / 0.18 | 0.58 | 24% |
| sp_sewers1 | 8 | 3.26 / 0.73 | 0.186 | 0.23 / 0.18 / 0.12 | 0.29 | 12% |
| sp_skyway_v1 | 9 | 4.69 / 1.17 | 0.132 | 0.17 / 0.12 / 0.10 | 0.34 | 8% |
| sp_tday | 9 | 3.17 / 0.73 | 0.231 | 0.32 / 0.20 / 0.16 | 0.51 | 19% |
| sp_timeshift_spoke02 | 10 | 1.06 / 0.15 | 0.216 | 0.29 / 0.20 / 0.17 | 0.29 | 14% |
| sp_training | 5 | 3.68 / 0.80 | 0.153 | 0.10 / 0.21 / 0.12 | 0.69 | 39% |

`mp_coliseum_column` matches Coliseum. Wargames' gameplay environment is nearly
black (sun 0.08, ambient 0.04); its 1,085 static lights light it.

What the survey shows:

- **SKY A is 0.10-0.42 on every map but Coliseum.** MP median 0.20, SP 0.19.
  Coliseum (0.003, 70% zero, one static light) is the only dark map; it was a poor
  calibration target.
- **SKY A does not follow the sky ambient.** Wargames has the weakest ambient and the
  brightest SKY A; Coliseum the reverse. Down-facing texels get about as much as
  up-facing ones on MP maps (median ratio 1.05), and texels in sun and in shade get
  similar values. SKY A is baked indirect light plus static lights; the ambient
  reaches surfaces through SKY B. remap also put 0.04 of the ambient into SKY A until
  24 December 2026.
- **SP maps are more enclosed:** SKY B length median 0.34 against 0.55 on MP, and up
  to 12 lightmap pages.
- **remap's colour conversion is exact.** Every `_light` and `_ambient` on all 36 maps
  gives the retail world-light intensity with `(c/255)^2.2 × brightness/255`.
- **Exactly one environment per map has no volume** on all 36 maps, and it owns most
  sun texels; the gameplay-environment rule holds for SP too.
- **Volume-claimed environments light their region (TF2-32).** Lightmap texels inside
  a `light_environment_volume` reference that environment's sun: 27 texels on every
  MP menu stage, but 408k and 50k on `sp_hub_timeshift`, 126k on `sp_crashsite`,
  91k on `sp_boomtown_end` and 240k on `sp_timeshift_spoke02`. remap gives only the
  gameplay environment a realtime sun.
- **Retail puts a sun slot on few texels:** 3-41% (MP median 25%). remap's Stacks
  rebake has 63%.

**Plane edits in game (retail Stacks).** One plane at a time was changed in the retail
BSP and captured against the unchanged map (`plane_edit.py`, `lump_swap.py`). Retail
BSPs embed the lighting lumps and also ship `.bsp_lump` sidecars (the embedded RTL has
9 bytes per texel, the sidecar 8; SKY is identical). The client reads the embedded
copy; editing only the sidecar changed nothing.

| Change | Frame luminance vs retail | Error |
| --- | --- | --- |
| SKY A × 0 | 0.76-0.96 | 0.013-0.055 |
| SKY A × 2 | 1.09-1.47 | 0.026-0.094 |
| SKY B length → 1 | 1.07-1.36 | 0.020-0.072 |
| Sun RTL mask → 255 or → 0 | 1.00 | ≤ 0.010 (noise) |
| remap's cubemaps (2 instead of 6)¹ | 1.00 | ≤ 0.008 |
| remap's light probes | 0.59-0.93 | 0.032-0.089 |
| remap rebake (bounce 0), SKY A × 0 | 0.80-1.11 | 0.021-0.060 |

¹ Invalid: captured before 6 December 2026, when the renamed test level could not find
the pakfile's cubemaps and every build drew the engine's fallback cubemap. Retail's
cubemaps against remap's do differ in game; see
[Cubemaps against retail](#cubemaps-against-retail-19-december-2026).

The sun's lightmap mask has no visible effect in these views: the cascaded shadow
maps shadow the sun. remap's probes are darker than retail's, and remap's surfaces
without SKY A are 5-15% brighter than retail's in four of seven views, so the two
errors partly cancel; the bright term is on the surfaces (SKY B or the materials).
Retail's probes in remap's BSP crashed the client. The decompiler now writes retail's
cubemap origins (CUBEMAPS lump) as `env_cubemap`, so later rebakes have all six.

## The world pixel shader (19 December 2026)

The meaning of each plane, read from the shader the client runs instead of fitted to
captures. RSX exported the shaders of retail `mp_coliseum.rpak` (sha256 `e25f041d...`,
`rsx_nogui -export --exporttypes shdr`), and the Windows SDK's `fxc -dumpbin`
disassembled `uberSamp2222_wld_ps` variant 4 (sha256 `65eac0d6...`). The constant buffers
and resources keep their names. Nothing extracted is kept in the repository
(`.local/respawn/tf2-shaders/`).

| Slot | Name | Plane |
| --- | --- | --- |
| t9 | `lightmapTexture0` | SKY A |
| t10 | `lightmapTexture1` | SKY B |
| t35 | `lightmapTexture_RealTimeLightIDs` | RTL A |
| t36 | `lightmapTexture_RealTimeLightVisibilities` | RTL B |
| t37 | `lightmapTexture_RealTimeLightOverflows` | RTL C |
| t33 | `s_realTimeLightIDs` | RTL pages (63 entries a page) |
| t32 | `s_globalLights` | hardware lights, 112 bytes: `color, shadowIndex, pos, rcpMaxRadius, spotDir, spotBias, spotExpSel, attenLinear, attenQuadratic, shdFlags, spotAxisX, rcpMaxRadiusSq, spotAxisY, emitterRadius, specularIntensity, highlightSize, isSun, isRealTime` |
| t42 | `g_cubemapSamples` | one float `ambient` per cubemap (the CMA value) |

The diffuse ambient, with N the normal-mapped normal, Ng the vertex normal and L = |B|:

```
A    = SKYA.rgb * (SKYA.a * 3.984375 + 0.015625)      // sampled as sRGB
B    = SKYB.rgb * 2.007874 - 1
diffuse ambient = A * dot(N, Ng)
                + c_skyColor * saturate(0.5 * L * (dot(N, B) + max(L*L, dot(N, B))))
specular scale  = saturate(cubemap ambient * (lum(A) + L * lum(c_skyColor)))
```

- **SKY B:** for a surface facing along B the sky factor is L squared. remap wrote
  L = cbrt(sky fraction) until 26 December 2026, so such a surface got the fraction to the power
  2/3. The rule is now [another](#sky-vector-and-prop-light-27-december-2026).
  Computed per charted texel with each texel's normal (`lighting-survey/skyterm.py`), the
  factor on retail Stacks is mean 0.338 (up 0.499, side 0.287, down 0.112) and on remap's
  bounce-0 rebake 0.322 (0.504, 0.240, 0.130). So SKY B is not the term that makes remap's
  surfaces brighter (TF2-13). SKY A is 0.338 against 0.179, as measured before.
- **The sun:** the loop over RTL A's four slots looks up each hardware light and takes
  the RTL B channel of the first one with `isSun`. The cascaded shadow maps are sampled
  only where that visibility is above zero, and multiply it. Bit 0 of
  `c_globalLightingFlags` replaces the baked visibility with 1 (with bit 1, 0.00001).
  That explains why the sun mask set to 0 or 255 changed nothing on retail Stacks:
  in that game state the baked sun visibility is ignored.
- **RTL C** (`RealTimeLightOverflows`) and the light-luxel buffers are read only when
  `c_debugInt` is 503 or 504, a debug view. remap writes zero, which is correct.
- **Specular** is scaled by the cubemap's ambient (CMA, TF2-15) times the texel's own
  ambient, so a darker cubemap (larger CMA) or more SKY A gives stronger reflections.
  remap's brighter specular on Stacks floors goes through this term.
- **`c_maxLightingValue`** caps the lit colour's brightest channel and keeps the hue
  (`c * M / max(max(c.rgb), M)`). `c_envMapLightScale` multiplies the cubemap reflection.

**Titanfall 1** (`shaders/fxc/lightmappedgeneric_ps50.vcs` from the mp_common VPK, 529 MB of
raw DXBC combos; the combo that binds both lightmaps, the realtime-light plane and the sun's
shadow maps, disassembled the same way):

```
A      = SKYA.rgb * (SKYA.a * 3.984375 + 0.015625)    // sampled as sRGB
B      = SKYB.rgb * 2.007874 - 1;  sunVis = 1 - SKYB.a
sun    = c_sunColor * saturate(dot(N, c_sunDir)) * lerp(sunVis, CSM, cascade weight) * cloud mask
sky    = c_skyColor * (1 - L*L * (1 - dot(N,Ng)^2)) * saturate(0.5 L (dot(N,B) + max(L*L, dot(N,B))))
colour = (A * dot(N,Ng)^2 + sky + sun) * c_lightmapTint + realtime lights + c_ambientColor
```

- SKY B alpha is the baked sun shadow, used beyond the cascaded shadow maps.
- `lightmapTexture_RealTimeLights` is `uint4`: four 8-bit hardware-light indices, 255 ends
  the list, index + 32 in `s_globalLights` (96-byte records). Nothing else is in the plane;
  local lights shadow through realtime shadow maps (`t_shadowMaps`).
- Realtime falloff is `1 + l x + q x^2` with x = d / radius, the same polynomial the
  world-light records carry.

## Cubemaps against retail (19 December 2026)

**The engines' `buildcubemaps`.** Read from each engine binary with `pefile` and
`capstone` (`ConCommand` "buildcubemaps", help "Rebuild cubemaps.", traced to its callback):

| Engine | Binary (sha256 prefix) | Callback | Builds cubemaps |
| --- | --- | --- | --- |
| TF1 (R1Delta) | `bin/x64_retail/engine.dll` | `0x34120` → `0x33a20` | Yes: Source's `buildcubemaps.cpp` (`c%d_%d_%d%s` faces, `vtex_dll`, `bsppack` into `maps/%s.bsp`). Retail ships neither DLL |
| TFO | `Bin/engine.dll` (`39e2a1c8`) | static `ConCommand` at `0x7fc030`, callback `0x114cd0` → `0x1140f0` | Yes, the same code (`vtex_dll` `VTEX_003`, `bsppack` `IBSPPACK003`). Ships `bsppack.dll`, no `vtex_dll` |
| TF2 | `bin/x64_retail/engine.dll` (`58eb1a1b`) | `0x4f1d0` → `0x4e450` | **No.** Stores a count, zeroes a convar and restores it on the next frame (`0x4e490`, beside `mat_reloadallmaterials`). Nothing is rendered or written |
| Apex S3 | `r5apex.exe` (unpacked) | `0x1fd740` → `0x1fd710` | **No.** The same stub as TF2. `-exitaftercubemap` only quits (`0x22b0d8`). `buildcubemaps_async`, `_single_step`, `_index`, `_pvs_start_early` remain as cvars |
| Apex S30 (Flowstate) | `r5apex_dx12.exe` | `0x239de0` | **No.** Parses the argument and returns. New cvars (`buildcubemaps_preconvolve`, `_default_cubemap`, `_first_pass_behavior`) but no builder |

In Northstar, `buildcubemaps` on retail Stacks printed nothing and wrote no file
(`.local/respawn/parity/buildcubemaps_probe.py`). So TF2 cubemaps cannot be rebuilt in
game, and their units have to come from retail data. TFO could rebuild TF1 cubemaps if
given a `vtex_dll`; not tried.

**Retail units.** `lighting-survey/cube_survey.py` decodes every retail TF2 cubemap
(32-pixel mip, all six faces) and compares its mean luminance with its CMA, the reciprocal
of the probe ambient at its origin. Mean × CMA has a median of 0.29-0.40 on most of the 36
maps (Stacks 0.29, Forwardbase Kodai 0.36, Homestead 0.32, Township 0.36, s2s 0.32).
remap wrote 1.58 on Stacks: its cubemaps held albedo × irradiance and the full ambient as
sky radiance. A Lambertian surface's radiance is albedo × irradiance / π, and a sky that
gives irradiance E has radiance E / π: a surface under a uniform sky of radiance L
receives ∫ L cos θ dω = π L over its hemisphere, so going back from irradiance to
radiance divides by π. remap's cubemaps took the 1/π
(superseded 23 December 2026, see [below](#slots-bounce-probes-and-cubemaps-against-retail-23-december-2026)).

**In game, Stacks** (bounce 0 and ambient 0 rebake, `.local/respawn/parity/mp_lf_stacks/`,
`cubescale_20261219.sh`; frame luminance and error against retail, seven poses):

| Build | Luminance | Error |
| --- | --- | --- |
| remap, 2 cubemaps (old project) | 1.091-1.489 | 0.069-0.116 |
| remap, retail's 5 play-space origins | 1.126-1.553 | 0.078-0.152 |
| the same with retail's cubemap lump and pakfile | 0.969-1.060 | 0.021-0.051 |
| remap's cubemaps × 1/π | 0.996-1.188 | 0.038-0.063 |
| remap's cubemaps × 0.2 | 0.948-1.119 | 0.037-0.052 |

The placement does not matter; the cubemaps' brightness does. CMA was already right
(remap 0.73-0.84 against retail 0.68-0.79 at the same origins). What is left after 1/π
fits the recovered project's placeholder albedo of 0.5 against Stacks' dark metal.

**Township** (decompiled with `decompile_bsp.py export`, default bake;
`parity/township_setup.py`, `parity/cubescale_20261219.sh mp_lf_township`): remap's
cubemaps at the same origins were 3.1-3.4 times retail's mean (1.21 against 0.38, 0.86
against 0.25, 1.58 against 0.47, 0.88 against 0.28), close to π, so after 1/π they match.
In game, luminance against retail 1.307-2.185 (error 0.136-0.217) at scale 1, 1.224-1.728
(0.076-0.156) after 1/π. The rest is the default bake's other terms, as on Stacks
(1.2-2.3 at default settings). remap's CMA here is about half retail's (0.37-0.65 against
1.0-1.18): remap's probes at the cubemaps are twice as bright on this rebake, a separate
error. Forwardbase Kodai was not tried: its recovered project, about 800k patches, was
still loading after 25 minutes.

## Retail albedo and light specular in parity rebakes (19 December 2026)

A recovered project names retail materials but has no images, so remap baked every
surface at the placeholder albedo 0.5. Retail's mean albedo is much darker:
face-weighted linear luminance 0.094 on Stacks and 0.078 on Township.
`tools/respawn/recovered_albedo.py` writes a 4x4 image of each material's mean colour
from RSX's `txtr` export of the user's own paks (the level pak's latest patch and
`common(NN).rpak`), covering 99.9% and 99.5% of faces. The images stay local.
Township's prop models also had to be extracted (`flowstate-map/extract_map_models.py`,
which now writes under `project/assets/`). In game, default settings, retail's cubemap
origins, frame luminance against retail:

| Map, build | SKY A mean | Luminance | Error |
| --- | --- | --- | --- |
| Stacks, retail | 0.338 | 1 | — |
| Stacks, placeholder albedo | 0.643 | 1.151-2.045 | 0.090-0.247 |
| Stacks, retail albedo | 0.255 | 1.000-1.215 | 0.035-0.063 |
| Stacks, retail albedo, bounce 0 | 0.179 | 0.976-1.104 | 0.032-0.052 |
| Stacks, retail albedo, light specular | | 1.001-1.224 | 0.035-0.064 |
| Township, retail | 0.136 | 1 | — |
| Township, placeholder albedo, props | 0.293 | 1.218-1.761 | 0.076-0.149 |
| Township, retail albedo, props | 0.074 | 1.066-1.400 | 0.047-0.086 |
| Township, the same with light specular | | 1.052-1.264 | 0.040-0.071 |

So the "default bake's other terms" left open after the cubemap fix were mostly the
placeholder albedo of the test projects; the bounce default of 1 stays. With real
albedo remap's SKY A is now below retail's (0.255 against 0.338, 0.074 against 0.136),
and on Township the sky factor too (0.195 against 0.252, `skyterm.py`).

Township's worst view still showed a specular sheen on a trench retail draws dark.
The world-light records gave every spot specular intensity 1; retail's carry the
entity's `_specular_intensity` (see [World lights](#world-lights-from-_envent-keys)).
With that fixed, the records equal retail's and Township's worst view drops from 1.40
to 1.26.

Evidence: `.local/respawn/parity/mp_lf_stacks/` (`albedo_20261219.sh`,
`bake_albedo.py`), `parity/mp_lf_township/` (`township_setup.py`,
`albedo_20261219.sh`), `parity/spec_20261219.sh`, `parity/skya_mean.py`.

## Sun slots and prop shadows (20 December 2026)

**The shader's terms, measured in game.** TF2's engine and material system have console
variables that switch off one term each: `mat_sun_scale`, `mat_sky_scale` (the
`c_skyColor` term) and `mat_envmap_scale` (cubemap reflection). `mat_disable_lightmaps`
had no visible effect. A term's share of a frame is the luminance lost when it is
switched off (an earlier form of `capture_parity.py`, which could repeat the views under other console settings; a last
"again" pass confirms the resets restore the frame, drift at most 1.6%). Summed over the
seven poses, remap against retail, retail albedo:

| Build | Map | Sun | Sky | Cubemap | Rest | Luminance | Error |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 19 December | Township | 1.03 | 1.40 | 1.64 | 1.06 | 1.044-1.261 | 0.042-0.073 |
| 19 December | Stacks | 0.96 | 1.03 | 0.77 | 1.18 | 0.998-1.217 | 0.035-0.063 |
| Props shadow (below) | Township | 1.05 | 1.24 | 1.56 | 0.95 | 0.986-1.167 | 0.035-0.052 |
| Props shadow (below) | Stacks | 0.97 | 0.90 | 0.69 | 1.02 | 0.927-1.109 | 0.030-0.053 |

**Static props shadow lightmaps.** Township's brightest view had a sky term 1.85 times
retail's on its courtyard floor, while remap's floor texels, averaged over the map, had
less sky than retail's. A slab at z = 8 in front of the camera had a sky factor of 0.407
against retail's 0.284, the same 1.44 as the sky term in game. Marking texels in SKY B
(`lighting-survey/mark_texels.py`) and zeroing SKY B (`plane_edit.py skyb_zero`) showed
the floor draws from SKY B as the shader reading says. The difference was the
occluders: the TF2 baker traced world brushes and recovered world meshes only, never
static props, so it baked the courtyard as open sky under Township's buildings. Static
props now block lightmap rays (thin prisms around each triangle, as in the Apex baker).
Cubemaps keep the world-only occluders. Probes did too until 25 December 2026; now props
block their sun and lights, but not their sky, and a prop's own hull never blocks its own probe.

**Props flagged `0x10` cast no shadow.** On ten retail maps none of the props whose
static-prop flags have `0x10` is in the cascaded shadow tree (0x64): 0 of 561 on
Township, 0 of 1,124 on Angel City, 0 of 9,901 on Colony. They are foliage and the
skybox vistas, and `0x10` is Source's `STATIC_PROP_NO_SHADOW`. remap had put every prop
in the tree; it now leaves these out there and in the lightmap occluders. With all props
occluding, Township's vista (flags `0x54`) hid the sun from most texels and the frames
fell to 0.62-1.05 of retail's.

**Sun slots.** Retail gives a texel the sun's RTL slot only where the sun reaches it or a
neighbour: on Stacks, Township, Angel City, Homestead and Rise, 99.6-100% of sun slots
with mask 0 are one texel from a texel with mask above 0 (`lighting-survey/sun_dilation.py`).
remap gave every texel facing the sun a slot: 63-67% of texels against retail's 15-25%,
and 52-80% of its sun slots had mask 0. With the rule, Township has 16.9% (retail 14.9%)
and Stacks 35.5% (25.1%). In game the frames did not change, because the shader lights a
texel with a sun slot through the cascaded shadow maps and these views are inside the
cascades; beyond them, a slot on a shadowed texel would let the sun in.

**Still open** (since answered in the next section: retail's sky ignores props, and props
shadow the sun through their collision models). Remap's average sky factor is now below retail's (Township 0.177 against
0.256, Stacks 0.249 against 0.348) while the sky term in Township's views is 1.24 times
retail's, so retail's props block less sky on average than their render meshes do here
(perhaps lower-detail meshes or shorter rays). Cubemap reflections are 1.56 times
retail's on Township and 0.69 times on Stacks. Retail puts only some of its other props
in the cascaded shadow tree (353 of 1,008 with flags `0x4` on Township); the rule is
not known.

Evidence: `.local/respawn/parity/` (`sunslot_20261220.sh`, `terms_20261220.sh`,
`props_20261220.sh`, `terms.py`, `term_map.py`, `copy_flags.py`; captures
`capture-*-r20-*`), `lighting-survey/` (`texel_pair.py`, `sun_slots.py`,
`sun_dilation.py`, `local_slots.py`, `region_terms.py`, `mesh_flags.py`, `topdown.py`,
`uv_overlap.py`). Copying retail's mesh and texture-data flag bits (`0x800`, `0x10`,
`0x20`, which remap does not write) into remap's Township changed nothing in game.

## What static props shadow in retail (20 December 2026, later)

The render-mesh occluders above were checked texel by texel on three retail maps: Live
Fire Township and Stacks, and Colony (a regular outdoor map: 9,901 props, `decompile_bsp.py
export` and its 738 models read from the user's VPKs by `parity/extract_models.py`). Texels
are binned by 16 units and facing and compared between retail, a remap build without prop
occlusion and one with it (`lighting-survey/prop_dark.py`, `prop_sky.py`, `sun_compare.py`).

**Sky visibility ignores props.** Where props darken remap's sky factor most, retail's
stays where remap's is without props:

| Map | Remap without props | Remap with render meshes | Retail |
| --- | --- | --- | --- |
| Township | 0.652 | 0.063 | 0.574 |
| Stacks | 0.680 | 0.077 | 0.621 |
| Colony | 0.856 | 0.068 | 0.839 |

This holds for every prop size and type: crates and pallets (Stacks' pelican cases, 0.03
against remap's 0.51), wall panels, railings, lamps. With props in the sky rays, Colony's
mean |B| fell to 0.10 against retail's 0.50. remap now traces sky visibility (SKY B and the
ambient fill) against the world alone (`Options::skyOccluders`).

**The sun mask and the bounce take props, through their collision models.** Retail's sun
masks follow remap's with props, not without (Stacks, most-occluded texels: retail 0.07,
with props 0.02, without 0.65), and retail's SKY A halves there. But Colony's sun masks were
near zero in remap everywhere: its atmosphere shell (`mp_colony_atmosphere01.mdl`, flags
`0x4`, 14,000 units across) blocked the sun, and retail's do not. The shell has no
collision model. Source's VRAD shadows static props with their collision models unless run
with `-StaticPropPolys` (which is what Titanfall 1's bake looks like,
[below](#titanfall-1-against-retail-27-december-2026)), and MDL v53 embeds the PHY (found by its header: size 16, id 0,
solid count, the MDL's checksum). Its convex pieces match the hull bounds; a fir's is its
trunk, a crate's its box. Sun masks against retail per 16-unit bin (mean error, correlation):

| Map | No prop shadows | Render meshes | Collision models |
| --- | --- | --- | --- |
| Township | 0.039, 0.847 | 0.033, 0.872 | 0.029, 0.892 |
| Stacks | 0.130, 0.706 | 0.070, 0.829 | 0.039, 0.920 |
| Colony | | 0.152, 0.380 | 0.063, 0.857 |

remap now reads each prop's PHY (`ReadPhyPieces` in `titanfall2_vis.cpp`, the reader of
`tf1_models.py phy_pieces`) and adds its convex pieces as occluder brushes; props without a
collision model shadow nothing.

**Which props cast cascaded shadows.** Retail leaves out of the cascaded shadow tree the
props the sun cannot reach: 76-90% of the props in the tree have sunlit texels within 96
units, against 7-16% of those left out (`csm_sunlit.py`). Neither the collision model nor
the model flags decide it: the same model is in and out on 75 of 124 Township models, and
Colony's atmosphere shell is in. remap now tests 27 points over each prop's box, grown by 8
units, against the world toward the sun. Agreement with retail per prop: Township 35.9% to
93.5%, Stacks 71.0% to 96.4%, Colony 92.7% (margins of 2 units inside, 24 and 64 fit worse).

**In game** (Northstar, seven views each, retail albedo; `parity/cap_phy.sh`):

| Build | Map | Sun | Sky | Cubemap | Luminance | Error |
| --- | --- | --- | --- | --- | --- | --- |
| Render-mesh props (above) | Township | 1.05 | 1.24 | 1.56 | 0.986-1.167 | 0.035-0.052 |
| Collision props, world sky | Township | 1.04 | 1.37 | 1.70 | 0.977-1.194 | 0.036-0.057 |
| Render-mesh props (above) | Stacks | 0.97 | 0.90 | 0.69 | 0.927-1.109 | 0.030-0.053 |
| Collision props, world sky | Stacks | 0.96 | 1.02 | 0.74 | 0.971-1.101 | 0.029-0.041 |

Stacks is the closest so far. Township's worst views (0 and 2) look at floors where
remap's sky value is *below* retail's (|B| 0.34-0.38 against 0.50-0.54, SKY A 0.04
against 0.21) while the sky term in game is 1.72 times retail's and the cubemap term 2.24
times, so that residual does not come from the baked sky; the floor's material in the
parity setup (retail mean albedo on a cloned material) is the next suspect, with the
cubemap term.

**Still open.** Retail's sky visibility is smoother than remap's: blurring remap's over
about 100-200 units lifts its correlation with retail on Township from 0.69 to 0.90
(`sky_blur.py`), and remap leaves 19-40% of texels at exactly zero against retail's
6-17%, where retail has small values that 16 rays per texel cannot give (cube root of
1/16 is 0.40). A wider in-chart filter (`_skyfilter 4`) did not help (0.152 to 0.141), so
retail's smoothing crosses charts or comes from indirect sky light. SKY A is about half
of retail's on Township (0.064 against 0.135) and Stacks (0.160 against 0.343), but close
on Colony (0.316 against 0.349) and Kodai (0.225 against 0.239), so no single factor fits.

Evidence: `.local/respawn/parity/` (`csm_20261220.sh`, `csm_margin.sh`,
`skyocc_20261220.sh`, `skyfilter_20261220.sh`, `colony_skyocc_20261220.sh`,
`phy_20261220.sh`, `cap_phy.sh` and their logs; builds `compiled-r20-csm*`, `-skyocc`,
`-skyf4`, `-phy`), `lighting-survey/` (`csm_vphy.py`, `csm_sunlit.py`, `csm_compare.py`,
`prop_dark.py`, `prop_sky.py`, `sun_compare.py`, `sky_blur.py`, `skyb_hist.py`,
`mdl_flags.py`, `phy_check.py`). A Forwardbase Kodai rebuild was stopped after 90 minutes in
a single-threaded stage (about 800,000 recovered patches).

## Forwardbase Kodai rebuild (22 December 2026)

Indexing the recovered collision contents and caching the inherited cel-shader
lookup brought the full compile down to 216 s. The retail and rebuilt
cascaded shadow trees agree on 96.2% of 30,900 matched props. Retail includes
481 matched props that remap omits, and remap includes 699 that retail omits.
This extends the sun-reach check to a large map with indoor and outdoor areas.
Across 1,743,779 matched spatial and normal bins, the sun mask averages 0.187
against retail's 0.222 (mean absolute error 0.074, correlation 0.878).
SKY A averages 0.225 against 0.239 in retail. Kodai reaches 94% of retail's
SKY A, compared with roughly half on the previous three maps. A single
multiplier would need to account for that spread.
An offline 128-unit sky visibility filter lowered mean absolute error in
SKY B's vector length from 0.153 to 0.129. In the 132,216 bins with the
strongest local darkening, the mean rose from 0.248 to 0.691 against retail's
0.679. This measures a candidate filter on the recovered BSP. The compiler
still uses its per-chart filter.

### Missing geometry, not brightness

The first captures of the rebuild showed a floor 4.3 times too bright. It was not lit
wrongly: the floor was not drawn, and the bright patch was sunlit terrain seen through the
hole. Look at the frames before measuring them. Three compiler faults hid geometry, each
found in the game's code and fixed on 22 December 2026:

1. **Draw batches.** The engine walks visible meshes in file order and starts a batch when
   the vertex type, material sort or light mask changes. It stops drawing at 2,048 batches
   (`engine.dll +0xB7304`). remap wrote meshes in an order that needed 11,009 for Kodai.
   Retail keeps each vertex type and material sort in one run (36 TF2 maps, 6 TF1 maps,
   Kings Canyon). remap now groups meshes the same way and warns above the limit:

   | Map | Batches before | After | Retail |
   | --- | --- | --- | --- |
   | Kodai | 11,009 | 505 | 151 |
   | Colony | 5,347 | 699 | 291 |
   | Township | 1,855 | 144 | 76 |
   | Stacks | 629 | 53 | 40 |

2. **Static prop boxes.** Respawn's MDL vertices are already in game axes, but the assimp
   loader turned them 90 degrees as for GoldSrc models. Every prop's visibility and shadow
   box was turned, so props disappeared at some angles. Boxes within 2 units of retail's:
   Stacks 13.7% before, 99.5% after; Township 26.5% and 99.7%; Colony 14.7% and 100%;
   Kodai 21.5% and 98.9%. The editor shares the loader, so MDL props are now upright there
   too. A `misc_model` that uses an `.mdl` also turns by 90 degrees.
3. **Visibility tree.** For a node wholly in view the client does not visit the children:
   it draws the run `objRef .. objRef + totalRefCount` (TF2 `client.dll +0x2E968B`, TFO
   `client.dll +0x5E80DA`; cascaded shadows `+0x2ED2CC`). In maps without `_viewportals`
   remap left `objRef` at 0 on inner nodes, so such a node drew the map's first objects
   instead of its own. The wider the view, the more nodes are wholly inside it. Every node
   on four retail TF2 maps and all 29 TF1 maps holds one contiguous run, in both trees;
   about half of remap's did not. The shadow tree had the same fault, with or without portals.
   `validate_records.py` now checks both trees.

Static props also go in by class now, as in retail: opaque, then partly translucent, then
translucent. Header words 1 and 2 are the first index of the last two classes.
`static_prop_classes.py` reads each model's class from retail maps.

In Northstar the floor (fault 1), the sign in view 4 (2), and the end wall and tarp in
view 3 and the orange building in view 5 (3) came back in turn. Mean sRGB error against
retail is 0.049-0.175 and luminance 0.84-1.35 times. The rest is lighting: the shaded
hardpoint room is too blue (view 0), the floor of view 3 is much darker than retail's, and
the back wall in view 4 is lighter. TF2-13 stays open for these.

The fixed-exposure crop from view 4 confirms the floor fix independently
of the later prop and tree changes. Mean linear luminance is 0.789 before
the fix, 0.179 on both captures with batch grouping alone, and 0.182 in
retail. The full fix also measures 0.179. See `kodai-r21-batch-metrics.json`
and `kodai-r23-tree-metrics.json` in `.local/respawn/patch-contents-index/`.

Township (0.034-0.057) and Stacks (0.028-0.042) did not change, as neither lost geometry.

**TF1 format, in Titanfall Online.** The UMA Minecraft port without `_meshcluster` has 8,944
meshes. Old remap needed 6,137 batches and lost blocks in most views; the new one needs 307
and draws all of them. The new BSP with only its inner nodes' `objRef` set back to 0 loses
the far part of the map in the two high views (`.local/respawn/tf1-tree-check/`, `sheet.png`
and `tree.png`).

A capture at `fov 90` in 16:9 has a focal length of 480 pixels at 1280 wide (106.26 degrees
across, Source's 4:3 rule). Rays traced with 640 land on the wrong surface.

Evidence: `.local/respawn/patch-contents-index/` (`batches.py`, `prop_boxes.py`,
`prop_ranges.py`, `contiguous.py`, `contiguous_csm.py`, `see_through.py`,
`kodai-{csm,sun,sky,ray}.log`) and `.local/respawn/parity/` (`batch_20261222.sh`,
`props_20261222.sh`, `tree_20261222.sh`, `cap_tree.sh`, `k23.png`; builds
`compiled-r21-batch`, `-r22-props`, `-r23-tree`). DLL sha256: `client.dll` 002b3648 (TF2),
0c8bba1e (TFO); `engine.dll` 58eb1a1b (TF2). Build timings are in the
[compiler performance notes](RESPAWN_BUILD_PERFORMANCE.md#recovered-retail-maps-22-december-2026).

## Slots, bounce, probes and cubemaps against retail (23 December 2026)

Compared on Live Fire Township and Stacks, Colony and Forwardbase Kodai, rebuilt from
recovered projects with retail's mean albedos. "Fitted" marks rules found in data, not in code.

### Local lights

From the TF2 world pixel shader: a local light is visibility (RTL B) x falloff x cone.

- **Falloff.** Legacy lights use `1 + l d + q d^2`. Lights with `_pbr_falloff 1` (record flag
  bit 0) use `max(0, 1 - (d^2 / R^2)^2)^2 / (d^2 + 1)` times the intensity x 100000. remap
  baked static PBR lights with the legacy curve; it now uses the shader's formula.
- **RTL B** is the sRGB encoding of shadow fraction x spot cone, the sun's included.
- **Slots.** A light keeps one channel over a whole mesh; it covers its lit texels plus a
  one-texel border. The sun takes slot 0. A light that finds no free channel is baked into
  SKY A at full strength.
- **Lights in solids.** A solid that contains a light's origin, or has it on a face, does not
  block that light.

Near a single static light, retail's SKY A rises with the light's predicted strength at a
slope of mostly 0.7-1.3 (Colony, Kodai; `bakedper.py`), so the direct part is right.

### Bounced light

- Bounces are solved on the radiance grid until they converge (worldspawn `_bounces` caps them).
- Static props block bounced light. In Titanfall 1 and 2 they reflect none
  ([measured](#props-reflect-nothing-in-titanfall-2-either)); `_propalbedo` sets another share (0.08 is the mean colour of
  props' textures on four maps, and was the default until 28 December 2026). TF2 leaves TEXTURE_DATA reflectivity
  at zero, so the BSP does not hold retail's values.
- `_albedoscale` multiplies the world's reflectance (default 1).
- A texel is buried when at least 5 of 8 rays first hit back faces.

### Character probes

The harmonics hold only light from surfaces; the engine adds sky through the sky vector.
Average = k x mean(L), linear part = 4 k x mean(L w), k = 0.25 (**fitted**: 0.25 on Stacks,
0.21 on Township). The 4 was 3 until 26 December 2026: over open ground retail's vertical
gradient is exactly -2.00 times the average on every TF1 and TF2 map checked, which only 4
gives (a built town went from -1.51 to -2.02). Apex uses 2
([notes](RESPAWN_APEX_S3.md#what-a-probe-holds-26-december-2026)). remap's average had been 6-11 times retail's, with the linear part pointing
at the sky, which made props too bright.

| | Township | Stacks | Colony | Kodai |
| --- | --- | --- | --- | --- |
| Probe average, retail / remap | 0.026 / 0.031 | 0.050 / 0.050 | 0.041 / 0.024 | 0.095 / 0.060 |
| SKY A mean, retail / remap | 0.136 / 0.140 | 0.338 / 0.351 | 0.311 / 0.196 | 0.237 / 0.136 |

### Cubemaps

- **Units.** The radiance grid already holds albedo x all light in the units the screen shows.
  The factor 1/pi above was wrong: it had been fitted with the 0.5 placeholder albedo, and hid
  the flat sky term and the added realtime lights. All three are gone.
- **Sky.** Retail draws no sun disc. Its visible sky has a median of 0.6 x the ambient's
  luminance (quartiles 0.41-0.82, 23 MP maps) and about half its saturation. remap uses that as
  a stand-in (**fitted**); worldspawn `_cubemapsky "r g b"` sets the real value and
  `_cubemapscale` multiplies the whole.
- **Mips** are convolved with cos^(2048 / 4^k + 1) within 60 degrees (**fitted**; RMS error
  2-9% on Township, Kodai, Glitch, Coliseum and Relic, against up to 38% for GGX). Apex S3 uses
  cos^(2048 / 4^k) over the hemisphere, checked on one map only.
- **Assignment** follows Valve's public `cubemap.cpp` (`Cubemap_FindClosestCubemap`): the
  cubemap closest to the whole brush side's winding centre among those in front of its plane,
  else the closest of all. Agreement on flat retail meshes: Glitch 14% to 93%, Township 56% to
  83%, Rise 56% to 86%, Deck 50% to 70%, Stacks unchanged at about 75%. Curved meshes and props
  take the nearest. Kodai is an outlier: retail uses cubemap 2 almost everywhere, against its
  own volumes.
- Recovered `envmap_volume`s store `*trigger_brush_N_plane_M` keys relative to their origin.
  remap ignored them; reading them takes Colony's agreement from 0.730 to 0.978.

### In game

Northstar, fixed exposure, seven views each, remap's sum of each term against retail's:

| Map | Sun | Sky | Cubemap | SKY A, local lights, probes | Luminance | Error |
| --- | --- | --- | --- | --- | --- | --- |
| Kodai | 1.01 | 0.78 | 0.91 | 1.00 | 0.929-1.037 | 0.020-0.057 |
| Colony (own cubemap choice) | 1.03 | 1.35 | 1.34 | 1.00 | 0.886-1.075 | 0.029-0.064 |
| Township | 0.97 | 1.17 | 1.14 | 1.07 | 1.021-1.148 | 0.019-0.051 |
| Stacks | 0.95 | 1.16 | 1.39 | 1.11 | 1.001-1.198 | 0.030-0.053 |

Kodai, Township and Stacks use retail's cubemap per mesh, because recovered scenes have lost
the brush sides the rule needs. With remap's own choice an earlier Township build was worse
(cubemap 2.11 times, against 1.16). Kodai was 0.849-1.342 and 0.048-0.178 before. Its views 0,
3 and 4, open since 22 December, now match.

### Still open

- **SKY A on Colony and Kodai is about 60% of retail's.** (Solved 24 December 2026: retail was
  [decoded wrongly](#sky-a-is-srgb-encoded-24-december-2026-later).) The missing light is additive, neutral
  in colour, strongest in small lit rooms, and as large by realtime lights as by static ones.
  It is not slot overflow (`regr.py`), glowing fixtures (`glow.py`), prop albedo (`propalb.py`)
  or TEXTURE_DATA reflectivity (`refl.py`). No reflectance setting fits all four maps. Most
  views do not show it; Colony's view 6, an indoor room, does (0.053 against 0.090).
- **Sky.** remap has no sky at 26% of Kodai's texels that face up, 47% of Township's; most of
  those have some in retail (`skyzeroup.py`). Whether they are visible is not known.
- The spot exponent was not baked (done 24 December 2026).
- Whether retail TF1 also bakes lights beyond four slots is unknown.

Evidence: `.local/respawn/parity/` (`cap31.out`, `cap31c.out`, builds `r31`, `r31-cubecopy`;
`fit.sh`, `propalb.py`, `refl.py`) and `.local/respawn/lighting-survey/` (`skycube.py`,
`cubelobe2.py`, `cubefront2.py`, `cubeassign.py`, `kodaiasg.py`, `probecmp.py`, `bakedper.py`,
`regr.py`, `glow.py`, `resid.py`, `skyzeroup.py`), `.local/respawn/tf1-lit/`.

## SKY A is sRGB-encoded (24 December 2026, later)

SKY A's RGB is sRGB; only the alpha multiplier is linear. remap wrote linear bytes for TF1, TF2
and Apex, and every comparison above decoded retail as linear. Two effects: baked colours came out
too saturated in game, and retail's SKY A looked brighter than it is.

**Proof.**

- *Retail.* Beside a coloured static light, the bytes follow the sRGB encoding of its colour. TF1
  Colony, Relic, Lagoon, Corporate and Rise: RMS error 0.004-0.033, against 0.16-0.21 for linear.
  TF2 Colony, Kodai and Stacks (about 30 lights): within a few hundredths.
- *Apex, in R5Reloaded.* One light, baked in one room and realtime in another. Linear bytes gave the
  baked room green/red 0.49 and blue/red 0.19, against 0.73 and 0.46 realtime. With sRGB both rooms
  give 0.73 and 0.47. The baked room is about 10% brighter at the median, for point and PBR lights.
- *TF1, in Titanfall Online.* The same test with an orange light: green/red 0.043 baked against
  0.172 realtime before, 0.172 and 0.172 now; brightness 0.96. Six views of E1M1 change by less
  than 1%.

**Defaults that change with it.** With the right decode, retail needs no extra light:

| SKY A over retail (correlation) | Township | Stacks | Colony | Kodai |
| --- | --- | --- | --- | --- |
| Old defaults (`r31`) | 2.65 (0.48) | 2.16 (0.81) | 1.50 (0.85) | 1.25 (0.76) |
| Colour + specular reflectance (`s-spec`) | 2.26 (0.50) | 1.60 (0.82) | 1.51 (0.86) | 1.40 (0.81) |
| New defaults (`n34`) | 1.62 (0.51) | 1.33 (0.83) | 1.18 (0.89) | 1.04 (0.83) |

- `_ambientscale` 0 (was 0.04). Retail Apex has no such fill either: half of the sky-lit texels on
  `mp_rr_canyonlands_staging` are exactly 0.
- `_propalbedo` 0.08 (was 0.3): the props' mean colour. Since 28 December 2026
  [0](#props-reflect-nothing-in-titanfall-2-either).
- A TF1/TF2 material without an editor image reflects 0.1 (was 0.5): the mean colour of the world
  materials on four TF2 maps is 0.076-0.131. Apex keeps 0.2, which was not measured.
- Reflectance is the mean colour alone; `recovered_albedo.py --specular` makes the match worse.

**Slot assignment is retail's.** On four maps 97-98% of retail's channel choices are first-fit, and
in 88-91% of the pairs that show an order the light with the higher summed brightness came first
(`order.py`). Retail lists a light from a strength of about 0.001, remap's cutoff (`cutoff.py`).
Entries per texel, retail / remap: Stacks 1.52 / 1.46, Township 1.48 / 1.50, Colony 0.76 / 0.79,
Kodai 0.54 / 0.57 (`groups.py`). At single texels the choices still differ: of the texels where
remap bakes a light for want of a slot, retail slots that light on 36% (Township) and 42% (Stacks).
Without those baked lights the two maps' SKY A is 1.05 and 1.03 times retail's.

**In game**, Northstar, seven views each, fixed exposure:

| | Kodai | Colony | Township | Stacks |
| --- | --- | --- | --- | --- |
| Summed luminance over retail | 1.02 | 1.01 | 1.04 | 1.01 |
| Before (`f3`) | 1.04 | 1.06 | 1.13 | 1.07 |
| Per view | 0.984-1.045 | 0.960-1.047 | 1.011-1.083 | 0.976-1.058 |
| Error | 0.019-0.049 | 0.016-0.066 | 0.016-0.037 | 0.022-0.040 |
| Before | 0.024-0.057 | 0.029-0.071 | 0.025-0.058 | 0.030-0.049 |

Kodai and Township use retail's cubemap per mesh. Still different: the cubemap term is 0.73-0.95
times retail's (its sky stand-in was fitted while bounce was too bright), and light probes have a
median of 0.68 (Colony) to 1.01 (Township) times retail's.

Evidence: `.local/respawn/parity/` (`cap34.out`, `final34.sh`, builds `n34`, `s-col`, `s-spec`,
`s-noov`), `.local/respawn/lighting-survey/` (`chroma.py`, `chroma1.py`, `order.py`, `cutoff.py`,
`groups.py`, `overflow.py`), `.local/respawn/apex-baked-rt/` (`run.py`, `sheet34.png`, `before/`),
`.local/respawn/light-ab/` (`srgbtf1/sheet.png`, `tfo34.py`, `cmp34.py`, `s3plane.py`).

## What the missing bounce is not (24 December 2026)

**Superseded.** The numbers here decode SKY A as linear; no bounce was missing (see above). What
stands is that bounce rays must cross the whole map.

SKY A by 32-unit cells, remap's mean over retail's. "Before" uses mean colour as reflectance and
2,048-unit bounce rays:

| Build | Township | Stacks | Colony | Kodai |
| --- | --- | --- | --- | --- |
| Before (`r31`) | 0.97 | 1.01 | 0.63 | 0.56 |
| Colour + specular, `_propalbedo` as measured (0.13-0.16) | 0.99 | 0.84 | 0.69 | 0.62 |
| The same, rays across the map | 1.03 | 0.85 | 0.69 | 0.75 |
| The same, `_propalbedo` 0.3 (default) | 1.18 | 1.09 | 0.75 | 0.82 |

- **Ray length (fixed).** Regressed on retail, gathers reaching 16,384 units fit Kodai better than
  2,048 (R2 0.60 against 0.55) and the others equally well. remap's rays now cross the map. Kodai's
  bake takes about 15 s longer.
- **Reflectance.** Metals have a nearly black `_col` and reflect through `_spc`. Adding both means
  raises the correlation with retail on all four maps (Kodai 0.71 to 0.77).
  `recovered_albedo.py --specular` does this. It is optional because it also brightens cubemaps
  (Kodai's cubemap term 0.91 to 1.26 times retail's).
- **Not lost rays.** Only 2-7% of the rays from lightmap texels land where the grid holds nothing.
- **Not energy lost over bounces.** With retail's own SKY A as the light on the world's surfaces, a
  single gather gives 0.99 (Township), 0.85 (Stacks), 0.72 (Colony) and 0.65 (Kodai).
- **Not the static lights.** Where one light dominates and hits head-on, retail matches remap within
  about 10%. On Stacks' spots the ratio is 0.97-1.14 at every distance. On Colony the excess grows
  where the direct light is weak, so it is room light.
- **The good match on Township and Stacks is partly luck.** Lights that found no slot add 0.038 and
  0.060 to their SKY A (0.004 and 0.001 on Colony and Kodai), and retail shows only 0.1-0.7 of that.
  So remap's bounce is probably low there too.
- **Props.** Retail's SKY A hardly follows the light remap has props reflect (coefficient 0-0.16).
  Whether retail's bounce rays pass through props is undecided: that fits Stacks better and Colony
  worse.
- **Contrast.** On all four maps remap is too bright in the dimmest cells (2-7 times) and too dark
  in the brightest (0.55-0.9 times).

Colony behaves as if its surfaces reflected about 0.15-0.2, while its materials average 0.14 with
specular and look right. The cause is not known.

In Northstar (seven views, last row's build, retail's cubemap per mesh except on Colony):

| | Kodai | Colony | Township | Stacks |
| --- | --- | --- | --- | --- |
| Luminance per view | 0.989-1.061 | 0.911-1.102 | 1.044-1.182 | 0.997-1.160 |
| Before | 0.929-1.037 | 0.886-1.075 | 1.021-1.148 | 1.001-1.198 |
| Error | 0.024-0.057 | 0.029-0.071 | 0.025-0.058 | 0.030-0.049 |
| Before | 0.020-0.057 | 0.029-0.064 | 0.019-0.051 | 0.030-0.053 |

Evidence: `.local/respawn/parity/` (`specfit.py`, `worldspec.py`, `cap33.out`; builds `spd`, `fm`,
`f3`, `hop1`), `.local/respawn/lighting-survey/` (`onehop.py`, `parts.py`, `parts2.py`, `statfit.py`,
`lambert.py`, `lambert2.py`), `.local/respawn/light-ab/` (`diag-all.patch`, `hop1c.log`).

## TF1 lights against retail (24 December 2026)

The TF1 maps still hold their light entities. remap compiled those of all 29 maps
(`tf1rec.py`), and its world-light records were compared with retail's field by field, floats to
0.1%.

- **All 19,670 records match** in origin, colour, direction, cone, exponent, radius, attenuation,
  type and flags. The engine lights and shades realtime lights and the sun from these records
  alone. One extra record remains: mp_lobby's `_ambient` is black, and retail writes no ambient
  light for it.
- **Cones follow VRAD's public `ParseLightSpot`.** An `_inner_cone` of 0 means 10 degrees, `_cone`
  is raised to `_inner_cone` if smaller, and nothing limits it. remap limited cones to 89 degrees
  and wrote 0 as 0, which was wrong in 414 inner and 182 outer cones. All 17,956 TF1 and TF2 spots
  that could be paired with an entity follow the rule. Kings Canyon (Season 3) has 393 spots with
  exactly 10 degrees and none with 0, so the Apex writer does the same.
- **Exponent.** The shaders fade a cone as `t + sel * (t^2 - t)`: linear at `_exponent` 1, squared
  at 2. The bake now takes `t^exponent`, as VRAD does. Retail uses anything but 1 on five spots.
- **Baked lights.** Where one static light gives over 90% of the static light, retail's SKY A over
  remap's falloff x N.L x cone has a median of 1.00-1.06 for every distance, angle, cone position
  and strength (seven maps, about 150,000 texels; those below half the predicted light count as
  shadowed and are left out). This also confirms the sRGB decode's absolute level.
- **In Titanfall Online**, a point light and spots with a 66/90 cone, exponent 2 and inner cone 0,
  each baked in one room and realtime in another, agree within about 1% in their lit areas and
  within 12% in the dimmest part.

Evidence: `.local/respawn/lighting-survey/` (`tf1rec.py`, `cones.py`, `tf1static.py`),
`.local/respawn/tf1-shaders/blobs/raw_44812.asm`, `.local/respawn/light-ab/cones35/sheet.png`.

## TF1 cubemaps against retail (24 December 2026)

Goal TF1-19. Read from TFO's engine and TF1's world shader, then checked on the 28 retail TF1
maps that have cubemaps, and in Titanfall Online.

- **Texels are RGBM.** `lightmappedgeneric_ps50` reads a cubemap as `rgb * (a * 3.984375 +
  0.015625)`, exactly like SKY A, with sRGB colour. In game, a floor reflecting the bytes
  255/31 and 188/63 (both 0.5 when read as sRGB) shows 0.72 and 0.73.
- **Half floats do not work.** remap wrote RGBA16161616F, copied from retail's `cubemapdefault`,
  which turns out to be black in every map. The same 0.5 as a half float shows 0.005: about 1/150.
  So reflections in remap's TF1 maps were nearly missing.
- **One cubemap per sort.** The engine loads each material sort's material by its cubemap's origin
  (`engine.dll` RVA `0x196b50`). remap gave a material one cubemap for the whole map, the nearest
  to the average of its meshes. A flat face now takes Source's choice (nearest in front of its
  plane), a curved mesh the nearest, and the material gets a sort for each.
- **Retail does not test the choice.** 27 maps have a single cubemap. Overlook has two, and each
  texture there uses only one of them: nine textures reflect a cubemap in a far-off corner of the
  map although all their meshes are nearer the other. That looks like a limit of Respawn's
  compiler, and remap does not copy it.
- **Brightness.** From the cubemap's origin, rays to the map's surfaces give albedo (TEXTURE_DATA's
  reflectivity) x light (SKY A, sky, sun and realtime lights). Retail's texels are 0.92-1.73 times
  that on ten maps, median 1.02. So the units are plain radiance, as on TF2 and Apex. Props are
  not in this comparison. The visible sky has a median of 0.63 of the ambient on the ten maps that show plenty
  of it (0.05-1.3), so TF1 takes TF2's 0.6 stand-in; before, it showed the full ambient.
- **Mips** are convolved with cos^(2731 / 4^k + 2) (**fitted**; 1-6% RMS for mips 1-5 on ten maps,
  against 14-31% for the box filter remap used). The shader picks its mip from
  `log2(exponent / 4 - 2)`, which has the same shape.
- **In game**, two rooms, one red and one green, with the same reflective floor: both floors showed
  no reflection before, and each reflects its own room now.

Evidence: `.local/respawn/lighting-survey/` (`tf1cube.py`, `tf1cube2.py`, `tf1cubelight.py`,
`tf1cubelobe2.py`), `.local/respawn/light-ab/cube36/` (`sheet.png`, `fmt/sheet.png`),
`.local/respawn/tf1-shaders/groups/g00.asm`.

## Shadow casters and probes against retail (25 December 2026)

Goals TF1-17, TFO-04 and TF1-18. Measured on retail TF1 and TF2 maps, read from TFO's engine and
checked in TFO.

**Shadow meshes** hold the opaque and alpha-tested world triangles the sun reaches, from either
side. Over nine TF1 and two TF2 maps they include 82-99.6% of the triangles a ray finds sunlit and
0.4-2% of the hidden ones (mp_box 7%). Water is never in. remap wrote hidden ones too: on a rebuilt
Stacks, 48,789 of them. It now agrees with retail on 97.0% of 61,592 triangles. Worldspawn
`_remap_all_shadow_casters "1"` keeps them all. In game both look the same.

**The cascaded shadow tree** follows the same rules in TF1 as in TF2: none of the 91,054 props with
flag `0x10` on 29 TF1 maps is in it, and the sun-reach test gives retail's answer for 80-98% of the
others (median about 91%, **fitted**).

**Prop flags.** The TF2 default for `prop_static` was `0x54`, copied from vistas, which includes
`0x10`: no ported prop cast a sun shadow. The default is now 4, retail's most common value for props
with collision. `disableshadows "1"` sets `0x10`. TF1 ignored every prop key except the model and
placement; see [RESPAWN_TF1_LUMPS.md](RESPAWN_TF1_LUMPS.md).

**A prop's own probe** sits at its lighting origin if it has one (flag 2), otherwise at the model's
`illumposition` (studiohdr offset 92 in MDL v52, 96 in v53) put through the placement.

**What a probe sees**, on eight TF1 and four TF2 maps:

- The sun value is 0 or 1, from one ray. Prop hulls block it (5-8% still lit behind one).
- The sky vector ignores props. Its length is the cube root of the open fraction.
- It links every light with one clear ray: 86-97% of those are linked, none behind the world, 7-9%
  behind a prop. With more than four, the strongest four (90-96% overlap).

| Rebuilt Stacks against retail, about 580 probe pairs | Before | Now |
| --- | --- | --- |
| Same sun value | 0.77 | 0.96 |
| Same set of lights | 0.37 | 0.65 |
| Retail's links found | 0.84 | 0.88 |
| remap's links that retail has | 0.72 | 0.94 |

**TF1 only looks up probes inside a box.** TFO's `Mod_LoadLightProbeTree` (`engine.dll` RVA
`0x18b9c0`) stores the bounds of all probe references and the probe of the highest one. The lookup
(`0x194220`) returns the nearest reference by distance, with a 0.9 factor in favour of the current
one, but outside those bounds it returns that highest probe, which sees the open sky. remap's lowest
probes are 24 units above the lowest floor, and small characters are looked up below that. So on a
map's lowest floor they were lit as if outdoors; by the code, the same holds beyond the outermost
probes sideways. On the 63 retail TF1 and TF2 maps checked no spawn or AI node is outside the box,
because probes far from play, thousands of units below, stretch it. remap now adds two references
1,024 units beyond opposite corners, pointing at existing probes. TF2's loader stores no bounds, so
TF2 maps do not get them.

In TFO, with a yellow sky, a grunt was yellow in a closed red, green and dark room; it is now red,
green and black. An Atlas, looked up higher, was right all along.

Evidence: `.local/respawn/light-ab/` (`shadow37/`, `probe37/`, `probe37c/`, `pe.py`),
`.local/respawn/lighting-survey/` (`tf1shadow*.py`, `tf1props.py`, `tf1illum.py`, `tf2illum.py`,
`tf1propsun.py`, `tf1probesun.py`, `tf1probelights.py`, `castcmp.py`, `probelink.py`, `probefloor.py`).

## TF1 and Apex checks (23 December 2026)

The changes above, compared with the compiler from before them.

**TF1, in Titanfall Online.** Twelve views on three brush-built maps (E1M1, UMA, Glitch) are
within 1.2% of their old mean luminance. Only E1M1 has bounce on. Its light probes now have
retail's shape: on ten retail maps a probe's average is 0.07-0.23 of the median SKY A and its
linear part 1.2-1.8 times the average. E1M1 went from 1.21 and 0.35 to 0.14 and 1.46.

**TF1 light limit.** RTL A is four hardware light indices, one byte each (255: none); retail
uses indices up to 239 and at most 33 lights per mesh. remap went through TF2's 63-light
pages and dropped the rest. In an E1M1 built as one cell, a wall kept one light of the three
that reach it. The baker now writes the indices directly (`Options::hardwareSlots`). Realtime
lights past index 254 are baked, with a warning.

**Apex S3 cubemaps.** Only the cubemap lump had changed with the TF2 work. It drew surfaces
with one direct term, no bounces and no PBR lights. It now draws the bake's radiance grid.

- Retail's units are plain radiance, with no 1/pi: open ground in the cubemaps of Kings
  Canyon, its night version and World's Edge has 0.18-0.27 of the sun and sky reaching it.
- Retail's visible sky is 2.9, 0.15 and 0.28 times the ambient on those maps, so no rule fits.
  remap keeps TF2's 0.6, a stand-in; worldspawn `_cubemapsky` sets it.
- In R5Reloaded, the floor reflected in a chrome ball is 0.266 against 0.292 drawn directly
  (before: 0.599 against 0.251). No retail scene was compared side by side.

**Fill level.** `_ambientscale` was kept at 0.04 here; since 24 December 2026 it is 0 (ALL-10).

Evidence: `.local/respawn/light-ab/` (`tfo-*.png`, `tf1probe.py`, `sheetE.png`, `s3cube.py`,
`apex-ab.png`, `fill.py`).

## Sky vector and prop light (27 December 2026)

**Length and direction of the sky vector.** These rules are fitted: rays were traced from retail
lightmap texels and compared with the stored vector. `u` is the open share of rays spread evenly
over the hemisphere, not weighted by the cosine.

| | Length | Direction |
| --- | --- | --- |
| TF1, TF2 (SKY B) | sqrt(u(2-u)) | mean of the open rays, weighted by the cosine |
| Apex S3 (plane B) | sqrt(u) | mean of the open rays, unweighted |

The TF1/TF2 length is the sine of the cone that covers the share `u`. Its square is the light such a
cone lets in, which is how the shader uses it. remap wrote the cube root of the cosine-weighted share.

| Map | Spread of the error, before | After | Direction, median |
| --- | --- | --- | --- |
| Stacks (TF2) | 0.076 | 0.031 | 1.3-1.7 degrees on these four |
| Colony (TF2) | 0.039 | 0.022 | |
| Township (TF2) | 0.090 | 0.030 | |
| Angel City (TF1) | 0.060 | 0.029 | |
| Aqueduct (S3) | 0.087 | 0.020 | 2.1 degrees (cosine-weighted: 9.6) |
| Firing Range (S3) | | | 2.2 degrees (cosine-weighted: 5.5) |

The spread is the interquartile range of stored minus predicted length. Angel City's rms error did not
improve (0.068, 0.069): some of its texels see blockers that the trace lacked. Probes keep the cube
root, which was measured on probes.

**The retail Firing Range, rebuilt.** Its meshes, 5,076 props and 45 lights went through remap, and
17,111 lightmap texels were compared at the same points. The old baker gave a fifth of retail's baked
light. Causes, all fixed:

- Props blocked light but did not reflect it. In a map built from props, bounced light died on them.
  They now reflect with their material's average colour; worldspawn `_propalbedo` overrides it, and 0
  turns it off.
- Glass, effects, foliage and grates of props blocked light. A god-ray model covered the whole range. Prop
  materials with `$compileflag trans`, `alphashadow` or `nodraw` now let light through.
- A recovered scene (`_remap_mesh`) did not block light in Apex.
- Ground inside a rock was baked dark, and the dark bled into the visible ground beside it. Texels and
  sun samples inside a closed prop now take the nearest texel of their chart. Retail also has
  normal light there; its exact rule is not known.

| Texels outside props (10,280) | Retail | Old | New |
| --- | --- | --- | --- |
| Sun, on faces towards it | 0.140 | 0.110 | 0.127 |
| Those whose sun agrees | | 95.8% | 97.6% |
| Correlation of baked light | | 0.77 | 0.86 |
| Baked light, sunlit canyon walls | 1 | | 0.8-0.98 |
| Baked light, all | 1 | 0.29 | 0.66 |

What is left of the difference has two known parts. The rebuilt scene is a crop, so walls at its edge
miss light from outside (19% of retail's light). And a strip of the lower range has a bluish light. That was
realtime lights without a free slot, which remap dropped until 28 December 2026
([rule](RESPAWN_APEX_S3.md#realtime-light-slots-28-december-2026)). Deep indoor areas stay at 0.4-0.8.
Corrected 28 December 2026: the crop is not why. It lacks 1% of the world's triangles. Retail's brightest spots down there are
a ceiling and walls near `(32649 -2835 -29394)` and `(31831 -2551 -28925)`, with an orange light, and neither an entity nor a world
light of the shipped BSP lies within 1,900 units. The likely reason is lamps that were only baked and are not listed in the BSP,
so a rebuilt map cannot have them.

The bake of this scene takes 11 minutes (6.5 before).

Evidence: `F:/mrvn-light-ab/apex19/` (`rec.py`, `cmp.py`, `sun6.py`, `bake.py`, `s3sky.py`, `tfsky.py`,
`p1/` old, `p4/` new).

**Apex: a probe for every static prop.** remap pointed each prop at the nearest probe in space. That
probe often sat inside the next rock, so whole canyon walls drew black in R5Reloaded. Retail gives
nearly every prop a probe of its own that no reference names, and remap now does too. Where retail
samples it is fitted, from the eight corners of the prop's box, 8 units out:

- sun: 1 if any corner sees it (props with a lighting origin
  [differ](RESPAWN_APEX_S3.md#lighting-origins-and-cubemaps-of-props-27-december-2026));
- sky: the mean of the eight, where a corner inside a wall or another prop counts as closed;
- light links: those of the corner with the most open sky;
- reflected light: retail's is nearly even from all sides. The mean directional part of a prop probe is 1-8% of
  its average term, against 41-51% (vertical) for space probes, on five builds. remap took the most open corner's, so one side
  was too bright. The average term is now that of the corners weighted by brightness squared (rms 0.038 of 0.059, median
  ratio 0.94; plain mean 0.64) and the directional part a third of their mean.

| Against retail's prop probes | Firing Range | Aqueduct |
| --- | --- | --- |
| Sun agrees, any corner | 89% | 89% |
| Sun agrees, middle of the box | 79% | 79% |
| Props the sun lights, retail and rule | 39%, 40% | 25%, 26% |
| Sky length, rms error, mean of the corners | 0.17 | 0.16 |
| Sky length, rms error, middle of the box | | 0.40 |

| Firing Range as built, 3,798 props | Retail | Nearest probe | Own probe |
| --- | --- | --- | --- |
| Black | 5.9% | 15.6% | 3.9% |
| Lit by the sun (all props) | 40.2% | 27.7% | 39.8% |
| Mean sky length | 0.542 | 0.564 | 0.501 |
| Its correlation with retail | | 0.57 | 0.78 |

In R5Reloaded the rocks and walls that were black now look like retail's (`fr-sheet6.png`: retail,
nearest probe, own probe). Reflected light on props is 20% under retail's, as on the lightmaps.
Evidence there too: `pprobe.py`, `pp7.py`, `pp8.py`, `s3prop.py`, `p6/`.

**Titanfall 2: props without sun, and black props.** Two faults:

- The engine draws no sun at all on a prop whose probe holds the sun value 0, although the shadow map
  decides where the sun falls. Retail never stores 0: its lowest value is 1 (1/8192) on Stacks, Colony,
  Kodai, Township and Wargames. remap has written 0 since 25 December 2026; maps compiled since then
  need a recompile. TF1 and Apex retail do store 0.
- A prop set into a wall or floor had its probe inside the solid and drew black. The probe now moves
  to the nearest free point within 64 units. Of the props on Stacks, 133 were dark only in remap's
  build and 18 are now. TF1 follows the same rule
  ([below](#titanfall-1-against-retail-27-december-2026)).

Stacks in Northstar, seven cameras, difference from the retail BSP (sRGB):

| Build | Error | Luminance |
| --- | --- | --- |
| 25 December | 0.029-0.088 | 0.88-1.08 |
| Sky vector rule | 0.024-0.084 | 0.86-1.07 |
| and a sun value of 1 | 0.023-0.054 | 0.93-1.07 |
| and probes out of the walls | 0.020-0.030 | 0.98-1.08 |

Two captures of one build differ by 0.001-0.006. Bounce uses retail's mean colour per material.
Evidence: `.local/respawn/parity/mp_lf_stacks/` (`compiled-sky-old`, `-sky-new`, `-sun-new`, `-out-new`,
`-final-new` and their captures), `.local/respawn/lighting-survey/` (`sunraw.py`, `pp2.py`-`pp5.py`).

### Cubemaps of static props (27 December 2026)

Every static prop of six retail TF2 maps names a cubemap in its record (the low 16 bits of the field at +0x22);
none has 0xffff. It is that of the probe reference nearest the prop: Angel City 92.8%, Colony 99.0%, Glitch 99.4%,
Homestead 99.0%, Stacks 97.8%, Relic 97.6%. remap wrote 0xffff, and now names that of the prop's own probe, unless
`_remap_prop_cubemap` sets one. Apex has the same rule. Measured, not read from code.
Stacks rebuilt with the rule, instead of retail's own numbers, differs from retail in Northstar by 0.014-0.031 (0.014-0.036
before; seven views).

## Titanfall 1 against retail (27 December 2026)

Angel City, Fracture and Airbase were rebuilt from the retail BSPs (retail meshes, props and lights),
baked by remap and compared with retail in Titanfall Online and texel by texel. Five faults, all fixed;
Titanfall 1 maps need a recompile, and their models must be in the project's assets.

**1. No cloud shadows.** remap marked every cell with sky as a backdrop room, and while such a cell is
visible the client draws neither cloud shadows nor occluders
([cell flags](RESPAWN_TF1_LUMPS.md#cell-flags-27-december-2026)).

**2. Props shade the bake with what is drawn.** Titanfall 2 uses their collision models. In Titanfall 1 a texel
is dark when its sun ray meets a solid part of a drawn prop (`meshray.py`, share of texels dark in retail):

| The ray meets | Dark in retail |
| --- | --- |
| a tree's leaves or trunk | 99-100% |
| a model without collision (tank, crane, rocks) | 98-100% |
| only the holes of a cut-out texture | 33-88% |
| nothing | 3-9% |

Props flagged `0x10`, and translucent ones such as Angel City's haze shells, cast nothing. That is VRAD with
`-StaticPropPolys` and `-TextureShadows`. remap now does this for solid and `alphashadow` materials. A
material without an image in the project (`$basetexture`, `qer_editorimage` or the shader's own name) casts nothing, and a model that is not there keeps its collision hulls. Its
haze shells are made of `world/atmosphere/godray_500_fade`, a "Basic" material `asset_library.py` had left out.

**3. Props stop bounced light and reflect none.** With props reflecting 0.08 and rays passing through leaves, the
ground in the sun was 4.5 (Angel City), 2.3 (Fracture) and 1.5 (Airbase) times too bright. `_propalbedo` is
0 by default in Titanfall 1 now. SKY A, remap over retail, median and mean absolute log error, where both have the same sky and sun:

| Surface | Angel City before | now | Fracture before | now | Airbase before | now |
| --- | --- | --- | --- | --- | --- | --- |
| All | 1.78, 1.15 | 1.24, 0.93 | 1.55, 0.77 | 1.07, 0.70 | 1.22, 0.68 | 1.03, 0.64 |
| Floor in the sun | 4.52, 1.47 | 1.90, 0.85 | 2.31, 0.96 | 1.10, 0.56 | 1.53, 0.61 | 1.06, 0.42 |
| Floor in shade | 1.92, 1.06 | 1.15, 0.83 | 1.41, 0.65 | 0.91, 0.67 | 1.12, 0.69 | 1.00, 0.70 |
| Wall towards the sun | 1.07, 0.86 | 0.99, 0.86 | 1.41, 0.75 | 1.06, 0.78 | 1.11, 0.71 | 1.02, 0.76 |
| Wall away from it | 1.74, 1.08 | 1.48, 1.03 | 1.52, 0.80 | 1.14, 0.77 | 1.21, 0.71 | 1.09, 0.73 |
| Ceiling | 0.87, 1.31 | 0.99, 1.29 | 1.23, 0.82 | 1.08, 0.82 | 1.16, 0.81 | 1.03, 0.82 |

"Before" already has the shadows of point 2 (in Angel City also those of the haze shells). The rule was found by trying what stops a ray (props, distance, fading), not in code. Light
probes ignore props: retail's match a gather through the world alone.

**4. Black props in walls.** The probe of a prop set into a wall now moves to free space, as in Titanfall 2.
Black only in remap: Fracture 571 props to 157, Airbase 21 to 14, Angel City 451 to 378.

**5. A recovered map's collision brushes cast light shadows.** Only its drawn triangles do now. This matters
for rebuilt retail maps, not for brush maps.

In game, free camera, retail against remap (sRGB error, luminance):

| | Views | Error | Luminance |
| --- | --- | --- | --- |
| Angel City, 10 cameras | before | 0.10-0.19 | 1.06-1.30 |
| | now | 0.022-0.074 | 0.87-1.04 |
| Fracture, 9 cameras | seven of them | 0.015-0.059 | 0.78-1.03 |
| | exposure still settling (first capture 0.152, repeated 0.019) | 0.019 | 1.03 |
| | inside grass, at a missing floor material | 0.169 | 0.66 |
| Airbase, 9 cameras | now | 0.020-0.059 | 0.87-1.03 |

Two retail captures of one view differ by 0.001-0.05: ships, effects and exposure move.

**Clouds are not in the bake.** An attempt to dim the sun's bounce by the cloud texture made Angel City's
SKY A match, but only by accident: where the clouds lie does not correlate with retail's light (-0.16 and
-0.10 on two maps), and retail's probes in the open have the full sun. Point 3 was the real cause.

**What is left.**

- Angel City's sunlit floors were 1.9 times too bright in SKY A. Solved: see
  [the sun's bounce fades](#titanfall-1-the-suns-bounce-fades-with-distance-28-december-2026).
- Retail light passes through the back of single-sided surfaces. A hidden sheet under Angel City's ground
  sees the sky in retail and not in remap. Nothing visible depends on it.
- TF1 BSPs hold each material's reflectivity (TEXTURE_DATA), and remap's agrees within 0.005 on the materials that cover
  most of the three maps, so the materials are not the cause.
- A rebuilt retail map compiles to one visibility cell, so its sky room shows as a small floating city. The log says so.

Evidence: `F:/mrvn-light-ab/tf1cmp/`, `tf1cmp-mp_fracture/`, `tf1cmp-mp_airbase/` (`f2/` builds, `run-*/` captures, `f2.png`
sheets) and `F:/mrvn-light-ab/` (`meshray.py`, `litshade.py`, `cmpg.py`, `vs.py`, `kfit*.py`, `facmap.py`, `refl.py`, `bg0.py`).

## Titanfall 1: the sun's bounce fades with distance (28 December 2026)

Retail's SKY A holds the full bounce of the sky, but the sun's bounce only near the lit surface. remap carried both
across the whole map. It is not special to Angel City: light gathered from retail's own lightmaps exceeds retail's
SKY A by the sun's part on nearly all 28 maps.

**Cleanest case, mp_box.** A plain wall lit almost only by one sunlit floor. Without a loss its light would be the
same at every height. Retail's falls from the full value at the floor to the sky's part alone about 500 units up:

| Height | 0-96 | 96-192 | 192-288 | 288-384 | 384-480 | 480-576 |
| --- | --- | --- | --- | --- | --- | --- |
| Retail | 0.65 | 0.58 | 0.31 | 0.16 | 0.12 | 0.12 |
| No loss | 1.00 | 1.04 | 0.92 | 0.92 | 0.89 | 0.86 |

**What sets the reach** is the texel size of the *lit* surface. Below 24 units per texel nothing is left after about
1,000 units; above 200 units per texel three quarters is left at 4,000. Seen from above, Angel City and Nexus (16-unit
texels) keep the sun's bounce only in a strip of about 200 units along walls.

**The rule in remap (fitted).** A sunlit texel of side L passes on K / (K + fade) of its light, with
K = L^3 / 32 x both cosines / distance^2. Only the sun's first bounce fades. Worldspawn `_sunbouncefade` sets it: 1/16384 in
Titanfall 1, 0 (off) elsewhere.

- *Shape:* fitted to 26 maps, at points where the sun should dominate. Error 0.91 without it, 0.28 with it, 0.28 for maps
  left out of the fit. Harmony Mines and Zone 18 get slightly worse.
- *Strength:* the offline fit wants 1/256, which is too much in remap (Angel City and Fracture fall to about 0.6). It was
  chosen from bakes of three maps at 0, 1/16384, 1/4096, 1/1024 and 1/256. The two values differ because the offline gather is not
  remap's bake; that difference is not explained.

SKY A over retail, where both have the same sky. "Sunlit": median and spread of the log ratio on surfaces in the sun. "Total": sum over
texels with the same sky and sun:

| Map | Sunlit before | now | Correlation before | now | Total before | now |
| --- | --- | --- | --- | --- | --- | --- |
| Angel City | 2.10, 0.99 | 1.14, 0.88 | 0.847 | 0.874 | 1.25 | 1.06 |
| Fracture | 1.15, 0.71 | 0.85, 0.64 | 0.860 | 0.887 | 1.14 | 1.02 |
| Airbase | 1.04, 0.54 | 1.00, 0.50 | 0.947 | 0.955 | 1.04 | 1.03 |

**In game** (TFO, Angel City, 15 fixed cameras) the change cannot be seen: mean sRGB error against retail 0.0879 before, 0.0875 now.
Direct sun covers it on the surfaces concerned. The gain is in the lightmap.

**Not known: why.** No DLL or EXE of TF1, TFO, TF2 or R5Reloaded holds bake code, only lump readers, so the rule cannot be read from the games.
Valve's public VRAD drops patch pairs whose area x form factor is under a limit (`MakeTransfer`,
`TRANSFER_EPSILON`), which depends on size and distance in the same way, but its limit (1e-7) is far lower and applies to all light. A
limit on the number of lit texels per point (64-90 nearest) fits mp_box better than the rule does, but no one number fits
the other maps.

**Ruled out as the cause:** the sun's stored strength (equals the entity's on 30 maps), surface colours, cloud masks (two maps with
plain white masks show it too), clip brushes, props, averaging over patches, a second cosine, brightness, and any
map setting (`worldspawn` and `light_environment` have none). The earlier note that the bounce has no range limit was wrong: it tested sun
and sky together, and the sky's part has none.

Water does bounce light: Angel City's quay is lit from the sunlit sea, though TEXTURE_DATA gives that water reflectivity 0.

Evidence: `F:/mrvn-light-ab/angel/` (`wall.py`, `pool.py`, `topd.py` and its `t*.png`, `expo.py`, `pfade.py`, `ws.txt`),
captures `tf1cmp/run-g0`, `g1`, `g3`, bakes `co` (before), `s122` (now), `s120`, `s118`, `s116` in `F:/mrvn-light-ab/tf1cmp*/`, `cmpg.py`, `absl.py`.

## Cut-out world faces in the bake (28 December 2026)

Fences, grates and foliage that are world faces (`$compileflag alphashadow`) did not shade the lightmap at all in either
Titanfall. What retail does was measured at texels whose sun is blocked only by such a face:

- **Titanfall 2** follows the holes. On nine maps those texels keep 10-55% of the sun, about what two layers of the texture let
  through.
- **Titanfall 1** treats them as solid. On 28 maps grates and most fences block 90-100%, also through the holes. The exceptions
  are textures that are mostly empty: Angel City's sails (13% solid) block 27%, Fracture's hanging wires 17%.
- **Apex S3** stores no sun shadow for world texels, so nothing changes.

remap now follows this. For Titanfall 1 the holes count only when less than a quarter of the texture is solid; that limit is
fitted, no code was found. Regression: `cutout-shadow`, both games.

Rebuilt retail maps against retail. "Changed" are sampled texels whose sun shadow the new rule altered by more than 0.1:

| | Angel City | Fracture | Airbase |
| --- | --- | --- | --- |
| Cut-out world triangles | 2,311 | 4,886 | 3,505 |
| Changed texels, shadow error before | | 0.57 | 0.82 |
| after | | 0.10 | 0.04 |
| Retail in shadow, remap lit | 893 to 884 | 641 to 622 | 694 to 496 |

On Angel City the texels behind only a cut-out went from an error of 0.36 to 0.24. Recompile maps that have fences or
grates as world faces. The Titanfall 2 rule is checked by the fixture, not on a rebuilt retail map.

### Props reflect nothing in Titanfall 2 either

The same maps were baked with `_propalbedo` 0 and 0.08 (the default from 24 December 2026) and compared with retail's SKY A by
32-unit cells: median ratio, and median absolute log error in brackets.

| `_propalbedo` | Township | Stacks | Colony | Kodai |
| --- | --- | --- | --- | --- |
| 0.08 | 1.38 (0.87) | 1.26 (0.69) | 1.30 (0.66) | 1.08 (0.54) |
| 0.02 | 1.22 (0.83) | 1.05 (0.60) | 1.14 (0.54) | 1.01 (0.51) |
| 0 | 1.16 (0.83) | 0.97 (0.59) | 1.01 (0.43) | 0.98 (0.50) |

So the default is 0 in both Titanfalls: props stop bounced light and give none back. By mean, SKY A is now 1.46, 1.13, 1.11 and 0.96 times
retail's (1.62, 1.33, 1.18, 1.04 before). Apex props do reflect. The rule is fitted. In Northstar the change is too
small to see: seven views of Colony have an error of 0.016-0.069 with 0 and 0.015-0.069 with 0.08 (`.local/respawn/parity/cap-pa.out`).
(`pacmp.py`, `pafit.py`. The `.retail` files in `lighting-survey/dump` hold linearly decoded colours: do not compare with them.)

Evidence: `F:/mrvn-light-ab/` (`alphaw2.py`-`alphaw6.py`, `aw*.txt`, `cutflags.py`, `cuteval.py`, `tf1cmp*/co/`).

## Sun rays end at the sky (28 December 2026)

A map can hold several places, each inside its own sky shell. Academy 2, a Source port, has a moon base about
12,800 units from its main building along the sun's direction. Rays went on past the building's sky at 7,900 units
and met the base, so the building lost its sun: texels in three views that had sun in the 2 December build had none.

Sun and sky rays now end at the first sky surface (a sky brush, or a drawn sky mesh), for lightmaps, probes, the shadow
meshes and the cascaded shadow tree, in every game. Valve's public `vrad` does the same: its ray stops at the first surface,
and a sky surface counts as lit. Local lights still pass sky surfaces as before.

Retail can't confirm it: on Eden, Stacks and Rise only 0 to 2 of about 1,500-1,800 sun rays meet geometry behind a sky, so
the rule changes next to nothing there. Tests: `lightbake_tests.cpp`. Evidence: `F:/MRVN-custommaps-refresh-20261228`
(`sunray.py`, `sunmask.py`, `skystop.py`).

## Remaining work

Updated 6 November 2026; the earlier list predated work since done (bounce
lighting, the menu-stage `light_environment_volume`, shadow meshes, static-prop
probe indices, the TF1 bake, and baked maps loading in Northstar).

1. Add Apex season profiles. No cross-game bake equivalence is assumed from
   shared lump numbers.

## Bake time (1 January 2027)

Almost all of a slow bake is shadow rays to static lights: 48 of 57 seconds on Minecraft Glitch
(8,132 brushes, 64 lights, 2.1 million texels). Two changes in `Occluders` (`lightbake.h`) bring that
map's whole compile from 60 to 21 seconds, and every lump stays the same on Glitch and Quake E1M1:

- The ray trees split where the surface area heuristic expects the fewest box tests, not at the median.
- Each row of texels remembers the last brush that blocked each light and tries it first.

`lightbake_tests.cpp` (`checkRayTree`) compares the tree with testing every brush. Link-time
optimisation gained nothing on Windows. On Linux, `-O2` compiles Glitch in 65 seconds where `-Os` took 100.
