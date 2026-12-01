#!/usr/bin/env python3
"""Add compact Minecraft loot bins to an existing local S3 map package.

GPL-2.0-or-later. Does not rebuild geometry or replace the level script.
"""
import argparse
import json
from pathlib import Path
import shutil

LEVEL = 'mp_mrvn_minecraft_survival_games'
PAK = LEVEL + '_chests'
MARKER = '// MRVN Minecraft compact chest integration v1'
SHARED = 'platform/scripts/vscripts/mp/sh_lootbin.gnut'
CAMERA = 'platform/scripts/vscripts/gamemodes/survival/cl_gamemode_survival.nut'
SELECT = 'platform/scripts/vscripts/sh_character_select_new.gnut'
CAMERA_MARKER = '// MRVN Minecraft waiting camera v1'
# Origin (the game adds 100 to Z) and angles: the cornucopia circle and its tower.
CAMERAS = (((-620, -760, 60), (6, 55, 0)), ((760, -620, 40), (4, 140, 0)))


def patch_lootbin(text):
    text = patch_animations(text)
    text = patch_closing(text)
    if MARKER in text:
        return text
    old = '\tif( GetCurrentPlaylistVarBool("lootbin_loot_enable", true) == true)'
    new = '''\t// Custom chests are filled explicitly after native bookkeeping is ready.
\tif ( GetMapName() == "mp_mrvn_minecraft_survival_games" &&
\t     ( lootbin.GetModelName() == "mdl/mrvn_minecraft/chest/single.rmdl" ||
\t       lootbin.GetModelName() == "mdl/mrvn_minecraft/chest/double.rmdl" ) )
\t\treturn

''' + old
    assert text.count(old) == 1, 'Unsupported native loot initializer'
    text = text.replace(old, new)
    old = '\tvector ang = AnglesCompose( lootbin.GetAngles(), <10, 0, 0> )'
    new = '''\tif ( GetMapName() == "mp_mrvn_minecraft_survival_games" &&
\t     ( lootbin.GetModelName() == "mdl/mrvn_minecraft/chest/single.rmdl" ||
\t       lootbin.GetModelName() == "mdl/mrvn_minecraft/chest/double.rmdl" ) )
\t{
\t\tfloat span = lootbin.GetModelName() == "mdl/mrvn_minecraft/chest/double.rmdl" ? 42.0 : 19.0
\t\ty = Graph( lootI + 1, 0, lootCount + 1, -span, span )
\t\tpos = lootbin.GetOrigin() + RotateVector( <3, y, 34>, lootbin.GetAngles() )
\t}
''' + old
    assert text.count(old) == 1, 'Unsupported native loot positions'
    return MARKER + '\n' + text.replace(old, new)


def patch_animations(text):
    marker = '// MRVN Minecraft in-place lid animation v1'
    if marker in text:
        return text
    for action in ('open', 'close'):
        old = f'\tif ( IsValid( lootbinParent ) )\n\t\twaitthread PlayAnim( lootbin, "loot_bin_01_{action}", lootbinParent, "ref" )'
        assert text.count(old) == 1, 'Unsupported native bin animation'
        new = f'''\tif ( MRVN_IsMinecraftChest( lootbin ) )
\t{{
\t\tlootbin.Anim_Play( "loot_bin_01_{action}" )
\t\tWaittillAnimDone( lootbin )
\t}}
\telse if ( IsValid( lootbinParent ) )
\t\twaitthread PlayAnim( lootbin, "loot_bin_01_{action}", lootbinParent, "ref" )'''
        text = text.replace(old, new)
    return text + '\n' + marker + '\n'


def patch_closing(text):
    marker = '// MRVN Minecraft chest closing v1'
    if marker in text:
        return text
    # Both VMs need the same use permission and prompt. Reopening preserves the
    # native hasBeenOpened flag, so it cannot generate another weapon roll.
    old = 'LOOT_BIN_CLOSABLE || GetCurrentPlaylistVarBool( "lootbins_infinite", false )'
    if text.count(old) != 2:
        raise AssertionError('Unsupported native bin close conditions')
    text = text.replace(old, 'MRVN_IsMinecraftChest( lootbin ) || ' + old)
    old = '\tif ( !LootBin_IsOpen( lootBin ) )\n\t\tanythingToOpen = true'
    assert text.count(old) == 1, 'Unsupported native bin use permission'
    text = text.replace(old, '\tif ( !LootBin_IsOpen( lootBin ) || MRVN_IsMinecraftChest( lootBin ) )\n\t\tanythingToOpen = true')
    return text + '\n' + marker + '''
bool function MRVN_IsMinecraftChest( entity bin )
{
    return GetMapName() == "mp_mrvn_minecraft_survival_games" &&
        ( bin.GetModelName() == "mdl/mrvn_minecraft/chest/single.rmdl" ||
          bin.GetModelName() == "mdl/mrvn_minecraft/chest/double.rmdl" )
}
'''


