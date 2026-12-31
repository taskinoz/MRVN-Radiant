# Compiling with remap

remap takes an editable `.map` and writes the game-ready geometry, collision,
entities and lighting described in [Map formats](map-formats.md). Run it from
your project folder with the executable on your path. On Windows you can also
invoke it by its full path.

```sh
remap -game titanfallonline -fs_basepath . maps/mp_example.map
remap -game titanfall2 -fs_basepath . maps/mp_example.map
remap -game apexlegends -fs_basepath . maps/mp_example.map
```

Use `titanfallonline` for R1Delta and Titanfall Online, `titanfall2` for
Northstar, and `apexlegends` for R5Reloaded and the input to the Flowstate
packager. Pick one command per build. Each command here writes
`maps/mp_example.bsp`, so use separate project folders or output names when
keeping several builds. The compile mode is the default. Use `remap -help`
to list modes and `-v` to see verbose messages during a compile.
See [the game definitions](../../tools/remap/source/games.cpp) and
[command dispatch](../../tools/remap/source/main.cpp).

## Asset lookup

With `-fs_basepath .`, the project asset directory is `./assets`. Pass the
parent of `assets` to `-fs_basepath`. Keep the relative names that the map
and shader scripts use.

```text
project/
  maps/mp_example.map
  assets/
    shaders/example.shader
    textures/example/
    models/example/
```

In the asset directory, remap reads the `.shader` files named in
`shaders/shaderlist.txt`. If the list is absent, it searches the shader
directory for all `.shader` files. Provide loose editor assets under
`assets/textures` and `assets/models` as needed. remap's file search does not
mount the game's VPKs or RPaks. The packaged game material and the compiler
shader script have separate jobs. The material supplies the game's appearance.
The script supplies the conventions and flags remap needs to build the map.
See [path setup](../../tools/remap/source/path_init.cpp),
[shader loading](../../tools/remap/source/shaders.cpp) and
[editor asset libraries](../respawn/RESPAWN_ASSET_LIBRARY.md).

### Shader keys

| Key | What remap does with it |
| --- | --- |
| `$shadertype` | Selects a preset that can set surface, contents and compile flags. For example, `LitBumpGeneric` selects the bump-lit mesh format. |
| `$surfaceflag` | Sets a surface flag on the rendered geometry. For example, `sky` sets the sky surface flag. |
| `$compileflag` | Changes how remap processes the surface. For example, `nodraw` hides it from the rendered mesh and `trans` marks it as translucent for compilation. For Apex, `noshadow` draws the surface but lets sun and sky light through, for a sky dome. |
| `$contentflag` | Changes what collision queries see. For example, `playerclip` sets player-clip contents and clears ordinary solid contents. |
| `$surfaceprop` | Names a physical surface such as `concrete`. Apex writes the property in its collision data. Titanfall 1's physics writer can use the shader value to override the VMT. |

For an invisible player barrier, put the following in
`assets/shaders/example.shader` and apply `textures/example/pilotclip` to all
sides of a brush.

```text
textures/example/pilotclip
{
    $compileflag nodraw
    $contentflag playerclip
}
```

Replace old `surfaceparm` directives with the corresponding shader keys.
remap warns about `surfaceparm` and ignores its value.
See [the shader parser](../../tools/remap/source/shaders.cpp) and
[the available flags by game](../../tools/remap/source/games.cpp).

## Compile stages

Every target initializes asset paths, parses compiler options, loads shader
definitions and reads the map. It then dispatches to the selected game's
compiler. Geometry, visibility and lighting are part of that normal compile.

### Titanfall 1 and Titanfall 2

1. Initialize static-prop records and lighting setup. Titanfall 2 first expands
   menu prefabs. If the map can use multiple visibility cells, prepare their
   boundaries so the world faces can be split before meshing.
2. Build render meshes and collision for the world and brush models. Collect
   light and cubemap entities during the same pass. Emit occluders and route
   entities to their partitions. After this pass, add static prop records.
3. Finish the entity partition list, build the visibility reference tree and
   emit level information. Titanfall 1 also supplies a spectator camera at an
   existing spawn if the map needs one, before finishing entity partitions.
4. With light entities present, run the shared Titanfall lighting bake. It
   writes lightmaps, probes and reflection textures. Titanfall 1 converts the
   results to its format when writing the BSP. Titanfall 2 has a separate cubemap
   path for maps with no lighting bake.
5. Fill compatibility records and emit the final cells and portals. Titanfall 1
   finishes physics before emitting visibility and assigns water cells afterward.
6. Write the BSP and entity files, then generate texture streaming data for
   Titanfall 2.

[Titanfall 1 compile source](../../tools/remap/source/titanfall/titanfall.cpp) ·
[Titanfall 2 compile source](../../tools/remap/source/titanfall2/titanfall2.cpp)

### Apex Legends Season 3

1. Add static prop records. Prepare visibility cell boundaries for the mesh pass.
2. Lay out lightmap charts, build render meshes and collision trees, and emit the
   world and brush models. Route entities during the model pass.
3. Rebuild the world mesh working set for visibility and lighting. Build the
   visibility reference tree and try to emit the final multicell data. The
   single-cell path builds the reference tree data here and writes its cell
   and portals near the end.
4. Finish entity partitions. Emit level information, world lights, cubemap
   placements and shadow data. Build lighting occluders and try to initialize
   GPU ray tracing when the bake needs it.
5. Bake surface lightmaps and realtime-light data. Generate light probes and
   reflection textures, and add generated probe entities to the BSP.
