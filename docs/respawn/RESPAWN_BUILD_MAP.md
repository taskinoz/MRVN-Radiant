# Building a map with one command

`tools/respawn/build_map.py` compiles a map, bakes its light, checks the result, packages it for one
game and, if you ask, puts it in that game. The editor's **Build** menu has the same action.

```powershell
python tools/respawn/build_map.py project/maps/mp_example.map --target northstar
python tools/respawn/build_map.py project/maps/mp_example.map --target northstar --stage
python tools/respawn/build_map.py project/maps/mp_example.map --target northstar --unstage
python tools/respawn/build_map.py --check-tools
```

Targets are `r1delta`, `tfo`, `northstar`, `r5reloaded` and `flowstate`.

## Before the first build

1. Install Python 3.10 or later and its two packages: `python -m pip install numpy pillow`.
2. Run `--check-tools`. It prints where it looks for `tools.json` and what it found.
3. Write `tools.json` there, naming your games and any tool it did not find:

```json
{
 "games": {"northstar": "C:/Games/Titanfall2", "r1delta": "D:/Games/Titanfall"},
 "rsx": "C:/tools/rsx/rsx_nogui.exe",
 "repak": "C:/tools/repak.exe",
 "tf2vpk": "C:/tools/tf2vpk.exe",
 "navbake": "C:/tools/navbake"
}
```

`tools.json` is in `%APPDATA%/MRVN-Radiant/`; `MRVN_TOOLS` or `--tools` names another file. Without a tool its
step is skipped with a warning, and the build still finishes:

| Tool | Without it |
| --- | --- |
| `navbake` (the `r2navbake`/`r5navbake` libraries) | no navmesh, so no Titans or soldiers (TF2, Apex) |
| `repak` | no minimap (TF2, Apex) and no loading screen (R5Reloaded) |
| `rsx` and the selected game folder | Northstar and R5Reloaded warn when the asset inventory is unavailable. Strict builds stop |
| `games.r1delta` or `games.tfo` | Only the selected target's VPK directory is used. A TFO install with only Data/*.pkg leaves retail assets unverified |
| `traverse_profile` (JSON from `tf1_traverse_profile.py`) | TF1 soldiers and spectres don't use `traverse` entities |
| `flight_profile` (JSON from `tf1_flight_profile.py`) | TF1 dropships that look for a path by node don't find one |

## In the editor

**Build and package for ...** builds; **Build and put in ...** also stages the mod. The compile output and the
script's messages appear in the editor's console, errors in red. `python` must be on `PATH`.

The menu offers the targets of the game chosen in the editor. For R1Delta choose **Titanfall 1 (R1Delta)**, for
Titanfall Online choose **Titanfall Online**; both open the same maps.

If you changed the build menu before, the editor keeps your own copy and does not show the new entries. Copy them
from the gamepack's `default_build_menu.xml`.

## The map's settings

`mp_example.build.json` beside the map. Every key is optional, and an unknown key is an error.

