#!/usr/bin/env python3
"""Check that everything a Titanfall 2 (Northstar) map mod draws can be loaded.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

  tf2_dependencies.py MOD_FOLDER MAP --rsx rsx_nogui.exe [--game DIR] [--strict]

Follows every reference from the compiled map:

  BSP      -> materials its meshes draw, static props, entity models, STBSP
  model    -> its materials ($cdmaterials search order)
  material -> textures, shader set, depth and colour-pass materials (shipped paks)
  RPak     -> starpaks

and looks each one up in what is loaded together with the map: the game's common
and common_mp paks, the level pak (or the retail pak paks/rpak.json aliases it to),
the mod's own <map>_patch, Preload, Postload and regex paks, the mod's files and
VPKs, and the game's mp_common VPK. A retail model in another map's VPK counts as
missing (that VPK is not mounted) and the report names the VPK to copy it from.

Retail paks are listed with RSX (--list), which applies the game's patch paks.
Nothing is copied from the game. --strict exits with 1 when anything is missing.
"""
import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

from build_flowstate_map import string_to_guid
from inspect_bsp import inspect
from rpak import MATERIAL_V12_SIZE, RPak
import stbsp
from build_tf1_package import payload, prop_models
from tf1_assets import mdl_materials, vpk_names

BASE_PAKS = ('common', 'common_mp')
COMMON_VPK = 'englishclient_mp_common.bsp.pak000_dir.vpk'
# Material types a surface can use, by what draws it. Retail has a static prop's
# materials as _fix. All 77 materials of the entity models on seven retail maps have a
# _skn too, but a rigid model with only _fix also draws as a prop_dynamic (Northstar,
# 26 December 2026), so either counts; a skinned model that lacks _skn is not reported.
# Other materials are Source VMTs in a VPK.
WORLD, STATIC, DYNAMIC = ('_wld', '_gen'), ('_fix', '_gen'), ('_skn', '_fix', '_gen')
# Models of the editor's helper entities (spawn points, effect nodes); no VPK has them.
EDITOR_MODELS = ('models/dev/', 'models/editor/')
TRIGGER_MESH = 0x40000  # mesh flag of tool triggers, which are never drawn
ENTITY = re.compile(rb'\{[^{}]*\}')
KEY = re.compile(rb'"([^"\n]+)"\s+"([^"\n]*)"')
PATCH = re.compile(r'\((\d\d)\)$')


def material_guid(name, kind):
    return string_to_guid(f'material/{name}{kind}.rpak')


def parse_listing(text):
    """GUIDs in an `RSX --list` file: an asset path per line, or 0x<GUID> where RSX has no name."""
    found = set()
    for line in text.splitlines():
        line = line.strip()
        if match := re.search(r'0x([0-9A-Fa-f]{1,16})$', line):
            found.add(int(match[1], 16))
        elif line and line != 'type,guid,file_name,asset_name':
            found.add(string_to_guid(line))
    return found


def newest_pak(folder, stem):
    """The pak to open for STEM: its highest patch, which refers to the older files."""
    best = None
    for path in Path(folder).glob(f'{stem}*.rpak'):
        rest = path.stem[len(stem):]
        number = 0 if not rest else int(m[1]) if (m := PATCH.fullmatch(rest)) else None
        if number is not None and (best is None or number > best[0]):
            best = number, path
    return best[1] if best else None


def list_pak(rsx, pak):
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / 'assets.csv'
        subprocess.run([str(Path(rsx).resolve()), '-nogui', '--list', str(out), str(Path(pak).resolve())], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600, check=False, cwd=folder)  # RSX writes its cache into the working directory
        if not out.is_file():
            raise ValueError(f'RSX did not list {pak}')
        return parse_listing(out.read_text(encoding='latin-1'))


def pak_config(mod):
    path = mod / 'paks/rpak.json'
    if not path.is_file():
        return {}
    text = path.read_text(encoding='utf-8-sig')
    return json.loads(re.sub(r',(\s*[}\]])', r'\1', text))