6. Finish the single-cell data if needed. Write the BSP and entity files, then
   generate texture streaming data.

[Apex compile source](../../tools/remap/source/apex_legends/apex_legends_bsp.cpp)

## Lighting and worldspawn settings

A **bake** calculates lighting during compilation. Each lightmapped surface gets
a chart, a rectangle in a larger texture called a lightmap page. A **luxel** is
one sample in that texture. The baker samples lights and geometry to calculate
shadows and the light that bounces between surfaces. Light probes sample the
lighting in space for models. Cubemaps supply reflections. Start with a
`light_environment` for sun and sky, and place `light` or `light_spot`
entities for local lighting.

Set these keys on `worldspawn`, the entity that holds the world brushes and
map-wide settings.

| Key | Behavior |
| --- | --- |
| `_viewportals` | By default, remap tries to build visibility cells from structural brushes. Use `"0"` to keep one cell or `"1"` to require the multicell path. An automatic build can fall back to one cell if there are no suitable brushes or the cell builder hits a supported limit. |
| `_remap_luxelsize` | Positive world units per luxel. The default is 16. Larger values use fewer samples and give coarser lighting. |
| `_remap_lightmap_pagesize` | Titanfall 1 and 2 use square pages with a default size of 1024 texels and cap this override at 4096. The Apex packer uses 1024 × 1024 pages and trims unused rows. |
| `_bouncescale` | Scales indirect light from bounces. The default is 1. Use `"0"` to turn off bounced light. |
| `_bounces` | Caps diffuse bounce iterations. The default cap is 100. A value of `"1"` requests one bounce when bounce lighting is enabled. |
| `_texturestreaming` | Use `"0"` to skip automatic `.stbsp` generation for Titanfall 2 or Apex. |

For example, use `"_remap_luxelsize" "32"` on a large map to sample every
32 world units before any per-surface adjustments. Check the resulting lightmap
page count in the log. See [visibility settings](../respawn/RESPAWN_TRICOLL_PORTALS.md),
[lighting notes](../respawn/RESPAWN_LIGHTING.md) and
[shared defaults](../../tools/remap/source/bspfile_shared.h).

## Outputs and the compile log

Keep the `.bsp` and its matching `.ent` files. For Titanfall 2 and Apex,
remap also writes a `.stbsp` beside the BSP when it has streaming data. Use
the same base path to regenerate streaming data for an existing BSP, so remap
can find the model assets.

```sh
remap -game titanfall2 -fs_basepath . -stream maps/mp_example.bsp
python tools/respawn/validate_records.py maps/mp_example.bsp
```

Run the validator from the repository root and adjust the BSP path to match
your project. Use the packaging tools for navmeshes and AIN graphs, game
materials, VPKs and RPaks, including the Flowstate client conversion.
See [the full build pipeline](../respawn/RESPAWN_BUILD_MAP.md).

Check the compiler exit status and read warnings alongside the output counts.
A file can be written even when a warning needs attention.

| Message or symptom | What to check |
| --- | --- |
| `A player spawn sees out of the world` | Load the generated `.lin` point file in the editor. Follow it from a spawn to the gap and seal the map with structural brushes. The cell builder runs this leak check. |
| `one visibility cell` | Read the reason in the log. Check that solid, opaque structural brushes separate the playable areas. Detail brushes leave those areas connected for visibility. |
| `Failed to load model` | Check the model path in the entity and supply its editor copy under the configured asset root. |
| `Unknown compileflag` or another unknown shader flag | Check the spelling and use a flag from the selected game's table. |
| `Lightmap packing failed` in Titanfall | Check the error detail and the largest lightmapped surfaces. Increase the page size or use a coarser luxel size if charts cannot fit. |
| `Surface too large for lightmap` in Apex | Check the surface size and luxel density. Use a larger `_remap_luxelsize` or divide the surface where practical. |
| `No texture streaming data` or missing-model counts during streaming | Check the BSP and the model assets. Materials on missing models get no streaming records. |

[Compiler pitfalls](../respawn/RESPAWN_PITFALLS.md) ·
[Record validator](../../tools/respawn/validate_records.py)

## Build remap from source

Run these commands at the repository root. The CMake options below build
the compiler without requiring the editor or Qt.

### Windows

Use a Visual Studio 2022 x64 developer shell with the C++ tools, CMake and Ninja
available. Download and extract `windeps.7z` into the repository root to create
`windeps/`. If Windows needs the runtime DLLs to launch remap, extract the
matching `install.7z` there as well. The archives are listed in
[MRVN-WinDeps v0.2](https://github.com/MRVN-Radiant/MRVN-WinDeps/releases/tag/v0.2)
and the steps match the [Windows CI dependencies](../../.github/workflows/build.yml).

```powershell
cmake -S . -B build-remap -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_RADIANT=OFF -DBUILD_PLUGINS=OFF
cmake --build build-remap --target remap
.\install\remap.exe -help
```

### Linux

Install CMake, a C++17 compiler, Make, pkg-config and the development
libraries. For Debian or Ubuntu, use the following.

```sh
sudo apt-get install build-essential cmake pkg-config libglib2.0-dev libpng-dev libxml2-dev zlib1g-dev libjpeg-dev
cmake -S . -B build-remap -G "Unix Makefiles" -DCMAKE_BUILD_TYPE=Release -DBUILD_RADIANT=OFF -DBUILD_PLUGINS=OFF
cmake --build build-remap --target remap
./install/remap -help
```

[Root build configuration](../../CMakeLists.txt) ·
[remap target](../../tools/remap/CMakeLists.txt)
