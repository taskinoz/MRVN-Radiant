# Survival Games for Apex S3 / R5Reloaded

An experiment in porting a large Minecraft map (1 December 2026).

Local port of Vareide's [Original Survival Games map](https://www.planetminecraft.com/project/the-original-survival-games-map/), using the upgraded Java world already used by the Titanfall port. Minecraft assets belong to Mojang/Microsoft; Apex assets belong to Respawn. Retain the original map credit. Generated game assets stay local.

`tools/respawn/build_minecraft_apex.py` uses the current native Apex v47 compiler and v8 RPaks. The default selection is Minecraft `(-2077,36,-1120)` through `(-1077,159,-120)`, centred on `(-1577,64,-620)`. It covers 1,001 × 1,001 blocks at 48 units/block: 48,048 units per side, versus 15,408 in the 321-block Titanfall selection (9.72 times its horizontal area). The vertical selection includes terrain and builds above Minecraft Y=36; it does not include all underground world data or the generated terrain outside the selection.

The importer holds a dense uint16 palette volume, discards cube faces against full cubes, and merges exposed cubes with identical face materials. Caves retain their exposed surfaces. Non-cube model boxes use the existing Minecraft block-model resolver. This avoids constructing Python objects for all 18.6 million non-air blocks. Surface brushes use Apex BVH collision rather than Titanfall's 16-bit brush index.

Generated worldspawn sets `_remap_preculled 1`, opting out of the shared compiler's all-solids hidden-face scan. That scan is quadratic in brush count and redundant for the already hidden voxel faces. This opt-in leaves ordinary map compilation unchanged. It also leaves overlapping non-cube details untrimmed, so some coplanar detail faces can still overlap.

Textures are enlarged 16× with nearest-neighbour scaling and written as resident native Apex textures. Materials clone user-owned S3 world shaders. A visible Minecraft cloud dome uses the native unlit-effect material template; it is marked translucent for baking so it does not block sunlight. Apex skips ordinary tools sky meshes, so the dome is deliberately visible geometry. One fallback light probe avoids filling the whole large world with probes; world lighting still uses baked lightmaps.

The Apex bake now honours `_remap_luxelsize` (96 here), matching the shared mesh UV setup. Previously it always started at 16, regardless of this setting: this map produced 355 pages and an unwritable >2 GB lightmap lump. At 96, face-order packing still produced 43 pages and a client crash while binding lightmap resources. Sorting the coarse bake's charts by height packs the same 14,042,962 baked texels into 28 pages (221,568 KiB of lightmap data), producing an 882,394,696-byte BSP. This build renders correctly. Generated releases reject more than 32 lightmap pages to stay inside the S3 binding table. The default 16-unit bake and its layout are unchanged; the compiler regression compares default, explicit 16 and explicit 96. Bounce patches take their area from the same density. The full compiler regression has 77 passing cases.

The custom RPak is installed as `paks/Win64/mp_mrvn_minecraft_survival_games.rpak`, loaded by the engine as the level pack. Settings use the established custom-map dependencies (`mp_rr_canyonlands_mu1`, `mp_rr_desertlands_64k_x_64k`, Flowstate and loot) and the World's Edge StreamDB. Loading the unique pack as an extra dependency while the engine falls back to the lobby pack stalled dependency loading in the first native probe.

## Build

```powershell
python tools/respawn/build_minecraft_apex.py --world .local/respawn/survival-games/sg-upgraded.zip --jar .local/respawn/minecraft-ports/downloads/minecraft-1.20.6.jar --output NEW_OUTPUT --remap install/Release/remap.exe --repak .local/respawn/tools/repak/bin/Release/repak.exe --apex-rpak .local/respawn/apex-port/r5-lobby-materials-decoded.rpak --game "F:/Games/Apex Detours/R5Reloaded" --chest-models CHEST_OUTPUT --install
```

`--chest-models` (see below) also turns iron doors into native doors; without it they stay static. A full build takes about seven minutes.

Output includes the editable `mp_mrvn_minecraft_survival_games.map`, editor assets, native material build inputs, compile log, conversion metadata, client/server VPK package and a ZIP of that package. `stage_r5_map.py` records installed files and refuses to overwrite unrelated files. Load locally with `map mp_mrvn_minecraft_survival_games tdm` using the installed R5Reloaded/Flowstate configuration. This is an R5Reloaded S3 port, not a map for the current online Apex client.

## First-port limitations

