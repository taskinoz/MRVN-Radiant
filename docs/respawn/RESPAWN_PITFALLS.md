# Recurring errors

This list comes from a survey of the project's agent transcripts on 3 December 2026: 12 Claude
Code sessions with 745 failed tool calls, and 6 Codex sessions. Most failures were not
compiler bugs. They came from shell quoting, paths, asset layout and the Python environment,
and the same few came back in every session. Each entry gives the message to search for and
the fix. [AGENTS.md](../../AGENTS.md) has the short form, the tool paths and the tool chain
per game.

## Shell and quoting

**Out of date since 11 December 2026:** the Bash tool no longer changes backslashes, and commands of 12,000 characters
arrive whole ([survey of 1 January 2027](#survey-of-1-january-2027)). The table stays for the messages.

| Count | Message | Cause | Fix |
| --- | --- | --- | --- |
| 28 | hook denies the command (backslash) | The Bash tool on Git Bash turns `\\` into `\`, even inside `<<'EOF'` | Write the script to the scratchpad with the Write tool and run `python FILE` |
| 24 | `unexpected EOF while looking for matching` | Command over about 7,500 characters; each `'` counts as 5 | Same: write a file |
| 20 | `SyntaxError: unterminated string literal` | A collapsed `\\` left Python a lone `\` | Same |
| 9 | MSVC `error C2001: newline in constant` | A Python patch script turned `\n` inside C++ strings into real newlines | Edit C++ with the Edit tool, never a shell-quoted script |
| many | `AssertionError` from a patch script: old string not found | CRLF in the file, or collapsed backslashes in the pattern | Normalise `\r\n` before matching; prefer the Edit tool |

If a script arrives damaged, `printf '%s' '\\' | wc -c` prints `1` when the tool rewrites backslashes and `2` when it
does not. After a failure, change the method instead of adding escapes. Chain dependent steps with `&&`, so a failed edit never leads to a test of old code.

`sleep` is blocked in the Bash tool. Wait on a game or a long build with a background task or
a monitor.

## Paths

| Count | Message | Cause | Fix |
| --- | --- | --- | --- |
| 40 | `FileNotFoundError` naming `/c/...` | Windows Python was given a Git Bash path inside a script or heredoc | Use `C:/...` in code; Git Bash converts paths only in arguments |
| several | `[WinError 2] The system cannot find the file specified` | `subprocess` got `.local/respawn/tf2vpk.exe` after the working directory changed | Resolve tools from the repository root: `Path(__file__).resolve().parents[N]` |
| several | `No such file or directory: AGENTS.md` | The shell was still in a sub-folder | Use absolute paths, or `cd` to the root in the same command |
| several | `rg` glob matches nothing | A Windows path inside the glob | Use the Grep tool, or forward slashes and a path argument |

## Asset layout for remap

remap's file system mounts two places: `<fs_basepath>/assets/`, and `./assets/assets/`
relative to the working directory. Everything it reads (models for collision, lighting and
the game lump, shaders for compile flags, textures for bounce albedo) must sit under one of
them:

```
project/                     <- -fs_basepath project
  assets/
    models/props/foo/bar.mdl
    shaders/mymap.shader
    textures/mymap/floor.png
  maps/mymap.map
```

Mistakes seen:

- Models in `project/models/` instead of `project/assets/models/`. remap reports them as
  missing and leaves them out of the bake, so the build is quietly wrong.
- Neither `repo/assets/` nor `install/Release/assets/` exists. Pass `-fs_basepath` to a
  folder that has `assets/`.
- A retail map's own VPK is not mounted. Stacks' 68 prop models live in its VPK; Coliseum's
  are in `mp_common`. Extract them with `tf2vpk` into `assets/models/` first.
- VPK paths are lower case and maps mix cases (`IMC_base`). Match names without case when
  extracting, then write the path the map uses.
- A shader with no image bounces as albedo 0.5. A recovered scene has no images, so its bake
  is an approximation of retail.

The game side is a different layout per engine; see "Where files go" in AGENTS.md. In short:
Northstar loads `mod/maps/<map>.bsp` loose and paks from `paks/` with `rpak.json`; R1Delta
loads an addon folder listed in `r1/addonlist.txt`; Flowstate loads only files under its own
mod id.

## Python environment

| Message | Fix |
| --- | --- |
| `ModuleNotFoundError: No module named 'zstandard'`; `RPak is still compressed; decompress a copy first` | Decompress with RSX, then read the copy |
| numpy 2 import error from scipy | Do not use scipy; numpy alone covers what the tools need |
| `Unimplemented DXGI format` from PIL | Convert BC6H/BC7 with `texconv` first |
| capstone fails to import | A scratch script was called `dis.py`. Never name a script after a stdlib module |
| `ModuleNotFoundError: compiler_regression` (or `inspect_bsp`, `physics_triangles`) | `sys.path.insert(0, str(REPO / 'tools/respawn'))` |
| `NameError: __file__` | The script was run with `exec`; run it as a file |
| `JSONDecodeError: Unexpected UTF-8 BOM` | The file came from PowerShell: open it with `encoding='utf-8-sig'` |

## Builds

- Bare `cmake` fails with `could not create CMAKE_GENERATOR 'Visual Studio 17 2022'`. Use
  the cmake inside Visual Studio, with `MSYS_NO_PATHCONV=1` under Git Bash:
  `.../2022/Community/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe --build .local/respawn/remap-build --config Release --target remap`.
- A running game holds its paks open: `PermissionError` when a build rewrites them.
- **A brush entity misses faces, or shots pass through part of it:** the entity has an `origin`
  (or an origin brush) and the BSP is from a remap build before 26 December 2026. Recompile it.
- **A player falls through a moving `func_brush`** (TF2): its script mover needs
  `SetPusher( true )`.

## Harnesses and games

- **Northstar crashes at `client.dll + 0x3cba7` when a map loads:** the player was a Titan when
  the old map closed. Retail Glitch does it too; use a new launch per Titan test.
- **Thin bright lines along the corners of a shaded room in TF1:** its walls or roof are the edge of
  the map, so they have no outside faces to cast a shadow past the corner. Build the room inside the
  sky box, with space around it. Casting from every triangle does not help
  (TFO, `F:/mrvn-light-ab/sun02/variants.png`).
- **A roof is lit from below in TF1:** the sun points up. See `light_environment` in AGENTS.md.
- **R1Delta exits while loading a map that TFO loads:** look at the other addons in `r1/addonlist.txt`. An enabled
  one can replace your textures by name. An addon built before December 2026 with invalid VTF headers did
  that to the Quake port; with it off the map loaded (`F:/mrvn-light-ab/ports-main/r1-quake-noold/`).
- **An R5Reloaded `script` line with several statements stops after the first:** the ARES harness sends each part between
  `;` as a console command of its own. Send one statement at a time and find the entity again
  (`GetNPCArray()[0]`).
- **Geometry missing from some views** (a hole that shows bright terrain can look like a
  lighting fault: look at the frames before measuring them). Check the compile log for more
  than 2,048 draw batches, and run `validate_records.py`: "subtree references are not one run"
  means the engine draws the wrong objects when a visibility node is wholly in view. BSPs
  from remap builds before 22 December 2026 have both faults; recompile them.

- **A Northstar match dies with a script error on the server** that names no cause ("Comparison
  between entity and string"), only under the harness. Each HTTP answer probably leaves one
  slot on the script VM's stack: `ProcessMessageBuffer` in Northstar's `squirrel.cpp` pushes
  the callback, calls it and does not pop it (read in the source, not proven). At four polls a
  second five of six matches died, at one a second three of eight, with a held request none of
  eight (ARES `893a531`). A mod that polls over HTTP should ask rarely.

- **An R5Reloaded map "times out" while loading** when its level script does not compile, for
  example because it calls a function that does not exist (`GetEntByName`; use `GetEnt`).
  Read `engine-output.log` for the script error before suspecting the map.

- **An R5Reloaded client that is in a level ignores `launchplaylist`, `map` and `changelevel`**, without a
  message. Send `disconnect` first. The ARES harness does (since `e03bc31`); the older copy in
  `tools/respawn` does not, so there every second load in a client session times out.

- **`+use` in the R5Reloaded console does nothing.** Post the key to the game's own window
  (`PostMessageW` with `WM_KEYDOWN` and `WM_KEYUP`); that works without focus.

- **remap says a shader is missing though its `.shader` file is there.** A `shaderlist.txt` in
  the assets makes remap read only the files it names.

The game harnesses are in ARES (`../ARES/harnesses/adapters/`). MRVN-Radiant's older copies in
`tools/respawn/` were removed on 1 January 2027: they had drifted, and agents kept fixing the wrong
one. `r5_harnessctl.py` stays because `apex_native_regression.py` uses it. ARES commit `ab503c6`
(3 December 2026) also fixed the following:

| Was | Now |
| --- | --- |
| `Expected one bounded console command` (Flowstate, R5) for `a; b` | Split on `;` outside quotes and sent as separate commands |
| `report.json` missing after bad checks, a missing install or a staging error | Always written, with `loaded: false` and the error |
| Intro videos at every launch (`-novid` is ignored by R1Delta and Apex) | `startupvids.txt` emptied, original kept as `startupvids.txt.ares-original`; `--keep-startup-videos` opts out; `harness_common.py restore-videos <media>` restores it |
| Northstar waited out `--timeout` after "Lost connection to Origin" | Stops at once and says to sign in to the EA app |
| Flowstate "server never loaded the map", with nothing else | The report adds the last server console lines and the server's exit code |
| A checks file with a BOM failed to parse | Read as `utf-8-sig` |

Still to watch:

- Flowstate has no default `--game`. Pass `--game` and `--runtime`
  (`F:/Games/Apex Detours/Flowstate` and `.../.ares-flowstate` here).
- R1Delta sometimes exits before its control server starts ("exited with code 0"). From
  3 to 6 December 2026 it did so on every launch. Retry with `--attempts`, and check that
  R1Delta starts from its own launcher before changing the map.
- **R1Delta's app folder is now `%LOCALAPPDATA%/R1Delta/current`, not `app-*`.** Pass
  `--r1delta .../R1Delta/current` to the R1 harness.
- **`screenshot <name>` crashes R1Delta 5.0.10** (unhandled C++ exception 0xe06d7363;
  the control server then refuses connections). `jpeg <name>` and `cl_screenshotname`
  write nothing. Only the bare `screenshot` (or `jpeg`) works: it writes the next
  numbered `<map>NNNN.tga` to `<userdir>/Respawn/R1Delta/Screenshots`, where the user
  directory is Saved Games unless `-r1delta_userdir DIR` is given. The ARES R1 harness
  uses the bare command in an isolated user directory (`OUTPUT/r1delta_userdir`). It falls
  back to `PrintWindow` with `PW_RENDERFULLCONTENT`, then to a screen grab that it refuses
  while another window covers the game. `capture_methods` in `report.json` names the
  method used for each view.
- **R1Delta crash reports open in Notepad** (`current/crashes/r1delta_crash_*.log`). A
  desktop screen grab saved them as game frames before the harness checked that nothing
  covered the game. The harness now copies the report's `SUMMARY` line into `errors`.
- **A malformed VTF header makes R1Delta 5.0.10 exit silently** (heap corruption
  0xC0000374, no crash report) right after the map loads. TFO refuses the texture and
  draws checkerboard instead.
  `build_tf1_quake_textures.py` wrote the 7.2 depth at offset 60 instead of 63, which
  turned the low-res format into 0x0100000C with a 0x0 size, and left the bumpmap scale
  at 0. All 65 textures of the `MRVN.QuakeE1M1` addon have this header. The same BSP
  with only those bytes corrected loads and finishes in R1Delta, and a custom texture
  with the corrected header draws in both runtimes. All 11,003 retail TF1
  VTFs use low-res format -1 (size 0) or DXT1 (13, with a size), depth >= 1 from 7.2,
  and a nonzero bumpmap scale. `build_tf1_package.py` now checks shipped VTFs for this
  (`texture_issues` in the manifest; `--strict` fails).
  - The texture can come from another addon in `r1/addonlist.txt`: an old addon's bad VTF stopped
    every test map that named the same material (25 December 2026). A material that is missing
    altogether is harmless. Give test maps stock materials, or remove the old addon.
- **R1Delta 5.0.10 and TFO load retail materials from every map.** R1Delta logs
  `VPK ready: 30 archives, 71764 files` at startup; TFO reads `Data/*.pkg`. A custom
  map using `world/concrete/colony_concrete_panel_blue` (in `mp_colony`'s VPK, not
  `mp_common`) drew it in both runtimes without shipping it.
- **TF1 static props drew nothing before 7 December 2026** (only their baked
  shadows showed; collision worked). Cell object references must number props
  from `firstSkyMeshIndex` rounded up to 64, as in all 17 retail TF1 maps and in
  TF2; remap used `meshCount`. Recompile older TF1 maps; `validate_records.py`
  reports `object reference outside world mesh/static prop namespace`.
- **TF1 models use `.dx11.vtx`**, not Source's `.dx90.vtx` (283 in
  `englishclient_mp_common`). Retail MDLs mostly keep `$cdmaterials` empty and
  put the full material path in the texture name.
- **A custom model the harness didn't install draws as the error model** (a
  bright white blob in TFO), not as checkerboard. The ARES TF1 harnesses install
  `models/` from `--material-files` since 7 December 2026.
- **A TF1 AIN graph carries the entity CRC of one exact BSP.** Recompiling, or
  `build_tf1_package.py` adding PHYSICS_TRIANGLES, changes it. Regenerate with
  `build_tf1_ain.py`; the packager generates one when none is supplied and
  warns (`--strict` fails) on a stale one. Without a graph a TF1 grunt stands
  still. Props block links only if the generator finds their `.phy` (BSP
  pakfile, `--assets`, `--asset-source`); it warns for each model it can't find.
- **TFO builds an AI graph itself** with `+ai_ainRebuildOnMapStart 1` (TFORevive
  writes `Local/ain_generated/<map>.ain`). Use it as the reference when changing
  `build_tf1_ain.py`, and remove the folder afterwards.
- **TF1 triangle collision is one-sided and hulls meet it as capsules.** The front
  is clockwise ((C-A) x (B-A)); rays and hulls pass a triangle's back. A hull on a
  patch slope rests lower than a box would (4 units above a 0.75 slope for a
  human, not 12). Brushes and props stay boxes. `tf1_capsule.py` has the rules.
- **`level.evacNode not set` at the end of a TF1 match:** the map has no level script.
  `build_tf1_package.py` writes one ([notes](RESPAWN_TF1_LUMPS.md#modes-and-the-level-script)).
- **A Northstar camera view shows no props or NPCs:** the server only sends entities near the
  player, and the harness's camera does not move the player. Hold the player beside them.
- **Squirrel's `abs()` returns an integer.** TF1 scripts that use it on floats
  (`EdgeTraceDropPoint`) truncate; a port with float `abs` flips titanfall and
  drop pod bits on slopes. `fabs` is the float version.
- **The TF1 flight profile is game data.** `tf1_flight_profile.py` output holds
  animation positions from the user's install: keep it in `.local/`, never ship
  or commit it.
- **`dev/dev_measure*` are not TF1 materials** (they come from Source). TF1's dev
  textures are `world/dev/dev_*_512`; only `world/dev/dev_gray_512` is in `mp_common`.
  A TF1 test room using `dev/dev_measuregeneric01` draws magenta checkerboard.
- **`screenshot <name>` crashes TFO too** (the crash handler fires 20 ms after the
  command). The bare `screenshot` and `jpeg` work and write
  `Documents/TitanfallOnline/Screenshots/<map>NNNN.tga|.jpg`. The ARES TFO harness now
  uses them by default, takes only files that appear during its launch, and removes
  them.
- The ARES R1 harness used to rewrite `r1/addonlist.txt` with CRLF line endings; it now
  keeps the file's own line endings.
- The R1 harness rejects a BOM in `r1/addonlist.txt`.
- Northstar's process is `NorthstarLauncher.exe`. It needs a signed-in EA app; without one
  it drops with "Lost connection to Origin" after the map loads.
- A loose BSP under a retail map name crashed the NVIDIA driver. To compare with retail,
  rename both builds.
- **A renamed TF2 map loses its cubemaps.** The client looks for
  `materials/maps/<level>/cubemaps.hdr.vtf` inside the BSP pakfile (lump 0x28). Under a new
  level name the old entry is never found, and every surface silently reflects the engine's
  fallback cubemap. There's no error, and the map still looks plausible.
  - Every renamed parity capture before 6 December 2026 had this, retail baselines
    included. Edits to cubemaps or mesh cubemap bytes seemed to do nothing as a result.
  - Rename the zip entry too: same length in place, or rebuild the pakfile.
    `capture_parity.py` does this. remap names the entry after the `.map` file, so
    compile under the final level name.
- **TFO needs the Sentry patch.** Unpatched, TFORevive overflows its stack in
  `nvwgf2umx.dll` right after the game window appears (exit `0xC00000FD`), before any map
  loads. The patch to `Bin/sentry.dll` stays applied (`tfo_sentry_patch.py --game ...
  apply`; `revert` restores the stock DLL). `tfo_harness.py` warns when it is missing, for
  example after a TFORevive update.
- **Props fall through the floor in about half of TFO launches**, on retail maps too: `vphysics.dll`
  reads part of a pointer as flags. `tfo_physics_patch.py --game ... apply` changes four bytes in it
  and stops that; `revert` undoes it ([cause](RESPAWN_TF1_LUMPS.md#cause-bit-35-of-the-heap-address-27-december-2026)).
- **R1Delta's VPKs need the patched tf2vpk.** Since 4 December 2026, R1Delta repacks the
  Titanfall `vpk/` folder. Stock tf2vpk then stops with "non-eof chunk terminator must
  equal the block index".
  - Use `.local/respawn/tf2vpk-r1delta/tf2vpk.exe`, built from
    `tools/respawn/tf2vpk/r1delta.patch`.
  - The map BSPs are in `englishclient_mp_common.bsp.pak000_dir.vpk`, not in each map's
    VPK.
  - The data of every map is in the shared 12.5 GB
    `client_mp_delta_common.bsp.pak000_000.vpk`.
- **`entity_corpus.py --header` rewrites every game's table** from the cache beside the
  header (`entity_partitions.json`). When regenerating one game, check that the other
  games' tables in the diff are unchanged.
- **`entity 0: type worldspawn: discarding brush 0` in the editor's log**, and a map that opens without any
  brushes: `worldspawn` was a `<point>` class in `retail_entities.ent`. Editor builds from 27 November to
  26 December 2026 had this in every game; saving the map there loses the brushes. A class that holds
  brushes must be a `<group>`; the editor now ignores what a definition says about `worldspawn`.
- **`assertion failure: non-unique flag bit` when Radiant starts** means a class in a gamepack's `.ent`
  file has two `<flag>` elements with the same bit. `test_gamepacks.py` finds them. After a gamepack
  change, open the editor once per game: valid XML is not enough.
- **Do not edit `retail_entities.ent` by hand.** Change `tools/respawn/entity_keys.py` and run it
  on the files; `test_gamepacks.py` fails when they differ. A class with a `model` key of type
  `model` is drawn as that model and ignores the class's marker shape.
- **Do not stop a Flowstate harness run by force.** It puts the client's video and key settings
  (`Saved Games/Respawn/Apex_s30`) back when it ends; killed, they stay at 1280x720 in a window.
- **`server_commands` run before a player exists** in the Flowstate harness. A script error there
  ends the server's script VM and the run waits for its full timeout. Use
  `AddCallback_OnPlayerRespawned`.
- Before a Flowstate test, move the installed mod aside and back up `mods/mods.vdf`. Restore
  both after the test. The same goes for R1Delta's `addonlist.txt`.
- **Film grain** is `noise_filter_scale` in Titanfall 2 and Apex, saved in the player's `profile.cfg` (default 0.006). The ARES
  harnesses set it to 0 for pictures and restore it. R5Reloaded pictures at 0, 0.006 and 5 showed no visible difference. Titanfall 1 and Titanfall Online have no such setting.
- Squirrel: `string + bool` is a runtime error, locals need types, and camera values must
  be floats (`0.0`, not `0`).
- A build script that deletes its output folder deletes the last run's evidence. Keep
  evidence outside it.

## Survey of 18 December 2026

A second survey covered the Claude Code transcripts from 3 to 18 December 2026: 8 sessions,
4,975 tool calls, 127 failures and 52 user messages. It also covered the T3 threads
"Titanfall 1 Map port" and "MRVN Error Correction". Tool failures were rarer than in the
first survey. Most of the waste came from how the work was run, not from failed commands.

### Requests the user had to repeat

| Count | Request | What went wrong | Do instead |
| --- | --- | --- | --- |
| 13 | "Work on the open items", "Fix the still open parts" (three times on 12 December), "Continue where you left off", "What else is missing" | Turns ended after one step, with a list of open items that needed no decision from the user | Keep working until each item is done or blocked. Log items blocked on the user in GOALS "Blocked on you". End a turn with what changed and what is blocked, not with a menu of next steps |
| 2 | "Check the engine for generation code. Northstar also has ain code ported" (7 December), then "refer to the game code" (18 December) | The AI graph builder fitted clusters and safety to retail graphs for 11 days. All of it was in TF2's `server.dll` | Before fitting, search the game DLLs, sibling builds and modding sources (AGENTS.md, "Read the game's code before fitting to data") |
| 1 | "There is a command to build the ain file in game" (9 December) | Nobody looked for the game's own developer commands | List the game's commands and convars (strings in the DLLs, `find` in the console) before writing a replacement |
| 2 | "Go through all the maps", "re-validate your assumptions ... against all the retail maps" (5 December) | Lighting rules came from Coliseum and Stacks, two small maps | Check a rule on several retail maps of different kinds (large, indoor, single player) before calling it general |
| 1 | "mp_box is a dev map, look at something retail TF1 and TFO have" (9 December) | A dev map was taken as the reference | Compare against a retail map shipped in both games |
| 1 | "use the patched tfo as the titanfall 1 test" (5 December) | R1Delta runs code from this project, so passing there proved little | TFO with the Sentry patch is the TF1 benchmark |
| 1 | "leave the patched sentry in tfo" (18 December) | Every TFO run applied and reverted the patch | The patch stays applied; `tfo_sentry_patch.py revert` undoes it |

### Tool failures

| Count | Message | Cause | Fix |
| --- | --- | --- | --- |
| 24 | hook denies the command (backslash) | Still the most common failure: grep patterns with escaped `\|`, and the same text inside a heredoc meant for a doc | Use the Grep tool for searches and Edit or Write for docs |
| 27 | `t3_background_wait`: `task_not_found`, or "None of these IDs is running background work on this thread" | Waiting on a task that had already finished, or one from another session | Wait only on a task started in this session that has not reported completion; after the completion notice, read its output |
| 4 | Read: file does not exist | Guessed evidence paths (`spots-compare.png`) | List the folder first |
| 3 | hook denies the command (too long) | A `cat > file <<EOF` over about 7,500 characters | Write tool |
| 2 | Gravemind update: section not found | The section name did not match the heading exactly | Read the document first and copy the heading; replacing a section replaces its subsections too |
| 1 | Grep timed out | Searched all of `.local/` (many GB of extracted game data) | Search a named sub-folder |
| 1 | `sleep` blocked | Waited on a game with `sleep` | Background task or Monitor |

### Other time lost

- **A stale `install/Release/remap.exe`.** It was older than the last compiler commit, and
  the working tree held another session's uncommitted change. Building from a clean
  checkout needed the untracked `windeps/` folder linked in, and a tools-only configure
  (Glib2 is missing). Compare `remap.exe`'s date with `git log -1 -- tools/remap` before
  a test.
- **A floor reflects sky on one side and ground on the other**, with a hard edge along a diagonal of the map wherever you stand: its
  normal map was converted from sRGB to linear, so flat is 55, not 128. PNGs from RSX carry an `sRGB` mark that `texconv` obeys. Add
  `--ignore-srgb` for BC4 and BC5. Cubemap layout, live shadows and the bake were checked first; look at the raw texture bytes sooner.
- **R5Reloaded loads the map but the player hangs at 0 0 0:** mode `tdm` spawns nobody. The script of `stage_r5_map.py` does it.
- **An unlit surface is not there in Flowstate:** `$shadertype UnlitGeneric`. Use `LitBumpGeneric` for it as well.
- **Bare metal is black in Apex:** the map has no cubemaps under its level name (`materials/maps/<level>/cubemaps.hdr.vtf`
  in the BSP's PAKFILE), for example because the BSP was renamed by hand. `stage_r5_map.py` renames them.
- **Two Apex pictures differ in brightness:** automatic exposure. Set `mat_autoexposure_force_value 1` for both, and 0 afterwards.
- **Noise or black in textures exported from R5Reloaded's paks:** its install has no
  `pc_all*.opt.starpak`, and RSX without `tools/respawn/rsx/rsx-cli.patch` exports the missing mip anyway.
- **An R5Reloaded level loads and falls back to the title screen**, with `Couldn't find asset
  "datatable/flowstate_all_new.rpak"` in the game's `script.log`: its `PakList` lacks `common_flowstate_small`.
  `build_map.py` always lists it; `stage_r5_map.py --pak` replaces the whole list.
- **remap ignores `surfaceparm`.** Shaders need `$compileflag` and `$contentflag` lines. A
  trigger shader is `$compileflag nodraw`.
- **Background builds that started on old code.** A rebuild that began before an edit
  landed ran the old rule, and 16 orphaned workers had to be stopped by PID. Finish and
  test the edit first, and never edit a module while workers import it.
- **References that were not comparable.** mp_relic's retail graph was compared with TFO's
  entity-only rebuild. Say which reference a number comes from, and leave out ones that
  cannot match.
- **Long threads.** The main thread passed 19,000 items and was summarised many times; each
  summary loses detail. Keep the state in GOALS.md and the topic note as work goes, so a
  resumed session reads it there instead of working it out again.
- **A constant fitted with a wrong input.** Cubemaps got a 1/pi that only fitted because the
  rebuild used the 0.5 placeholder albedo. Give a rebuild retail's albedos before fitting.
- **Recovered volumes use other keys.** `envmap_volume` from retail has
  `*trigger_brush_N_plane_M` relative to its origin, not brushes. A reader that skips them
  silently falls back to the nearest cubemap.
- **A TFO run with many checks hung** after `_mapspawn`; the same map with trace checks
  only finished. Start a new map with a small check set and add to it.

## Survey of 1 January 2027

The third survey covered 16 Claude Code and Codex transcripts of this project, from October 2026 on: 22,061 tool calls,
750 failures and 291 user messages. The calls took about 137 hours.

### Where the time went

| Hours | Calls | What | Do instead |
| --- | --- | --- | --- |
| 40 | 902 | Waiting and polling; 61 calls lasted over ten minutes, mostly `sleep 400` to `sleep 590` | Background task; its end is reported |
| 20 | | Searches | Name a sub-folder |
| 9.9 | 1,218 | Compiles | |
| 9.6 | 1,299 | Game harness runs | `check_map.py` and `compare_bsp.py` first: they answer in seconds what several of these runs were for |
| 5.9 | 1,071 | Python tests and the regression set, one after the other | `preflight.py` runs both side by side in about a minute |

### Defects the user had to find

Each of these passed the tests of its time. The right column is what finds it now.

| Seen | Defect | Found by |
| --- | --- | --- |
| Seven times, 12 October to 31 December | Smeared old frames around the map: no sky or shell, or a hole in it; Coliseum in Apex also spawned players outside | `check_map.py` (`void`, `spawn`). On the old Coliseum build it reports 41% of the view; on the fixed one none |
| Surf maps, Minecraft Glitch and UMA | Published at another brightness | `compare_bsp.py PUBLISHED NEW`. Between two Surf Utopia builds of November it reports 4.28 times the mean sky light |
| Several | Checkerboard, black pictures | `compare_images.py` |
| Several | Sun from below, black sky, no reflections | `check_map.py` |
| Several | Flickering surfaces, menu stage in view, opaque water, props without collision, `#mp_map_name`, old loading screens | Nothing automatic: "Before calling a map done" in AGENTS.md |

`check_map.py` was run on 12 retail maps. Eleven have a closed view from every spawn point. Coliseum (TF2) is reported because its dome is a
static prop, which the tool does not read. It also names one or two spawn points each on Homestead, Lagoon, Relic (TF2) and Aqueduct (Apex) as having no world floor or being inside
geometry. Props may explain them; nobody has looked in the game.

### Comparisons that were not alike

| When | What differed | Cost |
| --- | --- | --- |
| Before 6 December | The renamed map had lost its cubemaps, retail baseline included | Every capture until then |
| 27 and 28 December | The test copy had no sky or fog, one placeholder cubemap where retail has six, and six lamps fewer. The user noticed each one | Two days |
| 19 November, 22 December | The edit had not applied, or the link had failed, and the run measured the old program | "Another baseline" taken for a result |
| December | A bright floor in Kodai was treated as a lighting error; it was missing geometry | Two days |
| 5 December | A constant fitted to a rebuild with placeholder albedo | Undone later |

The order of work in AGENTS.md ("Comparing with retail, and finding a fault") comes from this table.

### A rule that outlived its reason

The largest single cause of failures was our own hook. It refused commands with backslashes because the Bash tool used to change them.
That ended around 11 December; sessions ran the probe, read `2` (sound), and obeyed the hook all the same. 161 refusals
followed after 18 December. The rule is gone. When a workaround has a test, act on its result, and write the date of the
measurement beside the rule.

The same happened with a document: three notes told agents to use `parity_capture.py`, which existed only in one
working folder. `preflight.py` now checks that the scripts AGENTS.md and the tool list name are in the repository or in ARES.

### Smaller ones

| Count | Failure | Fix |
| --- | --- | --- |
| 1,089 edits, 93 failed | Python scripts that replace text | Edit tool; or assert that each old string occurs once |
| 70 | `No such file`: a guessed evidence path, or a shell in a sub-folder | List the folder; `cd` to the root first |
| 366 sheets, 176 lump readers, 120 brightness scripts | Written again each time | `compare_images.py`, `inspect_bsp.py`, `compare_bsp.py` |
| 24 | `t3_background_wait` on a finished task | Read its output instead |
| 2 | CI's Linux build: `--parallel` without a number used up the memory, and `-O2` for everything broke assimp and the editor | Give a number; set flags on one target; see the limits of `preflight.py` |
