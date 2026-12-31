# Map compatibility review, 30 December 2026

Baseline is main at 9d45a71. Paths below are relative to tools/respawn unless
specified. The active experimental/rbsp54-season31 checkout at acdeb9d also
contains uncommitted changes. Its test results apply to that working copy only.
This review covers the build and release paths, selected compiler limits,
runtime evidence and automated checks. The findings below describe the
original review. The follow-up records changes and game sessions separately.

## Implementation and checks, 30 December 2026

All evidence paths in this section are under `.local/respawn/` unless given
as absolute paths. The experimental checkout includes the Flowstate changes
from main and retains the Season 31 streaming parameters.

* **Teleport fixtures.** Kept the campaign filter. The original BSPs in
  `surf-collection/downloads/` contain 40, 47 and 129 player-enabled triggers
  for Beginner, Me and Utopia respectively. The converter produced 40, 46
  and 648 destination rows. Alternatives can produce multiple rows per
  trigger. These counts do not prove every route is playable. Tests now
  cover missing flags, zero, NPC-only, disabled, explicit repairs and jail
  choices.
* **Navigation and verification.** Build reports include failed hulls and
  missing prop models. Required hulls gate packaging. Strict Northstar and
  R5Reloaded builds need a game inventory. The R5 check first caught a
  missing wall in `compat30-native/r5.log`. Providing a material pak passed
  in `compat30-native/r5checked.log`. Strict Flowstate compares world GUIDs
  with the client and model GUIDs with both paks. Retail-only dependencies
  outside those paks cannot be established by that check.
* **Collision and limits.** Reject overflowing contents masks at insertion
  for both BVH and surface callers. Reject overflowing surface properties.
  Titanfall keeps the conservative bevel fallback in ordinary builds.
  Strict builds reject drops. In `compat30-final/{titanfallonline,titanfall2}/`
  the 1,023 brush entities plus world passed and 1,024 plus world failed
  before writing a BSP. See `limit1023-check.log` and `limit1024-check.log`.
  No deliberately invalid file was loaded into a game.
* **Validation.** The v37 check reads declared partitions and brush model
  references. The v52 check compares the client header with wrap file names,
  lengths and lifetimes, including the shortened RTL payload. Manifest
  warnings and unchecked records are retained. Index counts are conservative
  estimates, not measurements of individual frames.
* **In game.** Sentry-patched TFO completed Box, Angel City and Boneyard
  (`compat30-tfo-mp_*/report.json`). Northstar loaded Stacks and Coliseum
  twice each, then the new one-ship-per-team fallback fixture, retail
  Coliseum and the fixture again. See `compat30-games.log` and
  `compat30-native/ns{0,1,2}.png`. An HTTP disconnect occurred during
  harness shutdown. All four paired captures were written. This was a
  single-client check. Flowstate loaded the layer-mask and HUD test with
  three captures and no errors at
  `F:/mrvn-light-ab/flowgaps/blendmaskminiCompat30/run/report.json`.
* **Automated results.** `compat30-verified-final.log` reports 647 tests,
  two skips, no failures. All 124 initial compiler fixtures passed
  (`compat30-final.log`). Separate validation covered 60 v29, 54 v37
  and 37 v47 outputs, including the model-limit controls.

The fresh packages and runtime reports are under `compat30-native/`.
The TFO test (`custom-tfo/report.json`) completed 16 drops on the new
v29 map. R1Delta exited during the initial runs with an older Quake addon
enabled. With that addon disabled in the isolated runtime the same map
completed on the first try (`clean-mp_quake_e1m1/report.json`). The
original addon list was restored. This comparison does not identify a
specific conflicting asset. Flowstate loaded the strict 2.1.3 package
with five hulls, three captures and no frame warnings
(`custom-flow/report.json`). The restored mods.vdf matches its backup.

The Northstar post-spawn view exposed an unmarked sky when the project had
no editor definition for `textures/tools/toolsskybox`. The compiler now sets
the stock sky flags only in the missing-shader path. Compare the same camera
in `compat30-native/ns-world0.png` and `compat30-native/ns-sky0.png`.
Lit texels with realtime lights increased from 12 to 55,051. The two new
stock-sky portal cases bring the final compiler run to 126 passing cases
(`compat30-stock.log`).

**Apex S3 map changes: closed on 31 December, see the next section.** What 30 December showed: the existing Coliseum to Survival Games
to Coliseum sequence completed (`compat30-games/r5-*.json`). The new strict
package reached full client sign-on. Switching back from Coliseum crashed
at r5apex.exe +0x5C93F6, also with the corrected sky and a separate StreamDB
override control. Another run crashed at +0x10655EA leaving the test map.
See `compat30-native/{game-runs,recheck,common,r5skytest,stream}.log` and
the corresponding controller directories. Neither an extra Canyonlands pak
nor a Desertlands streaming override reliably solved it. Neither was added
to the defaults. A clean asset check alone cannot certify transitions.

