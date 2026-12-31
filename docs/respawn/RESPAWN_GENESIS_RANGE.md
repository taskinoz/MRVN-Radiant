# Genesis developer range for Apex Season 3

20 December 2026. The user supplied ToonCraft Live's recording
`APEX Legends Dev plays Genesis collection event - ToonCraft Live-1bmyqBmXHvw.mp4`.
This is an AI-assisted visual reconstruction of the developer test map in that video.
It has its own level name, `mp_mrvn_genesis_range`. The earlier
[Northstar map](RESPAWN_BOX_GENESIS.md) is separate and unchanged.

## Three packages, 21 December 2026

The local archives live under `.local/respawn/genesis/packages/`. Each
contains a README and SHA-256 file list. Extract the chosen archive first.

| Archive | Use |
| --- | --- |
| `Genesis-Range-R5Reloaded.zip` | SDK 2.3, Season 3, TDM. The included installer needs Python 3.10+. Run it from the extracted folder using the README command. |
| `Genesis-Range-R5Flowstate.zip` | Copy `MRVN-Genesis` into `mods/`, add `"MRVN.Genesis" "1"` to the ModList in `mods/mods.vdf`, and select Genesis Range. Playlist `mrvn_genesis`, map `mp_mrvn_genesis__range`. |
| `Genesis-Range-Developer.zip` | Open `project/mp_mrvn_genesis_range.map` with `project/` as the base. Includes native entities, level script, settings, material sources, GLB, offline HTML and a checklist for a Season 31 development build. |

The developer package is source. An authorized Season 31 cook and in-engine
load remain unverified. In the local PC client J24 CL11700487, the client
headers inside the permanent RPaks for `mp_rr_canyonlands_staging_mu1` and
`mp_rr_desertlands_mu5` have version 54, secondary field 1, revision 30.
The lobby uses 52, 1, 30. See `s31-check/results.json` under the Genesis
directory. The MRVN client writer produces version 52. The developer archive
excludes compiled files from these older branches and all retail files.

To reproduce the archives from a complete traversal build, including the
offline HTML, use an empty destination path that does not yet exist.

```powershell
python tools/respawn/package_genesis.py .local/respawn/genesis/traversal NEW_OUTPUT --texconv .local/respawn/tools/texconv.exe
```

### Packaging checks

* `packages/verification.json` records the archive hashes. Each ZIP was
  extracted and checked. The R5Reloaded install and uninstall round trip
  reproduced all 19 tested payload files and left no installed files.
* `fs2/report.json`, `fs2/probe.txt` and six views record an isolated ARES
  Flowstate run on FSv30.1 J28. The map loaded, the player spawned, and
  the server counted nine door leaves, 80 pickups, six ticks, one bin,
  nine dummies, one pad trigger and two lines. The pad launched the player
  and four `Zipline_TryUse` rides landed on the opposite roofs at Z 336.
  Three special ammo slots use shield cells because the modern staging
  script skips ground stacks for those weapons. An initial run timed out
  after three views. The longer run recorded all six without harness errors.
* `dev1/` records the same checks with the developer MAP compiled by remap
  and packaged temporarily for Flowstate. Only the entry point was renamed
  in the script for the mod loader. The native door leaves, linked cables
  and tick spawns came from the MAP. This checks the layout and gameplay
  against Flowstate. The Season 31 server API and asset cook still need
  validation in the developer environment.

## Open the reconstruction

The 21 December 2026 traversal build is under `.local/respawn/genesis/traversal/`.
The earlier builds remain in `range/` and `playable/`. They use the same map name.

* Open `Genesis.html` in a WebGL browser. It embeds the GLB and Three.js.
  Select a location to reset the camera. Left-drag orbits and right-drag pans.
  Click a door to swing it, click loot to collect it or click a target four
  times to knock it down. Select Jump pad, West zipline or East zipline,
  then click the object or the action button. The viewer uses simplified
  camera paths. Select any location to stop a ride.
* Import `mp_mrvn_genesis_range.glb` into Blender. The 282 textured meshes
  have 7,774 triangles. Hide groups 07 and 08 to omit
  the western yard and northern link inferred from the HUD. Units are metres
  at 0.0254 metres per editor unit. The glTF axes are X, Z, minus Y.
* Open `mp_mrvn_genesis_range.map` as an Apex Valve 220 map in MRVN-Radiant.
  Use the containing directory as the project base, leaving `assets/shaders`
  and `assets/textures` in place. The sky, clip brushes, probes, lights and
  spawns belong to the editor map. Dynamic objects are separate GLB nodes.
  The level script creates them in R5Reloaded using the game's own assets.
* `package/` is staged for a local R5Reloaded SDK 2.3 installation with
  Canyonlands MU1, World's Edge, common_flowstate_small and flowstate_all_loot.
  Use a separate runtime. With the package extracted, run the following
  from the repository root, substituting the path of that runtime.

```powershell
python tools/respawn/stage_r5_map.py --level mp_mrvn_genesis_range --output .local/respawn/genesis/traversal/package --game "PATH_TO_TEST_RUNTIME" --install
```

Select `mp_mrvn_genesis_range` in a TDM playlist. To remove it, run the same
command with `--uninstall` in place of `--install`. The verification runs removed
their temporary installation and restored the test runtime's startup video list.

## In-game interactions

