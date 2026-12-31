# MRVN-Radiant

> **This is a fork with AI-generated changes.** The Respawn tools, research notes
> and compiler changes added here were produced with AI; see [AI.md](AI.md). The
> original, human-built editor is
> [MRVN-Radiant/MRVN-Radiant](https://github.com/MRVN-Radiant/MRVN-Radiant).

The open-source, cross-platform level editor for Respawn Entertainment Source based games.

The [map maker’s guide](docs/guide/README.md) covers building, testing and packaging your first map.

MRVN-Radiant is a fork of NetRadiant-custom (GtkRadiant 1.4 &rarr; massive rewrite &rarr; 1.5 &rarr; NetRadiant &rarr; NetRadiant-custom &rarr; this)

<div align=left>
<a href="AI.md"><img alt="AI: generated Respawn tools" src="https://img.shields.io/badge/AI-generated_Respawn_tools-8957e5?style=for-the-badge"></a>
<a href="https://github.com/taskinoz/MRVN-Radiant/actions/workflows/build.yml"><img alt="GitHub Workflow Status" src="https://img.shields.io/github/actions/workflow/status/taskinoz/MRVN-Radiant/build.yml?branch=main&style=for-the-badge"></a>
<a href="https://github.com/taskinoz/MRVN-Radiant/releases/tag/prerelease"><img alt="Pre-release" src="https://img.shields.io/badge/download-pre--release-orange?style=for-the-badge"></a>
</div>

## Supported games
- Titanfall 1 / [R1Delta](https://r1delta.net/) and Titanfall Online / [TFORevive](https://tforevive.net/) (same BSP v29 compiler target)
- Titanfall 2 ( [Northstar](https://northstar.tf) )
- Apex Legends Season 3 ( [R5Reloaded](https://r5reloaded.com/) )
- Apex Legends with R5Flowstate (Season 30 client, Season 3 server)

## Status

One command builds, lights, checks and packages a map for any of the five:
[`tools/respawn/build_map.py`](docs/respawn/RESPAWN_BUILD_MAP.md), also in the editor's **Build** menu.
The same room built with one compiler passes the same 14 collision checks in all five games (last run 1 January 2027).

| Game / runtime | Works, checked in game | Known limits |
| --- | --- | --- |
| Titanfall 1 / R1Delta and Titanfall Online / TFORevive | Collision, physics, water, baked light, cubemaps, visibility, soldiers and Titans, game modes, evacuation, minimap. Four R1Delta clients played one map together | No session yet with several people |
| Titanfall 2 / Northstar | The most used path: all of the above except floating objects, plus navmeshes, dropship intro, menu stage, texture streaming. See [custom maps](https://github.com/taskinoz/Titanfall-2-Custom-Maps) | Baked light and cubemap choice are close to retail's, not equal |
| Apex Legends Season 3 / R5Reloaded | Collision, light, own materials and models, visibility, navmeshes, triggers, minimap and loading screen. Two clients played one map together | Levels must be named `mp_mrvn_*` |
| Apex Legends / R5Flowstate | Collision, light, own materials, props and animated models, navmeshes, minimap | The server fails when changing to another map, also with stock maps. Not tried with several clients |

The [goal list](docs/respawn/GOALS.md) has the evidence for each item and what is still open.
The [engine limits](docs/guide/engine-limits.md) say how big a map can get.

TF1 and TFO share `remap -game titanfallonline`; Titanfall 2 uses `-game titanfall2` and both Apex targets
`-game apexlegends`. A shared BSP version does not mean shared assets, scripts or packaging. Retail online
services and other builds of these games are not supported.

Research notes live in [docs/respawn](docs/respawn/README.md). Start with the
[goal list](docs/respawn/GOALS.md),
[lighting](docs/respawn/RESPAWN_LIGHTING.md), and
[source attribution register](docs/respawn/RESPAWN_SOURCES.md).

## Other tools
- [bsp_tool](https://github.com/snake-biscuits/bsp_tool)
    - A Python library for analyzing .bsp files

- [bsp_regen](https://github.com/snake-biscuits/bsp_regen)
    - `Titanfall -> Titanfall | 2` Map Converter

- [MRVN-Explorer](https://github.com/MRVN-Radiant/MRVN-Explorer)
    - A OpenGL/ImGui respawn bsp viewer
