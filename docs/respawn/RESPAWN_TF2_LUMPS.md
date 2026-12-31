# Titanfall 2 lumps added in November 2026

The [17 November support audit](RESPAWN_MAP_SUPPORT_AUDIT.md) recounts 74 explicit
payload write paths plus seven named lumps empty in eight surveyed v37 maps.
The resulting 81/81 is surveyed lump representation, not full game compatibility.
The implementation notes and earlier native tests below retain their original
scope; navigation, gameplay, packaging and visual equivalence need separate gates.

remap now writes every Titanfall 2 lump that retail maps fill. Triangle
collision bevel indices use a functional rule rather than retail's exact selector. Layouts were read from the six retail samples in
`.local/respawn/samples/tf2-*` (Coliseum, Colony, Glitch, Homestead, Live Fire
Stacks, Lobby). Compiled maps were checked with `validate_records.py`, the 26
compiler regressions, and in game on Jump Academy 2 (TF2) and Trainstation (HL2).
The in-game checks covered loading, spawns, displacement collision and rendering.

| Lump | Status |
| --- | --- |
| 0x1D PHYSICS_COLLIDE | The 16-byte terminator (`-1, -1, 0, 0`) every retail map has |
| 0x2A CUBEMAPS, 0x28 PAKFILE | Generated; see below |
| 0x66 STATIC_PROP_LIGHTPROBE_INDICES | One probe per static prop |
| 0x06, 0x07 LIGHTPROBE_BSP_NODES / REF_IDS | Axis-aligned probe lookup BSP |
| 0x64 CSM_OBJ_REFERENCES | Light-space tree of static props |
| 0x7D SHADOW_MESH_ALPHA_VERTICES | `surfaceparm alphashadow` casters |
| 0x59, 0x5A CM_PRIMITIVES / BOUNDS | Grouped collision primitives |
| 0x44 TRICOLL_NODES | Noded triangle collision for patches |
| 0x61 TRICOLL_BEVEL_INDICES | Supporting-plane rule, natively checked against brushes; see open questions |

LEAF_WATER_DATA, WORLD_LIGHT_PARENT_INFOS, PHYSICS_LEVEL, PHYSICS_TRIANGLES and
VERTEX_RESERVED_5-7 are empty in every surveyed map and stay empty, with the
retail lump versions.

## Cubemaps

- **CUBEMAPS:** 16 bytes per cubemap: int32 origin, then a zero. `env_cubemap`
  entities are compiled in and removed from the entity files, as retail has none.
  Without any, remap places one 64 units above the first `menu_` anchor and one 64
  units above the average human spawn.
- **Meshes:** byte 11 of each mesh is its cubemap. Lit meshes (flags `0x200`,
  `0x000`, `0x600`) take the highest-priority `envmap_volume`'s, else the cubemap closest
  to the whole brush side's centre among those in front of its plane (Valve's
  `Cubemap_FindClosestCubemap`), else the closest; curved meshes take the closest. Unlit
  (`0x400`) and sky meshes take -1. Material sorts always store cubemap 0. remap chooses per face, before
  meshes merge, and merges only faces with the same cubemap: the centre of a merged room says nothing about a
  volume around one corner of it.
- **Texture:** `materials/maps/<map>/cubemaps.hdr.vtf` in a stored ZIP whose
  comment is `XZP1 0` padded to 32 bytes; offsets are relative to the lump. The
  VTF is version 7.5, 256x256 faces, flags `0x420C`, format 66 (BC6H unsigned),
  9 mips, one frame per cubemap, reflectivity 0.2, bump scale 1. Data is mips
  smallest first, then frames, then the six faces. Three resources: `0` (image
  offset), `CMA` and `CRC`.
- **Faces:** the standard D3D cube order and orientation (+X, -X, +Y, -Y, +Z, -Z),
  sampled with Source world vectors directly. Face seams of decoded retail
  cubemaps join under this mapping (error 0.008 against 0.14 mirrored).
