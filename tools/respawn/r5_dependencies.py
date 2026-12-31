#!/usr/bin/env python3
"""Check that everything an R5Reloaded (Apex Season 3) level draws can be loaded.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

  r5_dependencies.py LEVEL --rsx rsx_nogui.exe --tf2vpk tf2vpk [--game DIR] [--strict]
  r5_dependencies.py LEVEL --rsx rsx_nogui.exe --bsp maps/LEVEL.bsp [--strict]

LEVEL's settings (platform/scripts/levels/settings/LEVEL.kv) must be installed; with
--bsp the compiled map does not have to be. Checked:

  BSP        -> materials its meshes draw, static props, entity models
  custom pak -> every asset it refers to (model -> material -> texture, shader set)
  custom pak -> pak version 8 and the asset versions Season 3 has
  custom pak -> GUIDs that another loaded pak has too

A custom pak is an uncompressed one, as RePak writes them; the game's own are
compressed. R5Reloaded's own uncompressed paks (common_sdk, common_flowstate_small,
flowstate_all_loot) only give warnings.

The drawing rules hold for every drawn material (954) and static prop model (3,148) of
three retail Season 3 maps: a world material is material/NAME_wldc.rpak, and a static
prop is its own path. Retail paks are listed with RSX. Nothing is copied from the game.
--strict exits with 1 when anything is missing or has the wrong version.
"""
import argparse
from collections import Counter
import json
import mmap
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

from build_flowstate_map import string_to_guid
from tf2_dependencies import ENTITY, KEY, list_pak, newest_pak

# Loaded for every level. "effects" is too, but RSX 2.4.0 cannot list it.
BASE_PAKS = ('startup', 'common_early', 'ui', 'common', 'common_mp', 'common_sdk')
UNLISTED = 'effects'
COMMUNITY = ('common_sdk', 'common_flowstate_small', 'flowstate_all_loot')
PAK_VERSION = 8
# (version, header size) of the asset types that the paks R5Reloaded ships have.
ASSET_VERSIONS = {'txtr': (8, 56), 'matl': (15, 256), 'mdl_': (10, 120), 'aseq': (7, 48),
                  'arig': (4, 40), 'dtbl': (1, 40), 'shds': (11, 64), 'uimg': (10, 64)}
WORLD = '_wldc'
OTHER_TYPES = ('_wldu', '_rgdc', '_rgdp', '_rgdu', '_sknc', '_sknp', '_sknu')
EDITOR_MODELS = ('mdl/dev/editor_',)  # helper entities' models; retail levels name them and no pak has them
LUMPS = (0x00, 0x02, 0x0F, 0x23, 0x50, 0x52)  # entities, TEXTURE_DATA, names, game lump, meshes, material sorts


