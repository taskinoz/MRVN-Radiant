#!/usr/bin/env python3
"""Rigs and sequences of animated Season 3 props, for both sides of Flowstate.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

r5studiomdl --external-assets writes NAME.rrig, NAME.seqN.rseq and NAME.assetset beside NAME.rmdl.
Season 3 (R5Reloaded, and Flowstate's server) takes them as they are: rig_files names them, and
apex_materials.py packs them. The Season 30 client wants `arig` 7, `aseq` 14 and the frames of each
animation in an `asqd` 1 of their own. A bone's frames are encoded the same way in both seasons;
only the list of what each bone has grew from 4 to 6 bits (docs/respawn/RESPAWN_FLOWSTATE.md).

Not converted: IK, autolayers, root motion, transition nodes, activity modifiers.
"""
import re
import struct
import warnings

from build_flowstate_map import string_to_guid
from flowstate_props import S3Model, Writer, write_bones, write_hitboxes, write_linear, write_names
from inspect_bsp import FormatError

EVENT = 272  # size of a Season 3 event
HAS_FRAMES, FRAME_MOVEMENT = 0x20000, 0x40000
ALL_BONES = 3  # stands for a weight list of ones


def get(data, fmt, at):
    if at < 0 or at + struct.calcsize('<' + fmt) > len(data):
        raise FormatError('truncated sequence')
    return struct.unpack_from('<' + fmt, data, at)


def text(data, at):
    end = data.find(b'\0', at)
    if not 0 <= at < len(data) or end < 0:
        raise FormatError('bad string in a sequence')
    return data[at:end].decode('ascii')


def rig_files(path, name):
    """(rig path, rig, [(sequence path, sequence)]) of the model at path, which the game calls name.

    Scripts play a sequence by its short name; the game finds that by the file name in the path."""
    lines = path.with_suffix('.assetset').read_text('ascii').split()
    if len(lines) != 3 or lines[:2] != ['R5AS1', 's3'] or not 1 <= int(lines[2]) <= 4096:
        raise FormatError(f'{path}: compile the model with --target s3 --external-assets')
    base, out = name[len('mdl/'):-len('.rmdl')], {}
    for n in range(int(lines[2])):
        data = path.with_suffix(f'.seq{n}.rseq').read_bytes()
        stem = text(data, get(data, 'i', 4)[0]).lower().replace(chr(92), '/').rsplit('/', 1)[-1].removesuffix('.rseq')
        if not re.fullmatch('[a-z0-9_.-]{1,96}', stem) or stem in ('.', '..'):
            raise FormatError(f'{path}: a sequence cannot be called {stem!r}')
        target = f'animseq/{base}/{stem}.rseq'
        if target in out:
            raise FormatError(f'{path}: two sequences are called {stem}')
        out[target] = data[:4] + struct.pack('<i', len(data)) + data[8:] + target.encode('ascii') + b'\0'
    # The game searches the rig's list by name.
    return f'animrig/{base}.rrig', path.with_suffix('.rrig').read_bytes(), sorted(out.items(), key=lambda item: item[0].encode('ascii'))


def read_rig(path, name):
    rig, data, sequences = rig_files(path, name)
    return rig, S3Model(data, None), sequences


