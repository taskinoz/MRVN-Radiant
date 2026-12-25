#!/usr/bin/env python3
"""Check that a Titanfall 2 map mod works from its zip alone.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

Unpacks the zip into a new folder, records every asset the map needs and does not
have as a failure (tf2_dependencies.py), then starts Northstar in a new profile that
holds only Northstar's own mods and this one, and loads the map, another map, and the
map again (--repeat N goes back and forth N times and records the game's memory after
each load). OUTPUT/cold_load.json names the zip by its sha256, so the result belongs
to that file and no other.

Needs the ARES harness (harnesses/adapters/northstar_harness.py) and a signed-in EA app.

  python tools/respawn/tf2_cold_load.py MOD.zip mp_name --rsx rsx_nogui.exe \\
      --tf2vpk tf2vpk.exe --checks checks.json --output NEW_FOLDER

checks.json is the harness's: views, traces, spawn_probe, expect and so on.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
import zipfile

import tf2_dependencies

PROFILE = 'R2MrvnColdLoad'
ARES = Path(__file__).resolve().parents[3] / 'ARES/harnesses/adapters'


def unpack(archive, folder):
    """Unpack a mod zip (plain or Thunderstore layout). Returns its mod folders."""
    with zipfile.ZipFile(archive) as stream:
        for name in stream.namelist():
            if name.startswith(('/', '\\')) or ':' in name or '..' in Path(name.replace('\\', '/')).parts:
                raise ValueError(f'{archive.name}: unsafe path {name!r}')
        stream.extractall(folder)
    mods = sorted(path.parent for path in Path(folder).rglob('mod.json'))
    if not mods:
        raise ValueError(f'{archive.name} holds no mod.json')
    return mods


def map_mod(mods, map_name):
    found = [mod for mod in mods if (mod / 'mod/maps' / f'{map_name}.bsp').is_file()]
    if len(found) != 1:
        raise ValueError(f'{len(found)} mods in the zip hold mod/maps/{map_name}.bsp, expected one')
    return found[0]


def difference(first, second):
    """Mean absolute difference of two captures, 0 to 1."""
    from PIL import Image, ImageChops, ImageStat
    with Image.open(first) as a, Image.open(second) as b:
        a, b = a.convert('RGB'), b.convert('RGB')
        if a.size != b.size:
            return 1.0
        return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3 / 255


def dependency_checks(report):
    """One failed check per missing asset, or one passed check."""
    failed = [{'name': f'{item["kind"]} {item["name"]}, needed by {item["needed_by"]}', 'passed': False,
               **({'hint': item['hint']} if item.get('hint') else {})} for item in report['missing']]
    return failed or [{'name': 'every asset is shipped or loaded from the game', 'passed': True}]


def finish(result):
    result['passed'] = bool(result['checks']) and not result['errors'] and all(c['passed'] for c in result['checks'])
    return result


def memory_mb(session):
    """Private memory of the game in MB, or None without psutil."""
    try:
        import psutil
        return round(psutil.Process(session.process.pid).memory_info().private / 2 ** 20)
    except Exception:  # only a measurement: it must not fail the run
        return None


def play(harness, args, mods, checks, result):
    """Load the map cold, then another map and the map again, `repeat` times, in one launch of a new profile."""
    profile = args.game / PROFILE
    if profile.exists():
        raise FileExistsError(f'{profile} exists; a clean load needs a new profile, so remove it first')
    session = harness.Session(args.game, args.output, profile=PROFILE, mods=mods, map_name=args.map, hostport=args.hostport)
    plan = [('cold', args.map, checks)]
    for i in range(args.repeat):
        number = str(i + 1) if i else ''
        plan += [('other' + number, args.other, {'settle': 10}), ('again' + number, args.map, checks)]
    try:
        with session:
            for label, name, wanted in plan:
                session.output = args.output / label
                session.output.mkdir()
                run = {'map': name, 'mode': args.mode, 'loaded': False, 'finished': False, 'events': [], 'checks': [],
                       'screenshots': [], 'errors': []}
                result['loads'][label] = run
                started = time.monotonic()
                try:
                    harness.run_checks(session, wanted, args.mode, run, args.timeout)
                finally:
                    run['seconds'] = round(time.monotonic() - started, 1)
                    run['memory_mb'] = memory_mb(session)
                    result['checks'].append({'name': f'{label}: {name} loaded', 'passed': run['loaded'] and run['finished']})
                    result['checks'] += [{**c, 'name': f'{label}: {c["name"]}'} for c in run['checks']]
                run['errors'] += harness.expectation_errors(run['events'], wanted.get('expect', {}))
                result['errors'] += [f'{label}: {e}' for e in run['errors']]
            session.output = args.output
            errors = session.script_errors()
        result['checks'].append({'name': 'no script errors', 'passed': not errors})
        result['errors'] += errors
    finally:
        session.output = args.output
        session.close()
        result['checks'].append({'name': 'no crash dumps', 'passed': not session.crash_dumps})
        if (profile / harness.PROFILE_MARKER).is_file():
            shutil.rmtree(profile)
    for label in (label for label in result['loads'] if label.startswith('again')):
        for name in result['loads']['cold']['screenshots']:
            value = difference(args.output / 'cold' / name, args.output / label / name)
            result['checks'].append({'name': f'{label}: {name} looks the same after another map',
                                     'passed': value <= args.tolerance, 'difference': round(value, 4)})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('zip', type=Path)
    parser.add_argument('map')
    parser.add_argument('--game', type=Path, default=Path('C:/Games/Titanfall2'), help='Titanfall 2 folder')
    parser.add_argument('--rsx', type=Path, required=True, help='rsx_nogui.exe (r-ex/rsx 2.4.0 or later)')
    parser.add_argument('--tf2vpk', type=Path, help='tf2vpk.exe, to read models that are only in a VPK')
    parser.add_argument('--ares', type=Path, default=ARES, help='folder with northstar_harness.py')
    parser.add_argument('--checks', type=Path, help='harness checks.json for both loads of the map')
    parser.add_argument('--other', default='mp_coliseum', help='map loaded in between')
    parser.add_argument('--repeat', type=int, default=1, help='times to load the other map and this map again (default 1)')
    parser.add_argument('--mode', default='tdm')
    parser.add_argument('--timeout', type=int, default=300, help='seconds for one map load')
    parser.add_argument('--hostport', type=int, default=37041)
    parser.add_argument('--tolerance', type=float, default=0.05, help='largest mean difference of a view between the two loads')
    parser.add_argument('--load-anyway', action='store_true', help='start the game even when assets are missing')
    parser.add_argument('--output', type=Path, required=True, help='new folder for the evidence')
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error('--repeat must be at least 1')
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    result = {'zip': args.zip.name, 'sha256': hashlib.sha256(args.zip.read_bytes()).hexdigest(), 'map': args.map,
              'mode': args.mode, 'ingame_tested': False, 'checks': [], 'errors': [], 'loads': {}}
    try:
        mods = unpack(args.zip, args.output / 'unpacked')
        report = tf2_dependencies.check_with_game(map_mod(mods, args.map), args.map, args.rsx, args.game, args.tf2vpk)
        result['dependencies'] = report
        result['checks'] += dependency_checks(report)
        if not report['missing'] or args.load_anyway:
            sys.path.insert(0, str(args.ares.resolve()))
            import northstar_harness as harness
            checks = harness.validate_checks(harness.read_json(args.checks) if args.checks else {})
            play(harness, args, mods, checks, result)
            result['ingame_tested'] = True
    except Exception as error:  # every failure ends up in cold_load.json
        result['errors'].append(f'{type(error).__name__}: {error}')
    finish(result)
    (args.output / 'cold_load.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    for check in result['checks']:
        extra = f' ({check["hint"]})' if check.get('hint') else f' ({check["difference"]})' if 'difference' in check else ''
        print(('ok    ' if check['passed'] else 'FAILED ') + check['name'] + extra)
    for error in result['errors']:
        print('ERROR ' + error)
    print(f'{args.map}: ' + ('passed' if result['passed'] else 'failed') + ('' if result['ingame_tested'] else ', not run in game'))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
