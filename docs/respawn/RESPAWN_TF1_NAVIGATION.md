# TF1/R1Delta and TFO navigation export and integrity

## Offline graph generation (7 December 2026)

`tools/respawn/build_tf1_ain.py BUILD/maps/MAP.bsp` writes `graphs/MAP.ain`
from the BSP alone, with no game running. `build_tf1_package.py` runs it when
a map has `info_node`s and no graph is supplied. `--inspect GRAPH` parses any
v54 graph and prints its counts. `--models DIR` adds a folder holding
`models/*.phy` for static props. `--flight-profile JSON` adds the dropship
flight bits (below). The link tests run in one process per CPU on maps with
2000 or more candidate links (`--workers N` to change; each worker reloads the
collision from the BSP, and the links are identical to a single-process run,
checked on E1M1). The engine export described below is still there, but it
needs the pinned R1Delta 3.0.5 build.

### The engine's own builder

TFO still contains Source's `CAI_NetworkBuilder`, and TFORevive runs it.
Launch with `ai_ainRebuildOnMapStart 1` (ARES `tfo_harness.py --console
ai_ainRebuildOnMapStart 1`). TFORevive's `BuildAINFile` then calls the builder
in `server_local.dll`, adds its own clustering, calls the vscript
`CodeCallback_AINFileBuilt`, and writes `<TFO>/Local/ain_generated/<map>.ain`.
Its source is `Hook/AINet.cpp` and `AINet.h` in the TFORevive repository.
Northstar's `primedev/server/buildainfile.cpp` is the same dump for TF2 (v57).

Functions in TFO `server_local.dll`, by RVA: `Rebuild` 0x642680,
`InitGroundNodePosition` 0x643250, `InitVisibility` 0x6437A0, `InitNeighbors`
0x6441E0, `InitLinks` 0x644BA0. The hull table is filled at 0x15e8b0-0x15ea90.

A graph this builder writes differs from ours only in fields the game rebuilds
or the AI does not need for walking:

- node zones are all 3 (`AI_NODE_ZONE_UNIVERSAL`) and the zone tables are empty;
- clusters come from TFORevive's own rule (radius 700, at most 24 nodes);
- `extra` holds flight-path bits from the vscript analysis of dropship, titan
  hotdrop and droppod animations (`_flightpath_shared.nut`), which runs from
  `CodeCallback_AINFileBuilt`. We compute the same bits (Flight bits, below).

### v54 layout

Decoded from the 17 retail TF1 graphs and the engine-built fixture graphs.
`read_graph` consumes all of them to the last byte. Little-endian throughout.

| Block | Layout | Notes |
| --- | --- | --- |
| Header | `int version (54), int map revision, uint entity CRC, int node count` | CRC as in `tf1_navigation_crc.py` |
| Node (68 bytes) | `float x, y, z, yaw; float floor offset[5]; u8 type; int flags; short zone[5]; u8 enclosed[5]; short cluster; short hint; u8 extra[8]` | type 2 = ground (every retail node). Zones start at 4; 1 = no link for that hull, 2 = hull doesn't fit, 3 = universal. Offsets: see placement below. `enclosed`: Respawn's safety value, how enclosed the node is, 0-10, for the human (slot 0) and the titan (slot 4); the rest, and all of TFO's, hold the 10 `CAI_Node`'s constructor sets (Safety, below). `hint`: on both nodes of a traverse, its index in the traverse hints below; -1 on every other node (all 17 retail graphs). `extra` holds the flight-path bits, one byte per script analysis. Flags: 0x80000 inside a `trigger_indoor_area` brush (retail only), 0x800000 / 0x1000000 traverse start / end (retail only), 0x2000000 spectre node (spawnflag 0x100000), 0x4000000 reachable on foot from a spectre node (retail only, below) |
| Links | `int count; {short a, b; u8 way; u8 hull[5]}` | `way` is 255 for a traverse only `a` can start (types 4, 5 and 6), else 0. By start node: its traverses, then walk links by end node (a < b), then cluster joins (a can be the higher). 1 = that hull may use it (retail also uses 32/64 in slot 0). Retail lengths stop at 720 units; at most 14 links per node |
| Per node | `int[node count]` | each node entity's `nodeid` key (every retail entity has 1); Respawn's traverse nodes count on from the largest |
| Traverse hints | `short count; {float x, y, z, yaw; int type}` | one per `traverse` entity, in entity order (TFO's builder writes them too); retail 0-242 records |
| Zones | per hull: `int zones; short bits (zones^2); short words; uint bitset[words]` | zone-to-zone reachability, bit `a * zones + b`: zone a reaches b; the identity plus one-way traverses (rules below) |
| Clusters | `int count; {int index; u8 0; float centre[3]; int n; short node[n]; int m; short link[m]; u8 enclosed}` | centre = mean of the member nodes; `link` lists the cluster links this cluster can be left by; last byte 0 when TFO builds it, in retail the median of the members' human safety bytes (rules below) |
| Cluster links | `int count; {short a, b; float distance; u8 redundant, there, back}` | distance between cluster centres; `there` and `back` are the human move values of the node links between them, per direction (rules below) |
| Trailer | `int 19` | the vscript `AIN_REV` (`_consts.nut`) |

### Hulls

Read from TFO's hull table, in the order of the `HULL_*` names:

| Slot | Hull | Box | Step | Trace mask |
| --- | --- | --- | --- | --- |
| 0 | HUMAN | ±16, 0 to 72 | 18 | 0x2000B |
| 1 | SMALL_CENTERED | ±20, -20 to 20 | 18 | 0x2000B |
| 2 | LARGE_CENTERED | ±38, -38 to 38 | 18 | 0x2000B |
| 3 | OPERATOR | ±16, 0 to 32 | 18 | 0x2000B |
| 4 | TITAN | ±60, 0 to 235 | 80 | 0x20000B |

0x2000B is solid, window, grate and monster clip. The titan's mask has 0x200000
in place of monster clip. Until December 2026 the generator used estimated
sizes for slots 1-3 (16, 32, 12) and step 18 for the titan; brushes alone could
not tell them apart, props could.

### Rules the generator uses

Each rule matches the graphs TFO's builder wrote for six fixtures (below). The
function addresses are RVAs in TFO's `server_local.dll`.

- Nodes: ground `info_node`s in entity order (lump 0, then the declared
  partitions). Other node classes are refused.
- Collision: CM brushes whose contents meet one of the masks, plus solid static
  props. A prop collides as the convex pieces of its `.phy`, turned by its
  angles, with axial and edge bevels so box sweeps are exact. The `.phy` is read
  from the BSP pakfile, the given model folders, then `<mod>/` and
  `<mod>/assets/` beside a BSP in `<mod>/maps/`. A model without one is reported
  and does not block. Triangle collision (patches, meshes) is read too; a hull
  meets it as a capsule (Triangle collision, below). An AI hull meets brushes as
  the same capsule, which on an axial plane is the box: on a ramp it rests
  w x (sec(angle) - 1) above the floor under its centre, where a box would rest
  on its corner, w x tan(angle) up. The flight scripts' `TraceHull`s do the same;
  props stay boxes (VPhysics). A box that only grazes an edge (it enters one
  plane exactly where it leaves another) counts as a hit: in double precision
  that is a miss, in TFO's float32 a hit (e1m1: diagonals past door frames).
- Placement (`InitGroundNodePosition`, 0x643250), per hull: a slice of the hull,
  its width but only 16 units tall, bottom 1 unit above the node origin, drops
  up to 384 units, with mask 0x2400B for every hull (no titan clip, 0x200000,
  which the titan's move mask has: on retail mp_boneyard titans standing in
  titan clip rest on the floor under it). Offset = resting height - origin + 0.13125 (0.1 plus the
  trace's 0.03125 epsilon), plus 20 or 38 for the centred hulls. A slice that
  starts in solid (brush, prop or triangle) keeps offset 0.1 (plus lift), and
  the node still links: titans stand in low props or walls and walk away. With no
  floor in reach the offset is the lift + 1 - 384. Being a slice, it never meets a low
  ceiling (until December 2026 the generator used the whole box and 512 units, which
  put titans under e1m1's ceilings and the ramp map's 45-degree titans at the wrong
  height). Before the per-hull drops the engine moves a node more than 64 units above
  the floor down to it (Placement and brushes, below).
- Visibility (`InitVisibility`, 0x6437a0): within 720 units, a clear line
  between the two nodes' small-hull positions (hull 1, the centred 40-unit
  hull), or between them with either or both ends raised 70. Lines meet brushes,
  triangle collision and static props (mask 0x20003, no grates; TFO's visible pairs
  logged on mp_airbase: 1500 of 1500 sampled agree, 37 wrong without props).
- Cover nodes: a node whose entity has `hinttype` 98 (cover left) or 99 (cover
  right) stands its hulls 1.5 hull widths to that side (yaw +90 or -90; 48 units
  for a human, 180 for a titan). `CAI_Node::GetPosition` (0x647f40) does this, so
  lines, fit, stand and walk all start there. mp_boneyard has 10, mp_airbase none.
- Neighbours (`InitNeighbors`, 0x6441e0): nodes in index order. A node's row
  starts from its visible nodes, except that a node handled earlier counts only
  if its own finished row still holds this one. Then for each pair in the row
  within 22.5 degrees of each other (dot >= 0.92388), the farther leaves the row
  and this node leaves the farther one's row. A node keeps hiding farther ones
  for the rest of its turn even after it has itself been removed.
- Links: mutual neighbours. A hull may use a link if both nodes have a floor for
  it, it fits and can stand at both, and it walks both ways (Move test, below).
- Zones, as Respawn's tools wrote them (graphs TFO's builder writes give every node
  zone 3, universal, and empty zone tables). Per hull, walk links join zones,
  numbered from 4 in node order. A traverse of type 4, 5 or 6 does not join zones: it
  lets the start's zone reach the end's in the reachability table, for every hull,
  closed over chains. Other traverse types join zones, for the human hull only.
  From retail's own links this rebuilds the zones and zone tables of all 17 retail
  graphs, every hull, byte for byte (11 December 2026). A node with no link for a
  hull gets 1, or 2 ("doesn't fit") when the whole hull, raised by its step height
  above the node's resting height for that hull, starts in solid (hull move mask).
  On mp_airbase and mp_boneyard that matches retail on all but 8 of 18,625
  node-hull slots.
