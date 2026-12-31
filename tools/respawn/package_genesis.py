"""Produce three Genesis deliverables from a complete build_genesis_range output."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

import build_flowstate_map as fs
from apex_native_regression import entity
from build_genesis_range import LEVEL, PREFIX, gameplay

HERE = Path(__file__).resolve().parent
MOD = "MRVN.Genesis"
FLOW = "mp_mrvn_genesis__range"


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")


def modern_script(actors):
    template = (HERE/"genesis_modern.nut").read_text()
    ticks = {k: v for k, v in actors.items() if v["kind"] == "tick"}
    rest = {k: v for k, v in actors.items() if k not in ticks}
    anchors = gameplay(ticks, "// GENESIS_PLACEMENTS").replace("thread Genesis_tick", "Genesis_tick")
    return gameplay(rest, template.replace("// GENESIS_TICKS", anchors))


def developer_project(src, out, actors):
    """A level with native map entities and no dependency on either mod loader."""
    dev = out/"Developer"/"project"
    shutil.copytree(src/"assets", dev/"assets")
    shutil.copytree(out/"materials", dev/"materials")
    text = (src/(LEVEL+".map")).read_text()
    extra, calls = [], []
    for index, (name, row) in enumerate(actors.items(), start=1):
        kind = row["kind"]
        x, y, z = row["origin"]
        pos = f"{x} {y} {z}"
        yaw = row.get("yaw", 0)
        guid = f"{2*index:016x}"
        other = f"{2*index+1:016x}"
        if kind == "zip":
            end = " ".join(map(str, row["end"]))
            extra.append(entity("zipline", targetname=name, origin=pos, angles="0 90 0",
                                link_guid=guid, link_to_guid_0=other, Material="cable/zipline.vmt",
                                ZiplineVersion=3, ZiplineSpeedScale=1, ZiplineLengthScale=1,
                                ZiplineVertical=0, ZiplineAutoDetachDistance=150, Width=2,
                                _zipline_rest_point_0=pos, _zipline_rest_point_1=end))
            extra.append(entity("zipline_end", origin=end, targetname=name+"_end",
                                link_guid=other, ZiplineAutoDetachDistance=150))
        elif kind == "door":
            model = "mdl/door/canyonlands_door_single_02.rmdl"
            paired = row["double"]
            extra.append(entity("prop_door", targetname=name+"_0", model=model,
                                origin=f"{x-(60 if paired else 30)} {y} {z}",
                                angles="0 -90 0", link_guid=guid))
            if paired:
                extra.append(entity("prop_door", targetname=name+"_1", model=model,
                                    origin=f"{x+60} {y} {z}", angles="0 90 0",
                                    link_guid=other, link_to_guid_0=guid))
            if row["opened"]:
                calls.append(f'    Genesis_Open( GetEnt( "{name}_0" ) )')
        elif kind == "tick":
            extra.append(entity("info_target", origin=pos, angles=f"0 {yaw} 0",
                                targetname=name, script_name="static_loot_tick_spawn"))
        else:
            extra.append(entity("info_target", origin=pos, angles=f"0 {yaw} 0", targetname=name+"_anchor"))
            marker = f'GetEnt( "{name}_anchor" )'
            arg = {"target": f", int( {marker}.GetAngles().y )",
                   "loot": ", "+json.dumps(row.get("ref"))}.get(kind, "")
            calls.append(f'    thread Genesis_{kind}( "{name}", {marker}.GetOrigin(){arg} )')
    write(dev/(LEVEL+".map"), text+"\n"+"\n".join(extra)+"\n")
    template = (HERE/"genesis_modern.nut").read_text()
    pad = template[template.index("void function Genesis_pad("):template.index("void function Genesis_zip(")]
    loot = template[template.index("void function Genesis_loot("):]
    level = (HERE/"genesis_developer.nut").read_text()
    assert level.count("// GENESIS_PLACEMENTS") == 1
    script = level.replace("// GENESIS_PLACEMENTS", "\n".join(calls))+"\n"+pad+loot
    write(dev/f"platform/scripts/vscripts/mp/levels/_{LEVEL}.nut", script)
    write(dev/f"platform/scripts/levels/{LEVEL}.rson",
          f'When: "SERVER"\nScripts:\n[\n    mp/levels/_{LEVEL}.nut\n]\n')
    write(dev/f"platform/scripts/levels/settings/{LEVEL}.kv", '"LevelSet"\n{\n "PakList" { }\n}\n')
    shutil.copyfile(src/"actors.json", dev/"actors.json")
    for name in ("Genesis.html", LEVEL+".glb"):
        shutil.copyfile(src/name, dev.parent/name)
    return dev


def build_flow(src, out, actors, texconv):
    folder = out/"materials"
    folder.mkdir()
    images = sorted((src/"assets/textures"/PREFIX).glob("*.png"))
    subprocess.run([texconv, "-nologo", "-f", "BC1_UNORM_SRGB", "-srgb", "-m", "0",
                    "-o", folder, *images], check=True, stdout=subprocess.DEVNULL)
    materials = {PREFIX+p.stem: {"albedo": p.name} for p in folder.glob("*.dds")}
    materials[PREFIX+"sky"]["kind"] = "unlit"
    manifest = folder/"materials.json"
    write(manifest, json.dumps(materials, indent=2))
    result = fs.build_mod(src/(LEVEL+".bsp"), MOD, "range", out/"R5Flowstate",
                          materials=manifest, title="Genesis Range")
    mod = Path(result["mod"])
    scripts = mod/"scripts/vscripts"
    write(scripts/"mrvn_genesis/sv_genesis.nut", modern_script(actors))
    write(scripts/"scripts.rson", 'When: "SERVER"\nScripts:\n[\n    mrvn_genesis/sv_genesis.nut\n]\n')
    playlist = mod/"playlists_r5_patch.txt"
    text = playlist.read_text()
    key = "                disable_minimap"
    assert text.count(key) == 1
    write(playlist, text.replace(key, "                num_static_loot_ticks_to_spawn          6\n"+key))
    return mod


def build_reloaded(src, out, actors):
    package = src/"package"
    manifest = json.loads((package/"package.json").read_text())
    bsp = package/f"maps/{LEVEL}.bsp"
    digest = hashlib.sha256(bsp.read_bytes()).hexdigest()
    if manifest["level"] != LEVEL or digest != manifest["source_sha256"] or bsp.read_bytes() != (src/bsp.name).read_bytes():
        raise ValueError("Mismatched Genesis source and staged BSP")
    script = (package/f"platform/scripts/vscripts/mp/levels/_{LEVEL}.nut").read_text()
    if not script.endswith(gameplay(actors)):
        raise ValueError("Staged R5Reloaded script is stale")
    dest = out/"R5Reloaded"
    for item in manifest["files"]:
        if LEVEL not in item or not (package/item).resolve().is_relative_to(package):
            raise ValueError(item)
        path = dest/"package"/item
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(package/item, path)
    manifest["source_bsp"] = f"maps/{LEVEL}.bsp"
    write(dest/"package/package.json", json.dumps(manifest, indent=2))
    for f in ("stage_r5_map.py", "pack_vpk.py"):
        shutil.copyfile(HERE/f, dest/f)
    shutil.copyfile(HERE.parents[1]/"LICENSE", dest/"LICENSE")
    write(dest/"README.txt", f"""Genesis Range | R5Reloaded

