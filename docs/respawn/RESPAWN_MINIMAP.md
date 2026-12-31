# Minimaps and loading screens

`tools/respawn/build_minimap.py` draws a map's minimap from its BSP and writes the files each
game loads for it. Checked in game on 26 December 2026 in Titanfall Online, Northstar and
R5Reloaded. Flowstate's HUD relief and movement were checked on 30 December
2026. Its fullscreen view is still unverified.

```
python tools/respawn/build_minimap.py maps/mp_x.bsp --output NEW_FOLDER --repak repak.exe
```

| Game | What to do |
| --- | --- |
| TF1 / TFO | nothing: `build_tf1_package.py` draws and ships it. `--no-minimap` turns it off, and your own `resource/overviews/<map>.txt` in `--assets` wins |
| TF2 | copy `resource/` to `mod/resource/`, the pak to `paks/`, and add `"<map>_minimap.rpak": "<map>"` to `paks/rpak.json` |
| Apex S3 | `stage_r5_map.py --minimap NEW_FOLDER`; `--loadscreen IMAGE` adds a loading screen |
| Flowstate | Use `build_flowstate_map.py --materials MANIFEST --minimap`. The one-step builder enables it by default with a materials manifest. Set `"minimap": false` to omit it |

Use `--image` for your own picture, `--area LEFT TOP SIZE` for its place in the world,
`--ceiling` to leave out a roof and `--models` for a folder of props to draw.

## The overview file

Every engine reads `resource/overviews/<map>.txt`, Source's old format:

- `pos_x`, `pos_y`: world position of the image's upper left (north-west) corner.
- `scale`: world units per pixel of a **1,024-pixel** image in TF1, TFO and TF2, and of a
  **4,096-pixel** image in Apex, whatever size the image really has.
- TF1 names two materials, `material` (`vgui/minimaps/<map>`) and `material_alt`
  (`vgui/minimaps/fullscreen/<map>`). Both draw `overviews/<map>.vtf`.
- TF2 and Apex name a UI image, `assets { minimap overviews\<map> }`.

North on the image is +Y. Titanfall Online's compass letters do not follow the image: it shows
"E" when a player looks along +Y and "S" along +X.

Apex's full map does not zoom out below 4,096 units, so an Apex area is at least that large.

## UI images (TF2 and Apex)

The image is a `uimg` version 10 atlas holding one image, plus its texture. The game finds the
image by the hash of its name without extension, `overviews/<map>` or
`loadscreens/<map>_widescreen`; the name of the asset itself does not matter.

RePak `adc52f7` writes the atlas size as 2x0, which gives infinite texture coordinates and draws
vertical bars. `set_atlas` corrects the size in the finished pak.

Titanfall 2's loading screens are not UI images but a texture and a `_gen` material
([RESPAWN_MINECRAFT_PORTS.md](RESPAWN_MINECRAFT_PORTS.md)); Flowstate's are `uiia` assets
([RESPAWN_FLOWSTATE.md](RESPAWN_FLOWSTATE.md#loading-screen)).

## How the picture is drawn

These rules are ours, chosen to look right; no code from the game was found for them.

- The picture is a relief of the drawn world seen from above, brighter for higher ground. Sky is
  left out.
- Only geometry connected to the spawn points counts, so a sky room or a menu stage does not
  shrink the map. The area is limited to the spawns' bounds plus 15%, or 1,500 units if larger.
- One flat roof over at least half the area, 64 units or more above the highest spawn, is left
  out. Without this Quake E1M1 was one grey plate.

On retail mp_airbase the drawn lines fall on the lines of Respawn's own image. The automatic area
is (-7058, 5353) with side 11,341; Respawn's is (-7119, 5277) with side 11,264.

`cl_leveloverview` and its size and height variables exist in TFO's and TF2's `client.dll`, so
Respawn's pictures probably started from the engine's own top view. R5Reloaded answers that it
has no such command.

## What an Apex level RPak must hold

Nothing is required: R5Reloaded loads a level with no RPak of its own. It needs one only for what
the level uses and no loaded pak has (materials, models, the minimap image). Retail mu1's pak holds
3,389 materials, 3,913 textures, 1,656 models, 535 shaders, 547 shader sets, 66 animation
sequences and 4 rigs, and one datatable, rson, `texture_anim` and UI image atlas (the overview).

R5Reloaded loads `<map>_loadscreen.rpak` by name. When staging both images,
`stage_r5_map.py` uses the automatic `<map>.rpak` slot for the minimap unless
the author supplies or lists that pak. Otherwise it lists `<map>_minimap`
in `PakList`. The [transition test](MAP_COMPATIBILITY_REVIEW_2026-12-30.md)
verified sign-on only. Fullscreen rendering still needs a visual check.
The loading screen shows the raw `#MP_...` token as the map name, because the translation files are
shared game files that a level cannot extend.

## Evidence

All under `F:/mrvn-light-ab/minimap/` on the maintainer's machine. Each game was first given a
coloured grid whose squares show where the player must be, then the relief.

| Game | Runs | Result |
| --- | --- | --- |
| TFO | `tfo-run-grid`, `tfo-run-rel` | HUD minimap has the right place, scale and rotation, looking along +Y and +X from one spot |
| Northstar | `t2hud-grid`, `t2hud-rel` | right at three positions; both zips pass `tf2_cold_load.py` (`ns-grid`, `ns-rel`) |
| Flowstate | `.local/respawn/compat31/flow-full` (31 December) | `ShowFullmap()`: the overview fills the screen and the player's arrow is in the right place |
| R5Reloaded | `r5-c`, `r5-d` | minimap, full map and loading screen are right. In the tdm test mode the script hides the minimap until `Minimap_EnableDraw_Internal()` |
| Retail TF1 image | `cmp-airbase.png` | relief lines up with Respawn's image |