- Respawn's builder survives in TF2: Titanfall 2's `server.dll` still holds the whole
  AI network build that TF1 and TFO ship without (RVAs: build 0x385e20, node safety
  0x390ae0, neighbours 0x3904b0, links 0x390070, cluster pass 1 0x38f020, pass 2
  0x38cf30, joins 0x38b9d0, cluster links 0x38eb40, cluster safety 0x386b10). The rules
  below for clusters, cluster links and safety are read from it (18 December 2026) and
  match the TF1 retail graphs.
- Clusters. Pass 1, nodes in index order: the candidates are the clusters of the nodes
  this node sees over the plain visibility line (no raised retries), in node order. They
  are sorted by distance from the node to the cluster's centre and the node joins the
  first that takes it, or starts a cluster. A cluster takes a node if the node sees every
  member over the plain line, they share a human zone, and for each member pair (lower
  index, higher) a human walks from the lower to the higher (pairs that were neighbours
  without a two-way human link count as not walking). Pass 2, again in index order: the
  candidates are the clusters of seen nodes whose centre is nearer than the node's own,
  nearest first (ties: the earlier candidate); the node moves to the first that takes it,
  and the last member of its old cluster fills the hole. Centres are float32 and change
  incrementally: adding p gives (c x n + p) x (1 / (n + 1)), removing gives
  (c x n - p) x (1 / (n - 1)). Bit-exact on retail.
- Skipped clusters, explained. Pass 1 sorts with the C runtime's `qsort` and a comparator
  (0x3979d0) that returns 0 or 1, never -1. MSVC's `qsort` sorts lists of up to 8 items
  by insertion and gets them right; longer lists go through its quicksort, whose loops
  for equal keys then leave items below the pivot unsorted. A node passes over its
  nearest cluster only when it sees more than 8 candidate clusters, which happens on big
  maps: that is the "128 clusters" threshold seen before. `build_tf1_ain._qsort` copies
  the MSVC routine, so the builder skips the same clusters.
- Cluster joins: after that, each member in list order gets a human-only link
  (1 0 0 0 0) to every member it can't reach over links inside the cluster, if a
  human can walk there. These were most of the retail links the builder missed: 449
  on the 17 maps, none of them in clusters that hold together without one.
- Cluster links (0x38eb40), cluster by cluster, each member's links in order, for links
  leaving to another cluster T. An existing link of this cluster to T is reused: two-way
  with T at the other end, or one-way from this cluster to T. Failing that, a one-way link
  of T's back to this cluster is taken into this cluster's list. If one is found, the
  human move value is ORed into `there` if this cluster is its `a`, else into `back`.
  Otherwise a new link (this cluster, T, move, and move back if the node link is two-way,
  else 0) goes into this cluster's list, and into T's if two-way. After each cluster, for
  two of its links x and y not yet redundant: if y's far cluster has a two-way link to
  x's far cluster and the two directions are within 22.5 degrees (dot >= 0.92388), the
  longer of x and y is redundant. Each cluster's link list in the file is its own list.
  Distance: between the float32 centres.
- Safety (node bytes 16 and 20; Respawn's "node safety values", 0x390ae0). Per hull
  (human 16 wide and 72 tall, titan 60 and 235), 16 rays of 1300 units with mask
  0x4404031 in the directions (1,0), (1,1), (0,1), (-1,1), (-1,0), (-1,-1), (0,-1),
  (1,-1), each starting at the node plus the direction times the half width (a corner for
  the diagonals), the first 8 at the hull's full height, the second 8 at half height.
  Each adds 0.775 x (1 - fraction)^3. One ray up 260 units from full height adds
  1.5 x (1 - fraction)^2. An indoor node (flag 0x80000) multiplies the sum by 1.2. Byte =
  min(10, floor(sum + 0.5)). A ray starting in solid uses the engine trace's fraction.
  Slots 1-3 hold 10.
  The rays (0x272460) go through the engine's line trace, which TFO's `engine.dll` routes
  to its own brush and triangle functions (table 0x61e678, row 3: brush 0x245520,
  triangle 0x2462e0), not the hull ones. The brush function differs from the hull's in one
  test (0x245b32-0x245b77): a brush whose entering side's texture has flag 0x80 (nodraw),
  and whose contents under the mask are exactly 1 (solid), is not hit. The ray passes into
  it; starting inside it still counts. Found by replaying 1,360 safety rays of retail
  mp_airbase through TFO's own `TraceLine` (`retail/rays-airbase/`): the rule raised our
  agreement with the engine's fractions from 1,233 to 1,327 of 1,360. 30 of the other 33
  stopped on a static prop where the engine's ray went on. The reason is in TraceRay
  (`engine.dll` 0x2543d0, vtable index 5 of the trace interface at 0x6606e0): after the
  world trace (0x241330) it returns at once if that trace started in solid (trace byte
  0x3b), so props and entities are never tested. 28 of the 30 rays start inside a world
  brush. A ray started 640 units further back does hit the prop in game
  (`retail/rays-airbase/lenprobe/`); that ray starts outside. With the rule (every
  trace, not only rays), 1,355 of 1,360 agree. Ruled out on the way: the entity list
  is `CEntityListAlongRay<1024>` (0x253450 stops at 0x400), but these rays cross at
  most 10 prop boxes; the partition's voxel walk (0x29ab10, four levels, 2 bits apart)
  and its box test (0x298690) are exact; every prop model has one `.phy` solid, so
  Source's `solids[0]` limit doesn't apply. Of the 5 left, rays 125 and 159 run exactly
  along a prop's top face (the engine doesn't count touching), and 952, 959 and 991
  start in world solid among triangles: the line trace's triangle function (0x2462e0)
  probably orders start-solid hits differently from the hull's (0x2b66e0).
  **Entities stood, as spawned, when Respawn built the graphs.** On retail mp_boneyard
  (`retail/rays-boneyard/`, 19 December 2026), TFO's `TraceLine` gave the same fractions
  as ours on 3,148 of 3,162 safety rays, the rays of all 73 nodes whose bytes differed and
  20 that matched. Yet on 89 node bytes even the engine's fractions gave less than retail,
  almost always by one, in two areas around the map's two `npc_turret_mega` (each the
  `target` of a `prop_control_panel`; `turrets/turret_imc_lrg.mdl`, 194 x 254 x 342
  units). The engine's trace leaves out what has `CONTENTS_MONSTER` unless the mask asks
  for it: the turrets stop a ray under 0x4404031 | 0x2000000, and under neither 0x2000000
  nor 0x4000000 alone (`retail/turret-mask/`). The scripts spawn them in every mode
  (`_ai_turret.nut`, `MegaTurretSpawnFunction`), so no mode or game state shows them
  without the bit. With the bit added to every safety ray, the engine gives retail's
  value on all 146 differing boneyard node bytes and on the 40 controls
  (`retail/rays-boneyard-monster/`). Our `.phy` turret matches the engine within half a
  unit on 204 of the 205 rays the turrets change; the 205th starts inside a
  `prop_physics` barrel (node 1863). On rays written from the current graphs with the bit
  (`retail/rays-mp_airbase-monster/`, `rays-mp_outpost_207-monster/`) the engine gives
  retail's value on mp_airbase 41 of 52 differing node bytes and mp_outpost_207 41 of 44,
  and the rays it changes run into physics props: barrels, crates, traffic barrels, cones.
  Airbase's IMC intro room needs one more thing the engine lacks today: its six
  `imc_intro_door_inner*` `prop_dynamic` doors closed, as they spawn (the intro opens
  them). With them, airbase human bytes equal retail on 23 of 26.
  The builder adds these standing entities from the BSP (`entity_props`,
  `is_standing_entity`): `npc_turret_mega`, `npc_turret_mega_bb`, every `prop_physics`
  where it spawns, and `prop_dynamic` with `solid 6` that is not `clientside 1`, each with
  its `.phy` and `scale`, and contents 0x4000000, a bit only the safety mask has. Left
  out, and checked: airbase's thumpers (`clientside 1`), its whistle tower (`solid 8`,
  whose `.phy` is one hull 2,414 units wide), and models with no `.phy` (fans, lamps,
  screens). Physics props are taken where the entity lump puts them: in game they settle,
  and two airbase rays (nodes 1717 and 1724) then differ from retail while ours match it.
  Links, placement and zones stay as they were on all eight maps, so these entities
  probably did not block those traces (not tested with them in every trace). On a custom
  map, a retail model's `.phy` is not among the map's files (the game loads it from its
  own archives): the build then warns `model not found` and the entity does not block;
  pass `--models` with the game's models. Two things left out: physics props with
  spawnflag 4 (debris), which don't collide with traces (airbase node 1136, a crate on a
  generator with spawnflags 5, matches retail only without it), and mp_outpost_207's
  railgun, which its level script spawns as a `script_mover` at `cannon_spawn_ref` (not
  modelled; no byte showed it).
  **The line trace's triangle rules** (engine.dll 0x2462e0, a wrapper of 0x2b4b10, read
  19 December 2026). 0x2b4b10 takes each triangle the tree query (0x2b7dd0) returns and
  its t from 0x246a00, a one-sided Möller–Trumbore test (-1 if n·dir >= 0 or the
  determinant is under 1e-6) that returns the crossing clamped to [0, 1], with no
  `DIST_EPSILON` step back. It keeps t if 0 <= t < fraction and, when the trace started in
  a brush (`[trace+0x3b]`), only if t is at or beyond the furthest exit `[trace+0x40]`, as
  a brush hit must be. The tolerance in 0x246960 (0.0002 for a ray) did not show: with it,
  outpost rays 107 and 115 hit a triangle 0.2 units behind their start, which the engine
  doesn't. The builder now does both (`_triangle_hits`, `_in_order`; the same in
  `tf1coll.cpp`). Per ray within 2e-5 of `TraceLine`: mp_boneyard 3,156 of 3,162, mp_airbase
  1,522 of 1,564 (the 40 rays through the intro doors differ by design, since the engine
  has them open), mp_outpost_207 1,428 of 1,428 and 509 of 510 (`retail/rays-*-line/`).
  Also, triangle sets with contents 0x400000 or 0x480000 (rubble and such) were not
  loaded, though the safety mask has 0x400000; `BLOCKING` now includes it, and no other
  mask the builder uses has that bit. What is left after that (`retail/decoded/`): bytes
  where the engine and ours agree one short of retail (nest2 human 474, 619, 621, 786;
  airbase 625; outpost 1577, 1640), a static pipe face the engine meets 30 units sooner
  (airbase 1070), outpost 1836 and 2300 (a prop face), boneyard titan 1961 (ray 2462: the
  engine skips brush 10692, entered at 0.00217 just past the exit 0.00212 from brush
  10394, which shares a face; not explained. It is not the epsilon: 0x245520 pulls only
  the entry back by `DIST_EPSILON` (0.03125 at 0x6a3e8c, added to the entering plane's
  distance) and keeps the exit raw, as the builder does), airbase titan 331, npe titan 360 (mp_npe's
  level script stops under the TFO harness, `Can't run Globalize from an IncludeScript`,
  so it can't be checked in game) and box titan 66 (a rounding edge).
  **The map as it stands in game, against the BSP** (19 December 2026,
  `retail/snapshot/<map>/run*/`). The TFO harness's `entity_snapshot` check walks every
  server entity (`Entities.First`/`Next`), each with a model: class, model, origin,
  angles, bounds, parent, and whether a line down through its centre under a given mask
  stops on it. Run on mp_nest2, mp_airbase, mp_outpost_207 and mp_boneyard, under the
  safety mask and under it with `CONTENTS_MONSTER`, and compared with the BSP's entities
  (scratchpad `snapcmp.py`). What differs:
  - **Small physics props are not on the server.** 283 of the four maps' 510
    `prop_physics` never exist there: every low traffic cone, small and metal boxes, gas
    tanks, paint cans, rubble. This is Source's multiplayer rule, read in
    `server_local.dll` 0x488fa5-0x4890ea (`CPhysicsPropMultiplayer::Spawn`,
    `GetAutoMultiplayerPhysicsMode`). `physicsmode 0` (autodetect) becomes client-side
    when the model's hull box (studiohdr `hull_min`/`hull_max`, which is what
    `GetBoundingMins`/`Maxs` give in game) times `scale` holds less than
    `sv_pushaway_clientside_size` cubed. It becomes non-solid when the mass is under 8, and
    solid otherwise. A client-side prop is deleted unless spawnflag 0x2000 forces it onto the
    server. The ConVar is 30 in TFO (read in game; Source's default is 15). The rule splits
    all 510 props as the game does (`server_removes`). Removing them fixed outpost human
    1836.
  - **Debris props block.** A line under the safety mask stops on mp_nest2's debris cones
    (spawnflags 4). The earlier debris rule came from airbase node 1136, whose crate is a
    `box_metal` that the server removes anyway. Counting debris changed no byte.
  - **Control panels block.** `prop_control_panel` (`terminal_usable_imc_01.mdl`, one on
    airbase and outpost, two on boneyard) stops the line. It is now a standing entity; no
    byte changed.
  - **Moved, opened or knocked over:** airbase's intro doors and their `func_brush`
    frames are 62 units open, and a traffic barrel near node 331 lies on its side (by
    the time of the snapshot). `prop_dynamic` and panel origins read back as whole numbers
    cut toward zero, and their angles in steps of 360/8192. Using those in the builder made
    boneyard titan 990 wrong, so the collision keeps the exact values.
  - **Spawned by scripts:** dropships in the sky, marvins that wander, and the
    hardpoint terminals (zero bounds, no collision). Outpost's railgun `script_mover`s don't
    stop the line either. Mode-only entities (nest2's big-brother panels, exfiltration
    panels) are absent in the harness's mode.
  - **Animated collision:** the airbase and outpost fans (`imc_fan_large_01_animated`,
    `solid 6`) let the centre line through to the world. The line runs through the hub,
    so the test doesn't settle whether the blades block; the bytes near them (airbase
    625, 1070) are where the engine and ours already agree.
  None of this explains the bytes left: in game the engine still gives our value on
  the seven that are one short of retail.
  The loop has no test, so nodes without links get a value too. Retail has 32 unlinked
  nodes, all on mp_nest and mp_nest2. 27 of them hold 0, and those also have no cluster
  and sit 1527 units down, where there is probably nothing for a ray to hit. mp_nest's
  BSP is not in TFO, so that is untested. mp_nest2's two hold 8 and 3 (node 10) and 1
  and 1 (node 266); the rule gives 10 and 3, and 2 and 3. Until 18 December 2026 the
  builder wrote 0 for every unlinked node. `build_tf1_ain.enclosure`, `safety_byte`.
