#!/usr/bin/env python3
"""Package a compiled Apex v47 BSP for R5Reloaded and optionally install it.

Original implementation, GPL-2.0-or-later. Python 3.10+, standard library only
(Pillow, numpy and RePak for a loading screen).

The package holds what a native load needs and nothing game-derived:

* ``maps/LEVEL.bsp`` plus all five entity partitions (missing ones are
  written as empty ``ENTITIES02`` partitions, which the engine accepts);
* navmeshes from ``navmesh/`` beside the BSP, if any (``build_navmesh.py``);
* ``stbsp/LEVEL.stbsp``, remap's texture streaming data, if any: without it streamed
  textures stay at their small mips;
* ``vpk/{english,}client_`` and ``{english,}server_`` archives, because the
  dedicated server mounts the server archive and the client mounts its own;
* ``platform/scripts/levels/LEVEL.rson``, its settings ``.kv`` and a tiny
  server level script that prints a marker and keeps players inside the
  compiled bounds;
* on request a minimap (``build_minimap.py``) and a loading screen, as RPaks.

``--install`` copies the package into a game directory. It only accepts
``mp_mrvn_`` levels, refuses to replace a file it did not install earlier,
and records every installed path in ``mrvn_installed_LEVEL.json`` so that
``--uninstall`` removes exactly those files.
"""
import argparse
import hashlib
import io
import json
import re
import shutil
import struct
import zipfile
from pathlib import Path

from pack_vpk import pack_files

PAKFILE = 0x28
PARTITIONS = ("env", "fx", "script", "snd", "spawn")
BASE_PAK = "mp_rr_desertlands_64k_x_64k"  # shader sets of apex_materials.py, and world/dev/dev_gray_512
DEFAULT_PAKS = (BASE_PAK, "common_flowstate_small", "flowstate_all_loot")


def level_name(value):
    if not re.fullmatch(r"mp_mrvn_[a-z0-9_]{1,48}", value):
        raise ValueError("level must look like mp_mrvn_NAME (lowercase)")
    return value


def bsp_bounds(bsp):
    """World model AABB from MODELS lump 0x0E (first 24 bytes of model 0)."""
    with bsp.open("rb") as stream:
        header = stream.read(16 + 128 * 16)
        if header[:4] != b"rBSP" or struct.unpack_from("<H", header, 4)[0] != 47:
            raise ValueError(f"{bsp} is not an Apex rBSP v47")
        offset, length = struct.unpack_from("<II", header, 16 + 14 * 16)
        if length < 24:
            return (-4096.0,) * 3, (4096.0,) * 3
        stream.seek(offset)
        values = struct.unpack("<6f", stream.read(24))
    return values[:3], values[3:]


