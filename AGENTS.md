# Notes for coding agents

## Shell commands on Windows

**Claude Code's Bash tool (Git Bash) passes commands on as written**, backslashes, quotes and heredocs
included: measured on eight days from 11 December 2026 to 1 January 2027, up to 12,000
characters. Until 9 December it turned every `\\` into `\`, and the rules written for that were kept three
weeks too long: 161 commands were refused for nothing. If a script arrives with text missing, test the shell
before you blame the script: `printf '%s' '\\' | wc -c` prints `2` when it is sound.

- Use Edit or Write for repository files and for scripts over about 30 lines. A hook
  (`~/.claude/hooks/check_bash_command.py`) refuses commands over 12,000 characters.
- **Codex runs PowerShell:** no `uname`, `head`, `&&` or heredocs there. Write a file and run it.
- A script that replaces text checks that each old string occurs exactly once. Chain with `&&`, not `;`, so a
  failed edit never leads to testing old code. Some documents have CRLF line endings: keep them.
- Set `PYTHONIOENCODING=utf-8` when a script prints non-ASCII text.
- Name a file only after listing its folder: 70 recent failures were guessed paths, or a shell still in
  a sub-folder. Start a command with `cd` to the repository root.
- After a failure, change the method; do not retry with more escaping.

## Running the work

Learned from the user's repeated requests (survey in
[RESPAWN_PITFALLS.md](docs/respawn/RESPAWN_PITFALLS.md#survey-of-18-december-2026)):

- **Finish what was asked before ending a turn.** "Work on the open items" means all of
  them: keep going until each is done or blocked. Items blocked on the user go into the
  GOALS.md "Blocked on you" table, then move on. End with what changed and what is
  blocked, not with a menu of next steps. The user asked "fix the still open parts" three
  times in one day on 12 December 2026.
- **Validate on several retail maps of different kinds.** A rule taken from Coliseum and
  Stacks, or from the dev map mp_box, did not hold elsewhere. Use maps shipped in both TF1
  and TFO for TF1 work, and include a large one (mp_boneyard, mp_outpost_207).
- **Use the benchmark that cannot agree with us by construction.** R1Delta runs this
  project's code, so for TF1 the check is TFO with the Sentry patch, which stays applied.
- **Keep the state on disk.** Long threads get summarised and lose detail. Update GOALS.md
  and the topic note as results come in, with evidence paths, so a resumed session reads
  them rather than working them out again.
- **Check the tools are current.** Compare `install/Release/remap.exe`'s date with
  `git log -1 -- tools/remap` before an in-game test. Finish and test an edit before
  starting background builds on it.

- **Run `python tools/respawn/preflight.py` before pushing** (about a minute). It runs what CI runs (all Python
  and C++ tests), GCC on the changed compiler sources, the regression set of the three games and the links in the
  docs, side by side. It does not build the editor: a change to `CMakeLists.txt`, compiler flags, `libs/` or
  `radiant/` is only proven by CI, which failed twice on 1 January 2027 after a local check that had built remap alone.
  After pushing, look at `gh run list -R taskinoz/MRVN-Radiant`.
- **Do not wait with `sleep`.** Waiting took 40 of 137 tool hours. Run long work in the background and do
  something else: its end is reported. Run independent parts side by side.
- **Measure before you optimise.** Sample the running process or profile it, then change the slowest part.

## Comparing with retail, and finding a fault

Most wrong conclusions in this project came from comparing things that were not alike, or from testing something other
than the last edit. In this order:

1. **Prove that the game runs your edit.** The build succeeded, and the SHA-256 or date of the file in the game's
   folder is the one you just built. A result equal to the last one means "not applied" until shown otherwise.
2. **Prove that the two maps are alike:** `compare_bsp.py RETAIL OURS`. It lists other sky, fog, lights, props and cubemaps,
   and cubemaps under another level's name. Each of these has spoiled a comparison here. Fix what it
   lists, or say it next to the result.
3. **Capture both sides the same way:** `capture_parity.py` for TF2. Same views, fixed exposure, both renamed. Never one
   picture from today against one from last week.
4. **Look at the pictures before you measure them** (`compare_images.py` makes the sheet). Something missing, doubled
   or out of place is geometry or an asset, not light. A floor that looked too bright for two days was a hole.
5. **Change one thing, predict the result, then run.** If the prediction fails twice, the theory is wrong: go back to
   the game's code (next section) instead of fitting a constant.
6. **Check the rule on other retail maps** before you call it general.

Before a map is shown or released, compare it with the published build too (`compare_bsp.py PUBLISHED NEW`): two
surf maps and two Minecraft maps went out at another brightness, unnoticed.

## Read the game's code before fitting to data

The engines share most of their code, so a rule usually exists as code somewhere: in this
game, in a sibling game, or in a modding framework that has already reversed or hooked it.
Look there first. Fit to retail data only when no code can be found, and say in the docs
that the rule is fitted.

### How the games relate

- **Titanfall 1** branched from the Portal 2 engine (Source). Valve's public Source SDK
  code (for example `ai_networkbuilder.cpp`, `ai_node.h`) is often the starting point for
  Respawn's functions.
- **Titanfall Online** is TF1's free-to-play spinoff for Korea. It never left beta and still
  holds development leftovers, including the local server (`server_local.dll`) that R1Delta
  runs on. TFORevive, the TFO modding project, is unreleased. The maintainer is on its team
  and has the builds used here: never publish them or their code. It is the baseline for
  TF1 work: more moddable and more open than R1Delta, with more debug and development tools.
  Its `Hook/` sources show what it calls in the game.
- **Titanfall 2** extends the TF1 engine: RPak archives built for streaming, PBR, the Miles
  sound engine, a newer Squirrel VM. It still holds TF1 leftovers: functions not stripped
  (Respawn's AI network builder is in `server.dll`) and assets (all of TF1's sounds are in its
  Miles banks).
- **Northstar** adds mod support and self-hosted multiplayer to TF2 through the campaign's
  local server. It grew out of the Icepick framework, alongside early R5Reloaded work. Its
  sources (`primedev/`) name and hook many engine functions.
- **Apex Legends** upgrades the engine further than TF1 to TF2 did. RPaks replace most VPKs,
  it has newer PBR, and its BSP holds bigger maps with more models. Up to Season 3 the game
  shipped its server, which R5Reloaded uses. R5Flowstate runs a Season 30 client against
  that Season 3 server.

### Where to look

1. **Strings in the game's own DLLs.** Progress and error messages often survive in
   stripped builds (TF2's "Initializing node safety values" leads to the function). Search
   them, then follow the cross-references.
2. **The same function in a sibling build.** Code removed from one game is often still in
   another: TFO's `server_local.dll` (TF1 server code), TF2's `server.dll` (Respawn's tools
   code), the Apex Season 3 server. Compare constants and structure layouts across them.
3. **Modding frameworks' sources:** R1Delta, TFORevive, Northstar, Icepick, R5Reloaded,
   Flowstate. They name functions, give RVAs and show struct layouts.
4. **Scripts** (`.nut` in the VPKs and RPaks) and console variables. They often say what
   the code reads (`AIN_REV` in `_consts.nut`).
5. **The game's own commands and functions, run in game.** Developer commands often do the
   job already (TFO and Northstar rebuild an AI graph in game). The game's functions answer
   exact questions: TFO's own `TraceLine`, called from the harness, gave the engine's
   fraction for 1,360 safety rays and showed which rule was missing.
6. Only then fit a rule to retail files, and keep looking for the code.

Disassemble with Python `pefile` and `capstone` (RVA in, instructions out). A debugger on
the running game (TFO, Northstar) confirms values that static reading leaves open. Record
the RVAs, the DLL and its sha256 in the docs and in Gravemind. Never commit decompiled
code or anything extracted from a game.

Example: the TF1 AI graph builder (`build_tf1_ain.py`) fitted its cluster and safety rules
to retail graphs for days, and a cluster skip on big maps stayed unexplained. All of it was
in TF2's `server.dll`. Read from there, every cluster on six retail maps has retail's
members, where about 2% of nodes had been in the wrong cluster
([notes](docs/respawn/RESPAWN_TF1_NAVIGATION.md)).

## Building a map, by engine

A short reference; the linked notes in [docs/respawn](docs/respawn/README.md) hold the
evidence. Anything marked *untested* has no in-game check. What each engine still lacks is
in [GOALS.md](docs/respawn/GOALS.md). Never ship game files: reference them by name, or
read them from the user's own install at build time.

### Formats and targets

| | Titanfall 1 | Titanfall Online | Titanfall 2 | Apex Season 3 | R5Flowstate |
| --- | --- | --- | --- | --- | --- |
| Runtime | R1Delta (informative only) | TFORevive with the Sentry patch (TF1-format benchmark) | Northstar | R5Reloaded | Season 30 client + Season 3 server |
| remap | `-game titanfallonline` | `-game titanfallonline` | `-game titanfall2` | `-game apexlegends` | same BSP as Season 3 |
| BSP | rBSP 29 | rBSP 29 | rBSP 37 | rBSP 47 | server 47, client 52 |
| World materials | VMT + VTF | VMT + VTF | RPak v7 (`matl`, `txtr`) | RPak v8 | RPak v8, Season 30 asset versions |
| Models | MDL v52 | MDL v52 | MDL v53 | RMDL in RPak | RMDL in RPak (`mdl_` 20) |
| Cubemaps | VTF in the BSP pakfile | same | same, BC6H | same, BC6H | `cube` assets in a starpak |
| AI | `graphs/<map>.ain` | `.ain` | `.nm` navmesh (set 5) and `graphs/<map>.ain` (v57) | `.nm` (set 8) | `.nm` (set 8) |

Entities other than the ones the engine needs at load go to `<map>_env.ent`, `_fx.ent`,
`_script.ent`, `_snd.ent` and `_spawn.ent`. remap sorts them; keep all of them beside the
BSP when it is copied or renamed.

### Where files go

| Engine | Map | Materials and textures | Models | Scripts and settings |
| --- | --- | --- | --- | --- |
| R1Delta | addon folder `<Name>/maps/` (loose; list `<Name>` in `r1/addonlist.txt`); needs `<Name>/addoninfo.txt` | `<Name>/materials/`, own shaders in `<Name>/shaders/fxc/` (loose) | `<Name>/models/` | `<Name>/scripts/` |
| TFO | mod folder `<Name>/mod/maps/` with `mod.json` | `<Name>/mod/materials/`; own shaders only in the game's `Data/platform/shaders/fxc/` | `<Name>/mod/models/` | `<Name>/mod/scripts/` |
| Northstar | `mod/maps/` **loose** (`map` command finds only these) and in `vpk/client_<map>.bsp.pak000_*` with the `.stbsp` | `paks/<map>_patch.rpak`; `paks/rpak.json` aliases `<map>.rpak` to a retail level pak | `mod/models/` or the VPK | `mod.json`, `mod/scripts/vscripts/mp/levels/<map>.nut`, `mod/resource/<map>_english.txt` (UTF-16) |
| R5Reloaded | `vpk/client_*` and `vpk/server_*` (and `english*` directories) | `paks/Win64/*.rpak`, named in the level's `PakList` | same RPaks | `platform/scripts/levels/<map>.rson`, `levels/settings/<map>.kv` |
| R5Flowstate | mod in `mods/<Author>-<Mod>/`: server BSP in `vpk/`, client BSP as `wrap` assets in `paks/Win64/<map>_client_perm.rpak` and `_client_temp.rpak` | `paks/Win64/<map>.rpak` | `<map>.rpak`, server copies in `paks/Win64_server/<map>.rpak` | `mod.vdf`, `playlists_r5_patch.txt`, `resource/`; list the id in `mods/mods.vdf` |

Navmeshes go to `maps/navmesh/<map>_<hull>.nm` everywhere except TF1/TFO. Level names:
`mp_*`; `mp_mrvn_*` for R5Reloaded staging; `mp_<author>_<mod>__<name>` for Flowstate,
which refuses a mod that ships files outside its own id.

### Textures and materials

- **Source art:** PNG/TGA in the editor; DDS for paks (`texconv`, with `--ignore-srgb` for normal, gloss, mask and AO: RSX marks
  its PNGs as sRGB). The editor's
  `assets/shaders/*.shader` gives each material its compile flags (`$shadertype`,
  `$surfaceflag`, `$compileflag`, `$contentflag`, `$surfaceprop`); it is not what the game
  draws. remap writes only the material *name* into the BSP. For Apex, `$surfaceprop concrete`
  sets footsteps and impact effects; without it a surface is `default`. `$compileflag trans`
  (glass) lets sight through and `$contentflag grate` (chain link) lets bullets through.
- **TF1/TFO:** a VMT naming VTFs. Retail materials from any map work in a custom map
  without shipping them: R1Delta 5.0.10 indexes all 30 map VPKs, and TFO keeps everything
  in `Data/*.pkg` (checked in game, December 2026). Older R1Delta builds mounted only
  `mp_common`. Ship only your own materials (`build_tf1_package.py --assets`;
  `--base-vpk` classifies the rest, `--mp-common-only` restores the old rule). A custom
  VTF needs a retail-shaped header: no low-res image (-1) or DXT1 with a size, depth 1 at
  offset 63, bumpmap scale 1. Anything else made R1Delta exit silently and TFO draw
  checkerboard; the packager checks this.
- **TF2:** RPak built with RePak from a cloned retail material
  ([templates](docs/respawn/RESPAWN_MATERIAL_TEMPLATES.md)), albedo BC1/BC7 sRGB, normal
  BC5, gloss BC4, spec BC1. The retail pak whose shader sets it uses must be loaded: alias it
  as the level pak. Use `<map>_patch.rpak`, not `Postload`: a Postload pak outlives the
  aliased pak and crashes the next map. A BC1 texture smaller than 4x4 hangs the load.
  Ship the `<map>.stbsp` remap writes: without its records streamed textures, which includes most
  retail ones, stay blurred. Models must be in the assets to be counted; `remap -stream map.bsp` writes
  it for a finished BSP ([notes](docs/respawn/RESPAWN_TEXTURE_STREAMING.md)). Keep the pak small (a 49 MB
  uncompressed one drew only low mips, 8 MB of BC1 was fine) or put large mips in a starpak.
- **Apex S3:** `apex_materials.py` writes the pak from DDS files and your models, with the manifest that Flowstate uses
  ([notes](docs/respawn/RESPAWN_APEX_MATERIALS.md)); `build_map.py` runs it. The level must load
  `mp_rr_desertlands_64k_x_64k`, whose shader sets it names. Or use any material already in a loaded pak. The game reads texture streaming data from the
  loose `stbsp/<map>.stbsp`; remap writes the file and `stage_r5_map.py` puts it there.
- **Flowstate:** `flowstate_materials.py` writes the pak from DDS files: opaque, masked,
  translucent and unlit materials, static props and animated models. No retail data in it. Every material of the map must be in a loaded pak, or the client crashes.
- **Missing material:** a checkerboard (Apex S3, TF2). Translucent surfaces need
  `$compileflag trans`; alpha-tested ones `alphashadow` and their own depth materials.

### Tools

| Job | Tool |
| --- | --- |
| All steps for one map | `build_map.py MAP --target TARGET [--stage]`, targets `r1delta`, `tfo`, `northstar`, `r5reloaded`, `flowstate` ([notes](docs/respawn/RESPAWN_BUILD_MAP.md)) |
| **Before a game test** | `check_map.py BSP`: can a spawn see past the map's edge (old frames on screen), spawns in walls or over nothing, missing `sky_camera`, sun pointing up, cubemaps under another name. Seconds; `build_map.py` runs it |
| **Two builds, or ours and retail** | `compare_bsp.py OLD NEW`: identical or not, by lump and entity; what makes them unfit to compare; change in baked light |
| **Captures** | `compare_images.py --row A ... --row B ... --output sheet.png`: contact sheet, brightness ratio, missing materials, black pictures; `--again` finds stale pixels. TF2 retail and rebuild from the same views: `capture_parity.py` |
| **Before a push** | `preflight.py` |
| Compile | `install/Release/remap.exe`; regression: `tools/respawn/compiler_regression.py` (128 checks; run `--game titanfallonline`, `titanfall2` and `apexlegends` side by side, each with its own `--work-dir`: about a minute) |
| TF1/TF2 VPKs | `tf2vpk` (list, get); write with `tools/respawn/pack_vpk.py`. R1Delta's repacked TF1 VPKs (zstd, shared `delta_common` archive, BSPs in `mp_common`): tf2vpk with `tools/respawn/tf2vpk/r1delta.patch`, which also adds `pack --r1delta` |
| TF2 RPaks (v7) | `rpak.py` and RSX read, RePak (r-ex, `adc52f7`) writes |
| Apex RPaks (v8) | [RSX](https://github.com/r-ex/rsx) reads Season 3 and Flowstate. LegionPlus is the older fallback and crashed on Season 3 models. `rpak_apex.py` reads; `apex_materials.py` (through RePak) writes Season 3; `flowstate_materials.py` and `build_flowstate_map.py` write Season 30 |
| RMDL collision, raw models | RSX with `tools/respawn/rsx/rsx-cli.patch` (`--exportformat mdl_=3`) |
| Retail materials and models in the editor's browsers | `asset_library.py --game GAME --level LEVEL --output PROJECT/assets` ([notes](docs/respawn/RESPAWN_ASSET_LIBRARY.md)); do not ship what it writes |
| Prop editor copies | RSX Cast export, then `cast_to_obj.py` (`models/mdl/x.obj` beside `mdl/x.rmdl`) |
| Model compilers | Season 3 RMDL: r5-model-compiler (`r5studiomdl`). MDL v53: r2-model-compiler (`r2studiomdl`); `tf1_models.py` uses it to port TF1 props. Season 30: `flowstate_props.py` converts S3 models, `flowstate_rigs.py` their rigs and sequences |
| TF1/TFO shaders | `build_tf1_shader.py` (your HLSL to `.vcs`, through `fxc`); materials use `screenspace_general` |
| Source 1 / Source 2 content | `source_engine.py`; Source2Viewer-CLI |
| Navmesh | `build_navmesh.py` with the `r2navbake`/`r5navbake` libraries from `tools/respawn/navmesh` ([notes](docs/respawn/RESPAWN_NAVMESH.md)); TF1: `build_tf1_ain.py` (offline AIN; the packager runs it), its traces in C++ through `tools/respawn/tf1coll`; TF2: `build_tf2_ain.py` (script nodes from the Titan navmesh; `build_navmesh.py --mod` runs it) |
| Minimap | `build_minimap.py BSP --output NEW [--repak ...]` for TF1, TF2 and Apex S3; Flowstate: `build_flowstate_map.py --minimap` |
| Missing assets | TF2: `tf2_dependencies.py MOD MAP --rsx ... --strict`, for any Northstar map mod; Apex S3: `r5_dependencies.py LEVEL --rsx ... --tf2vpk ... --strict`; TF1: `build_tf1_package.py --strict` |
| Test a finished zip | TF2: `tf2_cold_load.py MOD.zip MAP --rsx ... --output NEW` (new profile, two loads) |
| Package | `build_northstar_test_mod.py` and the port builders (TF2), `build_tf1_package.py`, `stage_r5_map.py` (R5R), `build_flowstate_map.py` |
| Check in game | ARES `harnesses/adapters/*` (R1Delta, TFO, Northstar, R5Reloaded, Flowstate). Use their isolated runtimes; leave the user's installs alone |

### Tool chain per game

| Step | TF1 (R1Delta) / TFO | TF2 (Northstar) | Apex S3 (R5Reloaded) | R5Flowstate |
| --- | --- | --- | --- | --- |
| Compile | `remap -game titanfallonline` | `remap -game titanfall2` | `remap -game apexlegends` | `remap -game apexlegends`; `build_flowstate_map.py` makes the client BSP |
| Read retail | `tf2vpk` on `vpk/*_dir.vpk` | `tf2vpk`; `rpak.py` / RSX for paks | RSX (`rpak_apex.py`) | RSX on the Season 30 client |
| Materials | VMT + VTF, `build_tf1_package.py --base-vpk --asset-source` | RePak from templates, `texconv` to DDS | `apex_materials.py` | `flowstate_materials.py` |
| Models | retail MDL v52 (any map VPK, as for materials) or shipped loose; the packager checks a shipped MDL's materials and `.vvd`/`.dx11.vtx` | `r2studiomdl`; `tf1_models.py` ports TF1 props | `r5studiomdl` | `flowstate_props.py` |
| Navigation | `build_tf1_ain.py` (AIN; `build_tf1_package.py` runs it) | `build_navmesh.py` | `build_navmesh.py` | `build_navmesh.py` |
| Package | `build_tf1_package.py` | `build_northstar_test_mod.py`, `pack_vpk.py` | `stage_r5_map.py` | `build_flowstate_map.py` |
| Check in game | `r1_harness.py`, `tfo_harness.py` | `northstar_harness.py` | `r5_harness.py`, `r5_harnessctl.py` | `flowstate_harness.py` |

### Paths on the maintainer's machine

Check that a path exists before using it; another machine will differ.

| What | Path |
| --- | --- |
| TF2 + Northstar | `C:/Games/Titanfall2` (mods in `R2Northstar/mods`, retail VPKs in `vpk/`); process `NorthstarLauncher.exe` |
| TF1 + R1Delta | `D:/Games/Titanfall` (`r1/`, `r1/addons/`, `r1/addonlist.txt`) |
| Titanfall Online | `D:/Games/Titanfall Online` |
| Apex | `F:/Games/Apex Detours/`: `R5Reloaded`, `Flowstate`, `.ares-flowstate` (isolated Flowstate runtime), `Apex s0`-`s3` |
| ARES harnesses | sibling checkout `../ARES/harnesses/adapters/` |
| remap build | `cmake --build .local/respawn/remap-build --config Release --target remap`, using Visual Studio's own `cmake.exe` (`.../2022/Community/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/`); output `install/Release/remap.exe` |
| Native tool builds | same `cmake.exe`: `-S tools/respawn/tf1coll -B .local/respawn/tf1coll-build` (found there by `tf1coll.py`); `-S tools/respawn/navmesh -B .local/respawn/navbake-build -DR5SDK_DIR=.local/respawn/navmesh/build2/r5sdk` (pass `--tools .local/respawn/navbake-build/Release`) |
| tf2vpk | `.local/respawn/tf2vpk.exe`; R1Delta build `.local/respawn/tf2vpk-r1delta/tf2vpk.exe` |
| RePak | `.local/respawn/tools/repak/bin/Release/repak.exe` |
| RSX | `.local/respawn/tools/rsx-2.4.0/rsx.exe`; patched CLI `.local/respawn/rsx/src/bin/Release_NoGui/rsx.exe` (`build.bat` in `.local/respawn/rsx`; `rsx/app/rsx.exe` is an older patch) |
| texconv | `.local/respawn/tools/texconv.exe` |
| Source2Viewer-CLI | `.local/respawn/tools/vrf-20.1/` |
| r2studiomdl | `.local/respawn/lagoon-tf2-20261118/model-compiler/extracted/r2studiomdl.exe` |
| r5studiomdl | `%USERPROFILE%/Desktop/r5-model-compiler/build/r5studiomdl.exe` |
| dxc | `C:/Program Files (x86)/Windows Kits/10/bin/10.0.26100.0/x64/dxc.exe` |

### Mistakes that keep happening

The full list, with the error text each one prints, is
[RESPAWN_PITFALLS.md](docs/respawn/RESPAWN_PITFALLS.md).

- **remap finds assets only under `<fs_basepath>/assets/`** (and `./assets/assets/` from
  the working directory): `assets/models/`, `assets/shaders/`, `assets/textures/`. A project
  needs `project/assets/models/...`, not `project/models/...`. remap does not read a map's
  own VPK: extract its models first, matching names without case (VPK paths are lower case,
  maps say `IMC_base`).
- **Windows Python does not understand `/c/...` paths.** Pass `C:/...`. Build `subprocess`
  paths from the repository root (`Path(__file__)`), never relative to the working directory.
- **Scripts need `tools/respawn` on `sys.path`** to import `compiler_regression`,
  `inspect_bsp` and the rest. Never name a scratch script after a stdlib module (`dis.py`
  broke capstone).
- **Python packages:** no `zstandard` (decompress a pak with RSX before `rpak.py`); scipy is
  broken by numpy 2; PIL cannot read BC6H/BC7 DDS (use `texconv`). Read JSON written by
  PowerShell as `utf-8-sig`; `r1/addonlist.txt` must have no BOM.
- **The game harnesses are in ARES** (`../ARES/harnesses/adapters/`), not here. Pass `--game` (and
  `--runtime` for Flowstate) every time. The harnesses empty `startupvids.txt` to skip the intro videos
  (`--keep-startup-videos` opts out), split `;` chains into single console commands, and
  write `report.json` even when a run fails before it starts.
- **Northstar needs a signed-in EA app.** Without one the client leaves the map with
  "Lost connection to Origin".
- **Squirrel:** no `string + bool`; camera values must be floats.
- **A game that is running locks its paks**: `PermissionError` on rebuild. Close it first.
- **Compare renamed builds with renamed builds.** A loose map under a retail name crashed
  the NVIDIA driver.
- **Move the user's state aside and back:** the installed Flowstate mod and `mods.vdf`, the
  R1Delta `addonlist.txt`. Restore them when done.
- **Scripts that delete their output folder** lose earlier evidence; keep evidence elsewhere.
- **remap ignores `surfaceparm`.** Use `$compileflag` and `$contentflag`; a trigger shader
  is `$compileflag nodraw`.
- **Searches:** never search all of `.local/` or a game install; name a sub-folder.
- **`t3_background_wait`** only takes a task started in this session that is still
  running. After its completion notice, read the output instead.
- **Gravemind:** read the document before updating, copy the section heading exactly, and
  remember that replacing a section replaces its subsections.
- **Start a new map's TFO run with few checks.** A full check set hung a fresh map after
  `_mapspawn`; trace checks alone finished.

### What every map needs

1. **A sealed shell.** Enclose the playable space in sky brushes. Nothing outside is drawn
   and death cameras or grapples must not reach the void. Stay inside ±16384 units. Leave space between
   buildings and the shell: a room whose walls are the map's edge shows sunlight along its corners in TF1.
2. **Player spawns** for both teams, on clear floor (TFO removes a spawn with no ground), facing in: `info_spawnpoint_human_start`
   (first spawn) and `info_spawnpoint_human` (respawn) with `teamnum` 2 and 3, plus
   `info_player_start`. Titans need `info_spawnpoint_titan`, `info_spawnpoint_titan_start` (match
   starts in `lts` and `ttdm`) and a navmesh; the TF2 dropship intro needs two
   `info_spawnpoint_dropship_start` per team; on a pilot-only
   TF2 map call `Riff_ForceTitanAvailability( eTitanAvailability.Never )`.
3. **Light.** One `light_environment` with `_light`, `_ambient` and a pitch. Use
   `angles "P Y 0"` with `pitch "-P"`: `pitch` wins, and a sun that points up lights nothing. Then `light` and
   `light_spot` (baked unless `realtime`), and `env_cubemap` in each distinct space
   (`envmap_volume` overrides the nearest one). Without cubemaps remap places one.
4. **A sky.**
   - *TF1, TF2:* a sealed room outside the map with a `sky_camera` (`targetname skybox_cam_level`,
     `skyscale 1000`), compiled with visibility cells (see 11). TF1 also needs worldspawn `skyname`, or the
     sky is black. No retail TF2 map sets `skyname`; a TF2 map with neither keeps old frames in
     its sky. The TF2 ports draw a textured dome instead.
   - *Apex S3, Flowstate:* a closed, lit room with a `sky_camera`
     (`apex_native_regression.sky_backdrop`). Without it, sky pixels keep old frames.
5. **A menu stage** (TF2): `mrvn_mp_menu`, which remap expands into the script anchors
   (`info_target_clientside` `menu_*`), its own light environment, volume and key light. Put
   it far from play and outside the sky dome (Coliseum's is at -11776 11856 12736), or its
   scenery and shadows show up in the map.
6. **A spectator camera** (TF1): `info_intermission`. R1Delta never starts the match
   without one; remap adds one at a spawn if it is missing.
7. **A level script and settings.** TF1/TFO: `mp/<map>.nut` naming the evac points, or the match ends in a
   script error; `build_tf1_package.py` writes it from `escape_node<N>` and `spec_cam<N>` entities. TF2: `CodeCallback_MapInit` with
   `ClassicMP_SetLevelIntro( ClassicMP_DefaultNoIntro_Setup, ... )` unless the map has
   dropship points, and the evac epilogue off or `escape_node<N>` and `spaceNode` entities for it. R5R: `.rson` and `.kv`. Flowstate: playlist.
8. **Mode entities**, per mode that should run: hardpoints, flag spawns, `info_frontline`,
   loot zones and so on. `gamemode_*` keys decide which spawns a mode sees.
   `entity_corpus.py` and `entity_partitions.h` list what retail maps use.
9. **Limits for players:** a kill volume or script below the map, and player clip
   (`$contentflag playerclip` with `nodraw`) at the roof and edges. A `trigger_hurt` brush
   alone did not hurt in TF2.
10. **Navmesh or AIN** for anything that walks. A hull that fits no spawn is left out.
    TF2 needs both: without `maps/graphs/<map>.ain` Attrition has no soldiers.
    TF1 soldiers and spectres change floors without stairs only at `traverse` entities
    ([how](docs/respawn/RESPAWN_TF1_NAVIGATION.md#traverses-in-your-own-map-26-december-2026)).
11. **Visibility.** Maps built from brushes get cells by default in every game; the log says when a
    map gets only one. `_viewportals "0"` turns cells off. TF2 draws at most
    3,145,728 world indices per frame; a world above that in total (`audit_tf2_budget.py`)
    needs portals so no view sees it all (13 of 36 retail maps are larger, up to 1.41x).
    Keep Apex S3 at 32 lightmap pages (`_remap_luxelsize`).
12. **Text and images.** A display name (TF2: `_english.txt` tokens; Flowstate:
    `resource/*_english.txt`), a loading screen pak `<map>_loadscreen.rpak` (1920x1080 BC1;
    Flowstate and `stage_r5_map.py`: `--loadscreen`) and a minimap: `build_minimap.py` draws it from the
    BSP ([notes](docs/respawn/RESPAWN_MINIMAP.md); the TF1 packager and `build_map.py` run it).

### Before calling a map done

- `check_map.py` finds nothing, or you can say why each finding is harmless.
- Compile log has no leak, no missing model and no lightmap overflow;
  `validate_records.py` passes (v29, v37, v47).
- Nothing is missing (`--strict` of the packager, `tf2_dependencies.py` for TF2, or `r5_dependencies.py` for Apex S3).
- It loads twice in one session, and another map loads after it (`tf2_cold_load.py` does this for TF2).
- Traces hit the floor, walls and props; both teams spawn; a pilot can't leave the map.
- Looked at from several places and from every spawn, up and down as well: no holes, no smeared old frames, no checkerboard, no
  black or white props, no flickering where two surfaces share a plane, no menu stage in sight. Put the pictures on one sheet and open it.
- No placeholder text (`#mp_...`) in the menus, and the loading screen, icon and descriptions show this version.
- The mod works on a clean profile with only its listed dependencies, and contains nothing
  extracted from a game. Add the AI disclosure when publishing.
