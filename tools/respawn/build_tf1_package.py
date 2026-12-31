#!/usr/bin/env python3
"""Package a compiled Titanfall 1 map as a Titanfall Online mod and an R1Delta addon.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later. Original code.

The layouts are the ones the native harnesses load:

  tfo/<Name>/mod.json, tfo/<Name>/mod/maps/<map>.bsp (+ .bsp_lump, .ent, graphs/<map>.ain)
  r1delta/<Name>/maps/<map>.bsp (+ the same files) and addoninfo.txt; list <Name> in
                                      r1/addonlist.txt. Without addoninfo.txt the game takes
                                      the addon off that list and does not find the map
  tfo-game/Data/platform/shaders/fxc/*.vcs   your own shaders for Titanfall Online
  vpk/client_<map>.bsp.pak000_*.vpk   optional shader-only map VPK (pack_tf1_shaders.py)
                                      the directory may be englishclient_<map>...

The compiled level must pass validate_records.py (records, entity partitions and
sidecars). Every material named by the BSP and every model (static props and
entity "model" keys) is listed in manifest.json as shipped, base game, base game
(map VPK) or missing. For each shipped MDL, dependencies.model_materials resolves
its textures through $cdmaterials in the engine's order and lists missing .vvd or
.dx11.vtx files; missing ones count as missing (--strict fails).
dependencies.material_shaders does the same for the $pixshader and $vertexshader
of each shipped VMT, and shipped .vcs files are checked (build_tf1_shader.py
makes them). R1Delta loads shaders from the addon; Titanfall Online opens them
under its PLATFORM path, which no mod folder is on, so they go to tfo-game/. With
--base-vpk (the game's vpk/ folder) "base game" means present in
englishclient_mp_common and "base game (map VPK)" means present in another
retail map VPK. Both TF1 runtimes load those for a custom map: R1Delta 5.0.10
indexes all 30 map VPKs at startup and Titanfall Online keeps all content in
its Data/*.pkg files (checked in game, 6 December 2026), so nothing from the
game needs to be shipped. --mp-common-only restores the older rule (only
mp_common is mounted, as in earlier R1Delta builds): map-VPK names then count
as missing. Without --base-vpk, unshipped names are "base game (unverified)".
--asset-source collects the VMTs and VTFs of materials that are neither shipped
nor available from the game VPKs from a loose tree (tf1_assets.py) and ships
them. --strict fails when anything is missing. A supplied graphs/<map>.ain must
carry the packaged BSP's entity CRC (--strict fails otherwise); without one, a
map with info_node entities gets a graph from build_tf1_ain.py
(--no-navigation-graph opts out); --flight-profile (tf1_flight_profile.py, from
your own install) adds the dropship flight bits, without it they stay empty;
--traverse-profile (tf1_traverse_profile.py) lets soldiers use `traverse` entities. No game files are bundled unless you supply
them; check you may redistribute what you put in --assets or --asset-source.

  python tools/respawn/build_tf1_package.py --maps BUILD/maps --map mp_name \
      --name Author.MapName --version 1.0.0 --output NEW_DIR [--assets DIR] [--shader-vpk DIR]
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import sys
import zipfile

from inspect_bsp import FormatError, inspect
from lighting import payload
from build_tf1_shader import shader_issues
from tf1_assets import material_files, material_shaders, mdl_materials, vpk_names
from tf1_level_script import level_scripts, map_entities

NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}')
MAP = re.compile(r'mp_[A-Za-z0-9_]{1,60}')
VERSION = re.compile(r'\d+\.\d+\.\d+')
ASSET_ROOTS = ('materials', 'models', 'sound', 'scripts', 'resource', 'particles', 'cfg', 'shaders')
GRAPH_LIMIT = 64 * 1024 * 1024


def linked(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def texture_names(bsp, inventory):
    """Material names from TEXTURE_DATA_STRING_DATA (lump 43)."""
    data, _ = payload(bsp, inventory, 43)
    return sorted({name.decode('latin1').replace('\\', '/').lower()
                   for name in data.split(b'\0') if name})


def prop_models(bsp, inventory):
    """Static-prop model paths from a v29 GAME_LUMP 'sprp' dictionary."""
    data, _ = payload(bsp, inventory, 35)
    if not data:
        return []
    entry = inventory['lumps'][35]
    if len(data) < 4:
        raise FormatError('truncated GAME_LUMP')
    count = struct.unpack_from('<I', data, 0)[0]
    if count > 64 or 4 + count * 16 > len(data):
        raise FormatError('invalid GAME_LUMP directory')
    models = []
    for i in range(count):
        ident, _, offset, length = struct.unpack_from('<4sIII', data, 4 + i * 16)
        if ident not in (b'prps', b'sprp'):
            continue
        # Offsets are absolute in the file; translate them into this payload.
        local = offset - entry['offset'] if entry['offset'] <= offset < entry['offset'] + len(data) else offset
        if local < 0 or local + 4 > len(data) or length > len(data):
            raise FormatError('sprp entry outside GAME_LUMP')
        paths = struct.unpack_from('<I', data, local)[0]
        if paths > 65536 or local + 4 + paths * 128 > len(data):
            raise FormatError('invalid sprp model dictionary')
        for p in range(paths):
            raw = data[local + 4 + p * 128:local + 4 + (p + 1) * 128].split(b'\0', 1)[0]
            if raw:
                models.append(raw.decode('latin1').replace('\\', '/').lower())
    return sorted(set(models))


ENTITY_MODEL = re.compile(rb'"model"\s+"([^"*][^"]*\.mdl)"', re.IGNORECASE)


def entity_models(bsp, inventory, files):
    """Model paths named by entities (prop_dynamic and the like) in the entity
    lump and the _*.ent sidecars; brush models ("*N") are skipped."""
    blobs = [payload(bsp, inventory, 0)[0]]
    blobs += [f.read_bytes() for f in files if f.suffix.lower() == '.ent']
    return sorted({m.decode('latin1').replace('\\', '/').lower() for blob in blobs
                   for m in ENTITY_MODEL.findall(blob or b'')})


# TF1 ships .dx11.vtx (283 in englishclient_mp_common), never Source's .dx90.vtx.
# Animation-only MDLs (no body parts) have neither file.
MODEL_PARTS = ('.vvd', '.dx11.vtx')


def model_closure(models, shipped, status):
    """For each shipped model: missing companion files and, per texture, the
    first $cdmaterials candidate and its status (the engine's search order)."""
    lower = {k.lower(): v for k, v in shipped.items()}
    result = {}
    for model in models:
        if model not in lower:
            continue
        base = model.removesuffix('.mdl')
        entry = {'missing_files': [], 'materials': {}}
        data = lower[model].read_bytes()
        try:
            textures = mdl_materials(data)
            if struct.unpack_from('<i', data, 232)[0] > 0:
                entry['missing_files'] = [base + part for part in MODEL_PARTS if base + part not in lower]
        except ValueError as error:
            entry['error'] = str(error)
            textures = []
        for candidates in textures:
            # The engine takes the first folder that has the material. Names
            # known to exist win over 'unverified' guesses (no --base-vpk).
            states = [(c, status(f'materials/{c}.vmt')) for c in candidates]
            found = next((cs for cs in states if cs[1] != 'missing' and not cs[1].endswith('(unverified)')),
                         next((cs for cs in states if cs[1] != 'missing'), None))
            entry['materials'][candidates[0]] = {'material': found[0] if found else None,
                                                 'status': found[1] if found else 'missing',
                                                 'candidates': candidates}
        result[model] = entry
    return result


def level_files(maps, map_name):
    bsp = maps / f'{map_name}.bsp'
    if not bsp.is_file() or linked(bsp):
        raise ValueError(f'missing compiled map: {bsp}')
    files = []
    for item in sorted(maps.iterdir()):
        if not item.is_file() or not item.name.lower().startswith(map_name.lower()):
            continue
        if linked(item):
            raise ValueError(f'linked map file: {item}')
        rest = item.name[len(map_name):]
        if rest == '.bsp' or rest.endswith('.bsp_lump') or (rest.startswith('_') and rest.endswith('.ent')):
            files.append(item)
    graph = maps / 'graphs' / f'{map_name}.ain'
    if graph.exists():
        if linked(graph) or not graph.is_file() or graph.stat().st_size > GRAPH_LIMIT:
            raise ValueError(f'unusable navigation graph: {graph}')
    else:
        graph = None
    return bsp, files, graph


def asset_files(assets):
    if assets is None:
        return {}
    if linked(assets) or not assets.is_dir():
        raise ValueError('--assets must be a real directory')
    found = {}
    for path in sorted(assets.rglob('*')):
        if linked(path):
            raise ValueError(f'linked asset: {path}')
        if path.is_dir():
            continue
        relative = path.relative_to(assets).as_posix()
        if relative.split('/', 1)[0].lower() not in ASSET_ROOTS:
            raise ValueError(f'asset outside {", ".join(ASSET_ROOTS)}: {relative}')
        found[relative] = path
    return found


def shader_vpks(folder, map_name):
    """Accept the VPK pair written by pack_tf1_shaders.py.

    pack_vpk.pack_files() writes englishclient_<map>.bsp.pak000_dir.vpk and
    client_<map>.bsp.pak000_000.vpk. Older fixtures renamed the directory to
    client_<map>...; both directory forms are valid. External blocks must keep
    the unprefixed client_<map>... name.
    """
    if folder is None:
        return []
    if linked(folder) or not folder.is_dir():
        raise ValueError('--shader-vpk must be a real directory')
    vpks = sorted(p for p in folder.iterdir() if p.suffix.lower() == '.vpk')
    prefix = f'client_{map_name}.bsp.pak000_'.lower()
    dir_prefix = 'english' + prefix
    directories = []
    for path in vpks:
        name = path.name.lower()
        if linked(path):
            raise ValueError(f'linked shader VPK: {path}')
        if name.endswith('_dir.vpk'):
            if not name.startswith((prefix, dir_prefix)):
                raise ValueError(f'expected only {prefix}*.vpk files in --shader-vpk')
            directories.append(path)
        elif not name.startswith(prefix):
            raise ValueError(f'expected only {prefix}*.vpk files in --shader-vpk')
    if not vpks:
        raise ValueError(f'expected only {prefix}*.vpk files in --shader-vpk')
    if len(directories) != 1:
        raise ValueError('shader VPK set needs exactly one _dir.vpk')
    return vpks


def dependencies(textures, models, shipped, base=None, retail=None):
    """'shipped', 'base game' (in mp_common), 'base game (map VPK)' (in another
    retail map VPK, when RETAIL lists them), 'missing', or without a base
    listing 'base game (unverified)', per material and model."""
    status = availability(shipped, base, retail)
    materials = {t: status(f'materials/{t}.vmt') for t in textures}
    props = {m: status(m) for m in models}
    return {'materials': materials, 'models': props}


def availability(shipped, base=None, retail=None):
    lower = {name.lower() for name in shipped}

    def status(path):
        if path in lower:
            return 'shipped'
        if base is None:
            return 'base game (unverified)'
        if path in base:
            return 'base game'
        return 'base game (map VPK)' if retail is not None and path in retail else 'missing'
    return status


def vtf_issues(data):
    """Header problems in a shipped VTF, as short strings (empty when fine).

    All 11,003 retail TF1 VTFs (Titanfall Online's assets) have a low-res image
    that is DXT1 (13) with a nonzero size or absent (-1, size 0), depth >= 1 from
    version 7.2, and a nonzero bumpmap scale. A low-res format of 0x0100000C
    with size 0, written by a writer that put the 7.2 depth at offset 60
    instead of 63, made R1Delta 5.0.10 exit with heap corruption (0xC0000374,
    no crash report) when the map loaded; TFO drew checkerboard instead."""
    if len(data) < 64 or data[:4] != b'VTF\0':
        return ['not a VTF']
    major, minor, header_size = struct.unpack_from('<3I', data, 4)
    if major != 7 or not 0 <= minor <= 5:
        return [f'unsupported VTF version {major}.{minor}']
    issues = []
    if header_size < 64 or header_size > len(data):
        issues.append(f'header size {header_size}')
    _, _, low_format, low_width, low_height = struct.unpack_from('<iBiBB', data, 52)
    if low_format == -1:
        if low_width or low_height:
            issues.append(f'no low-res image but low-res size {low_width}x{low_height}')
    elif low_format != 13 or not (low_width and low_height):
        issues.append(f'low-res image format {low_format} ({low_format & 0xffffffff:#x}) size {low_width}x{low_height}; '
                      'retail uses DXT1 (13) with a size, or -1')
    if minor >= 2 and len(data) >= 65 and struct.unpack_from('<H', data, 63)[0] < 1:
        issues.append('depth 0 (offset 63)')
    if struct.unpack_from('<f', data, 48)[0] == 0:
        issues.append('bumpmap scale 0')
    return issues


def texture_issues(shipped):
    """{relative path: issues} for every shipped .vtf with header problems."""
    found = {}
    for relative, path in sorted(shipped.items()):
        if relative.lower().endswith('.vtf'):
            with open(path, 'rb') as stream:
                issues = vtf_issues(stream.read(128))
            if issues:
                found[relative] = issues
    return found


def shader_closure(shipped, status):
    """{material: {shader file: status}} for every shipped VMT that names its shaders."""
    found = {}
    for relative, path in sorted(shipped.items()):
        if relative.lower().endswith('.vmt'):
            if names := material_shaders(path.read_text(encoding='latin-1')):
                found[relative] = {name: status(name) for name in names}
    return found


def shipped_shader_issues(shipped, provided):
    """{relative path: issues} for every shipped file under shaders/. PROVIDED: retail names."""
    found = {}
    for relative, path in sorted(shipped.items()):
        lower = relative.lower()
        if not lower.startswith('shaders/'):
            continue
        if not re.fullmatch(r'shaders/fxc/[^/]+[.]vcs', lower):
            found[relative] = ['only shaders/fxc/*.vcs is loaded']
            continue
        issues = shader_issues(path.stem, path.read_bytes())
        if lower in provided:
            issues.append('has the name of a base game shader')
        if issues:
            found[relative] = issues
    return found


def base_listing(folder, mp_common_only=False):
    """(names in mp_common, names in every retail directory VPK or None)."""
    if folder is None:
        return None, None
    directory = Path(folder) / 'englishclient_mp_common.bsp.pak000_dir.vpk'
    if linked(Path(folder)) or not directory.is_file():
        raise ValueError(f'--base-vpk needs {directory.name} in the game vpk folder')
    common = vpk_names(directory)
    if mp_common_only:
        return common, None
    retail = set(common)
    for other in sorted(Path(folder).glob('*_dir.vpk')):
        if other != directory and not linked(other):
            retail |= vpk_names(other)
    return common, retail


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def zip_tree(root, archive):
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as out:
        for path in sorted(root.rglob('*')):
            if path.is_file():
                out.write(path, path.relative_to(root.parent).as_posix())


def navigation_graph(level_root, map_name, supplied, generate, strict, model_roots=(), flight_profile=None, traverse_profile=None):
    """Return the graph to ship for the BSP as packaged in level_root.

    A supplied graph must carry the packaged BSP's entity CRC (a patched BSP
    changes it). Without one, a map with info_node entities gets a generated
    graph (build_tf1_ain.py), since TF1 AI needs it and the engine only builds
    one behind launch flags. Static props block links through their .phy, read
    from the BSP pakfile or MODEL_ROOTS (the shipped assets, the asset source).
    """
    from inspect_bsp import FormatError
    from tf1_navigation_crc import graph_copy
    bsp = level_root / f'{map_name}.bsp'
    if supplied is not None:
        try:
            report = graph_copy(bsp, supplied)['graph']
        except FormatError as exc:
            if strict:
                raise ValueError(f'--strict: cannot check {supplied.name} against this BSP: {exc}') from exc
            print(f'warning: cannot check {supplied.name} against this BSP: {exc}', file=sys.stderr)
            report = {'crc_matches': None}
        if report['crc_matches'] is False:
            message = (f'{supplied.name} does not match this BSP (entity CRC {report["file_crc"]}); '
                       'regenerate it with build_tf1_ain.py')
            if strict:
                raise ValueError('--strict: ' + message)
            print('warning: ' + message, file=sys.stderr)
        return {'data': supplied.read_bytes(), 'source': 'supplied',
                'report': {'crc_matches': report['crc_matches']}}
    if not generate:
        return {'data': None, 'source': None, 'report': None}
    from build_tf1_ain import build
    try:
        data, report = build(bsp, model_roots, flight_profile, traverse_profile=traverse_profile)
    except ValueError as exc:
        if 'no info_node' in str(exc):
            print('warning: navigation: the map has no info_node entities, so no AI graph: soldiers, spectres and Marvins cannot walk', file=sys.stderr)
            return {'data': None, 'source': None, 'report': None}
        raise
    for warning in report['warnings']:
        print('warning: navigation: ' + warning, file=sys.stderr)
    return {'data': data, 'source': 'generated', 'report': report}


def package(maps, map_name, name, version, output, description='', assets=None, shader_vpk=None,
            strict=False, validator=None, base_vpk=None, asset_source=None, add_physics_triangles=True,
            mp_common_only=False, generate_graph=True, flight_profile=None, write_level_script=True, draw_minimap=True,
            traverse_profile=None, includes=()):
    includes = [Path(item) for item in includes]
    for item in includes:
        if linked(item) or not item.is_file() or item.name.lower() in ('mod.json', 'manifest.json'):
            raise ValueError(f'--include must be a real file other than mod.json: {item}')
    if len({item.name.lower() for item in includes}) != len(includes):
        raise ValueError('--include file names must differ')
    if not MAP.fullmatch(map_name) or not NAME.fullmatch(name) or not VERSION.fullmatch(version):
        raise ValueError('expected an mp_ map name, a simple package name and an x.y.z version')
    if linked(maps) or not maps.is_dir():
        raise ValueError('--maps must be a real directory')
    bsp, files, graph = level_files(maps, map_name)
    inventory = inspect(bsp)
    if inventory['version_raw'] != 29:
        raise ValueError('TF1 packages need a v29 BSP')
    if validator is None:
        from validate_records import validate as validator
    issues = validator(bsp)['issues']
    if issues:
        raise ValueError(f'compiled map fails record validation: {issues[:5]}')
    shipped = asset_files(assets)
    vpks = shader_vpks(shader_vpk, map_name)
    base, retail = base_listing(base_vpk, mp_common_only)
    textures = texture_names(bsp, inventory)
    collected = []
    if asset_source is not None:
        lower = {name.lower() for name in shipped}
        available = (base or set()) | (retail or set())
        wanted = [t for t in textures if f'materials/{t}.vmt' not in lower and
                  f'materials/{t}.vmt' not in available]
        found = material_files(asset_source, wanted)
        for relative, path in found['files'].items():
            if relative.lower() not in lower:
                shipped[relative] = path
                collected.append(relative)
    models = sorted(set(prop_models(bsp, inventory)) | set(entity_models(bsp, inventory, files)))
    closure = model_closure(models, shipped, availability(shipped, base, retail))
    if asset_source is not None:
        lower = {name.lower() for name in shipped}
        for entry in closure.values():
            for info in entry['materials'].values():
                if info['status'] != 'missing' and not info['status'].endswith('(unverified)'):
                    continue
                for candidate in info['candidates']:
                    found = material_files(asset_source, [candidate])
                    if not found['missing']:
                        for relative, path in found['files'].items():
                            if relative.lower() not in lower:
                                shipped[relative] = path
                                lower.add(relative.lower())
                                collected.append(relative)
                        break
        closure = model_closure(models, shipped, availability(shipped, base, retail))
    deps = dependencies(textures, models, shipped, base, retail)
    missing = sorted(k for group in deps.values() for k, v in group.items() if v == 'missing')
    unverified = sorted(k for group in deps.values() for k, v in group.items() if v.endswith('(unverified)'))
    for model, entry in closure.items():
        missing += [f'{model}: {name}' for name in entry['missing_files']]
        missing += [f'{model}: materials/{name}.vmt' for name, info in entry['materials'].items()
                    if info['status'] == 'missing']
        unverified += [f'{model}: materials/{info["material"]}.vmt' for info in entry['materials'].values()
                       if info['status'].endswith('(unverified)')]
        if 'error' in entry:
            missing.append(f'{model}: {entry["error"]}')
    deps['model_materials'] = closure
    deps['material_shaders'] = shader_closure(shipped, availability(shipped, base, retail))
    for material, names in deps['material_shaders'].items():
        missing += [f'{material}: {name}' for name, state in names.items() if state == 'missing']
        unverified += [f'{material}: {name}' for name, state in names.items() if state.endswith('(unverified)')]
    if strict and (missing or unverified):
        raise ValueError(f'--strict: not shipped or in the game VPKs: {(missing + unverified)[:10]}')
    bad_textures = texture_issues(shipped)
    if bad_textures:
        listing = '; '.join(f'{k}: {", ".join(v)}' for k, v in list(bad_textures.items())[:5])
        if strict:
            raise ValueError(f'--strict: invalid VTF headers: {listing}')
        print(f'warning: {len(bad_textures)} shipped VTFs have headers retail never uses '
              f'(R1Delta can crash on them): {listing}', file=sys.stderr)
    bad_shaders = shipped_shader_issues(shipped, (base or set()) | (retail or set()))
    if bad_shaders:
        listing = '; '.join(f'{k}: {", ".join(v)}' for k, v in list(bad_shaders.items())[:5])
        if strict:
            raise ValueError(f'--strict: unusable shaders: {listing}')
        print(f'warning: {len(bad_shaders)} shipped shaders look wrong: {listing}', file=sys.stderr)

    scripts = {}
    if write_level_script:
        scripts, script_warnings = level_scripts(map_entities(bsp, files), map_name)
        lower = {name.lower() for name in shipped}
        scripts = {name: text for name, text in scripts.items() if name.lower() not in lower}
        if f'scripts/vscripts/mp/{map_name}.nut' in scripts:
            for warning in script_warnings:
                print('warning: level script: ' + warning, file=sys.stderr)

    if draw_minimap and f'resource/overviews/{map_name}.txt' not in {name.lower() for name in shipped}:
        try:
            import build_minimap
            picture, area, _ = build_minimap.minimap(bsp)
            scripts.update(build_minimap.tf1_files(map_name, area, picture))
        except (ImportError, ValueError) as error:  # FormatError is a ValueError
            print(f'warning: no minimap: {error}', file=sys.stderr)

    output.mkdir(parents=True, exist_ok=False)
    # Older remap builds leave PHYSICS_TRIANGLES (0x46) empty, which crashed
    # R1Delta at load (TF1-01). The generated lump avoids the crash, but its hulls
    # miss geometry on remap's large headers: recompiling is the real fix.
    physics_bsp = None
    lumps = inventory['lumps']
    if (add_physics_triangles and lumps[0x45]['length'] and not lumps[0x46]['length']
            and not any(entry['external_files'] for entry in lumps)):
        from physics_triangles import write_lump
        physics_bsp = output / f'.{map_name}.physics.bsp'
        write_lump(bsp, physics_bsp)
        print('warning: this BSP has no PHYSICS_TRIANGLES; recompile it with current remap, '
              'or props may fall through its patches', file=sys.stderr)
    tfo = output / 'tfo' / name
    r1 = output / 'r1delta' / name
    for level_root in (tfo / 'mod' / 'maps', r1 / 'maps'):
        level_root.mkdir(parents=True)
        for item in files:
            shutil.copyfile(physics_bsp if physics_bsp and item == bsp else item, level_root / item.name)
    if physics_bsp:
        physics_bsp.unlink()
    navigation = navigation_graph(tfo / 'mod' / 'maps', map_name, graph, generate_graph, strict,
                                  [root for root in (assets, asset_source) if root is not None], flight_profile, traverse_profile)
    if navigation['data'] is not None:
        for level_root in (tfo / 'mod' / 'maps', r1 / 'maps'):
            (level_root / 'graphs').mkdir()
            (level_root / 'graphs' / f'{map_name}.ain').write_bytes(navigation['data'])
    for relative, source in shipped.items():
        shader = relative.lower().startswith('shaders/')
        for root in (output / 'tfo-game' / 'Data' / 'platform' if shader else tfo / 'mod', r1):
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    for relative, text in scripts.items():
        for root in (tfo / 'mod', r1):
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text if isinstance(text, bytes) else text.encode('utf-8'))
    # Licences and readmes go in each package's root, beside mod.json (TFO) or maps/ (R1Delta).
    for item in includes:
        for root in (tfo, r1):
            shutil.copyfile(item, root / item.name)
    (tfo / 'mod.json').write_text(json.dumps({
        'Name': name, 'Description': description or f'Titanfall 1 map {map_name}', 'Version': version,
        'LoadPriority': 50, 'RequiredOnClient': True}, indent=1) + '\n', encoding='utf-8')
    (r1 / 'addoninfo.txt').write_text(
        addon_info(name, version, description or f'Titanfall 1 map {map_name}'), encoding='utf-8')
    if vpks:
        (output / 'vpk').mkdir()
        for vpk in vpks:
            shutil.copyfile(vpk, output / 'vpk' / vpk.name)
    (output / 'INSTALL.md').write_text(install_text(name, map_name, bool(vpks), missing + unverified,
                                                    (output / 'tfo-game').is_dir()),
                                       encoding='utf-8')

    manifest = {'map': map_name, 'name': name, 'version': version, 'bsp_version': 29,
                'navigation_graph': navigation['source'], 'navigation': navigation['report'],
                'physics_triangles_added': physics_bsp is not None,
                'level_scripts': sorted(name for name in scripts if name.startswith('scripts/')),
                'minimap': f'resource/overviews/{map_name}.txt' in scripts,
                'dependencies': deps,
                'missing': missing, 'unverified': unverified, 'collected_from_asset_source': sorted(collected),
                'texture_issues': bad_textures, 'shader_issues': bad_shaders,
                'files': {}}
    for path in sorted(output.rglob('*')):
        if path.is_file():
            manifest['files'][path.relative_to(output).as_posix()] = sha256(path)
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    zip_tree(tfo, output / f'{name}-{version}-tfo.zip')
    zip_tree(r1, output / f'{name}-{version}-r1delta.zip')
    if (output / 'tfo-game').is_dir():
        zip_tree(output / 'tfo-game' / 'Data', output / f'{name}-{version}-tfo-game.zip')
    return manifest


