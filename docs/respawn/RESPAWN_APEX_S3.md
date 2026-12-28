# Apex Legends S0–S3 compiler: S3 first

Started 20 November 2026. Goal: `remap -game apexlegends` produces maps that
load and play in Apex Legends seasons 0–3, verified first in Season 3 through
R5Reloaded, the playable build with a local harness. Written with AI; see
[AI.md](../../AI.md).

## Where the backend comes from

The Apex backend in `tools/remap/source/apex_legends/` is now the one from
[r5valkyrie/MRVN-Radiant](https://github.com/r5valkyrie/MRVN-Radiant), branch
`feat_lightmap_tweaks`, commit `2c5564d` (8 April 2026), which builds on that
fork's `main` (`5f7caa5`). It is GPL-2.0-or-later, like the files it replaces.
It replaced this fork's stub backend, which loaded in S3 but had **no
collision**: the player fell through the floor.

Before porting, the fork's own compiler was built unchanged and its output
tested natively. A dev-textured box rendered with lightmaps in the S3 client,
and ten line and hull traces matched the geometry. That made the fork the
right base. The other forks of MRVN-Radiant were checked on 20 November 2026
with GitHub's compare API: none except r5valkyrie (125 commits ahead of
upstream) carries Apex compiler work.

Changes made while porting (commits on branch `apex-s3-compiler`):

| Change | Why |
| --- | --- |
| Shared hooks: `_nocollision` func_groups, `-nolightmaps`, `-nolightprobes`, `-singlelightprobe`, `g_compileHandledEndBSP`, R5 lump names, phase/progress output | The backend needs them; Titanfall output is unchanged |
| Sky faces are not meshes for v47 only | Apex draws sky from portals and the sky lightmap; TF1/TF2 keep their sky meshes |
| Prop editor copies: `mdl/x.rmdl` finds `models/mdl/x.obj` | The compiler needs readable geometry to bound a prop and place its collision leaf; the game lump keeps the `.rmdl` name |
| Lightmap charts per face | The fork projected each merged mesh onto its first triangle's plane, so every wall of a one-material room shared degenerate UVs |
| 1024-wide lightmap pages trimmed to used rows | Matches retail headers (e.g. 1024×968); a test box went from 134 MB to 3 MB |
| Chart origins on the chart plane | Fixes texel positions on sloped faces |

## Tools

| Tool | Use |
| --- | --- |
| `tools/respawn/stage_r5_map.py` | Package a compiled BSP for R5Reloaded (client and server VPKs, all five `.ent` partitions, level `.rson`/`.kv`, a bounds script) and install/uninstall it. Only `mp_mrvn_*` levels; refuses to overwrite files it did not install |
| `tools/respawn/r5_dependencies.py` | Check an installed level: every world material, static prop and entity model is in a loaded pak, every reference of a custom pak resolves, its pak and asset versions are Season 3's, and which GUIDs two loaded paks share. `--strict` fails on a missing asset |
| `tools/respawn/cast_to_obj.py` | Convert RSX Cast model exports into OBJ editor copies for props |
| `tools/respawn/apex_native_regression.py` | Compile a fixture room, install it, load it on a dedicated R5 server through `r5_harness.py` and check traces against the fixture geometry |
| `tools/respawn/r5_harness.py` | The existing headless R5 controller ([RESPAWN_R5_HARNESS.md](RESPAWN_R5_HARNESS.md)) |

```powershell
# editor copies for props (RSX 2.4 CLI)
rsx_nogui.exe -nogui -export -exportfullpaths --exporttypes mdl_ --exportdir EXPORT R5R/paks/Win64/common_mp.rpak
python tools/respawn/cast_to_obj.py --tree EXPORT ASSETS        # writes ASSETS/models/mdl/...obj with material GUIDs

# compile, stage and test
remap.exe -game apexlegends -fs_basepath BASE -bsp BASE/mp_mrvn_x.map   # BASE/assets holds shaders/ and models/
python tools/respawn/stage_r5_map.py --bsp BASE/mp_mrvn_x.bsp --level mp_mrvn_x --output PKG --game R5R --install
python tools/respawn/r5_harness.py --game R5R --state-dir .local/h      # leave running
python tools/respawn/apex_native_regression.py --remap install/Release/remap.exe --game R5R `
    --connection .local/h/connection.json --work-dir NEW_FOLDER --assets ASSETS
