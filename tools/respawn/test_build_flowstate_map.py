"""R5Flowstate map packaging tests on a synthetic BSP."""
import struct
import tempfile
import unittest
from pathlib import Path

import build_flowstate_map as fs
from inspect_bsp import FormatError


def bsp_bytes(lumps, version=47):
    at, table, body = 16 + 16 * 128, b'', b''
    for i in range(128):
        data = lumps.get(i, b'')
        table += struct.pack('<4I', at + len(body) if data else 0, len(data), 0, 0)
        body += data
    return struct.pack('<4s3I', b'rBSP', version, 30, 127) + table + body


def unwrap(pak):
    """{path: bytes} of a wrap pak, read by following its records."""
    slabs, pages = struct.unpack_from('<2H', pak, 76)
    pointers, assets = struct.unpack_from('<2I', pak, 84)
    table = 128 + 16 * slabs
    sizes = [struct.unpack_from('<3I', pak, table + 12 * i) for i in range(pages)]
    rows = table + 12 * pages + 8 * pointers
    at, starts = rows + 80 * assets, []
    for _, align, size in sizes:
        starts.append(at)
        at += size
    assert at == len(pak) == struct.unpack_from('<Q', pak, 24)[0]
    found = {}
    for i in range(assets):
        guid, _, page, offset = struct.unpack_from('<2Q2I', pak, rows + 80 * i)
        name_page, name_at, data_page, data_at, low, size, _, length = struct.unpack_from('<7IH', pak, starts[page] + offset)
        name = pak[starts[name_page] + name_at:][:length]
        assert name.endswith(b'\0') and guid == fs.string_to_guid(name[:-1].decode()) and low == guid & 0xffffffff
        found[name[:-1].decode()] = pak[starts[data_page] + data_at:][:size]
    return found


class FlowstateMapTests(unittest.TestCase):
    def test_guid_of_known_assets(self):
        path = 'maps/mp_cafefps_devbox__devbox.bsp.0000.bsp_lump.client'  # Flowstate's DevBox mod
        self.assertEqual(fs.string_to_guid(path), 0xc38651ce6db46733)
        self.assertEqual(fs.string_to_guid(path.upper().replace('/', '\\')), 0xc38651ce6db46733)

    def test_wrap_pak_round_trip_and_page_limit(self):
        files = [('maps/a.bsp', b'x' * 5), ('maps/a_env.ent', b'y' * 70000), ('maps/b.bsp', b'z' * 65000), ('maps/c.bsp', b'w' * 3000)]
        found = unwrap(fs.wrap_rpak(files))
        self.assertEqual(found, {p.replace('/', '\\'): d for p, d in files})
        self.assertEqual(unwrap(fs.wrap_rpak([])), {})
        with self.assertRaises(FormatError):
            fs.wrap_rpak([('maps/empty', b'')])

    def test_client_lumps(self):
        node = struct.pack('<3fI3fI', 1, 2, 3, 0x40000102, 4, 5, 6, 0xc0000307)
        probes = bytes(range(48)) + bytes(range(100, 148))
        lumps, lengths = fs.client_lumps({0x77: node, 0x65: probes, 0x69: bytes(130), 0x28: b'zip', 0x50: b'mesh'})
        self.assertEqual(struct.unpack_from('<I', lumps[0x77], 12)[0], 0x102)
        self.assertEqual(struct.unpack_from('<I', lumps[0x77], 28)[0], 0x307)
        self.assertEqual(lumps[0x65], bytes(range(44)) + bytes(range(100, 144)))
        self.assertEqual((len(lumps[0x69]), lengths[0x69]), (120, 130))
        self.assertNotIn(0x28, lumps)
        self.assertEqual(lumps[0x50], b'mesh')
        for bad in ({0x77: b'x'}, {0x65: b'x'}, {0x69: b'x'}):
            with self.assertRaises(FormatError):
                fs.client_lumps(bad)

    def test_client_header(self):
        header = fs.client_header({0: 5, 2: 8})
        self.assertEqual(len(header), 2064)
        self.assertEqual(struct.unpack_from('<4s2H2I', header), (b'rBSP', 52, 1, 30, 127))
        self.assertEqual(struct.unpack_from('<4I', header, 16), (2064, 5, 0, 0))
        self.assertEqual(struct.unpack_from('<4I', header, 16 + 32), (2072, 8, 0, 0))

    def test_mod_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bsp = root / 'box.bsp'
            bsp.write_bytes(bsp_bytes({0: b'{}\0', 0x18: b'01* env\0', 0x50: b'mesh'}))
            with self.assertRaises(FormatError):  # box_env.ent is missing
                fs.build_mod(bsp, 'Me.Map', 'box', root / 'a')
            (root / 'box_env.ent').write_bytes(b'ENTITIES02 num_models=1\n\0')
            (root / 'navmesh').mkdir()
            (root / 'navmesh/box_small.nm').write_bytes(b'nav')
            report = fs.build_mod(bsp, 'Me.Map', 'box', root / 'out')
            self.assertEqual((report['level'], report['playlist']), ('mp_me_map__box', 'me_map'))
            mod = root / 'out/Me-Map'
            permanent = unwrap((mod / 'paks/Win64/mp_me_map__box_client_perm.rpak').read_bytes())
            temporary = unwrap((mod / 'paks/Win64/mp_me_map__box_client_temp.rpak').read_bytes())
            self.assertEqual(sorted(permanent), ['maps\\mp_me_map__box.bsp', 'maps\\mp_me_map__box.bsp.0050.bsp_lump.client'])
            self.assertEqual(sorted(temporary), ['maps\\mp_me_map__box.bsp.0000.bsp_lump.client',
                                                 'maps\\mp_me_map__box.bsp.0018.bsp_lump.client', 'maps\\mp_me_map__box_env.ent'])
            self.assertEqual((mod / 'maps/navmesh/mp_me_map__box_small.nm').read_bytes(), b'nav')
            self.assertIn('"mp_me_map__box"', (mod / 'mod.vdf').read_text())
            for bad in (('NoDot', 'box'), ('Me.Map', 'Box'), ('Me."x', 'box')):
                with self.assertRaises(FormatError):
                    fs.build_mod(bsp, *bad, root / 'b')

    def test_other_bsps_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'x.bsp'
            path.write_bytes(bsp_bytes({}, 37))
            with self.assertRaises(FormatError):
                fs.read_bsp(path)


if __name__ == '__main__':
    unittest.main()
