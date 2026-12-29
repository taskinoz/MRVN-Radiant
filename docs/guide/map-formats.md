# Map formats

A compiled map starts with a `.bsp`. It describes what the engine draws, where objects
collide, and what entities to load. Keep the companion files with it when moving or
packaging a map. The target determines which files the game expects and where it finds them.

| Target | BSP version | How this project delivers the map |
| --- | --- | --- |
| Titanfall 1 / R1Delta and Titanfall Online | 29 | Loose BSP and entity files in the addon's or mod's maps folder |
| Titanfall 2 / Northstar | 37 | Loose BSP for map discovery, plus a client VPK with map files and texture streaming data |
| Apex Legends Season 3 / R5Reloaded | 47 | Client and server VPKs with map files, plus a loose texture streaming file |
| R5Flowstate | 47 server, 52 client | Server VPK and two client RPaks built from the same compiled Season 3 map |

A VPK is an archive of game files. The map VPKs this project builds have a directory
file and a numbered data file. An RPak is an asset package used by Titanfall 2 and Apex.
It can carry materials, textures and, in Apex, models. A starpak holds data the game
streams on demand from a companion RPak, such as higher-resolution texture levels.
See [the packaging guide](../respawn/RESPAWN_BUILD_MAP.md) for the target layouts.

## Header and lumps

BSP stands for binary space partitioning, a way to divide a map into regions. The
Respawn variant begins with the four characters `rBSP`, followed by the format version,
map revision and maximum lump index (127). A **lump** is a numbered block of related
data. The header is 2,064 bytes, including 128 directory entries. Each entry records
an offset, byte length, lump version and a fourth 32-bit field that remap leaves zero.
For an embedded lump, the offset is measured from the start of the BSP. A zero length
in the directory means there is no embedded payload at that entry.

remap writes embedded lumps for versions 29, 37 and 47. Existing maps of those versions
can also have separate lump files. For example, `mp_example.bsp.0050.bsp_lump` supplies
lump `0x50`. The number in the filename is four hexadecimal digits. The repository's
BSP reader checks for these files beside the BSP and can opt in to the `.client`
variant. It reads a sidecar from byte zero. Keep sidecars with the corresponding BSP
when inspecting or staging a map.