- Redstone and traps are static geometry; this is not the Minecraft Survival Games ruleset. Chests have a separate native loot-bin package described below.
- Water is a non-solid, opaque tinted surface; there is no swimming simulation or underwater postprocessing.
- Leaves have an opaque backing. Stained glass and panes are opaque; plain glass is see-through (0.3.0, below).
- The existing block resolver omits plants, signs and some zero-thickness details and approximates rotated elements and subrectangle UVs. See `conversion.json` for resolver omissions.
- Chest loot is available with the optional chest package. No custom ring progression or multiplayer balance pass is supplied. `--navmesh-tools` adds navmeshes, which only cover the area around the spawns ([RESPAWN_NAVMESH.md](RESPAWN_NAVMESH.md)); untested in game.

Importer checks: `python -m unittest discover -s tools/respawn -p test_minecraft_apex.py -v`. Native runtime evidence and screenshots are saved alongside the local build; compilation alone does not establish rendering or playability.

## Native result, 1 December 2026

The final 28-page build was loaded in the installed R5Reloaded SDK v2.3 rendered client, using Flowstate TDM. A fresh server VM reported the requested map and loaded entities; the local player connected and rendered the world. Four 1280×720 game-native screenshots show the cornucopia, island overview, forest/lakes and coast, with the HUD hidden. Dynamic shadow meshes remain enabled. The earlier single-page alias and no-shadow diagnostic builds are not the release.

Thirteen collision checks pass against independently read Minecraft block/model heights: a line and a 32×32×72 player hull at each of the four spawn sites, plus five line traces at source columns 250–350 blocks from the anchor (outside the old Titanfall crop). Hits stop 1/32 unit above the expected surface, consistent with the engine's trace epsilon. This is a local visual/collision check, not a multiplayer or ruleset certification.

Final outputs are under `.local/respawn/minecraft-apex/sg-v1/`, with the installed/verified package in `variant-packed/package/`. Release and editable-source ZIPs are under `.local/respawn/minecraft-apex/release/`. The native load state, collision responses, BSP inventory and screenshots stay next to the source.

## Dropship and installed Coliseum setup repair (0.1.1)

Survival Games now sets the server dropship height and client freefall height to 8,192 units, with airburst height 2,048. The first version inherited a zero plane height. Flight-path clearance delta is 1,024, keeping the route near the island instead of extending over the empty world. Passengers in the plane are exempt from the bounds-reset loop. The reset position now comes from the authored human-start partition (`-24 936 -236`), rather than the centre of the sky dome's bounding box.

All three installed Coliseum aliases (`mp_mrvn_coliseum`, `_visual`, `_s3`) now have four floor-aligned start/respawn sites, matching Flowstate location registrations and an arena voting-screen fallback. Their sampled floor is Z=-1, so feet start at Z=3. The old aliases lacked location/voting registrations, and the base alias also used a copied lobby RPak with conflicting native asset GUIDs. It now uses the matching unique Coliseum material pack, and all aliases use the working native-map dependencies. Loose spawn partitions and both client/server VPKs agree.

The repair was a one-off for that installation: the script, its test, reports, backups of every replaced file and native checks are in `.local/respawn/spawn-fixes/`. Twenty-four native floor/player-hull checks pass across the three aliases. The rendered Survival client shows the raised ship above the island; a generated flight path reports Z=8192 at both endpoints and its centre. The setup-fix ZIP in the release directory applies over the existing installations; no geometry rebuild is required. The importer now writes the dropship script itself.

Validation used `tdm` for the Coliseum aliases and `survival` for the dropship. The separate Flowstate `fs_dm` mode currently reports a missing `datatable/flowstate_all_new.rpak` asset in this installation and fails during initialization/reload. The map registrations and voting fallbacks are repaired, but this does not certify that mode's asset installation. Use `map LEVEL tdm` for the tested arena setup.

## Animated chest loot bins (0.2.0)

The original selection contains 126 chest blocks: 124 singles and one reciprocal double-chest pair, producing 125 usable containers. `minecraft_chests.py` reads the actual block states, preserves facing and hidden chests, and merges only matching left/right halves. Cropped halves remain singles with a diagnostic flag. The installed map uses these source positions without rebuilding its BSP or changing the dropship and bounds fixes.