- **Contents:** each face is ray traced at 256x256 against the bake's occluding
  brushes. Hits take the bake's radiance grid (albedo times all light); misses take
  a stand-in for the visible sky (`_cubemapsky "r g b"` sets it), without a sun disc.
  Mips are convolved with a cosine lobe fitted to retail. Worldspawn `_cubemapscale`
  multiplies the result. See RESPAWN_LIGHTING.md, "Slots, bounce, probes and cubemaps
  against retail".
  `respawn/bc6h.h` encodes mode-11 BC6H blocks; a GPU round trip through D3D11's
  BC6H decoder confirmed the bit layout.
- **CMA:** one float per cubemap, inline (`CMA\x02`) for a single cubemap: the
  reciprocal of the ambient light there, at most 1000. See the rule in
  [RESPAWN_FLOWSTATE.md](RESPAWN_FLOWSTATE.md) (TF2 uses Rec. 601 weights).
- **Models:** the low 16 bits of a probe reference's last field (0x68) are the cubemap
  its models reflect (Glitch: the nearest for all 73,760 references); the upper 16 are
  uninitialised in retail.
  `CRC` is written as 0; it matches no CRC32 of the file.
- **Path fix:** builds before 4 November 2026 named the texture
  `materials/maps//cubemaps.hdr.vtf`: remap's `mapName` is empty when no map
  shader file exists. The engine could not find it, so those cubemaps were
  never used. The level name now comes from the compiled map's path.

## Light probes

- **Static props:** the probe lump starts with one probe per static prop, at its
  lighting origin (or 32 units above its origin), then the environment's own
  probes. The parent record's range covers only the latter (Glitch:
  `firstProbe 16183` = prop count), but tree references are absolute and include
  the prop probes. 0x66 is one uint32 per prop, a permutation of `0..n-1`.
- **Probe BSP (0x06):** 24-byte nodes, plane normal, distance, then two children.
  Traversal takes the second child when `n.p - d >= 0`, otherwise the first; every
  sampled retail reference lands in its own leaf this way. A child with bit 31 set
  is a leaf: `0x80000000 | count << 25 | index`. Count 0 means one
  LIGHTPROBE_REFERENCES index; otherwise `count` (2-12) entries of 0x07 starting at
  `index`, each a reference index. Retail splits along world planes; remap uses
  axis-aligned median splits with leaves of at most 8 references.

## Cascaded shadow objects

The CSM tree (0x63) uses the cell AABB node layout. Its references (0x64) are
object ids, the same namespace as OBJ_REFERENCES: meshes, then static props
starting at the first sky mesh rounded up to 64. Retail trees hold about one
object in fifteen, so remap includes static props only; world geometry casts
through the shadow meshes. Node bounds are in light space. Fitting retail
object centres to their leaves gives an exact rotation: z = -sun,
x = normalize(sun.y, -sun.x, 0), y = z x x.

## Alpha shadows