def level_script(level, mins, maxs, spawn, survival=True, pad=512, spawns=()):
    """The level's server script. survival: put the drop ship under the sky above the spawn (its height is
    0 otherwise; its path ends where the ground does, a drop of more than the map's height), and place the
    ground loot, which the game only does itself on maps with a zone data table."""
    places = ", ".join("<%.1f,%.1f,%.1f>" % tuple(o) for o, _ in spawns)
    yaws = ", ".join("%.1f" % y for _, y in spawns)
    lo = [m - pad for m in mins]
    hi = [m + pad for m in maxs]
    ship = f"""
void function MRVN_SetUpSurvival()
{{
    FlagWait( "EntitiesDidLoad" )
    if ( GameRules_GetGameMode() != "survival" )
        return
    vector start = <{spawn[0]:.1f},{spawn[1]:.1f},{spawn[2] + 72:.1f}>
    TraceResults up = TraceLine( start, start + <0,0,50000>, [], TRACE_MASK_NPCWORLDSTATIC, TRACE_COLLISION_GROUP_NONE )
    float height = up.fraction < 1.0 ? up.endPos.z - 256.0 : {maxs[2]:.1f}
    SURVIVAL_SetPlaneHeight( height )
    SURVIVAL_SetAirburstHeight( start.z + ( height - start.z ) * 0.25 )
    SURVIVAL_SetMapCenter( <{(mins[0] + maxs[0]) / 2:.1f},{(mins[1] + maxs[1]) / 2:.1f},0> )
    SURVIVAL_SetMapDelta( {maxs[2] - mins[2] + 512:.1f} )
    print( "MRVN_DROP_SHIP_HEIGHT " + height )
    if ( !Flag( "Survival_LootSpawned" ) )
        SURVIVAL_PlaceGroundItems()
}}
""" if survival else ""
    if spawns:
        # tdm is a stub in R5Reloaded: nobody is ever spawned and the camera stays at 0 0 0. The first wait
        # lets a map's own script (genesis_range.nut) go first.
        ship += f"""
void function MRVN_SpawnPlayers()
{{
    FlagWait( "EntitiesDidLoad" )
    if ( GameRules_GetGameMode() != "tdm" )
        return
    array<vector> places = [ {places} ]
    array<float> yaws = [ {yaws} ]
    while ( GetGameState() != eGameState.Playing )
        wait 0.25
    while ( true )
    {{
        wait 3
        foreach ( entity player in GetPlayerArray() )
        {{
            if ( !IsValid( player ) || player.p.isSpectating )
                continue
            if ( IsAlive( player ) )
            {{
                MRVN_TopUpAmmo( player )
                continue
            }}
            // the place farthest from living players, any of them when there are none
            int best = RandomInt( places.len() )
            float bestSpace = -1.0
            foreach ( int i, vector place in places )
            {{
                float space = -1.0
                foreach ( entity other in GetPlayerArray() )
                {{
                    if ( !IsAlive( other ) )
                        continue
                    float away = Distance( other.GetOrigin(), place )
                    if ( space < 0.0 || away < space )
                        space = away
                }}
                if ( space > bestSpace )
                {{
                    best = i
                    bestSpace = space
                }}
            }}
            DecideRespawnPlayer( player, true )
            player.SetOrigin( places[best] )
            player.SnapEyeAngles( <0,yaws[best],0> )
            player.UnfreezeControlsOnServer()
            if ( !IsValid( player.GetNormalWeapon( WEAPON_INVENTORY_SLOT_PRIMARY_0 ) ) )
            {{
                entity pistol = player.GiveWeapon( "mp_weapon_semipistol", WEAPON_INVENTORY_SLOT_PRIMARY_0, [] )
                pistol.SetWeaponPrimaryClipCount( pistol.GetWeaponPrimaryClipCountMax() )
                MRVN_TopUpAmmo( player )
                player.SetActiveWeaponByName( eActiveInventorySlot.mainHand, "mp_weapon_semipistol" )
            }}
            print( "MRVN_LEVEL_PLAYER_SPAWNED" )
        }}
    }}
}}

// tdm has no loot, so a player who has shot the reserve gets it back. The weapon reloads from the ammo pool and
// the backpack only shows the rounds: set both, as PickupAmmo (sh_survival_loot_actions.gnut) does.
void function MRVN_TopUpAmmo( entity player )
{{
    if ( !IsValid( player.GetNormalWeapon( WEAPON_INVENTORY_SLOT_PRIMARY_0 ) ) )
        return
    string ammo = SURVIVAL_Loot_GetLootDataByRef( "mp_weapon_semipistol" ).ammoType
    int ammoType = AmmoType_GetTypeFromRef( ammo )
    if ( player.AmmoPool_GetCount( ammoType ) >= 20 )
        return
    player.AmmoPool_SetCapacity( 65535 ) // only survival sets it (sh_onboarding.gnut); at 0 the pool stays empty
    player.AmmoPool_SetCount( ammoType, 60 )
    int missing = 60 - SURVIVAL_CountItemsInInventory( player, ammo )
    if ( missing > 0 )
        SURVIVAL_AddToPlayerInventory( player, ammo, missing )
}}
"""
    return f"""global function CodeCallback_MapInit

void function CodeCallback_MapInit()
{{
    print( "MRVN_LEVEL_INIT {level}" )
    thread MRVN_KeepPlayersInBounds(){chr(10) + '    thread MRVN_SetUpSurvival()' if survival else ''}{chr(10) + '    thread MRVN_SpawnPlayers()' if spawns else ''}
}}
{ship}
void function MRVN_KeepPlayersInBounds()
{{
    FlagWait( "EntitiesDidLoad" )
    while ( true )
    {{
        foreach ( entity player in GetPlayerArray() )
        {{
            if ( IsValid( player.GetParent() ) ) // a rider of the drop ship; the playerInPlane net bool can stay false
                continue
            vector p = player.GetOrigin()
            if ( IsAlive( player ) && ( p.x < {lo[0]:.1f} || p.x > {hi[0]:.1f} || p.y < {lo[1]:.1f} || p.y > {hi[1]:.1f} || p.z < {lo[2]:.1f} || p.z > {hi[2]:.1f} ) )
            {{
                player.SetOrigin( <{spawn[0]:.1f},{spawn[1]:.1f},{spawn[2]:.1f}> )
                print( "MRVN_LEVEL_PLAYER_RESET" )
            }}
        }}
        wait 0.5
    }}
}}
"""


