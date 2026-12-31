# R5Flowstate map format (1 December 2026)

What an R5Flowstate map is made of, read from `mp_rr_canyonlands_staging_mu1` and the
`DevBox` custom map mod with RSX 2.4.1, and how to package one compiled with MRVN.

## Building a map

```
remap -game apexlegends -bsp maps/box.map
python tools/respawn/build_navmesh.py --bsp maps/box.bsp --tools BUILD/Release --output maps/navmesh
python tools/respawn/build_flowstate_map.py --bsp maps/box.bsp --mod-id Author.MyMap --name box \
    --materials materials.json --output NEW_DIRECTORY
```

Copy the mod folder into Flowstate's `mods/` and list its id in `mods.vdf`. The map is
`mp_<author>_<mod>__<name>` and its playlist `<author>_<mod>`.

- **Materials** come from `--materials`, a `flowstate_materials.py` manifest with an entry
  for every material the map draws ([below](#materials)). The result holds no retail data.
  For local tests `--map-rpak` copies an installed retail map's pak into the mod instead:
  name its materials in the `.map` (RSX lists them; `world/dev/dev_white_512_wldc` is
  `world/dev/dev_white_512`) and do not distribute it. Without a pak the client crashes.
- **Sky:** put a closed room with a `sky_camera` outside the map
  (`apex_native_regression.sky_backdrop`). Without it sky pixels keep an old frame.
  Retail's sky meshes (flags 0x404) were tried too and changed nothing.
- Flowstate refuses a mod that ships files outside its own id, such as another map's
  starpak.

## In-game results

A walled yard compiled by remap, one map, harness `ARES flowstate_harness.py` in an
isolated copy (`.local/respawn/flowstate-map`: `fixture.py`, `checks.py`).

| Check | Result |
| --- | --- |
| Dedicated server loads the v47 BSP from the mod | yes; player spawns on the floor |
| Line and hull traces (7) | all at the authored planes |
| Navmesh queries (5) | right, including null inside a solid block |
| Prowler sent past a wall | walks to the gap (run ended there) |
| Client loads the v52 BSP | yes, with DevBox's and with Firing Range's materials |
| Lightmaps, sun shadows, textures, normal maps, sun highlight | visible in screenshots |
| Server pak with no assets | accepted |
| Masked, translucent and unlit materials of our own; their shadows | correct (`kinds.png`, 1 December 2026) |
| Our own loading screen | shown (`grabs/`, 1 December 2026) |
| Our own materials: albedo, normal, gloss, lightmaps, sun and local light, shadows | visible (`run-mat/view0-2.png`, 1 December 2026) |

| The Apex 14-check fixture plus 4 static prop checks (`gate.py`) | 18 of 18, at the tolerance of `apex_native_regression.py` |
| Static props, static and realtime local lights, `func_brush`, cubemap reflections, probe lighting | visible in screenshots (`probe2.png`, `cubes.png`, `final.png`) |

Water, cells and a full map were checked on 27 December (below). Several clients at once have not been tried.

### Client movement and large-map replay, 1 December 2026

Two rendered-client sessions walked forward into the authored crate and pipe.
The server positioned the player before each trial. The client generated the
walking input and reported its predicted position, while an independent RCON
query sampled the authoritative position after stopping. The crate stopped the
player at y=-348.03125 and the pipe at y=-290.03125. Each server position was
0.03125 units farther back. The clear-floor control moved about 206 units, with
matching client/server positions. Three screenshots per session show the player
at the obstacles and on clear floor. The second session used a fresh mod built
through the normal packager, including the relocated server prop directory.

The retained Survival Games port also loaded with the corrected server package.
Its 902,188,152-byte source BSP produces a 161,335,070-byte server VPK. The player spawned
at <5160,-24,0.03125>, and all six requested client views were captured with no
harness errors. The elevated views show terrain, buildings and distant trees.
This covers one large authored map and its sampled views.

### Visibility cells and water, 27 December 2026

A town of 22,000 units with a water canal, compiled once with remap's automatic cells and once
with `_viewportals "0"` (one cell), and looked at in the Season 30 client from the same 63
places: streets, roofs, rooms and under water (`F:/mrvn-light-ab/fs03/town30.py`, `cmp.py`).

- **No geometry is missing with cells.** At most 0.23% of the pixels of a view differ by more
  than 30 of 255, and those are a floating icon, a hint text and a thin edge (`cmp.png`).
- **Water draws from above and below**, and a player's trace passes through it to the canal floor
  (0.75995, expected 0.76). The canal wall and the street stop traces where they were drawn.
- **A water brush needs `$contentflag nonsolid` as well as `$contentflag water`**, and
  `$compileflag trans`. Without `nonsolid` players stand on it.

The native runs exposed a localization issue. Map tokens begin with `mp_`,
outside the mod's token namespace. The packager now declares an exact
`LocalizationOverrides` entry for its own map, following the shipped DevBox mod.
The subsequent client log confirms one loaded token with zero namespace refusals.
The packaging regression checks that declaration.

Evidence is under `.local/respawn/flowstate-map/` in
`client-prop-movement-20261201c/`, `client-prop-movement-20261201d/` and
`sg-fixed-native-20261201/`. The early movement attempts remain in the adjacent
folders. One had a probe script compile error, and another moved the player
without applying the intended setup positions. Neither contributes to the pass.
`next-items-evidence-20261201.json` validates both successful movement series,
the localization result and the six-view large-map report, and pins runtime,
package, source and capture hashes. Its SHA-256 is
`587970a409c83e97035f756eb10ae01fd5486d301207ec6c574213d36a3d9a28`.

### Exposure, 27 December 2026

The Season 30 client multiplies the picture by an exposure that it adapts to the view. Without an
entity it stays between 0.5 and 3. A test town with dark materials, seen through the player's eye
(median linear brightness):

| Setting | Sunlit street | Room |
| --- | ---: | ---: |
| No entity | 0.100 | 0.0015 |
| `env_exposure` 1 to 3 | 0.098 | 0.0037 |
| 1 to 3, compensation +2 | 0.191 | 0.0015 |
| 1 to 1, compensation -2 | 0.056 | - |
| the room in an `exposure_volume`, 1 to 8, +2 | - | 0.0044 |
| the same map in Season 3 | 0.065 | 0.0048 |

- **Rooms are darker than in Season 3 because the exposure stops at 3.** Raise `auto_max`, or put the
  room in a volume with its own `env_exposure`. Retail does: its maxima go from 1 to 6 in `mp_lobby`,
  `mp_rr_thunderdome` and `mp_quicklighting_test`. (The room differs between the first three rows,
  although each may reach 3; unexplained.)
- **`env_exposure`** has `auto_min`, `auto_max`, `auto_compensation` (stops), `auto_speed` and
  `auto_force_value`. The default is the first one in the map, or one with spawnflag 1. The client
  copies the values to `mat_autoexposure_*`.
- **`exposure_volume`** is a brush entity with a `target` and a `priority`. It counts while the
  player's eye is inside. The client needs its collision as convex hulls, with contents `0x10E31240`
  and surface `TOOLSEXPOSUREVOLUME`; with triangles it crashed (`r5apex_dx12.exe+0x33D4BF`). remap
  writes the hulls.
- **Both belong in the client BSP's entity lump**, not in `_env.ent`, where they do nothing.
- **Take pictures through the player's eye** (`"player_eye": true` in the ARES harness). Its usual
  World Crawler camera ignores all of this and draws at an exposure of 1.

Evidence, local only: `F:/mrvn-light-ab/fs03` (`town33.py`, `peek.py`, `cmp32.py`).

### Movers, triggers, cut-out shadows and character light, 27 December 2026

Checked with one fixture in the Season 30 client (`F:/mrvn-light-ab/fs08/parity.py`, `s30.png`,
`zoom.png`, `zoom2.png`; rooms: `parity2.py`, `rooms.png`):

- **Brush entities:** a still `func_brush`, one moved by a script mover and one linked to a
  `script_mover_lightweight` are drawn where the server has them, with moving shadows. On the
  server, traces follow the moved brush, also when it is turned by 45 degrees.
- **Triggers:** six kinds (`trigger_multiple`, `_hurt`, `_slip`, `_no_zipline`, `_no_grapple`,
  `_out_of_bounds`) load and draw nothing. What they do is the Season 3 server's work; the fixture
  did not walk a player into them with this client.
- **Cut-out shadows:** a masked fence's shadow has the fence's holes, and traces pass through it.
- **Characters:** sunlit with a shadow in the open, dim behind a wall, orange in a room with an
  orange lamp, black in a closed room without a light. For some seconds after a teleport the
  character keeps a trace of the last room's light.
- **A closed room needs an entity in it.** remap removes a sealed room that holds none, as in every
  Quake-family compiler, and a camera put there shows old frames. This looked like a client fault at
  first.
- Seen on the way: a closed, unlit room is not quite black along the ceiling's edge (at most 0.05).
  Not looked into.

`CreateScriptMover` takes a name first in Flowstate's scripts (`name, origin, angles`) and the origin
first in R5Reloaded's. The wrong order stops the server's script VM, and then no client can join.

## Where a map lives

| File | Holds |
| --- | --- |
| `vpk/englishserver_<map>` | server BSP: rBSP **47**, 24 lumps |
| `paks/Win64/<map>.rpak` | models, materials, textures, 12 `cube` cubemaps and one `rmap` asset (terrain, empty here) |
| `paks/Win64/<map>_client_perm.rpak` | `wrap` files: the client BSP header, 43 lumps and client level scripts |
| `paks/Win64/<map>_client_temp.rpak` | `wrap` files: 21 more lumps, the five `.ent` files and a `.spl` |
| `paks/Win64_server/<map>.rpak` | server models (v54 without vertices). zstd body, which RSX refuses |
| `maps/navmesh/<map>_<hull>.nm` | set 8 navmeshes |

The client's `maps/<map>.bsp` is 2,064 bytes: rBSP version **52**, the next u16 is 1
(0 on the server), revision 30. Its lumps are `<map>.bsp.XXXX.bsp_lump.client`.

## Client BSP (52) against Season 3 (47)

Same lump numbers, all lump versions 0.

- **Byte-identical to the server's v47 lumps:** 22 of its 24, including planes, texture
  data, vertices, models, collision (0x0f-0x13), meshes, material sorts, cells, cell tree
  and world lights. Entities and the game lump have the same size but other bytes.
- **Same layout as v47:** all 4,784 meshes' index ranges, material sorts, vertex, position
  and normal references resolve with the v47 records (a Season 3 retail map as control).
  Sizes fit for the CSM, shadow mesh, portal, probe tree and occlusion records.

| Lump | v47 | v52 |
| --- | --- | --- |
| `0x65` light probes | 48 bytes | **44**: the last 4 padding bytes are gone (31,904 probes, highest reference 31,903). Retail probes link no static light: its direct light is in the harmonics (average 1/4 of its strength, gradient 1/2), so `season30_probes()` moves it there and keeps realtime links. Characters are lit by a static light in the client, also with Season 3's links left in (`F:/mrvn-light-ab/apex13/fs-sheet.png`) |
| `0x53` lightmap header | flags 1 | flags 11 (0x0b) |
| `0x61` | empty | 2 bytes per lightmap texel: a BC7 copy, with header flag 8 |
| `0x63`, `0x77` tree nodes | 8-bit count, 22-bit index, 2 flag bits | 8-bit count, **24-bit** index: the flags must be 0 or the client crashes |
| `0x62`, `0x69` | 8 and 6.5 bytes per texel (`0x69` file 6.0) | same |
| `0x19`, `0x1a`, `0x1b` | empty | the [irradiance volume](#irradiance-volume-and-terrain-27-december-2026) |
| `0x28` pakfile | cubemap VTF | empty; `cube` assets instead |
| `0x2a` cubemaps | u32 0 | 12 entries with a u32 that is no half of a `cube` GUID; `0x2b` is 48 zero bytes |
| `0x39` | empty | length in the header (0 to 3,901 bytes on 17 maps), never a file: the client does not get it |

Mesh flags 0x800, 0x2000 and 0x2000000 also appear; their meaning is unknown.

## Cubemaps

Each is a `cube` asset (version 2, no CPU data) streamed from a starpak, with GUID
`cubemap/maps/<map>/cubemap_<n>.rpak` (49 of 49 in DevBox).

| Header offset | Field |
| --- | --- |
| 16, 18 | 256, 256 |
| 20 | index |
| 24 | stored size, a multiple of 4096 |
| 28, 32 | 524,448 bytes unpacked; compression 3 (Oodle) |
| 36 | mean luminance (correlation 0.9994 over DevBox's 49) |

The data is BC6H, mips largest first and six D3D faces in each: the VTF's blocks in another
order. Uncompressed Oodle blocks (`cc 06`, then `4c 06` every 256 KB) are accepted.
Lump `0x2b` holds the CMA of Season 3's VTF (the writer copies it).

**CMA** is the reciprocal of the ambient light at the cubemap, at most 1000:
`1 / (lum(nearest probe's average) + lum(sky ambient) * |probe's sky vector|)`. Exact to
7 digits on three Season 3 maps (Rec. 709 weights) and eight Titanfall 2 maps (Rec. 601),
`.local/respawn/rsx/cma3.py` and `cma_tf2.py`. remap writes it for both.

DevBox has no `rmap`, `0x19`-`0x1b`, `0x61` or `0x39` and lightmap flags 1, so a map does
not need them. Its `0x2b` holds one float per cubemap.

### Irradiance volume and terrain, 27 December 2026

**`0x19`-`0x1b`** are one volume of baked light for models (the shaders' `useIrradianceVolume`), read on
Lobby, `mp_quicklighting_test` and Thunderdome. `mod_irradiance_volume_quality` is the setting; the shaders
and the two sizes suggest it picks between `0x1a` and `0x1b`.

| Part | Content |
| --- | --- |
| `0x19` (72 bytes) | version 1; 128, 128, 64 cells; box mins and maxs (6 floats); offsets and sizes of the parts: 0, 0, 1048576, 1048576, 1, 0, 8388608, 1048576 |
| `0x1a`, first 1 MB | BC6H, one 128 x 128 image per z step: the average light of each cell |
| `0x1a`, second 1 MB | BC7 in the same order: colour * 2 - 1 is the direction to the open sky, alpha the sun's visibility |
| `0x1b`, 3 x 8 MB | red, green, blue: four half floats per cell, x fastest, then y, z. Gradient x, y, z and average, as a light probe's |
| `0x1b`, last 1 MB | the same BC7 blocks as in `0x1a` |

The average of `0x1b` and the BC6H image agree (correlation 0.985-0.990 per channel, same mean to 4%). Against
the light probes in the same cells: average 0.88 on Lobby at 1.04 times, sky direction 0.44-0.80 per axis, and
no other axis order correlates. So it holds what a probe at the cell would hold.

A map without it draws right: models take their light probe. A strongly coloured volume added to a test map loads
and leaves static props as they were (`F:/mrvn-light-ab/fs01/cmp.png`). What makes a model use the volume is not
known. `mat_force_irradiance_volume` (a cheat) is read into the per camera constants (`r5apex_dx12.exe +0x4E8BCB`,
`+0x551B93`), but setting it when starting the client had no effect.

**`rmap`** (version 7, 104 bytes, `map/<map>.rmap`) is the terrain with virtual textures (`r_terrain*` settings). It
is all zeros on 8 of the 11 maps read; World's Edge, Broken Moon and Storm Point use it. Custom maps need none.

Scripts: `F:/mrvn-light-ab/fs01` (`x.py` writes every client lump, `bc.py`, `pb.py`).

**Volume writer, 30 December 2026.** `build_flowstate_map.py` emits all three temporary lumps
when the BSP has light probes with references. `flowstate_irradiance.py` uses the converted
44-byte probes, including their baked static lights. It puts a 128-unit margin around the reference
positions, keeps the closest probe to each occupied cell's centre and fills empty cells from the
nearest occupied cell in world units. This is an approximation, with no new visibility rays.
It adds 27 MiB plus the header to the client temp pak.

The model shader `14957e34bd6f67d9` checks both the camera's volume mode (byte 988) and the
instance flag (byte 116) before sampling. Its bounds start at camera byte 976. The compressed
path reads two textures, the high quality path four. Repacking the probe sets from Lobby,
Quicklighting and Thunderdome and decoding with texconv gave BC6H versus half-float mean-light
correlations 0.999, 0.990 and 0.997. Both qualities have the same BC7 sky bytes.
Evidence in `F:/mrvn-light-ab/flowgaps/volume-comparison.txt` and `verify_volume.py`.

The client loader at r5apex_dx12.exe +0x286CE0 (SHA-256
`e9ec136e3e87f6535f2acf2d4be2ae56e847f471c5865a89e7bf9d6c1f29b87a`) reads
`mod_irradiance_volume_quality` via +0x28D59C. At 0 or below it skips the volume, at 1
it takes 0x1a, and at 2 or more it takes 0x1b. The two 16-byte descriptors begin at
header offset 40. The first word selects one BC6H or three half-float textures, the
third word is the stride to the next texture. BC7 follows the last one.

In `F:/mrvn-light-ab/flowgaps/vol2/run` and `volgreen/run`, the packaged volume and a
control with only its light replaced by bright green both loaded and captured six views.
The harness flagged the deliberately unlit room (view 1) as black both times. Neither the
player nor the animated post turned green. The writer is checked for loading. The game's
per-instance selection of the volume for moving objects is still unproven.

**Quality controls.** Setting `+mod_irradiance_volume_quality 2` at client startup alongside
`+mat_force_irradiance_volume 1` crashed before map load. The quality callback at +0x286F50
called a null pointer at +0x286F54 (return address +0x286F5A, 1.109 seconds into
`F:/mrvn-light-ab/flowgaps/volforcegreen/run/logs.txt`). Change quality **after spawn**.

In `F:/mrvn-light-ab/flowgaps/vollategreen/`, the client script read back quality 0 before
and 2 after the change, but force stayed 0. Starting with just the force setting and changing
quality after spawn gave both values (`volforcelategreen/flowgaps_iv_before0_after2_force1.tga`,
named by the script from the client cvars). Both runs captured four views, with only the
unlit room flagged black. Even with force 1, the green-only volume left the player orange
under the lamp and the post grey (view 2 mean RGB 117, 115, 110 against 117, 115, 110 in
`vol2`, rounded, see `means.txt`). The force setting affects camera state. These runs do
not establish what sets the model's `useIrradianceVolume` flag.

**Opt-in since 31 December 2026.** `setting.mod_irradiance_volume_quality "2"` in `videoconfig.txt` is not
read: the client still reported 0 and the post stayed grey (`.local/respawn/compat31/flow-vol/`). So the volume
is 27 MiB that the client skips at the settings tested, and `build_flowstate_map.py` writes it only with
`--irradiance-volume` (`"irradiance_volume": true` in a map's settings). Models use the light probes either way.

## Materials

`flowstate_materials.py` writes `matl`, `txtr`, `msnp`, `shds` and one `shdr` into an
uncompressed RPak v8 (slabs of type 0, 1 and 3).

- **Pixel shader:** the game's sticker materials (`stickers/epic/sticker_epic_base_wldc`) are
  compiled for world vertices too, so `common.rpak`, which is always loaded, has a complete
  lit and lightmapped pixel shader: `0x8935B8920F6BBF04`, and `0x251EA71F64F85F7A` for the
  colour pass. Slots: albedo, normal, gloss, spec, AO, cavity. It discards below
  `c_alphaTestReference`, which we set to 0. It is DXIL with full reflection, so `dxc -dumpbin`
  lists its constants and bindings.
- **Vertex shader:** ours (`flowstate/world_vs.hlsl`, DXIL, signed by `dxc`). The sticker's own
  wants a third texture coordinate that world vertices lack (flags `0x279000201`; world
  vertices have `0x79000201`). Its outputs must match the pixel shader's inputs in order,
  and its second flags word is the pixel shader's first (`0x4230042100D01`).
- **Depth materials:** `code_private/depth_{shadow,prepass,vsm,shadow_tight}_wldc` are in
  `startup.rpak`.
- **GUID:** `StringToGuid("material/<name>_wldc.rpak")`. The BSP names `<name>`.
- **Records:** `matl` 23 is 200 bytes: snapshot GUID at 8, GUID 16, name 24, surface 32,
  depth materials 48-72, colour pass 80, shader set 88, texture list 96, streamed list 104,
  size 114, samplers 120, type (7 = `wldc`) 158. Its CPU part is a pointer, 592, 3 and
  `CBufUberStatic`. `msnp` 1 is 64 bytes: eight blend words, depth state at 36 (0x17, colour
  pass 0x05), raster 38, shader set 48. `txtr` 10 is 56 bytes: format at 8, width, height,
  size at 20, mips at 24; data smallest mip first, each padded to 16 bytes. `shds` 15 is 80
  bytes with the shaders at 64 and 72.
- **Dependencies:** a row's count at 50 is one more than the number of its GUID references
  inside the same pak. GUIDs of other loaded paks resolve without being counted.
- Other always loaded paks: `common_mp` has only translucent glass for `wldc`. Mods may
  preload only paks of their own name, so a mod cannot ask for a retail map's pak.

Kinds other than plain opaque ones (`kind` in the manifest):

- **masked:** the sticker shader discards below `c_alphaTestReference` (uber constant 188).
  Flag 0x10 at 132, and four depth materials of its own (`depth/<name>_<pass>`, flags at 128 from
  0xac1a5d6f, uber use 1). They use the game's alpha-test depth shader sets, always loaded in
  `common.rpak` and made for world vertices: `0x7b69f3d87cf71a2b`, and `0xacd208381ad0d7aa` for
  `vsm`. In the map's shader, give the material `$compileflag alphashadow`: the sun's shadow
  then comes from the alpha shadow meshes.
- **translucent:** flag 0x02, blend words as retail glass, depth state 0x07, no depth or colour
  pass. The pixel shader is ours (`flowstate/world_ps.hlsl`): lightmap, sky and sun (without
  cascaded shadows), cubemap reflection with Fresnel, fog, premultiplied alpha. Needs
  `$compileflag trans`.
- **unlit:** our pixel shader, albedo times `intensity` (uber 356) plus fog. It emits no light;
  add a `light` beside it. Its surfaces need `$shadertype LitBumpGeneric`: with `UnlitGeneric` vertices (mesh flag 0x400) the client
  draws nothing (31 December 2026, with `trans` or without). `build_flowstate_map.py` warns about it.
- **`"shadows": false`** (opaque and unlit): only the prepass depth material is left, so a dome puts no live shadow on the map.
- **two_sided:** flag 0x80, raster state 2 instead of 6.

A pixel shader must declare all ten inputs in the vertex shader's order and write seven targets:
colour, motion (screen offset times 1024, low 15 bits a flag), depth of field, streaming
feedback, diffuse, and two that matter only with screen-space reflections. `dxc -dumpbin` of
any retail pixel shader in `common.rpak` shows every constant buffer by name. Cube samples use
`s1`, textures `s2`.

**Streamed mips:** the map's mips of 16 KB and more go to `<level>.starpak`, as retail does, and
the game loads the ones it needs (checked with a different colour per mip, `stream.png`). The
`txtr` record counts permanent mips at 24 and streamed ones at 25, has 1 at 27, the texture type
at 29 (4 albedo, 12 normal, 17 gloss, 13 spec, 25 AO, 26 cavity), two compression bits per mip at
30 (0 raw, 3 Oodle), pages - 1 per mip from 32, and a rank byte per mip from 48. Size at 20 is
then the streamed total. **Streamed mips are stored largest first** (RSX reads them the other way
round), permanent ones smallest first. Retail puts the top two in an optional starpak; one starpak
works. Pixel shaders ask for mips through their streaming target, every fourth pixel: material id
in the high half, the smaller squared UV derivative times 4096 in the low half.

**Emissive maps** (27 December 2026, `F:/mrvn-light-ab/fs04/sheet.png`): no always loaded world shader set
has an emissive slot. The glow is a second mesh with the same vertices and lightmap, `<name>_glow`,
blended with `flowstate/world_glow_ps.dxil` (premultiplied blending with alpha 0 adds). remap makes
it from `-overlays FILE` (a line `material overlay` each); `build_map.py` writes that file from the
manifest. The glow does not light the room: add a `light`.

**Two opaque layers** (29 December 2026). Use the [Season 3 manifest and vertex alpha rules](RESPAWN_APEX_MATERIALS.md#two-layers-28-december-2026).
The new world vertex shader reads COLOR0 (flag 0x10 in the common shader layouts) and passes alpha
in the unused detail UV. The pixel shader blends albedo, tangent normal, gloss and specular at the
same UV, with an optional BC4 mask. The transition curve is our own. It preserves the endpoints
and sharpens around the midpoint with `mask_scale` (at least 1). Lighting uses the glass shader's
baked light, sky, sun, fog and reflections. It lacks cascaded shadows and realtime local lights.

Checked on the Season 30 client in `F:/mrvn-light-ab/flowgaps/blend1/run/`. Views 0 to 2 show
red, intermediate purple and blue across the yard, with the wall shading the floor. The fixture
sets vertex alpha by X in the compiled BSP. View 3 is above the shell and excluded.

## Models

### Server BSP relocation fix, 1 December 2026

`build_flowstate_map.py` now packages the server lumps observed in Flowstate's
server maps, rebuilding their aligned directory. The authored prop fixture's
server BSP shrinks from 11,698,708 to 32,268 bytes.

The first trimming implementation moved `GAME_LUMP` (0x23) while retaining its
inner directory's BSP-absolute static-prop offset. The server then read unrelated
bytes as model data. Three retained trimmed runs failed at the pipe trace with
invalid model handles, while six runs with the original full BSP passed.
Repacking every lump also failed until the inner offset was relocated. This
explains the apparent intermittent failure during the earlier packaging trials.

The packager now validates the game-lump directory and relocates each unencoded
v47 `sprp` entry to its new absolute position. A regression moves an odd-sized
synthetic game lump and checks its inner offset, payload preservation and all
retained lump alignments. It also rejects an invalid inner payload offset.

With the correction, six isolated dedicated-server launches passed all five
floor, wall, slab, pipe and crate rays, with model handles 8299 and 8300 throughout.
The corrected trimmed BSP SHA-256 is
`af2702e35988dbd5747b3e7dc941971847a49f7c035792dfdcf88372166d5b84`.
The source fixture was compiled with `remap.exe` SHA-256
`ff8b52b4ce54bd89bb5063e455a8b0fe81976e5737e4f01db18a6173bf50c476`.
The packager tests pass 8/8, the game-lump tests 13/13, and the Flowstate
asset tests pass 16 with one optional skip.

Evidence is under `.local/respawn/flowstate-map/prop-relocation-fix-20261201/`.
`evidence.json` has SHA-256
`c381e500716fbdc97e4b6a07651fd43245f45db968b75e359adfe0b9901cb056` and
records runtime, source, package and log hashes, plus paths to the failed and
successful series. The failing crash reports are retained alongside it.
These runs cover dedicated-server traces on the prop fixture. Client prediction,
the large Survival Games port and a gameplay session remain separate gates.

`flowstate_props.py` converts a Season 3 static prop (RMDL and VG from `r5studiomdl`) to the
client's `mdl_` 20. The server loads the Season 3 model, so each prop is packed twice:

1. `r5studiomdl --target s3 --material-guid M=GUID --material-type M=rgdp -o crate.rmdl crate.qc`
   for the client, with GUID = `string_to_guid('material/M_rgdp.rpak')`. Put `"$origin 0 0 0 -90"`
   in the QC, or the model is turned by 90 degrees. Name it in the materials manifest:
   `"models": {"mdl/<level>/crate.rmdl": "crate.rmdl"}` and `"M": {"model": true, "albedo": ...}`.
2. The same with `--external-assets`, packed with `pack54.py --target s3`, for
   `build_flowstate_map.py --server-rpak`.
3. An editor OBJ (Y up, see `cast_to_obj.py`) beside the path in `assets/models/` for remap.

- **Shaders:** model materials (`rgdp`, type 1) name a shader set of `common.rpak` with the six
  sticker slots, `0x95d81cd67987a4d4`, for both passes, flags 0x56000020 at 132, and
  `code_private/depth_*_rgdp`. Nothing of ours is needed.
- **Other model kinds** (27 December 2026, `F:/mrvn-light-ab/fs04/sheet.png`, `glass.png`), all from
  `common.rpak`: emissive `0x7c885d4cdc124ded` (seven textures, tint at uber 372); masked
  `0xda04f2829b6d11e4` with colour pass `0xd549b17b018094e0`, flag 0x10 and depth materials of its own
  (`0x770306c45119d76e`, `vsm` `0x9c6eb498a8dc66af`); translucent `0x86d74cff9b505e48`, flag 0x02, no
  depth or colour pass. The last two take four textures. `build_map.py` packs `own_models` for both
  sides, so steps 1 and 2 need one compile. Models with bones: [below](#animated-models-27-december-2026).
- **Glass props need the right place in the prop lump.** The client draws translucent materials only
  for props from the header's third word on, see
  [static prop runs](RESPAWN_APEX_S3.md#static-prop-runs-27-december-2026).
- **Records** (RSX's `studiohdr_v19_2_t`, 244 bytes): offsets are 16 bits and even; an odd value
  is an offset divided by 16. Material GUIDs are the Season 3 ones. Studio flags gain 0x10000 when
  0x2 is set. The `mdl_` record is 96 bytes with the studio data, name and vertex data at 0, 8, 24,
  vertex size at 44 and bounds at 48; its CPU part is the physics pointer, its size and the
  studio size.
- **Vertices:** VG revision 4, uncompressed groups allowed (compression 0). One group can hold
  every LOD. Vertex format 0x02000a42: packed position (1/1024 inch, 21+21+22 bits), normal
  frame, float UV, as in Season 3. The data is in the pak and in the starpak.
- **Collision:** the Season 3 tree with larger headers; surface types moved into a table of their
  own (`surfacePropDataIndex`). Nodes, leaves and vertices are unchanged.
- **Check:** 489 of the 493 models that the staging map's server and client paks share convert to
  the client's records (the other four have bones). Left out: material impact
  type (byte 43) and the finer grouping of LODs. In game, 1 December 2026 (`models.png`):
  a crate and a pipe of our own are drawn, lit and shadowed, and server traces stop on them.
  Client movement into the crate and pipe is checked in the two sessions above.
  Rotated and scaled props, jumping and sliding are checked below.

### Animated models, 27 December 2026

`flowstate_rigs.py` converts the rig and sequences that `r5studiomdl` writes with `--external-assets`, and
`flowstate_props.py` the skinned model. `build_map.py` does it for every model in `own_models` that has them, in Flowstate
and in R5Reloaded:

```
r5studiomdl --target s3 --external-assets --material-guid M=GUID --material-type M=sknp -o own/mdl/x/post.rmdl post.qc
```

GUID is `string_to_guid('material/M_sknp.rpak')`, and the materials manifest has `"M": {"model": "animated", "albedo": ...}`.
Keep the `.vg`, `.rrig`, `.assetset` and `.seqN.rseq` files beside the model. In the map it is a `prop_dynamic` with
`DefaultAnim` set to the sequence's file name without folder and ending. Scripts call `Anim_PlayOnly( "bend" )` or
`PlayAnim`; `PlayAnim` needs an attachment called `REF` (`$attachment "REF" "root" 0 0 0`), without it the script error
stops the server's script VM. A prop with `DefaultAnim` goes back to it when another sequence ends.

| Asset | Season 30 form |
| --- | --- |
| `mdl_` 20 | the GUID list of its rigs at record offset 32, their number at 40 |
| `arig` 7 | 40-byte record: data, name, `u16` 0, `u16` number of sequences, `u32` 0, pointer to their GUIDs; the data is a studio header with bones, hitboxes and pose parameters |
| `aseq` 14 | 64-byte record; a sequence of 0x74 bytes with 16-bit offsets, then 48 bytes for each animation, with the GUID of its frames at 24 |
| `asqd` 1 | the frames: 6 bits for each bone that say what it has, padded to 2 bytes, then each bone's data as in Season 3, whose list has 4 bits |

- **Studio flag 0x80000** means that the model has a rig: all 1,774 retail models with a rig have it. Without it the client
  draws the model and never plays its sequences.
- **Vertices** have flags 0x02005a42 and 28 bytes: packed position, two 16-bit weights, three bone states and the number of
  further weights, normal, UV. The vertex group's mesh record counts the bones that the mesh uses.
- **Material:** type 4 (`sknp`), shader set `0x002b984fea157c71` of `common.rpak` (the pixel shader of the static set),
  depth materials `code_private/depth_*_sknp`.
- **Not converted, and refused with an error:** IK, autolayers, root motion, transition nodes, activity modifiers and jiggle
  bones. Materials are opaque and one-sided, without an emissive map.
- **Blends by pose parameter** need distinct clip names. The local r5studiomdl compiler
  gives inline SMDs the same implied name (`Parser::ImpliedAnimation` in `qc_parser.cpp`).
  Its example's two slots both pointed at offset 512 in the source sequence. The converter
  now warns when every pose names one clip. Define the clips first and recompile:

```text
$animation "lean_a" "upright.smd" fps 30 loop
$animation "lean_b" "bent.smd" fps 30 loop
$sequence "lean" {
    "lean_a" "lean_b"
    blend "lean_amount" 0 1
    loop
}
```

Start `Anim_PlayOnly("lean")` and call `SetPoseParameter(LookupPoseParameterIndex("lean_amount"), value)`
on the prop. The named clips give source offsets 512 and 564 and converted offsets 120 and 168,
each with its own frame asset (`F:/mrvn-light-ab/flowgaps/named.txt`).

Checked 30 December 2026 in `F:/mrvn-light-ab/flowgaps/pose2/`. With the same sequence
(index 3) playing, the server reported `lean_amount` 0, 0.5, 1, 0 and attachment X
160.002, 165.144, 170.047, 160.002 (`console.txt`). In `run/view0.png` through
`run/view3.png` the centre post stands straight, leans partway, leans fully, then
stands straight again. The camera moves one unit between shots. The harness flagged
similar views, with no errors. The inline-SMD control stayed at X 160.002 at all
three parameter values (`../vol2/console.txt`). This covers a one-axis, two-clip blend.

**Checked** (`F:/mrvn-light-ab/fs04b/`): RSX reads model, rig and sequences, and decodes the same frames from our Season 30
pak as from the Season 3 one, byte for byte, for all five animations. In the Season 30 client the post bends and its shadow
follows (`anim.png`); server traces pass. In the R5Reloaded client it bends too (`s3anim.png`). 37 static models come out
byte-identical to the converter before this change.

**LODs** switch in the client (3 December 2026, `flowstate-map/lodpos.png`, `lodfix.png`): a prop
compiled with `$lod 20 { replacemodel ... }` shows its cube LOD0 at 150-250 units and its pyramid
LOD1 from 400. The threshold is not a distance: retail thresholds run 20-500 regardless of model
size (a 9-unit fuse box switches at 75 and 95), so use small values like retail's; `$lod 600`
never switched within 1,500 units.

**Large props were lit black.** Probes are seeded on a grid and only rejected when all six
32-unit rays hit something, so a probe could sit inside a prop over about 64 units across. It saw
only the prop's own occluders and baked black, and the prop, which takes the probe nearest its
origin, was drawn black. remap now drops probes inside closed static props (odd crossings of the
prop's triangles on most axis rays, independent of winding) and picks each prop's probe nearest
the middle of its bounds. The compiler regression's probe fixture covers it. Same compiler for
Apex Season 3.

## Minimap (29 December 2026)

`build_map.py --target flowstate` generates the minimap for maps with a materials manifest.
Set `"minimap": false` in the build settings to disable it. With `build_flowstate_map.py` use
`--materials ... --minimap`. No RePak step is needed for the image.

The client loads `resource/overviews/<level>.txt` (r5apex_dx12.exe +0xC7A7F6, SHA-256
`e9ec136e3e87f6535f2acf2d4be2ae56e847f471c5865a89e7bf9d6c1f29b87a`). A permanent
`wrap` supplies it. The map pak contains the `uiia` image `ui_image/overviews/<level>.rpak`.
The keys match the loose Aqueduct and District files. As in Season 3, scale counts 4096 units
per full side at scale 1, regardless of image resolution. The playlist sets `disable_minimap 0`.

Checked in `F:/mrvn-light-ab/flowgaps/blendmaskmini2/run/`. In views 0 and 1 the 4096-unit
relief is about 45 pixels across and shifts 16 pixels left as the player moves 1400 units east.
The same views show a BC4 stripe mask selecting the red and blue ground layers. Three captures,
no harness errors. This checks the HUD, not the fullscreen map.

## Installing by hand (31 December 2026)

Done with Coliseum as a player would, in the user's own Flowstate folder:

1. Unzip the package into `mods/`, so that `mods/<Author>-<Mod>/mod.vdf` exists.
2. Add the id to `mods/mods.vdf` as an enabled mod.
3. Start the dedicated server and then the client with the map's playlist. Windows asks once to let the server through the firewall.
4. To remove it, delete the folder and the line.

Two sessions loaded, the player spawned in the arena, and the dome and the floor drew. After removal `mods.vdf` was the old one
and no file of the user was gone. Closing the client ends in an access violation (client executable + 0xCB003D)
and the server's `quit` in exit code 100. The stock Firing Range does the same, so it is not the map.
Evidence: `.local/respawn/coliseum-apex/fs5`, `fs9`, `fsctl` (stock).

## Loading screen

`build_flowstate_map.py --loadscreen IMAGE` (`flowstate_loadscreen.py`) writes
`<level>_loadscreen.rpak`, which the client asks the mod for, and sets the playlist's
`force_level_loadscreen`. It holds one `uiia` 2 asset, `ui_image/loadscreens/<level>_widescreen`:
a 64-byte record (flags 0xc3 at 18: the tile table names BC1 and BC7 tiles) and CPU data with
both sizes at 32 and a pointer to the table at 40. Tiles are 32x32 pixels every 31 pixels, 62 by
35 for 1920x1080. A table entry is the opcode (0x40 BC1, 0x41 BC7, 0xC0 copy of another entry)
in the top byte and the offset from the table. The 64 blocks of a tile are in Morton order,
x in the even bits.

## `wrap` assets

RPak v8, uncompressed, two slabs (headers: type 0, align 8; data: type 1, align 64).
Asset rows have version 7 and a 40-byte header:

| Offset | Field |
| --- | --- |
| 0, 8 | pointers to the path (`maps\...`, NUL-terminated) and the data |
| 16 | low half of the GUID |
| 20, 24 | stored and real size |
| 28 | path length with NUL, then the offset after the first folder, twice |
| 34 | flags 4, alignment 64, 255 |

The GUID is `StringToGuid` of the path; `/` and `\` are equal and case is ignored. The
writer reproduces all 60 assets of DevBox's two client paks field by field.

## RSX

[r-ex/rsx](https://github.com/r-ex/rsx) (AGPL-3.0) reads Season 3 and Flowstate client
paks. Its command line exports only each type's default format (Cast for models), turns a
wrapped `.bsp` into an OBJ, and crashes when only one of the two client paks is given.
`tools/respawn/rsx/rsx-cli.patch` (a patch to RSX, under RSX's licence) adds
`--exportformat TYPE=INDEX[,TYPE=INDEX...]` (`matl=1` describes each material in JSON) and
`-colouronly` (of a material's textures only the first), and exports the BSP as it is. It also
takes the largest mip that is there: R5Reloaded has no `pc_all*.opt.starpak`, and RSX wrote
noise for the textures whose largest mip is in one.

```
git clone -b 2.4.1 https://github.com/r-ex/rsx && git -C rsx apply rsx-cli.patch
rsx -nogui -nocachedb -export -exportfullpaths --exporttypes mdl_ --exportformat mdl_=3 --exportdir OUT MAP.rpak
rsx -nogui -nocachedb -export -exportfullpaths --exporttypes wrap --exportdir OUT MAP_client_perm.rpak MAP_client_temp.rpak
```

Build the `Release_NoGui` configuration. It needs vcpkg's curl and opus and downloads
Epic's audio libraries; none of them matter for models, so the local build defines
`NO_LIBCURL`, links empty audio libraries and uses `/FORCE:UNRESOLVED`.

- **Season 3 models:** all 141 of `mp_rr_canyonlands_staging` export in a second
  (LegionPlus crashed after 23). Collision is equal in 18 of the 19 both exported; the
  other is the animated leviathan. `prop_collision.py` reads all 2,294 models of the
  staging, desertlands, common and common_mp paks.
- **Titanfall 2:** RSX lists VPKs but does not export from them. Keep `tf2vpk`.
- **Flowstate server models:** `flowstate_models.py`.

## December 2 runtime and package gates

Evidence is private under `.local/respawn/four-gates-20261201/` and
`.local/respawn/flowstate-map/`; no extracted game payloads are committed.
`evidence-index.json` hashes the consolidated reports, captures and logs.

The fresh targeted-spot build rendered three views on an isolated Season 30
client/Season 3 server installation with only the map and ARES harness enabled.
`r5f-modtool` 1.1.0 (protocol 3) accepted the stored package ZIP with id binding
and no risk hits. Its local review is separate from signed catalog staging.
Installed files matched review hashes and the package/activation were removed
after capture (`flowstate-clean-native2/report.json`). The tool's default `s21`
review metadata does not establish another runtime compatibility claim.

`flowstate-map/breadth-20261202/report.json` and its client log record a
308.696-second, 64-cycle walk/jump/crouch soak. Jump height reached 45.5627365
and landed at 0.03125; crouching changed the eye offset to 32. Sliding was not
confirmed with `IsSliding()`. The earlier interrupted soak is excluded.

`flowstate-map/rotation-screen-20261202/report.json` records corrected movement
into a yaw-45 crate (client y=-661.317322) and a half-scale crate (client
y=-632.03125, server y=-632.0625). The rotated trial starts at y=-760 on clear
floor. Earlier y=-800 starts touched an unrelated slab and are excluded.
Prop LODs switch in the client (checked 3 December, FS-07).

Same-map `changelevel` succeeds in the same process: a deliberately set player
script name disappears and map time resets. A different map fails to finish
sign-on. The same-owner two-map control also fails
(`flowstate-map/combined-transition-20261202/report.json`), after the requested
loading-screen pak loads. The client log `20261202_105833.log` records the
bridge level change and repeated sign-on states 9/10 without a completed join.
This narrows the failure beyond simple mod ownership or a missing loading
screen.

### December 3: stock-map controls and sliding

**Level changes fail with stock maps too**, so the transition failure is in the
runtime, not in our maps. Same harness and runtime, with only the ARES harness mod
enabled (no MRVN content):

| Start, playlist | Change | Result |
| --- | --- | --- |
| Firing Range (`staging_mu1`), `survival_firingrange` | same-map `changelevel` | loads, spawns, three screenshots; the server **crashes** during the reload (`server.dll+0x317F44`) |
| Firing Range, `survival_firingrange` | `changelevel mp_rr_freedm_skulltown` | same crash |
| Firing Range or Skulltown, `map_editor` | none | the server crashes during the first load (`r5apex_ds+0x1E6566`) |

Before each crash the server logs `modelprecache table cache was stale (gen 1 -> 2)
-- re-resolving; a level transition skipped the SDK reset`. Our maps fare better:
same-map reload passes and a different map stalls at sign-on without a crash.
Evidence: `flowstate-map/stock-transition-fr/`, `stock-transition-diff/`,
`stock-transition-skull/` and their logs; scripts `stock_transition.py`.

**Sliding works on a compiled map.** Sprinting forward (299 units/s) and crouching
with forward still held starts a slide: the client reports `IsSliding()` for the
whole second sampled, speed jumps to 434 and decays to 233, the eye drops to 32,
and the slide covers 885 units against 449 for sprint-and-stop. The server reports
`IsSliding()` true at 283 units/s during the same slide. Controls: crouch-walking
(92 units/s) and releasing forward before crouching never slide. Evidence:
`flowstate-map/slide2-20261203/live-samples.json` (`make_slide_check.py`).

FS-07 stays open for the level-change part, which needs a working runtime first.

### December 3: ziplines

**Retail form.** A line is a `zipline` whose `link_to_guid_0` names the `link_guid`
of its end. Season 3 desertlands writes the end as `zipline_end`, the Firing Range
as a second `zipline`; both work. The start carries `ZiplineVersion 3` and
`_zipline_rest_point_0..N` from the editor's rope simulation: point 0 is the start,
the last is the end. Across about 250 retail lines (S2 canyonlands, S3 desertlands,
Firing Range) the count is `clamp(floor(length / 250) + 1, 3, 16)` for single
spans. Lines with `ZiplineLengthScale 1` that are not vertical sag about 3.8-5% of
their length. Vertical lines and those with a smaller scale are nearly straight.

**In game.** The fixture adds five lines to the model yard, each running from
y -1500 (z 300) to y 300 (z 150), with retail keyvalues and a `zipline_end`:

| x | Rest points | Ride |
| --- | --- | --- |
| -1950 | none, inside a `trigger_no_zipline` brush | 3.0 s, end to end |
| -1800 | none | 3.0 s; also 2.25 s when mounted at y -1000 |
| -1650 | two (start and end) | 2.85 s, straight and taut |
| -1500 | eight, sagging 3.8% (retail count rule) | 2.95 s |
| -1350 | eight, the desertlands curve, rotated and moved | 3.1 s |

The server finds five `zipline` entities, each linked to its end. A player placed
below a line, facing along it, mounts with `Zipline_TryUse()`. The rider hangs
about 75-95 units below the cable, sways up to 50 units sideways on a hanging
rope (none on the straight one), and drops off at the end. All five cables draw on
the client. The straight line is taut; the others hang.

remap needs no change: it sorts `zipline` and `zipline_end` into `_script.ent` and
keeps every key, rest points included. It does not generate rest points, because the
engine hangs a rope that has none.

A lane through a solid stops the rider: the first lanes ran through the yard's
green pillar and dropped the rider at the pillar's face (y -1216 = -1200 - 16 hull)
whatever the rest points were. `trigger_no_zipline` does not stop riding; Flowstate's
scripts only cull it or list it among placement triggers.

Evidence: `flowstate-map/zipline-evidence/` (`checks.json` with ride tracks,
`lanes.json`, the compiled `_script.ent`) and `run-zip2/` screenshots; scripts
`build_zipline_test.py` (`MRVN_ZIP_LANES` picks lane types) and `zipline_checks.py`.
