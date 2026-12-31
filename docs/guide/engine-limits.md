# Engine limits

Every game stops loading or stops drawing when a map passes certain sizes. This
page lists the limits we know, what happens when you pass them, and what to do
about it. A **hard limit** is a check in the game's own code. A **format limit**
is the largest number a field in the compiled map can hold. A **recommendation**
is a value this project keeps to because it is known to work.

The hard limits were read from the game files, not measured by loading a map past
each one. [Where each number comes from](../respawn/RESPAWN_ENGINE_LIMITS.md)

## Limits by game

"Not found" means we have not found the number. It does not mean there is no limit.

| Limit | Titanfall 1 (TFO engine) | Titanfall 2 | Apex Season 3 |
| --- | ---: | ---: | ---: |
| Map edge, each way from the centre | 32,768 units | 65,536 units | 65,536 units |
| Static props | 40,960 | 57,343 | 500,000 |
| World lights | 4,064 | 16,352 | 16,352 |
| Texture data records (roughly, materials) | 2,048 | 2,048 | 2,048 |
| Brush models: the world plus each brush entity | 1,024 | 1,024 | Not found |
| Entities in the map's entity lists | Not found | 80,000 | Not found |
| Entities a client can track at once | 4,096 | 4,096 | 16,384 |
| World indices drawn in one frame | Not found | 3,145,728 | 9,437,184 |
| World draw batches in one frame | Not found | 2,048 | 2,048 |
| AI path nodes | 4,000 | 8,000 | 8,000 |
| Links from one AI path node | Not found | 30 | Not found |
| AI hints | Not found | 2,000 | 2,000 |

- **R1Delta** is stricter than TFO about size: it refuses a map past 16,384 units.
- **R5Flowstate** uses the Season 3 server, so the server-side limits are the
  Apex ones. The limits of its Season 30 client have not been read.
- **Keep every map inside 16,384 units** in each direction. That works in every
  game, and `remap` warns about it for Titanfall 1.

## What the limits mean

### Drawing: indices and batches

The game draws the world as triangles. Each triangle uses three **indices**, and
a mesh with an odd number of triangles costs three more. In Titanfall 2 that
allows about one million world triangles in view at once. When a view needs more,
the rest is not drawn and parts of the map vanish.

A **batch** is a run of meshes that share a material and lighting. After 2,048
batches the rest of the view is missing too.

These limits count what is in view, not the whole map. **Visibility cells** divide
the map so the game can skip areas you cannot see. 13 of the 36 retail Titanfall 2
maps hold more world indices than one frame allows and rely on this.

Check a Titanfall 2 map with the command below. It adds up the whole map, so a
result over 100% means the map depends on its cells.

```sh
python tools/respawn/audit_tf2_budget.py maps/mp_example.bsp --engine PATH_TO_TITANFALL2/bin/x64_retail/engine.dll
```

### Entities

The entity number that matters most is how many exist at once while playing.
Players, soldiers, weapons, doors, triggers and script objects all count. Leave
plenty of room, because the game mode adds its own. Static props and baked lights
are part of the map and do not use these slots.

### Lights and props

The limits are high enough that few maps reach them. Compile time and file size
usually matter first. Lights marked `realtime` cost performance on every frame.

## Limits in the compiled map

`remap` stops with an error, or falls back to a simpler result, when a map passes
one of these.

| Item | Limit | Games |
| --- | ---: | --- |
| Visibility cells | 1,022 | All |
| Cubemaps | 127 | Titanfall 1 and 2 |
| Cubemaps | 255 | Apex |
| Vertices in one mesh | 65,536 | Titanfall 1 and 2 |
| Collision brushes in the map | 65,536 | Titanfall 1 and 2 |
| Slanted (non-axial) sides on one brush | 255 | Titanfall 1 and 2 |
| Static props the visibility data can refer to | 65,536 | Titanfall 1 and 2 |
| Length of a static prop's model path | 127 characters | Titanfall 1 and 2 |
| Different surface types in the physics data | 127 | Titanfall 1 |
| Different surface types in the collision data | 2,048 | Apex |

The static prop number is higher than what the Titanfall engines load. Go by the
first table.

## Recommendations

| Item | Keep to | Why |
| --- | --- | --- |
| Apex lightmap pages | 32 or fewer | A 43-page map crashed the client; a 28-page map worked. Raise `_remap_luxelsize` to get fewer pages. |
| Titanfall 2 texture pak | Small, or large textures in a starpak | A 49 MB uncompressed pak showed only blurry textures. An 8 MB compressed one was fine. |
| Titanfall 2 texture size | At least 4×4 pixels for BC1 | A smaller one hangs the load. |
| Texture width and height for Apex | Multiples of 4, up to 4,096 | The material tool requires it. |

## When you hit a limit

remap now stops at export when the map exceeds the static prop, texture data
or world light limits, or the brush model limit on Titanfall. It also rejects
an Apex collision table that would reuse the wrong contents or surface.
The one-step build warns about an over-budget all-visible index count.
Check the busiest view in game before cutting geometry from a map with portals.

| Message or symptom | Likely limit | What to do |
| --- | --- | --- |
| `Map coordinate extents are too large!!` | Map edge | Move everything closer to the centre, including the sky room and menu stage. |
| `Map has too many models` | Brush models | Merge brush entities, or turn ones that never move into world brushes. |
| `Map has too many textures` | Texture data | Use fewer different materials. |
| `Too many static props in map` | Static props | Combine small props into one model, or remove hidden ones. |
| `Too many world lights` | Lights | Remove lights that barely show, or use a glowing material. |
| `Too many path nodes in map` | AI path nodes | Use a coarser or smaller AI graph. |
| Walls or floors vanish from some views | Indices or batches | Add solid walls between areas so the map splits into cells. |
| The Apex client crashes while loading | Lightmap pages | Raise `_remap_luxelsize`. |

[Compiler guide](compiler.md) · [Map contents](map-contents.md) ·
[Visibility research](../respawn/RESPAWN_TRICOLL_PORTALS.md)