| Key | Meaning |
| --- | --- |
| `name`, `version` | Mod name `Author.MapName` and version `1.0.0` (default `MRVN.<Map>`, `0.0.1`) |
| `title`, `description` | Name shown in game, and the mod's description. For R5Reloaded the name is a small text mod in `platform/mods/<map>` (the 2.8 MB `gamesdk.dll` used here) and `mods/<map>` (newer SDK builds; not checked in game) |
| `basepath` | Folder that holds `assets/` (default: the nearest one above the map) |
| `remap_args` | More options for remap |
| `allow_leak` | A leak is a warning, not an error |
| `strict` | Stop on missing assets or discarded collision bevels. Flowstate requires a materials manifest and checks world materials in the client pak and model GUIDs in both paks |
| `required_hulls` | Navmesh hull names that must bake successfully on Northstar or Apex, for example `["small","large"]`. Other failed hulls produce warnings |
| `minimap` | Flowstate draws the HUD map when materials are configured. Set this to false to omit it. Explicit true requires materials |
| `irradiance_volume` | Flowstate: true adds the volume of baked light for models (27 MiB). The client skips it at its default settings, and models use the light probes either way ([notes](RESPAWN_FLOWSTATE.md#irradiance-volume-and-terrain-27-december-2026)) |
| `play_area` | R5Reloaded: `"minX minY minZ maxX maxY maxZ"`. A player outside is put back at the first spawn. Without it the whole world counts, sky rooms and menu stages included |
| `ship` | Folder with your own files to add: materials, paks, scripts. A file you ship is not generated |
| `asset_source` | TF1: folder to look for the map's own materials and models in |
| `models` | Folders with collision of the map's props, for the navmesh and minimap |
| `level_pak` | TF2: retail map whose paks to load (default `mp_coliseum`) |
| `dependencies` | Thunderstore dependencies for Northstar and Flowstate |
| `profile` | Northstar profile to stage in (default `R2Northstar`) |
| `paks` | R5Reloaded: more retail paks to load, such as the level whose materials you use. The scripts' own are always there |
| `loadscreen` | Apex: a 16:9 loading screen image |
| `materials` | Apex: a manifest of your own materials, the same for `r5reloaded` ([notes](RESPAWN_APEX_MATERIALS.md)) and `flowstate` (`flowstate_materials.py`) |
| `own_models` | Apex, both targets: folders with your own compiled models (`mdl/*.rmdl`, `.vg`, `.phy`; with bones also `.rrig`, `.assetset`, `.seqN.rseq`) to pack |
| `stream` | R5Reloaded: `true` puts large mips of your textures in a starpak |
| `targets` | Settings for one target, such as `{"tfo": {"strict": true}}` |

Check `build.json` for `validation` (warnings, unchecked records and the TF2
all-visible index estimate), `navigation` (hulls and failures) and
`inventory_source` (TF1 VPK directory). On R5Reloaded the verifier reads the
new package's level settings and paks before installation. Keep the game
directory configured for the retail paks it references.

The generated Northstar script uses the default dropship introduction only
with at least two dropship starts on each team. A custom script in `ship`
still takes precedence. Test spawn clearance with the intended player count.

## What it makes

`build/<map>-<target>/` beside the map:

- `compile/`: the BSP, its entity files and `compile.log`.
- `package/`: the mod. For Northstar also a zip in Thunderstore's layout, to which you add `icon.png` and `README.md`.
- `build.json`: the command, the hashes of the inputs, tools and packaged files, each step's time and the warnings.
  A failed build has `"state": "failed"` and the error.

Building the same map again gives the same files, except for the compile time, which remap writes behind the BSP
header and RePak into its paks. So a BSP's hash changes with every build although its lumps do not.

The build stops on a leak (a player spawn that sees out of the world; the log gives the hole's position, and the
`.lin` file beside the map shows the way there in the editor), a compile error or a BSP that fails `validate_records.py`. Missing spawns are warnings, and so is
what `check_map.py` finds: a view past the edge of the map, spawn points in walls or over nothing, a missing sky camera, a sun from below.
For Northstar it writes the level script from the map's entities: no dropship intro without dropship points, no
evacuation without its points, no Titans without a Titan navmesh and spawn.

`--stage` only replaces a mod that an earlier `--stage` put there, and adds it to the game's mod list
(`addonlist.txt`, `enabledmods.json` or `mods.vdf`). `--unstage` undoes both. Close the game first. TFO loads a map's
own shaders only from its platform folder: they are copied there, never over a different file, and `--unstage`
leaves them.

## Limits

- No Titanfall 2 loading screen from an image: ship `paks/<map>_loadscreen.rpak`, or the retail one is shown.
- Materials for TF2 and Apex must be in a pak you ship or in a retail one that is loaded.
- Flowstate needs `materials` in practice: the client crashes on a material that no loaded pak has.
- R5Reloaded levels must be named `mp_mrvn_*`.

## Checks

26 December 2026, on two small test maps and an Apex one (`F:/mrvn-light-ab/bm/`):

- All five targets build from the release layout (`install/` with `tools/`). The Northstar build was also started
  from the editor's menu (`ed3.png`).
- Staging and unstaging in the real R1Delta, TFO and R5Reloaded installs and a Northstar profile left every other
  file as it was (`stagetest.py`). For Flowstate it was done in an isolated copy of the game. Flowstate
  refuses a mod with a file outside its namespace, so the script's marker there is `<mod id>__build.json`.
- The Northstar zip passed `tf2_cold_load.py` (`cold1/cold_load.json`). The TFO package loaded and drew with
  correct traces (`tfo1/`). The staged R5Reloaded level loaded, with the same traces on server and client
  (`r5run.py`).
- One room built for all five targets passed the same 14 line and hull checks in all five games
  (`F:/mrvn-light-ab/all02/`). For Flowstate and R5Reloaded that was the staged mod.