def first_spawn(*partitions):
    """Find an authored start. remap writes info_player_start to _script.ent and the human spawns to _spawn.ent."""
    text = "".join(p.read_text(errors="replace") for p in partitions if p.is_file())
    blocks = re.findall(r"\{[^{}]*\}", text)
    for classname in ('info_player_start', 'info_spawnpoint_human_start', 'info_spawnpoint_human'):
        for block in blocks:
            if f'"{classname}"' in block:
                match = re.search(r'"origin"\s+"([^"]+)"', block)
                if match:
                    values = [float(v) for v in match[1].split()]
                    if len(values) == 3:
                        return values
    return None


def player_spawns(*partitions):
    """[(origin, yaw)] of the human spawns, each place once; the start if a map has no others."""
    text = "".join(p.read_text(errors="replace") for p in partitions if p.is_file())
    for wanted in (("info_spawnpoint_human", "info_spawnpoint_human_start"), ("info_player_start",)):
        found = {}
        for block in re.findall(r"\{[^{}]*\}", text):
            keys = dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', block))
            origin = [float(v) for v in keys.get("origin", "").split()]
            if keys.get("classname") in wanted and len(origin) == 3:
                angles = [float(v) for v in keys.get("angles", "").split()]
                found.setdefault(tuple(origin), angles[1] if len(angles) == 3 else 0.0)
        if found:
            return list(found.items())
    return []


def rename_cubemaps(bsp, level):
    """Name the cubemaps in the BSP's embedded archive after LEVEL. The game looks for them under the
    map's own name; without them everything that only reflects (bare metal) is black."""
    data = bytearray(bsp.read_bytes())
    entry = 16 + 16 * PAKFILE
    offset, length = struct.unpack_from("<2I", data, entry) if len(data) >= entry + 16 else (0, 0)
    if not length:
        return False
    new = io.BytesIO()
    renamed = False
    with zipfile.ZipFile(io.BytesIO(bytes(data[offset:offset + length]))) as old, zipfile.ZipFile(new, "w") as archive:
        archive.comment = old.comment
        for info in old.infolist():
            content = old.read(info)
            folder = info.filename.split("/")
            if len(folder) == 4 and folder[:2] == ["materials", "maps"] and folder[3] == "cubemaps.hdr.vtf" and folder[2] != level:
                info.filename = "/".join((*folder[:2], level, folder[3]))
                renamed = True
            archive.writestr(info, content)
    if renamed:
        data += bytes(-len(data) % 16)
        struct.pack_into("<2I", data, entry, len(data), len(new.getvalue()))
        bsp.write_bytes(data + new.getvalue())
    return renamed