class CustomPak:
    """Assets of an uncompressed RPak and what they refer to."""

    def __init__(self, name, version, assets=()):
        self.name, self.version, self.assets = name, version, dict(assets)

    @classmethod
    def open(cls, path):
        """None for a compressed pak, which this cannot read."""
        path = Path(path)
        size = path.stat().st_size
        with path.open('rb') as stream:
            head = stream.read(128)
            if len(head) < 88 or head[:4] != b'RPak':
                raise ValueError(f'{path.name} is not an RPak')
            version = struct.unpack_from('<H', head, 4)[0]
            if version != PAK_VERSION:
                return cls(path.stem, version)
            if len(head) < 128:
                raise ValueError(f'{path.name}: truncated header')
            if struct.unpack_from('<Q', head, 48)[0] != size:
                return None
            starpaks, optional, slabs, pages, patches = struct.unpack_from('<5H', head, 72)
            pointers, assets, uses, dependents = struct.unpack_from('<4I', head, 84)
            if patches:
                raise ValueError(f'{path.name}: an uncompressed patch pak is not supported')
            with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
                at = 128 + starpaks + optional + slabs * 16
                table = data[at:at + pages * 12]
                at += pages * 12 + pointers * 8
                rows = data[at:at + assets * 80]
                at += assets * 80
                used = data[at:at + uses * 8]
                at += uses * 8 + dependents * 4
                if at > size:
                    raise ValueError(f'{path.name}: the tables run past the end of the file')
                spans = []
                for _, _, length in struct.iter_unpack('<3I', table):
                    spans.append((at, length))
                    at += length
                if at != size:
                    raise ValueError(f'{path.name}: the pages do not end at the end of the file')
                references = []
                for page, offset in struct.iter_unpack('<2I', used):
                    if page >= pages or offset + 8 > spans[page][1]:
                        raise ValueError(f'{path.name}: a reference lies outside its page')
                    references.append(struct.unpack_from('<Q', data, spans[page][0] + offset)[0])
        found = {}
        for at in range(0, len(rows), 80):
            first, _, count, header, asset_version = struct.unpack_from('<5I', rows, at + 56)
            found[struct.unpack_from('<Q', rows, at)[0]] = dict(
                kind=rows[at + 76:at + 80].decode('latin-1').rstrip('\0'), version=asset_version, size=header,
                uses=[g for g in references[first:first + count] if g])
        return cls(path.stem, version, found)


def lump(bsp, index):
    """A lump of a v47 BSP, from its .bsp_lump file when the map is stored split."""
    outside = bsp.with_name(f'{bsp.name}.{index:04x}.bsp_lump')
    if outside.is_file():
        return outside.read_bytes()
    with bsp.open('rb') as stream:
        header = stream.read(16 + 128 * 16)
        if len(header) < 16 + 128 * 16 or header[:4] != b'rBSP' or struct.unpack_from('<H', header, 4)[0] != 47:
            raise ValueError(f'{bsp.name} is not an Apex Season 3 BSP (rBSP 47)')
        offset, length = struct.unpack_from('<2I', header, 16 + index * 16)
        stream.seek(offset)
        data = stream.read(length)
        if len(data) != length:
            raise ValueError(f'{bsp.name}: lump {index:#x} is cut off')
        return data


def text(raw):
    return raw.split(b'\0', 1)[0].decode('latin-1').replace('\\', '/').lower()


def drawn_materials(bsp):
    return mesh_materials(*(lump(bsp, i) for i in (0x50, 0x52, 0x02, 0x0F)))


def mesh_materials(meshes, sorts, textures, names):
    """Materials that a mesh uses. The name lump also holds nodraw surfaces, which need no material."""
    found = set()
    for sort in {struct.unpack_from('<H', meshes, at + 22)[0] for at in range(0, len(meshes), 28)}:
        texture = struct.unpack_from('<H', sorts, sort * 12)[0]
        start = struct.unpack_from('<I', textures, texture * 16)[0]
        found.add(text(names[start:names.index(0, start)]))
    return sorted(found)


def prop_models(bsp):
    data = lump(bsp, 0x23)
    if len(data) < 24:
        return []
    end = 24 + struct.unpack_from('<I', data, 20)[0] * 128
    if end > len(data):
        raise ValueError(f'{bsp.name}: static prop names run past the game lump')
    return sorted({text(data[at:at + 128]) for at in range(24, end, 128)})


def entity_models(bsp):
    found = set()
    for blob in [lump(bsp, 0)] + [p.read_bytes() for p in sorted(bsp.parent.glob(f'{bsp.stem}_*.ent'))]:
        for block in ENTITY.findall(blob):
            model = text({k.lower(): v for k, v in KEY.findall(block)}.get(b'model', b''))
            if model.endswith('.rmdl') and not model.startswith(EDITOR_MODELS):
                found.add(model)
    return sorted(found)


def level_paks(settings):
    """Paks of the PakList in a level's settings file."""
    match = re.search(r'"PakList"\s*\{([^}]*)\}', settings)
    return [name.lower() for name, on in re.findall(r'"([^"]+)"\s+"([^"]*)"', match[1]) if on != '0'] if match else []


