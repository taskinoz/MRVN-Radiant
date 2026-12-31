# Train Station combined local port

This is a pilot-only Northstar combination of the user's own Half-Life 2
`d1_trainstation_01` through `_06` BSPs. It is a static geometry adaptation;
campaign characters, physics puzzles, scripted sequences and teleportation are
not campaign ports. Converted Valve assets remain local. No redistribution
licence is granted and this map has not been published to Thunderstore.

The 0.2.0 layout restores the original section geometry and places the six
sections in separate sealed sky rooms. It removes the intrusive replacement
stairs and carved corridors from the rejected 0.1.0 prototype. Checked teleports
connect the original route in both directions; a laboratory/yard pair replaces
the campaign-only transfer near the original lab pad. Destinations have floor
and pilot clearance and lie outside return triggers. A cooldown prevents loops.

Latest output: `F:/MRVN-trainstation-combined/separated-v2`. The level is
`mp_source_trainstation_combined`; run `map mp_source_trainstation_combined tdm`.
The adjacent `.map` and `assets/` directory are editable in MRVN-Radiant.

Local recipes are under `.local/respawn/`: `build_trainstation_separated.py`,
`rebuild_trainstation_separated.py`, `audit_trainstation_isolation.py`,
`check_trainstation_separated.py`, `verify_trainstation_separated.py` and
`finalize_trainstation_separated.py`.
The cache inputs and intermediate scenes stay on F:, not in Git.

The latest validation artefacts live beside the map: `validation.json`,
`budget.json`, `visibility-coverage.json`, `isolation.json`,
`runtime-check/planning.json` and `runtime-check/report.json`. Planning validates
floor and standing-pilot clearance; verification exercises actual player
transfers, loop protection, team spawns, repeat loads and a stock-map transition.
Only reports with `passed: true` establish successful runtime verification.

The optional `_vis_structural_prefix` limits native R2 portal construction to the
explicit sky-room boundaries; `_blocksize` controls its initial grid. Meshes are
split along visibility-cell boundaries. The isolation audit follows traversable
portals from each section and rejects shared reachable cells or render objects.
The six sections pass this check. The map also passes record and all-visible
padded-index-budget checks. These opt-in settings do not change other maps' defaults.

AI disclosure: conversion and route-repair code and replacement geometry were
prepared with AI assistance. No AI navmesh is included; Titans and AI are disabled.

The earlier 0.1.0 layout remains under `combined-v1` for reference. Its successful
1,183 route samples did not establish that its intrusive stairs were an acceptable
adaptation. Those geometry changes are absent from 0.2.0. Some normal conversion
approximations remain, including reduced texture resolution and omitted moving
props. These checks do not certify multiplayer balance or campaign fidelity.

On 2026-12-03, all twelve links passed two real player transfers each, including
standing arrival clearance and a post-cooldown check for immediate loops. Both
teams spawned; the map reloaded in the same session and stock Glitch loaded
after it. Thirty fresh captures cover ground views and four elevated directions
per section. The spawn partition header must retain LF line endings; writing
`ENTITIES01` with Windows CRLF causes an engine load error.
