# Respawn tools

Python and C++ tools for reading, converting, packaging and testing Respawn
(Titanfall, Titanfall 2, Apex Legends) maps alongside the `remap` compiler. They
were written with AI; see [AI.md](../../AI.md).

Run them from the repository root with Python 3.10 or later. Most are standard
library only. The map converters also need NumPy and Pillow:
`python -m pip install -r tools/respawn/requirements.txt`. Tools that import
each other expect this folder on the path: `$env:PYTHONPATH = 'tools/respawn'`.
Every tool prints its options with `--help`. The research notes in
[docs/respawn](../../docs/respawn/README.md) explain what each tool found and how
it was verified.

Finished maps built with the converters, with their exact recipes, are in
[Titanfall-2-Custom-Maps](https://github.com/taskinoz/Titanfall-2-Custom-Maps).

## Map converters

These produce a Northstar mod folder and ZIP, an editable `.map`, and JSON reports.

| Tool | Converts | Notes |
| --- | --- | --- |
| `build_minecraft_ports.py` | Java Minecraft world ZIP | [RESPAWN_MINECRAFT_PORTS.md](../../docs/respawn/RESPAWN_MINECRAFT_PORTS.md) |
| `build_tf1_quake.py` | Quake E1M1 to Titanfall Online and R1Delta | [RESPAWN_MINECRAFT_PORTS.md](../../docs/respawn/RESPAWN_MINECRAFT_PORTS.md#for-titanfall-1) |
| `tf1_port_assets.py` | VMT/VTF writer, sky box and kill volumes of the TF1 ports | |
| `minecraft_world.py` | Anvil/NBT reader used by the converter | |
| `minecraft_scenery.py` | Sky dome and menu stage used by the converter | |
| `build_source_ports.py` | Source 1 BSP (Half-Life 2, Team Fortress 2) | [RESPAWN_SOURCE_PORTS.md](../../docs/respawn/RESPAWN_SOURCE_PORTS.md) |
| `source_engine.py` | VPK, BSP v19-21, VMT, VTF and PHY readers | |
| `source_coverage.py` | Visible faces of a Source map that its port has no geometry for | |
| `convex_carve.py` | Cut convex brushes out of others (Genesis range) | |
| `minecraft_doors.py` | Iron doors and their hinges, for the Apex Minecraft port | |
| `build_source2_ports.py` | Counter-Strike 2 map, through Source2Viewer-CLI | [RESPAWN_SOURCE_PORTS.md](../../docs/respawn/RESPAWN_SOURCE_PORTS.md) |
| `source2_engine.py` | KV3, physics and glTF readers | |
| `build_northstar_test_mod.py` | Quake `.map` (E1M1 test) | [RESPAWN_NORTHSTAR_TEST.md](../../docs/respawn/RESPAWN_NORTHSTAR_TEST.md) |
| `build_quake_materials.py` | Quake textures to a TF2 material RPak | |
| `build_apex_coliseum.py` | Coliseum for R5Reloaded and Flowstate as a remap project | [RESPAWN_TF2_TO_APEX.md](../../docs/respawn/RESPAWN_TF2_TO_APEX.md) |
| `port_tf2_to_apex.py` | Superseded prototype: TF2 world spliced into an Apex BSP | [RESPAWN_TF2_TO_APEX.md](../../docs/respawn/RESPAWN_TF2_TO_APEX.md) |
| `repair_tf1_port.py` | Repairs a manual Titanfall 1 to TF2 port | |
| `build_box_genesis.py` | Authored `mp_box`-style test yard | [RESPAWN_BOX_GENESIS.md](../../docs/respawn/RESPAWN_BOX_GENESIS.md) |
| `build_collision_portal_test.py` | Patch and doorway collision test mod | [RESPAWN_TRICOLL_PORTALS.md](../../docs/respawn/RESPAWN_TRICOLL_PORTALS.md) |
| `build_apex_coliseum_materials.py` | TF2 textures into Apex material templates | |

## Packaging

| Tool | Writes |
| --- | --- |
| [`build_apex_s31.py`](../../docs/respawn/RESPAWN_APEX_S31.md) | Experimental Season 31 client RPaks and starpak from `remap -game apexlegends_s31` |
| `pack_vpk.py` | Uncompressed Titanfall 2 VPK 2.3 |
| `apex_materials.py` | RPak v8 for R5Reloaded with your own materials, textures and models, through RePak ([notes](../../docs/respawn/RESPAWN_APEX_MATERIALS.md)) |
| `stbsp.py` | Reads STBSP v8.0 and v8.1; keeps remap's file when packaging, or writes one without records |
| `build_minimap.py` | The minimap image and overview file for TF1, TF2 and Apex Season 3, drawn from the BSP ([notes](../../docs/respawn/RESPAWN_MINIMAP.md)); `build_tf1_package.py` runs it |
| `tf1_level_script.py` | TF1/TFO level scripts (evac points, turret client script); `build_tf1_package.py` runs it |
| `r5_dependencies.py` | Report of what an installed R5Reloaded level needs and does not have, wrong asset versions and shared GUIDs ([notes](../../docs/respawn/RESPAWN_APEX_S3.md#tools)) |
| `build_tf2_ain.py` | Titanfall 2 `.ain` (version 57) from a BSP and its Titan navmesh ([notes](../../docs/respawn/RESPAWN_NAVMESH.md#titanfall-2-ai-graphs-ain-version-57-26-december-2026)) |
| `tf2_dependencies.py` | Report of what a Northstar map mod needs and does not have ([notes](../../docs/respawn/RESPAWN_NORTHSTAR_TEST.md#checking-that-nothing-is-missing)) |
| `build_map.py` | One command, also in the editor's build menu, that compiles, bakes, checks, packages and stages a map for R1Delta, TFO, Northstar, R5Reloaded or Flowstate ([notes](../../docs/respawn/RESPAWN_BUILD_MAP.md)) |
| `asset_library.py` | Writes a level's retail materials and models into a project's `assets/` for the editor's browsers; not to be published ([notes](../../docs/respawn/RESPAWN_ASSET_LIBRARY.md)) |
| `tf2_cold_load.py` | Test of a Northstar map mod's zip in a new profile: missing assets, a cold load and a second load, or many with `--repeat N` ([notes](../../docs/respawn/RESPAWN_NORTHSTAR_TEST.md#checking-the-zip-from-a-clean-start)) |
| `mod_readme.md` | Tester README shipped in the Quake test mod |

## Inspection and recovery

`audit_tf1_lumps.py` compares v29 writer coverage, directory versions and selected
record validation across local BSPs; `--markdown` emits a per-lump checklist.
`prepare_tf1_baseline.py` builds original brush/patch geometry and shared native
checks. See the [Phase 2 notes](../../docs/respawn/RESPAWN_TF1_PHASE2.md) for the
commands, environment and limits of the resulting evidence.

| Tool | Does |
| --- | --- |
| `inspect_bsp.py` | Lists an rBSP's lumps and counts (read only) |
| `validate_records.py` | Cross-lump consistency checks for R1/R2 BSPs and Apex Season 3 (v47, through `apex_records.py`; needs numpy) |
| `static_prop_classes.py` | Reads which models retail maps store as partly or wholly translucent static props; writes `static_prop_classes.h` |
| `audit_tf2_budget.py` | World index budget against the engine's capacity |
| `game_lump.py` | GAME_LUMP inspection and relocation |
| `portals.py` | Cell and portal topology checks |
| `tricoll.py` | Triangle collision decoding and OBJ export |
| `rpak.py`, `rpak_apex.py` | TF2 v7 and Apex v8 RPak readers |
| `lighting.py` | Light and lightmap inspection, authored lights |
| `analyze_rtl.py` | Decodes RTL light slots per texel and tests them against lights and ray casts; summarises WORLD_LIGHTS fields |
| `decompile_bsp.py` | Recovers a TF2 scene as an editable map ([RESPAWN_DECOMPILE.md](../../docs/respawn/RESPAWN_DECOMPILE.md)) |
| `recover_collision_map.py` | Recovers collision brushes as a Radiant map |
| `extract_maps.py` | Extracts sample maps through tf2vpk |
| `probe_axial_order.py` | Scores brush-side orders against retail maps |
| `bake_direct.py` | Offline direct-light reference bake |

## Testing

| Tool | Does |
| --- | --- |
| `build_tf1_navigation.py` | Owned native AIN export and CRC packaging; requires ARES and pinned runtime ([guide](../../docs/respawn/RESPAWN_TF1_NAVIGATION.md)) |
| `tf1_navigation_crc.py` | Scoped v29 map/entity CRC and exclusive graph-copy adjustment; route acceptance remains separate |
| `preflight.py` | Before a push: all Python and C++ tests, GCC on changed sources, the regression set for three games and the links in the docs, side by side in about a minute |
| `check_map.py` | Defects of a compiled map that a picture would show: view past the map's edge, bad spawn points, missing sky camera, sun from below, cubemaps the game does not find. `build_map.py` runs it |
| `compare_bsp.py` | Two BSPs: identical or not, by lump and entity; what makes them unfit for a comparison of light; change in baked light |
| `compare_images.py` | Contact sheet of captures, with brightness ratios and warnings for missing materials, black pictures, other geometry and pixels that keep old frames |
| `capture_parity.py` | Two or more builds of a TF2 map, captured in Northstar from the same views at fixed exposure (needs the ARES checkout) |
| `compiler_regression.py` | Compiles the regression set with a given `remap` and compares, including the TF2 one-light-class-per-room world-light/flag fixture, paired opaque/alpha shadow-mesh emission, and two-environment shadow/probe isolation |
| `tfo_sentry_patch.py` | Applies/reverts a local, hash-checked patch that stops sentry-native 0.7.8 from overflowing NVIDIA D3D worker threads before TFO map load ([SOW_TF1_TFO.md](../../docs/respawn/SOW_TF1_TFO.md)) |
| `r5_harnessctl.py` | Sends requests to ARES's `r5_harness.py`, for `apex_native_regression.py`. The harnesses that load a map in each game are in [ARES](https://github.com/taskinoz/ARES/tree/main/harnesses/adapters) |
| `stage_r5_map.py`, `cast_to_obj.py`, `apex_native_regression.py` | Package/install compiled Apex maps for R5Reloaded, make prop editor copies from RSX Cast exports, and run the native S3 fixture checks ([RESPAWN_APEX_S3.md](../../docs/respawn/RESPAWN_APEX_S3.md)) |
| `test_*.py` | Unit tests: `python -m unittest discover -s tools/respawn -p "test_*.py"` |
| `CMakeLists.txt`, `*_tests.cpp` | C++ tests for the BSP reader, encodings, lightmap packing, bake and CSG; `relight_bridge.cpp` feeds `repair_tf1_port.py` into the native baker |

Build and run the C++ tests with:

```powershell
cmake -S tools/respawn -B build/respawn-tests
cmake --build build/respawn-tests --config Release
ctest --test-dir build/respawn-tests -C Release
```

TF1 water regression: the compiler suite includes separated/sloped water cells,
wet-cell world draw participation and Water/WaterBeneath shader profiles. Define
`$shadertype Water` on the volume material. remap adds the underside from the VMT's
`$bottommaterial`; to make your own, put `$shadertype WaterBeneath` on a
reverse-facing, render-only surface. Use `_viewportals 1` for split
wet/dry cells. These profiles apply to v29; they do not package retail material
dependencies. Native evidence is in [Phase 2](../../docs/respawn/RESPAWN_TF1_PHASE2.md).

Reproduce the original rectangular water room without editing a BSP:

```powershell
python tools/respawn/prepare_tf1_water.py --remap install/Release/remap.exe --output .local/respawn/water-room
```

The new output directory contains source, BSP and spawn sidecar, material shader
profiles, shared `checks.json`, wet/dry cell checks and compiler/BSP hashes.
Pass its `maps/` directory and `mp_tf1_water` to either ARES native adapter.
Keep the spawn sidecar with the BSP when staging or renaming the map. Retail
materials are referenced but not included; R1Delta's `--material-files` accepts
an explicit local VMT/VTF dependency tree. This fixture tests two floor rays and
three views; it does not establish buoyancy or gameplay compatibility.

To distinguish surface visibility/material staging from the runtime Water shader,
add `--diagnostic-texture LOCAL.vtf`. The generator uses unique `ares_water/`
names and emits magenta/cyan UnlitGeneric VMTs plus the supplied texture under
`material-files/`; pass that directory to R1Delta's `--material-files`. Compiler
water profiles and geometry remain intact. A visible diagnostic surface proves
that control can draw; it does not verify refraction, fog or Water shader parity.
The generated manifest identifies this diagnostic mode. No VTF is bundled here.

The generator also emits `buoyancy-checks.json`: sequential wet/dry drops of
`models/containers/box_large_cardboard.mdl`, sample recording and coarse endpoint
height ranges. Pass this file to each adapter; R1 requires locally supplied
`--model-files`. Use ARES `physics_observations.py` with the matching standalone
PHY, `--floor 1 0 --motion 1`, to check the dry body's support and tail-window
translation. Checking wet `--motion 0` currently fails because the floating box
keeps bobbing. Zero entity-reported velocity alone does not establish rest.
This is a controlled sample; it does not establish broad buoyancy compatibility.


Add `--basin` to enclose the pool with solid banks, or `--flooded` to extend
water to all four room walls. These options are mutually exclusive. The flooded
layout has no dry floor: it validates wet cells on both sides, keeps spawn points
and the third camera above water, and omits `buoyancy-checks.json` rather than
emitting a misleading wet/dry pair. All three layouts compile and validate.
The same flooded BSP has a clean sampled underwater TFO view and retains the
R1Delta black band; this is a diagnostic comparison, not full water acceptance.

Audit the known direct Water dependencies in explicitly supplied local trees:

```powershell
python tools/respawn/audit_tf1_water.py --source LOCAL_MATERIAL_TREE --shader-source LOCAL_SHADER_TREE --material world/water/water_mp_angelcity_cheap --output water-dependencies.json
```

The audit follows `$bottommaterial`, checks known texture references (including
HDR-only cubemaps), distinguishes runtime render targets, and requires both
`water_ps40.vcs` and `water_vs40.vcs`. It records SHA-256 hashes and fails missing,
empty or linked resources, bad VTF headers and unsupported dependency syntax.
It supports direct `Water` VMTs and the `TextureScroll`/`WaterLOD` proxies used by
the native control. Patch/includes, conditions, other shaders/proxies and unknown
texture/material parameters fail explicitly. It does not decode textures or
shader caches, discover dependencies of other shaders/models, or resolve mounted
VPKs. A pass is a bounded file audit, not a complete package or visual check.

Use `pack_tf1_shaders.py --source LOCAL_SHADER_TREE --map mp_name --output NEW_DIR`
to package supplied `shaders/fxc/*.vcs` caches into a shader-only map VPK.
R1Delta's native Water control needed this VPK load path in November 2026; loose cache
files alone did not restore the surface. R1Delta 5.0.10 does load your own shaders loose:
`build_tf1_shader.py` compiles them and `build_tf1_package.py --assets` ships and checks them
([notes](../../docs/respawn/RESPAWN_TF1_LUMPS.md#your-own-shaders)). Supply materials, textures, models and entity
sidecars separately. Neither command extracts or bundles retail assets.
`build_tf1_package.py --shader-vpk DIR` accepts both the generated
`englishclient_<map>.bsp.pak000_dir.vpk` + `client_<map>.bsp.pak000_000.vpk`
pair and older fixtures whose directory was renamed to `client_<map>..._dir.vpk`;
unrelated or mismatched VPK names still fail.

`validate_records.py` also parses v29 embedded entities and declared `ENTITIES01`
partitions with `entity_text.py`. Duplicate output keys survive parsing. The
default partition-table sidecar takes precedence; invalid syntax, unsafe names,
case aliases and missing/linked/oversized files fail. Entity counts describe
syntax coverage, not spawn or objective correctness. For v29 it also checks the
sprp v12 static props, the stored-zip PAKFILE and realtime-light texel slots
(retail facts in `docs/respawn/RESPAWN_TF1_LUMPS.md`). Retail differences the
engine tolerates go to the report's `warnings` and do not fail validation.

`prepare_tf1_triggers.py --remap PATH --output NEW_DIR` compiles an original
floor, pilot spawns and axis-aligned/rotated trigger brushes, then writes shared
ARES `triggers` checks and compiler/source/BSP hashes. Entity origins translate
model-local brush coordinates. Touch checks use controlled player repositioning;
they do not certify walking or modes. No retail assets are bundled.

Add `--titans` to `prepare_tf1_triggers.py` to include an ARES native atlas
NPC support probe. It uses each runtime's own atlas settings name, verifies
sampled alive/native state and support/motion, then destroys the NPC. It is not
an AI navigation, piloting or combat check.


`prepare_tf1_objectives.py --remap PATH --output NEW_DIR` creates an original
v29 Hardpoint initialization fixture, shared ARES mode/spawn/floor checks and
compiler/source/BSP hashes. It references a base-game terminal model without
bundling assets. It does not certify captures, scoring, respawns, AI navigation
or human matches. See the TFO harness guide for Core135's CP dialogue-routing
issue and explicit temporary compatibility option.

Add `--capture` to the Hardpoint fixture builder to require natural match start,
a neutral-to-friendly capture, native trigger contact and a team-score gain via
the shared ARES `cp_capture` probe. The sampler does not set ownership or scores.
One capture/hold passes in both runtimes with the documented TFO compatibility
setup; contested/recapture, navigation and multiplayer acceptance remain open.

### Controlled lighting comparisons

`compare_lighting.py MANIFEST.json --output REPORT.json` measures two 8-bit sRGB
captures and writes a difference PNG beside the report. It checks the image
hashes and requires matching camera poses, FOV, resolution, fixed-exposure
settings and capture methods. Capture metadata must come from the native run.
Map and engine SHA-256 hashes identify both inputs.

The manifest contains `reference` and `candidate` objects with `image`,
`image_sha256`, `map_sha256`, `engine_sha256`, `capture_method`,
`camera: {origin: [x,y,z], angles: [pitch,yaw,roll]}` and
`render: {fov: 90, resolution: [1280,720], exposure: {method: "fixed", value: 1}}`.
Image paths are relative to the manifest. Add recorded render controls inside
`render` when needed. Both records must agree on them.

Optional `roi: [x,y,width,height]` limits the measurement to corresponding scene
pixels. Optional `limits` maps metric names to upper bounds, for example
`{"mean_absolute_srgb": 0.02}`. Without limits the report contains measurements
and sets `within_limits` to `null`. Metrics include absolute sRGB error and
linear-light Rec.709 luminance error, RMSE and the 95th percentile. Values are
normalized to 0–1. A violated limit returns exit status 1. Invalid capture
metadata or changed image files return 2.

The tool applies the supplied scene correspondence. Keep geometry, materials,
camera and exposure controls appropriate to the question being tested, and
retain the capture commands and native readbacks with the manifest. The
comparison performs no image registration or exposure fitting.
