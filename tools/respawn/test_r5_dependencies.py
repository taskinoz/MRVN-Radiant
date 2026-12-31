"""Original synthetic Apex Season 3 dependency fixtures; no native or retail assets."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock

from build_flowstate_map import string_to_guid
from flowstate_materials import HEAD, Pak
import r5_dependencies as deps

LEVEL = 'mp_mrvn_test'
WALL, TEXTURE, SHADERS = string_to_guid('material/test/wall_wldc.rpak'), 0x1111, 0x2222


def write_pak(path, assets):
    """ASSETS: [(type, version, header size, guid, [guids it uses])]."""
    pak = Pak()
    for kind, version, size, guid, uses in assets:
        page = pak.page(HEAD, struct.pack(f'<{len(uses)}Q', *uses).ljust(size, b'\0'))
        pak.asset(kind, version, guid, page, uses=[(page, 8 * i) for i in range(len(uses))])
    data = pak.build()
    path.write_bytes(data[0] if isinstance(data, tuple) else data)


def write_bsp(path, materials, props=()):
    names, textures, sorts, meshes = b'', b'', b'', b''
    for i, name in enumerate(materials):
        textures += struct.pack('<I12x', len(names))
        names += name.encode() + b'\0'
        sorts += struct.pack('<H10x', i)
        meshes += struct.pack('<22xHI', i, 0)
    game = bytes(20) + struct.pack('<I', len(props)) + b''.join(p.encode().ljust(128, b'\0') for p in props)
    header, body = bytearray(16 + 128 * 16), b''
    struct.pack_into('<4sI', header, 0, b'rBSP', 47)
    for index, data in ((0x00, b'{\n"model" "mdl/dev/editor_effect_node.rmdl"\n}\n\0'), (0x02, textures), (0x0F, names),
                        (0x23, game), (0x50, meshes), (0x52, sorts)):
        struct.pack_into('<4I', header, 16 + index * 16, len(header) + len(body), len(data), 0, 0)
        body += data
    path.write_bytes(header + body)


class Dependencies(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.bsp = self.folder / f'{LEVEL}.bsp'
        write_bsp(self.bsp, ['test\\Wall'])
        self.pak = self.folder / f'{LEVEL}.rpak'

    def check(self, assets, retail=None, name=LEVEL):
        write_pak(self.pak, assets)
        retail = {'common': {SHADERS}} if retail is None else retail
        return deps.check(LEVEL, self.bsp, [*retail, name], {name: deps.CustomPak.open(self.pak)}, retail)

    def material(self, uses=(TEXTURE, SHADERS), version=15, size=256):
        return b'matl', version, size, WALL, list(uses)

    texture = (b'txtr', 8, 56, TEXTURE, [])

    def test_package_inventory_precedes_installed_copy(self):
        game, package = self.folder / 'game', self.folder / 'package'
        for root in game, package:
            (root / 'paks/Win64').mkdir(parents=True)
        settings = package / f'platform/scripts/levels/settings/{LEVEL}.kv'
        settings.parent.mkdir(parents=True)
        settings.write_text('"PakList" { "wall" "1" }')
        write_pak(game / f'paks/Win64/{LEVEL}.rpak', [self.material(uses=())])
        write_pak(package / 'paks/Win64/wall.rpak', [self.texture])
        def report():
            return deps.check_with_game(LEVEL, game, None, bsp=self.bsp, package=package)
        self.assertTrue(report()['missing'])
        write_pak(package / 'paks/Win64/wall.rpak', [self.material(uses=())])
        self.assertFalse(report()['missing'])

    def test_complete_level(self):
        report = self.check([self.texture, self.material()])
        self.assertEqual((report['missing'], report['wrong'], report['warnings']), ([], [], []))
        self.assertEqual(report['counts'], {'world material': {LEVEL: 1}, 'reference of a matl': {LEVEL: 1, 'common': 1}})

    def test_missing_material_and_prop(self):
        write_bsp(self.bsp, ['test/wall', 'test/other'], ['mdl/test/crate.rmdl'])
        report = self.check([self.texture, self.material()], {'common': {SHADERS, string_to_guid('material/test/other_rgdp.rpak')}})
        self.assertEqual([(m['kind'], m['name']) for m in report['missing']],
                         [('world material', 'test/other'), ('static prop', 'mdl/test/crate.rmdl')])
        self.assertIn('_rgdp', report['missing'][0]['hint'])

    def test_prop_in_a_loaded_pak(self):
        write_bsp(self.bsp, ['test/wall'], ['mdl/test/Crate.rmdl'])
        report = self.check([self.texture, self.material()], {'common': {SHADERS, string_to_guid('mdl/test/crate.rmdl')}})
        self.assertEqual(report['missing'], [])

    def test_unresolved_reference(self):
        report = self.check([self.material()])
        self.assertEqual([m['name'] for m in report['missing']], [f'{TEXTURE:#018x}'])

    def test_references_of_a_community_pak_only_warn(self):
        report = self.check([self.material()], name='common_sdk')
        self.assertEqual(report['missing'], [])
        self.assertIn('1 references', report['warnings'][0])

    def test_asset_version(self):
        report = self.check([self.texture, self.material(version=23)])
        self.assertEqual(len(report['wrong']), 1)
        self.assertIn('version 23', report['wrong'][0])

    def test_pak_version(self):
        write_pak(self.pak, [])
        data = bytearray(self.pak.read_bytes())
        struct.pack_into('<H', data, 4, 7)
        self.pak.write_bytes(data)
        report = deps.check(LEVEL, self.bsp, [LEVEL], {LEVEL: deps.CustomPak.open(self.pak)}, {})
        self.assertIn('RPak version 7', report['wrong'][0])

    def test_shared_guid(self):
        report = self.check([self.texture, self.material()], {'common': {SHADERS, TEXTURE}})
        self.assertEqual(len(report['warnings']), 1)
        self.assertIn('share 1 GUID', report['warnings'][0])

    def test_unlistable_pak(self):
        report = self.check([self.texture, self.material()], {'common': {SHADERS}, 'effects': None})
        self.assertIn('effects.rpak could not be listed', report['warnings'][0])

    def test_compressed_and_damaged_paks(self):
        write_pak(self.pak, [self.texture])
        data = self.pak.read_bytes()
        self.pak.write_bytes(data[:48] + struct.pack('<Q', len(data) * 2) + data[56:])
        self.assertIsNone(deps.CustomPak.open(self.pak))
        self.pak.write_bytes(data[:48] + struct.pack('<Q', len(data) - 8) + data[56:-8])
        with self.assertRaises(ValueError):
            deps.CustomPak.open(self.pak)

    def test_split_lump(self):
        self.bsp.with_name(f'{LEVEL}.bsp.000f.bsp_lump').write_bytes(b'test/moved\0')
        self.assertEqual(deps.drawn_materials(self.bsp), ['test/moved'])

    def test_installed_level(self):
        paks, settings = self.folder / 'paks/Win64', self.folder / 'platform/scripts/levels/settings'
        paks.mkdir(parents=True), settings.mkdir(parents=True)
        (settings / f'{LEVEL}.kv').write_text('"LevelSet"\n{\n "PakList" { "extra" "1" "unused" "0" "absent" "1" }\n}\n')
        for stem in deps.BASE_PAKS:
            write_pak(paks / f'{stem}.rpak', [])
        write_pak(paks / 'extra.rpak', [self.texture, self.material(uses=[TEXTURE])])
        report = deps.check_with_game(LEVEL, self.folder, 'rsx', self.bsp)
        self.assertEqual(report['missing'], [])
        self.assertEqual(report['wrong'], ['absent.rpak is loaded with the level but not installed'])
        self.assertNotIn('unused', report['paks'])

    def test_strict_exit_code(self):
        report = dict(level=LEVEL, paks=[], custom=[], counts={}, warnings=[], wrong=[],
                      missing=[dict(kind='static prop', name='x', needed_by='the world', hint='')])
        with mock.patch.object(deps, 'check_with_game', return_value=report), mock.patch('builtins.print'):
            for extra, code in ([], 0), (['--strict'], 1):
                with mock.patch('sys.argv', ['r5_dependencies.py', LEVEL, '--rsx', 'rsx', *extra]):
                    self.assertEqual(deps.main(), code)


if __name__ == '__main__':
    unittest.main()
