# R5Flowstate map format (1 December 2026)

What an R5Flowstate map is made of, read from `mp_rr_canyonlands_staging_mu1` and the
`DevBox` custom map mod with RSX 2.4.1, and how to package one compiled with MRVN.

## Building a map

```
remap -game apexlegends -bsp maps/box.map
python tools/respawn/build_navmesh.py --bsp maps/box.bsp --tools BUILD/Release --output maps/navmesh
python tools/respawn/build_flowstate_map.py --bsp maps/box.bsp --mod-id Author.MyMap --name box \
    --map-rpak FLOWSTATE/paks/Win64/mp_rr_canyonlands_staging_mu1.rpak --output NEW_DIRECTORY
```

Copy the mod folder into Flowstate's `mods/` and list its id in `mods.vdf`. The map is
`mp_<author>_<mod>__<name>` and its playlist `<author>_<mod>`.

- **Materials** come from `--map-rpak`, which is copied into the mod under the map's
  name. An installed retail map's pak works for local maps: name its materials in the
  `.map` (RSX lists them; `world/dev/dev_white_512_wldc` is `world/dev/dev_white_512`).
  Do not distribute it. Without a pak the client crashes. Writing materials is FS-04.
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

| The Apex 14-check fixture plus 4 static prop checks (`gate.py`) | 18 of 18, at the tolerance of `apex_native_regression.py` |
| Static props, static and realtime local lights, `func_brush`, cubemap reflections, probe lighting | visible in screenshots (`probe2.png`, `cubes.png`, `final.png`) |

Not tested: trigger touch, water, several cells, large maps, other players.

## Where a map lives

| File | Holds |
| --- | --- |
| `vpk/englishserver_<map>` | server BSP: rBSP **47**, 24 lumps |
| `paks/Win64/<map>.rpak` | models, materials, textures, 12 `cube` cubemaps and one `rmap` asset (not decoded; RSX cannot export it) |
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
| `0x65` light probes | 48 bytes | **44**: the last 4 padding bytes are gone (31,904 probes, highest reference 31,903) |
| `0x53` lightmap header | flags 1 | flags 11 (0x0b) |
| `0x61` | empty | 2 bytes per lightmap texel |
| `0x63`, `0x77` tree nodes | 8-bit count, 22-bit index, 2 flag bits | 8-bit count, **24-bit** index: the flags must be 0 or the client crashes |
| `0x62`, `0x69` | 8 and 6.5 bytes per texel (`0x69` file 6.0) | same |
| `0x19`, `0x1a`, `0x1b` | empty | 72-byte header with 128 x 128 x 64, 2 bytes and 25 bytes per cell (probably a light grid) |
| `0x28` pakfile | cubemap VTF | empty; `cube` assets instead |
| `0x2a` cubemaps | u32 0 | 12 entries with a u32 that is no half of a `cube` GUID; `0x2b` is 48 zero bytes |
| `0x39` | empty | 143 bytes named in the header, with no file |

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
`--exportformat TYPE=INDEX` and exports the BSP as it is.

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
