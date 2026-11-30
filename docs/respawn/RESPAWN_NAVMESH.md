# Titanfall 2 and Apex navmeshes (1 December 2026)

`tools/respawn/build_navmesh.py` bakes `<map>_<hull>.nm` from a compiled v37
(Titanfall 2) or v47 (Apex Season 3) BSP. It drives `tools/respawn/navmesh/navbake.cpp`,
a headless baker built as `r2nav` (set version 5) and `r5nav` (set version 8).

```
cmake -S tools/respawn/navmesh -B BUILD
cmake --build BUILD --config Release
python tools/respawn/build_navmesh.py --bsp maps/mp_name.bsp \
    --tools BUILD/Release --output MOD/mod/maps/navmesh
```

Northstar loads the files from any mod's `mod/maps/navmesh/`. For Apex, put them in
`navmesh/` beside the BSP and `stage_r5_map.py` packages them as `maps/navmesh/`.

## Sources

| Source | Used for |
| --- | --- |
| [Mauler125/r5sdk](https://github.com/Mauler125/r5sdk/tree/p4sync/src/thirdparty/recast) `c49e0d2` (zlib) | Recast, Detour and the traverse link search (downloaded by CMake, Recast folder only). `navbake.cpp` adapts NavEditor's line of sight test and its Apex ranges and masks |
| [r-ex/r2recast](https://github.com/r-ex/r2recast) `ec84526` | The first version of this baker; replaced because it has no jump links or Apex layout |
| [R2Northstar/NorthstarNavs](https://github.com/R2Northstar/NorthstarNavs) `0d3c133` | Comparison only. Nothing is copied. Its maps were trimmed by hand, and it also ships `.ain` node graphs, which are not built here |
| [rerecast](https://github.com/janhohenheim/rerecast) `beda615` | Looked at, not used: a Rust port of stock Recast without Detour or Respawn's changes |
| Retail campaign `.nm` files (11 maps, `tf2vpk`) | Titanfall 2 sizes, traverse ranges, masks and `polyMap` |

## What is baked

- Input: collision that is SOLID, WINDOW, GRATE or NPC clip, plus Titan clip for
  Titanfall 2's large hull. Geometry more than 6,000 units above or below the spawn
  points is ignored (`--reach`). Player clip only stops jump links.
- Apex collision is read from the BVH remap writes (leaf kinds 4, 5 and 9), not from
  retail maps.
- Kept: ground that can be walked to from a spawn point (`info_spawnpoint_*`,
  `info_player_start`, `--seed`), and islands that can then be jumped to inside the
  bounds of that ground plus 512 units. Without the bounds rule, climbs over
  Glitch's perimeter tripled the area. Everything else gets group 1 and no walk flag.
- Steps of 18 units (retail's small hull header says 12, which breaks Glitch's stairs).
- Jump, climb and gap links, and which groups each kind of agent can reach with them.
- Not included: static prop collision (it is in the models), brush entities,
  off-mesh connections such as ziplines, and `.ain` graphs.

## Format

| Part | Titanfall 2 (set 5, tile 13) | Apex (set 8, tile 16) |
| --- | --- | --- |
| Header | `TESM`, 5, tile count, then `float orig[3], tileWidth, tileHeight`, `int maxTiles, maxPolys, groups, tableSize, tableCount` | the same plus `int hintCount` |
| Tile | `u32 ref, int size`, Detour data. Tiles count from the +x, -y corner; z is up | the same plus a cell count in the header and 76-byte cells at the end |
| Polygon | 48 bytes: stock plus `u16 group, u16 area, float centre[3]`; `area` is the XY area / 50 | 52 bytes: two more `u16` 0xffff before the centre |
| Link (16 bytes) | stock plus `u8 traverseType, u8 distance / 10, u16 reverseLink`; type 255 is walking | same |
| `polyMap` | `ceil(polys / 32)` ints per polygon | none |
| After the tiles | `int` per group (sum of `area`), then the tables | the tables |

- **`polyMap`** (r5sdk lists it as unknown): bit j of row i is set when polygons i and
  j are connected on foot inside the tile. All 976,000 pairs of the four
  `sp_crashsite` files agree.
- **Reachability tables:** `groups * ceil(groups / 32)` ints per kind of agent.
  Retail's small hull has four: human, spectre, stalker, frag drone. r5sdk's masks
  reproduce the last three exactly. Human's allows the same types as retail, but its
  table (and the large hull's) also depends on off-mesh connections and was not
  reproduced whole. r5sdk's prowler (`0x33FB7`) and super
  spectre (`0x33FB2`) masks do not fit retail's med_short and medium hulls, which use
  types 1-3 and 2. `0x1BFFFF` fits both. Titanfall 2 leaves rows 0 and 1 empty.
- **Traverse ranges:** Titanfall 2's are the 1st to 99th percentile of every retail
  link, per hull; they grow with the agent's radius. The large hull has none. Retail
  links each pair of polygons at most once.
- Flags: 1 walk, 2 too small, 4 linked to another tile. Retail Titanfall 2's rule for
  2 is not a plain area limit; `r2nav` uses area < 1,000 and `r5nav` r5sdk's 6,000.
- R5Reloaded's own `.nm` files for `mp_rr_canyonlands_staging` are early community
  bakes with halved agent sizes and no links. R5Flowstate's are r5sdk bakes, set 8.

## Native evidence

A walled yard divided by a wall with one gap, with a 100-unit platform
(`.local/respawn/navmesh`: `build_fixture.py`, `apex_fixture.py`). One map, one run each.

| Check | Northstar, with / without | R5Reloaded S3, with / without |
| --- | --- | --- |
| Hull clamps (ground, gap, wall, roof, outside) | right / returns the input | right / returns the input |
| `NavMesh_RandomPositions` | 8 on walkable ground / crashes the game | 8 / 0 |
| NPC sent past the wall | grunt uses the gap / not reached | prowler uses the gap / never moves |
| NPC sent onto the platform | grunt climbs it / not reached | prowler climbs it / never moves |
| Titan call-in | drops and stands / not reached | not applicable |

Retail Glitch in Northstar: 16 grunts sent to the nearest spawn over 900 units away,
75 seconds, one run each. **11 of 16 arrive on ours and 11 of 16 on the community
navmesh**, failing different routes. Ours fails in the two bases, where spawns are in
separate areas (36 of 56 spawns share one area, community 37). The cause was not
proven; 1,971 static props are missing from the collision. Our small hull covers 90%
of the community one and is 12% larger. All four hulls bake in about 40 seconds.

Open: static prop collision, off-mesh connections, Titan and Reaper routes, Frontier
Defense, R5Flowstate, large ports, and an Apex rendered-client check.