Flowstate's client uses a header-only BSP with format version 52 in the low 16 bits of
the version word and a streaming flag of 1 in the high 16 bits. The numbered
`.bsp_lump.client` payloads live inside RPaks along with the header and entity files.
Each file becomes a `wrap` asset, an RPak entry that gives the engine a named file.
The packager converts selected records, including light probes and visibility tree
nodes, and splits the assets between `<map>_client_perm.rpak` and
`<map>_client_temp.rpak`. The client frees the temporary assets after startup.
See [the header reader](../../tools/remap/source/respawn/bsp_reader.h) and
[the Flowstate format notes](../respawn/RESPAWN_FLOWSTATE.md#client-bsp-52-against-season-3-47).

## Important lumps

The numbers below are hexadecimal. A shared number identifies a job across versions.
Use the target's record layout when reading its contents. The Flowstate column describes
the client files produced by the packager. Its server uses the Season 3 layout and
keeps the lumps needed by the server.

| Job | Titanfall 1 / TFO (29) | Titanfall 2 (37) | Apex Season 3 (47) | Flowstate client (52) |
| --- | --- | --- | --- | --- |
| Geometry | `0x03` positions, `0x1E` normals, `0x4F` triangle indices, `0x50` meshes, `0x51` mesh bounds | Same numbers | Same numbers. `0x03` also holds float collision vertices | Same numbers, packaged as sidecars |
| Materials | `0x02` texture data, `0x2B` name strings, `0x2C` name offsets, `0x52` material sort records | Same numbers | `0x02` texture data, `0x0F` surface name strings, `0x52` material sort records | Same as 47 |
| Collision | `0x01` planes, `0x55–0x5F` collision grid and brushes, `0x42`, `0x44`, `0x45` triangle collision, `0x1D` physics collision | Grid, brush and triangle collision at the same numbers | `0x10` contents masks, `0x11` surface properties, `0x12–0x13` collision tree and leaf data, `0x14` packed vertices where used | Same numbers as 47 |
| Visibility | `0x6A–0x6C` cell tree, cells and portals, `0x77–0x79` bounds tree and object references | Same numbers | Same numbers, plus `0x25` cumulative cell tree object counts | Same numbers as 47, with converted bounds tree nodes |
| Lighting | `0x36` world lights, `0x53` lightmap headers, `0x62` sky lightmaps, `0x65–0x68` probe data, `0x69` realtime-light data | Same numbers, plus `0x7A` realtime-light page data | Same main groups as 37 | Same main groups, with converted probe and realtime-light data |
| Entities | `0x00` embedded entity text, `0x18` list of partitions | Same numbers | Same numbers | Same numbers |
| Cubemaps | `0x2A` sample records, `0x28` embedded pakfile with generated VTF textures | Same numbers | Same numbers | `0x2A` samples with `0x2B` ambient scales when generated. The textures become RPak `cube` assets streamed from a starpak |
| Models | `0x0E` world and brush models, `0x23` game lump with the `sprp` static-prop section | Same numbers | Same numbers | Same numbers |

A mesh is a batch of triangles. Its indices point to vertices, and its material
sort record helps select the material and lightmap page. A cell is a region of
space and a portal connects two regions. Together with object bounds, they let the
engine skip geometry the camera cannot see. Apex uses a bounding volume hierarchy
(BVH) to narrow collision tests to nearby geometry.

A lightmap stores precomputed lighting across a surface. A light probe samples the
lighting at a point for models and characters. A cubemap is a six-sided image used
for reflections. A BSP brush model is made from map geometry. A static prop record
stores a path and placement for a model supplied by the game's assets.
See [lump definitions](../../tools/remap/source/lump_names.h),
[static-prop records](../respawn/RESPAWN_GAME_LUMP.md) and
[visibility and collision details](../respawn/RESPAWN_TRICOLL_PORTALS.md).

## Companion files

- **Entities.** The BSP holds the main entity text, including `worldspawn`. Its
  partition list names the groups stored separately. remap writes the nonempty
  partitions as `<map>_env.ent`, `<map>_fx.ent`, `<map>_script.ent`,
  `<map>_snd.ent` and `<map>_spawn.ent`. These are key-value text with an
  `ENTITIES01` header in Titanfall and an `ENTITIES02 num_models=…` header in
  Apex. [Entity file writer](../../tools/remap/source/bspfile_abstract.cpp)
- **Navigation.** A navmesh describes walkable polygons for a character size, called a
  hull. Titanfall 2 and Apex use `maps/navmesh/<map>_<hull>.nm`. Flowstate uses the
  Season 3 navmesh. An AIN is a separate node graph in `maps/graphs/<map>.ain`.
  Titanfall 1 and TFO use it for AI navigation. The Northstar tools can also build an
  AIN from the Titan navmesh for script lookups, including Titan and drop pod spots.
  [Navmesh guide](../respawn/RESPAWN_NAVMESH.md) ·
  [Titanfall 1 navigation](../respawn/RESPAWN_TF1_NAVIGATION.md)
- **Texture streaming.** The `.stbsp` tells Titanfall 2 and Apex Season 3 which
  texture resolutions can be seen from which areas. Without those records, streamed
  textures can stay blurry. Package it inside the Northstar client VPK or loose at
  `stbsp/<map>.stbsp` for R5Reloaded.
  [Texture streaming notes](../respawn/RESPAWN_TEXTURE_STREAMING.md)
- **Runtime assets.** The material name in the BSP resolves to a VMT material and VTF
  textures in Titanfall 1 and TFO, or material and texture assets in RPak v7 in
  Titanfall 2 and RPak v8 in Apex. Titanfall uses MDL model files. Apex packages
  RMDL models in RPaks. Flowstate needs assets built for its Season 30 client.
  [Material templates](../respawn/RESPAWN_MATERIAL_TEMPLATES.md) ·
  [Apex materials](../respawn/RESPAWN_APEX_MATERIALS.md)

```mermaid
flowchart TD
    MAP["Editable .map and compiler assets"] --> REMAP["remap"]
    REMAP --> BSP["Compiled .bsp with numbered lumps"]
    REMAP --> ENT[".ent entity partitions"]
    REMAP --> ST[".stbsp texture streaming (37 / 47)"]
    BSP --> NAV["Navigation tools produce .ain or .nm"]
    BSP --> PKG["Loose files or VPKs, depending on target"]
    ENT --> PKG
    ST --> PKG
    NAV --> PKG
    BSP --> FS["Flowstate packager"]
    ENT --> FS
    FS --> SERVER["Server VPK with version 47 BSP and .ent files"]
    FS --> CLIENT["Client RPaks with version 52 header, lump sidecars and .ent files"]
    FS --> CUBE["Client starpak with reflection textures"]
```

See [the compiler guide](compiler.md) for the inputs, compile stages and outputs.
