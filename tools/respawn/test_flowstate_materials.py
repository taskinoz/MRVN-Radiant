"""Season 30 material pak tests on synthetic textures."""
import struct
import tempfile
import unittest
from pathlib import Path

import build_flowstate_map as fs
import flowstate_materials as fm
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
            return fm.build_pak(manifest, Path(folder), 'mp_test')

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

    def test_shader_matches_the_pixel_shader(self):
        code = fm.SHADER.read_bytes()
        self.assertEqual(code[:4], b'DXBC')
        chunks = [code[struct.unpack_from('<I', code, 32 + 4 * i)[0]:][:4] for i in range(struct.unpack_from('<I', code, 28)[0])]
        self.assertIn(b'DXIL', chunks)
        self.assertNotEqual(code[4:20], bytes(16))  # signed: retail clients refuse unsigned DXIL
        for name in (b'POSITION', b'CUBEMAP_ID', b'BINORMAL'):
            self.assertIn(name, code)

    def test_errors(self):
        for manifest in ({'world/x': {}}, {'World/X': {'albedo': 'a.dds'}}, {'world/x': {'albedo': 'a.dds', 'glow': 'a.dds'}}):
            with self.assertRaises(FormatError):
                self.build(manifest)
        for data in (b'PNG', dds()[:140], dds(size=10), dds(b'RGBG')):
            with self.assertRaises(FormatError):
                self.build({'world/x': {'albedo': 'a.dds'}}, {'a.dds': data})

    def test_map_needs_every_material(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'materials.json'
            path.write_text('{"world/x": {"albedo": "a.dds"}}')
            (path.parent / 'a.dds').write_bytes(dds())
            self.assertTrue(fs.material_pak(path, 'mp_test', {fs.SURFACE_NAMES: b'world\\x\0WORLD\\X\0'}))
            with self.assertRaises(FormatError):
                fs.material_pak(path, 'mp_test', {fs.SURFACE_NAMES: b'world\\x\0world\\y\0'})


if __name__ == '__main__':
    unittest.main()