def addon_info(name, version, description):
    """addoninfo.txt; a double quote would end a value, so it becomes a single one."""
    rows = {'addontitle': name, 'addonversion': version, 'addondescription': description,
            'addonContent_Map': '1', 'addonContent_Script': '0'}
    return '"AddonInfo"\n{\n' + ''.join(
        f'\t"{key}"\t"{value}"\n' for key, value in
        ((key, ' '.join(value.split()).replace('"', "'")) for key, value in rows.items())) + '}\n'


def install_text(name, map_name, vpk, missing, shaders=False):
    lines = [f'# {name}', '',
             '## Titanfall Online (TFORevive)', '',
             f'Copy `tfo/{name}` into `Titanfall Online/Mods/` and enable it in the launcher',
             '(or add it to `Mods/enabledmods.json`).', '']
    if shaders:
        lines += ['The map has its own shaders, which the game does not load from a mod. Copy',
                  '`tfo-game/Data` into the `Titanfall Online` folder as well.', '']
    lines += ['## R1Delta', '',
             f'Copy `r1delta/{name}` into `r1/addons/` and add it to `r1/addonlist.txt`:', '',
             '```', '"AddonList"', '{', f'\t"{name}"\t"1"', '}', '```', '',
             f'Load it with `map {map_name}`.', '']
    if vpk:
        lines += ['## Shader VPK', '',
                  'The map uses Water shaders loaded from a map VPK. Copy the files in `vpk/`',
                  'into the game\'s `vpk/` folder.', '']
    if missing:
        lines += ['## Base-game dependencies', '',
                  f'{len(missing)} materials/models are expected from the base game; see',
                  '`manifest.json` (`not_shipped`).', '']
    return '\n'.join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--maps', type=Path, required=True, help='folder with <map>.bsp, sidecars and optional graphs/')
    p.add_argument('--map', required=True)
    p.add_argument('--name', required=True, help='package folder name, e.g. Author.MapName')
    p.add_argument('--version', required=True)
    p.add_argument('--description', default='')
    p.add_argument('--assets', type=Path, help='materials/, models/, sound/ ... to ship with the map')
    p.add_argument('--shader-vpk', type=Path, help='output folder of pack_tf1_shaders.py')
    p.add_argument('--base-vpk', type=Path, help="the game's vpk/ folder, to check what the retail VPKs provide")
    p.add_argument('--mp-common-only', action='store_true',
                   help='count only mp_common as available (R1Delta builds before 5.0, which mounted no other map VPK)')
    p.add_argument('--asset-source', type=Path,
                   help='loose tree to collect materials from that are neither shipped nor in the retail VPKs '
                        '(VMT + VTFs); its models/*.phy also give retail props collision in the generated AI graph')
    p.add_argument('--strict', action='store_true', help='fail if any material/model is missing or unverified')
    p.add_argument('--no-physics-triangles', action='store_true',
                   help='ship the BSP as compiled, without generating PHYSICS_TRIANGLES (0x46)')
    p.add_argument('--no-navigation-graph', action='store_true',
                   help='do not generate graphs/<map>.ain when the map has info_node entities and none is supplied')
    p.add_argument('--no-level-script', action='store_true',
                   help='do not write scripts/vscripts/mp/<map>.nut (evac nodes, or no evac) and the client '
                        'script of megaturrets (tf1_level_script.py); your own in --assets always win')
    p.add_argument('--no-minimap', action='store_true',
                   help='do not draw a minimap (build_minimap.py); your own resource/overviews/<map>.txt in --assets always wins')
    p.add_argument('--flight-profile', type=Path, metavar='JSON',
                   help='flight profile from tf1_flight_profile.py for the dropship bits of the generated graph '
                        '(game-derived; keep it local)')
    p.add_argument('--traverse-profile', type=Path, metavar='JSON',
                   help='traverse profile from tf1_traverse_profile.py: lets soldiers climb and drop where the map has '
                        '`traverse` entities (game-derived; keep it local)')
    p.add_argument('--include', type=Path, action='append', default=[], metavar='FILE',
                   help="copy FILE (a licence or readme) into each package's root; repeatable")
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    profile = json.loads(args.flight_profile.read_text(encoding='utf-8')) if args.flight_profile else None
    traverses = json.loads(args.traverse_profile.read_text(encoding='utf-8')) if args.traverse_profile else None
    manifest = package(args.maps, args.map, args.name, args.version, args.output, args.description,
                       args.assets, args.shader_vpk, args.strict, base_vpk=args.base_vpk,
                       asset_source=args.asset_source, add_physics_triangles=not args.no_physics_triangles,
                       mp_common_only=args.mp_common_only, generate_graph=not args.no_navigation_graph,
                       flight_profile=profile, write_level_script=not args.no_level_script, draw_minimap=not args.no_minimap,
                       traverse_profile=traverses, includes=args.include)
    print(json.dumps({k: manifest[k] for k in ('map', 'name', 'version', 'navigation_graph', 'missing', 'unverified',
                                               'collected_from_asset_source')}, indent=2))


if __name__ == '__main__':
    main()
