# Northstar E1M1 test: build notes

Quake's E1M1, compiled to a Titanfall 2 BSP by MRVN-Radiant's experimental
Respawn writer. This is a compiler test, **not a complete Quake port**: Quake's
doors, lifts, liquids, items and monsters are not included, and there is no
navigation mesh.

The tester-facing README shipped in the mod is `tools/respawn/mod_readme.md`.

## Build history

Version 0.2.1 fixes two compiler errors in surface ranges: `first_vertex` must be
relative to the material-sort base, and `num_vertices` is the last local index,
read inclusively by the engine. Triangle rendering used a separate, correct index
path, so the previous build could render while impact/decal queries read outside
the vertex buffer. The October 7 grapple dump faults at `engine.dll + 0xae74e`;
its surface record matches mesh 42, whose sort starts at vertex 4,984. The previous
offset added that base twice.
This fixes the demonstrated invalid range; the earlier explosion/particle crashes
have not yet been matched to a dump. Retest grapples, bullet impacts, grenade
explosions and surface particles after restarting Northstar.

Copy the entire `MRVN.QuakeE1M1Test` folder into `Titanfall2/R2Northstar/mods`, then
restart Northstar. Enable `MRVN.QuakeE1M1Test` in the Mods menu if necessary.
This adds `mp_quake_e1m1`; it does not replace the retail Coliseum BSP. Use a local
test session. Other clients would need the same mod to join this map.

Version 0.1.1 includes identical loose BSP/entity files under `mod/maps` alongside
the VPK. Northstar's map-command discovery enumerates loose mod BSPs, but does not
enumerate maps inside mod VPKs. Version 0.1.0 lacked the loose files and was rejected
as `not found or invalid` before any engine BSP loading. Restart Northstar after
updating, then `maps quake` should list `(MOD) mp_quake_e1m1`.

Open the developer console (launch Northstar with `-console` if needed), then run:

```text
exec mrvn_quake_e1m1
```

The configuration enables cheats for the test session, selects Pilot vs Pilot
(`tdm`) and issues `map mp_quake_e1m1`. Custom-map startup through this command
is experimental and needs an engine test. If the loading screen completes, use
`noclip` to inspect geometry; Quake doorways are much smaller than Titanfall's
pilot hull. `mat_fullbright 1` may help inspect the placeholder lighting if the
engine exposes that debug setting. Unsupported commands can simply be omitted.

