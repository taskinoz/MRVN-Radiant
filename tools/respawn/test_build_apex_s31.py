"""Offline S31 format checks. Set REMAP_EXE for the native compilation test."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import build_apex_s31 as s31
import build_flowstate_map as fs
from inspect_bsp import FormatError, HEADER_SIZE, inspect
from rpak_apex import ApexRPak


class Season31Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bsp = self.root / 'mp_fixture.bsp'

    def test_directory_and_rtl(self):
        header = bytearray(HEADER_SIZE)
        struct.pack_into('<4s2H2I', header, 0, b'rBSP', 54, 1, 30, 127)
        struct.pack_into('<II', header, 16 + 0x48 * 16, HEADER_SIZE, 0)
        struct.pack_into('<II', header, 16 + 0x69 * 16, HEADER_SIZE, 104)
        self.bsp.write_bytes(header)
        rtl = self.root / 'mp_fixture.bsp.0069.bsp_lump.client'
        for size in (None, 104, 95):
            if size:
                rtl.write_bytes(bytes(size))
            with self.assertRaises(FormatError):
                s31.validate_directory(inspect(self.bsp))
        rtl.write_bytes(bytes(96))
        report = inspect(self.bsp)
        s31.validate_directory(report)
        report['lumps'][0x69]['offset'] += 4
        with self.assertRaises(FormatError):
            s31.validate_directory(report)

    def test_props_and_scales(self):
        rows = {0x23: {'offset': 3000}}
        props = struct.pack('<I4sHHII20x', 1, b'prps', 0, 54, 3020, 20)
        lumps = {0x23: props, 0x2a: bytes(48), 0x2b: bytes(8)}
        s31.validate_records(rows, lumps)
        for i, data in [(0x23, props[:12] + bytes(4) + props[16:]),
                        (0x2a, bytes(32)), (0x2b, bytes(4)), (0x65, bytes(48))]:
            with self.assertRaises(FormatError):
                s31.validate_records(rows, {**lumps, i: data})

    def test_cube_v3_face_order(self):
        def mip(m, f):
            return bytes([f * 10 + m]) * max(4, 256 >> m) ** 2
        chain = b''.join(mip(m, f) for m in range(9) for f in range(6))
        [(kind, ver, guid, hdr, stored)] = s31.cube_assets('mp_fixture', [(chain, 0.5, 0)])
        self.assertEqual((kind, ver, len(hdr)), (b'cube', 3, 56))
        self.assertEqual(guid, fs.string_to_guid('cubemap/maps/mp_fixture/cubemap_0.rpak'))
        self.assertEqual(struct.unpack_from('<IHHfI', hdr, 28), (524448, 3, 9, 0.5, 87408))
        self.assertEqual(stored, fs.oodle_stored(b''.join(mip(m, f) for f in range(6) for m in range(9))))

    def test_wrap_lookup(self):
        path = 'maps/mp_fixture.bsp.0001.bsp_lump.client'
        file = self.root / 'fixture.rpak'
        file.write_bytes(fs.wrap_rpak([(path, b'plane')], r2_paths=True))
        pak = ApexRPak(file)
        [asset] = pak.assets
        self.assertEqual(asset['guid'], fs.string_to_guid(path))
        h = struct.unpack_from('<7I6H', pak.data, pak.address(asset['header'], 40))
        self.assertEqual(pak.string(h[:2]), 'r2/' + path)
        self.assertEqual(h[7:10], (len('r2/' + path.removesuffix('.client')), 3, 8))
        self.assertEqual(pak.span(pak.address(h[2:4]), h[6]), b'plane')

    @unittest.skipUnless(os.getenv('REMAP_EXE'), 'set REMAP_EXE to test the compiler')
    def test_native_writer(self):
        import apex_native_regression as fixture
        shaders = self.root / 'assets/shaders'
        shaders.mkdir(parents=True)
        (shaders / 'fixture.shader').write_text(fixture.TOOLS_SHADER)
        source = self.bsp.with_suffix('.map')
        source.write_text(fixture.fixture(False))
        for game in ('apexlegends', 'apexlegends_s31'):
            run = subprocess.run([os.environ['REMAP_EXE'], '-game', game, '-fs_basepath',
                                  str(self.root), '-bsp', str(source)], cwd=self.root,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(run.returncode, 0, run.stdout[-1500:])
            if game == 'apexlegends':
                control = fs.read_bsp(self.bsp)
        report = inspect(self.bsp)
        s31.validate_directory(report)
        lumps = {r['index']: Path(r['external_files'][0]['path']).read_bytes()
                 for r in report['lumps'] if r['length']}
        s31.validate_records(report['lumps'], lumps)
        self.assertNotIn(0x28, lumps)
        self.assertEqual(len(lumps[0x2a]), len(control[0x2a]) // 16 * 24)
        self.assertEqual(len(lumps[0x65]), len(control[0x65]) // 48 * 44)
        for i in (0x01, 0x03, 0x50, 0x52):
            self.assertEqual(lumps[i], control[i])
        for data in fs.entity_partitions(self.bsp, lumps).values():
            self.assertTrue(data.startswith(b'ENTITIES02 num_models='))
