# Retail materials and models in the editor

`tools/respawn/asset_library.py` fills a project's `assets/` folder from your own copy of the game, so the
editor's texture and model browsers show retail materials and models by name.

```
python tools/respawn/asset_library.py --game titanfall1  --install D:/Games/Titanfall   --level mp_angel_city --output PROJECT/assets
python tools/respawn/asset_library.py --game titanfall2  --install C:/Games/Titanfall2  --level mp_lf_stacks  --output PROJECT/assets
python tools/respawn/asset_library.py --game titanfall2  --install C:/Games/Titanfall2  --level common        --output PROJECT/assets
python tools/respawn/asset_library.py --game apexlegends --install R5Reloaded --level mp_rr_canyonlands_staging --output PROJECT/assets
```

- Apex: run `--level common` once before a level. Models of a level also use the materials every level shares.
- `--list` shows the levels. `--only "world/concrete/*"` (repeatable) limits what is written; another run adds to it.
- `--remove --level LEVEL --output PROJECT/assets` deletes what was written for a level. Your own files are never
  replaced or deleted. `retail_LEVEL.json` lists the files.
- Restart the editor, or refresh its shaders and models, after a run.
- **Do not publish the files.** They are the game's. A map stores only names, and the packagers do not ship these.

Set the editor's engine path to the project folder, the one that holds `assets/`. Editor builds from 26 December 2026
look there, as remap does. Older ones looked only in a folder named after the game (`PROJECT/Titanfall2/`).

## What works in a map

| Game | Materials | Models |
| --- | --- | --- |
| Titanfall 1, Titanfall Online | of any level | of any level. Titanfall 1's files also serve Titanfall Online |
| Titanfall 2 | of one level: give it as `level_pak` in the [map's settings](RESPAWN_BUILD_MAP.md) | `--level common` only. The game does not mount another map's VPK; `--level-models` writes those anyway |
| Apex Season 3 | of the levels in `paks` | the same |

Titans, characters and weapons are left out, and so are tool textures, which the editor has.

## What it writes

| | |
| --- | --- |
| `textures/NAME.jpg` | Colour image with the material's real size, since the editor scales a texture by its image, but no more detail than 1024 pixels. PNG for a cut-out |
| `shaders/retail_LEVEL.shader` | `$surfaceprop`, `$compileflag trans` for glass, `alphashadow` for cut-outs |
| `models/*.mdl` with `.vvd`, `.dx11.vtx`, `.phy` | Titanfall: the files themselves, which editor and compiler read |
| `models/mdl/*.obj` | Apex: a copy of each `.rmdl`, whose materials carry their GUID. Pick this in the browser; remap writes `mdl/*.rmdl` into the map, for props and for any other entity's `model` |
| `models/*.jpg`, `world/*.jpg` | Colour images of the models, 512 pixels at most |

Which materials are glass or cut out comes from the VMT (`$translucent`, `$alphatest`) or from the RPak material's
glue flags (0x02, 0x10); material types `wld*` are for brushes and the others for models.

## Tools

- `tf2vpk` for VPKs. R1Delta repacks Titanfall 1's: that needs the build with `tools/respawn/tf2vpk/r1delta.patch`.
- [RSX](RESPAWN_FLOWSTATE.md#rsx) for RPaks, with `tools/respawn/rsx/rsx-cli.patch`. Without the patch there are no
  surface types or glass, and most of R5Reloaded's images are noise, because its install lacks the optional starpaks.

A level takes 10 to 40 seconds.

## Checked, 26 December 2026

A test map with a panel of each material and a row of props, built from the library alone:

| | Written | In game | In the editor |
| --- | --- | --- | --- |
| Titanfall 1, mp_angel_city | 413 materials, 772 models, 35 s | Titanfall Online: 16 materials and the props draw | Brushes, textures and textured props; one lamp texture missing |
| Titanfall 2, mp_lf_stacks and common | 32 materials; 270 models, 30 s | Northstar: materials and props draw, no error | Brushes, textures and textured props |
| Apex, mp_rr_canyonlands_staging | 18 materials, 141 models, 16 s | R5Reloaded: materials and props draw, one fault below | Brushes, textures and textured props (editor build 3d99f14) |

**Known fault:** `world/thunderdome/thunderdome_fence_tiling_01_opa` glows white on a brush of our map in R5Reloaded. Its
mesh flags and vertex format are the ones the retail Firing Range has, so the cause is elsewhere and not
known. The other cut-out tried, `metal_floor_holes_02`, draws correctly. Look at a cut-out in game before using it widely.
