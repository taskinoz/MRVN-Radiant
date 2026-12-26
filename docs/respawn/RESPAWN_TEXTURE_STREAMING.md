# Texture streaming in Titanfall 2 and Apex Season 3

26 December 2026. How the games decide which texture mips to load, what remap writes for it, and how to
ship textures that stream.

## In short

- A texture whose large mips are in a starpak ("streamed", as nearly all retail ones are) is drawn with its small
  mips unless `<map>.stbsp` says its material is seen from where the camera is. This also applies to retail
  materials used in your own map.
- **Compiling a Titanfall 2 or Apex Season 3 map writes the file** beside the BSP. Titanfall 2 reads it from the VPK,
  R5Reloaded from the loose folder `stbsp/`. `build_map.py` and `stage_r5_map.py` put it there.
- A map compiled before this change has an empty file or none. Recompile it, or run
  `remap -game titanfall2 -fs_basepath PROJECT -stream map.bsp` (`-game apexlegends` for Apex), then package it again.
- Worldspawn `_texturestreaming "0"` turns it off.
- Static props are included when their models are in the project's `assets/models`. The log counts the ones that are
  not; their textures stay at the small mips. Apex editor copies made before 26 December 2026 lack the material GUIDs:
  convert the Cast exports again with `cast_to_obj.py`.
- Textures without a starpak (RePak `"$disableStreaming": true`) are always complete and need none of this.

## What the game reads

Read from `materialsystem_dx11.dll` (sha256 `1afffb8dfe2a97a00ca3c5a68ca5277249176c2fd51ee7c5ad70f6eb699a6050`):

| RVA | What |
| --- | --- |
| `0x9d250` | loads the file (`StreamDB_Init`) |
| `0x9d100` | takes the camera |
| `0x9b390`, `0x9b488` | finds the page, walks to the cell |
| `0x9b540`-`0x9b89b` | reads the cell's records |
| `0x9c983` | gives each mip its priority |

The file is version 8.0, little-endian:

| Offset | Content |
| --- | --- |
| 0 | magic `0xCB00CBB5`, u16 8, u16 0 |
| 8 | i32 first cell x, first cell y, width, height, page size (4), all in cells |
| 28 | f32 cell size x and y: 128 units |
| 168 | six (u64 offset, u64 count): names, materials, VTFs, VMTs, pages, records |
| 392 | the blocks |

- **Material, 24 bytes:** u32 name offset, u32 0, u64 GUID, u64 0. The GUID is the RPak asset's:
  `material/<name>_wld.rpak` for the world, `_fix` for static props.
- **Page, 24 bytes:** u64 offset, u32 size, f32 scale, i16 x0, y0, x1, y1. Each covers 4x4 cells.
- **Cell:** u16 count, then that many records of u16 material (10 bits) and bin (6 bits), and u16 coverage. Coverage
  times the page's scale is the share of the view. Retail has at most 512 records in a cell, largest first.

A record asks for

```
mip = bin + stream_bsp_bucket_bias (-0.5) + log2(texture width) + log2(256 tan(fov / 2) / (4096 view width))
```

so a bin is log2 of the texture repeats per pixel, seen at 256 pixels and 90 degrees, plus 12. There is no height in
the grid: a cell holds the records of everything above and below.

### Apex Season 3

The client (`r5apex.exe` of R5Reloaded, sha256 `3d0c8e3fd688f09b7e31466de515ed03a4215696256947c9f429b31bfdc59a45`) has the
same code: `StreamDB_Init` is at RVA `0x3e8d70`, the camera at `0x3e0e00`, the readers at `0x3eb4f0` and `0x3eb8d0`.

- It opens the loose file `stbsp/<level>.stbsp` in the game folder and takes versions 8.0 and 8.1.
- `"StreamDB" "<name>"` in the level's settings (`.kv`) names another level's file. Without either, streamed textures stay
  at their small mips.
