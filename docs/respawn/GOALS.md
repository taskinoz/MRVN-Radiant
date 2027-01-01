# MRVN-Radiant goal list: retail-compatible, retail-complete maps

Started 27 November 2026. This replaces the scope-of-work documents
(`SOW_*.md`), which are closed and kept as the evidence record behind each item
here.

**The goal:** MRVN-Radiant can author, compile, light, package and ship a map
that loads and plays in each target runtime like a retail map. "Compatible" means
the runtime accepts the map and nothing renders, collides or plays wrongly.
"Complete" means the map can use every feature retail maps of that game use.

| Release | Target | Runtime pin |
| --- | --- | --- |
| 1.0 | Titanfall 1 | R1Delta 5.0.10 (`%LOCALAPPDATA%/R1Delta/current`; informative only since 5 December 2026: it now loads TF2 maps and its players use this project, so it can't check TF1 claims) |
| 1.0 | Titanfall Online | TFORevive Core `135` with the local Sentry patch (left applied; `tfo_sentry_patch.py revert` undoes it): the TF1-format benchmark |
| 1.0 | Titanfall 2 | Northstar (`R2OneHashReplay` profile; pin by `Northstar.dll` hash. `R2MapHarness`, named in older notes, held the same files and was removed on 1 January 2027) |
| 1.0 | Apex Legends Season 3 | R5Reloaded SDK 2.3, `R5pc_r5launch_N1094_CL456479` |
| 1.1 | Apex Legends via R5Flowstate | `R5pc_r5-301_J28_CL11570498_FSv30_1`, game version `v3.0.1.28`, SDK `R5FlowstateSDK005` |

Navigation was previously deferred to "version 2" in
[RESPAWN_COMPATIBILITY.md](RESPAWN_COMPATIBILITY.md). It is in scope here,
because a retail-complete map needs AI and titan navigation.

## How to use this list

- Each item is one thing that is missing, wrong or unproven. Tags:
  - `[missing]`: not implemented.
  - `[wrong]`: implemented, but writes a value known or suspected to differ from
    retail.
  - `[unproven]`: implemented, but no in-game check yet.
  - `[research]`: the format or engine behaviour is not decoded yet.
- Tick an item only after an in-game check in the named runtime with a pinned
  compiler hash. Record the evidence path under `.local/respawn/` next to the
  tick. A written lump, a passing parser or one load report is not enough.
- Keep TF1 and TFO results separate even when the BSP is byte-identical. Never
  carry an item from TF2 to Apex because the lump numbers match.
- Retain failing runs as evidence.

---

## 0. Shared work (all targets)

- [x] [Map compatibility follow-up, 30 December 2026](MAP_COMPATIBILITY_REVIEW_2026-12-30.md).
  Navigation reporting, stricter asset checks, collision limits, stock sky
  fallback and packaging checks landed locally on 30 December.
  - Closed 31 December 2026 ([results](MAP_COMPATIBILITY_REVIEW_2026-12-30.md#follow-up-31-december-2026),
    evidence in `.local/respawn/compat31/`). The Apex map-change crash was a harness probe on a freed server VM
    (fixed in ARES) and an October prototype BSP that remap did not write; remap's map held 20 seconds on both
    sides of a map change in three launches. Flowstate's full map draws. The irradiance volume is opt-in, as the
    client skips it. All 216 teleports and 6 pushes of the surf maps go where the original maps say.
  - What only people can check is in "Blocked on you": SURF-RIDE.

### Build, process and release

- [x] **ALL-01 Commit the outstanding work** `[missing]`: the slot-margin
  fix, targeted spots for TF2 and Apex, the `tf2-targeted-spot` regression and
  the docs are uncommitted on `main`.
  - Done 27 November 2026: committed. The Quake-port and TF1→TF2 asset tools
    the first audit called untracked are already tracked.
- [x] **ALL-02 One compiler build, all runtimes** `[partial]`: one hash must
  pass the native fixture set for every target.
  - Repeated 1 January 2027 with `main` at `4d8ea06` (remap `19006f8f...`) and ARES `main`: 14 of 14 again in
    each game, server and client for R5Reloaded (`F:/mrvn-light-ab/all02-main/`). The harness calls the views in
    Northstar and Flowstate black, as in December: the room has two lamps and no sunlight. The bright ceiling in
    TF1 and TFO is the fixture's sun, which points up; with a correct one it is dark (`run-tfo-sundown/`).
  - Closed 26 December 2026: CI's Windows build of `da93b90` (remap `c9d81e1f...`), with
    `build_map.py`, built one room for all five games. The 14 line and hull checks of
    `apex_native_regression.py` pass in each: R1Delta, TFO, Northstar, R5Reloaded (server and client)
    and Flowstate, 14 of 14 (`F:/mrvn-light-ab/all02/`: `run.py`, one `.json` per game). Lamps draw
    in the views of R1Delta, TFO, Northstar and Flowstate. This is collision, brush entities, spawns
    and loading; the lighting fixtures have goals of their own.
  - 2 December 2026: compiler `ff8b52b4ce54bd89bb5063e455a8b0fe81976e5737e4f01db18a6173bf50c476`
    passed 78 compiler regression reports (37 v29, 31 v37, 10 v47) with zero
    issues. Fresh targeted-spot BSPs passed native floor/hull checks in R1Delta,
    TFO, Northstar and Apex S3; Flowstate rendered three views of the same v47
    build converted for its client. This establishes a shared baseline, not a
    replay of every feature fixture. TFO retains the documented local Sentry
    patch and uses window captures. Evidence: `.local/respawn/four-gates-20261201/`
    (`compiler-pin.json`, `compiler-regression/results.json`, native reports).
    Apex S3 also loaded in the rendered client and produced three engine captures
    (`apex-rendered/report.json`); these are visibility evidence, not measured
    spot-cone or shadow parity.
- [x] **ALL-03 Regression for the realtime slot margin** `[missing]`: a
  tracked fixture that fails if realtime light slots lose the ±1 texel margin.
  The margin fixes stepped spot edges in TF1, TFO and Apex.
  - Done 27 November 2026: `tools/respawn/lightbake_tests.cpp` lights a
    30-unit disc and checks the texels one and two steps outside the cone.
    Building with centre-only scoring fails it. The Apex writer's own copy of
    the slot code (`apex_legends_lightmaps.cpp`) is not covered by this test.
- [x] **ALL-04 Image comparison harness** `[partial]`: every lighting gate needs
  matched-camera, exposure-matched captures against a retail control.
  - 2 December 2026: `compare_lighting.py` validates capture hashes, matched
    camera/render metadata and fixed exposure; reports sRGB and linear-light
    errors and writes a difference image. A native Northstar retail Coliseum
    repeat control passed: sRGB MAE 0.00186036 against a chosen 0.02 limit,
    with exposure override/min/max read back as 1 before and after capture.
    This measures repeatability only. The preserved-retail candidate timed out
    reaching client-ready after 150 seconds; authored-bake parity remains open.
    Evidence: `.local/respawn/four-gates-20261201/retail-repeat-measurement.json`
    and `lighting-capture-report.json`.
  - 3 December 2026: first authored-bake measurement. remap's rebake of retail Coliseum
    (identical geometry) against the byte-identical retail BSP, both loaded under new
    names: 0.0055-0.0089 sRGB error on sunlit floor away from the spawn (repeat noise
    0.002), luminance within 4.3%. Loading under a new name alone darkens retail by 25%,
    so compare like with like. One map, one camera, sun and sky only; local lights and
    other maps remain. See [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#rebake-against-retail-coliseum-3-december-2026).
    Spot-lit models in the menu stage show no difference beyond the scene's own animation
    (0.003-0.019 error against 0.010-0.049 between captures of one build).
  - 3 December 2026, second map: `mp_lf_stacks`, seven cameras, the rebake against
    the byte-identical BSP (both renamed). The first rebake was off by 0.11-0.20 (repeat
    noise 0.001-0.006): no sun shadows at all. Three remap bugs, now fixed: the
    gameplay sun was assumed to be environment 0 (19 of 23 retail maps use *1); the
    decompiler's tool brushes occluded the sun; untextured shaders bounced with
    albedo 0.9. Shadows now match retail, but the default bounce still leaves the
    image 1.5-4x too bright (0.19-0.34); `_bouncescale 0.2` gives 0.05-0.11. See
    [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#rebake-against-retail-stacks-3-december-2026).
  - 27 December 2026: Stacks again, seven cameras, default bounce: 0.020-0.030 error, luminance 0.98-1.08
    (3 December: 0.19-0.34). It found props without sunlight and black props in TF2, both fixed
    ([notes](RESPAWN_LIGHTING.md#sky-vector-and-prop-light-27-december-2026)). In Apex the retail
    Firing Range, rebuilt, was compared at eight cameras (APEX-19).
    Evidence: `F:/mrvn-light-ab/apex19/` (`stacks-final.png`, `fr-sheet6.png`).
  - Done 27 December 2026: Titanfall 1. Angel City, Fracture and Airbase rebuilt and compared in TFO at
    28 cameras: 0.015-0.074 error where exposure had settled (Angel City was 0.10-0.19). It found five faults, all fixed: no
    cloud shadows, tree and prop shadows missing from the bake, too much bounced light, black props in
    walls, and collision brushes shading recovered maps
    ([notes](RESPAWN_LIGHTING.md#titanfall-1-against-retail-27-december-2026)).
    Evidence: `F:/mrvn-light-ab/tf1cmp*/f2.png`.
- [x] **ALL-05 Editor-to-game workflow** `[missing]`: one editor action per
  target profile that compiles, bakes, packages and stages the map, with clear
  errors and a reproducible manifest.
  - Done 26 December 2026: `build_map.py`, two entries per game in the editor's build menu, and the
    scripts in the release ([notes](RESPAWN_BUILD_MAP.md)). Started from the editor for Northstar.
    The packages it made loaded in Northstar (twice in one launch), TFO and R5Reloaded with the right
    traces (`F:/mrvn-light-ab/bm/`: `cold1`, `tfo1`, `r5run.py`). R1Delta and Flowstate followed with
    ALL-02. That found two faults, both fixed: Flowstate refused a staged mod because of the
    script's marker file, and its packager wanted textures for `nodraw` surfaces.

### Editor and entity definitions

- [x] **ALL-06 Entity definitions match retail** `[missing]`: the gamepacks
  define 23 classes (TitanfallOnline), 23 (Titanfall2) and 2 (ApexLegends). The
  ENT partitions of six retail TF2 maps alone use 70 distinct classes, before
  counting the BSP entity lump. Each game needs every retail class with its
  keys, spawnflags and partition (`env`, `fx`, `script`, `snd`, `spawn`).
  - Progress 27 November 2026: each gamepack now has a generated
    `retail_entities.ent` covering every retail class the hand-written
    `entities.ent` lacks: 45 (TitanfallOnline, from TF1), 71 (Titanfall2) and
    76 (ApexLegends). It lists each retail key, with a default only where most
    retail entities share the value.
  - Radiant lists every class of each gamepack with no XML error (HV-03).
  - 26 December 2026: every key and spawnflag of the four packs is described
    (`tools/respawn/entity_keys.py`), from the 441 key fields in TF2's `server.dll`, the
    game scripts and Valve's public code. Each text says when a meaning is inferred or
    when nothing in the games reads the key. Spawnflags are checkboxes.
  - TF2 triggers and `envmap_volume` were listed as points, so nobody could draw them as
    brushes. They are brush classes now.
  - Spawns, drop pods, dropships, hardpoints and flags show our own marker shapes with
    their size and direction (`build_editor_models.py`); the models named before were in
    no download. Seen in the CI-built editor from the
    gamepack folder, in all four games (`F:/mrvn-light-ab/bm/ed2-*.png`).
  - That check found a fault in the first version (commit 4bea76a only): `trigger_hurt` and
    `trigger_out_of_bounds` had some flag bits twice, and the editor stopped at startup in the
    TF1, TFO and TF2 packs. Fixed, and `test_gamepacks.py` now checks it.
- [x] **ALL-07 Separate TF1 gamepack** `[missing]`: TF1 and TFO share the
  `TitanfallOnline` gamepack. R1Delta requires things TFO doesn't, such as
  `info_intermission`, the ±16384 envelope and per-map model VPKs.
  - Done 26 December 2026: **Titanfall 1 (R1Delta)** is its own game in the
    editor, with the R1Delta build entries and a hand-written
    `info_intermission` that states both rules. Titanfall Online keeps its own
    entries. Map format, compiler game and the other 67 classes are the same;
    `test_gamepacks.py` fails if the two packs drift apart. Per-map model VPKs
    no longer matter: R1Delta 5.0.10 mounts all of them.
  - Opened in the editor: 68 of 68 classes listed, no XML error, and each
    pack's Build menu shows its own two entries
    (`F:/mrvn-light-ab/bm/all07*`, `all07-menus.png`).
- [x] **ALL-08 Asset browsers** `[missing]`: browse and place retail materials
  and models from VPK (TF1/TFO), RPak v7 (TF2) and RPak v8 (Apex) without
  extracting them by hand. Apex props need RSX Cast exports converted with
  `cast_to_obj.py` today.
  - Done 26 December 2026: `asset_library.py` ([notes](RESPAWN_ASSET_LIBRARY.md)) fills the project's
    `assets` folder with a level's retail materials and models. Seen in the editor's browsers for TF1,
    TF2 and Apex (build 3d99f14), and maps made with them checked in TFO, Northstar and R5Reloaded.
    Evidence: `F:/mrvn-light-ab/all08/` (`ed-tf1-0.png`, `ed-tf2-0.png`, `ed4-apex-0.png`, `sheet.png`).
- [x] **ALL-12 Entity partitions match retail** `[wrong]`: the writers routed
  classes to the BSP lump and `.ent` files by hand-written prefix rules. TF2
  used TF1's rules, putting 43 of 90 retail classes in the wrong place
  (lights, triggers, game-mode markers). The two Apex rule lists disagreed with
  each other and with retail on 20 of 50 S3 classes.
  - Done 27 November 2026: `tools/respawn/entity_corpus.py` surveys retail maps.
    Every class sits in exactly one partition per game (5 TF1, 14 TF2 and 6 Apex
    maps). The generated `tools/remap/source/respawn/entity_partitions.h` now
    routes all 231 known classes. The old rules remain only for classes retail
    maps never use.
  - Apex inline `*coll` collision now follows retail: triggers and volumes
    only, not `func_brush`.
  - Checked in game: the TF2 targeted-spot map (lights now in `_env.ent`)
    renders identically in Northstar (`native-run-partitions/`), and the Apex
    map loads and spawns in the S3 client (`apex-cube-run/`).

### Lighting baker (shared `lightbake.h` and the Apex copy)

- [x] **ALL-09 Light styles** `[research]`: authored `style` bakes as a
  constant light with a warning on TF1/TF2. TF2 ignores the record field at
  runtime. Apex still copies `style` into the record without a retail check.
  Decide per game whether any switchable or flickering light path exists
  (entity I/O, server-set style strings), and implement it or document that it
  doesn't exist.
  - Done 27 November 2026: no game has a style path in the record. All 3,123
    TF2 records and all 31,262 Apex S0–S3 records have style 0. A style-2
    record changed nothing in Northstar or R1Delta (TF1-15). All three writers
    now bake styled lights as constant lights with a warning. Script-driven
    light switching is a separate gameplay feature (TF2-14).
- [x] **ALL-10 Default fill level** `[wrong]`: the `_ambientscale` default 0.04
  was calibrated on Coliseum, the dimmest retail map. Decoded retail SKY A
  medians span 0.013–0.277, so no single default matches retail. Choose a
  per-map calibration rule backed by captures.
  - 19 December 2026, from the TF1 and TF2 world shaders: the sky ambient reaches surfaces
    only through SKY B (`c_skyColor`). SKY A holds no sky term, as the survey found (SKY A
    does not follow the ambient), so the `_ambientscale` share remap bakes into SKY A adds
    the ambient twice.
  - 19 December 2026: with retail albedo in the test projects, the default bake (bounce 1,
    `_ambientscale` 0.04) is close to retail in game on Stacks and Township (TF2-13), and its
    SKY A is lower than retail's, not higher. The double-counted ambient above still
    stands; its share of SKY A changed luminance by 1-2% on Stacks.
  - Decided 23 December 2026: 0.04 stays, for every map. Retail has no such fill (Stacks'
    darkest SKY A texels are 0), so there is no per-map rule to copy. Without it the typical
    SKY A error against retail grows on all four maps: Stacks 0.84 to 0.88 (log2), Township
    0.84 to 1.01, Colony 1.14 to 1.29, Kodai 1.05 to 1.57. It stands in for the indoor light
    still missing on Colony and Kodai; drop it when that is found (TF2-13). In Northstar the
    default gives 0.89-1.20 times retail's luminance on the four maps.
    Evidence: `.local/respawn/light-ab/fill.py`, `dark3.py`.
  - Changed 24 December 2026: the default is now 0, for TF1, TF2 and Apex. The missing indoor
    light came from decoding retail's SKY A as linear when it is sRGB (TF2-13).
- [x] **ALL-11 Bake quality** `[missing]`: TF1, TFO and TF2 have one diffuse
  bounce and chart filtering. Apex has no bounce. In Apex, props and patches
  don't occlude baked light, and the 32-ray sky term leaves jagged bands on some
  walls.
  - 29 November 2026 (APEX-19): Apex props now occlude baked light, and the
    sky term is rotated per texel and filtered.
  - 30 November 2026 (APEX-19): Apex now has one diffuse bounce, patch
    occlusion, and no bands or mottling.
  - Found 30 November 2026, not changed: with no editor image, remap's white
    placeholder gives TF1/TF2 bounce an albedo of 0.9 for that material.
  - Closed 24 December 2026: all engines solve bounces until they converge and send rays across
    the whole map; the placeholder reflects 0.1 (TF1/TF2, measured) or 0.2 (Apex); props and
    patches block baked light. In-game checks: TF2-13, APEX-12, APEX-19 and TF1 E1M1 in TFO
    (`.local/respawn/light-ab/srgbtf1/`). Apex's history is in APEX-19.
- [x] **ALL-13 Heap address in the Apex sky-ambient light** `[wrong]`: in some
  Apex builds the `emit_skyambient` world light's `normal.x/.y` (lump 0x36,
  +0x18) holds a 64-bit heap address that changes run to run, where it should
  be zero. Seen in the `apex-alpha-shadow` and `apex-probe-placement`
  regression outputs back to 27 November 2026, so it predates the APEX-16
  work. **Fixed 28 November 2026.** There was no stale pointer: the normal was
  never written. `WorldLight_t ambient = {}` does not zero `Vector3` members,
  because `BasicVector3()` (`libs/generic/vector.h`) is user-provided and empty,
  so they keep stack garbage. Every remap lump record that was declared with
  `T x{}` / `= {}` now uses `ZeroedRecord<T>()` (`remap.h`). A before/after
  regression compare changes only Apex lump 0x36; every other lump in every
  game is byte-identical, and Apex output is now identical run to run. The
  `apex-probe-placement` fixture asserts that sky-ambient normals are zero.
  Maps rebuilt with the fix load and render in R5Reloaded (the APEX-18 run,
  28 November 2026).

---

## 1. Titanfall 1 — R1Delta (release 1.0)

Working today: authored v29 maps load and finish; there are paired R1Delta/TFO
replays for lighting, vertex formats, props and masks; Hardpoint captures and
scores; sun, baked, realtime point and aimed spot lights render with smooth
edges.

### Map format

- [x] **TF1-01 `PHYSICS_TRIANGLES` not emitted** `[missing]`: the only populated
  retail lump the writer omitted.
  - **Closed 30 November 2026.** remap now writes it, for TF1/TFO and TF2
    (`tools/remap/source/respawn/physics_triangles.h`): one convex hull per
    triangle header with SOLID, WINDOW or GRATE contents, none for the rest.
    TF2's Lagoon and mp_box use the same layout and rule for every header.
    When a hull's vertices lie more than 256 indices apart, the header starts
    with copies of them, so a hull always fits.
  - **R1Delta 3.0.5** (`.local/respawn/tf1-phystri-20261129/`, `ab.py`):
    - Coliseum port with its patches forced solid: crashes in
      `vphysics.dll+0xBC19` without the lump (2 of 2), loads with the native
      one (4 of 4). The normal port also loads (2 of 2).
    - Barrels dropped on a curved patch floor: native hulls hold 12 of 12,
      the empty lump 1 of 12, hulls from `physics_triangles.py` 0 of 12.
  - **TFO:** the solid Coliseum never loaded without the lump (5 sessions,
    up to three attempts in three of them) and loaded 3 of 3 with it, using
    the harness's retries. Some attempts crash at startup with any build. Drops
    fall through with either build, as TFO's known VPhysics instability does.
  - **Northstar:** dropped weapons rest on the same floor with either build
    (24 of 24 each), so TF2 shows no change.
  - **Regression:** 75 results pass. Before the TF2 writer was added, 0x46 in
    four TF1 patch maps was the only lump that changed. The new
    `check_physics_triangles` fails on the old compiler.
  - **Correction to 29 November:** the Coliseum lump tested then was an
    all-null table (none of the port's 63 headers is solid in TF1), so it
    showed that a missing lump crashes, not that the generated hulls work.
    The script's hulls fail on remap's large headers: up to 11,260 units of
    geometry lie outside them. `build_tf1_package.py` still patches BSPs from
    older compilers to avoid the crash, but those maps should be recompiled.
  - **Limits:** hulls are simplified to 170 faces; the compiler warns above 2
    units (worst seen 5.5 on Coliseum, 11.5 on the wave fixture). Load time with
    the lump on retail Angel City: 8.0 to 12.0 s, against 11.9 to 16.4 s.
- [x] **TF1-02 Field semantics for unvalidated records** `[unproven]`: 9 of 70
  written lump types have no schema in `validate_records.py`, and semantic
  parity is unverified for every row of
  [RESPAWN_TF1_LUMP_CHECKLIST.md](RESPAWN_TF1_LUMP_CHECKLIST.md).
  - Closed 25 December 2026. Every one of the 70 lumps now has a check, and the checklist names
    the goal that compared its meaning with retail, or the open goal that still has to. Rules and
    evidence: [RESPAWN_TF1_LUMPS.md](RESPAWN_TF1_LUMPS.md#record-fields-against-retail-25-december-2026).
    - **Fixed:** mesh, brush and patch bounds now turn with the geometry (they were axis-aligned);
      collision sets that lie in several cells are numbered, so the engine tests them once per
      trace, not once per cell; meshes carry light styles and lightmap rectangles; brush sides carry
      the "thin" bit; brush sides past the 512th texture keep their own (they fell back to texture
      0; the field has 14 bits, not 9); materials carry the `$bumpmap`, `$translucent` and
      vertex-colour bits. 0x800 had been taken for an alpha-test bit.
    - **In game** nothing looks or collides differently: 1,800 of 1,800 traces and sweeps are the
      same with the old and new compiler (TFO twice, Northstar once), and so are the views.
    - **Known differences:** retail gives triggers meshes (flags 0x40400), remap none; about one in
      ten retail bevels has the thin bit, rule unknown; the box angle and the thin rule are fitted.
    - Fixtures: `rotated-bounds`, `many-textures`, `material-flags` (TF1 and TF2). Evidence:
      `.local/respawn/light-ab/` (`rot39/`, `rotns39/`, `many39/`, `flag39/`, `sem39b.py`,
      `cat39.py`, `vmt39.py`, `geo39.py`, `slack39.py`, `lux39*.py`).
- [x] **TF1-03 Unused vertex formats** `[unproven]`: `VERTEX_UNLIT_TS` and
  `VERTEX_BLINN_PHONG` have writer paths but no fixture.
  - Closed 25 December 2026, on 29 TF1 and 36 TF2 retail maps.
    - **Unlit-TS is for `Refract` materials.** Two TF1 maps use it: a glass table on Airbase (46
      vertices) and falling water on Corporate (8). `$shadertype Refract` now writes it with retail's
      flags; other unlit-TS surfaces still become unlit, as they draw black.
    - **In TFO** retail's glass refracts the wall behind it. It did with unlit vertices too, with
      slightly different distortion, so this matches the format rather than fixing a visible fault.
    - **Blinn-Phong** vertices are empty in all 65 maps and remap never writes them.
    - The `tf1-refract` regression fixture covers it. Evidence: `.local/respawn/light-ab/refr38/`.
- [x] **TF1-04 Corpus coverage** `[unproven]`: one generated fixture for every
  lump the retail corpus populates, each validated and loaded.
  - Closed 25 December 2026. One map fills all 70 lumps that the 29 retail maps use, passes
    `validate_records.py`, loads in TFO, and its slope, patch, water, container, glass and grate
    stop traces where they should. The `tf1-lump-coverage` fixture keeps it so.
    - `PHYSICS_TRIANGLES` and the occluder lumps had no check or fixture; both have now. An
      occluder hides what is behind it in a closed room, and does nothing from a cell that sees
      the sky ([notes](RESPAWN_TF1_LUMPS.md#occluders-25-december-2026)).
    - Evidence: `.local/respawn/light-ab/all39/` (`sheet.png`), `occ38in/`.

### Geometry and visibility

- [x] **TF1-05 Visibility on large maps** `[unproven]`: cells and portals are
  generated, but native culling, water portals and opt-in portal geometry have
  no large-map proof.
  - Progress 25 December 2026, in TFO on the Quake E1M1 port (1,022 cells, 8,860 portals):
    - 36 views from spawns and the largest cells show the same geometry as a build with one cell.
      The engine does cull by cell: a camera inside a solid ceiling, in the cell for solid space, sees
      nothing with cells and the whole map without.
    - Water: a pool map with 124 cells, 21 of them wet, draws right from above and below (TF1-12).
    - Evidence: `.local/respawn/light-ab/vis44/`, `vis44.py`.
  - Closed 25 December 2026 on a town of retail size: 18,000 x 14,000 units, 42 buildings with
    rooms, a canal and 336 props. 132 views in TFO show the same geometry as one cell. The two
    underwater views differ because one cell gives no water fog.
    - **Two causes of lost geometry, found and fixed.** The client keeps views in a pool of 4,092
      blocks, and drops what is behind a portal once it is full. And corners computed twice, up to
      0.02 units apart, broke its clipping. remap now makes fewer openings and welds corners
      ([how](RESPAWN_TRICOLL_PORTALS.md#open-maps-the-view-pool-and-welded-corners-25-december-2026)).
    - The town has 221 cells and 1,734 portals (retail: 26 to 525 cells). Glitch and UMA no longer
      fall back to one cell; Glitch matches one cell in 36 views, as does E1M1.
    - By the offline model, the median view of the town draws 31% of its meshes.
    - Evidence: `F:/mrvn-light-ab/town46/` (`worst.png`, `sheet.png`, `more.png`, `j25.png`),
      `F:/mrvn-light-ab/pool46/`; `town46.py`, `more46.py`, `pool46r.py`, `weld46.py` in
      `.local/respawn/light-ab/`.
- [x] **TF1-06 3D skybox and sky camera** `[unproven]`: no TF1 native check of
  a `sky_camera` scene.
  - Progress 29 November 2026 (`.local/respawn/tf1-sky-20261129/`,
    `build_sky.py`, R1Delta 3.0):
    - **2D sky:** a sky-roofed yard renders a black sky unless worldspawn sets
      `skyname`, as every retail TF1 map does (Angel City `sky_fog`, Colony
      `sky_day_mountains_blue_hdr`). With `skyname "sky_fog"` the sky draws
      (`tf1-sky-contact.png` against `tf1-sky-contact-skyname.png`).
    - **3D sky: not working yet.** I added a lit sky room 8,192 units below
      with a `sky_camera` and a tall pillar 600 units north of it. The
      camera uses retail's keys (`scale 1`, `skyscale 1000`,
      `targetname skybox_cam_level`, then `spawnclass reFog` as well) and is
      written to `_env.ent` as in retail. The pillar never shows through the
      sky (`tf1-sky-refog.png`).
  - Solved 29 November 2026 (`git log`: "TF1/TF2 3D skybox"):
    - **Retail rule** (Angel City and Colony, plus all seven sampled TF2 maps
      with a 3D sky): each `sky_camera`'s sealed room is one visibility cell,
      flagged 0x2 (value 3) and placed last. No other cell carries 0x2. The
      skybox view draws only that cell.
    - **Compiler:** with `_viewportals "1"` it now merges every leaf reachable
      from a `sky_camera` into one cell, orders it last and sets 0x2. If the
      room shares open space with the player spawns it skips the merge and
      warns. A single-cell build warns that a 3D sky needs `_viewportals`.
      Maps without a `sky_camera` are byte-identical: all 77 regression
      BSPs, and all 75 results pass.
    - **In game** (`sky-merged-contact.png`):
      - R1Delta and Northstar both draw the whole sky room, walls and pillar,
        through the yard's sky.
      - With the room split over several cells, both drew only the pillar
        against black (`tf1-sky-cells.png`, `tf2-sky-contact.png` bottom).
      - Without the flag, R1Delta drew no 3D sky at all.
      - Northstar also draws the 3D sky in a single-cell build.
    - **2D sky:** set worldspawn `skyname`, as every retail map does.

### Collision and physics

- [x] **TF1-07 Physics launch breadth** `[unproven]`: six R1Delta launches of
  the props fixture are stable. Still needed: curved, stacked and thrown
  variants with at least six launches each, plus a retail control in the same
  harness.
  - Closed 25 December 2026: six R1Delta launches of 13 crates, and six of retail Angel City
    ([results](RESPAWN_TF1_LUMPS.md#physics-launches-25-december-2026)).
    - Curved floor and throws end within 0.3 units and two degrees every time. All 24 stacked
      crates end on the floor or on each other. Two of three flat drops repeat exactly.
    - The third, over the map's origin, ended somewhere else in every launch and once fell through
      the floor. Something at the origin pushes it; not explained. Don't test drops at (0, 0).
    - Evidence: `.local/respawn/light-ab/` (`drop43/`, `retail43/`, `r1drop43.py`).
- [x] **TF1-08 `PHYSICS_COLLIDE` contents** `[unproven]`: model/solid lengths,
  material tables and fluid keydata with nonempty brush, water and submodel
  fixtures.
  - Closed 25 December 2026, against all 29 retail TF1 maps
    ([rules](RESPAWN_TF1_LUMPS.md#vphysics-physics_collide)).
    - **Fixed:** retail builds the world's solids once per contents mask; remap built one per
      contents value. In TFO, physics objects fell through window-only glass (the contents that
      retail glass has) and now rest on it. The other nine drops (solid, grate, clips, sight
      blocker, water, brush entity) end in the same place as before.
    - Clip textures without a VMT now get `default_silent`, as retail's.
    - Matches retail already: order of models and keydata sections, one solid per brush entity,
      fluid keydata, and the material of each triangle (its side's `$surfaceprop`).
    - The `physics-masks` fixture covers solids, two water volumes and a brush entity. Evidence:
      `.local/respawn/light-ab/` (`phys40/`, `shelf40/`, `phy40*.py`).
- [x] **TF1-09 Patch collision breadth** `[unproven]`: backfaces, transformed
  patch entities, all orientations, moving props, projectile masks and titan
  hulls. Four dome hull cases are unresolved.
  - Closed 25 December 2026 in TFO, on 24 patches (dome, tube, flat, saddle) facing every way, as
    world, brush entity and turned brush entity
    ([numbers](RESPAWN_TRICOLL_PORTALS.md#tf1-patches-in-every-orientation-25-december-2026)).
    - Rays, with the player, solid and shot masks: 991 of 1,000 stop within 0.15 units of the drawn
      triangles, the rest within about 0.25. They pass through from behind.
    - Hulls are capsules and hit both sides. No sweep of 1,020 went into a patch.
    - The four dome cases are the engine's capsule against triangle edges, where it stops early.
      The tested gap is up to 10.5 units for a player and 28.4 for a Titan.
    - Limit: a hull meets a patch in a brush entity as a slab up to 32 units thick, so it stops that
      far off the back.
    - Evidence: `.local/respawn/light-ab/` (`patch41/`, `patch41w/`, `caps41*.py`, `gap41.py`).
- [x] **TF1-10 `TRICOLL_BEVEL_INDICES` selection** `[wrong]`: the current rule is
  a functional superset, not retail's selection. Decode the retail rule or
  record the decision to keep the functional one.
  - 19 December 2026, decided: keep the functional rule. No game builds bevels: TF2's
    `engine.dll` only loads them (`CollisionBSPData_LoadTriColl`), TFO's DLLs do not name
    them, and Respawn's compiler shipped with no game. The corpus studies
    (`.local/respawn/bevel-*`) found no selection rule. The superset is what the engine needs
    to collide and is checked in game; collision breadth stays under TF1-09 and TF2-10.
- [x] **TF1-11 Water** `[unproven]`: `LEAF_WATER_DATA` cell assignment against
  real visibility cells (single-cell maps especially), sloped and multiple
  volumes, submerged props and buoyancy breadth.
  - 19 December 2026, cell assignment against retail
    (`.local/respawn/lighting-survey/tf1_water_cells.py`, `results/tf1_water_cells.json`):
    - 11 of the 29 retail TF1 maps have water: 12 records and 140 wet cells.
    - Every wet cell lies wholly under its record's surface, with its top exactly at the
      surface z, so retail splits cells at the water surface.
    - Each record's minimum z is the lowest bottom of its cells. Swampland has two records
      with the same surface and material and different depths (-64, -192).
    - remap writes the records the same way (surface = water top, minimum = water bottom).
  - Closed 25 December 2026 in TFO.
    - **Fixed:** a prop that is only under water was not drawn from under water. Retail props and
      meshes have one bit for drawing above the water and one for under it, set from the cells that
      refer to them ([rule](RESPAWN_TF1_LUMPS.md#water-draw-bits)). remap now writes both, and the
      sunken container shows (`water42b/sheet.png` before, `sheet43.png` after).
    - Crates float in all four test pools (shallow, deep, cut by a wedge, two brushes side by
      side), the same in two launches. A sunken container stops traces.
    - Water has one height per record, and every retail surface is level. remap warns about a water
      brush without a level top, and about water in a single visibility cell.
    - The `water-props` fixture covers the bits and the warning. Evidence:
      `.local/respawn/light-ab/` (`water42/`, `water42b/`, `wmesh42.py`).
      With `_viewportals` its cells split at the surface too: a shallow-water variant of the
      regression's `water-cells` fixture (`.local/respawn/tf1-water-cells/`, water 0-96 in a
      taller room) has four wet cells from z 0 to 96. Its cell bounds carry the BSP leaves'
      1-unit margin, where retail's are exact; cell lookups use the cell BSP, not these
      bounds.
    - A single-cell map cannot split there: its one cell is wet as a whole or not at all.
      No retail map has water in one cell. remap now warns and points to `_viewportals`.
- [x] **TF1-12 R1Delta underwater black band** `[research]`: classify it as a
  compiler or runtime defect. Retail controls show a similar horizon artefact.
  - Fixed 25 December 2026: a compiler defect, in both games. Looking up from under water was black,
    as our water had no underside. Retail has a second, turned-over face under each water surface,
    with the VMT's `$bottommaterial` ([rule](RESPAWN_TF1_LUMPS.md#water-undersides)). remap now
    makes it, and R1Delta and TFO both show teal water and fog, as on retail Angel City.
  - The bright horizon strip is the engine's: both games draw it on retail Angel City and Lagoon.
  - Evidence: `.local/respawn/light-ab/band43/` (`sheet-mp_mrvn_pool-before.png`,
    `sheet-mp_mrvn_pool.png`, `sheet-mp_angel_city.png`), `under43.py`.

### Lighting, shadows and reflections

- [x] **TF1-13 RTL channels** `[research]`: only the slot layout is decoded.
  Decode the remaining channels against shader behaviour.
  - Closed 19 December 2026 from the same shader: the plane is `uint4`, four 8-bit
    hardware-light indices (255 ends the list; index + 32 in `s_globalLights`). There are no
    other channels; local lights shadow through realtime shadow maps.
- [x] **TF1-14 Light brightness equivalence** `[unproven]`: point, spot, sun and
  `_pbr_falloff` lights against retail captures.
  - Closed 24 December 2026, by comparing data instead of captures; see
    [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#tf1-lights-against-retail-24-december-2026).
    - **Realtime lights and suns:** remap writes the same world-light record as retail for all
      19,670 records of the 29 maps (colour, falloff, cone, direction, type, flags). 596 cone
      values were wrong before: remap limited cones to 89 degrees and kept an inner cone of 0.
    - **Baked lights:** on seven maps retail's SKY A is 1.00-1.06 times remap's formula at the
      median, at every distance, angle, cone position and strength.
    - **In Titanfall Online:** four lights (point, 66/90 cone, exponent 2, inner cone 0), baked and
      realtime, agree within about 1% in their lit areas.
    - No retail TF1 light has `_pbr_falloff`.
    - Evidence: `.local/respawn/lighting-survey/` (`tf1rec.py`, `cones.py`, `tf1static.py`),
      `.local/respawn/light-ab/cones35/sheet.png`.
- [x] **TF1-15 Light style runtime probe** `[missing]`: never run on TF1 (TF2
  showed no effect). Feeds ALL-09.
  - Done 27 November 2026: style 2 on all three spot records; 12 frames over
    about 27 s in R1Delta 3.0.5 matched the style-0 baseline within ±3% (HUD
    text only). Contact sheet `tf1-style2-contact.png` (HV-02).
- [x] **TF1-16 SKY A/B meaning** `[research]`: no shader validation of the
  sky planes.
  - Closed 19 December 2026 from TF1's `lightmappedgeneric_ps50` (mp_common VPK; a
    full-lighting combo disassembled with `fxc -dumpbin`): SKY A is the same RGBM, weighted by
    dot(N, Ng) squared; SKY B RGB is the bent sky vector and 1 - alpha the baked sun
    visibility, used beyond the cascaded shadows; the sky is `c_skyColor` times
    (1 - L^2 (1 - dot(N, Ng)^2)) times TF2's sky factor; the sum is multiplied by the
    material's `c_lightmapTint`, and `c_ambientColor` is added. remap writes these meanings.
  - 28 December 2026: retail's sun bounce fades with distance on nearly all TF1 maps; remap now does the same
    with a fitted rule (`_sunbouncefade`). Angel City's sunlit surfaces in SKY A went from 2.10 to 1.14 times retail; in game
    nothing visible changes. Why retail does it is unknown ([notes](RESPAWN_LIGHTING.md#titanfall-1-the-suns-bounce-fades-with-distance-28-december-2026)).
- [x] **TF1-17 Projected shadows** `[unproven]`: controlled image comparison of
  opaque and alpha-tested shadow casters. Only a hand-stripped control has
  shown the shadow difference, never the compiler's opt-out.
  - Closed 25 December 2026; see [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#shadow-casters-and-probes-against-retail-25-december-2026).
    - **In TFO:** an opaque slab, a building and a cutout sheet cast their shapes; a sky-material slab
      casts nothing. With the compiler's own `_remap_no_shadow_meshes` the map loads and only the world's
      shadows go.
    - **Casters now match retail:** only world triangles the sun reaches are kept (97.0% agreement on
      Stacks; before, 48,789 hidden triangles were added). It looks the same in game.
    - **Props:** TF1 `prop_static` ignored `flags`, `disableshadows`, `modelscale`, `skin`, `solid` and
      the fade keys. In TF2 the default flags told every ported prop to cast no sun shadow.
    - Evidence: `.local/respawn/light-ab/shadow37/` (`sheet.png`, `zoom.png`),
      `.local/respawn/lighting-survey/` (`tf1shadow*.py`, `tf1props.py`, `castcmp.py`).
- [x] **TF1-18 Probes** `[unproven]`: character lighting across hulls and
  environments; no TF1 v29 probe fixture yet.
  - Closed 25 December 2026; see [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#shadow-casters-and-probes-against-retail-25-december-2026).
    - **Characters on a map's lowest floor were lit as if outdoors.** TF1's engine only searches the
      probes inside the box around them all, and uses the highest probe elsewhere. remap now adds two far
      references. In TFO a grunt in a closed red, green or dark room was sky-coloured in all three, and
      now takes its room's light. An Atlas was right before and after. TF2 has no such rule.
    - **Probe visibility** now follows retail (one ray; props block the sun and lights, not the sky): on
      Stacks the same set of lights went from 37% to 65% of probes.
    - The `prop-light` regression fixture covers v29 and v37.
    - Not done: several light environments in one TF1 map; retail TF1 has no environment lump.
    - Evidence: `.local/respawn/light-ab/probe37/sheet.png` (before the box fix), `probe37c/crop.png`
      (before) and `crop2.png` (after), `.local/respawn/lighting-survey/probefloor.py`.
- [x] **TF1-19 Cubemaps** `[unproven]`: cubemap selection per material sort,
  path verification and reflection equivalence against Angel City and Colony.
  - Closed 24 December 2026; see
    [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#tf1-cubemaps-against-retail-24-december-2026).
    - **Reflections were almost missing:** remap wrote half-float texels, which Titanfall Online
      draws about 150 times too dark. It now writes retail's RGBM texels.
    - **Selection:** the engine takes the reflection from the material sort. A material used in two
      places got one cubemap for both; it now has a sort for each cubemap.
    - **Path:** all 28 retail maps with cubemaps have the patch VMT the engine asks for, for every
      envmapped sort, and remap uses the same names.
    - **Brightness, by data:** retail's cubemaps are 0.92-1.73 times albedo x the map's own light
      on ten maps (median 1.02), which is what remap draws. The mips are now blurred as retail's.
    - Not done: a side-by-side capture of a rebuilt retail map.
    - Evidence: `.local/respawn/light-ab/cube36/` (`sheet.png`, `fmt/sheet.png`),
      `.local/respawn/lighting-survey/` (`tf1cube.py`, `tf1cubelight.py`, `tf1cubelobe2.py`).
  - Progress 27 November 2026:
    - The v29 writer now honours `env_cubemap`; before, it always wrote one
      cubemap at the spawns.
    - Cubemaps now include realtime point and spot lights.
    - Checked in R1Delta with the stock `models/dev/envballs.mdl` (ARES
      `r1_harness.py` `"cubemap_balls": true`), against retail `mp_angel_city`:
      `tf1-envballs-contact.png`.
    - The test rooms are dark, so the reflections are subtle.

### Materials, models and packaging

- [x] **TF1-20 Dependency closure** `[partial]`: complete closure for custom
  materials, models and shaders.
  - Materials: `tf1_assets.py` follows `patch` includes and every texture
    parameter. All 2,244 `mp_common` VMTs name only textures that are also in
    `mp_common`, so a material that is "base game" brings its textures with it.
  - `--base-vpk` now also lists the other retail map VPKs ("base game (map
    VPK)"); both runtimes load those (see TF1-21).
  - Shipped VTFs are checked for the header R1Delta crashed on.
  - **Models (7 December 2026):** the packager lists models from `sprp` and
    from entity `model` keys (BSP lump and `_*.ent` sidecars). For each
    shipped MDL it reads the texture table and `$cdmaterials`
    (`tf1_assets.mdl_materials`), resolves each texture in the engine's
    folder order, collects missing ones with `--asset-source`, and requires
    `.vvd` and `.dx11.vtx` when the model has body parts (TF1 never ships
    `.dx90.vtx`). The reader handles all 3,514 retail TF1 MDLs; 99.4% of
    their textures resolve to a retail VMT (the rest are animation
    workspaces). Skin families index the same texture table, so every skin
    is covered.
  - **Shaders (closed 25 December 2026):** `build_tf1_shader.py` compiles your own HLSL into the
    game's `.vcs` format. The packager follows `$pixshader` and `$vertexshader`, checks each shipped
    file and puts it where each game reads it
    ([how](RESPAWN_TF1_LUMPS.md#your-own-shaders)).
- [x] **TF1-21 Clean-deployment load** `[partial]`: an R1Delta addon with
  custom materials, models and shaders loads from a clean install.
  - **Materials checked (6 December 2026):** `mp_mrvn_matroom`
    (`.local/respawn/r1delta-shots/build_matroom.py`, package
    `matroom-pkg4`, `--strict`) uses two `mp_common` materials, two from other
    map VPKs (not shipped) and one custom VMT + VTF (shipped). The map loaded
    from the package's own folders in TFO (benchmark) and R1Delta 5.0.10, and
    every surface drew its material in engine screenshots. Without the custom
    material only that box drew checkerboard, in both runtimes.
  - **Models checked (7 December 2026):** the same room with a custom MDL
    (`models/mrvn/test/crate.mdl`, texture pointing at a shipped custom
    VMT + VTF) placed as `prop_static` and `prop_dynamic`, beside the
    unmodified retail crate as a control (package `matroom-pkg7`,
    `--strict`). TFO and R1Delta 5.0.10 drew all four with the right
    textures (TFO `tfo-model5`, R1Delta `r1-model`). The ARES harnesses'
    `--material-files` now also installs a package's `models/`; before,
    the custom model was missing and TFO drew the error model.
  - **Shaders and the zip (closed 25 December 2026):** `mp_mrvn_shroom`, a room with a normal custom
    material and two boxes drawn by our own pixel and vertex shader, was packaged with `--strict` and
    installed from its zips only, as `INSTALL.md` says. TFO and R1Delta 5.0.10 (new user folder)
    draw all three boxes. The model room of 7 December also draws from its zips in both (TFO-05).
    - R1Delta did not find the map at first: the addon had no `addoninfo.txt`, and the game takes such
      an addon off `addonlist.txt`. Earlier checks missed it, as the harness adds its own. The
      packager now writes one.
    - Evidence: `F:/mrvn-light-ab/shroom47/` (`sheet4.png`, `zip_tfo/`, `zip_r1/`, failure in
      `zip_r1-noinfo/`); `shroom47.py`, `zip49.py` in `.local/respawn/light-ab/`.
- [x] **TF1-22 Static props on a real package** `[partial]`: the `sprp v12`
  fix has not been checked on a nontrivial packaged map.
  - **Static props were never drawn (fixed 7 December 2026).** remap gave
    them cell object references from `meshCount`; all 17 retail TF1 maps
    number them from `firstSkyMeshIndex` rounded up to 64, as TF2 does,
    and never reference sky meshes. Earlier checks only traced collision.
    With the fix, retail and custom static props draw in TFO and R1Delta
    (TF1-21 room). `validate_records.py` now checks this namespace for v29
    too; maps compiled before the fix fail it and need a recompile.
  - 25 December 2026: the prop keys TF1 ignored (scale, flags, skin, solid, fades) are written, and
    solid, flags, skin and scale decode as set (`prop-light` fixture).
  - Closed 25 December 2026: every static prop of retail Wargames (8,940) and Angel City (18,364) was
    put through `prop_static` into a sealed shell and packaged with `--strict`.
    - All placements match retail's records: position, angles, scale, solid, flags, skin, fades and
      collision words, and the opaque/translucent split. Leaf numbers and padding differ.
    - In TFO, 250 traces through props start clear in both maps: 129 stop on the same surface, 121 stop
      earlier in retail (its walls and floors are not in ours) and none stop earlier in ours. Angel
      City's trees, crates and buildings stand in the same places from five spawn points. Wargames'
      retail views were caught in the match intro and show nothing.
    - **Found and fixed:** one TF1 cell with more than about 16,000 objects could stop the compile
      with "Visibility tree exceeds native count/index fields" (`many-props` fixture).
    - **No editor copy needed:** a prop with only its game `.mdl` in the assets is now bounded by the
      box in that file, which contains retail's own bounds on all seven maps compared (83,061
      props, 100.0%).
    - Evidence: `.local/respawn/light-ab/props38/` (`mp_angel_city/sheet.png`), `props38.py`,
      `.local/respawn/lighting-survey/propbounds.py`.

### Entities, modes and gameplay

- [x] **TF1-23 All retail modes** `[unproven]`: tdm, ctf, lts, cp and exfil only
  start; Hardpoint is the only mode played to capture and score. Needed:
  contested and recapture objectives, respawns, evac/epilogue flow, dropship
  and titan drops, plus every other mode retail maps ship.
  - Closed 26 December 2026 in TFO ([results](RESPAWN_TF1_LUMPS.md#modes-and-the-level-script)): the gameplay
    entities of retail Airbase and Boneyard on our own flat maps with our own AI graph, against the two retail
    maps, driven by the same probe.
    - **Airbase, 21 modes:** 17 run the same on both. `heist`, `ctt`, `uplink` and `te` stop with a script
      error in TFO's own scripts, the same one on the retail map. **Boneyard, 7 modes:** the same on both,
      except that our first Hardpoint capture was contested by soldiers and took longer.
    - **Played:** CTF taken, dropped, returned and scored; Hardpoint captured, contested, lost and
      recaptured; respawns on spawn points; a titan drop; round changes; evac ship arrived, boarded and left.
    - **Fixed:** a map without a level script ended its match with a script error (`level.evacNode not set`).
      `build_tf1_package.py` now writes one. Both kinds (evac, and no evac nodes) ran in TFO and R1Delta.
    - The second side was soldiers, or the player moved to the other team. Real players are TF1-24.
    - Evidence: `F:/mrvn-light-ab/modes54/`, `modes54-*.log` and `flag55.log` beside it; `mode54.py`,
      `flat54.py`, `flag55.py`, `r1evac58.py` in `.local/respawn/light-ab/`.
- [ ] **TF1-24 Human multiplayer session** `[partial]`: sustained play with
  several human players.
  - 31 December 2026: four R1Delta clients on this PC (`-multiple`) played 2 against 2 on our own map. Kills,
    respawns, titans, evac, lobby, a level change, leaving and rejoining all work
    ([notes](RESPAWN_MULTIPLAYER.md)). Left for people: how it plays, and real network latency.
- [x] **TF1-25 Retail gameplay entities** `[research]`: inventory the classes
  retail maps use (ziplines, turrets, spawn types, hints, triggers) and check
  each one in game.
  - Closed 25 December 2026 in TFO ([results](RESPAWN_TF1_LUMPS.md#entities)). The 17 retail TF1 maps
    of the TFO dump use 68 classes.
    - **Files:** remap compiled all 17,143 entities of five maps (Fracture, Airbase, Nest 2, Boneyard, Training).
      Every key matches retail. **Fixed:** 279 `info_target` entities went to `_script` instead of `_fx`. That only
      hit entities taken from a compiled map. In TF2, `trigger_soundscape` went to `_script`; all 462 in 23 retail
      maps are in `_snd`.
    - **Server:** the number of live entities of each class equals retail's for 54 of 55 classes on Fracture, 47 of 51 on
      Airbase and 30 of 32 on Nest 2. Airbase's extra props and refs come from its own level script. Not traced: one
      drop pod and 8 start spawns on Airbase, two flag spawns on Nest 2, and up to 3 physics props.
    - **Behaviour:** on Airbase, glass, breakables, a zipline ride and out-of-bounds timers match retail, to the
      timer value. In the same probe the hurt trigger did nothing on either map.
    - **Turret, panel and Marvins, 31 December 2026,** on a map of our own with retail Boneyard as the control: holding
      use at the panel gives the mega turret to the player's team. It deploys, finds a grunt 700 units away and kills it
      within 5-7 s; at 1,200 units most shots miss on both maps. On ours it did not notice a third grunt, standing
      where it had seen the second, for 12 s; not explained. Two of five Marvins took the two `script_marvin_job`s
      (welding, window) and moved between their steps. They need an AI graph: `build_tf1_package.py` now
      warns when a map has no `info_node`. Evidence: `F:/mrvn-light-ab/jobs/` (`run2`, `run3`, `run3r`, `probe3.py`).
    - Client-only classes were compared in the files only.
    - Evidence: `F:/mrvn-light-ab/ents51/`, `part52/`; `ents51.py`, `rt51.py`, `cmp51.py`, `cen51.py`,
      `func51.py`, `part52.py` in `.local/respawn/light-ab/`.

### Navigation and AI

- [x] **TF1-26 AI graph generation** `[missing]`: AIN graphs are exported by the
  engine itself, behind launch flags. The compiler can't produce them, and
  stamping a new CRC on an old graph is not regeneration.
  - **Done 7 December 2026:** `tools/respawn/build_tf1_ain.py` writes the v54
    graph from the BSP alone: ground `info_node`s, brush collision, per-hull
    floor offsets, links, zones, clusters and the entity CRC. The layout reader
    parses all 17 retail graphs to the last byte. On both engine-built fixtures
    it reproduces the engine's links, per-hull flags, offsets, zones and CRC
    exactly. `build_tf1_package.py` generates the graph when a map has nodes
    and none is supplied, and checks a supplied graph's CRC against the BSP it
    ships.
  - **In game (TFO, compiler `d5ada7cf…f9749`):** a fresh 70-node room
    split by a wall with an off-centre doorway, never built by the engine. A
    grunt and an atlas each made the round trip through the doorway and held
    the goal (`.local/respawn/tf1-ain-gen/tfo-grunt`, `tfo-atlas`). Without the
    graph the grunt never moved (`tfo-grunt-nograph`). R1Delta 5.0.10
    (informative): the grunt also routed through the doorway, after a 17 s
    delay, then wandered off and died (`r1-grunt`).
  - Open items moved to TF1-28.
- [x] **TF1-29 Lights lost past 63 per mesh** `[wrong]`: TF1 stores hardware light indices
  per texel, with no page. remap built TF2's 63-light pages first and converted them, so a
  large mesh kept only its 63 strongest lights. Fixed 23 December 2026: the baker writes the
  indices directly, and realtime lights past index 254 are baked. In E1M1 built as one cell a
  mesh now holds up to 120 lights, and its light-lit corridor is 7% brighter in TFO
  (`.local/respawn/light-ab/sheetE.png`, view 1). Builds with cells did not lose any there.
- [x] **TF1-28 AI graph breadth** `[unproven]`: retail's zones are decoded and
  generated, one-way traverses included: from retail's own links they rebuild
  all 17 retail graphs' zones and zone tables byte for byte (12 December 2026).
  Flag 0x4000000 is every node a human and a spectre can both walk to from a spectre
  node, exact on all 17 retail graphs (13 December 2026). No retail map has air or climb nodes or
  cover bits, so none are needed. Traverse nodes now follow tilted entities and
  mp_boneyard node 1568 lands as retail's. Traverse nodes drop with the placement
  slice: all 246 on mp_airbase and mp_boneyard at retail's height (12 December).
  Node bytes 16/20 are Respawn's per-hull safety value, decoded from TF2's
  `server.dll` (18 December 2026). Traverse node pairs need a profile
  measured from the user's retail graphs.
  - **The walk as the engine does it, 12 December 2026:** decoded with a debugger
    on TFO's builder: whole-link steps, one climb, the gap probe, the ground check,
    the fit check, the two-diagonal stand check and the order of the steep flag.
    Against TFO's graphs: door, props, patch and ramp fixtures, all links equal (1
    hull flag differs on patch, 1 on ramp, was 36); e1m1 5220 of 5221 links, no flag
    (84 were missing, 43 flags). Against TFO's rebuild: mp_airbase 4220 of 4226
    links, 2 flags (was 170); mp_boneyard 5191 of 5198, 27 flags (was 538).
    Against retail, built from the BSP alone: mp_airbase 4638 of 4659 links, 2
    flags of 23,190 (was 181); mp_boneyard 5582 of 5609, 30 of 27,910 (was 572);
    every zone table equal. This closes the small-hull stair links, the stand check
    inside a step and the hull 2 ramp flags. Evidence:
    `.local/respawn/tf1-ain-gen/retail/final/`, `traverse/*-traced.jsonl`.
  - **Dropship bits, 12 December 2026:** the engine's nearest-node query (3D, with
    a cache that reuses answers within 24 units) and the scripts' hull shape
    decoded. Against TFO's rebuild: 512 of 512 sampled bits on mp_boneyard, 448 of
    448 on mp_airbase, 239 of 240 around the spectre nodes; titan and pod bytes
    6,944 of 6,958. TFO's rebuild itself differs from retail at those nodes, so the
    mp_boneyard item is closed.
  - **In game, 12 December 2026 (TFO Core 135, Sentry patch, mp_airbase with our
    full graph from the new walk, ad095667...):** an atlas walked 1,750 units to
    its goal and back and held both ends (report b1f172dd...). A grunt climbed the
    stairwell and stood on its goal, then wandered off and died, so its run fails
    the hold check, as it does on retail's own graph (f68e02bd...). Evidence
    `.local/respawn/tf1-ain-gen/retail/ingame/run-mp_airbase-*-newwalk`.
  - **Links and clusters, 13 December 2026:** static props block visibility lines, and
    cover left/right nodes stand 1.5 hull widths to the side: every link of TFO's
    rebuild is now made (mp_airbase 4226 of 4226, mp_boneyard 5198 of 5198, 12 flags).
    Respawn's cluster rule is decoded, nothing fitted, with the human-only links it
    adds inside clusters, which were most of the retail links still missing. From the
    BSP alone: mp_mia equals retail in all 2118 links and 115 clusters (1 hull flag
    differs); mp_npe 1121 of 1122 links; mp_airbase 4657 of 4659; mp_boneyard 5601 of
    5609. Link order and cluster links are exact on all 17 retail graphs given their
    clusters. Evidence: `.local/respawn/tf1-ain-gen/retail/clusters/` and `side/`.
  - **In game, 13 December 2026 (TFO Core 135, Sentry patch, mp_airbase with our full
    graph, clusters included, d3e7716a...):** an atlas walked 1,750 units to its goal
    and back and held both ends (report 47180020...). A grunt climbed the stairwell to
    its exact goal and came back to hold the start in two runs (cf72fc47...,
    1e09b652...), but wandered between, so its runs fail the goal hold, as they do on
    retail's own graph. In a third run the map's own fighting killed it before its
    order. Evidence `.local/respawn/tf1-ain-gen/retail/ingame/run-mp_airbase-*-clusters*`.
  - **Prop contact, 13 December 2026 (offline):** the collision test in TFO's
    `vphysics.dll` is read and matched: a hull is held by a prop only while it is still
    closing on it. From the BSP alone mp_mia now equals retail in every link, hull flag,
    floor offset, zone and cluster; mp_airbase in every hull flag and floor offset, 4657 of
    4659 links; mp_npe in all 1122 links (1 flag, 1 offset); mp_boneyard in 5601 of 5609
    links (4 flags, 6 offsets). Against TFO's rebuild: every link, 0 flags differ on
    mp_airbase, 2 on mp_boneyard. These graphs have not been run in game yet. Evidence:
    `.local/respawn/tf1-ain-gen/retail/clusters4/` and `side4/`.
  - **Trace order, enclosure, 13 December 2026:** how `engine.dll` answers a hull that
    starts in solid is read and matched (the order it tests primitives in matters), and a
    floor slice now stops on edges it only just touches. 964 of 967 logged traces match.
    From the BSP alone, mp_nest2, to which nothing was fitted, equals retail in all 2491
    links, 126 clusters and all but 1 floor offset; mp_outpost_207 in 6413 of 6447 links,
    the rest cluster joins. Against TFO's rebuild every link is made on mp_airbase,
    mp_boneyard and mp_relic (0, 1 and 5 hull flags differ). Node bytes 16/20 and the
    cluster tail (how enclosed a node is) are now written from a fit: the human byte is
    within 1 of retail on 95% of nodes, the titan's on 84%. In game (TFO Core 135, Sentry
    patch, mp_airbase, graph 7757f88d..., remap d5ada7cf): an atlas walked its route and
    held both ends (report edfdf909...); a grunt reached its exact goal in three runs and
    wandered after it, as on retail's graph (2bb19cb8... came back and held the start).
    Evidence: `.local/respawn/tf1-ain-gen/retail/order/`, `side5/`,
    `ingame/run-mp_airbase-*-enclosed*`.
  - **Respawn's builder, read from TF2, 18 December 2026:** Titanfall 2's
    `server.dll` still holds the whole AI network build that TF1 and TFO ship without. From
    it: the two cluster passes with float32 centres; the skipped clusters, which come from
    MSVC `qsort` with a comparator that never returns -1 (lists of more than 8 candidate
    clusters stay partly unsorted); the cluster links and redundant rule; the node safety
    values (16 rays of 1300 and one up, per hull, x1.2 indoors); and the cluster's last byte,
    the median of its members' human safety. From the BSP alone, against retail, every
    cluster has retail's members on mp_airbase (322), mp_boneyard (354), mp_mia, mp_npe,
    mp_nest2 and mp_box; mp_airbase has all 4659 links, mp_boneyard 5608 of 5609. Human
    safety byte exact on 98-100% of nodes, titan on 97-100% (84-100% before the line-trace
    rules below).
    Evidence: `.local/respawn/tf1-ain-gen/retail/decoded/`, `traverse/*-result.json`.
  - **The engine's line traces, 18-19 December 2026:** read in TFO's `engine.dll` and checked
    against TFO's own `TraceLine` on 1,360 retail mp_airbase safety rays (TFO Core 135, Sentry
    patch): a ray is not stopped entering a solid brush through a nodraw side (0x245520), and
    a trace that starts in world solid never tests props (TraceRay 0x2543d0 returns after the
    world). 1,355 of 1,360 rays agree (1,233 before). Titan safety exact on mp_airbase 1727 of
    1746 (1622 before), mp_boneyard 1914 of 1979 (1671), mp_outpost_207 2275 of 2316 (2029);
    no link, zone or cluster got worse. Evidence: `.local/respawn/tf1-ain-gen/retail/rays-airbase/`
    (`run/`, `propprobe/`, `lenprobe/`), `retail/decoded/`, `decoded-nodraw/`,
    `decoded-prenodraw/`.
  - **Mega turrets in the safety rays, 19 December 2026:** TFO's `TraceLine` on 3,162 retail
    mp_boneyard safety rays agreed with ours on 3,148, yet left 89 node bytes one short of
    retail, all around the map's two `npc_turret_mega`. Respawn built the graphs with the
    turrets standing: with their `.phy` in the safety rays (contents only the safety mask
    has), human safety exact on mp_boneyard 1978 of 1979 (1943 before), titan 1967 (1914);
    mp_airbase human 1725 (1716), titan 1741 of 1746 (1727); mp_outpost_207 titan 2300
    (2275); all of mp_boneyard's 354 cluster tails. Links, offsets, zones unchanged. So
    mp_boneyard's geometry was not changed after its graph was built. Evidence:
    `.local/respawn/tf1-ain-gen/retail/rays-boneyard/`, `retail/decoded/`, `decoded-preturret/`.
  - **Standing entities in the safety rays, 19 December 2026:** TFO's `TraceLine` leaves out
    anything with `CONTENTS_MONSTER` unless the mask has it; the turrets spawn in every
    mode, so no game mode shows them. With 0x2000000 added to the safety mask, the engine
    gives retail's byte on all 146 differing mp_boneyard node bytes (node 1863 too: a
    `prop_physics` barrel), mp_airbase 41 of 52 and mp_outpost_207 41 of 44, every control
    equal. The builder now adds the turrets, every `prop_physics` where it spawns and
    server-side `prop_dynamic` with `solid 6` (airbase's intro doors, closed as they spawn)
    to the safety rays. Human safety exact on mp_airbase 1742 of 1746 (1725 before), all
    within 1; mp_outpost_207 2312 of 2316 (2310); titan on mp_boneyard 1968 (1967); airbase
    cluster tails 321 of 322. Links, offsets, zones unchanged on all eight maps. A custom
    map that places retail props needs the game's models (`--models`); the build warns
    `model not found` otherwise. Evidence: `.local/respawn/tf1-ain-gen/retail/turret-mask/`,
    `rays-boneyard-monster/`, `rays-mp_airbase-monster/`, `rays-mp_outpost_207-monster/`,
    `retail/decoded/`, `decoded-preentity/`.
  - **Speed, 19 December 2026:** the collision traces run in C++ (`tools/respawn/tf1coll`,
    bit-identical to the Python on 5,000 retail traces and sweeps, about 70x faster per trace)
    and workers get the decoded world instead of decoding the BSP again. A full build against
    retail takes 54-158 s per map instead of 6-55 min; all seven maps in 9.5 minutes.
    In game (TFO Core 135, Sentry patch, mp_airbase, graph 5d7184d2..., remap d5ada7cf): an
    atlas walked its route and held both ends (report 624fb5c6...). A grunt reached its exact
    goal in three runs and wandered after it, as on retail's graph. In the third it came back
    and held the start (d1fafffa...); in the other two it died. Evidence
    `.local/respawn/tf1-ain-gen/retail/ingame/run-mp_airbase-*-decoded*`.
  - **Line-trace triangle rules, 19 December 2026:** engine.dll 0x2b4b10 (behind 0x2462e0)
    takes a triangle's raw crossing (0x246a00, no step back) and, for a trace that starts in
    a brush, only at or past the furthest exit. Debris physics props (spawnflag 4) are left
    out, and triangle sets with contents 0x400000 now block. Human safety exact: mp_airbase
    1744 of 1746, mp_boneyard 1979 of 1979, mp_nest2 820 of 824, mp_outpost_207 2312 of 2316.
    Titan: 1745, 1978, 824 of 824, 2316 of 2316. mp_airbase cluster tails 322 of 322, clusters
    equal 232. Links, offsets, zones unchanged. Per ray within 2e-5 of TFO's `TraceLine`:
    boneyard 3,156 of 3,162, outpost 1,428 of 1,428. Evidence:
    `.local/respawn/tf1-ain-gen/retail/rays-*-line/`, `retail/decoded/`, `decoded-preline/`.
  - **The map in game against the BSP, 19 December 2026:** the TFO harness's new
    `entity_snapshot` lists every server entity with its place, bounds and whether it
    blocks. 283 of 510 retail `prop_physics` on four maps are never on the server: Source's
    multiplayer autodetect makes a prop whose hull holds less than
    `sv_pushaway_clientside_size` (30 in TFO) cubed client-side and deletes it
    (`server_local.dll` 0x488fa5). The builder drops them, counts debris props and control
    panels (both block in game), and fixed outpost 1836. Scripted dropships, marvins,
    hardpoints and the railgun don't change the safety rays. Evidence:
    `.local/respawn/tf1-ain-gen/retail/snapshot/`, `retail/var-*/`.
  - **Closed 26 December 2026:** the last unknown node field is the traverse hint index (TF1-27), and traverse type 6 is
    one-way like 4 and 5. mp_airbase built from its BSP: all 4,659 links, every hint and every node field equal
    retail's, except the flight bits (built without a flight profile) and four safety bytes. The leftovers below are
    accepted: no effect in game was seen.
  - **Leftovers:** cluster centres differ in their last bits where node positions do by a
    few ulp, which shifts the cluster indices after them (232 of 322 clusters equal to the
    byte on mp_airbase). mp_outpost_207 has one cluster more than retail (365 of 387 with
    retail's members); the cause was not found. The last 13 safety bytes on six maps: seven
    where the engine and ours agree one short of retail (nest2 474, 619, 621, 786; airbase
    625; outpost 1577, 1640), prop and pipe faces (airbase 1070, outpost 2300),
    boneyard titan 1961 (the engine skips a brush that shares a face with the one the ray
    starts in), airbase titan 331, npe titan 360 (mp_npe's script fails under the TFO
    harness, so it can't be checked in game), box titan 66. Retail
    mp_relic's graph was made for older terrain than its BSP has, so it can't be matched.
  - **Large map, 9 December 2026:** a real level, the local Quake E1M1 port, with
    a node every 64 units on every floor (1720 nodes). 5137 of the 5221 links TFO's
    builder wrote match (98.4%), 1 is ours only, 43 differ in hull flags, 6 of
    8600 floor offsets differ (12 December: 5220 match, above). Three rules were
    fixed on the way: the floor slice placement (also fixed the ramp map's titan
    offsets), stacked nodes, and edge grazes. Our builder takes 4 min 40 s.
    Evidence: `.local/respawn/tf1-ain-gen/e1m1/` (BSP f3d30cc4..., TFO's graph
    3bc95841..., ours b6ef7bc6...), remap d5ada7cf.
  - **Against a retail graph, 9 December 2026 (offline):** retail `mp_airbase`
    regenerated from its own BSP and props with the retail graph's 1746 nodes.
    4510 of the 4659 retail links match (96.8%), 8 are ours only. Of the 149
    retail-only links, 53 use move types our builder never makes (32/64 in hull
    slot 0) and 66 touch nodes Respawn added without an entity. Fixed on the way:
    brush entities' collision cells no longer count as world, and cover and
    safe-hint nodes are ground nodes. Not checked in game; retail graphs come
    from Respawn's tools, not TFO's builder. `mp_boneyard` (mostly triangle
    terrain): 5482 of 5609 retail links match (97.7%), 51 of the 127
    retail-only links are the 32/64 move types.
  - **Floor heights against retail, 10 December 2026 (offline):** two rules
    found on mp_boneyard. Triangle bevels (`TRICOLL_BEVEL_INDICES`) cut the
    half-radius reach past a triangle edge, and placement traces with mask
    0x2400B for every hull, so titans in titan clip rest on the floor. Floor
    offsets differing: mp_boneyard 2977 to 836 of 9895, mp_airbase 760 to 400
    of 8730; links unchanged. TFO's fixture graphs are unchanged, except the
    patch fixture, which got closer (flags 6 to 1, flight bits 22 to 13). Not
    checked in game. Evidence: `.local/respawn/tf1-ain-gen/retail/` (results
    before each change in `pre-bevel/` and `bevel/`).
  - **Against TFO's own rebuild of the retail maps, 10 December 2026 (offline):**
    TFO's builder (`ai_ainRebuildOnMapStart 1`) gives every retail floor offset of
    mp_boneyard and mp_airbase, so its rebuild is now the reference. With
    engine.dll's triangle solid (face slab, cylinder edges, 1/32 pull-back) and the
    prop rules (contents from the placement, stop scale/32), links shared: mp_boneyard
    5164 of 5198 (99.3%, 35 ours only), mp_airbase 4180 of 4226 (98.9%, 12 ours
    only); floor offsets differing 792 to 10 of 9285 and 380 to 2 of 8110; hull
    flags differing 579 and 187. Not checked in game. Evidence:
    `.local/respawn/tf1-ain-gen/retail/engine/` and `boneyard-engine.log`,
    `airbase-engine.log`.
  - **Retail graphs from the BSP alone, 10 December 2026 (offline):** what TFO's
    builder writes and we did not: traverse hints, `nodeid` as the per-node
    table, the spectre flag; and the node drop (`ai_max_node_drop`: a node more
    than 64 above its floor moves to 9 above it). What Respawn's tools added:
    a start/end node pair and link per `traverse` entity
    (`tf1_traverse_profile.py`, `--traverse-profile`; the profile is measured from
    the user's own retail graphs and stays local) and the indoor flag (inside a
    `trigger_indoor_area` brush, exact on 4 retail maps). Also the engine's brush
    reach for flat boxes and snapped prop planes. Built from the BSP alone:
    mp_airbase equals retail in all 1746 node positions, floor offsets, node flags,
    per-node ids, hints and CRC, and shares 4628 of 4659 links (99.3%; 8 ours
    only after the solid climb below, all 62 traverse links); mp_boneyard has 27 node positions and 34 flags
    differing (unmatched traverse offsets; flag 0x4000000) and shares 5554 of
    5609 links (99.0%; 45 ours only, 61 of 61 traverse links). Closed 11 December
    2026: titans in titan clip under a ceiling (`CheckStep` keeps a first climb that
    starts solid after a start-solid move; 32 mp_airbase links, all to retail's value,
    none on mp_boneyard or the fixtures). Evidence: `.local/respawn/tf1-ain-gen/traverse/`.
  - **Checked in game 7 December 2026, drops on our graph:** in TFO (Core 135,
    Sentry patch) the game's own `GetSpawnPointForStyle` picked the same node
    and yaw on our graph as on the graph TFO built, in all 20 lookups (titan
    hotdrop, drop pod, both dropship animations and the zipline style at 4
    points). An atlas hotdropped onto our node and stood 3 above the floor, a drop
    pod landed, and a zipline dropship put 4 grunts on the ground alive. With
    our flight bits cleared the game found no spawn point at all. ARES
    `drop_probe`; evidence `.local/respawn/tf1-ain-gen/drop-test` (reports
    `27874b78...` ours, `bd1e3625...` engine, `de8a50d4...` no bits; BSP
    `f7421cfd...`, graph `e524714a...`); remap sha256
    d5ada7cf8642d78f5dcc8a645cbae6458a264e05ec9964f2ded100ad8b7f9749.
  - **Done 7 December 2026, triangle collision and flight bits:** patches and
    meshes collide as TFO's builder treats them (a capsule against one-sided
    triangles, `tf1_capsule.py`): all 825 resting heights of the patch fixture
    match the graph TFO built (`.local/respawn/tf1-ain-gen/tfo-patch-engine`).
    The dropship, titan hotdrop and drop pod bits (`tf1_flight.py`) match TFO's
    bit for bit on the door and props fixtures; on the patch fixture the pod
    bits match and 13 others differ (22 before triangle bevels, 10 December
    2026; of 1,058 the engine set), at the mound. The
    dropship bits need a flight profile captured from the user's own install
    (ARES `flight_profile`, `tf1_flight_profile.py`); it stays local.
  - **Done 7 December 2026, props and engine rules:** static props block
    through their `.phy`. Hull sizes, step heights and trace masks were read
    from TFO's hull table; placement, visibility and neighbour rules from TFO's
    own `CAI_NetworkBuilder`, which TFORevive runs with
    `ai_ainRebuildOnMapStart 1`. Against graphs that builder wrote, links match
    on all four fixtures (14/14, 14/14, 216/216, 213/213), with 3 hull flags
    differing on the props map. In TFO (compiler `d5ada7cf…f9749`) a grunt
    went around a concrete wall prop and an atlas stepped over a jersey barrier,
    both round trips (`.local/respawn/tf1-ain-gen/tfo-props-grunt`,
    `tfo-props-atlas`).
- [x] **TF1-27 AI breadth** `[unproven]`: multiple hulls and routes, moving
  obstacles, combat, spectres and titans. Only grunt and atlas routes are
  recorded.
  - **In game 9 December 2026, routes on a large map (TFO Core 135, Sentry
    patch, our graph of the 1720-node E1M1 map):** a grunt walked 1362 units down
    stairs to a floor 152 lower and back, on a stair link TFO's own graph gives
    only to the short hulls; an atlas walked 1812 units up 160 and back. A second
    grunt route (1981 units) reached its goal but stopped on the way back at the
    corner of a sunken pool, 380 units short, in both runs; the graph's links
    there match TFO's. Open. A control on TFO's own graph is not possible: graphs
    TFO builds have universal zones and the grunt never moved on one. ARES
    `navigation_probe` (now without `floor_z` for routes that change floors);
    evidence `.local/respawn/tf1-ain-gen/e1m1/run-*` (reports 1724b76b... grunt-a,
    35e9a972... atlas-c, 72763f67... and 673bc3cc... grunt-b), remap
    d5ada7cf8642d78f5dcc8a645cbae6458a264e05ec9964f2ded100ad8b7f9749.
  - **In game 10 December 2026, a retail map on our graph (TFO Core 135, Sentry
    patch, retail mp_airbase with our graph of its 1622 entity nodes, built
    before the node drop and the indoor flag; equal to TFO's own rebuild in CRC,
    hints, per-node ids and node flags):** an atlas walked an 1800-unit route
    and back, ending 22 from the goal and 1 from the start (`atlas-2`). A grunt
    walked 1454 units up a stairwell (442 up) to the goal in both runs and came
    back to the start, but between the legs wandered about 650 units off instead
    of holding the goal, so both runs fail the hold check (`grunt`, `grunt-2`).
    Evidence `.local/respawn/tf1-ain-gen/retail/ingame/run-mp_airbase-*`.
  - **Control, 11 December 2026:** the same route on retail's own graph
    (`run-mp_airbase-grunt-retailgraph`, report f7769a8f...) also leaves the
    goal after about 10 seconds and wanders about 1,500 units, so the hold
    failure is the game's grunt AI, not our graph. On our full graph with
    traverse nodes (`traverse/mp_airbase-ours.pre-zones.ain` af9cb09b...,
    `run-mp_airbase-grunt-oursfull`, report 314e76ea...) it reaches both ends.
    Spectres, combat and moving obstacles are still unchecked.
  - **Closed 26 December 2026 in TFO**, retail mp_airbase on retail's graph and on ours, each route there and back:
    - **Climb:** on our graph a soldier stopped at the start of the climb tested. Bytes 58-59 of both traverse nodes are the
      index of the traverse's hint (all 2,850 retail traverse nodes); ours held -1. Fixed: he crosses in 6 s both ways,
      as on retail's.
    - **Spectres** walk 488 units up and jump down and up 360, the same on both graphs. Type 7 and higher are spectre
      moves: soldiers take the long way, also on retail's graph.
    - **Combat:** two soldiers and two spectres find, move on and hurt each other on both graphs.
    - **Moving obstacle:** a container slides onto the route. The soldier passes it on the way out in 8 of 8 runs. On
      the way back he often stalls behind it: 2 of 4 runs came back on our graph, 1 of 4 on retail's. The game's limit.
    - **Own map:** a soldier uses a 64-unit ledge and a spectre a 320-unit block, up and down
      ([how to place them](RESPAWN_TF1_NAVIGATION.md#traverses-in-your-own-map-26-december-2026)). The packager
      had no way to take a traverse profile, so no packaged map had working traverses until now.
    - **E1M1's failed route** (9 December) now works in 2 of 3 runs. In one the soldier still snagged on the pool's corner.
    - Evidence: `F:/mrvn-light-ab/ai27/` (`run-*`, `runs*.txt`, `fixture.py`, `rise.py`).

---

## 2. Titanfall Online — TFORevive Core 135 (release 1.0)

Uses the same v29 writer as TF1. Every TF1 item above also needs its own TFO
check; only the TFO-specific gaps are listed here.

- [x] **TFO-01 Unmodified Core 135** `[unproven]`: Hardpoint needs temporary
  dialogue and sound fixes, so there is no claim for unmodified Core 135.
  - Closed 26 December 2026: it is Core's fault, not our maps'. Without the fixes Hardpoint stops at load with the same
    script errors on retail Airbase and on ours. 16 other modes ran on Airbase without a fix (TF1-23).
    - `game_state_dialog.nut` includes `_gamemode_cp_dialogue` twice in Hardpoint: line 12, and again through
      `GameMode_RunSharedDialogueScripts`. A `case CAPTURE_POINT:` beside `case ATTRITION:` avoids the second.
    - After that, `diag_hp_mcor_bish_statusupdates_underAttackAlpha doesn't exist!`: line 1441 of
      `scripts/audio/mp_hardpoints.txt` comments out a closing brace.
    - Both are for TFORevive to fix. Evidence: `F:/mrvn-light-ab/tfo01/`.
- [x] **TFO-02 Physics launch variance** `[research]`: a bad TFO launch sinks
  every crate. Find the cause, then run six launches per variant.
  - 25 December 2026: it is TFO's runtime, not our maps
    ([results](RESPAWN_TF1_LUMPS.md#physics-launches-25-december-2026)).
    - **Retail has it too:** 2 of 3 launches of retail Angel City were bad, and 5 of 9 of our fixture.
      R1Delta had none in 12 launches of the same two maps. TFO's good Angel City launch agrees with
      R1Delta on 11 of 12 crates.
    - **Ruled out:** floor height, the stored collision data (same fields as retail), floating-point
      modes, and the globals of `vphysics.dll`.
    - **Lead:** TFO's `vphysics.dll` allocates through tcmalloc; the older TFO build that R1Delta
      ships does not. Not tested, as it means swapping a DLL in the game.
    - Until then: judge physics in R1Delta, or in TFO only in launches where a control crate on a
      flat floor rests at +0.5.
  - Closed 27 December 2026: `vphysics.dll` fails when bit 35 of its heap addresses is set, which
    `TFO.exe` allows and retail `Titanfall.exe` does not. With that one flag cleared in `TFO.exe`,
    0 of 10 launches of our fixture were bad, and on retail Angel City
    0 of 6 (2 of 3 before).
    The cause is an unchecked read before the start of IVP's phase stack; R1Delta's source has the
    fix. With its four bytes in `vphysics.dll` and nothing else changed, 0 of 10 launches are bad.
    `tfo_physics_patch.py` applies and reverts it
    ([results](RESPAWN_TF1_LUMPS.md#cause-bit-35-of-the-heap-address-27-december-2026)).
  - 28 December 2026: the maintainer's own TFO install is patched and stays so. There, crates
    fell through the floor in 6 of 10 launches with the stock DLL and in 0 of 12 with the patch.
    Reported to TFORevive (`TFORevive/bugs` issue 60, private).
- [x] **TFO-03 Water and crate drops** `[unproven]`: these currently work only
  in some launches.
  - Closed 25 December 2026: the failing launches are TFO-02, and are not about water. In good
    launches crates float in four pools, the same twice (TF1-11).
- [x] **TFO-04 Projected shadows** `[unproven]`: same gate as TF1-17. TFO has
  the stronger shadow evidence but no controlled image comparison.
  - Closed 25 December 2026 with TF1-17, whose captures are from TFO.
- [x] **TFO-05 Mod package from a clean install** `[unproven]`: the TFO mod
  package with custom assets, using the recorded content-mod set.
  - Closed 25 December 2026: two packages (own shaders; own model, materials and textures) installed from their
    zips only, with `Titanfall1.Content.Client` and `Titanfall1.Content.Shared` as the only other enabled mods.
    Both draw everything, also in R1Delta. Evidence: `F:/mrvn-light-ab/shroom47/zip_tfo/`,
    `F:/mrvn-light-ab/zip50/sheet4.png`; `zip49.py`, `zip50.py`.
- [x] **TFO-06 Stock `mp_colony` ENT sidecars** `[research]`: the declared
  partition files were not found in the scanned loose tree. The map loads, but
  its entities, triggers and navigation weren't checked.
- Sentry: the local DLL patch stays in place for testing. It isn't a goal.
  - Closed 19 December 2026: the five sidecars are in
    `Mods/Titanfall1.Content.Shared/mod/maps/` beside the BSP (sha256 `76500eeb...`) and its
    67 `.bsp_lump` files; the 25 November audit did not scan that folder. The partition lump
    declares `01* env fx script snd spawn`. In game (TFO Core 135, Sentry patch, ARES
    `entity_snapshot`) the server holds the spawn partition's 38 drop-pod, 38 human and 16
    titan spawnpoints, the script partition's 114 `traverse` and 3 `info_hardpoint`, the env
    partition's 2 `sky_camera`, and the BSP's 18 `trigger_indoor_area`, 14
    `trigger_soundscape` and 3 `trigger_capture_point`; its 226 `ai_hint` are the 226
    `info_node_cover_stand`. `_fx` and `_snd` entities are client-side. TFORevive's
    `mp_colony.ain` carries the BSP's navigation CRC (0x4874194e). Evidence
    `.local/respawn/tfo-colony/`.

---

## 3. Titanfall 2 — Northstar (release 1.0)

Recovered maps now preserve sky camera cells and shared object references.
Checked against 36 retail maps. See [recovery notes](RESPAWN_DECOMPILE.md)
and `F:/mrvn-light-ab/remapgaps/sky_compare.log`. Seven matched Northstar
views on Stacks and Coliseum rendered correctly. The old builds did not
show floating scenery at those angles. BSP checks confirmed prop isolation.

Working today: v37 maps load and play. Baked, realtime, spot and `_pbr_falloff`
lights render, one light class per room. Probes with per-environment isolation,
CSM and alpha shadow meshes, cubemaps, and an opt-in 1,022-cell portal fixture
also work.

### Map format

- [x] **TF2-01 Approximate record fields** `[wrong]`: resolve the fields still
  approximated against the 14 sampled retail maps and the pinned engine.
  - Closed 19 December 2026. The notes listed four approximations
    ([RESPAWN_TF2_LUMPS.md](RESPAWN_TF2_LUMPS.md#open-questions)), now each settled or
    tracked on its own: bevel indices (TF2-08, the functional rule is kept: no game builds
    bevels), CMA (TF2-15, the retail rule since 1 December), mesh cubemap choice (TF2-34,
    checked on glossy floors) and the 15 flat-triangle tie exceptions (TF2-09).
- [x] **TF2-02 World light v1/v2 records** `[missing]`: the compiler reads them
  but doesn't emit them.
  - Closed 27 November 2026, not needed: all 14 sampled retail TF2 maps use
    `WORLD_LIGHTS` version 3, which the compiler writes.
- [x] **TF2-03 Production-scale map** `[unproven]`: a dense authored map near
  retail budgets (Drydock reaches 67.9% of the 3,145,728-index capacity), with
  real draw batches and visibility measured in Northstar.
  - 22 December 2026: the recovered Forwardbase Kodai project (842,100
    patches) now compiles in 216 s and emits an estimated 2,561,484 padded
    world indices (81.4% of the limit). Indexing recovered collision contents
    and caching the inherited cel-shader key removed repeated scans of the
    worldspawn key list. This is a retail recovery fixture. The authored-map
    and visibility measurements remain open. The first in-game run went over the
    engine's 2,048 draw batches; remap now groups meshes by material sort (11,009
    batches down to 505) and warns above the limit. See
    [compiler performance](RESPAWN_BUILD_PERFORMANCE.md#recovered-retail-maps-22-december-2026).
  - **Closed 26 December 2026:** an authored town at 73% and at 143% of the index limit builds in 2 to 4 minutes with
    `build_map.py` and runs in Northstar without script errors. At 73%, 60 of 60 views match a build with one cell. The
    engine's own index count was read per view, on the town and on retail Eden and Drydock. At 143%, 6 of 60 views
    reach the limit and lose their last meshes, which remap warns about
    ([results](RESPAWN_TRICOLL_PORTALS.md#a-dense-town-in-northstar-26-december-2026)). The number of draw batches was not
    read live; only the compiler's estimate exists.
- [x] **TF2-04 Main Northstar profile** `[unproven]`: retest on the main
  `R2Northstar` profile (labelled `1.31.16`). Evidence so far is from the
  `1.31.13` harness profile.
  - Closed 26 December 2026: with every mod of the main profile (Northstar 1.31.16, six custom maps),
    linked into a throwaway profile, all six custom maps and mp_glitch loaded four times in one launch
    with no script error or crash dump. Evidence: `F:/mrvn-light-ab/sustain/main1/result.json`.

### Geometry and visibility

- [x] **TF2-05 Culling parity** `[unproven]`: full culling on a large authored
  map, plus water portals, global environment cells and leaks.
  - **Closed 26 December 2026** on the town of TF2-03:
    - **Culling:** the picture matches one cell in 60 of 60 views. A small sky room used to make walls and floors
      vanish; fixed.
    - **Environment cells** are the 3D sky rooms, one per `sky_camera` on 65 retail maps. remap already writes them.
    - **Water portals:** none of the 32 retail TF2 maps has one, so none are needed.
    - **Leaks:** a leaking town draws right. remap never reported a leak for any Respawn game; now it does, with
      the hole's position and a point file.
    - Evidence: `F:/mrvn-light-ab/town28/`, `F:/mrvn-light-ab/leak28/`.
- [x] **TF2-06 Runtime area portals** `[missing]`: authored area portals don't
  open or close at runtime.
  - Closed 19 December 2026, not in the engine: TF2's `engine.dll`, `server.dll` and
    `client.dll` hold no area-portal code or class (no `func_areaportal`, no `areaportal`
    string), and no sampled retail TF1, TF2 or Apex S3 map places one. Visibility is the cell
    and portal graph alone.
- [x] **TF2-07 Default visibility** `[wrong]`: without `_viewportals "1"` the
  map is a single cell. Retail maps are multi-cell, so the opt-in path should
  become the proven default.
  - Progress 27 November 2026: with `_viewportals`, world faces are now split
    per cell by default, giving one cell per mesh (the `portal-budget`
    fixture went from 64 to 1.00 cells per mesh). Retail TF2 averages 1.31
    and TF1 Angel City 1.52.
    - Checked in Northstar and R1Delta with the three-room fixture
      (`.local/respawn/apex-cells-20261127/tf2-cells-contact.png`,
      `tf1-cells-contact.png`).
  - Closed 23 December 2026: TF1 and TF2 maps built from brushes get cells without a key.
    `"_viewportals" "0"` keeps one cell; `"1"` requires cells and stops at a native limit.
    One cell, with a message, is still used for:
    - recovered retail maps (`_remap_mesh`). Their brushes are rough collision, and parts of
      the drawn mesh lie inside them. As walls they hid floors, crates and the sky on Stacks
      in Northstar (`ns-mp_lf_stacks.png`);
    - maps over a native limit. Since 25 December 2026 the blocky voxel maps (UMA, Glitch) fit.
  - Checked in game, one cell against automatic cells, with no geometry missing: Lockdown in
    Northstar (eight views, pixel differences at repeat noise in seven and 0.46% in the
    eighth) and in TFO (eight views, geometry only, as its materials were not mounted);
    E1M1 in TFO (six views).
  - Not measured: how much culling saves. Apex stays opt-in (HV-04).
    Evidence: `.local/respawn/light-ab/` (`nscells.py`, `ns-mp_source_lockdown.png`,
    `tfoL.png`, `sheetE.png`, `cells3/`); regression `regress-20261223-group1-final`.
- [x] **TF2-31 Split meshes lose spawn entities** `[research]`: in Northstar a
  split three-room fixture (`.local/respawn/apex-cells-20261127/titanfall2-cells`)
  loads, renders and collides, but has no `_spawn.ent` entities: 0
  `info_spawnpoint_human`, against 2 in the identical unsplit build.
  - The `.ent` files, partition lump, world bounds and spawn cells are the same
    in both builds.
  - The BSPs differ in meshes, vertices, LEVEL_INFO, probes and lumps 0x1E and
    0x7F.
  - Until the cause is found, splitting stays opt-in for TF1/TF2.
  - Fixed 27 November 2026 (`git log`: "Fix lost spawns with cell-split
    meshes").
    - Cause: building the cell graph before meshing put its portal planes
      ahead of the collision planes in the plane lump.
    - A lump bisection in Northstar pinned it down: swapping in the cell graph
      plus plane lump from the unsplit build restored the spawns, while
      swapping probes, shadow meshes or visibility trees didn't.

### Collision

- [x] **TF2-08 Bevel generation** `[wrong]`: exact retail bevel parity and the
  `TRICOLL_BEVEL_INDICES` selector. Vertex/edge adjacency is ruled out: 12,658
  of 20,067 Coliseum references have no shared vertex.
  - 19 December 2026, decided: keep the functional rule. No game builds bevels: TF2's
    `engine.dll` only loads them (`CollisionBSPData_LoadTriColl`), TFO's DLLs do not name
    them, and Respawn's compiler shipped with no game. The corpus studies
    (`.local/respawn/bevel-*`) found no selection rule. The superset is what the engine needs
    to collide and is checked in game; collision breadth stays under TF1-09 and TF2-10.
- [x] **TF2-09 Flat-triangle tie exceptions** `[research]`: 15 triangles in six
  maps don't follow the tie rule. Explain or reproduce them.
  - Closed 26 December 2026: 229 of 8,363,100 triangles on 19 maps differ. Many have flags computed
    with a later header's vertex base, a fault in Respawn's compiler; others are near ties, and some
    stay unexplained. remap's rule stays
    ([notes](RESPAWN_TRICOLL_PORTALS.md#height-flag-exceptions-26-december-2026)).
- [x] **TF2-10 Collision breadth** `[unproven]`: backfaces, transforms, moving
  props, and projectile and titan sweeps.
  - Closed 26 December 2026 in Northstar
    ([results](RESPAWN_TRICOLL_PORTALS.md#tf2-collision-breadth-26-december-2026)): lines are within
    0.6 units of geometry, and no hull or projectile passes through turned, moving or back-facing
    objects. It found that remap cut and lit brush entities with an `origin` as if they stood at the
    map's origin, in TF1, TF2 and Apex; fixed, and checked by eye in TFO. Recompile maps that have them.
    Evidence: `F:/mrvn-light-ab/coll10/`, `F:/mrvn-light-ab/ent10/`.
  - 1 December 2026: triangle collision is two-sided. Traced from behind, 272 of 300
    triangles of the Nuke port stop a line at their plane and none let one through.
- [x] **TF2-11 Water** `[missing]`: authored water volumes with buoyancy and
  underwater checks. `LEAF_WATER_DATA` and `PHYSICS_LEVEL` are empty in retail;
  document why.
  - 19 December 2026: water is collision contents. TF2 finds it with `CONTENTS_WATER`
    traces (`TRACE_MASK_WATER`, `CWaterTraceFilter`); retail mp_drydock has a primitive with
    contents 0x20, and both retail water maps leave LEAF_WATER_DATA and PHYSICS_LEVEL empty.
    remap already writes `$contentflag water` brushes into the collision as 0x20.
  - In game 19 December 2026 (Northstar, `.local/respawn/tf2-water/`): a 512-unit pool of
    `$compileflag nodraw` + `$contentflag nonsolid water`, surface at z -16. A server
    `TraceLine` down with `TRACE_MASK_WATER` stops at -15.97 over the pool and passes the dry
    floor; the brush-only mask goes through the water to the pit floor (-127.97). Left: a
    player entering the water (`player_enter_water`) and whether any retail map has fluid
    data for buoyancy (both retail water maps leave PHYSICS_LEVEL empty).
  - Code, 19 December 2026: TF2's `server.dll` has the `player_enter_water` /
    `player_leave_water` (and titan) sound events, the `m_bPlayerUnderwater` network field,
    `sv_wateraccelerate` and `superjump_disabled_from_water`, but no script function that
    reads a water level; the Northstar mods have none either. A player check therefore has
    to measure movement (sink speed or acceleration in the pool against the dry floor) or
    listen for the enter-water sound on the client.
  - Closed 24 December 2026: water does not change movement in TF2 multiplayer. In Northstar a
    player and two physics props fell the same way through a 1,000-unit pit of water and a dry
    one. Retail does not need it: mp_drydock's water is at most 24.6 units deep, and no trace
    finds water on mp_black_water_canal. So authored water is collision contents, which work
    (above). Evidence: `.local/respawn/tf2-water/drop/run`, `retail/run`, `retail/runcanal`.

- [x] **TF2-36 Props through floors** `[research]`: TF2's `vphysics.dll` has the unchecked phase-stack
  reads that make props fall in TFO (TFO-02), and `Titanfall2.exe` allows the addresses that trigger
  them. Drop crates in several Northstar launches and compare with bit 35 of the pointer.
  - Closed 27 December 2026: TF2 does not have the fault. 25 of 25 Northstar launches rested all twelve
    crates on the floor. The faulty code never runs: `VPhysics031` in the live game lists no environment, and
    none was in memory at any of ten samples through a match. What moves the props instead was not
    identified. One flat fixture in `tdm` only ([notes](RESPAWN_TF1_LUMPS.md)). Evidence: `F:/mrvn-light-ab/tf236`.

### Lighting, shadows and reflections

- [x] **TF2-12 RTL and SKY channel meaning** `[research]`: the planes respond in
  game, but there is no shader-level decode or retail exposure match.
  - Closed 19 December 2026 from the world pixel shader
    ([RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#the-world-pixel-shader-19-december-2026)):
    SKY A is an RGBM fill weighted by dot(N, Ng); SKY B is the bent sky vector that applies
    `c_skyColor`, about its length squared for a surface facing it; RTL A selects four
    hardware lights; RTL B is their visibility (the sun's gates the cascaded shadows);
    RTL C is `RealTimeLightOverflows`, read only in debug views 503 and 504.
- [x] **TF2-13 Brightness parity** `[partial]`: retail fill spans about 20×;
  see ALL-10.
  - Closed 24 December 2026: SKY A's colour is sRGB-encoded. remap wrote linear bytes (TF1, TF2
    and Apex), and the comparisons below decoded retail as linear, so the "missing" indoor light
    on Colony and Kodai was not real. With the encoding fixed, no sky fill, and props and
    placeholder materials reflecting their measured mean colour, seven views each in Northstar
    sum to 1.02, 1.01, 1.04 and 1.01 times retail's luminance (Kodai, Colony, Township, Stacks;
    0.960-1.083 per view). See
    [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#sky-a-is-srgb-encoded-24-december-2026-later).
    Remaining differences: Township's SKY A is 1.62 times and Stacks' 1.33 times retail's, the
    cubemap term 0.73-0.95 times, probes 0.68-1.01 times.
    Evidence: `.local/respawn/parity/cap34.out`, build `n34`.
  - 24 December 2026: bounce rays stopped at 2,048 units; they now cross the whole map.
    With that and reflectance = mean colour + mean specular
    (`recovered_albedo.py --specular`), SKY A against retail goes from 0.56 to 0.82 on Kodai
    and 0.63 to 0.75 on Colony, but 0.97 to 1.18 on Township and 1.01 to 1.09 on Stacks. In
    Northstar the summed luminance of seven views is 1.04, 1.06, 1.13 and 1.07 times retail's
    (Kodai, Colony, Township, Stacks), from 0.99, 1.04, 1.08 and 1.10: no clear gain in game.
    Still open: given retail's own light on every surface, one bounce in remap returns 0.65-0.85
    of retail's SKY A on Kodai, Colony and Stacks; the rest is unexplained. See
    [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#what-the-missing-bounce-is-not-24-december-2026).
    Evidence: `.local/respawn/parity/cap33.out`, builds `f3`, `fm`, `hop1`.
  - 23 December 2026: slots, static PBR lights, bounces, probes and cubemaps now follow
    retail; see [the comparison](RESPAWN_LIGHTING.md#slots-bounce-probes-and-cubemaps-against-retail-23-december-2026).
    In Northstar (seven views each), luminance / error against retail: Kodai 0.929-1.037 /
    0.020-0.057, Colony 0.886-1.075 / 0.029-0.064, Township 1.021-1.148 / 0.019-0.051,
    Stacks 1.001-1.198 / 0.030-0.053. Kodai's views 0, 3 and 4 are fixed, and SKY A on
    Township and Stacks matches (0.140 against 0.136, 0.351 against 0.338). Kodai, Township
    and Stacks used retail's cubemap per mesh. Evidence: `.local/respawn/parity/cap31.out`,
    `cap31c.out`. Still open: SKY A at about 60% of retail's on Colony and Kodai, seen in
    small indoor rooms; the sky term 0.78-1.35 times and the cubemap term 0.91-1.39 times.
    TF1 and Apex use the same code but were not looked at in game.
  - 22 December 2026: the full Forwardbase Kodai rebake confirms the prop
    shadow filter on a larger retail map (96.2% CSM membership agreement on
    30,900 matched props). Baked SKY A reaches 94% of retail on Kodai.
    Offline spatial filtering reduced SKY B vector-length error from 0.153
    to 0.129. The bright floor in the first captures was missing geometry. Three
    faults are fixed and checked in Northstar: more than 2,048 draw batches, prop
    boxes turned 90 degrees, and inner visibility nodes without their reference
    run. Error is now 0.049-0.175. Still open: Kodai's shaded rooms (too blue in
    view 0, floor too dark in view 3), Township's sky (1.32 times) and cubemap
    (1.56 times) terms, and SKY A at half of retail's on Township and Stacks. See
    [the Kodai comparison](RESPAWN_LIGHTING.md#forwardbase-kodai-rebuild-22-december-2026).
  - 3 December 2026: the bounce in SKY A is too strong against retail. Decoded linear
    SKY A means: Stacks retail 0.35, remap 1.59 at the default `_bouncescale 3`, 0.19
    with no bounce. Coliseum retail 0.003, remap 0.085.
  - 5 December 2026: the decode is right; every tool uses the same RGBM formula and
    plane layout. The old "Coliseum 0.014" was the median of *nonzero* texels, and
    87% of Coliseum's atlas is zero (charted mean 0.003). The gather already returns
    irradiance in static-light units, so the default is now 1, as in the Apex baker.
    In game on Stacks, luminance against retail per camera: bounce 3 1.75-3.87x,
    1 1.40-2.50x, 0.5 1.19-1.72x, 0 0.97-1.14x (error 0.021-0.055, the best match).
    So remap's other terms are already as bright as retail's SKY A plus everything
    else, although remap's SKY A is lower (0.19 against 0.35). Open: which engine
    term remap overstates (SKY B ambient or the sun) before bounce can be tuned
    further. The rest of the difference is brighter specular (cubemaps).
  - 5 December 2026, all 36 retail maps (23 MP, 13 SP) and plane edits in game; see
    [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#all-36-retail-tf2-maps-5-december-2026).
    Retail SKY A means are 0.10-0.42 (MP median 0.20, SP 0.19); Coliseum (0.003) is
    the only dark map. SKY A does not follow the sky ambient, so it holds baked
    indirect and static light only. On retail Stacks, SKY A off gives 0.76-0.96x
    frame luminance, SKY B at full length 1.07-1.36x, and the sun's RTL mask (0 or 255
    everywhere) nothing. With SKY A off in both builds, remap's surfaces are still
    5-15% brighter, while remap's probes make props darker (0.59-0.93x).
  - 19 December 2026: not SKY B. With the shader's formula and each texel's normal, the sky
    factor is 0.338 on retail Stacks and 0.322 on remap's bounce-0 rebake (up-facing 0.499
    and 0.504). The sun mask changed nothing because bit 0 of `c_globalLightingFlags`
    replaces it. Left: the normal-mapped normal (the sky and SKY A terms use it, so tangent
    frames matter) and specular, which the shader scales by CMA times the texel's ambient.
  - 19 December 2026: remap's cubemaps were 5-6x too bright. Checked in code first: the
    `buildcubemaps` command is a stub in TF2, Apex S3 and S30, and real only in TF1/TFO
    (Source's builder, which needs a `vtex_dll` retail does not ship). Retail cubemaps'
    mean luminance times CMA has a median of 0.29-0.40 on most of the 36 maps; remap wrote
    1.58 on Stacks, holding albedo x irradiance where a cubemap holds radiance (/pi). In
    game on Stacks (bounce 0 rebake, retail's cubemap origins): luminance against retail
    1.13-1.55x, with retail's cubemap lumps 0.97-1.06x, with remap's cubemaps / pi
    1.00-1.19x (error 0.038-0.063 from 0.078-0.152). On Township (default bake) remap's
    cubemaps were 3.1-3.4x retail's at the same origins; in game 1.31-2.19x before and
    1.22-1.73x after. remap now divides by pi (`_cubemapscale` multiplies further).
    Still open: the default bake's other terms (Township and Stacks 1.2-2.3x at default
    settings), and remap's probe ambient at Township's cubemaps, twice retail's (CMA).
  - 19 December 2026, later: those other terms were the test projects' placeholder
    albedo 0.5; retail's mean is 0.094 (Stacks) and 0.078 (Township).
    `tools/respawn/recovered_albedo.py` gives a recovered project retail's mean colour
    per material from the user's own paks. And remap wrote specular intensity 1 into
    every spot's world-light record, where retail carries the entity's
    `_specular_intensity` (and `_emitter_radius`) on about 29,000 lights of the 36 maps;
    fixed. In game at default settings: Stacks 1.00-1.22x (error 0.035-0.064), Township
    1.05-1.26x (0.040-0.071), from 1.15-2.05x and 1.22-1.76x. Left: remap's SKY A is now
    below retail's (Stacks 0.255 against 0.338, Township 0.074 against 0.136) while the
    frames are still up to 26% brighter, so a runtime term (sun or specular) is still
    high in some views. See
    [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#retail-albedo-and-light-specular-in-parity-rebakes-19-december-2026).
    Evidence: `.local/respawn/parity/mp_lf_stacks/`, `parity/mp_lf_township/`
    (`cubescale_20261219.sh`), `lighting-survey/cube_survey.py`; notes in
    [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#cubemaps-against-retail-19-december-2026).
  - 20 December 2026: the terms measured in game. The console variables `mat_sun_scale`,
    `mat_sky_scale` and `mat_envmap_scale` switch off one shader term each, so each
    term's share of a frame was captured for retail and remap. On Township the sun
    matched (1.03x) and the sky term was 1.40x, though remap's lightmaps hold less sky
    than retail's on average. The cause: the TF2 baker never let static props block
    lightmap rays, so the courtyard under Township's buildings baked as open sky (sky
    factor 0.407 against 0.284). Props now shadow lightmaps, except those flagged `0x10`
    (Source's no-shadow flag; on ten retail maps none of them is in the cascaded shadow
    tree, which remap now also leaves them out of). And a sun keeps its RTL slot only
    where it reaches the texel or a neighbour, as on five retail maps (remap had slots on
    63-67% of texels, retail 15-25%). In game: Township 0.986-1.167x (error 0.035-0.052)
    from 1.044-1.261x (0.042-0.073); Stacks 0.927-1.109x (0.030-0.053) from 0.998-1.217x
    (0.035-0.063). Left: remap's average sky factor is now below retail's (props block
    more sky than retail's do), Township's sky term is still 1.24x in its views, and
    cubemap reflections are 1.56x (Township) and 0.69x (Stacks). See
    [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#sun-slots-and-prop-shadows-20-december-2026).
  - 20 December 2026, later: what props shadow, checked texel by texel on Township, Stacks
    and Colony (a regular outdoor map, 9,901 props).
    - Retail's sky visibility ignores props: where they darken remap's sky factor from
      0.65-0.86 to 0.06-0.08, retail's stays at 0.57-0.84. remap's sky rays now see the
      world only.
    - Props shadow the sun mask and the bounce through their collision models (Source
      VRAD's default): sun-mask error 0.029, 0.039 and 0.063 against 0.033, 0.070 and 0.152
      with render meshes. Colony's atmosphere shell has no collision model and blocked all
      sun in remap. remap reads the PHY that MDL v53 embeds.
    - Retail's cascaded shadow tree holds only props the sun reaches; remap's sun test
      agrees on 93.5%, 96.4% and 92.7% of props.
    - In game: Stacks 0.971-1.101x, error 0.029-0.041 (the closest so far, sky term
      1.02x); Township 0.977-1.194x, error 0.036-0.057 (sky term 1.37x, cubemap 1.70x).
      Township's worst views show a sky term 1.72x on floors where remap's baked sky is
      below retail's, so that residual is not in the bake; the parity floor material and
      the cubemap term are next.
    - Open: retail's sky visibility is smoother (a 100-200 unit blur lifts the Township
      correlation from 0.69 to 0.90; a wider in-chart filter does not), and SKY A is about
      half of retail's on all three maps. See
      [RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md#what-static-props-shadow-in-retail-20-december-2026-later).
- [x] **TF2-32 Suns of volume-claimed environments** `[gap]`: retail lights the
  lightmap inside each `light_environment_volume` with that environment's sun. On SP
  maps these are large regions (`sp_hub_timeshift`: 408k and 50k texels;
  `sp_crashsite`: 126k), and the MP menu stage gets 27. remap gives only the gameplay
  environment a realtime sun, so other regions get the wrong sun and ambient.
  - Done 6 December 2026. Texels inside a volume take that environment's sun slot and
    ambient, and the volume's world meshes and props cast into that environment's shadow
    meshes and cascaded-shadow tree.
  - In Northstar (`.local/respawn/tf2-32/`), a yard inside a blue-sun volume is lit blue
    and the box's shadow follows the blue sun.
  - With sun slots alone the box cast no shadow: a sun shadows only from its own
    environment's casters.
- [x] **TF2-33 RTL light count** `[gap]`: the ninth byte of each embedded RTL texel
  counts the realtime lights that reach it. It is nonzero on 9-52% of texels on all 36
  retail maps; remap writes 0. Test in game whether the client reads it
  ([RESPAWN_RETAIL_VALIDATION.md](RESPAWN_RETAIL_VALIDATION.md)).
  - Closed 5 December 2026 in Northstar: retail Stacks with every RTL C byte set to 0, or
    to 4, looks the same as the unedited map (frame luminance 0.997-1.017x, error within
    the noise between sessions). Writing 0 is fine.
- [x] **TF2-34 Mesh cubemap rule** `[research]`: the rule remap uses (the
  highest-priority `envmap_volume`, else the nearest cubemap) matches 60.8% of 237,248
  retail meshes: 74.9% inside volumes, 52.2% outside. On seven maps it matched 80%.
  Next test: the nearest cubemap visible from the mesh.
  - 6 December 2026, Northstar, retail Stacks with its real cubemaps (earlier renamed
    captures had silently used the engine's fallback cubemap):
    - The client reads the mesh byte. Putting every mesh on cubemap 0 is visible (error
      0.013-0.032).
    - Remap's rule changes 401 meshes but stays within noise. Check a map with glossy
      floors before closing.
  - 19 December 2026, more rules on all 36 retail maps (237,248 meshes;
    `.local/respawn/lighting-survey/cuberule*.py`, results in `results/cuberule*.json`).
    None beats remap's 60.8%:
    - Outside volumes: same visibility cell 51.3%, nearest to the mesh box 52.1%, against
      52.2% for the nearest centre.
    - Per face, as VBSP picks per side before meshes merge (first triangle, area-weighted
      vote, nearest cubemap in front of the face): the same or worse (Stacks 77.3% centre,
      76.6% vote, 43.2% in front).
    - Inside volumes, tie-breaks between equal priorities decide only 25 of 89,592 meshes;
      reading the volume planes in world space instead of origin-relative drops to 51%.
    - The misses concentrate: Forwardbase Kodai 21% and sp_s2s 19%, against 94% on Angel
      City and 100% on sp_training. On Forwardbase most meshes inside the volume with
      `cubemapID` 4 use cubemap 2, so its entity file and its compiled meshes disagree.
      That looks like entities edited after the BSP was compiled (as with Boneyard's AI
      graph), not a different rule.
  - Closed 19 December 2026 with the glossy-floor check: keep remap's rule. Northstar,
    retail Forwardbase Kodai (metal floors indoors), the map where the rule fits worst: it
    changes 4,589 of 5,800 mesh cubemaps. Seven views from the spawns nearest the changed
    meshes, locked exposure (`.local/respawn/parity/mp_forwardbase_kodai/`, `compare.json`,
    `cube_rule-worst.png`).
    - Unedited copy against retail: mean sRGB error 0.0007-0.0062, luminance 1.000-1.001.
      Repeat captures differ by up to 0.0105.
    - remap's rule: error 0.0073-0.0147, luminance 0.988-1.031. The difference image shows
      it only in floor reflections; side by side the frames look the same.
    - No rule tried fits retail better, and where the fit is worst the result still looks
      like retail. The exact rule of Respawn's unshipped compiler stays unknown.
- [x] **TF2-35 Menu stage and fog physics** `[gap]`: in retail, the menu stage's
  shadow environment owns one shadow mesh and one CSM node, and `fog_volume` brush models
  have PHYSICS_COLLIDE data (100 models on 13 maps). remap writes neither.
  - 6 December 2026: each environment now owns the shadow meshes inside its volume (TF2-32),
    so the menu stage owns its own casters, as in retail.
  - 5 December 2026, Northstar: retail Wargames with its physics data emptied shows the
    same fog from six spawns and above (within noise). The menu shadow mesh is untested.
  - Code, 19 December 2026: TF2's `server.dll` has `CFogVolume` and a `fog_volume_debug`
    command ("Fog Volume %s found at position", "No Fog Volume found at given position"):
    the volume is looked up by position, as in Source's `CFogVolume`, which uses its
    collision bounds and not VPhysics. VBSP writes physics for every brush model, so
    retail's data is probably a by-product. In game the command printed nothing in
    Northstar's log, with or without `developer 1`
    (`.local/respawn/parity/mp_wargames/fog_check.py`), so this is not yet confirmed.
  - Closed 26 December 2026:
    - **Fog physics is not needed.** Read from `server.dll` (sha256 `a5ca3a25c8ae5695...`):
      `CFogVolume::Spawn` (RVA 0x14c310) makes the volume `SOLID_BSP` and not solid, and the lookup by position
      (0x14bbf0) clips a ray to each volume. That uses the brush model, not the physics data.
    - **The menu stage's shadow mesh works.** In Northstar a pillar built into the menu stage casts a shadow
      away from the menu's sun. The same map without the pillar has no such shadow
      (`F:/mrvn-light-ab/iso22/pillar2.png`).
- [x] **TF2-14 Switchable lights** `[research]`: entity I/O toggles or style
  strings, if any engine path exists. Feeds ALL-09.
  - Closed 19 December 2026. Map lights do not switch: the server keeps Source's `light` and
    `light_spot` inputs (`TurnOn`, `TurnOff`, `SetPattern`, `FadeToPattern`) and the
    `lightstyles` table, but every retail world light has style 0 (ALL-09). Retail lights
    and pulses from client script: `CreateClientSideDynamicLight(origin, angles, color,
    radius)`, then `SetLightColor` each frame (`cl_titan_cockpit.nut`). In Northstar a client
    script on the CMA fixture lit its dim room red (mean red 14 to 60) and left the other
    rooms unchanged (`.local/respawn/tf2-dlight/`, `dlight-contact.png`). `light_dynamic`
    (CDynamicLight: `m_On`, `m_LightStyle`) is in both DLLs too; not tested.
- [x] **TF2-15 CMA value** `[unproven]`: the placeholder is 5.0 near menu anchors
  and 1.0 elsewhere. The in-game A/B contradicts a simple multiplier.
  - Solved 1 December 2026 ([RESPAWN_FLOWSTATE.md](RESPAWN_FLOWSTATE.md), Cubemaps): it is
    the reciprocal of the ambient light, exact to 7 digits on 8 retail maps. remap now
    writes it.
  - Closed 1 December 2026 in Northstar (`.local/respawn/cma-ns/ab.png`, the rule above,
    1.0 below): in a dim room (15.9) model reflections go from black to visible; the bright
    room (0.48) and the yard (0.57) barely change.
  - Found on the way: every model reflected cubemap 0, because remap wrote 0 as the
    cubemap of each probe reference. They now name the one around them.
- [x] **TF2-16 CRC value** `[wrong]`: always written as 0. Semantics unknown.
  - Closed 29 November 2026: keep 0
    (`.local/respawn/tf2-crc-20261129/vtf_crc.py`).
    - The `CRC` VTF resource is non-zero and different in every retail
      cubemap: 13 TF2 and five Apex files.
    - It matches no CRC32 of the VTF's own bytes: the payload, the header,
      the top mip, the CMA block, or the file with the field zeroed. So it
      is most likely taken over the source image before BC6H encoding, as
      vtex does, and can't be derived from the output.
    - The engine doesn't check it. Retail TF2 single-cubemap VTFs
      (`cubemapdefault*.vtf`, `cNNN.vtf`) ship with no CRC resource at all,
      and our zero-CRC cubemaps render in Northstar and R5Reloaded (HV-01).
- [x] **TF2-17 Cubemap mesh assignment** `[wrong]`: the nearest-centre rule
  matches retail on only 30–100% of meshes. Needs a rule that matches a
  measured majority.
  - Done 27 November 2026: retail uses `envmap_volume` entities.
    - The highest-`priority` volume containing a mesh's bounds centre gives
      the cubemap; meshes outside every volume fall back to the nearest.
    - Match against seven retail TF2 maps: 80.3% (Angel City 94%, Colony 95%),
      against 29% for nearest-only.
    - Apex S3 follows the same rule: World's Edge 62.6% (nearest 17.6%),
      Firing Range 88.1%.
    - The TF2 and Apex writers apply it (volume `cubemapID`, or `target`
      naming an `env_cubemap`), checked by the `tf2-envmap-volume` regression.
  - **Fixed 31 December 2026, from the first in-game check:** a volume around part of a room did nothing.
    - remap merged the room into one mesh and only then looked for a volume, at that mesh's centre. The merge
      of maps without `_meshcluster` also ignored the brush-side cubemaps. Now every face asks for its volume
      (TF2 and Apex) and meshes merge only with others of the same cubemap.
    - Northstar, two equal floor slabs in a red room, one in a volume naming the blue room's cubemap: its blue
      went from 4.0 to 15.9 and from 4.6 to 19.7 (two views), the other slab's stayed at 3.8 and 4.5.
    - Retail (four maps with volumes): in 85% of the meshes whose triangles lie in different volumes the
      cubemap is one of theirs, against 59% for the centre's. The script checked its geometry decoding on
      69% of the meshes only, so take the figures as approximate.
    - Regressions `tf2-envmap-volume` (now with touching slabs) and `apex-envmap-volume`; the Apex change has
      no in-game check. Evidence: `F:/mrvn-light-ab/envvol/` (`r2-*` before, `r3-*` after),
      `.local/respawn/samples/envmap_tri.py`.
  - Still open: the remaining mismatches with retail (about 15% inside volumes).
- [x] **TF2-18 Probe placement** `[wrong]`: one probe per static prop plus
  environment probes. Retail placement is adaptive. Compare counts and weights
  against a retail sample.
  - Closed 27 November 2026: the description was out of date.
    - Since 6 November (`afd25b4`) probes follow walkable surfaces: a 64-unit
      lattice 24 and 72 units above lit floors, median neighbour spacing 48
      against retail's 56–129 (Gravemind lighting note).
    - Weights match retail: 255 on over 99.9% of light links in Colony and
      Angel City, and on ours.
    - Light links per probe vary with light density in both (retail 0–4).
  - Remaining probe work is TF2-19 (accelerator).
- [x] **TF2-19 Probe accelerator** `[unproven]`: the probe BSP (0x06/0x07) is
  left empty and the engine falls back to the KD tree. Run an on/off
  comparison.
  - Done 28 November 2026: the description was out of date; current builds
    write the probe BSP (`EmitLightprobeBsp`).
    - A/B in Northstar: the targeted-spot map against a copy with 0x06/0x07
      emptied, third-person pilot at five spots (lit pools, dark corners,
      dark spawn).
    - Captures differ by under 0.1 grey levels
      (`.local/respawn/tf2-targeted-spot-native-20261126/probebsp-contact.png`).
    - The tree only speeds lookups up; it's kept, as retail ships it.
- [x] **TF2-20 Alpha shadow contrast** `[unproven]`: the alpha-shadow fixture
  loads, but its shadow delta is at the capture noise floor.
  - Progress 28 November 2026: the old fixture had no sky around the yard
    and no sun visible on the floor.
    - In a sky-roofed, sunlit yard
      (`.local/respawn/apex-cells-20261127/build_alpha_tf2.py`,
      `tf2-alpha-contact.png`), Northstar draws the same sun shadow for a box
      in the alpha stream as in the opaque stream (Coliseum concrete).
    - With a missing material it still casts one, because TF2's magenta
      fallback texture is opaque.
  - Done 28 November 2026: cut-out check with Angel City's
    `world/metal/chain_link_fence`
    (`build_alpha_tf2.py --fence`, level rpak aliased to `mp_angel_city`).
    - In the alpha stream the fence box casts a chain-link patterned shadow.
    - In the opaque stream the same box casts a solid one
      (`tf2-fence-contact.png`).
- [x] **TF2-21 Cascades and small holes** `[unproven]`: compare cascade
  behaviour with retail.
  - Done 28 November 2026: a sunlit yard under a roof of slabs with slits 8,
    16, 32, 64 and 128 units wide (`build_alpha_tf2.py --holes`).
    - In Northstar every slit, down to 8 units, lights a stripe on the floor,
      seen from under the roof and from about 1,000 units away
      (`.local/respawn/apex-cells-20261127/tf2-holes-contact.png`).
    - Cascade selection and resolution are the engine's. The compiler only
      supplies shadow meshes and the CSM tree, and these don't limit hole size.
- [x] **TF2-22 Menu and gameplay isolation** `[unproven]`: full menu-stage scene
  parity beyond the structural environment ranges.
  - Closed 26 December 2026 in Northstar: three builds of one map, with only the menu's lights or only the
    gameplay sun changed, captured with the player standing in each area.
    - Image change where the lights did not change: 0.001-0.002 in play and 0.004-0.014 at the menu stage. Two
      captures of one build differ by 0.004 and 0.011. Where they did change: 0.17-0.22.
    - It covers world surfaces, characters, their shadows and the menu stage's own pilot and titan.
    - Parity with retail's stage was measured on Coliseum on 3 December 2026 (ALL-04).
    - Evidence: `F:/mrvn-light-ab/iso22/` (`build.py`, `sheet.png`, `run_*/`).

### Materials, models and packaging

- [x] **TF2-23 Dependency closure** `[missing]`: arbitrary model, material and
  texture closure, with a `--strict` manifest check like TF1's.
  - Closed 26 December 2026: `tf2_dependencies.py`
    ([what it follows](RESPAWN_NORTHSTAR_TEST.md#checking-that-nothing-is-missing)).
    - **Retail:** on seven maps (Coliseum, Angel City, Stacks, Kodai, Homestead, Glitch, Colony) its rules find
      the world materials and the entity models' materials. Drawn-only materials and a sample of static props were
      checked on five of them.
    - **In Northstar:** of three props spawned side by side, the one it reported drew as checkerboard and the
      two it did not report drew correctly.
    - **Installed mods:** five of seven are complete. Lagoon lacks four animated fan models. Lockdown
      names `_vis_shell`, which is in no pak.
    - Not covered: sounds, particles, models named only in scripts, and a skinned model that has only
      a `_fix` material.
    - Evidence: `F:/mrvn-light-ab/dep23/` (`props_run3/view0.png`, `report_*.txt`), `dep23*.py` beside it.
- [x] **TF2-24 Production RPak and STBSP writers** `[missing]`: `pack_vpk.py`
  is for small tests and `rpak.py` is read-only. Texture streaming (STBSP) and
  every shader pass are needed.
  - Done 26 December 2026 ([RESPAWN_TEXTURE_STREAMING.md](RESPAWN_TEXTURE_STREAMING.md)):
    - **STBSP:** remap writes `<map>.stbsp` with real records for world and static prop materials, after every
      Titanfall 2 compile, or for a finished BSP with `-stream`. The packagers keep it. Before, it had no records,
      so streamed textures, and with them most retail materials in custom maps, stayed blurred.
    - **Checked in Northstar:** a streamed texture reaches mip 0 like a resident one; a retail wall and a retail
      prop are sharper with their records (`F:/mrvn-light-ab/tf224/s1.png`, `s2c.png`, `s4.png`).
    - **Against retail:** every material of Stacks' and Kodai's files is in ours; median bin difference at most 0.31.
    - **RPak:** RePak writes them, starpaks included. **VPK:** `pack_vpk.py` packs the map ports.
    - **Shader passes:** opaque, alpha-tested and translucent world materials come from retail templates
      ([RESPAWN_MATERIAL_TEMPLATES.md](RESPAWN_MATERIAL_TEMPLATES.md)); any other retail material can be made a
      template the same way.
    - **Limit:** props whose models are not in the project's assets get no records.
- [x] **TF2-25 Unknown game-lump versions** `[research]`: decode them or reject
  them explicitly.
  - Done 29 November 2026:
    - **Retail survey:** every sampled TF2 map carries exactly one game-lump
      entry, `sprp` version 13. TF1 uses `sprp` version 12.
    - **`game_lump.py`** already marks any other entry or version
      `decoded: false` and refuses to relocate it.
    - **Compiler reader:** `Titanfall::LoadAndParseGameLump`
      (`titanfall_decompile.cpp`) is now a bounds-checked directory reader.
      - It decodes `sprp` v12 (84-byte placements after the leaf table) and
        v13 (64-byte placements), including angles.
      - It skips any other entry or version with a warning naming it. Before,
        it read every `sprp` as v12 and ignored the leaf table.
      - That reader is reached only through `-convert`, which is stubbed out
        at present (`g_game->load` is commented out).
- [x] **TF2-26 Clean cold load** `[unproven]`: a prop-heavy map with custom
  assets loads from a clean deployment, with missing assets recorded as
  failures. `build_northstar_test_mod.py` still records
  `ingame_tested: false`.
  - Closed 26 December 2026: `tf2_cold_load.py`
    ([how it works](RESPAWN_NORTHSTAR_TEST.md#checking-the-zip-from-a-clean-start)).
    - **Passes:** a remap build with 1,370 static props of 685 custom models, 903 custom model materials and
      three custom world materials, from its zip alone in a new profile. It loaded cold, then Coliseum, then again;
      seven views differ by at most 0.026 between the two loads.
    - **Fails as it should:** the installed Lagoon mod, naming its four missing models.
    - The result is written beside the zip with the zip's sha256, as a builder cannot know it beforehand.
    - Evidence: `F:/mrvn-light-ab/cold26/` (`build.py`, `run1/cold_load.json`, `lagoon_strict/cold_load.json`).

### Entities, modes and gameplay

- [x] **TF2-27 All retail modes** `[unproven]`: Attrition, Bounty Hunt,
  Hardpoint, CTF, LTS, Pilots vs Pilots, Frontier Defense, Coliseum, Live Fire
  and the rest, each with spawns and objectives.
  - Closed 26 December 2026 in Northstar. Skirmish (`tdm`), `ps`, `aitdm`, `at`, `cp`, `ctf`, `lts`,
    `ttdm`, `mfd`, `ffa`, `fra`, Coliseum and Live Fire (`speedball`) each run from spawn to
    the end of the match on three authored flat maps, the same as on retail Angel City,
    Coliseum and Stacks. A probe captures the hardpoints, takes and returns the flag,
    calls a Titan, respawns, ends the match and boards the evac ship.
    `F:/mrvn-light-ab/modes27/` (`ours.log`, `retail.log`, `quiet.log`).
  - **Attrition had no soldiers** on a map without an AI graph. `build_tf2_ain.py` writes one
    ([notes](RESPAWN_NAVMESH.md#titanfall-2-ai-graphs-ain-version-57-26-december-2026)): 23 soldiers after
    30 seconds on our map, 22 to 25 on retail Angel City.
  - **Frontier Defense** is only a stub in Northstar, so nothing of it can be tested there.
  - **Script errors and a crash in the first runs were the harness's.** The ARES mod asked the
    server's script VM for work four times a second. Attrition, Bounty Hunt and Hardpoint
    then broke in 5 of 6 runs, on retail as on ours ("Network var ... was not registered",
    or a crash in the VM). Without it: 0 of 12.
  - Not covered: more than one player, and terrain other than flat ground on our own maps.
- [x] **TF2-28 Sustained multiplayer and repeated cold loads** `[done]`.
  - 26 December 2026, repeated loads done: 28 loads of seven maps in one launch, no errors and steady
    load times. The game's private memory grew by about 160 MB a round after the first two
    (`F:/mrvn-light-ab/sustain/main1/`). `tf2_cold_load.py --repeat N` repeats this for one mod.
    Whether retail grows as much is not known: six retail-only sessions froze Northstar on their 2nd to
    17th load ([notes](RESPAWN_NORTHSTAR_TEST.md#checking-the-zip-from-a-clean-start)).
  - Multiplayer: closed 28 December 2026 on the maintainer's report, not on a recorded test. The maintainer played
    the surf maps in multiplayer, and some of the Apex backports were tested in the Ion client. Player
    counts and session lengths were not noted.
- [x] **TF2-29 Retail gameplay entities** `[research]`: ziplines, titan spawns
  (`info_spawnpoint_titan`), dropship paths, minimap, loading screen and 3D
  sky, all checked in game.
  - Progress 29 November 2026:
    - **3D sky:** done, see TF1-06; checked in Northstar.
    - **Ziplines (`move_rope`) and custom loading screens:** checked in
      Northstar on 2 November 2026 (Gravemind, "Map entities, safety volumes
      and Northstar gameplay adaptation").
    - **Titan call-in** works with a baked navmesh (TF2-30, 30 November
      2026).
    - **Minimap:** done 26 December 2026 with `build_minimap.py`, right at three positions in
      Northstar (`F:/mrvn-light-ab/minimap/t2hud-grid`, `t2hud-rel`), and in TFO for TF1 maps
      (`tfo-run-grid`, `tfo-run-rel`). See [RESPAWN_MINIMAP.md](RESPAWN_MINIMAP.md).
    - **Dropship intros and Titan match starts:** done 26 December 2026 in Northstar
      ([notes](RESPAWN_NORTHSTAR_TEST.md#dropship-intros-and-titan-match-starts), `F:/mrvn-light-ab/start29/`).
      `path_track` is scenery on retail Angel City that no Northstar script uses, so it is not needed.
    - The class inventory is in
      `.local/respawn/entity-corpus-20261127/tf2.json`.

### Navigation and AI

- [x] **TF2-30 Navmesh generation** `[partial]`: calling in a titan without a
  navmesh failed in game. Frontier Defense and AI need navmesh files for every hull.
  - Progress 1 December 2026 ([RESPAWN_NAVMESH.md](RESPAWN_NAVMESH.md)):
    `build_navmesh.py` and `navmesh/navbake.cpp` bake all four hulls from a
    compiled BSP, now with jump and climb links, `polyMap` and per-agent
    reachability, on r5sdk's Recast and ranges measured from the retail campaign.
    - **In Northstar** (`.local/respawn/navmesh`): hull clamps and random
      positions are correct, a grunt walks around a wall through its gap, and a
      called-in titan drops and stands. A grunt climbs a 100-unit platform.
      The same map without navmeshes crashes in `NavMesh_RandomPositions`.
    - **Static props** (`prop_collision.py`, `--models`): on retail Glitch an NPC
      hull is stuck at 3 of 600 navmesh points, 13 without props and 16 on the
      NorthstarNavs one. 9 of 16 grunts reach their goals (NorthstarNavs 11).
      Glitch's bases stay separate because of 24-unit parapets.
    - **Packaged with ports** (`--mod`, or `--navmesh-tools` in the builders): 16 of
      16 grunts arrive on Source Nuke (0 without) and Minecraft Glitch, 10 on E1M1,
      and 0 on Trainstation 02 and Academy 2, whose areas a human cannot connect.
    - **On the BSP, 19 December 2026:** the bakers are libraries (`r2navbake`,
      `r5navbake`); `build_navmesh.py` hands them the BSP's collision in memory, with no
      `.navg` file between. Brush faces are cut in C++ (tf1coll). Retail sp_crashsite bakes
      in 54 s instead of 165 s; all 13 navmeshes of sp_crashsite and the two fixtures are
      byte-identical to the old executables' (not run in game again, as nothing changed).
    - **AI graphs, 26 December 2026:** `build_tf2_ain.py` writes the `.ain` that Attrition and
      the drop scripts need; every script node of five shipped graphs is reproduced, 751 of 761
      on Rise and 2,683 of 2,696 on Angel City. Heights on slopes and the dropship bits are not.
  - Closed 26 December 2026: ten Titans, ten reapers and ten grunts were each sent to a spawn over 1,200
    units away on retail Angel City and Rise. On our navmesh 57 of 60 arrive, on the community one 56
    ([table](RESPAWN_NAVMESH.md#titans-reapers-and-grunts-26-december-2026)).
    - **Frontier Defense cannot be checked:** Northstar's mode is an empty stub without waves, on
      retail maps too.
    - Known differences of the AI graph from shipped ones: node heights on slopes, and dropship bits (0).

---

## 4. Apex Legends Season 3 — R5Reloaded (release 1.0)

27 December 2026 - [Season 31 preview](RESPAWN_APEX_S31.md).
Windows x64 editor and compiler with a separate Genesis client archive.
Editor load, 57 wraps and four cubes verified. Native gameplay remains
unverified. Release evidence in .local/respawn/genesis/s31-release/.

22 December 2026 - [Season 31 experimental client](RESPAWN_APEX_S31.md).
The apexlegends_s31 compiler target and packer built Genesis as rBSP 54.1.
Four installed gameplay maps passed structural checks. All 57 wrapped files
and four cube streams round-tripped. Evidence and the developer archive
are under .local/respawn/genesis/ in s31-checks.json and packages/.

21 December 2026 — [Genesis developer range](RESPAWN_GENESIS_RANGE.md).
Three archives are under `.local/respawn/genesis/packages/`. The R5Reloaded
payload matches the earlier TDM test. The Flowstate mod and a temporary
Flowstate build of the standalone developer MAP passed pad and four-way
ride checks (`fs2/`, `dev1/`). Two installed Season 31 gameplay maps use
client rBSP 54. The developer ZIP contains cook inputs and an offline preview.

The isolated S3 client verified single and linked doors, inventory pickup
and restock, a supply bin, loot ticks and damageable, respawning dummies.
The traversal build adds a reusable jump pad and two rooftop ziplines. The
client verified launches, a double jump and four rides with grounded landings.
All 28 dedicated traces passed, followed by a second load and a stock map.
See `.local/respawn/genesis/traversal/{client,dedicated}/` and the earlier
`playable/{client,weapons}/` under the same Genesis directory. The outer yards
are estimates. Physical input devices and multiplayer remain untested.

The [Survival Games cave investigation](RESPAWN_MINECRAFT_APEX.md) found an
embedded camera and traced the older wall brightness to the former ambient
floor. The bake is unchanged. See `F:/mrvn-light-ab/remapgaps/view_stats.log`.

Working today: the S3 backend is in the compiler. The fixture room and a
recovered `mp_box` render in the S3 client, with 14/14 native trace checks.
Per-face lightmaps, realtime spots with smooth edges and aimed targets, prop sun
shadows and trigger touch also work.

### Map format

- [x] **APEX-01 BSP reader** `[missing]`: `LoadR5BSPFile()` is unimplemented
  (`apex_legends_bsp.cpp:49-50`), and `EmitStubs()` has no Apex definition.
  - Closed 26 December 2026 without a reader. remap has none for any Respawn game, and the
    modes that would use one (`-vis`, `-light`, `-export`, `-import`, `-json` and others) did
    nothing with a compiled map and mostly returned 0. `-vis`, `-export`, `-exportents`,
    `-import` and `-json` now stop with an error that names the Python tools, which do read
    v47 (`inspect_bsp.py`, `validate_records.py`, `decompile_bsp.py`). The unused
    `EmitStubs()` declaration is gone (`F:/mrvn-light-ab/apex01`).
- [x] **APEX-02 Field semantics and lump versions** `[unproven]`: bounded
  validators for every lump, and an explicit failure path for unsupported
  versions.
  - Done 26 December 2026: `validate_records.py` checks v47 (`apex_records.py`). Twelve retail
    Season 3 maps give no issue and no warning, seven of them unseen when the rules were
    written; 0x2B is the one lump without a rule. Unknown versions, revisions and partial
    records are errors. The regression run now validates every Apex map it compiles, and
    LEVEL_INFO's model count follows retail
    ([notes](RESPAWN_APEX_S3.md#validator-26-december-2026); retail lumps and probe scripts:
    `F:/mrvn-light-ab/apex02`).
- [x] **APEX-03 Rendered-client replay on the current compiler** `[unproven]`:
  the 14-check fixture passes on a dedicated server under `b0a80649…`. The
  rendered-client run used an earlier binary, and the targeted-spot client run
  used `4d8f394d…`.
  - Done 26 December 2026: `apex_native_regression.py --mode client` runs the fixture in the
    rendered game and traces in the server's and the client's script. 41 of 41 pass, and 21
    of 21 on a dedicated server (`F:/mrvn-light-ab/apex07/n4-client`, `n4-dedicated`). The
    first run found that brush entities had no collision on the client; fixed
    ([notes](RESPAWN_APEX_S3.md#collision-tree-and-brush-entities-26-december-2026)).
- [x] **APEX-04 Retail-map audit flags** `[research]`: 31 retail inventory rows
  report "Lump range is outside the payload". They are classed as an extraction
  scope issue, not proven.
  - Done 19 December 2026: proven. In all 31 rows (7 R5Reloaded and 24 r5c maps) the
    flagged lumps are exactly the lumps that have a length in the header but no
    `.bsp_lump` file in the server VPK: client-only lumps the server archive leaves out.
    No row flags a lump that is present. The audit read server VPKs only.

### Geometry and visibility

- [x] **APEX-05 Multi-cell visibility** `[missing]`: `EmitCells` writes exactly
  one cell and `EmitPortals` only sky portals. Retail World's Edge has 265 cells.
  - Progress 27 November 2026: worldspawn `"_viewportals" "1"` now builds the
    TF2 cell and portal graph for Apex (the cell, cell BSP and portal records
    are byte-identical to TF2's), with one visibility root per cell.
    - A three-room fixture compiles to 19 cells, 65 portals and a sky
      aperture.
    - It renders like the single-cell build in the S3 client
      (`.local/respawn/apex-cells-20261127/cells-contact.png`).
  - Done 26 December 2026: cells are the default, chosen as for TF1 and TF2, with one
    cell as the fallback.
    - A town of 214 cells, a prop gallery and Lockdown look the same as with one cell in
      the R5Reloaded client (86 views), the town also in Flowstate (12 views). Traces pass in
      both, and levels load after each other (`F:/mrvn-light-ab/apex05`: `cells05.py`, `fs.py`, `seq.py`).
    - Light probes no longer land inside walls.
    - How much is culled is APEX-06.
- [x] **APEX-06 Authored portal graphs and culling** `[missing]`: measure
  culling on a large multi-cell map.
  - Progress 27 November 2026: world meshes now split along the cells, so
    culling can work at all.
    - Before, merged meshes spanned every cell.
    - Retail S3 puts 92–99% of meshes in a single cell (World's Edge 1.12
      cells per mesh).
    - With `_viewportals` the writer clips faces down the cell BSP; the
      fixture is now 1.00 cells per mesh and renders correctly.
  - **Closed 26 December 2026** in R5Reloaded. The client's own count of submitted world indices can be read from its
    memory, so no capture is needed. On the test town (214 cells) the median view submits 34% of the world, against 26% on
    World's Edge and 28% on Kings Canyon. Against one cell, 12 of 60 views submit less than half
    ([numbers](RESPAWN_APEX_S3.md#culling-measured-26-december-2026)).
- [x] **APEX-07 BVH field parity** `[unproven]`: the tree encoding has the
  retail shape, but exact field parity isn't checked.
  - Done 26 December 2026: compared with five retail maps. Unused slots, surface types
    (`$surfaceprop`), one surface per leaf and the bit for `solid` 7 props now follow retail,
    and a prop with `solid` 0 no longer collides. Retail's quads, bundles and hulls are a
    different way to store the same surfaces and are not copied
    ([notes](RESPAWN_APEX_S3.md#collision-tree-and-brush-entities-26-december-2026)).

### Collision

- [x] **APEX-08 Brush-entity collision** `[missing]`: a general brush-submodel
  collision emitter. The trigger `*coll` path is a special case.
  - Done 27 November 2026:
    - `func_brush` is written to `_script.ent` without `*coll`, as in retail,
      and collides through its BSP model.
    - `apex_native_regression.py` gained side, top and hull traces and a
      bounds check: 18/18 pass on a fresh S3 dedicated server.
- [x] **APEX-09 Movers** `[missing]`: `func_brush`, doors, platforms and
  rotating brushes.
  - Progress 27 November 2026:
    - Retail S3 has no brush doors: doors are `prop_door` models, and
      `func_brush` entities named `train_brush` are moved by script.
    - Moving a compiled `func_brush` with `SetOrigin` moves its collision with
      it (traces checked).
  - 1 December 2026: brush entities get lightmap charts of their own, as retail ones do.
    They had reused world mesh 0's and were flat white in R5Reloaded and Flowstate.
  - Closed 26 December 2026 in R5Reloaded: a `func_brush` parented to a script mover and one linked
    from a `script_mover_lightweight` in the map move and turn with their collision, and a
    `prop_door` opens, closes and collides, all the same in the server's and client's traces.
    [Notes](RESPAWN_APEX_S3.md#contents-and-movers-26-december-2026); `F:/mrvn-light-ab/apex07/probe-r1`.
- [x] **APEX-10 Collision breadth** `[unproven]`: broad authored geometry,
  projectile traces, moving props and every contents value.
  - 19 December 2026: nodraw brushes had no collision at all. The writer built the
    BVH from render meshes only, and `Shared::MakeMeshes` makes none for nodraw faces,
    so player clip, monster clip, caulk and water were missing from the BSP (a probe
    compiled to one contents mask, `0x1`). `CollectTrianglesFromMeshes` now adds the
    nodraw sides of brushes with solid, clip, water or slime contents (triggers and
    volumes keep their `*coll` path), and triangles of different contents get their own
    subtrees, because a leaf takes one surface property. Checked in R5Reloaded, below
    under APEX-11. Compiler regression (Apex part) passes; its TFO sky-only fixture
    fails with both the old and new build ("invalid cell access bounds", lump 119), so
    that is not from this change.
  - Closed 26 December 2026. Retail never uses the solid bit (0 of 14 maps); remap used it for
    everything, so glass blocked sight and chain link stopped bullets. It now writes retail's masks and
    surface flags. Sky brushes had no collision at all, and brushes with only a sight, bullet,
    sound or airdrop bit were left out; both are in. 912 of 912 traces (24 contents, 38 masks), Wingman
    bullets and grenades agree in R5Reloaded.
    [Notes](RESPAWN_APEX_S3.md#contents-and-movers-26-december-2026).
- [x] **APEX-11 Water** `[missing]`.
  - Done 19 December 2026. Retail Apex marks water in collision contents, as TF2 does:
    Kings Canyon has a pure `0x20` mask among its 36 and World's Edge has 11 masks with
    water; both also hold clip-only masks (`0x10000`, `0x20000`). A nodraw brush with
    `$contentflag nonsolid` and `$contentflag water` now compiles to that.
  - In game (R5Reloaded dedicated, `.local/respawn/apex-water/r5-traces.json`, probe
    `build_probe.py`): rays from z 500 down to z -500.
    - Over the water box (top z 100): masks `0x21` and `TRACE_MASK_SHOT` stop at
      100.031; `1`, `TRACE_MASK_PLAYERSOLID` and `TRACE_MASK_NPCWORLDSTATIC` reach the
      floor (0.031).
    - Over the player-clip box (top z 256): `0x10001` and `TRACE_MASK_PLAYERSOLID`
      stop at 256.031; `1`, the shot mask and `TRACE_MASK_NPCWORLDSTATIC` pass.
    - Over bare floor every mask stops at 0.031.
  - A drawn water surface is a material like any other (translucent; see AGENTS.md);
    Apex has no swimming.

### Lighting, shadows and reflections

- [x] **APEX-12 Point and spot baking** `[unproven]`: the baker follows VRAD,
  so a `light` without `_quadratic_attn` has constant falloff. Check this
  against retail.
  - 19 December 2026: out of date. No retail S3 `light` or `light_spot` (12,224) has
    `_quadratic_attn`; all have `_fifty_percent_distance` and `_zero_percent_distance`. The
    baker uses the record's own curve (`LocalLightFalloff`: 1 + linear d + quadratic d^2
    through 100%, 50% and 0%, measured on 359 mp_rr_aqueduct records; PBR lights a windowed
    inverse square), the polynomial TF1's world shader evaluates for realtime lights. Left: a
    baked and a realtime light with the same keys side by side in R5Reloaded.
  - Closed 24 December 2026 in R5Reloaded: point, PBR and spot lights, each baked in one room and
    realtime in another. At the median the baked room is about 10% brighter for point and PBR
    lights, and up to 1.35 times in the spot's dim edge. The baked colour had been squared,
    because plane A is sRGB and remap wrote linear bytes; now both rooms have the same hue.
    Evidence: `.local/respawn/apex-baked-rt/` (`sheet34.png`; `before/`).
- [x] **APEX-13 Static-light RTL and probe references** `[missing]`: not
  reproduced from retail.
  - 1 December 2026, probes: the parent record (0x04) is brush, 0, 0, first reference,
    references, first node, nodes (ours was shifted), and each reference names a cubemap.
    Static lights reach probes with the right average, their spot cone and one bounce.
    In a room lit by static lights, crates that were black in R5Reloaded and Flowstate are
    lit (`.local/respawn/flowstate-map/probe2.png`, `s3-new.png`). Probes still do not
    reference static lights.
  - Done 26 December 2026, from retail S0-S3 (Canyonlands S0-S2, Firing Range, World's
    Edge). **RTL:** pages list static lights, but no texel gives one a slot (0 of 3.65
    million), so there is nothing to reproduce. **Probes:** they link static and realtime
    lights alike, and their harmonics hold only light bounced off surfaces. Ours held sky,
    sun and static light as well, so characters got the first two twice. remap now bakes
    Apex probes with the Titanfall baker. In a test town the gradient over the average is
    -1.08 (retail -0.97, before +0.72).
  - In the R5Reloaded client, same legend, before and after: a static light colours a
    character through the link alone, and a character outside a red room is no longer red.
  - **Flowstate:** Season 30 retail has no static links and keeps static light in the
    harmonics; the converter now writes that. In the client, characters are lit by the static
    light with either form (`fs-sheet.png`, links left, harmonics right). The two runs drew
    different legends, so their brightness is not compared.
    Numbers in [RESPAWN_APEX_S3.md](RESPAWN_APEX_S3.md#what-a-probe-holds-26-december-2026).
    Evidence: `F:/mrvn-light-ab/apex13/` (`r-sheet.png`, `t-sheet.png`, old left, new right).
- [x] **APEX-14 Light style** `[wrong]`: copied into the record without a
  retail check. Feeds ALL-09.
  - Done 27 November 2026: all 31,262 retail S0–S3 world lights have style 0.
    The writer now writes 0 and warns, like the Titanfall writers.
- [x] **APEX-15 Cubemaps** `[wrong]`: `EmitCubemaps()` writes 25 identical
  samples at the world centre with `guid = 0`, and the PAKFILE is empty. Retail
  S0–S3 ship `materials/maps/<map>/cubemaps.hdr.vtf`: VTF 7.5, 256×256, one
  frame per cubemap, format 66, 9 mips, flags `0x420c`, plus a `CMA` resource.
  - Progress 27 November 2026: one cubemap per `env_cubemap` (or one above the
    mean spawn) is rendered from the light occluders and sun, using the TF2
    renderer. It is written to a new PAKFILE lump whose VTF header matches
    retail World's Edge field for field. The S3 client loads the map and
    renders as before (`apex-cube-contact.png`).
  - In-game check with the built-in `weapon_cubemap` (chrome `envballs`
    viewmodel, `give weapon_cubemap`), compared with the old build:
    - Without a PAKFILE, the chrome ball reflects an engine fallback outdoor
      scene.
    - With the compiled cubemap it reflects our rooms. The renderer now adds
      point and spot lights, and unlit walls are black when the map has no sky
      ambient. Before that change the ball showed a flat grey-blue tint.
    - Decoded faces: `apex-cube5-faces.png`. Chrome-ball comparison:
      `apex-envballs-chrome-zoom.png` (HV-01).
  - Done: the user judged the current reflections (HV-01 row C) good,
    27 November 2026. Remaining quality work is APEX-29.
- [x] **APEX-29 Cubemap content quality** `[wrong]`:
  - CMA is written by the retail rule since 1 December 2026 (TF2-15).
  - Fixed 23 December 2026: cubemaps now draw the bake's radiance (all bounces and sky light)
    and include PBR lights; `_cubemapsky` and `_cubemapscale` work as on TF2. In R5Reloaded
    the floor reflected in a chrome ball is 0.266 against 0.292 drawn; it was 0.599 against
    0.251. See [the notes](RESPAWN_LIGHTING.md#tf1-and-apex-checks-23-december-2026).
  - Retail S3 cubemaps were compared by value only (open ground on three maps), not as the
    same scene side by side. No rule for retail's sky brightness was found.
- [x] **APEX-16 Character lighting** `[unproven]`: check the third-person probe
  response near static and realtime lights.
  - Fixed 28 November 2026. A character in a sealed, unlit room was lit like
    one in a spot pool, because every probe had SH DC 0.12. Causes:
    - Probe placement and lighting traced only through HIPRT. Builds without
      it treated every ray as a miss, so probes saw the sun through walls.
      The probe ray batches now fall back to the CPU brush tracer.
    - Remap keeps faces that look into the void, and their seeds became probes:
      56 of 72 sat above roofs or behind outer walls. Probes whose axis rays
      leave the map without meeting a visible or sky brush are now dropped,
      unless a player spawn sees out (a leak), in which case all are kept with
      a warning.
    - The spot cone gated probe light links, so no probe linked a 25° spot.
      The cone now only ranks lights.
    - Probe spacing is now 96 (it was 128). Retail S3 nearest-neighbour
      medians are 89 (World's Edge) and 192 (Firing Range).
  - Checked by the `apex-probe-placement` regression.
  - Verified in the S3 client in third person
    (`.local/respawn/tf2-targeted-spot-native-20261126/apex-char-contact-new.png`;
    the old run is `apex-char-contact.png`):
    - in the unlit room the character is now dark;
    - characters in the realtime spot pools and the baked spot pool are lit.
  - Not compared with retail probe values. The probe sun and sky terms still
    ignore `_light` and `_ambient` brightness (they use colour only); see
    ALL-11.
- [x] **APEX-17 Alpha-tested shadows** `[missing]`.
  - Progress 27 November 2026: written in the retail S3 layout.
    - Opaque shadow meshes first, then one alpha mesh per material sort
      (drawType 0, sort index), with position and float32 UV in 0x7D, and
      indices continuing 0x7E.
    - Checked by the `apex-alpha-shadow` regression.
    - A sunlit test map loads in the S3 client.
  - Verified in game 28 November 2026 in a sky-roofed, sunlit yard
    (`.local/respawn/apex-cells-20261127/build_alpha.py`, `alpha-contact.png`).
    - A box with an opaque material (Firing Range concrete, staged with
      `--pak mp_rr_canyonlands_staging`) casts the same sun shadow from the
      alpha stream as from the opaque stream.
    - With a material missing from the loaded packs, the alpha stream cast no
      shadow: the engine alpha-tests the material's texture.
    - The first attempt had pointed the sun upward (`angles` pitch −70 without
      `pitch`) and had no sky, so no sun reached the floor.
- [x] **APEX-18 Shadow environments**: multi-environment
  stress, menu/gameplay isolation and a controlled shadow image comparison.
  - **Retail rule** (S3 Firing Range, 28 November 2026): `light_environment`
    `*0` owns everything outside any volume. A `light_environment_volume` brush
    entity claims its region for `*1`. Each environment has its own contiguous
    range of shadow meshes, CSM nodes and CSM references (meshes 0–5 and 6–29),
    and its own CSM tree. Child and reference indices are absolute across trees.
  - **Compiler, 28 November 2026:** world lights, shadow environments and CSM
    trees follow `lightEnvironmentIndex` order. Shadow casters are split per
    triangle by the volume holding their centroid. Lightmap texels, probes and
    cubemaps use the sun and ambient of the environment that holds them.
    Volumes come from the entity's brushes, or from decompiled
    `*trigger_brush` keys. The `apex-shadow-environments` regression fixture
    checks the ranges, the world-light order and the per-environment suns.
    Single-environment maps are byte-identical, except maps with no
    `light_environment`: their CSM tree now uses the default shadow direction.
  - **In game** (R5Reloaded, `.local/respawn/apex-envs-20261128`): the engine
    applies the environment that holds the camera to the whole view.
    - Standing at x=-300, the yard has `*0`'s white sun; at x=+300 it has
      `*1`'s warm sun.
    - The west pillar's shadow falls to +Y (`*0`), the east pillar's to -Y
      (`*1`).
    - The single-environment control map casts +Y in both halves.
  - **Not covered:** more than two environments in game. Apex S3 has no
    in-map menu stage, so "menu isolation" means volume isolation here.
- [x] **APEX-19 Lightmap quality** `[missing]`: see ALL-11.
  - Closed 27 December 2026. The maintainer compared the pictures: Stacks looks almost identical to retail, the Firing Range
    looked darker and less hazy. The haze and sky were missing from the test copy only. The dark floor was a compiler fault: remap wrote
    a constant for the vertex colour and the normal for the tangent of every bump-lit Apex vertex
    ([notes](RESPAWN_APEX_S3.md#vertex-colour-and-tangents-27-december-2026)). Fixed; with retail's fog, sky and
    colours the eight views look like retail (`F:/mrvn-light-ab/apex19/`: `p7`, `p8`, `shots/mp_mrvn_frsky`; sheets
    `.local/respawn/apex19-review/fr-sheet8a.jpg`, `fr-sheet8b.jpg`). Recompile Apex and Flowstate maps.
  - Light on props, 27 December 2026: the maintainer still saw a dark main area and too few shadows on the rock stairs. Five
    causes, fixed ([notes](RESPAWN_APEX_S3.md#lighting-origins-and-cubemaps-of-props-27-december-2026)): rocks of one stack had probes of
    their own instead of a shared one; a prop's reflected light came from one side; props named no cubemap; a map
    staged under a new name lost its cubemaps; the sky in the cubemaps was too dark (`_cubemapsky`). The sun now agrees with retail on
    93.0% of 3,798 props (87.7% before). Compared at a fixed exposure (`mat_autoexposure_force_value 1`), since the game's own
    differs between two runs by up to 1.6 times. Recompile Apex, Flowstate and TF2 maps.
    Evidence: `F:/mrvn-light-ab/apex19/` (`lo4.py`-`lo7.py`, `cor.py`, `iso.py`, `skyfit.py`, `after10.py`, `p10`-`p12`, `shots-fixed/`);
    `.local/respawn/apex19-review/fr-sheet13a.jpg`, `fr-sheet13b.jpg` (retail, before, after). The error of the five main views fell by a fifth to two fifths.
  - Dark metal, 28 December 2026: the maintainer saw no highlights on the grate ramp and dark ground grates, arch and platform. The
    test copy lacked six large lamps; with them the views are at 0.97-1.10 of retail's brightness (view b, with a lamp's glare, at 1.22). Three compiler faults
    came up and are fixed ([notes](RESPAWN_APEX_S3.md#realtime-light-slots-28-december-2026)): a realtime light without a free slot was dropped
    instead of baked, and lights changed slot inside a surface, which mixed their shadows; ground at the foot of rocks had black specks. Props now link the lights their whole box sees.
    Checked in R5Reloaded (`mp_mrvn_frfill`). Recompile Apex and Flowstate maps.
  - Still different: baked light in the deep shade of the lower range, 0.3-0.8 of retail's. Retail's light there comes from places
    where the shipped BSP has no lamp ([notes](RESPAWN_LIGHTING.md#sky-vector-and-prop-light-27-december-2026)), so the rebuilt map cannot have it.
  - Small differences, 28 December 2026: the half shadow on the rim of bent patches is gone (`apex-bake-rim`), and triangles and props the
    sun cannot reach are out of the shadow data, as in retail ([notes](RESPAWN_APEX_S3.md#lighting-origins-and-cubemaps-of-props-27-december-2026)).
    Eight views in R5Reloaded are unchanged (`F:/mrvn-light-ab/apex19/shots-fixed/mp_mrvn_frcast`); a Flowstate map draws its shadows
    (`F:/mrvn-light-ab/fs08/run-fs2/`).
  - Progress 29 November 2026
    (`.local/respawn/apex-bake-20261128/`, `build_bake.py`, `lmdump.py`):
    - **Static props block baked light.** `prop_static` triangles from the
      editor copy become thin prisms in the light occluders, the same way
      Titanfall 2 handles recovered meshes. They are not added to the probe
      sealers. `disableshadows 1` opts a prop out.
    - **Sky term.** Each texel rotates the golden-angle spiral by a hash, as
      the shared baker does. Then a tent filter (radius 1) smooths sky
      visibility and the bent direction within the chart, skipping buried
      texels. Worldspawn `_skysamples` (default 32, 1–256) and `_skyfilter`
      (default 1, 0–8) override these.
      - Before, every texel used the same 32 directions, so occluder edges
        turned into faceted bands. Compare `before/lm_p0_sky.png` and
        `after/lm_p0_sky.png`.
    - **Regression:** all 75 results pass.
    - **Baked shadow:** the decoded sun plane (`sun_compare.png`) has a barrel
      shadow only in the new build. The game screenshots
      (`apex-bake-contact.png`) don't prove it: realtime shadows draw a barrel
      shadow in both builds. (Corrected 30 November 2026.)
  - Progress 30 November 2026 (`.local/respawn/apex-bake-20261130/`,
    `apex-bounce-contact.png`: old and new compiler in R5Reloaded):
    - **Ceiling noise.** Rays follow a 4x4 texel pattern instead of a random
      rotation, filtered directions are weighted by visibility, and the filter
      does not cross thin walls. Default `_skysamples` is now 128. Against a
      4,096-ray reference the error in dark areas fell from 0.114 to 0.043
      (`noise.py`). The mottled ceiling is smooth in game.
    - **Patches.** World patches occlude baked light. Curved charts are baked at
      each texel's real position and normal (baked and realtime planes), laid
      out with the patch's arc-length unwrap.
    - **Bounce.** One diffuse bounce of sun, static and realtime light into
      plane A, with Titanfall's keys: `_bouncescale` (default 1, 0 is off),
      `_bouncesamples` (64), `_bouncefilter` (2). Materials without an editor
      image use an albedo of 0.2.
    - **Against retail:** in sun-shaded texels with little sky, the fixture's
      medians are 0.065 and 0.046 (sun about 1.5); World's Edge has 0.105 and
      0.074 (sun 1.95). Same order; no identical scene was compared.
    - **Regression:** 76 results pass; `apex-bake` covers the patch shadow,
      patch self-shadowing and bounce.
  - 27 December 2026: a like-for-like comparison with the retail Firing Range, rebuilt from its own
    meshes, props and lights ([notes](RESPAWN_LIGHTING.md#sky-vector-and-prop-light-27-december-2026)).
    Props now reflect light, transparent prop materials let it through, and the sky vector follows
    retail's rule. Baked light on sunlit walls is 0.8-0.98 of retail's (the old baker gave a fifth
    over the whole range); the sun agrees on 97.6% of visible texels.
  - Same day: every static prop has a light probe of its own, as in retail. Rocks and canyon walls that
    drew black in R5Reloaded now look like retail's (`F:/mrvn-light-ab/apex19/fr-sheet6.png`).
  - The half shadow on the outermost texel row of sharply bent patches was fixed on 28 December 2026.

### Materials, models and packaging

- [x] **APEX-20 Custom assets** `[missing]`: custom textures, models and RPak
  assets with cold-load closure, plus texture streaming and STARPaks.
  - Done 26 December 2026: `apex_materials.py` ([notes](RESPAWN_APEX_MATERIALS.md)) writes the pak and its starpak from DDS
    files and compiled models; `build_map.py` runs it. Opaque, masked, translucent, unlit and emissive materials.
  - remap writes the texture streaming file (STBSP v8.1, [notes](RESPAWN_TEXTURE_STREAMING.md)), also for retail materials
    and props, which are blurred without it.
  - Checked in R5Reloaded: a room with seven own materials and an own model draws completely, with full-size mips
    streamed from the starpak; `r5_dependencies.py --strict` finds nothing missing; it loads again after a retail map.
    A room with retail walls and props is sharper with the streaming file than without.
    Evidence: `F:/mrvn-light-ab/apex20/` (`own/a.png`, `own/b.png`, `lit.png`, `lit2.png`).
  - Two-layer materials, 28 December 2026: `albedo2` and `mask` in the manifest, `$vertexalpha` in the shader file
    ([notes](RESPAWN_APEX_MATERIALS.md#two-layers-28-december-2026)). Checked in R5Reloaded (`F:/mrvn-light-ab/apex20/blend/`, sheet
    `.local/respawn/apex19-review/blend2.jpg`).
  - Not covered: masked or glass materials on models.
- [x] **APEX-21 RPak version coverage and GUID collision checks** `[missing]`.
  - Done 26 December 2026: `r5_dependencies.py LEVEL` checks an installed level. World materials,
    static props and entity models must be in a loaded pak; every reference of a custom pak must
    resolve; pak and asset versions must be Season 3's; GUIDs shared by two loaded paks are listed.
  - Checked on two installed ports, two galleries (APEX-22) and four levels that R5Reloaded has:
    nothing missing on ours, and two materials missing on `mp_rr_arena_composite`
    (`F:/mrvn-light-ab/apex21/reports/`).
  - Limits: RSX cannot list `effects.rpak`, compressed paks are not followed inside, and which of two
    assets with the same GUID the engine uses was not tested.
- [x] **APEX-22 No missing-material checkerboard** `[unproven]`: an authored map
  with arbitrary props.
  - Done 26 December 2026 in the R5Reloaded client. A room with 48 props and 24 world materials picked
    at random from World's Edge, Kings Canyon and `common_mp` shows no checkerboard in 29 shots.
    The same room with one made-up material shows it on that panel only, the one
    `r5_dependencies.py` had named. (`F:/mrvn-light-ab/apex22/`: `gallery.py`, `shots/`.)
- [x] **APEX-23 Repeatable stage cycle** `[unproven]`: compile, stage, load and
  uninstall from a fresh deployment, every time.
  - Done 26 December 2026: `apex_native_regression.py` three times in a row, each with a new
    dedicated server. All 18 checks pass every time, the game's `vpk`, `paks`, `maps` and
    `platform/scripts` folders end with the same files, sizes and dates, and the three BSPs differ only in the compile
    time in the header (`F:/mrvn-light-ab/apex22/cycle/`).
  - Tested on the maintainer's install, not on a new download of the game.

### Entities, modes and gameplay

- [x] **APEX-24 Trigger classes** `[partial]`: only `trigger_multiple` is
  tested.
  - 3 December 2026, on Flowstate's Season 3 server with a connected client: one brush of
    each class retail S0-S3 maps use, with retail keyvalues. `trigger_multiple`, `_hurt`
    (health 100 to 40 within about 5 s at damage 10), `_slip` and `_out_of_bounds` (countdown,
    dead by 16 s) report touching inside and not outside. `trigger_soundscape` is not on the
    server, as with retail's Firing Range (0 on its server, 26 in its `_snd.ent`).
    `trigger_no_zipline` and `_no_grapple` exist but never report touching (no touch
    filters, as in retail). A player still rides a zipline inside `trigger_no_zipline`
    (APEX-27); Flowstate's scripts only cull it or list it for placement checks, so it
    probably blocks placing ziplines, which is untested. remap sorts all
    seven into the same `.ent` files as retail. Evidence: `.local/respawn/flowstate-map/
    triggers/checks.json` (`build_trigger_test.py`, `trigger_checks.py`).
  - Closed 26 December 2026 in R5Reloaded with the same results. `trigger_no_grapple` had no effect:
    its model had no bounds and no hull. It now refuses a grapple as retail's does
    (`F:/mrvn-light-ab/apex07/probe-p9`). What `trigger_no_zipline` blocks stays unproven: the
    placement test fails on the retail Firing Range too. Its record matches retail's.
- [x] **APEX-25 Modes and playlists** `[unproven]`: survival (ring/deathfield,
  loot, drop path) plus every playlist beyond the tested Flowstate-script setup,
  with full mode discovery recorded.
  - Closed 27 December 2026: a custom town loads under all 22 playlists of R5Reloaded. The 13 survival
    playlists run without script errors, checked for 14 s each and one full flight, with drop ship, ring, loot bins and ground loot, after two fixes in
    `stage_r5_map.py`. Prop hunt and duck hunt run; six playlists stop because their shared scripts name each
    supported map, and the map editor mode is broken itself ([table](RESPAWN_APEX_S3.md#survival-and-every-playlist-27-december-2026)). Riders cannot leave the ship early
    in this install, on World's Edge either. Evidence: `F:/mrvn-light-ab/apex25`.
- [x] **APEX-26 Multiplayer first-person session** `[done]`.
  - Closed 31 December 2026 with two R5Reloaded clients and a dedicated server on this PC, on Coliseum: 7 deaths and
    respawns in 150 s, leaving and rejoining ([notes](RESPAWN_MULTIPLAYER.md)). It showed that the pistol of our `tdm`
    script could not be reloaded; fixed in `stage_r5_map.py`, Coliseum 0.2.2. Not tried in Flowstate.
- [x] **APEX-27 Retail gameplay entities** `[done]`: ziplines, doors,
  minimap, loading screen and level RPak contents.
  - Ziplines, 3 December 2026, on Flowstate (Season 3 server, Season 30 client): five
    authored `zipline` entities, each linked by `link_to_guid_0` to a `zipline_end`
    with retail keyvalues, compiled by remap into `_script.ent`. All five cables draw.
    A player mounted from the server (`Zipline_TryUse`) rides each 1,800-unit line end
    to end in about 3 s, also when mounted halfway. Rest points are optional: no
    points (the engine hangs the rope itself), two points (a taut straight line, as
    Flowstate's `CreateZipline` makes), a 3.8% sag, and a real desertlands curve all
    ride. remap therefore passes `_zipline_rest_point_N` through and does not
    generate them. Details and the retail point-count rule:
    [RESPAWN_FLOWSTATE.md](RESPAWN_FLOWSTATE.md#december-3-ziplines).
  - 26 December 2026, R5Reloaded: a sloped and a vertical line carry a player to the end, also when
    mounted with the use key, and the use key opens and closes a `prop_door` (`probe-p6`).
  - 26 December 2026, R5Reloaded: our own minimap, full map and loading screen draw, the map with the
    player in the right place (`F:/mrvn-light-ab/minimap/r5-c`, `r5-d`). `build_minimap.py` draws them
    and `stage_r5_map.py --minimap --loadscreen` ships them. A level RPak has no required contents: a
    level loads without one. See [RESPAWN_MINIMAP.md](RESPAWN_MINIMAP.md).

### Navigation and AI

- [x] **APEX-28 Navmesh files** `[partial]`: R5 maps use separate `.nm` files
  per hull.
  - Progress 1 December 2026 ([RESPAWN_NAVMESH.md](RESPAWN_NAVMESH.md)): all five
    hulls bake from a compiled v47 BSP and `stage_r5_map.py` packages them.
    - **In R5Reloaded** (dedicated server, one fixture): hull clamps are right and a
      prowler walks around a wall through its gap and climbs a platform. Without
      the files it never moves.
    - **Static props:** a prowler goes over cargo containers; baked without their
      model it walks through them.
    - Reads retail BVHs too, and RSX supplies the models.
    - Large voxel port (Minecraft island): bakes, but the small hull either covers only
      the spawn area or makes a 505 MB file.
  - Closed 26 December 2026: in the rendered R5Reloaded client a prowler sent across a room climbs the
    128-unit block in its way and stops on its goal; the client shows it within 60 units of the
    server's position while it runs, and exactly there at the end (`F:/mrvn-light-ab/all02/nav.py`).
    Voxel terrain with 48-unit steps stays a known limit: the tables grow with the square of the areas.

### Seasons 0–2 (dropped 28 November 2026)

Seasons 0–2 are no longer targets. Apex 1.0 means Season 3 only, because the
earlier seasons are deprecated and none of the local installs could be
launched into a map. The record is kept here:

- **Format:** the retail S0–S3 maps share one layout:
  - rBSP 47, revision 30 and version 0 for every lump;
  - five entity partitions;
  - lightmap header flags `01 00 00 00`;
  - the same PAKFILE cubemap VTF;
  - 6.0-byte-per-texel RTL sidecars.

  So S3 output should be structurally valid for S0–S2 too
  (`.local/respawn/apex-seasons-20261128/season_diff.py`).
- **Runtime:** S1 loaded a compiled map server-side and ran its level script,
  but neither stock nor custom maps got past its loading screen. S0 and S2
  crashed at startup with every exe/hook pairing on disk: the `Game Archives`
  builds and the `Game Launcher` R5R packages v0.1–v1.6. Details are in the
  Gravemind Apex compiler document and in git history (commits `5619a51`
  to `1f0df86`).

---

## 5. Apex Legends via R5Flowstate (release 1.1)

R5Flowstate runs a Season 30-era client (`r5apex_dx12.exe`, `client_s30.dll`)
against a Season 3 dedicated server. It has a mod loader (`mods/`, `mods.vdf`)
and ships `r5f-modtool.exe`. ARES has a rendered-client harness for it
(`harnesses/adapters/flowstate_harness.py`, verified on Firing Range on
20 November 2026).

Observed on 27 November 2026, from the Firing Range extraction
(`.local/respawn/flowstate-probe-20261127/`):

- The map VPKs are server only (`englishserver_*`/`server_*`). The
  `mp_rr_canyonlands_staging_mu1` BSP is rBSP v47, revision 30, with 24 lumps
  holding data: entities, collision, the vis tree and world lights, but no
  lightmaps, RTL or probes.
- There is no client map VPK. Each map ships RPak v8 files: the map pak plus
  `_client_perm`, `_client_temp` and `_loadscreen`. Where the client gets its
  geometry and lighting is not confirmed; the RPaks are the likely place.
- Navmeshes ship as `maps/navmesh/<map>_<hull>.nm`.

Goals:

- [x] **FS-01 Client map format** `[research]`: find where the S30 client loads
  render geometry, lightmaps, RTL, probes and cubemaps for a map. Check whether
  that is a BSP inside an RPak, which version, and which lumps.
  - Progress 1 December 2026 ([RESPAWN_FLOWSTATE.md](RESPAWN_FLOWSTATE.md)): it is an
    rBSP **52** in `wrap` files of `_client_perm` and `_client_temp`. Meshes, collision,
    cells and lights use v47's records; light probes are 44 bytes and lightmap flags
    differ. Cubemaps are `cube` assets. Not decoded: the `rmap` asset, lumps
    0x19-0x1b, 0x61's use, 0x39; the `DevBox` custom map has none of them.
  - Closed 27 December 2026 ([notes](RESPAWN_FLOWSTATE.md#irradiance-volume-and-terrain-27-december-2026)):
    0x19-0x1b are an irradiance volume for models, 0x61 a BC7 copy of the lightmaps, `rmap` terrain (used by 3 of
    11 maps), and 0x39 is only a length, the file is not shipped. Custom maps draw without all of them. Not known:
    what makes a model use the volume; remap does not write one. Evidence: `F:/mrvn-light-ab/fs01`.
- [x] **FS-02 Server BSP**: check that the S3 writer's v47 output
  is accepted as the server half, and decide which lumps belong in the server
  VPK.
  - 1 December 2026: Flowstate's server loads remap's whole v47 BSP from a mod VPK;
    7 of 7 traces hit the authored planes and the player spawns on the floor.
  - 1 December 2026: the packager now trims drawing payloads from the server BSP
    and relocates the static-prop directory's absolute offset. The initial
    trimming code read unrelated data as prop model handles and crashed on prop
    traces. Six launches of the corrected 32,268-byte server fixture passed all
    five world/prop rays per launch. Runtime, package and failed-run hashes are in
    `.local/respawn/flowstate-map/prop-relocation-fix-20261201/evidence.json`.
    See [the relocation evidence](RESPAWN_FLOWSTATE.md#server-bsp-relocation-fix-1-december-2026).
- [x] **FS-03 Client writer** `[partial]`: emit the client-side map data in the
  S30 format once FS-01 is decoded, with the season-30 lighting layouts (BC7
  lightmap copy `0x61` and lightmap header flag `0x08` were seen in later-season
  maps).
  - 1 December 2026: `build_flowstate_map.py` converts a v47 BSP; the Season 30 client
    renders it with lightmaps, sun shadows and normal maps
    (`.local/respawn/flowstate-map/run-retail/view1.png`), props, local lights, brush
    entities and cubemaps.
  - 1 December 2026: the Survival Games port loads with the corrected trimmed
    server BSP. The player spawns, and six client views render with no harness
    errors (`.local/respawn/flowstate-map/sg-fixed-native-20261201/`).
  - Closed 27 December 2026: a town with a water canal looks the same from 63 places with
    automatic cells and with one cell, and players pass through its water
    ([results](RESPAWN_FLOWSTATE.md#visibility-cells-and-water-27-december-2026)).
- [x] **FS-04 RPak v8 writer** (client BSP, materials, models and loading screen are written):
  package map materials, models and client map data into the per-map RPaks (`map`,
  `client_perm`, `client_temp`, `loadscreen`).
  - 1 December 2026: `flowstate_materials.py` writes opaque world materials with no retail
    data: own textures and vertex shader, with the sticker pixel shader of `common.rpak`. Seen in
    the Season 30 client (`.local/respawn/flowstate-map/run-mat/view0.png` to `view2.png`).
  - 1 December 2026: masked, translucent, unlit and two-sided materials (`kinds.png`) and
    the loading screen (`grabs/`) work in the client. Glass no longer casts a solid
    shadow: remap put translucent meshes in the Apex shadow meshes.
  - 1 December 2026: our own static props draw in the client (`models.png`):
    `flowstate_props.py` converts `r5studiomdl` output. Textures stream from a starpak
    (`stream.png`).
  - 27 December 2026: emissive maps on walls and models, cut-out models and glass models work in the
    client (`F:/mrvn-light-ab/fs04/sheet.png`, `glass.png`), and `build_map.py --target flowstate` packs
    `own_models` for client and server. remap had never drawn glass on Apex props: it counted all
    props as opaque. Fixed for Season 3 too (`fs04/s3sheet.png`, R5Reloaded).
  - Closed 27 December 2026: animated models of our own play in the Season 30 client and in R5Reloaded
    (`F:/mrvn-light-ab/fs04b/anim.png`, `s3anim.png`), packed by `build_map.py`. IK, root motion, autolayers and jiggle
    bones are refused. A one-axis pose blend with two named clips interpolated
    and returned to its starting position in game on 30 December 2026
    (`F:/mrvn-light-ab/flowgaps/pose2/console.txt`). The converter warns when
    every pose points to one clip. Define distinct `$animation` names before compiling
    ([notes](RESPAWN_FLOWSTATE.md#animated-models-27-december-2026)).
  - 30 December 2026. [Two-layer materials and the optional minimap](RESPAWN_FLOWSTATE.md)
    work in game. See `F:/mrvn-light-ab/flowgaps/blend1/run/` and
    `blendmaskmini2/run/` under the same evidence root. Both irradiance volume
    qualities are generated. Even with quality 2 and force 1, the green control
    in `F:/mrvn-light-ab/flowgaps/volforcelategreen/run/` had no visible effect
    on moving models. How the client enables volume lighting per model remains open.
- [ ] **FS-05 Mod packaging** `[partial]` (installation by hand and removal pass;
  only signed catalog publishing is open, the user's decision): a Flowstate mod (`mods.vdf`, playlist
  and level registration) that installs and uninstalls cleanly. Evaluate
  `r5f-modtool.exe`.
  - 1 December 2026: fixed the generated map token's namespace refusal with an
    exact `LocalizationOverrides` entry. A newly packaged prop fixture loads one
    token with zero refusals and passes the rendered movement checks.
  - 2 December 2026: `r5f-modtool` 1.1.0/protocol 3 accepted an original
    stored ZIP with id binding and no risk hits. A deflated ZIP hit its ratio
    cap. Installed file hashes matched the review; only the map and ARES harness
    were enabled in a fresh isolated runtime. Three views rendered, then the
    package and activation were removed. Local review/install/removal passes;
    signed catalog staging/publishing was not exercised. Evidence:
    `.local/respawn/four-gates-20261201/modtool-review-stored.json` and
    `flowstate-clean-native2/report.json`.
  - 31 December 2026: Coliseum installed by hand from its ZIP in the user's Flowstate, played and removed
    ([notes](RESPAWN_FLOWSTATE.md#installing-by-hand-31-december-2026)). It showed two faults of ours, both fixed: unlit
    surfaces with `UnlitGeneric` vertices were not drawn, and a dome cast a live shadow.
- [x] **FS-06 Navmesh** `[partial]`: the `.nm` files per hull; shares work with
  APEX-28.
  - 1 December 2026: baked from the staging server BSP, ours and the shipped small
    navmesh cover 92% of each other's main area. On a fixture in R5Flowstate, queries are
    right and a prowler walks to the gap in a wall.
  - Closed 26 December 2026 with APEX-28: same baker and files, and `build_map.py --target flowstate` ships them.
- [ ] **FS-07 Rendered-client gate** `[partial]` (the 14-check fixture and 4 prop checks
  pass on the server, 1 December 2026; the targeted-spot fixture and a session are open): the 14-check fixture,
  lighting and targeted-spot fixtures, and a gameplay session through the ARES
  Flowstate harness.
  - 1 December 2026: two rendered sessions walk into the crate and pipe with
    client/server stopping positions within 0.03125 units. A clear-floor control
    moves about 206 units. The large Survival Games map also loads and renders
    six views. Runtime, package and capture hashes are in
    `.local/respawn/flowstate-map/next-items-evidence-20261201.json`.
  - 2 December 2026: the clean targeted-spot package rendered three views.
    A 308.696-second movement loop completed; jumping reached z=45.5627 and
    landed at z=0.03125. Corrected clear-floor trials hit a yaw-45 crate and a
    half-scale crate with matching client/server stopping positions. Crouching
    was observed; an explicit sliding-state check and prop LODs remain open.
    Same-map `changelevel` reload passed with a fresh player script name and
    reset map time. Changing to another map stalled at bridge sign-on, including
    a same-owner control with both loading-screen paks loaded. Do not call the
    lifecycle gate complete. See [Flowstate evidence](RESPAWN_FLOWSTATE.md#december-2-runtime-and-package-gates).
  - 3 December 2026: sliding confirmed on client and server (`IsSliding()`, 299 to 434
    units/s; crouch-walk and sprint-stop controls never slide). Stock maps with no MRVN
    content crash the same runtime's server on same-map and different-map `changelevel`
    ("a level transition skipped the SDK reset"), so the level-change failure is the
    runtime's. Blocked on a runtime with working transitions.
  - 3 December 2026: prop LODs switch in the client. Large props were drawn black: a probe
    inside the prop baked black and lit it. Fixed in remap (probes inside closed props are
    dropped; props take the probe nearest their centre), with a regression check.
- [x] **FS-08 Lighting, collision and gameplay parity** `[done]`: repeat the
  Apex section 4 items that apply to the S30 client.
  - Brightness, 27 December 2026: checked. The Season 30 client multiplies the picture by an exposure
    between 0.5 and 3, and dark rooms reach the 3. Maps can set it with `env_exposure` and
    `exposure_volume`, which remap now writes as retail does
    ([notes](RESPAWN_FLOWSTATE.md#exposure-27-december-2026)).
  - Closed 27 December 2026: moved and linked brushes, invisible triggers, a fence's cut-out shadow and
    character light in sun, shade, a lamp-lit and an unlit room are right in the client
    ([notes](RESPAWN_FLOWSTATE.md#movers-triggers-cut-out-shadows-and-character-light-27-december-2026),
    `F:/mrvn-light-ab/fs08`). No player walked into the triggers with this client; their effects run on the
    Season 3 server.

---

## Human validation

These items need a person: a judgement call, a visual check or access only you
have. Screenshots are under
`.local/respawn/tf2-targeted-spot-native-20261126/` unless an item says
otherwise.

**Blocked on you (open):**

| Item | What's needed | Blocks |
| --- | --- | --- |
| Genesis S31 | Season 31 development client and server with custom level loading | Native rendering, gameplay and reload checks for the experimental 54.1 client |
| TF1-24 | Several people to play a session on a custom TF1/TFO map together; four clients on one PC already work | How it plays with people and latency |
| FS-05 | Decide whether to try signed catalog publishing (installing by hand is done) | FS-05 |
| SURF-RIDE | Ride Surf Beginner, Me and Utopia from start to finish in Northstar, with the Surf mode | Whether every ramp can be ridden; teleports and pushes are checked |
| FS-07 | Not you: a Flowstate runtime whose server survives a level change (stock maps crash it too) | FS-07 |

Agents: add new rows here when work waits on the user, and remove them when
answered.

- [x] **R1Delta launch** (blocked 3–6 December 2026): R1Delta exited before its control
  server on every launch. On 6 December 2026, R1Delta from
  `%LOCALAPPDATA%/R1Delta/current` started again and loaded retail `mp_box` through the
  ARES harness (`--r1delta .../R1Delta/current`). Its VPKs are in R1Delta's own format; the
  patched tf2vpk reads them (`tools/respawn/tf2vpk/`).
  - **Views fixed (6 December 2026):** the harness had sent `screenshot <name>`, which
    crashes R1Delta 5.0.10. It now sends the bare numbered `screenshot` in an isolated
    `-r1delta_userdir`, with `PrintWindow` and then a checked screen grab as fallbacks.
    Six runs in a row (retail `mp_box` with 4 views, a freshly compiled room with 2 views
    loaded as an addon) finished with 18 engine captures, no crash, and `addonlist.txt`
    unchanged. A run with engine screenshots off captured both views with `PrintWindow`
    while other windows covered the game.

- [x] **HV-01 Apex cubemap reflections**: `apex-envballs-chrome-zoom.png`
  shows the `weapon_cubemap` chrome ball in each test room.
  - Row A: old build (engine fallback).
  - Row B: first compiled version (grey tint).
  - Row C: current version (dark room, bright patches from the spot pools).
  - Please judge row C, ideally in game: `give weapon_cubemap` on an
    MRVN-compiled map.
  - Confirmed by the user, 27 November 2026: row C looks good.
- [x] **HV-02 TF1 light-style probe**: `tf1-style2-contact.png`. Confirm the
  pools look steady across the four style-2 frames (columns 2–5) and match the
  baseline (column 1).
  - Confirmed by the user, 27 November 2026: the lights look steady.
- [x] **HV-04 Draw-call capture for Apex culling** (no longer needed, 26 December 2026: APEX-06 reads the client's own count): R5Reloaded S3 has no
  convar that locks world visibility. To prove multi-cell culling (APEX-06),
  capture a frame of `.local/respawn/apex-cells-20261127/cells` (staged as
  `mp_mrvn_cells`) in RenderDoc or PIX from room A facing the end wall, and
  compare the draw count with the `one` build. Or name a convar you know
  locks visibility.
- [x] **HV-05 Apex light environments**:
  `.local/respawn/apex-envs-20261128/apex-envs-contact.png`. The map is one
  yard, with environment `*0` (white sun) in the west half and `*1` (warm sun,
  opposite direction) in the east half.
  - Top row: the west pillar casts to the right and the east pillar to the
    left.
  - Middle left: the single-environment control, where the east pillar casts
    to the right.
  - Middle right and bottom row: the whole view follows the environment the
    camera stands in.
  - Please confirm the shadows and colours look right.
  - Open question for your judgement: the far floor in the top-left view looks
    warm even though the camera is in `*0`. It could be fog or the distant
    cubemap.
  - Answered by the user, 29 November 2026. The warm far floor was the
    previous frame showing through the sky: the test map had sky brushes but
    no `sky_camera`, so the engine drew nothing there. The fix is to give test
    maps a clear sky.
    - `apex_native_regression.sky_backdrop()` now adds a lit, closed room with
      a fog-free `sky_camera`, which is how retail S3 renders its sky.
    - Rebuilt with it (`envs-sky`, `shot-sky/contact.png`), the sky shows the
      backdrop room in every view, with no stale frame.
- [x] **HV-03 Editor entity definitions**: open MRVN-Radiant with each gamepack
  (TitanfallOnline, Titanfall2, ApexLegends) and check that the entity list
  loads with the new `retail_entities.ent` classes and no XML errors.
  - Checked 26 December 2026 by reading the class list of a running editor:
    Titanfall2 94 of 94, TitanfallOnline 68 of 68, ApexLegends 78 of 78, no
    XML error in the log. Control: the earlier TitanfallOnline `entities.ent`
    without `</classes>` does log one (`F:/mrvn-light-ab/bm/hv03*`).
