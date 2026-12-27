# Your own materials, textures and models in Apex Season 3

26 December 2026. `tools/respawn/apex_materials.py` writes an RPak for R5Reloaded from DDS files and compiled models.

## Use

1. Convert the textures to DDS with mips:
   `texconv -f BC7_UNORM_SRGB -m 0 brick_col.png` (albedo, spec, emissive), `-f BC5_UNORM` (normal), `-f BC4_UNORM`
   (gloss, ambient occlusion, cavity). Sizes are multiples of 4, at most 4096.
2. Describe the materials in `materials.json`. Paths are relative to that file:

   ```json
   {
     "world/mymap/brick": {"albedo": "brick_col.dds", "normal": "brick_nml.dds", "gloss": "brick_gls.dds",
                           "spec": "brick_spc.dds", "surface": "concrete"},
     "world/mymap/fence": {"albedo": "fence.dds", "kind": "masked", "two_sided": true, "surface": "metalgrate"},
     "world/mymap/pane": {"albedo": "pane.dds", "kind": "translucent", "surface": "glass"},
     "world/mymap/lamp": {"albedo": "lamp.dds", "kind": "unlit", "intensity": 2},
     "world/mymap/sign": {"albedo": "sign.dds", "emissive": "sign_glow.dds", "emissive_intensity": 1.5},
     "models/mymap/crate": {"albedo": "crate.dds", "model": true, "surface": "wood"}
   }
   ```

3. Name it in `<map>.build.json` and run `build_map.py MAP --target r5reloaded`:

   ```json
   {"materials": "materials.json", "own_models": ["models"], "stream": true}
   ```

   Without `build_map.py`: run `apex_materials.py`, then `stage_r5_map.py --own-pak <map>_materials.rpak`.

It is the manifest of `flowstate_materials.py`, so a map can use one file for both games. Season 3's model materials are opaque only; Season 30 also takes masked and translucent ones.
The editor needs its own copies: `assets/textures/<name>.png` and a shader with the compile flags (`$compileflag trans`
for glass, `$contentflag grate` for a fence).

**Models:** compile with `r5studiomdl --target s3 --material-type NAME=rgdp --material-guid NAME=GUID`,
where GUID is `string_to_guid("material/NAME_rgdp.rpak")` from `build_flowstate_map.py`, and put the `.rmdl`, `.vg` and `.phy`
under `<folder>/mdl/`. Use `own_models` only for models you made. `models` is for collision taken from the game and is
never packed. The shaders read positions on a grid of 1/1024 inch; the tool rounds them for models that use a
material of the manifest (`--packed-positions` does the same but refuses vertices off the grid, which is most models). For a
model with bones use `--external-assets`, type `sknp`, `material/NAME_sknp.rpak` and `"model": "animated"`
([notes](RESPAWN_FLOWSTATE.md#animated-models-27-december-2026)). An OBJ copy in `assets/models/mdl/` places the prop in remap, as for retail props.

**Streaming:** with `stream` mips above 64 KiB go to `<map>_materials.starpak` and are loaded where remap's
[`stbsp` file](RESPAWN_TEXTURE_STREAMING.md) says the material is seen. Without it everything stays in memory, which is
simpler for a few megabytes.

## How it draws

The materials name shader sets of `mp_rr_desertlands_64k_x_64k.rpak` (World's Edge) by GUID, so the level loads that pak; the
stage tool adds it to the `PakList`. The pak itself holds nothing from the game. Values were read from that pak's materials:

| Kind | Shader set, map | Shader set, model | Retail example |
| --- | --- | --- | --- |
| opaque | `4b0f3b4cbd009096` | `36627716165fc7da` | `world/dev/dev_gray_512` |
| opaque with ao | `94ab808cfb7edf5c` | `75ab3c79b6cb8ee8` | `beacon_concrete_plates_02` |
| opaque with ao and cavity | `5265ab7b421d61b1` | `5af500f3c9c15e2c` | `drain_grate_wall_clean_01` |
| opaque with emissive | `3df3a4b5c11c9b2d` | `2a2db3a47af9b3d5` | `dev_white_light` |
| masked | `fc2837c74bbf8e0f`, depth `20fb93c83343ae5c`, VSM `dd56d96d16400c93` | none | `metal_floor_holes_02` |
| translucent | `95d38fbf7c157c89` | none | `ts_window01_dark` |
| unlit | `4bb66e658c241d1b` | none | `toolsblack` |

- Texture slots: 0 albedo, 1 normal, 2 gloss, 3 spec, 4 emissive, 5 ambient occlusion, 6 cavity.
- Skinned materials use set `0x1d9fff314e152725` of `common.rpak`, which reads albedo to spec, occlusion and cavity. World's Edge
  materials also name `0xc5f15ca4785bb3c5`, which is in neither that pak nor `common.rpak`; a model with it was not drawn at all.
  No neutral occlusion or cavity texture was found in the game, so the tool writes a white one; with a missing texture the load timed out.
- An opaque or masked material has a second one, `_colpass`, with depth state 5 in place of 0x17.
- The constant buffer is 544 bytes: Season 30's up to offset 528, then `10.0`. The emissive scale is at 372, the tint at
  356, the alpha test at 188.
- Solid materials use the game's depth materials `code_private/depth_*`. RePak must get them as GUIDs: it looks for a named
  one in the source folder and stops.
- RePak sorts mips above 1 MiB into a second, optional starpak and stops without one. The tool writes each texture's
  `streamLayout` so that one starpak holds all.

## Checked in R5Reloaded

A room with a brick wall (normal, gloss, spec), the same with ambient occlusion, a sign, a lamp, a 2048-pixel page of text, a
fence, a glass pane and two crates of our own model. Built with `build_map.py`, streamed:

- `r5_dependencies.py --strict` finds nothing missing;
- every surface draws, without a checkerboard; the text is sharp up close, so mip 0 streams in;
- the level loads, then the retail Firing Range, then the level again in one session.

Evidence on the maintainer's machine: `F:/mrvn-light-ab/apex20/own/` (`mkown.py`, `shoot3.py`, `a.png`, `b.png`).

## Limits

- Model materials can only be opaque.
- No map shader set reads emissive and ambient occlusion together; the occlusion is left out. A cavity map needs an
  ambient occlusion map.
- No blended (two-layer) materials, vertex colours or animated textures.