def check(level, bsp, stems, custom, retail):
    """STEMS: every loaded pak. CUSTOM: {stem: CustomPak}. RETAIL: {stem: GUIDs, or None if unknown}."""
    missing, wrong, warnings, counts, having = [], [], [], {}, {}
    for stem in stems:
        guids = custom[stem].assets if stem in custom else retail.get(stem)
        if guids is None:
            warnings.append(f'{stem}.rpak could not be listed: an asset reported missing may be in it')
        for guid in guids or ():
            having.setdefault(guid, []).append(stem)

    def need(kind, name, guid, by, hint=''):
        source = having[guid][0] if guid in having else 'missing'
        counts.setdefault(kind, Counter())[source] += 1
        if guid not in having:
            missing.append(dict(kind=kind, name=name, needed_by=by, hint=hint))

    for name in drawn_materials(bsp):
        other = [t for t in OTHER_TYPES if string_to_guid(f'material/{name}{t}.rpak') in having]
        need('world material', name, string_to_guid(f'material/{name}{WORLD}.rpak'), 'the world',
             f'loaded only as {", ".join(other)}; the world needs {WORLD}' if other else '')
    for name in prop_models(bsp):
        need('static prop', name, string_to_guid(name), 'the world')
    for name in entity_models(bsp):
        need('entity model', name, string_to_guid(name), 'an entity')

    for stem in (s for s in stems if s in custom):
        pak, ours = custom[stem], stem not in COMMUNITY
        if pak.version != PAK_VERSION:
            wrong.append(f'{stem}.rpak is RPak version {pak.version}; Season 3 loads version {PAK_VERSION}')
        lost = 0
        for guid, asset in pak.assets.items():
            label = f'{asset["kind"]} {guid:#018x} in {stem}.rpak'
            expected = ASSET_VERSIONS.get(asset['kind'])
            if expected is None:
                warnings.append(f'{label}: no known Season 3 version of this type to compare with')
            elif expected != (asset['version'], asset['size']):
                wrong.append(f'{label} has version {asset["version"]} and a {asset["size"]} byte header; '
                             f'Season 3 has {expected[0]} and {expected[1]}')
            for use in dict.fromkeys(asset['uses']):
                if ours:
                    need(f'reference of a {asset["kind"]}', f'{use:#018x}', use, label)
                else:
                    lost += use not in having
        if lost:
            warnings.append(f'{stem}.rpak: {lost} references are in no listed pak')
        if ours:
            for other, total in Counter(s for g in pak.assets for s in having[g] if s != stem).items():
                example = next(g for g in pak.assets if other in having[g])
                warnings.append(f'{stem}.rpak and {other}.rpak share {total} GUID(s), such as {example:#018x}: '
                                'only one of the two assets is used')
    return dict(level=level, paks=list(stems), custom=[s for s in stems if s in custom and s not in COMMUNITY],
                counts={k: dict(v) for k, v in counts.items()}, missing=missing, wrong=wrong, warnings=warnings)


def extract_level(level, directory, tf2vpk, folder):
    """The level's BSP, taken out of its installed VPK together with what this tool reads."""
    if tf2vpk is None:
        raise ValueError('pass --bsp, or --tf2vpk to read the installed map')
    if not directory.is_file():
        raise ValueError(f'{directory} does not exist')
    tool = str(Path(tf2vpk).resolve())
    listing = subprocess.run([tool, 'list', str(directory)], capture_output=True, text=True, check=True).stdout.splitlines()
    parts = '|'.join(f'{i:04x}' for i in LUMPS)
    wanted = re.compile(rf'maps/{re.escape(level)}(\.bsp(\.({parts})\.bsp_lump)?|_\w+\.ent)')
    for name in map(str.strip, listing):
        if wanted.fullmatch(name):
            data = subprocess.run([tool, 'get', str(directory), name], capture_output=True, check=True).stdout
            (folder / name.rsplit('/', 1)[-1]).write_bytes(data)
    bsp = folder / f'{level}.bsp'
    if not bsp.is_file():
        raise ValueError(f'{directory.name} has no maps/{level}.bsp')
    return bsp


