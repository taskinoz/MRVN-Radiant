# Getting started

Start with a small Northstar room. Once you can compile it and walk around it
in the game, add the features you need or set up another target.

## Get the tools

Download the Windows or Linux x86-64 archive from the fork’s rolling
pre-release. For a particular commit, use the artifact from its successful
build run. Extract the whole archive so the editor, compiler, gamepacks and
scripts stay together. On Linux, run `chmod +x radiant remap` in the extracted
folder. [Pre-release downloads](https://github.com/taskinoz/MRVN-Radiant/releases/tag/prerelease) ·
[CI build runs](https://github.com/taskinoz/MRVN-Radiant/actions/workflows/build.yml)

To build from source, clone this fork with its submodules. In an existing
clone, run `git submodule update --init --recursive` from the repository root.
Use the same build setup as CI.

- **Windows** · Use a Visual Studio 2022 x64 developer shell with CMake, Ninja
  and Qt 6 for MSVC. CI uses Qt 6.10.2. Extract `windeps.7z` from the v0.2
  Windows dependencies into the checkout root so it contains `windeps/`.
  Run the commands below from the root. Then extract `install.7z` from that same
  release at the root, as CI does, and deploy the Qt libraries.
  [Windows dependencies](https://github.com/MRVN-Radiant/MRVN-WinDeps/releases/tag/v0.2)

  ```powershell
  cmake . -G "Ninja" -DCMAKE_BUILD_TYPE=Release
  cmake --build .
  windeployqt --release install/radiant.exe
  ```

- **Linux** · Install a C++17 toolchain, CMake and Make. The CI dependencies on
  Ubuntu are `mesa-common-dev`, `qt6-base-dev`, `glib-2.0`, `libpng-dev` and
  `libjpeg-dev`. Run these commands from the checkout root.

  ```sh
  cmake . -G "Unix Makefiles"
  cmake --build .
  ```

Open Radiant from `install/` after a source build. The checkout’s
`tools/respawn/` contains the packaging scripts. Follow the same script paths
from the extracted archive when using CI or pre-release binaries.
[Build workflow](../../.github/workflows/build.yml) · [Build configuration](../../CMakeLists.txt)

Install Python 3.10 or newer and the packaging dependencies. From the checkout
root or the extracted archive, run the following.

```sh
python -m pip install -r tools/respawn/requirements.txt
python tools/respawn/build_map.py --check-tools
```

The second command prints the settings file path and the tools it can find.
Create that `tools.json` file and supply paths for your target. Use absolute
paths in the file. The `games` object maps target names such as `northstar` to
game installation folders. A Northstar setup can start with the following
file. Replace both placeholder strings with paths on your machine.

```json
{
  "games": {"northstar": "NORTHSTAR_GAME_FOLDER"},
  "rsx": "RSX_CLI_EXECUTABLE"
}
```

Other top-level entries include `remap` for a
compiler at a different location, `navbake` for the folder with the navigation
libraries and `repak` for RePak. You can select another file
with `--tools`. Keep Python on your PATH for the editor’s Build menu.
[Tool setup and optional steps](../respawn/RESPAWN_BUILD_MAP.md#before-the-first-build)

## Set up a project

A gamepack is Radiant’s profile for a game. It supplies the entity definitions
and the Build menu. An entity is an object with a class and properties, such
as a light or a spawn. Choose the profile that matches your target.

| In Radiant | Build target |
| --- | --- |
| Titanfall 1 (R1Delta) | `r1delta` |
| Titanfall Online | `tfo` |
| Titanfall 2 | `northstar` |
| Apex Legends | `r5reloaded` or `flowstate` |

Set Radiant’s **Engine Path** under **Preferences → Game → Paths** to your
project folder. The Build menu passes this path to the compiler as its asset
base. Set the actual game installation
separately in `tools.json`. For the examples below the project folder is
named `workshop`, beside the `tools` directory.

```text
workshop/
  assets/
    shaders/            editor and compiler material definitions
    textures/           images for the editor and compiler
    models/             model files for the editor and compiler
  maps/
    mp_mrvn_workshop.map
    mp_mrvn_workshop.build.json    optional package settings
```

You can populate `assets/` from your own game installation with
`asset_library.py`. For this Northstar room, use materials from the level pak
your package loads. The default is Coliseum. For example, once `tools.json`
points to Northstar and the tools listed in the asset guide are available,
import just the materials.

```sh
python tools/respawn/asset_library.py --game titanfall2 --level mp_coliseum --output workshop/assets --no-models
```

Pick one opaque world material from that library for the room. Its editor
images are local working files. Keep extracted game files out of your package.
[Asset library](../respawn/RESPAWN_ASSET_LIBRARY.md) · [Package settings](../respawn/RESPAWN_BUILD_MAP.md#the-maps-settings)

## Draw a room

1. Open Radiant with the **Titanfall 2** game profile. Choose **File → New
   Map** and use the **XY (Top)** view. Set **Grid → Grid16**. The grid snaps
   brush edges to exact positions.
2. With the selection cleared, left-drag a rectangle about 512 by 512 units.
   This creates a brush, a solid block of geometry. Open the **XZ (Front)**
   view. With the brush selected and **Resize** active, drag above its upper
   edge to make it about 256 units tall. For the example coordinates below,
   center the footprint on X and Y zero and set the bottom at Z zero.
3. Open **Texture Browser** and click the opaque material with the brush
   selected. Click the **Room** toolbar button. Radiant replaces the block
   with six walls around the space it occupied, with thickness set by the
   grid. Check in the camera and side views that the floor, ceiling and walls
   meet. Keep them as world brushes, which can seal the room.
4. Press **Esc** to clear the selection. Right-click in a grid view and
   choose `info_player_start`. In **Entity Inspector** set `origin` to
   `0 0 16`. Add an `info_spawnpoint_human_start` and an
   `info_spawnpoint_human` for each team. Give them separate floor positions
   and face them into the room. Set `gamemode_tdm` to `1` on all four for a
   Skirmish test. The [spawn examples](map-contents.md#entity-examples) give
   the keys for team and facing.
5. Add a `light` near the middle of the room, above the spawns. Use the
   values in the [light example](map-contents.md#entity-examples) as a starting
   point. If the class is missing from the right-click menu, create a point
   entity and change its `classname` in **Entity Inspector**.
6. Save as `workshop/maps/mp_mrvn_workshop.map`. The `mp_` prefix is required
   by the packager. Use lowercase letters, digits and underscores. R5Reloaded
   also requires `mp_mrvn_`.

## Compile and package

**Build → Simple BSP** runs the compiler only. Use it to find geometry and
lighting errors. **Build and package for Northstar** also makes the mod.
**Build and put in Northstar** builds, installs and enables it. Other game
profiles show their corresponding targets. If an old customized menu is
missing these entries, copy the entries from its gamepack’s
`default_build_menu.xml`. [Compiler guide](compiler.md)

The same packaging commands work in a terminal. Choose one target and set up
its materials and game profile first. The commands for the other games show
how to build a map prepared for that game.

```sh
python tools/respawn/build_map.py workshop/maps/mp_mrvn_workshop.map --target northstar
python tools/respawn/build_map.py workshop/maps/mp_mrvn_workshop.map --target r1delta
python tools/respawn/build_map.py workshop/maps/mp_mrvn_workshop.map --target tfo
python tools/respawn/build_map.py workshop/maps/mp_mrvn_workshop.map --target r5reloaded
python tools/respawn/build_map.py workshop/maps/mp_mrvn_workshop.map --target flowstate
```

For R5Reloaded, set `paks` in the map’s `.build.json` to list any additional
game asset archives the level needs. For either Apex target, `materials`
names a file describing your own textures and materials. Before starting
Flowstate, check that this file covers every drawn material that the client’s
loaded archives do not already provide. Paths to these build inputs are
relative to the `.map` file. [Apex material setup](../respawn/RESPAWN_APEX_MATERIALS.md) ·
[Flowstate material setup](../respawn/RESPAWN_FLOWSTATE.md#materials)

For a terminal build the script looks for an `assets/` folder in the first
three directories above the map. Use `--basepath` to name a different project
root. The default output is `workshop/maps/build/mp_mrvn_workshop-<target>/`.
Read `compile/compile.log` for compiler messages, `build.json` for warnings
and the installed level name, and `package/` for the game files. The build
folder is replaced on a rebuild. Keep hand edits in your project inputs.
[Build output reference](../respawn/RESPAWN_BUILD_MAP.md#what-it-makes)

## Install and run

Close the game. Add `--stage` to your chosen build command to install its
package into the game configured in `tools.json`. Use `--unstage` with the
same map and target when you want to remove the staged files. TFO’s shared
shader files, if installed, stay in its platform folder. For manual installs,
use the [package layouts](map-contents.md#finished-packages).

| Runtime | After staging |
| --- | --- |
| R1Delta | Launch R1Delta, then enter `map mp_mrvn_workshop` in the game console. Staging puts the add-on in `r1/addons/` and enables it in `r1/addonlist.txt`. |
| TFORevive | Launch TFORevive and load `mp_mrvn_workshop` with the game’s `map` command. Staging puts the mod in `Mods/` and enables it in `Mods/enabledmods.json`. The documented TF1-content setup uses the enabled `Titanfall1.Content.Client` and `Titanfall1.Content.Shared` mods. [TFO test setup](../respawn/RESPAWN_TF1_PHASE2.md) |
| Northstar | Launch the Northstar profile you staged into. It defaults to `R2Northstar`. For the tutorial room, enter `mp_gamemode tdm` and then `map mp_mrvn_workshop` in the console. The loose BSP in the mod makes the map discoverable. [Northstar test notes](../respawn/RESPAWN_NORTHSTAR_TEST.md) |
| R5Reloaded | Launch the Season 3 R5Reloaded runtime. To start a match, use a playlist that explicitly assigns `mp_mrvn_workshop` to the selected mode. The test harness can generate that playlist from a base playlist and launch it. [R5Reloaded test procedure](../respawn/RESPAWN_R5_HARNESS.md#start-the-controller) |
| R5Flowstate | Launch Flowstate with the installed mod enabled and select its generated playlist. For the default Workshop mod name the playlist ID is `mrvn_workshop` and the level is `mp_mrvn_workshop__workshop`. Use the `level` in `build.json` if you changed the mod name. [Flowstate package and test notes](../respawn/RESPAWN_FLOWSTATE.md#building-a-map) |

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Compiler reports a leak | A leak is an opening from the inside to the void. Follow the line shown by the build monitor to the gap. With a standalone BSP build, use **File → Pointfile** to load the compiler’s line. Check the joints and that the sealing brushes belong to the world. |
| Materials are missing in Radiant | Check **Engine Path** and the `assets/textures/` and `assets/shaders/` folders under it. Reopen the project after importing the material library. |
| Materials are checkerboards, blurred or crash the client | Check that every drawn material is in a loaded game pak or a pak you ship. For TF2 and R5Reloaded keep the generated `.stbsp` streaming data. A Flowstate material missing from all loaded paks can crash the client. |
| Map loads with no spawns or the wrong spawns | Check the spawn types, clear floor and headroom, team values and the keys for the mode you chose. Look for spawn warnings in `build.json`. |
| No soldiers or Titans | Check the build’s navigation warnings and the [navigation requirements](map-contents.md#navigation-and-visibility). |
| Map is missing from the game or staging fails | Check the target, the game folder and the enabled mod list. For Northstar check the profile. For Flowstate check the generated playlist and level name. Close the game if it has files locked. |
| Northstar drops the connection to Origin | Sign into the EA app before launching the client. |
| Build menu cannot run the packager | Run `python tools/respawn/build_map.py --check-tools` from the terminal. Check that Python is on PATH and that you extracted the complete archive. |
