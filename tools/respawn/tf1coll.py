"""ctypes bridge to tf1coll, the C++ copy of build_tf1_ain.Collision's traces.

build_tf1_ain decodes the BSP's own collision (brushes, triangles, the cell grid) and the
props' .phy pieces into a Collision; `Native(collision)` hands those to the library in
memory. No other file format is involved. `trace` and `sweep` return what the Python
methods return, bit for bit (test_tf1coll.py).

The library is looked for in $TF1COLL, then install/Release, then the build folder
.local/respawn/tf1coll-build/Release (cmake -S tools/respawn/tf1coll). TF1COLL=off keeps
everything in Python.
"""
import ctypes
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAME = 'tf1coll.dll' if os.name == 'nt' else 'tf1coll.so'
CANDIDATES = [ROOT / 'install' / 'Release' / NAME,
              ROOT / '.local' / 'respawn' / 'tf1coll-build' / 'Release' / NAME,
              ROOT / '.local' / 'respawn' / 'tf1coll-build' / NAME]

c_double_p = ctypes.POINTER(ctypes.c_double)
c_uint8_p = ctypes.POINTER(ctypes.c_uint8)
c_uint32_p = ctypes.POINTER(ctypes.c_uint32)


class TraceOut(ctypes.Structure):
    _fields_ = [('fraction', ctypes.c_double), ('end', ctypes.c_double * 3), ('normal', ctypes.c_double * 3),
                ('has_normal', ctypes.c_int32), ('start_solid', ctypes.c_int32), ('all_solid', ctypes.c_int32),
                ('hit_sky', ctypes.c_int32), ('prop', ctypes.c_int32)]


_lib = None


def library():
    """The loaded library, or None if it has not been built."""
    global _lib
    if _lib is not None:
        return _lib or None
    setting = os.environ.get('TF1COLL', '')
    if setting.lower() == 'off':
        _lib = False
        return None
    paths = ([Path(setting)] if setting else []) + CANDIDATES
    for path in paths:
        if path.is_file():
            lib = ctypes.CDLL(str(path))
            break
    else:
        _lib = False
        return None
    lib.tc_create.restype = ctypes.c_void_p
    lib.tc_destroy.argtypes = [ctypes.c_void_p]
    lib.tc_hypot.restype = ctypes.c_double
    lib.tc_hypot.argtypes = [ctypes.c_double, ctypes.c_double]
    lib.tc_add_piece.argtypes = [ctypes.c_void_p, c_double_p, c_double_p, ctypes.c_int, c_double_p, c_uint8_p,
                                 c_uint8_p, ctypes.c_uint32, ctypes.c_double, ctypes.c_int, ctypes.c_int]
    lib.tc_set_world_brushes.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.tc_add_triangle.argtypes = [ctypes.c_void_p, c_double_p, c_double_p, ctypes.c_int, c_double_p,
                                    ctypes.c_uint32, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    lib.tc_set_cell_grid.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_int64, ctypes.c_int64,
                                     ctypes.c_int64, ctypes.c_int64, c_uint32_p, c_uint32_p]
    lib.tc_trace.argtypes = [ctypes.c_void_p, c_double_p, c_double_p, c_double_p, c_double_p, ctypes.c_uint32,
                             ctypes.c_int, ctypes.POINTER(TraceOut)]
    lib.tc_dist.restype = ctypes.c_double
    lib.tc_dist.argtypes = [c_double_p, c_double_p]
    lib.tc_brush_faces.restype = ctypes.c_int
    lib.tc_brush_faces.argtypes = [c_double_p, ctypes.c_int, c_double_p, c_double_p, ctypes.POINTER(ctypes.c_int),
                                   c_double_p]
    lib.tc_sweep.restype = ctypes.c_double
    lib.tc_sweep.argtypes = [ctypes.c_void_p, c_double_p, c_double_p, c_double_p, c_double_p, ctypes.c_uint32,
                             ctypes.c_int]
    _lib = lib
    return lib


def _doubles(values):
    values = list(values)
    return (ctypes.c_double * max(len(values), 1))(*values)