```

remap also writes `mp_mrvn_x.stbsp`, which tells the client which texture mips to load; `stage_r5_map.py`
installs it as `stbsp/mp_mrvn_x.stbsp` ([notes](RESPAWN_TEXTURE_STREAMING.md)). Without it retail walls and props are blurred.

Tool textures (`tools/toolstrigger` and so on) come from the MRVN resource pack;
the r5valkyrie gamepack's `tools.shader` works. Map materials must be
in a pak the level loads: a retail one, or your own ([how](RESPAWN_APEX_MATERIALS.md)). `world/dev/dev_gray_512` is in
the World's Edge pak (`mp_rr_desertlands_64k_x_64k`), which `stage_r5_map.py` lists by default.

## Verified in Season 3

R5Reloaded SDK v2.3 (Flowstate scripts 4.1), dedicated server and rendered
client, 20–21 November 2026:

- **Fixture room** (`apex_native_regression.py`): 14 of 14 checks pass.
  Floor, ceiling, walls, block top and side, ramp at two heights, hulls
  against ceiling, block and wall, barrel side and top, trigger non-solid and
  trigger entity bounds. Traces stop about 1/32 unit short of a surface,
  which the tolerance allows.
- **Rendered client**: dev textures, per-face lightmaps with corner
  darkening and prop contact shadows, three `mdl/containers/barrel.rmdl`
  props, the sloped ramp.
- **Trigger**: a `trigger_multiple` spawns with its brush bounds, is
  non-solid and `IsTouching` reports the player only while inside.
- **Scale**: the recovered TF2 `mp_box` (274 entities, recovered render
  meshes, collision brushes) compiles in under 4 s to a 35 MB BSP, loads on
  the client and its floor traces match the spawn heights. Its TF2 materials
  render as the missing-material checkerboard, as expected.

Not yet verified in game: point and spot lights in the lightmap (the baker
follows VRAD, so a `light` without `_quadratic_attn` has constant falloff),
moving brush entities other than triggers, and multiplayer.

## Seasons 0–3 compared

**Use maps that shipped with Season 3 as the S3 reference.** R5Reloaded
also carries maps backported from later seasons. The `Apex s3` install is
build `R5pc_r5launch_N1094_CL456479` (30 October 2019); its Aqueduct and
Ash's Redemption VPKs are later additions, and Aqueduct (an Arenas map) is
a backport. The S3-native references used from 21 November 2026 are
World's Edge (`mp_rr_desertlands_64k_x_64k`, new in S3) and the Firing
Range (`mp_rr_canyonlands_staging`), extracted from that install.
Kings Canyon `mu1`/`mu1_night` also shipped with it.

Retail samples: S0, S1 and S2 Canyonlands, S3 World's Edge and Firing
Range (see [RESPAWN_SAMPLES.md](RESPAWN_SAMPLES.md)). All use rBSP 47,
header revision 30 and version 0 for every lump. Static props are 64-byte
records in every season (game lump version 47, same parented-prop tail).
Meshes and mesh bounds give the same record count at 28 and 32 bytes.

What the backported Aqueduct has that S0–S3 maps do not:

| | S0–S3 (shipped) | Aqueduct (backport) |
| --- | --- | --- |
| Lightmap header (0x53) | `01 00 00 00`; page sizes vary (1088×1032, 960×952, 384×328, 1024×968), multiples of 8 | `01 08 00 00` |
| Lump 0x61 | absent | BC7 copy of both lightmap planes, 2 bytes per texel |
| Lump 0x2B | empty | 28 bytes |
| PAKFILE (0x28) | `materials/maps/<map>/cubemaps.hdr.vtf` (stored zip) | empty zip |
| Real-time light data (0x69) | 6.5 bytes per texel (6.0 in external sidecars) | 6.5 |

So the earlier reading of 0x61 and the `0x08` header flag as "S3 features"
was wrong: they come from the later-season backport. The compiler writes
neither, which is correct for S3. Our output loads and renders in S3; one
output should suit all four seasons, an inference from matching layouts.

A lump-by-lump comparison on 28 November 2026
(`.local/respawn/apex-seasons-20261128/season_diff.py`) found no structural
difference between S0, S1, S2 and S3 maps:
- every lump has version 0;
- the lightmap header, the cubemap VTF and the entity partitions are the
  same;
- RTL sidecars are 6.0 bytes per texel.

Seasons 0–2 were dropped as targets on 28 November 2026, and Apex 1.0 is
Season 3 only. None of the local S0–S2 installs reached gameplay, even with
stock maps. S1 loaded a compiled map server-side and ran its level script
before stalling on the loading screen.

## Lighting, shadows and visibility (21 November 2026)

First measured on `mp_rr_aqueduct`, then re-checked on S3-native World's
Edge and Firing Range (see above), cross-checked against the R5 SDK's
`dlightprobe_t`, and tested in R5Reloaded. Everything in the table holds on
the S3-native maps, with the corrections in the next section.
The fork had each of these wrong in ways the engine tolerated without
crashing; what was fixed is listed with its in-game evidence.

| Data | Retail encoding | Fork | In game now |
| --- | --- | --- | --- |
| World lights (0x36) | Linear `_light` × brightness/255 (×100000 for `_pbr_falloff 1`); attenuation 1 + b·d + c·d² through (0,1), (d50,0.5), (d0,0), radius d0; flags 0x04 non-PBR, 0x20 PBR, 0x08 realtime, 0x10 no realtime shadows, 0x40 `realtime_shadows 2`, 0x80 `script_tweakable` (also sets 0x08); order ambient, sun, tweakable, realtime shadowed, realtime, static spots, static points. All 359 retail records match. | VRAD attenuation, 0x04 read as "PBR", 0x18 on every light | Matches retail |
| Mesh records (0x50) | After `triCount`: first vertex, last local vertex, vertex pool \| cubemap << 8, 0, 0, lightmap texel origin x, y, 0 (TF2's layout) | u32 offset, u32 count, type in the wrong field | A vertex count of 0 had made static lights wash the room white |
| Lightmaps (0x62) | Plane A RGBM `srgb(rgb)·(a/255·3.984375+0.015625)`, baked static and bounced light, no direct sun or sky; plane B mean direction of the open sky × sqrt(share of the hemisphere that is open, not cosine-weighted), alpha = sun visibility | RGBE in both planes | Coloured static lights with falloff; sun patch and pillar shadow through a sky opening |
| RTL (0x69, 0x7A), all seasons | Per page: u32 slot plane (four 6-bit slots, page byte), two BC5 visibility textures (slots 0/1, 2/3), one BC4 plane (zero); external sidecars omit the BC4 plane. Pages: 63 u16 hardware indices (world − ambients); 99.96% of retail slot lights lie within range under this reading | Not written | A realtime spot lights the floor with a realtime pillar shadow |
| Probes (0x65) | 12 SH values, sky vector, sun visibility, 4 weights at +0x20, 4 hardware indices at +0x24 | Indices at +0x18, `0x96` as first index | Characters checked in third person ([contents](#what-a-probe-holds-26-december-2026)) |
| Visibility (0x77–0x79, 0x25, 0x27) | One root per cell; internal nodes before leaves; unmixed child blocks; depth-first references; 0x25 subtree totals per internal node; 0x27 u16 per node | One ±50000 root, 8-bit count of every reference | 320 barrels all draw (the fork dropped objects past 255) |
| CSM (0x63, 0x64) | u32 refs: every shadow mesh plus shadow-casting props by object id; light-space node bounds | Shadow meshes only | Barrels cast sun shadows |

Each static prop without a lighting origin has a probe of its own (0x66 names it, no reference in 0x68 does; props that
share an origin [share a probe](#lighting-origins-and-cubemaps-of-props-27-december-2026)), sampled around its box
([rule](RESPAWN_LIGHTING.md#sky-vector-and-prop-light-27-december-2026)).
Static lights are baked into plane A, and RTL slots go to realtime lights only,
as in retail. Probes link both kinds
([below](#what-a-probe-holds-26-december-2026)).

Lump 0x61 (later seasons, header flag `0x08`) is a BC7 copy of the two
lightmap planes, two textures per page; S3 maps do not have it.

Lightmap shadow rays use `Respawn::Bake::Occluders` built from opaque world
brushes (sky brushes let rays out), replacing a scan of every triangle per
ray. Props and patches do not yet occlude baked light.

## Corrections from S3-native maps (21 November 2026)

Re-checking against World's Edge and the Firing Range confirmed the
world-light encoding (flag rule, falloff fit, cones, shadow fields), mesh
records, both lightmap planes (plane B alpha is 0 on every surface facing
away from the sun; its direction points mostly up), RTL planes and BC5
visibility, and the CSM reference split. It changed these:

- **Tree indices are 22 bits.** World's Edge has 135,338 visibility nodes,
  539,490 references and 211,364 CSM nodes. Node words are `count |
  index << 8 (22 bits) | bit 30`; small maps show bit 30 as a `0x40` top
  byte. Both trees now use 32-bit reference indices, lifting the old
  65,535-object limit. One root per cell (265 on World's Edge) and one per
  shadow environment (2 on the Firing Range).
- **Node order and totals.** Retail interleaves internal nodes and leaves;
  0x25 and 0x26 hold each node's subtree total up to the last internal
  node. Writing internal nodes first remains valid.
- **RTL pages** hold world index minus every ambient before it: the Firing
  Range has two light environments, so values are world − 2 (98.3% of slot
  lights within range); `HardwareLightIndex` already counts this way.
- **Probes reference static lights too** (World's Edge: 805k static and
  637k realtime references), and their SH excludes both. remap does the same
  since 26 December 2026 ([below](#what-a-probe-holds-26-december-2026)).
- **Cubemaps** are one VTF 7.5 in the PAKFILE: 256×256, one frame per
  cubemap, format 66 (Respawn-specific, about one byte per texel, probably
  BC6H), 9 mips, flags `0x420c`, and a `CMA` resource. The compiler does
  not write it yet.

## What a probe holds (26 December 2026)

Measured on Canyonlands S0, S1 and S2, the Firing Range and World's Edge; no code was found
for it, so the scales are **fitted**.

| Part | Retail S0-S3 |
| --- | --- |
| SH | Only light bounced off surfaces. No sky, no sun, no direct local light: under open sky the gradient points down, and beside a linked static light it is about 0.02 of that light |
| Gradient / average, open ground | About -1 (Titanfall 1 and 2: exactly -2) |
| Light links | The strongest four, static and realtime alike, in ascending order (World's Edge 804,946 and 637,149). Weight 255 on 94-97%. 2.3% of spot links are outside the cone |
| Sun | 0 or 8192 on 94-99% |
| RTL pages | List every static light, but no texel has a slot for one (0 of about 3.65 million slot entries on three maps) |
| Plane A | Holds the direct light of static lights, at 1.0-1.1 times the predicted strength, and none of a realtime light that has a slot |

remap now bakes these with `Respawn::Bake::bakeProbes`, the Titanfall baker, with a linear
factor of 2 instead of 4. Before, its SH also held sky, sun and static lights, which the engine
adds again from the sky vector and the sun visibility.

| Test town | Before | Now | World's Edge |
| --- | --- | --- | --- |
| Gradient / average, median | +0.72 | -1.08 | -0.97 |
| Probe irradiance / plane A on walls | 3.57 | 0.96 | about 3 |

The last row is open: retail's lightmap bounce looks like only 0.3-0.6 of what its own probes
imply (the ratio is 1.4-1.7 on Canyonlands).

In the R5Reloaded client the world looks the same with both compilers. A character near a static
light takes its colour from the link alone, so the Season 3 engine honours static links. One that
stands outside a red room is no longer tinted red. Season 30 stores static lights differently
([RESPAWN_FLOWSTATE.md](RESPAWN_FLOWSTATE.md)). `apex_probe_light_fixture` in
`compiler_regression.py` checks the rules. Evidence: `F:/mrvn-light-ab/apex13/`.

## Character lighting (26 November 2026)

Without a HIPRT SDK the fork's probe pass skipped every ray test: probes
got the full sky indoors (the same blue-grey ambient everywhere) and were
placed at the lowest mesh height, on the floor. `hiprt_trace.cpp` now takes
a CPU closest-hit function and uses it whenever no GPU scene exists; the
Apex lighting pass registers its brush occluders. Probes now sit above the
floor and their SH follows the scene (beside an orange static light
0.19/0.13/0.15, in an unlit corner 0.05/0.07/0.14). In R5Reloaded, third
person (`player.SetThirdPersonShoulderModeOn()`), the character is tinted
orange by the static light, lit from above under a realtime spot through
its probe light reference, and dark in the unlit corner.

This commit reached `main` only on 28 November 2026. `main` had re-fixed
the same bug separately (APEX-16 in `GOALS.md`): probe batch helpers, void
probes dropped, spot cones that rank light links instead of gating them, and
96-unit spacing. Both are kept. The floor grid now walks every floor down
each column, not only the top one.

## Light environments (28 November 2026)

The S3 Firing Range has two `light_environment` entities. `*0` is the
default. A `light_environment_volume` brush entity (`model *16`,
`lightEnvironmentIndex *1`, inline `*coll`) claims the range area for `*1`.

**Lump 0x05.** Each environment's ranges are contiguous:

| Environment | Shadow meshes | CSM nodes | CSM references |
| --- | --- | --- | --- |
| `*0` | 0–5 | 0–8 | 0–6 |
| `*1` | 6–29 | 9–3815 | 7–4561 |

- Each environment has its own CSM tree. Child and reference indices are
  absolute, so `*1`'s root is node 9.
- The alpha meshes (28 and 29) sit at the end of `*1`'s range.
- Lump 0x26 runs to the last internal node of all the trees.
- Lump 0x36 holds every ambient, then every sun, in environment order.

**Compiler.** It writes the same layout:

- Each shadow-caster triangle goes to the volume that holds its centroid.
  World meshes span regions, so they are split.
- Static props are assigned by the centre of their bounds.
- Lightmap texels, probes and cubemaps use their own environment's sun and
  ambient.

**In R5Reloaded** the environment that holds the camera lights the whole
view: its sun direction and colour, and its set of CSM casters. Volumes
therefore separate areas the player does not see together. Casters outside
the camera's environment cast no realtime shadow.

**A remap pitfall found on the way.** Brush entities carry an `origin` key set
to their model centre while their brushes stay in world space, so brush planes
must not be offset by it.

## Clip and water collision (19 December 2026)

The world BVH used to come from render meshes only. Nodraw faces make no render
mesh, so player clip, monster clip, caulk and water had no collision. The writer
now adds the nodraw sides of brushes whose contents are solid, clip, water or
slime (`CollectTrianglesFromMeshes`), except triggers and `*_volume` entities,
which keep their `*coll` path. A BVH leaf takes one surface property, so each
contents value gets its own subtree under a common root.

Retail S3 keeps these contents too: Kings Canyon has a pure water mask (`0x20`)
and World's Edge 11 masks with water, beside clip-only masks (`0x10000`,
`0x20000`). In R5Reloaded a compiled water box stops water and shot traces at
its top and lets solid, player and NPC traces through; a player-clip box stops
player traces only (GOALS APEX-11).

## Validator (26 December 2026)

`validate_records.py` accepts v47 files, with embedded lumps (remap) or `.bsp_lump`
files beside the BSP (extract a retail map's client VPK first). `apex_records.py` holds
the rules. Twelve retail maps pass with no issue and no warning: Kings Canyon (Season 0
and both `mu1` versions), World's Edge (three versions), Firing Range, both Aqueducts,
Party Crasher, Skygarden and Arena Composite. The rules were fitted on five of them; the
other seven were run once, afterwards. Every reference field set out of range on our own
map is reported.

An unknown lump version, a compressed lump, a partial record and a map revision other than
30 are errors. A lump without a rule is listed under `unchecked`, and a lump missing
from the archive is a warning.

What the rules say, beyond bounds (all fitted to the maps, unless noted):

| Data | Rule in retail |
| --- | --- |
| LEVEL_INFO (0x7B) | First decal mesh, first translucent mesh, first sky mesh; first prop object = sky mesh count rounded up to 64; prop count; sun; model count |
| Model count | One past the last model with meshes or collision. Trigger models come after it and have neither in the BSP: their collision is the entity's `*coll`. Each `.ent` header repeats it (`ENTITIES02 num_models=N`) |
| Object references (0x64, 0x78) | A world mesh, or first prop object + prop index; never in the gap between |
| Object trees (0x63, 0x77) | A subtree's references are one run, the node's own first. A node encloses its references |
| Subtree totals (0x25, 0x26) | Exactly the references below each node. The lump ends with the last node that has children, or a few leaves later |
| Collision tree (0x12) | About one node in twelve has two parents, never in a cycle |
| Shadow meshes (0x7F) | Opaque ones have material 0xFFFF. Type 2 occurs only on four empty meshes (Kings Canyon `mu1`) |
| Lightmaps | 0x62 8 bytes per texel, 0x69 6.5 (6 in `.bsp_lump` files), 0x61 2, present exactly when a page header has flag 8 |
| WORLD_LIGHT_PARENT_INFOS (0x37) | Lights that move with a brush model, 76 bytes: view matrix (3x4, rows right, up, back) and origin relative to the model, direction, u16 model, u16 light. Holds for all 157 records of Kings Canyon and World's Edge; the direction equals the light's normal. remap does not write it |

0x2B is not understood: 28 zero bytes on the arena maps, which have seven cubemaps, and
empty elsewhere.

**Found in remap.** LEVEL_INFO counted the models that have meshes, so a meshed brush
entity behind a trigger lay outside the count. It now follows retail. In the Season 3
client (`r5apex.exe`) the loader stores the value (RVA 0x20FA7E) and compares it with the
`.ent` headers (0x210350); the brush models themselves are created from the full lump
(0x255920). No other reader was found, so older maps should not misbehave.

## Collision tree and brush entities (26 December 2026)

Our tree was compared field by field with Firing Range, Aqueduct, Kings Canyon, World's Edge
and Arena Composite. The rules are fitted to those maps; no engine code was read for them.
Scripts and logs: `F:/mrvn-light-ab/apex02`, `F:/mrvn-light-ab/apex07`.

| Field | Retail | remap |
| --- | --- | --- |
| Unused child slot | The tree's bounds inside out, so no ray enters. Holds on 12 maps | Same now. It wrote the node's own box |
| Surface type (0x11, byte 2) | The `id` from the game's `scripts/surfaceproperties.rson`: 22 metal, 15 concrete, 87 silent for clip and sky | From the material's `$surfaceprop`: a name retail world surfaces use, or any id. Clip and sky get 87 without one. It always wrote 0 |
| Surface of a leaf | One surface property | Same now. Triangles of several materials shared a leaf and all got the first one's |
| Top bit of a static prop word | Set exactly on props with `solid` 7, mostly large rocks. What the engine does with it is unknown | Same now |
| Node mask, edge bits, box fit | Union of the children's masks; 7 for triangles; geometry inside the box | Already the same |
| Leaf kinds | Strips of one or two triangles, quads, bundles, hulls, shared nodes | Strips of up to 16, props, nodes. Left as it is: traces agree |

**`"solid" "0"` on a `prop_static`** was read as a missing key and became 6, so such props
collided. About 40% of retail's props have it.

**Brush entities had no collision on the client.** Retail writes a brush model around the
entity's `origin`. remap left it in world coordinates without one. The server collides with
both; the client's traces and movement prediction passed through ours, so a player standing
on a `func_brush` was at z 160.06 on the server and 159.13 on the client. Retail brushes on
Party Crasher and World's Edge are solid on both. remap now puts the origin at the centre of
the brushes, on whole units, after lightmaps are laid out in the world. A script that used a
brush entity's origin as an offset from 0 must add to `GetOrigin()` instead. An entity with an
`origin` key of its own is written as before (TF2 is not affected: its client collides with
both forms, `F:/mrvn-light-ab/fb28`): its brushes are relative to it, and its
lightmap is baked at the place the brushes have in the map file.

Checked in R5Reloaded with `apex_native_regression.py`: 21 of 21 on a dedicated server, 41 of
41 in the rendered client. `--mode client` runs every trace in both script VMs, including the
barrels, the brush entity and `TraceResults.surfaceName`.

## Contents and movers (26 December 2026)

**No retail Apex map uses the solid bit.** A surface (0x11) names a contents mask (0x10) that
lists what it stops. 0x1 is absent from 12 Season 0-3 maps and two Season 30 ones, and a trace
with mask 0x1 passes through the Firing Range floor in game. remap wrote 0x1 for everything
solid. Every script trace mask but water has that bit, so walls worked, but glass blocked
sight, chain link stopped bullets, and code that tests a single bit missed our walls.
Fitted to surface names on five maps:

| Material | Contents | Written for |
| --- | --- | --- |
| Solid | `0xEB1280`: opaque, physics, sound, bullets, sight and the player, NPC, Titan and operator clips | `$contentflag solid` (the default) |
| Glass, metal grate floors | `0xE31240`: the same without opaque and sight, with `0x40` | plus `$compileflag trans` or `alphashadow` |
| Chain link | `0xA30248`: clips only; bullets and sight pass | plus `$contentflag grate` |
| Sky | `0xFB1280`: solid and no climbing | `$compileflag sky` |
| Clip `0xA30000`, player clip `0xB10000`, NPC clip `0x20000`, Titan clip `0x300000`, sight `0x80000`, bullets `0x400000`, no airdrop `0x1000000`, foliage sound `0x400`, blocklight `0x80`, water `0x20` | as named | `$contentflag nonsolid` and the bits by name |

- **Sky brushes had no collision** in Apex: nothing stopped a player, grenade or bullet, and
  `hitSky` was never true. They are now solid, as in retail.
- Nodraw brushes with only a Titan clip, bullet, sight, sound, airdrop, ping, grapple or climb
  bit were left out of the BSP. They are now in it.
- Surface flags (0x11, first word): sky `0x404`, nodraw `0x680`, clip and sight blockers `0x480`,
  translucent `0x210`, other drawn surfaces `0x200`.
- A tree node holds the contents of everything below it (all 400,000 nodes checked). Nodes of
  static props hold the models' own contents in retail; remap writes `0xEB12C0`, which covers them.
  The root of a map with props had held only the solid bit.
- **`trigger_no_grapple` did nothing.** It is the one trigger class that keeps its brush model
  instead of `*coll` keys. Retail's model has bounds and one convex hull a brush; ours was a
  shell of triangles with bounds inside out, because nodraw brushes make no mesh. Both are
  now as in retail, and nodraw `func_brush` models have real bounds too.
- Hulls, in the BSP and in `*coll` keys, now write a four-sided face as two triangles unless it
  is a parallelogram: the quad record cannot hold any other shape.
- `validate_records.py` warns about the solid bit and about nodes that hide contents.

**In game** (R5Reloaded client, `F:/mrvn-light-ab/apex02/probe*.py`, results in
`F:/mrvn-light-ab/apex07/probe-p6`, `-p9` and `-r1`):

- 24 blocks, one per contents value, traced with 8 script masks and 30 single bits: all 912
  traces hit exactly when contents and mask share a bit.
- Wingman bullets and frag grenades stop at solid, glass, grate floors and bullet clip, and pass the
  other clips, sight and sound blockers and water. Bullets pass chain link; grenades bounce off.
- A `func_brush` parented to a script mover, moved 300 units and turned 90 degrees, is where it
  should be in the server's and the client's traces. So is one that a `script_mover_lightweight`
  in the map links to (`link_to_guid_0`, `parent_linked_ents` 1), with no script needed.
- A `prop_door` in the map opens, closes and collides in both states on both sides. The door
  is 60 units wide and hangs to one side of its origin.
- Ziplines: a sloped and a vertical one (`ZiplineVertical` 1, end 60 units above the floor) draw
  and carry a player to the end. Mounting with the use key works, and so does opening and
  closing the door with it.
- Triggers with retail's keys: `trigger_multiple`, `_slip`, `_hurt` (100 to 45 health in 5 s at
  damage 10) and `_out_of_bounds` (dead within 18 s) report a touch inside and none outside.
  A grapple aimed into `trigger_no_grapple` is refused, and pulls the player 400 units beside
  it; on World's Edge, 6 of 8 hooks inside the triggers' boxes were refused and 7 of 8 outside
  pulled. `trigger_no_zipline` is written as in retail, but its effect is not proven:
  `ZiplineGrenadeHasValidSpot()` was false everywhere, also on the retail Firing Range.
- Two Season 30 maps (Firing Range, Thunderdome) use the same masks, so Flowstate needs no other.

## Open work, in order

1. **Lightmap quality.** Patch and prop occlusion, bounce light, and filtering
   of the 32-ray sky term (jagged bands show on some walls).
2. **Brush entities.** `func_brush`, doors and movers work (see above).
3. **Cells and portals.** Maps get several cells by default
   ([below](#automatic-visibility-cells-26-december-2026)), and they cull
   ([measured](#culling-measured-26-december-2026)). Trees allow 22-bit (4,194,303) node and reference indices.
4. **Cubemaps.** Bake cubemaps and write `cubemaps.hdr.vtf` into the
   PAKFILE in the S3 format above.
5. **Navigation.** R5 maps use separate navmesh files; see [RESPAWN_NAVMESH.md](RESPAWN_NAVMESH.md).
6. **GPU baking.** The fork's HIPRT path is built only when its SDK is in
   `windeps/hiprt`; the CPU path is used otherwise.

## Automatic visibility cells (26 December 2026)

Apex maps now choose their visibility cells as TF1 and TF2 maps do
([rules](RESPAWN_TRICOLL_PORTALS.md#automatic-cells-23-december-2026)): without a
`_viewportals` key a brush-built map gets cells, and falls back to one, with the reason
in the log, when it cannot have them. Before, a map without the key had one cell.

Checked in the R5Reloaded client, same cameras, against a `"_viewportals" "0"` build
(share of pixels more than 40 levels apart, 640x360):

| Map | Cells | World meshes, one cell and automatic | Views | Largest difference |
| --- | --- | --- | --- | --- |
| Test town of retail size (`town46.py`) | 214 | 232, 1,073 | 60 | 0.15% |
| Gallery of 48 retail props and 24 materials | 31 | 25, 150 | 14 | 0.00% |
| Lockdown port | 99 | 260, 510 | 12 | 0.04% |

The town in the Season 30 client (Flowstate): no difference in 12 views. The room of the
five-game check, now 21 cells, passes its 14 traces in R5Reloaded and Flowstate.

**Light probes inside walls.** Cell splits add vertices, and with them one probe of a test
room landed on the outer face of a wall. The wall blocks every ray from such a point, so the
test for probes outside the map did not see it. remap now drops probe positions inside or
within one unit of an opaque brush. This also applies to maps with one cell.

The town's first ground, `world/concrete/concrete_floor_01_cracked_bm`, was not drawn in either
build; `world/concrete/dam_concrete_02` was. The cause was not looked into.

### Culling, measured (26 December 2026)

No convar locks world visibility in the Season 3 client, but it counts what it draws. `r5apex.exe` (R5Reloaded, SHA-256
`3d0c8e3fd688f09b7e31466de515ed03a4215696256947c9f429b31bfdc59a45`) has TF2's world index builder at RVA `0x22cc..`
and stores the frame's total at `0x266ED410`. The limit is 9,437,184 indices (`0x900000`, checked at `0x22ccca`),
three times TF2's, and 2,048 batches. Reading that value from outside gives the count for each view.

Share of a map's world indices submitted per view, at player height:

| Map | World indices | Views | Median | 90th percentile | Highest |
| --- | --- | --- | --- | --- | --- |
| World's Edge | 7,524,882 | 80 | 26% | 74% | 94% |
| Kings Canyon (Season 2) | 5,728,464 | 80 | 28% | 66% | 84% |
| Test town, 214 cells | 134,106 | 60 | 34% | 79% | 100% |
| Test town, one cell | 106,470 | 60 | 45% | 87% | 127% |

One cell goes over 100% because the sky view draws the world a second time. Per view, cells submit 93% of the one-cell
count at the median and under half in 12 of 60 views (the lowest is 2%). Views down open streets gain
nothing and cost up to 24% more, as splitting meshes along cells adds triangles.
Evidence: `F:/mrvn-light-ab/apex05/` (`count06.py`, `counts06.json`).

## Static prop runs, 27 December 2026

The static prop header (0x23, after the names) holds the prop count, the end of the props with opaque
materials and the start of the props with translucent ones. The two runs overlap: a table with a glass top
is in both passes. Aqueduct has 5,863 props, 5,857 and 5,833; Desertlands 456,842, 456,173 and 454,099;
Kings Canyon (S2) 433,026, 432,956 and 432,471. TF1 and TF2 have the same two words.

remap counted every Apex prop as opaque, so **glass on props was never drawn**, in Season 3 and in the Season 30
client. It now sorts them as it does for TF1 and TF2: by `_remap_prop_class`, by the class retail maps give the
model (`static_prop_classes.py --apex`, 158 of 2,554 models on six S0-S3 maps are not opaque), or by the
`$compileflag trans` of the model's materials. In R5Reloaded the top of `glass_coffee_table` and a beer glass
show with the new compiler and are missing with the old one (`F:/mrvn-light-ab/fs04/s3sheet.png`).
Existing maps need a recompile.

## Vertex colour and tangents (27 December 2026)

Found while asking why the rebuilt Firing Range (APEX-19) looked darker and less hazy than retail.

- **Vertex colour.** Bytes 16-19 of the unlit (0x47) and bump-lit (0x49) vertices are RGBA. RGB tints the surface and alpha
  blends the two layers of a `_bm` blend material, such as sand over rock. Opaque white is the common value: 1.93 of 2.47
  million bump-lit vertices on Kings Canyon, 2.29 of 3.1 million on World's Edge, 14,850 of 36,895 on the Firing Range. remap wrote
  `0x00FFFFFF`, alpha 0, on every bump-lit vertex, so a blend material showed only its rock layer. Its comment said -1 crashes the game;
  it does not.
- **Tangent.** The last word of a bump-lit vertex is the vertex-normal index of a unit tangent along +dP/du, with bit 31 set for
  a mirrored bitangent. On the Firing Range's map 97% and on World's Edge 99% of the checked triangles have a tangent within
  0.9 of that direction, and the bit follows the UV handedness on over 99%. remap wrote the normal itself. It now uses the same
  function as Titanfall 2, `Titanfall::MeshTangents`. The rule is fitted to retail data.
- **Tangent-space unlit (0x4A)** vertices get the tangent too. Their colour stays `0x00FFFF01`, the value on most retail ones.
- Flowstate's client BSP is made from the same file, so it had both faults. Recompile Apex and Flowstate maps.
- Colours come from recovered meshes (`.rsm`). Brushes and patches are white; the shader line `$vertexalpha`
  sets their alpha ([how](RESPAWN_APEX_MATERIALS.md#two-layers-28-december-2026)).
- **In game** (R5Reloaded, `F:/mrvn-light-ab/apex19/`, `p7`, `p8`, `shots/`): with retail's colours the sand is back in every view, with no
  crash. `compiler_regression.py` checks both fields.

**Fog and sky.** The rest of the difference was the test copy: it had no fog and no 3D sky. Retail's `env_fog_controller`,
`sky_camera`, panorama model and sun effect, put in the `.map`, came through remap and give retail's haze and sky.
The engine tests the 3D sky's depth at true scale (`skyscale` 1000). A map moved by D needs its `sky_camera` moved by
-D/1000 against the panorama, or the panorama's sea can cover the floor.

## Lighting origins and cubemaps of props (27 December 2026)

Measured on five retail builds (staging, Kings Canyon S0, S1 and S2, World's Edge); no code was found for it.

- **Flag 0x02** means that the prop is lit from its lighting origin (record +0x28). 12-18% of retail props have it.
  Props with the same origin share exactly one probe, for 100% of about 76,000 origins, so the rocks of one stack
  agree about the sun. remap set the flag on every prop and gave each a probe of its own.
- **What that probe holds** is fitted on 38 groups of the Firing Range. The sky is the mean of eight corners 32 units
  around the origin (rms 0.13). A group of several props is in the sun if any corner of any member's box sees it
  (21 of 22 groups; sampled at the origin only 16, and whole cliffs went dark). A single prop is in the sun if the origin
  is (15 of 16; by its own box 10). The exception is one rock stair that retail keeps dark.
- **Cubemap (+0x22, int16):** every retail prop names one, never -1: that of the nearest probe reference in space
  (99.7% on staging, 96.3% on World's Edge, 97.5% on Kings Canyon S2). remap wrote -1. TF2 has the same field in its low 16 bits
  ([notes](RESPAWN_LIGHTING.md#cubemaps-of-static-props-27-december-2026)).
- **Flag 0x10:** none of about 37,000 such props is in the sun's shadow tree. `disableshadows` now sets it and leaves the prop out.
  The meaning of 0x20 is unknown.

In a map, `lightingorigin` on a `prop_static` names an entity (an `info_target` or `info_lighting`) whose place lights
the prop. Give the parts of one rock formation or building the same one. `_remap_prop_lighting_origin` takes a point.

**Cubemaps under a new level name.** The game reads `materials/maps/<level>/cubemaps.hdr.vtf` from the BSP. A map
compiled under one name and staged under another lost its cubemaps, and bare metal was black.
`stage_r5_map.py` now renames them.

**Sky in the cubemaps.** The default (0.6 of the ambient) is fitted on TF2 and does not hold here: straight up,
retail's sky is 2.6-2.9 times the ambient on Kings Canyon and the Firing Range and 0.24 times on World's Edge. It is the
level's sky picture, so set worldspawn `_cubemapsky "r g b"` to its linear colour. The Firing Range needs about
`0.5 0.52 0.58`; without it the reflections of its main area were 2.7 times too dark.

**Shadow casters (28 December 2026).** Retail keeps out of the sun's shadow data what the sun cannot reach. Fitted on three
maps, with retail's own geometry:

| | Firing Range | Aqueduct | Party Crasher |
| --- | --- | --- | --- |
| Triangles the sun reaches that are in the shadow meshes | 97% | 90% | 87% |
| Hidden triangles that are | 4% | 1% | 1% |
| Props where the rule below gives retail's answer | 95.6% | 93.4% | 90.5% |

A prop is in the tree if the sun reaches any of 27 points of its box, 8 units out. Only the world hides it: counting other props as
blockers gives 58% on the Firing Range. remap now does the same; worldspawn `_remap_all_shadow_casters "1"` keeps everything.
Regression: `apex-shadow-casters`.

On the rebuilt Firing Range that leaves out 19,361 triangles and 798 props. Eight views in R5Reloaded show the same shadows
as before (mean brightness within 2%; `F:/mrvn-light-ab/apex19/`, `p16` and `p17`, `after18.py`).
A Flowstate test map draws its shadows as before too (`F:/mrvn-light-ab/fs08/run-fs2/`).

**Light links of props (28 December 2026).** Fitted on 1,461 props of the Firing Range: each light's strength (intensity x
falloff x cone) summed over the box corners that see it, strongest four. The set equals retail's on 55% of all matched props (36%
from one corner). Other weights and colour spaces do not do better. Near ties stay different, and one lamp more or less is visible
on bare metal: on one plate of the grate ramp retail took the weakest of three (0.30, 0.23, 0.20).

## Realtime light slots (28 December 2026)

A lightmap texel names at most four realtime lights. Measured on six retail maps (Kings Canyon S0, S1 and S2, the Firing
Range, World's Edge, Aqueduct); these are Titanfall 2's rules, which remap did not apply to Apex:

| | Retail | remap before | Now |
| --- | --- | --- | --- |
| Neighbouring texels hold a shared light in the same slot | 99.0-99.4% | 93.9% | 99.7% |
| Entries with visibility 0 | 13-17% | 0 | 23% |
| Of those, beside a lit entry | 94-98% | | 100% |
| A half shadow is stored as | 128 | 145 | 128 |

- The game filters visibility between texels but not the light number. So a light keeps one slot over a whole surface, and
  its slot reaches one texel further. Otherwise two lights' shadows mix at the seam (dark blocks on the Firing Range's sand).
- The light that adds most to a surface chooses first. One that finds no free slot is **baked into plane A at full strength**.
  remap dropped it. In retail the excess in plane A follows such a light (slope 0.73-1.31), and is absent where it has a slot.
- Visibility is linear and holds shadow only, not the spot cone (Titanfall stores the sRGB of shadow x cone).

This was the bluish light in the lower Firing Range: at its strongest place the baked light went from 0.31 to 0.89 of retail's
with the same colour (red, green, blue 1.15 0.95 0.90; retail 1.17 0.93 0.91).

**Ground at the foot of rocks.** A lightmap texel whose centre lies inside a prop takes its neighbours' light, in retail and in
remap. remap asked for more than half of the rays to end inside the prop. Overlapping rocks hide part of that, so one dark texel
counted as open and its darkness filled the patch: black specks along the cliffs. The limit is now a quarter (**fitted** on the
Firing Range), and a patch wholly inside a prop takes the light of the nearest open ground that faces the same way, at most
three texels away. Buried texels that stayed dark beside lit ground: 91 before, 43 now (retail keeps a third of these dark).

Six large lamps of the retail map (reach 6,000-25,000 units) stood outside the box that the test copy was cut from. Without
them bare metal had no highlights. When you copy part of a map, choose lights by reach, not by place.

Evidence: `F:/mrvn-light-ab/apex19/` (`adj2.py`, `cone.py`, `slot2.py`-`slot4.py`, `linkev2.py`, `plate.py`, `bury.py`, `bake16.txt`; maps `p13` before,
`p16` after), `.local/respawn/apex19-review/fr-sheet17a.jpg`, `fr-sheet17b.jpg`, `cmp17-d.jpg`, `cmp17-h.jpg`.

## Survival and every playlist (27 December 2026)

A town of our own (`mp_mrvn_modes`, one client, `playlists_r5_patch.txt` with `min_players 1`) was loaded under all 22
playlists. All load.

| Playlists | Game mode | Result |
| --- | --- | --- |
| `fs_survival`, `_duos`, `_solos`, `fs_ltm_mortalevoshields`, `fs_ltm_armedanddangerous`, `fs_fallingforever`, `fs_doormovementpractice`, `fs_grapplemovementpractice`, `fs_mantlejumppractice`, `survival_firingrange`, `survival_dev`, `menufall`, `dev_default` | `survival` | runs, no script errors in the first 14 s. A copy of `fs_survival` with a faster ring was played from the lobby through the flight, the landing and the ring |
| `fs_prophunt`, `fs_duckhunt` | own | runs, no script errors in the first 14 s; rounds were not played |
| `fs_dm`, `fs_1v1`, `fs_movementgym` | `fs_dm` | stops: no location for the map (`sh_gamemode_fsdm.nut`) and no voting room (`_GetVotingLocation`) |
| `fs_infected`, `custom_ctf` | own | stops: no location for the map |
| `fs_aimtrainer` | own | stops: no menu camera for the map (`CoolCameraOnMenu`) |
| `map_editor_deprecated` | own | stops: `mdl/base_models` is missing from its own asset list; not our map |

The stopping modes choose locations with a `switch ( GetMapName() )` in shared scripts, so a level script cannot
add a map. Add a case there, with `NewLocationSettings( name, [ NewLocPair( origin, angles ) ], cameraOffset )`.

What survival needs from a map:

- **Drop ship:** no entities. The level script must call `SURVIVAL_SetPlaneHeight` (0 otherwise, so the ship flies at ground level),
  `SURVIVAL_SetMapCenter` and `SURVIVAL_SetMapDelta`. `stage_r5_map.py` now writes them: 256 units under the sky above the
  first spawn, and a path that ends where the ground does. The rider hangs 525 units below the ship. Riders are exempt from the bounds
  check, by their parent: the `playerInPlane` net bool stays false in this install, even after a write, on World's Edge too.
  For the same reason the use key does not drop a rider early here; everyone lands when the flight ends.
- **Ring:** no entities. It starts at a radius of 65,000 and shrinks as the playlist's `deathfield_*` values say.
- **Loot bins:** `prop_dynamic` with `script_name survival_lootbin`, model `mdl/props/loot_bin/loot_bin_01_animated.rmdl`, `solid 6`.
  The model is in a pak every level loads.
- **Ground loot:** `script_ref` with `editorclass info_survival_weapon_location`. The game places it only on maps with a zone data table;
  the staged level script now calls `SURVIVAL_PlaceGroundItems()`.
- **Loot quality:** `script_ref` with `editorclass info_survival_loot_zone` (`zone_class` `zone_low`, `zone_medium`, `zone_high`,
  `script_radius`, `script_height`) or `info_survival_loot_hotzone`. Without one everything is `zone_low`.

Three bins held 3 to 6 items each and spilled all of them when opened; six ground points gave eight items. The map also has an
`env_exposure` for Season 30, which Season 3 ignores without harm. Also fixed: the stager only looked for a spawn in `_spawn.ent`, but
`info_player_start` is in `_script.ent`, so a map with nothing else sent stray players to the middle of its bounds. Not explained: the
client crashed (`r5apex.exe+0x4745B0`) once when this map loaded straight after World's Edge.
