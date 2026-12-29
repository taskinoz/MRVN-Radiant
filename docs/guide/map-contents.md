# What goes into a map

Start with a sealed space, usable spawns, light and a material the game can
load. Add the entities, assets and scripts for the modes you want to ship.
An entity is a named type of object in the map, such as a spawn, light or
trigger. A brush is a solid block of level geometry.

## Requirements by game

**Required** means include it for a finished playable map. **Optional** means
add it when the layout or mode calls for it. The packager can generate some
required files. The notes below explain which.

| Part | R1Delta | TFORevive | Northstar | R5Reloaded S3 | R5Flowstate |
| --- | --- | --- | --- | --- | --- |
| Sealed world, clear spawns, lighting and drawn materials | Required | Required | Required | Required | Required |
| Sky setup where sky is visible | Required | Required | Required | Required | Required |
| Multiplayer lobby stage | Not used | Not used | Required for lobby presentation | Not used | Not used |
| Intermission camera | Required | Optional | Not used | Not used | Not used |
| Level script and settings | Required | Required | Required | Required | Required playlist and mod settings |
| Mode entities and player limits | Required where applicable | Required where applicable | Required where applicable | Required where applicable | Required where applicable |
| AI node graph (`.ain`) | Optional, needed for AI routes | Optional, needed for AI routes | Optional, needed for Attrition soldiers | Not used | Not used |
| Navigation mesh (`.nm`) | Not used | Not used | Optional, needed for AI or Titans | Optional, needed for AI | Optional, needed for AI |
| Visibility cells | Automatic for suitable brushes | Automatic for suitable brushes | Automatic for suitable brushes | Automatic for suitable brushes | Automatic for suitable brushes |
| Explicit cubemap positions | Optional | Optional | Optional | Optional | Optional |
| Models and custom sounds | Optional | Optional | Optional | Optional | Optional |
| Minimap | Optional | Optional | Optional | Optional | Not used by the generated playlist |
| Custom loading screen in this workflow | Not used | Not used | Optional, supply your own pak | Optional | Optional |

## World, sky and light

- **Seal the world.** Use structural world brushes around playable space.
  Use solid walls for indoor rooms and sky brushes around outdoor space.
  Keep walls, floor, ceiling and sky joined so a path from a spawn cannot
  reach the void. Keep the map within ±16384 units, with a gap between the
  scenery and the outer sky shell.
- **Set up the sky.** For a 3D sky, put a `sky_camera` in a separate, sealed
  room outside the playable area. Keep visibility cells enabled so the
  camera room has its own cell. Light the sky room. In TF1 and TFO set
  `skyname` on `worldspawn` to the name of a sky available in the game.
  An unfilled sky opening can show old frames in TF2 and Apex.
  [Sky and lighting notes](../respawn/RESPAWN_LIGHTING.md)
- **Light the map.** Use `light_environment` for the sun and sky glow where
  you have sky. Use `light` for a local lamp and `light_spot` for a cone.
  Baked light is computed by the compiler and stored in the map. Set
  `realtime` for a light you want the engine to evaluate while playing.
  [Lighting notes](../respawn/RESPAWN_LIGHTING.md)