def _planes(planes):
    return _doubles(v for n, d in planes for v in (*n, d))


def brush_faces(planes, lo, hi):
    """port_tf2_to_apex.brush_faces in C++: [(plane, corners)], or None without the library."""
    lib = library()
    if lib is None:
        return None
    planes = [tuple(p) for p in planes]
    n = len(planes)
    counts = (ctypes.c_int * max(n, 1))()
    points = (ctypes.c_double * max(3 * n * (n + 4), 3))()
    lib.tc_brush_faces(_doubles(v for p in planes for v in p), n, _doubles(lo), _doubles(hi), counts, points)
    faces, at = [], 0
    for k in range(n):
        if counts[k]:
            faces.append((planes[k], [list(points[3 * i:3 * i + 3]) for i in range(at, at + counts[k])]))
            at += counts[k]
    return faces


class Native:
    """The C++ collision for one Collision. Build it after the world is complete (props
    added); it does not follow later changes."""

    def __init__(self, collision):
        lib = library()
        if lib is None:
            raise RuntimeError('tf1coll library not built (cmake -S tools/respawn/tf1coll)')
        self.lib, self.handle = lib, lib.tc_create()
        c, wb = collision, collision.world_brushes

        def piece(i):
            lo, hi, planes = c.brushes[i]
            n = len(planes)
            sky = (ctypes.c_uint8 * max(n, 1))(*[bool(s) for s in c.sky[i][:n]])
            nodraw = (ctypes.c_uint8 * max(n, 1))(*[bool(s) for s in c.nodraw[i][:n]]) if i < wb else None
            kind, index = c.primitives[i] if i < wb else (-1, -1)
            lib.tc_add_piece(self.handle, _doubles(lo), _doubles(hi), n, _planes(planes), sky, nodraw,
                             c.contents[i] & 0xffffffff, float(c.scales.get(i, 1.0)), kind, index)
        for i in range(wb):
            piece(i)
        lib.tc_set_world_brushes(self.handle, wb)
        for t, (corners, _, _, contents, sky, plane, bevels) in enumerate(c.tris):
            kind, index = c.primitives[wb + t]
            lib.tc_add_triangle(self.handle, _doubles(v for p in corners for v in p), _planes([plane]),
                                len(bevels), _planes(bevels), contents & 0xffffffff, int(bool(sky)), kind, index)
        for i in range(wb, len(c.brushes)):
            piece(i)
        if c.cell_grid is not None:
            size, x0, y0, columns, rows = c.cell_grid
            counts, flat = [], []
            for sets in c.cell_sets:
                counts.append(len(sets))
                for ident, words in sets:
                    flat += [ident, len(words), *words]
            lib.tc_set_cell_grid(self.handle, float(size), x0, y0, columns, rows,
                                 (ctypes.c_uint32 * max(len(counts), 1))(*counts),
                                 (ctypes.c_uint32 * max(len(flat), 1))(*flat))
        self._out = TraceOut()

    def __del__(self):
        if getattr(self, 'handle', None):
            self.lib.tc_destroy(self.handle)
            self.handle = None

    def trace(self, p0, p1, mins, maxs, mask, triangles=True, brushes=True, props=True):
        out = self._out
        self.lib.tc_trace(self.handle, _doubles(p0), _doubles(p1), _doubles(mins), _doubles(maxs), mask & 0xffffffff,
                          (1 if triangles else 0) | (2 if brushes else 0) | (4 if props else 0), ctypes.byref(out))
        return {'fraction': out.fraction, 'start_solid': bool(out.start_solid), 'all_solid': bool(out.all_solid),
                'hit_sky': bool(out.hit_sky), 'normal': tuple(out.normal) if out.has_normal else None,
                'prop': bool(out.prop), 'end': tuple(out.end)}

    def sweep(self, p0, p1, mins, maxs, props, mask, triangles):
        return self.lib.tc_sweep(self.handle, _doubles(p0), _doubles(p1), _doubles(mins), _doubles(maxs),
                                 mask & 0xffffffff, (1 if triangles else 0) | (4 if props else 0))
