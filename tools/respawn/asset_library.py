#!/usr/bin/env python3
"""Fill a project's assets/ with the materials and models of a retail level, for the editor's browsers.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

  asset_library.py --game titanfall1 --install D:/Games/Titanfall --level mp_angel_city --output PROJECT/assets
  asset_library.py --game titanfall2 --install C:/Games/Titanfall2 --level mp_glitch --output PROJECT/assets
  asset_library.py --game apexlegends --install R5Reloaded --level mp_rr_desertlands_64k_x_64k --output PROJECT/assets

--install may be left out when build_map.py's tools.json names the game folder.
It reads your own copy of the game (nothing is downloaded) and writes

  textures/NAME.jpg or .png    the colour image of every world material (PNG when it is cut out)
  shaders/retail_LEVEL.shader  their compile flags: glass, cut-outs, surface type
  models/... .jpg or .png      the colour images of the models
  models/...                   Titanfall: the .mdl files. Apex: an OBJ copy of every model
  retail_LEVEL.json            the files written, so --remove can delete them

Then use the texture and model browsers. The game draws its own material and model: the images and
copies here are only for the editor and the compiler. They are the game's files, so do not publish
them; the packagers do not ship them. --only WILDCARD (repeatable) limits what is written.

--list shows the levels. Tools: tf2vpk for VPKs (with tools/respawn/tf2vpk/r1delta.patch when R1Delta has
repacked them), RSX for RPaks. RSX needs tools/respawn/rsx/rsx-cli.patch to describe materials; without it
glass and surface types are missing. Both are found through build_map.py's tools.json or a checkout.
"""
import argparse
from fnmatch import fnmatch
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

from PIL import Image

import build_map
import cast_to_obj
from build_flowstate_map import string_to_guid
from source_engine import read_vtf
from tf1_materials import norm, parse_vmt
from tf2_dependencies import newest_pak

GAMES = ('titanfall1', 'titanfall2', 'apexlegends')
INSTALLS = {'titanfall1': ('r1delta',), 'titanfall2': ('northstar',), 'apexlegends': ('r5reloaded',)}  # in tools.json
CUT_OUT, TRANSLUCENT = 0x10, 0x02  # glueFlags of an RPak material
RPAK_MATERIALS = ',-depth/,-_colpass,-titans,-humans,-weapon,_wld,_fix,_rgd'  # brushes and static props
NOT_PROPS = re.compile(r'(models|mdl)/(titans|humans|weapons)', re.I)  # large, and not something to put in a map
WORLD_TYPES = ('wld', 'wldc', 'wldu')  # shader types for brushes; the rest are for models
MODEL_PARTS = ('.mdl', '.vvd', '.dx11.vtx', '.phy')  # remap reads the shape and Titanfall 1's collision
DETAIL, MODEL_DETAIL = 1024, 512  # editor images keep the real size, for the texture scale, but no finer detail than this


class LibraryError(Exception):
    pass


def shader_text(path, extension, surface='', cut_out=False, translucent=False):
    lines = [path, '{', f'    qer_editorimage {path}{extension}', '    $shadertype LitBumpGeneric']
    if surface and surface != 'default':
        lines.append(f'    $surfaceprop {surface}')
    if translucent:
        lines += ['    $compileflag trans', '    qer_trans 0.6']
    elif cut_out:
        lines += ['    $compileflag alphashadow', '    qer_alphafunc greater 0.5']
    return '\n'.join((*lines, '}', ''))


