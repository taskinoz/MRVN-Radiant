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
python tools/respawn/build_minecraft_apex.py --world .local/respawn/survival-games/sg-upgraded.zip --jar .local/respawn/minecraft-ports/downloads/minecraft-1.20.6.jar --output NEW_OUTPUT --remap install/Release/remap.exe --repak .local/respawn/tools/repak/bin/Release/repak.exe --apex-rpak .local/respawn/apex-port/r5-lobby-materials-decoded.rpak --game "F:/Games/Apex Detours/R5Reloaded" --install
```

Output includes the editable `mp_mrvn_minecraft_survival_games.map`, editor assets, native material build inputs, compile log, conversion metadata, client/server VPK package and a ZIP of that package. `stage_r5_map.py` records installed files and refuses to overwrite unrelated files. Load locally with `map mp_mrvn_minecraft_survival_games tdm` using the installed R5Reloaded/Flowstate configuration. This is an R5Reloaded S3 port, not a map for the current online Apex client.

## First-port limitations

- Redstone, doors, chests and traps are static geometry; this is not the Minecraft Survival Games ruleset.
- Water is a non-solid, opaque tinted surface; there is no swimming simulation or underwater postprocessing.
- Glass, including the original glass containment dome, is omitted; the procedural Minecraft sky replaces the dome backdrop. Leaves have an opaque backing.
- The existing block resolver omits plants, signs and some zero-thickness details and approximates rotated elements and subrectangle UVs. See `conversion.json` for resolver omissions.
- No loot placements, ring progression or multiplayer balance pass is supplied. `--navmesh-tools` adds navmeshes, which only cover the area around the spawns ([RESPAWN_NAVMESH.md](RESPAWN_NAVMESH.md)); untested in game.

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