- Cluster tail byte (0x386b10): the median of the human safety bytes of the members
  whose human zone is not 2; for an even count, floor((a + b) x 0.5 + 0.5) of the two
  middle ones.
- Flight-path bits as below; per-node ints 0. Retail graphs hold no cover bits: the
  `info_node_cover_*` and `info_node_safe_hint` nodes of the retail maps differ from
  plain nodes in no graph byte (checked on mp_boneyard and mp_haven), and no retail
  map has air or climb nodes (all 17 graphs: type 2 only; no `info_node_air` or
  `info_node_climb` entity in any retail BSP).

### Move test

`ComputeConnection` (0x6447f0) for ground nodes, decoded December 2026. On
12 December it was checked against the engine itself: a debugger logged every
trace and verdict of TFO's builder for chosen node pairs, and ours gives the
same traces apart from hulls that end exactly on an edge
(`.local/respawn/tf1-ain-gen/trace_builder.py`, `run_traced_engine.sh`).
Positions are the hull's resting points plus 0.13125; `InitLinks` keeps a hull
only if both directions pass.

- **Fit** (0x637570): the whole hull must not start in solid at the node, or else
  not a step above it. Titans standing in titan clip under a low ceiling fail
  here (mp_airbase nodes 25 and 27).
- **Stand** (`CheckStandPosition`, 0x629370): the middle half of the hull (+-w/2),
  flat, cut into quarters and swept from a step above the point to a step below
  it (two steps on a steep link). Both quarters of one diagonal must hit.
- **Steep link:** rise squared above a quarter of the run squared (about 26.6
  degrees). `ComputeConnection` then sets NPC flag 0x10, which doubles every
  downward reach (`GetStepDownMultiplier`, 0x635d00, returns 2, else 1) and
  changes the rules marked below. The flag is set after the fit and stand checks
  at both nodes, so those use the value of the last connection that got that
  far: the result depends on the order (source node, neighbour, hull, then back).
- **Walk** (`TestGroundMove`, 0x627350): each step is all that is left of the
  link, not 16 units. One that something stopped short still counts if the hull
  moved 10 units (4 on a steep link), and the walk goes on from there. The last
  must be clean, and the walk must end within max(h/2, step + 0.1) of the
  target's height. Nodes stacked straight above each other take no steps, so only
  the height check applies, and they never link.
- **Step** (`CheckStep`, 0x626730), in this order:
  1. One sweep forward, 0.0625 above the feet. If it ends on a face leaning
     slightly over it (normal z between -0.001 and 0) it is cut back by 0.001 of
     its length.
  2. If blocked, one climb (0x6251e0): advance to where the sweep stopped, rise up
     to a step, go forward for the rest. If that goes at least 0.01 of the way (or
     1 unit), a steep link takes it; otherwise it must leave room to land, two
     thirds of the hull's width. Failing that, it retries twice at half the height
     (down to 8), then keeps the blocked sweep.
  3. The gap probe (0x624cc0): every 16 units along the path the hull drops,
     following the floor. Over a gap the step ends at the last floor found and
     counts as blocked.
  4. The final drop, to a step (times the multiplier) below the last floor, one
     more if it climbed. If it meets nothing, the fallback (0x6260f0) takes the
     last floor along the path, each drop reaching a step (times the multiplier)
     below the floor found before it.
  5. The ground check (0x625f00): a landing more than half a step above the start
     fails on a static prop's face steeper than 45 degrees (normal z < 0.707).
  6. The stand check at the landing.
- Positions are rounded to 32-bit floats as the engine does; hulls that end
  exactly on a stair edge depend on it.

Until 12 December 2026 the generator walked in 16-unit steps with a one-box stand
check and no gap probe, ground check or fit check. That was the cause of the
small-hull stair links TFO refuses on mp_airbase, the 84 links missing on e1m1
and the hull 2 flags on steep ramps.

### Triangle collision

TFO's builder, and the flight scripts' `TraceHull`, meet triangle collision
(primitive kind 0x40: patches and meshes) differently from brushes. A hull is a
vertical capsule: radius the hull's half width, lowest point at the hull's
feet, top sphere at the box's top (a hull lower than twice its radius is one
sphere at its feet). On the patch fixture these rules reproduce every one of
the 165 x 5 resting heights TFO wrote (`tf1_capsule.py`):

- **Front face only.** The front is clockwise: normal (C-A) x (B-A). A ray or
  hull crossing from behind passes. On a 0.75 slope a human rests 4.0 above
  the surface (16 x (1/cos - 1)), where a box would rest 12 above; a titan
  15.0.
