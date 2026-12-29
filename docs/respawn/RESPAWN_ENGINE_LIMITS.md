# Engine limits: evidence

The readable version is the guide's [Engine limits](../guide/engine-limits.md) page.
This note holds the code behind it.

Method (29 December 2026): find each engine's own limit message, follow the
reference to it, and read the comparison just before. All values are **read
statically**. No map was built past a limit to see it fail, except where noted.

| Binary | SHA-256 |
| --- | --- |
| Titanfall Online `Bin/engine.dll` | `39e2a1c83b7bea3fa1a2f98ecc6cde3016e3567a1bc89cf8926d8a613dc62ad1` |
| Titanfall Online `Bin/server_local.dll` | `8dabdd4f46218bdd72bd9c4ea53d24178c7974ec4277f6872f671ac1fe99dd7b` |
| Titanfall 2 `engine.dll` | `58eb1a1b44b30275bdd21368de264d856bc310d37d93a0f76f111f0026913487` |
| Titanfall 2 `server.dll` | `a5ca3a25c8ae56952a26141b0f6cdcb6c19086c8c39013f7cb345d5d723661af` |
| Apex Season 3 `r5apex.exe` (R5Reloaded) | `3d0c8e3fd688f09b7e31466de515ed03a4215696256947c9f429b31bfdc59a45` |

RVA of the comparison and the value; an error follows when the count is greater,
unless noted. `r5apex_ds.exe` (`1185736f…`) has the same values at the same RVAs.

| Message | TFO | TF2 | Apex S3 |
| --- | --- | --- | --- |
| `Map coordinate extents are too large!!` | `0x2b88d7`, ±32,768 | `0x119936`, ±65,536 | `0x3133d4`, ±65,536 |
| `Too many static props in map` | `0x29fef2`, `0xa000` | `0x1b130c`, `0xdfff` | `0x290622`, `0x7a120` |
| `Too many world lights` | `0x18aec1`, `0xfe0` | `0xcc526`, `0x3fe0` | `0x24c86d`, `0x3fe0` |
| `Map has too many textures` | `0x242434`, `0x800` | `0x127a9e`, `0x800` | `0x254d71`, `0x800` |
| `Map has too many models` | `0x243e17`, `0x400` | `0x12792b`, `0x400` | message absent |
| `num_entities == MAX_MAP_ENTITIES` | message absent | `0x229fc`, `0x13880` | message absent |
| `Too many entity partitions` | message absent | `0x22123`, 16 | `0x1df924`, 16 |
| `CL_CopyNewEntity: … MAX_EDICTS` | `0x12baa1`, `0x1000` | `0x6fb8e`, `0x1000` | `0x2bb0de`, `0x4000` |
| World indices per frame | not looked for | `0xb72af`, `0x300000` | `0x22ccca`, `0x900000` |
| World batches per frame | not looked for | `0xb7304`, `0x800` | [2,048](RESPAWN_APEX_S3.md#culling-measured-26-december-2026) |
| `Too many path nodes in map` (server; stops at the value) | `0x63d65f`, 4,000 | `0x380505`, 8,000 | `0xf1cff2`, 8,000 |
| `Node %d has too many links` (server; stops at the value) | not found | `0x38076e`, 30 | not found |
| `Too many AI hints` (server) | not found | `0x38feb8`, 2,000 | `0xf29198`, 2,000 |

- **Entity slots** are what a client accepts. How many of them the server keeps for
  itself or for entities that are not sent to clients was not read.
- **R1Delta** refuses maps past ±16,384 with the same coordinate message, seen in game
  ([notes](RESPAWN_TF1_LUMPS.md)). It runs its own engine build, so its other values can
  differ from TFO's; they were not read.
- **Material sorts:** TF2's loader is reported to hold 8,192
  ([Gravemind audit](RESPAWN_GRAVEMIND.md)); not checked again here.
- **Flowstate's** Season 30 client was not read.
- **Format limits** are the checks in `remap`'s sources: `convex_cells.h`,
  `titanfall_collisions.cpp`, `titanfall_vis.cpp`, `titanfall_physics.cpp`,
  `titanfall2_cubemaps.cpp`, `titanfall2_vis.cpp`, `apex_legends_collisions.cpp` and
  `apex_legends_lighting.cpp`.
- **Apex's 32 lightmap pages** are measured: 43 pages crashed the client, 28 worked
  ([notes](RESPAWN_MINECRAFT_APEX.md)). The exact number in the code was not found.
- `remap` does not check the engine's static prop, light, texture or model limits yet.
