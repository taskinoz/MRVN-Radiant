# Titanfall 2 navmeshes (30 November 2026)

`tools/respawn/build_tf2_navmesh.py` bakes `<map>_{small,med_short,medium,large}.nm`
from a compiled v37 BSP. It drives `tools/respawn/navmesh/r2nav.cpp`, a headless
baker on Recast/Detour from [r-ex/r2recast](https://github.com/r-ex/r2recast)
(zlib licence, pinned commit `ec84526`, downloaded by CMake).

```
cmake -S tools/respawn/navmesh -B BUILD
cmake --build BUILD --config Release
python tools/respawn/build_tf2_navmesh.py --bsp maps/mp_name.bsp \
    --tool BUILD/Release/r2nav.exe --output MOD/mod/maps/navmesh
```

Northstar loads the files from any mod's `mod/maps/navmesh/`. Retail multiplayer
maps ship none in their client VPKs (Northstar adds community ones); single-player
maps do, and `sp_crashsite` is the reference used here.

## What is baked

- Input: brushes and triangle collision that are SOLID, WINDOW, GRATE or NPC
  clip, plus Titan clip for the large hull. Geometry more than 6,000 units
  above or below the spawn points is ignored (`--reach`).
- Only ground connected to a spawn point (`info_spawnpoint_*`,
  `info_player_start`, `--seed`) is usable. Other polygons get group 1 and no
  walk flag; tiles with nothing else are dropped.
- Not included: static prop collision (it is in the models), brush entities, and
  jump or drop links, so AI treats separate levels as unreachable.

## Format (set version 5, tile version 13)

Read from retail `sp_crashsite`, with names from r2recast and r5sdk:

| Part | Contents |
| --- | --- |
| Header | `TESM`, 5, tile count, then `float orig[3], tileWidth, tileHeight`, `int maxTiles, maxPolys, groups, tableSize, tableCount` |
| Tile | `u32 ref, int size`, then Detour tile data. Tiles count from the +x, -y corner; z is up |
| Polygon (48 bytes) | stock Detour plus `u16 group, u16 area, float centre[3]`. `area` is the XY area / 50 |
| After the tiles | `int` per group: the sum of its polygons' `area`; then `tableCount` reachability bit tables of `groups * ceil(groups / 32) * 4` bytes |

- Groups 0 (none) and 1 (unlinked) are reserved.
- Flags: 1 walkable, 2 too small, 4 linked to another tile. Retail's rule for 2 is
  not a plain area limit (the ranges overlap); r2nav uses area < 1,000.
- A per-tile `polyMap` (`ceil(polys / 32)` ints per polygon in retail) is
  undecoded; r2nav and the community files write none, and the engine accepts it.
- Retail hulls (radius, height, climb, cell size, tables): small 16/72/12/8/4,
  med_short 40/72/12/8/1, medium 48/150/15/8/1, large 60/225/80/15/1, 64 cells per
  tile. r2recast's presets differ (half heights, climb 18 and 32).

## Native evidence

Northstar, a walled yard divided by a wall with one gap
(`.local/respawn/navmesh/build_fixture.py`, `run-with`, `run-without`):

| Check | With the navmesh | Without |
| --- | --- | --- |
| `NavMesh_ClampPointForHullWithExtents`, human and Titan hull | ground and gap clamp to the floor, a point in the wall moves beside it, roof and outside return null | returns the input for every point |
| `NavMesh_RandomPositions` | 8 points, all on the floor | crashes the game |
| Grunt sent to the other side of the wall | walks through the gap and reaches the goal | not reached |
| Titan call-in (`GetTitanReplacementPoint` and hotdrop) | drops where the player looks and stands | not reached |

Retail Glitch (944,748 triangles) bakes all four hulls in about 20 seconds, most of
it reading the BSP. The result was not run in game.

Open: Frontier Defense, Titan and Reaper routes, jump links, prop collision, and
large ports.
