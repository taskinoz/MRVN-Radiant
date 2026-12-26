# Experimental Apex Season 31 client

The Apex gamepack has a **Season 31 client (experimental rBSP 54.1)** build
entry. Simple BSP still writes v47. Both write beside the MAP, so give each
target a separate working copy. Existing customized Radiant menus may need
the new entry from `install/gamepacks/ApexLegends.game/default_build_menu.xml`.

## Build

Build the Release `remap` target first. Run these commands from the repository
root with a fresh copy of the developer project in `work/project`. Its
`assets/shaders` and `assets/textures` directories must be under that base.

```powershell
$base = (Resolve-Path work/project).Path
$level = "$base/mp_mrvn_genesis_range"
& install/Release/remap.exe -game apexlegends_s31 -fs_basepath $base -bsp "$level.map"
if ($LASTEXITCODE) { throw "Compile failed" }
python tools/respawn/inspect_bsp.py "$level.bsp" --hash --output work/inventory.json
if ($LASTEXITCODE) { throw "Check streamed lumps" }
python tools/respawn/build_apex_s31.py --bsp "$level.bsp" --materials "$base/materials/materials.json" --output work/client
```

Keep the 2,064-byte BSP, uppercase `.XXXX.bsp_lump.client` files, entity
partitions and `.bsp.cubemaps.zip` together. The ZIP holds compiler output
for the packer. Packaging requires a new destination. It writes the level
RPak, starpak and two client wrap RPaks under `paks/Win64`. The project
contains the separate server script, settings, placement list and MAP.
Use the development branch's own server and navigation tools for those.

## Format and evidence

These rules are fitted to the PC J24 CL11700487 gameplay client. The
reference maps were `mp_rr_canyonlands_staging_mu1`, `mp_rr_thunderdome`,
`mp_rr_freedm_skulltown` and `mp_rr_desertlands_mu5`. Their Season 30
counterparts provided a control. No retail payloads are needed to compile.

* The little-endian version pair is 54, 1. Revision 30 precedes 128
  directory entries. Offsets follow cooker order with four-byte alignment.
  Empty arrays can still carry the current offset. Entries 0x39 and 0x3B
  can reserve space without corresponding wraps.
* The common Apex writer stages v47 privately. The streamed writer changes
  the static prop directory to version 54 and relocates the inner data to
  the virtual start of 0x23 plus 20. It strips probe padding (48 to 44
  bytes) and clears the two high child flags in each AABB tree.
* The virtual RTL size includes 6.5 bytes per texel. The writer drops the
  final BC4 plane of each page separately to store six bytes per texel.
  The sky retains remap's uncompressed type 1.
  The sampled maps also include compressed sky lump 0x61 and use 11/8
  headers. This optional representation remains unimplemented.
* Cubemap positions occupy 24 bytes each. The fields at +12 and +16 have
  unknown semantics and default to zero. The scale table uses zero per
  sample. The packer writes 56-byte v3 cube headers and six face-major BC6H
  mip chains per sample. The final header word defaults to zero.
* Wrap v7 paths include the `r2/` prefix. Lookup GUIDs exclude that prefix
  and include the physical `.client` suffix. The logical path length
  excludes the suffix and terminator. The packer uses uncompressed wraps
  and the existing MRVN Season 30 material and shader backend.

## Windows x64 preview, 27 December 2026

The [experimental release](https://github.com/taskinoz/MRVN-Radiant/releases/tag/experimental-rbsp54-s31-1)
has separate archives for the editor and Genesis. Extract each to a fresh
folder. Select Apex Legends and set its engine path to the extracted
`project` directory. Open `mp_mrvn_genesis_range.map` there. The release
includes the Python tools, so the build commands above also work from
the extracted editor folder with `./remap.exe` and the appropriate project path.

The Windows editor and Qt runtime come from [build 51945352738](https://github.com/taskinoz/MRVN-Radiant/actions/runs/51945352738).
The editor sources match this revision. The compiler, Apex menu and
packaging tools use the experimental branch. The editor loaded 502
primitives and 140 entities. The release project wraps 102 large texture
offsets by whole repeats. Only the base texture coordinates changed.
The door model requires local Apex assets for an editor preview.

This build has four lightmap pages and 2,002 probes. All 57 wraps and
four cubemaps matched on readback. Local release logs and checksums are
in `.local/respawn/genesis/s31-release/`. The runtime limitations below
still apply.

## Verification on 22 December 2026

The header, offsets, sidecar lengths, static prop relocation, cubemap
counts, probe strides, RTL sizes and permanent/temporary grouping were
checked against all four maps. Genesis produced 53 sidecars, three entity
partitions and 2,358 probes. All 39 permanent and 18 temporary files were
read back byte-for-byte. Four decompressed cube streams matched the baked
faces and mip levels. The v47 control also matched the geometry and the
three retained RTL page regions. The editor command was run from the shell.

Local evidence lives under `.local/respawn/genesis/` in `audit54/`,
`s31-build-compile.log`, `s31-control-compile.log`, `s31-menu.log`,
`s31-tests.log`, `verify_s31.py`, `s31-checks.json` and `s31-final/`.
The local handoff is `packages/Genesis-Range-S31-Experimental.zip`.

```powershell
$env:PYTHONPATH = "tools/respawn"
$env:REMAP_EXE = (Resolve-Path install/Release/remap.exe).Path
python -m unittest test_build_apex_s31 test_build_flowstate_map test_flowstate_materials test_inspect_bsp test_apex_tools test_rpak_apex test_flowstate_props test_flowstate_models
```

**Runtime validation is outstanding.** This is client output for developer
testing. No Season 31 development server or custom-level runtime was available.
Material and shader compatibility, native lighting, gameplay, repeated loads
and switching levels still need that environment. The earlier R5Reloaded
and Flowstate runs only establish behavior on those targets.
