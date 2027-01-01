#!/usr/bin/env python3
"""Photograph two or more builds of a Titanfall 2 map from the same places, in the same way.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later. Needs numpy, Pillow, Northstar,
a signed-in EA app and the ARES checkout (its Northstar harness runs the game in a profile of its own).

  python tools/respawn/capture_parity.py --map mp_lf_stacks --build retail=RETAIL.bsp --build ours=OURS.bsp \\
      --game C:/Games/Titanfall2 --tf2vpk tf2vpk.exe --output NEW_FOLDER [--poses poses.json]

Every build gets the same treatment, and that is the point: earlier comparisons went wrong because
only one side was renamed, lost its cubemaps, or had another exposure. For each build the tool

* installs the BSP, with the .ent and .bsp_lump files beside it, as a level whose name is as long as
  the retail one, and renames the cubemaps in it: the game looks for them under the level's own name;
* gives it the retail map's paks and the loose files of its VPK (--map names it);
* fixes the exposure at 1, turns the HUD off and captures each view twice, in order and then in
  reverse, so that pixels nothing draws show up as a difference (compare_images.py --again).

Then it writes sheet.png (one row a build, the first is the reference), again-NAME.png, alike.txt (what
compare_bsp.py finds unlike between the builds) and report.json with the SHA-256 of each BSP that
the game got. Read alike.txt before the pictures: whatever it lists is in them too.

poses.json is a list of [x, y, z, pitch, yaw], z at the eyes. Without it the views are from spawn points.
Retail files are copied into OUTPUT to run the game. Do not share that folder.
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import check_map
import compare_bsp
import compare_images
from inspect_bsp import inspect
from pack_vpk import pack_files

REPO = Path(__file__).resolve().parents[2]
PAKFILE = 0x28
NAME = 'MRVN.Parity'
LEVEL_SCRIPT = '''global function CodeCallback_MapInit

void function CodeCallback_MapInit()
{
	ClassicMP_SetLevelIntro( ClassicMP_DefaultNoIntro_Setup, ClassicMP_DefaultNoIntro_GetLength() )
	ClassicMP_ForceDisableEpilogue( true )
	Riff_ForceTitanAvailability( eTitanAvailability.Never )
}
'''
EXPOSURE_SCRIPT = '''global function MrvnParity_Init

void function MrvnParity_Init()
{
	thread MrvnParity_HoldExposure()
}

void function MrvnParity_HoldExposure()
{
	while ( true )
	{
		AutoExposureSetMinExposureMultiplier( 1.0 )
		AutoExposureSetMaxExposureMultiplier( 1.0 )
		AutoExposureSetExposureCompensation( 0.0 )
		AutoExposureSetExposureCompensationBias( 0.0 )
		AutoExposureSnap()
		wait 0.5
	}
}
'''
CONSOLE = ('sv_cheats 1', 'mat_autoexposure_override_min_max 1', 'mat_autoexposure_min 1', 'mat_autoexposure_max 1',
           'mat_autoexposure_min_multiplier 1', 'mat_autoexposure_max_multiplier 1', 'cl_drawhud 0', 'rui_drawEnable 0')


def level_name(retail, index):
    """A level name as long as RETAIL's: the cubemap entry is renamed in place."""
    name = f'mp_mrvn_{chr(ord("a") + index)}'
    if len(retail) < 6:
        raise ValueError(f'{retail} is too short a name to replace')
    return (name + 'x' * len(retail))[:len(retail)] if len(retail) >= len(name) else ('mp_' + name[3:])[:len(retail) - 1] + name[-1]


