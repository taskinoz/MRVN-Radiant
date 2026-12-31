import contextlib
import io
import json
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import unittest
import unittest.mock

import build_map as b

# Stands in for remap: sends one frame to -connect and writes what the arguments ask for.
FAKE = '''import socket, struct, sys
from pathlib import Path
args = sys.argv[1:]
if '-connect' in args:
    host, port = args[args.index('-connect') + 1].split(':')
    s = socket.create_connection((host, int(port)))
    data = b'<?xml version="1.0"?><q3map_feedback version="1"><message level="1">from remap</message>' + bytes(1)
    s.sendall(struct.pack('<i', len(data)) + data)
    s.close()
print('WARNING: a warning')
if '-leaks' in args:
    print('******* leaked *******')
if '-fail' in args:
    print('it broke'); sys.exit(3)
Path(args[-1]).with_suffix('.bsp').write_bytes(b'bsp')
'''


def quiet(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
        return function(*args, **kwargs), errors.getvalue()


class Editor:
    """The editor's side of the monitor: collects the strings of all frames."""

    def __init__(self):
        self.server = socket.create_server(('127.0.0.1', 0))
        self.address = '127.0.0.1:%d' % self.server.getsockname()[1]
        self.frames = []
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        connection = self.server.accept()[0]
        data = b''
        with connection:
            while part := connection.recv(4096):
                data += part
        while data:
            size = struct.unpack_from('<i', data)[0]
            self.frames.append(data[4:4 + size])
            data = data[4 + size:]

    def text(self):
        self.thread.join(10)
        self.server.close()
        return b''.join(f[:-1] for f in self.frames).decode()


class BuildMapTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        (self.root / 'maps').mkdir()
        (self.root / 'assets').mkdir()
        self.map = self.root / 'maps/mp_test.map'
        self.map.write_text('{\n"classname" "worldspawn"\n}\n')
        self.tools = self.root / 'tools.json'
        self.tools.write_text('{}')

    def settings(self, **values):
        self.map.with_name('mp_test.build.json').write_text(json.dumps(values))

    def build(self, target='northstar', connect=None):
        args = type('Args', (), dict(map=self.map, target=target, tools=self.tools, output=None, basepath=None, fs_game=None))
        return b.Build(args, b.Monitor(connect))

    def test_strict_requires_inventory(self):
        self.settings(strict=True)
        build = self.build()
        build.games.clear()
        with self.assertRaisesRegex(b.BuildError, 'strict asset verification'):
            build.dependencies_tf2(self.root)

    def test_validation_keeps_warnings_and_unchecked_lumps(self):
        build = self.build()
        build.bsp = self.root / 'test.bsp'
        warning = {'lump': 24, 'message': 'unusual declaration'}
        with unittest.mock.patch('validate_records.validate', return_value=dict(
                version=37, issues=[], warnings=[warning], unchecked=[51])):
            build.validate()
        self.assertEqual(build.validation, {'warnings': [warning], 'unchecked': [51]})
        self.assertEqual(len(build.warnings), 2)

    def test_tfo_does_not_assume_r1delta_inventory(self):
        build = self.build('tfo')
        build.bsp = self.root / 'test.bsp'
        (self.root / 'vpk').mkdir()
        build.games = {'r1delta': self.root}
        with unittest.mock.patch('build_tf1_package.package', return_value=dict(
                missing=[], unverified=['custom/wall'])) as package:
            build.package_tf1(self.root)
        self.assertIsNone(package.call_args.kwargs['base_vpk'])
        self.assertIn('unverified: custom/wall', build.warnings)

    def test_report_failed_hulls(self):
        self.settings(minimap=False, required_hulls=['small'])
        build = self.build('flowstate')
        self.assertFalse(build.settings['minimap'])
        build.tools['navbake'] = self.root
        build.bsp = self.root / 'test.bsp'
        with unittest.mock.patch('build_navmesh.build', return_value=[
                {'hull': 'large', 'reachable': 12}, {'hull': 'small', 'error': 'failed'}]):
            with self.assertRaisesRegex(b.BuildError, 'small'):
                build.navmesh_apex()
            self.assertIn('navmesh small: failed', build.warnings)
            build.settings['required_hulls'] = ['large']
            build.navmesh_apex()

    def test_play_area(self):
        import stage_r5_map
        for area, ok in (('-9 -9 0 9 9 99', True), ('9 -9 0 -9 9 99', False), ('1 2 3', False), ('a b c d e f', False)):
            self.settings(play_area=area)
            build = self.build('r5reloaded')
            build.bsp = self.root / 'test.bsp'
            build.games.clear()
            build.level = 'mp_mrvn_test'
            build.minimap_folder, build.materials_apex = lambda: None, lambda: ()
            with unittest.mock.patch.object(stage_r5_map, 'build_package') as package:
                if ok:
                    build.package_r5(self.root)
                    self.assertEqual(package.call_args.kwargs['play_area'], ([-9, -9, 0], [9, 9, 99]))
                else:
                    with self.assertRaisesRegex(b.BuildError, 'play_area'):
                        build.package_r5(self.root)

    def test_settings(self):
        self.settings(name='Me.Yard', version='1.2.3', targets={'northstar': {'title': 'Titans'}, 'tfo': {'title': 'Online'}})
        build = self.build()
        self.assertEqual((build.name, build.version, build.title), ('Me.Yard', '1.2.3', 'Titans'))
        self.assertEqual(self.build('tfo').title, 'Online')
        self.assertEqual(build.basepath, self.root)  # the folder that holds assets/
        for wrong in ({'nmae': 'x'}, {'strict': 'yes'}, {'targets': {'tf3': {}}}, {'name': 'No Dot'}, {'version': '1'},
                      {'title': 'a "b"'}, {'remap_args': [1]}):
            self.settings(**wrong)
            with self.assertRaises(b.BuildError, msg=wrong):
                self.build()

    def test_default_name(self):
        self.map = self.map.rename(self.map.with_name('mp_mrvn_old_yard.map'))
        build = self.build()
        self.assertEqual((build.name, build.title), ('MRVN.OldYard', 'Old Yard'))

    def test_bad_map_name(self):
        self.map = self.map.rename(self.map.with_name('MyMap.map'))
        with self.assertRaisesRegex(b.BuildError, 'level name'):
            self.build()

    def test_tools(self):
        self.tools.write_text(json.dumps({'games': {'tfo': str(self.root)}, 'repak': str(self.map)}))
        tools, games = b.find_tools(self.tools)
        self.assertEqual((tools['repak'], games), (self.map, {'tfo': self.root}))
        for wrong in ({'remapp': 'x'}, {'repak': 'missing.exe'}, {'games': {'tfo': 'missing'}}):
            self.tools.write_text(json.dumps(wrong))
            with self.assertRaises(b.BuildError):
                b.find_tools(self.tools)

    def test_titanfall_1_profiles_reach_the_packager(self):
        # Without them the packaged graph has no traverse nodes and no dropship paths.
        profile = self.root / 'traverse.json'
        profile.write_text('{"types": {}}')
        self.tools.write_text(json.dumps({'traverse_profile': str(profile)}))
        with unittest.mock.patch('build_tf1_package.package', return_value={'missing': [], 'name': 'x'}) as package:
            build = self.build('tfo')
            build.bsp = self.map.with_suffix('.bsp')
            build.tools.pop('flight_profile', None)
            build.package_tf1(self.root / 'out')
        self.assertEqual(package.call_args.kwargs['traverse_profile'], {'types': {}})
        self.assertNotIn('flight_profile', package.call_args.kwargs)

    def test_compile_errors(self):
        self.assertEqual(b.compile_errors('fine\n', 0), ([], []))
        errors, warnings = b.compile_errors('WARNING: x\nWARNING: x\n******* leaked *******\n', 0)
        self.assertEqual((len(errors), warnings), (1, ['WARNING: x']))
        self.assertEqual(len(b.compile_errors('******* leaked *******\n', 0, True)[0]), 0)
        self.assertIn('code 3', b.compile_errors('it broke\n', 3)[0][0])

    def fake_remap(self, build):
        """Run the stand-in compiler through this Python."""
        script = self.root / 'fake.py'
        script.write_text(FAKE)
        popen = b.subprocess.Popen
        self.addCleanup(setattr, b.subprocess, 'Popen', popen)
        b.subprocess.Popen = lambda command, **options: popen([sys.executable, str(script), *command[1:]], **options)
        build.tools['remap'] = script

    def test_editor_sees_remap_and_the_packager(self):
        editor = Editor()
        build = self.build(connect=editor.address)
        self.fake_remap(build)
        quiet(build.compile)
        quiet(build.monitor.say, 'a < b & ' + 'long ' * 100, b.WARNING)
        build.monitor.close()
        text = editor.text()
        self.assertEqual(text.count('<?xml'), 1)
        self.assertLess(text.index('from remap'), text.index('a &lt; b &amp;'))
        self.assertTrue(all(len(f) < 1000 and f.endswith(b'\0') for f in editor.frames))
        self.assertEqual(build.warnings, ['WARNING: a warning'])

    def test_glow_layers_reach_remap(self):
        (self.root / 'materials.json').write_text(json.dumps({'world/x/sign': {'albedo': 'a.dds', 'emissive': 'e.dds'}, 'world/x/wall': {'albedo': 'a.dds'}}))
        self.settings(materials='../materials.json')
        for target, wanted in (('flowstate', True), ('r5reloaded', False)):  # Season 3 has a shader for it
            build = self.build(target)
            self.fake_remap(build)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(b.BuildError):
                build.compile()
            self.assertEqual('-overlays' in build.command, wanted)
            if wanted:
                at = build.command.index('-overlays')
                self.assertGreater(at, build.command.index('-bsp'))
                self.assertEqual(Path(build.command[at + 1]).read_text(), 'world/x/sign world/x/sign_glow\n')

    def test_editor_without_remap(self):
        editor = Editor()
        monitor = b.Monitor(editor.address)
        quiet(monitor.say, 'BUILD FAILED: x', b.ERROR)
        monitor.close()
        self.assertTrue(editor.text().startswith('<?xml version="1.0"?><q3map_feedback version="1"><message level="3">'))

    def test_failed_compile_is_recorded(self):
        self.settings(remap_args=['-fail'])
        build = self.build()
        self.fake_remap(build)
        with self.assertRaisesRegex(b.BuildError, 'it broke'):
            quiet(build.run)
        record = json.loads((build.out / 'build.json').read_text())
        self.assertEqual(record['state'], 'failed')
        self.assertIn('it broke', record['error'])

    def test_output_that_is_not_ours(self):
        build = self.build()
        build.out.mkdir(parents=True)
        (build.out / 'mine.txt').write_text('x')
        with self.assertRaisesRegex(b.BuildError, 'not an earlier build'):
            build.run()
        self.assertTrue((build.out / 'mine.txt').is_file())

    def test_level_script(self):
        build = self.build()
        found = []
        build.entities = lambda: found
        self.assertIn('NoIntro', build.level_script(True))
        self.assertIn('TitanAvailability.Never', build.level_script(True))
        found += [{'classname': 'info_spawnpoint_dropship_start', 'teamnum': t} for t in '23']
        self.assertIn('NoIntro', build.level_script(True))
        found += [{'classname': 'info_spawnpoint_dropship_start', 'teamnum': t} for t in '23']
        found += [{'classname': 'info_spawnpoint_titan'}, {'targetname': 'escape_node1'}, {'targetname': 'spaceNode'}]
        self.assertNotIn('\t', build.level_script(True))
        self.assertIn('TitanAvailability.Never', build.level_script(False))  # no navmesh

    def test_modes_that_lose_a_teams_dropships(self):
        def warnings(*off):
            build = self.build('northstar')
            build.entities = lambda: [dict({'classname': 'info_spawnpoint_dropship_start', 'teamnum': t},
                                           **({'gamemode_ctf': '0'} if i in off else {'gamemode_ctf': '1'}))
                                      for i, t in enumerate('2233')]
            script = build.level_script(True)
            self.assertNotIn('NoIntro', script)
            return [w for w in build.warnings if 'dropship' in w]
        self.assertEqual(warnings(), [])
        self.assertIn('script error', warnings(0, 1)[0])
        self.assertIn('only four', warnings(0, 2)[0])
        self.assertEqual(warnings(0, 1, 2), [])  # fewer than two left: Northstar uses them all

    def test_vdf_list(self):
        text = '"AddonList"\n{\n\t"Other.Mod"\t\t"1"\n}\n'
        on = b.vdf_list(text, 'AddonList', 'Me.Yard', True)
        self.assertEqual(on, '"AddonList"\n{\n\t"Other.Mod"\t\t"1"\n\t"Me.Yard"\t"1"\n}\n')
        self.assertEqual(b.vdf_list(on, 'AddonList', 'Me.Yard', True), on)
        self.assertEqual(b.vdf_list(on, 'AddonList', 'Me.Yard', False), text)
        self.assertEqual(b.vdf_list('', 'ModList', 'A.B', True), '"ModList"\n{\n\t"A.B"\t"1"\n}\n')

    def test_stage_and_unstage(self):
        out = self.root / 'out'
        manifest = {'name': 'Me.Yard', 'version': '1.0.0', 'level': 'mp_test', 'settings': {}}
        cases = {'r1delta': ('r1/addons/Me.Yard', 'r1/addonlist.txt', '"AddonList"\r\n{\r\n\t"X"\t"1"\r\n}\r\n'),
                 'tfo': ('Mods/Me.Yard', 'Mods/enabledmods.json', '{\r\n    "X": false\r\n}'),
                 'northstar': ('R2Northstar/mods/Me.Yard', 'R2Northstar/enabledmods.json', '{\n    "X": {\n        "1": true\n    }\n}\n'),
                 'flowstate': ('mods/Me-Yard', 'mods/mods.vdf', '"ModList"\n{\n\t"X"\t"1"\n}\n')}
        for target, (folder, listing, before) in cases.items():
            game = self.root / target
            with self.subTest(target):
                (game / folder).parent.mkdir(parents=True)
                (game / listing).write_bytes(before.encode())
                source = out / 'package' / ({'r1delta': 'r1delta/', 'tfo': 'tfo/'}.get(target, '') + Path(folder).name)
                source.mkdir(parents=True)
                (source / 'file.txt').write_text('1')
                b.stage(target, game, manifest, out)
                (source / 'file.txt').write_text('2')
                b.stage(target, game, manifest, out)  # replaces its own
                self.assertEqual((game / folder / 'file.txt').read_text(), '2')
                self.assertIn(b'Me.Yard', (game / listing).read_bytes())
                self.assertTrue((game / folder / ('me_yard__build.json' if target == 'flowstate' else b.MARKER)).is_file())
                self.assertFalse((game / listing).read_bytes().startswith(b'\xef\xbb\xbf'))
                b.stage(target, game, manifest, out, False)
                self.assertFalse((game / folder).exists())
                self.assertEqual((game / listing).read_bytes(), before.encode())
                (game / folder).mkdir()  # somebody else's mod of the same name stays
                with self.assertRaisesRegex(b.BuildError, 'not put there'):
                    b.stage(target, game, manifest, out)
                with self.assertRaisesRegex(b.BuildError, 'not put there'):
                    b.stage(target, game, manifest, out, False)

    def test_shaders_never_replace_another_file(self):
        source, game = self.root / 'tfo-game', self.root / 'game'
        for root, text in ((source, 'a'), (game, 'b')):
            (root / 'Data/x').mkdir(parents=True)
            (root / 'Data/x/s.vcs').write_text(text)
        with self.assertRaisesRegex(b.BuildError, 'other contents'):
            b.shaders(source, game)
        self.assertEqual((game / 'Data/x/s.vcs').read_text(), 'b')

    def test_unknown_game_folder(self):
        (_, errors) = quiet(b.main, [str(self.map), '--target', 'tfo', '--stage', '--tools', str(self.tools)])
        self.assertIn('games.tfo', errors)
        self.assertFalse((self.map.parent / 'build').exists())  # told before the long compile


if __name__ == '__main__':
    unittest.main()