- **Edges are conservative, vertices exact.** A face contact counts when its
  point lies inside the triangle, or past one edge within that edge's span
  and at most half the radius from it (TFO accepted 0.469 r and refused 0.600
  r). Past a vertex it does not count; the vertex and the edge lines are then
  hit as exact spheres. On a convex ridge a hull therefore rests on the face
  plane, at the apex of a mound on the vertex.
- **Bevels cut the reach.** Each triangle lists bevels in the BSP
  (`TRICOLL_BEVEL_INDICES`: other triangles, usually neighbours across a convex
  edge). Past an edge, the face contact does not count if the capsule's sphere
  would be more than 0.002 in front of any bevel's plane; the edge sphere
  sweep decides instead. Found on retail mp_boneyard, whose terrain lists
  2,783,614 bevel references: differing floor offsets fell from 2,977 to 1,025.
  On remap's patch fixture (34 references) TFO's heights still all match, and
  its flags and flight bits got closer (6 to 1, 22 to 13). The half-radius
  reach above is what is left at edges without a bevel that cuts it. With no
  tolerance the patch fixture loses 2 heights; 0.002 to 1 unit keeps them,
  and larger values lose retail ones.
- **Starting overlap.** A hull overlapping a triangle from behind (its axis
  projects inside the triangle) is start-solid. From the front it is a hit at
  once, unless the hull moves away from the face (titans under a roof).
