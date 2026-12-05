# Retail re-validation (5 December 2026)

Most retail facts that remap encodes were measured on one to seven maps. Each was
re-checked against every retail map available:

- **Titanfall 2:** all 36 maps, 23 multiplayer and 13 single player, from
  `C:/Games/Titanfall2/vpk`.
- **Titanfall 1 format:** the 17 maps shipped loose with Titanfall Online and the six
  TF1 samples in `.local/respawn/samples/tf-*`. The R1Delta install's VPKs were repacked
  on 4 December 2026 and tf2vpk can no longer read them ("non-eof chunk terminator must
  equal the block index"), so the other TF1 maps were not checked.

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
| Only the gameplay environment's sun reaches the lightmap | **no** | Each volume's region uses its own environment's sun: up to 408k texels on SP maps (TF2-32) |
| One shadow environment per light environment | 36 | |
| The menu stage's shadow environment is empty | **no** | Retail gives it one shadow mesh and one CSM node; remap gives it none |
| Lightmap header type is 1; pages are powers of two | 36 | |
| RTL is 9 bytes per texel embedded, 8 in the `.bsp_lump` sidecar; SKY is the same in both | 36 | The client reads the embedded copy |
| RTL C (the ninth byte) is nearly all zero | **0** | It counts the realtime lights reaching the texel: equal to the used slots up to 4, higher beyond. Nonzero on 9-52% of texels. remap writes 0; effect unknown |
| SKY B alpha is 255 | 36 | |
| Sun slots stay on fully shadowed texels | 36 | |
| Local lights that cannot reach a texel give up its slot | **2** | 17-24% of local slots keep a zero mask on most maps |
| Probe weights are 255 (99.4%) | 23 | The others 94.8-99% |
| Static props take the first probes, in order | 36 | |
| Probe spacing median about 56 units | 33 | Coliseum 128, Colony 156 |
| The probe reference's cubemap high bits are uninitialised | 9 | Zero on 27 maps |
| Cubemaps: one VTF 7.5, 256×256, BC6H, 9 mips, one frame per cubemap; stored ZIP with comment `XZP1 0`; no `env_cubemap` in the entity files | 36 | |
| One cubemap at the menu stage | 23 of 23 MP | |
| Mesh cubemaps: highest-priority `envmap_volume`, else nearest (80.3% on seven maps) | **9** | 60.8% over all 237,248 meshes: 74.9% inside volumes, 52.2% outside. Nearest-centre and nearest-box give the same. The real rule is unknown |
| TEXTURE_DATA reflectivity is zero | 36 | |
| Entity text ends with one NUL | 36 | |
| PHYSICS_COLLIDE holds only the terminator | **22** | The world model never has physics, but `fog_volume` brush models do (100 on 13 maps), as do three `trigger_no_grapple` on Angel City. remap writes none |
| Tricoll bevel lists never repeat a target | 36 | |
| Every primitive in a geo set shares the set's contents | 36 (and 17 TFO) | |
| World indices stay under 0x300000 | **24** | 0x300000 limits the indices drawn in one frame. 13 retail worlds are larger in total (`sp_beacon_spoke0` 1.41×, `mp_eden` 1.17×). **remap's warning and AGENTS.md corrected** |
| Entity partition table (14 MP maps) | **no** | Missed 25 classes used by retail, including `script_ref` (34 maps), `script_mover_lightweight` (20) and every SP `npc_*`; several fell into the BSP lump. **Regenerated from all 36 maps plus the lobby: 244 entries, none changed** |

## Titanfall 1 format (17 TFO maps, 6 TF1 samples)

All seven hold on all 23 maps:

- Point and spot flags are 6, 14 or 30.
- Order: ambient, sun, realtime spots (flag 14, then 30), realtime points, baked spots, baked points.
- RTL slots name only realtime (flag 14/30) lights, never the sun.
- TEXTURE_DATA reflectivity is set.
- SKY B alpha holds sun occlusion.
- PHYSICS_COLLIDE starts with the world model.
- There is one `light_environment`.

The TF1 partition table gained eight classes from TFO (`func_breakable`,
`trigger_multiple`, `prop_control_panel` and others); none changed.

## Open

- **TF2-32:** suns of volume-claimed environments.
- **Mesh cubemap rule:** about 39% of retail meshes don't follow it. Source picks the
  nearest cubemap visible from the surface; that is the next thing to test.
- **RTL C:** remap writes 0 where retail stores the light count. Test in game whether it
  matters.
- **Menu-stage shadow mesh,** and physics for `fog_volume` brush models: untested in game.
- **The other TF1 maps:** need a reader for R1Delta's repacked VPKs.
