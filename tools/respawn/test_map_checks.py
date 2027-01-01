"""Tests of check_map, compare_bsp, compare_images, capture_parity and preflight, on maps made here."""
import contextlib
import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

import capture_parity
import check_map
import compare_bsp
import compare_images
import preflight
from inspect_bsp import HEADER_SIZE

SKY = 4
FACES = ((0, 1, 1), (0, 1, -1), (1, 2, 1), (1, 2, -1), (2, 0, 1), (2, 0, -1))


def box(low, high, inward, skip=()):
    """Triangles of a box, clockwise seen from inside or outside."""
    out = []
    for face, (p, q, sign) in enumerate(FACES):
        if face in skip:
            continue
        axis = 3 - p - q
        corners = []
        for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
            point = [0, 0, 0]
            point[p], point[q], point[axis] = (low, high)[a][p], (low, high)[b][q], (low, high)[sign > 0][axis]
            corners.append(point)
        for t in ((0, 1, 2), (0, 2, 3)):
            t = [corners[i] for i in t]
            normal = np.cross(np.subtract(t[2], t[0]), np.subtract(t[1], t[0]))  # of a clockwise triangle
            out.append(t if (normal[axis] * sign > 0) != inward else t[::-1])
    return out


def archive(name):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as z:
        z.writestr(name, b'x')
    return data.getvalue()


def write_bsp(path, world, sky=(), entities='', cubemaps=1, pakfile=b'', light=None, version=37, command='x', props=b''):
    """A BSP with only the lumps the tools read."""
    points = np.array([p for t in (*world, *sky) for p in t], '<f4').reshape(-1, 3)
    count = len(points)
    lumps = {0: f'{{\n"classname" "worldspawn"\n"_q3map2_cmdline" "{command}"\n}}\n{entities}'.encode() + b'\0', 2: b'', 3: points.tobytes(),
             14: struct.pack('<6f2i', *(0,) * 6, 0, 2), 0x2A: bytes(16 * cubemaps), 0x28: pakfile, 0x23: props,
             72: b''.join(struct.pack('<I32x', i) for i in range(count)), 79: np.arange(count, dtype='<u2').tobytes()}
    first = 3 * len(world)
    lumps[2] = bytes(32) + struct.pack('<I', 0) + bytes(32) + struct.pack('<I', SKY)
    lumps[82] = struct.pack('<H6xI', 0, 0) + struct.pack('<H6xI', 1, 0)
    lumps[80] = b''.join(struct.pack('<IH16xHI', start, number, sort, 0) for start, number, sort in
                         ((0, len(world), 0), (first, len(sky), 1)))
    if light is not None:
        lumps[0x53] = struct.pack('<I2H', 1, 8, 8)
        lumps[0x62] = bytes((light, light, light, 128)) * 64 + bytes(256)
    header, body = bytearray(HEADER_SIZE), b''
    struct.pack_into('<4s3I', header, 0, b'rBSP', version, 30, 127)
    for index, data in lumps.items():
        body += bytes(-len(body) % 4)
        struct.pack_into('<4I', header, 16 + 16 * index, HEADER_SIZE + len(body), len(data), 0, 0)
        body += data
    Path(path).write_bytes(bytes(header) + body)
    return Path(path)


def entity(classname, **keys):
    return '{\n' + ''.join(f'"{k}" "{v}"\n' for k, v in {'classname': classname, **keys}.items()) + '}\n'


SPAWNS = ''.join(entity('info_spawnpoint_human', origin=f'{x} 0 1', teamnum=t) for x, t in ((-500, 2), (500, 3)))
GOOD = SPAWNS + entity('light_environment', pitch='-50', angles='50 0 0') + entity('sky_camera', origin='0 0 9000')
ROOM = box((-1000, -1000, 0), (1000, 1000, 500), True)


class MapChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def kinds(self, *args, level='mp_x', **options):
        return [p['check'] for p in check_map.check(write_bsp(self.folder / f'{level}.bsp', *args, **options))['problems']]

    def test_closed_room_is_clean(self):
        self.assertEqual(self.kinds(ROOM, entities=GOOD), [])

    def test_hole_in_the_shell_is_void_unless_sky_closes_it(self):
        ceiling = [t for t in ROOM if all(p[2] == 500 for p in t)]
        rest = [t for t in ROOM if t not in ceiling]
        self.assertEqual(len(ceiling), 2)
        self.assertEqual(self.kinds(rest, entities=GOOD), ['void'])
        self.assertEqual(self.kinds(rest, ceiling, entities=GOOD), [])

    def test_the_back_of_a_surface_does_not_close_a_map(self):
        self.assertIn('void', self.kinds(ROOM[:-4] + [t[::-1] for t in ROOM[-4:]], entities=GOOD))

    def test_spawn_inside_a_block_or_outside_the_limit(self):
        block = box((400, -100, -10), (600, 100, 300), False)
        self.assertEqual(self.kinds(ROOM + block, entities=GOOD), ['spawn'])
        self.assertEqual(self.kinds(ROOM, entities=GOOD + entity('info_spawnpoint_human', origin='20000 0 0')), ['spawn'])
        self.assertIn('spawn', self.kinds(ROOM, entities=entity('light_environment', pitch='-50')))

    def test_spawn_over_a_pit(self):
        high = entity('info_spawnpoint_human', origin='0 0 900')
        tall = box((-1000, -1000, 0), (1000, 1000, 1500), True)
        self.assertEqual(self.kinds(tall, entities=GOOD + high), ['spawn'])

    def test_sky_needs_its_camera_and_name(self):
        entities = SPAWNS + entity('light_environment', pitch='-50')
        self.assertEqual(self.kinds(ROOM[2:], ROOM[:2], entities=entities), ['sky'])
        self.assertEqual(self.kinds(ROOM[2:], ROOM[:2], entities=entities, version=29), ['sky', 'sky'])
        self.assertEqual(self.kinds(ROOM, entities=entities, version=29), [])  # no sky to see

    def test_sun_and_cubemaps(self):
        self.assertEqual(self.kinds(ROOM, entities=SPAWNS + entity('light_environment', angles='-60 45 0')), ['sun'])
        self.assertEqual(self.kinds(ROOM, entities=SPAWNS), ['sun'])
        self.assertEqual(self.kinds(ROOM, entities=GOOD, cubemaps=0), ['cubemap'])
        self.assertEqual(self.kinds(ROOM, entities=GOOD, pakfile=archive('materials/maps/mp_y/cubemaps.hdr.vtf')), ['cubemap'])
        self.assertEqual(self.kinds(ROOM, entities=GOOD, pakfile=archive('materials/maps/mp_x/cubemaps.hdr.vtf')), [])

    def test_partition_entities_count(self):
        (self.folder / 'mp_x_spawn.ent').write_text('ENTITIES01\n' + SPAWNS)
        (self.folder / 'mp_x_test_spawn.ent').write_text('ENTITIES01\n' + entity('info_spawnpoint_human', origin='90000 0 0'))
        self.assertEqual(self.kinds(ROOM, entities=entity('light_environment', pitch='-50')), [])

    def compare(self, old, new):
        return compare_bsp.compare(*(compare_bsp.read(write_bsp(self.folder / f'{n}/mp_x.bsp', ROOM, **options))
                                     for n, options in (('a', old), ('b', new)) if (self.folder / n).mkdir() is None))

    def test_command_line_and_lump_position_are_no_difference(self):
        props = lambda at: struct.pack('<I4s2H2I', 1, b'prps', 0, 12, at, 4) + b'data'  # noqa: E731
        report = self.compare(dict(entities=GOOD, command='C:/a', props=props(1)), dict(entities=GOOD, command='D:/longer', props=props(2)))
        self.assertTrue(report['identical'])
        self.assertEqual(report['not_alike'], [])

    def test_what_spoils_a_comparison(self):
        lamp = entity('light', origin='0 0 50')
        report = self.compare(dict(entities=GOOD + lamp + entity('env_fog_controller'), cubemaps=6, light=60), dict(entities=GOOD, light=120))
        text = '\n'.join(report['not_alike'])
        for part in ('env_fog_controller: 1 and 0', 'lights: 1 only in the old', 'cubemaps: 6 and 1', 'times the old mean'):
            self.assertIn(part, text)
        self.assertGreater(report['light']['ratio'], 3)  # sRGB: twice the byte is over four times the light

    def test_number_spelling_is_no_difference(self):
        self.assertEqual(compare_bsp.numbers('1.50 -0.0 a'), '1.5 -0 a')

    def test_level_rename_keeps_the_size(self):
        bsp = write_bsp(self.folder / 'mp_glitch.bsp', ROOM, pakfile=archive('materials/maps/mp_glitch/cubemaps.hdr.vtf'))
        level = capture_parity.level_name('mp_glitch', 1)
        files = capture_parity.map_files(bsp, 'mp_glitch', level)
        self.assertEqual(len(files[f'maps/{level}.bsp']), bsp.stat().st_size)
        (self.folder / f'{level}.bsp').write_bytes(files[f'maps/{level}.bsp'])
        data = compare_bsp.read(self.folder / f'{level}.bsp')
        self.assertEqual(data['cubemap_levels'], [level])
        names = {capture_parity.level_name('mp_rise', i) for i in range(3)}
        self.assertEqual((len(names), {len(n) for n in names}), (3, {7}))


