"""v47 validator tests with synthetic lumps, without proprietary assets."""
from pathlib import Path
import struct
import tempfile
import unittest

try:
    import numpy as np
except ImportError:
    np = None

if np is not None:
    import apex_records
    from validate_records import validate


def rows(index, *values):
    """Records of lump INDEX with the named fields set and the rest zero."""
    out = np.zeros(len(values), np.dtype(apex_records.RECORDS[index]))
    for row, fields in zip(out, values):
        for name, value in fields.items():
            row[name] = value
    return out


def node(children=0, first=0, own=0, start=0):
    return {'mins': (0, 0, 0), 'maxs': (64, 64, 64), 'a': children | first << 8, 'b': own | start << 8}


def fixture():
    """A one-triangle world with a prop, a sun that moves with a brush model, and one probe."""
    props = (struct.pack('<I', 1) + b'mdl/a.rmdl'.ljust(128, b'\0') + struct.pack('<3I', 1, 1, 1) +
             struct.pack('<7fH2BHh28x', 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0) + struct.pack('<I', 0))
    bounds = {'mins': (0, 0, 0), 'maxs': (64, 64, 64)}
    light = {'type': 2, 'normal': (0, 0, -1), 'origin': (8, 8, 8)}
    inside_out = ((1,) * 4 + (-1,) * 4) * 3  # boxes of unused child slots
    return {
        0x00: b'{\n"classname" "worldspawn"\n}\n\0',
        0x01: rows(0x01, {'plane': (0, 0, 1, 0)}),
        0x02: rows(0x02, {'size': (64, 64)}),
        0x03: rows(0x03, {}, {'p': (64, 0, 0)}, {'p': (0, 64, 0)}),
        0x04: rows(0x04, {'refs': 1, 'nodes': 1}),
        0x05: rows(0x05, {'end': (3, 2, 1), 'dir': (0, 0, -1)}),
        0x0E: rows(0x0E, {'meshes': 1}, {'mesh': 1, 'node': 3}, {'mesh': 1}),
        0x0F: b'WORLD\\A\0',
        0x10: rows(0x10, {'mask': 0xEB1280}),
        0x11: rows(0x11, {}),
        # Two nodes that share a third, and the brush model's own.
        0x12: rows(0x12, *({'bounds': inside_out, 'meta': meta} for meta in
                          ((1 << 8, 2 << 8, 0x00, 0x11), (2 << 8, 0, 0x40, 0x11), (0, 0, 0x14, 0x11), (0, 0, 0x14, 0x11)))),
        0x13: rows(0x13, {}),
        0x1E: rows(0x1E, {'n': (0, 0, 1)}),
        0x23: props,
        0x25: rows(0x25, {'total': 2}),
        0x26: rows(0x26, {'total': 2}),
        0x27: rows(0x27, {}, {}, {}),
        0x2A: rows(0x2A, {}),
        0x36: rows(0x36, {'type': 5}, light),
        0x37: rows(0x37, {'view': ((1, 0, 0, -8), (0, 1, 0, -8), (0, 0, 1, -8)), 'origin': (8, 8, 8),
                          'direction': (0, 0, -1), 'model': 1, 'light': 1}),
        0x48: rows(0x48, {}, {'p': 1}, {'p': 2}),
        0x4F: rows(0x4F, {}, {'i': 1}, {'i': 2}),
        0x50: rows(0x50, {'triangles': 1}),
        0x51: rows(0x51, {'radius': 64}),
        0x52: rows(0x52, {}),
        0x53: rows(0x53, {'type': 1, 'w': 2, 'h': 2}),
        0x62: b'\0' * 32,
        0x63: rows(0x63, node(2, 1), node(own=1), node(own=1, start=1)),
        0x64: rows(0x64, {}, {'ref': 64}),
        0x65: rows(0x65, {'light': (0xFFFF,) * 4}),
        0x66: rows(0x66, {}),
        0x67: rows(0x67, {'tag': 3, 'value': 1}),
        0x68: rows(0x68, {}),
        0x69: b'\0' * 26,
        0x77: rows(0x77, node(2, 1), node(own=1), node(own=1, start=1)),
        0x78: rows(0x78, {}, {'ref': 64}),
        0x79: rows(0x79, bounds, bounds),
        0x7A: rows(0x7A, {}),
        0x7B: rows(0x7B, {'n': (1, 1, 1, 64, 1), 'sun': (0, 0, -1), 'models': 2}),
        0x7C: rows(0x7C, {}, {'p': (64, 0, 0)}, {'p': (0, 64, 0)}),
        0x7E: rows(0x7E, {}, {'i': 1}, {'i': 2}),
        0x7F: rows(0x7F, {'triangles': 1, 'type': 1, 'sort': 0xFFFF}),
    }