With a loading screen and no explicit level pak, staging now installs the
minimap as the level pak. The generated package matched the manual trial
apart from bytes 8–12 of the loading screen RPak header and the manifest
excluded from comparison. With five-second holds, the new map, Survival
Games and the new map again reached full sign-on at 12.695, 23.758 and
34.119 seconds (`compat30-native/controller-verified-short/engine-output.log`).
This does not establish fullscreen minimap rendering. With 20-second holds
the manual pair crashed on return (`paired.log`). A control using only
older maps without the new package also crashed at +0x5C93F6
(`control20.log`).

## Follow-up, 31 December 2026

Evidence under `.local/respawn/compat31/` unless given.

* **The Apex crash was two faults, neither in what remap writes.**
  * `r5apex.exe +0x10655EA` / `+0x10655F1`: the ARES harness sent its `script print(...)` probe while
    the old server VM was being freed, between "Shutdown host game" and "Created SERVER VM". The
    registers hold the probe's text. `r5_harness.py` now waits for the new VM (unit tested).
  * `+0x5C93F6`: the client draws a null entry of its renderable array. It follows one map, not map
    changes: the installed `mp_mrvn_coliseum` crashed on 8 of 8 first loads and `mp_mrvn_coliseum_s3` on
    2 of 2. Both come from the October prototype `port_tf2_to_apex.py`, which splices data into a donor
    BSP. `validate_records.py` reports six errors on each, among them 6 of 53 object references out of
    range. That these cause the null entry is inferred.
  * The remap-built map, Survival Games and the remap-built map again held 20 seconds each in three
    launches (nine loads, no crash; `aba/`). Survival Games alone: 0 crashes in 4.
  * Done on 31 December: `build_apex_coliseum.py` rebuilds Coliseum with remap; no load of it has crashed
    ([notes](RESPAWN_TF2_TO_APEX.md)).
* **Flowstate's full map draws** (`flow-full/f31_full0.tga`): the whole overview fills the screen with the
  player's arrow in the right place.
* **Irradiance volume: not needed, and now opt-in.** The client's quality setting is 0 at the settings
  tested, so it skips the volume; most retail maps have none, and models take their light probe.
  `irradiance_volume` (map settings) or `--irradiance-volume` adds the 27 MiB. What makes a moving model
  use it is still unknown.
* **Dropship intro.** Northstar's script allows two ships per team with four seats each, which is a full
  team of eight. `build_map.py` now also warns when `gamemode_<mode>` keys leave a team with one start
  or none in a mode. Checked by reading the script and with a unit test, not with eight players.
* **Surf teleports.** A pilot was put inside every player teleport and push of the three released
  packages in Northstar (`surf31.py`, `surf31push.py`, `surf/*.json`, `surfpush/utopia.json`; Beginner 0.2.2, Me 0.1.4, Utopia 0.1.8). All 216
  teleports land within 23 units of a destination that the original BSP's own entities name, not in a
  wall and with floor below, and all 6 pushes (Utopia) push at 269 of 294 points where a pilot
  fits; the other 25 are at a trigger's top or bottom edge. Riding the courses still needs a person.
  * The port ignores a teleport's `filtername`. On these maps that changes nothing that matters: Surf Me's
    two filtered teleports lead to the hall the player is entering, Utopia's red and blue pair to two sides
    of one start room. `build_source_ports.py` now names each filtered teleport it converts.

## Fix first

1. **Source teleports, experimental working copy only.** In
   build_source_ports.py:1430, teleports skips a missing spawnflags key as
   zero before applying overrides or logic_case. Three fixtures omit that key
   (test_source_ports.py:23,57,146). The world-plane test receives zero
   triggers, the override returns zero instead of one, and the jail case
   returns zero instead of three. Log: .local/respawn/review-experimental.log
   from the repository root. Check the original BSP entity keys on Utopia,
   Me, Beginner and a campaign map. Test missing, zero, player, NPC-only
   and disabled flags separately. Keep player flags explicit in geometry and
   destination tests. Compare retained trigger counts and play through jail,
   checkpoint and reset paths before releasing a new port. Do not globally
   re-enable NPC teleports to satisfy a fixture.

2. **Apex S3 and Flowstate can lose navigation without a warning.**
   build_navmesh.py:198-210 catches FormatError per hull, removes the output
   and returns an error record. build_map.py:486-494 ignores the returned
   list. Its exception handler never sees these failures. A simulated failed
   small hull left Build.warnings empty. Both packagers collect whichever
   files remain. Record results per hull, including missing prop models.
   Separate intentional omissions from failed required hulls. Test a mixed
   result and an all-failed result, then inspect both packages by level name.