- Hits stop 0.01 short (TFO's heights sit 0.006 to 0.012 clear).

remap writes a patch as its raw control net for drawing and collision; a 3x3
patch is 8 triangles, so a mound's peak is its control point. The rules above
describe what the engine does with whatever triangles the BSP holds.

#### The engine's triangle solid (10 December 2026)

The capsule above fits the patch fixture, but not retail terrain. TFO's
`engine.dll` (sha256 39e2a1c8…62ad1) traces a hull against a triangle as a
convex solid, and the builder now does the same (`tf1_capsule.solid_sweep`;
`ENGINE_TRIANGLES` in `build_tf1_ain.py`). Functions by RVA:
hull trace dispatch table 0x61e678 (per primitive type: brush, none, triangle;
the type is the word's top 3 bits), triangle hull trace 0x2b7be0 → 0x2b66e0,
bevel planes 0x2b5080, point inside the bevels 0x2b4de0, the swept disc in XY
0x2b5ec0. The box becomes a centre (start + (mins + maxs) / 2), a half width r
and a half height ez (server_local 0x33c820 fills them in the ray).

- **The face** is a slab, two-sided, pushed out by r + |n_z| (ez - r).
  The normal is (v2 - v1) x (v1 - v0).
- **Each edge** gives a plane along the normal x edge direction m, pushed out by
  r |m_xy| + ez |m_z|: the hull is a vertical cylinder against an edge.
- **The z extent** of the triangle, pushed out by ez.
- **The bevels** listed in the BSP, pushed out as the face.
- **A sweep that moves in XY** also clips the disc of radius r against the
  triangle's outline in XY; a vertical sweep only needs the centre within r of it.
- Clipping is Cyrus-Beck with epsilon 1e-4. The entry is pulled back 1/32 along
  the plane that stopped it (in XY: the edge normal, or radially from a vertex).
  A start inside sets start-solid, and the fraction is 0 only if the hull never
  leaves the solid.

On retail mp_boneyard the floor offsets on triangles then match TFO's rebuild
in 6455 of 6456 cases. The capsule rules stay for the scripted flight traces,
which were measured against them.

Static props are traced through VPhysics, in the prop's own space: a hit stops
1/32 short there, which is scale / 32 in the world (the cement slabs at scale 2.2
rest 0.04 higher). `vphysics.dll` (0x4aaa0) measures the distance between the box's whole
sweep and the convex piece, so near a prop it matters how the trace ends (read and run
against logged traces, 13 December 2026):

- If they overlap, the box stops where the gap was 1/32.
- If they only come nearer than 1/32, it is held if it is still closing when the trace
  ends (by more than 0.0001); sliding past an edge at a steady gap meets nothing.
- The engine tests props on what the world leaves of the trace. A hull that lands before
  it has slid past a prop's edge is therefore held, one that drops further is not.
- A start inside a prop is all-solid, whether or not the hull would leave it.
- A trace that starts inside the world's solid never tests props: TraceRay
  (`engine.dll` 0x2543d0) returns after the world trace when its start-solid byte is set
  (19 December 2026; see the safety rays above).

A hull leaves a world brush at the exact plane crossing, without an epsilon.

**A hull that starts in the world's solid** is answered in the order the engine tests
primitives in (read in `engine.dll`, 13 December 2026: hull trace 0x2442c0, loop 0x2441e0,
brushes 0x244d80, triangles 0x2b66e0; `Collision._in_order` and `_engine_order`). One state
(fraction, furthest exit, all-solid) runs over them:

- A hit counts if it is nearer than the fraction so far. A brush's hit also has to lie
  beyond the furthest exit so far; a triangle's does not.
- Starting in a brush only moves that exit, or makes the trace all-solid if the hull never
  leaves the brush and nothing stopped it before.
- Starting in a triangle sets the fraction to 0. It goes back to 1, which forgets every
  earlier hit, if the hull leaves the triangle later than everything before it; otherwise
  it stays 0.
- Order: the cells of the BSP's collision grid in the direction of travel (row by row, or
  column by column for a move mostly in x), then the last cell, which every trace tests.
  In a cell its geo sets in file order; a set whose id an earlier cell listed is skipped,
  two sets with one id in the same cell are not. In a triangle header, by index: the
  tree walk (0x2b7dd0) visits leaves in index order.

With this and the prop rules 964 of 967 logged traces on mp_airbase and mp_boneyard match
the engine (957 before).

A placement's last two words (sprp v12) set its contents:
when the second is set (retail: always 0x200400B) the first replaces
CONTENTS_SOLID. Only contents that meet the trace mask block: 0x400000 and
0x480000 props, and those with contents 0, never hold a node up, 0x680000 only titans, 0x4A0000, 0x4B0000 and
0x6A0000 every hull. On mp_boneyard 2,360 of its 9,187 props are ignored that way.

#### Placement and brushes (10 December 2026)

Found on retail mp_airbase and mp_boneyard against TFO's own rebuild:

- **The node drop.** Before the per-hull slices, `InitGroundNodePosition`
  (0x643250) sweeps the whole human hull down `ai_max_node_drop` (2048) from 0.1
  above the node, mask 0x2400B. If it lands more than 64 below, the node itself
  moves to half the human step (9) above the landing, and every hull is placed
  from there; retail and TFO-built graphs hold the moved height (35 nodes on the
  two maps). A brush that holds the node's own point does not stop the sweep, and
  neither does any brush it meets before it has left that one: four mp_airbase
  nodes sit inside titan clip with grates (contents 0x10000008) in it and fall to
  the floor below. That is the engine's general rule for a hull that starts in solid
  (above), not one about the node's point. A drop that starts in solid, world or prop,
  meets no props. With both, all 11,549 entity nodes of eight maps stand at retail's
  height.
- **Slices that only just touch.** The trace stops 1/32 short of a plane, so a step
  exactly beside the slice holds it. Until 13 December 2026 the builder took the plain
  sweep's contact, which misses such a step: 29 wrong floor offsets on mp_nest2, 7 on
  mp_outpost_207.
- **Brush reach.** The AI traces push a brush plane out by
  r + |n_z| (ez - r) from the box centre (half width r, half height ez), as
  engine.dll's triangle solid does. The capsule rule before made a flat box (the
  titan's 120-wide, 16-tall placement slice) a sphere that reached 120 up and
  started in sloped brushes above nodes.
- **Prop planes.** A prop plane whose turned normal has components below 1e-5
  is snapped to the axis and its distance taken again from the turned points.
  Unsnapped, stair treads (`stairs_imc01_single.mdl`) blocked climbs at
  fraction 0.

- **A node inside props.** When the drop starts solid and a trace against props
  alone starts solid too, the node drops again with props ignored. mp_boneyard
  node 1568 sits inside pipe props above a catwalk of floor-panel props; retail
  puts it on the ground below (187.98), and so does this rule. Ignoring props on
  every drop moved 9 other nodes; it changes no node on mp_fracture,
  mp_sandtrap, mp_angel_city or mp_haven.

Placing the entity nodes of both maps from their BSPs then gives TFO's (and
retail's) position for every entity node (before node 1568's rule, all but
that one; floor offsets then differed on 0 of 8110 on mp_airbase and 6 of 9285
on mp_boneyard, 5 of them that node's). Before the brush reach 10 and 2 differed, on the rebuild's own node
positions. TFO's fixture graphs are unchanged.

### Flight bits

`tf1_flight.py` ports the analyses TFO's scripts run on every new graph
(`_flightpath_shared.nut`, `mp/_goblin_dropship.nut`, `mp/_titan_hotdrop.nut`,
`mp/_replacement_titans_drop.nut`, `mp/_zipline.nut`). Each owns 8 of a node's
64 script bits, one per 45-degree yaw, least significant first:

| Byte | Analysis | Nodes |
| --- | --- | --- |
| 0 | dropship `gd_goblin_zipline_strafe` (flight path, both sides' zipline nodes) | every 2nd, human hull + 700 |
| 1 | dropship `dropship_flyer_attack_vertical_successful` | every 2nd, human hull + 700 |
| 2 | atlas `at_hotdrop_drop_2knee_turbo` (sky above, can stand, flat edges) | every node, titan hull |
| 3 | drop pod `pod_testpath` (same tests, any yaw) | every node, titan hull |

The dropship rules need animation data (flight path points, deploy frame, rope
attachments, the grunt's zipline offset) and the titan's impact offset. ARES
`tfo_harness.py` logs them with `{"flight_profile": true}` in its checks;
`tf1_flight_profile.py REPORT --output .local/respawn/tf1_flight_profile.json`
turns the log into a profile. It is game-derived: keep it local. Without a
profile the titan and pod bits use the scripts' constants (impact offset 0) and
the dropship bytes stay empty.

Details that decided bits:

- `GetNearestNodeToPos` (0x676300) is the node whose origin is nearest in 3D, within
  720 units on each axis. The engine first looks through its last 32 answers,
  newest first, and reuses one for any position within 24 units, so the result
  depends on the queries before it. (The earlier rule, nearest in the horizontal
  plane, fitted 280 samples on a flat fixture but not a retail map.)
- `GetNeighborNodes(node, 20, HULL_HUMAN)` (0x676790) walks links breadth first in
  sorted order, at most 20 nodes with the start node among them: any link from the
  start node, then only links whose human byte has bit 0 (not traverses, 32/64).
- The scripts' `TraceHull` meets brushes as the AI hulls do, not as a box. A grunt
  box touched a gently tilted mp_boneyard floor with its corner, and 25 bits were
  missing.
- A hull that starts and ends in solid has fraction 0, but still reports the sky if
  it also runs into a sky brush from outside: dropships leaving the sky shell
  through a corner. Which brush the engine meets first matters there and is not
  modelled (4 bits on the patch fixture).
- `EdgeTraceDropPoint` uses Squirrel's `abs`, which converts to an integer: each
  corner's height difference is truncated before the 48 / 96 tests.
- The dropship rules skip spectre nodes (`IsSpectreNode`, flag 0x2000000) only
  as the deploy node and its neighbours (`mp/_goblin_dropship.nut` lines 211 and
  229); a spectre node can still carry dropship bits from another node's
  analysis, as retail mp_boneyard node 426 does. `tf1_flight.py` does the same.

Against TFO's rebuild of the retail maps (its graph, our analysis, 12 December
2026), 8 yaws per node and animation: with 4 of every 120 analysed nodes sampled,
the dropship bits match 512 of 512 on mp_boneyard and 448 of 448 on mp_airbase; at
the 15 analysed nodes around mp_boneyard's spectre nodes (416-444) 239 of 240
(node 436 misses one). Titan and drop pod bytes match on 6,944 of 6,958 over all
nodes.

Retail's dropship bits are not quite TFO's: the rebuild differs from them on 78 and
143 mp_boneyard nodes (bytes 0 and 1; 35 and 55 on mp_airbase), among them the
nodes around the spectre nodes, while the titan and pod bytes are equal on every
node. So the differences from retail there are not our analysis; the nodes Respawn
added, which the rebuild lacks, may cause them (not tested).

Bytes 4 to 7 hold Straton and flyer paths that a map's own level script registers
(`AddAinAnalysisIndex`; 7 of the 17 retail maps). They are not generated.

| Fixture | Strafe | Vertical | Titan | Pod |
| --- | --- | --- | --- | --- |
| `mp_mrvn_ain_door` | 58 = 58 | 25 = 25 | 560 = 560 | 560 = 560 |
| `mp_mrvn_ain_props` | 57 = 57 | 23 = 23 | 496 = 496 | 496 = 496 |
| `mp_mrvn_ain_patch` | 4 bits ours only | equal | equal | equal |
| `mp_mrvn_ain_ramp` | equal | equal | equal | equal |

The patch differences are the sky shell corner case above.

In game (TFO, 7 December 2026, ARES `drop_probe` on `mp_mrvn_ain_patch`): the
game's `GetSpawnPointForStyle` chose the same node and yaw from our graph as
from the graph TFO built, in all 20 lookups (titan, pod, strafe, vertical and
the zipline style at 4 points). Where TFO's graph had no spawn point, under the
awning, ours had none either. An atlas hotdropped onto the chosen node (3 units
above the floor once standing, as on TFO's graph), a drop pod landed, and a
zipline dropship put 4 grunts on the floor alive. The same graph with its flight
bits cleared gave no spawn point anywhere: the drops depend on these bits.
Evidence: `.local/respawn/tf1-ain-gen/drop-test` (`prepare_drop_test.py`,
`run_drop_test.sh`).

### Results

Generated graphs against the graphs TFO's builder wrote for the same BSPs
(`.local/respawn/tf1-ain-gen/`, `tfo-engine-build/` and `tfo-props-engine/`):

| Fixture | Links (ours / engine) | Hull flags differing | Floor offsets differing |
| --- | --- | --- | --- |
| `mp_ares_nav_64d4ee22` (pillar) | 14 / 14 | 0 | 0 |
| `mp_ares_nav_b19c8107` | 14 / 14 | 0 | 0 |
| `mp_mrvn_ain_door` (doorway, 70 nodes) | 216 / 216 | 0 | 0 |
| `mp_mrvn_ain_props` (8 retail props, 70 nodes) | 213 / 213 | 0 | 0 |
| `mp_mrvn_ain_patch` (patches, sky shell, 165 nodes) | 581 / 581 | 2 | 0 |
| `mp_mrvn_ain_ramp` (brush ramps and stairs, 441 nodes) | 1713 / 1713 | 1 | 0 |
| `mp_mrvn_ain_e1m1` (a Quake level, 1720 nodes) | 5220 / 5221 | 0 | 0 of 8600 |

Before the move test was decoded (December 2026) the patch map differed in 12
links and 28 flags, and the ramp map in 144 links, 229 flags and 284 offsets.

The props map (`build_props_fixture.py`) has two 581-unit concrete walls, two
tetrapods, two barrels and two jersey barriers.

The patch map (`build_patch_fixture.py`) has a sealed sky shell, a 192-unit
patch mound, a curved patch wall, a patch awning and a brush roof. Resting
heights and links all match; 2 hull flags differ (6 before triangle bevels cut the
edge reach; 1 before the engine's trace order, 13 December 2026, which in turn took the
wrong flight bits from 4 to 1).

The ramp map (`build_ramp_fixture.py`) has seven 256-unit lanes with 32-unit
gaps: brush ramps of 15, 30, 40, 45 and 50 degrees up to a platform, and stairs
with 16- and 20-unit risers, with a node every 64 units on three lines per lane.
TFO walks humans up the 50-degree ramp; so do we. One hull 2 flag (nodes 318 and
365) still differs, by one unit of float rounding. The titan's offsets on the
45-degree ramp match since placement uses the 16-unit slice.

The e1m1 map (`build_e1m1_fixture.py`, local: it is derived from the Quake E1M1
port in `.local/respawn/quake-e1m1-tf1-fixed`) is a real level: rooms, stairs,
bridges, a pool and narrow passages, with its doors compiled solid. Nodes sit on
every floor a grunt fits on, every 64 units (1720 nodes; the grid's floors
outside the sealed level are left out). Our builder takes 4 min 40 s; TFO built
its graph in under two minutes. All but 1 of TFO's links match, with no hull flag
differing (84 were missing and 43 flags differed before the walk was decoded).
Evidence: `.local/respawn/tf1-ain-gen/e1m1/` (BSP `f3d30cc4...`, TFO's graph
`3bc95841...`; remap `d5ada7cf...`).

#### Against a retail graph

Retail `mp_airbase` and `mp_boneyard` (both in TF1 and TFO) regenerated from
their own BSPs and props (`.local/respawn/tf1-ain-gen/compare_retail.py`,
reading the user's TFO `assets_dump`; nothing of it is kept in the repository).
The retail graphs' nodes are used as they are, with their order; some have no
entity in the BSP (Respawn added them with their own tools).

| | mp_airbase | mp_boneyard |
| --- | --- | --- |
| Nodes (without an entity) | 1746 (124) | 1979 (122) |
| Collision | 18,839 brushes, 246,708 triangles, 14,760 props | 13,203 brushes, 573,886 triangles, 9187 props |
| Time | 55 min, 16 processes | 83 min, 16 processes |
| Retail links | 4659 | 5609 |
| Ours | 4519 | 5522 |
| Shared | 4510 (96.8% of retail) | 5482 (97.7%) |
| Retail only | 149 | 127 |
| Ours only | 9 | 40 |
| Hull flags differing on shared links | 520 of 22,550 (533 before the bevel rule) | 891 of 27,410 (918) |
| Floor offsets differing | 400 of 8730 (760 before the bevel rule and placement mask) | 836 of 9895 (2977) |

Retail-only links our builder never makes: hull slot 0 holds 32 or 64 (a move
type other than walking; TFO's builder wrote none on any fixture): 53 on
airbase, 51 on boneyard, and about 10 shared links per map carry 32 where we
have 0. Of the rest, about half touch a node with no entity, and most join
nodes more than 18 units apart in height (airbase 77, boneyard 98). Most
differing flags are the titan's (airbase 253, boneyard 302) and on boneyard
hull 2's (278).

Floor offsets: retail mp_boneyard's graph was built from this exact BSP (its
entity CRC matches). Before the bevel rule (Triangle collision, above) 2,977
offsets differed, 2,655 of them on terrain triangles, ours higher in 85%: our
hull rested on the face plane reaching past a ridge, where retail's stops. The
bevel rule brought that to 1,025 and the 0x2400B placement mask (titans in
titan clip) to 836: 731 of them by less than 8 units, ours mostly lower now.
536 of those are not affected by the bevel rule (209 are on brushes or props);
in 183 retail lies between the heights with and without the bevel rule, so
the cut is not yet exact. Zones differed on most nodes then; the zone rule
(above) has since been decoded from retail.

TFO's own builder on the retail maps (`ai_ainRebuildOnMapStart 1` on a copy of the
retail BSP and `.ent` files, about 3 minutes per map; the graph has only the entity
nodes, in retail's order, with the same CRC):

| | mp_airbase | mp_boneyard |
| --- | --- | --- |
| Floor offsets differing from retail | 0 of 8110 | 0 of 9285 |
| Links engine / retail (entity nodes only) | 4226 / 4043 | 5198 / 5074 |
| Engine only / retail only | 196 / 13 | 143 / 19 |
| Hull flags differing on shared links | 2 | 1 |
| Floor offsets differing, ours against the engine | 380 | 792 |

So Respawn built these graphs with this builder; every floor offset where ours differs
from retail, the engine gives retail's value. Between entity nodes, retail has no 32/64
links; those all touch the nodes Respawn added. The engine-only links are probably
removed because of those added nodes (untested). The engine's rebuild of a retail map
is now the reference for floor heights and links.

Ours against TFO's rebuild (`compare_retail.py MAP --engine`, 13 December 2026; in
brackets, with the old walk):

| | mp_airbase | mp_boneyard |
| --- | --- | --- |
| Links of the engine's we make | 4226 of 4226 (4209) | 5198 of 5198 (5176) |
| Others of ours | 0 (8), before cluster joins | 16, all cluster joins (35) |
| Hull flags differing on shared links | 2 of 21,130 (170) | 12 of 25,990 (538) |
| Floor offsets differing | 0 of 8110 (380 before the triangle solid) | 3 of 9285 (792) |
| Time, 16 processes | 10 min | 19 min |

The last links came from the two rules above (13 December 2026): static props block
visibility lines, and cover nodes stand to one side. TFO's builder makes no cluster
joins; they are Respawn's.

Zones differ everywhere here: the engine writes universal zones. The
mp_airbase graph checked in game below (built before the node drop and the
indoor flag) equals TFO's rebuild in CRC, revision, hints, per-node ids and
node flags; the builder now also writes the indoor flag, which TFO's leaves 0.

What is left is hull flags: on mp_airbase 2 hulls that end exactly on an edge; the 12
on mp_boneyard were not traced.

#### Retail graphs from the BSP alone

Retail is TFO's builder plus what Respawn's tools added
(`tf1_traverse_profile.py`, `--traverse-profile`):

- **Traverse node pairs.** After the entity nodes, one start node (flag 0x800000)
  and one end node (0x1000000) per `traverse` entity, in entity order. Each sits
  at a per-type offset in the entity's frame (the animation's root motion), with
  the human hull's placement slice (16 tall) dropped from 32 above the entity to
  the floor, triangles met as engine.dll's solid; the node rests 1/32 above it
  (124 of 124 on mp_airbase, 122 of 122 on mp_boneyard; a flat box missed 4 on
  mp_boneyard's terrain and a ledge).
  Their per-node ids continue from the largest `nodeid`. One link joins them, with
  the move value in hull slot 0 (32 for types 0 to 6, 64 for 7 and up)
  and 0 in the others; it replaces any walk link (123 of 123 retail traverse links
  are exactly that).
- **Indoor nodes.** Flag 0x80000 marks a node, placed, inside a
  `trigger_indoor_area` brush: every node of mp_airbase, mp_boneyard, mp_haven
  and mp_npe (6,327). The builder always writes it; TFO's builder leaves it 0.
- **Tilted traverses.** The node offsets turn with the entity's full pitch, yaw
  and roll, plus a lift along the entity's up axis per type and end (residual
  under 0.005 units); the profile measures the lift from tilted examples.
- **Spectre areas (flag 0x4000000).** Every node that both the human hull and the
  spectre's (slot 3) can walk to from a spectre node (flag 0x2000000). Exact on all 17
  retail graphs: 1,966 nodes, none missed, none extra. The human hull alone gives 11
  extra on mp_angel_city, slot 3 alone 1 extra on mp_fracture. Until 13 December 2026
  the builder used a fitted rule about titan zones and long drops (111 extra).

`tf1_traverse_profile.py --dump ASSETS_DUMP --output profile.json` measures each
type's offsets and move value from the retail graphs in the user's own TFO
`assets_dump`; the profile is game-derived and stays local. Without it the
builder writes TFO's graph: entity nodes only, and warns when the map has `traverse` entities.

#### Traverses in your own map (26 December 2026)

A `traverse` entity is a spot where soldiers or spectres climb, drop or jump.

1. Make the profile once (command above). `build_map.py` finds it as `.local/respawn/tf1_traverse_profile.json`
   or through `traverse_profile` in `tools.json`; `build_tf1_package.py` takes `--traverse-profile`.
2. Place the entity on the **upper** floor, at least 16 units back from the edge, with its yaw pointing out over the drop.
3. Put `info_node`s near it above and below. The build warns when nothing can walk to its start.
4. Pick the type nearest to your height:

| Type | Move | Drop on retail maps (median; 5% to 95%) | Who |
| --- | --- | --- | --- |
| 0 | over a low wall or window sill | 0 (-16 to 28) | soldiers, both ways |
| 1 | ledge | 42 (19 to 69) | soldiers, both ways |
| 2 | ledge | 57 (37 to 72) | soldiers, both ways |
| 3 | across a gap, 250 long | 4 (-35 to 26) | soldiers, both ways |
| 4 | drop | 140 (79 to 200) | soldiers, down only |
| 5 | drop | 278 (196 to 320) | soldiers, down only |
| 8, 9, 10 | jump | 160, 304, 516 | spectres, both ways |
| 11, 12, 13 | jump across 560, 560, 1072 | 0, 128, 261 | spectres, both ways |
| 14, 15 | jump through a window | 152, 260 | spectres, both ways |

- **Who:** a link's value 32 is for soldiers, 64 for spectres. TFO's own scripts call types 8 to 10 the spectre
  jumps "up/down" 160, 320 and 512 (`_gamemode_scavenger.nut`).
- Types 6 (down only) and 7 are used twice each on all retail maps, so little is known about them.
- **The hint index matters.** Until 26 December 2026 both traverse nodes held -1 at byte 58. A soldier then walked to
  the start of the climb and stopped there. With the index he crosses, as on retail's graph.
- **Checked in TFO** on retail mp_airbase and on a small map of our own
  (types 0, 2 and 9, both ways): [TF1-27](GOALS.md).
- **Don't slide a solid thing onto a route.** Soldiers often stall behind it, on retail's graph as well.

Built from each BSP with the profile and compared with retail
(`compare_retail_full.py`, `run_decoded.sh`, 19 December 2026, with the clusters, cluster links
and safety values read from TF2's `server.dll`, and the engine's line-trace rules for nodraw
sides and start-solid traces, and the standing entities in the safety rays; nothing was fitted to
mp_nest2 or mp_outpost_207). Traces run in C++ (`tools/respawn/tf1coll`), one build at a
time; the 18 December times, all in Python with workers decoding the BSP again, are in
brackets.

| | mp_airbase | mp_boneyard | mp_mia | mp_npe | mp_nest2 | mp_outpost_207 | mp_box |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Nodes | 1746 | 1979 | 641 | 446 | 824 | 2316 | 81 |
| Node flags, ids, hints, CRC | equal | equal | equal | equal | equal | equal | equal |
| Positions differing | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| Floor offsets differing (5 per node) | 0 | 4 | 0 | 1 | 1 | 5 | 0 |
| Links shared / retail | 4659 / 4659 | 5608 / 5609 | 2118 / 2118 | 1122 / 1122 | 2491 / 2491 | 6442 / 6447 | 176 / 176 |
| Ours only | 0 | 1 | 0 | 0 | 0 | 7 | 0 |
| Traverse links matched | 62 of 62 | 61 of 61 | none | none | 3 of 3 | 50 of 50 | none |
| Hull flags differing on shared links | 0 | 3 | 0 | 1 | 0 | 1 | 0 |
| Zones differing, all hulls | 1 | 8 | 0 | 2 | 3 | 103 | 0 |
| Zone tables equal | all | all | all | all | all | all but hull 2 | all |
| Clusters ours / retail | 322 / 322 | 354 / 354 | 115 / 115 | 117 / 117 | 126 / 126 | 388 / 387 | 26 / 26 |
| Clusters with retail's members | 322 | 354 | 115 | 117 | 126 | 365 | 26 |
| Clusters equal to the byte (index, order, centre, links, tail) | 232 | 270 | 111 | 116 | 117 | 35 | 26 |
| Cluster joins ours / retail / shared | 16 / 16 / 16 | 21 / 21 / 20 | none | 3 / 3 / 3 | 1 / 1 / 1 | 55 / 53 / 48 | 1 / 1 / 1 |
| Cluster links equal but for distance / with distance / retail | 612 / 324 / 612 | 691 / 459 / 691 | 268 / 268 / 268 | 211 / 210 / 211 | 204 / 186 / 204 | 115 / 77 / 714 | 46 / 46 / 46 |
| Human safety byte exact / within 1 | 1744 / 1746 | 1979 / 1979 | 641 / 641 | 446 / 446 | 820 / 824 | 2313 / 2316 | 81 / 81 |
| Titan safety byte exact / within 1 | 1745 / 1746 | 1978 / 1979 | 641 / 641 | 445 / 445 | 824 / 824 | 2316 / 2316 | 80 / 81 |
| Cluster tail exact / within 1 (of clusters with retail's members) | 322 / 322 | 354 / 354 | 115 / 115 | 117 / 117 | 126 / 126 | 364 / 365 | 26 / 26 |
| Time, 16 processes | 78 s (19 min) | 122 s (41 min) | 48 s (8 min) | 44 s (9 min) | 49 s (6 min) | 128 s (55 min) | 1 s (4 s) |

Safety bytes before the two line-trace rules (18 December, `retail/decoded-prenodraw/`):
titan exact 1622, 1671, 429, 822 and 2029 on mp_airbase, mp_boneyard, mp_npe, mp_nest2 and
mp_outpost_207; with nodraw alone (`retail/decoded-nodraw/`) 1691, 1871, 442 and 823. With
both rules but no turrets (`retail/decoded-preturret/`): human exact 1716 and 1943 on
mp_airbase and mp_boneyard, titan 1727, 1914 and 2275 on mp_airbase, mp_boneyard and
mp_outpost_207; cluster tails 318 and 350. With the turrets but no other entities
(`retail/decoded-preentity/`): human exact 1725 and 2310 on mp_airbase and mp_outpost_207,
titan 1967 on mp_boneyard, mp_airbase cluster tails 320. With the standing entities but
before the line-trace triangle rules, `BLOCKING` 0x400000 and the debris rule
(`retail/decoded-preline/`): human exact 1742, 1978 and 819 on mp_airbase, mp_boneyard and
mp_nest2, titan 1741, 1968, 823 and 2300 on mp_airbase, mp_boneyard, mp_nest2 and
mp_outpost_207, mp_airbase cluster tails 321, clusters equal 231.

Before (13 December, fitted safety, clusters without the qsort quirk): clusters equal 272 of
322 on mp_airbase, 254 of 354 on mp_boneyard, 206 of 387 on mp_outpost_207; human byte exact
on 58-79% of nodes, titan on 37-74%.

Every link that differs is a cluster join, so it follows from the clusters. Clusters with
retail's members but not equal to the byte differ in their centres' last bits
(and so in the cluster link distances, and the indices of everything after). Those come from
node positions that differ in the last bit or two: dropped nodes' heights by a few ulp, and
traverse nodes by about a millimetre (mp_nest2 13 nodes, mp_airbase 125). Emulating the drop
in float32 did not help. On mp_outpost_207 our builder makes one cluster more than retail,
which shifts every index after it. The first visible difference is node 99: retail moves it
into cluster 211 in pass 2, ours does not, because our 211 also holds node 1260, which retail
puts elsewhere. Where that starts was not found.

mp_relic (1635 nodes) can only be compared with TFO's rebuild, which has the entity nodes
alone, TFORevive's clusters and universal zones. Positions match and 1 floor offset differs;
the link comparison is below.

Against TFO's own rebuild of three maps (entity nodes only, `retail/side5/`):

| | mp_airbase | mp_boneyard | mp_relic |
| --- | --- | --- | --- |
| Links shared / engine | 4226 / 4226 | 5198 / 5198 | 3956 / 3956 |
| Ours only (cluster joins, which TFO does not make) | 13 | 19 | 8 |
| Hull flags differing | 0 | 1 | 5 |
| Floor offsets differing | 0 | 1 | 1 |

**Retail mp_relic's graph does not belong to its BSP.** The entity CRC and the map
revision match, but 241 floor offsets differ between retail's graph and the engine's
rebuild, nearly all on terrain, and the engine agrees with us. The terrain was changed
after the graph was made, so this map can only be compared with the rebuild.

What is left: 11 floor offsets on the six maps, 4 of them on one misplaced traverse node
(mp_outpost_207 2300), the others hulls that only just touch or only just start in
something (such as mp_boneyard 1804, 1860, 1901, 1932); 3 of 967 logged traces; the
centres' last bits and mp_outpost_207's extra cluster (above); and the last safety bytes
(titan exact on 99-100% of nodes, human on 99-100%; most of the rest are titan rays that
start in solid among triangles). The fitted rule tried earlier for titan
rays that start inside walls (a line runs on from the furthest exit) was dropped; the
engine's own rules (nodraw sides, no props after a start in solid) replaced it. Of 1,360
logged mp_airbase rays 5 still differ: two lie in a prop's top-face plane, three start in
world solid among triangles (the ray's triangle function 0x2462e0 is not read yet).

In game (TFO Core 135, Sentry patch, 10 December 2026), on retail mp_airbase with
our graph of its entity nodes (the game reported 1622 nodes; built before the
node drop, which moves 6 of them):

- an atlas walked an 1800-unit route (graph nodes 1250 to 975) and back, ending
  22 from the goal and 1 from the start (`run-mp_airbase-atlas-2`);
- a grunt walked 1454 units up a stairwell (nodes 891 to 22, 442 up) and reached
  the goal in both runs, then wandered off about 650 units instead of holding
  it, so both runs fail the hold check; it came back to the start
  (`run-mp_airbase-grunt`, `-grunt-2`).
- the same grunt route with retail's own graph (11 December 2026,
  `run-mp_airbase-grunt-retailgraph`) does the same: it reaches the goal, holds
  about 10 seconds, wanders about 1,500 units and dies. With our full graph
  (traverse nodes included, `run-mp_airbase-grunt-oursfull`) it reaches both
  ends and holds at the start. Leaving the goal is the game's grunt AI, not the
  graph.

- with the full graph and Respawn's clusters (13 December 2026, `run-mp_airbase-*-clusters*`):
  the atlas held both ends of its route; the grunt reached its goal and came back to hold
  the start in two runs, wandering between as before.

- with the enclosure bytes as well (13 December 2026, `run-mp_airbase-*-enclosed*`, graph
  7757f88d...; the final builder's has the same links, zones and clusters, and floor
  offsets within 0.01): the atlas walked its route and held both ends (report
  edfdf909...). The grunt reached its exact goal in all three runs and then wandered, as
  on retail's graph; in the third it came back and held the start (2bb19cb8...), in the
  other two it died after leaving the goal (what killed it was not logged).

- with clusters, cluster links and safety bytes read from TF2's `server.dll` (18 December
  2026, `run-mp_airbase-*-decoded*`, graph 5d7184d2..., the builder of commit 3e1ace7): the
  atlas walked its route and held both ends, 18 from the goal and 1 from the start (report
  624fb5c6...). The grunt reached its exact goal in all three runs and then wandered, as on
  retail's graph. In the third it came back and held the start, 6 units off (d1fafffa...).
  In the other two it died while wandering, more than 1000 units from the goal.

Evidence: `.local/respawn/tf1-ain-gen/retail/ingame/` and `traverse/`.

Builder fixes that came out of it: brush entities' collision cells (map-sized
trigger volumes on retail maps) were loaded as world, so every node started
solid; only the grid cells and the world model's cell are world now. The
`info_node_cover_*` and `info_node_safe_hint` classes are ground nodes too.
Triangle bevels cut the edge reach, and placement uses mask 0x2400B (both
above). TFO's fixture graphs are unchanged by all of them, except the patch
fixture's flags and flight bits, which got closer.

In game, TFO (benchmark):

- `mp_mrvn_ain_door`: a grunt (`tfo-grunt`) and an atlas (`tfo-atlas`) each
  went through the doorway to the goal, held it, and came back. Without the
  graph the grunt stood still (`tfo-grunt-nograph`). R1Delta 5.0.10
  (informative, `r1-grunt`): the grunt reached the goal through the doorway
  after a 17 s delay, then wandered off and was killed.
- `mp_mrvn_ain_props`: a grunt went around a concrete wall prop by its end and
  back (`tfo-props-grunt`); an atlas walked straight over a jersey barrier on a
  titan-only link and back (`tfo-props-atlas`).
- `mp_mrvn_ain_e1m1` (9 December 2026, our graph, `e1m1/run-*`): a grunt walked
  a 1362-unit route down a flight of stairs to a floor 152 lower and back,
  using the stair link TFO's graph gives only to the short hulls (`grunt-a`);
  an atlas walked 1812 units up 160 to another floor and back (`atlas-c`). A
  second grunt route (1981 units, down 128) reached its goal but on the way back
  stopped at the corner of a sunken pool, 380 units short, in both runs
  (`grunt-b`, `grunt-b-repeat`). Our grunt links there are the same as TFO's.
  The control on TFO's own graph shows nothing: on it the grunt never moved
  (`grunt-b-engine`; TFO-built graphs have universal zones, above).

Checkpoint: 18 November 2026. **Two controlled grunt obstacle fixtures pass in
both runtimes. Full AI/navigation and Phase 2 release acceptance remain open.**

The scoped workflow now builds an AIN in an owned R1Delta session, calculates its
expected entity CRC offline and stages a new graph copy for fresh-load testing.
It does not require copying a CRC from a live process or modifying an installed
graph. This supersedes the map-specific CRC preparation limitation in the
[Phase 2 log](RESPAWN_TF1_PHASE2.md).

## Supported scope

- Little-endian authored BSP v29 with embedded, uncompressed lump payloads.
- Declared `01*` partitions with well-formed `ENTITIES01` sidecars.
- Simple quoted navigation entities: the case-sensitive `info_node` prefix,
  exact `info_hint`, `traverse` and `trigger_indoor_area` classes.
- Native-exported v54 graphs. The helper checks header/revision/node framing;
  ARES performs additional finite-node and link-endpoint checks.
- The exporter checks actual R1 engine/server SHA-256 against the pinned profile
  before staging or launching. Other builds fail explicitly.
- Linked input files, external BSP lump overrides, compressed lumps, duplicate
  classname keys, escaped or oversized selected navigation tokens are rejected.

A CRC match does **not** establish that a graph describes the current geometry.
Use the native exporter after geometry/node changes. Applying a new header CRC
to a stale graph is not graph regeneration or route acceptance.

## Commands

Run from MRVN-Radiant with the matching ARES checkout. Run native game sessions
sequentially and never stop an unowned client/server. Outputs must be new paths.

```powershell
python tools/respawn/prepare_tf1_navigation.py --remap install/Release/remap.exe --output .local/respawn/my-nav-source
# Read layout.json for the generated map name, then substitute it below.
python tools/respawn/build_tf1_navigation.py --ares ../ARES --maps .local/respawn/my-nav-source/maps --map GENERATED_MAP_NAME --output .local/respawn/my-nav-package
python ../ARES/harnesses/adapters/r1_harness.py --maps .local/respawn/my-nav-package/maps --map GENERATED_MAP_NAME --checks .local/respawn/my-nav-source/checks.json --output .local/respawn/my-nav-r1
python ../ARES/harnesses/adapters/tfo_harness.py --game "D:/Games/Titanfall Online" --maps .local/respawn/my-nav-package/maps --map GENERATED_MAP_NAME --checks .local/respawn/my-nav-source/checks.json --output .local/respawn/my-nav-tfo --enable Titanfall1.Content.Client --enable Titanfall1.Content.Shared
```

The exporter requires ARES's explicit `AIN_BUILD_FLAG` capability. It sets only
the owned session's `build_navigation` boolean, adding
`-r1delta_build_ain_no_existing` to enable the native initialization hook.
Ordinary harness launches do not acquire that flag. It invokes non-legacy
`updateain` with a new explicit private path, retains the original native graph,
creates an adjusted copy under `maps/graphs/<map>.ain`, and records hashes and
native export status. Failure and success both restore the hook and clean the
owned addon. Successful export is not a routing pass.

Inspect a supplied graph without changing it:

```powershell
python tools/respawn/tf1_navigation_crc.py --bsp BUILD/maps/MAP.bsp --graph BUILD/maps/graphs/MAP.ain --output NEW_REPORT.json
```

A mismatch returns 1; a match returns 0. `--output-graph NEW_FILE.ain` explicitly
creates an adjusted copy, changing only the CRC. Existing outputs, including the
source, are never overwritten. Tail/script and graph semantics remain separate.

## Engine-derived calculation

This is original standard-library code from read-only inspection of supplied
binaries and source. No third-party parser or native implementation was copied.

R1's engine CRC routine at RVA `0x101690` sorts 128 lump IDs by physical file
offset (comparator `0x1014a0`), skips ENTITIES (0) and ENTITY_PARTITIONS (24),
and processes other nonempty payloads. The stored CRC32 state is initialized
with `0xffffffff` and has **no final XOR**. Directory-index order produces an
incorrect result for our compiler output.

The server validator at `0x364b80` obtains that state and calls the selected-
entity update at `0x364720` (class filter `0x364650`). Selected raw spans start
immediately after the opening brace and end after the final value token,
excluding the closing brace and trailing whitespace. Internal raw whitespace
affects the CRC. Behavior outside the supported tokenizer subset is unverified.

| Pinned binary | SHA-256 |
| --- | --- |
| R1 engine | 0214a40436eca77f160d12763ab8f392a8ce2268bfe0a973188e426ae4c0263c |
| R1Delta server | 50faad928e0715a51ad624d0a3eb8f00f7ffad9e66258dc95c960f9d11ff41e4 |
| TFO engine | 39e2a1c83b7bea3fa1a2f98ecc6cde3016e3567a1bc89cf8926d8a613dc62ad1 |
| TFO server_local | 8dabdd4f46218bdd72bd9c4ea53d24178c7974ec4277f6872f671ac1fe99dd7b |

Independent read-only observations of **owned** processes:

| Fixture | Offline base CRC | Offline entity CRC | Native comparison |
| --- | ---: | ---: | --- |
| Original eight-node pillar | 2011031715 | 4285011719 | R1 file/expected CRC equal; computed flag 1 |
| Wider pillar and shifted southern nodes | 2027006736 | 1916430116 | R1 and TFO file/expected CRC equal; computed flag 1 |

R1's manager pointer is at server RVA `0xc31898`; fields start at manager+
`0x64c`. The supplied TFO server uses pointer `0x10900d8` and fields at
manager+`0x684`; its validator is `0x63ee90`. These offsets belong to private
profile-specific diagnostics, not a generic public memory interface. No process
memory or installed binary was written, and no integrity check was disabled.
TFO's developer-dependent rejection was not separately exercised with a
deliberately wrong graph; its computed expected value was read and compared.

## Paired results and limits

Both fixtures have eight nodes. The variant pillar spans
(-80,-160,0)..(80,160,192), with three southern nodes moved to y=-288.
The public exporter creates a 949-byte graph with eight nodes and 14 links.

Original and variant packages each pass fresh R1Delta 3.0.5 and TFO Core135 runs:
loaded/finished true, no errors, 12 living navigation samples, valid floor and
forbidden-volume checks, and final hold at (400,0,0.03125). The variant's
forbidden volume is (-96,-176,-1)..(96,176,192). Native assault goals drive the
grunt; no post-spawn NPC repositioning is used.

Private evidence is under `.local/respawn/phase2-navigation-crc/`:

- `r1-base-diagnostic/`: original route and native base/header state.
- `package/`: original graph adjusted by the offline tool.
- `r1-offline-package/` and `tfo-offline-package/`: original route reports.
- `variant-source/`: changed source, new hashes and structural checks.
- `variant-export/`: public export, native report and graph manifest.
- `r1-variant-route/` and `tfo-variant-route/`: changed-fixture route reports.
- `r1-variant-native/` and `tfo-variant-native/`: native CRC observations.
- `tfo-crc-control/`: additional fresh route used for TFO's CRC observation.
- `cli-checks.json`: mismatching/matching graph inspection returns 1/0.

Controls explicitly enable NPCs and disable movement starts and squad following.
They do not prove default AI, every intervening frame, continuous swept
collision, other hulls, broader/dynamic routes, combat or titan piloting.
AIN tail/script semantics, broader format variants and full Phase 2 gameplay,
visual and packaging release gates remain open.

Synthetic tests cover physical order, excluded/padding bytes, raw entity spans,
node edits, partition order, rejected layouts and exclusive graph copies.
Export tests cover owned-session cleanup, hook restoration, explicit
initialization, unknown-profile rejection and refusal to overwrite outputs.
The latest MRVN suite runs 278 tests; ARES runs 173 adapter tests with one skip.
All 17 focused R1 adapter tests pass.

## Repeated bidirectional routing (18 November checkpoint)

Late 17 November native runs additionally pass two round trips on changed fixture
`mp_ares_nav_64d4ee22` in both runtimes. Each run uses one living grunt for
four alternating goal/return legs, 12 movement samples per leg (48 total), and
four leg-start poses. Each leg must independently reach and hold its target for
its final two samples; forward success cannot mask a failed return or later leg.
The returns finish within the configured 24-unit radius, not necessarily at the
exact requested coordinate. The grunt is spawned once and never repositioned.

`navigation_probe.round_trips` is optional: 0 retains the legacy one-way
format; 1..3 requests that many goal/return pairs. The sampled route duration is
bounded to 180 seconds. Indexed leg events, living state, initial/leg-start
positions, floor and forbidden volume are checked on every leg. The R1 adapter's
wait includes all legs. Invalid, duplicate, missing and incomplete leg data fail.

`prepare_tf1_navigation.py --round-trips 2` now emits these checks. Its new
original public fixture compiled and passed structural validation; repeated native
evidence here uses the separately identified changed-pillar graph.

Private reports/checks and a compact summary are under
`.local/respawn/phase2-navigation-repeat/`: `r1/report.json`,
`tfo/report.json`, `checks.json` and `summary.json`. Both reports have
loaded/finished true and no errors. The current MRVN suite still has 278 passing
tests; the ARES adapter suite runs 170 tests with one skip.

This advances repeated static routing for the human hull only. Changing a goal
is not a dynamic-obstacle test. Default AI/animation settings, other hulls,
combat, continuous swept collision and general navigation remain open.

## Atlas NPC goal/return routing (18 November)

The shared probe now accepts `actor: "atlas"` as well as the default grunt.
It creates an actual native titan through `CreateSpawnNPCTitanTemplate` and
`SpawnNPCTitan`: R1 uses `titan_atlas`, TFO uses `titan_atlas_tier0`.
Connectivity queries use `HULL_TITAN`. A required native actor event records
`IsTitan()==true` and finite ordered bounds larger than the human hull.
Sampled floor support uses origin plus the recorded bounds minimum Z.

On changed fixture `mp_ares_nav_64d4ee22`, the final public probe passes one
goal/return pair in both runtimes: one atlas NPC, 20 movement samples per leg,
and independent living/clearance/arrival/hold checks on each leg. Both report
bounds (-60,-60,0)..(60,60,235). The forbidden origin box is expanded to
(-144,-224,-1)..(144,224,400) to account for the larger actor. This is a sampled
clearance check, not continuous swept contact-mesh certification.

Example configuration additions:

```json
{"actor":"atlas","round_trips":1,"samples":20,
 "forbidden_box":[[-144,-224,-1],[144,224,400]]}
```

These fields supplement the existing start/goal/nodes/floor fields.
`prepare_tf1_navigation.py --actor atlas --round-trips 1` emits actor-specific
checks with clearance appropriate to its own original, smaller pillar. That
fresh generated source compiles and validates structurally; the native evidence
above uses the separately identified changed-pillar package.

### Retained fixed-facing failure and final control

The initial shared implementation passed `Vector(0,0,0)` as arrival angles
on every leg. The supplied `CreateStrictAssaultEnt` helper interprets a
non-null angle as a request to face that direction at the goal. R1 passed that
atlas control, but TFO reached the return area and repeatedly moved away; its
final return hold failed. The failing report is retained as
`phase2-atlas-navigation/tfo-public/report.json`.

The final atlas navigation probe passes `angles=null` through the supplied
helper, leaving arrival facing unspecified. This does not change radius, floor,
clearance, sampled duration or final hold requirements. Both final public runs
pass with those unchanged assertions. Grunt behavior retains its previous
argument. Fixed-facing TFO return behavior remains unverified/unresolved;
the control does not prove a BSP writer defect or its sole cause.

Evidence under `.local/respawn/phase2-atlas-navigation/`:

- `r1-first/`: initial one-way private atlas observation.
- `r1-public/` and `tfo-public/`: original fixed-facing goal/return controls.
- `r1-no-facing/` and `tfo-no-facing/`: final public configuration, both pass.
- `checks-public.json`, `initial-summary.json` and `paired-summary.json`:
  exact parameters, retained failure and final native/source fingerprints.
- `public-fixture/`: generator output with atlas-specific clearance checks.

The 278 MRVN tests pass. ARES runs 173 adapter tests with one skip; all 15 focused
navigation tests pass, including actor type/bounds and per-runtime settings.
This advances actual atlas NPC navigation beyond the previous floor-only sample.
Piloting, combat, default AI/animation settings, other titan types, dynamic
obstacles, broader maps and fixed-facing acceptance remain separate open gates.
