# Titanfall 2 and Apex navmeshes (1 December 2026)

`tools/respawn/build_navmesh.py` bakes `<map>_<hull>.nm` from a compiled v37
(Titanfall 2) or v47 (Apex Season 3) BSP. It drives `tools/respawn/navmesh/navbake.cpp`,
a headless baker built as the shared libraries `r2navbake` (set version 5) and
`r5navbake` (set version 8). The script decodes the BSP's own collision and hands the
triangles, player-clip blockers and spawn seeds to the library in memory (`nb_bake`).
No intermediate file is written: until 19 December 2026 a `.navg` file per hull went to
a separate `r2nav`/`r5nav` executable. The libraries bake byte-identical navmeshes
(retail sp_crashsite, the Titanfall 2 and Apex fixtures; 13 files).

```
cmake -S tools/respawn/navmesh -B BUILD
cmake --build BUILD --config Release
python tools/respawn/build_navmesh.py --bsp maps/mp_name.bsp \
    --tools BUILD/Release --output MOD/mod/maps/navmesh --models MODELS
```

`--models` (repeatable) is a folder holding the static props' model files, by game
path or by unique file name. Props without a file are left out and listed.

- **Titanfall 2:** `tf2vpk get VPK_dir.vpk models/.../name.mdl > MODELS/models/.../name.mdl`,
  from the map's VPK and `client_mp_common`.
- **Apex Season 3:** RSX with `tools/respawn/rsx/rsx-cli.patch`
  ([RESPAWN_FLOWSTATE.md](RESPAWN_FLOWSTATE.md)).
- **R5Flowstate:** `flowstate_models.py --rpak paks/Win64_server/MAP.rpak --output MODELS`.

Ports: `build_navmesh.py --mod MOD --tools BUILD/Release` adds navmeshes to a built
Northstar mod in place. The port builders (Source, Source 2, Minecraft, Box Genesis, E1M1)
do it when given `--navmesh-tools BUILD/Release` (and `--navmesh-models`). A hull that
fits no spawn point is left out and reported.

Northstar loads the files from any mod's `mod/maps/navmesh/`. For Apex, put them in
`navmesh/` beside the BSP and `stage_r5_map.py` packages them as `maps/navmesh/`.

## Sources