3. **Northstar strict builds can skip asset verification.** With strict
   enabled and no RSX or game path, Build.dependencies_tf2 returned normally
   after one warning (build_map.py:444-459). That leaves the same built state
   as a verified package. Fail strict verification when the inventory is
   unavailable. Test each missing prerequisite and a verified clean package.
   For R5Reloaded, package_r5 does not invoke r5_dependencies.py. The guide
   limits strict to TF1/TF2. Add an explicit Apex verification step or mark
   the result unchecked. Flowstate needs a separate client/server check,
   including material GUIDs against the paks actually loaded.

4. **Collision data can change while compilation succeeds.** Under
   tools/remap/source, apex_legends/apex_legends_collisions.cpp:224,294
   clamps excess contents and surface property indices. The replacement
   can be in range but refer to an unrelated mask or impact surface.
   titanfall/titanfall_collisions.cpp:453,924 drops excess bevels.
   build_map.py:221-232 accepts a zero exit code with those warnings.
   Reproduced the warning classification with a synthetic log. No overflow
   map was run. Reject unrepresentable masks or properties before writing.
   Exercise the last representable value and first overflow, plus player,
   projectile and hull traces on bevel-heavy geometry. Preserve the exact
   affected brush or material in diagnostics.

## Other gaps and release checks

5. **TF2 intro capacity.** build_map.py:368-371 enables the default intro
   with one dropship start per team. test_build_map.py:203 expects that
   behavior. RESPAWN_NORTHSTAR_TEST.md documents four players per ship and
   two starts per team. Test teams of four, five and eight before deciding
   whether to warn or select the no-intro fallback. No failure at five
   players was demonstrated here.

6. **Validation coverage is lost.** validate_records.py:936-943 splits
   warnings from errors. Build.validate at build_map.py:321-328 consumes
   only version and issues. A simulated v47 report with a warning and an
   unchecked lump produced no build warnings. Preserve both fields in the
   build manifest. v37 lacks the v29/v47 entity pass in validate_records.py.
   Add fixtures for malformed partitions, invalid brush model references
   and absent required spawns. Build.check_spawns skips v47 entirely, so
   use playlist-specific rules for Apex. Check final Flowstate v52 client
   records separately from the v47 input, including wrap names and sizes.
   The experimental 54.1 writer is a separate target and is not covered
   by the standard v29/37/47 validator.

7. **Flowstate settings and package metadata.** On main, build_map.py:540
   reads minimap, but SETTINGS at lines 48-50 omits it. settings_for rejected
   an explicit false. With materials, the wrapper always requests a minimap.
   Without them it never does. Also, lines 543-544 update mod.vdf only,
   leaving build_flowstate_map.py:436-437 manifest.json at 1.0.0 with
   title-only text and no dependencies. Test both minimap choices and a
   non-default version against the finished package. The experimental branch
   still disables the minimap in its playlist. Reconcile before merging.

8. **TF1/TFO verification provenance.** build_map.py:349-361 prefers the
   R1Delta VPK directory even for TFO. That inventory cannot establish that
   a TFO-only asset exists or is absent. The wrapper forwards missing names
   but omits the packager's unverified list. Record inventory source and
   unverified names. Check TFO with the Sentry patch on a small map and
   Boneyard or Outpost 207, with a TFO-only asset and a deliberately absent
   one. Keep R1Delta results separate.

9. **Engine budgets and visual checks.** The one-step build does not run
   audit_tf2_budget.py or enforce all counts in docs/guide/engine-limits.md.
   Add per-engine boundaries for props, models, lights and texture records.
   Distinguish total indices from visible indices in portalized maps. Test
   multiple camera cells, shadows through cutouts, probe transitions and
   respawn views. Gate release on a clean-profile load, map switch and
   reload of the packaged files. A record pass cannot establish any of these.

## Evidence already available

Main ran 621 Python tests with five skips and both GitHub workflows passed.
The active working copy ran 632 with two failures, one error and two skips.
Reproduce with python -m unittest discover -s tools/respawn -p "test_*.py".
The small probes above used mocked dependencies or reports, not real assets.

Keep the existing runtime results in scope. The TF2 sky checks established
object ownership, but seven paired views did not reproduce floating scenery.
Flowstate verified the HUD minimap, two-layer masks and a one-axis two-clip
blend. The fullscreen overview was open then (closed on 31 December, above). The
forced green control did not affect moving models. See RESPAWN_FLOWSTATE.md
and RESPAWN_DECOMPILE.md. The Survival Games shaft has occluded light paths
and an embedded camera. It does not justify a global ambient increase.