def check_with_game(level, game, rsx, bsp=None, tf2vpk=None, listings=None, package=None):
    """check() against an installed R5Reloaded. LISTINGS keeps RSX's lists between calls."""
    game, listings = Path(game), {} if listings is None else listings
    folder = game / 'paks/Win64'
    settings = (package or game) / f'platform/scripts/levels/settings/{level}.kv'
    if not settings.is_file():
        raise ValueError(f'{settings} does not exist: install the level first (stage_r5_map.py --install)')
    wanted = dict.fromkeys((*BASE_PAKS, *level_paks(settings.read_text(encoding='utf-8-sig')), level))
    paths = {stem: newest_pak(folder, stem) for stem in wanted}
    if package:
        for stem in paths:
            staged = package / f'paks/Win64/{stem}.rpak'
            if staged.is_file() or stem == level:
                paths[stem] = staged if staged.is_file() else None
    custom, retail = {}, {}
    for stem, path in paths.items():
        if path is None:
            continue
        pak = CustomPak.open(path)
        if pak is not None:
            custom[stem] = pak
            continue
        if path not in listings:
            try:
                listings[path] = list_pak(rsx, path)
            except (ValueError, subprocess.TimeoutExpired):
                listings[path] = None
        retail[stem] = listings[path]
    stems = [s for s, path in paths.items() if path is not None]
    with tempfile.TemporaryDirectory() as temporary:
        if bsp is None:
            bsp = extract_level(level, game / f'vpk/englishclient_{level}.bsp.pak000_dir.vpk', tf2vpk, Path(temporary))
        report = check(level, Path(bsp), stems, custom, retail)
    report['wrong'] += [f'{s}.rpak is loaded with the level but not installed'
                        for s, path in paths.items() if path is None and s != level]  # a level needs no pak of its own
    if report['missing']:
        report['warnings'].append(f'{UNLISTED}.rpak is loaded too but was not looked in')
    return report


def summary(report):
    lines = [f'{report["level"]}: paks {", ".join(report["paks"])}; custom: {", ".join(report["custom"]) or "none"}']
    for kind, sources in report['counts'].items():
        lines.append(f'  {kind}: ' + ', '.join(f'{n} {source}' for source, n in sources.items()))
    for item in report['missing']:
        hint = f' ({item["hint"]})' if item['hint'] else ''
        lines.append(f'MISSING {item["kind"]} {item["name"]}, needed by {item["needed_by"]}{hint}')
    return '\n'.join(lines + [f'WRONG {w}' for w in report['wrong']] + [f'WARNING: {w}' for w in report['warnings']])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('level', help='level name, such as mp_mrvn_coliseum')
    parser.add_argument('--game', type=Path, default=Path('F:/Games/Apex Detours/R5Reloaded'), help='R5Reloaded folder')
    parser.add_argument('--rsx', type=Path, required=True, help='rsx_nogui.exe (r-ex/rsx 2.4.0 or later), to list the retail RPaks')
    parser.add_argument('--bsp', type=Path, help='compiled map, instead of the one in the installed VPK')
    parser.add_argument('--tf2vpk', type=Path, help='tf2vpk, to read the installed VPK')
    parser.add_argument('--output', type=Path, help='write the full report as JSON')
    parser.add_argument('--strict', action='store_true', help='fail when anything is missing or has the wrong version')
    args = parser.parse_args()
    report = check_with_game(args.level, args.game, args.rsx, args.bsp, args.tf2vpk)
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(summary(report))
    return 1 if args.strict and (report['missing'] or report['wrong']) else 0


if __name__ == '__main__':
    sys.exit(main())