def write(path, lumps, revision=30, versions=()):
    header, body = [(0, 0, 0, 0)] * 128, b''
    for index, data in sorted(lumps.items()):
        data = data if isinstance(data, bytes) else data.tobytes()
        offset = apex_records.HEADER + len(body)
        if index == 0x23 and data:
            data = struct.pack('<I4s3I', 1, b'prps', 0, offset + 20, len(data)) + data
        header[index] = offset, len(data), dict(versions).get(index, 0), 0
        body += data + b'\0' * (-len(data) % 4)
    path.write_bytes(b'rBSP' + struct.pack('<3I', 47, revision, 127) +
                     b''.join(struct.pack('<4I', *entry) for entry in header) + body)


@unittest.skipIf(np is None, 'numpy is not installed')
class ApexRecordTests(unittest.TestCase):
    def report(self, lumps, **header):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'mp_test.bsp'
            write(path, lumps, **header)
            return validate(path)

    def assertReported(self, text, change, kind='issues'):
        lumps = fixture()
        change(lumps)
        messages = [issue['message'] for issue in self.report(lumps)[kind]]
        self.assertTrue(any(text in message for message in messages), f'{text!r} not in {messages}')

    def test_sound_map_has_no_issues(self):
        report = self.report(fixture())
        self.assertEqual((report['issues'], report['warnings'], report['unchecked']), ([], [], []))
        self.assertEqual(report['counts']['80'], 1)

    def test_every_reference_field_is_bounded(self):
        fields = {0x02: ['name'], 0x04: ['model', 'ref', 'refs', 'node', 'nodes'], 0x05: ['begin', 'end'],
                  0x0E: ['mesh', 'meshes', 'node', 'leaf', 'vertex'], 0x11: ['mask', 'name'], 0x12: ['meta'],
                  0x25: ['total'], 0x26: ['total'], 0x37: ['model', 'light'], 0x48: ['p', 'n'], 0x4F: ['i'],
                  0x50: ['index', 'triangles', 'sort'], 0x52: ['texture', 'vertex'], 0x63: ['a', 'b'], 0x64: ['ref'],
                  0x66: ['probe'], 0x67: ['tag'], 0x68: ['probe'], 0x77: ['a', 'b'], 0x78: ['ref'], 0x7A: ['light'],
                  0x7B: ['n'], 0x7E: ['i'], 0x7F: ['vertex', 'triangles', 'type']}
        for index, names in fields.items():
            for name in names:
                with self.subTest(lump=hex(index), field=name):
                    lumps = fixture()
                    kind = lumps[index].dtype[name].base
                    lumps[index][name][0] = np.iinfo(kind).max
                    self.assertTrue(self.report(lumps)['issues'])

    def test_floats_must_be_finite(self):
        for index, name in ((0x01, 'plane'), (0x03, 'p'), (0x36, 'intensity'), (0x51, 'centre'), (0x63, 'mins'), (0x7C, 'p')):
            with self.subTest(lump=hex(index)):
                self.assertReported('is not finite', lambda l: l[index][name].__setitem__(0, float('inf')))
        self.assertReported('not a number', lambda l: l[0x77]['mins'].__setitem__(0, float('nan')))

    def test_shared_collision_node_passes_and_a_cycle_does_not(self):
        self.assertReported('its own descendant', lambda l: l[0x12]['meta'].__setitem__((2, 2), 0x10))

    def test_unused_child_slots_are_inside_out(self):
        self.assertReported('a ray can enter', lambda l: l[0x12]['bounds'].__setitem__(2, 0), 'warnings')

    def test_contents_follow_retail(self):
        self.assertReported('solid bit', lambda l: l[0x10]['mask'].__setitem__(0, 1), 'warnings')

        def hide(l):
            l[0x10] = rows(0x10, {'mask': 0xEB1280}, {'mask': 0x20})
            l[0x12]['meta'][0, 0] |= 1
        self.assertReported('hides contents of its children', hide, 'warnings')

        def hide_triangle(l):
            hide(l)
            l[0x12]['meta'][:3, 0] |= 1
        self.assertReported('hides contents of its triangles', hide_triangle, 'warnings')

    def test_cyclic(self):
        def edges(*pairs):
            return apex_records.cyclic(*(np.array(side) for side in zip(*pairs)))
        self.assertFalse(edges((0, 1), (0, 2), (1, 3), (2, 3), (3, 4)))
        self.assertTrue(edges((0, 1), (1, 2), (2, 3), (3, 1)))
        self.assertTrue(edges((0, 0)))

    def test_totals_count_the_subtree(self):
        self.assertReported('total differs', lambda l: l[0x25]['total'].__setitem__(0, 1))

    def test_references_below_a_node_are_one_run(self):
        def swap(l):
            l[0x77]['b'][0] = 1 << 8  # the node's own run starts at 1, its children's at 0
        self.assertReported('not one run', swap)

    def test_node_must_enclose_its_references(self):
        self.assertReported('does not enclose', lambda l: l[0x79]['maxs'].__setitem__(1, 80))

    def test_level_info(self):
        def level(name, value):
            return lambda l: l[0x7B][name].__setitem__(0, value)
        self.assertReported('hold meshes or collision', level('models', 3), 'warnings')
        self.assertReported('multiple of 64', level('n', (1, 1, 1, 1, 1)))
        self.assertReported('game lump holds', level('n', (1, 1, 1, 64, 2)))
        self.assertReported('not ordered', level('n', (1, 0, 1, 64, 1)))

    def test_object_reference_in_the_gap_before_the_props(self):
        self.assertReported('neither a world mesh nor a prop', lambda l: l[0x78]['ref'].__setitem__(1, 1))

    def test_parented_light(self):
        self.assertReported('not a rotation', lambda l: l[0x37]['view'].__setitem__((0, 0, 0), 2))
        self.assertReported('not at the light', lambda l: l[0x37]['origin'].__setitem__(0, (9, 8, 8)))
        self.assertReported('direction differs', lambda l: l[0x37]['direction'].__setitem__(0, (0, 0, 1)))

    def test_lightmap_sizes(self):
        self.assertReported('texels', lambda l: l.update({0x62: b'\0' * 24}))
        self.assertReported('flag 8', lambda l: l.update({0x61: b'\0' * 8}))
        lumps = fixture()
        lumps[0x61] = b'\0' * 8
        lumps[0x53]['compressed'] = 8
        self.assertEqual(self.report(lumps)['issues'], [])

    def test_static_props(self):
        def cut(l):
            l[0x23] = l[0x23][:-8]
        self.assertReported('run past the lump', cut)
        self.assertReported('scale is not positive', lambda l: l.update({0x23: l[0x23].replace(struct.pack('<f', 1), bytes(4))}))

    def test_unknown_layouts_are_not_passed_over(self):
        messages = [i['message'] for i in self.report(fixture(), versions=((0x52, 1),))['issues']]
        self.assertIn('unsupported lump version 1', messages)
        self.assertTrue(any('map revision 29' in i['message'] for i in self.report(fixture(), revision=29)['issues']))
        self.assertReported('complete 12-byte records', lambda l: l.update({0x03: l[0x03].tobytes() + b'\0' * 4}))
        lumps = fixture()
        lumps[0x2B] = b'\0' * 28
        self.assertEqual(self.report(lumps)['unchecked'], [0x2B])

    def test_entity_partition_header_repeats_the_model_count(self):
        with tempfile.TemporaryDirectory() as temp:
            path, lumps = Path(temp) / 'mp_test.bsp', fixture()
            lumps[0x18] = b'01* env\0'
            write(path, lumps)
            entities = Path(temp) / 'mp_test_env.ent'
            entities.write_bytes(b'ENTITIES02 num_models=2\n{\n"classname" "light"\n}\n\0')
            self.assertEqual(validate(path)['issues'], [])
            entities.write_bytes(b'ENTITIES02 num_models=3\n{\n"classname" "light"\n}\n\0')
            self.assertIn('num_models=2', validate(path)['issues'][0]['message'])


if __name__ == '__main__':
    unittest.main()