class Library:
    def __init__(self, output, level, only=()):
        self.output, self.level, self.only = output, level, [p.lower() for p in only]
        self.record = output / f'retail_{level}.json'
        self.files, self.shaders, self.paths = [], {}, {}  # paths: an Apex model's materials by GUID

    def wanted(self, name):
        return not self.only or any(fnmatch(name.lower(), p) for p in self.only)

    def put(self, relative, data):
        """Write a file, never over one that this tool did not write."""
        path = self.output / relative
        if path.exists() and relative not in self.earlier:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.files.append(relative)
        return True

    def material(self, name, image, size=None, surface='', cut_out=False, translucent=False, model=False):
        """An image and shader for brushes. With model=True for a model, which names its materials without textures/."""
        detail = MODEL_DETAIL if model else DETAIL
        path = name if model else f'textures/{name}'
        if model and not name.startswith(('models/', 'world/')):  # effects, menus
            return
        if path in self.shaders or f'{path}.jpg' in self.files:
            return
        size = size or image.size
        if max(image.size) > detail:
            image = image.resize([max(1, v * detail // max(image.size)) for v in image.size], Image.Resampling.BOX)
        image = image.convert('RGBA' if cut_out else 'RGB')
        if image.size != tuple(size) and not model:
            image = image.resize(size, Image.Resampling.BILINEAR)
        extension, buffer = '.png' if cut_out else '.jpg', io.BytesIO()
        image.save(buffer, 'PNG' if cut_out else 'JPEG', **({} if cut_out else {'quality': 80}))
        if self.put(path + extension, buffer.getvalue()) and (cut_out or translucent or not model):  # remap reads which props let light through
            self.shaders[path] = shader_text(path, extension, surface, cut_out, translucent)

    def __enter__(self):
        self.output.mkdir(parents=True, exist_ok=True)
        # Files of any library in this folder may be replaced: levels share materials.
        records = [json.loads(r.read_text(encoding='utf-8')) for r in sorted(self.output.glob('retail_*.json'))]
        self.earlier = {f for r in records for f in r['files']}
        for record in records:  # models also use materials of the common paks
            self.paths.update({int(g, 16): p for g, p in record.get('paths', {}).items()})
        return self

    def __exit__(self, kind, *_):
        # A run with --only adds to what earlier runs wrote for the level.
        old = json.loads(self.record.read_text(encoding='utf-8')) if self.record.is_file() else {}
        shaders = {**old.get('shaders', {}), **self.shaders}
        if kind is None:
            text = '\n'.join(shaders[n] for n in sorted(shaders))
            self.put(f'shaders/retail_{self.level}.shader', f'// Written by asset_library.py from {self.level}; do not publish the images.\n\n{text}'.encode())
        record = dict(level=self.level, files=sorted({*old.get('files', ()), *self.files}), shaders=shaders, paths={f'{g:016x}': p for g, p in sorted(self.paths.items())})
        self.record.write_text(json.dumps(record, indent=1), encoding='utf-8')


def remove(output, level):
    record = output / f'retail_{level}.json'
    if not record.is_file():
        raise LibraryError(f'{record} does not exist')
    files = json.loads(record.read_text(encoding='utf-8'))['files']
    record.unlink()
    shared = {f for r in output.glob('retail_*.json') for f in json.loads(r.read_text(encoding='utf-8'))['files']}
    gone = [f for f in files if f not in shared]
    for name in gone:
        path = output / name
        path.unlink(missing_ok=True)
        for folder in path.parents:
            if folder == output or not folder.is_dir() or any(folder.iterdir()):
                break
            folder.rmdir()
    return len(gone)


def vpk_files(tf2vpk, vpk, patterns):
    """(name, bytes) of the files of a VPK that match."""
    command = [str(tf2vpk), 'tar', str(vpk), *(a for p in patterns for a in ('--include', p))]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        try:
            with tarfile.open(fileobj=process.stdout, mode='r|') as archive:
                for member in archive:
                    if member.isfile():
                        yield member.name.lower().removeprefix('./'), archive.extractfile(member).read()
        except tarfile.ReadError:
            process.kill()
            process.wait()
            raise LibraryError(f'{tf2vpk} could not read {vpk}. R1Delta repacks its VPKs: use tf2vpk with tools/respawn/tf2vpk/r1delta.patch')
    if process.returncode:
        raise LibraryError(f'{tf2vpk} could not read {vpk}')


def find_vpk(install, level):
    level = 'mp_common' if level == 'common' else level  # its name in Titanfall 2's RPaks
    path = install / 'vpk' / f'englishclient_{level}.bsp.pak000_dir.vpk'
    if not path.is_file():
        raise LibraryError(f'{path} does not exist; is --level right?')
    return path


def models_from_vpk(library, files):
    count = 0
    for name, data in files:
        if name.startswith('models/') and name.endswith(MODEL_PARTS) and not NOT_PROPS.match(name) and library.wanted(re.sub(r'\..*', '', name)):
            count += library.put(name, data) and name.endswith('.mdl')
    return count


def materials_from_vpk(library, files, work):
    """The .vmt and .vtf files of a VPK, in any order. The textures wait on disk: a level has over 1 GB."""
    descriptions, textures = {}, {}
    for path, data in files:
        if path.endswith('.vmt'):
            descriptions[path] = data
        elif path.endswith('.vtf'):
            textures[path] = work / f'{len(textures)}.vtf'
            textures[path].write_bytes(data)
    for path, data in sorted(descriptions.items()):
        name = path[len('materials/'):-len('.vmt')]
        if name.startswith('tools/') or not library.wanted(name):  # the editor has its own tool textures
            continue
        shader, keys, include = parse_vmt(data.decode('latin-1'))
        if include:  # a patch of another material
            base = descriptions.get(include if include.startswith('materials/') else f'materials/{include}')
            if base is None:
                continue
            shader, base_keys, _ = parse_vmt(base.decode('latin-1'))
            keys = {**base_keys, **keys}
        image = textures.get(f"materials/{norm(keys.get('$basetexture', '')).removesuffix('.vtf')}.vtf")
        world = ('lightmapped' in shader or shader.startswith(('worldvertex', 'unlit', 'water'))) and not name.startswith('models/')
        see_through = '1' in (keys.get('$translucent'), keys.get('$additive'))
        # Effects on models, such as light shafts ("Basic"), only so that remap knows they cast no shadow.
        if image is None or not world and not shader.startswith(('vertexlit', 'unlit')) and not see_through:
            continue
        try:
            picture = read_vtf(image.read_bytes())
        except (ValueError, IndexError):
            continue
        library.material(name, picture, None, norm(keys.get('$surfaceprop', '')), keys.get('$alphatest') == '1', see_through, model=not world)


def run_rsx(rsx, pak, folder, *options):
    """RSX writes materials to exported_files/ in the working folder, whatever --exportdir says."""
    command = [str(rsx), '-nogui', '-nocachedb', '-export', '-exportfullpaths', '--exportthreads', str(min(16, os.cpu_count() or 1)), *options, str(pak)]
    result = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise LibraryError(f'RSX failed: {result.stdout.decode(errors="replace")[-400:]}')
    return folder / 'exported_files'


def colour_image(folder, stem):
    for suffix in ('_albedoTexture.png', '_0.png'):
        if (folder / (stem + suffix)).is_file():
            return folder / (stem + suffix)
    return None


def materials_from_rpak(library, rsx, pak, work):
    exported = run_rsx(rsx, pak, work, '-matltextures', '-colouronly', '--texturenames', 'semantic', '--exporttypes', 'matl', '--exportformat', 'matl=1',
                       '--exportfilter', RPAK_MATERIALS)
    described = {}
    for path in (exported / 'material').rglob('*.json') if (exported / 'material').is_dir() else ():
        entry = json.loads(path.read_text(encoding='utf-8', errors='replace'))
        described[entry['name'].replace('\\', '/').lower(), entry['shaderType'] not in WORLD_TYPES] = entry
    if not described:  # RSX without the patch writes only images
        print('no material descriptions: glass and surface types will be missing (see tools/respawn/rsx)')
        for path in (exported / 'texture').rglob('*.png'):
            if m := re.fullmatch(r'(.+?)(_albedoTexture|_0)\.png', path.relative_to(exported / 'texture').as_posix()):
                described[m[1].lower(), False] = {}
    for (name, model), entry in sorted(described.items()):
        if name.startswith(('depth/', 'tools/')) or name.endswith('_colpass') or not library.wanted(name):
            continue
        image = colour_image((exported / 'texture' / name).parent, Path(name).name)
        if image is None:
            continue
        flags = int(entry.get('glueFlags', '0x0'), 16)
        size = (entry['width'], entry['height']) if entry.get('width') and entry.get('height') else None
        with Image.open(image) as picture:
            library.material(name, picture, size, entry.get('surfaceProp', ''), bool(flags & CUT_OUT), bool(flags & TRANSLUCENT), model=model)
    # An Apex model names its materials by GUID; the editor needs the path of the image.
    paths = {}
    for path in (exported / 'material').rglob('*.json') if (exported / 'material').is_dir() else ():
        relative = path.relative_to(exported / 'material').with_suffix('').as_posix().lower()
        paths[string_to_guid(f'material/{relative}.rpak')] = relative.rpartition('_')[0]
    shutil.rmtree(exported, ignore_errors=True)
    return paths


def name_materials(obj, paths):
    """usemtl box@GUID -> usemtl models/crates/box@GUID, as far as the pak has them."""
    def full(match):
        path = paths.get(int(match[2], 16))
        return f'usemtl {path}@{match[2]}' if path else match[0]
    return re.sub(r'(?m)^usemtl (\S+)@([0-9a-f]{16})$', full, obj)


def models_from_rpak(library, rsx, pak, work, paths):
    target = work / 'models'
    run_rsx(rsx, pak, work, '--exporttypes', 'mdl_', '--exportdir', str(target))
    count = 0
    source = target if target.is_dir() else work / 'exported_files'
    for cast in sorted(source.rglob('*_LOD0.cast')):
        relative = cast.relative_to(source).as_posix().removesuffix('_LOD0.cast')
        if NOT_PROPS.match(relative) or not library.wanted(relative):
            continue
        out = work / 'model.obj'
        try:
            cast_to_obj.cast_to_obj(cast, out)
        except ValueError as error:
            print(f'skipped {relative}: {error}')
            continue
        count += library.put(f'models/{relative}.obj', name_materials(out.read_text(encoding='utf-8'), paths).encode())
    return count


def build(game, install, level, output, tools, only=(), models=True, materials=True, level_models=False):
    with Library(output, level, only) as library, tempfile.TemporaryDirectory(dir=output) as folder:
        work, count = Path(folder), 0
        if game == 'titanfall1':
            vpk = find_vpk(install, level)
            if materials:
                materials_from_vpk(library, vpk_files(tools['tf2vpk'], vpk, ('materials',)), work)
            if models:
                count = models_from_vpk(library, vpk_files(tools['tf2vpk'], vpk, ('models',)))
        else:
            paks = install / ('r2/paks/Win64' if game == 'titanfall2' else 'paks/Win64')
            found = [p for name in ((level, 'common_mp') if level == 'common' else (level,)) if (p := newest_pak(paks, name))]
            if not found:
                raise LibraryError(f'{paks} has no pak of {level}')
            for pak in found if materials else ():
                library.paths |= materials_from_rpak(library, tools['rsx'], pak, work)
            if game == 'titanfall2' and level != 'common' and not level_models:
                print('Only materials: a custom map cannot use the models of another map. --level common has the ones it can')
            elif models and game == 'titanfall2':
                count = models_from_vpk(library, vpk_files(tools['tf2vpk'], find_vpk(install, level), ('models',)))
            elif models:
                count = sum(models_from_rpak(library, tools['rsx'], pak, work, library.paths) for pak in found)
                if level != 'common' and not (library.output / 'retail_common.json').is_file():
                    print('Some models use materials that every level shares: run --level common first, then this level again')
        return sum(s.startswith('textures/') for s in library.shaders), count


def levels(game, install):
    if game == 'titanfall1':
        found = (re.fullmatch(r'englishclient_(.+)\.bsp\.pak000_dir\.vpk', p.name) for p in (install / 'vpk').glob('*.vpk'))
    else:
        folder = install / ('r2/paks/Win64' if game == 'titanfall2' else 'paks/Win64')
        found = (re.fullmatch(r'((?:mp|sp)_.+?|common)(\(\d+\))?\.rpak', p.name) for p in folder.glob('*.rpak'))
    return sorted({m[1] for m in found if m and not m[1].endswith('_loadscreen')})


def find_tools(game, given):
    """Paths of the tools a game needs: as given, else from tools.json or a checkout."""
    found, _ = build_map.find_tools(build_map.tools_file())
    result = {}
    for name in {'titanfall1': ('tf2vpk',), 'titanfall2': ('tf2vpk', 'rsx'), 'apexlegends': ('rsx',)}[game]:
        # The patched builds of a checkout read more than the ones build_map.py uses.
        better = [p / '.local/respawn' / n for p in Path(__file__).resolve().parents
                  for n in {'tf2vpk': ('tf2vpk-r1delta/tf2vpk.exe',), 'rsx': ('rsx/src/bin/Release_NoGui/rsx.exe',)}[name]]
        path = given.get(name) or next((p for p in better if p.is_file()), None) or found.get(name)
        if path is None or not Path(path).is_file():
            raise LibraryError(f'{name} was not found; give --{name}')
        result[name] = Path(path).resolve()
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--output', type=Path, help="the project's assets folder")
    p.add_argument('--level', help='retail level, or mp_common (Titanfall) / common for the shared assets')
    p.add_argument('--game', choices=GAMES)
    p.add_argument('--install', type=Path, help="game folder (default: from tools.json)")
    p.add_argument('--only', action='append', default=[], metavar='WILDCARD', help='such as world/concrete/* or models/lamps/* (Apex: mdl/lamps/*)')
    p.add_argument('--no-models', action='store_true')
    p.add_argument('--level-models', action='store_true', help="Titanfall 2: the level's own models too. Only the map's mod can supply them in game")
    p.add_argument('--no-materials', action='store_true', help='models only')
    p.add_argument('--tf2vpk', type=Path)
    p.add_argument('--rsx', type=Path)
    p.add_argument('--list', action='store_true', help='show the levels of --install')
    p.add_argument('--remove', action='store_true', help='delete what an earlier run wrote for this level')
    args = p.parse_args(argv)
    try:
        if args.game and not args.install:
            games = build_map.find_tools(build_map.tools_file())[1]
            args.install = next((games[t] for t in INSTALLS[args.game] if t in games), None)
        if args.list and args.game and args.install:
            print('\n'.join(levels(args.game, args.install)))
            return 0
        if not args.output or not args.level:
            p.error('--output and --level are needed')
        if args.remove:
            print(f'{remove(args.output.resolve(), args.level)} files deleted')
            return 0
        if not args.game or not args.install:
            p.error('--game and --install are needed')
        tools = find_tools(args.game, dict(tf2vpk=args.tf2vpk, rsx=args.rsx))
        materials, models = build(args.game, args.install.resolve(), args.level, args.output.resolve(), tools, args.only, not args.no_models, not args.no_materials, args.level_models)
    except (LibraryError, build_map.BuildError) as error:
        print(f'ERROR: {error}')
        return 1
    print(f'{materials} materials and {models} models in {args.output}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