* Step onto the green pad over the underpass between the two bays. It uses
  the SDK's permanent jump pad. Approach speed and direction affect the
  flight. Press jump in midair for a second boost. A running approach can
  clear the far roof entirely.
* On either roof, face the other bay, look up at a gold cable and use the
  Ride prompt. Both lines work in both directions. The posts stop the slide
  after automatic release. Turn around to ride back.
* Use the prompted interact key on the three single and three linked double
  doors. One single starts open. The doorways pass through the walls.
* At the north end, collect weapons, matching ammo, equipment, supplies and
  attachments from 80 ground positions. A fully removed pickup returns after
  about five seconds. Partial pickups leave the remaining stack.
* Open the bin east of the red bay for an R-301, ammo and a shield battery.
  Damage any of the six loot ticks beneath the bridges to release their loot.
  These containers are single-use per load in the tested playlist.
* Shoot the nine rooftop dummies in the Hall of Metrics. Each has 100 shields
  and 100 health and returns about three seconds after death.
* If TDM starts a player dead at the origin, the level gives the normal spawn
  logic two seconds before placing them in the court. An empty first weapon
  slot receives a P2020 with a full magazine and 60 reserve rounds.

## Reference and accuracy

| Video time | Reconstruction evidence |
| --- | --- |
| 01:55–02:04 | Grey floor grid, west display wall, stacked banners, stepped entry |
| 02:05–02:21 | Hall of Doors, single and double samples, connecting passage |
| 02:22–02:29 and 15:20–15:45 | Wide sloped blue bank and opening on its west side |
| 02:30–02:43 | Hall of Metrics, 24/40/48/64/72 cover, clearance tests, ramps, dome, targets |
| 02:43–03:10 | North door, red bay and equipment lane |
| 03:12–03:18 and 10:00–10:12 | East–west trench, covered run and two sloping exits |
| 10:12–10:24 and 11:07–11:43 | Paired structures, pad and blue side passage |

The geometry was laid out by hand from the floor grid, compass, HUD footprint
and walk-through. The five readable cover heights are in game units. Other
dimensions are estimates, including the assumed 32-unit grid. The floor at
the south entrance is Z 0, X points east and Y points north. The western yard
and northern link have approximate footprints and speculative interior layouts.
The sky and wall graphics are simplified. The cable height and posts were
adjusted for gameplay. The pad and cable meshes are proxies in the GLB only.
The map has no scripted developer
tests, custom loading screen or working minimap.

## Rebuild

The two Python modules and `genesis_range.nut` are in `tools/respawn/`.
Use a fresh output directory.
The local build used Python 3.10 with NumPy 1.25.2, trimesh 5.2.5, Pillow and
Arial Bold. Use `--font` to supply another TrueType font. With only the output
argument the builder writes the GLB, MAP, actor placements, shaders and PNGs.
The full command
also reads local Season 3 shader templates and builds the native package.

```powershell
python tools/respawn/build_genesis_range.py NEW_OUTPUT --remap install/Release/remap.exe --repak .local/respawn/tools/repak/bin/Release/repak.exe --apex-rpak .local/respawn/apex-port/r5-lobby-materials-decoded.rpak --navmesh-tools .local/respawn/navbake-build/Release
```

The local viewer and captures are separate from the compiler output.
Generated native files depend on locally owned game data and stay local.
The authored brush geometry and artwork use no frames or audio from the video.

## Checks

* `compile.log` and `inventory.json` record a v47 BSP, three lightmap pages,
  1,022 visibility cells, five navmeshes and zero BSP inventory issues.
* `dedicated/report.json` records 28 passing ARES checks covering the six
  spawn locations, five cover heights, ramp, underpass, wall and door clearances,
  both cable paths and clearance above and below the pad.
  The same server loaded the map twice and then `mp_rr_arena_composite`.
* `client/report.json` and `client/*.png` record the traversal run in solo TDM.
  The SDK created one pad trigger and two pairs of rope entities. A drop onto
  the pad reached Z 897 and a second jump reached Z 935. A forward input
  carried the player over the red bay to the equipment lane. The four
  client Use tests each sampled an active ride over the gap, then automatic
  release and ground contact at Z 336 on the other roof (Y 2176 or 704).
  The initial offset posts let players slide off at 600 units/s. Aligning
  the posts with the endpoints stopped this. The clip lid and perimeter
  now reach Z 1536 to leave headroom above the double jump.
  The run also checked door opening, pickup and restocking, and a shield
  drop from 100 to 41 on client attack and to 28 on a scripted shot after
  aligning the shooter with the dummy. These tests used console commands
  on the client and server. Physical controllers and multiplayer are untested.
* Earlier interaction evidence is in `../playable/client/`. A hull trace
  through a single door went from 0.32046 to 1 and back to 0.32046. Both
  double leaves moved and the opening cleared. A native pickup added the
  R-301 to inventory and its replacement appeared. The bin and a tick
  each added three items. A damage test reduced a dummy's shields to 55,
  killed it and verified its return with 100 shields. These probes used
  engine functions. Keyboard and controller input were not verified.
  The client also logged missing shared weapon and particle materials and
  the absent custom loading screen. No full multiplayer round was tested.
* `../playable/weapons/report.json` records a separate client run. The first sample was
  taken before the fallback spawn. Once armed, the client fired four P2020
  bullets using the native weapon function. The first dummy's shields went
  from 100 to 82, 64, 46 and 28, with 100 health remaining.