Shadow meshes hold only triangles the sun reaches, from either side
([measurements](RESPAWN_LIGHTING.md#shadow-casters-and-probes-against-retail-25-december-2026)).

Alpha shadow meshes have `opaque` 0 and a material sort, and index 20-byte
vertices (position, texture UV) in 0x7D. Their indices follow the opaque meshes'
in SHADOW_MESH_INDICES. remap writes one per material sort for surfaces whose
shader has `surfaceparm alphashadow`.

## Collision

- **Brush bevels:** CM_BRUSHES separates non-discard and total non-axial plane
  counts. The shared emitter now retains inherited edge bevels after the actual
  cuts, sets side flag `0x4000`, and regenerates them after convex merging.
  Independent box sweeps and a 172-case native TF2 run validate this path; full
  retail generation parity is still open. See
  [the brush-bevel study](RESPAWN_TRICOLL_PORTALS.md#cm-brush-bevel-output-5-november-2026).

- **Primitive groups:** a geo set with more than one primitive stores
  `first << 8 | contents`; every primitive in the set shares that contents.
  Primitive bounds parallel the primitives. remap groups a grid's primitives
  once, by contents and home cell, at most eight per group, and gives each cell
  every group it overlaps. Jump Academy 2 went from 55,845 geo sets to 45,709.
- **Triangle collision:** each patch becomes headers of up to 300 triangles. Every
  triangle has its own three vertices, so the 10-bit base and 7-bit deltas stay in
  range. Headers over three triangles carry `4 * ((n + 3) / 6)` nodes, each the
  header's packed bounds. Triangle bits 28-29 hold the lowest-Z vertex, and bit 30
  which of the other two is highest. This follows apex-to-titanfall-2's
  `native_triangle_collision.py`, which verified the flags on all 662,080
  Homestead triangles. Jump Academy 2 went from 19,104 headers to 1,194, and all
  13 sampled displacement floors collided at their surface height in game. TF1
  uses the same layouts and now gets patch collision too. Height ties now
  select the first minimum and last maximum vertex, so flat triangles encode
  nibble 4. On 19 retail maps 229 of 8,363,100 triangles differ, and those look like faults
  in retail's files rather than another rule; see
  [the exceptions](RESPAWN_TRICOLL_PORTALS.md#height-flag-exceptions-26-december-2026).
- **Brush entities, turned and moving ones, and hull shapes** are checked in Northstar:
  [collision breadth](RESPAWN_TRICOLL_PORTALS.md#tf2-collision-breadth-26-december-2026).

The portal generator now shares the native 1,022-cell budget with TF1. Its cells
are whole BSP subtrees (since 6 November 2026; see
[RESPAWN_TRICOLL_PORTALS.md](RESPAWN_TRICOLL_PORTALS.md)), retaining the full
classification BSP and external portals. The two-format stress
fixture keeps a sealed divider disconnected and retains an authored hint across
34 sampled crossings. Protected interfaces survive alternate merge paths. TF2
shader flags now expose `hint`, `skip` and `areaportal`; runtime area-portal
opening/closing remains unimplemented. A native Northstar run of the budgeted
stress graph (1,022 cells / 6,970 directed portals) passed floor/divider/open/hint
traces and three rendered camera views with a stock material on 4 November 2026.
This verifies the tested graph, not full culling parity.
See [portal research](RESPAWN_TRICOLL_PORTALS.md).

- **Bounds, straddle groups, side bits and material flags** follow the TF1 rules; see
  [RESPAWN_TF1_LUMPS.md](RESPAWN_TF1_LUMPS.md#record-fields-against-retail-25-december-2026).
  With 90 turned slabs and 12 patches, 600 of 600 traces and sweeps in Northstar are the same as
  with the axis-aligned boxes remap wrote before.

## Open questions

- **Bevel indices (0x61):** per triangle, a range of 11-bit ids starting at its
  bevel start. The triangle word's bits 24–27 give the count; values below 15
  identify that many triangles in the same header. In all six sampled retail
  maps, every such id is below that header's triangle count. Count 15 denotes
  chained references to other headers; see [the collision notes](RESPAWN_TRICOLL_PORTALS.md).
  Geometric selection remains unresolved. In a coordinate-based Coliseum
  sample, 12,658 of 20,067 unique ordinary references from individual source
  triangles targeted triangles with no exactly shared vertex. Those references
  cannot be generated reliably by assuming vertex or edge adjacency. remap
  writes the shared-vertex supporting-plane rule instead; native sweeps show it
  matches or approaches native brush contacts and never passes them. See
  [production triangle bevels](RESPAWN_TRICOLL_PORTALS.md#production-triangle-bevels-and-header-grouping-6-november-2026).
  Byte parity with retail's lists remains open; the functional rule is kept
  (GOALS TF2-08: no game builds bevels).
- **CMA:** settled; see above and GOALS TF2-15.
- **Cubemap choice:** settled for brush sides (see "Meshes" above; 70-93% of flat meshes on
  five maps, from 14-75%). Forwardbase Kodai still differs: retail uses cubemap 2 almost
  everywhere.