def loaded_paks(mod, map_name):
    """(retail level pak stem, [the mod's paks loaded with the map], [those never loaded])."""
    config = pak_config(mod)
    level = f'{map_name}.rpak'
    retail = config.get('Aliases', {}).get(level, level)
    loaded, idle = [], []
    for path in sorted((mod / 'paks').glob('*.rpak')):
        name = path.name
        if name.endswith('_loadscreen.rpak'):
            continue
        after = config.get('Postload', {}).get(name)
        expression = config.get(name)
        if (name in (level, f'{map_name}_patch.rpak') or config.get('Preload', {}).get(name) is True
                or after in (retail, *(base + '.rpak' for base in BASE_PAKS))
                or isinstance(expression, str) and re.fullmatch(expression, map_name)):
            loaded.append(path)
        else:
            idle.append(path)
    return Path(retail).stem, loaded, idle


def shipped_files(mod):
    """{lower-case game path: file, or None for a member of the mod's own VPKs}."""
    found = {}
    for path in sorted((mod / 'vpk').glob('*_dir.vpk')):
        found.update(dict.fromkeys(vpk_names(path)))
    for path in sorted((mod / 'mod').rglob('*')):
        if path.is_file():
            found[path.relative_to(mod / 'mod').as_posix().lower()] = path
    return found


def drawn_materials(bsp, inventory):
    """Materials of the meshes the game draws. TEXTURE_DATA also names tool textures, which no pak has."""
    meshes, sorts, textures, strings, table = (payload(bsp, inventory, i)[0] for i in (0x50, 0x52, 0x02, 0x2B, 0x2C))
    records = [struct.unpack_from('<HI', meshes, at + 22) for at in range(0, len(meshes), 28)]
    used = {sort for sort, flags in records if not flags & TRIGGER_MESH}
    names = set()
    for texture in {struct.unpack_from('<H', sorts, sort * 12)[0] for sort in used}:
        name = struct.unpack_from('<i', textures, texture * 36 + 12)[0]
        start = struct.unpack_from('<I', table, name * 4)[0]
        names.add(strings[start:strings.index(0, start)].decode('latin-1').replace('\\', '/').lower())
    return sorted(names)


def entity_models(blobs):
    found = set()
    for blob in blobs:
        for block in ENTITY.findall(blob):
            keys = {k.lower(): v for k, v in KEY.findall(block)}
            model = keys.get(b'model', b'').decode('latin-1').replace('\\', '/').lower()
            if model.endswith('.mdl') and not model.startswith(EDITOR_MODELS):
                found.add(model)
    return sorted(found)


