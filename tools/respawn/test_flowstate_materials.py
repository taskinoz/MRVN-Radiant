"""Season 30 material pak tests on synthetic textures."""
import io
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import build_flowstate_map as fs
import flowstate_loadscreen as ls
import flowstate_materials as fm
from PIL import Image
from inspect_bsp import FormatError


def dds(code=b'DXT1', size=8, mips=4, block=8):
    head = bytearray(128)
    struct.pack_into('<4sI', head, 0, b'DDS ', 124)
    struct.pack_into('<2I', head, 12, size, size)
    struct.pack_into('<I', head, 28, mips)
    head[84:88] = code
    return bytes(head) + b''.join(bytes([m + 1]) * (max(((size >> m) + 3) // 4, 1) ** 2 * block) for m in range(mips))


class Reader:
    def __init__(self, pak):
        slabs, pages = struct.unpack_from('<2H', pak, 76)
        pointers, assets, uses, dependents = struct.unpack_from('<4I', pak, 84)
        self.pak, at = pak, 128 + 16 * slabs
        self.slabs = [struct.unpack_from('<IIQ', pak, 128 + 16 * i) for i in range(slabs)]
        self.pages = [struct.unpack_from('<3I', pak, at + 12 * i) for i in range(pages)]
        at += 12 * pages
        self.pointers = [struct.unpack_from('<2I', pak, at + 8 * i) for i in range(pointers)]
        at += 8 * pointers
        self.rows = [struct.unpack_from('<2Q4I2Q2H6I4s', pak, at + 80 * i) for i in range(assets)]
        at += 80 * assets
        self.uses = [struct.unpack_from('<2I', pak, at + 8 * i) for i in range(uses)]
        at += 8 * uses
        self.dependents = struct.unpack_from(f'<{dependents}I', pak, at)
        at += 4 * dependents
        self.starts = []
        for _, _, size in self.pages:
            self.starts.append(at)
            at += size
        self.end = at

    def at(self, page, offset, size):
        return self.pak[self.starts[page] + offset:self.starts[page] + offset + size]

    def guids(self, row):
        return [struct.unpack('<Q', self.at(*u, 8))[0] for u in self.uses[row[11]:row[11] + row[13]]]


class FlowstateMaterials(unittest.TestCase):
    def build(self, manifest, files=None):
        with tempfile.TemporaryDirectory() as folder:
            for name, data in (files or {'a.dds': dds(), 'n.dds': dds(b'ATI2', block=16)}).items():
                (Path(folder) / name).write_bytes(data)
            return fm.build_pak(manifest, Path(folder), 'mp_test')[0]

    def test_world_layers(self):
        entry = dict(albedo='a.dds', albedo2='b.dds', normal2='n.dds', mask='m.dds', mask_scale=4)
        pak = Reader(self.build({'world/x': entry}, {'a.dds': dds(), 'b.dds': dds(), 'm.dds': dds(b'ATI1'),
                                                     'n.dds': dds(b'ATI2', block=16)}))
        records = {r[0]: r for r in pak.rows}
        textures = [r[0] for r in pak.rows if r[16] == b'txtr']
        for suffix in ('', '_colpass'):
            row = records[fs.string_to_guid(f'material/world/x{suffix}_wldc.rpak')]
            self.assertEqual(pak.guids(row)[:9], [textures[0], *list(fm.SLOTS.values())[1:4], textures[1], textures[2],
                                                  fm.SLOTS['gloss'], fm.SLOTS['spec'], textures[3]])
            self.assertEqual(struct.unpack_from('<f4xf', pak.at(row[4], 16, 592), 140), (4, 1))
        self.assertIn(b'COLOR', pak.pak)
        for extra in ({'kind': 'masked'}, {'model': True}, {'ao': 'a'}, {'mask_scale': 0}, {'mask_scale': float('nan')}):
            with self.assertRaises(FormatError):
                fm.check_manifest({'world/x': {**entry, **extra}})
        with self.assertRaises(FormatError):
            fm.check_manifest({'world/x': dict(albedo='a', mask='m')})

    def test_pak_is_consistent(self):
        pak = Reader(self.build({'world/x/brick': {'albedo': 'a.dds', 'normal': 'n.dds', 'surface': 'concrete'}, 'world/x/wall': {'albedo': 'a.dds'}}))
        self.assertEqual(pak.end, len(pak.pak))
        self.assertEqual([r[16] for r in pak.rows].count(b'txtr'), 2)  # shared textures are written once
        by_guid = {r[0]: i for i, r in enumerate(pak.rows)}
        for i, row in enumerate(pak.rows):
            used = pak.guids(row)
            self.assertEqual(row[9], sum(g in by_guid for g in used) + 1)
            self.assertLess(max((by_guid[g] for g in used if g in by_guid), default=-1), i)  # used assets come first
            self.assertEqual(set(pak.dependents[row[10]:row[10] + row[12]]), {j for j, r in enumerate(pak.rows) if row[0] in pak.guids(r)})
            self.assertLessEqual(row[2] + 1, row[8])
        for place in pak.pointers:
            page, offset = struct.unpack('<2I', pak.at(*place, 8))
            self.assertLess(offset, pak.pages[page][2])
        for i, (_, _, total) in enumerate(pak.slabs):
            self.assertGreaterEqual(total, sum(p[2] for p in pak.pages if p[0] == i))

    def test_material_record(self):
        pak = Reader(self.build({'world/x/brick': {'albedo': 'a.dds', 'normal': 'n.dds', 'surface': 'concrete'}}))
        row = next(r for r in pak.rows if r[0] == fs.string_to_guid('material/world/x/brick_wldc.rpak'))
        head = pak.at(row[2], 0, 200)
        text = lambda at: pak.at(*struct.unpack_from('<2I', head, at), 40).split(b'\0')[0]  # noqa: E731
        self.assertEqual((text(24), text(32)), (b'world/x/brick', b'concrete'))
        self.assertEqual(struct.unpack_from('<5Q', head, 48), (*fm.DEPTH, fs.string_to_guid('material/world/x/brick_colpass_wldc.rpak')))
        self.assertEqual(struct.unpack_from('<2H', head, 114), (8, 8))
        self.assertEqual(head[158], 7)
        textures = struct.unpack('<6Q', pak.at(*struct.unpack_from('<2I', head, 96), 48))
        self.assertEqual(textures[2:], tuple(fm.SLOTS.values())[2:])
        constants, offset, size, _ = struct.unpack('<4I', pak.at(row[4], 0, 16))
        self.assertEqual((constants, offset, size), (row[4], 16, 592))
        uber = pak.at(constants, offset, size)
        self.assertEqual((struct.unpack_from('<6f', uber, 0), struct.unpack_from('<f', uber, 188)), ((1, 0, 0, 1, 0, 0), (0,)))

    def test_texture_record(self):
        pak = Reader(self.build({'world/x/brick': {'albedo': 'a.dds'}}))
        row = next(r for r in pak.rows if r[16] == b'txtr')
        kind, width, height = struct.unpack_from('<3H', pak.at(row[2], 0, 56), 8)
        size, mips = struct.unpack_from('<IB', pak.at(row[2], 0, 56), 20)
        self.assertEqual((kind, width, height, size, mips), (1, 8, 8, 32 + 3 * 16, 4))  # sRGB, mips padded to 16 bytes
        self.assertEqual(pak.at(row[4], 0, 8) + pak.at(row[4], 48, 8), b'\4' * 8 + b'\1' * 8)  # smallest first

    def test_streamed_mips(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'a.dds').write_bytes(dds(size=1024, mips=11))
            data, star = fm.build_pak({'world/x': {'albedo': 'a.dds'}}, Path(folder), 'mp_test', star='paks/Win64/mp_test.starpak')
        streams, = struct.unpack_from('<H', data, 72)
        self.assertEqual(data[128:128 + streams].rstrip(bytes(1)), rb'paks\Win64\mp_test.starpak')
        pak = Reader(data[:128] + data[128 + streams:])
        row = next(r for r in pak.rows if r[16] == b'txtr')
        head = pak.at(row[2], 0, 56)
        size, permanent, streamed, optional, flag, _, kind, packed = struct.unpack_from('<I6BH', head, 20)
        self.assertEqual((size, permanent, streamed, optional, flag, kind, packed), (524288 + 131072 + 32768, 8, 3, 0, 1, 4, 0))
        self.assertEqual(struct.unpack_from('<7H', head, 32), (127, 31, 7, 0, 0, 0, 0))
        self.assertEqual(row[6], 4096)  # largest streamed mip first
        self.assertEqual((star[4096], star[4096 + 524287], star[4096 + 524288], star[4096 + 524288 + 131072]), (1, 1, 2, 3))
        self.assertEqual(len(star), 4096 + size + 16 + 8)
        self.assertEqual(fm.streamed_mips([bytes(8192)]), 0)

    def test_shader_matches_the_pixel_shader(self):
        code = (fm.SHADERS / 'world_vs.dxil').read_bytes()
        self.assertEqual(code[:4], b'DXBC')
        chunks = [code[struct.unpack_from('<I', code, 32 + 4 * i)[0]:][:4] for i in range(struct.unpack_from('<I', code, 28)[0])]
        self.assertIn(b'DXIL', chunks)
        self.assertNotEqual(code[4:20], bytes(16))  # signed: retail clients refuse unsigned DXIL
        for name in (b'POSITION', b'CUBEMAP_ID', b'BINORMAL'):
            self.assertIn(name, code)

    def test_kinds(self):
        pak = Reader(self.build({'world/x/fence': {'albedo': 'a.dds', 'kind': 'masked', 'two_sided': True, 'alpha_test': 0.25},
                                 'world/x/glass': {'albedo': 'a.dds', 'kind': 'translucent', 'opacity': 0.5},
                                 'world/x/lamp': {'albedo': 'a.dds', 'kind': 'unlit', 'intensity': [8, 6, 3]}}))
        rows = {r[0]: r for r in pak.rows}
        self.assertEqual(len(rows), len(pak.rows))
        guid = lambda name: fs.string_to_guid(f'material/{name}_wldc.rpak')  # noqa: E731
        head = lambda name: pak.at(rows[guid(name)][2], 0, 200)  # noqa: E731
        constant = lambda name, at: struct.unpack_from('<f', pak.at(rows[guid(name)][4], 16, 592), at)[0]  # noqa: E731
        state = lambda name: pak.at(rows[struct.unpack_from('<Q', head(name), 8)[0]][2], 0, 64)  # noqa: E731
        # Masked: its own depth materials, which test the same alpha with the game's depth shaders.
        self.assertEqual([head(n)[132] for n in ('world/x/fence', 'world/x/fence_colpass', 'world/x/glass', 'world/x/lamp')], [0x90, 0x80, 0x02, 0])
        self.assertEqual(struct.unpack_from('<4Q', head('world/x/fence'), 48), tuple(guid(f'depth/world/x/fence_{n}') for n in fm.PASSES))
        for label in fm.PASSES:
            name = f'depth/world/x/fence_{label}'
            self.assertEqual(constant(name, 188), 0.25)
            self.assertEqual(struct.unpack_from('<Q', head(name), 88)[0], fm.MASKED_DEPTH[label][0])
            self.assertFalse(state(name)[38] & fm.NO_CULL)
        # Translucent: blended, no depth pass and no colour pass.
        self.assertEqual(struct.unpack_from('<5Q', head('world/x/glass'), 48), (0,) * 5)
        self.assertEqual(struct.unpack_from('<9I', state('world/x/glass')), (*fm.TRANSLUCENT_BLEND, 1))
        self.assertEqual(constant('world/x/glass', 144), 0.5)
        self.assertEqual([constant('world/x/lamp', 356 + 4 * i) for i in range(3)], [8, 6, 3])
        for name in ('unlit', 'glass', 'glow'):
            code = (fm.SHADERS / f'world_{name}_ps.dxil').read_bytes()
            self.assertEqual(code[:4], b'DXBC')
            self.assertNotEqual(code[4:20], bytes(16))

    def test_emissive_world_material_has_a_layer(self):
        manifest = {'world/x/sign': {'albedo': 'a.dds', 'emissive': 'e.dds', 'emissive_intensity': [4, 2, 1]}, 'world/x/wall': {'albedo': 'a.dds'}}
        self.assertEqual(fm.glow_layers(manifest), {'world/x/sign': 'world/x/sign_glow'})
        pak = Reader(self.build(manifest, {'a.dds': dds(), 'e.dds': dds()}))
        rows = {r[0]: r for r in pak.rows}
        self.assertNotIn(fs.string_to_guid('material/world/x/wall_glow_wldc.rpak'), rows)
        row = rows[fs.string_to_guid('material/world/x/sign_glow_wldc.rpak')]
        head = pak.at(row[2], 0, 200)
        self.assertEqual((head[132], struct.unpack_from('<5Q', head, 48)), (fm.TRANSLUCENT, (0,) * 5))  # blended, no depth or colour pass
        self.assertEqual(struct.unpack_from('<3f', pak.at(row[4], 16, 592), 356), (4, 2, 1))

    def test_model_kinds(self):
        entry = lambda **keys: {'model': True, 'albedo': 'a.dds', **keys}  # noqa: E731
        manifest = {'m/box': entry(), 'm/lamp': entry(emissive='e.dds', emissive_intensity=3), 'm/net': entry(kind='masked', two_sided=True),
                    'm/pane': entry(kind='translucent')}
        self.assertEqual(fm.glow_layers(manifest), {})  # model shaders have an emissive slot
        pak = Reader(self.build(manifest, {'a.dds': dds(), 'e.dds': dds()}))
        rows = {r[0]: r for r in pak.rows}
        guid = lambda name: fs.string_to_guid(f'material/{name}_rgdp.rpak')  # noqa: E731
        head = {n: pak.at(rows[guid(n)][2], 0, 200) for n in manifest}
        self.assertEqual([head[n][132] for n in manifest], [0x20, 0x20, 0xb0, 0x22])  # retail's flags
        self.assertEqual([struct.unpack_from('<Q', head[n], 88)[0] for n in manifest], [fm.MODEL_SETS[k][0] for k in ('opaque', 'emissive', 'masked', 'translucent')])
        self.assertEqual(struct.unpack_from('<3f', pak.at(rows[guid('m/lamp')][4], 16, 592), 372), (3, 3, 3))
        self.assertEqual(struct.unpack_from('<5Q', head['m/pane'], 48), (0,) * 5)
        self.assertTrue(all(g in rows for g in struct.unpack_from('<4Q', head['m/net'], 48)))  # depth materials of its own
        with self.assertRaises(FormatError):
            self.build({'m/x': entry(kind='unlit')})

    def test_materials_for_models_with_bones(self):
        pak = Reader(self.build({'m/post': {'model': 'animated', 'albedo': 'a.dds'}}))
        rows = {r[0]: r for r in pak.rows}
        for suffix in ('', '_colpass'):
            head = pak.at(rows[fs.string_to_guid(f'material/m/post{suffix}_sknp.rpak')][2], 0, 200)
            self.assertEqual((struct.unpack_from('<Q', head, 88)[0], head[158]), (fm.SKINNED_SHADERS, 4))
            self.assertEqual(struct.unpack_from('<4Q', head, 48), tuple(fm.SKINNED_DEPTH))
        for keys in ({'kind': 'masked'}, {'two_sided': True}, {'emissive': 'a.dds'}, {'model': 'jiggly'}):
            with self.assertRaises(FormatError):
                self.build({'m/x': {'model': 'animated', 'albedo': 'a.dds', **keys}})

    def test_minimap_with_materials(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'a.dds').write_bytes(dds())
            pak = Reader(fm.build_pak({'world/x': {'albedo': 'a.dds'}}, root, 'mp_test', minimap=Image.new('RGB', (64, 64)))[0])
        row = pak.rows[-1]
        self.assertEqual((row[0], row[16]), (fs.string_to_guid('ui_image/overviews/mp_test.rpak'), b'uiia'))
        self.assertEqual(struct.unpack('<2I', pak.at(row[4], 40, 8)), (row[4], 64))
        self.assertEqual(pak.at(row[4], 32, 8), struct.pack('<4H', 64, 64, 64, 64))

    def test_loading_screen(self):
        image = Image.new('RGB', (1920, 1080), (200, 30, 30))
        image.paste((20, 20, 220), (31, 0, 1920, 1080))
        pak = Reader(ls.build_pak(image, 'mp_test'))
        self.assertEqual(pak.end, len(pak.pak))
        self.assertEqual(pak.rows[0][0], fs.string_to_guid('ui_image/loadscreens/mp_test_widescreen.rpak'))
        page, table = struct.unpack('<2I', pak.at(*pak.pointers[0], 8))
        tiles = struct.unpack('<2170I', pak.at(page, table, 4 * 2170))
        self.assertTrue(all(t >> 24 == 0x40 for t in tiles))
        self.assertEqual(table + (tiles[-1] & 0xffffff) + 512, pak.pages[page][2])
        first = pak.at(page, table + (tiles[0] & 0xffffff), 512)
        self.assertEqual(first[0:8], first[8 * 4:8 * 4 + 8])
        self.assertNotEqual(first[0:8], first[8 * 21:8 * 21 + 8])  # block 21 is at x 7, y 0: it holds the overlapping column
        with self.assertRaises(FormatError):
            ls.build_pak(image.resize((8, 8)), 'mp_test')

    def test_errors(self):
        for manifest in ({'world/x': {}}, {'World/X': {'albedo': 'a.dds'}}, {'world/x': {'albedo': 'a.dds', 'glow': 'a.dds'}},
                         {'world/x': {'albedo': 'a.dds', 'kind': 'fog'}}, {'world/x': {'albedo': 'a.dds', 'opacity': 0.5}}):
            with self.assertRaises(FormatError):
                self.build(manifest)
        for data in (b'PNG', dds()[:140], dds(size=10), dds(b'RGBG')):
            with self.assertRaises(FormatError):
                self.build({'world/x': {'albedo': 'a.dds'}}, {'a.dds': data})

    @staticmethod
    def head(pak, name):
        reader = Reader(pak)
        row = next(r for r in reader.rows if r[0] == fs.string_to_guid(name))
        return reader.at(row[2], row[3], 208)

    def test_a_dome_can_stay_out_of_the_live_shadow(self):
        entry = {'albedo': 'a.dds', 'kind': 'unlit'}
        head = lambda more: self.head(self.build({'world/x': entry | more}), 'material/world/x_wldc.rpak')  # noqa: E731
        self.assertTrue(all(struct.unpack_from('<4Q', head({}), 48)))
        self.assertEqual([bool(v) for v in struct.unpack_from('<4Q', head({'shadows': False}), 48)], [False, True, False, False])
        for bad in ({'shadows': 0}, {'shadows': False, 'kind': 'translucent'}):
            with self.assertRaises(FormatError):
                self.build({'world/x': entry | bad})

    def test_linearised_normal_maps_are_reported(self):
        for value, said in ((128, False), (55, True)):
            block = 2 * (bytes([value, value]) + bytes(6))
            with mock.patch('sys.stderr', io.StringIO()) as err:
                self.build({'world/x': {'albedo': 'a.dds', 'normal': 'n.dds'}}, {'a.dds': dds(), 'n.dds': dds(b'BC5U', block=16)[:128] + 7 * block})
                self.assertEqual('--ignore-srgb' in err.getvalue(), said)
        self.assertEqual(fm.average([bytes([200, 60, 2]) + bytes(5) + bytes([60, 200, 7]) + bytes(5)]), [180, 255])

    def test_unlit_vertices_are_reported(self):
        lumps = self.lumps([b'world\\x'], 1)
        for flags, said in ((0x100200, False), (0x100600, False), (0x100400, True)):
            lumps[0x50] = bytes(22) + struct.pack('<HI', 0, flags)
            with tempfile.TemporaryDirectory() as folder, mock.patch('sys.stderr', io.StringIO()) as err:
                path = Path(folder) / 'materials.json'
                path.write_text('{"world/x": {"albedo": "a.dds"}}')
                (path.parent / 'a.dds').write_bytes(dds())
                fs.material_pak(path, 'mp_test', lumps)
                self.assertEqual('UnlitGeneric' in err.getvalue(), said)

    @staticmethod
    def lumps(names, drawn):
        """Meshes, material sorts, texture data and names of a map that draws the first DRAWN of NAMES."""
        at = [sum(len(n) + 1 for n in names[:i]) for i in range(len(names))]
        return {0x50: b''.join(bytes(22) + struct.pack('<HI', i, 0) for i in range(drawn)),
                0x52: b''.join(struct.pack('<H', i) + bytes(10) for i in range(len(names))),
                0x02: b''.join(struct.pack('<I', a) + bytes(12) for a in at),
                fs.SURFACE_NAMES: b''.join(n + b'\0' for n in names)}

    def test_map_needs_every_material_it_draws(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'materials.json'
            path.write_text('{"world/x": {"albedo": "a.dds"}}')
            (path.parent / 'a.dds').write_bytes(dds())
            self.assertTrue(fs.material_pak(path, 'mp_test', self.lumps([b'world\\x', b'WORLD\\X'], 2))[0])
            self.assertTrue(fs.material_pak(path, 'mp_test', self.lumps([b'world\\x', b'tools\\nodraw'], 1))[0])
            with self.assertRaises(FormatError):
                fs.material_pak(path, 'mp_test', self.lumps([b'world\\x', b'world\\y'], 2))


if __name__ == '__main__':
    unittest.main()
