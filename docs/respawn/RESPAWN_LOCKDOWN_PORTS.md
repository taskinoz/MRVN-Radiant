# Lockdown preview ports

Built 2 December 2026 from the user's locally obtained Half-Life 2 Deathmatch
`dm_lockdown.bsp` (SHA256
`9bfc6f06d847fdff1c28b9a651a427422c6ae96f923462ad695296cc2a722261`).
These are local experimental ports, not redistributable Valve asset releases.
Conversion and verification used AI assistance.

## Builds

All paths below are relative to `.local/respawn/lockdown/`.

| Target | Candidate | Level | Verification |
| --- | --- | --- | --- |
| Northstar | `northstar-v11/MRVN.SourceLockdown` | `mp_source_lockdown` | Rendered, 8 floor traces and 8 pilot hulls pass; twice loaded then `mp_glitch` in one process |
| R1Delta | `release-tf1-v2/r1delta/MRVN.SourceLockdown` | `mp_source_lockdown` | Loads and spawns in isolated runtime; 8 floor traces and 8 hulls pass; world materials render as checkerboards |
| TFORevive | `release-tf1-v2/tfo/MRVN.SourceLockdown` | `mp_source_lockdown` | Loads and spawns with temporary Sentry workaround; 8 traces and 8 hulls pass; same checkerboard world materials |
| Apex S3/R5Reloaded | `apex-s3-v5/package` | `mp_mrvn_source_lockdown` | Rendered, 8 floor traces and 8 hulls pass; dedicated reload then stock `mp_rr_arena_composite` succeeds |

Northstar uses 209 meshes, 2 lightmap pages and approximately 379,590 padded
indices (12.07% of its limit). Apex uses 7 lightmap pages. Portal coverage
includes every world mesh. The compact shell stays within TF1's coordinate
limits. Both teams have four spawn sites, selected from Source deathmatch spawns.

## Local installation

Northstar: extract the Northstar ZIP into a test profile's `mods` directory;
run `map mp_source_lockdown tdm`.

R1Delta: extract the R1Delta ZIP into the game's `r1/addons` directory and add
`MRVN.SourceLockdown` to `r1/addonlist.txt`; run `map mp_source_lockdown`.
The default installed-app launch exited before MCP started. A subsequent run
using the existing owned `D:/Games/.ares-mrvn-r1` runtime loaded, spawned and
completed the probes with a 420-second harness timeout. All four engine captures
show checkerboard world materials, so rendering is not validated. The runtime
watermark identifies R1Delta v3.0 Longhorn Escrow 6. No navigation is supplied.

TFO was retried in `D:/Games/.ares-mrvn-tfo`, with the generated material mod
temporarily enabled alongside the two Titanfall1 content mods. The documented
`tfo_sentry_patch.py run` workaround restored the original DLL after execution.
The 180-second cold run timed out; the 420-second run finished with no harness
errors. Four reviewed window captures show the same checkerboard materials.
Both successful runs agree with the original floor heights within 0.04 units;
all eight standing hulls are clear. This does not certify full map traversal.

Apex: extract its ZIP into a separate R5Reloaded SDK 2.3 test runtime, preserving
`vpk`, `paks` and `platform`. Use a TDM playlist with map
`mp_mrvn_source_lockdown`. Alternatively install its unpacked `package` through
`stage_r5_map.py --level mp_mrvn_source_lockdown --output PACKAGE --game RUNTIME --install`.
The PakList references the owned Canyonlands, World's Edge and Flowstate packs;
it is not a dependency-free retail Apex package.

## Preview limitations

- Moving doors, buttons, breakables and physics entities are omitted. Static
  props are baked into world geometry and collision.
- Northstar translates the Source teleporter. The TF1/Apex variants do not
  translate Source gameplay triggers; these need target-specific scripts.
- Apex alpha-tested textures use a blended unlit approximation. Lighting has
  a strong cyan cast and is not an exact recreation of Source rendering.
- No AI navigation, Titan support, objective modes, custom loading screen or
  minimap. Northstar is pilot-only. The export's generic menu stage remains.
- Traces and screenshots sample the map; full traversal and escape testing
  remain outstanding. No claim of production readiness or complete parity.

## Rebuilding

Use `tools/respawn/build_source_ports.py` with `--name lockdown`, the source BSP,
owned HL2DM and HL2 game roots, native Northstar material templates, `--no-surf
--viewportals --coarse-visibility --sky-radius-min 4096`. The local diagnostic
`setup.py` prepares native templates from the owned game.

Feed that output to `build_source_variants.py --target r1` or `--target apex`.
The Apex variant also requires `--native-rpak` (decoded Season 3 lobby material
templates) and `--repak`. Supply `--remap install/Release/remap.exe` to both
builders. TF1 textures are generated from actual DDS albedos, not editor
placeholder PNGs. Native template data and game art must remain local.

Evidence is in `runtime-northstar-v1/`, `runtime-northstar-reload/`,
`runtime-apex-dedicated.json`, `runtime-apex-client/`, `runtime-r1-final-retry/`
and `runtime-tfo-warm-retry/`. Earlier failed attempts are retained separately.
The `release/` folder contains local archives, screenshots and checksums.