def map_files(bsp, retail, level):
    """{path in the mod: bytes} of the BSP and the files beside it, under the name LEVEL."""
    old, new = f'materials/maps/{retail}/'.encode(), f'materials/maps/{level}/'.encode()
    if len(old) != len(new):
        raise ValueError('the level name must be as long as the retail one')
    entry = inspect(bsp)['lumps'][PAKFILE]
    data = bytearray(bsp.read_bytes())
    start, end = entry['offset'], entry['offset'] + entry['length']
    data[start:end] = data[start:end].replace(old, new)
    files = {f'maps/{level}.bsp': bytes(data)}
    for part in check_map.PARTS:
        path = bsp.with_name(f'{bsp.stem}_{part}.ent')
        files[f'maps/{level}_{part}.ent'] = path.read_bytes() if path.is_file() else b'ENTITIES01\n\0'
    for path in bsp.parent.glob(f'{bsp.name}.*.bsp_lump'):
        lump = path.read_bytes()
        files[f'maps/{level}' + path.name[len(bsp.stem):]] = lump.replace(old, new) if '.0028.' in path.name else lump
    if old not in bytes(data[start:end]) and new not in bytes(data[start:end]):
        print(f'warning: {bsp} has no cubemaps for {retail}; the game will use its fallback', file=sys.stderr)
    return files


def spawn_views(bsp, count=6):
    """Views from COUNT spread spawn points, along their own direction."""
    entities = check_map.map_entities(bsp, inspect(bsp))
    found = {}
    for entity in entities:
        origin = check_map.vector(entity.get('origin', ''))
        if check_map.HUMAN.match(entity.get('classname', '')) and origin:
            found[origin] = (check_map.vector(entity.get('angles', '')) or (0, 0, 0))[1]
    if not found:
        raise ValueError(f'{bsp} has no spawn points; give the views with --poses')
    return [[*p[:2], p[2] + check_map.EYE, 0.0, found[tuple(p)]] for p in check_map.spread(list(found), count).tolist()]


def write_mod(folder, bsp, retail, level, vpk_files):
    mod = folder / NAME
    files = map_files(bsp, retail, level)
    (mod / 'paks').mkdir(parents=True)
    (mod / 'mod.json').write_text(json.dumps({
        'Name': NAME, 'Version': '0.0.1', 'LoadPriority': 100, 'RequiredOnClient': True,
        'Scripts': [{'Path': f'mp/levels/{level}.nut', 'RunOn': f'SERVER && MP && MAP_{level}'},
                    {'Path': 'mrvn_parity.nut', 'RunOn': f'CLIENT && MP && MAP_{level}', 'ClientCallback': {'After': 'MrvnParity_Init'}}]}, indent=2))
    scripts = mod / 'mod/scripts/vscripts'
    (scripts / 'mp/levels').mkdir(parents=True)
    (scripts / f'mp/levels/{level}.nut').write_text(LEVEL_SCRIPT)
    (scripts / 'mrvn_parity.nut').write_text(EXPOSURE_SCRIPT)
    (mod / 'paks/rpak.json').write_text(json.dumps({'Aliases': {
        f'{level}.rpak': f'{retail}.rpak', f'{level}_loadscreen.rpak': f'{retail}_loadscreen.rpak'}}, indent=2))
    for name, data in {**vpk_files, **files}.items():
        (mod / 'mod' / name).parent.mkdir(parents=True, exist_ok=True)
        (mod / 'mod' / name).write_bytes(data)
    pack_files(files, mod / 'vpk', f'client_{level}.bsp.pak000')
    return mod, hashlib.sha256(files[f'maps/{level}.bsp']).hexdigest()


def retail_files(tool, game, retail):
    """The loose files (models, materials) of the retail map's own VPK."""
    vpk = game / 'vpk' / f'englishclient_{retail}.bsp.pak000_dir.vpk'

    def call(*arguments):
        return subprocess.run([str(tool), *arguments], stdout=subprocess.PIPE, check=True).stdout
    names = [n.strip() for n in call('list', str(vpk)).decode().splitlines()]
    return {n: call('get', str(vpk), n) for n in names if n and not n.startswith(('maps/', 'depot/', 'scripts/', 'resource/'))}


