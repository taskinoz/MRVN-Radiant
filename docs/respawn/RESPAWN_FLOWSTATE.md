# R5Flowstate map format (1 December 2026)

What an R5Flowstate map is made of, read from `mp_rr_canyonlands_staging_mu1` with RSX
2.4.1. Nothing here has been written by MRVN or loaded in game yet.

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
| `0x62`, `0x69` | 8 and 6.5 bytes per texel (`0x69` file 6.0) | same |
| `0x19`, `0x1a`, `0x1b` | empty | 72-byte header with 128 x 128 x 64, 2 bytes and 25 bytes per cell (probably a light grid) |
| `0x28` pakfile | cubemap VTF | empty; `cube` assets instead |
| `0x2a` cubemaps | u32 0 | 12 entries with a u32 that is no half of a `cube` GUID; `0x2b` is 48 zero bytes |
| `0x39` | empty | 143 bytes named in the header, with no file |

Mesh flags 0x800, 0x2000 and 0x2000000 also appear; their meaning is unknown.

Next for a client writer: version 52 and flag 1, 44-byte probes, an RPak v8 with `wrap`
assets, and finding out whether `rmap`, `0x19`-`0x1b` and `0x61` are required.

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
