#!/usr/bin/env python3
"""Generate a v54 AIN navigation graph for a v29 (TF1/TFO) map without the engine.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
Original implementation. The layout was decoded from the 17 retail TF1 graphs;
the placement, neighbour and link rules, hull table and trace masks were read
from TFO's own builder (server_local.dll, run with ai_ainRebuildOnMapStart 1)
and checked link for link against graphs it built for MRVN fixtures
(docs/respawn/RESPAWN_TF1_NAVIGATION.md).

Scope: ground `info_node` entities; collision from brushes, static props (their
.phy) and triangles (patches, meshes; tf1_capsule); and the flight bits for
dropships, titanfall and drop pods (tf1_flight; the dropship bits need a flight
profile from the user's own install). Hints, traverse nodes, cover and fields
whose meaning is unknown are not generated.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import functools
import io
import json
import math
import os
from pathlib import Path
import pickle
import struct
import sys
import zipfile

from entity_text import parse_entities, parse_partition
from game_lump import decode_sprp_v12, parse_directory
from inspect_bsp import inspect
from tf1_capsule import front_plane, hull_sweep, segment_hits_triangle, solid_sweep
from tf1_navigation_crc import calculate
import tf1coll
from tricoll import decode_bevel_lists, triangle_indices
from validate_records import load_records

VERSION = 54
TRAILER = 19          # last int of all 17 retail and every engine-built graph
MAX_LINK = 720.0      # retail link lengths stop at 720 units (3D)
FLOOR_EPSILON = 0.13125  # engine-built: hull 0 offset = floor - origin + 0.13125
MOVE_HEIGHT_EPSILON = 0.0625  # CheckStep lifts the forward trace by this (server_local 0xf96f5c)
_F32 = struct.Struct('<f')
PROBE_STEP = 16.0     # CheckStep looks for a floor this often along a move (server_local 0x624cc0)
GROUND_NORMAL = 0.707  # a static prop's floor more than half a step up must be flatter than this (0x625f00)
VISIBILITY_HULL = 1   # InitVisibility traces between GetPosition(HULL_SMALL_CENTERED)
VISIBILITY_RAISE = 70.0  # then retries with either or both ends this much higher
SIGHT_PLAIN = ((0.0, 0.0),)     # (raise of one end, raise of the other) per line, in order
SIGHT_RAISED = ((VISIBILITY_RAISE, VISIBILITY_RAISE), (VISIBILITY_RAISE, 0.0), (0.0, VISIBILITY_RAISE))
FLOOR_SEARCH = 384.0  # InitGroundNodePosition's per-hull drop (server_local 0xda1710)
FLOOR_BOX = 16.0      # ... with a box this tall, its bottom FLOOR_LIFT above the node (0xda1574)
FLOOR_LIFT = 1.0
FLOOR_MASK = 0x2400B  # ... for every hull: no titan clip (0x200000), so titans land on the floor under it
NODE_DROP = 2048.0    # first, the human hull drops this far from the node (ai_max_node_drop's default)
NODE_DROP_HEIGHT = 64.0  # ... and a node more than this above its floor moves to half a step above it (0xda161c)
NEIGHBOUR_DOT = 0.92388  # cos 22.5 degrees
# Per hull: half width, height, offset added to the hull 0 floor offset (the
# centred hulls stand on their lowest point), step height. TFO server_local.dll
# fills this table at RVA 0x15e8b0-0x15ea90: HUMAN, SMALL_CENTERED,
# LARGE_CENTERED, OPERATOR, TITAN (the order of the HULL_* names).
HULLS = ((16.0, 72.0, 0.0, 18.0), (20.0, 40.0, 20.0, 18.0), (38.0, 76.0, 38.0, 18.0), (16.0, 32.0, 0.0, 18.0),
         (60.0, 235.0, 0.0, 80.0))
# Trace masks from TFO server_local.dll: the hull table's per-hull mask (solid,
# window, grate and monsterclip; the titan swaps monsterclip for 0x200000) and
# the mask of InitVisibility's line traces (no grate).
MOVE_MASK, TITAN_MASK, VISIBILITY_MASK = 0x2000B, 0x20000B, 0x20003
# Brushes and triangles with any of these contents are loaded: the masks above and
# those of the flight analyses (moveable 0x4000, player clip 0x10000, titan clip
# 0x200000), and 0x400000, which only the safety mask has (retail triangle sets of
# 0x480000 and 0x400000, rubble and such: TFO's TraceLine stops safety rays on them).
# Each trace still filters by its own mask.
BLOCKING = 0x1 | 0x2 | 0x8 | 0x4000 | 0x10000 | 0x20000 | 0x200000 | 0x400000
PROP_CONTENTS = 0x1
# Entities that stand, as spawned, when the graph is built (entity_props): the mega
# turrets, physics props and server-side solid dynamic props. Their collision carries a
# contents bit only the safety rays' mask has (0x4000000), so it meets those rays and no
# walk, placement, visibility or flight trace.
NPC_TURRETS = ('npc_turret_mega', 'npc_turret_mega_bb')
ENTITY_CONTENTS = int(os.environ.get('TF1_ENTITY_CONTENTS', '0x4000000'), 0)
# sv_pushaway_clientside_size in TFO's server_local.dll (Source's default is 15): a
# physics prop whose collision box holds less than this cubed is client-side only.
PUSHAWAY_CLIENTSIDE_SIZE = float(os.environ.get('TF1_PUSHAWAY_CLIENTSIDE_SIZE', '30'))
SF_PHYSPROP_FORCE_SERVER_SIDE = 0x2000
SKY_FLAGS = 0x2 | 0x4          # TEXTURE_DATA flags SURF_SKY2D, SURF_SKY
NODRAW_FLAG = 0x80             # TEXTURE_DATA flag SURF_NODRAW: a line trace passes into a brush there
DIST_EPSILON = 0.03125
SNAP_NORMAL = 1e-5      # prop plane normal components smaller than this are rounding: zero
PROP_CLOSING = 1e-4    # vphysics: a box that nears a prop by less than this over a trace only slides past
GRAZE = 1e-5          # a box that only grazes an edge (enter == leave) counts as a hit (float32 engine)
TRIANGLE_VISIBILITY = True  # visibility rays meet patches (one-sided)
ENGINE_TRIANGLES = True     # hulls meet triangles as engine.dll's triangle solid (False: the older capsule model)
PRIMITIVE_BRUSH, PRIMITIVE_TRIANGLES = 0x00, 0x40
ZONE_SOLO, ZONE_INVALID, FIRST_ZONE = 1, 2, 4
NODE_GROUND = 2
NODE_SPECTRE, SF_NODE_SPECTRE = 0x2000000, 0x100000   # node flag, and the spawnflag it comes from
NODE_TRAVERSE_START, NODE_TRAVERSE_END = 0x800000, 0x1000000   # retail traverse node pairs
TRAVERSE_DROP = 32.0   # traverse nodes drop a flat human-wide box from this far above the entity
TRAVERSE_ONE_WAY = (4, 5, 6)  # traversetypes that only let one zone reach another (all 17 retail graphs)
NODE_SPECTRE_AREA = 0x4000000    # retail: a node that can be walked to from a spectre node
# How enclosed a node is, 0-10 ("safety" in Respawn's builder: CAI_NetworkBuilder's "Initializing
# node safety values", decoded from TF2's server.dll at RVA 0x390ae0, which still holds it). Per hull
# (human, titan): 16 rays of SAFETY_REACH in the 8 directions below, from the hull's side or corner
# at its full and half height, each adding SAFETY_SIDE * (1 - fraction) ** 3, and one ray of
# SAFETY_UP from its full height adding SAFETY_CEILING * (1 - fraction) ** 2. Inside a
# trigger_indoor_area the total is multiplied by SAFETY_INDOOR; the byte is the total rounded,
# at most 10. All rays use SAFETY_MASK.
SAFETY_DIRECTIONS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
SAFETY_REACH, SAFETY_UP = 1300.0, 260.0
SAFETY_SIDE, SAFETY_CEILING, SAFETY_INDOOR = 0.775, 1.5, 1.2
SAFETY_MASK = 0x4404031
NODE_INDOOR = 0x80000  # retail: the node lies inside a trigger_indoor_area brush (TFO's builder leaves it 0)
NODE_TAIL = '<Bi5h5Bhh8B'  # after origin, yaw and 5 hull floor offsets (9 floats)


def box_reach(n, mins, maxs):
    """The least N.x over a box: how far a plane moves out for a box sweep."""
    return sum(n[k] * (mins[k] if n[k] > 0 else maxs[k]) for k in range(3))


def reach(n, mins, maxs):
    """The same for a hull (AI and script traces alike) against a world brush. engine.dll pushes a plane out by r + |n_z| (ez - r)
    from the box centre (half width r, half height ez; the face of its triangle solid,
    tf1_capsule.solid_sweep). Against an axial plane that is the box. For a hull taller
    than wide it is a vertical capsule: on a slope the hull rests w * (sec(angle) - 1)
    above the floor under its centre where a box would rest on its corner (ramp fixture,
    December 2026). A box lower than it is wide (the placement slice) is not a sphere:
    it reaches no higher than its top (retail floor offsets under low brushes)."""
    if not any(mins) and not any(maxs):
        return 0.0
    radius = max(maxs[0] - mins[0], maxs[1] - mins[1]) / 2
    half = (maxs[2] - mins[2]) / 2
    return sum(n[k] * (mins[k] + maxs[k]) / 2 for k in range(3)) - radius - abs(n[2]) * (half - radius)


def prop_contact(planes, p0, p1, mins, maxs, stop):
    """Where a box moving from P0 to P1 meets a prop's convex piece: None, or (fraction,
    plane index), with index None if it starts inside.

    vphysics.dll (TFO, 0x18004aaa0) measures the distance between the box's whole sweep and
    the piece, with PLANES (faces, axes and edge bevels) as its candidates here:
    - They overlap: contact, backed off until the gap is STOP.
    - They come nearer than STOP: contact only if the box is still closing when the sweep
      ends, by more than PROP_CLOSING; then where the gap would be STOP, counted back from
      the end. A box sliding past an edge at a steady gap meets nothing, however near.
    - Closing by under a tenth of STOP from over nine tenths of it is no contact either."""
    inside, enter, leave, lead, apart = True, 0.0, 1.0, None, False
    gap, nearest, closing = None, None, 0.0
    for side, (n, d) in enumerate(planes):
        d = d - box_reach(n, mins, maxs)
        a = sum(n[k] * p0[k] for k in range(3)) - d
        b = sum(n[k] * p1[k] for k in range(3)) - d
        if gap is None or b > gap:
            gap, nearest, closing = b, side, a - b
        if a > 0:
            inside = False
            if b > 0:
                if min(a, b) >= stop:
                    return None
                apart = True
            elif lead is None or a / (a - b) > enter:
                enter, lead, back = a / (a - b), side, stop / (a - b)
        elif b > 0:
            leave = min(leave, a / (a - b))
    if gap is None:
        return None
    if inside:
        return 0.0, None
    if not apart and enter < leave:
        return max(enter - back, 0.0), lead
    unit = stop / DIST_EPSILON      # the engine tests in the prop's own space
    if not 0.0 <= gap < stop or closing <= PROP_CLOSING * unit or (closing <= stop / 10 and gap >= stop * 9 / 10):
        return None
    return max(1.0 - (stop - gap) / closing, 0.0), nearest


class Collision:
    """CM brushes, static props and collision triangles, with a coarse XY grid.

    Brushes and props are convex pieces: bounds, outward planes, and per plane
    whether it is sky; a hull meets props as a box and brushes as `reach` says. Triangles (patches, meshes) are
    two-sided and a hull meets them as a vertical capsule (tf1_capsule), which is
    what TFO's builder does. `sweep` is the test the link rules were matched with;
    `trace` adds Source's start-solid, all-solid and hit-sky results for the flight
    analyses.
    """

    CELL = 256.0
    _native = None      # tf1coll.Native once use_native() is called

    def __getstate__(self):
        state = dict(self.__dict__)
        state.pop('_native', None)
        return state

    def use_native(self):
        """Run trace and sweep in tf1coll (C++, same results bit for bit) if it is built and
        TF1COLL is not 'off'. Call once the world is complete: later changes are not seen."""
        if tf1coll.library() is not None:
            self._native = tf1coll.Native(self)
        return self._native is not None

    def __init__(self, records, version=29):
        base = records[85][0][6] if records.get(85) else 0
        contents = [c[0] for c in records.get(91, [])]
        flags = [t[8] for t in records.get(2, [])]
        brush_contents, triangle_contents = {}, {}

        def note(word):
            kind, index = word >> 24, (word >> 8) & 0xffff
            table = brush_contents if kind == PRIMITIVE_BRUSH else triangle_contents if kind == PRIMITIVE_TRIANGLES else None
            if table is not None:
                table[index] = table.get(index, 0) | contents[word & 0xff]
        # World collision only: the geo sets the XY grid cells and model 0's cell list.
        # The cells after those belong to brush entities (triggers, out-of-bounds
        # volumes; retail maps have map-sized ones), which AI traces never meet.
        sets, cells = records.get(87, []), records.get(86, [])
        world_sets = range(len(sets))
        if records.get(85) and cells:
            grid = records[85][0]
            world_sets = sorted({k for start, count in cells[:grid[3] * grid[4] + 1]
                                 for k in range(start, start + count)})
        self.cell_grid = None   # (cell size, first x, first y, columns, rows) of the BSP's own grid
        self.cell_sets = []     # per grid cell, then the cell every trace tests: (set id, primitive words)
        if records.get(85) and cells:
            self.cell_grid = tuple(grid[:5])
            members = {}
            for k in world_sets:
                _, count, word = sets[k]
                first = (word >> 8) & 0xffff
                members[k] = [word] if count == 1 else [p for (p,) in records[89][first:first + count]]
            self.cell_sets = [[(sets[k][0], members[k]) for k in range(start, start + count)]
                              for start, count in cells[:grid[3] * grid[4] + 1]]
        for k in world_sets:
            _, count, word = sets[k]
            if count == 1:
                note(word)
            elif count > 1:
                start = (word >> 8) & 0xffff
                for (prim,) in records[89][start:start + count]:
                    note(prim)
        self.brushes, self.contents, self.sky = [], [], []
        self.nodraw = []    # per world brush and side (the trace's plane order): texture flag NODRAW_FLAG
        self.scales = {}    # prop piece index -> its scale
        self.primitives = []    # BSP primitive (kind, index) of each world brush, then of each triangle

        def sky_of(prop):
            texture = prop & 0x3fff
            return texture < len(flags) and bool(flags[texture] & SKY_FLAGS)

        def nodraw_of(prop):
            texture = prop & 0x3fff
            return texture < len(flags) and bool(flags[texture] & NODRAW_FLAG)
        properties = records.get(94, [])
        for i, b in enumerate(records.get(92, [])):
            if not brush_contents.get(i, 0) & BLOCKING:
                continue
            start = 6 * i + b[9]
            props = [p[0] for p in properties[start:start + 6 + b[4]]]
            # Side properties list the axial sides as -x, +x, -y, +y, -z, +z.
            axial_sky = [sky_of(props[k]) if k < len(props) else False for k in range(6)]
            axial_nodraw = [nodraw_of(props[k]) if k < len(props) else False for k in range(6)]
            planes, sky, nodraw = [], [], []
            for axis in range(3):
                for sign in (1, -1):
                    normal = [0.0, 0.0, 0.0]
                    normal[axis] = float(sign)
                    planes.append((tuple(normal), sign * b[axis] + b[axis + 6]))
                    sky.append(axial_sky[2 * axis + (1 if sign > 0 else 0)])
                    nodraw.append(axial_nodraw[2 * axis + (1 if sign > 0 else 0)])
            for j in range(b[4]):
                offset = b[9] + j
                p = records[1][base + offset - records[93][offset][0]]
                planes.append((tuple(p[:3]), p[3]))
                prop = props[6 + j] if 6 + j < len(props) else 0x4000
                sky.append(not prop & 0x4000 and sky_of(prop))
                nodraw.append(6 + j < len(props) and nodraw_of(prop))
            lo = tuple(b[k] - b[k + 6] for k in range(3))
            hi = tuple(b[k] + b[k + 6] for k in range(3))
            self.brushes.append((lo, hi, planes))
            self.contents.append(brush_contents[i])
            self.sky.append(sky)
            self.nodraw.append(nodraw)
            self.primitives.append((PRIMITIVE_BRUSH, i))
        self.grid = {}
        for index, (lo, hi, _) in enumerate(self.brushes):
            for cell in self._cells(lo, hi):
                self.grid.setdefault(cell, []).append(index)
        self.tris, self.tri_grid = [], {}
        headers, words, vertices = records.get(69, []), records.get(66, []), records.get(3, [])

        def corners(h, k):
            header = headers[h]
            return [tuple(vertices[header[6] + v]) for v in triangle_indices(words[header[7] + k][0])]
        bevel_lists = decode_bevel_lists(records, version) if records.get(96) else {}
        for h, content in sorted(triangle_contents.items()):
            if not content & BLOCKING or h >= len(headers):
                continue
            header = headers[h]
            texture, count = header[2], header[4]
            sky = texture < len(flags) and bool(flags[texture] & SKY_FLAGS)
            for k in range(count):
                bevels = [p for p in (front_plane(corners(*t)) for t in bevel_lists.get((h, k), ())) if p is not None]
                self.add_triangle(corners(h, k), content, sky, bevels)
            self.primitives += [(PRIMITIVE_TRIANGLES, h)] * (len(self.brushes) + len(self.tris) - len(self.primitives))
        self.world_brushes = len(self.brushes)

    @property
    def triangles(self):
        return len(self.tris)

    def add_triangle(self, corners, contents, sky=False, bevels=()):
        """Add one collision triangle; it collides from its front only. BEVELS are the
        planes of the triangles the BSP lists as its bevels (see face_accepts)."""
        corners = tuple(tuple(c) for c in corners)
        plane = front_plane(corners)
        if plane is None:
            return
        lo = tuple(min(c[k] for c in corners) for k in range(3))
        hi = tuple(max(c[k] for c in corners) for k in range(3))
        index = len(self.tris)
        self.tris.append((corners, lo, hi, contents, sky, plane, tuple(bevels)))
        for cell in self._cells(lo, hi):
            self.tri_grid.setdefault(cell, []).append(index)

    def _triangle_hits(self, p0, p1, mins, maxs, mask, lo, hi):
        """(fraction, started_inside, sky, leave, index) for each triangle in MASK the hull
        meets. LEAVE: the fraction where a hull that starts inside is out again (its
        fraction is then 1.0, or 0.0 if it never is)."""
        point = all(v == 0.0 for v in mins + maxs)
        radius = max(maxs[0], maxs[1], -mins[0], -mins[1])
        # The capsule's lowest point is the hull's feet; a hull lower than twice its
        # radius is a sphere there (the drop pod analysis matched only this way).
        bottom = mins[2] + radius
        top = max(bottom, maxs[2] - radius)
        seen = set()
        for cell in self._cells(lo, hi):
            for index in self.tri_grid.get(cell, ()):
                if index in seen:
                    continue
                seen.add(index)
                tri, tlo, thi, contents, sky, plane, bevels = self.tris[index]
                if not contents & mask or any(thi[k] < lo[k] - radius or tlo[k] > hi[k] + radius for k in range(3)):
                    continue
                if point:
                    along = -sum(plane[0][k] * (p1[k] - p0[k]) for k in range(3))
                    if along <= 0.0:
                        continue            # rays pass through a triangle's back
                    # engine.dll 0x246a00: the crossing itself, no step back (1,522 of
                    # 1,524 non-door mp_airbase rays within 2e-5 of TraceLine, 1,354 with
                    # the step). Its 0.0002 tolerance outside [0, 1] (0x246960) did not
                    # show: a triangle 0.2 units behind a ray's start does not stop it.
                    t = segment_hits_triangle(p0, p1, tri)
                    if t is not None:
                        yield t, False, sky, 1.0, index
                    continue
                if ENGINE_TRIANGLES:
                    # The trace box as engine.dll holds it: centre, x half width, half height.
                    centre = tuple(p0[k] + (mins[k] + maxs[k]) / 2 for k in range(3))
                    delta = tuple(p1[k] - p0[k] for k in range(3))
                    hit = solid_sweep(centre, delta, (maxs[0] - mins[0]) / 2, (maxs[2] - mins[2]) / 2,
                                      tri, plane, bevels)
                    if hit is not None:
                        fraction, inside, leave = hit
                        yield (0.0 if leave >= 1.0 else 1.0) if inside else fraction, inside, sky, leave, index
                    continue
                hit = hull_sweep(p0, p1, bottom, top, radius, tri, plane, bevels)
                if hit is not None:
                    yield hit[0], hit[1], sky, 1.0, index

    def add_convex(self, points, planes, edges=(), contents=PROP_CONTENTS, sky=None, scale=1.0):
        """Add a convex piece (static props): its points, outward planes and edges.

        A box sweep against face planes alone reports contact near edges where
        there is none, so supporting planes along each axis and each edge-cross-axis
        direction are added too (the bevels a brush carries).
        """
        lo = tuple(min(q[k] for q in points) for k in range(3))
        hi = tuple(max(q[k] for q in points) for k in range(3))
        bevels = [((1.0, 0.0, 0.0), hi[0]), ((-1.0, 0.0, 0.0), -lo[0]), ((0.0, 1.0, 0.0), hi[1]),
                  ((0.0, -1.0, 0.0), -lo[1]), ((0.0, 0.0, 1.0), hi[2]), ((0.0, 0.0, -1.0), -lo[2])]
        faces = list(planes)
        for a, b in edges:
            e = [points[b][k] - points[a][k] for k in range(3)]
            for axis in range(3):
                n = [0.0, 0.0, 0.0]
                # n = e x unit(axis)
                n[(axis + 1) % 3] = e[(axis + 2) % 3]
                n[(axis + 2) % 3] = -e[(axis + 1) % 3]
                length = math.sqrt(sum(x * x for x in n))
                if length < 1e-6:
                    continue
                for sign in (1.0, -1.0):
                    u = tuple(sign * x / length for x in n)
                    d = sum(u[k] * points[a][k] for k in range(3))
                    if all(sum(u[k] * q[k] for k in range(3)) <= d + 0.01 for q in points) and not any(
                            sum(u[k] * f[0][k] for k in range(3)) > 0.9999 and abs(d - f[1]) < 0.01 for f in faces + bevels):
                        bevels.append((u, d))
        index = len(self.brushes)
        self.brushes.append((lo, hi, bevels + faces))
        self.contents.append(contents)
        self.scales[index] = scale
        self.sky.append([False] * len(bevels) + (list(sky) if sky else [False] * len(faces)))
        for cell in self._cells(lo, hi):
            self.grid.setdefault(cell, []).append(index)

    def add_brush(self, points, planes, contents, primitive):
        """Add a world brush (Titanfall 2 traces its props' collision as brushes). Only
        before any add_convex: world brushes come first."""
        assert len(self.brushes) == self.world_brushes
        lo = tuple(min(q[k] for q in points) for k in range(3))
        hi = tuple(max(q[k] for q in points) for k in range(3))
        self.brushes.append((lo, hi, planes))
        self.contents.append(contents)
        self.sky.append([False] * len(planes))
        self.nodraw.append([False] * len(planes))
        self.primitives.insert(self.world_brushes, primitive)
        self.world_brushes += 1
        for cell in self._cells(lo, hi):
            self.grid.setdefault(cell, []).append(self.world_brushes - 1)

    def _cells(self, lo, hi):
        c = self.CELL
        for x in range(math.floor(lo[0] / c), math.floor(hi[0] / c) + 1):
            for y in range(math.floor(lo[1] / c), math.floor(hi[1] / c) + 1):
                yield x, y

    def sweep(self, p0, p1, mins=(0.0, 0.0, 0.0), maxs=(0.0, 0.0, 0.0), props=True, mask=MOVE_MASK, triangles=True):
        """Return the fraction of p0->p1 a box travels before touching a brush in MASK (or a prop)."""
        if self._native is not None:
            return self._native.sweep(p0, p1, mins, maxs, props, mask, triangles and (props or TRIANGLE_VISIBILITY))
        lo = [min(p0[k], p1[k]) + mins[k] for k in range(3)]
        hi = [max(p0[k], p1[k]) + maxs[k] for k in range(3)]
        seen, best = set(), 1.0
        for cell in self._cells(lo, hi):
            for index in self.grid.get(cell, ()):
                if index in seen or (not props and index >= self.world_brushes) or not self.contents[index] & mask:
                    continue
                seen.add(index)
                blo, bhi, planes = self.brushes[index]
                if any(bhi[k] < lo[k] or blo[k] > hi[k] for k in range(3)):
                    continue
                best = min(best, self._clip(planes, p0, p1, mins, maxs, index < self.world_brushes))
        if triangles and (props or TRIANGLE_VISIBILITY):
            for fraction, *_ in self._triangle_hits(p0, p1, mins, maxs, mask, lo, hi):
                best = min(best, fraction)
        return best

    def trace(self, p0, p1, mins=(0.0, 0.0, 0.0), maxs=(0.0, 0.0, 0.0), mask=MOVE_MASK, triangles=True,
              brushes=True, props=True):
        """A Source-style trace: fraction, end, start_solid, all_solid and hit_sky.

        As in the engine's clip, a box that starts in a piece and leaves it only
        sets start_solid; one that never leaves it sets all_solid and fraction 0, but
        the surface (hit_sky, normal) stays that of anything else it runs into (patch and
        ramp fixtures: dropships leaving the sky shell through a corner).
        Hits stop DIST_EPSILON short along the plane (a prop: its scale / 32).
        BRUSHES and PROPS leave out the world's brushes or the props. A hull that starts
        in world brushes or triangles is answered in the engine's order (_in_order), and
        props are not tested at all: engine.dll's TraceRay (0x2543d0) returns after the
        world trace when it started in solid.
        A line (MINS == MAXS) is the engine's ray (engine.dll 0x245520): it is not stopped
        entering a brush of only solid contents (under MASK) through a nodraw side.
        """
        if self._native is not None:
            return self._native.trace(p0, p1, mins, maxs, mask, triangles, brushes, props)
        lo = [min(p0[k], p1[k]) + mins[k] - 1.0 for k in range(3)]
        hi = [max(p0[k], p1[k]) + maxs[k] + 1.0 for k in range(3)]
        result = {'fraction': 1.0, 'start_solid': False, 'all_solid': False, 'hit_sky': False, 'normal': None,
                  'prop': False}
        seen, hits, pieces, started = set(), [], [], False
        line = tuple(mins) == tuple(maxs)
        for cell in self._cells(lo, hi):
            for index in self.grid.get(cell, ()):
                if index in seen or not self.contents[index] & mask:
                    continue
                if not (props if index >= self.world_brushes else brushes):
                    continue
                seen.add(index)
                blo, bhi, planes = self.brushes[index]
                if any(bhi[k] < lo[k] or blo[k] > hi[k] for k in range(3)):
                    continue
                if index >= self.world_brushes:
                    pieces.append(index)
                    continue
                enter, leave, lead = -1.0, 1.0, None
                start_out = end_out = False
                for side, (n, d) in enumerate(planes):
                    d = d - reach(n, mins, maxs)
                    a = sum(n[k] * p0[k] for k in range(3)) - d
                    b = sum(n[k] * p1[k] for k in range(3)) - d
                    start_out |= a > 0
                    end_out |= b > 0
                    if a > 0 and (b >= DIST_EPSILON or b >= a):
                        break               # entirely in front of this plane
                    if a <= 0 and b <= 0:
                        continue
                    if a > b:
                        f = (a - DIST_EPSILON) / (a - b)
                        if f > enter:
                            enter, lead = f, side
                    else:
                        leave = min(leave, a / (a - b))
                else:
                    if not start_out:
                        started = True
                        hits.append((0.0, False, None, index, True, leave if end_out else 1.0))
                        continue
                    if line and lead is not None and self.nodraw[index][lead] and mask & self.contents[index] == 1:
                        continue
                    if enter < leave + GRAZE and enter > -1.0 and enter < 1.0:
                        hits.append((max(enter, 0.0), lead is not None and self.sky[index][lead],
                                     planes[lead][0] if lead is not None else None, index, False, 1.0))
        for fraction, inside, sky, leave, index in (
                self._triangle_hits(p0, p1, mins, maxs, mask, lo, hi) if triangles else ()):
            started |= inside
            hits.append((fraction, sky, None, self.world_brushes + index, inside, leave))
        if started:
            result['start_solid'] = True
            result['fraction'], result['all_solid'], hit = self._in_order(hits, p0, p1, maxs[0], line)
            if hit is not None:
                result['hit_sky'], result['normal'] = hit[1], hit[2]
        else:
            for hit in hits:
                if hit[0] < result['fraction']:
                    result['fraction'], result['hit_sky'], result['normal'] = hit[:3]
        # Props come last, along what the world has left of the trace: a hull that lands
        # before it has slid past a prop's edge is still closing on it (see prop_contact).
        # A trace that started in the world's solid never gets to them.
        for index in sorted(pieces) if not result['start_solid'] else ():
            reached = result['fraction']
            planes = self.brushes[index][2]
            met = prop_contact(planes, p0, tuple(p0[k] + (p1[k] - p0[k]) * reached for k in range(3)),
                               mins, maxs, DIST_EPSILON * self.scales[index])
            if met is None:
                continue
            fraction, side = met
            if side is None:
                result['start_solid'] = result['all_solid'] = True
                result['fraction'] = 0.0
            elif fraction * reached < reached:
                result['fraction'], result['hit_sky'] = fraction * reached, self.sky[index][side]
                result['normal'], result['prop'] = planes[side][0], True
        return self._finish(result, p0, p1)

    def _in_order(self, hits, p0, p1, half, line=False):
        """The world's answer to a hull that starts inside some of it: (fraction, all_solid,
        the hit that set the surface). engine.dll (0x244d80 brushes, 0x2b66e0 triangles)
        carries one state over the primitives, so their order matters:

        - a hit counts if it is nearer than the fraction so far; a brush's also only
          beyond the furthest exit so far from what the hull started in;
        - starting in a brush changes nothing but that exit, or ends the trace if the
          hull never leaves it and nothing stopped it before;
        - starting in a triangle sets the fraction to 0, and back to 1, forgetting earlier
          hits, if the hull leaves it later than everything before it.
        A LINE (0x2462e0 -> 0x2b4b10) never starts in a triangle, and a triangle's hit
        counts only at or beyond that furthest exit (t >= trace+0x40), as a brush's does.
        HITS: (fraction, sky, normal, brush or world_brushes + triangle, inside, leave)."""
        order = self._engine_order(p0, p1, half)

        def rank(hit):
            primitive = self.primitives[hit[3]] if hit[3] < len(self.primitives) else None
            return order.get(primitive, len(order)), hit[3]
        best, left, all_solid, surface = 1.0, 0.0, False, None
        for hit in sorted(hits, key=rank):
            fraction, _, _, index, inside, leave = hit
            brush = index < self.world_brushes
            if not inside:
                if fraction < best and (fraction > left if brush else not line or fraction >= left):
                    best = fraction
                    if fraction > left:
                        surface = hit
                continue
            leave = min(leave, best)
            if not brush:
                best = 0.0
            if leave >= 1.0:
                all_solid, best, left = True, 0.0, 1.0
            elif not all_solid and leave > left:
                left = leave
                if left > best:
                    best = 1.0
        return best, all_solid, surface

    def ray(self, p0, p1, mask):
        """The fraction of a line trace (the safety rays: the engine's trace, in its order)."""
        return self.trace(p0, p1, mask=mask)['fraction']

    def _engine_order(self, p0, p1, half):
        """{(kind, index): rank} of the BSP primitives along the way of a hull of half width
        HALF, as engine.dll (0x2442c0) lists them: the grid's cells in the direction of
        travel, one row (or column, if it moves mostly in x) at a time and only those the
        hull's circle passes, then the cell every trace tests; in a cell its sets in order,
        but a set (by its id) only in the first cell that lists it."""
        if self.cell_grid is None:
            return {}
        size, x0, y0, columns, rows = self.cell_grid
        moving, spans = p0[0] != p1[0] or p0[1] != p1[1], []
        for axis, first, count in ((0, x0, columns), (1, y0, rows)):
            lo = math.floor((min(p0[axis], p1[axis]) - half - DIST_EPSILON) / size) - first
            hi = math.floor((max(p0[axis], p1[axis]) + half + DIST_EPSILON) / size) - first
            span = list(range(max(lo, 0), min(hi, count - 1) + 1))
            spans.append(span[::-1] if moving and p0[axis] >= p1[axis] else span)
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        path = [(x, y) for y in spans[1] for x in spans[0]]
        if moving and len(path) != 4 and min(len(spans[0]), len(spans[1])) > 1 and half < size * math.sqrt(0.5):
            major = 0 if abs(dx) > abs(dy) else 1
            along, across = (dx, dy) if major == 0 else (dy, dx)
            start = (p0[0] / size - x0, p0[1] / size - y0)
            spread = (0.5 * abs(across) + math.hypot(dx, dy) * (half + 0.046875) / size) / abs(along)
            path = []
            for u in spans[major]:
                middle = (u + 0.5 - start[major]) * across / along + start[1 - major]
                lo, hi = math.floor(middle - spread), math.floor(middle + spread)
                path += [(u, v) if major == 0 else (v, u) for v in spans[1 - major] if lo <= v <= hi]
        order, seen = {}, set()
        for cell in [y * columns + x for x, y in path] + [columns * rows]:
            sets = [(ident, words) for ident, words in self.cell_sets[cell] if not ident or ident not in seen]
            seen.update(ident for ident, _ in sets)
            for _, words in sets:
                for word in words:
                    order.setdefault((word >> 24, (word >> 8) & 0xffff), len(order))
        return order

    @staticmethod
    def _finish(result, p0, p1):
        f = result['fraction']
        result['end'] = tuple(p0[k] + (p1[k] - p0[k]) * f for k in range(3))
        return result

    @staticmethod
    def _clip(planes, p0, p1, mins, maxs, rounded=False):
        enter, leave = -1.0, 1.0
        for n, d in planes:
            # Minkowski expansion of the plane by the box.
            d = d - (reach(n, mins, maxs) if rounded else box_reach(n, mins, maxs))
            a = sum(n[k] * p0[k] for k in range(3)) - d
            b = sum(n[k] * p1[k] for k in range(3)) - d
            if a > -0.01 and b > -0.01:
                return 1.0          # entirely in front of one plane: no contact
            if a <= -0.01 and b <= -0.01:
                continue
            t = a / (a - b)
            if a > b:
                enter = max(enter, t)
            else:
                leave = min(leave, t)
            if enter >= leave:
                return 1.0
        if enter < 0.0:
            return 0.0              # starts inside
        return enter


IVP_TO_UNITS = 39.3701  # IVP metres to inches


def phy_pieces(data):
    """Convex pieces of every solid in a PHY, as (points, outward planes, edges) in model space.

    The same compact-surface walk as source_engine.Model.phy: leaves of the ledge
    tree are the collision pieces; IVP stores metres with Y down.
    """
    header, _, solids, _ = struct.unpack_from('<4i', data)
    p, pieces = header, []
    for _ in range(solids):
        size, = struct.unpack_from('<i', data, p)
        start = p + 4
        p = start + size
        surface = start + 28 if data[start:start + 4] == b'VPHY' else start
        root, = struct.unpack_from('<i', data, surface + 32)
        end = surface + (struct.unpack_from('<I', data, surface + 28)[0] >> 8)
        for node in range(surface + root, min(end, p) - 27, 28):
            right, ledge_offset = struct.unpack_from('<ii', data, node)
            if right:
                continue
            ledge = node + ledge_offset
            points_offset, _, _, tri_count = struct.unpack_from('<iiih', data, ledge)
            tris = [[e & 0xFFFF for e in struct.unpack_from('<3I', data, ledge + 20 + 16 * t)] for t in range(tri_count)]
            pts = {}
            for i in {i for tri in tris for i in tri}:
                x, y, z = struct.unpack_from('<3f', data, ledge + points_offset + 16 * i)
                pts[i] = (x * IVP_TO_UNITS, z * IVP_TO_UNITS, -y * IVP_TO_UNITS)
            if not pts:
                continue
            centre = tuple(sum(q[k] for q in pts.values()) / len(pts) for k in range(3))
            planes = []
            for a, b, c in tris:
                u = [pts[b][k] - pts[a][k] for k in range(3)]
                v = [pts[c][k] - pts[a][k] for k in range(3)]
                n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
                length = math.sqrt(sum(x * x for x in n))
                if length < 1e-6:
                    continue
                n = tuple(x / length for x in n)
                d = sum(n[k] * pts[a][k] for k in range(3))
                if sum(n[k] * centre[k] for k in range(3)) > d:
                    n, d = tuple(-x for x in n), -d
                planes.append((n, d))
            if len(planes) >= 4:
                order = {i: k for k, i in enumerate(pts)}
                edges = sorted({tuple(sorted((order[t[x]], order[t[(x + 1) % 3]]))) for t in tris for x in range(3)})
                pieces.append((list(pts.values()), planes, edges))
    return pieces


def angle_matrix(pitch, yaw, roll):
    """Source AngleMatrix: columns are forward, left, up."""
    sp, cp = math.sin(math.radians(pitch)), math.cos(math.radians(pitch))
    sy, cy = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
    sr, cr = math.sin(math.radians(roll)), math.cos(math.radians(roll))
    return ((cp * cy, sr * sp * cy - cr * sy, cr * sp * cy + sr * sy),
            (cp * sy, sr * sp * sy + cr * cy, cr * sp * sy - sr * cy),
            (-sp, sr * cp, cr * cp))


def static_props(bsp, inventory, model_roots):
    """Solid static props as (model, origin, angles, scale, contents), and each model's PHY
    pieces (None: not found). A placement's last two words give its collision contents:
    when the second is set (retail: always 0x200400B) the first replaces CONTENTS_SOLID.
    TFO's own rebuild of retail mp_boneyard rests on a prop only if those contents meet
    the trace mask (0x480000 and 0x400000 props never; 0x680000 titans only)."""
    with bsp.open('rb') as stream:
        def payload(index):
            entry = inventory['lumps'][index]
            stream.seek(entry['offset'])
            return stream.read(entry['length'])
        game, pak = payload(35), payload(40)
    if not game:
        return [], {}
    entries = [e for e in parse_directory(game, inventory['lumps'][35]['offset']) if e['name'] == 'sprp']
    if not entries:
        return [], {}
    start = entries[0]['relative_offset'] or 0
    sprp = decode_sprp_v12(game[start:start + entries[0]['length']])
    names = [n.split(b'\0', 1)[0].decode('ascii', 'replace').replace('\\', '/').lower() for n in sprp['model_names']]
    archive = None
    if pak:
        try:
            archive = zipfile.ZipFile(io.BytesIO(pak))
        except zipfile.BadZipFile:
            archive = None
    packed = {i.filename.lower(): i for i in archive.infolist()} if archive else {}

    def read(name):
        if name in packed:
            return archive.read(packed[name])
        for root in model_roots:
            if (Path(root) / name).is_file():
                return (Path(root) / name).read_bytes()
        return None
    collision, props = {}, []
    for prop in sprp['placements']:
        if prop[9] != 6 or prop[6] >= len(names):   # SOLID_VPHYSICS only
            continue
        model = names[prop[6]]
        if model not in collision:
            data = read(model[:-4] + '.phy') if model.endswith('.mdl') else None
            collision[model] = phy_pieces(data) if data else None
        props.append((model, prop[0:3], prop[3:6], prop[28] or 1.0, prop[29] if prop[30] else PROP_CONTENTS))
    return props, collision


def add_props(world, props, collision, warnings):
    for model in sorted({m for m, *_ in props if collision[m] is None}):
        warnings.append(f'{model}: no .phy found; its placements do not block links')
    for model, origin, angles, scale, *rest in props:
        if not collision[model]:
            continue
        contents = rest[0] if rest else PROP_CONTENTS
        m = angle_matrix(*angles)
        for points, planes, edges in collision[model]:
            moved = [tuple(sum(m[r][k] * q[k] for k in range(3)) * scale + origin[r] for r in range(3)) for q in points]
            turned = []
            for n, d in planes:
                wn = tuple(sum(m[r][k] * n[k] for k in range(3)) for r in range(3))
                if any(0.0 < abs(c) < SNAP_NORMAL for c in wn):
                    # Rounding leaves a vertical face tilted by 1e-8; a hull sliding up
                    # beside it would then enter it at once (retail mp_airbase's stair
                    # treads, which TFO's builder climbs).
                    wn = tuple(0.0 if abs(c) < SNAP_NORMAL else c for c in wn)
                    length = math.sqrt(sum(c * c for c in wn))
                    wn = tuple(c / length for c in wn)
                    turned.append((wn, max(sum(wn[k] * q[k] for k in range(3)) for q in moved)))
                    continue
                turned.append((wn, d * scale + sum(wn[k] * origin[k] for k in range(3))))
            # The engine traces a prop in its own space, so it stops 1/32 short there:
            # SCALE / 32 in the world (retail mp_boneyard's scaled props, December 2026).
            world.add_convex(moved, turned, edges, contents, scale=scale)


def entities(bsp, inventory):
    """Lump 0 entities, then the declared partitions in order (the engine's order)."""
    with bsp.open('rb') as stream:
        def payload(index):
            entry = inventory['lumps'][index]
            stream.seek(entry['offset'])
            return stream.read(entry['length'])
        lump, declaration = payload(0), payload(24)
    result = list(parse_entities(lump.rstrip(b'\0').decode('utf-8', errors='surrogateescape')))
    names = declaration.rstrip(b'\0').decode('ascii').split()
    for name in names[1:]:
        result += parse_partition(bsp.with_name(f'{bsp.stem}_{name}.ent').read_bytes())
    return [dict((k.casefold(), v) for k, v in pairs) for pairs in result]


# Retail graphs make every one of these a ground node (type 2), in entity order (mp_fracture:
# all 2835 such entities, interleaved). Their cover bits are not generated.
GROUND_NODE_CLASSES = ('info_node', 'info_node_cover_stand', 'info_node_cover_crouch', 'info_node_cover_left',
                       'info_node_cover_right', 'info_node_safe_hint')
COVER_SIDE = {98: 90.0, 99: -90.0}  # hinttype cover left, cover right: the yaw a hull steps out to


def find_nodes(ents):
    nodes = []
    for ent in ents:
        cls = ent.get('classname', '')
        if not cls.startswith('info_node'):
            continue
        if cls not in GROUND_NODE_CLASSES:
            raise ValueError(f'unsupported node class {cls}: only ground nodes are generated')
        origin = tuple(float(v) for v in ent.get('origin', '0 0 0').split())
        yaw = float((ent.get('angles', '0 0 0').split() + ['0', '0'])[1])
        # TFO's builder writes the entity's nodeid in the per-node table (retail: 1) and
        # turns spawnflag 0x100000 (spectre nodes) into node flag 0x2000000 (retail
        # mp_boneyard, rebuilt by TFO, December 2026).
        flags = NODE_SPECTRE if int(ent.get('spawnflags', '0') or 0) & SF_NODE_SPECTRE else 0
        node = {'origin': origin, 'yaw': yaw, 'nodeid': int(ent.get('nodeid', '0') or 0), 'flags': flags}
        turn = COVER_SIDE.get(int(ent.get('hinttype', '0') or 0))
        if turn is not None:
            node['side'] = (math.cos(math.radians(yaw + turn)), math.sin(math.radians(yaw + turn)))
        nodes.append(node)
    if not nodes:
        raise ValueError('map has no info_node entities')
    if len(nodes) > 32767:
        raise ValueError('more than 32767 nodes')
    return nodes


def find_traverses(ents):
    """The graph's traverse records, as TFO's builder writes them: each `traverse`
    entity's origin, yaw and traversetype, in entity order (retail graphs list the same)."""
    out = []
    for ent in ents:
        if ent.get('classname') != 'traverse':
            continue
        x, y, z = (float(v) for v in ent.get('origin', '0 0 0').split())
        yaw = float((ent.get('angles', '0 0 0').split() + ['0', '0'])[1])
        out.append((x, y, z, yaw, int(ent.get('traversetype', '0') or 0)))
    if len(out) > 32767:
        raise ValueError('more than 32767 traverse entities')
    return out


def traverse_tilts(ents):
    """Each `traverse` entity's (pitch, roll), in the order of find_traverses."""
    return [tuple(float(v) for v in (ent.get('angles', '0 0 0').split() + ['0', '0'])[0:3:2])
            for ent in ents if ent.get('classname') == 'traverse']


def _slice_floor(world, top, depth):
    """Where the human hull's FLOOR_BOX-tall slice, dropped DEPTH from TOP, comes to rest:
    None if nothing is there."""
    w = HULLS[0][0]
    t = world.trace(top, (top[0], top[1], top[2] - depth), (-w, -w, 0.0), (w, w, FLOOR_BOX), FLOOR_MASK)
    return t['end'][2] if t['fraction'] < 1.0 else None


def traverse_nodes(traverses, profile, world, first_nodeid, warnings, tilts=None):
    """The start and end node of each traverse, as retail graphs hold them after the entity
    nodes (TFO's builder makes none): offsets per traversetype in the entity's frame from
    PROFILE (tf1_traverse_profile.py, measured from the user's own retail graphs), turned
    by the entity's yaw and its pitch and roll (TILTS; retail mp_boneyard's 14 tilted
    traverses, the up offset included, to 0.005 units), each
    node on the floor under it (the human hull's placement slice, FLOOR_BOX tall,
    dropped from TRAVERSE_DROP above the entity, meeting triangles as engine.dll's
    solid; all 246 retail nodes on mp_airbase and mp_boneyard),
    and one link between them for the human hull with the profile's move value. Each node
    names its hint by index (all 2,850 retail traverse nodes): without it an NPC walks to
    the start and stops there, as it cannot tell which traverse to play.
    Returns (nodes, links): links are (start, end, hulls, traversetype), indices relative
    to the first new node."""
    out, links = [], []
    nodeid = first_nodeid
    for index, (x, y, z, yaw, kind) in enumerate(traverses):
        spec = profile['types'].get(str(kind))
        if spec is None:
            warnings.append(f'traverse type {kind} at {x:g} {y:g} {z:g}: not in the traverse profile; no nodes')
            continue
        pitch, roll = tilts[index] if tilts else (0.0, 0.0)
        m = angle_matrix(pitch, yaw, roll)
        for key, turn, flag in (('start', spec['start_yaw'], NODE_TRAVERSE_START),
                                ('end', spec['end_yaw'], NODE_TRAVERSE_END)):
            offset = (*spec[key], spec.get(f'{key}_up', 0.0))
            px, py = (x + sum(m[0][k] * offset[k] for k in range(3)), y + sum(m[1][k] * offset[k] for k in range(3)))
            floor = _slice_floor(world, (px, py, z + TRAVERSE_DROP), 2048.0)
            if floor is None:
                warnings.append(f'traverse at {x:g} {y:g} {z:g}: no floor under its node at {px:g} {py:g}')
            out.append({'origin': (px, py, z if floor is None else floor),
                        'yaw': yaw + turn % 360.0, 'nodeid': nodeid, 'flags': flag, 'hint': index})
            nodeid += 1
        links.append((len(out) - 2, len(out) - 1, [spec['move'], 0, 0, 0, 0], kind))
    return out, links


def hull_mask(width, height):
    return TITAN_MASK if (width, height) == HULLS[-1][:2] else MOVE_MASK


def place(nodes, world, warnings):
    """Per hull, drop a slice of the hull to the floor (InitGroundNodePosition, server_local
    0x643250): the hull's width but only FLOOR_BOX tall, its bottom FLOOR_LIFT above the
    node, swept FLOOR_SEARCH down with mask FLOOR_MASK (every hull; the move masks
    differ: a titan's includes titan clip, which retail mp_boneyard's graph ignores here).

    The stored offset is the slice's resting height minus the origin, plus 0.1 and the
    trace's 0.03125 epsilon, plus the lift of a centred hull. Only props whose contents
    meet the mask count (static_props). A slice that starts in solid (brush, prop or
    triangle) stays at the origin (offset 0.1 plus lift) and the node still links: in
    engine-built graphs titans start in props or walls beside them and walk away. Being a
    slice, it does not meet a low ceiling (e1m1).
    First the whole human hull drops NODE_DROP from 0.1 above the node (mask 0x2400B; a
    brush it starts in does not stop it, nor another until it has left that one: 4 retail
    nodes inside titan clip fall through the grates in it). A drop that starts in
    solid meets no props at all (retail mp_boneyard node 1568, inside pipes above a catwalk
    of floor-panel props, lands on the ground 350 below; mp_nest2 node 266 starts in
    terrain). If the floor is more than NODE_DROP_HEIGHT
    below, the node itself moves to half the human step (9) above the trace's end:
    retail and TFO-built graphs hold that height, not the entity's (35 nodes on
    mp_airbase and mp_boneyard). Only the AIN keeps the moved node.
    """
    w0, h0, _, step0 = HULLS[0]
    for i, node in enumerate(nodes):
        x, y, z = node['origin']
        top = z + 0.1
        box = ((x, y, top), (x, y, top - NODE_DROP), (-w0, -w0, 0.0), (w0, w0, h0))
        drop = world.trace(*box, mask=FLOOR_MASK)
        if drop['start_solid']:
            drop = world.trace(*box, mask=FLOOR_MASK, props=False)
        if top - drop['end'][2] > NODE_DROP_HEIGHT:
            z = drop['end'][2] + step0 / 2
            node['origin'] = (x, y, z)
        node['feet'], node['offsets'], node['valid'] = [], [], []
        for w, h, lift, _ in HULLS:
            start, mins, maxs = (x, y, z + FLOOR_LIFT), (-w, -w, 0.0), (w, w, FLOOR_BOX)
            end = (x, y, start[2] - FLOOR_SEARCH)
            r = world.trace(start, end, mins, maxs, mask=FLOOR_MASK)
            floor = r['start_solid'] or r['fraction'] < 1.0
            rest = z if r['start_solid'] else r['end'][2]
            node['offsets'].append(rest - z + lift + (0.1 if floor else 0.0))
            node['valid'].append(floor)
            node['feet'].append(z if r['start_solid'] else rest + 0.1 - FLOOR_EPSILON if floor else None)
        node['floor'] = node['feet'][0]
        if not any(node['valid']):
            warnings.append(f'node {i}: no floor within {FLOOR_SEARCH:g} units; left unusable')


def stand(world, p, hull, mask, drop=1.0):
    """CAI_MoveProbe::CheckStandPosition (server_local 0x629370): flat boxes swept from a
    step above P to DROP steps below it, over the middle half of the hull, split into
    quarters. Both quarters of one diagonal must meet ground. (With NPC field 0x488 bit
    0x10 the engine sweeps one undivided box instead; the builder's NPC does not.)"""
    w, _, _, step = hull
    c = 0.5 * w
    up, down = (p[0], p[1], p[2] + step), (p[0], p[1], p[2] - step * drop)
    for diagonal in ((((-c, -c, 0.0), (0.0, 0.0, 0.0)), ((0.0, 0.0, 0.0), (c, c, 0.0))),
                     (((-c, 0.0, 0.0), (0.0, c, 0.0)), ((0.0, -c, 0.0), (c, 0.0, 0.0)))):
        if all(world.trace(up, down, mins, maxs, mask)['fraction'] < 1.0 for mins, maxs in diagonal):
            return True
    return False


def fits(world, p, hull, mask):
    """CAI_Pathfinder's node check (server_local 0x637570): the hull is not inside
    anything at P, or else a step above it (titans under a low ceiling: mp_airbase)."""
    w, h, _, step = hull
    for z in (p[2], p[2] + step):
        if not world.trace((p[0], p[1], z), (p[0], p[1], z + 0.01), (-w, -w, 0.0), (w, w, h), mask)['start_solid']:
            return True
    return False


def f32(v):
    """V as the engine's 32-bit float."""
    return _F32.unpack(_F32.pack(v))[0]


def _ahead(p, direction, size):
    """P moved SIZE along DIRECTION, rounded as the engine does: hulls that end exactly on
    a stair edge depend on it (ramp fixture)."""
    return f32(p[0] + f32(direction[0] * size)), f32(p[1] + f32(direction[1] * size))


def _blocked(t):
    return t['start_solid'] or t['fraction'] < 1.0


def _move(world, p0, p1, mins, maxs, mask):
    """A forward trace. One that ends on a face leaning very slightly over it (normal z
    between -0.001 and 0) is cut back by 0.001 of its length (server_local 0x626a4d)."""
    t = world.trace(p0, p1, mins, maxs, mask)
    n = t['normal']
    if t['fraction'] > 0.001 and n is not None and -0.001 < n[2] < 0.0:
        t['fraction'] -= 0.001
    if t['fraction'] < 1.0:
        f = f32(t['fraction'])
        t['end'] = tuple(f32(p0[k] + f32(f32(p1[k] - p0[k]) * f)) for k in range(3))
    else:
        t['end'] = p1
    return t


def _follow_floor(world, a, b, start, direction, hull, mask, drop):
    """The gap probe (server_local 0x624cc0): every PROBE_STEP units from A towards B,
    drop the hull from at most a step above the last floor (and never above A) to DROP
    steps below it. Returns (ok, last): whether every probe met a floor, and the last
    resting place (A if there was no probe)."""
    w, h, _, step = hull
    cur, left = a, math.dist(a, b)
    while left >= PROBE_STEP:
        left -= PROBE_STEP
        x, y = _ahead(cur, direction, PROBE_STEP)
        top = min(cur[2] + step, a[2]) + MOVE_HEIGHT_EPSILON
        bottom = min(cur[2], start[2]) - step * drop - MOVE_HEIGHT_EPSILON
        t = world.trace((x, y, top), (x, y, bottom), (-w, -w, 0.0), (w, w, h), mask)
        if t['fraction'] >= 1.0:
            return False, cur
        cur = t['end']
    return True, cur


def _last_floor(world, a, b, direction, hull, mask, drop):
    """The fallback when nothing lies under a move's end (server_local 0x6260f0): walk
    A to B again and return the last drop that met a floor before one that did not, or
    None. Each drop reaches DROP steps below the floor found before it (12 of 12 logged)."""
    w, h, _, step = hull
    left = math.dist(a, b)
    size = min(PROBE_STEP, left)
    (x, y, z), found = a, None
    while size > 0.0 and left >= size:
        left -= size
        x, y = _ahead((x, y), direction, size)
        top, z = min(z + step, a[2]), z - step * drop
        t = world.trace((x, y, top), (x, y, z), (-w, -w, 0.0), (w, w, h), mask)
        if t['fraction'] >= 1.0:
            break
        found, z = t, t['end'][2]
    return found


def _step_up(world, t, pos, goal, start, direction, size, hull, mask, steep, drop):
    """The climb inside CheckStep (server_local 0x6251e0). T is the blocked forward
    trace from POS to GOAL. Returns (ok, pos, goal, blocked): the raised line to come
    down from and whether something stopped it short; if not ok, POS is as far as the
    floor could be followed."""
    w, h, _, step = hull
    mins, maxs = (-w, -w, 0.0), (w, w, h)
    ok, last = _follow_floor(world, pos, t['end'], start, direction, hull, mask, drop)
    if not ok:
        return False, last, None, True
    remaining = size
    if not t['start_solid'] and math.dist(goal, pos) ** 2 > 1.0:
        remaining -= math.dist(t['end'], pos)
        pos = t['end']
        up = world.trace(pos, (pos[0], pos[1], pos[2] + step), mins, maxs, mask)
        if math.dist(up['end'], pos) ** 2 < 0.001:
            return False, last, None, True
        climbed = up['end'][2] - pos[2]
        pos = up['end']
    else:
        pos = (pos[0], pos[1], t['end'][2] + step)
        climbed = step
    end = (*_ahead(pos, direction, remaining), pos[2])
    landing = 2.0 * w / 3.0     # TestGroundMove's minimum landing: a third of the hull's width
    retry = stuck = False
    for _ in range(3):
        f = _move(world, pos, end, mins, maxs, mask)
        stuck = False
        if not f['start_solid'] and (f['fraction'] > 0.01 or math.dist(f['end'], pos) ** 2 >= 1.0):
            if steep:
                if not retry:
                    return True, pos, f['end'], f['fraction'] < 1.0
            elif math.hypot(end[0] - pos[0], end[1] - pos[1]) < landing:
                ahead = (*_ahead(pos, direction, landing), pos[2])
                if world.trace(pos, ahead, mins, maxs, mask)['fraction'] >= 1.0:
                    return True, pos, f['end'], f['fraction'] < 1.0
            elif math.hypot(f['end'][0] - pos[0], f['end'][1] - pos[1]) >= landing:
                return True, pos, f['end'], f['fraction'] < 1.0
        else:
            stuck = t['start_solid']
        retry = True
        climbed *= 0.5
        if climbed < 8.0:
            break
        pos = (pos[0], pos[1], pos[2] - climbed)
        end = (end[0], end[1], pos[2])
    if stuck:                   # the move and the last climb both started inside something
        return False, start, None, True
    return True, pos, t['end'], True


def _check_step(world, start, direction, size, hull, mask, steep):
    """CAI_MoveProbe::CheckStep (server_local 0x626730): one move of SIZE along
    DIRECTION from START (feet). Returns (end, blocked): where the hull ends (START if
    the move failed outright) and whether something stopped it.

    The hull sweeps the whole move at once, climbs at most one step where it is
    stopped, then follows the floor below its path (_follow_floor), whose last height
    sets how deep the final drop looks. The ground check (0x625f00) refuses a floor
    more than half a step above START that is a static prop's and steeper than 45
    degrees.
    """
    w, h, _, step = hull
    mins, maxs = (-w, -w, 0.0), (w, w, h)
    drop = 2.0 if steep else 1.0      # GetStepDownMultiplier (0x635d00) for the builder's NPC
    pos = (start[0], start[1], start[2] + MOVE_HEIGHT_EPSILON)
    goal = (*_ahead(start, direction, size), pos[2])
    t = _move(world, pos, goal, mins, maxs, mask)
    blocked, climbed = False, False
    if _blocked(t):
        climbed = True
        ok, pos, goal, blocked = _step_up(world, t, pos, goal, start, direction, size, hull, mask, steep, drop)
        if not ok:
            return pos, True
    ok, last = _follow_floor(world, pos, goal, start, direction, hull, mask, drop)
    if not ok:
        return last, True
    bottom = last[2] - step * drop - MOVE_HEIGHT_EPSILON - (step * drop if climbed else 0.0)
    down = world.trace(goal, (goal[0], goal[1], bottom), mins, maxs, mask)
    if down['fraction'] >= 1.0:
        down = _last_floor(world, pos, goal, direction, hull, mask, drop)
        if down is None:
            return start, True
    land = down['end']
    if (land[2] - start[2] > 0.5 * step and down['prop'] and down['normal'] is not None and
            down['normal'][2] < GROUND_NORMAL):
        return start, True
    if not stand(world, land, hull, mask, drop):
        return start, True
    return (land[0], land[1], land[2] + MOVE_HEIGHT_EPSILON), blocked


def ground_move(world, start, end, hull, mask):
    """CAI_MoveProbe::TestGroundMove as InitLinks calls it (server_local 0x627350).

    Each CheckStep covers all that is left of the link. One that something stopped
    short still counts if the hull moved 10 units (4 on a steep link), and the rest is
    tried from there; a clean one counts in full even if the fallback drop cut it
    short. The last must be clean, and the walk must end within max(h/2, step + 0.1)
    of END's height.

    A link is steep when its rise squared exceeds a quarter of its run squared
    (ComputeConnection sets NPC flag 0x10): then down traces reach two steps,
    blocked climbs keep what progress they made, and 4 units is enough.
    """
    w, h, _, step = hull
    dx, dy = end[0] - start[0], end[1] - start[1]
    total = f32(math.hypot(dx, dy))
    steep = is_steep(start, end)
    if total == 0.0:            # no steps: only the final height check (stacked nodes fail)
        return abs(start[2] - end[2]) <= max(0.5 * h, step + 0.1)
    direction = (f32(dx / total), f32(dy / total))
    least = 4.0 if steep else 10.0
    pos, clear, blocked = start, 0.0, False
    while total - clear >= 0.001:
        size = f32(total - clear)
        land, blocked = _check_step(world, pos, direction, size, hull, mask, steep)
        moved = math.hypot(land[0] - pos[0], land[1] - pos[1]) if blocked else size
        if blocked and moved < least:
            return False
        clear = f32(clear + moved)
        pos = land
    return not blocked and abs(pos[2] - end[2]) <= max(0.5 * h, step + 0.1)


def _beside(node, index):
    """Where a hull stands for a node (CAI_Node::GetPosition, server_local 0x647f40): above
    it, but at a cover left or right node one and a half hull widths out to that side."""
    x, y = node['origin'][:2]
    if 'side' not in node:
        return x, y
    reach = 3.0 * HULLS[index][0]
    return x + reach * node['side'][0], y + reach * node['side'][1]


def _feet(node, index):
    return (*_beside(node, index), node['feet'][index] + FLOOR_EPSILON)


def is_steep(start, end):
    """ComputeConnection's test for NPC flag 0x10: rise squared over a quarter of run squared."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    return (end[2] - start[2]) ** 2 > 0.25 * (dx * dx + dy * dy)


def walkable(world, a, b, index):
    """The hull walks both ways between two nodes it can use (InitLinks keeps ground
    movement only where each direction succeeds)."""
    hull = HULLS[index]
    mask = hull_mask(*hull[:2])
    pa, pb = _feet(a, index), _feet(b, index)
    return ground_move(world, pa, pb, hull, mask) and ground_move(world, pb, pa, hull, mask)


def usable_hulls(nodes, pairs, world):
    """For each candidate pair, the hulls that pass ComputeConnection's checks at the two
    nodes (server_local 0x6447f0): the hull fits and stands at both.

    The stand check looks one step down, or two if the NPC's steep flag (0x10) is set,
    and that flag is still the one of the last connection tested that got past these
    checks: ComputeConnection sets it only afterwards. So PAIRS must be in the engine's
    order (InitLinks: by node, then neighbour; here each hull is tested both ways).
    """
    checks = []
    for node in nodes:
        row = []
        for index, hull in enumerate(HULLS):
            if not node['valid'][index]:
                row.append(None)
                continue
            p, mask = _feet(node, index), hull_mask(*hull[:2])
            row.append((stand(world, p, hull, mask), stand(world, p, hull, mask, 2.0))
                       if fits(world, p, hull, mask) else None)
        checks.append(row)
    flag, result = False, []
    for i, j in pairs:
        row = []
        for index in range(len(HULLS)):
            a, b = checks[i][index], checks[j][index]
            ok = a is not None and b is not None
            for _ in range(2 if ok else 0):     # there, then back: the rise and run are the same
                if a[flag] and b[flag]:
                    flag = is_steep(_feet(nodes[i], index), _feet(nodes[j], index))
                else:
                    ok = False
            row.append(ok)
        result.append(row)
    return result


def visible(world, a, b, raises=SIGHT_PLAIN + SIGHT_RAISED):
    """CAI_NetworkBuilder::InitVisibility (server_local 0x6437a0): a clear line
    between the nodes' small-hull positions, or between them with either or both
    ends raised by VISIBILITY_RAISE. Brushes, triangles and static props all block it
    (TFO's own pass on mp_airbase, logged pair by pair, December 2026)."""
    pa, pb = ((*_beside(n, VISIBILITY_HULL), n['origin'][2] + n['offsets'][VISIBILITY_HULL]) for n in (a, b))
    for ra, rb in raises:
        if world.sweep((pa[0], pa[1], pa[2] + ra), (pb[0], pb[1], pb[2] + rb), mask=VISIBILITY_MASK) >= 1.0:
            return True
    return False


def _worker_sights(chunk):
    world = _WORKER['world']
    return [_sight(world, a, b) for a, b in chunk]


def _sight(world, a, b):
    """0: not visible, 1: over the plain line, 2: only over a raised one."""
    if visible(world, a, b, raises=SIGHT_PLAIN):
        return 1
    return 2 if visible(world, a, b, raises=SIGHT_RAISED) else 0


def sights(nodes, world, workers=1, load=None):
    """InitVisibility for every pair of nodes within MAX_LINK: per node, (the nodes seen over
    the first, plain line, the nodes seen over any line). The clusters use the first, the
    neighbours the second. WORKERS and LOAD as for build_links."""
    pos = [n['origin'] for n in nodes]
    pairs = [(i, j) for i in range(len(nodes)) for j in range(i + 1, len(nodes)) if math.dist(pos[i], pos[j]) <= MAX_LINK]
    if workers > 1 and load is not None and len(pairs) >= PARALLEL_PAIRS:
        slim = [{k: n[k] for k in ('origin', 'offsets', 'side') if k in n} for n in nodes]
        size = max(1, len(pairs) // (workers * 8))
        chunks = [[(slim[i], slim[j]) for i, j in pairs[k:k + size]] for k in range(0, len(pairs), size)]
        with ProcessPoolExecutor(workers, initializer=_worker_init, initargs=(load,)) as pool:
            results = [r for chunk in pool.map(_worker_sights, chunks) for r in chunk]
    else:
        results = [_sight(world, nodes[i], nodes[j]) for i, j in pairs]
    plain, seen = [set() for _ in nodes], [set() for _ in nodes]
    for (i, j), r in zip(pairs, results):
        if r:
            seen[i].add(j)
            seen[j].add(i)
        if r == 1:
            plain[i].add(j)
            plain[j].add(i)
    return plain, seen


def neighbours(nodes, world, seen=None):
    """Per node, the nodes the engine considers linking (CAI_NetworkBuilder::InitNeighbors,
    server_local 0x6441e0).

    Nodes are taken in index order. A node's row starts from the visible nodes within
    MAX_LINK, except that a node handled earlier counts only if its own finished row
    still holds this one. Then, for each pair of nodes in the row within 22.5 degrees
    of each other as seen from this node (dot >= NEIGHBOUR_DOT, read at RVA 0x64427c),
    the farther leaves the row and this node leaves its row. A node keeps hiding
    farther ones for the rest of its turn even after it has itself been removed.
    """
    if any('offsets' not in n for n in nodes):
        place(nodes, world, [])
    pos = [n['origin'] for n in nodes]
    if seen is None:
        seen = sights(nodes, world)[1]
    rows = [None] * len(nodes)
    for s in range(len(nodes)):
        row = {j for j in seen[s] if rows[j] is None or s in rows[j]}
        rows[s] = row
        dirs = {}
        for j in seen[s]:
            d = math.dist(pos[s], pos[j])
            dirs[j] = (d, [(pos[j][m] - pos[s][m]) / d for m in range(3)])
        for j in sorted(seen[s]):
            if j not in row:
                continue
            dj, uj = dirs[j]
            for k in sorted(seen[s]):
                if k == j or k not in row:
                    continue
                dk, uk = dirs[k]
                if sum(uj[m] * uk[m] for m in range(3)) >= NEIGHBOUR_DOT:
                    far = k if dk >= dj else j
                    row.discard(far)
                    if rows[far] is not None:
                        rows[far].discard(s)
    return rows


def _pair_hulls(world, a, b, usable):
    return [int(usable[h] and walkable(world, a, b, h)) for h in range(len(HULLS))]


_WORKER = {}
PARALLEL_PAIRS = 2000   # below this many candidate links, one process is quicker than starting workers


def _worker_init(load):
    _WORKER['world'] = load()


def _worker_pairs(chunk):
    return [_pair_hulls(_WORKER['world'], a, b, usable) for a, b, usable in chunk]


def build_links(nodes, world, workers=1, load=None, closed=None, seen=None):
    """Link mutual neighbours that some hull can walk between (matches the engine-built graphs).
    With WORKERS > 1 and LOAD (a picklable function returning the same collision world),
    the walk tests run in that many processes; the result is the same. CLOSED, a set, gets
    the neighbours a human cannot walk between, linked for another hull or not. SEEN: per
    node, the nodes visible from it (sights), if already known."""
    near = neighbours(nodes, world, seen)
    pairs = [(i, j) for i in range(len(nodes)) for j in sorted(near[i]) if j > i and i in near[j]]
    usable = usable_hulls(nodes, pairs, world)
    if workers > 1 and load is not None and len(pairs) >= PARALLEL_PAIRS:
        slim = [{k: n[k] for k in ('origin', 'feet', 'side') if k in n} for n in nodes]
        size = max(1, len(pairs) // (workers * 8))
        chunks = [[(slim[i], slim[j], u) for (i, j), u in zip(pairs[k:k + size], usable[k:k + size])]
                  for k in range(0, len(pairs), size)]
        with ProcessPoolExecutor(workers, initializer=_worker_init, initargs=(load,)) as pool:
            results = [h for chunk in pool.map(_worker_pairs, chunks) for h in chunk]
    else:
        results = [_pair_hulls(world, nodes[i], nodes[j], u) for (i, j), u in zip(pairs, usable)]
    if closed is not None:
        closed.update(pair for pair, hulls in zip(pairs, results) if not hulls[0])
    return [(i, j, hulls) for (i, j), hulls in zip(pairs, results) if any(hulls)]


def zones(nodes, links, traverses=None):
    """Per hull, (zone of each node, zone count), and per hull the (zone, zone) pairs that
    one-way traverses reach, as all 17 retail graphs hold them for every hull. A walk link
    for the hull joins zones, numbered in node order. TRAVERSES maps a link (i, j), i < j,
    to its (start, end, traversetype): types TRAVERSE_ONE_WAY let the start's zone reach the
    end's (closed over chains) for every hull; the others join zones for the human hull only."""
    traverses = traverses or {}
    result, reaches = [], []
    for h in range(len(HULLS)):
        parent = list(range(len(nodes)))

        def root(v):
            while parent[v] != v:
                parent[v] = parent[parent[v]]
                v = parent[v]
            return v
        linked, one_way = set(), []
        for i, j, hulls in links:
            traverse = traverses.get((i, j))
            if traverse is not None and hulls[h] != 1:
                if traverse[2] in TRAVERSE_ONE_WAY:
                    one_way.append(traverse[:2])
                if h != 0:
                    continue
                linked.update((i, j))
                if traverse[2] in TRAVERSE_ONE_WAY:
                    continue
            elif not hulls[h]:
                continue
            parent[root(i)] = root(j)
            linked.update((i, j))
        ids, zone = {}, []
        for i, node in enumerate(nodes):
            if not node['valid'][h]:
                zone.append(ZONE_INVALID)
            elif i not in linked:
                zone.append(ZONE_SOLO)
            else:
                zone.append(ids.setdefault(root(i), FIRST_ZONE + len(ids)))
        step = {}
        for a, b in one_way:
            if zone[a] >= FIRST_ZONE and zone[b] >= FIRST_ZONE and zone[a] != zone[b]:
                step.setdefault(zone[a] - FIRST_ZONE, set()).add(zone[b] - FIRST_ZONE)
        reach = set()
        for start in step:
            seen, queue = {start}, [start]
            while queue:
                for nxt in step.get(queue.pop(), ()):
                    if nxt not in seen:
                        seen.add(nxt)
                        queue.append(nxt)
            reach |= {(start, z) for z in seen if z != start}
        result.append((zone, len(ids)))
        reaches.append(reach)
    return result, reaches


def _qsort(items, greater):
    """The C runtime's qsort (MSVC, as linked into Respawn's builder) with a comparator that
    is 1 when GREATER(a, b) and 0 otherwise. Lists of up to 8 come out sorted; in longer ones
    the partition takes every item below the pivot for one equal to it and leaves it out of
    both halves, so those stay in whatever order the partition left them."""
    a = list(items)
    if len(a) < 2:
        return a
    stack, lo, hi = [], 0, len(a) - 1
    while True:
        if hi - lo + 1 <= 8:
            top = hi
            while top > lo:
                best = lo
                for p in range(lo + 1, top + 1):
                    if greater(a[p], a[best]):
                        best = p
                a[best], a[top] = a[top], a[best]
                top -= 1
        else:
            mid = lo + (hi - lo + 1) // 2
            for x, y in ((lo, mid), (lo, hi), (mid, hi)):
                if greater(a[x], a[y]):
                    a[x], a[y] = a[y], a[x]
            low, high = lo, hi
            while True:
                stopped = False
                if mid > low:
                    while True:
                        low += 1
                        if low >= mid:
                            break
                        if greater(a[low], a[mid]):
                            stopped = True
                            break
                if not stopped:
                    while True:
                        low += 1
                        if low > hi or greater(a[low], a[mid]):
                            break
                while True:
                    high -= 1
                    if high <= mid or not greater(a[high], a[mid]):
                        break
                if high < low:
                    break
                a[low], a[high] = a[high], a[low]
                if mid == high:
                    mid = low
            high += 1
            if mid < high:
                while True:
                    high -= 1
                    if high <= mid or greater(a[high], a[mid]):
                        break
            if mid >= high:
                while True:
                    high -= 1
                    if high <= lo or greater(a[high], a[mid]):
                        break
            if high - lo >= hi - low:
                if lo < high:
                    stack.append((lo, high))
                if low < hi:
                    lo = low
                    continue
            else:
                if low < hi:
                    stack.append((low, hi))
                if lo < high:
                    hi = high
                    continue
        if not stack:
            return a
        lo, hi = stack.pop()


def _distance2(point, centre):
    x, y, z = (f32(c - p) for c, p in zip(centre, point))
    return f32(f32(f32(x * x) + f32(y * y)) + f32(z * z))


def clusters(nodes, links, world, zone=None, closed=(), plain=None):
    """Group nodes as Respawn's builder does ("Initializing clusters...", decoded from TF2's
    server.dll, RVA 0x38f020 and 0x38cf30, which still holds it; December 2026):

    1. In index order, a node lists the clusters of the nodes it sees over the plain line
       (PLAIN, from sights), in the order of those nodes, sorts them by distance to their
       centre with a comparator that never answers "less" (_qsort: lists longer than 8 come
       out partly unsorted), and joins the first that takes it, or starts a new cluster.
       A cluster takes a node if it sees every member and, for each, the lower of the two
       walks to the higher for a human (cluster_pair), they share ZONE (the human walk zone)
       and are not neighbours without a human link (CLOSED, from build_links, or a link for
       other hulls only: the link stage leaves that answer for the pair).
    2. Once more in index order, a node lists the clusters of the nodes it sees, nearer than
       its own, nearest first (a plain insertion), and moves to the first that takes it. The
       last member fills the hole it leaves.

    Centres are 32-bit floats, updated as the engine does on every change. With the sort's
    flaw this matches retail's clusters, member order included, on mp_box, mp_npe, mp_mia,
    mp_nest2 and mp_airbase (all 322); before it, maps with more than 128 clusters missed about
    2% of nodes, the ones with more than 8 candidate clusters. Without PLAIN every pair within
    MAX_LINK counts as seen (cluster_pair still tests the line)."""
    pos = [tuple(f32(v) for v in n['origin']) for n in nodes]
    if plain is None:
        plain = [{j for j in range(len(nodes)) if j != i and math.dist(pos[i], pos[j]) <= MAX_LINK}
                 for i in range(len(nodes))]
    dead = set(closed) - {(i, j) for i, j, hulls in links if hulls[0]}
    dead |= {(i, j) for i, j, hulls in links if not hulls[0]}
    known = {}

    def takes(members, i):
        for j in members:
            if j not in plain[i]:
                return False
            pair = (min(i, j), max(i, j))
            if pair not in known:
                known[pair] = ((zone is None or zone[pair[0]] == zone[pair[1]]) and pair not in dead and
                               cluster_pair(world, nodes[pair[0]], nodes[pair[1]]))
            if not known[pair]:
                return False
        return True

    owner, groups, centres = [-1] * len(nodes), [], []

    def add(k, i):
        members = groups[k]
        count, share = f32(len(members)), f32(1.0 / (len(members) + 1))
        centres[k] = tuple(f32(f32(f32(c * count) + p) * share) for c, p in zip(centres[k], pos[i]))
        members.append(i)
        owner[i] = k

    for i in range(len(nodes)):
        found = []
        for j in sorted(plain[i]):
            if owner[j] >= 0 and owner[j] not in found:
                found.append(owner[j])
        far = {k: _distance2(pos[i], centres[k]) for k in found}
        for k in _qsort(found, lambda a, b: far[a] > far[b]):
            if takes(groups[k], i):
                add(k, i)
                break
        else:
            owner[i] = len(groups)
            groups.append([i])
            centres.append(pos[i])
    for i in range(len(nodes)):
        old = owner[i]
        own, nearer = _distance2(pos[i], centres[old]), []
        for j in sorted(plain[i]):
            k = owner[j]
            if k == old or any(q == k for q, _ in nearer):
                continue
            d = _distance2(pos[i], centres[k])
            if own > d:
                at = next((n for n, (_, e) in enumerate(nearer) if e > d), len(nearer))
                nearer.insert(at, (k, d))
        for k, _ in nearer:
            if takes(groups[k], i):
                members = groups[old]
                count = f32(len(members))
                if len(members) > 1:
                    share = f32(1.0 / (len(members) - 1))
                    centres[old] = tuple(f32(f32(f32(c * count) - p) * share) for c, p in zip(centres[old], pos[i]))
                members[members.index(i)] = members[-1]
                members.pop()
                add(k, i)
                break
    return owner, groups, centres


def cluster_pair(world, member, node):
    """Whether MEMBER lets NODE into its cluster: at most MAX_LINK apart, the first of
    InitVisibility's lines clear (no raised retries), and a human walk from MEMBER to NODE.
    The walk back does not matter."""
    if (math.dist(member['origin'], node['origin']) > MAX_LINK or not member['valid'][0] or not node['valid'][0]
            or not visible(world, member, node, raises=SIGHT_PLAIN)):
        return False
    hull = HULLS[0]
    return ground_move(world, _feet(member, 0), _feet(node, 0), hull, hull_mask(*hull[:2]))


def join_clusters(nodes, links, groups, world):
    """The human-only links Respawn's tools add after grouping: each member in list order
    links to every member it cannot reach over links inside the cluster, if a human can walk
    there. Returns (start, end) pairs; the start can be the higher index. Retail has 449 on
    17 maps, all inside clusters that fall apart without them."""
    owner = {i: k for k, members in enumerate(groups) for i in members}
    inside = {i: set() for i in owner}
    for i, j, hulls in links:
        if hulls[0] and owner[i] == owner[j]:
            inside[i].add(j)
            inside[j].add(i)
    added, hull = [], HULLS[0]
    mask = hull_mask(*hull[:2])

    def flood(start):
        found, queue = {start}, [start]
        while queue:
            new = inside[queue.pop()] - found
            found |= new
            queue += new
        return found
    for members in groups:
        for i in members:
            reached = flood(i)
            if len(reached) == len(members):
                break
            for j in members:
                if j not in reached and ground_move(world, _feet(nodes[i], 0), _feet(nodes[j], 0), hull, mask):
                    added.append((i, j))
                    inside[i].add(j)
                    inside[j].add(i)
                    reached = flood(i)
    return added


def order_links(links, traverses, joins):
    """Every link as retail writes them: by start node, its traverses first, then its walk
    links by end node, then the cluster joins. Returns (start, end, hulls, way), way 255 for
    a traverse only its start can take (all 270 on the retail maps)."""
    out = []
    for i, j, hulls in links:
        traverse = traverses.get((i, j))
        if traverse is None:
            out.append(((i, 1, j), (i, j, hulls, 0)))
        else:
            start, end, kind = traverse
            out.append(((start, 0, end), (start, end, hulls, 255 if kind in TRAVERSE_ONE_WAY else 0)))
    out += [((i, 2, n), (i, j, [1, 0, 0, 0, 0], 0)) for n, (i, j) in enumerate(joins)]
    return [link for _, link in sorted(out, key=lambda item: item[0])]


def cluster_links(links, owner, groups, centres, leaving=None):
    """Cluster links as Respawn's builder makes them ("Determining cluster links...", TF2
    server.dll RVA 0x38eb40): (a, b, redundant, moves a to b, moves b to a), the moves being
    the human values of the node links between them, per direction.

    Cluster by cluster, its members' links in order (a node's traverses first): a link a
    human can take from this member to another cluster adds its move to the cluster link
    between them, made on first use; one made over a one-way link holds no way back until a
    link back is found. When a cluster is done, of two of its cluster links within 22.5
    degrees of each other, seen from it, whose far ends are joined by a two-way cluster link
    made so far, the longer is redundant. LEAVING, a list, gets per cluster the links it can
    be left by, in the order they reached it."""
    beside = [[] for _ in owner]
    for i, j, hulls, way in links:
        if hulls[0]:
            rank = int(hulls[0] == 1)       # traverses come first for both their nodes
            beside[i].append((rank, j, hulls[0], bool(way)))
            beside[j].append((rank, i, 0 if way else hulls[0], bool(way)))
    made, lists = [], [[] for _ in groups]

    def other(e, k):
        return made[e][1] if made[e][0] == k else made[e][0]

    for k, members in enumerate(groups):
        for i in members:
            for _, j, move, one_way in sorted(beside[i], key=lambda item: item[0]):
                q = owner[j]
                if q == k or not move:
                    continue
                e = next((e for e in lists[k] if (made[e][4] and other(e, k) == q) or
                          (not made[e][4] and made[e][0] == k and made[e][1] == q)), None)
                if e is None:
                    e = next((e for e in lists[q] if not made[e][4] and made[e][0] == q and made[e][1] == k), None)
                    if e is not None:
                        lists[k].append(e)
                if e is None:
                    made.append([k, q, 0, move, 0 if one_way else move])
                    lists[k].append(len(made) - 1)
                    if not one_way:
                        lists[q].append(len(made) - 1)
                elif made[e][0] == k:
                    made[e][3] |= move
                else:
                    made[e][4] |= move
        mine = lists[k]
        for x in mine:
            if made[x][2]:
                continue
            t = other(x, k)
            dt = math.dist(centres[t], centres[k])
            for y in mine:
                if y == x or made[y][2]:
                    continue
                q = other(y, k)
                if not any(made[z][4] and other(z, q) == t for z in lists[q]):
                    continue
                dq = math.dist(centres[q], centres[k])
                if NEIGHBOUR_DOT * max(dt, 1e-9) * max(dq, 1e-9) <= sum(
                        (centres[t][m] - centres[k][m]) * (centres[q][m] - centres[k][m]) for m in range(3)):
                    made[x if dt > dq else y][2] = 1
    if leaving is not None:
        leaving[:] = lists
    return [tuple(e) for e in made]


def mark_unfit(nodes, links, world):
    """Retail zone 2, "doesn't fit" (Respawn's tools; TFO's builder writes universal zones):
    a node with no link for a hull, where the whole hull, raised by its step height above the
    node's resting height for that hull, starts in solid (the hull's move mask). The node is
    then not valid for that hull. Measured on retail mp_airbase: every hull's zones 1 and 2
    match but one titan node."""
    linked = [set() for _ in HULLS]
    for i, j, hulls in links:
        for h, value in enumerate(hulls):
            if value:
                linked[h].update((i, j))
    for i, node in enumerate(nodes):
        x, y, z = node['origin']
        for h, (w, height, lift, step) in enumerate(HULLS):
            if i in linked[h] or not node['valid'][h]:
                continue
            p = (x, y, z + node['offsets'][h] - lift + step)
            # a quarter-unit move: the trace's start-solid flag for the box at P
            if world.trace(p, (x + 0.25, y, p[2]), (-w, -w, 0.0), (w, w, height), hull_mask(w, height))['start_solid']:
                node['valid'][h] = False


def enclosure(world, node, index):
    """The node's safety value for hull INDEX (0 human, 4 titan) before the indoor factor and
    rounding (constants above). A ray that starts in solid gets the engine trace's fraction."""
    w, h = HULLS[index][:2]
    x, y, z = node['origin']
    total = 0.0
    for k in range(16):
        dx, dy = SAFETY_DIRECTIONS[k % 8]
        n = math.hypot(dx, dy)
        start = (x + dx * w, y + dy * w, z + (h if k < 8 else h * 0.5))
        end = (start[0] + dx / n * SAFETY_REACH, start[1] + dy / n * SAFETY_REACH, start[2])
        total += SAFETY_SIDE * min(1.0, max(0.0, 1.0 - world.ray(start, end, SAFETY_MASK))) ** 3
    up = world.ray((x, y, z + h), (x, y, z + h + SAFETY_UP), SAFETY_MASK)
    return total + SAFETY_CEILING * min(1.0, max(0.0, 1.0 - up)) ** 2


def safety_byte(node, slot):
    """The node byte for enclosed[SLOT] (0 human, 1 titan)."""
    value = node.get('enclosed', (10.0, 10.0))[slot]
    if node.get('flags', 0) & NODE_INDOOR:
        value *= SAFETY_INDOOR
    return whole(value)


def cluster_safety(nodes, members, zone):
    """A cluster's last byte (TF2 server.dll RVA 0x386b10): the median human safety byte of
    the members that fit the human hull, the two middle ones averaged and rounded."""
    values = sorted(safety_byte(nodes[m], 0) for m in members if zone[m] != ZONE_INVALID)
    if not values:
        return 0
    half = len(values) // 2
    if len(values) % 2:
        return values[half]
    return math.floor((values[half - 1] + values[half]) * 0.5 + 0.5)


def whole(value):
    return min(10, max(0, math.floor(value + 0.5)))


def spectre_areas(nodes, links):
    """Nodes that get retail's flag 0x4000000: everything the human hull and the spectre's
    (slot 3) can both walk to from a spectre node. Exact on all 17 retail graphs given
    their links: 1966 nodes on 8 maps, none missed, none extra (the other 9 have no
    spectre nodes)."""
    beside = [[] for _ in nodes]
    for i, j, hulls in links:
        if hulls[0] == 1 and hulls[3] == 1:
            beside[i].append(j)
            beside[j].append(i)
    queue = [i for i, n in enumerate(nodes) if n.get('flags', 0) & NODE_SPECTRE]
    found = set(queue)
    while queue:
        for j in beside[queue.pop()]:
            if j not in found:
                found.add(j)
                queue.append(j)
    return sorted(found)


def generate(nodes, world, workers=1, load=None, extra_links=()):
    """Place nodes, link them and group them; returns what serialize() writes. EXTRA_LINKS
    (start, end, hulls[, traversetype]) replace any walk link between the same nodes (retail
    traverse links hold only the move value: 123 of 123 on mp_airbase and mp_boneyard)."""
    warnings = []
    place(nodes, world, warnings)
    plain, seen = sights(nodes, world, workers, load)
    closed = set()
    links = build_links(nodes, world, workers, load, closed, seen)
    traverses = {}
    if extra_links:
        merged = {(i, j): list(h) for i, j, h in links}
        for i, j, hulls, *kind in extra_links:
            key = (min(i, j), max(i, j))
            merged[key] = list(hulls)
            if kind:
                traverses[key] = (i, j, kind[0])
        links = [(i, j, merged[(i, j)]) for i, j in sorted(merged)]
    mark_unfit(nodes, links, world)
    zone_table, reaches = zones(nodes, links, traverses)
    for i in spectre_areas(nodes, links):
        nodes[i]['flags'] = nodes[i].get('flags', 0) | NODE_SPECTRE_AREA
    for node in nodes:      # every node, linked or not (no test in TF2's 0x390ae0)
        node['enclosed'] = tuple(enclosure(world, node, h) for h in (0, 4))
    owner, groups, centres = clusters(nodes, links, world, zone_table[0][0], closed, plain)
    ordered = order_links(links, traverses, join_clusters(nodes, links, groups, world))
    links = [(i, j, hulls) for i, j, hulls, _ in ordered]
    leaving = []
    pairs = cluster_links(ordered, owner, groups, centres, leaving)
    return {'nodes': nodes, 'links': links, 'one_way': {(i, j) for i, j, _, way in ordered if way},
            'zones': zone_table, 'reach': reaches, 'owner': owner, 'clusters': groups, 'centres': centres,
            'cluster_links': pairs, 'leaving': leaving, 'warnings': warnings}


def serialize(revision, crc, graph):
    nodes, zone_table, owner = graph['nodes'], graph['zones'], graph['owner']
    out = bytearray(struct.pack('<4I', VERSION, revision, crc, len(nodes)))
    for i, node in enumerate(nodes):
        out += struct.pack('<9f', *node['origin'], node['yaw'], *node['offsets'])
        # Safety, per hull: only the human and titan slots are set, the rest keep the 10 of
        # CAI_Node's constructor (TFO's builder leaves all five there).
        human, titan = safety_byte(node, 0), safety_byte(node, 1)
        out += struct.pack(NODE_TAIL, NODE_GROUND, node.get('flags', 0), *(zone_table[h][0][i] for h in range(len(HULLS))),
                           human, 10, 10, 10, titan, owner[i], node.get('hint', -1),
                           *graph.get('script_bits', [0] * len(nodes))[i].to_bytes(8, 'little'))
    out += struct.pack('<I', len(graph['links']))
    for i, j, hulls in graph['links']:
        out += struct.pack('<hhB5B', i, j, 255 if (i, j) in graph.get('one_way', ()) else 0, *hulls)
    out += struct.pack('<%di' % len(nodes), *(node.get('nodeid', 0) for node in nodes))
    hints = graph.get('hints', ())
    out += struct.pack('<h', len(hints))            # traverse records
    for hint in hints:
        out += struct.pack('<4fi', *hint)
    reaches = graph.get('reach') or [set()] * len(zone_table)
    for (_, count), reach in zip(zone_table, reaches):   # zone reachability: bit a * count + b
        bits = count * count
        words = (bits + 31) // 32
        value = sum(1 << (z * count + z) for z in range(count)) | sum(1 << (a * count + b) for a, b in reach)
        out += struct.pack('<ihh', count, bits, words)
        out += struct.pack('<%dI' % words, *((value >> (32 * k)) & 0xffffffff for k in range(words)))
    centres, pairs = graph['centres'], graph['cluster_links']
    leaving = graph.get('leaving')     # per cluster, the links it can be left by
    if leaving is None:
        leaving = [[] for _ in centres]
        for k, (a, b, _, _, back) in enumerate(pairs):
            leaving[a].append(k)
            if back:
                leaving[b].append(k)
    out += struct.pack('<i', len(graph['clusters']))
    for index, (members, centre) in enumerate(zip(graph['clusters'], centres)):
        mine = leaving[index]
        out += struct.pack('<iB3fi', index, 0, *centre, len(members))
        out += struct.pack('<%dh' % len(members), *members)
        out += struct.pack('<i', len(mine)) + struct.pack('<%dh' % len(mine), *mine)
        # Retail: the members' median human safety (0 in TFO-built graphs)
        out += struct.pack('<B', cluster_safety(nodes, members, zone_table[0][0]))
    out += struct.pack('<i', len(pairs))
    for a, b, *tail in pairs:
        span = _distance2(centres[a], centres[b])
        out += struct.pack('<hhf3B', a, b, f32(math.sqrt(span)), *tail)
    out += struct.pack('<i', TRAILER)
    return bytes(out)


def read_graph(data):
    """Parse a v54 AIN completely; raises ValueError unless every byte is consumed."""
    if len(data) >= 4 and struct.unpack_from('<I', data)[0] != VERSION:
        raise ValueError(f'AIN version {struct.unpack_from("<I", data)[0]}, expected {VERSION}')
    graph, offset = parse_graph(data)
    if offset != len(data):
        raise ValueError(f'{len(data) - offset} bytes after the AIN trailer')
    return graph


def parse_graph(data):
    """The part versions 54 (TF1) and 57 (TF2, build_tf2_ain) share, and where it ends."""
    offset = 0

    def take(fmt):
        nonlocal offset
        values = struct.unpack_from('<' + fmt, data, offset)
        offset += struct.calcsize('<' + fmt)
        return values
    try:
        version, revision, crc, count = take('4I')
        nodes = [take(NODE_TAIL[1:].replace('B', '9fB', 1)) for _ in range(count)]
        links = [take('hhB5B') for _ in range(take('I')[0])]
        per_node = take('%di' % count)
        hints = [take('4fi') for _ in range(take('h')[0])]
        hull_zones = []
        for _ in HULLS:
            zone_count, bits, words = take('ihh')
            hull_zones.append((zone_count, bits, take('%dI' % words)))
        groups = []
        for _ in range(take('i')[0]):
            index, flag, x, y, z, members = take('iB3fi')
            group_nodes = take('%dh' % members)
            group_links = take('%dh' % take('i')[0])
            groups.append({'index': index, 'flag': flag, 'centre': (x, y, z), 'nodes': group_nodes,
                           'links': group_links, 'tail': take('B')[0]})
        cluster_links = [take('hhf3B') for _ in range(take('i')[0])]
        trailer, = take('i')
    except struct.error as exc:
        raise ValueError(f'truncated AIN: {exc}') from exc
    return {'version': version, 'revision': revision, 'crc': crc, 'nodes': nodes, 'links': links,
            'per_node': per_node, 'hints': hints, 'hull_zones': hull_zones, 'clusters': groups,
            'cluster_links': cluster_links, 'trailer': trailer}, offset


def is_standing_entity(ent):
    """True for an entity whose model collision stood when Respawn built the graphs: the
    mega turrets, the control panels, prop_physics where it spawns (before it settles;
    server_removes then drops the client-side ones), and prop_dynamic with VPHYSICS
    collision (solid 6) on the server, in its spawn pose (retail mp_airbase's intro doors
    closed). Not client-side dynamic props (clientside 1) or other solid types
    (mp_airbase's whistle tower, solid 8, whose .phy is one 2414-unit hull).
    Debris physics props (spawnflag 4) count: in game a line under the safety mask stops
    on mp_nest2's debris cones (retail/snapshot/, 19 December 2026). Retail mp_airbase's
    crate on a generator (node 1136, spawnflags 5), which an earlier rule left out as
    debris, is a box_metal, and the server removes it as client-side."""
    cls = ent.get('classname')
    if cls == 'prop_physics' or cls in NPC_TURRETS or cls == 'prop_control_panel':
        return True
    return cls == 'prop_dynamic' and ent.get('solid', '6') == '6' and ent.get('clientside', '0') != '1'


def mdl_hull(data):
    """A studio model's collision box (studiohdr_t hull_min, hull_max), or None."""
    if not data or len(data) < 128 or data[:4] != b'IDST':
        return None
    values = struct.unpack_from('<6f', data, 104)
    return values[:3], values[3:]


def server_removes(ent, hull):
    """True for a prop_physics the server deletes as it spawns: client-side only.

    TFO server_local.dll 0x488fa5-0x4890ea (sha256 8dabdd4f46218bdd...), Source's
    CPhysicsPropMultiplayer::Spawn and GetAutoMultiplayerPhysicsMode: physicsmode 0
    (autodetect) becomes 3 (client side) when the collision box (the model's hull, which
    GetBoundingMins/Maxs give in game) holds less than sv_pushaway_clientside_size cubed,
    2 (non-solid) when the mass is under 8, else 1 (solid); mode 3 is removed unless
    spawnflag 0x2000 forces it onto the server. In game (TFO, 19 December 2026,
    retail/snapshot/) this splits every retail prop_physics of mp_nest2, mp_airbase,
    mp_outpost_207 and mp_boneyard, 510 in all: 283 removed (low cones, small and metal
    boxes, gas tanks, paint cans, rubble) and 227 kept (barrels, large boxes, pelican
    cases). The ConVar's value, 30, is fitted to that split (cubes 29.8 to 30.7)."""
    if ent.get('classname') != 'prop_physics':
        return False
    try:
        mode = int(ent.get('physicsmode') or 0)
        flags = int(ent.get('spawnflags') or 0)
        scale = float(ent.get('scale') or 1.0)
    except ValueError:
        return False
    if flags & SF_PHYSPROP_FORCE_SERVER_SIDE:
        return False
    if mode == 0:
        if hull is None:
            return False
        size = [(hull[1][k] - hull[0][k]) * scale for k in range(3)]
        return size[0] * size[1] * size[2] < PUSHAWAY_CLIENTSIDE_SIZE ** 3
    return mode == 3


def entity_props(bsp, inventory, roots):
    """The standing entities (is_standing_entity) as props (model, origin, angles, scale,
    contents) and their models' PHY pieces (None: not found).

    TFO's TraceLine hits these only with CONTENTS_MONSTER (0x2000000) added to the mask,
    and then gives retail's safety byte where our traces did not: on retail mp_boneyard
    all 146 differing node bytes, mp_airbase 41 of 52, mp_outpost_207 41 of 44, every
    control equal (19 December 2026, retail/rays-*-monster). The turrets alone fixed 88
    of boneyard's 89 short bytes; a barrel there and airbase's closed intro doors gave the
    rest. Physics props are taken where the entity lump puts them: in game they settle
    and two airbase rays then differ from retail."""
    with bsp.open('rb') as stream:
        entry = inventory['lumps'][40]
        stream.seek(entry['offset'])
        pak = stream.read(entry['length'])
    archive = None
    if pak:
        try:
            archive = zipfile.ZipFile(io.BytesIO(pak))
        except zipfile.BadZipFile:
            archive = None
    packed = {i.filename.lower(): i for i in archive.infolist()} if archive else {}

    def read(name):
        if name in packed:
            return archive.read(packed[name])
        for root in roots:
            if (Path(root) / name).is_file():
                return (Path(root) / name).read_bytes()
        return None
    props, collision, hulls = [], {}, {}
    for ent in entities(bsp, inventory):
        if not is_standing_entity(ent) or not ent.get('model', '').lower().endswith('.mdl'):
            continue
        model = ent['model'].lower().replace('\\', '/')
        if model not in hulls:
            hulls[model] = mdl_hull(read(model))
        if server_removes(ent, hulls[model]):
            continue
        if model not in collision:
            # A model found without a .phy has no collision (retail fans, lamps, screens):
            # []. None: the model itself was not found.
            data = read(model[:-4] + '.phy')
            found = data or model in packed or any((Path(root) / model).is_file() for root in roots)
            collision[model] = phy_pieces(data) if data else [] if found else None
        try:
            origin = tuple(float(v) for v in ent.get('origin', '0 0 0').split())
            angles = tuple(float(v) for v in ent.get('angles', '0 0 0').split())
        except ValueError:
            continue
        props.append((model, origin, angles, float(ent.get('scale') or 1.0), ENTITY_CONTENTS))
    return props, collision


def load_world(bsp, roots, warnings=None):
    """The collision world of BSP: world brushes and triangles plus static props, whose
    .phy is looked up in the pakfile and ROOTS, and the standing entities (entity_props).
    Returns (world, props)."""
    bsp = Path(bsp)
    inventory = inspect(bsp)
    world = Collision(load_records(bsp, inventory))
    props, collision = static_props(bsp, inventory, roots)
    add_props(world, props, collision, [] if warnings is None else warnings)
    standing, standing_collision = entity_props(bsp, inventory, roots)
    if warnings is not None:
        # A custom map that places a retail turret or barrel does not ship its model; the
        # game loads it from its own archives. Without the .phy the safety rays miss it.
        for model in sorted({m for m, *_ in standing if standing_collision[m] is None}):
            warnings.append(f'{model}: model not found; its turret or physics/dynamic prop entities do not '
                            "block the safety rays (pass --models with the game's models, such as TFO's assets_dump)")
    add_props(world, [p for p in standing if standing_collision[p[0]]], standing_collision, [])
    world.use_native()
    return world, props


def brush_volumes(records, ents, classname):
    """The convex brushes of every CLASSNAME brush entity, as plane lists (normal, d) in world
    space; a point is inside one when n.p <= d for every plane. Brush model k's collision is
    the cell after the XY grid cells and model 0's (one cell per model)."""
    if not records.get(85) or not records.get(86):
        return []
    grid = records[85][0]
    base, first = grid[6], grid[3] * grid[4]
    cells, sets = records[86], records.get(87, [])
    volumes = []
    for ent in ents:
        model = ent.get('model', '')
        if ent.get('classname') != classname or not model.startswith('*') or first + int(model[1:]) >= len(cells):
            continue
        origin = [float(v) for v in ent.get('origin', '0 0 0').split()]
        start, count = cells[first + int(model[1:])]
        for k in range(start, start + count):
            _, n, word = sets[k]
            words = [word] if n == 1 else [p for (p,) in records[89][(word >> 8) & 0xffff:((word >> 8) & 0xffff) + n]]
            for prim in words:
                if prim >> 24 != PRIMITIVE_BRUSH:
                    continue
                b = records[92][(prim >> 8) & 0xffff]
                planes = []
                for axis in range(3):
                    for sign in (1, -1):
                        normal = [0.0, 0.0, 0.0]
                        normal[axis] = float(sign)
                        planes.append((tuple(normal), sign * b[axis] + b[axis + 6]))
                for j in range(b[4]):
                    offset = b[9] + j
                    p = records[1][base + offset - records[93][offset][0]]
                    planes.append((tuple(p[:3]), p[3]))
                volumes.append([(nv, d + sum(nv[a] * origin[a] for a in range(3))) for nv, d in planes])
    return volumes


def inside_volumes(point, volumes):
    return any(all(sum(nv[a] * point[a] for a in range(3)) <= d for nv, d in v) for v in volumes)


def load_world_only(bsp, roots):
    return load_world(bsp, roots)[0]


def unpickle_world(blob):
    """A worker's copy of the world the main process decoded (decoding the BSP again takes
    tens of seconds on a large map, unpickling about one)."""
    world = pickle.loads(blob)
    world.use_native()
    return world


def build(bsp, model_roots=(), flight_profile=None, workers=None, traverse_profile=None):
    """Generate a graph for BSP. Static prop collision comes from each model's .phy,
    looked up in the BSP pakfile, then MODEL_ROOTS, then beside the map (<mod>/ and
    <mod>/assets/ for a BSP in <mod>/maps/). FLIGHT_PROFILE (tf1_flight_profile.py)
    adds the dropship bits and the titan's exact impact offset to the flight bits.
    WORKERS processes test the links (default: one per CPU, for maps with many links).
    TRAVERSE_PROFILE (tf1_traverse_profile.py) adds each traverse's node pair as retail
    graphs have them; without it the graph holds the entity nodes only, as TFO builds it."""
    bsp = Path(bsp)
    inventory = inspect(bsp)
    if inventory['version_raw'] != 29:
        raise ValueError('AIN v54 graphs are for v29 (TF1/TFO) maps')
    ents = entities(bsp, inventory)
    nodes = find_nodes(ents)
    roots = list(model_roots) + [bsp.parent.parent, bsp.parent.parent / 'assets']
    prop_warnings = []
    world, props = load_world(bsp, roots, prop_warnings)
    traverses = find_traverses(ents)
    extra_links = []
    if traverse_profile is not None:
        first = len(nodes)
        added, pairs = traverse_nodes(traverses, traverse_profile, world,
                                      max((n['nodeid'] for n in nodes), default=0) + 1, prop_warnings,
                                      traverse_tilts(ents))
        nodes += added
        if len(nodes) > 32767:
            raise ValueError('more than 32767 nodes with the traverse nodes')
        extra_links = [(first + i, first + j, hulls, kind) for i, j, hulls, kind in pairs]
    graph = generate(nodes, world, workers or os.cpu_count() or 1,
                     functools.partial(unpickle_world, pickle.dumps(world, protocol=pickle.HIGHEST_PROTOCOL)),
                     extra_links)
    indoor = brush_volumes(load_records(bsp, inventory), ents, 'trigger_indoor_area')
    for node in nodes:      # placed, as retail tests them
        if inside_volumes(node['origin'], indoor):
            node['flags'] = node.get('flags', 0) | NODE_INDOOR
    graph['hints'] = traverses
    walked = {n for i, j, hulls in graph['links'] if 1 in (hulls[0], hulls[3]) for n in (i, j)}
    for start, *_ in extra_links:       # every one of retail's 1,425 start nodes has a walk link
        if start not in walked:
            x, y, z, *_ = traverses[nodes[start]['hint']]
            graph['warnings'].append(f'traverse at {x:g} {y:g} {z:g}: nothing can walk to its start; move it back '
                                     'from the edge, onto floor with info_nodes near it')
    graph['warnings'][:0] = prop_warnings
    from tf1_flight import Analysis
    points = [dict(e, origin=tuple(float(v) for v in e.get('origin', '0 0 0').split())) for e in ents
              if e.get('classname') in ('info_hardpoint', 'info_spawnpoint_flag')]
    graph['script_bits'], flight = Analysis(nodes, graph['links'], world, points, flight_profile).run()
    if traverses and traverse_profile is None:
        graph['warnings'].append(f'no traverse profile: soldiers will not use the {len(traverses)} traverse entities')
    if flight_profile is None:
        graph['warnings'].append('no flight profile: dropship bits left empty, titan impact offset taken as zero')
    crc = calculate(bsp)
    data = serialize(crc['revision'], crc['entity_crc'], graph)
    report = {'nodes': len(nodes), 'links': len(graph['links']), 'clusters': len(graph['clusters']),
              'zones': [count for _, count in graph['zones']], 'collision_brushes': world.world_brushes,
              'collision_triangles': world.triangles, 'flight_bits': flight,
              'static_props': len(props), 'prop_pieces': len(world.brushes) - world.world_brushes,
              'revision': crc['revision'], 'entity_crc': crc['entity_crc'], 'warnings': graph['warnings']}
    return data, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bsp', type=Path, nargs='?')
    parser.add_argument('--output', type=Path, help='default: graphs/<map>.ain beside the BSP')
    parser.add_argument('--force', action='store_true', help='replace an existing graph')
    parser.add_argument('--inspect', type=Path, metavar='AIN', help='parse a graph and print its counts')
    parser.add_argument('--flight-profile', type=Path, metavar='JSON',
                        help='profile from tf1_flight_profile.py (game-derived; keep it local)')
    parser.add_argument('--traverse-profile', type=Path, metavar='JSON',
                        help='profile from tf1_traverse_profile.py (game-derived; keep it local): '
                             'adds traverse node pairs as retail graphs have them')
    parser.add_argument('--models', type=Path, action='append', default=[], metavar='DIR',
                        help='folder holding models/*.phy for static props (repeatable); the BSP pakfile, '
                             '<mod>/ and <mod>/assets/ beside a <mod>/maps/ BSP are always searched')
    parser.add_argument('--workers', type=int, help='processes for the link tests (default: one per CPU)')
    args = parser.parse_args()
    if args.inspect:
        g = read_graph(args.inspect.read_bytes())
        print(json.dumps({'revision': g['revision'], 'crc': g['crc'], 'nodes': len(g['nodes']),
                          'links': len(g['links']), 'hints': len(g['hints']),
                          'zones': [z[0] for z in g['hull_zones']], 'clusters': len(g['clusters']),
                          'cluster_links': len(g['cluster_links']), 'trailer': g['trailer']}, indent=2))
        return 0
    if args.bsp is None:
        parser.error('give a BSP to generate from, or --inspect AIN')
    profile = json.loads(args.flight_profile.read_text()) if args.flight_profile else None
    traverse = json.loads(args.traverse_profile.read_text()) if args.traverse_profile else None
    data, report = build(args.bsp, args.models, profile, args.workers, traverse)
    output = args.output or args.bsp.parent / 'graphs' / (args.bsp.stem + '.ain')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('wb' if args.force else 'xb') as stream:
        stream.write(data)
    report['output'] = str(output)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