def build_package(bsp, output, level, paks=DEFAULT_PAKS, minimap=None, loadscreen=None, repak=None, own_paks=(), play_area=None, title=None):
    """own_paks: RPaks of apex_materials.py; a .starpak beside one is shipped with it.
    play_area: (mins, maxs) outside which players are put back at the first spawn. Without it that is the
    world model's box and 512 units more, which takes in sky rooms and menu stages.
    title: the name players see; without it the game shows "#MP_MRVN_NAME"."""
    level = level_name(level)
    bsp = bsp.resolve()
    if minimap and not (Path(minimap) / f"{level}_minimap.rpak").is_file():
        raise ValueError(f"{minimap} holds no minimap of {level}; run build_minimap.py with --level {level}")
    if loadscreen and not repak:
        raise ValueError("a loading screen needs RePak")
    for pak in own_paks:
        if level not in pak.stem:
            raise ValueError(f"the name of {pak.name} must contain {level}")
    if output.exists():
        raise FileExistsError(f"{output} already exists; choose a new folder")
    maps = output / "maps"
    maps.mkdir(parents=True)
    source_stem = bsp.stem
    shutil.copyfile(bsp, maps / f"{level}.bsp")
    rename_cubemaps(maps / f"{level}.bsp", level)
    for extra in sorted(bsp.parent.glob(f"{source_stem}.bsp.*.bsp_lump")):
        shutil.copyfile(extra, maps / extra.name.replace(source_stem, level, 1))
    for part in PARTITIONS:
        source = bsp.with_name(f"{source_stem}_{part}.ent")
        target = maps / f"{level}_{part}.ent"
        if source.is_file():
            shutil.copyfile(source, target)
        else:
            target.write_bytes(b"ENTITIES02 num_models=1\n\0")
    streaming = bsp.with_suffix(".stbsp")
    if streaming.is_file():  # the client opens it loose
        (output / "stbsp").mkdir()
        shutil.copyfile(streaming, output / f"stbsp/{level}.stbsp")
    for source in sorted((bsp.parent / "navmesh").glob(f"{source_stem}_*.nm")):
        (maps / "navmesh").mkdir(exist_ok=True)
        shutil.copyfile(source, maps / "navmesh" / source.name.replace(source_stem, level, 1))
    files = {p.relative_to(output).as_posix(): p.read_bytes() for p in sorted(maps.rglob("*")) if p.is_file()}
    client = dict(files)
    ui = output / "paks/Win64"
    if minimap or loadscreen or own_paks:
        ui.mkdir(parents=True)
    if own_paks:
        # Their materials use shader sets of this retail pak, which has to be loaded first.
        paks = tuple(dict.fromkeys((BASE_PAK, *paks, *(p.stem for p in own_paks))))
        for pak in own_paks:
            for part in (pak, pak.with_suffix(".starpak")):
                if part.is_file():
                    shutil.copyfile(part, ui / part.name)
    if minimap:
        text = f"resource/overviews/{level}.txt"
        client[text] = (Path(minimap) / text).read_bytes()
        source = Path(minimap) / f"{level}_minimap.rpak"
        # Pair the loading screen with the automatically loaded level pak.
        # Preserve a level pak supplied by the author or requested in PakList.
        if loadscreen and level.casefold() not in {p.casefold() for p in paks} and not (ui / f"{level}.rpak").exists():
            shutil.copyfile(source, ui / f"{level}.rpak")
        else:
            shutil.copyfile(source, ui / source.name)
            paks = (*paks, source.stem)
    if loadscreen:
        from PIL import Image
        from build_minimap import image_pak
        with Image.open(loadscreen) as image:
            if image.size != (1920, 1080):
                raise ValueError("the loading screen must be 1920x1080 pixels")
            image_pak(image, f"loadscreens/{level}_widescreen", f"{level}_loadscreen", 8, repak, output)
        shutil.move(output / f"{level}_loadscreen.rpak", ui)
        shutil.rmtree(output / f"{level}_loadscreen-source")
    pack_files(client, output / "vpk", f"client_{level}.bsp.pak000")
    pack_files(files, output / "vpk", f"server_{level}.bsp.pak000")

    mins, maxs = play_area or bsp_bounds(maps / f"{level}.bsp")
    spawn = first_spawn(maps / f"{level}_spawn.ent", maps / f"{level}_script.ent") or [(a + b) / 2 for a, b in zip(mins, maxs)]
    levels = output / "platform/scripts/levels"
    (levels / "settings").mkdir(parents=True)
    script = f"mp/levels/_{level}.nut"
    (levels / f"{level}.rson").write_text(
        f'When: "SERVER"\nScripts:\n[\n {script}\n]\nWhen: "CLIENT"\nScripts:\n[\n]\n'
        'When: "SERVER || CLIENT"\nScripts:\n[\n]\n')
    pak_list = " ".join(f'"{p}" "1"' for p in paks)
    (levels / "settings" / f"{level}.kv").write_text(f'"LevelSet"\n{{\n "PakList" {{ {pak_list} }}\n}}\n')
    vscripts = output / "platform/scripts/vscripts" / script
    vscripts.parent.mkdir(parents=True)
    vscripts.write_text(level_script(level, mins, maxs, spawn, pad=0 if play_area else 512,
                                     spawns=player_spawns(maps / f"{level}_spawn.ent", maps / f"{level}_script.ent")))

    if title:
        # The game's own list of text files is shared by every map, so the name goes in a mod of its own.
        # Older SDK builds look for mods in platform/mods (gamesdk.dll+0x11E3A1), newer ones in mods.
        for mods in ("platform/mods", "mods"):
            mod = output / mods / level
            (mod / "resource").mkdir(parents=True)
            (mod / "mod.vdf").write_text(
                f'"mod"\n{{\n\t"name" "{title}"\n\t"id" "{level}"\n\t"description" "Text of the map {title}"\n\t"version" "1.0"\n'
                f'\t"author" "MRVN-Radiant"\n\n\t"LocalizationFiles"\n\t{{\n\t\t"resource/{level}_english.txt" "1"\n\t}}\n}}\n', encoding="utf-8")
            (mod / f"resource/{level}_english.txt").write_bytes(
                f'\ufeff"lang"\n{{\n\t"Language" "english"\n\t"Tokens"\n\t{{\n\t\t"{level}" "{title}"\n\t}}\n}}\n'.encode("utf-16-le"))

    manifest = dict(level=level, source_bsp=str(bsp),
                    source_sha256=hashlib.sha256(bsp.read_bytes()).hexdigest(),
                    files=sorted(str(p.relative_to(output)).replace("\\", "/")
                                 for p in output.rglob("*") if p.is_file()))
    (output / "package.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def install(package, game):
    manifest = json.loads((package / "package.json").read_text())
    level = level_name(manifest["level"])
    record = game / f"mrvn_installed_{level}.json"
    previous = set(json.loads(record.read_text())["files"]) if record.is_file() else set()
    installed = []
    for relative in manifest["files"]:
        if level not in relative:
            raise ValueError(f"refusing to install a file without the level name: {relative}")
        target = game / relative
        if target.exists() and relative not in previous:
            raise FileExistsError(f"{target} exists and was not installed by this tool")
    for relative in manifest["files"]:
        target = game / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()  # never write through a hardlink
        shutil.copyfile(package / relative, target)
        installed.append(relative)
    for stale in sorted(previous - set(installed)):
        (game / stale).unlink(missing_ok=True)
    record.write_text(json.dumps(dict(level=level, files=installed), indent=2) + "\n")
    return installed


def uninstall(game, level):
    level = level_name(level)
    record = game / f"mrvn_installed_{level}.json"
    if not record.is_file():
        raise FileNotFoundError(f"no install record for {level}")
    files = json.loads(record.read_text())["files"]
    for relative in files:
        (game / relative).unlink(missing_ok=True)
    record.unlink()
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bsp", type=Path, help="compiled BSP; sibling NAME_*.ent partitions are included")
    parser.add_argument("--level", required=True, help="installed level name, mp_mrvn_*")
    parser.add_argument("--output", type=Path, help="new package folder")
    parser.add_argument("--pak", action="append", help="level PakList entry (repeatable)")
    parser.add_argument("--own-pak", type=Path, action="append", default=[], help="your own RPak, from apex_materials.py (repeatable)")
    parser.add_argument("--minimap", type=Path, help="folder written by build_minimap.py for this level")
    parser.add_argument("--title", help="name of the map that players see")
    parser.add_argument("--loadscreen", type=Path, help="1920x1080 image shown while the map loads (needs --repak)")
    parser.add_argument("--repak", type=Path, help="RePak executable")
    parser.add_argument("--game", type=Path, help="R5Reloaded folder for --install/--uninstall")
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    result = {}
    if args.uninstall:
        result["removed"] = uninstall(args.game, args.level)
    if args.bsp:
        result["package"] = build_package(args.bsp, args.output, args.level, tuple(args.pak or DEFAULT_PAKS),
                                          args.minimap, args.loadscreen, args.repak, args.own_pak,
                                          title=args.title)
    if args.install:
        result["installed"] = install(args.output, args.game)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