def capture(harness, game, mod, level, views, output, settle=6.0):
    """Capture every view in order (first/) and in reverse (second/)."""
    poses = [dict(px=float(x), py=float(y), pz=float(z), pitch=float(p), yaw=float(w), roll=0.0) for x, y, z, p, w in views]
    with harness.Session(game, output / 'session', mods=[mod]) as session:
        session.load(level, 'tdm')
        for command in CONSOLE:
            session.run('ui', 'console', command=command)
        session.run('ui', 'clear_ui')
        session.run('client', 'camera', fov=90.0, **poses[0])
        time.sleep(10)
        order = list(enumerate(poses))
        for folder, sequence in (('first', order), ('second', order[::-1])):
            for index, pose in sequence:
                session.run('client', 'camera', fov=90.0, **pose)
                time.sleep(settle)
                if session.capture(output / folder / f'view{index:02}.png', engine=True) != 'engine':
                    raise RuntimeError('the engine wrote no screenshot')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--map', required=True, help='the retail map whose paks and VPK the builds use')
    parser.add_argument('--build', required=True, action='append', metavar='NAME=BSP', help='the first one is the reference')
    parser.add_argument('--game', required=True, type=Path)
    parser.add_argument('--tf2vpk', type=Path, default=REPO / '.local/respawn/tf2vpk.exe')
    parser.add_argument('--ares', type=Path, default=REPO.parent / 'ARES', help='ARES checkout')
    parser.add_argument('--poses', type=Path)
    parser.add_argument('--output', required=True, type=Path, help='new folder')
    args = parser.parse_args(argv)
    builds = [(name, Path(path).resolve()) for name, _, path in (b.partition('=') for b in args.build)]
    for name, path in builds:
        if not path.is_file():
            parser.error(f'--build {name}: no file {path}')
    if len({name for name, _ in builds}) != len(builds):
        parser.error('two builds have the same name')
    output = args.output.resolve()
    output.mkdir(parents=True)
    sys.path.insert(0, str(args.ares / 'harnesses/adapters'))
    import northstar_harness as harness
    views = json.loads(args.poses.read_text()) if args.poses else spawn_views(builds[0][1])
    (output / 'poses.json').write_text(json.dumps(views))

    read = [compare_bsp.read(path) for _, path in builds]
    lines = []
    for (name, _), data in zip(builds[1:], read[1:]):
        found = compare_bsp.compare({**read[0], 'level': args.map}, {**data, 'level': args.map})['not_alike']
        lines += [f'{builds[0][0]} and {name}: {line}' for line in found] or [f'{builds[0][0]} and {name}: alike']
    (output / 'alike.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines), flush=True)

    loose = retail_files(args.tf2vpk, args.game, args.map)
    record = {'map': args.map, 'views': views, 'builds': []}
    for index, (name, bsp) in enumerate(builds):
        level = level_name(args.map, index)
        mod, digest = write_mod(output / f'mod-{name}', bsp, args.map, level, loose)
        entry = {'name': name, 'bsp': str(bsp), 'level': level, 'bsp_sha256': digest}
        record['builds'].append(entry)
        print(f'capturing {name} as {level}', flush=True)
        try:
            capture(harness, args.game, mod, level, views, output / name)
            cells, entry['again'] = compare_images.compare_again(*(compare_images.pictures([output / name / f]) for f in ('first', 'second')))
            compare_images.sheet(cells, output / f'again-{name}.png')
        except Exception as error:  # keep the report of the others
            entry['error'] = str(error)
        shutil.rmtree(mod.parent)
        (output / 'report.json').write_text(json.dumps(record, indent=2) + '\n')
    failed = [e for e in record['builds'] if 'error' in e]
    for entry in failed:
        print(f'{entry["name"]}: {entry["error"]}', file=sys.stderr)
    if not failed:
        cells, record['pictures'] = compare_images.compare_rows([(n, compare_images.pictures([output / n / 'first'])) for n, _ in builds])
        compare_images.sheet(cells, output / 'sheet.png')
        (output / 'report.json').write_text(json.dumps(record, indent=2) + '\n')
        for item in record['pictures']:
            print(f'{item["row"]} {Path(item["path"]).stem}: brightness {item["brightness"]}'
                  + (f', ratio {item["ratio"]}, likeness {item["likeness"]}' if 'ratio' in item else ''), *item['warnings'])
        print(f'sheet: {output / "sheet.png"}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