- **Place reflections.** A cubemap captures the surroundings for glossy
  surfaces. Put an `env_cubemap` in each distinct space where reflections
  matter. remap can supply a fallback when you omit them. Use
  `envmap_volume` to assign a region to a particular cubemap where supported.
  The compiled maps hold the reflection textures in the BSP’s embedded
  archive. Flowstate converts them to streamed cubemap assets.
  [Flowstate cubemaps](../respawn/RESPAWN_FLOWSTATE.md#cubemaps)

## Spawns, modes and limits

- **Pilot spawns.** For Titanfall team modes place both
  `info_spawnpoint_human_start` for the first spawn and
  `info_spawnpoint_human` for respawns. Use teams 2 and 3 and add an
  `info_player_start` for a basic start. Keep origins slightly above clear
  floor and face them inward. On Apex start with `info_player_start` and add
  the entities and playlist for your mode.
- **Titan and dropship spawns.** Place `info_spawnpoint_titan` and provide
  navigation if the map supports Titans. Modes such as Last Titan Standing
  also use `info_spawnpoint_titan_start`. For a TF2 dropship intro provide
  two `info_spawnpoint_dropship_start` points per team. The Northstar
  packager generates a simple intro when either team has no dropship start.
- **Lobby and spectator views.** In TF2, place `mrvn_mp_menu` in a separate
  area outside the gameplay sky. Build a background there. remap expands
  the point into camera anchors and lighting. For R1Delta place an
  `info_intermission` spectator camera. The compiler can derive it from an
  available spawn.
- **Mode entities and scripts.** Spawns can have `gamemode_*` keys. Use the
  gamepack’s entries for the modes your map supports. Add hardpoints for
  Hardpoint, flag bases for Capture the Flag and `info_frontline` for the
  TF1 AI lanes that use them. Apex survival can use
  `info_survival_loot_zone`. The TF1 packager writes a level script, using
  `escape_node<N>` and `spec_cam<N>` for evacuation when supplied. The TF2
  default script disables the epilogue unless `escape_node1` and
  `spaceNode` exist. It disables Titans unless it sees the large navmesh and
  a Titan spawn. R5Reloaded needs its generated level settings and a playlist
  that selects the map. Flowstate gets its own playlist in the mod.
  [Entity definitions](../../install/gamepacks) · [Build settings](../respawn/RESPAWN_BUILD_MAP.md#the-maps-settings)
- **Keep players in bounds.** Add player clip at dangerous rooflines and map
  edges. For brush clip, the editor shader uses `$contentflag playerclip`
  and `$compileflag nodraw`. Put a working kill volume or script below any
  fall out of the play area. Test it in the game, including while grappling.
  R5Reloaded’s generated level script includes a bounds check.

### Entity examples

Each block is a point entity you can put after the world block in a text
`.map` file. In Radiant, enter the same properties in **Entity Inspector**.
Set each origin to suit your geometry. Coordinates below use X, Y, Z. Angles
use pitch, yaw and roll.

For a Titanfall team room, pair a start and a respawn for each team. These
examples assume the room floor is at Z zero. Add mode keys if your chosen
mode filters spawns by them.

```text
{
"classname" "info_player_start"
"origin" "0 0 16"
"angles" "0 0 0"
}
{
"classname" "info_spawnpoint_human_start"
"origin" "-128 0 16"
"angles" "0 0 0"
"teamnum" "2"
"targetname" "spawn_team2_start"
}
{
"classname" "info_spawnpoint_human"
"origin" "-128 96 16"
"angles" "0 0 0"
"teamnum" "2"
"targetname" "spawn_team2_respawn"
}
{
"classname" "info_spawnpoint_human_start"
"origin" "128 0 16"
"angles" "0 180 0"
"teamnum" "3"
"targetname" "spawn_team3_start"
}
{
"classname" "info_spawnpoint_human"
"origin" "128 -96 16"
"angles" "0 180 0"
"teamnum" "3"
"targetname" "spawn_team3_respawn"
}
```

A baked room lamp. `_light` gives red, green, blue and brightness.
`_distance` sets its reach.

```text
{
"classname" "light"
"origin" "0 0 160"
"_light" "255 255 255 400"
"_distance" "512"
"realtime" "0"
}
```

A sun for an outdoor map. The explicit negative `pitch` points it down and
takes precedence over the pitch in `angles`.

```text
{
"classname" "light_environment"
"origin" "0 0 192"
"angles" "60 30 0"
"pitch" "-60"
"_light" "255 240 220 600"
"_ambient" "150 180 255 100"
}
```

Example camera for a separate 3D sky room and an R1Delta intermission
camera. Use the latter in the playable space.

```text
{
"classname" "sky_camera"
"origin" "0 0 -8192"
"targetname" "skybox_cam_level"
"skyscale" "1000"
}
{
"classname" "info_intermission"
"origin" "-160 0 128"
"angles" "15 0 0"
"targetname" "info_intermission_1"
}
```

## Navigation and visibility

A node graph connects points AI can move between. A navigation mesh describes
the floor area an AI character of a given size can walk on. TF1 and TFO use
an AIN graph, which their packager can generate. Add `traverse` entities
and the appropriate traversal profile when soldiers need to climb or drop
between floors. Northstar uses a navmesh for walking and a separate AIN
for the script nodes that Attrition needs. Apex and Flowstate use navmeshes
with files named for the character size, or hull. Inspect the output and test
the routes you expect the AI and Titans to take.
[TF1 navigation](../respawn/RESPAWN_TF1_NAVIGATION.md) · [Navmesh guide](../respawn/RESPAWN_NAVMESH.md)

Visibility cells divide the map into pieces. The engine uses the connections
between cells, called portals, to determine what it needs to draw. Let remap
build them from structural brushes. `_viewportals` set to `0` on
`worldspawn` forces a single cell. Check the compile log for a single-cell
fallback, especially on large maps and maps with a sky room.
[Compiler guide](compiler.md) · [Visibility research](../respawn/RESPAWN_TRICOLL_PORTALS.md)

## Materials, models, sounds and UI

- **Materials.** The Radiant shader definition sets compile behavior such as
  collision and which faces to draw. A game material sets the visual surface
  in the engine. TF1 and TFO use VMT definitions and VTF textures. TF2 uses
  RPak v7, and Apex uses RPak v8. An RPak is a game asset archive. For TF2
  and Apex either reference a retail material from a pak the map loads or
  package your own materials. With Northstar, use a level pak alias and put
  custom materials in the level patch pak. Flowstate needs every drawn
  material available in a loaded pak built for its client.
  [TF2 material templates](../respawn/RESPAWN_MATERIAL_TEMPLATES.md) ·
  [Apex materials](../respawn/RESPAWN_APEX_MATERIALS.md) ·
  [Flowstate materials](../respawn/RESPAWN_FLOWSTATE.md#materials)
- **Models.** Use the model path for the target engine. TF1 and TFO use MDL
  v52, TF2 uses MDL v53, and Apex packages RMDL assets in RPaks. A model
  shown in Radiant can be a preview copy. Verify the game loads the
  runtime model, its materials and collision. For Flowstate, own models
  need the client assets and the matching server model data.
  [Editor asset library](../respawn/RESPAWN_ASSET_LIBRARY.md#what-works-in-a-map) ·
  [Flowstate models](../respawn/RESPAWN_FLOWSTATE.md#models)
- **Sounds.** Use sound event names available to the map. For example, TF2’s
  `ambient_generic` takes a `soundName` event. Keep authored sound assets
  with their matching runtime setup and test that they actually play. The
  TF1 packager accepts an authored `sound/` directory in the files you
  supply. The one-command build has no sound bank authoring step.
  [TF2 sound entity definitions](../../install/gamepacks/Titanfall2.game/Titanfall2/retail_entities.ent) ·
  [TF1 audio checks](../respawn/RESPAWN_TF1_PHASE2.md)
- **Minimap.** The packager can draw a top-down image from the BSP. TF1 and
  TFO use overview text, a VTF and VMTs. Northstar and R5Reloaded use an
  overview and a minimap RPak and need RePak to generate it. Flowstate’s
  generated playlist disables the minimap. [Minimap notes](../respawn/RESPAWN_MINIMAP.md)
- **Loading screen and title.** For Northstar, supply
  `paks/<level>_loadscreen.rpak` or the package aliases the base level’s
  screen. Set `loadscreen` in the map’s build settings to an image for
  R5Reloaded or Flowstate. R5Reloaded’s build uses RePak. The build also
  writes the display text for Northstar and Flowstate.
  [Build settings](../respawn/RESPAWN_BUILD_MAP.md#the-maps-settings) ·
  [Flowstate loading screen](../respawn/RESPAWN_FLOWSTATE.md#loading-screen)

Keep extracted game files on your machine. Never ship extracted textures,
models, sound banks, maps or scripts. Reference retail assets by name and
ship only your own assets and files generated from your own map.

## Finished packages

Use the package for your target. In the trees, `<level>` is the installed
map name, `<mod>` is the mod name, and `<part>` is one of `env`, `fx`,
`script`, `snd` or `spawn`. These entity sidecars are separate files beside
the BSP. Keep all emitted sidecars and any external `.bsp_lump` files with
the map. Lines marked optional depend on the assets you supply or the tools
available when you build. [Map formats](map-formats.md)

### R1Delta

Install the add-on under `r1/addons/`. Staging also updates
`r1/addonlist.txt`. [TF1 packager](../../tools/respawn/build_tf1_package.py)

```text
<mod>/
  addoninfo.txt
  maps/
    <level>.bsp
    <level>_<part>.ent
    graphs/<level>.ain                      when generated or supplied
  scripts/vscripts/mp/<level>.nut
  resource/overviews/<level>.txt             optional minimap
  materials/                                optional minimap or own assets
  models/                                   optional own assets
  shaders/fxc/                              optional own shaders
  sound/                                    optional own assets
```

### TFORevive

Install under `Mods/` and enable the mod in the launcher or
`Mods/enabledmods.json`. If the package has custom shader caches in
`tfo-game/Data/platform/shaders/`, stage them into the game’s
`Data/platform/shaders/`. [TF1 packager](../../tools/respawn/build_tf1_package.py)

```text
<mod>/
  mod.json
  mod/
    maps/
      <level>.bsp
      <level>_<part>.ent
      graphs/<level>.ain                    when generated or supplied
    scripts/vscripts/mp/<level>.nut
    resource/overviews/<level>.txt           optional minimap
    materials/                              optional minimap or own assets
    models/                                 optional own assets
    sound/                                  optional own assets
```

### Northstar

Install the folder in the chosen Northstar profile’s `mods/` directory.
The downloadable zip uses `mods/<mod>/` with a top-level `manifest.json`.
Keep the loose BSP as well as the VPK, the archive that holds the client
copy. [Northstar package builder](../../tools/respawn/build_map.py)

```text
<mod>/
  mod.json
  mod/
    maps/
      <level>.bsp
      <level>.stbsp
      <level>_<part>.ent
      navmesh/<level>_<hull>.nm              optional navigation
      graphs/<level>.ain                    optional navigation
    scripts/vscripts/mp/levels/<level>.nut
    resource/
      <level>_english.txt
      overviews/<level>.txt                 optional minimap
    models/                                 optional own assets
  paks/
    rpak.json
    <level>_patch.rpak                      optional own assets
    <level>_minimap.rpak                    optional minimap
    <level>_loadscreen.rpak                 optional loading screen
  vpk/
    englishclient_<level>.bsp.pak000_dir.vpk
    client_<level>.bsp.pak000_000.vpk
```

### R5Reloaded Season 3

The package adds map files directly under the game root. Stage them with the
build script so it tracks the files it installed. The VPKs contain the
client and server versions. The settings file lists the level’s paks under
`PakList`. [Season 3 packager](../../tools/respawn/stage_r5_map.py)

```text
package/
  maps/
    <level>.bsp
    <level>_<part>.ent
    navmesh/<level>_<hull>.nm                optional navigation
  stbsp/<level>.stbsp                        when generated
  vpk/
    englishclient_<level>.bsp.pak000_dir.vpk
    client_<level>.bsp.pak000_000.vpk
    englishserver_<level>.bsp.pak000_dir.vpk
    server_<level>.bsp.pak000_000.vpk
  platform/scripts/
    levels/<level>.rson
    levels/settings/<level>.kv
    vscripts/mp/levels/_<level>.nut
  paks/Win64/
    <level>_materials.rpak                   optional own assets
    <level>_materials.starpak                optional texture streaming
    <level>_minimap.rpak                     optional minimap
    <level>_loadscreen.rpak                  optional loading screen
  resource/overviews/<level>.txt            optional minimap
```

### R5Flowstate

The mod folder uses the form `Author-Mod` for the ID `Author.Mod`. Install it
under `mods/` and enable the mod ID in `mods/mods.vdf`. The level name is
`mp_<author>_<mod>__<name>` in lowercase. The client’s map is inside its
permanent and temporary RPaks. The server’s map is inside its VPK.
[Flowstate packager](../../tools/respawn/build_flowstate_map.py)

```text
Author-Mod/
  mod.vdf
  manifest.json
  playlists_r5_patch.txt
  resource/<author>_<mod>__english.txt
  maps/navmesh/<level>_<hull>.nm              optional navigation
  vpk/
    englishserver_<level>.bsp.pak000_dir.vpk
    server_<level>.bsp.pak000_000.vpk
  paks/
    Win64/
      <level>.rpak
      <level>.starpak                        when textures are streamed
      <level>_client_perm.rpak
      <level>_client_perm.starpak             when cubemaps are present
      <level>_client_temp.rpak
      <level>_loadscreen.rpak                optional loading screen
    Win64_server/<level>.rpak
```

## Pre-release checklist

- Compile without leaks, missing models or lightmap overflow. Review
  `compile/compile.log` and warnings in `build.json`. The standard build
  runs [the BSP record validator](../../tools/respawn/validate_records.py).
- Check dependencies on the packaged files. Use the TF1 or Northstar
  `strict` build setting with the tools and game configured, or the
  [R5Reloaded dependency checker](../../tools/respawn/r5_dependencies.py).
  Test with a clean profile and only the dependencies you list.
- Install the package you intend to distribute. Load it twice in one
  session and try switching to another map. Record any runtime limits.
  Northstar’s [cold-load test](../../tools/respawn/tf2_cold_load.py) can
  repeat the loads from a zip in a fresh profile.
- Exercise every advertised mode. Spawn on both teams where relevant.
  Check respawns, objectives, end-of-match behavior, AI routes and Titan
  access where used. Test falls, wall runs and grapples near the boundaries.
- Check the floor, walls and props for collision. Look from several
  positions for holes, missing materials, blurred textures and badly lit
  props. Listen for sounds and verify the display title, minimap, loading
  screen and lobby stage where supplied.
- Inspect the release files. Include your own work, list the game and mod
  dependencies, and keep extracted game data out of the release. Include
  the project’s AI disclosure when publishing material made with these
  tools. [Project disclosure](../../AI.md)