- 8.1 has 12 bits for the material and 4 for the bin, so up to 4096 materials and bins 0 to 15. The formula is the same.
- The second word of a material record is `0x7FFFFFFF` in retail files. Written the same, not decoded.
- World GUIDs are of `material/<name>_wldc.rpak`; a prop's are of its own material, `material/<name>_rgdp.rpak` in most
  models. RSX Cast exports hold the GUID as the material's hash, and `cast_to_obj.py` writes it into the editor copy
  (`usemtl NAME@GUID`).

`stream_overlay 1` with `stream_overlay_mode` (`tex`, `mtl`, `bsp`, `short`) shows the state in game.

## What remap writes

`tools/remap/source/respawn/stream_coverage.h` (records) and `streaming.cpp` (files and props). For each cell it stands 60 units above every floor (and halfway up
tall spaces), looks in all directions with rays, and keeps the largest coverage of each material and bin. Sky shows the
3D sky room. Translucent and alpha-tested surfaces are counted and seen through. A cell with no floor takes the nearest
cell's records, up to 8 cells away.

Respawn's own tool (`rstream`, named in the game's strings) is not in the game. **Fitted to retail files:** rounding
to the nearest bin. **This project's own:** the viewpoints and the number of rays.

### Against retail

Materials are complete: every material in retail's file is in ours, on both maps that were compared with props
(Stacks 81, Kodai 368). A few GUIDs differ, on materials with other asset types (screens, edge detection).

| Map | World materials: median bin difference | Props |
| --- | --- | --- |
| Stacks (with props) | -0.15 | -0.31 |
| Kodai (with props) | 0.23 | -0.02 |
| Firing Range (Apex Season 3, with props) | -0.36 | -0.31 |
| Coliseum, Drydock, Glitch (world only) | 0.01, 0.17, 0.12 | |

In the Firing Range all 17 wall materials and 90 of 94 prop materials of retail's file are found.

3 to 6% of retail's coverage is of materials that ours does not see from the same cell. Our coverage per material is
smaller (median 0.3 to 0.7 of retail's), because retail measures other views; the game only ranks by it.

Up to about 20,000 cells every cube face gets 16x16 rays; larger maps get fewer, down to 6x6, so that the total stays near
200 million. Stacks takes 5 s, Kodai 29 s and the Firing Range 31 s.

### In game

Northstar, a room with a 2048-pixel streamed texture that has one colour per mip, next to the same texture resident:

- without a file, or with one that has no records, the streamed wall stays at the 256-pixel mip;
- with remap's file it shows the same mips as the resident one, down to mip 0;
- a retail wall material (`colony_concrete_panel_b`) and a retail prop (an Angel City banner) are visibly sharper with
  their records, the banner the same as with records for everything everywhere.

R5Reloaded, a room with 12 retail wall materials and 48 retail props, compiled once and staged with and without the file:
with it every panel is clearly sharper and so are the props that show detail; no crash in either.

Evidence on the maintainer's machine: `F:/mrvn-light-ab/tf224/` (`s1.png`, `s2c.png`, `s3c.png`, `s4.png`, `cmp3.py`) and
`F:/mrvn-light-ab/apex20/` (`lit.png`, `lit2.png`, `shots/`, `cmpa.py`).

## Shipping textures that stream

RePak (`adc52f7`) puts mips above 64 KiB in a starpak:

1. Leave `$disableStreaming` out of the texture's entry.
2. Add `"streamFileMandatory": "<map>.starpak"` to the pak's JSON. The name must not begin with `paks/`.
3. Put the `.starpak` in the mod's `paks/` folder beside `<map>_patch.rpak`. Northstar finds it from the pak's header.

Streaming is worth it for big texture sets: only the resident mips are loaded with the pak. For a few megabytes of
BC1, resident textures are simpler.

## Limits

- At most 1024 materials (4096 in Apex). World materials come first; props past that get no records.
- Dynamic and script-made props, characters and weapons get no records. How the game picks
  their mips was not read.
- Flowstate (Season 30) has a different format, which remap does not write.