def material_references(pak, asset):
    """(name, {role: guid}) of a v12 material: textures by slot, shader set, pass materials."""
    at = pak.address(asset['header'])
    header = pak.data[at:at + MATERIAL_V12_SIZE]
    if len(header) != MATERIAL_V12_SIZE:
        raise ValueError('truncated material header')
    name = pak.string(struct.unpack_from('<2I', header, 24)).replace('\\', '/')
    first, last = (pak.address(struct.unpack_from('<2I', header, offset)) for offset in (152, 160))
    if first is None or last is None or not 0 <= last - first <= 1024:
        raise ValueError(f'{name}: invalid texture table')
    roles = {f'texture {i}': guid for i, (guid,) in enumerate(struct.iter_unpack('<Q', pak.data[first:first + (last - first) // 8 * 8]))}
    for role, offset in (('depth shadow material', 48), ('depth prepass material', 56), ('depth VSM material', 64),
                         ('colour pass material', 72), ('shader set', 144)):
        roles[role] = struct.unpack_from('<Q', header, offset)[0]
    return name, {role: guid for role, guid in roles.items() if guid}


def starpaks(path):
    """File names of the starpaks an RPak streams from."""
    with open(path, 'rb') as stream:
        header = stream.read(88)
        size = struct.unpack_from('<H', header, 56)[0]
        return [n.decode('latin-1').replace('\\', '/').rsplit('/', 1)[-1] for n in stream.read(size).split(b'\0') if n]


def read_model(shipped, name, get):
    path = shipped.get(name)
    return path.read_bytes() if path else get(name) if get else None


def check(mod, map_name, retail, common=frozenset(), elsewhere=None, game_starpaks=(), get=None):
    """Report of everything the map needs.

    retail(stem) -> GUIDs of a retail pak; common: names in the game's mp_common VPK;
    elsewhere: {name: map VPK} for hints; get(name) -> bytes of a model in a VPK."""
    mod, elsewhere = Path(mod), elsewhere or {}
    level_pak, paks, idle = loaded_paks(mod, map_name)
    shipped = shipped_files(mod)
    bsp = mod / 'mod/maps' / f'{map_name}.bsp'
    if not bsp.is_file():
        raise ValueError(f'missing compiled map: {bsp}')
    inventory = inspect(bsp)
    missing, warnings = [], [f'{p.name} is not loaded with this map (rpak.json)' for p in idle]

    own, references = set(), {}
    for path in paks:
        try:
            pak = RPak(path)
        except ValueError as error:
            raise ValueError(f'{path.name}: {error}') from error
        own |= {asset['guid'] for asset in pak.assets}
        for asset in pak.assets:
            if asset['type'] == 'matl' and asset['version'] == 12:
                name, roles = material_references(pak, asset)
                references[name] = roles
        present = {p.name.lower() for p in (mod / 'paks').glob('*.starpak')} | {s.lower() for s in game_starpaks}
        missing += [{'kind': 'starpak', 'name': s, 'needed_by': path.name} for s in starpaks(path)
                    if s.lower() not in present]
    base = set().union(*(retail(stem) for stem in BASE_PAKS))
    level = retail(level_pak)
    counts = {}

    def where(name, kinds):
        for kind in kinds:
            guid = material_guid(name, kind)
            for source, guids in (('mod pak', own), ('level pak', level), ('common pak', base)):
                if guid in guids:
                    return source
        file = f'materials/{name}.vmt'.lower()
        return 'mod files' if file in shipped else 'common VPK' if file in common else None

    def count(kind, source):
        counts.setdefault(kind, {}).setdefault(source or 'missing', 0)
        counts[kind][source or 'missing'] += 1

    def need(kind, name, source, by, hint=None):
        count(kind, source)
        if source is None:
            missing.append({'kind': kind, 'name': name, 'needed_by': by, **({'hint': hint} if hint else {})})

    drawn = drawn_materials(bsp, inventory)
    for name in drawn:
        need('world material', name, where(name, WORLD), map_name)
    props = prop_models(bsp, inventory)
    blobs = [payload(bsp, inventory, 0)[0]]
    blobs += [p.read_bytes() for p in sorted(bsp.parent.glob(f'{map_name}_*.ent'))]
    entities = [m for m in entity_models(blobs) if m not in props]
    for model in props + entities:
        source = 'mod files' if model in shipped else 'common VPK' if model in common else None
        vpk = elsewhere.get(model)
        need('model', model, source, map_name, f'copy it from {vpk}' if vpk else 'in no retail VPK')
        data = read_model(shipped, model, get) if source else None
        if source and data is None:
            count('model', 'materials not read')
            continue
        if data is None:
            continue
        try:
            textures = mdl_materials(data)
        except ValueError as error:
            missing.append({'kind': 'model', 'name': model, 'needed_by': map_name, 'hint': str(error)})
            continue
        for candidates in textures:
            kinds = STATIC if model in props else DYNAMIC
            found = next((s for s in (where(c, kinds) for c in candidates) if s), None)
            need('model material', candidates[0], found, model)
    everything = own | level | base
    for name, roles in sorted(references.items()):
        for role, guid in roles.items():
            source = 'loaded' if guid in everything else None
            need(role.split(' ')[0] if role.startswith('texture') else role, f'0x{guid:X}', source, f'{name} ({role})')

    catalogue = bsp.with_suffix('.stbsp')
    member = f'maps/{map_name}.stbsp'
    if catalogue.is_file():
        listed = {n.replace('\\', '/').lower() for n, _ in stbsp.read(catalogue)['materials']}
        absent = [n for n in drawn if n not in listed]
        if absent:
            warnings.append(f'{len(absent)} drawn materials are not in the STBSP, so their textures may stay at low mips: '
                            + ', '.join(absent[:5]))
    elif member not in shipped:
        warnings.append('no STBSP: streamed textures stay at low mips')
    return {'map': map_name, 'level_pak': level_pak, 'mod_paks': [p.name for p in paks],
            'counts': {k: dict(sorted(v.items())) for k, v in sorted(counts.items())},
            'missing': missing, 'warnings': warnings}


def check_with_game(mod, map_name, rsx, game, tf2vpk=None):
    """check() against an installed game. GAME: the Titanfall 2 folder."""
    game = Path(game)
    folder, vpks = game / 'r2/paks/Win64', game / 'vpk'
    if not (vpks / COMMON_VPK).is_file():
        raise ValueError(f'--game needs {COMMON_VPK} in its vpk folder')
    listings = {}

    def retail(stem):
        if stem not in listings:
            path = newest_pak(folder, stem)
            listings[stem] = list_pak(rsx, path) if path else set()
        return listings[stem]
    level = loaded_paks(Path(mod), map_name)[0]
    if newest_pak(folder, level) is None:
        raise ValueError(f'the game has no {level}.rpak: paks/rpak.json must alias {map_name}.rpak to a retail level pak')
    elsewhere = {}
    for path in sorted(vpks.glob('englishclient_*_dir.vpk')):
        for name in vpk_names(path):
            if name.endswith('.mdl'):
                elsewhere.setdefault(name, path.name)

    def get(name):
        for directory in [*sorted((Path(mod) / 'vpk').glob('*_dir.vpk')), vpks / COMMON_VPK] if tf2vpk else []:
            if name in vpk_names(directory):
                run = subprocess.run([str(Path(tf2vpk).resolve()), 'get', str(directory), name], capture_output=True)
                if run.returncode == 0 and run.stdout:
                    return run.stdout
        return None
    return check(mod, map_name, retail, vpk_names(vpks / COMMON_VPK), elsewhere,
                 [p.name for p in folder.glob('*.starpak')], get)


def summary(report):
    lines = [f'{report["map"]}: level pak {report["level_pak"]}, mod paks {", ".join(report["mod_paks"]) or "none"}']
    for kind, sources in report['counts'].items():
        lines.append(f'  {kind}: ' + ', '.join(f'{n} {source}' for source, n in sources.items()))
    for item in report['missing']:
        hint = f' ({item["hint"]})' if item.get('hint') else ''
        lines.append(f'MISSING {item["kind"]} {item["name"]}, needed by {item["needed_by"]}{hint}')
    return '\n'.join(lines + [f'WARNING: {w}' for w in report['warnings']])


def add_arguments(parser):
    parser.add_argument('--rsx', type=Path, help='rsx_nogui.exe (r-ex/rsx 2.4.0 or later), to list the retail RPaks')
    parser.add_argument('--game', type=Path, default=Path('C:/Games/Titanfall2'), help='Titanfall 2 folder')
    parser.add_argument('--strict', action='store_true', help='fail when anything the map needs is missing')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mod', type=Path, help='mod folder (the one with mod.json)')
    parser.add_argument('map', help='level name, such as mp_quake_e1m1')
    add_arguments(parser)
    parser.add_argument('--tf2vpk', type=Path, help='tf2vpk, to follow the materials of models that are in a VPK')
    parser.add_argument('--output', type=Path, help='write the full report as JSON')
    args = parser.parse_args()
    if args.rsx is None:
        parser.error('--rsx is required')
    report = check_with_game(args.mod, args.map, args.rsx, args.game, args.tf2vpk)
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(summary(report))
    return 1 if args.strict and report['missing'] else 0


if __name__ == '__main__':
    sys.exit(main())
