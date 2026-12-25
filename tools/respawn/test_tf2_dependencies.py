"""Original synthetic Titanfall 2 dependency fixtures; no native or retail assets."""
import json
from pathlib import Path
import struct
import tempfile
import unittest

from build_flowstate_map import string_to_guid
from inspect_bsp import HEADER_SIZE
import stbsp
from test_tf1_package import game_lump
import tf2_dependencies as deps

LEVEL = 'mp_test'
SHADERS = string_to_guid('shaderset/test_wld.rpak')


def guid(name, kind='_wld'):
    return deps.material_guid(name, kind)


def write_bsp(path, materials, models=(), trigger=()):
    """One mesh per material; those in TRIGGER get the trigger mesh flag."""
    strings, table, textures, meshes, sorts = b'', b'', b'', b'', b''
    for i, name in enumerate(materials):
        table += struct.pack('<I', len(strings))
        strings += name.encode() + b'\0'
        textures += struct.pack('<3f6i', 0, 0, 0, i, 0, 0, 0, 0, 0)
        sorts += struct.pack('<H10x', i)
        meshes += struct.pack('<22xHI', i, deps.TRIGGER_MESH if name in trigger else 0)
    header, body = bytearray(HEADER_SIZE), bytearray()
    struct.pack_into('<4s3I', header, 0, b'rBSP', 37, 6, 127)
    for index, data in ((0x02, textures), (0x2B, strings), (0x2C, table), (0x50, meshes), (0x52, sorts), (35, None)):
        body += bytes(-len(body) % 4)
        data = game_lump(HEADER_SIZE + len(body), list(models)) if data is None else data
        struct.pack_into('<4I', header, 16 + index * 16, HEADER_SIZE + len(body), len(data), 0, 0)
        body += data
    path.write_bytes(header + body)


def write_pak(path, materials, textures=(), stream=''):
    """MATERIALS: {(name, kind): [texture GUIDs]}, all with the SHADERS shader set."""
    page, assets = bytearray(), []
    for (name, kind), slots in materials.items():
        at = len(page)
        header = bytearray(deps.MATERIAL_V12_SIZE)
        table = at + len(header)
        text = table + 8 * len(slots)
        struct.pack_into('<2I', header, 24, 0, text)
        struct.pack_into('<4I', header, 152, 0, table, 0, text)
        struct.pack_into('<Q', header, 144, SHADERS)
        page += header + struct.pack(f'<{len(slots)}Q', *slots) + name.encode() + b'\0'
        page += bytes(-len(page) % 8)
        assets.append((guid(name, kind), at, 12, b'matl'))
    assets += [(g, 0, 8, b'txtr') for g in textures]
    page += bytes(8)
    stream = stream.encode() + b'\0' if stream else b''
    head = bytearray(88)
    struct.pack_into('<4sH', head, 0, b'RPak', 7)
    struct.pack_into('<4H', head, 56, len(stream), 0, 1, 0)
    struct.pack_into('<2I', head, 64, 0, len(assets))
    rows = b''
    for g, at, version, kind in assets:
        row = bytearray(72)
        struct.pack_into('<Q8x4I', row, 0, g, 0, at, 0xFFFFFFFF, 0)
        struct.pack_into('<2I4s', row, 60, 208, version, kind)
        rows += row
    path.write_bytes(bytes(head) + stream + struct.pack('<3I', 0, 0, len(page)) + rows + page)


def mdl53(textures, folder):
    data = bytearray(236)
    struct.pack_into('<4si', data, 0, b'IDST', 53)
    strings, table = bytearray(), bytearray(44 * len(textures))
    base = 236 + len(table) + 4
    for k, name in enumerate(textures):
        struct.pack_into('<i', table, 44 * k, base + len(strings) - 236 - 44 * k)
        strings += name.encode() + b'\0'
    struct.pack_into('<4i', data, 208, len(textures), 236, 1, 236 + len(table))
    return bytes(data + table + struct.pack('<i', base + len(strings)) + strings + folder.encode() + b'\0')


