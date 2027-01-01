# Titanfall 1 lumps and testing in Titanfall Online

remap's `-game titanfallonline` writes Titanfall 1 v29 BSPs. Titanfall Online
(TFORevive) loads TF1 maps directly, so it is the test bed. Layouts below were
checked against retail Angel City (`.local/respawn/samples/tf-angel-city`) and
TFO's own `mp_lobby_02`. Compiled maps were tested in game with
`tfo_harness.py` in [ARES](https://github.com/taskinoz/ARES/tree/main/harnesses/adapters).

TFORevive can also mount retail Titanfall 1 maps. For example, the installed
`Titanfall1.Content.Shared` mod includes Colony (`mp_colony.bsp` and its
external lump files), providing a useful retail reference for compiler output.
Colony loaded and completed an empty harness run with both Titanfall1 content
mods enabled; that run did not check collision or visual appearance.

The one-hash integration compiler
(`b0a8064905996b3b2790cee1df12fcf59aae212c9fc6b66301d6ca2370098110`) passes all
37 v29 compiler regressions, but the R1Delta/TFO native results recorded below
were produced by earlier builds and have not been replayed under that exact hash.

## Testing in Titanfall Online

```powershell
python ../ARES/harnesses/adapters/tfo_harness.py --game "D:/Games/Titanfall Online" `
    --maps BUILD_DIR --map mp_name --checks checks.json --output REPORT_DIR
```

`checks.json` lists traces (`[x, y, z, ex, ey, ez]`), views
(`[x, y, z, pitch, yaw]`) and drops (`[x, y, z]`). The harness:
- installs the map as a temporary mod and hooks TFORevive's `_mapspawn.nut`;
- launches `TFO.exe --authToken mrvn-local-noauth -noauth`;
- logs each trace's fraction and end height to `tforevive.log`;
- spawns a physics object at each drop and logs its sampled height (`DROP i z=...`);
- captures the game window at each view;
- removes the mod and restores `enabledmods.json`.

Optional `drop_models` selects a model for every entry in `drops`, for example
`"drop_models": ["models/containers/barrel.mdl"]`. It must have the same length
as `drops`; each selected model is precached during level initialization and
uses its own physics and appearance. Without this option, the existing probe
uses rocket physics with grenade appearance. `drop_wait` is a positive number
of seconds (default 4) before the height sample. For simultaneous drops it is
one shared wait; with `drop_sequential: true` it applies to each object before
that object is destroyed. A sampled height alone does not establish that a
body has settled or that water provides buoyancy; compare matching dry, wet,
and native-reference controls.

Things learned getting it to run:
- **Offline spawning:** offline sessions have no player data, so TFORevive's
  loadout script passes a null pilot settings file. The hook falls back to the
  stock `pilot_male_fastest`.
- **Dev mode:** `-dev` crashes at startup in the NVIDIA driver, so it is not used.
- **Flaky starts:** some ordinary launches also crash or exit before loading; the
  harness retries them. On a captured crash it closes the launch's
  `crashpad_handler.exe` and `messagebox-win.exe` error dialog, including a dialog
  launched by the tracked handler. Ownership and install paths are checked;
  handlers from other installs are left alone.
- **Screenshots:** the engine's `screenshot` command writes nothing, and
  `PrintWindow` returns a blank image. The harness reads the screen instead, so
  the game window must be visible; it brings the window to the front first.
  Windows Firewall prompts for `TFO.exe` cover the window until answered.

## Testing in R1Delta (Titanfall 1)

ARES `r1_harness.py` tests maps in R1Delta unattended, with the TFO
harness's checks schema, event lines and report, so both TF1 runtimes compare
line for line:

    python ../ARES/harnesses/adapters/r1_harness.py --maps BUILD_DIR --map mp_name         --checks checks.json --output REPORT_DIR

Omit `--maps` for a retail map. The game and R1Delta paths default to R1Delta's
registry `InstallPath` and its newest `%LOCALAPPDATA%/R1Delta/app-*`.

- **Control:** R1Delta ships a JSON-RPC (MCP) server, registered only with
  `-usemcp` and started by `+mcp_start_http PORT` on 127.0.0.1. Its tools run
  server Squirrel synchronously and return printed output, run console commands,
  and report game state. The harness launches `app-*/Titanfall.exe` as R1Delta's
  own launcher does (`FROM_DELTA_LAUNCHER`, `ContentId`, R1Delta and game DLL
  directories on `PATH`, game directory as working directory, no `-game`), loads
  the map with `map`, waits for the local player, then runs traces and hulls in
  batches, spawns drops, samples or waits, and reads them back. The old launch
  passed `-game r1`; the old console-dump flow is gone. No R1Delta fork is needed;
  the source checked was tag v3.0.4 (`engine/mcp_server.cpp`).
- **Script calls:** R1Delta gives a script 2 s to reach the engine thread; the
  first call after a map load always misses that but still runs later. The
  harness retries on that timeout, so every script is idempotent; drop spawning
  is guarded by a run token.
- **Staging:** a compiled map becomes an owned addon in `r1/addons` with only its
  `.bsp`, `.bsp_lump` and `.ent` files, listed in `addonlist.txt`; cleanup
  removes exactly that addon and entry (R1Delta rewrites the list with tabs).
  Drop models are precached by an addon `scripts/vscripts/test/myscript.nut`,
  which `_mapspawn.nut` includes at level init when `developer` is above 0; the
  harness refuses to shadow an existing one. Runtime `PrecacheModel` has no
  effect, and per-map addon level scripts were not loaded.
- **Drops:** `models/containers/barrel.mdl` is the default: barrels spawn as
  physics props, while `crate.mdl` and `projectile_rocket.mdl` never do. On a
  compiled map pass `--model-files` (see below). Unspawned drops fail the run with the model named.
- **Results:** retail Angel City (16 traces, 16 barrels) passed with every barrel
  on its traced floor. On the compiled closed-solid bevel map, all 5,148 traces
  and hull sweeps matched TFO within 0.001 unit (5,130 exactly).
- **Coordinate limit:** R1Delta refuses maps past +/-16384 units ("Map coordinate
  extents are too large!!") where TFO loads them; remap now warns for TF1.

**Physics props on compiled maps (resolved 6 November 2026).** `prop_physics`
was removed on spawn on every compiled map. The map was not at fault; there were
two separate causes:

1. **Model content.** R1Delta runs TFO's `server.dll` and `vphysics.dll`
   (`r1delta/bin`, `bin_nexon`) on TF1's engine, and mounts `mp_common` plus the
   map's own VPK. TF1 keeps most model files in per-map VPKs: `barrel.mdl` is in
   Angel City's and 17 others but not `mp_common`, and `mp_common` holds only
   some models' `.mdl`/`.phy` without their render files. On a custom map those
   models load with empty keyvalues, so `CBaseProp::Spawn` finds no `prop_data`
   and deletes the prop ("uses model ..., which has no propdata which means it
   must be used on a prop_static. DELETED", `server.dll` RVA 0x1c3c54, printed
   only as a developer warning). A breakpoint on `UTIL_Remove` (0x25b7d0) found
   the caller; the model's keyvalues had no subkeys on the compiled map and a
   `prop_data` key on Angel City. Copying the model's loose files (here from
   TFO's `assets_dump`) into an addon fixes it: `--model-files DIR`. A
   distributed TF1 map must likewise ship the models it uses.
2. **Paused server.** On a map without a match intro, the pilot loadout menu
   runs `setpause nomsg`, so server time stops about 1.2 s after load and
   physics never steps (drops hung at their spawn height). The harness sends
   `unpause nomsg` once the player exists.

A third requirement surfaced on the way: R1Delta's gametype script puts each
connecting player at an `info_intermission`; with none, the connect callback
errors (`viewPoint` is null in `SetPlayerToDefaultViewPoint`) and the match
never starts. Retail maps place them in the BSP entity lump, as remap does;
remap now synthesizes a missing camera from an existing pilot spawn (15 November
2026), preferring a human start spawn and preserving its position and angles.
Authored cameras are preserved. A map without either a camera or a located
pilot spawn still receives a warning; no arbitrary camera location is guessed.
TFO tolerates their absence.

With all three, 16 barrels on the compiled `vstats` map (8 over a patch, i.e.
virtual-mesh collision, 8 over a brush) fell and came to rest at z 15.56..15.69,
lying on their sides. Small props spawned outside a script call are also made
client-side and removed on the server in TFO's code
(`sv_pushaway_clientside_size` 30, volume test at 0x1cfb7e), which is why
`crate.mdl` and other small models never spawn from the harness.

## Entities

Checked on 25 December 2026 against the 17 retail TF1 maps in the TFO dump (68 classes).

- **File of a class.** Each class has one file, but two classes are written under another name: an
  `info_target_fx` becomes `info_target` with `"editorclass" "info_target_fx"` and stays in `_fx`. The same
  holds for `info_target_fx_clientside` and `info_particle_system_clientside`. `info_node_spectre` becomes
  `info_node` in `_script`. remap goes by `editorclass` when an entity has one, so entities taken
  from a compiled map also land in retail's file.
- **Spawns need a floor.** In a map without ground, TFO's server held no human, titan, drop pod, flag or replacement
  titan spawn. With a slab under each, the counts were retail's. Dropship spawns don't need one.
- **A mega turret needs a client script.** Without it the client stops with `the index 'TurretPanelChanged' does not
  exist`. Retail maps include it from their level script; a custom map ships
  `scripts/vscripts/client/levels/cl_<map>.nut` (`build_tf1_package.py` writes it; yours in `--assets` wins):

  ```
  function main()
  {
      IncludeFileAllowMultipleLoads( "client/objects/cl_ai_turret" )
  }
  ```

  `npc_turret_mega_bb` needs `client/objects/cl_ai_turret_bb`.
- **Modes.** A spawn whose `gamemode_<mode>` key is `0` or empty is removed in that mode (`mp/spawn.nut`).
  Some modes read another mode's key:

  | Key | Modes |
  | --- | --- |
  | `gamemode_tdm` | tdm, ps, at, elim, tt, scv, te, mfd, mfdp, coop |
  | `gamemode_lts` | lts, wlts, lts_ffa |
  | `gamemode_ctf` | ctf, ctfp, ctf_comp |
  | `gamemode_bb` | bb, heist |
  | its own | atdm, cp, exfil, ctt, tr |

## Modes and the level script

Read from TFO's server scripts and checked in game on 25 and 26 December 2026 (GOALS.md TF1-23).

- **Every match ends in an evac.** If the level script named no evac point, `_evac.nut` stops the server
  with `level.evacNode not set, call Evac_SetEvacNode( node ) to specify an evac point`.
- **Where the script goes.** `scripts/vscripts/mp/<map>.nut`, in the TFO mod or the R1Delta addon. It runs in
  the root table: its `EntitiesDidLoad()` is called, its `main()` is not unless the file calls it.
  `client/levels/cl_<map>.nut` is the other way round: its `main()` is called.
- **What it does.** `Evac_AddLocation( node name, camera position, camera angles )` per place, one
  `Evac_SetSpaceNode( entity )` where the ship leaves to, then `Evac_SetupDefaultVDUs()`. A map without evac
  points sets `level.evacEnabled = false` in `EntitiesDidLoad()`; set earlier, `_evac.nut` overwrites it.
- **`tf1_level_script.py`** writes both scripts from the map's entities, and `build_tf1_package.py` runs it
  (`--no-level-script` opts out; your own script in `--assets` wins). It uses `info_target`s named as retail
  names them: `escape_node<N>`, `evac_location<N>` or `evac_point<N>`, each with a camera `spec_cam<N>`, and
  `spacenode`. Without a space node it takes the `sky_camera`, else a point above the first node.
- **A replacement titan needs the AI graph.** Without `graphs/<map>.ain` the titan drop fails with an assertion.
- **A hardpoint terminal needs clear floor around it**, or the server stops with `Couldn't find 2 animations to use for
  terminal`.
- **Modes that don't work in TFO,** on retail Airbase too: `heist` (its script is missing), `ctt`
  (`GetPresetTitanLoadout`), `uplink` (needs its own hardpoint IDs) and `te` (its epilogue).
- With only one side in the match the epilogue ends at once, unless the playlist variable `run_evac` is 1.

## Release packages

`build_tf1_package.py` turns a compiled map into installable packages:

```powershell
python tools/respawn/build_tf1_package.py --maps BUILD/maps --map mp_name --name Author.MapName --version 1.0.0 --output NEW_DIR [--assets DIR] [--shader-vpk DIR] [--strict]
```

- `tfo/<Name>/` is a Titanfall Online mod (`mod.json`, `mod/maps/`).
- `r1delta/<Name>/` is an R1Delta addon (`maps/`, `addoninfo.txt`), listed in `r1/addonlist.txt`.
  Without `addoninfo.txt` the game takes the addon off that list at startup.
- `tfo-game/Data/` holds your own shaders for Titanfall Online; it goes into the game folder.
- Both get the `.bsp`, its `.bsp_lump` and `_*.ent` sidecars and an optional
  `graphs/<map>.ain`, plus anything under `--assets` (`materials/`, `models/`,
  `sound/`, `scripts/`, `resource/`, `particles/`, `cfg/`).
- `vpk/` holds an optional shader-only map VPK from `pack_tf1_shaders.py`
  (Water); it installs into the game's `vpk/` folder. The generated
  `englishclient_<map>.bsp.pak000_dir.vpk` plus `client_<map>.bsp.pak000_000.vpk`
  pair and the older renamed `client_<map>..._dir.vpk` form are both accepted.
- The map must pass `validate_records.py`. `manifest.json` lists file hashes
  and every BSP material and static-prop model as shipped or expected from the
  base game, and the level scripts it wrote; `--strict` fails if anything is not shipped. `INSTALL.md` and one
  zip per runtime are written too.

The packaged level folders of a test room load and finish without errors in
TFO and R1Delta (`run-pkg-{tfo,r1}` under
`.local/respawn/tfo-light-isolation-20261120/`). On 25 December 2026 a room with its own
material and shaders was also installed from the zips alone in both games (GOALS.md TF1-21).
Installing through the TFO launcher was not exercised.

### Your own shaders

```powershell
python tools/respawn/build_tf1_shader.py glow_ps40.hlsl glow_vs40.hlsl --output ASSETS
```

This writes `ASSETS/shaders/fxc/*.vcs`; ship them with `build_tf1_package.py --assets ASSETS`.
`tools/respawn/shaders/example_ps40.hlsl` and `example_vs40.hlsl` are working examples. A material asks
for them through the game's `screenspace_general` shader (TFO `materialsystem_dx11.dll`, vtable
`0x1547a0`, shadow state `0x4e360`, draw `0x4e620`):

- `"$pixshader" "glow"` and `"$vertexshader" "glow"`: the game adds `_ps40` and `_vs40`. With the ending in
  the material nothing is drawn, and nothing is printed.
- `$depthTest`, `$writeDepth` and `$cull` need `"1"` on world surfaces. Depth test and culling are off by default.
- `$basetexture` and `$texture1` to `$texture3` are the textures. `$c0_x` to `$c4_w` reach the shader in buffer
  b0. b2 holds the camera (position, relative-to-clip matrix, time at byte 220), b3 the model matrix.
- World vertices give POSITION, NORMAL, TEXCOORD0 (texture) and TEXCOORD1 (lightmap). The example is
  unlit: it does not read the baked light.

**Where the games read them.** Both ask for `shaders/fxc/NAME.vcs`.

- R1Delta 5.0.10 finds it loose in the addon.
- TFO opens it under the `PLATFORM` path only (`0x3f260`, `0x3f7ea`). TFORevive adds mod folders to
  `GAME` only, so a mod's `shaders/` is never read. A loose file in `Data/platform/shaders/fxc` is;
  `Bin/platform` and `platform` are not. TFORevive's `-fsprecache_openforread_log` launch switch logs
  each lookup.
- That folder is shared by all maps, so pick names nobody else uses.

**File format** (version 6, checked on five retail files): a 28-byte header (version, number of
combos, dynamic combos, flags, centroid mask, number of records, checksum), then records
{static combo, offset} closed by {`0xffffffff`, file size}, then a count of duplicate combos. Each static
combo has blocks: a size whose top two bits are 2 when it is not compressed, then {dynamic combo,
length, DXBC}, closed by `0xffffffff`.

## Materials

TF1 uses VMT/VTF materials, not RPaks. Texture names are written as
`WORLD\METAL\...`; case does not matter.
- **Vertex type:** the engine shows its magenta error material when a surface's
  vertex type does not suit its shader. TF1 world materials are almost all
  bump-lit (Angel City: 49 MB of lit-bump vertices, 396 bytes lit-flat). Declare
  them `$shadertype LitBumpGeneric` in a `.shader` script. Without one, remap
  writes lit-flat vertices.
- **Sky:** declare `tools/toolsskybox` with `$compileflag sky`,
  `$surfaceflag sky` and `$surfaceflag sky2d` to get sky portals.

## Lighting

TF1 maps with light entities run the Titanfall 2 bake (see
[RESPAWN_LIGHTING.md](RESPAWN_LIGHTING.md)). The writer converts what differs:

| Lump | TF1 v29 |
| --- | --- |
| WORLD_LIGHTS (v1) | The TF2 v3 record without its last 12 bytes (100 bytes) |
| LIGHTMAP_HEADERS, LIGHTMAP_DATA_SKY | As TF2: 8 bytes per texel, SKY A then B |
| LIGHTMAP_DATA_REAL_TIME_LIGHTS | **4 bytes per texel**, no RTL pages: up to four one-byte hardware light indices, 255 = unused |
| LIGHTPROBES, LIGHTPROBE_TREE | As TF2 |
| LIGHTPROBE_REFERENCES | 16 bytes: position and probe index, no trailing word. Things outside the box around all of them get the highest one's probe |
| STATIC_PROP_LIGHTPROBE_INDICES | One probe per static prop, as TF2 |
| SHADOW_MESH_*, CSM_AABB_NODES, CSM_OBJ_REFERENCES | As TF2: only sunlit triangles and props; there is no SHADOW_ENVIRONMENTS lump |

**Static prop fields** (`sprp` v12) in retail: solid 6 or 0; flags 4, `0x14` (no shadow) or 6 (own
lighting origin); skin 0; a uniform scale; fade distances equal to each other, or -1. Since 25
December 2026 `prop_static` sets them from `solid`, `flags`, `disableshadows`, `skin`, `modelscale`,
`fademindist`, `fademaxdist` and `fadescale`. A model without an editor copy is bounded by
`_cullradius`, or by the hull box in its `.mdl` (offset 104 in v52, 108 in v53).

TF1 has no LIGHTPROBE_PARENT_INFOS, SHADOW_ENVIRONMENTS or RTL page lumps. Static
prop object ids start at the number of world meshes rounded up to 64, as in TF2.

**The RTL texel holds light indices, not shadow masks** (decoded 20 November
2026 from 1.79 million mapped Angel City texels):

- Each byte is a **hardware light index**: the WORLD_LIGHTS index minus the one
  ambient before it, the numbering TF2's RTL pages use. Unused slots are 255
  and slots fill in order (100% of texels).
- Every used byte names a realtime point or spot light (flags 30 or 14), never
  the sun (hardware 0, shadowed by CSM) or a baked light (flags 6).
- Slot *k* is used on 99–100% of texels reached by more than *k* shadowed
  realtime lights, and almost never otherwise. Lights blocked from a texel get
  no slot. Slot order is neither by index nor by contribution.
- So these are TF2's RTL A slots with absolute indices and no page. Retail TF1
  orders realtime lights straight after the ambient and sun (Angel City: 200 of
  676 lights) so their indices fit in a byte.

The writer translates the bake's slot words through its RTL pages. In TF1 mode
the bake gives the sun no slot (its shadowed reach still feeds bounce) and gives
unshadowed realtime lights one. Slots naming a light past hardware index 254
are dropped with a warning.

**World-light flags** also follow retail TF1: ambient and sun 0, baked 6,
realtime 30, realtime without shadows (`"shadow" "0"`) 14. Every TF1 point or
spot light has bit 2, which TF2's values (4, 28, 56, 104, sun 24) lack.

Before this, the plane was written as all 255, so realtime point and spot lights
lit nothing on TF1 world surfaces. In a covered room with two realtime lights,
TFO and R1Delta now show orange and blue pools on the floor and walls, while the
same BSP with the plane reset to 255 renders black in TFO
(`.local/respawn/tfo-light-isolation-20261120/run-rtl-room-{new,old,new-r1}`).

## Vertices and material sorts

- **Tangents:** TF1 bump-lit and tangent-space vertices store two normal indices,
  tangent then bitangent (cross(normal, tangent), flipped to follow +dP/dv), with
  no sign bit. In Angel City and the TFO lobby the tangent and bitangent are both
  orthogonal to the normal and to each other. TF2 instead stores the tangent with
  a sign bit and a zero second word. With TF2-style tangents, bump-lit TF1 meshes
  crashed TFO at `engine.dll+0x18c77a` while loading the world.
- **Material sort cubemaps:** sorts of envmapped materials store their cubemap
  index; others store -1 (Angel City: 533 and 301). Meshes always store 0. For each sort
  the engine loads `maps/<map>/<texture>_<x>_<y>_<z>`, from its cubemap's origin
  (`Mod_LoadMeshesAndMaterialSorts`, TFO `engine.dll` RVA `0x196b50`), so a texture can
  have several cubemaps if it has a sort for each.

## Cubemaps

TF1 uses Source 1 style cubemaps. Angel City's pakfile holds:
- **Per cubemap:** `materials/maps/<map>/c<x>_<y>_<z>.vtf` (32x32 DXT5) and
  `.hdr.vtf` (64x64, seven mips, RGBA8888 holding RGBM like SKY A:
  `sRGB rgb * (a * 3.984375 + 0.015625)`). Boneyard and others have the same;
  mp_box has a black half-float one.
- **Defaults:** `cubemapdefault.vtf` and `.hdr.vtf`; the HDR default is
  RGBA16161616F and black.
- **Patch VMTs:** one per envmapped material, at
  `materials/maps/<map>/<material>_<x>_<y>_<z>.vmt`, containing
  `"patch" { "include" "materials/<original>.vmt" "replace" { "$envmap" "maps/<map>/c<x>_<y>_<z>" } }`.
  Angel City has 265.

Texture names in the BSP stay unpatched. The engine picks the patch from the
material sort's cubemap.

remap writes the same set:
- **Textures:** 64x64 HDR cubemaps as RGBM in RGBA8888 and 32x32 LDR copies as
  RGBA8888. Until 24 December 2026 the HDR ones were RGBA16161616F, which TFO
  draws almost black. Faces are ray traced from the bake, exactly as TF2's are; the D3D face
  layout is the same, and Angel City's faces join seamlessly under it (seam error
  0.007 against 0.063 mirrored).
- **Default:** `cubemapdefault` is a copy of the first gameplay cubemap.
- **Material lookup:** remap reads each material's VMT through its filesystem. A
  material gets a cubemap only if it has a `$envmap` or `$envmap2` value; patches
  replace both. Each flat face picks its cubemap as in Source, and the material
  gets one sort and one patch VMT per cubemap. Point remap at TF1 materials with an extra base path, for
  example TFORevive's imported content:
  `-fs_basepath "<TFO>/Mods/Titanfall1.Content.Client" -fs_game mod`.
  Materials whose VMT is not found get no cubemap.

In game, a test build whose cubemap was replaced with pure red turned the wet
concrete floor and the weapon view model red. So TFO loads and uses the
cubemaps and patch VMTs. Run `tfo_harness.py` with
`--enable Titanfall1.Content.Client --enable Titanfall1.Content.Shared` when a map
uses those materials.


## CM brush bevel planes

CM_BRUSHES stores a non-discard plane count followed by a total non-axial plane
count. Inherited edge bevels now follow authored cuts and carry side-property
flag `0x4000`; generated plane fallbacks and parallel texture/property arrays
are emitted for both TF1 and TF2. Convex merging respects the total 8-bit plane
budget. Native crease contacts and independent box sweeps verify this restored
path; complete retail bevel-generation parity remains open. See the
[brush-bevel study](RESPAWN_TRICOLL_PORTALS.md#cm-brush-bevel-output-5-november-2026).

## VPhysics (PHYSICS_COLLIDE)

TF1 physics objects (grenades, gibs, ragdolls) collide with the world through
VPhysics, separately from the CM grid that players and traces use. Without it,
dropped grenades fell through every floor of a test build of E1M1 (resting near
z -4000). The layout is Source's IVP compact surface, read from retail Angel City.

- **Lump:** per model `{int modelIndex, dataSize, keydataSize, solidCount}`, then
  `solidCount` solids of `{int size; data}`, then the NUL-terminated keydata.
  The lump ends with `{-1, -1, 0, 0}`.
- **Solid:** a 28-byte header (`VPHY`, version 0x100, model type 0, surface size,
  drag 1,1,1, axis map size 0), then an `IVP_Compact_Surface` (48 bytes): mass
  centre, rotation inertia, upper radius, `max_deviation | byte_size << 8`
  (retail deviation 227), ledge tree root offset, and `IVPS` in the last word.
- **Ledges:** 16-byte header (point offset, client data,
  `is_compact << 2 | size / 16 << 8`, triangle count), 16-byte triangles
  (`index:12 | pierce:12 | material:7 | virtual:1`, then three edges of
  `start point:16 | opposite:15 | virtual:1`, where opposite is a signed count of
  4-byte edges to the reverse edge) and 16-byte points. Coordinates are IVP
  metres: `(x, -z, y) / 39.3701`. Triangles wind counter-clockwise seen from
  outside. Retail ledges share one point pool per surface; remap puts each
  ledge's points after its triangles, which IVP also accepts.
- **Client data:** each brush ledge stores the index of the CM_BRUSHES entry
  built from its brush. Angel City numbers its world ledges 0, 1, 2, ... and
  each brush entity's ledge continues the same global index (24,739 onwards);
  all 22,198 ledges name a CM brush. remap previously wrote 0 for every ledge.
  It now writes the CM index, shared by source brushes that collision merging
  joins; patch prisms, which have no CM brush, keep 0. What the engine reads
  it for has not been traced, and no runtime difference has been observed yet.
- **Ledge tree:** 28-byte nodes: right child offset (0 for a leaf), ledge
  offset (leaves only), centre, radius and three box sizes; the left child
  follows its parent. Retail centres and radii are the box centre and half
  diagonal of the subtree's points, and each box size is `250 * half extent /
  radius`, rounded up (all retail leaves match to within 1%).
- **World solids:** retail writes them in passes, one contents mask each, in this order: 0x2004003
  (solid, window, moveable, monster), 0x8 (grate), 0x10000 (player clip), 0x200000 (Titan clip),
  0x20000 (NPC clip). The mask is the solid's `contents`. A brush is in every pass it meets, or in none
  (sight and bullet blockers). A pass is split at about 0.85-1.1 MB, by brush index. This order and
  these masks hold on all 29 maps (`phy40b.py`). The client data shows the brushes: on four maps no
  solid holds one outside its mask, and at most 3% of the mask's brushes are missing from the first,
  0-12% from the grates; some of those belong to brush entities (`phy40c.py`).
- **Keydata:** the world has one `staticsolid { "index" "contents" }` per solid,
  then `virtualterrain {}`, `virtualtrimeshes {}`, any `vtric { "index"
  "contents" }` entries and a `materialtable`. See
  [virtual triangle meshes](#virtual-triangle-meshes-and-vtric-5-november-2026).
  Triangle material indices refer to that table. Brush entities have one
  `solid { "index" "mass" "surfaceprop" "volume" }`.

remap turns solid brushes into convex ledges, groups the world's ledges into
static solids by retail's masks, and gives each brush entity one movable solid. It
also writes fluid solids for world water and slime brushes, and a leaf water
record for each group of brushes with the same surface height, contents and
surface material. The compiler regression checks distinct contents, materials
and nearby heights. Triangle material indices come from the shader's
`$surfaceprop`, or from its VMT, falling back to `default`. The world
material table uses indices 1..127 in the ledge's 7-bit material field. Reusing
an existing property remains valid when the table is full; adding a 128th
property now fails explicitly. Previously it silently used property 1, changing
the authored friction/sound assignment. Regression fixtures cover all 127
properties, a repeated property at capacity, and rejected overflow. VMT parsing accepts
quoted and unquoted keys and values, skips comments, and resolves patch includes
and their insert/replace surface properties. Include cycles, invalid paths and
missing included files fall back to `default` with a warning. This is a targeted
surface-property reader, not a complete KeyValues implementation; conditional
keys and engine-specific patch behavior remain unverified in TFO. remap writes
retail's `vtric` entries for clip-only triangle collision.

World patches no longer have VPhysics ledges: like retail, they collide through
the engine's TRICOLL virtual meshes (below). Brush-entity patches, and world
patches in a world without any brush solid, are still approximated with convex
triangular prisms 32 units deep behind the patch's native front face. Respawn triangle fronts face
opposite to the ordinary cross product of their vertex edges. The compiler now
uses that direction when extruding, then orients IVP faces outward. Previously it
extruded into the space in front of correctly facing patches. The regression
rejects that old output: for a flat upward-facing patch at z=0, collision must
span z=-32..0; the old mixed brush/patch model instead spanned z=-16..32.
Patches that fold across their average extrusion direction, other physics shapes
and speeds, curved patches and seams still need runtime coverage.

Patch-only brush entities get render models, triangle collision and VPhysics
solids; mixed brush/patch entities include both kinds of VPhysics geometry. The
cross-game regression checks entity/model links, model-cell triangle references,
height-order flags and closed outward-facing IVP ledges, including their bounds.
The original flat test patch faced downward, which explains its player-solid ray
misses in both world and entity form. Reversing only the world patch's collision
winding made both rays hit z=64; changing its height flags, model bounds or node
count did not resolve the wrong-facing fixture. A correctly facing patch-only
`func_brush`, recompiled with the extrusion fix, passed both player-solid rays
at exactly z=64 and all three isolated drops at z=65.2188..65.3125. A repeat
passed both rays and all ten isolated drops across five positions and two drop
heights (z=70 and z=100), resting at z=65.2188..65.3438. The matching brush
control had hit z=64.0313. This verifies entity triangle traces for this
flat fixture, not general player/weapon hull parity.

Earlier isolated drops used the downward-facing fixture and therefore do not
validate correctly facing patch extrusion. One subsequent trial also produced
inconsistent drops; broader native tests remain necessary. The probe creates a
rocket-model physics object and changes its visible model to a grenade, so it
does not test actual grenade physics. Surface-specific effects, buoyancy and
underwater behavior remain unverified. Water-cell assignment now measures the
union of authored convex brush volumes inside each cell's bounds, including
sloped cuts, gaps and overlap. Axis-only pools retain the fast box-union path.
The 50% coverage threshold and use of the cell bounds remain a classification
heuristic; this does not implement water-aligned visibility partitioning. A two-material
pool compiled to two fluid records and loaded in TFO; that smoke test does not
establish buoyancy or underwater rendering. Single-cell visibility did not
assign the test pool to a water cell.

The TFO harness accepts optional `expect.trace_z` and `expect.drop_z` arrays of
`[check index, minimum Z, maximum Z]`. Missing results, removed objects, nonfinite
positions and out-of-range endpoints fail the run even if the script finishes.
These ranges reject the old wrong-facing patch ray results and pass the brush
control and the corrected patch entity.

In TFO, grenades dropped on five E1M1 floors came to rest 1.3 units above them
(floors at -80, 0, -192, -176 and -280). One dropped onto a ledge at 64 rolled
off and came to rest at 49. `compiler_regression.py` checks that every brush
becomes a closed ledge with outward triangles and twinned edges.

**Negative zero (fixed 20 November 2026).** IVP mishandles `-0.0`. The
`(x, -z, y)` conversion turned every point at world z=0 into y=-0.0. Crates
dropped on such a floor bounced for about three seconds, then froze with their
real PHY hull 4.7–7.5 units inside it (0 of 8 positions correct). Retail Angel
City rests the same crate on its floor at every drop height tried. Changing
only those four coordinates to +0.0 made every crate rest upright at z=0.5;
the rebuilt compiler gives 8 of 8 correct rests at the same positions. The
writer now stores every IVP float zero as +0.0, and the compiler regression
rejects negative zeros in any VPhysics solid. Controls that ruled out other
causes: world contents set to retail's 33570819 (no change), the TF1 content
mods enabled (no change), and the floor moved down 4 or 32 units (clean rests).

**Update, 27 December 2026:** the cause is TFO's memory addresses, not the map;
see [Physics launches](#physics-launches-25-december-2026). The notes below are older.

**Still open: bad sessions, not the origin.** The earlier "near the origin"
failure is a property of the TFO session, not of the drop position. Repeating
one fixture's sequential crate drops (at (0,0), (-5,-45), (300,300) and (0,0)
again, from z=64) in separate launches:

- Every launch is all good or all bad. In a good one, every crate lands flat and
  rests at z=0.5. In a bad one, every crate sinks through the floor on first
  contact (z -2 to -5 at t=0.6 s), is thrown around for about 3 seconds, and
  stops in an impossible pose: tilted 20 to 58 degrees above the floor, or
  2.3 units into it. A bad launch repeats exactly, to 1/32 unit.
- The same BSP flips between launches (byte-identical lumps): the current
  fixture went good, bad, good. A copy with the floor moved +512 in x and no
  patch went bad, then good, so bad drops 420 units from the origin fail too.
  The earlier origin failures were bad launches.
- Splitting the floor into 96 separate 256-unit brushes did not help: 3 of 6
  launches were bad.
- Retail Angel City in 4 launches (32 drops) never let a crate through: the
  lowest rested at z 130.5, on the floor. These crates were dropped together
  and pile up (z about 130, 140 or 150), so a few rest leaning on another crate
  (up to 36 degrees in one launch) and tilt alone does not judge them. Retail
  launches also differ from each other: two matched to 1/32 unit, two did not.
  So TFO has launch-dependent physics, but only the compiled floor lets crates
  through in some launches.
- The logs of good and bad launches show no difference. The compiled world
  solid uses retail's conventions: mass centre at the origin and surface
  deviation byte 227, as Angel City's first static solid has.

Moving the world solid's mass centre to its volume centroid did not help and
made patch drops fail, so it was reverted. Single launches cannot tell a fix
from a good launch: test any change over at least six launches. Evidence:
`.local/respawn/phase2-crate-*-20261120/`, including `phase2-crate-origin-20261120/`
(fixtures `a` current, `b` moved floor, `c` split floor, `retail`).

### Physics launches (25 December 2026)

Crates (`models/containers/crate.mdl`) dropped 64 units above a floor, in separate launches:

| Map | Runtime | Launches | Bad |
| --- | --- | ---: | ---: |
| retail Angel City, 12 crates over pilot spawns | R1Delta 5.0.10 | 6 | 0 |
| the same | TFO | 3 | 2 |
| `drop43`: flat, curved, stacked, thrown | R1Delta 5.0.10 | 6 | 0 |
| `drop43z`: the same drops on floors at z=0 and z=64 | TFO | 9 | 5 |

- **A bad launch** is bad on both floors at once, and its single crates end in the same place, to 1/32
  unit, as in any other bad launch. Paths are the same until the first contact, where the crate sinks
  2 to 5 units into the floor. In the November control Angel City's crates were dropped in a pile, which
  hid this.
- **Even a good TFO launch can lose a crate.** In 2 of 5 good launches (one of `drop43`, four of
  `drop43z`) one crate fell through the 16-unit floor: the lowest of a stack, and one dropped from
  128 units. R1Delta lost only the crate over the origin (TF1-07).
- **Our solids match retail's:** node boxes and spheres, triangle order, pierce indices, edges and
  ledge headers agree with what remap writes for the same points (`ivp43.py`, on `mp_box` and
  `mp_lobby`). Retail shares one point list between all ledges of a solid; remap gives each its own.
- **Not the cause:** no dword of `vphysics.dll`'s `.data` has one value in the three bad launches and
  another in the two good ones, and every thread had the default floating-point mode (`probe43.py`).
- **DLLs:** TFO's `Bin/vphysics.dll` (sha256 `2faad372...`, September 2017) imports
  `libtcmalloc_minimal.dll`. The copy in R1Delta's `bin_tfo` (sha256 `229eb841...`, April 2017) does not.

#### Cause: bit 35 of the heap address (27 December 2026)

The IVP manager in `vphysics.dll` keeps a stack of phases and marks an empty one with index -1.
Many functions read the top entry without checking for that. Entry -1 is the high half of the heap
pointer stored just before the stack, and its bit 3 is bit 35 of the address. When it is set, new
contacts are handled as if a phase were active, and the prop sinks. The unchecked "clear flag"
writes can also change that pointer.

`TFO.exe` allows 64-bit address randomisation (`HIGH_ENTROPY_VA` in its PE header), so Windows
sets that bit in about half of all launches. Retail `Titanfall.exe`, which R1Delta runs, lacks the
flag and keeps its heap below 2^35.

Tested with `drop43z` in a separate copy of TFO:

| `vphysics.dll` | Heap | Launches | Bad |
| --- | --- | ---: | ---: |
| calls run in order, own allocator at 13 addresses with bit 35 clear | fixed | 24 | 0 |
| the same at 6 addresses with bit 35 set | fixed | 8 | 8 |
| original threading, own allocator at 2^40 | fixed | 7 | 0 |
| original threading, the same address plus 2^35 | fixed | 3 | 3 |
| the unchanged DLL, `HIGH_ENTROPY_VA` cleared in `TFO.exe` | Windows' | 10 | 0 |
| **index starts at 0, at an address where the stock code always fails** | fixed | 1 | 0 |
| **index starts at 0, `TFO.exe` unchanged** | Windows' | 10 | 0 |

The same comparison in the maintainer's own TFO install (28 December 2026), with only
`Bin/vphysics.dll` changed. All launches finished without a crash:

| `vphysics.dll` | Map | Launches | Single crates inside the floor | Any crate through the floor |
| --- | --- | ---: | ---: | ---: |
| stock | `drop43z` | 10 | 4 | 6 (includes those 4) |
| **index starts at 0** | `drop43z` | 12 | 0 | 0 of 192 crates |
| stock | retail Angel City | 3 | 0 | 0; two crates rested 18 units higher in one launch |
| **index starts at 0** | retail Angel City | 3 | 0 | 0; all three agree |

So a stock launch whose single crates rest well can still lose stacked ones. That install stays
patched (sha256 `3b518c02...`), and the fault is reported to TFORevive
([issue 60](https://github.com/TFORevive/bugs/issues/60)).

**Fixed from the hook (29 December 2026).** The same bytes written in memory by `DoBinaryPatches`
([pull request 28](https://github.com/TFORevive/tforevive_cpp/pull/28)), tested on a hook built from the
release (`build-135`) with the heap at an address that always fails: 3 of 3 launches good with the patch
(48 of 48 crates), 3 of 3 bad with the same build without it. The hook runs about 10 seconds before the
engine asks for `vphysics.dll`. Logs: `F:/mrvn-light-ab/tfo02`, `D:/Games/.ares-mrvn-tfo/Logs`.
Titanfall 1 has the same constructor (`-1` at file offset `0xfeec1`); its exe allows no high addresses.

- **One bit decides:** 0x10700000000 is good and 0x10800000000 is bad. In 20 earlier launches
  with Windows' own heap where the crate's collision data was located, the 11 with the bit set
  were all bad. Of the 9 with it clear, 7 were good and 2 left the single crates on their side; other
  blocks of those launches may have had the bit set.
- **Retail Angel City** with the flag cleared: 0 of 6 launches bad (2 of 3 before), and
  every launch ends as in R1Delta except for one crate of twelve that differs in some.
- **The fix is R1Delta's** (`src/engine/vphysics/physics_manager.cpp` in its public source): start the
  index at 0, so that an empty stack reads a zeroed entry. Pushes count up first, so real entries
  move to 1-31. `tfo_physics_patch.py --game ... apply` changes those four bytes in
  `Bin/vphysics.dll`; `revert` undoes it. TFORevive could write the same bytes when the DLL loads.
- **Where, in TFO's DLL** (sha256 `2faad372...`): the constructor sets the index (manager `+0x140100`)
  at `0xda9b6`; the stack is at `+0x140080` and the pointer at `+0x140078`. The new-contact function
  `0xd9280` reads the entry at `0xd92f0` and tests bit 3. 16 of the 19 uses are unchecked.
- **Titanfall 2 has the same code:** its `bin/x64_retail/vphysics.dll` (sha256 `2452d36b...`) sets -1 at
  `0x680f2` (index `+0x140120`, stack `+0x1400a0`, pointer `+0x140098`), 20 of 22 uses are unchecked
  (bit 3 at `0x6df5c`), and `Titanfall2.exe` allows the high addresses. It does not matter in game (TF2-36): 25 of
  25 Northstar launches rested twelve dropped crates, because no VPhysics environment exists in a match. The
  interface object (`+0x1caef0`) lists its environments at `+8` with the count at `+0x20`, which was 0, and
  no object with the environment's vtable (`+0x198e10`) was in memory at ten samples. What simulates
  the crates was not found; IVP is the only physics engine named in the DLLs.
- **Another R1Delta fix, not needed here:** a contact destroyed while it is the newest stays on the
  manager's list and can crash the level shutdown (`src/vphysics/physics_mindist.cpp`).
- **Ruled out:** the DLL version, uninitialised heap and stack memory, reads past the end of
  a block, parallel processing, `vphysics_threadmode 0`, the timing of the steps, and reuse of freed memory.
- **Good launches still differ a little** in where stacked and thrown crates end, because of the
  threads. With the calls run in order they are identical.

Evidence, local only: `F:/mrvn-light-ab/tfo02` (`run2.py`, `run7.py`, `angel.py`, `hi.py`) and
`F:/mrvn-light-ab/tfo03` (`ab.py`, 28 December).

## Portals

TF1 shares TF2's cell and portal layouts and generator (see
[RESPAWN_TRICOLL_PORTALS.md](RESPAWN_TRICOLL_PORTALS.md)). The generator also
writes the cell AABB tree, which the TF1 path previously wrote a second time.

Two fixes came out of TF1 testing; both also apply to TF2:
- **Null shaders:** `_viewportals` crashed remap on any real map, because
  structural brush classification read sides with no shader.
- **Vertex-edge lists:** these now hold only edges ending at the vertex. Retail
  has at most five per vertex (Angel City, Colony, Glitch, Homestead).
  T-junctions stay in the intersection tables.

The original full `_viewportals` E1M1 build had 5,728 cells and 14,864 directed
portals, and crashed the TFO renderer at `client.dll+0x5ea574`. The native renderer
uses 1024-bit cell masks with two sentinel bits. Convex merging alone reduced the
map to 1,832 cells but still crashed during cell traversal. The generator then
clustered regions to the native budget of 1,022 cells; since 6 November 2026 its
cells are whole BSP subtrees instead (see the portal notes).

The resulting E1M1 map has 1,022 cells and 11,132 directed portals. TFO completed
all six harness traces and three camera views without a crash. The three saved
screenshots show the requested rooms, floors, walls and doorway geometry. This
resolves that map's load/traversal crash. Culling itself was wrong until 6
November 2026: cells are now whole BSP subtrees, and E1M1's portal build renders
the same as the portal-free build in R1Delta and TFO (see
[RESPAWN_TRICOLL_PORTALS.md](RESPAWN_TRICOLL_PORTALS.md#in-game-culling-with-_viewportals-6-november-2026)).
The two-game regression includes a dense 1,156-pillar fixture split by a sealed
wall: both outputs fit the cell budget, connect points within one side, and keep
the two sides disconnected.

Portal validation now runs on TF1 as well as TF2, including the standalone
`portals.py` CLI. All 11 mounted TF1 maps and six TF2 samples pass it. TF1 `mp_o2`
has an empty global access root with float32 accumulation sentinels (minimum
`FLT_MAX`, maximum `-FLT_MAX`); that exact zero-count global form is accepted,
while nonempty or nonglobal inverted roots are rejected.

## Native fluid buoyancy controls (5 November 2026)

A local probe compares three BSPs whose only different lump is
`PHYSICS_COLLIDE` (29). The compiled variant uses remap's fluid solid; the
retail control substitutes Angel City's fluid solid 11 and its fluid keydata
(with the index adjusted); the third removes that fluid solid and keydata.
Collision cells, water contents, geometry, floor solids and external entities
remain identical. The retail geometry stays in local research files.

Each variant drops three stock physics models at matching dry and submerged
positions, separated to avoid prop contact. The water surface is Z=26 and the
floors are Z=-336. After eight seconds, successful native runs measured:

| Model | Compiled dry / wet Z | Retail control dry / wet Z | No fluid dry / wet Z |
| --- | --- | --- | --- |
| `models/containers/crate.mdl` | -326.969 / 19.2813 | -326.969 / 19.2813 | -326.969 / -326.625 |
| `models/containers/crate_orange_plastic.mdl` | -335.531 / -330.594 | -335.531 / -330.594 | -335.531 / -335.531 |
| `models/containers/barrel.mdl` | -320.281 / -320.563 | -320.281 / -320.531 | -320.281 / -320.281 |

The crate rises from its submerged spawn at Z=-128 with both emitted and
retail fluids, but falls to the floor when the VPhysics fluid is removed.
This directly demonstrates buoyancy from the emitted fluid in this scene.
The barrel and orange crate do not float in the retail control either; they
cannot serve as assumed floating-body expectations. Position and velocity
logging in the compiled, retail and no-fluid repeats showed all six bodies
stationary at sampling. All three selected runs pass two floor ray and six
prop height expectations. The maximum compiled/retail height difference is
0.032 units; removing the fluid lowers the submerged crate by 345.9063 units.
This does not establish arbitrary-volume buoyancy, currents, slime behavior,
underwater rendering or complete fluid parity.

The first model probe failed because custom drop models had not been
precached. The harness now precaches them during level initialization. One
retail run completed with floor failures (including dry objects), then the
repeat passed and matched the compiled result. That failed run is retained,
and its cause is unresolved. Startup-only stack-overflow failures are recorded
separately and are not counted as completed physics tests. The harness closes
its owned crash handlers on those failures.

Local evidence is under `.local/respawn/buoyancy-control/`: `source.json`,
`lump-identity.json`, `comparison.json`, the three `validation.json` files,
and native `compiled-position-repeat2-run/report.json`,
`retail-position-run/report.json`, and `none-position-repeat2-run/report.json`.
The failed retail run remains in
`retail-precache-run/report.json`.

## Convex water coverage and patch normals (5 November 2026)

The coverage helper subtracts each bounded convex fluid brush from a set of
disjoint dry fragments, clipping polygon faces and closing the cut caps. This
measures union volume without double-counting overlapping pools. Calculations
use double precision in coordinates relative to the cell. Authored non-axial
planes are retained until water-cell assignment; supplemental collision planes
do not define the water volume. Bounds-only coverage remains a cheap upper
bound and an exact fast path for axis-only groups.

Analytic C++ cases cover triangular prisms, a tetrahedron, opposed ramps,
nested/duplicate volumes, mixed axial and sloped pools, partial cell clipping
and translated non-unit planes. Two compiler fixtures distinguish actual water
coverage from its enclosing box: one triangular pool's bounds cover over half
the chamber while its true volume covers about a quarter, so the chamber stays
dry; a larger triangle still assigns water. The native TFO map loaded and
completed both floor rays and both rounded hull checks at z=0.03125 without
errors. Identical props dropped in the dry and flooded chambers both returned
positions. This is a load/collision smoke test, not proof of buoyancy or
underwater rendering.

The native probe also exposed harness self-collision: sweeps previously used a
null ignore entity and could hit the test player. Geometry rays and hulls now
ignore that player. The initial player hit failed the expected floor anchor;
the corrected rerun passed all four anchors. Enabled-mod configuration is now
backed up and restored as exact bytes, including BOM and newline style, even
when launching fails.

Output comparison exposed a separate render bug: map patch control points have
positions/UVs, but their normals were copied from uninitialized storage. The
Respawn mesh path now calls the existing Q3 mesh-normal calculation. Collapsed
control points borrow the closest usable grid normal, with a live face normal
as fallback when no grid normal is usable. Render validation rejects nonfinite
or non-unit normal vectors; retail's unreferenced zero-vector sentinel remains
allowed. Patch regressions check upward orientation, the analytic normal at a
symmetric dome center, and a collapsed grid with one live triangle. Both TF1
and TF2 patch/patch-entity/collapsed fixtures repeat twice with byte-identical
lump payloads (12 repeated builds). The saved failing patch output is rejected
by the new normal validator.

The Release build, 53 compiler fixtures, C++ encoding/geometry tests and 192
Python tests pass. All 53 matched pre-normal-fix BSPs retain identical collision
lump payloads. These results do not close the remaining physics, lighting,
streaming and visibility parity gaps below.

## Virtual triangle meshes and vtric (5 November 2026)

TFO gives every TRICOLL header VPhysics collision without any keydata:

- `engine.dll` RVA 0x245f60 parses PHYSICS_TRIANGLES as `u16 count`,
  `u16 size[count]`, then concatenated blobs; sizes 0 and 0xffff are null
  (0xfffe is a real size; see the decoded layout below). Its count equals the TRICOLL header count (Angel City: 5,806 headers,
  1,403,258 blob bytes). RVA 0x246090 then calls `IPhysicsCollision` vtable
  slot 0x1a0 (Source's `CreateVirtualMesh`) once per TRICOLL header
  (`size / 44`, computed at 0x242b20), with the header index as user data and
  `buildOuterHull = (lump size <= 0)`. An empty lump, as remap writes, makes
  the engine build the hulls itself.
- `server_local.dll` RVA 0x7bc000 makes one static physics object per virtual
  mesh index 0..8191. Each `vtric { "index" "contents" }` entry (collected by
  the keydata parser at 0x7bc600) only sets the contents of the object with that
  index; `virtualtrimeshes {}` enables the pass. The world physics object reads
  `staticsolid 0` (0x7bc2b0); a model with no solids crashed there with a null
  read, which is why an earlier "virtual-only" probe crashed.
- In Angel City, Colony, Lagoon and Fracture (15,524 headers, 2,590 `vtric`),
  a header has a `vtric` entry exactly when its collision-grid contents have a
  player, NPC or Titan clip bit and none of SOLID, WINDOW or GRATE. The entry's
  contents equal the grid contents. Solid (0x1), window (0x2), grate (0x8) and
  bullet-clip/LOS (0x480000) headers have none.

remap therefore writes no world patch prisms and emits `vtric` by that rule
(`physics-virtual-mesh` regression fixture). Native TFO evidence, crates dropped
from z=96 onto a flat 1024-unit world patch at z=0 over a catch floor at z=-512:

- Without prisms, four crates rested at z=0.44..0.47, including the patch
  centre vertex, where one earlier prism probe fell through. Traces and hulls hit
  z=0 and z=0.03125.
- With the old prisms on the same map (one run), crates rested at z=8.8..17.6
  and moved up to 326 units sideways, consistent with prisms and virtual mesh
  overlapping; the instability below means this needs repeating.
- A player-clip patch with its `vtric` entry let its crate fall through to the
  catch floor, while the same BSP without the entry held it at z=64.47.

Repeated runs exposed an unresolved VPhysics instability that is **not**
specific to virtual meshes. In 16-crate maps, whole runs failed: 6 of 12 runs
with 8 crates on a patch and 8 on a brush slab, 3 of 4 when dropped from z=400,
and 3 of 4 on a brush-only map with no patches at all. Within a run, trajectories
are bit-identical to passing runs until first contact (x/y jitter shows the
contact), after which the crate falls at full gravitational acceleration through
the surface; it then bounces irregularly around z=-480..-499 on the catch floor
instead of resting at -511.6. Failures did not correlate with startup retries,
the Playing game-state transition (a 2-second wait after it did not help) or
contact time after spawn. Earlier retail-fluid floor failures may be the same
effect. A retail control dropped 16 crates 64 units above separate Angel City
spawn points in four runs: 62 of 64 settled on the traced floor, but in one run
two fell straight through floors at z=128 and 144 (to -16 and -40). TFO itself
therefore loses props through retail floors, consistent with grenades reported
falling through floors in normal play. Compiled maps failed more often (often all
16 crates of a run), so a remap contribution is not ruled out. Until resolved,
native drop results need repeats, and one failing run does not show a
collision defect. The harness's `drop_samples` option logs drop positions every
0.2 seconds.

## Record fields against retail (25 December 2026)

Checked on the retail maps named, by `validate_records.py` or the scripts in
`.local/respawn/light-ab/`. TF2 uses the same records and rules unless said otherwise. TFO
addresses are RVAs in `engine.dll`.

### Rotated bounds

- **MESH_BOUNDS (81):** the origin and radius are the smallest sphere around the mesh. The box
  is `|x - t*y| <= ex`, `|y + t*x| <= ey` about that origin (not normalised), with
  `t = k/126` in [-1, 1]. Every mesh of five maps fits this form. The angle with the smallest
  floor area matches 96-99.9% of meshes; that rule is fitted.
- **CM_GEO_SET_BOUNDS and CM_PRIMITIVE_BOUNDS (88, 90):** int16 origin, `-32768*cos`, extents,
  `-32768*sin`: `|c*x + s*y| <= ex`, `|c*y - s*x| <= ey`. The angle is that of the hull edge with
  the smallest box; extents are rounded up. All 1,500 brushes sampled on Boneyard and O2 match.
- `check_rotated_bounds` passes on all 65 retail maps, with 0.25 units of tolerance.

### Straddle groups

CM_GRID's last field (85) counts, and CM_GEO_SETS' first field (87) names, the sets that lie in
more than one cell. The engine keeps a stamp per number and skips a set it has already tested in
this trace (`0x250d76`, `0x251405`; stamps allocated at `0x240740`). 0 means "always test". TF1
uses a number for each distinct list of cells (at most 3,437), TF2 about one for each set (at most
6,348). remap gives each such set its own number.

### Mesh styles and lightmap rectangle

MESHES (80) keeps Source's face fields: `styles[4]` (0, -1, -1, -1 when lightmapped, else all -1),
then the lightmap rectangle, `floor(min - 0.5)` to `ceil(max - 0.5)` in luxels; unlit meshes have
-1, -1, 255, 255. All 36,366 meshes on six maps match.

### Brush side properties (94)

- **Bits 0-13** are the texture. Both games mask with 0x3fff (`0x2451f1`; TF2 `engine.dll`
  `0x128c52`). No retail map has more than 443 textures.
- **0x4000** marks a bevel. **0x8000** is Source's "thin": the side's shortest edge is 16 units or
  less (99.1-100% on three maps; fitted). The engine only reports it (`0x25165f`). About one in ten
  retail bevels has it too, rule unknown.

### Material flags

TEXTURE_DATA, MESHES and TRICOLL_HEADERS hold the same bits for a material (all 7,885 headers on
three TF1 maps, all 19,409 on three TF2 maps; all but a few meshes). They follow from the VMT; 294 retail materials
could be read:

| Bit | Meaning | Agreement |
| --- | --- | --- |
| 0x10 | `$translucent` | 293 of 294 |
| 0x20 | `$vertexcolor` or `$vertexalpha` | 294 of 294 |
| 0x800 | `$bumpmap` (Source's `SURF_BUMPLIGHT`) | 294 of 294 |

0x800 is not an alpha-test bit: nine of retail's 172 alpha shadow casters lack it. remap reads
the VMT when it is mounted under `assets/materials/`. Without one, `trans` and `decal` materials get
0x10, and `alphashadow` ones 0x800. TF2 has no VMT: there every lit-bump mesh has 0x800, and nearly
every decal and translucent mesh 0x10; 0x20 is not written.

### Other lumps

On all 29 maps: texture data and brush records are numbered in order, the texture's two sizes are
equal, each contents mask occurs once, the models' mesh ranges add up to all meshes, lightmap steps
are 0, and meshes come as opaque, decal, translucent, sky with LEVEL_INFO's three starts between
them. On three maps, planes and normals are unit length and string offsets are packed in order.
remap's output has the same properties.

## Occluders (25 December 2026)

Lumps 117 and 118 (`func_occluder`) are drawn to the depth buffer before the world, with the
material `engine/occluderzfill` (TFO `engine.dll` `0x180420`, called at `client.dll` `0x709aa0`).
This needs `r_zfill` and no visible cell with flag 4 (`client.dll` `0x5ea2b0`, see below). It hides
everything behind it, itself unseen, from both sides: put it inside a wall.

An earlier version of this note said that occluders do nothing outdoors. That was remap's fault, not
the engine's: until 27 December 2026 it put flag 4 on every cell with a sky portal.

## Cell flags (27 December 2026)

Lump 0x6B holds `u16 portalCount, firstPortal, flags; s16 water` per cell. Checked on 17 TF1, 6 TF2
and 3 Apex Season 3 retail maps:

| Flags | Cells |
| --- | --- |
| 0 | no sky portal (portal type 1) |
| 1 | at least one sky portal |
| 3 | the cell of the `sky_camera` |
| 5 | rooms set apart from play that see only sky: dropship intro scenery, the TF2 menu stage |

While a cell with flag 4 is visible the client draws no cloud shadows and no occluders. `client.dll`
`0x5e9030` ORs the flags of the visible cells, `0x5ea2b0` stores the result for the view, and
`0x709aa0` passes it to `materialsystem_dx11.dll` `0x82f60`, whose draw setup then binds no cloud
texture. remap set flag 1 on every cell and flag 4 on every cell with sky, so no map made with it had
cloud shadows. It now follows the table. A cell gets flag 4 when all its portals
are sky and no player spawns in it. Maps need a recompile.

The same rule is used in all three games. Checked in game after the change: Stacks and a town of 28
houses in Northstar (index counts equal in 60 views), and two maps in R5Reloaded, which load and draw
as before; there the flags are the only lump that changed (`F:/mrvn-light-ab/apex13/cmp/d.py`).

DLLs: `client.dll` sha256 `0c8bba1e...`, `materialsystem_dx11.dll` `cc978e94...` (TFO).

## PHYSICS_TRIANGLES decoded (21 November 2026)

Read from the TFO `vphysics.dll` packer (`PackLedgesIntoHull` RVA 0x6870,
per hull 0x56b0), unpacker (0x6dd0) and the engine callback, and checked on all
blobs of five retail maps. Each blob is Source's packed virtual-mesh hull:

| Bytes | Contents |
| --- | --- |
| 4 | `u8 hullCount`, three zero bytes (always 1 hull in retail) |
| 5 per hull | `u8 faces, virtualFaces, edges, virtualEdges, baseVertex` |
| 4 per face | three edge indices in winding order, then `u8 pierce` |
| 2 per edge | `u8 v0, v1`: header-local vertex index minus `baseVertex` |

All hull headers come first, then each hull's faces and edges. The first face
to use an edge walks it v0 to v1 and the second v1 to v0, so faces are
counter-clockwise from outside. Faces `[0, virtualFaces)` and edges
`[0, virtualEdges)` get IVP's `is_virtual` bit; the packer puts virtual
items first and numbers edges by first use. `pierce` is the hull face IVP
stores as `pierce_index`. The unpacker builds an `IVP_Compact_Ledge` (marked as
having children) over the mesh's own vertex array, so no points are stored.
The earlier "count no larger than F" and "fourth count" are the virtual counts,
and the extra byte is `baseVertex` (nonzero in 1-4% of blobs).

How the engine uses it:

- `CreateVirtualMesh` is called with `buildOuterHull = (lump size <= 0)`.
  With the lump present the engine skips, for every header, the hull build
  (`CreateMeshHull` 0x45fc0: one IVP ledge per triangle, an
  `IVP_SurfaceBuilder_Ledge_Soup` compile with qhull, then packing). Its
  `GetVirtualMesh` callback (engine 0x245ce0) passes the blob pointer as
  `virtualmeshlist_t::pHull`. This is the only load-time saving; it was not
  timed.
- A null entry then means **no hull** for that mesh (the engine does not
  fall back to building one).
- Limits (`FitsInPackedHull` 0x67e0): 3 x faces <= 512 and
  `max(vertex) - min(minVertex, 255) <= 255`. Otherwise the original builds
  two hulls from the triangle halves (by index count, which drops the last
  triangle when the count is odd); queries use at most two hulls, hull 0 for
  triangles `[0, n/2)` and hull 1 for `[n/2, n)`. Retail never needed two.
- The hull's vertex for each IVP point is the nearest header vertex, lowest
  index on ties (0x53f0).

Retail writes a blob exactly for headers whose collision contents include
SOLID, WINDOW or GRATE, and 0xffff for clip-only and bullet-clip headers:
19,297 of 19,299 headers agree (one exception each in Angel City and
Fracture). Four retail blobs (Fracture 3, Relic 1) contain a degenerate face.

Retail bytes cannot be regenerated. The hull is IVP's simplified qhull hull:
translated copies of identical geometry give different face order,
triangulation and virtual bits in 605 of 1,003 Angel City pairs. Retail hulls
also drop extreme points (the hull of a 16-vertex pole keeps 10), leaving
vertices up to 849 units outside in a few headers, and the pierce face is
near, not at, the most opposite normal. `physics_triangles.py` builds an
equivalent hull instead: exact convex hull of the header's vertices
(double-sided polygon if flat), all faces and edges virtual (retail Angel City:
99% of faces, 89% of edges), most-opposite-normal pierce, simplified only when over
the limits. Field agreement with retail over the 16,214 structurally valid retail blobs:

| Map | Blobs | Same hull vertices | Same face/edge counts | Same base | Same faces | Bytes |
| --- | --- | --- | --- | --- | --- | --- |
| Angel City | 5,724 | 46.4% | 49.7% | 96.3% | 9.0% | 0 |
| Colony | 651 | 58.4% | 59.8% | 97.7% | 33.3% | 0 |
| Fracture | 4,225 | 53.8% | 57.6% | 98.8% | 25.3% | 0 |
| Lagoon | 2,295 | 61.5% | 64.4% | 98.0% | 20.7% | 0 |
| Relic | 3,319 | 45.0% | 50.5% | 98.1% | 15.2% | 0 |
| **All** | **16,214** | **50.7%** | **54.4%** | **97.6%** | **17.2%** | **0** |

Where the face sets agree, 77.6% of pierce indices agree (62,634 of 80,694);
the virtual counts agree for 4.7% of hulls. Only 40 regenerated hulls (0.25%)
leave a vertex more than 0.5 units outside (simplified to fit the limits,
worst 47.8 units in one Fracture header), against 298 retail hulls. Rebuilt
whole lumps (contents from the collision grid) pass `check_blob` with no
problems and are within 3% of retail size (Angel City 1,457,525 bytes against
1,414,872). Run `physics_triangles.py --compare MAP.bsp` to reproduce; the
in-game effect of a regenerated lump is untested.

### Native writer (30 November 2026)

remap writes the lump for TF1 and TF2 (`respawn/physics_triangles.h`). Retail TF2
uses the same layout and presence rule (Lagoon 4,257 headers, mp_box 37).
Because remap gives each triangle its own vertices, a 300-triangle header spreads
hull vertices over 900 indices; the header then begins with copies of the hull's
vertices and triangles index past them (at most 87 + 897, inside 10 bits). Hulls
whose face planes do not survive rounding to float metres are coarsened. In R1Delta
barrels rest on curved patches with these hulls (12 of 12) and fall through with the
empty lump or with `physics_triangles.py` hulls (1 and 0 of 12); see GOALS.md TF1-01.

## Still missing

- **Patch collision coverage:** correctly facing flat-entity rays and isolated
  VPhysics drops pass in TFO. The new six-surface sweep fixture covers 156
  front-facing world ray/hull cases. Exact convex merging fixes the reproduced
  compatible-brush shared-edge misses, and all 156 merged-brush results agree
  across TF1/TF2. Other orientations, backfaces, brush entities and Titan hulls were
  [checked on 25 December](RESPAWN_TRICOLL_PORTALS.md#tf1-patches-in-every-orientation-25-december-2026).
  See [the sweep study](RESPAWN_TRICOLL_PORTALS.md#swept-patch-comparison-4-5-november-2026).
- **VPhysics validation:** isolated flat-patch drops passed, but curved surfaces,
  other physics shapes and speeds, broader buoyancy cases, underwater cells and
  surface-specific effects need in-game tests. The controlled crate comparison
  above verifies emitted-fluid buoyancy for one scene.
- **TRICOLL_BEVEL_INDICES:** written with the functional rule, as TF2. It is a
  superset of Angel City's retail lists; exact retail selection remains open.

### Water draw bits

Fitted to retail; no game code for it was found. The engine draws the scene above and under the
water separately. A mesh and a static prop have one bit for each:

| | Above | Under |
| --- | --- | --- |
| `MESHES` flags | 0x100000 | 0x200000 |
| `sprp` flags | 4 | 8 |

An object gets the first when a dry cell refers to it and the second when a wet cell does (one with a
`LEAF_WATER_DATA` record). All 179,862 referenced world meshes and all 447,825 static props of the
retail TF1 maps follow this (`wmesh42.py`), among them 1,190 props with 8 alone. remap wrote 4 on
every prop, so TFO did not draw a sunken prop from under water; it does now. A wet cell that reaches
above its surface, as on a map with a single cell, counts as both. Retail has none.

### Water undersides

In all 11 retail TF1 maps with water, the water surface is drawn by two meshes with the same number of
triangles (`under43.py`): the water material, and `world/water/water_floating_village_beneath`, which
those of the water VMTs we could read name as `$bottommaterial`. Source's vbsp makes the second face
the same way. The second has mesh flags 0x203408 (0x303408 on Rise and Switchback).

remap adds that face under each upward `$shadertype Water` surface of the world. The material is the
VMT's `$bottommaterial`, or the retail one when the VMT isn't mounted; a VMT without the key gets no
underside. A map that has its own `$shadertype WaterBeneath` faces keeps only those. Without the
underside, both games drew black above a submerged camera, and no water fog.

### Underwater draw follow-up (15 November 2026)

Superseded on the underside and R1Delta by [Water undersides](#water-undersides).

Wet-cell world meshes now gain underwater participation (0x200000), while
TEXTURE_DATA excludes mesh draw bits. Water/WaterBeneath profiles preserve the
native 0x3008/0x3408 material masks. A freshly compiled rectangular room renders
geometry and fog in TFO; R1Delta still has a surface/upper-view failure.
Explicit reversed underside geometry is required. See RESPawn Phase 2's
[water evidence and limitations](RESPAWN_TF1_PHASE2.md#underwater-draw-and-camera-follow-up-15-november).