Version 0.2.0 retains world/static wall geometry, discards solid trigger volumes,
removes doors to leave openings accessible, and omits liquid volumes, buttons and
moving platforms. No Quake game logic is implemented; elevators remain absent.
Twenty-four pilot spawn entities use the six source spawn locations for both
teams and both initial/respawn classes. Geometry now uses installed Coliseum
concrete and Boomtown wall materials instead of the plain developer material;
these are replacement materials, not original Quake textures.
An RPAK alias requests the installed Coliseum assets; no Respawn assets are
redistributed. The custom level script disables the dropship intro (the first
test produced an empty-dropship-array error) and evac epilogue. Two client menu
scene/camera anchors sit away from gameplay (since 0.3.0, at Coliseum's `(-11776,11856,12736)`);
Northstar creates its existing menu environment/model around those anchors.

The builder removes the compiler's unrelated hard-coded world-light and CSM
shadow-tree references for this test. This does **not** implement lighting:
lightmap headers/data remain placeholders, and correct dynamic lighting, probes,
CSM generation and static baking remain unfinished. Textured surfaces may still
look dark or incorrect. Do not treat this revision as a lighting compatibility
result. Real lightmaps require the compiler's lighting pipeline to be implemented.

If loading fails, preserve the newest `R2Northstar/logs` log and any crash report.
Check for `MRVN.QuakeE1M1Test`, `mp_quake_e1m1`, VPK mount errors, RPAK errors,
script compile errors and the message `MRVN E1M1 experimental geometry test loaded`.
Note whether the failure happens before map loading, while loading, or after
spawning. This distinguishes packaging issues from remaining BSP format defects.

To remove the test, disable the mod and restart Northstar, or move its folder out
of `R2Northstar/mods` while the game is closed.

## Sources and licenses

- Quake E1M1 / The Slipgate Complex: id Software, map by John Romero; source
  released by John Romero in October 2006. Retrieved from
  [fzwoch/quake_map_source](https://github.com/fzwoch/quake_map_source/tree/27abebaa3886bb0e3156cce3a604673d22b243f8),
  commit `27abebaa3886bb0e3156cce3a604673d22b243f8`. GPL-2.0; `COPYING`, original
  source and adapted MAP source are included. No Quake WAD images are included.
- Compiler: MRVN-Radiant / remap, including its NetRadiant lineage and Respawn
  format research attribution in `docs/respawn/RESPAWN_SOURCES.md` in the project.
- VPK layout and independent verification:
  [pg9182/tf2vpk](https://github.com/pg9182/tf2vpk/tree/b73c54d8e4245075ea207c7e51a2a86fdb94e4ff),
  commit `b73c54d8e4245075ea207c7e51a2a86fdb94e4ff` (MIT). The package writer is
  original MRVN-Radiant GPL-2.0-or-later code; tf2vpk is not bundled.
- Mod structure, VPK mounting and RPAK alias behavior:
  [Northstar documentation](https://docs.northstar.tf/Modding/guides/gettingstarted/),
  [RPAK documentation](https://docs.northstar.tf/Modding/guides/tools/rpakmodding/),
  [NorthstarLauncher mod manager](https://github.com/R2Northstar/NorthstarLauncher/blob/42c635aef4929a8c8eaf4ee790efb6fa34ac56cc/primedev/mods/modmanager.cpp)
  and [map discovery](https://github.com/R2Northstar/NorthstarLauncher/blob/42c635aef4929a8c8eaf4ee790efb6fa34ac56cc/primedev/util/printmaps.cpp),
  source commit `42c635aef4929a8c8eaf4ee790efb6fa34ac56cc` (MIT), inspected locally
  to diagnose the 0.1.0 map-command rejection. No source or binary is bundled.
  No Northstar code is copied into the test script. Checked against the local
  Northstar 1.31.13 installation; no script VM or engine validation was performed.

## Rebuilding in MRVN-Radiant

Run from the repository root, choosing a new output directory each time:

```powershell
python tools/respawn/build_northstar_test_mod.py --map .local/respawn/map-trials/e1m1-tf2/e1m1.map --copying .local/respawn/map-trials/e1m1-tf2/COPYING --remap install/Release/remap.exe --tf2vpk .local/respawn/tf2vpk.exe --output .local/respawn/northstar-e1m1
```

### Textures, lights and sun (0.3.0)

With `--materials`, each Quake texture keeps its own material instead of the
two Coliseum stand-ins. Build the materials first:

```powershell
python tools/respawn/build_quake_materials.py --map .local/respawn/map-trials/e1m1-tf2/e1m1.map --textures <LibreQuake>/texture-wads --template-pak <decompressed mp_coliseum.rpak> --repak <RePak build> --license <LibreQuake>/docs/COPYING --output .local/respawn/quake-materials
python tools/respawn/build_northstar_test_mod.py ... --materials .local/respawn/quake-materials --sun --output .local/respawn/northstar-e1m1-0.3.0
```

- **Texture source:** LibreQuake (BSD-3-Clause), since id's textures are not used.
  Each name is resolved as an exact match, LibreQuake's renamed form
  (`+` becomes `plus_`, `*` becomes `star_`, optional `_fbr`), or a recorded
  same-family substitute. For E1M1 that is 21 exact, 5 renamed and 38
  substitutes; `materials.json` lists every choice and its source file.
- **Materials:** each clones Coliseum's single-layer `world/dev/dev_gray_512`
  (shader set, uber buffer, depth passes, colpass), with a mipped sRGB albedo and
  flat normal/gloss/spec maps. The first attempt used
  `concrete_plates_plain_wet_bm`. That is a two-layer blend material whose dry
  layer (slot 23, behind mask slot 22) kept showing Coliseum concrete in-game.
- **Build:** RePak is built from r-ex/RePak `adc52f7`, the same commit the
  apex-to-titanfall-2 converter uses. The September 2022 `RePak.exe` release
  does not support this material JSON. The template pak is a copy of the game's
  `mp_coliseum.rpak`, decompressed with `rpak_ddecomp`.
- **Packaging:** the RPak is installed as `mp_quake_e1m1_patch.rpak` (see
  [map pak lifetime](#map-pak-lifetime)). A v8.0 STBSP lists every drawn material
  ([remap writes it](RESPAWN_TEXTURE_STREAMING.md)).
- **Tools and sky:** `CLIP` and `TRIGGER` become nodraw tool shaders. `SKY*` faces
  are drawn as ordinary world geometry with LibreQuake's sky texture and a
  constant self-lit lightmap. They keep the `sky` compile flag, so collision and
  the bake still treat them as sky, but not the sky surface flag, so the engine
  doesn't treat them as skybox meshes. Two earlier attempts both showed a
  hall-of-mirrors in-game:
  - nodraw sky faces;
  - retail-style `tools/toolsskybox` faces with Coliseum's `sky_camera` and vista,
    where the loadout stage also showed through the sky.

  The apex-to-titanfall-2 converter hit the same thing with sky portals and
  fixed it with a textured dome. `--sky` remains available for maps that have a
  real 3D skybox.
- **Enclosure:** every retail map surveyed (Coliseum, Glitch, Live Fire Stacks,
  Colony, Homestead) is enclosed by a large `TOOLS\TOOLSSKYBOX` box (60–232
  triangles) near the ±16384 coordinate limit, with a `sky_camera` and vista
  models for its 3D skybox. The builder now wraps the map in a closed shell of
  64-unit sky brushes, 512 units outside its bounds, drawn with the self-lit
  Quake sky; `--no-enclosure` turns it off. In the harness, traces from the gap
  stop at the shell (z 800, x 2032, y −944), and views from outside show sky
  instead of the hall of mirrors. That covers death cameras clipping outside,
  hitscan into the void and leaky maps.
- **Sky texture:** Quake sky textures are two layers side by side, with black
  transparent in the front layer. They are composited into one square texture,
  since tiling the raw image drew black stripes. Self-lit sky faces get 1/64
  lightmap density.
- **Titans:** with no navmesh or `info_spawnpoint_titan`, calling in a Titan hit a
  script error (`FindSpawnpoint_ForReplacementTitan`, empty array). The level
  script now calls `Riff_ForceTitanAvailability( eTitanAvailability.Never )`.
- **3D sky:** `--sky <mp_coliseum_env.ent>` adds Coliseum's `skybox_cam_level`
  `sky_camera`. It also places the `models/vistas/grave_se.mdl` vista at the
  camera origin as a non-solid, shadowless static prop, as retail does. The MDL is
  extracted from your Coliseum VPK (`--sky-vpk`) and shipped loose, because the
  RPak alias does not mount that VPK. remap now keeps static props whose model it
  cannot load if they have a `_cullradius` key, and honours their `solid` and
  `flags` keys.
- **Lights:** light entities are now kept (they were previously dropped), so
  remap bakes them. `--sun` adds a `light_environment`.
- **Menu stage:** this is always lit. `--menu-rig <mp_coliseum_env.ent>` moves
  retail Coliseum's menu environment, volume and spotlights onto this map's
  `menu_scene_ref`, which now sits at Coliseum's own (−11776, 11856, 12736), far
  above the play space. At (8192, 8192, 0), level with E1M1, the menu pilot and
  Titan shadows appeared on gameplay floors in-game. Both maps lay out their anchors the same
  way. The rig is read at build time from your own game files and nothing retail
  is committed. Without it, a small authored rig is used: environment 1, a volume,
  a key spotlight and a rim spotlight.
- **Baked maps:** placeholder-lighting removal is skipped for maps remap baked.

The output includes the mod, ZIP, adapted source, compiler log, BSP validation,
member SHA-256 hashes and independent VPK CRC/readback verification. Dependencies
and game assets stay outside the distributable mod. The included adapted MAP and
the compiler/package scripts in the MRVN-Radiant repository provide its source.

## Map pak lifetime

7 November 2026. Every converted map (Quake, Minecraft, Source, CS2, box) aliases
its level pak to `mp_coliseum.rpak` and uses Coliseum's shader sets and depth
materials. Its own pak used to be loaded with `"Postload": {"<pak>": "mp_coliseum.rpak"}`.
In Northstar 1.31 a Postload pak is loaded once and **never unloaded**, and is not
loaded again while it is resident. Coliseum is unloaded and reloaded on every map
change, so after the first switch the mod paks' materials pointed into freed memory,
and the next map crashed on its first frames:
`EXCEPTION_ACCESS_VIOLATION` at `materialsystem_dx11.dll + 0x1c658`, reading
`0x7ff90000212f`. Every installed MRVN pak also loaded with every Coliseum-aliased map.

**Fix:** the converters install the map's pak as `paks/<level>_patch.rpak` and write
no Postload. The engine requests `<level>_patch.rpak` right after the level pak, and
Northstar serves a matching file from the mod's `paks/` (as it does for
`<level>_loadscreen.rpak`). It is unloaded with the level: the log shows `UnloadPak`
for both Coliseum and the patch pak at each switch, and only the current map's pak is
loaded. `ns_map_cycle.py` (local harness) loads UMA, Glitch and UMA again in one
process: the old packaging crashed on Glitch, the new one completed with all three
maps rendering.

Postload is safe only for paks whose dependencies are never unloaded (as
`Northstar.Custom` does with `common.rpak`).

## Checking that nothing is missing

26 December 2026. `tf2_dependencies.py` lists what a map mod needs and does not have:

```powershell
python tools/respawn/tf2_dependencies.py MOD_FOLDER mp_name --game C:/Games/Titanfall2 --rsx rsx_nogui.exe --tf2vpk tf2vpk.exe --strict
```

`build_northstar_test_mod.py --rsx ... --strict` runs it on the mod it builds. It works for any Northstar map mod.

- **It follows** the materials the map's meshes draw, static props and entity models, each model's materials,
  and each shipped material's textures, shader set, depth and colour-pass materials and starpak. It also
  warns about drawn materials that the STBSP leaves out, and paks that never load.
- **It looks in** what is loaded with the map: `common`, `common_mp`, the level pak or its alias, the mod's paks
  and files, and the `mp_common` VPK. Another map's VPK is not mounted, so a retail model from one is
  reported, with the VPK it is in.
- **Names.** An asset's GUID is the hash of its path. A world material is `material/<name>_wld.rpak`, a static
  prop's `_fix`, a dynamic model's `_skn`. A rigid model with only `_fix` also draws as a `prop_dynamic`.
  A few materials (holo screens, `edge_detection_*`) are Source VMTs in a VPK instead.
- **Retail paks** are listed with RSX, which applies the patch paks. Open the highest number (`mp_x(11).rpak`).
- Tool triggers are in the BSP's meshes (flag `0x40000`) but are never drawn, so they need no material.
- **Not covered:** sounds, particles, models named only in scripts, and a skinned model that has only `_fix`.

## Dropship intros and Titan match starts

26 December 2026, checked in Northstar on a test map with nothing but remap's entities, a navmesh and a level script.

- **Dropship intro:** Northstar's default for team modes. Place two `info_spawnpoint_dropship_start` per team
  with `teamnum` 2 or 3; the point's angle turns the ship. Each ship carries four players,
  and the script uses at most two ships per team, so two points seat a full team of eight. The second ship fills
  once the first is full ([checked](RESPAWN_MULTIPLAYER.md)).
  - For points 16 units above the floor, the ships came in at about 1,750 units and stopped at about 1,100, some
    480 units behind the point. Keep that space clear, and keep the floor in front of it clear, as players drop
    straight down (from about 820 units, unhurt).
  - Retail puts the points anywhere from floor height to 2,000 units above nearby spawns, so the height is free.
  - With no such point on the map the intro ends in a script error: use `ClassicMP_DefaultNoIntro_Setup` instead.
- **Titan match starts** (`lts`, `ttdm`): the player starts as a Titan within 5 units of an
  `info_spawnpoint_titan_start` of their team. These modes bring their own intro, whatever the level script says.
- `gamemode_<mode>` set to `0` takes a point out of a mode, as for pilot spawns.
- **`path_track`** is only in retail Angel City, for fighters flying over (`fighters_path1`). None of
  Northstar's scripts follow it, so a map does not need it.

**Loading another map while the player is a Titan usually crashes the client** (`client.dll + 0x3cba7`): 3 of 4 runs
on the test map and 2 of 3 on retail Glitch; the two runs that did not crash lost the connection. So the map is not at
fault. End such a test there, or start a new launch.

Evidence: `F:/mrvn-light-ab/start29/` (`r1/rows.txt`, `l1.log`, `l1.png`).

## Checking the zip from a clean start

26 December 2026. `tf2_cold_load.py` tests the file you would publish:

```powershell
python tools/respawn/tf2_cold_load.py MOD.zip mp_name --rsx rsx_nogui.exe --tf2vpk tf2vpk.exe --checks checks.json --output NEW_FOLDER
```

1. It unpacks the zip (plain or Thunderstore layout) and runs the check above. Every missing asset is a failed
   check, and the game is not started unless you pass `--load-anyway`.
2. It starts Northstar in a new profile, `R2MrvnColdLoad`, with only Northstar's own mods and the zip's. An
   existing profile of that name is left alone and stops the run.
3. It loads the map, another map (`--other`, `mp_coliseum` by default) and the map again, in one launch, and
   runs `checks.json` on both loads of the map. A script error, a crash dump, or a view that differs by more than
   `--tolerance` between the two loads fails.
4. It writes `cold_load.json`, which names the zip by its sha256.

`--repeat N` alternates the two maps N times after the cold load. Each load's entry has the game's private
memory in `memory_mb` if Python has `psutil`.

**Loading retail maps back to back can freeze Northstar on this machine.** Six sessions with only retail maps all
stopped, on their 2nd to 17th load, with no error and no crash dump. Waiting 25 seconds on each map did not help, and
the cause is unknown. So a freeze in a `--repeat` run with a retail `--other` map does not by itself show a fault
in the mod (`F:/mrvn-light-ab/sustain/retail1` to `retail6`).

It needs the ARES harness (`--ares` if it is not in a sibling checkout) and a signed-in EA app. It does not install
the mod's other dependencies from Thunderstore.