Use an isolated Season 3 SDK 2.3 runtime with Canyonlands MU1, World's Edge,
common_flowstate_small and flowstate_all_loot. Close the game before installing.
Extract this folder and run from here with Python 3.10 or newer.

python stage_r5_map.py --level {LEVEL} --output package --game "F:/path/to/R5Reloaded" --install

Select {LEVEL} with TDM. The installer updates an earlier tracked
Genesis installation under this name. Keep a copy if you need the old version.
To remove the tracked files after closing the game, run

python stage_r5_map.py --level {LEVEL} --game "F:/path/to/R5Reloaded" --uninstall

This package is for local testing. It needs the game's own assets.
""")


def archive(folder):
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    hashes = {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    dest = folder.parent/f"Genesis-Range-{folder.name}.zip"
    prefix = "Genesis-Range-"+folder.name+"/"
    with zipfile.ZipFile(dest, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p, name in zip(files, hashes):
            z.write(p, prefix+name)
        z.writestr(prefix+"SHA256SUMS.txt", "".join(f"{digest}  {name}\n" for name, digest in hashes.items()))
    with zipfile.ZipFile(dest) as z:
        for name, digest in hashes.items():
            if hashlib.sha256(z.read(prefix+name)).hexdigest() != digest:
                raise ValueError(name)
    print(dest.name, len(files), "files verified", dest.stat().st_size, "bytes")


def finish(out, actors):
    write(out/"R5Flowstate/README.txt", f"""Genesis Range | R5Flowstate