def frames(data, at, bones):
    """The Season 3 frames at `at`, with 6 bits for each bone."""
    size = (bones + 1) // 2
    size += size % 2
    flags = get(data, f'{size}B', at)
    flags = [flags[n // 2] >> 4 * (n % 2) & 15 for n in range(bones)]
    start = end = at + size
    for flag in flags:
        if flag & 7:
            step = get(data, 'H', end)[0] & 0x1fff
            if step < 2:
                raise FormatError('bad animation data')
            end += step
    if end > len(data):
        raise FormatError('truncated sequence')
    bits = sum(flag << 6 * n for n, flag in enumerate(flags))
    size = (6 * bones + 7) // 8
    return bits.to_bytes(size + size % 2, 'little') + data[start:end]


def convert_sequence(path, data, bones, poses):
    """(sequence, [offset of a frame asset's GUID], [(GUID, frames)])."""
    (flags, _, weight), (events, event_at) = get(data, '3i', 12), get(data, '2i', 24)
    bounds, table = get(data, '6f', 32), get(data, 'i', 60)[0]
    width, height, *params = get(data, '4i', 68)
    ranges, fades = get(data, '4f', 84), get(data, '2f', 104)
    if any(get(data, 'i', at)[0] for at in (112, 116, 144, 148, 164, 188)):
        raise FormatError(f'{path}: IK, autolayers, transition nodes and activity modifiers are not converted')
    if not 0 < width <= 64 or not 0 < height <= 64 or not 0 <= events <= 1024 or any(not -1 <= p < poses for p in params):
        raise FormatError(f'{path}: bad sequence')
    w = Writer(0x74)
    put = w.put
    weights, keys = get(data, f'{bones}f', get(data, 'i', 156)[0]), get(data, 'i', 160)[0]
    put('I4H6f2H2h4f2f', 4, flags, 0xffff, weight, events, 0x74, *bounds, width * height, 0x74, *params, *ranges, *fades)
    put('2H2BH', 80, 0x74, ALL_BONES, width, height, 0)
    w.text(0, 0, path)
    w.text(2, 0, text(data, get(data, 'i', 8)[0]))
    w.data += bytes(2 * width * height)
    uses, assets, done = [], [], {}
    clips = get(data, f'{width * height}i', table)
    # r5studiomdl may resolve every inline SMD in a blend to the same
    # implied @sequence name. The other clips are then absent from the RSEQ.
    if len(clips) > 1 and len(set(clips)) == 1 and any(p >= 0 for p in params):
        warnings.warn(f'{path}: every pose points to the same clip. Give each SMD a distinct $animation name '
                      'and use those names in $sequence before recompiling.', stacklevel=2)
    for n, clip in enumerate(clips):
        if clip not in done:
            done[clip] = at = w.align(8)
            fps, clip_flags, count = get(data, 'f2i', clip + 8)
            if clip_flags & FRAME_MOVEMENT or get(data, 'i', clip + 20)[0] or get(data, 'i', clip + 36)[0]:
                raise FormatError(f'{path}: root motion and IK rules are not converted')
            if not 0 < count <= 0xffff:
                raise FormatError(f'{path}: bad frame count')
            section_at, section = get(data, '2i', clip + 44)
            guid, places = 0, []
            if clip_flags & HAS_FRAMES:
                body = b''
                if section > 0:  # long animations are cut into pieces that can be read on their own
                    for k in range((count - 1) // section + 1):
                        places.append(len(body))
                        body += frames(data, clip + get(data, 'i', clip + section_at + 4 * k)[0], bones)
                else:
                    body = frames(data, clip + get(data, 'i', clip + 32)[0], bones)
                guid = string_to_guid(f'{path}/{len(assets)}.asqd')
                assets.append((guid, body))
                uses.append(at + 24)
            w.data += struct.pack('<f2I3H4xH2Q4H', fps, clip_flags, count, 0, 0, 0, 0, guid, 0, 0, 48 if places else 0, 0, section if places else 0)
            w.data += struct.pack(f'<{len(places)}i', *places)
            w.text(at + 12, at, text(data, clip + get(data, 'i', clip + 4)[0]))
        put('H', 0x74 + 2 * n, done[clip])
    end = w.align(4)
    if any(value != 1 for value in weights):
        put('H', 82, end)
        w.data += struct.pack(f'<{bones}f', *weights)
    if keys and width * height > 1:
        put('H', 86, w.align(4))
        size = width + (height if params[1] >= 0 else 0)
        w.data += struct.pack(f'<{size}f', *get(data, f'{size}f', keys))
    if events:
        at = w.align(4)
        put('H', 14, at)
        w.data += bytes(20 * events)
        for n in range(events):
            source, here = event_at + EVENT * n, at + 20 * n
            put('f2i', here, *get(data, 'f2i', source))
            w.text(here + 16, here, text(data, source + 12))
            w.text(here + 18, here, text(data, source + get(data, 'i', source + 268)[0]))
    put('H', 90, 0x74)
    put('H', 94, max(get(data, 'i', 180)[0], 0))
    put('H', 96, 0x74)
    put('H', 108, end)
    put('H', 112, end)
    w.flush()
    w.align(8)
    if len(w.data) > 0xffff:
        raise FormatError(f'{path}: too large')
    return bytes(w.data), uses, assets


def convert_rig(path, rig):
    """(rig, number of pose parameters)."""
    w = Writer()
    put = w.put
    poses = [(rig.text(p + rig.i(p)), rig.i(p + 4), rig.get('3f', p + 8)) for p in rig.span(rig.i(0x138), rig.i(0x134), 20)]
    if rig.i(0x124) or rig.i(0xfc):
        raise FormatError(f'{path}: IK chains and transition nodes are not converted')
    put('33s', 10, path[:-len('.rrig')][-32:].encode('ascii'))
    put('fI', 44, 1, 1)
    write_bones(w, rig, True)
    write_hitboxes(w, rig)
    write_names(w, rig)
    empty = w.align(4)
    for field in (132, 136, 138, 142):
        put('H', field, empty)
    put('2H', 162, len(poses), empty)
    w.data += bytes(16 * len(poses))
    for n, (name, flags, values) in enumerate(poses):
        put('H3f', empty + 16 * n + 2, flags, *values)
        w.text(empty + 16 * n, empty + 16 * n, name)
    put('f', 204, -1)
    w.text(8, 0, path)
    w.text(166, 0, '')
    w.flush()
    write_linear(w, rig)
    w.align(16)
    if len(w.data) > 0xffff:
        raise FormatError(f'{path}: too large')
    return bytes(w.data), len(poses)


def add_rig(pak, source):
    """Add a rig with its sequences and their frames to a flowstate_materials Pak; returns the rig's GUID."""
    from flowstate_materials import CPU, HEAD
    path, rig, sequences = source
    data, poses = convert_rig(path, rig)

    def asset(kind, version, name, body, rest, uses=(), names=None):
        page, title = pak.page(CPU, body), pak.page(CPU, name.encode('ascii') + b'\0')
        head = pak.page(HEAD, struct.pack('<4I', page, 0, title, 0) + rest)
        pointers = [(head, 0), (head, 8)] + ([(head, 24)] if names is not None else [])
        pak.asset(kind, version, string_to_guid(name), head, None, pointers,
                  [(page, at) for at in uses] if names is None else [(names, 8 * n) for n in range(len(sequences))])

    for name, season3 in sequences:
        body, uses, clips = convert_sequence(name, season3, len(rig.bones), poses)
        for guid, clip in clips:
            page = pak.page(CPU, clip + bytes(-len(clip) % 16))
            head = pak.page(HEAD, struct.pack('<2I', page, 0))
            pak.asset(b'asqd', 1, guid, head, None, [(head, 0)])
        asset(b'aseq', 14, name, body, bytes(48), uses)
    names = pak.page(CPU, b''.join(struct.pack('<Q', string_to_guid(name)) for name, _ in sequences))
    asset(b'arig', 7, path, data, struct.pack('<2HI2IQ', 0, len(sequences), 0, names, 0, 0), names=names)
    return string_to_guid(path)