| Source | Used for |
| --- | --- |
| [Mauler125/r5sdk](https://github.com/Mauler125/r5sdk/tree/p4sync/src/thirdparty/recast) `c49e0d2` (zlib) | Recast, Detour and the traverse link search (downloaded by CMake, Recast folder only). `navbake.cpp` adapts NavEditor's line of sight test and its Apex ranges and masks |
| [r-ex/r2recast](https://github.com/r-ex/r2recast) `ec84526` | The first version of this baker; replaced because it has no jump links or Apex layout |
| [R2Northstar/NorthstarNavs](https://github.com/R2Northstar/NorthstarNavs) `0d3c133` | Comparison only. Nothing is copied. Its maps were trimmed by hand, and it also ships `.ain` node graphs, the comparison for the AI graphs below |
| [rerecast](https://github.com/janhohenheim/rerecast) `beda615` | Looked at, not used: a Rust port of stock Recast without Detour or Respawn's changes |
| Retail campaign `.nm` files (11 maps, `tf2vpk`) | Titanfall 2 sizes, traverse ranges, masks and `polyMap` |

## What is baked

- Input: collision that is SOLID, WINDOW, GRATE or NPC clip, plus Titan clip for
  Titanfall 2's large hull. Geometry more than 6,000 units above or below the spawn
  points is ignored (`--reach`). Player clip only stops jump links.
- Apex collision is read from remap's and retail's BVHs.
- World triangles count from both sides, like the engines: traced from behind, 272 of 300
  Titanfall 2 triangles (Nuke port) and 75 of 80 Apex ones stop a line at their plane and
  the rest are hit earlier or start inside something.
- Apex props: parts with contents 0x8 (godrays, decals, casings, grass) are left out. 80
  of 80 traces passed through them, although `TRACE_MASK_NPCSOLID` has the bit.
- Kept: ground that can be walked to from a spawn point (`info_spawnpoint_*`,
  `info_player_start`, `--seed`), and islands that can then be jumped to inside the
  bounds of that ground plus 512 units. Without the bounds rule, climbs over
  Glitch's perimeter tripled the area. Everything else gets group 1 and no walk flag.
- Steps of 18 units (retail's small hull header says 12, which breaks Glitch's stairs).
- Jump, climb and gap links, and which groups each kind of agent can reach with them.
- Static props with collision (`prop_collision.py`). Their contents decide whom they
  block: Titanfall 2 retail solids carry the NPC clip and Titan clip bits rather than
  SOLID, and a prop's collision flags take bits away.
- Not included: brush entities and off-mesh connections such as ziplines.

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
  2 is not a plain area limit; `r2navbake` uses area < 1,000 and `r5navbake` r5sdk's 6,000.
- R5Reloaded's own `.nm` files for `mp_rr_canyonlands_staging` are early community
  bakes with halved agent sizes and no links. R5Flowstate's are r5sdk bakes, set 8.

## Static prop collision

Models hold two shapes. Traces at 500 points of ten Glitch models (Northstar) and at
grid points of five Season 3 models (R5Reloaded) show which one the engines use:

| Game | Shapes in the model | Used by line, bullet and NPC hull traces |
| --- | --- | --- |
| Titanfall 2 (`.mdl` v53) | map-collision brushes at `0x1cc`, per-triangle tree at `0x198` | the brushes if the model has any, else the triangles. No line hit the triangles of a model with brushes. Of 14 hull hits that could be told apart, 11 fit the brushes and 3, all on one rock, the triangles (the footprint was sampled, so this is the weaker test) |
| Apex (`.rmdl` v54) | BVHs at `0x214`: detailed, then simple (it matches the `.phy`) | always the simple one; points with only detailed geometry fall through |

Brushes wind outward. The triangle tree and the BVHs wind inward and are flipped. Some
8-unit trims of one staging model were missed by traces at their thin sides (not looked
into; below a step).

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
navmesh**, failing different routes, before props were read. Our small hull covers 90%
of the community one and is 9% larger.

With Glitch's 1,970 solid props (24 models):

- An NPC hull is stuck at 3 of 600 random navmesh points. Without props it is 13, and
  on the community navmesh 16 (and 4 more hang in the air).
- 9 of 16 grunts arrive. The two lost ones had played a climb-down animation through
  basalt pillars; traverse animations ignore collision, so 11 was too high.
- The bases stay separate (30 of 56 spawns share one area). Solid 24-unit parapets and
  drops divide them; the community mesh joins them by allowing 24-unit steps. Props
  were not the cause, as first suspected.

R5Reloaded, a gap filled with cargo containers but for one end, one run each: with the
model, queries inside containers return nothing and a prowler goes over them. Without
it the same prowler walks straight through a solid container at floor level.

## Titanfall 2 AI graphs (`.ain` version 57, 26 December 2026)

Titanfall 2 walks on navmeshes, but its scripts still want a graph. Attrition only starts
its soldiers when `GetAINScriptVersion() == AIN_REV && GetNodeCount() != 0`, and drop pods,
Titan drops and dropships choose from its nodes. A map without `maps/graphs/<map>.ain` has
no soldiers in Attrition. `tools/respawn/build_tf2_ain.py` writes that file from the compiled
BSP and the Titan navmesh:

```
python tools/respawn/build_tf2_ain.py --bsp maps/mp_name.bsp --navmesh maps/navmesh/mp_name_large.nm \
    --output maps/graphs/mp_name.ain --models MODELS
python tools/respawn/build_tf2_ain.py --mod MOD          # every map of a built mod
```

`build_navmesh.py --mod` and the port builders' `--navmesh-tools` run it too.

**Format.** Version 57 is the TF1 layout (version 54, [notes](RESPAWN_TF1_NAVIGATION.md)) and
then two lists. After the version 54 trailer, which holds the script version (21, `AIN_REV`):

| Field | Meaning |
| --- | --- |
| `i32 count`, then per node `float position[3]`, `u64 bits` | script nodes |
| `i32 count`, then `i16` each | hints |

All 22 graphs that Northstar ships parse to the last byte with this. Six of them have no path
nodes at all (Coliseum and five Live Fire maps), so script nodes alone are a valid graph.

**The code.** Respawn's builder is still in Titanfall 2's `server.dll` (sha256
`a5ca3a25c8ae56952a26141b0f6cdcb6c19086c8c39013f7cb345d5d723661af`):

| RVA | What |
| --- | --- |
| `0x3d36e0` | `GetNodeCount()` reads the network's +0x1048: the script node count, not the path nodes |
| `0x385e20` | the whole build; at its end the `CodeCallback_AINFileBuilt` script fills the bits |
| `0x391040` | the script nodes: for each polygon of the Titan hull's navmesh without flag 2, trace a 120 unit wide box at its centre from 117.5 above to 352.5 below (mask 0x2400b). Kept when the trace starts clear and ends on the world; at most 4,000 nodes |
| `0xb4be60` | the hull table, 64 bytes per hull |

**The bits** are eight per analysis, one per 45 degrees of yaw (`sh_flightpath.gnut`): dropship
strafe, dropship vertical, Titan drop, and two dogfight paths.

**Against the shipped graphs**, from the shipped BSPs and navmeshes with static props
(`F:/mrvn-light-ab/ain57/drop2.py`):

| Map | Retail nodes | Ours | Same place | Titan drop bits equal |
| --- | --- | --- | --- | --- |
| Coliseum | 65 | 65 | 65 | all (none set) |
| Stacks | 326 | 326 | 326 | all (none set) |
| Township | 193 | 196 | 193 | all (none set) |
| Uma | 268 | 271 | 268 | all (none set) |
| Traffic | 234 | 234 | 234 | all (none set) |
| Rise | 761 | 753 | 751 | 740 of 751 |
| Angel City | 2,696 | 2,691 | 2,683 | 2,596 of 2,683 |

**What it does not do**

- Node heights are within 0.1 unit for 62 of 65 nodes on Coliseum and 2,166 of 2,683 on Angel
  City, but only 90 of 234 on Traffic. The rest are on slopes and on some props. Cause not found.
- Dropship bits are 0 and dogfight bits are 255 (what Coliseum and Stacks have). So script
  dropships that look for a flight path by node do not find one. The evac needs none: it uses
  the entities `escape_node1` to `escape_node<N>` and `spaceNode`.
- No path nodes and no hints.

## Ports

Navmeshes added with `--mod`, then 16 grunts sent to a spawn over 900 units away in
Northstar, 75 seconds, one run each:

| Port | Arrive |
| --- | --- |
| Source Nuke | 16 of 16 (without files: 0) |
| Minecraft Glitch | 16 of 16 |
| Quake E1M1 | 10 of 16 |
| Source Trainstation 02, Academy 2 | 0 of 16 |

In Trainstation, Academy and between some areas of E1M1 the small hull's human table
itself has no connection between the areas, so the grunts cannot be expected there
(spectres have one). Why the areas are apart in the ports was not looked into.

Two faults only showed on these maps: brushes with over 80 planes stopped the reader
(faces are now clipped plane by plane, 9 times faster), and Nuke's floors, wound
backwards, were ignored.

## R5Flowstate

Its `mp_rr_canyonlands_staging_mu1` server BSP (v47) with its server models, small hull,
seeded from 12 points of the shipped navmesh: 92% of ours lies on theirs and ours covers
92% of their main area (95% without props, but then only 79% of ours lies on theirs).
Their other areas are mostly islands ours prunes. Not run in game.

In R5Flowstate's own server a fixture's navmesh answers queries rightly and a prowler
walks to the gap in a wall ([RESPAWN_FLOWSTATE.md](RESPAWN_FLOWSTATE.md)).

## Large voxel map

The Minecraft Survival Games island (Apex S3, 882 MB BSP, 3.1 million triangles) bakes in
12 minutes. Every block is a 48-unit step, so ground on foot is scattered and the small
hull is cut to the spawn area (9,467 reachable polygons). `--outside 100000` keeps 293,189, but
the file is 505 MB, mostly reachability tables, which grow with the square of the areas.
Not practical; not run in game.

## Titans, reapers and grunts, 26 December 2026

Ten of each, sent to the nearest spawn more than 1,200 units away (Titan spawns for the first two), 60 seconds, in
Northstar on two retail maps, with the current baker and with the community navmesh. One run each. Arrived means
within 350 units of the goal.

| Map | Navmesh | Titans | Reapers | Grunts |
| --- | --- | --- | --- | --- |
| Angel City | ours | 10 | 10 | 10 |
| Angel City | community | 10 | 10 | 9 |
| Rise | ours | 10 | 9 | 8 |
| Rise | community | 9 | 10 | 8 |

The two grunts on Rise fail on both. Our reaper that failed came within 440 units.

- **Extract the `.ent` files too** when baking a retail map: its spawns are in `<map>_spawn.ent`. From the
  BSP alone the baker found two start points and stopped at the Titan hull ("no seed point is on the navmesh").
- **Frontier Defense** cannot be tested in Northstar: `_gamemode_fd.nut` and the level scripts are stubs.

Evidence: `F:/mrvn-light-ab/nav30/` (`probe.nut`, `run.py`, `run-*/nslog.txt`).

An Apex prowler was also followed in the rendered R5Reloaded client: it climbs a 128-unit block and reaches its goal, where the
client and the server show it (`F:/mrvn-light-ab/all02/nav.py`).

Open: voxel terrain.
