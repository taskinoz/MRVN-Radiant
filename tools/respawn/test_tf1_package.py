"""Original synthetic TF1 packaging fixtures; no native or retail assets."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock
import zipfile

from inspect_bsp import HEADER_SIZE
from build_tf1_package import package, prop_models, texture_names
from inspect_bsp import inspect

PASS = lambda bsp: {'issues': []}


def game_lump(base, models):
    names = b''.join(m.encode().ljust(128, b'\0') for m in models)
    sprp = struct.pack('<I', len(models)) + names
    directory = struct.pack('<I', 1) + struct.pack('<4sIII', b'prps', 786432, base + 20, len(sprp))
    return directory + sprp


def mdl(textures, folders, parts=1):
    data = bytearray(236)
    data[:4] = b'IDST'
    strings = bytearray()
    def string(text):
        strings.extend(text.encode() + b'\0')
        return len(strings) - len(text) - 1
    table = bytearray(64 * len(textures))
    base = 236 + len(table) + 4 * len(folders)
    for k, name in enumerate(textures):
        struct.pack_into('<i', table, 64 * k, base + string(name) - (236 + 64 * k))
    cds = b''.join(struct.pack('<i', base + string(f)) for f in folders)
    struct.pack_into('<4i', data, 204, len(textures), 236, len(folders), 236 + len(table))
    struct.pack_into('<i', data, 232, parts)
    return bytes(data + table + cds + strings)


def ship_model(assets, textures=(), folders=('models/x/',)):
    (assets / 'models/x').mkdir(parents=True, exist_ok=True)
    (assets / 'models/x/prop.mdl').write_bytes(mdl(list(textures), list(folders)))
    (assets / 'models/x/prop.vvd').write_bytes(b'IDSV')
    (assets / 'models/x/prop.dx11.vtx').write_bytes(b'x')


def write_bsp(path, textures=(b'world/a', b'world/b'), models=('models/x/prop.mdl',), version=29):
    strings = b'\0'.join(textures) + b'\0'
    header = bytearray(HEADER_SIZE)
    struct.pack_into('<4s3I', header, 0, b'rBSP', version, 6, 127)
    body = bytearray()
    def add(index, data):
        while len(body) % 4:
            body.append(0)
        struct.pack_into('<4I', header, 16 + index * 16, HEADER_SIZE + len(body), len(data), 0, 0)
        body.extend(data)
    add(43, strings)
    while len(body) % 4:
        body.append(0)
    add(35, game_lump(HEADER_SIZE + len(body), list(models)))
    path.write_bytes(header + body)


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.maps = self.root / 'maps'
        self.maps.mkdir()
        write_bsp(self.maps / 'mp_test.bsp')
        (self.maps / 'mp_test_spawn.ent').write_text('ENTITIES01\n')
        (self.maps / 'mp_test.bsp.0018.bsp_lump').write_bytes(b'x')
        (self.maps / 'mp_other.bsp').write_bytes(b'not ours')
        (self.maps / 'mp_test.log').write_text('build log')

    def build(self, **kwargs):
        kwargs.setdefault('validator', PASS)
        return package(self.maps, 'mp_test', 'Author.Test', '1.2.3', self.root / 'out', **kwargs)

    def test_readers(self):
        bsp = self.maps / 'mp_test.bsp'
        inv = inspect(bsp)
        self.assertEqual(texture_names(bsp, inv), ['world/a', 'world/b'])
        self.assertEqual(prop_models(bsp, inv), ['models/x/prop.mdl'])

    def test_layouts_manifest_and_zips(self):
        manifest = self.build()
        out = self.root / 'out'
        for level in (out / 'tfo/Author.Test/mod/maps', out / 'r1delta/Author.Test/maps'):
            self.assertEqual(sorted(p.name for p in level.iterdir()),
                             ['mp_test.bsp', 'mp_test.bsp.0018.bsp_lump', 'mp_test_spawn.ent'])
        mod = json.loads((out / 'tfo/Author.Test/mod.json').read_text())
        self.assertEqual((mod['Name'], mod['Version'], mod['RequiredOnClient']), ('Author.Test', '1.2.3', True))
        self.assertEqual(manifest['unverified'], ['models/x/prop.mdl', 'world/a', 'world/b'])
        self.assertEqual(manifest['missing'], [])
        self.assertIn('r1delta/Author.Test/maps/mp_test.bsp', manifest['files'])
        with zipfile.ZipFile(out / 'Author.Test-1.2.3-tfo.zip') as z:
            self.assertIn('Author.Test/mod/maps/mp_test.bsp', z.namelist())
        self.assertIn('addonlist.txt', (out / 'INSTALL.md').read_text())

    def test_r1delta_addon_has_its_info_file(self):
        self.build(description='A "quoted" map')
        text = (self.root / 'out/r1delta/Author.Test/addoninfo.txt').read_text()
        self.assertTrue(text.startswith('"AddonInfo"'))
        self.assertIn('"addonversion"\t"1.2.3"', text)
        self.assertIn('''"A 'quoted' map"''', text)
        with zipfile.ZipFile(self.root / 'out/Author.Test-1.2.3-r1delta.zip') as archive:
            self.assertIn('Author.Test/addoninfo.txt', archive.namelist())

    def test_included_files_go_to_the_root_of_both_packages(self):
        licence = self.root / 'LICENSE.txt'
        licence.write_text('terms')
        self.build(validator=PASS, includes=[licence])
        found = [p for p in (self.root / 'out').rglob('LICENSE.txt')]
        self.assertEqual(len(found), 2)
        self.assertTrue(any((p.parent / 'mod.json').is_file() for p in found))
        self.assertTrue(any((p.parent / 'addoninfo.txt').is_file() for p in found))

    def test_included_files_cannot_replace_the_manifest(self):
        bad = self.root / 'mod.json'
        bad.write_text('{}')
        with self.assertRaises(ValueError):
            self.build(validator=PASS, includes=[bad])

    def test_level_script_unless_the_map_has_its_own(self):
        name = 'scripts/vscripts/mp/mp_test.nut'
        manifest = self.build()
        self.assertEqual(manifest['level_scripts'], [name])
        for root in ('tfo/Author.Test/mod', 'r1delta/Author.Test'):
            self.assertIn('evacEnabled = false', (self.root / 'out' / root / name).read_text())
        own = self.root / 'own' / name
        own.parent.mkdir(parents=True)
        own.write_text('// mine')
        manifest = package(self.maps, 'mp_test', 'Author.Test', '1.2.3', self.root / 'out2', validator=PASS,
                           assets=self.root / 'own')
        self.assertEqual(manifest['level_scripts'], [])
        self.assertEqual((self.root / 'out2/r1delta/Author.Test' / name).read_text(), '// mine')

    def test_minimap_unless_the_map_has_its_own(self):
        text, image = 'resource/overviews/mp_test.txt', 'materials/overviews/mp_test.vtf'
        try:
            import build_minimap
            from PIL import Image
        except ImportError:
            self.skipTest('needs numpy and Pillow')
        drawn = (Image.new('RGB', (64, 64)), (-512.0, 512.0, 1024.0), None)
        with mock.patch.object(build_minimap, 'minimap', return_value=drawn) as draw:
            self.assertTrue(self.build()['minimap'])
            for root in ('tfo/Author.Test/mod', 'r1delta/Author.Test'):
                self.assertIn('pos_x', (self.root / 'out' / root / text).read_text())
                self.assertEqual((self.root / 'out' / root / image).read_bytes()[:4], b'VTF\0')
            own = self.root / 'own' / text
            own.parent.mkdir(parents=True)
            own.write_text('// mine')
            package(self.maps, 'mp_test', 'Author.Test', '1.2.3', self.root / 'out2', validator=PASS,
                    assets=self.root / 'own')
            self.assertEqual((self.root / 'out2/r1delta/Author.Test' / text).read_text(), '// mine')
            manifest = package(self.maps, 'mp_test', 'Author.Test', '1.2.3', self.root / 'out3', validator=PASS,
                               draw_minimap=False)
            self.assertFalse(manifest['minimap'])
            draw.assert_called_once()

    def test_assets_graph_and_strict(self):
        assets = self.root / 'assets'
        (assets / 'materials/world').mkdir(parents=True)
        (assets / 'materials/world/a.vmt').write_text('"LightmappedGeneric" {}')
        (assets / 'materials/world/b.vmt').write_text('"LightmappedGeneric" {}')
        ship_model(assets)
        self.write_graph()
        manifest = self.build(assets=assets, strict=True)
        out = self.root / 'out'
        self.assertEqual(manifest['missing'] + manifest['unverified'], [])
        self.assertEqual(manifest['navigation_graph'], 'supplied')
        self.assertTrue(manifest['navigation']['crc_matches'])
        self.assertTrue((out / 'r1delta/Author.Test/models/x/prop.mdl').is_file())
        self.assertTrue((out / 'tfo/Author.Test/mod/materials/world/a.vmt').is_file())
        self.assertTrue((out / 'tfo/Author.Test/mod/maps/graphs/mp_test.ain').is_file())

    def write_graph(self, crc=None):
        from tf1_navigation_crc import calculate
        (self.maps / 'mp_test.bsp.0018.bsp_lump').unlink()  # the CRC needs embedded lumps
        if crc is None:
            crc = calculate(self.maps / 'mp_test.bsp')['entity_crc']
        (self.maps / 'graphs').mkdir()
        (self.maps / 'graphs/mp_test.ain').write_bytes(struct.pack('<4I', 54, 6, crc, 1) + bytes(76))

    def test_stale_graph(self):
        from build_tf1_package import navigation_graph
        self.write_graph(crc=1)
        with self.assertRaisesRegex(ValueError, 'regenerate'):
            navigation_graph(self.maps, 'mp_test', self.maps / 'graphs/mp_test.ain', True, True)
        manifest = self.build()
        self.assertFalse(manifest['navigation']['crc_matches'])

    def test_no_nodes_no_graph(self):
        manifest = self.build()
        self.assertIsNone(manifest['navigation_graph'])
        self.assertFalse((self.root / 'out/tfo/Author.Test/mod/maps/graphs').exists())

    def test_base_vpk_and_asset_source(self):
        from pack_vpk import pack_files
        vpk = self.root / 'vpk'
        pack_files({'materials/world/a.vmt': b'"LightmappedGeneric" {}'}, vpk, 'client_mp_common.bsp.pak000')
        source = self.root / 'dump/materials/world'
        source.mkdir(parents=True)
        (source / 'b.vmt').write_text('"LightmappedGeneric"\n{\n"$basetexture" "world\\b_col"\n}\n')
        (source / 'b_col.vtf').write_bytes(b'VTF\0')
        manifest = self.build(base_vpk=vpk, asset_source=self.root / 'dump')
        deps = manifest['dependencies']
        self.assertEqual(deps['materials'], {'world/a': 'base game', 'world/b': 'shipped'})
        self.assertEqual(manifest['missing'], ['models/x/prop.mdl'])
        self.assertEqual(manifest['collected_from_asset_source'],
                         ['materials/world/b.vmt', 'materials/world/b_col.vtf'])
        self.assertTrue((self.root / 'out/r1delta/Author.Test/materials/world/b_col.vtf').is_file())

    def test_map_vpk_materials_are_available_unless_mp_common_only(self):
        from pack_vpk import pack_files
        vpk = self.root / 'vpk'
        pack_files({'materials/world/a.vmt': b'"LightmappedGeneric" {}'}, vpk, 'client_mp_common.bsp.pak000')
        pack_files({'materials/world/b.vmt': b'"LightmappedGeneric" {}', 'models/x/prop.mdl': b'IDST'},
                   vpk, 'client_mp_colony.bsp.pak000')
        source = self.root / 'dump/materials/world'
        source.mkdir(parents=True)
        (source / 'b.vmt').write_text('"LightmappedGeneric" {}')
        manifest = self.build(base_vpk=vpk, asset_source=self.root / 'dump', strict=True)
        self.assertEqual(manifest['dependencies'],
                         {'materials': {'world/a': 'base game', 'world/b': 'base game (map VPK)'},
                          'models': {'models/x/prop.mdl': 'base game (map VPK)'}, 'model_materials': {}, 'material_shaders': {}})
        self.assertEqual(manifest['collected_from_asset_source'], [])
        self.assertFalse((self.root / 'out/r1delta/Author.Test/materials').exists())
        old = package(self.maps, 'mp_test', 'Author.Test', '1.2.3', self.root / 'old', validator=PASS,
                      base_vpk=vpk, asset_source=self.root / 'dump', mp_common_only=True)
        self.assertEqual(old['dependencies']['materials'], {'world/a': 'base game', 'world/b': 'shipped'})
        self.assertEqual(old['missing'], ['models/x/prop.mdl'])

    def test_vtf_headers_are_checked(self):
        from build_tf1_package import vtf_issues
        good = bytearray(80)
        struct.pack_into('<4s3I', good, 0, b'VTF\0', 7, 2, 80)
        struct.pack_into('<f', good, 48, 1.0)
        struct.pack_into('<iBiBBH', good, 52, 12, 1, -1, 0, 0, 1)
        self.assertEqual(vtf_issues(bytes(good)), [])
        dxt = bytearray(good)
        struct.pack_into('<iBB', dxt, 57, 13, 16, 16)
        self.assertEqual(vtf_issues(bytes(dxt)), [])
        # The broken writer: low-res format 12 with depth written at offset 60.
        bad = bytearray(80)
        struct.pack_into('<4s3I', bad, 0, b'VTF\0', 7, 2, 80)
        struct.pack_into('<iBiBB', bad, 52, 12, 1, 12, 0, 0)
        struct.pack_into('<H', bad, 60, 1)
        issues = vtf_issues(bytes(bad))
        self.assertTrue(any('0x100000c' in i for i in issues), issues)
        self.assertIn('depth 0 (offset 63)', issues)
        self.assertIn('bumpmap scale 0', issues)
        self.assertEqual(vtf_issues(b'DDS '), ['not a VTF'])

        assets = self.root / 'assets'
        (assets / 'materials/world').mkdir(parents=True)
        for name in ('a', 'b'):
            (assets / f'materials/world/{name}.vmt').write_text('"LightmappedGeneric" {}')
        (assets / 'materials/world/a.vtf').write_bytes(bytes(bad))
        ship_model(assets)
        with self.assertRaisesRegex(ValueError, 'invalid VTF headers'):
            self.build(assets=assets, strict=True)
        (assets / 'materials/world/a.vtf').write_bytes(bytes(good))
        self.assertEqual(self.build(assets=assets, strict=True)['texture_issues'], {})

    def test_own_shaders_ship_and_are_checked(self):
        from build_tf1_shader import pack
        from test_build_tf1_shader import dxbc
        assets = self.root / 'assets'
        (assets / 'materials/world').mkdir(parents=True)
        (assets / 'shaders/fxc').mkdir(parents=True)
        (assets / 'materials/world/a.vmt').write_text(
            '"screenspace_general" { "$pixshader" "Glow" "$vertexshader" "glow" }')
        (assets / 'materials/world/b.vmt').write_text('"LightmappedGeneric" {}')
        ship_model(assets)
        pixel, vertex = assets / 'shaders/fxc/glow_ps40.vcs', assets / 'shaders/fxc/glow_vs40.vcs'
        pixel.write_bytes(pack([dxbc(0)]))
        with self.assertRaisesRegex(ValueError, 'glow_vs40.vcs'):
            self.build(assets=assets, strict=True)
        vertex.write_bytes(pack([dxbc(0)]))
        with self.assertRaisesRegex(ValueError, 'unusable shaders.*holds a ps shader'):
            self.build(assets=assets, strict=True)
        vertex.write_bytes(pack([dxbc(1)]))
        manifest = self.build(assets=assets, strict=True)
        self.assertEqual(manifest['dependencies']['material_shaders'], {'materials/world/a.vmt': {
            'shaders/fxc/glow_ps40.vcs': 'shipped', 'shaders/fxc/glow_vs40.vcs': 'shipped'}})
        out = self.root / 'out'
        self.assertTrue((out / 'r1delta/Author.Test/shaders/fxc/glow_ps40.vcs').is_file())
        self.assertTrue((out / 'tfo-game/Data/platform/shaders/fxc/glow_ps40.vcs').is_file())
        self.assertFalse((out / 'tfo/Author.Test/mod/shaders').exists())
        with zipfile.ZipFile(out / 'Author.Test-1.2.3-tfo-game.zip') as archive:
            self.assertEqual(archive.namelist(), ['Data/platform/shaders/fxc/glow_ps40.vcs',
                                                  'Data/platform/shaders/fxc/glow_vs40.vcs'])
        self.assertIn('tfo-game/Data', (out / 'INSTALL.md').read_text())

    def test_model_material_closure(self):
        from tf1_assets import mdl_materials
        self.assertEqual(mdl_materials(mdl(['Skin_A', 'b'], ['models/Custom/', 'shared'])),
                         [['models/custom/skin_a', 'shared/skin_a'], ['models/custom/b', 'shared/b']])

        assets = self.root / 'assets'
        (assets / 'materials/world').mkdir(parents=True)
        for name in ('a', 'b'):
            (assets / f'materials/world/{name}.vmt').write_text('"LightmappedGeneric" {}')
        (assets / 'models/x').mkdir(parents=True)
        (assets / 'models/x/prop.mdl').write_bytes(mdl(['skin_a', 'b'], ['models/custom/', 'shared/']))
        (assets / 'models/x/prop.vvd').write_bytes(b'IDSV')
        with self.assertRaisesRegex(ValueError, 'prop.dx11.vtx'):
            self.build(assets=assets, strict=True)
        (assets / 'models/x/prop.dx11.vtx').write_bytes(b'\7')
        with self.assertRaisesRegex(ValueError, 'models/custom/skin_a.vmt'):
            self.build(assets=assets, strict=True)
        # The second $cdmaterials folder satisfies a texture; the asset source supplies the other.
        (assets / 'materials/shared').mkdir()
        (assets / 'materials/shared/b.vmt').write_text('"VertexLitGeneric" {}')
        source = self.root / 'source'
        (source / 'materials/models/custom').mkdir(parents=True)
        (source / 'materials/models/custom/skin_a.vmt').write_text('"VertexLitGeneric" { "$basetexture" "models/custom/skin_a" }')
        (source / 'materials/models/custom/skin_a.vtf').write_bytes(b'x')
        manifest = self.build(assets=assets, asset_source=source)
        closure = manifest['dependencies']['model_materials']['models/x/prop.mdl']
        self.assertEqual(closure['materials']['models/custom/b'], {'material': 'shared/b', 'status': 'shipped',
                                                                   'candidates': ['models/custom/b', 'shared/b']})
        self.assertEqual(closure['materials']['models/custom/skin_a']['status'], 'shipped')
        self.assertIn('materials/models/custom/skin_a.vtf', manifest['collected_from_asset_source'])

    def test_entity_models_are_listed(self):
        (self.maps / 'mp_test_script.ent').write_text(
            'ENTITIES01\n{\n"classname" "prop_dynamic"\n"model" "models/Custom/Door.mdl"\n}\n'
            '{\n"classname" "func_brush"\n"model" "*3"\n}\n')
        models = self.build()['dependencies']['models']
        self.assertIn('models/custom/door.mdl', models)
        self.assertNotIn('*3', models)

    def test_shader_vpk_naming_from_pack_tf1_shaders(self):
        from pack_vpk import pack_files
        folder = self.root / 'shader-vpk'
        pack_files({'shaders/fxc/water_ps40.vcs': b'VCS\0'}, folder,
                   'client_mp_test.bsp.pak000')
        manifest = self.build(shader_vpk=folder)
        expected = {
            'vpk/client_mp_test.bsp.pak000_000.vpk',
            'vpk/englishclient_mp_test.bsp.pak000_dir.vpk',
        }
        self.assertEqual({p for p in manifest['files'] if p.startswith('vpk/')}, expected)

    def test_rejections(self):
        with self.assertRaisesRegex(ValueError, 'strict'):
            self.build(strict=True)
        with self.assertRaisesRegex(ValueError, 'record validation'):
            self.build(validator=lambda bsp: {'issues': [{'message': 'bad'}]})
        with self.assertRaisesRegex(ValueError, 'x.y.z'):
            package(self.maps, 'mp_test', 'Author.Test', 'one', self.root / 'o2', validator=PASS)
        bad = self.root / 'bad'
        (bad / 'docs').mkdir(parents=True)
        (bad / 'docs/readme.txt').write_text('x')
        with self.assertRaisesRegex(ValueError, 'asset outside'):
            self.build(assets=bad)
        vpk = self.root / 'vpk'
        vpk.mkdir()
        (vpk / 'client_mp_test.bsp.pak000_000.vpk').write_bytes(b'x')
        with self.assertRaisesRegex(ValueError, '_dir.vpk'):
            self.build(shader_vpk=vpk)
        other = self.root / 'bad-shader-vpk'
        other.mkdir()
        (other / 'englishclient_mp_other.bsp.pak000_dir.vpk').write_bytes(b'x')
        with self.assertRaisesRegex(ValueError, 'expected only'):
            self.build(shader_vpk=other)
        write_bsp(self.maps / 'mp_test.bsp', version=37)
        with self.assertRaisesRegex(ValueError, 'v29'):
            self.build()
        self.assertFalse((self.root / 'out').exists())

    def test_existing_output_is_not_overwritten(self):
        (self.root / 'out').mkdir()
        with self.assertRaises(FileExistsError):
            self.build()


if __name__ == '__main__':
    unittest.main()