The native S3 model compiler is checked out at `C:/Users/Tristan/Desktop/r5-model-compiler` ([upstream](https://github.com/taskinoz/r5-model-compiler)), with `build/r5studiomdl.exe`. The tested executable SHA-256 is `c986b519afa847a3d6dd6b84c770f72a41b9a4547129ae5f960aa138f2156238`. `build_minecraft_chest_models.py` authors two-bone single/double models, native collision, external animation rigs and native bin sequence names. Both clips run for 16 frames at 30 fps. `$origin 0 0 0 -90` cancels the compiler's standard root-axis correction: render bind poses, animated poses and collision now agree. The builder independently reads compiled sequences and rejects a moving root or incorrect lid endpoints.

Original Java chest atlases are enlarged 16 times with nearest-neighbour scaling. Version 0.2.0 cloned the native bin shader, whose extra detail inputs stained the wood; 0.3.0 uses a plain four-input SKNP template (see below). RePak must keep a template's full texture slot count: truncating it crashed the material loader.

`package_minecraft_chests.py` patches an existing package, with optional `--install`. It adds the chest RPak, mandatory Starpak, model precaching and source placements. A narrowly scoped change to `mp/sh_lootbin.gnut` recognizes only these two model paths on this map. It skips the stock 3–4-item random fill, uses compact item spacing, enables closing, and plays the lid clips in place. All native interaction, use prompts, loot parenting, pickup and opened-state tracking remain in use. Reopening does not refill. One single rolls one weapon plus its matching ammo; a double rolls two weapons plus ammo (2/4 loot entities). The current pool is P2020, R-301, R-99, Alternator and Flatline. Trapped chests behave as ordinary bins; redstone is not simulated. Closing preserves already spawned loot, following the native non-infinite bin bookkeeping.

Rebuild in a new output directory:

```powershell
python tools/respawn/build_minecraft_chest_models.py --compiler C:/Users/Tristan/Desktop/r5-model-compiler/build/r5studiomdl.exe --repak .local/respawn/tools/repak/bin/Release/repak.exe --jar .local/respawn/minecraft-ports/downloads/minecraft-1.20.6.jar --apex-rpak .local/respawn/minecraft-apex/chests/common_mp-decoded.rpak --output NEW_CHEST_OUTPUT
python tools/respawn/minecraft_chests.py --world .local/respawn/survival-games/sg-upgraded.zip --output NEW_PLACEMENTS.json
python tools/respawn/package_minecraft_chests.py --package .local/respawn/minecraft-apex/sg-v1/variant-packed/package --models NEW_CHEST_OUTPUT --placements NEW_PLACEMENTS.json --game "F:/Games/Apex Detours/R5Reloaded" --install
```

Close the game before installing streaming assets. The original shared loot-bin script is backed up as `chests/sh_lootbin.original.gnut`; incompatible native script layouts fail explicitly. Full map builds may opt in with `--chest-models NEW_CHEST_OUTPUT --game GAME`. The base map package manifest records all additions, so a reinstall retains the chests. Generated assets and ZIPs remain local.

Native validation used an isolated harness at HTTP port 39340 / netconsole 37065. Fresh rendered TDM and Survival loads report 125 bins and no inventory-count mismatches. A single spawns two native loot entities; the double spawns four. Double-chest lid probes return `(288,1155,123)` closed and `(288,1197.002,165)` open, matching the authored 90-degree hinge. A collision ray hits the bin at fraction `0.392634`, within the engine's surface epsilon of the expected front. Native pickup returns true; after one pickup, a close/reopen cycle still contains exactly three entities. This validates local native behaviour, not multiplayer balance or a full keyboard/controller interaction pass. Tests: `python -m unittest discover -s tools/respawn -p 'test_minecraft_chest*.py'`.

0.2.0 model output: `.local/respawn/minecraft-apex/chests/models-v5/`; independent sequence rebuild: `models-verified/`. Closed/open single and double screenshots, runtime report and harness logs are under `chests/`. Release files are `release/MRVN.MinecraftSurvivalGames-ApexS3-0.2.0.zip`, `-chests-patch.zip` and `-source.zip`.

## Glass dome, iron doors, chest art and cameras (0.3.0)

Built and checked in game on 1 December 2026 (`.local/respawn/minecraft-apex/sg-v3`, screenshots in `shots-v5`).

- **Dome:** the source enclosure is 603,697 glass cells of one sphere: radius 500.0 blocks, centre (-1576.5, 59.6, -610.5), every cell within 0.65 blocks of it. It spans Y=0-255 and is open at the Minecraft world ceiling. `glass_dome` rebuilds it as 3,072 patches with one glass tile per block. It is solid: rays from the centre at Z=4000 stop at radius 23,629.5, the sphere's radius there. The dropship crosses it, so the level script returns anyone who lands outside to the spawn. The other 192 glass blocks (windows, pedestals) are brushes.
- **Glass material:** `tools/toolsfogvolume`, an alpha-blended, unlit, one-texture `wldc` template. Retail glass materials in the loaded paks are `rgdp`/`sknp` model shaders and cannot draw world meshes.
- **Compiler:** remap now puts `$compileflag trans` meshes in LEVEL_INFO's transparent range and sets flag 0x10 on their meshes and texture data, as all retail S0-S3 maps do. Every mesh used to be in the opaque range.
- **Chests:** Java's chest sheet is rotated 180 degrees, its front is the last strip and its second cap is the top. The old layout put the dark lid interior on top and the latch on the back. Double chests now have half latches.
- **Model lighting:** 0.2.0 was compiled with `-singlelightprobe`, so indoor chests were lit as if outdoors. The map now bakes 76,850 probes. The importer keeps only surface blocks, which leaves the ground hollow; on `_remap_preculled` worlds remap drops probes whose axis rays mostly hit nodraw sides (28,700 here), which otherwise turned nearby chests black. `_remap_probe_floor` (a fraction of the sky ambient; 0.03 here) keeps models in sealed caves visible.
- **Bounced light (29 December 2026)**. The importer writes `_bouncescale 1`. The bake takes 42 minutes instead of 1. The [darkest survey camera](#the-door2-survey-camera-30-december-2026) was inside a wall.
- **Doors:** the four iron doors are `prop_door` entities with their own model (hinge on the origin, leaf along +Y, `rgdp` material, as native doors). Door 1 blocks a trace when closed, opens 95 degrees and clears it, and blocks again when closed. They take damage and break like other Apex doors. Not checked: opening with the use key.
- **Cameras:** waiting-for-players has two views of the circle, and legend select plays in front of the cornucopia. Legend select needs `target_char_sel_camera_new` and `target_char_sel_pilot_new`. R5Reloaded's animated legend select hard-codes stock maps and fails on others that have those targets, so this map uses the standard one.
- **Shared scripts:** the package hooks `sh_lootbin.gnut`, `cl_gamemode_survival.nut` and `sh_character_select_new.gnut`, each scoped to this map. Originals are kept in `chests/*.original.*`.

Open: a second load in one client session is unchecked, because the harness's rendered-client mode times out on any second map (stock Aqueduct then Arena Composite too). The waiting screen shows the untranslated map name.

## The door2 survey camera (30 December 2026)

The reported 0.38 is one view into a ladder shaft. Comparing mean RGB in the
R5Reloaded captures to the December 1 package gives 0.070 without bounce and
0.384 with bounce for `door2`, against 0.352 and 0.995 for `double`. The
corresponding ratios with bounce in linear Rec. 709 luminance are 0.387 and
1.000. This comparison cannot establish the brightness of caves generally.

The `door2` position (170, 1130, -180) and a point 60 units above it are
**inside stone bricks** spanning X 144–192, Y 1104–1152. Looking along +Y
sees through the back of the wall into the one-block shaft. The wall facing
the camera at Y 1200 is dark even with a clear sample point inside the shaft.
From each of three points a unit off that face, an independent box trace
against the converted brushes blocked all 32,768 hemisphere rays within
740 units. The two wall torches upstairs are behind spruce logs, the lit
redstone torch below is behind wood or brick, and the lava is behind the
sampled face. Neither package has a local light. The importer omits block
emission, but no torch was lost between the two versions.

**Why the old wall was brighter.** Before `32bbec6`, even zero sky visibility
gave plane A the sky ambient times 0.04 times 0.4. With this map's ambient
and the old linear encoder that predicts RGBM (141, 162, 174, 0), or 0.005400
linear luminance under the engine's sRGB decode. This matches the old BSP.
The current baker stores only local and reflected light here. Plane B gives
zero sky and sun at both samples below. The 5,051-brush crop used the same
materials and light environment as the full map.

| Plane A linear luminance at triangle centre | (160, 1200, -128) | (176, 1200, -112) |
| --- | ---: | ---: |
| December 1 package | 0.005400 | 0.005400 |
| Crop, bounce off | 0 | 0 |
| Crop, bounce on, 96 units per luxel | 0.000313 | 0.000326 |
| Crop, bounce on, 16 units per luxel | 0.000147 | 0.000155 |
| Refreshed full BSP, 96 units per luxel | 0.000299 | 0.000316 |

Keep the current bake. Finer sampling makes the shaft darker still. For
a door check, stand outside at (168, 1416, -120) and face -Y. If the shaft
needs a gameplay light, a map author could put a torch with a matching
baked point light on the landing. No such light or global fill was added.

Evidence in `F:/mrvn-light-ab/remapgaps/` includes `view_stats.log`,
`section.log`, `raycheck.py`, `raycheck.log`, `crop/`, `planes.py`,
`dec1.log` and `planes.log`. Input captures and refreshed BSP are under
`F:/MRVN-custommaps-refresh-20261228/checks/apex-{old,new,new2}/` and
`F:/MRVN-custommaps-refresh-20261228/build/minecraft-survival-games-apex-s3/`.
The old BSP came from the local `.local/respawn/minecraft-apex/sg-v3/` package ZIP.
