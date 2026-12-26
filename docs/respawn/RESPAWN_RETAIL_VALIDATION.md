# Retail re-validation (5 December 2026)

Most retail facts that remap encodes were measured on one to seven maps. Each was
re-checked against every retail map available:

- **Titanfall 2:** all 36 maps, 23 multiplayer and 13 single player, from
  `C:/Games/Titanfall2/vpk`.
- **Titanfall 1 format:** all 29 TF1 maps (28 multiplayer and `mp_lobby`) from the
  R1Delta install, and the 17 maps shipped loose with Titanfall Online.
  - R1Delta repacked the install's VPKs on 4 December 2026 in its own format.
    tf2vpk reads them with [the R1Delta patch](../../tools/respawn/tf2vpk/README.md).
  - The BSPs are byte-identical to the retail samples in `.local/respawn/samples/tf-*`.

Scripts and per-map results: `.local/respawn/lighting-survey/` (`validate_all.py`,
`assumptions.py`, `summarize_assumptions.py`, `recheck.py`, `tf1_checks.py`,
`partitions_check.py`, `survey.py`, `envrule.py`). Lighting statistics and in-game plane
edits are in [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#all-36-retail-tf2-maps-5-december-2026).

`validate_records.py` reports no issue on any of the 59 maps, but it checks only
selected cross-lump rules.

## Titanfall 2 (36 maps)

| Claim in remap | Holds | Notes |
| --- | --- | --- |
| World-light flags: suns 24, ambients 0, points and spots {4 or 32} + {0, 8} + {0, 16, 64} | 36 | |
| World-light style is always 0 | 36 | |
| World-light order: ambients, suns, spots, points | **4** | Actual order: ambients, suns, realtime spots, realtime points, baked spots, baked points (36 of 36). **Fixed in remap.** |
| Point and spot attenuation constant is 1; falloff reaches 0 at the radius | 36 | |
| `_light`/`_ambient` → intensity is `(c/255)^2.2 × brightness/255` | 36 | |
| Exactly one light environment has no volume (the gameplay one) | 36 | SP maps too |
| Only the gameplay environment's sun reaches the lightmap | **no** | Each volume's region uses its own environment's sun: up to 408k texels on SP maps. **Fixed (TF2-32)** |
| One shadow environment per light environment | 36 | |
| The menu stage's shadow environment is empty | **no** | Retail gives it one shadow mesh and one CSM node. **Fixed:** each environment now owns the casters inside its volume |
| Lightmap header type is 1; pages are powers of two | 36 | |
| RTL is 9 bytes per texel embedded, 8 in the `.bsp_lump` sidecar; SKY is the same in both | 36 | The client reads the embedded copy |
| RTL C (the ninth byte) is nearly all zero | **0** | It counts the realtime lights reaching the texel: equal to the used slots up to 4, higher beyond. Nonzero on 9-52% of texels. remap writes 0; effect unknown |
| SKY B alpha is 255 | 36 | |
| Sun slots stay on fully shadowed texels | 36 | Only next to sun-lit texels: 99.6-100% of mask-0 sun slots are one texel from a lit one (5 maps, `lighting-survey/sun_dilation.py`). remap kept them everywhere until 20 December 2026 |
| Props flagged `0x10` cast no shadow | 10 | None of them is in the cascaded shadow tree (0x64); Source's `STATIC_PROP_NO_SHADOW`. remap now leaves them out of the tree and of the lightmap occluders |
| Static props shadow sky visibility | 3 | No: where props darken remap's sky factor from 0.65-0.86 to 0.06-0.08, retail's stays at 0.57-0.84 (Township, Stacks, Colony; `prop_dark.py`). remap's sky rays now see the world only |
| Static props shadow sun masks with their render meshes | 3 | With their collision models (PHY): sun-mask error against retail 0.029/0.039/0.063 against 0.033/0.070/0.152 for render meshes (Township, Stacks, Colony; `sun_compare.py`). Colony's atmosphere shell has no PHY and blocks no sun in retail. TF1 differs: its drawn models shade the bake ([notes](RESPAWN_LIGHTING.md)) |
| Every prop not flagged `0x10` is in the cascaded shadow tree | 3 | Only props the sun reaches: remap's 27-point sun test agrees with retail on 93.5%, 96.4% and 92.7% of props (`csm_compare.py`) |
| Meshes with one vertex type and material sort form one unbroken run | 36 (and 6 TF1 maps) | The engine draws at most 2,048 batches. remap's order needed 11,009 on Kodai. **Fixed** |
| Each visibility and shadow node's subtree is one run of references from its `objRef` | 4 (and all 29 TF1 maps) | The client draws the whole run when the node is wholly in view. remap left 0 on inner nodes. **Fixed**; `validate_records.py` checks it |
| MDL vertices need a 90 degree turn for prop boxes | **no** | They are in game axes: 98.9-100% of boxes match retail without it, 14-27% with it (4 maps). **Fixed** |
| Local lights that cannot reach a texel give up its slot | **2** | 17-24% of local slots keep a zero mask on most maps |
| Probe weights are 255 (99.4%) | 23 | The others 94.8-99% |
| Static props take the first probes, in order | 36 | |
| Probe spacing median about 56 units | 33 | Coliseum 128, Colony 156 |
| The probe reference's cubemap high bits are uninitialised | 9 | Zero on 27 maps |
| Cubemaps: one VTF 7.5, 256×256, BC6H, 9 mips, one frame per cubemap; stored ZIP with comment `XZP1 0`; no `env_cubemap` in the entity files | 36 | |
| One cubemap at the menu stage | 23 of 23 MP | |
| Mesh cubemaps: highest-priority `envmap_volume`, else nearest (80.3% on seven maps) | **9** | 60.8% over all 237,248 meshes: 74.9% inside volumes, 52.2% outside. Nearest-centre and nearest-box give the same. Brush sides follow Valve's `Cubemap_FindClosestCubemap` (**Fixed** 23 December 2026: Glitch 14% to 93%, Township 56% to 83%); Kodai still differs |
| TEXTURE_DATA reflectivity is zero | 36 | |
| Entity text ends with one NUL | 36 | |
| PHYSICS_COLLIDE holds only the terminator | **22** | The world model never has physics, but `fog_volume` brush models do (100 on 13 maps), as do three `trigger_no_grapple` on Angel City. remap writes none |
| Tricoll bevel lists never repeat a target | 36 | |
| Every primitive in a geo set shares the set's contents | 36 (and 17 TFO) | |
| World indices stay under 0x300000 | **24** | 0x300000 limits the indices drawn in one frame. 13 retail worlds are larger in total (`sp_beacon_spoke0` 1.41×, `mp_eden` 1.17×). **remap's warning and AGENTS.md corrected** |
| Entity partition table (14 MP maps) | **no** | Missed 25 classes used by retail, including `script_ref` (34 maps), `script_mover_lightweight` (20) and every SP `npc_*`; several fell into the BSP lump. **Regenerated from all 36 maps plus the lobby: 244 entries, none changed** |

## Titanfall 2 in game (5 December 2026)

Each test edits one thing in a retail map, using
`.local/respawn/lighting-survey/claim_edit.py`, which edits the embedded lump and its
`.bsp_lump` sidecar.

- **Setup:** the edited map loads under a new name in Northstar. It is captured from seven
  fixed views at locked exposure (`parity_capture.py`) and compared with the unedited map
  (`measure_parity.py`).
- **Reading the numbers:** an unedited copy captured in its own session sets the noise:
  mean sRGB error 0.0014–0.0086 and luminance ratio 0.996–1.009. That noise is mostly
  moving cloud shadows.

| Test (map) | Luminance ratio | Mean sRGB error | Verdict |
| --- | --- | --- | --- |
| Unedited copy (Stacks) | 0.996–1.009 | 0.0014–0.0086 | noise floor |
| RTL C all 0, as remap writes it (Stacks, 316,600 texels changed) | 0.999–1.017 | 0.0024–0.0088 | no effect |
| RTL C all 4 (Stacks) | 0.997–1.012 | 0.0017–0.0083 | no effect |
| PHYSICS_COLLIDE empty, as remap writes it (Wargames, three `fog_volume` models) | 0.990–1.003 | 0.0002–0.0197 | no effect (repeat noise up to 0.0257) |
| remap Stacks rebuild, light order now retail, against the old order | same ratios as the old build (1.40–2.51, ±0.01) | same | order is neutral |

What follows:

- **RTL C** does nothing visible. Leaving it 0 is safe, so TF2-33 is closed.
- **`fog_volume` physics:** Wargames' fog looks the same without its physics data. Whether
  the engine uses that data for anything else, such as the intro pods' own fog, is
  untested.
- **The light order** changes nothing visible. It now matches retail anyway.

### Cubemaps (6 December 2026)

**A renamed map reflects the engine's fallback cubemap.** The client looks for
`materials/maps/<level>/cubemaps.hdr.vtf` in the pakfile. Under the test name
(`mp_mrvn_parc`), the retail `mp_lf_stacks` entry was never found.

- This affected every `parity_capture.py` run before 6 December, retail baselines
  included.
- The first round of cubemap tests looked like "no effect", even with every mesh's cubemap
  removed. Those results are void.
- The capture script now renames the entry. It's the same length, so the rename happens
  in place, in both the BSP and its sidecar.

**Reading the numbers:** with the real cubemaps, an unedited copy sets the noise at
0.0027–0.0093 mean sRGB error.

| Test (Stacks) | Luminance ratio | Mean sRGB error | Verdict |
| --- | --- | --- | --- |
| Unedited copy | 0.987–1.015 | 0.0027–0.0093 | noise floor |
| Every cubemap solid magenta (8×) | 1.215–1.671 | 0.165–0.239 | world and props reflect magenta |
| Magenta, and every mesh with no cubemap (0xFF) | 1.010–1.447 | 0.064–0.170 | world surfaces lose the magenta; props, which use their probe's cubemap, keep it |
| Every mesh on cubemap 0 | 0.996–1.040 | 0.013–0.032 | visible change |
| Mesh cubemaps by remap's rule (401 of 1,763 meshes changed) | 0.988–1.009 | 0.0025–0.0069 | no visible change |

What follows:

- **The mesh byte is read.** The client reflects the mesh's own cubemap.
- **Remap's rule is good enough on Stacks.** Where it differs from retail, it picks a
  cubemap that looks the same. TF2-34's 61% match matters less than it seemed.
- **Earlier remap-against-retail comparisons** (the Stacks rebakes in
  [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md)) also had the fallback on both sides. Their
  remarks about specular need redoing.

### Light environment volumes (TF2-32, 6 December 2026)

remap now lights each `light_environment_volume`'s region with its own environment.

- **What it does:** texels inside the volume get that environment's sun slot and its
  ambient in SKY A. World meshes and static props inside the volume cast into that
  environment's shadow meshes and cascaded-shadow tree. The gameplay environment owns the
  rest.
- **Probes and cubemaps** outside the volumes still see only the gameplay sun.
- **Fixture:** `.local/respawn/tf2-32/build_tf232.py`, a sealed yard with a raised box. An
  orange gameplay sun lights it from the north-east; a blue volume sun lights it from the
  south-west.

| Build | In Northstar |
| --- | --- |
| Volume away from the yard (remap's old behaviour everywhere) | orange, the box's shadow falls south-west |
| Yard inside the volume, sun slots only | blue, no box shadow: the volume's shadow environment had no casters |
| Yard inside the volume, with per-environment casters | blue, the box's shadow falls north-east, toward the blue sun's far side |

So a sun draws cascaded shadows only from its own shadow environment's meshes. That
explains why retail gives every environment casters: `sp_hub_timeshift`'s three own 13,
16 and 16 meshes, and each MP menu stage owns one.

## Titanfall 1 format (29 TF1 maps, 17 TFO maps)

All seven hold on all 46 maps (`tf1_checks.py`; the 29 TF1 maps were added on
6 December 2026):

- Point and spot flags are 6, 14 or 30.
- Order: ambient, sun, realtime spots (flag 14, then 30), realtime points, baked spots, baked points.
- RTL slots name only realtime (flag 14/30) lights, never the sun.
- TEXTURE_DATA reflectivity is set.
- SKY B alpha holds sun occlusion.
- PHYSICS_COLLIDE starts with the world model.
- There is one `light_environment`.

### In game: patched Titanfall Online (5 December 2026)

R1Delta now loads Titanfall 2 maps, and its players use this project, so it no longer
checks TF1 claims independently. TF1 tests use Titanfall Online with the Sentry patch
(`tfo_sentry_patch.py apply`, left applied; `revert` undoes it). Unpatched, TFO overflows its stack in the
NVIDIA driver before the menu.

- **Setup:** retail `mp_angel_city` from TFO's `assets_dump`, with one change made by
  `.local/respawn/lighting-survey/tf1_edit.py`, loads under its own name. Six views are
  taken from spawns and one from above. TFO can't lock exposure, and the player lands a
  few pixels differently each launch.
- **Reading the numbers:** a second unedited launch sets the noise: luminance ratio
  0.842-1.003 and mean error up to 0.028.

| Change | Luminance ratio (views 1-6) | Looks |
| --- | --- | --- |
| Unedited, second launch | 1.000 1.000 0.842 1.003 0.999 1.000 | same |
| SKY B alpha all 0 (sunlit) | 1.001 1.005 0.970 1.008 0.999 1.003 | same |
| SKY B alpha all 255 (blocked) | 0.997 1.007 0.991 1.005 0.999 0.991 | same |
| SKY A zeroed | 0.959 0.890 0.904 0.824 0.978 0.990 | darker shade |
| TEXTURE_DATA reflectivity 0 | 1.001 1.005 1.004 1.006 0.999 1.000 | same |

What follows:

- **SKY A** is read: removing it darkens shaded areas by up to 18%.
- **SKY B alpha:** the sun-occlusion alpha that retail stores, and remap now writes, has
  no visible effect in these views. Cascaded shadow maps draw the sun's shadows.
- **Reflectivity** has no visible effect at run time; it matters only to a compiler's
  bounce pass.

The TF1 partition table gained eight classes from TFO (`func_breakable`,
`trigger_multiple`, `prop_control_panel` and others); none changed.

**Entity partitions on all 29 TF1 maps** (`partitions_check_tf1.py`, 6 December 2026):

- **One class was missing:** `env_tonemap_controller`, which `mp_airbase` keeps in the BSP
  lump. The table now has 73 classes from 46 maps.
- **Editor classes:** retail writes all 11,031 `info_particle_system_clientside`
  entities to `_fx.ent` as classname `info_particle_system` with an `editorclass` key.
  remap's TF2 writer already did this; the TF1 writer kept the editor class as the
  classname. **Fixed.** The `tf1-editorclass` regression fixture checks it, along with the
  two `info_target_fx` classes, which were already right.
- **`info_target_clientside` in `_fx.ent`:** the 963 found there are all
  `info_target_fx_clientside` under their retail classname. The 189 in `_script.ent`
  have no editor class. The table's Script entry is right for those.

## Open

- **Mesh cubemap rule:** about 39% of retail meshes don't follow it. On Stacks the misses
  look the same; check a map with glossy floors and more distinct cubemaps.
- **Stacks rebake comparison:** redo it with real cubemaps on both sides.
