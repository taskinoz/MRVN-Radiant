"""R5Flowstate map packaging tests on a synthetic BSP."""
import io
import json
import struct
import tempfile
import unittest
import zipfile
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

    def test_static_lights_move_into_the_harmonics(self):
        def light(kind, flags, origin, colour):
            record = bytearray(112)
            struct.pack_into('<6f', record, 0, *origin, *colour)
            struct.pack_into('<i', record, 0x34, kind)
            struct.pack_into('<7fi', record, 0x3c, 1, 0, 1, 400, 1, 0, 0, flags)  # no falloff inside 400 units
            return bytes(record)
        lights = light(5, 0, (0, 0, 0), (1, 1, 1)) + light(3, 0x18, (0, 0, 0), (1, 1, 1)) \
            + light(1, 0x4, (100, 0, 0), (0.8, 0.4, 0)) + light(1, 0xc, (0, 0, 50), (1, 1, 1))
        probe = struct.pack('<12h4h4B4HI', 0, 0, 0, 819, *[0] * 12, 255, 255, 0, 0, 1, 2, 0xffff, 0xffff, 0)
        reference = struct.pack('<3fIhH', 0, 0, 0, 0, 0, 0)
        values = struct.unpack('<16h4B4H', fs.season30_probes(probe, reference, lights))
        self.assertEqual(values[:12], (3277, 0, 0, 2457, 1638, 0, 0, 819, 0, 0, 0, 0))
        self.assertEqual(values[16:], (255, 0, 0, 0, 2, 0xffff, 0xffff, 0xffff))  # the realtime light stays linked

    def test_cubemaps_become_cube_assets(self):
        def block(value):  # mode 11, both endpoints the same 10-bit value
            word = 3
            for k in range(6):
                word |= value << 5 + 10 * k
            return word.to_bytes(16, 'little')
        frames = 2
        head = bytearray(116)
        head += struct.pack('<I2f', 8, 2.5, 1000)
        struct.pack_into('<4s3I2HIH', head, 0, b'VTF\0', 7, 5, 104, 256, 256, 0, frames)
        head[56] = 9
        struct.pack_into('<I', head, 68, 2)
        struct.pack_into('<4sI4sI', head, 80, b'0\0\0\0', 128, b'CMA\0', 116)
        body = b''
        for mip in range(8, -1, -1):
            for frame in range(frames):
                body += block(100 * (frame + 1)) * (6 * (max(256 >> mip, 4) // 4) ** 2)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('materials/maps/x/cubemaps.hdr.vtf', bytes(head) + body)
        cubes = fs.cubemaps(archive.getvalue())
        self.assertEqual([len(d) for d, _, _ in cubes], [524448, 524448])
        self.assertEqual(cubes[1][0][:16], block(200))
        want = struct.unpack('<e', struct.pack('<H', ((100 << 16) + 0x8000 >> 10) * 31 >> 6))[0]
        self.assertAlmostEqual(cubes[0][1], want, places=4)
        assets, star = fs.cube_assets('mp_x', cubes)
        guid, header, at = assets[1]
        self.assertEqual(guid, fs.string_to_guid('cubemap/maps/mp_x/cubemap_1.rpak'))
        self.assertEqual(struct.unpack_from('<16x2H4I', header), (256, 256, 1, 528384, 524448, 3))
        self.assertEqual((len(header), at), (40, 4096 + 528384))
        stored = star[at:at + 524448 + 6]
        self.assertEqual(stored[:2] + stored[0x40002:0x40004], b'\xcc\x06\x4c\x06')
        self.assertEqual(struct.unpack_from('<Q', star, len(star) - 8)[0], 2)
        pak = fs.wrap_rpak([('maps/a.bsp', b'x')], 0, assets, 'paks/Win64/mp_x.starpak')
        self.assertIn(b'paks\\Win64\\mp_x.starpak\0', pak[128:160])
        lumps, _ = fs.client_lumps({0x28: archive.getvalue(), 0x2a: bytes(32)})
        self.assertEqual(struct.unpack('<2f', lumps[0x2b]), (2.5, 1000))

    def test_client_header(self):
        header = fs.client_header({0: 5, 2: 8})
        self.assertEqual(len(header), 2064)
        self.assertEqual(struct.unpack_from('<4s2H2I', header), (b'rBSP', 52, 1, 30, 127))
        self.assertEqual(struct.unpack_from('<4I', header, 16), (2064, 5, 0, 0))
        self.assertEqual(struct.unpack_from('<4I', header, 16 + 32), (2072, 8, 0, 0))

    def test_client_wrap_checks_names_lengths_and_lifetime(self):
        perm, temp = fs.client_paks('mp_check', {0: b'world', fs.RTL: bytes(13)}, {})
        fs.validate_client_files('mp_check', perm, temp, {})
        for other in (temp[:-1], temp + temp, [(temp[0][0], b'bad')] + temp[1:]):
            with self.assertRaises(FormatError):
                fs.validate_client_files('mp_check', perm, other, {})
        with self.assertRaises(FormatError):
            fs.validate_client_files('mp_check', perm + temp, [], {})
        with self.assertRaises(FormatError):
            fs.validate_client_files('mp_other', perm, temp, {})

    def test_server_bsp_preserves_payloads_and_aligns_repacked_lumps(self):
        # Odd sizes force every following directory offset to move.
        payloads = {i: bytes([i]) * (i % 7 + 1) for i in range(128)}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'map.bsp'
            old_base = 2064 + sum(len(payloads[i]) for i in range(0x23))
            props = b'prop payload'
            payloads[0x23] = struct.pack('<I4sHHII', 1, b'prps', 0, 47, old_base + 20, len(props)) + props
            path.write_bytes(bsp_bytes(payloads))
            packed = fs.server_bsp(path)
            self.assertEqual(packed[:16], path.read_bytes()[:16])
            for i in range(128):
                at, size, version, fourcc = struct.unpack_from('<4I', packed, 16 + 16 * i)
                if i in fs.SERVER:
                    self.assertEqual(at % 4, 0)
                    if i == 0x23:
                        self.assertNotEqual(at, old_base)
                        self.assertEqual(struct.unpack_from('<I', packed, at + 12)[0], at + 20)
                        self.assertEqual(packed[at + 20:at + size], props)
                    else:
                        self.assertEqual(packed[at:at + size], payloads[i])
                else:
                    self.assertEqual((at, size), (0, 0))
                self.assertEqual((version, fourcc), (0, 0))
            # A stale inner offset must be rejected before the BSP is packaged.
            broken = bytearray(path.read_bytes())
            struct.pack_into('<I', broken, old_base + 12, old_base - 1)
            path.write_bytes(broken)
            with self.assertRaises(FormatError):
                fs.server_bsp(path)
            path.write_bytes(bsp_bytes({}, version=37))
            with self.assertRaises(FormatError):
                fs.server_bsp(path)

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
            report = fs.build_mod(bsp, 'Me.Map', 'box', root / 'out', version='2.1.3',
                                  description='Practice yard', dependencies=['Me-Core-1.0.0'])
            self.assertEqual((report['level'], report['playlist']), ('mp_me_map__box', 'me_map'))
            mod = root / 'out/Me-Map'
            manifest = json.loads((mod / 'manifest.json').read_text())
            self.assertEqual(manifest['version_number'], '2.1.3')
            self.assertIn('"2.1.3"', (mod / 'mod.vdf').read_text())
            self.assertEqual(manifest['description'], 'Practice yard')
            self.assertEqual(manifest['dependencies'], ['Me-Core-1.0.0'])
            permanent = unwrap((mod / 'paks/Win64/mp_me_map__box_client_perm.rpak').read_bytes())
            temporary = unwrap((mod / 'paks/Win64/mp_me_map__box_client_temp.rpak').read_bytes())
            self.assertEqual(sorted(permanent), ['maps\\mp_me_map__box.bsp', 'maps\\mp_me_map__box.bsp.0050.bsp_lump.client'])
            self.assertEqual(sorted(temporary), ['maps\\mp_me_map__box.bsp.0000.bsp_lump.client',
                                                 'maps\\mp_me_map__box.bsp.0018.bsp_lump.client', 'maps\\mp_me_map__box_env.ent'])
            self.assertEqual((mod / 'maps/navmesh/mp_me_map__box_small.nm').read_bytes(), b'nav')
            self.assertIn('"mp_me_map__box"', (mod / 'mod.vdf').read_text())
            self.assertIn('"LocalizationOverrides"\n\t{\n\t\t"mp_me_map__box"\t"1"\n\t}',
                          (mod / 'mod.vdf').read_text())
            for bad in (('NoDot', 'box'), ('Me.Map', 'Box'), ('Me."x', 'box')):
                with self.assertRaises(FormatError):
                    fs.build_mod(bsp, *bad, root / 'b')

    def test_minimap_uses_mod_level(self):
        from unittest.mock import patch
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bsp = root / 'box.bsp'
            bsp.write_bytes(bsp_bytes({0: b'{}\0'}))
            manifest = root / 'materials.json'
            manifest.write_text('{}')
            with self.assertRaisesRegex(FormatError, 'manifest'):
                fs.build_mod(bsp, 'Me.Map', 'box', root / 'a', minimap=True)
            with patch('build_minimap.minimap', return_value=(Image.new('RGB', (32, 32)), (-2048, 2048, 4096), [])):
                fs.build_mod(bsp, 'Me.Map', 'box', root / 'out', materials=manifest, minimap=True)
            mod = root / 'out/Me-Map'
            permanent = unwrap((mod / 'paks/Win64/mp_me_map__box_client_perm.rpak').read_bytes())
            text = permanent[r'resource\overviews\mp_me_map__box.txt'].decode()
            self.assertIn(r'minimap overviews\mp_me_map__box', text)
            self.assertIn('scale 1\n', text)
            self.assertRegex((mod / 'playlists_r5_patch.txt').read_text(), r'disable_minimap\s+0')

    def test_other_bsps_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'x.bsp'
            path.write_bytes(bsp_bytes({}, 37))
            with self.assertRaises(FormatError):
                fs.read_bsp(path)


if __name__ == '__main__':
    unittest.main()
