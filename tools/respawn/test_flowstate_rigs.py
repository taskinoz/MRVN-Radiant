"""Rig and sequence conversion on synthetic data."""
import struct
import tempfile
import unittest
from pathlib import Path

import build_flowstate_map as fs
import flowstate_materials as fm
import flowstate_rigs as fr
from flowstate_props import IDENTITY, S3Model
from inspect_bsp import FormatError
from test_flowstate_materials import Reader

FRAMES = bytes((0x01, 0x0a)) + struct.pack('<2H', 4 | 0x2000, 7) + struct.pack('<3H', 6, 8, 9)  # bones 0 and 2 move


class Data:
    def __init__(self, size):
        self.data = bytearray(size)

    def put(self, fmt, at, *values):
        struct.pack_into('<' + fmt, self.data, at, *values)

    def add(self, data):
        self.data += bytes(-len(self.data) % 4)
        self.data += data
        return len(self.data) - len(data)


def sequence(name='c:/x/Bend.rseq', weights=(1, 1, 1), width=1, section=0, count=10, movement=0):
    d = Data(200)
    d.put('2i', 4, d.add(name.encode() + b'\0'), d.add(b'ACT_X\0'))
    d.put('3i', 12, 1, -1, 5)
    event = bytearray(fr.EVENT + 8)
    struct.pack_into('<f2i', event, 0, 0.5, 6, 0)
    event[12:16] = b'opt\0'
    struct.pack_into('<i', event, 268, fr.EVENT)
    event[fr.EVENT:fr.EVENT + 5] = b'step\0'
    d.put('2i', 24, 1, d.add(bytes(event)))
    d.put('6f', 32, *range(6))
    d.put('4i', 68, width, 1, 0 if width > 1 else -1, -1)
    d.put('2f', 104, .2, .3)
    d.put('2i', 156, d.add(struct.pack('<3f', *weights)), d.add(struct.pack(f'<{width}f', *range(width))))
    clips = []
    for _ in range(width):
        clip = d.add(bytes(60))
        clips.append(clip)
        d.put('i', clip + 4, d.add(b'@bend\0') - clip)
        d.put('f2i', clip + 8, 30, fr.HAS_FRAMES, count)
        d.put('i', clip + 20, movement)
        d.put('i', clip + 32, d.add(FRAMES) - clip)
        if section:
            pieces = [d.add(FRAMES) - clip for _ in range((count - 1) // section + 1)]
            d.put('2i', clip + 44, d.add(struct.pack(f'<{len(pieces)}i', *pieces)) - clip, section)
    d.put('i', 60, d.add(struct.pack(f'<{width}i', *clips)))
    return bytes(d.data)


def rig(bones=3):
    d = Data(0x224)
    d.put('4si', 0, b'IDST', 54)
    d.put('i', 12, d.add(b'animrig/x/post.rrig\0'))
    surface = d.add(b'default\0')
    d.put('i', 0x13c, surface)
    table = d.add(bytes(0xb8 * bones))
    d.put('2i', 0xa0, bones, table)
    for n in range(bones):
        p = table + 0xb8 * n
        d.put('2i', p, d.add(f'bone{n}\0'.encode()) - p, n - 1)
        d.put('3f4f', p + 0x20, n, 0, 0, 0, 0, 0, 1)
        d.put('3f12f4f', p + 0x48, 1, 1, 1, *IDENTITY, 0, 0, 0, 1)
        d.put('i', p + 0xa4, surface - p)
    pose = d.add(bytes(20))
    d.put('2i', 0x134, 1, pose)
    d.put('2i3f', pose, d.add(b'lean\0') - pose, 0, -1, 1, 0)
    d.put('i', 0x50, len(d.data))
    return bytes(d.data)


class FlowstateRigs(unittest.TestCase):
    def test_frames_get_six_bits_per_bone(self):
        out = fr.frames(b'xx' + FRAMES, 2, 3)
        self.assertEqual(out[:4], (0x1 | 0 << 6 | 0xa << 12).to_bytes(4, 'little'))
        self.assertEqual(out[4:], FRAMES[2:])  # each bone's own data is the same in both seasons
        with self.assertRaises(FormatError):
            fr.frames(FRAMES[:-2], 0, 3)

    def test_sequence(self):
        data, uses, assets = fr.convert_sequence('animseq/x/bend.rseq', sequence(), 3, 1)
        path, activity = struct.unpack_from('<2H', data)
        self.assertEqual((fr.text(data, path), fr.text(data, activity)), ('animseq/x/bend.rseq', 'ACT_X'))
        self.assertEqual(struct.unpack_from('<6f', data, 16), tuple(range(6)))
        self.assertEqual(struct.unpack_from('<H', data, 82)[0], fr.ALL_BONES)
        self.assertEqual([body for _, body in assets], [fr.frames(FRAMES, 0, 3)])
        self.assertEqual([struct.unpack_from('<Q', data, at)[0] for at in uses], [guid for guid, _ in assets])
        count, event = struct.unpack_from('<2H', data, 12)
        self.assertEqual((count, struct.unpack_from('<f2i', data, event)), (1, (.5, 6, 0)))
        self.assertEqual([fr.text(data, event + struct.unpack_from('<H', data, event + k)[0]) for k in (16, 18)], ['opt', 'step'])

    def test_weights_blends_and_long_animations(self):
        data, _, assets = fr.convert_sequence('animseq/x/b.rseq', sequence(weights=(1, .5, 0), width=2, section=4), 3, 1)
        self.assertEqual(struct.unpack_from('<3f', data, struct.unpack_from('<H', data, 82)[0]), (1, .5, 0))
        self.assertEqual(struct.unpack_from('<2f', data, struct.unpack_from('<H', data, 86)[0]), (0, 1))
        piece = fr.frames(FRAMES, 0, 3)
        self.assertEqual([body for _, body in assets], [piece * 3] * 2)  # frames 0, 4 and 8 start a piece
        clip = struct.unpack_from('<H', data, 0x74)[0]
        at, _, frames = struct.unpack_from('<3H', data, clip + 42)
        self.assertEqual((frames, struct.unpack_from('<3i', data, clip + at)), (4, (0, len(piece), 2 * len(piece))))

    def test_pose_blend_keeps_distinct_clips_and_diagnoses_collapsed_source(self):
        data = bytearray(sequence(width=2))
        table, = struct.unpack_from('<i', data, 60)
        first, second = struct.unpack_from('<2i', data, table)
        struct.pack_into('<4f', data, 84, 0, 0, 1, 1)
        body = second + struct.unpack_from('<i', data, second + 32)[0]
        struct.pack_into('<H', data, body + 4, 246)
        seq, uses, frames = fr.convert_sequence('lean', bytes(data), 3, 1)
        self.assertEqual(fr.get(seq, '2h4f', 44), (0, -1, 0, 0, 1, 1))
        self.assertEqual(fr.get(seq, '2B', 84), (2, 1))
        self.assertEqual(fr.get(seq, '2f', fr.get(seq, 'H', 86)[0]), (0, 1))
        self.assertEqual([p + 24 for p in fr.get(seq, '2H', fr.get(seq, 'H', 42)[0])], uses)
        self.assertEqual([fr.get(seq, 'Q', p)[0] for p in uses], [g for g, _ in frames])
        self.assertNotEqual(frames[0][1], frames[1][1])
        struct.pack_into('<i', data, table + 4, first)
        with self.assertWarnsRegex(UserWarning, r'same clip.*\$animation'):
            _, _, frames = fr.convert_sequence('lean', bytes(data), 3, 1)
        self.assertEqual(len(frames), 1)

    def test_what_is_left_out_is_refused(self):
        for at in (112, 116, 144, 148, 164, 188):
            data = bytearray(sequence())
            struct.pack_into('<i', data, at, 1)
            with self.assertRaises(FormatError):
                fr.convert_sequence('x', bytes(data), 3, 1)
        with self.assertRaises(FormatError):
            fr.convert_sequence('x', sequence(movement=8), 3, 1)

    @staticmethod
    def write(folder, sequences, text=None):
        path = Path(folder) / 'post.rmdl'
        path.with_suffix('.assetset').write_text(text or f'R5AS1 s3 {len(sequences)}')
        path.with_suffix('.rrig').write_bytes(rig())
        for n, data in enumerate(sequences):
            path.with_suffix(f'.seq{n}.rseq').write_bytes(data)
        return path

    def test_files_are_named_after_the_model(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.write(folder, [sequence('a/walk.rseq'), sequence()])
            name, _, sequences = fr.rig_files(path, 'mdl/x/post.rmdl')
            self.assertEqual((name, [n for n, _ in sequences]), ('animrig/x/post.rrig', ['animseq/x/post/bend.rseq', 'animseq/x/post/walk.rseq']))
            self.assertEqual([fr.text(d, struct.unpack_from('<i', d, 4)[0]) for _, d in sequences], [n for n, _ in sequences])
            for bad in ('R5AS1 s7 2', 'R5AS1 s3 0'):
                with self.assertRaises(FormatError):
                    fr.rig_files(self.write(folder, [sequence()], bad), 'mdl/x/post.rmdl')
            with self.assertRaises(FormatError):  # two sequences of one name
                fr.rig_files(self.write(folder, [sequence(), sequence()]), 'mdl/x/post.rmdl')

    def test_pak_links_rig_sequences_and_frames(self):
        pak = fm.Pak()
        guid = fr.add_rig(pak, ('animrig/x/post.rrig', S3Model(rig(), None), [('animseq/x/post/bend.rseq', sequence())]))
        self.assertEqual(guid, fs.string_to_guid('animrig/x/post.rrig'))
        read = Reader(pak.build())
        rows = {r[16].rstrip(b'\0'): r for r in read.rows}
        self.assertEqual(set(rows), {b'asqd', b'aseq', b'arig'})
        self.assertEqual(read.guids(rows[b'arig']), [rows[b'aseq'][0]])
        self.assertEqual(read.guids(rows[b'aseq']), [rows[b'asqd'][0]])
        page, at = struct.unpack('<2I', read.at(rows[b'arig'][2], rows[b'arig'][3], 8))
        data = read.at(page, at, read.pages[page][2] - at)
        self.assertEqual(struct.unpack_from('<H', data, 116)[0], 3)
        poses, at = struct.unpack_from('<2H', data, 162)
        self.assertEqual((poses, fr.text(data, at + struct.unpack_from('<H', data, at)[0])), (1, 'lean'))


if __name__ == '__main__':
    unittest.main()