def patch_select(text):
    """Use the standard legend select here: the animated one only knows stock maps."""
    old = 'GetCurrentPlaylistVarBool( "r5reloaded_AnimatedCharacterSelect", true )'
    new = f'( GetMapName() != "{LEVEL}" && {old} )'
    text = text.replace(new, old)
    if old not in text:
        raise AssertionError('Unsupported native legend select')
    return text.replace(old, new)


def patch_camera(text):
    """Add the map's circle views to the native waiting-for-players cameras."""
    text = patch_select(text)
    if CAMERA_MARKER in text:
        start = text.index('\t\t' + CAMERA_MARKER)
        end = text.index('\t\tbreak\n', start) + len('\t\tbreak\n')
        text = text[:start] + text[end:]
    old = '\tswitch(map)\n\t{\n\t\tcase "mp_rr_desertlands_64k_x_64k":'
    if text.count(old) != 1:
        raise AssertionError('Unsupported native waiting cameras')
    vec = lambda v: '<' + ', '.join(str(x) for x in v) + '>'
    case = '\t\t' + CAMERA_MARKER + f'\n\t\tcase "{LEVEL}":\n'
    for origin, angles in CAMERAS:
        case += f'\t\t\tcutsceneSpawns.append(NewCameraPair( {vec(origin)}, {vec(angles)} ))\n'
    return text.replace(old, '\tswitch(map)\n\t{\n' + case + '\t\tbreak\n' + old.split('{\n', 1)[1])


def script(rows, doors=()):
    lines = ['global function MRVN_MinecraftChests_Init', '',
             'void function MRVN_MinecraftChests_Init()', '{',
             '    PrecacheModel( $"mdl/mrvn_minecraft/chest/single.rmdl" )',
             '    PrecacheModel( $"mdl/mrvn_minecraft/chest/double.rmdl" )',
             '    PrecacheModel( $"mdl/mrvn_minecraft/chest/iron_door.rmdl" )',
             '#if SERVER', '    thread MRVN_SpawnMinecraftChests()', '#endif', '}',
             '#if SERVER', 'void function MRVN_SpawnMinecraftChests()', '{',
             '    FlagWait( "EntitiesDidLoad" )', '    wait 0.1']
    vec = lambda values: '<' + ','.join(str(v) for v in values) + '>'
    for row in rows:
        lines.append(f'    MRVN_MinecraftChest( $"mdl/mrvn_minecraft/chest/{row["size"]}.rmdl", {vec(row["origin"])}, {vec(row["angles"])}, "{row["id"]}", {2 if row["size"] == "double" else 1} )')
    for row in doors:
        # The leaf extends local +Y; a door whose source leaf runs the other way turns around.
        yaw = (row['angles'][1] + (180 if row['model'] == 'iron_negative' else 0)) % 360
        lines.append(f'    MRVN_MinecraftDoor( {vec(row["origin"])}, <0,{yaw},0>, "{row["id"]}" )')
    lines += ['}', '''void function MRVN_MinecraftDoor( vector origin, vector angles, string name )
{
    entity door = CreateEntity( "prop_door" )
    door.SetValueForModelKey( $"mdl/mrvn_minecraft/chest/iron_door.rmdl" )
    door.SetValueForKey( "targetname", name )
    door.SetOrigin( origin )
    door.SetAngles( angles )
    DispatchSpawn( door )
}

void function MRVN_MinecraftChest( asset model, vector origin, vector angles, string name, int rolls )
{
    entity bin = CreateEntity( "prop_dynamic" )
    bin.SetScriptName( "survival_lootbin_spawned" )
    bin.SetValueForKey( "targetname", name )
    bin.SetValueForKey( "solid", 6 )
    bin.SetModel( model )
    bin.SetOrigin( origin )
    bin.SetAngles( angles )
    DispatchSpawn( bin )
    InitLootBin( bin )
    bin.e.shouldSpawnLoot = true
    array<string> weapons = [ "mp_weapon_semipistol", "mp_weapon_rspn101", "mp_weapon_r97", "mp_weapon_alternator_smg", "mp_weapon_vinson" ]
    for ( int i = 0; i < rolls; i++ )
        AddLootToLootBin( bin, weapons[ RandomInt( weapons.len() ) ] )
}
#endif''']
    return '\n'.join(lines) + '\n'