class Pictures(unittest.TestCase):
    def setUp(self):
        y, x = np.mgrid[:270, :480]
        self.view = np.stack([60 + 50 * ((x // 60 + y // 45) % 2)] * 3, 2).astype(np.uint8)

    def warnings(self, values, reference=None):
        facts, warnings = compare_images.findings(Image.fromarray(values), reference and Image.fromarray(reference))
        return [w.split(':')[0] for w in warnings]

    def test_good_and_bad_pictures(self):
        self.assertEqual(self.warnings(self.view), [])
        broken = self.view.copy()
        broken[:60, :60] = (255, 0, 255)
        self.assertEqual(self.warnings(broken), ['missing'])
        self.assertEqual(self.warnings(np.zeros_like(self.view)), ['flat'])
        dark = self.view.copy()
        dark[:200] = 0
        self.assertEqual(self.warnings(dark), ['black'])

    def test_light_is_told_from_geometry(self):
        view, reference = Image.fromarray(self.view // 2), Image.fromarray(self.view)
        facts, warnings = compare_images.findings(view, reference)
        self.assertEqual(warnings, [])
        self.assertLess(facts['ratio'], 0.4)
        other = Image.fromarray(np.roll(self.view, (25, 30), (0, 1)))
        self.assertTrue(compare_images.findings(other, reference)[1][0].startswith('differs'))

    def test_stale_pixels(self):
        again = self.view.copy()
        again[:90, :120] = 250
        share, _ = compare_images.stale(Image.fromarray(self.view), Image.fromarray(again))
        self.assertGreater(share, compare_images.STALE)
        grain = np.clip(self.view.astype(int) + 20, 0, 255).astype(np.uint8)
        self.assertEqual(compare_images.stale(Image.fromarray(self.view), Image.fromarray(grain))[0], 0)

    def test_sheet_and_exit_code(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            path = Path(folder) / 'a.png'
            Image.fromarray(self.view).save(path)
            self.assertEqual(compare_images.main(['--row', 'a', str(path), '--row', 'b', str(path), '--output', folder + '/sheet.png']), 0)
            self.assertTrue((Path(folder) / 'sheet.png').is_file())


class Preflight(unittest.TestCase):
    def test_links(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder) / 'a.md', Path(folder) / 'b.md'
            a.write_text('# One `two`\n# Same\n# Same\n[x](b.md#there) [y](#one-two) [z](#same-1) [w](https://x.y)\n')
            b.write_text('# There\n[x](a.md#gone) [y](c.md) `[no](link.md)`\n')
            self.assertEqual(preflight.broken_links([a, b]), ['b.md -> a.md#gone: no such heading', 'b.md -> c.md: no such file'])

    def test_unknown_scripts(self):
        self.assertEqual(preflight.unknown_scripts('run `python x/real.py --a` or `gone.py`, not `test_*.py`', {'real.py'}), ['gone.py'])


if __name__ == '__main__':
    unittest.main()
