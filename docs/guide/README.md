# Map maker’s guide

MRVN-Radiant is a level editor for Respawn’s Source-based games. Draw and save
your level in Radiant, compile it with `remap`, then use the packaging tools to
build the files your game loads. Keep the editable `.map` as your source. The
compiled `.bsp` contains the geometry, collision, lighting and other level data.

## Pick a game

| Game and runtime | What you can build today |
| --- | --- |
| Titanfall 1 with R1Delta | Experimental custom multiplayer maps. The tools build an add-on, a level script and a navigation graph. Local room loads and collision checks are recorded. |
| Titanfall Online with TFORevive | Experimental custom multiplayer maps using the same compiler format as Titanfall 1, with a separate mod layout. This is the project’s independent check of the Titanfall 1 format. |
| Titanfall 2 with Northstar | The most established custom-map workflow. Build a playable mod folder or a zip, with baked lighting and optional navigation and minimap generation. A packaged map has passed repeat loads in a clean Northstar profile. |
| Apex Legends Season 3 with R5Reloaded | Experimental custom maps with client and server packages. Staged maps have loaded and passed sampled collision checks on both sides. |
| Apex Legends with R5Flowstate | Experimental custom maps for a Season 30 client with a Season 3 server. The packager builds both sides. The recorded tests cover local play and sampled features. Multiplayer and switching between different maps still have open checks. |

Each target has its own assets, scripts and game modes. Use the named modded
runtime and check the features your map uses there. Test coverage varies by
runtime and feature. [Current results and open work](../respawn/GOALS.md)

## Choose a guide

- [Getting started](getting-started.md) covers tools, the first room, and running
  a packaged map in each game.
- [Map contents](map-contents.md) covers entities, assets, navigation, mod layouts
  and release checks.
- [Map formats](map-formats.md) explains editable and compiled files and the
  differences between games.
- [Compiler guide](compiler.md) explains `remap`, its options and its output.
- [Engine limits](engine-limits.md) lists how big a map can get in each game, and what
  to do when it is too big.

Keep extracted game files local. Ship your original work and reference retail
assets by name so the game can load them from the player’s installation.

For implementation details and test evidence, use the [Respawn research notes](../respawn/README.md).