def package_chests(package, models, placements, game, doors=None):
    data = json.loads(placements.read_text())
    rows = data['chests']
    files = []
    def write(rel, value):
        dest = package / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(value)
        files.append(rel)
    for shared, patch in ((SHARED, patch_lootbin), (CAMERA, patch_camera), (SELECT, patch_select)):
        # Keep a pristine local original before installing a shared-script hook.
        original = models.parent / (Path(shared).stem + '.original' + Path(shared).suffix)
        # Byte-preserving: some native scripts mix encodings.
        raw = (game / shared).read_bytes()
        if not original.exists():
            if LEVEL.encode() in raw:
                raise ValueError(f'Need pristine native {shared} for backup')
            original.write_bytes(raw)
        current = raw.decode('latin-1')
        crlf = '\r\n' in current
        patched = patch(current.replace('\r\n', '\n'))
        dest = package / shared
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((patched.replace('\n', '\r\n') if crlf else patched).encode('latin-1'))
        files.append(shared)
    rel = f'platform/scripts/vscripts/mp/levels/{LEVEL}_chests.nut'
    door_rows = json.loads(doors.read_text())['doors'] if doors else []
    write(rel, script(rows, door_rows))
    rson = package / f'platform/scripts/levels/{LEVEL}.rson'
    text = rson.read_text()
    entry = f' mp/levels/{LEVEL}_chests.nut'
    text = text.replace(' mp/levels/mrvn_minecraft_chests.nut', entry)
    if entry not in text:
        text += '\nWhen: "SERVER || CLIENT"\nScripts:\n[\n' + entry + '\n]\n'
    write(rson.relative_to(package).as_posix(), text)
    level = package / f'platform/scripts/vscripts/mp/levels/_{LEVEL}.nut'
    text = level.read_text()
    if '    MRVN_MinecraftChests_Init()' not in text:
        start = text.index('{', text.index('void function ')) + 1
        text = text[:start] + '\n    MRVN_MinecraftChests_Init()' + text[start:]
    write(level.relative_to(package).as_posix(), text)
    settings = package / f'platform/scripts/levels/settings/{LEVEL}.kv'
    text = settings.read_text()
    if PAK not in text:
        text = text.replace('"PakList" {', f'"PakList" {{ "{PAK}" "1"', 1)
    write(settings.relative_to(package).as_posix(), text)
    for source in sorted((models / 'pak').glob(PAK + '.*')):
        rel = 'paks/Win64/' + source.name
        dest = package / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        files.append(rel)
    assert any(p.endswith('.starpak') for p in files), 'Missing streaming model data'
    manifest = package / 'package.json'
    info = json.loads(manifest.read_text())
    obsolete = 'platform/scripts/vscripts/mp/levels/mrvn_minecraft_chests.nut'
    # Keep the generic stage_r5_map install/uninstall manifest restricted to
    # files owned by this level. The shared native hook has its own backup.
    info['files'] = sorted(set(info['files'] + files) - {SHARED, CAMERA, SELECT, obsolete})
    info['shared_files'] = [SHARED, CAMERA, SELECT]
    info['minecraft_doors'] = len(door_rows)
    info['minecraft_chests'] = {'containers': len(rows), 'single_loot_limit': 2, 'double_loot_limit': 4}
    manifest.write_text(json.dumps(info, indent=2))
    readme = package / 'README.txt'
    if readme.exists():
        notes = readme.read_text().replace('No survival-game rules, ring or loot.',
            'Includes chest loot; ring and mode rules come from the installed R5 playlist.')
        if 'Minecraft chest containers:' not in notes:
            notes += f'\n{len(rows)} Minecraft chest containers: singles hold 1 weapon + ammo; doubles hold 2 + ammo.\nChests open and close without refilling. Original chests and facing directions are preserved.\n'
        readme.write_text(notes)
    return files


def install_shared(package, game):
    for shared in (SHARED, CAMERA, SELECT):
        target = game / shared
        if target.exists():
            target.unlink()  # Do not write through an existing hardlink.
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(package / shared, target)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ('package', 'models', 'placements', 'game'):
        p.add_argument('--' + flag, type=Path, required=True)
    p.add_argument('--doors', type=Path, help='minecraft_doors.py placements; needs a BSP without static iron doors')
    p.add_argument('--install', action='store_true')
    args = p.parse_args()
    files = package_chests(args.package, args.models, args.placements, args.game, args.doors)
    if args.install:
        # Streaming files are held open by a running game. Check before copying
        # any scripts, so a live runtime cannot receive a partial patch.
        for rel in files:
            if rel.endswith('.starpak') and (args.game / rel).exists():
                with (args.game / rel).open('r+b'):
                    pass
        for rel in files:
            target = args.game / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target.unlink()
            shutil.copyfile(args.package / rel, target)
        record = args.game / f'mrvn_installed_{LEVEL}.json'
        if record.exists():
            data = json.loads(record.read_text())
            data['files'] = sorted(set(data['files'] + [rel for rel in files if LEVEL in rel]))
            record.write_text(json.dumps(data, indent=2))
    print(json.dumps(files, indent=2))