class Tf2DependencyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mod = Path(temporary.name)
        (self.mod / 'mod/maps').mkdir(parents=True)
        (self.mod / 'paks').mkdir()
        self.config({'Aliases': {f'{LEVEL}.rpak': 'mp_retail.rpak'}})
        self.retail = {'common': {guid('world/common')}, 'common_mp': set(),
                       'mp_retail': {guid('world/retail'), SHADERS}}

    def config(self, value):
        (self.mod / 'paks/rpak.json').write_text(json.dumps(value))

    def check(self, **kwargs):
        return deps.check(self.mod, LEVEL, lambda stem: self.retail.get(stem, set()), **kwargs)

    def missing(self, **kwargs):
        return [(m['kind'], m['name']) for m in self.check(**kwargs)['missing']]

    def test_world_materials(self):
        write_bsp(self.mod / f'mod/maps/{LEVEL}.bsp',
                  ['WORLD\\Common', 'world/retail', 'world/own', 'world/vmt', 'world/gone', 'tools/toolstrigger'],
                  trigger=['tools/toolstrigger'])
        write_pak(self.mod / f'paks/{LEVEL}_patch.rpak', {('world/own', '_wld'): [0x10, 0x11]}, [0x10])
        report = self.check(common={'materials/world/vmt.vmt'})
        self.assertEqual([(m['kind'], m['name'], m['needed_by']) for m in report['missing']],
                         [('world material', 'world/gone', LEVEL), ('texture', '0x11', 'world/own (texture 1)')])
        self.assertEqual(report['counts']['world material'],
                         {'common VPK': 1, 'common pak': 1, 'level pak': 1, 'missing': 1, 'mod pak': 1})
        self.assertIn('no STBSP', report['warnings'][0])

    def test_shader_set_comes_from_the_aliased_level(self):
        write_bsp(self.mod / f'mod/maps/{LEVEL}.bsp', ['world/own'])
        write_pak(self.mod / f'paks/{LEVEL}_patch.rpak', {('world/own', '_wld'): []})
        self.assertEqual(self.missing(), [])
        self.config({'Aliases': {f'{LEVEL}.rpak': 'mp_other.rpak'}})
        self.assertEqual(self.missing(), [('shader set', f'0x{SHADERS:X}')])

    def test_only_paks_loaded_with_the_map_count(self):
        write_bsp(self.mod / f'mod/maps/{LEVEL}.bsp', ['world/own'])
        write_pak(self.mod / 'paks/extra.rpak', {('world/own', '_wld'): []})
        self.assertEqual(self.missing(), [('world material', 'world/own')])
        self.assertIn('extra.rpak is not loaded', self.check()['warnings'][0])
        alias = {'Aliases': {f'{LEVEL}.rpak': 'mp_retail.rpak'}}
        for load in ({'Preload': {'extra.rpak': True}}, {'Postload': {'extra.rpak': 'mp_retail.rpak'}},
                     {'extra.rpak': 'mp_te.*'}):
            self.config({**alias, **load})
            self.assertEqual(self.missing(), [], load)
        self.config({**alias, 'extra.rpak': 'mp_other'})
        self.assertEqual(self.missing(), [('world material', 'world/own')])

    def test_models_and_their_materials(self):
        write_bsp(self.mod / f'mod/maps/{LEVEL}.bsp', ['world/retail'], ['models/x/prop.mdl', 'models/x/gone.mdl'])
        (self.mod / f'mod/maps/{LEVEL}_script.ent').write_text(
            '{\n"classname" "prop_dynamic"\n"model" "models/x/crate.mdl"\n}\n'
            '{\n"classname" "info_spawnpoint_human"\n"model" "models/dev/mp_spawn.mdl"\n}\n'
            '{\n"classname" "func_brush"\n"model" "*3"\n}\n')
        (self.mod / 'mod/models/x').mkdir(parents=True)
        for name in ('prop', 'crate'):
            (self.mod / f'mod/models/x/{name}.mdl').write_bytes(mdl53(['wood'], 'models\\x\\'))
        write_pak(self.mod / f'paks/{LEVEL}_patch.rpak', {('models/x/wood', '_skn'): []})
        report = self.check(elsewhere={'models/x/gone.mdl': 'client_mp_a.vpk'})
        found = {(m['kind'], m['name'], m['needed_by'], m.get('hint')) for m in report['missing']}
        # A static prop needs the _fix material; an entity's model can use either.
        self.assertEqual(found, {('model', 'models/x/gone.mdl', LEVEL, 'copy it from client_mp_a.vpk'),
                                 ('model material', 'models/x/wood', 'models/x/prop.mdl', None)})
        write_pak(self.mod / f'paks/{LEVEL}_patch.rpak', {('models/x/wood', '_fix'): []})
        self.assertEqual(self.missing(), [('model', 'models/x/gone.mdl')])

    def test_starpaks_and_stbsp(self):
        write_bsp(self.mod / f'mod/maps/{LEVEL}.bsp', ['world/own', 'world/retail'])
        write_pak(self.mod / f'paks/{LEVEL}_patch.rpak', {('world/own', '_wld'): []}, stream='r2\\paks\\Win64\\own.starpak')
        self.assertEqual(self.missing(), [('starpak', 'own.starpak')])
        (self.mod / 'paks/own.starpak').write_bytes(b'')
        stbsp.write(self.mod / f'mod/maps/{LEVEL}.stbsp', [('world/own', guid('world/own'))], (0, 0), (1, 1))
        report = self.check()
        self.assertEqual(report['missing'], [])
        self.assertIn('1 drawn materials are not in the STBSP', report['warnings'][0])

    def test_listing_and_newest_patch(self):
        found = deps.parse_listing('material\\world\\Common_wld.rpak\ntexture\\0xF4C96BD591596613\n\n')
        self.assertEqual(found, {guid('world/common'), 0xF4C96BD591596613})
        for name in ('mp_a.rpak', 'mp_a(02).rpak', 'mp_a(10).rpak', 'mp_a_column(11).rpak', 'mp_a_loadscreen.rpak'):
            (self.mod / name).write_bytes(b'')
        self.assertEqual(deps.newest_pak(self.mod, 'mp_a').name, 'mp_a(10).rpak')
        self.assertIsNone(deps.newest_pak(self.mod, 'mp_b'))


if __name__ == '__main__':
    unittest.main()