Use an isolated R5Flowstate installation. Tested on FSv30.1, build J28.
Close the game. Copy the entire MRVN-Genesis folder to mods/MRVN-Genesis.
Back up mods/mods.vdf and add this entry inside its ModList braces once.

    "MRVN.Genesis"  "1"

Choose Genesis Range in the launcher. The playlist is mrvn_genesis and
the map is {FLOW}. Use the same mod on client and server.
Remove just that entry and folder with the game closed to uninstall.
Three special ammo slots use shield cells, following the range's omission
of ground stacks for these weapons.
""")
    dev = out/"Developer"
    write(dev/"README.txt", (HERE/"genesis_developer.txt").read_text(encoding="utf-8"))
    write(dev/"project/level.json", json.dumps(dict(
        level=LEVEL, source=LEVEL+".map", target_season=31, observed_gameplay_client_rbsp=54,
        native_build_verified=False, placements=dict(Counter(a["kind"] for a in actors.values())),
        units="inches", up="+Z", north="+Y", mode="survival",
        playlist_vars=dict(enable_static_loot_ticks=1, num_static_loot_ticks_to_spawn=6,
                           neutral_jump_pads_enabled=1, disable_minimap=1, loot_drones_spawn_count=0),
        materials="materials/materials.json", server=f"platform/scripts/vscripts/mp/levels/_{LEVEL}.nut",
        dependencies=["canyonlands_door_single_02", "octane_jump_pad", "cable/zipline",
                      "survival loot", "loot bins", "loot ticks", "training dummies"]), indent=2))
    for name in ("R5Reloaded", "R5Flowstate", "Developer"):
        folder = out/name
        with (folder/"README.txt").open("a", encoding="utf-8") as f:
            f.write("""
AI-assisted reconstruction based on the user-supplied ToonCraft Live
Genesis footage. The outer yards are estimates. For local development.

Step on the green pad between the bays. Jump again in midair for a boost.
Look up at either gold cable from the roof and use the Ride prompt.
Use the doors and supply bin, pick up equipment north of the red bay,
shoot the loot ticks below both roofs and the dummies in the Hall of Metrics.
""")
        archive(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--texconv", type=Path, required=True)
    args = parser.parse_args()
    src, out = args.source.resolve(), args.output.resolve()
    actors = json.loads((src/"actors.json").read_text())
    expected = dict(door=6, loot=80, tick=6, target=9, bin=1, pad=1, zip=2)
    if Counter(a["kind"] for a in actors.values()) != expected:
        raise ValueError("Expected the complete Genesis traversal build")
    out.mkdir(parents=True, exist_ok=False)
    build_reloaded(src, out, actors)
    build_flow(src, out, actors, args.texconv.resolve())
    developer_project(src, out, actors)
    finish(out, actors)


if __name__ == "__main__":
    main()
