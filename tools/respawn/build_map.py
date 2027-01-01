#!/usr/bin/env python3
"""Build one map for one game: compile and bake it, check it, package it and put it in the game.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later. Original code.

  python tools/respawn/build_map.py project/maps/mp_example.map --target northstar [--stage]
  python tools/respawn/build_map.py project/maps/mp_example.map --target northstar --unstage
  python tools/respawn/build_map.py --check-tools

Targets: r1delta, tfo, northstar, r5reloaded, flowstate. The editor's build menu runs this script and
shows its messages. docs/respawn/RESPAWN_BUILD_MAP.md describes the settings; in short:

* `mp_example.build.json` beside the map holds the package's name, version and the files to ship.
  Without it the map gets the name MRVN.<Map>, version 0.0.1 and nothing extra.
* `tools.json` (see --check-tools for where) names the games and the tools this script cannot find.
  A step whose tool is missing is skipped with a warning, and the manifest says so.

The result is `build/<map>-<target>/` beside the map: `compile/` (BSP and log), `package/` and
`build.json`, which records the inputs, tools, steps, warnings and the hash of every packaged file.
--stage only ever replaces a mod that an earlier --stage put there.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

GAMES = {'r1delta': ('titanfallonline', 29), 'tfo': ('titanfallonline', 29), 'northstar': ('titanfall2', 37),
         'r5reloaded': ('apexlegends', 47), 'flowstate': ('apexlegends', 47)}
PARTITIONS = ('env', 'fx', 'script', 'snd', 'spawn')
EMPTY_PARTITION = b'ENTITIES01\n\x00'
MARKER, MANIFEST = 'mrvn_build.json', 'build.json'
STANDARD, WARNING, ERROR = 1, 2, 3  # message levels of remap's stream
SETTINGS = {'name': str, 'version': str, 'title': str, 'description': str, 'basepath': str, 'remap_args': list, 'strict': bool,
            'allow_leak': bool, 'ship': str, 'models': list, 'own_models': list, 'asset_source': str, 'level_pak': str, 'dependencies': list,
            'loadscreen': str, 'paks': list, 'materials': str, 'stream': bool, 'profile': str,
            'minimap': bool, 'irradiance_volume': bool, 'play_area': str, 'required_hulls': list}
TOOLS = {  # name: (what it is for, places to look relative to a checkout)
    'remap': ('compiler', ('install/Release/remap.exe', 'install/remap.exe', 'install/remap')),
    'tf2vpk': ('models inside VPKs in the asset check', ('.local/respawn/tf2vpk.exe',)),
    'rsx': ('asset check (Titanfall 2)', ('.local/respawn/tools/rsx-2.4.0/rsx_nogui.exe',)),
    'repak': ('minimap and loading screen (Titanfall 2, Apex)', ('.local/respawn/tools/repak/bin/Release/repak.exe',)),
    'flight_profile': ('dropship paths of soldiers (Titanfall 1)', ('.local/respawn/tf1_flight_profile.json',)),
    'traverse_profile': ('climbs and drops of soldiers (Titanfall 1)', ('.local/respawn/tf1_traverse_profile.json',)),
    'navbake': ('folder of the navmesh libraries (Titanfall 2, Apex)', ('.local/respawn/navbake-build/Release',)),
}


class BuildError(Exception):
    """A problem the mapper can act on; the message says what to do."""


class Monitor:
    """The editor's build monitor (radiant/watchbsp.cpp): one XML stream, in frames of a length and a string.

    remap connects to us instead of the editor. Its frames, with the geometry of leaks and bad
    brushes, go on unchanged, and our own messages follow on the same connection.
    """

    LIMIT = 900  # the editor reads at most 1,024 bytes a frame

    def __init__(self, address=None):
        self.editor, self.started, self.relayed = None, False, False
        if address:
            host, _, port = address.partition(':')
            try:
                self.editor = socket.create_connection((host, int(port or 39000)), 10)
            except OSError as error:
                print(f'warning: no connection to the editor at {address}: {error}', file=sys.stderr)

    def frame(self, text):
        data = text.encode('utf-8') + b'\0'
        try:
            self.editor.sendall(struct.pack('<i', len(data)) + data)
        except OSError:  # the editor stopped listening; the build goes on
            self.editor = None

    def say(self, text, level=STANDARD):
        print(text, file=sys.stderr if level != STANDARD else sys.stdout, flush=True)
        if self.editor is None:
            return
        if not self.started:
            self.frame('<?xml version="1.0"?><q3map_feedback version="1">')
            self.started = True
        for at in range(0, len(text) + 1, self.LIMIT // 6):  # an escaped character takes up to 6 bytes
            part = text[at:at + self.LIMIT // 6] + ('\n' if at + self.LIMIT // 6 > len(text) else '')
            for raw, escaped in (('&', '&amp;'), ('<', '&lt;'), ('>', '&gt;')):
                part = part.replace(raw, escaped)
            self.frame(f'<message level="{level}">{part}</message>')

    def listen(self):
        """(address for remap's -connect, function that waits for the relay to end), or (None, None)."""
        if self.editor is None or self.started:
            return None, None
        server = socket.create_server(('127.0.0.1', 0))
        server.settimeout(0.5)
        closing = threading.Event()

        def relay():
            connection = None
            while connection is None and not closing.is_set():
                try:
                    connection = server.accept()[0]
                except TimeoutError:
                    continue
                except socket.timeout:  # another class before Python 3.10
                    continue
            server.close()
            if connection is None:
                return
            connection.settimeout(None)
            with connection:
                while True:
                    try:
                        data = connection.recv(65536)
                        if not data:
                            return
                        self.started = self.relayed = True
                        if self.editor is not None:
                            self.editor.sendall(data)
                    except OSError:
                        return
        thread = threading.Thread(target=relay, daemon=True)
        thread.start()

        def finish():
            closing.set()
            thread.join(30)
        return f'127.0.0.1:{server.getsockname()[1]}', finish

    def close(self):
        if self.editor is not None:
            self.editor.close()


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except ValueError as error:
        raise BuildError(f'{path} is not valid JSON: {error}') from None
    if not isinstance(data, dict):
        raise BuildError(f'{path} must hold one JSON object')
    return data


def settings_for(path, target):
    """The map's settings with the target's own on top. Unknown names are errors, so a typo is not ignored."""
    data = read_json(path) if path.is_file() else {}
    own = data.pop('targets', {})
    if not isinstance(own, dict) or set(own) - set(GAMES):
        raise BuildError(f'{path}: "targets" may hold only {", ".join(GAMES)}')
    merged = {**data, **own.get(target, {})}
    for key, value in merged.items():
        if key not in SETTINGS:
            raise BuildError(f'{path}: unknown setting "{key}"; known are {", ".join(sorted(SETTINGS))}')
        if type(value) is not SETTINGS[key] or SETTINGS[key] is list and any(not isinstance(v, str) for v in value):
            raise BuildError(f'{path}: "{key}" must be a {"list of texts" if SETTINGS[key] is list else SETTINGS[key].__name__}')
    return merged


def missing_packages():
    """The Python packages the checks and the minimap need and this Python does not have."""
    return [name for name, module in (('numpy', 'numpy'), ('pillow', 'PIL')) if importlib.util.find_spec(module) is None]


def tools_file():
    if os.environ.get('MRVN_TOOLS'):
        return Path(os.environ['MRVN_TOOLS'])
    base = Path(os.environ['APPDATA']) if os.environ.get('APPDATA') else Path.home() / '.config'
    return base / 'MRVN-Radiant' / 'tools.json'


def find_tools(path):
    """({tool: path}, {target: game folder}) from tools.json, then from the usual places in a checkout."""
    data = read_json(path) if path.is_file() else {}
    games = data.pop('games', {})
    unknown = set(data) - set(TOOLS) | set(games) - set(GAMES)
    if unknown:
        raise BuildError(f'{path}: unknown entries {", ".join(sorted(unknown))}')
    found = {}
    roots = [HERE.parents[1], *(p for p in HERE.parents if (p / '.local/respawn').is_dir())]
    for tool, (_, places) in TOOLS.items():
        if tool in data:
            if not Path(data[tool]).exists():
                raise BuildError(f'{path}: "{tool}" names {data[tool]}, which does not exist')
            found[tool] = Path(data[tool])
            continue
        # A release has this script in tools/respawn beside remap.
        choices = [HERE.parents[1] / n for n in ('remap.exe', 'remap')] if tool == 'remap' else []
        choices += [root / place for root in roots for place in places]
        hit = next((c for c in choices if c.exists()), None)
        if hit:
            found[tool] = hit
    for target, folder in games.items():
        if not Path(folder).is_dir():
            raise BuildError(f'{path}: the {target} folder {folder} does not exist')
    return found, {k: Path(v) for k, v in games.items()}


def compile_errors(log, code, allow_leak=False):
    """(errors, warnings) in a compile log."""
    lines = [line.strip() for line in log.splitlines()]
    warnings = list(dict.fromkeys(line for line in lines if re.match(r'(?i)warning\b', line) or 'MAP LEAKED' in line))
    errors = []
    if any('* leaked *' in line for line in lines):
        text = 'the map leaks: an entity can see the void. Load the point file in the editor and close the hole'
        (warnings if allow_leak else errors).append(text)
    if code:
        tail = [line for line in lines if line][-3:]
        errors.append(f'remap stopped with code {code}: ' + ' / '.join(tail))
    return errors, warnings


class Build:
    def __init__(self, args, monitor):
        self.monitor, self.target = monitor, args.target
        self.map = args.map.resolve()
        self.level = self.map.stem
        if not self.map.is_file():
            raise BuildError(f'{self.map} does not exist')
        if not re.fullmatch(r'mp_[a-z0-9_]+', self.level):
            raise BuildError(f'"{self.level}" cannot be a level name: use mp_ and then lowercase letters, digits and _')
        self.settings = settings_for(self.map.with_name(self.level + '.build.json'), self.target)
        self.tools, self.games = find_tools(args.tools or tools_file())
        self.out = (args.output or self.map.parent / 'build' / f'{self.level}-{self.target}').resolve()
        self.basepath = args.basepath or self.path('basepath') or \
            next((p for p in self.map.parents[:3] if (p / 'assets').is_dir()), self.map.parent)
        self.game_args = ['-fs_game', args.fs_game] if args.fs_game else []
        words = [w.capitalize() for w in self.level.split('_')[1:] if w not in ('mrvn', '')] or ['Map']
        self.name = self.settings.get('name', 'MRVN.' + ''.join(words))
        if not re.fullmatch(r'[A-Za-z0-9]+\.[A-Za-z0-9]+', self.name):
            raise BuildError(f'"name" is {self.name!r}; it must look like Author.MapName, letters and digits only')
        self.version = self.settings.get('version', '0.0.1')
        if not re.fullmatch(r'\d+\.\d+\.\d+', self.version):
            raise BuildError(f'"version" is {self.version!r}; it must look like 1.0.0')
        self.title = self.settings.get('title', ' '.join(words))
        self.description = self.settings.get('description', f'{self.title}. Made with MRVN-Radiant.')
        if any(c in self.title + self.description for c in '"\n\r'):
            raise BuildError('"title" and "description" must be one line without double quotes')
        self.warnings, self.steps, self.root = [], [], None

    def path(self, key):
        if key not in self.settings:
            return None
        path = (self.map.parent / self.settings[key]).resolve()
        if not path.exists():
            raise BuildError(f'"{key}" names {path}, which does not exist')
        return path

    def models(self):
        return [p for p in ((self.map.parent / m).resolve() for m in (*self.settings.get('models', ()), *self.settings.get('own_models', ()))) if p.is_dir()]

    def warn(self, text):
        self.warnings.append(text)
        self.monitor.say('WARNING: ' + text, WARNING)

    def step(self, text, function, *args):
        self.monitor.say(f'--- {text} ---')
        start = time.monotonic()
        result = function(*args)
        self.steps.append({'step': text, 'seconds': round(time.monotonic() - start, 1)})
        return result

    def compile(self):
        if 'remap' not in self.tools:
            raise BuildError('remap was not found; build it, or name it in tools.json')
        folder = self.out / 'compile'
        folder.mkdir(parents=True)
        source = folder / f'{self.level}.map'
        shutil.copyfile(self.map, source)
        address, finish = self.monitor.listen()
        command = [str(self.tools['remap']), *(['-connect', address] if address else []), '-game', GAMES[self.target][0],
                   '-fs_basepath', str(self.basepath), *self.game_args, *self.settings.get('remap_args', ()), '-bsp', str(source)]
        if self.target == 'flowstate' and self.path('materials'):
            # Season 30 has no world shader with an emissive map: remap draws the glow as a second layer.
            from flowstate_materials import glow_layers
            layers = glow_layers(json.loads(self.path('materials').read_text(encoding='utf-8')))
            if layers:
                overlays = folder / 'overlays.txt'
                overlays.write_text(''.join(f'{name} {layer}\n' for name, layer in sorted(layers.items())), encoding='utf-8')
                command[-1:-1] = ['-overlays', str(overlays)]
        self.command = command
        log = folder / 'compile.log'
        with log.open('wb') as stream:
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL) as process:
                for line in process.stdout:
                    stream.write(line)
                    print(line.decode('ascii', 'replace').rstrip('\r\n').replace('\ufffd', '?'))
            code = process.returncode
        if finish:
            finish()
        errors, warnings = compile_errors(log.read_text('utf-8', 'replace'), code, self.settings.get('allow_leak', False))
        if self.settings.get('strict'):
            errors.extend(w for w in warnings if 'bevels dropped' in w or 'collision bevels dropped' in w)
        self.warnings += warnings
        self.bsp = folder / f'{self.level}.bsp'
        if not errors and not self.bsp.is_file():
            errors.append('remap wrote no BSP')
        if errors:
            raise BuildError('; '.join(errors) + f' (log: {log})')

    def validate(self):
        from validate_records import validate
        report = validate(self.bsp)
        self.validation = {k: report.get(k, []) for k in ('warnings', 'unchecked')}
        if 'all_visible_indices' in report:
            self.validation['all_visible_indices'] = report['all_visible_indices']
        for item in self.validation['warnings']:
            self.warn(f"BSP lump {item.get('lump')}: {item['message']}")
        if self.validation['unchecked']:
            self.warn(f"Unchecked BSP records: {self.validation['unchecked']}")
        if report['version'] != GAMES[self.target][1]:
            raise BuildError(f'the BSP has version {report["version"]}; is remap the one of this checkout?')
        if report['issues']:
            raise BuildError(f'the BSP has {len(report["issues"])} validation errors. '
                             f'The first: {report["issues"][0].get("message")}')

    def entities(self):
        """Every point entity, from the partitions beside the BSP."""
        found = []
        for part in PARTITIONS:
            path = self.bsp.with_name(f'{self.level}_{part}.ent')
            if path.is_file():
                text = path.read_bytes().decode('latin1')
                found += [dict(re.findall(r'"([^"]*)" "([^"]*)"', block)) for block in re.findall(r'{([^{}]*)}', text)]
        return found

    def check_spawns(self):
        entities = self.entities()
        if GAMES[self.target][1] == 47:
            from build_navmesh import seeds
            from inspect_bsp import inspect
            if not seeds(self.bsp, inspect(self.bsp)):
                self.warn('no Apex spawn origins found. Verify that the playlist supplies spawns')
            return
        for team, side in (('2', 'IMC'), ('3', 'Militia')) if GAMES[self.target][1] == 29 else (('2', 'team 2'), ('3', 'team 3')):
            for name in ('info_spawnpoint_human_start', 'info_spawnpoint_human'):
                if not any(e.get('classname') == name and team in (
                        e.get('teamnum'), e.get('teamnumber')) for e in entities):
                    self.warn(f'no {name} with teamnum {team}: {side} has nowhere to spawn')

    def check_map(self):
        """Defects that a picture of the game would show. Warnings: a test map may want them."""
        from check_map import check
        report = check(self.bsp, self.level)
        self.map_facts = report['facts']
        for item in report['problems']:
            self.warn(f"{item['check']}: {item['message']}")

    # -- packages ------------------------------------------------------------------------------

    def package_tf1(self, package):
        import build_tf1_package as tf1
        base = self.games.get(self.target)
        base = base / 'vpk' if base and (base / 'vpk').is_dir() else None
        if base is None:
            self.warn(f'no VPK inventory for {self.target}. Retail assets remain unverified')
        self.inventory_source = str(base) if base else None
        manifest = tf1.package(self.bsp.parent, self.level, self.name, self.version, package, self.description, self.path('ship'),
                               strict=self.settings.get('strict', False), base_vpk=base, asset_source=self.path('asset_source'),
                               **{key: read_json(self.tools[key]) for key in ('flight_profile', 'traverse_profile')
                                  if key in self.tools})
        for name in manifest['missing']:
            self.warn(f'missing: {name}')
        for name in manifest.get('unverified', ()):
            self.warn(f'unverified: {name}')
        self.root = package / self.target / self.name

    @staticmethod
    def fewest_ships(starts):
        """The smaller team's number of dropship starts. Northstar uses two a team, with four seats each."""
        teams = [e.get('teamnum') or e.get('teamnumber') for e in starts]
        return min(teams.count('2'), teams.count('3'))

    def level_script(self, titans):
        """A Titanfall 2 level script: only what the map has entities for."""
        entities = self.entities()
        lines = []
        starts = [e for e in entities if e.get('classname') == 'info_spawnpoint_dropship_start']
        if self.fewest_ships(starts) < 2:
            lines.append('ClassicMP_SetLevelIntro( ClassicMP_DefaultNoIntro_Setup, ClassicMP_DefaultNoIntro_GetLength() )')
        else:
            for key in sorted({k for e in starts for k, v in e.items() if k.startswith('gamemode_') and v == '0'}):
                # _classic_mp_dropship_intro.gnut: starts turned off for the mode are left out while two others remain
                on = [e for e in starts if e.get(key) != '0']
                ships = self.fewest_ships(on if len(on) >= 2 else starts)
                if ships < 2:
                    self.warn(f'{key[9:]}: a team has {ships} dropship starts left, so its intro '
                              + ('ends in a script error' if not ships else 'seats only four players'))
        names = {e.get('targetname') for e in entities}
        if not {'escape_node1', 'spaceNode'} <= names:
            lines.append('ClassicMP_ForceDisableEpilogue( true )')
        if not titans or not any(e.get('classname') == 'info_spawnpoint_titan' for e in entities):
            lines.append('Riff_ForceTitanAvailability( eTitanAvailability.Never )')
        return ('global function CodeCallback_MapInit\n\nvoid function CodeCallback_MapInit()\n{\n'
                + ''.join(f'\t{line}\n' for line in lines) + '}\n')

    def package_tf2(self, package):
        from inspect_bsp import inspect
        from build_northstar_test_mod import bsp_bounds
        from pack_vpk import pack_files
        from tf2_dependencies import drawn_materials, material_guid
        import stbsp
        root = self.root = package / self.name
        root.mkdir(parents=True)
        ship = self.path('ship')
        if ship:
            shutil.copytree(ship, root, dirs_exist_ok=True)
        level = self.level
        lo, hi = bsp_bounds(self.bsp)
        if not stbsp.ensure(self.bsp.with_suffix('.stbsp'),
                            [(n, material_guid(n, '_wld')) for n in drawn_materials(self.bsp, inspect(self.bsp))], lo, hi):
            self.warn('remap wrote no usable streaming data (.stbsp), so streamed textures will look blurred')
        maps = {f'maps/{level}{end}': self.bsp.with_name(level + end).read_bytes() for end in ('.bsp', '.stbsp')}
        for part in PARTITIONS:
            path = self.bsp.with_name(f'{level}_{part}.ent')
            maps[f'maps/{path.name}'] = path.read_bytes() if path.is_file() else EMPTY_PARTITION
        for name, data in maps.items():
            self.put(root / 'mod' / name, data)
        titans = False
        if 'navbake' in self.tools:
            import build_navmesh
            try:
                reports = build_navmesh.add_to_mod(root, self.tools['navbake'], self.models())
                self.navigation = reports.get(level, [])
                titans = (root / f'mod/maps/navmesh/{level}_large.nm').is_file()
            except (ValueError, OSError) as error:
                self.warn(f'no navmesh, so no Titans or soldiers: {error}')
        else:
            self.warn('no navmesh, so no Titans or soldiers: the navmesh libraries were not found (navbake in tools.json)')
        self.check_navigation()
        rpak = read_json(root / 'paks/rpak.json') if (root / 'paks/rpak.json').is_file() else {}
        aliases = rpak.setdefault('Aliases', {})
        retail = self.settings.get('level_pak', 'mp_coliseum')
        aliases.setdefault(f'{level}.rpak', f'{retail}.rpak')
        if not (root / f'paks/{level}_loadscreen.rpak').is_file():
            aliases.setdefault(f'{level}_loadscreen.rpak', f'{retail}_loadscreen.rpak')
        self.minimap(root, lambda pak: rpak.update({pak: level}))
        self.put(root / 'paks/rpak.json', json.dumps(rpak, indent=1))
        script = f'mp/levels/{level}.nut'
        if not (root / 'mod/scripts/vscripts' / script).is_file():
            self.put(root / 'mod/scripts/vscripts' / script, self.level_script(titans))
        text = root / f'mod/resource/{level}_english.txt'
        if not text.is_file():
            tokens = f'\t\t"{level}" "{self.title}"\n\t\t"{level}_CAMPAIGN_NAME" "{self.title}"\n'
            self.put(text, b'\xff\xfe' + f'"lang"\n{{\n\t"Language" "english"\n\t"Tokens"\n\t{{\n{tokens}\t}}\n}}\n'.encode('utf-16-le'))
        own = read_json(root / 'mod.json') if (root / 'mod.json').is_file() else {}
        manifest = {'Name': self.name, 'Description': self.description, 'Version': self.version, 'LoadPriority': 100,
                    'RequiredOnClient': True, 'Localisation': [f'resource/{level}_%language%.txt'],
                    'Dependencies': {}, **own}
        scripts = manifest.setdefault('Scripts', [])
        if not any(s.get('Path') == script for s in scripts):
            scripts.append({'Path': script, 'RunOn': f'SERVER && MP && MAP_{level}'})
        manifest = {k: v for k, v in manifest.items() if v != {}}
        manifest.update(Name=self.name, Version=self.version)
        self.put(root / 'mod.json', json.dumps(manifest, indent=1))
        pack_files(maps, root / 'vpk', f'client_{level}.bsp.pak000')
        self.dependencies_tf2(root)
        # Thunderstore's layout; an icon and a README come from the mapper.
        self.zip(package / f'{self.name}-{self.version}.zip', root, f'mods/{self.name}', {
            'manifest.json': json.dumps({'name': self.name.split('.')[1], 'version_number': self.version, 'website_url': '',
                                         'description': self.description[:250], 'dependencies': self.settings.get('dependencies', [])}, indent=1)})

    def dependencies_tf2(self, root):
        game = self.games.get('northstar')
        if 'rsx' not in self.tools or game is None:
            if self.settings.get('strict'):
                raise BuildError('strict asset verification requires rsx and games.northstar in tools.json')
            self.warn('assets were not checked: that needs rsx and games.northstar in tools.json')
            return
        from tf2_dependencies import check_with_game
        report = check_with_game(root, self.level, self.tools['rsx'], game, self.tools.get('tf2vpk'))
        self.missing([f'{m["kind"]} {m["name"]}, needed by {m["needed_by"]}' for m in report['missing']])
        for text in report['warnings']:
            self.warn(text)

    def missing(self, names):
        for name in names:
            self.warn('missing: ' + name)
        if names and self.settings.get('strict'):
            raise BuildError(f'{len(names)} assets are missing and "strict" is on')

    def minimap(self, root, register):
        """Draw the Titanfall 2 minimap into the mod, unless it ships one."""
        level = self.level
        if (root / f'mod/resource/overviews/{level}.txt').is_file():
            return
        work = self.minimap_folder()
        if work:
            text = f'resource/overviews/{level}.txt'
            self.put(root / 'mod' / text, (work / text).read_bytes())
            self.put(root / f'paks/{level}_minimap.rpak', (work / f'{level}_minimap.rpak').read_bytes())
            register(f'{level}_minimap.rpak')

    def minimap_folder(self, level=None):
        if 'repak' not in self.tools:
            self.warn('no minimap: RePak was not found (repak in tools.json)')
            return None
        try:
            import build_minimap
            work = self.out / 'minimap'
            build_minimap.build(self.bsp, work, level or self.level, self.tools['repak'], models=self.models())
            return work
        except (ImportError, ValueError, OSError, subprocess.CalledProcessError) as error:
            self.warn(f'no minimap: {error}')
            return None

    def navmesh_apex(self):
        self.navigation = []
        if 'navbake' not in self.tools:
            self.warn('no navmesh, so nothing walks: the navmesh libraries were not found (navbake in tools.json)')
            return self.check_navigation()
        import build_navmesh
        try:
            self.navigation = build_navmesh.build(self.bsp, self.tools['navbake'], self.bsp.parent / 'navmesh', models=self.models())
        except (ValueError, OSError) as error:
            self.warn(f'no navmesh: {error}')
        self.check_navigation()

    def check_navigation(self):
        required = set(self.settings.get('required_hulls', ()))
        reports = getattr(self, 'navigation', [])
        for item in reports:
            if 'error' in item:
                self.warn(f"navmesh {item['hull']}: {item['error']}")
            else:
                required.discard(item['hull'])
        for model in sorted({m for item in reports for m in item.get('missing_models', ())}):
            self.warn(f'navmesh missing model: {model}')
        if required:
            raise BuildError('missing required navmesh hulls: ' + ', '.join(sorted(required)))

    def package_r5(self, package):
        import stage_r5_map
        if not self.level.startswith('mp_mrvn_'):
            raise BuildError(f'rename the map to mp_mrvn_{self.level[3:]}: levels for R5Reloaded start with mp_mrvn_, '
                             'so that they can never replace a file of the game')
        self.navmesh_apex()
        screen = self.path('loadscreen')
        if screen and 'repak' not in self.tools:
            self.warn('no loading screen: RePak was not found (repak in tools.json)')
            screen = None
        area = None
        if 'play_area' in self.settings:
            try:
                numbers = [float(v) for v in self.settings['play_area'].split()]
            except ValueError:
                numbers = []
            if len(numbers) != 6 or any(a >= b for a, b in zip(numbers, numbers[3:])):
                raise BuildError('"play_area" must be "minX minY minZ maxX maxY maxZ"')
            area = numbers[:3], numbers[3:]
        stage_r5_map.build_package(self.bsp, package, self.level, tuple(dict.fromkeys((*stage_r5_map.DEFAULT_PAKS, *self.settings.get('paks', ())))),
                                   self.minimap_folder(), screen, self.tools.get('repak'), self.materials_apex(), play_area=area,
                                   title=self.title)
        game = self.games.get('r5reloaded')
        if game and self.tools.get('rsx'):
            from r5_dependencies import check_with_game
            report = check_with_game(self.level, game, self.tools['rsx'], bsp=self.bsp, package=package)
            for warning in report['warnings']:
                self.warn(warning)
            self.missing(report['wrong'] + [f"{m['kind']} {m['name']}, needed by {m['needed_by']}"
                                            for m in report['missing']])
        elif self.settings.get('strict'):
            raise BuildError('strict asset verification requires rsx and games.r5reloaded in tools.json')
        else:
            self.warn('R5Reloaded assets unchecked: configure rsx and games.r5reloaded')
        self.root = package

    def materials_apex(self):
        """The map's own RPak, from "materials" (a manifest of flowstate_materials.py) and "own_models" (folders with mdl/).

        "models" is not packed: it usually holds collision taken from the game."""
        import apex_materials
        manifest, models = self.path('materials'), [(self.map.parent / m).resolve() for m in self.settings.get('own_models', ())]
        if manifest is None and not models:
            return []
        if 'repak' not in self.tools:
            raise BuildError('"materials" and "own_models" need RePak (repak in tools.json)')
        entries = json.loads(manifest.read_text(encoding='utf-8')) if manifest else {}
        return [apex_materials.build(entries, manifest.parent if manifest else self.map.parent, f'{self.level}_materials', self.out / 'materials',
                                     self.tools['repak'], self.settings.get('stream', False), models)]

    def package_flowstate(self, package):
        import build_flowstate_map
        self.navmesh_apex()
        materials = self.path('materials')
        if materials is None:
            if self.settings.get('strict'):
                raise BuildError('strict Flowstate builds need a materials manifest to verify world materials')
            self.warn('no "materials" (a flowstate_materials.py manifest): the client crashes on a material that no loaded pak has')
        name = re.sub('[^a-z0-9]', '', re.sub('^mp_(mrvn_)?', '', self.level)) or 'map'
        # The server is Season 3's: it loads the models as r5studiomdl wrote them, for collision.
        own, server = [(self.map.parent / m).resolve() for m in self.settings.get('own_models', ())], None
        if own:
            import apex_materials
            if 'repak' not in self.tools:
                raise BuildError('"own_models" need RePak (repak in tools.json)')
            server = apex_materials.build({}, self.map.parent, f'{self.level}_server', self.out / 'server', self.tools['repak'], False, own)
        result = build_flowstate_map.build_mod(self.bsp, self.name, name, package, server_rpak=server, title=self.title, materials=materials,
                                               loadscreen=self.path('loadscreen'), own_models=own,
                                               minimap=self.settings.get('minimap', bool(materials)), version=self.version,
                                               description=self.description, dependencies=self.settings.get('dependencies', []),
                                               irradiance_volume=self.settings.get('irradiance_volume', False))
        self.root = Path(result['mod'])
        self.level_in_game = result['level']
        if self.settings.get('strict'):
            self.verify_flowstate_assets()

    def verify_flowstate_assets(self):
        """Strict builds must cover their draw materials and both copies of each model."""
        from r5_dependencies import CustomPak, drawn_materials, entity_models, prop_models, string_to_guid
        models = set(entity_models(self.bsp)) | set(prop_models(self.bsp))
        missing = []
        for folder in ('Win64', 'Win64_server'):
            path = self.root / 'paks' / folder / f'{self.level_in_game}.rpak'
            pak = CustomPak.open(path)
            if pak is None or pak.version != 8:
                raise BuildError(f'cannot verify {path}')
            required = {name: 'mdl_' for name in models}
            if folder == 'Win64':
                required.update({f'material/{name}_wldc.rpak': 'matl' for name in drawn_materials(self.bsp)})
            for name, kind in sorted(required.items()):
                if pak.assets.get(string_to_guid(name), {}).get('kind') != kind:
                    missing.append(f'{folder}: {name}')
        self.missing(missing)

    @staticmethod
    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))

    @staticmethod
    def zip(path, folder, inside, extra):
        with zipfile.ZipFile(path, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, text in extra.items():
                archive.writestr(name, text)
            for item in sorted(folder.rglob('*')):
                if item.is_file():
                    archive.write(item, f'{inside}/{item.relative_to(folder).as_posix()}')

    # -- the whole build -----------------------------------------------------------------------

    def run(self):
        if self.out.exists():
            if not (self.out / MANIFEST).is_file():
                raise BuildError(f'{self.out} exists and is not an earlier build; move it away or choose another --output')
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        self.level_in_game = self.level
        manifest = {'state': 'failed', 'map': self.level, 'target': self.target, 'name': self.name, 'version': self.version,
                    'built': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
        self.put(self.out / MANIFEST, json.dumps(manifest, indent=2))  # marks the folder as ours, also when a step fails
        try:
            self.step(f'Compiling and baking {self.level} for {self.target}', self.compile)
            self.step('Checking the BSP', self.validate)
            self.check_spawns()
            self.step('Checking spawns, sky and sun', self.check_map)
            package = {'r1delta': self.package_tf1, 'tfo': self.package_tf1, 'northstar': self.package_tf2,
                       'r5reloaded': self.package_r5, 'flowstate': self.package_flowstate}[self.target]
            self.step('Packaging', package, self.out / 'package')
            manifest['state'] = 'built'
        except BuildError as error:
            manifest['error'] = str(error)
            raise
        except (ValueError, OSError) as error:  # a packager refused; its message says why
            manifest['error'] = str(error)
            raise BuildError(str(error)) from error
        finally:
            settings = self.map.with_name(self.level + '.build.json')
            manifest.update(level=self.level_in_game, settings=self.settings, steps=self.steps, warnings=self.warnings,
                            validation=getattr(self, 'validation', {}), map_check=getattr(self, 'map_facts', {}), navigation=getattr(self, 'navigation', []),
                            inventory_source=getattr(self, 'inventory_source', None),
                            command=getattr(self, 'command', None),
                            inputs={str(p): sha256(p) for p in (self.map, settings) if p.is_file()},
                            tools={k: {'path': str(v), **({'sha256': sha256(v)} if v.is_file() else {})} for k, v in self.tools.items()},
                            files={p.relative_to(self.out).as_posix(): sha256(p) for p in sorted(self.out.rglob('*'))
                                   if p.is_file() and p.relative_to(self.out).parts[0] == 'package' or p.suffix == '.bsp'})
            self.put(self.out / MANIFEST, json.dumps(manifest, indent=2) + '\n')
        return manifest


# -- staging -------------------------------------------------------------------------------------

def replace_folder(source, target, marker=MARKER):
    """Copy a mod into the game. Only a folder that an earlier build put there is replaced."""
    if target.exists() and not (target / marker).is_file():
        raise BuildError(f'{target} exists and was not put there by this script; move it away or change "name"')
    fresh = target.with_name(target.name + '.new')
    if fresh.exists():
        if not (fresh / marker).is_file():
            raise BuildError(f'{fresh} is in the way')
        shutil.rmtree(fresh)
    fresh.mkdir(parents=True)
    (fresh / marker).write_text(json.dumps({'by': 'build_map.py'}) + '\n')
    shutil.copytree(source, fresh, dirs_exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    fresh.rename(target)


def vdf_list(text, root, name, on):
    """A flat Valve key list with NAME added or removed; everything else stays as it is."""
    text = text or f'"{root}"\n{{\n}}\n'
    entry = re.compile(r'^[ \t]*"' + re.escape(name) + r'"[ \t]+"[^"]*"[^\n]*\n?', re.M | re.I)
    text = entry.sub('', text)
    if not on:
        return text
    end = text.rfind('}')
    if end < 0:
        raise BuildError(f'the "{root}" list has no closing brace')
    before = text[:end]
    return before + ('' if before.endswith('\n') else '\n') + f'\t"{name}"\t"1"\n' + text[end:]


def edit_text(path, change):
    old = path.read_bytes().decode('utf-8-sig') if path.is_file() else ''
    new = change(old.replace('\r\n', '\n'))
    if new != old.replace('\r\n', '\n'):
        path.write_bytes(new.replace('\n', '\r\n' if '\r\n' in old else '\n').encode('utf-8'))  # the games want no BOM


def places(target, game, name, profile):
    """(mod folder, list file, function (text, on) -> text) of a target in a game folder."""
    def enabled(value):
        def change(text, on):
            data = json.loads(text or '{}')
            if on:
                data[name] = value
            else:
                data.pop(name, None)
            return json.dumps(data, indent=4) + ('\n' if text.endswith('\n') or not text else '')
        return change
    if target == 'r1delta':
        return game / 'r1/addons' / name, game / 'r1/addonlist.txt', lambda text, on: vdf_list(text, 'AddonList', name, on)
    if target == 'tfo':
        return game / 'Mods' / name, game / 'Mods/enabledmods.json', enabled(True)
    if target == 'northstar':
        return game / profile / 'mods' / name, game / profile / 'enabledmods.json', enabled
    return game / 'mods' / name.replace('.', '-'), game / 'mods/mods.vdf', lambda text, on: vdf_list(text, 'ModList', name, on)


def stage(target, game, manifest, out, on=True):
    """Put the built package in the game, or take it out. Returns what was changed."""
    if game is None:
        raise BuildError(f'the {target} folder is not known: set games.{target} in {tools_file()}')
    level = manifest['level']
    try:
        if target == 'r5reloaded':
            import stage_r5_map
            if on:
                stage_r5_map.install(out / 'package', game)
            else:
                stage_r5_map.uninstall(game, level)
            return str(game)
        profile = manifest['settings'].get('profile', 'R2Northstar')
        folder, listing, change = places(target, game, manifest['name'], profile)
        if not folder.parent.is_dir():
            raise BuildError(f'{folder.parent} does not exist; is {game} the {target} folder?')
        # Flowstate refuses a mod with a file outside its own namespace.
        marker = f"{manifest['name'].lower().replace('.', '_')}__build.json" if target == 'flowstate' else MARKER
        if target == 'northstar':
            change = change({manifest['version']: True})
        if on:
            source = {'r1delta': out / 'package/r1delta' / manifest['name'], 'tfo': out / 'package/tfo' / manifest['name'],
                      'northstar': out / 'package' / manifest['name']}.get(target, out / 'package' / folder.name)
            if target == 'tfo':
                shaders(out / 'package/tfo-game', game)
            replace_folder(source, folder, marker)
        elif folder.exists():
            if not (folder / marker).is_file():
                raise BuildError(f'{folder} was not put there by this script')
            shutil.rmtree(folder)
        edit_text(listing, lambda text: change(text, on))
        return str(folder)
    except PermissionError as error:
        raise BuildError(f'cannot change {error.filename}: close the game first') from error


def shaders(source, game):
    """TFO loads a map's own shaders only from its platform folder. Never replace another file there."""
    files = [p for p in source.rglob('*') if p.is_file()] if source.is_dir() else []
    for path in files:
        target = game / path.relative_to(source)
        if target.is_file() and target.read_bytes() != path.read_bytes():
            raise BuildError(f'{target} exists with other contents; rename the shader')
    for path in files:
        target = game / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def check_tools(path):
    tools, games = find_tools(path)
    print(f'settings: {path}' + ('' if path.is_file() else ' (not there yet)'))
    for name, (purpose, _) in TOOLS.items():
        print(f'  {name}: {tools.get(name, "NOT FOUND")} - {purpose}')
    for name in missing_packages():
        print(f'  Python package {name}: NOT FOUND - run: "{sys.executable}" -m pip install {name}')
    for name in GAMES:
        print(f'  games.{name}: {games.get(name, "not set")}')
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('map', type=Path, nargs='?')
    p.add_argument('--target', choices=GAMES)
    p.add_argument('--output', type=Path, help='build folder (default: build/<map>-<target> beside the map)')
    p.add_argument('--basepath', type=Path, help='folder that holds assets/ (default: "basepath", or the nearest above the map)')
    p.add_argument('--fs-game', help="remap's -fs_game")
    p.add_argument('--tools', type=Path, help='tools.json to use')
    p.add_argument('--stage', action='store_true', help='put the mod in the game and enable it')
    p.add_argument('--unstage', action='store_true', help='take the staged mod out of the game; builds nothing')
    p.add_argument('--connect', metavar='HOST:PORT', help="the editor's build monitor")
    p.add_argument('--check-tools', action='store_true', help='list the tools and games that are found')
    args = p.parse_args(argv)
    if args.check_tools:
        return check_tools(args.tools or tools_file())
    if args.map is None or args.target is None:
        p.error('a map and --target are needed')
    monitor = Monitor(args.connect)
    try:
        build = Build(args, monitor)
        game = build.games.get(args.target)
        if args.unstage:
            record = build.out / MANIFEST
            if not record.is_file():
                raise BuildError(f'{record} does not exist, so there is nothing to take out')
            monitor.say('Removed from ' + stage(args.target, game, read_json(record), build.out, False))
            return 0
        if args.stage and game is None:
            raise BuildError(f'the {args.target} folder is not known: set games.{args.target} in {args.tools or tools_file()}')
        if missing_packages():
            raise BuildError(f'this Python lacks packages; run: "{sys.executable}" -m pip install {" ".join(missing_packages())}')
        manifest = build.run()
        if args.stage:
            monitor.say('Staged in ' + stage(args.target, game, manifest, build.out))
        monitor.say(f'DONE: {build.out / "package"}, level {manifest["level"]}, {len(build.warnings)} warnings')
        return 0
    except BuildError as error:
        monitor.say(f'BUILD FAILED: {error}', ERROR)
        return 1
    finally:
        monitor.close()


if __name__ == '__main__':
    raise SystemExit(main())
