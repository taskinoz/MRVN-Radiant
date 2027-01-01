#!/usr/bin/env python3
"""Compile original regression geometry with an explicitly supplied remap binary.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
No game assets required. Outputs and logs remain in a new working directory.
"""
import argparse
import io
import json
import math
import re
from pathlib import Path
import struct
import subprocess
import zipfile

from inspect_bsp import inspect
from validate_records import load_records, outside_collision_box, validate
from game_lump import decode_sprp_v12, decode_sprp_v13, inspect_game_lump, parse_directory, relocate_bsp
from portals import locate_cell, connected, ordering_cycles, view_blocks, closest_corners
import physics_triangles
import stbsp
from tricoll import triangle_indices, decode_bevel_lists, select_bevels
from decompile_bsp import parse_entities


def linear(byte):
    """An sRGB byte as linear light (the lightmap's SKY A colour)."""
    v = byte / 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def brush(x, slope, materials):
    lo, hi, bottom, top = x, x + 64, 0, 128
    faces = [
        ((hi, 64, bottom), (lo, 64, bottom), (lo, 0, bottom)),
        ((lo, 0, top), (lo, 64, top), (hi, 64, 64 if slope else top)),
        ((lo, 0, top), (hi, 0, top), (hi, 0, bottom)),
        ((hi, 0, top), (hi, 64, top), (hi, 64, bottom)),
        ((hi, 64, top), (lo, 64, top), (lo, 64, bottom)),
        ((lo, 64, top), (lo, 0, top), (lo, 0, bottom)),
    ]
    lines = ["{"]
    for points, material in zip(faces, materials):
        coords = " ".join("( %.6f %.6f %.6f )" % p for p in points)
        lines.append(f"{coords} compat/{material} 0 0 0 1 1 0 0 0")
    return "\n".join(lines + ["}"])


def box(lo, hi, material):
    (lx, ly, lz), (hx, hy, hz) = lo, hi
    faces = [
        ((hx, hy, lz), (lx, hy, lz), (lx, ly, lz)),
        ((lx, ly, hz), (lx, hy, hz), (hx, hy, hz)),
        ((lx, ly, hz), (hx, ly, hz), (hx, ly, lz)),
        ((hx, ly, hz), (hx, hy, hz), (hx, hy, lz)),
        ((hx, hy, hz), (lx, hy, hz), (lx, hy, lz)),
        ((lx, hy, hz), (lx, ly, hz), (lx, ly, lz)),
    ]
    lines = ["{"]
    for points in faces:
        coords = " ".join("( %.6f %.6f %.6f )" % p for p in points)
        lines.append(f"{coords} compat/{material} 0 0 0 1 1 0 0 0")
    return "\n".join(lines + ["}"])


def triangle_prism(triangle, bottom, material):
    a,b,c = triangle
    low = [(v[0],v[1],bottom) for v in triangle]
    faces = [(a,b,c), (low[2],low[1],low[0])]
    faces += [(triangle[(i+1)%3],triangle[i],low[i]) for i in range(3)]
    return '\n'.join(['{',*(' '.join('( %.6f %.6f %.6f )' % v for v in face)+
                                ' '+material+' 0 0 0 1 1 0 0 0' for face in faces),'}'])


def entity(**keys):
    return "{\n" + "".join(f'"{k}" "{v}"\n' for k, v in keys.items()) + "}\n"


def portal_fixture(closed=False, sky=False):
    walls = [((-272, -144, -16), (272, 144, 0)),
             ((-272, -144, 256), (272, 144, 272)),
             ((-272, -144, 0), (-256, 144, 256)),
             ((256, -144, 0), (272, 144, 256)),
             ((-256, -144, 0), (256, -128, 256)),
             ((-256, 128, 0), (256, 144, 256))]
    divider = [((-8, -128, 0), (8, 128, 256))] if closed else [
        ((-8, -128, 0), (8, -48, 256)), ((-8, 48, 0), (8, 128, 256)),
        ((-8, -48, 128), (8, 48, 256))]
    return ('{\n"classname" "worldspawn"\n"_viewportals" "1"\n' +
            '\n'.join(box(lo, hi, 'sky' if sky and i == 1 else 'bump')
                      for i, (lo, hi) in enumerate(walls + divider)) + '\n}\n')


PATCH = '''{
patchDef2
{
compat/bump
( 3 3 0 0 0 )
(
( ( -128 -128 0 0 0 ) ( -128 0 16 0 0.5 ) ( -128 128 0 0 1 ) )
( ( 0 -128 16 0.5 0 ) ( 0 0 64 0.5 0.5 ) ( 0 128 16 0.5 1 ) )
( ( 128 -128 0 1 0 ) ( 128 0 16 1 0.5 ) ( 128 128 0 1 1 ) )
)
}
}'''


def check_triangle_z_order(records):
    for h in records[69]:
        for word, in records[66][h[7]:h[7] + h[4]]:
            z = [records[3][h[6] + i][2] for i in triangle_indices(word)]
            order = sorted(range(3), key=lambda i: (z[i], i))
            flags = word >> 28
            low = flags & 3
            if low > 2 or low != order[0]:
                raise RuntimeError('triangle collision has the wrong lowest-Z vertex')
            high = (1 & ~low, 2 & ~low)[(flags >> 2) & 1]
            if high != order[-1]:
                raise RuntimeError('triangle collision has the wrong highest-Z vertex or tie order')


def collision_portal_fixtures(folder, command, reports, game):
    for name, source in [('patch', '{\n"classname" "worldspawn"\n' + PATCH + '\n}\n'),
                         ('portal-open', portal_fixture()),
                         ('portal-closed', portal_fixture(True)),
                         ('portal-sky', portal_fixture(sky=True)),
                         ('portal-sky-stock', portal_fixture(sky=True).replace('compat/sky ', 'tools/toolsskybox '))]:
        path = folder / (name + '.map')
        path.write_text(source, encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        report = validate(bsp)
        if report['issues']:
            raise RuntimeError(f'{name}: {report["issues"]}')
        r = load_records(bsp, inspect(bsp))
        if name == 'patch':
            check_triangle_z_order(r)
            for vertex in r[73]:
                if r[30][vertex[1]][2] < .5:
                    raise RuntimeError('Upward patch render normal has the wrong orientation')
            centers = [r[30][v[1]] for v in r[73] if r[3][v[0]][:2] == (0,0)]
            if not centers or any(abs(n[0])+abs(n[1])+abs(n[2]-1) > 1e-5 for n in centers):
                raise RuntimeError('Symmetric patch center does not have its analytic upward normal')
            # One header for the patch's eight triangles, with 4 * ((8 + 3) // 6) nodes.
            if len(r[69]) != 1 or len(r[66]) != 8 or len(r[68]) != 4 or len(r[96]) != 8:
                raise RuntimeError('patch collision did not use one noded eight-triangle header')
            if not any(word >> 24 == 0x40 for _, count, word in r[87] if count == 1) and                     not any(word >> 24 == 0x40 for (word,) in r[89]):
                raise RuntimeError('patch collision is absent from the collision grid')
            # Independently compare emitted render triangles with collision positions.
            rendered = []
            for mesh in r[80]:
                first, count, sort = mesh[0], mesh[1], mesh[-2]
                base = r[82][sort][4]
                pool = r[73]  # LitBump
                for t in range(count):
                    rendered.append(tuple(r[3][pool[base + r[79][first + t*3 + j][0]][0]] for j in range(3)))
            collision = [tuple(r[3][h[6] + v] for v in triangle_indices(word))
                         for h in r[69] for (word,) in r[66][h[7]:h[7]+h[4]]]
            if sorted(rendered) != sorted(collision):
                raise RuntimeError('patch render and collision triangulations differ')
            # Emitted bevel lists equal the independent supporting-plane rule.
            order = [(h, k) for h, header in enumerate(r[69]) for k in range(header[4])]
            positions = [tuple(r[3][r[69][h][6] + v] for v in triangle_indices(r[66][r[69][h][7] + k][0]))
                         for h, k in order]
            expected = select_bevels(positions)
            emitted = decode_bevel_lists(r, 29 if game == 'titanfallonline' else 37)
            for i, key in enumerate(order):
                if sorted(order.index(t) for t in emitted[key]) != expected[i]:
                    raise RuntimeError(f'patch triangle {key} bevels {emitted[key]} differ from rule {expected[i]}')
            if not any(expected.values()):
                raise RuntimeError('dome patch selected no triangle bevels')
        else:
            a, b = (locate_cell(r, point) for point in ((-128, 0, 64), (128, 0, 64)))
            if a == b or connected(r, a, b) != (name != 'portal-closed'):
                raise RuntimeError(f'{name}: room separation/connectivity incorrect ({a}, {b})')
            if name.startswith('portal-sky') and not any(p[1] == 1 for p in r[108]):
                raise RuntimeError('authored sky aperture has no sky portal')
            for cell, (count, first, _, _) in enumerate(r[107]):
                for p in r[108][first:first+count]:
                    if p[1] != 0:
                        continue
                    other = r[107][p[5]]
                    if not any(q[1] == 0 and q[5] == cell and q[0] != p[0] and q[6] == p[6]
                               for q in r[108][other[1]:other[1]+other[0]]):
                        raise RuntimeError('missing reciprocal cell portal')
        reports.append({'game': game, 'fixture': name, 'issues': []})


def recovered_sky_fixture(folder, command, reports):
    """A recovered world must keep both charts and props in the camera's room."""
    from decompile_bsp import compile_scene, decompile
    path = folder / 'recovered-sky.map'
    path.write_text(portal_fixture(closed=True).replace('"_viewportals" "1"', '') +
                    entity(classname='info_player_start', origin='-128 0 64') +
                    entity(classname='sky_camera', origin='128 0 64', targetname='skybox_cam_level') +
                    entity(classname='prop_static', model='models/compat/sky.mdl', origin='128 0 64',
                           _cullradius='8'))
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    project, output = folder / 'sky-project', folder / 'sky-roundtrip'
    decompile(path.with_suffix('.bsp'), project)
    compile_scene(project, output, command[0])
    bsp = output / 'recovered-sky.bsp'
    r = load_records(bsp, inspect(bsp))
    room, play = (locate_cell(r, (x, 0, 64)) for x in (128, -128))
    if len(r[107]) != 2 or r[107][room][2] != 3 or r[107][room][0] or connected(r, play, room):
        raise RuntimeError('lost the isolated sky camera cell on recovery')
    def objects(cell):
        root = r[119][cell]
        return {i for i, in r[120][root[10]:root[10]+root[5]]}
    sky = objects(room)
    prop = (r[123][0][2] + 63) & ~63
    if prop not in sky or len(sky) < 2 or sky & objects(play):
        raise RuntimeError('sky meshes or prop missing or visible in gameplay')
    reports.append({'game': 'titanfall2', 'fixture': 'recovered-sky', 'issues': []})


def collision_brush_merge_fixtures(folder, command, reports, game):
    first = triangle_prism(((0,0,64),(0,64,64),(64,64,64)),0,'compat/bump')
    second = triangle_prism(((0,0,64),(64,64,64),(64,0,64)),0,'compat/bump')
    variants = [('convex',first+'\n'+second,1),
                ('material',first+'\n'+second.replace('compat/bump','compat/unlit'),2),
                ('mapping',first+'\n'+second.replace('compat/bump 0 0','compat/bump 8 0'),2),
                ('concave',box((0,0,0),(32,64,64),'bump')+'\n'+box((32,0,0),(64,32,64),'bump'),2),
                ('gap',box((0,0,0),(32,64,64),'bump')+'\n'+box((32.25,0,0),(64,64,64),'bump'),2)]
    if game == 'titanfall2': variants.append(('recovered',first+'\n'+second,2))
    for name,geometry,count in variants:
        path = folder/('brush-merge-'+name+'.map')
        recovered = '"_remap_contents_0" "1"\n"_remap_contents_1" "2"\n' if name == 'recovered' else ''
        path.write_text('{\n"classname" "worldspawn"\n'+recovered+geometry+'\n}\n')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1]+[str(path)],stdout=log,stderr=subprocess.STDOUT,check=True)
        bsp = path.with_suffix('.bsp');inventory = inspect(bsp);r = load_records(bsp,inventory)
        if validate(bsp)['issues'] or len(r[92]) != count:
            raise RuntimeError(f'{name}: collision merging ignored geometry/material constraints')
        plane_base = r[85][0][-1]
        def inside(point):
            for brush in r[92]:
                if any(abs(point[a]-brush[a]) > brush[6+a]+1e-5 for a in range(3)):
                    continue
                planes = [r[1][plane_base+brush[9]+i-r[93][brush[9]+i][0]] for i in range(brush[4])]
                if all(sum(p[a]*point[a] for a in range(3)) <= p[3]+1e-5 for p in planes):
                    return True
            return False
        for x in (-0.25,0,16,32,32.125,48,64,64.25):
            for y in (-0.25,0,16,32,48,64,64.25):
                for z in (-0.25,0,32,64,64.25):
                    expected = 0<=x<=64 and 0<=y<=64 and 0<=z<=64
                    if name == 'concave': expected &= x<=32 or y<=32
                    if name == 'gap': expected &= x<=32 or x>=32.25
                    if inside((x,y,z)) != expected:
                        raise RuntimeError(f'{name}: merged collision changed its authored union at {(x,y,z)}')
        if name == 'recovered' and not {1,2}.issubset({value for value, in r[91]}):
            raise RuntimeError('Recovered per-brush collision contents changed during merging')
        if game == 'titanfallonline': physics_checks(bsp,inventory,2)
        reports.append({'game':game,'fixture':'brush-merge-'+name,'issues':[]})
    path = folder/'brush-merge-entity.map'
    path.write_text('{\n"classname" "worldspawn"\n'+brush(1024,True,['bump']*6)+'\n}\n'+
                    '{\n"classname" "func_brush"\n'+first+'\n'+second+'\n}\n')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1]+[str(path)],stdout=log,stderr=subprocess.STDOUT,check=True)
    bsp = path.with_suffix('.bsp');inventory = inspect(bsp);r = load_records(bsp,inventory)
    if (validate(bsp)['issues'] or len(r[14]) != 2 or len(r[92]) != 2 or
            r[92][1][4] != (4 if game == 'titanfall2' else 0) or r[92][1][9] != r[92][0][4]):
        raise RuntimeError('Merged brush entity lost its model or cutting-plane prefix')
    if game == 'titanfallonline': physics_checks(bsp,inventory,2,model_index=1)
    reports.append({'game':game,'fixture':'brush-merge-entity','issues':[]})



def collision_brush_bevel_fixture(folder, command, reports, game):
    roof = ((0,0,0),(0,64,64),(64,0,32))
    wedge = triangle_prism(roof,-32,'compat/bump')
    path = folder/'brush-bevels.map'
    path.write_text('{\n"classname" "worldspawn"\n'+wedge+'\n}\n'+
                    '{\n"classname" "func_brush"\n'+box((1024,0,0),(1088,64,64),'bump')+'\n}\n')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1]+[str(path)],stdout=log,stderr=subprocess.STDOUT,check=True)
    bsp = path.with_suffix('.bsp');inventory = inspect(bsp);r = load_records(bsp,inventory)
    if validate(bsp)['issues'] or len(r[92]) != 2:
        raise RuntimeError('Brush bevel fixture failed record validation')
    first,second = r[92]
    if not 0 < first[3] < first[4] or second[4] != (4 if game == 'titanfall2' else 0) or second[9] != first[4]:
        raise RuntimeError('Brush bevel count or subsequent brush plane prefix is incorrect')
    base = r[85][0][-1]
    if game == 'titanfall2':
        corner_planes = [r[1][base+second[9]+i-r[93][second[9]+i][0]] for i in range(second[4])]
        expected_normals = {(-1,1),(-1,-1),(1,-1),(1,1)}
        if second[3] != 0 or {(round(p[0]*math.sqrt(2)),round(p[1]*math.sqrt(2))) for p in corner_planes} != expected_normals:
            raise RuntimeError('TF2 axial box lacks its four distinct discarded corner planes')
        corners = [(x,y,z) for x in (1024,1088) for y in (0,64) for z in (0,64)]
        for i,p in enumerate(corner_planes):
            distances = [sum(p[a]*v[a] for a in range(3))-p[3] for v in corners]
            if abs(p[2]) > 1e-6 or abs(p[0]**2+p[1]**2-1) > 1e-6 or abs(max(distances)) > 1e-3:
                raise RuntimeError('TF2 corner plane does not support the authored box')
            if not r[94][6*second[5]+second[9]+6+i][0] & 0x4000:
                raise RuntimeError('TF2 corner plane lacks the native discard flag')
    vertices = [*roof,*((x,y,-32) for x,y,_ in roof)]
    for i in range(first[3],first[4]):
        plane = r[1][base+first[9]+i-r[93][first[9]+i][0]]
        distances = [sum(plane[a]*v[a] for a in range(3))-plane[3] for v in vertices]
        if max(distances) > 1e-4 or min(abs(d) for d in distances) > 1e-4:
            raise RuntimeError('Generated brush bevel cuts the source volume or does not support its boundary')
        prop = r[94][6*first[5]+first[9]+6+i][0]
        if not prop & 0x4000:
            raise RuntimeError('Generated brush bevel lacks the native discard flag')
    if game == 'titanfallonline': physics_checks(bsp,inventory,1,z_bounds=(-32,64))
    # Compare the native plane representation with independent triangle SAT.
    from swept_box import sweep_mesh, sweep_halfspaces
    low = [(x,y,-32) for x,y,_ in roof]
    faces = [tuple(roof),tuple(reversed(low))]
    for i in range(3):
        j = (i+1)%3
        faces.extend(((roof[i],roof[j],low[j]),(roof[i],low[j],low[i])))
    planes = []
    for axis in range(3):
        for sign in (-1,1):
            normal = [0,0,0];normal[axis] = sign
            planes.append((*normal,sign*first[axis]+first[6+axis]))
    for i in range(first[4]):
        planes.append(r[1][base+first[9]+i-r[93][first[9]+i][0]])
    authored = planes[:6+first[3]]
    missing_bevel_differences = 0
    for mins,maxs in (((-4,-8,0),(8,12,16)),((-16,-16,0),(16,16,32)),((-8,-24,-4),(8,24,20))):
        for dx in (-1,0,1):
            for dy in (-1,0,1):
                for dz in (-1,0,1):
                    if (dx,dy,dz)==(0,0,0):continue
                    start = (16+160*dx,16+160*dy,160*dz)
                    end = (16-160*dx,16-160*dy,-160*dz)
                    expected = sweep_mesh(start,end,mins,maxs,faces)
                    actual = sweep_halfspaces(start,end,mins,maxs,planes)
                    old = sweep_halfspaces(start,end,mins,maxs,authored)
                    distance = math.dist(start,end)
                    if expected is None or actual is None or abs(expected-actual)*distance>1e-3:
                        raise RuntimeError('Emitted brush bevel planes disagree with exact authored box-sweep contact')
                    missing_bevel_differences += old is None or abs(expected-old)*distance>1e-3
    if not missing_bevel_differences:
        raise RuntimeError('Brush bevel sweep fixture did not exercise a missing separating plane')
    reports.append({'game':game,'fixture':'native-brush-bevels','box_sweeps':78,
                    'without_bevel_differences':missing_bevel_differences,'issues':[]})

    radius = 1105
    ring = set()
    for x in range(-radius,radius+1):
        remaining = radius*radius-x*x; y = math.isqrt(remaining)
        if y*y==remaining: ring.update(((x,y,0),(x,-y,0)))
    ring = sorted(ring,key=lambda point:math.atan2(point[1],point[0]))
    pieces = []
    for upper in (True,False):
        cone = [((1,1,0),(-1,1,0),(-1,-1,0)) if upper else ((-1,-1,0),(-1,1,0),(1,1,0))]
        apex = (0,0,64 if upper else -64)
        for i,point in enumerate(ring):
            nxt = ring[(i+1)%len(ring)]
            cone.append((apex,nxt,point) if upper else (apex,point,nxt))
        pieces.append('\n'.join(['{',*(' '.join('( %s %s %s )'%v for v in face)+
                                    ' compat/bump 0 0 0 1 1 0 0 0' for face in cone),'}']))
    path = folder/'brush-bevel-budget.map'
    path.write_text('{\n"classname" "worldspawn"\n'+'\n'.join(pieces)+'\n}\n')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1]+[str(path)],stdout=log,stderr=subprocess.STDOUT,check=True)
    bsp = path.with_suffix('.bsp');r = load_records(bsp,inspect(bsp))
    if (validate(bsp)['issues'] or len(r[92])!=2 or any(not b[3]<b[4]<=255 for b in r[92]) or
            'rejected by native bevel-plane budget' not in path.with_suffix('.log').read_text(errors='replace')):
        raise RuntimeError('Convex merging overflowed the native plane budget instead of retaining its valid pieces')
    # The cone tips join more portal edges than the format holds. Without a _viewportals
    # key that must not stop the compile: the map gets one visibility cell.
    if 'one visibility cell: Portal vertex ends more than eight edges' not in path.with_suffix('.log').read_text(errors='replace') or len(r[107])!=1:
        raise RuntimeError('automatic visibility cells did not fall back to one cell at a native limit')
    reports.append({'game':game,'fixture':'native-brush-bevel-budget','issues':[]})



def leak_fixture(folder, command, reports, game):
    """A spawn that sees out of the world is a leak: a message and a point file. A sealed room is not."""
    spawn = entity(classname='info_player_start', origin='-128 0 1')
    roof = box((-272, -144, 256), (272, 144, 272), 'sky')
    room = portal_fixture(sky=True)
    for name, world in (('sealed', room), ('leaking', room.replace(roof, box((-272, -144, 256), (240, 144, 272), 'sky')))):
        path = folder / f'leak-{name}.map'
        path.write_text(world + spawn, encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        text, points = path.with_suffix('.log').read_text(errors='replace'), path.with_suffix('.lin')
        if (text.count('* leaked *'), points.exists()) != ((1, True) if name == 'leaking' else (0, False)):
            raise RuntimeError(f'{name} room: {text.count("* leaked *")} leak reports, point file {points.exists()}')
        if name == 'leaking':
            trail = [tuple(map(float, line.split())) for line in points.read_text().splitlines()]
            if trail[-1] != (-128, 0, 1) or not (trail[0][0] > 239 and trail[0][2] > 255):
                raise RuntimeError(f'leak trail does not run from the hole to the spawn: {trail}')
        issues = validate(path.with_suffix('.bsp'))['issues']
        if issues:
            raise RuntimeError(f'{name} room: {issues}')
        reports.append({'game': game, 'fixture': 'leak-' + name, 'issues': []})


def portal_boundary_fixtures(folder, command, reports, game):
    # A nonsolid slab must preserve authored partitions in otherwise convex
    # empty space. Samples remain graph-connected through ordinary portals.
    room = portal_fixture(closed=True)
    room = room[:room.rfind(box((-8, -128, 0), (8, 128, 256), 'bump'))]
    for kind in ('hint', 'areaportal'):
        path = folder / ('portal-' + kind + '.map')
        slab = box((-8, -128, 0), (8, 128, 256), kind)
        if kind == 'hint':
            # Only the final face is a hint; all other faces are skipped.
            slab = slab.replace('compat/hint', 'compat/skip', 5)
        path.write_text(room + slab + '\n}\n', encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        report = validate(bsp)
        if report['issues']:
            raise RuntimeError(f'portal {kind}: {report["issues"]}')
        records = load_records(bsp, inspect(bsp))
        a, b = [locate_cell(records, point) for point in ((-32, 0, 64), (32, 0, 64))]
        if a == b or not connected(records, a, b):
            raise RuntimeError(f'{kind} partition was erased or made opaque')
        reports.append({'game': game, 'fixture': 'portal-' + kind, 'issues': []})


def portal_budget_fixture(folder, command, reports, game):
    # Dense but connected space on either side of a sealed divider. Its ordinary
    # convex partition exceeds the native cell budget, without any game assets.
    end = 34 * 32
    pieces = [box((-16, -16, -16), (end+16, end+16, 0), 'bump'),
              box((-16, -16, 128), (end+16, end+16, 144), 'bump'),
              box((-16, -16, 0), (0, end+16, 128), 'bump'),
              box((end, -16, 0), (end+16, end+16, 128), 'bump'),
              box((0, -16, 0), (end, 0, 128), 'bump'),
              box((0, end, 0), (end, end+16, 128), 'bump'),
              box((540, 0, 0), (548, end, 128), 'bump')]
    for x in range(34):
        for y in range(34):
            pieces.append(box((x*32+8, y*32+8, 0), (x*32+24, y*32+24, 64), 'bump'))
    # A hint spanning the left chamber must also survive the nonconvex budget
    # pass, including routes around subdivisions from the many pillar faces.
    hint = box((256, 0, 0), (264, end, 128), 'hint')
    pieces.append(hint.replace('compat/hint', 'compat/skip', 5))
    path = folder / 'portal-budget.map'
    path.write_text('{\n"classname" "worldspawn"\n"_viewportals" "1"\n' + '\n'.join(pieces) + '\n}\n')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    report = validate(bsp)
    if report['issues']:
        raise RuntimeError(f'portal budget: {report["issues"]}')
    r = load_records(bsp, inspect(bsp))
    a, b, c = [locate_cell(r, p) for p in ((4,4,96), (end-4,4,96), (4,end-4,96))]
    if a == b or connected(r, a, b) or not connected(r, a, c):
        raise RuntimeError('cell budget clustering changed closed-room connectivity')
    for y in range(4, end, 32):
        before, after = [locate_cell(r, point) for point in ((255,y,96), (257,y,96))]
        if before == after or not connected(r, before, after):
            raise RuntimeError('cell budget clustering erased an authored hint boundary')
    if ordering_cycles(r)[1]:
        raise RuntimeError('visibility cells have camera-facing portal cycles the renderer cannot order')
    solid = locate_cell(r, (544,4,96))
    if solid != locate_cell(r, (-8,128,64)) or r[107][solid][0] or r[119][solid][5]:
        raise RuntimeError('opaque leaves lost their empty shared cell')
    # Cells must be whole BSP subtrees for the renderer's front-to-back order;
    # the pillars' leaves exceed the budget, so they become visibility detail.
    # World meshes are split per cell (Shared::splitFaceByCells): each is
    # referenced from exactly one cell root, as retail meshes mostly are.
    with bsp.open('rb') as stream:
        def lump(index):
            stream.seek(16 + index * 16)
            offset, length = struct.unpack('<2I', stream.read(8))
            stream.seek(offset)
            return stream.read(length)
        nodes, refs, mesh_count = lump(0x77), lump(0x78), len(lump(0x50)) // 28
    references = struct.unpack(f'<{len(refs) // 2}H', refs)
    holders = {}
    for cell in range(len(r[107])):
        stack, seen = [cell], set()
        while stack:
            index = stack.pop()
            children, own = struct.unpack_from('<BB', nodes, index * 32 + 12)
            first, ref_first = struct.unpack_from('<HH', nodes, index * 32 + 28)
            seen.update(references[ref_first:ref_first + own])
            stack.extend(range(first, first + children))
        for obj in seen:
            holders.setdefault(obj, set()).add(cell)
    if mesh_count < 2 or any(len(holders.get(m, ())) != 1 for m in range(mesh_count)):
        raise RuntimeError('world meshes are not split one per visibility cell')
    log = path.with_suffix('.log').read_text(errors='replace')
    if len(r[107]) > 1022 or '"_vis_detail"' not in log:
        raise RuntimeError('stress map did not exercise the native cell budget')
    reports.append({'game': game, 'fixture': 'portal-budget', 'issues': []})
    # A sky room of small brushes keeps its walls when the budget turns others into detail.
    # Without them its cell was the space around the map, and Northstar drew no walls or floors.
    sky = [box(lo, hi, 'bump') for lo, hi in (
        ((-6, -6, -906), (6, 6, -904)), ((-6, -6, -896), (6, 6, -894)), ((-6, -6, -904), (-4, 6, -896)),
        ((4, -6, -904), (6, 6, -896)), ((-4, -6, -904), (4, -4, -896)), ((-4, 4, -904), (4, 6, -896)))]
    path = folder / 'portal-budget-sky.map'
    path.write_text('{\n"classname" "worldspawn"\n' + '\n'.join(pieces + sky) + '\n}\n'
                    + entity(classname='info_player_start', origin='4 4 80')
                    + entity(classname='info_player_start', origin=f'{end-4} 4 80')
                    + entity(classname='sky_camera', origin='0 0 -900', targetname='skybox_cam_level'))
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    r = load_records(path.with_suffix('.bsp'), inspect(path.with_suffix('.bsp')))
    issues = validate(path.with_suffix('.bsp'))['issues']
    text = path.with_suffix('.log').read_text(errors='replace')
    room, around = locate_cell(r, (0, 0, -900)), locate_cell(r, (400, 400, -900))
    if issues or '"_vis_detail"' not in text or room == around or r[107][room][0] or r[107][room][2] != 3:
        raise RuntimeError(f'thin-walled sky room: cell {room} {r[107][room]}, around it {around}: {issues}')
    built = [line for line in text.splitlines() if ' visibility cells from ' in line]
    if len(built) != 2 or built[0] != built[1]:
        raise RuntimeError(f'the pass that splits the meshes made other cells than the final one: {built}')
    reports.append({'game': game, 'fixture': 'portal-budget-sky', 'issues': []})



def many_rooms_fixture(folder, command, reports, game):
    """A town's worth of rooms: too many for the budget, with walls too big to count as detail.

    Rooms merge across the walls between them; a sealed sky room keeps its own cell.
    """
    n, step, high = 34, 640, 640
    a, b = -n * step // 2, n * step // 2
    pieces = [box((a-16, a-16, -16), (b+16, b+16, 0), 'bump'), box((a-16, a-16, high), (b+16, b+16, high+16), 'bump'),
              box((a-16, a-16, 0), (a, b+16, high), 'bump'), box((b, a-16, 0), (b+16, b+16, high), 'bump'),
              box((a, a-16, 0), (b, a, high), 'bump'), box((a, b, 0), (b, b+16, high), 'bump')]
    # Rows of rooms, joined by a low gap under each cross wall and a corridor at the far end.
    for i in range(1, n):
        at = a + i * step
        pieces.append(box((at-4, a, 0), (at+4, b-step, high), 'bump'))
        for j in range(n):
            pieces.append(box((a+j*step+4, at-4, 96), (a+(j+1)*step-4, at+4, high), 'bump'))
    sky = [((-528, -528, 2032), (528, 528, 2048)), ((-528, -528, 2560), (528, 528, 2576)),
           ((-528, -528, 2048), (-512, 528, 2560)), ((512, -528, 2048), (528, 528, 2560)),
           ((-512, -528, 2048), (512, -512, 2560)), ((-512, 512, 2048), (512, 528, 2560))]
    pieces += [box(lo, hi, 'bump') for lo, hi in sky] + [box((-200, -100, 2048), (-180, 100, 2560), 'bump')]
    path = folder / 'many-rooms.map'
    path.write_text('{\n"classname" "worldspawn"\n' + '\n'.join(pieces) + '\n}\n'
                    + entity(classname='info_player_start', origin=f'{a+300} {a+300} 8')
                    + entity(classname='sky_camera', origin='0 0 2300', targetname='skybox_cam_level'))
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    report = validate(path.with_suffix('.bsp'))
    if report['issues']:
        raise RuntimeError(f'many rooms: {report["issues"]}')
    r = load_records(path.with_suffix('.bsp'), inspect(path.with_suffix('.bsp')))
    text = path.with_suffix('.log').read_text(errors='replace')
    if not 128 < len(r[107]) <= 1022 or 'merged across walls' not in text:
        raise RuntimeError(f'many rooms: {len(r[107])} cells instead of rooms merged to the budget')
    if view_blocks(r) > 2500:
        raise RuntimeError(f'many rooms: portals need {view_blocks(r)} view blocks, more than an open map can use')
    if ordering_cycles(r)[1]:
        raise RuntimeError('many rooms: portal cycles the renderer cannot order')
    # Open space stays connected, and each side of the sky room's own wall shares its one cell.
    first, last = [locate_cell(r, (p, p, 48)) for p in (a+300, b-300)]
    inside = {locate_cell(r, p) for p in ((0, 0, 2300), (-300, 0, 2300), (400, 400, 2100))}
    if not connected(r, first, last) or len(inside) != 1 or connected(r, first, inside.pop()):
        raise RuntimeError('many rooms: merging changed which rooms connect')
    reports.append({'game': game, 'fixture': 'many-rooms', 'issues': []})
    # Turned walls: cuts meet at corners that round differently, which must become one corner.
    c, s = math.cos(math.radians(20)), math.sin(math.radians(20))
    turned = re.sub(r'\( (\S+) (\S+) (\S+) \)', lambda m: '( %.4f %.4f %s )' % (
        float(m[1])*c - float(m[2])*s, float(m[1])*s + float(m[2])*c, m[3]), '\n'.join(pieces))
    path = folder / 'many-rooms-turned.map'
    path.write_text('{\n"classname" "worldspawn"\n' + turned + '\n}\n' + entity(
        classname='info_player_start', origin=f'{(a+300)*(c-s):.0f} {(a+300)*(c+s):.0f} 8'))
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    r = load_records(path.with_suffix('.bsp'), inspect(path.with_suffix('.bsp')))
    if validate(path.with_suffix('.bsp'))['issues'] or len(r[107]) < 128 or closest_corners(r) < 0.0118:
        raise RuntimeError(f'turned rooms: {len(r[107])} cells, portal corners {closest_corners(r):.4f} apart')
    reports.append({'game': game, 'fixture': 'many-rooms-turned', 'issues': []})


def spot_cone_fixture(folder, command, reports, game):
    # The cone rules of VRAD's ParseLightSpot, which every retail spot follows: an inner cone of
    # 0 means 10 degrees, the outer cone is at least the inner, and wide cones are kept.
    cones = {-300: (('0', '50'), (10, 50)), -100: (('66', '90'), (66, 90)),
             100: (('40', '30'), (40, 40)), 300: (('20', '100'), (20, 100))}
    path = folder / 'spot-cones.map'
    path.write_text('{\n"classname" "worldspawn"\n' + box((-512, -512, -16), (512, 512, 0), 'bump') + '\n}\n' +
        entity(classname='light_environment', origin='0 0 400', angles='80 90 0', pitch='-80',
               _light='255 255 255 400', _ambient='0 0 0 0') +
        entity(classname='info_player_start', origin='0 -400 8') +
        ''.join(entity(classname='light_spot', origin=f'{x} 0 200', angles='90 0 0', pitch='-90',
                       _light='255 255 255 400', _distance='400', _inner_cone=keys[0], _cone=keys[1])
                for x, (keys, _) in cones.items()), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    data = path.with_suffix('.bsp').read_bytes()
    lump = inspect(path.with_suffix('.bsp'))['lumps'][0x36]
    size = 100 if game == 'titanfallonline' else 112
    found = {}
    for k in range(lump['offset'], lump['offset'] + lump['length'], size):
        if struct.unpack_from('<i', data, k + 0x34)[0] == 2:
            found[round(struct.unpack_from('<f', data, k)[0])] = [
                round(math.degrees(math.acos(c)), 1) for c in struct.unpack_from('<2f', data, k + 0x3C)]
    expected = {x: list(map(float, degrees)) for x, (_, degrees) in cones.items()}
    if found != expected:
        raise RuntimeError(f'{game} spot cones {found}, expected {expected}')
    reports.append({'game': game, 'fixture': 'spot-cones', 'issues': []})


def streaming_records(path):
    """{(cell x, cell y): {material: {bin: coverage}}} of an STBSP."""
    data, catalogue = path.read_bytes(), stbsp.read(path)
    names = [name.split('/')[-1] for name, _ in catalogue['materials']]
    bits = 12 if catalogue['version'] == (8, 1) else 10
    payload = struct.unpack_from('<Q', data, 168 + 80)[0]
    cells = {}
    for offset, _, scale, x0, y0, x1, y1 in catalogue['columns']:
        at = payload + offset
        for y in range(y0, y1):
            for x in range(x0, x1):
                count = struct.unpack_from('<H', data, at)[0]
                cell = cells.setdefault((x, y), {})
                for key, value in struct.iter_unpack('<2H', data[at + 2:at + 2 + 4 * count]):
                    cell.setdefault(names[key & (1 << bits) - 1], {})[key >> bits] = value * scale
                at += 2 + 4 * count
    return cells


def streaming_fixture(folder, command, reports, game):
    """Two sealed rooms: records name what each room shows, props included, with the mip its size on screen asks for."""
    apex = game == 'apexlegends'
    models = folder.parent / 'assets/models' / ('mdl/compat' if apex else 'compat')
    models.mkdir(parents=True, exist_ok=True)
    model = 'mdl/compat/panel.rmdl' if apex else 'models/compat/panel.obj'
    named = 'stream_panel@0123456789abcdef' if apex else 'stream_panel'  # as cast_to_obj.py names materials
    # 64 units and one texture repeat wide, seen from both sides. An OBJ's Y is up.
    (models / 'panel.obj').write_text(f'usemtl {named}\nv -32 0 0\nv 32 0 0\nv 32 64 0\nv -32 64 0\n'
                                      'vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\nf 1/1 2/2 3/3 4/4\nf 4/4 3/3 2/2 1/1\n', encoding='ascii')

    def build(name, scale, world='', model=model, extra=''):
        path = folder / f'{name}.map'
        path.write_text('{\n"classname" "worldspawn"\n' + world + '\n'.join([
            box((-528, -272, -16), (528, 272, 0), 'overlap'), box((-528, -272, 256), (528, 272, 272), 'bump'),
            box((-528, -272, 0), (528, -256, 256), 'bump'), box((-528, 256, 0), (528, 272, 256), 'bump'),
            box((-528, -256, 0), (-512, 256, 256), 'bump'), box((-16, -256, 0), (0, 256, 256), 'bump'),
            box((512, -256, 0), (528, 256, 256), 'overlap_extra')]) + '\n}\n' +
            entity(classname='info_player_start', origin='-256 0 8') +
            entity(classname='env_cubemap', origin='256 0 128') +  # an empty room would be filled in
            entity(classname='prop_static', model=model, origin='-256 0 8', angles='0 0 0', modelscale=scale) + extra,
            encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        return path.with_suffix('.stbsp')

    first = build('streaming', '1')
    cells = streaming_records(first)
    left, right = cells[(-2, 0)], cells[(2, 0)]
    if 'overlap_extra' in left or 'overlap_extra' not in right or 'stream_panel' not in left or 'stream_panel' in right:
        raise RuntimeError(f'streaming records cross the wall: {sorted(left)} {sorted(right)}')
    guid = dict((name.split('/')[-1], guid) for name, guid in stbsp.read(first)['materials'])
    if apex and guid['stream_panel'] != 0x0123456789abcdef:
        raise RuntimeError(f'the editor copy names another GUID: {guid}')
    # Eyes are 60 units above a floor with one repeat in 64 units: 60 / 64 / 128 UV per pixel.
    expected = math.floor(math.log2(60 / 64 / 128) + 12.5)
    if min(left['overlap']) != expected:
        raise RuntimeError(f'nearest floor bin {min(left["overlap"])}, expected {expected}')
    # The model browser gives the name of the editor copy; the game must get its own.
    copy = 'models/mdl/compat/panel.obj' if apex else model
    bigger_path = build('streaming-bigger', '3', model=copy, extra=entity(classname='prop_dynamic', model=copy, origin='-300 0 8'))
    bigger = streaming_records(bigger_path)
    written = b''.join(p.read_bytes() for p in folder.glob('streaming-bigger*') if p.suffix in ('.bsp', '.ent'))
    if apex and (b'panel.obj' in written or b'"model" "mdl/compat/panel.rmdl"' not in written):
        raise RuntimeError('the name of an editor copy reached the game files')
    near, far = (sum(b * c for b, c in found.items()) / sum(found.values())
                 for found in (bigger[(-4, 1)]['stream_panel'], cells[(-4, 1)]['stream_panel']))
    if not 0.8 < far - near < 2.2:
        raise RuntimeError(f'a prop three times larger should show about 1.6 mips finer: {near} against {far}')
    kept = first.read_bytes()
    first.unlink()
    subprocess.run([*command[:command.index('-bsp')], '-stream', str(first.with_suffix('.bsp'))],
                   stdout=subprocess.DEVNULL, check=True)
    if first.read_bytes() != kept:
        raise RuntimeError('-stream differs from the compile')
    if build('streaming-off', '1', '"_texturestreaming" "0"\n').exists():
        raise RuntimeError('_texturestreaming 0 still wrote streaming data')
    reports.append({'game': game, 'fixture': 'texture-streaming', 'issues': []})


def tf1_cubemap_fixture(folder, command, reports):
    """Two sealed rooms, red and green, with the same floor material and a cubemap each: the
    engine takes the reflection from the material sort, so the floor needs a sort per cubemap.
    The cubemap's texels are RGBM like SKY A, and its mips are blurred, not just averaged."""
    path = folder / 'tf1-cubemaps.map'
    rooms, lights = [], ''
    for x, colour in ((0, '255 10 10'), (900, '10 255 10')):
        a, b = x - 256, x + 256
        rooms += [box((a, -256, -32), (b, 256, 0), 'envmapped'), box((a, -256, 256), (b, 256, 288), 'bump'),
                  box((a - 32, -288, -32), (a, 288, 288), 'bump'), box((b, -288, -32), (b + 32, 288, 288), 'bump'),
                  box((a, 256, -32), (b, 288, 288), 'bump'), box((a, -288, -32), (b, -256, 288), 'bump')]
        lights += (entity(classname='light', origin=f'{x} 0 160', _light=colour + ' 400', _distance='900', realtime='0')
                   + entity(classname='env_cubemap', origin=f'{x} 0 100'))
    path.write_text('{\n"classname" "worldspawn"\n"_bouncescale" "0"\n' + '\n'.join(rooms) + '\n}\n'
                    + entity(classname='info_player_start', origin='0 0 8') + lights, encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    if validate(bsp)['issues']:
        raise RuntimeError(f'TF1 cubemap fixture: {validate(bsp)["issues"]}')
    data, lumps = bsp.read_bytes(), inspect(bsp)['lumps']
    lump = lambda i: data[lumps[i]['offset']:lumps[i]['offset'] + lumps[i]['length']]
    sorts = [struct.unpack_from('<4hi', lump(0x52), o) for o in range(0, lumps[0x52]['length'], 12)]
    names = lump(0x2B).split(b'\0')
    floor = next(i for i, n in enumerate(names) if n.lower().endswith(b'envmapped'))
    found = {}
    for m in range(lumps[0x50]['length'] // 28):
        sort = sorts[struct.unpack_from('<H', lump(0x50), m * 28 + 22)[0]]
        centre = struct.unpack_from('<f', lump(0x51), m * 32)[0]
        found.setdefault((sort[0] == floor, centre > 450), set()).add(sort[2])
    if found != {(True, False): {0}, (True, True): {1}, (False, False): {-1}, (False, True): {-1}}:
        raise RuntimeError(f'TF1 cubemaps by (envmapped, right room): {found}')
    pak = zipfile.ZipFile(io.BytesIO(lump(0x28)))
    for x in (0, 900):
        vmt = pak.read(f'materials/maps/tf1-cubemaps/compat/envmapped_{x}_0_100.vmt').decode()
        if f'"maps/tf1-cubemaps/c{x}_0_100"' not in vmt:
            raise RuntimeError(f'TF1 cubemap patch VMT: {vmt}')
        vtf = pak.read(f'materials/maps/tf1-cubemaps/c{x}_0_100.hdr.vtf')
        width, form, mips = (struct.unpack_from('<H', vtf, 16)[0], struct.unpack_from('<i', vtf, 52)[0], vtf[56])
        if (width, form, mips, len(vtf)) != (64, 0, 7, 88 + 4 * 6 * sum(4 ** k for k in range(7))):
            raise RuntimeError(f'TF1 cubemap VTF: {width} wide, format {form}, {mips} mips, {len(vtf)} bytes')
        # Mean red and green of the full-size faces, decoded as the world shader does.
        texels = vtf[-6 * 64 * 64 * 4:]
        mean = [sum(linear(texels[i + c]) * (texels[i + 3] / 255 * 3.984375 + 0.015625)
                    for i in range(0, len(texels), 4)) / (6 * 64 * 64) for c in (0, 1)]
        if x:
            mean.reverse()
        # SKY A of the walls around it, times the placeholder albedo 0.1.
        page_bytes = lump(0x62)
        width, height = struct.unpack_from('<2H', lump(0x53), 4)
        plane = page_bytes[:width * height * 4]
        lit = [linear(plane[i + (1 if x else 0)]) * (plane[i + 3] / 255 * 3.984375 + 0.015625)
               for i in range(0, len(plane), 4) if plane[i + (1 if x else 0)] > plane[i + (0 if x else 1)]]
        ratio = mean[0] / (0.1 * sum(lit) / len(lit))
        if mean[1] > 0.05 * mean[0] or not 0.6 < ratio < 1.7:
            raise RuntimeError(f'TF1 cubemap at {x}: colour {mean}, {ratio:.2f} times the walls\' light')
    reports.append({'game': 'titanfallonline', 'fixture': 'tf1-cubemaps', 'issues': []})


def box_phy(checksum, half, height):
    """A PHY file with one convex box: 2 x half wide, from z 0 to `height`."""
    corners = [(x, y, z) for z in (0, height) for y in (-half, half) for x in (-half, half)]
    tris = [(0, 1, 3), (0, 3, 2), (4, 7, 5), (4, 6, 7), (0, 5, 1), (0, 4, 5), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    ledge = struct.pack('<iiihh', 16 + 16 * len(tris), 0, 0, len(tris), 0)
    ledge += b''.join(struct.pack('<4I', 0, *t) for t in tris)
    # IVP keeps metres with Y down.
    ledge += b''.join(struct.pack('<4f', x * 0.0254, -z * 0.0254, y * 0.0254, 0) for x, y, z in corners)
    root = 48 + len(ledge)
    surface = struct.pack('<7f2i3i', 0, 0, 0, 0, 0, 0, 0, (root + 28) << 8, root, 0, 0, 0) + ledge
    surface += struct.pack('<ii5f', 0, 48 - root, 0, 0, 0, 0, 0)
    solid = b'VPHY' + struct.pack('<hhi4i', 0x100, 0, len(surface), 0, 0, 0, 0) + surface
    return struct.pack('<4i', 16, 0, 1, checksum) + struct.pack('<i', len(solid)) + solid


def prop_light_fixture(folder, command, reports, game):
    """Four props over a sunny floor: plain, "disableshadows", scaled and turned, and with its own
    lighting origin. Their collision model shadows the bake and the probes under it, their own
    probe sits at the model's illumination position, and only casters are in the shadow tree.
    The shadow meshes hold the world triangles the sun reaches."""
    tf1 = game == 'titanfallonline'
    model = 'models/compat/hull.mdl'
    target = Path(command[4]) / 'assets' / model
    target.parent.mkdir(parents=True, exist_ok=True)
    mdl = bytearray(256)
    struct.pack_into('<4sIi', mdl, 0, b'IDST', 52 if tf1 else 53, 77)
    struct.pack_into('<3f', mdl, 92 if tf1 else 96, 8, 0, 40)
    struct.pack_into('<6f', mdl, 104 if tf1 else 108, -32, -16, 0, 32, 48, 64)
    phy = box_phy(77, 32, 64)
    target.write_bytes(bytes(mdl) if tf1 else bytes(mdl) + phy)
    if tf1:
        target.with_suffix('.phy').write_bytes(phy)
    prop = lambda x, **keys: entity(classname='prop_static', model=model, origin=f'{x} 0 64', _cullradius='64', **keys)
    props = (prop(-512), prop(-128, disableshadows='1'), prop(256, modelscale='2', angles='0 90 0', skin='3', solid='0'),
             prop(700, flags='6', _remap_prop_lighting_origin='700 0 300'),
             entity(classname='prop_static', model=model, origin='900 -300 64', angles='0 90 0', modelscale='2', disableshadows='1'),
             prop(-400, flags='22', _remap_prop_lighting_origin='-400 -300 -8'))  # inside the floor
    found = {}
    for name, extra in (('prop-light', ''), ('prop-light-all', '"_remap_all_shadow_casters" "1"\n')):
        path = folder / f'{name}.map'
        path.write_text('{\n"classname" "worldspawn"\n"_bouncescale" "0"\n' + extra + box((-1024, -512, -32), (1024, 512, 0), 'bump')
                        + '\n' + box((-900, 300, 200), (-700, 500, 216), 'bump') + '\n}\n'
                        + entity(classname='info_player_start', origin='0 -300 8')
                        + entity(classname='light_environment', origin='0 0 300', angles='60 0 0', pitch='-60', _light='255 255 255 400', _ambient='90 90 90 100')
                        + ''.join(props), encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        if validate(bsp)['issues']:
            raise RuntimeError(f'{game} {name}: {validate(bsp)["issues"]}')
        data, lumps = bsp.read_bytes(), inspect(bsp)['lumps']
        lump = lambda i: data[lumps[i]['offset']:lumps[i]['offset'] + lumps[i]['length']]
        vertices = list(struct.iter_unpack('<3f', lump(0x7C)))
        index = [v[0] for v in struct.iter_unpack('<H', lump(0x7E))]
        found[name] = [[vertices[i] for i in index[t:t + 3]] for t in range(0, len(index), 3)]
        if extra:
            continue
        sky = struct.unpack_from('<I', lump(0x7B), 8)[0]
        tree = {v[0] - ((sky + 63) & ~63) for v in struct.iter_unpack('<H', lump(0x64))}
        if tree != {0, 2, 3}:
            raise RuntimeError(f'{game} {name}: props {sorted(tree)} are in the shadow tree')
        # The last prop has neither an editor copy nor "_cullradius": the box in its .mdl bounds it.
        objects = [v[0] for v in struct.iter_unpack('<H', lump(0x78))]
        box5 = struct.unpack_from('<3ff3f', lump(0x79), 32 * objects.index(((sky + 63) & ~63) + 4))
        if max(abs(a - b) for a, b in zip(box5[:3] + box5[4:], (804, -364, 64, 932, -236, 192))) > 0.1:
            raise RuntimeError(f'{game} {name}: bounds of the prop without an editor copy {box5}')
        own = [v[0] for v in struct.iter_unpack('<I', lump(0x66))]
        refs = [(v[:3], v[3]) for v in struct.iter_unpack('<3fI' if tf1 else '<3fIi', lump(0x68))]
        sunlit = [struct.unpack_from('<h', lump(0x65), 48 * i + 30)[0] / 8192 for i in range(lumps[0x65]['length'] // 48)]
        # Turned by 90 degrees and scaled by 2, the illumination position (8, 0, 40) goes to (0, 16, 80).
        for i, spot in enumerate(((-504, 0, 104), (-120, 0, 104), (256, 16, 144), (700, 0, 300))):
            at = [p for p, probe in refs if probe == own[i] and abs(p[1]) < 1000]  # not a far corner
            if len(at) != 1 or max(abs(a - b) for a, b in zip(at[0], spot)) > 0.01 or sunlit[own[i]] != 1:
                raise RuntimeError(f'{game} {name}: probe of prop {i} at {at}, sun {sunlit[own[i]]}')
        # A probe in a wall or floor moves out of it, or the prop is black.
        at = [p for p, probe in refs if probe == own[5]]
        if len(at) != 1 or not 0 < at[0][2] < 40:
            raise RuntimeError(f'{game} {name}: probe of the prop lit from inside the floor at {at}')
        # Outside the references' box TF1's engine lights things with the highest probe.
        low, high = (tuple(f(p[k] for p, _ in refs) for k in range(3)) for f in (min, max))
        if tf1 and not (all(v < -1000 for v in low) and all(v > 1000 for v in high)):
            raise RuntimeError(f'{game} {name}: probe references only span {low} to {high}')
        # The sun travels along +x: a hull 64 to 128 units up shades the floor probes just past it.
        for x, expected in ((-512, 0 if tf1 else 1 / 8192), (-128, 1)):
            near = {sunlit[probe] for p, probe in refs if 0 <= p[0] - x <= 64 and abs(p[1]) < 20 and 20 < p[2] < 30}
            if near != {expected}:
                raise RuntimeError(f'{game} {name}: sun {near} on the probes under the prop at {x}')
        if tf1:
            start = parse_directory(lump(0x23), lumps[0x23]['offset'])[0]['relative_offset']
            sprp = decode_sprp_v12(lump(0x23)[start:])['placements']
            fields = [(p[9], p[10], p[11], p[28]) for p in sprp]
            if fields != [(6, 4, 0, 1), (6, 0x14, 0, 1), (0, 4, 3, 2), (6, 6, 0, 1), (6, 0x14, 0, 2), (6, 0x16, 0, 1)]:
                raise RuntimeError(f'TF1 static prop solid, flags, skin and scale: {fields}')
        else:
            start = parse_directory(lump(0x23), lumps[0x23]['offset'])[0]['relative_offset']
            named = [p['cubemap_raw'] for p in decode_sprp_v13(lump(0x23)[start:], True)['placements']]
            if len(named) != len(props) or any(c >= lumps[0x2A]['length'] // 16 for c in named):
                raise RuntimeError(f'TF2 static props name cubemaps {named}')
    lit, every = found['prop-light'], found['prop-light-all']
    bottom = lambda tris, z: sum(all(abs(v[2] - z) < 0.01 for v in t) for t in tris)
    if (bottom(lit, 0), bottom(lit, -32), bottom(lit, 216), bottom(lit, 200)) != (bottom(every, 0), 0, bottom(every, 216), 0):
        raise RuntimeError(f'{game}: hidden faces in the shadow meshes')
    if not (bottom(every, -32) and bottom(every, 200) and bottom(lit, 0) and bottom(lit, 216)):
        raise RuntimeError(f'{game}: sunlit faces missing from the shadow meshes')
    reports.append({'game': game, 'fixture': 'prop-light', 'issues': []})


def tf1_drawn_shadow_fixture(folder, command, reports):
    """TF1's bake uses the drawn models of props: a solid sheet without a collision model shades
    the floor, holes in an alpha-tested one let the sun through, and glass casts nothing."""
    assets = folder.parent / 'assets'
    (assets / 'models/compat').mkdir(parents=True, exist_ok=True)
    (assets / 'textures/compat').mkdir(parents=True, exist_ok=True)
    # 64 x 64 texels, the left half empty.
    texels = b''.join(bytes((128, 128, 128, 255 if x >= 32 else 0)) for _ in range(64) for x in range(64))
    (assets / 'textures/compat/sheet.tga').write_bytes(struct.pack('<3B2HB4H2B', 0, 0, 2, 0, 0, 0, 0, 0, 64, 64, 32, 8) + texels)
    flags = {'solid': '', 'holes': ' $compileflag alphashadow\n', 'glass': ' $compileflag trans\n'}
    (assets / 'shaders/sheets.shader').write_text(''.join(
        f'textures/compat/sheet_{kind}\n{{\n qer_editorimage textures/compat/sheet.tga\n{flag}}}\n' for kind, flag in flags.items()))
    dark = {}
    for kind in ('none', *flags):
        if kind != 'none':  # an OBJ's Y is up
            (assets / f'models/compat/sheet_{kind}.obj').write_text(
                f'usemtl textures/compat/sheet_{kind}\nv -128 0 -128\nv 128 0 -128\nv 128 0 128\nv -128 0 128\n'
                'vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\nf 1/1 2/2 3/3 4/4\nf 4/4 3/3 2/2 1/1\n', encoding='ascii')
        path = folder / f'drawn-shadow-{kind}.map'
        path.write_text('{\n"classname" "worldspawn"\n"_bouncescale" "0"\n' + box((-512, -512, -16), (512, 512, 0), 'bump') + '\n}\n'
                        + entity(classname='info_player_start', origin='0 -400 8')
                        + entity(classname='light_environment', origin='0 0 300', angles='90 0 0', pitch='-90', _light='255 255 255 400', _ambient='90 90 90 100')
                        + ('' if kind == 'none' else entity(classname='prop_static', model=f'models/compat/sheet_{kind}.obj', origin='0 0 64')), encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        if validate(bsp)['issues']:
            raise RuntimeError(f'TF1 drawn shadow {kind}: {validate(bsp)["issues"]}')
        inventory = inspect(bsp)
        sky, offset, dark[kind] = inventory_payload(bsp, inventory, 98), 0, 0
        for _, w, h in load_records(bsp, inventory)[83]:
            dark[kind] += sum(a > 128 for a in sky[offset + w * h * 4 + 3:offset + w * h * 8:4])
            offset += w * h * 8
    solid = dark['solid'] - dark['none']
    if not solid > 100 or dark['glass'] != dark['none'] or not 0.4 < (dark['holes'] - dark['none']) / solid < 0.6:
        raise RuntimeError(f'TF1 drawn shadow: dark texels {dark}')
    reports.append({'game': 'titanfallonline', 'fixture': 'tf1-drawn-shadow', 'issues': []})


def cutout_shadow_fixture(folder, command, reports, game):
    """Alpha-tested world faces in the baked sun, as in retail: Titanfall 2's shadow has the
    texture's holes, Titanfall 1's is solid unless the texture is mostly empty."""
    import analyze_rtl
    assets = folder.parent / 'assets'
    (assets / 'textures/compat').mkdir(parents=True, exist_ok=True)
    kinds = {'half': 64, 'sparse': 16}  # solid columns of 128
    for kind, solid in kinds.items():
        texels = b''.join(bytes((128, 128, 128, 255 if x < solid else 0)) for _ in range(64) for x in range(128))
        (assets / f'textures/compat/cutout_{kind}.tga').write_bytes(struct.pack('<3B2HB4H2B', 0, 0, 2, 0, 0, 0, 0, 0, 128, 64, 32, 8) + texels)
    (assets / 'shaders/cutouts.shader').write_text(''.join(
        f'textures/compat/cutout_{kind}\n{{\n $shadertype LitBumpGeneric\n $compileflag alphashadow\n qer_editorimage textures/compat/cutout_{kind}.tga\n}}\n' for kind in kinds))
    dark = {}
    for kind, material in (('none', None), ('solid', 'bump'), ('half', 'cutout_half'), ('sparse', 'cutout_sparse')):
        path = folder / f'cutout-shadow-{kind}.map'
        path.write_text('{\n"classname" "worldspawn"\n"_bouncescale" "0"\n"_lightmapscale" "0.25"\n' + box((-512, -512, -16), (512, 512, 0), 'bump')
                        + ('\n' + box((-256, -256, 64), (256, 256, 66), material) if material else '') + '\n}\n'
                        + entity(classname='info_player_start', origin='0 -400 8')
                        + entity(classname='light_environment', origin='0 0 300', angles='90 0 0', pitch='-90', _light='255 255 255 400', _ambient='90 90 90 100'), encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        if validate(bsp)['issues']:
            raise RuntimeError(f'{game} cut-out shadow {kind}: {validate(bsp)["issues"]}')
        world = analyze_rtl.Map(bsp)
        dark[kind] = 0
        for page, texels in world.texels().items():
            floor = (abs(texels['pos'][:, 2]) < 1) & (texels['normal'][:, 2] > 0.9)
            y, x = texels['y'][floor], texels['x'][floor]
            _, w, h = world.headers[page]
            if game == 'titanfallonline':
                offset = sum(8 * a * b for _, a, b in world.headers[:page]) + 4 * w * h
                dark[kind] += sum(world.sky[offset + 4 * (int(b) * w + int(a)) + 3] > 128 for a, b in zip(x, y))
            else:
                slots, seen = world.slots(page)
                dark[kind] += int((((slots >= 0) & (seen > 128)).any(-1)[y, x] == 0).sum())
    share = {kind: (dark[kind] - dark['none']) / max(dark['solid'] - dark['none'], 1) for kind in kinds}
    expected = {'half': 1, 'sparse': 0.125} if game == 'titanfallonline' else {'half': 0.5, 'sparse': 0.125}
    if dark['solid'] - dark['none'] < 100 or any(abs(share[kind] - expected[kind]) > 0.12 for kind in kinds):
        raise RuntimeError(f'{game} cut-out shadow: dark texels {dark}, shares {share}')
    reports.append({'game': game, 'fixture': 'cutout-shadow', 'issues': []})


def refract_fixture(folder, command, reports):
    """Retail TF1 draws Refract materials (airbase, corporate) with unlit-TS vertices; other
    surfaces of that type become unlit, as R1Delta draws them black."""
    path = folder / 'refract.map'
    path.write_text('{\n"classname" "worldspawn"\n' + box((-256, -256, -16), (256, 256, 0), 'bump') + '\n'
                    + box((-64, 0, 0), (64, 4, 128), 'refract') + '\n' + box((-64, 64, 0), (64, 68, 128), 'ts') + '\n}\n'
                    + entity(classname='info_player_start', origin='0 -100 8'), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    issues = validate(bsp)['issues']
    records = load_records(bsp, inspect(bsp))
    # Flags and vertex type of both kinds of unlit mesh, as mp_airbase has them.
    kinds = {(mesh[-1] & 0x100610, mesh[4], records[82][mesh[-2]][1]) for mesh in records[80] if mesh[-1] & 0x400}
    if issues or kinds != {(0x100610, 3, -1), (0x100400, 0, -1)} or not records[74]:
        raise RuntimeError(f'TF1 refract surfaces: {issues} {kinds}, {len(records[74])} unlit-TS vertices')
    reports.append({'game': 'titanfallonline', 'fixture': 'tf1-refract', 'issues': []})


def brush_corners(records, index):
    """Corners of a CM brush, from its box and cutting planes."""
    from itertools import combinations
    brush = records[92][index]
    planes = [(tuple(float(s) if a == b else 0.0 for b in range(3)), s * brush[a] + brush[a + 6]) for a in range(3) for s in (1, -1)]
    for j in range(brush[3]):
        offset = brush[9] + j
        plane = records[1][records[85][0][6] + offset - records[93][offset][0]]
        planes.append((plane[:3], plane[3]))
    cross = lambda a, b: (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    dot = lambda a, b: sum(x * y for x, y in zip(a, b))
    corners = []
    for (n0, d0), (n1, d1), (n2, d2) in combinations(planes, 3):
        a, b, c = cross(n1, n2), cross(n2, n0), cross(n0, n1)
        determinant = dot(n0, a)
        if abs(determinant) > 1e-6:
            point = tuple((d0 * a[k] + d1 * b[k] + d2 * c[k]) / determinant for k in range(3))
            if all(dot(n, point) <= d + 0.01 for n, d in planes):
                corners.append(point)
    return corners


def rotated_bounds_fixture(folder, command, reports, game):
    """A wall 30 degrees off the axes gets a turned mesh box and collision box, and one number for all its cells."""
    path = folder / 'rotated-bounds.map'
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    def wall(x, y, z):
        return (c * x - s * y + 300, s * x + c * y - 200, z)
    faces = [((400, 8, 0), (-400, 8, 0), (-400, -8, 0)), ((-400, -8, 128), (-400, 8, 128), (400, 8, 128)),
             ((-400, -8, 128), (400, -8, 128), (400, -8, 0)), ((400, -8, 128), (400, 8, 128), (400, 8, 0)),
             ((400, 8, 128), (-400, 8, 128), (-400, 8, 0)), ((-400, 8, 128), (-400, -8, 128), (-400, -8, 0))]
    brush_text = '{\n' + '\n'.join(' '.join('( %.6f %.6f %.6f )' % wall(*p) for p in face) + ' compat/envmapped 0 0 0 1 1 0 0 0'
                                  for face in faces) + '\n}'
    path.write_text('{\n"classname" "worldspawn"\n' + box((-1024, -1024, -16), (1024, 1024, 0), 'bump') + '\n' + brush_text + '\n}\n'
                    + entity(classname='info_player_start', origin='0 0 8'), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    issues = validate(bsp)['issues']
    records = load_records(bsp, inspect(bsp))
    turned = {(s, b) for s, b in zip(records[87], records[88]) if b[7]}
    if issues or len(turned) != 1:
        raise RuntimeError(f'{game} rotated bounds: {issues} {turned}')
    (group, _, word), bound = next(iter(turned))
    corners = brush_corners(records, (word >> 8) & 0xffff)
    if (abs(bound[3] / -32768 - c) > 1e-3 or abs(bound[7] / -32768 - s) > 1e-3 or not 400 < bound[4] <= 403 or
            not 8 < bound[5] <= 11 or len(corners) < 8 or outside_collision_box(bound, corners, 0) or not group):
        raise RuntimeError(f'{game} turned collision box: group {group}, {bound}')
    numbers = [q[0] for q in records[87] if q[0]]
    if records[85][0][5] != max(numbers) + 1:
        raise RuntimeError(f'{game} straddle groups: {records[85][0][5]} for {sorted(set(numbers))}')
    # Sides with an edge of 16 units or less are thin: all but the wall's two broad ones.
    brush = records[92][(word >> 8) & 0xffff]
    first = 6 * brush[5] + brush[9]
    faces = [p[0] for p in records[94][first:first + 6 + brush[3]] if not p[0] & 0x4000]
    if sum(bool(p & 0x8000) for p in faces) != 4 or len(faces) != 6:
        raise RuntimeError(f'{game} thin sides: {[hex(p) for p in faces]}')
    # The box is |x - t y| and |y + t x| about the smallest sphere, with t in steps of 1/126.
    if not any(abs(abs(b[7]) - math.tan(math.radians(30))) < 0.01 and b[4] * b[5] / (1 + b[7] ** 2) < 410 * 14 for b in records[81]):
        raise RuntimeError(f'{game} mesh boxes do not turn: {records[81]}')
    lit = [m for m in records[80] if m[-1] & 0x200]
    fields = 5 if game == 'titanfallonline' else 6  # styles[4], luxel origin and extents
    if any(m[fields:fields + 4] not in ((0, -1, -1, -1), (-1, -1, -1, -1)) for m in lit):
        raise RuntimeError(f'{game} mesh styles: {[m[fields:fields + 8] for m in lit]}')
    reports.append({'game': game, 'fixture': 'rotated-bounds', 'issues': []})


def brush_entity_origin_fixture(folder, command, reports, game):
    """A brush entity with an "origin" is whole, has bounds around all of its sides, and is lit where it stands.

    Its brush lies around the map's origin, half inside the world's floor. The same brush written at its place
    without an "origin" must get the same lightmap.
    """
    place = (512, 256, 512)
    room = [((-1024, -1024, -32), (1024, 1024, 0), 'bump'), ((-1024, -1024, 1024), (1024, 1024, 1056), 'sky_shell'),
            ((-1056, -1024, 0), (-1024, 1024, 1024), 'bump'), ((1024, -1024, 0), (1056, 1024, 1024), 'bump'),
            ((-1024, -1056, 0), (1024, -1024, 1024), 'bump'), ((-1024, 1024, 0), (1024, 1056, 1024), 'bump')]
    nodraw = folder.parent / 'assets/shaders/brush_entity.shader'
    nodraw.write_text('textures/compat/brush_entity_nodraw\n{\n $compileflag nodraw\n $contentflag solid\n}\n')
    lightmaps = {}
    for name in ('origin', 'absolute', 'nodraw'):
        shift = place if name == 'absolute' else (0, 0, 0)
        cube = box(tuple(v - 64 for v in shift), tuple(v + 64 for v in shift), 'bump').split('\n')
        if name == 'nodraw':  # the underside makes no mesh
            cube[1] = cube[1].replace('compat/bump', 'compat/brush_entity_nodraw')
        keys = '' if name == 'absolute' else '"origin" "%d %d %d"\n' % place
        path = folder / f'brush-entity-{name}.map'
        path.write_text('{\n"classname" "worldspawn"\n"_viewportals" "1"\n"_bouncescale" "0"\n'
                        + '\n'.join(box(*b) for b in room) + '\n}\n'
                        + '{\n"classname" "func_brush"\n' + keys + '\n'.join(cube) + '\n}\n'
                        + entity(classname='info_player_start', origin='-512 0 8')
                        + entity(classname='light_environment', origin='0 0 900', pitch='-60', angles='60 30 0',
                                 _light='255 240 220 600', _ambient='150 180 255 100'), encoding='utf-8')
        extra = ['-singlelightprobe'] if game == 'apexlegends' else []
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + extra + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        inventory = inspect(bsp)
        bounds = struct.unpack_from('<6f', inventory_payload(bsp, inventory, 14), 64 if game == 'apexlegends' else 32)
        want = tuple(v - 64 for v in shift) + tuple(v + 64 for v in shift)
        if game == 'apexlegends':  # remap moves the absolute one to its centre and writes the "origin"
            want = (-64,) * 3 + (64,) * 3
        issues = validate(bsp)['issues']
        if issues or any(abs(a - b) > 1.01 for a, b in zip(bounds, want)):
            raise RuntimeError(f'{game} brush entity {name}: bounds {bounds}, expected {want}; {issues}')
        lightmaps[name] = inventory_payload(bsp, inventory, 98)
    a, b = lightmaps['origin'], lightmaps['absolute']
    different = sum(abs(x - y) > 2 for x, y in zip(a, b))
    if not a or len(a) != len(b) or different > len(a) // 1000:
        raise RuntimeError(f'{game}: a brush entity with an origin is lit elsewhere: {different} of {len(a)} bytes differ')
    reports.append({'game': game, 'fixture': 'brush-entity-origin', 'issues': []})


def material_flags_fixture(folder, command, reports, game):
    """Texture data, meshes and patch headers share a material's flags: 0x800 $bumpmap, 0x10 $translucent, 0x20 vertex colour.

    TF1 reads them from a mounted VMT. TF2 has none: 0x800 is on all lit-bump, 0x10 on trans and decal materials.
    """
    want = ({'bump': 0xa00, 'plain': 0x200, 'trans': 0xa10, 'colour': 0xa20, 'no_vmt_decal': 0x210, 'no_vmt': 0x200}
            if game == 'titanfallonline' else
            {'bump': 0xa00, 'plain': 0xa00, 'trans': 0xa10, 'colour': 0xa00, 'no_vmt_decal': 0xa10, 'no_vmt': 0xa00})
    path = folder / 'material-flags.map'
    parts = [box((-512, -512, -16), (1024, 512, 0), 'flag_bump')]
    for i, name in enumerate(want):
        parts.append(box((128 * i, 0, 32), (128 * i + 64, 64, 64), f'flag_{name}'))
        rows = '\n'.join('( ' + ' '.join(f'( {128 * i + 32 * u} {-200 + 32 * v} {48 + 8 * (u == 1)} {u} {v} )' for v in range(3)) + ' )'
                         for u in range(3))
        parts.append(f'{{\npatchDef2\n{{\ncompat/flag_{name}\n( 3 3 0 0 0 )\n(\n{rows}\n)\n}}\n}}')
    path.write_text('{\n"classname" "worldspawn"\n' + '\n'.join(parts) + '\n}\n'
                    + entity(classname='info_player_start', origin='0 0 100'), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    issues = validate(bsp)['issues']
    inventory = inspect(bsp)
    records = load_records(bsp, inventory)
    lump, table = inventory['lumps'][43], inventory['lumps'][44]
    with bsp.open('rb') as stream:
        stream.seek(lump['offset'])
        strings = stream.read(lump['length'])
        stream.seek(table['offset'])
        offsets = struct.unpack(f"<{table['length'] // 4}I", stream.read(table['length']))
    names = [strings[offsets[t[3]]:].split(b'\0')[0].decode().lower().replace(chr(92), '/').rsplit('flag_', 1)[-1] for t in records[2]]
    data = {name: t[8] & 0xffff for name, t in zip(names, records[2])}
    meshes = {(names[records[82][m[-2]][0]], m[-1] & 0xffff) for m in records[80]}
    headers = {(names[h[2]], h[1] & 0xffff) for h in records[69]}
    if issues or data != want or meshes != set(want.items()) or headers != set(want.items()):
        raise RuntimeError(f'{game} material flags: {issues} {data} {meshes} {headers}')
    reports.append({'game': game, 'fixture': 'material-flags', 'issues': []})


def many_textures_fixture(folder, command, reports, game):
    """Brush sides keep their own texture past number 511; the field was once taken for 9 bits."""
    path = folder / 'many-textures.map'
    path.write_text('{\n"classname" "worldspawn"\n"_viewportals" "0"\n' + '\n'.join(
        box((64 * (i % 25) - 800, 64 * (i // 25) - 800, 0), (64 * (i % 25) - 768, 64 * (i // 25) - 768, 32), f'many{i}')
        for i in range(600)) + '\n}\n' + entity(classname='info_player_start', origin='0 0 64'), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    issues = validate(bsp)['issues']
    records = load_records(bsp, inspect(bsp))
    used = {p[0] & 0x3fff for p in records[94]}
    if issues or len(records[2]) != 600 or used != set(range(600)):
        raise RuntimeError(f'{game} brush side textures: {issues} {len(used)} used of {len(records[2])}')
    reports.append({'game': game, 'fixture': 'many-textures', 'issues': []})


def tf1_lump_coverage(folder, reports):
    """The fixtures together write exactly the 70 lumps that 29 retail TF1 maps populate."""
    retail = {0, 1, 2, 3, 14, 24, 29, 30, 35, 36, 40, 42, 43, 44, 54, 66, 68, 69, 70, 71, 72, 73, 74, 79, 80, 81, 82,
              83, *range(85, 122), 123, 124, 125, 126, 127}
    written = {lump['index'] for bsp in folder.glob('*.bsp') for lump in inspect(bsp)['lumps'] if lump['length']}
    if written != retail:
        raise RuntimeError(f'TF1 lumps without a fixture: {sorted(retail - written)}, not in retail: {sorted(written - retail)}')
    reports.append({'game': 'titanfallonline', 'fixture': 'tf1-lump-coverage', 'issues': []})


def occluder_fixture(folder, command, reports):
    """func_occluder brushes and patches become the occlusion mesh, and draw and collide as nothing."""
    path = folder / 'occluder.map'
    group = '{\n"classname" "func_occluder"\n%s\n}\n'
    parts = {'none': '', 'brush': group % box((-64, 0, 0), (64, 16, 128), 'bump'), 'patch': group % PATCH}
    seen = {}
    for name, occluder in parts.items():
        path.write_text('{\n"classname" "worldspawn"\n' + box((-256, -256, -16), (256, 256, 0), 'bump') + '\n}\n'
                        + entity(classname='info_player_start', origin='0 -100 8') + occluder, encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        issues = validate(bsp)['issues']
        if issues:
            raise RuntimeError(f'TF1 occluder {name}: {issues}')
        records = load_records(bsp, inspect(bsp))
        seen[name] = [len(records[i]) for i in (117, 118, 80, 92, 69)]
        if name == 'brush':
            points = {tuple(round(x) for x in v) for v in records[117]}
            corners = {(x, y, z) for x in (-64, 64) for y in (0, 16) for z in (0, 128)}
            if points != corners or seen[name][:2] != [8, 36]:
                raise RuntimeError(f'TF1 occluder box: {seen[name]} {points}')
    if (seen['none'][:2] != [0, 0] or not seen['patch'][1] or seen['brush'][2:] != seen['none'][2:]
            or seen['patch'][2:] != seen['none'][2:]):
        raise RuntimeError(f'TF1 occluder lumps: {seen}')
    reports.append({'game': 'titanfallonline', 'fixture': 'tf1-occluder', 'issues': []})


def many_props_fixture(folder, command, reports, game):
    """16,900 props in one cell, like retail Angel City's 18,364: no tree node may pass 255 children.
    Large props at one edge, like its vistas, keep the merge going."""
    path = folder / 'many-props.map'
    path.write_text('{\n"classname" "worldspawn"\n"_viewportals" "0"\n' + box((-4096, -4096, -32), (4096, 4096, 0), 'bump') + '\n}\n'
                    + entity(classname='info_player_start', origin='0 0 8')
                    + ''.join(entity(classname='prop_static', model='models/compat/many.mdl', _cullradius='3000' if x > 127 else '16',
                                     disableshadows='1', origin=f'{60 * x - 3870} {60 * y - 3870} 32')
                              for x in range(130) for y in range(130)), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        if subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT).returncode:
            raise RuntimeError(f'{game}: 16,900 static props do not compile')
    issues = validate(path.with_suffix('.bsp'))['issues']
    if issues:
        raise RuntimeError(f'{game} many-props: {issues}')
    reports.append({'game': game, 'fixture': 'many-props', 'issues': []})


def water_props_fixture(folder, command, reports, game):
    """A prop only in water is drawn there (flag 8), a dry one above it (4), one across the surface both."""
    walls = [((-528, -528, -16), (528, 528, 0)), ((-528, -528, 512), (528, 528, 528)),
             ((-528, -528, 0), (-512, 528, 512)), ((512, -528, 0), (528, 528, 512)),
             ((-512, -528, 0), (512, -512, 512)), ((-512, 512, 0), (512, 528, 512))]
    path = folder / 'water-props.map'
    shaders = folder / 'assets/shaders'
    shaders.mkdir(parents=True, exist_ok=True)
    (shaders / 'pool-water.shader').write_text('textures/compat/pool_water\n{\n $shadertype Water\n}\n')
    level = box((-512, -512, 0), (512, 512, 200), 'pool_water')
    # The second pool's top slopes: it still floats objects at its highest point, with a warning.
    sloped = level.replace('{\n', '{\n( 512 0 100 ) ( -512 512 190 ) ( 512 512 100 ) compat/pool_water 0 0 0 1 1 0 0 0\n', 1)
    for name, water in (('level', level), ('sloped', sloped)):
        path.write_text('{\n"classname" "worldspawn"\n' + '\n'.join([box(*wall, 'bump') for wall in walls] + [water]) + '\n}\n'
                        + entity(classname='info_player_start', origin='0 0 300')
                        + ''.join(entity(classname='prop_static', model='models/compat/many.mdl', _cullradius='16',
                                         disableshadows='1', origin=f'0 0 {z}') for z in (64, 200, 400)), encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-2] + ['-fs_basepath', str(folder)] + command[-2:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        warned = b'Water brush without a level top' in path.with_suffix('.log').read_bytes()
        if warned != (name == 'sloped'):
            raise RuntimeError(f'{game} water-props: level-top warning {warned} for the {name} pool')
        if name == 'sloped':
            continue
        bsp = path.with_suffix('.bsp')
        records = load_records(bsp, inspect(bsp))
        water_draw_checks(records)
        # Each water surface has a face turned over under it, with the VMT's bottom material.
        surface = [m for m in records[80] if m[-1] & 0x3400 == 0x3000]
        under = [m for m in records[80] if m[-1] & 0x3400 == 0x3400]
        if (not surface or not under or any(m[-1] & 0x300000 != 0x200000 for m in under)
                or b'water_floating_village_beneath' not in bsp.read_bytes().lower()):
            raise RuntimeError(f'{game} water-props: {len(surface)} water and {len(under)} underside meshes')
        lump = inspect(bsp)['lumps'][35]
        data = bsp.read_bytes()[lump['offset']:lump['offset'] + lump['length']]
        start = parse_directory(data, lump['offset'])[0]['relative_offset']
        flags = [p[10] & 12 for p in decode_sprp_v12(data[start:])['placements']]
        if flags != [8, 12, 4]:
            raise RuntimeError(f'{game} water-props: draw flags {flags}, not [8, 12, 4]')
    reports.append({'game': game, 'fixture': 'water-props', 'issues': []})


def lightmap_split_fixture(folder, command, reports, game):
    # A lit floor about 1,500 texels long at 16 units per texel: larger than a
    # 1,024-texel page, it must be cut into page tiles, not shrunk as a whole.
    # One cell: automatic visibility cells would already cut the floor into short pieces.
    path = folder / 'lightmap-split.map'
    path.write_text('{\n"classname" "worldspawn"\n"_viewportals" "0"\n' + box((-12000, -512, -16), (12000, 512, 0), 'bump') + '\n}\n'
                    + entity(classname='light_environment', origin='0 0 512', pitch='-60', angles='60 30 0',
                             _light='255 240 220 600', _ambient='150 180 255 100'))
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    if validate(bsp)['issues']:
        raise RuntimeError(f'lightmap split: {validate(bsp)["issues"]}')
    if 'split into page-sized tiles' not in path.with_suffix('.log').read_text(errors='replace'):
        raise RuntimeError('oversized lightmap island was not split')
    data = bsp.read_bytes()
    offset, size = struct.unpack_from('<II', data, 16 + 16 * 0x53)  # LIGHTMAP_HEADERS: type, width, height
    texels = sum(w * h for _, w, h in struct.iter_unpack('<IHH', data[offset:offset + size]))
    if texels < 24000 * 1024 / 256:  # the top face alone at full resolution
        raise RuntimeError('split lightmap lost resolution')
    reports.append({'game': game, 'fixture': 'lightmap-split', 'issues': []})

# A floor with a roof over its x<0 half. The sun travels down at 60 degrees
# towards +x+y, so the roof's shadow reaches past its edge to about x=+84.
LIT_FIXTURE = (
    # Bounce is off so the roof check below isolates sky occlusion; bounce has
    # its own unit test in lightbake_tests.cpp.
    # One visibility cell, so the floor stays one face with one lightmap mapping.
    '{\n"classname" "worldspawn"\n"_bouncescale" "0"\n"_viewportals" "0"\n'
    + box((-512, -512, -16), (512, 512, 0), "bump") + "\n"
    + box((-512, -512, 256), (0, 512, 272), "bump") + "\n"
    + box((-512, -512, 768), (512, 512, 800), "sky_shell") + "\n}\n"
    + entity(classname="light_environment", origin="0 0 512", pitch="-60", angles="60 30 0",
             _light="255 240 220 600", _ambient="150 180 255 100")
    + entity(classname="light_spot", origin="0 384 200", pitch="-90", angles="90 0 0",
             _light="255 255 255 400", _distance="400", _cone="45", _inner_cone="20")
    + entity(classname="light", origin="256 -256 64", _light="255 200 150 200", _distance="256")
    + entity(classname="light", origin="-256 0 64", _light="255 255 255 255", _distance="256", realtime="0")
    # Menu stage: environment 1 inside its volume, with a stage spotlight.
    + entity(classname="light_environment", lightEnvironmentIndex="*1", origin="5000 0 300", pitch="-50",
             angles="50 120 0", _light="255 255 255 765", _ambient="255 255 255 51")
    + entity(classname="light_environment_volume", lightEnvironmentIndex="*1", origin="5000 0 0",
             **{f"*trigger_brush_0_plane_{i}": f"{n} 1024" for i, n in enumerate(
                 ("-1 0 0", "1 0 0", "0 -1 0", "0 1 0", "0 0 -1", "0 0 1"))})
    + entity(classname="light_spot", origin="5000 -200 200", pitch="-40", angles="40 90 0",
             _light="255 255 255 255", _distance="500", _cone="50", shadow="0")
    + entity(classname="info_target_clientside", script_name="menu_scene_ref", origin="5000 0 0", angles="0 -90 0")
)


# Five sealed rooms, each 512 units wide and 1,024 units apart. Ambient is zero
# and every floor is roofed, so the dark room is a native control and each lit
# room isolates one world-light class.
TF2_LIGHT_CLASS_ROOMS = {"dark": 0, "baked_point": 1024, "realtime_point": 2048,
                         "spot": 3072, "pbr_spot": 4096}


def _tf2_light_class_room(cx):
    return "\n".join([
        box((cx - 256, -256, -16), (cx + 256, 256, 0), "bump"),
        box((cx - 256, -256, 256), (cx + 256, 256, 272), "bump"),
        box((cx - 256, -256, 0), (cx - 192, 256, 256), "bump"),
        box((cx + 192, -256, 0), (cx + 256, 256, 256), "bump"),
        box((cx - 192, -256, 0), (cx + 192, -192, 256), "bump"),
        box((cx - 192, 192, 0), (cx + 192, 256, 256), "bump"),
    ])


TF2_LIGHT_CLASS_FIXTURE = (
    '{\n"classname" "worldspawn"\n"_bouncescale" "0"\n'
    + "\n".join(_tf2_light_class_room(cx) for cx in TF2_LIGHT_CLASS_ROOMS.values()) + "\n}\n"
    + entity(classname="light_environment", origin="0 0 512", pitch="-60", angles="60 30 0",
             _light="255 255 255 50", _ambient="0 0 0 0")
    + entity(classname="light", origin=f'{TF2_LIGHT_CLASS_ROOMS["baked_point"]} 0 96',
             _light="255 255 255 255", _distance="256", realtime="0")
    + entity(classname="light", origin=f'{TF2_LIGHT_CLASS_ROOMS["realtime_point"]} 0 96',
             _light="255 255 255 255", _distance="256")
    + entity(classname="light_spot", origin=f'{TF2_LIGHT_CLASS_ROOMS["spot"]} 0 200', pitch="-90",
             angles="90 0 0", _light="255 255 255 400", _distance="400", _cone="45", _inner_cone="20")
    + entity(classname="light_spot", origin=f'{TF2_LIGHT_CLASS_ROOMS["pbr_spot"]} 0 200', pitch="-90",
             angles="90 0 0", _light="255 255 255 50", _distance="400", _cone="45", _inner_cone="20",
             _pbr_falloff="1")
)


# One sealed room: a spot aimed by "target" (its angles point straight down and
# must be overridden), a spot whose target is missing (falls back to angles) and
# a styled point light (retail has no light styles; it bakes as style 0).
TF2_TARGETED_SPOT_FIXTURE = (
    '{\n"classname" "worldspawn"\n"_bouncescale" "0"\n'
    + _tf2_light_class_room(0) + "\n}\n"
    + entity(classname="light_spot", origin="-100 0 200", pitch="-90", angles="90 0 0",
             target="spot_aim", _light="255 255 255 400", _distance="400", _cone="45")
    + entity(classname="info_target", origin="0 0 100", targetname="spot_aim")
    + entity(classname="light_spot", origin="100 0 200", pitch="-90", angles="90 0 0",
             target="no_such_entity", _light="255 255 255 400", _distance="400", _cone="45")
    + entity(classname="light", origin="0 100 96", style="5", realtime="0",
             _light="255 255 255 255", _distance="256")
)


# Two sunlit boxes with matched geometry: one opaque, one alpha-tested. The
# compile-only sky shell must not enter either shadow stream.
TF2_ALPHA_SHADOW_FIXTURE = (
    '{\n"classname" "worldspawn"\n"_bouncescale" "0"\n'
    + box((-512, -512, -16), (512, 512, 0), "bump") + "\n"
    + box((-32, -32, 256), (32, 32, 288), "bump") + "\n"
    + box((992, -32, 256), (1056, 32, 288), "alpha_caster") + "\n"
    + box((-512, -512, 768), (1536, 512, 800), "sky_shell") + "\n}\n"
    + entity(classname="light_environment", origin="0 0 512", pitch="-60", angles="60 30 0",
             _light="255 255 255 50", _ambient="0 0 0 0")
)


# Two open-top bays, 5,000 units apart. Environment 1 applies only inside its
# trigger volume; its local light gives stage probes a distinct hardware link.
TF2_ENV_VOLUME_FIXTURE = (
    '{\n"classname" "worldspawn"\n"_bouncescale" "0"\n'
    + box((-256, -256, -16), (256, 256, 0), "bump") + "\n"
    + box((4744, -256, -16), (5256, 256, 0), "bump") + "\n"
    + box((-512, -512, 768), (5504, 512, 800), "sky_shell") + "\n}\n"
    + entity(classname="light_environment", origin="0 0 512", pitch="-60", angles="60 30 0",
             _light="255 180 100 600", _ambient="220 90 40 120")
    + entity(classname="light_environment", lightEnvironmentIndex="*1", origin="5000 0 512",
             pitch="-50", angles="50 120 0", _light="100 180 255 600", _ambient="40 100 255 120")
    + entity(classname="light_environment_volume", lightEnvironmentIndex="*1", origin="5000 0 0",
             **{f"*trigger_brush_0_plane_{i}": f"{n} 1024" for i, n in enumerate(
                 ("-1 0 0", "1 0 0", "0 -1 0", "0 1 0", "0 0 -1", "0 0 1"))})
    + entity(classname="info_target_clientside", script_name="menu_scene_ref",
             origin="5000 0 0", angles="0 -90 0")
    + entity(classname="light", origin="0 -200 128", _light="255 100 50 300",
             _distance="256", realtime="0")
    + entity(classname="light", origin="5000 -200 128", _light="50 100 255 300",
             _distance="256", realtime="0")
)


# Retail's usual numbering (19 of 23 TF2 MP maps): the menu stage is *0 and the
# playable map *1. The environment no volume claims must own the sun's shadows.
TF2_ENV_MENU_FIRST_FIXTURE = (
    '{\n"classname" "worldspawn"\n"_bouncescale" "0"\n'
    + box((-256, -256, -16), (256, 256, 0), "bump") + "\n"
    + box((4744, -256, -16), (5256, 256, 0), "bump") + "\n"
    + box((-512, -512, 768), (5504, 512, 800), "sky_shell") + "\n}\n"
    + entity(classname="light_environment", lightEnvironmentIndex="*0", origin="5000 0 512",
             pitch="-50", angles="50 120 0", _light="100 180 255 600", _ambient="40 100 255 120")
    + entity(classname="light_environment_volume", lightEnvironmentIndex="*0", origin="5000 0 0",
             **{f"*trigger_brush_0_plane_{i}": f"{n} 1024" for i, n in enumerate(
                 ("-1 0 0", "1 0 0", "0 -1 0", "0 1 0", "0 0 -1", "0 0 1"))})
    + entity(classname="info_target_clientside", script_name="menu_scene_ref",
             origin="5000 0 0", angles="0 -90 0")
    + entity(classname="light_environment", lightEnvironmentIndex="*1", origin="0 0 512",
             pitch="-60", angles="60 30 0", _light="255 180 100 600", _ambient="220 90 40 120")
)



# Three floor islands with a block each. Cubemap "near" sits by the left and
# middle islands, "far" by the right one. An envmap_volume targeting "far"
# encloses the middle island: retail gives a mesh the cubemap of the highest
# priority volume around its centre, so the middle meshes must take "far"
# although "near" is closer; the left ones keep the nearest ("near"). A slab
# joins those two islands, as a room's floor does: its faces stand outside the
# volume, and merging must not mix them with the ones inside.
TF2_ENVMAP_VOLUME_FIXTURE = (
    # One visibility cell: split meshes would take a cubemap by the way each face looks.
    '{\n"classname" "worldspawn"\n"_bouncescale" "0"\n"_viewportals" "0"\n'
    + box((-700, -128, -16), (-400, 128, 0), "bump") + "\n"
    + box((-600, -32, 0), (-536, 32, 64), "bump") + "\n"
    + box((-400, -128, -16), (-150, 128, 0), "bump") + "\n"
    + box((-150, -128, -16), (150, 128, 0), "bump") + "\n"
    + box((-32, -32, 0), (32, 32, 64), "bump") + "\n"
    + box((1850, -128, -16), (2150, 128, 0), "bump") + "\n"
    + box((1968, -32, 0), (2032, 32, 64), "bump") + "\n}\n"
    + entity(classname="env_cubemap", targetname="near", origin="-300 0 128")
    + entity(classname="env_cubemap", targetname="far", origin="2000 0 128")
    + '{\n"classname" "envmap_volume"\n"target" "far"\n"priority" "1"\n'
    + box((-200, -200, -64), (200, 200, 256), "skip") + "\n}\n"
    + entity(classname="light", origin="0 0 200", _light="255 255 255 300", _distance="512", realtime="0")
)


def envmap_volume_checks(bsp, apex=False):
    """Mesh cubemaps follow envmap_volume before distance, also where meshes touch.
    In Titanfall 2 the right island's faces towards "near" have it in front of them and "far"
    behind; Apex takes the nearest whichever way a face looks."""
    with bsp.open("rb") as stream:
        def lump(index):
            stream.seek(16 + index * 16)
            offset, length = struct.unpack("<2I", stream.read(8))
            stream.seek(offset)
            return stream.read(length)
        meshes, bounds, cubemaps = lump(0x50), lump(0x51), lump(0x2A)
    if len(cubemaps) // 16 != 2:
        raise RuntimeError(f"envmap-volume fixture: {len(cubemaps) // 16} cubemaps, expected 2")
    seen = {}
    for i in range(len(meshes) // 28):
        cubemap = struct.unpack_from("<b", meshes, i * 28 + 11)[0]
        if cubemap < 0:
            continue
        x = struct.unpack_from("<f", bounds, i * 32)[0]
        region = "left" if x < -200 else "middle" if x < 1000 else "right"
        seen.setdefault(region, set()).add(cubemap)
    expected = {"left": {0}, "middle": {1}, "right": {1} if apex else {0, 1}}
    if seen != expected:
        raise RuntimeError(f"envmap-volume fixture cubemaps by region {seen}, expected {expected}")
    return seen

def tangent_checks(bsp, titanfall1=False, apex=False):
    """Bump-lit tangents follow retail. TF2: unit, along +dP/du, bit 31 = mirrored,
    second word zero. TF1: plain tangent and bitangent normal indices, the
    bitangent being cross(normal, tangent) flipped to follow +dP/dv. Apex: TF2's
    first word alone, and brushes are opaque white (alpha blends material layers)."""
    with bsp.open("rb") as stream:
        def lump(index):
            stream.seek(16 + index * 16)
            offset, length, _, _ = struct.unpack("<4I", stream.read(16))
            stream.seek(offset)
            return stream.read(length)
        positions = list(struct.iter_unpack("<3f", lump(0x03)))
        normals = list(struct.iter_unpack("<3f", lump(0x1E)))
        bump = list(struct.iter_unpack("<2I2f4B2fI" if apex else "<2I2f4B4f2I", lump(0x49)))
        indices = [i[0] for i in struct.iter_unpack("<H", lump(0x4F))]
        sorts = list(struct.iter_unpack("<4hi", lump(0x52)))
        meshes = list(struct.iter_unpack("<IHHHBBIHHHHI", lump(0x50)))
        if apex:
            meshes = [(m[0], m[1], 0, 0, m[4] & 0xFF, 0, 0, 0, 0, 0, m[10], 0)
                      for m in struct.iter_unpack("<IH8HHI", lump(0x50))]
            if any(v[4:8] != (255, 255, 255, 255) for v in bump):
                raise RuntimeError("Apex brush vertex is not opaque white")
    dot = lambda a, b: sum(x * y for x, y in zip(a, b))
    sub = lambda a, b: tuple(x - y for x, y in zip(a, b))
    cross = lambda a, b: (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    checked = 0
    for tri, count, _, _, kind, _, _, _, _, _, sort, _ in meshes:
        if kind != 2:
            continue
        base = sorts[sort][4]
        for t in range(count):
            a, b, c = (base + i for i in indices[tri + 3 * t: tri + 3 * t + 3])
            p = [positions[bump[k][0]] for k in (a, b, c)]
            uv = [(bump[k][2], bump[k][3]) for k in (a, b, c)]
            e1, e2 = sub(p[1], p[0]), sub(p[2], p[0])
            d1, d2 = sub(uv[1], uv[0]), sub(uv[2], uv[0])
            det = d1[0] * d2[1] - d1[1] * d2[0]
            if abs(det) < 1e-9:
                continue
            du = tuple((x * d2[1] - y * d1[1]) / det for x, y in zip(e1, e2))
            dv = tuple((y * d1[0] - x * d2[0]) / det for x, y in zip(e1, e2))
            word, second = (bump[a][-1], 0) if apex else bump[a][-2:]
            n, tangent = normals[bump[a][1]], normals[word & (0xffffffff if titanfall1 else 0x7fffffff)]
            if (second and not titanfall1) or abs(dot(tangent, tangent) - 1) > 1e-3 or abs(dot(tangent, n)) > 1e-3:
                raise RuntimeError("tangent is not a unit vector perpendicular to the normal")
            if titanfall1:
                bitangent = normals[second]
                expected = cross(n, tangent)
                if dot(cross(n, tangent), dv) < 0:
                    expected = tuple(-x for x in expected)
                if dot(tangent, du) <= 0 or dot(bitangent, expected) < 0.999:
                    raise RuntimeError("TF1 tangent or bitangent disagrees with retail convention")
            elif dot(tangent, du) <= 0 or (dot(cross(n, tangent), dv) < 0) != bool(word >> 31):
                raise RuntimeError("tangent direction or handedness bit disagrees with retail convention")
            checked += 1
    if not checked:
        raise RuntimeError("no bump-lit triangles to check")


def tf1_editorclass_fixture(folder, command, reports, game):
    """TF1 editor classes go to _fx.ent under their retail classname, as in all
    29 retail TF1 maps (R1Delta VPKs, 6 Dec 2026): info_particle_system_clientside
    becomes info_particle_system with an editorclass key, and likewise for the
    info_target_fx classes."""
    path = folder / 'tf1-editorclass.map'
    path.write_text('{\n"classname" "worldspawn"\n' + box((-256, -256, -16), (256, 256, 0), 'bump') + '\n}\n' +
                    entity(classname='info_particle_system_clientside', origin='0 0 64', effect_name='env_fire_tiny') +
                    entity(classname='info_target_fx_clientside', origin='64 0 64', effect_name='env_fire_tiny') +
                    entity(classname='info_target_fx', origin='-64 0 64', effect_name='env_fire_tiny') +
                    # as it comes out of a compiled map
                    entity(classname='info_target', editorclass='info_target_fx', origin='-64 64 64') +
                    entity(classname='info_target', origin='0 64 64'),
                    encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    fx = path.with_name(path.stem + '_fx.ent')
    text = fx.read_text(encoding='latin-1') if fx.is_file() else ''
    if text.startswith('ENTITIES'):
        text = text.split('\n', 1)[1]
    found = sorted((e.get('classname'), e.get('editorclass')) for e in (dict(v) for v in parse_entities(text)))
    expected = [('info_particle_system', 'info_particle_system_clientside'), ('info_target', 'info_target_fx'),
                ('info_target', 'info_target_fx'),
                ('info_target_clientside', 'info_target_fx_clientside')]
    if found != expected:
        raise RuntimeError(f'TF1 editor classes in _fx.ent: {found}, expected {expected}')
    reports.append({'game': game, 'fixture': 'tf1-editorclass', 'issues': []})


def tf1_realtime_light_fixture(folder, command, reports, game):
    """v29 world-light flags/order and realtime-light texels follow retail TF1:
    flags 0/30/14/6, realtime lights before baked ones, and texels holding up to
    four one-byte hardware light indices (255 = unused, filled in order) that
    name realtime point/spot lights, never the sun or a baked light."""
    path = folder / 'tf1-realtime-lights.map'
    path.write_text('{\n"classname" "worldspawn"\n"_bouncescale" "0"\n' +
                    box((-512, -512, -16), (512, 512, 0), 'bump') + '\n}\n' +
                    entity(classname='light_environment', origin='0 0 512', pitch='-60', angles='60 30 0',
                           _light='255 240 220 600', _ambient='150 180 255 100') +
                    entity(classname='light', origin='-256 0 64', _light='255 255 255 255', _distance='256',
                           realtime='0') +
                    entity(classname='light', origin='256 -256 64', _light='255 200 150 200', _distance='256') +
                    entity(classname='light_spot', origin='0 256 200', pitch='-90', angles='90 0 0',
                           _light='255 255 255 400', _distance='400', _cone='45', _inner_cone='20', realtime_shadows='1'),
                    encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    issues = validate(bsp)['issues']
    if issues:
        raise RuntimeError(f'v29 realtime-light fixture: {issues}')
    inventory = inspect(bsp)
    records = load_records(bsp, inventory)
    lights = records[54]
    hardware = [i for i, light in enumerate(lights) if light[13] != 5]
    kinds = {}
    for h, w in enumerate(hardware):
        light = lights[w]
        kinds[h] = (light[13], light[22], tuple(round(v) for v in light[0:3]))
    expected = {(3, 0): 'sun', (1, 6): 'baked point', (1, 30): 'realtime point', (2, 14): 'realtime_shadows 1 spot'}
    found = {expected.get((t, f), f'unexpected type {t} flags {f}') for t, f, _ in kinds.values()}
    if found != set(expected.values()) or any(l[22] != 0 for l in lights if l[13] == 5):
        raise RuntimeError(f'v29 world-light flags: {sorted(found)}')
    suns = [l for l in lights if l[13] == 3]
    if not suns or any(abs(a - b) > 1e-5 for a, b in zip(records[123][0][4:7], suns[-1][6:9])):
        raise RuntimeError('LEVEL_INFO sun vector must be the last sun record normal')
    order = [kinds[h][1] for h in sorted(kinds)]
    realtime_last = max(i for i, f in enumerate(order) if f in (14, 30))
    if any(f == 6 for f in order[:realtime_last]):
        raise RuntimeError(f'v29 realtime lights must precede baked lights: {order}')
    rtl = inventory_payload(bsp, inventory, 105)
    texels = sum(w * h for _, w, h in records[83])
    if len(rtl) != texels * 4:
        raise RuntimeError('v29 realtime-light plane must hold four bytes per texel')
    allowed = {h for h, (t, f, _) in kinds.items() if f in (14, 30)}
    seen = set()
    for i in range(texels):
        slots = rtl[i * 4:i * 4 + 4]
        used = [b for b in slots if b != 255]
        if list(slots[:len(used)]) != used:
            raise RuntimeError('v29 realtime-light slots must fill in order')
        if any(b not in allowed for b in used) or len(set(used)) != len(used):
            raise RuntimeError(f'v29 realtime-light texel names a non-realtime or repeated light: {used}')
        seen.update(used)
    if seen != allowed:
        raise RuntimeError(f'v29 realtime lights missing from texels: {sorted(allowed - seen)}')
    # SKY: per page, an A plane then a B plane of four bytes per texel. TF1's
    # B alpha is baked sun occlusion, so the open, sunlit floor must hold 0s.
    sky = inventory_payload(bsp, inventory, 98)
    alphas, offset = [], 0
    for _, w, h in records[83]:
        count = w * h
        alphas += list(sky[offset + count * 4 + 3:offset + count * 8:4])
        offset += count * 8
    if 0 not in alphas or set(alphas) - {0, 64, 128, 192, 255}:
        raise RuntimeError('v29 SKY B alpha must hold baked sun occlusion (0 where sunlit)')
    reports.append({'game': game, 'fixture': 'tf1-realtime-lights', 'issues': []})


def inventory_payload(bsp, inventory, index):
    entry = inventory['lumps'][index]
    external = next((e for e in entry['external_files'] if e['variant'] == 'default'), None)
    if external:
        return Path(external['path']).read_bytes()
    with Path(bsp).open('rb') as stream:
        stream.seek(entry['offset'])
        return stream.read(entry['length'])


def tf1_shadow_fixture(folder, command, reports, game):
    path = folder / 'tf1-shadow-casters.map'
    path.write_text('{\n"classname" "worldspawn"\n"_bouncescale" "0"\n' +
                    box((-256, -256, -16), (256, 256, 0), 'bump') + '\n' +
                    box((-128, -128, 64), (0, 128, 80), 'bump') + '\n' +
                    box((64, -64, 128), (128, 64, 144), 'alpha_caster') + '\n' +
                    box((-256, -256, 256), (256, 256, 272), 'sky_alpha') + '\n}\n' +
                    entity(classname='light_environment', origin='0 0 192', pitch='-90',
                           _light='255 255 255 600', _ambient='150 180 255 100'), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    issues = validate(bsp)['issues']
    if issues:
        raise RuntimeError(f'v29 shadow fixture: {issues}')
    inventory = inspect(bsp)
    records = load_records(bsp, inventory)
    sun_directions = [light[6:9] for light in records[54] if light[13] == 3]
    if sun_directions != [records[123][0][4:7]]:
        raise RuntimeError('v29 LEVEL_INFO must agree with the gameplay sun direction')
    draw_heights = set()
    for mesh in records[80]:
        if mesh[-1] & 4 or mesh[-1] & 0x600 != 0x200:
            continue
        start, triangles = mesh[:2]
        base = records[82][mesh[-2]][-1]
        for (index,) in records[79][start:start + 3 * triangles]:
            position = records[73][base + index][0]
            height = records[3][position][2]
            draw_heights.add(height)
            if height <= 80:
                texture_flags = records[2][records[82][mesh[-2]][0]][-1]
                if (mesh[-1] | texture_flags) & 0x800:
                    raise RuntimeError('v29 opaque caster received a $bumpmap flag')
    if 256 not in draw_heights:
        raise RuntimeError('v29 compile-only sky is missing from drawable mesh geometry')
    if records[100] or records[99] != [(0,) * 11]:
        raise RuntimeError('v29 prop-free CSM tree must have one bounded empty node')
    for lump, expected in ((124, 80), (125, 144)):
        heights = {vertex[2] for vertex in records[lump]}
        if expected not in heights or any(height >= 256 for height in heights):
            raise RuntimeError(f'v29 shadow vertex pool {lump} lost real casters or includes sky')
    if any(vertex[2] in (128, 144) for vertex in records[124]):
        raise RuntimeError('v29 alpha caster was also emitted as an opaque caster')
    alpha_rows = [row for row in records[127] if row[2] == 0]
    if len(alpha_rows) != 1:
        raise RuntimeError(f'expected one v29 alpha mesh, found {alpha_rows}')
    alpha_sort = alpha_rows[0][3]
    alpha_texture_index = records[82][alpha_sort][0]
    alpha_texture = records[2][alpha_texture_index]
    alpha_meshes = [mesh for mesh in records[80] if records[82][mesh[-2]][0] == alpha_texture_index]
    if (not alpha_meshes or any(not mesh[-1] & 0x800 for mesh in alpha_meshes)
            or not alpha_texture[-1] & 0x800):
        raise RuntimeError('v29 alpha caster is missing its $bumpmap flag')
    if alpha_texture[4:8] != (128, 256, 128, 256):
        raise RuntimeError(f'v29 alpha caster lost its native VTF dimensions: {alpha_texture}')
    alpha_uv = {vertex[3:] for vertex in records[125] if vertex[2] == 144}
    if not {(0.5, 0.25), (1.0, -0.25)} <= alpha_uv:
        raise RuntimeError(f'v29 alpha caster did not use native UV scaling: {alpha_uv}')
    reports.append({'game': game, 'fixture': 'tf1-shadow-casters', 'issues': []})
    control = folder / 'tf1-no-shadow-meshes.map'
    control.write_text(path.read_text(encoding='utf-8').replace(
        '"_bouncescale" "0"', '"_bouncescale" "0"\n"_remap_no_shadow_meshes" "1"', 1), encoding='utf-8')
    with control.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(control)], stdout=log, stderr=subprocess.STDOUT, check=True)
    control_bsp = control.with_suffix('.bsp')
    control_inventory = inspect(control_bsp)
    control_records = load_records(control_bsp, control_inventory)
    def lighting_planes(path, header):
        with path.open('rb') as stream:
            planes = []
            for lump in (98, 105):
                entry = header['lumps'][lump]
                stream.seek(entry['offset'])
                planes.append(stream.read(entry['length']))
            return planes
    if (validate(control_bsp)['issues'] or any(control_records[lump] for lump in range(124, 128)) or
            any(control_records[lump] != records[lump] for lump in (54, 83, 99, 100, 101)) or
            lighting_planes(control_bsp, control_inventory) != lighting_planes(bsp, inventory)):
        raise RuntimeError('v29 shadow-mesh opt-out changed sun, atlas or CSM metadata')
    reports.append({'game': game, 'fixture': 'tf1-no-shadow-meshes', 'issues': []})
    models = folder.parent / 'assets/models/compat'
    models.mkdir(parents=True, exist_ok=True)
    model = models / 'shadow_prop.obj'
    model.write_text('v 0 0 0\nv 8 0 0\nv 0 0 4\nf 1 2 3\n', encoding='ascii')
    prop = folder / 'tf1-shadow-prop.map'
    prop.write_text(path.read_text(encoding='utf-8') + entity(
        classname='prop_static', model='models/compat/shadow_prop.obj', origin='100 100 32'), encoding='utf-8')
    with prop.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(prop)], stdout=log, stderr=subprocess.STDOUT, check=True)
    prop_bsp = prop.with_suffix('.bsp')
    prop_records = load_records(prop_bsp, inspect(prop_bsp))
    world_meshes = prop_records[14][0][7]
    prop_base = (prop_records[123][0][2] + 63) & ~63
    if (validate(prop_bsp)['issues'] or prop_base == world_meshes or
            prop_records[100] != [(prop_base,)] or (prop_base,) not in prop_records[120]):
        # Retail TF1 numbers static props from firstSkyMeshIndex rounded up to 64
        # in both cell and CSM references (TF1 static props draw, 7 December 2026).
        raise RuntimeError('v29 static prop must use the 64-aligned ID in cell and shadow references')
    reports.append({'game': game, 'fixture': 'tf1-shadow-prop-id', 'issues': []})


def lit_fixture_checks(bsp):
    """Structural and shadow checks on the lit Titanfall 2 fixture."""
    with bsp.open("rb") as stream:
        def lump(index):
            stream.seek(16 + index * 16)
            offset, length, _, _ = struct.unpack("<4I", stream.read(16))
            stream.seek(offset)
            return stream.read(length)
        lights = list(struct.iter_unpack("<12f3i7f3i3f", lump(0x36)))
        headers = list(struct.iter_unpack("<I2H", lump(0x53)))
        level = struct.unpack("<4I3f", lump(0x7B))
        suns = [l for l in lights if l[13] == 3]
        if not suns or any(abs(a - b) > 1e-5 for a, b in zip(level[4:7], suns[-1][6:9])):
            raise RuntimeError("LEVEL_INFO sun vector must be the last sun record normal")
        sky, rtl, pages = lump(0x62), lump(0x69), list(struct.iter_unpack("<63h", lump(0x7A)))
        positions = list(struct.iter_unpack("<3f", lump(0x03)))
        normals = list(struct.iter_unpack("<3f", lump(0x1E)))
        bump = list(struct.iter_unpack("<2I2f4B4f2i", lump(0x49)))
        sorts = list(struct.iter_unpack("<4hi", lump(0x52)))
        parents = list(struct.iter_unpack("<i6I", lump(0x04)))
        probes = list(struct.iter_unpack("<16h4B4hI", lump(0x65)))
        tree = list(struct.iter_unpack("<2I", lump(0x67)))
        references = list(struct.iter_unpack("<3fIi", lump(0x68)))
        cubemaps = [c[:3] for c in struct.iter_unpack("<4i", lump(0x2A))]
        shadow_positions = list(struct.iter_unpack("<3f", lump(0x7C)))
    if not any(p[2] == 768 for p in positions):
        raise RuntimeError("Compile-only sky shell missing from render geometry")
    if any(p[2] >= 768 for p in shadow_positions) or not any(p[2] == 272 for p in shadow_positions):
        raise RuntimeError("Shadow meshes must keep the opaque roof and exclude the compile-only sky shell")
    if parents != [(0, 0, len(probes), 0, len(references), 0, len(tree))] or not probes:
        raise RuntimeError(f"light probe parent info {parents} does not match the probe lumps")
    if sorted(r[3] for r in references) != list(range(len(probes))):
        raise RuntimeError("probe references do not cover each probe exactly once")
    for x, y, z, _, cubemap in references:
        near = min(range(len(cubemaps)), key=lambda i: sum((a - b) ** 2 for a, b in zip(cubemaps[i], (x, y, z))))
        if cubemap != near:
            raise RuntimeError(f"probe reference at {(x, y, z)} names cubemap {cubemap}, not its nearest {near}")
    leaves = [n for n in tree if n[0] & 3 == 3]
    if sum(n[1] for n in leaves) != len(references) or max(n[1] for n in leaves) > 8:
        raise RuntimeError("probe tree leaves do not partition the references")

    def probe_near(x, y, z):
        ref = min(references, key=lambda r: (r[0] - x) ** 2 + (r[1] - y) ** 2 + (r[2] - z) ** 2)
        return probes[ref[3]]
    # Hardware indices: sun 0, menu sun 1, spot 2, menu spot 3, realtime point 4, static point 5.
    stage = probe_near(5000, 0, 64)
    if stage[15] != 8192 or 3 not in stage[20:24]:
        raise RuntimeError(f"menu-stage probe lacks its environment's sun or spotlight: {stage}")
    if probe_near(256, -256, 64)[16] == 0 or 4 not in probe_near(256, -256, 64)[20:24]:
        raise RuntimeError("probe beside the realtime point light has no link to it")
    # 1, not 0: the engine draws no sun on a prop whose probe holds 0.
    if probe_near(-300, 0, 64)[15] != 1 or probe_near(400, 0, 64)[15] != 8192:
        raise RuntimeError("probe sun visibility does not follow the roof")
    # Retail links baked lights from probes too (characters have no lightmap).
    if 5 not in probe_near(-256, 0, 64)[20:24]:
        raise RuntimeError("probe beside the static point light has no link to it")
    if any(i in (1, 3) for page in pages for i in page):
        raise RuntimeError("menu-stage lights entered the gameplay RTL pages")
    if [(l[13], l[22]) for l in lights] != [(5, 0), (5, 0), (3, 24), (3, 24), (2, 28), (2, 28), (1, 28), (1, 4)]:
        raise RuntimeError(f"world light order/flags: {[(l[13], l[22]) for l in lights]}")
    if any(any(l[9:12]) or (l[13] == 5 and any(l[6:9])) or
           (l[13] == 1 and l[6:9] != (1.0, 0.0, 0.0)) for l in lights):
        raise RuntimeError('Unused world-light vectors contain uninitialized values')
    texels = sum(w * h for _, w, h in headers)
    if len(sky) != texels * 8 or len(rtl) != texels * 9 or len(headers) != 1:
        raise RuntimeError("lightmap planes do not match one header page")
    if not any(s[1] == 0 for s in sorts) or not pages:
        raise RuntimeError("no material sort or RTL page is bound to the lightmap")
    _, width, height = headers[0]
    # Affine world -> lightmap UV map from three floor-top vertices.
    floor = [(positions[v[0]], v[8], v[9]) for v in bump
             if abs(positions[v[0]][2]) < 1e-3 and normals[v[1]][2] > 0.99]
    if len(floor) < 3:
        raise RuntimeError("floor vertices missing from the lit bump pool")
    (p0, u0, v0), (p1, u1, v1), (p2, u2, v2) = floor[:3]
    det = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1])

    def texel(x, y):
        a = ((x - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (y - p0[1])) / det
        b = ((p1[0] - p0[0]) * (y - p0[1]) - (x - p0[0]) * (p1[1] - p0[1])) / det
        u = u0 + a * (u1 - u0) + b * (u2 - u0)
        v = v0 + a * (v1 - v0) + b * (v2 - v0)
        return int(v * height) * width + int(u * width)

    def realtime(x, y):
        i = texel(x, y)
        word = struct.unpack_from("<I", rtl, i * 4)[0]
        mask = rtl[texels * 4 + i * 4: texels * 4 + i * 4 + 4]
        if word == 0xffffffff:
            return {}
        page = pages[word >> 24]
        return {page[(word >> (6 * k)) & 63]: mask[k] for k in range(4) if (word >> (6 * k)) & 63 != 63}

    def sky_a(x, y):
        r, g, b, a = sky[texel(x, y) * 4: texel(x, y) * 4 + 4]
        return linear(r) * (a / 255 * 3.984375 + 0.015625)

    # Hardware indices: sun 0, menu sun 1, spot 2, menu spot 3, realtime point 4, static point 5.
    # Retail keeps the sun's slot only where the sun reaches the texel or a neighbour: none deep
    # under the roof, at most a mask-0 slot at the shadow's edge.
    for x, expected in ((-256, (None,)), (64, (None, 0)), (256, (255,)), (448, (255,))):
        if realtime(x, 0).get(0) not in expected:
            raise RuntimeError(f"sun mask at x={x}: {realtime(x, 0)} (expected {expected})")
    if realtime(256, -256).get(4) != 255:
        raise RuntimeError(f"realtime point light missing below it: {realtime(256, -256)}")
    if realtime(0, 384).get(2) is None:
        raise RuntimeError(f"spotlight missing below it: {realtime(0, 384)}")
    if any(5 in realtime(x, 0) for x in (-256, -128)):
        raise RuntimeError("static light was given an RTL slot")
    if not sky_a(-256, 0) > sky_a(-256, -448) + 0.05:
        raise RuntimeError(f"static light not baked into SKY A: {sky_a(-256, 0)} vs {sky_a(-256, -448)}")
    def sky_b(x, y):
        i = (texels + texel(x, y)) * 4
        return math.dist([v / 127 - 1 for v in sky[i:i + 3]], (0, 0, 0))

    if not sky_b(400, 0) > sky_b(-256, 0) + 0.05:
        raise RuntimeError(f"roof does not reduce the sky: {sky_b(400, 0)} vs {sky_b(-256, 0)}")


def tf2_light_class_checks(bsp):
    """Check the one-class-per-room fixture's world-light types and flags."""
    with bsp.open("rb") as stream:
        stream.seek(16 + 0x36 * 16)
        offset, length, _, _ = struct.unpack("<4I", stream.read(16))
        stream.seek(offset)
        lights = list(struct.iter_unpack("<12f3i7f3i3f", stream.read(length)))
        stream.seek(16 + 0x7B * 16)
        offset, length, _, _ = struct.unpack("<4I", stream.read(16))
        stream.seek(offset)
        level = struct.unpack("<4I3f", stream.read(length))
    found = [(light[13], light[22]) for light in lights]
    # Retail order (all 36 TF2 maps): ambients, suns, realtime spots, realtime
    # points, baked spots, baked points.
    expected = [(5, 0), (3, 24), (2, 28), (2, 56), (1, 28), (1, 4)]
    if found != expected:
        raise RuntimeError(f"light-class world lights: {found}, expected {expected}")
    suns = [light for light in lights if light[13] == 3]
    if not suns or any(abs(a - b) > 1e-5 for a, b in zip(level[4:7], suns[-1][6:9])):
        raise RuntimeError("LEVEL_INFO sun vector must be the last sun normal")
    return found


def tf2_targeted_spot_checks(bsp, log_text):
    """Check target-aimed spot normals, the angle fallback and style handling."""
    with bsp.open("rb") as stream:
        stream.seek(16 + 0x36 * 16)
        offset, length, _, _ = struct.unpack("<4I", stream.read(16))
        stream.seek(offset)
        lights = list(struct.iter_unpack("<12f3i7f3i3f", stream.read(length)))
    spots = sorted((l for l in lights if l[13] == 2), key=lambda l: l[0])
    points = [l for l in lights if l[13] == 1]
    if len(spots) != 2 or len(points) != 1:
        raise RuntimeError(f"targeted-spot fixture: {len(spots)} spots, {len(points)} points")
    r = 2 ** -0.5
    expected = {"targeted": (r, 0.0, -r), "fallback": (0.0, 0.0, -1.0)}
    for name, spot in zip(("targeted", "fallback"), spots):
        if any(abs(a - b) > 1e-4 for a, b in zip(spot[6:9], expected[name])):
            raise RuntimeError(f"{name} spot normal {spot[6:9]}, expected {expected[name]}")
    if any(l[14] != 0 for l in lights):
        raise RuntimeError("world lights must keep style 0")
    for needle in ('missing target "no_such_entity"', "has style 5"):
        if needle not in log_text:
            raise RuntimeError(f"targeted-spot log lacks warning: {needle}")
    # Retail TF2 keeps every light entity in _env.ent and info_target in
    # _script.ent (14 maps, 27 Nov 2026), not in the BSP entity lump.
    env = bsp.with_name(bsp.stem + "_env.ent")
    script = bsp.with_name(bsp.stem + "_script.ent")
    env_text = env.read_text(encoding="latin-1") if env.is_file() else ""
    script_text = script.read_text(encoding="latin-1") if script.is_file() else ""
    if env_text.count('"classname" "light_spot"') != 2 or env_text.count('"classname" "light"') != 1:
        raise RuntimeError("targeted-spot: light entities are not in the _env partition")
    if '"classname" "info_target"' not in script_text:
        raise RuntimeError("targeted-spot: info_target is not in the _script partition")
    return [tuple(round(v, 4) for v in s[6:9]) for s in spots]


def tf2_alpha_shadow_checks(bsp):
    """Check opaque and alpha-tested world sun-shadow mesh emission."""
    def lump(index):
        with bsp.open("rb") as stream:
            stream.seek(16 + index * 16)
            offset, length, _, _ = struct.unpack("<4I", stream.read(16))
            stream.seek(offset)
            return stream.read(length)
    opaque_vertices = list(struct.iter_unpack("<3f", lump(0x7C)))
    alpha_vertices = list(struct.iter_unpack("<5f", lump(0x7D)))
    meshes = list(struct.iter_unpack("<IIhh", lump(0x7F)))
    sorts = list(struct.iter_unpack("<4hi", lump(0x52)))
    opaque = [m for m in meshes if m[2] == 1 and m[3] == -1]
    alpha = [m for m in meshes if m[2] == 0 and 0 <= m[3] < len(sorts)]
    if not opaque or not alpha:
        raise RuntimeError(f"alpha-shadow mesh classes: {meshes}")
    if not any(abs(v[2] - 288) < 0.01 for v in opaque_vertices):
        raise RuntimeError("opaque caster missing from opaque shadow vertices")
    if not any(abs(v[2] - 288) < 0.01 for v in alpha_vertices):
        raise RuntimeError("alpha caster missing from alpha shadow vertices")
    if any(v[2] >= 768 for v in opaque_vertices) or any(v[2] >= 768 for v in alpha_vertices):
        raise RuntimeError("compile-only sky shell entered the shadow streams")
    return {"opaque_meshes": len(opaque), "alpha_meshes": len(alpha),
            "opaque_vertices": len(opaque_vertices), "alpha_vertices": len(alpha_vertices)}


def tf2_env_volume_checks(bsp):
    """Check that two light environments keep their local lights and probes apart."""
    def lump(index):
        with bsp.open("rb") as stream:
            stream.seek(16 + index * 16)
            offset, length, _, _ = struct.unpack("<4I", stream.read(16))
            stream.seek(offset)
            return stream.read(length)
    lights = list(struct.iter_unpack("<12f3i7f3i3f", lump(0x36)))
    envs = list(struct.iter_unpack("<6i3f", lump(0x05)))
    probes = list(struct.iter_unpack("<16h4B4hI", lump(0x65)))
    refs = list(struct.iter_unpack("<3fIi", lump(0x68)))
    found = [(light[13], light[22]) for light in lights]
    expected = [(5, 0), (5, 0), (3, 24), (3, 24), (1, 4), (1, 4)]
    if found != expected:
        raise RuntimeError(f"environment-volume world lights: {found}, expected {expected}")
    if len(envs) != 2 or envs[0][2] != 0 or envs[0][5] != envs[1][2]:
        raise RuntimeError(f"environment-volume shadow mesh ranges: {envs}")

    def probe_near(x, y, z):
        ref = min(refs, key=lambda r: (r[0] - x) ** 2 + (r[1] - y) ** 2 + (r[2] - z) ** 2)
        return probes[ref[3]]

    stage = probe_near(5005, 0, 64)
    gameplay = probe_near(5, 0, 64)
    # Hardware indices: gameplay sun 0, stage sun 1, gameplay point 2, stage point 3.
    if stage[15] <= 1 or 3 not in stage[20:24] or 2 in stage[20:24]:
        raise RuntimeError(f"stage probe lacks only environment-1 links: {stage}")
    if gameplay[15] <= 1 or 2 not in gameplay[20:24] or 3 in gameplay[20:24]:
        raise RuntimeError(f"gameplay probe lacks only environment-0 links: {gameplay}")
    return {"world_lights": found, "shadow_environments": envs,
            "stage_probe_links": list(stage[20:24]),
            "gameplay_probe_links": list(gameplay[20:24])}


def tf2_env_menu_first_checks(bsp):
    """With the menu stage at *0, each environment owns the casters and lightmap
    texels inside its own region, as retail does (TF2-32: all 36 retail maps).
    The stage (x 3976..6024) owns the first shadow meshes, gameplay the rest; the
    stage sun holds RTL slots only inside the stage's light_environment_volume,
    the gameplay sun only outside it."""
    def lump(index):
        with bsp.open("rb") as stream:
            stream.seek(16 + index * 16)
            offset, length, _, _ = struct.unpack("<4I", stream.read(16))
            stream.seek(offset)
            return stream.read(length)
    envs = list(struct.iter_unpack("<6i3f", lump(0x05)))
    if len(envs) != 2:
        raise RuntimeError(f"menu-first shadow environments: {envs}")
    stage, play = envs
    if stage[2] != 0 or stage[5] <= stage[2] or play[2] != stage[5] or play[5] <= play[2]:
        raise RuntimeError(f"menu-first: stage then gameplay must each own shadow meshes: {envs}")
    import analyze_rtl
    rtl_map = analyze_rtl.Map(bsp)
    suns = {("play" if abs(light["origin"][0]) < 1 else "stage"): rtl_map.hardware[i]
            for i, light in enumerate(rtl_map.lights) if light["type"] == 3}
    if len(suns) != 2:
        raise RuntimeError(f"menu-first: expected two suns, found {suns}")
    gathered = analyze_rtl.gather(rtl_map)
    slots, x = gathered["slots"], gathered["pos"][:, 0]
    # Slots are scored over +-1 texel, so allow two texels (32 units) at the face.
    inside, outside = x >= 3976 + 32, x < 3976 - 32
    counts = {f"{name}_{where}": int(((slots == hw).any(axis=1) & mask).sum())
              for name, hw in suns.items() for where, mask in (("inside", inside), ("outside", outside))}
    if counts["stage_inside"] == 0 or counts["play_outside"] == 0 or counts["stage_outside"] or counts["play_inside"]:
        raise RuntimeError(f"menu-first: sun RTL slots {counts}")
    return {"shadow_environments": envs, "sun_slots": counts}


def physics_checks(bsp, inventory, brushes, model_index=0, z_bounds=None, brush_clients=True):
    """Check TF1 world/entity IVP ledges, outward triangles and watertight edges.

    Like retail, each brush ledge's client data names the CM brush that contains
    it; patch prisms have no CM brush, so callers with prisms disable that check.
    """
    cm_brushes = load_records(bsp, inventory)[92]
    lump = inventory["lumps"][0x1D]
    with bsp.open("rb") as stream:
        stream.seek(lump["offset"])
        data = stream.read(lump["length"])
    model_offset = 0
    while True:
        model, size, keysize, count = struct.unpack_from("<4i", data, model_offset)
        if model in (model_index, -1):
            break
        model_offset += 16 + size + keysize
    if model != model_index or count < 1 or data[-16:] != struct.pack("<4i", -1, -1, 0, 0):
        raise RuntimeError(f"bad VPhysics model header {model, size, keysize, count}")
    keydata = data[model_offset + 16 + size:model_offset + 16 + size + keysize]
    if not keydata.startswith(b"staticsolid {" if model_index == 0 else b"solid {") or not keydata.endswith(b"\x00"):
        raise RuntimeError(f"bad VPhysics keydata {keydata[:40]!r}")
    offset, ledges = model_offset + 16, 0
    heights = []
    for _ in range(count):
        solid_size = struct.unpack_from("<i", data, offset)[0]
        solid = data[offset + 4:offset + 4 + solid_size]
        offset += 4 + solid_size
        if solid[:4] != b"VPHY" or solid[72:76] != b"IVPS":
            raise RuntimeError("VPhysics solid lacks VPHY/IVPS markers")
        # IVP mishandles -0.0: a z=0 floor stored as y=-0.0 made crates bounce
        # and wedge into it in TFO. No float in the solid may be negative zero.
        if any(solid[i:i + 4] == b"\x00\x00\x00\x80" for i in range(28, len(solid) - 3, 4)):
            raise RuntimeError("VPhysics solid stores a negative-zero float")
        surface = 28
        if struct.unpack_from("<I", solid, surface + 28)[0] >> 8 != solid_size - 28:
            raise RuntimeError("compact surface byte_size does not match the solid")
        nodes = [surface + struct.unpack_from("<i", solid, surface + 32)[0]]
        while nodes:
            node = nodes.pop()
            right, ledge = struct.unpack_from("<ii", solid, node)
            if right:
                nodes += [node + 28, node + right]
                continue
            ledges += 1
            ledge += node
            points_at, client, flags, triangles = struct.unpack_from("<iIIh", solid, ledge)
            def point(i):
                return struct.unpack_from("<3f", solid, ledge + points_at + 16 * i)
            def edge(address):
                word = struct.unpack_from("<I", solid, address)[0]
                opposite = (word >> 16) & 0x7FFF
                return word & 0xFFFF, opposite - 0x8000 if opposite & 0x4000 else opposite
            corners = sorted({edge(ledge + 20 + 16 * t + 4 * k)[0] for t in range(triangles) for k in range(3)})
            if brush_clients:
                if client >= len(cm_brushes):
                    raise RuntimeError(f"VPhysics ledge client data {client} is not a CM brush")
                cm = cm_brushes[client]
                for i in corners:
                    x, y, z = point(i)
                    world = (x * 39.3701, z * 39.3701, -y * 39.3701)
                    if any(abs(world[a] - cm[a]) > cm[6 + a] + 0.01 for a in range(3)):
                        raise RuntimeError(f"VPhysics ledge lies outside its CM brush {client}")
            heights.extend(-point(i)[1] * 39.3701 for i in corners)
            centre = [sum(point(i)[a] for i in corners) / len(corners) for a in range(3)]
            for t in range(triangles):
                tri = ledge + 16 + 16 * t
                ids = [edge(tri + 4 + 4 * k)[0] for k in range(3)]
                a, b, c = (point(i) for i in ids)
                u = [b[i] - a[i] for i in range(3)]
                v = [c[i] - a[i] for i in range(3)]
                n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
                if sum(n[i] * (a[i] - centre[i]) for i in range(3)) <= 0:
                    raise RuntimeError("VPhysics triangle faces inward")
                for k in range(3):
                    here = tri + 4 + 4 * k
                    other = here + 4 * edge(here)[1]
                    other_tri = ledge + 16 + 16 * ((other - ledge - 16) // 16)
                    other_k = (other - other_tri - 4) // 4
                    if edge(other)[0] != ids[(k + 1) % 3] or edge(other_tri + 4 + 4 * ((other_k + 1) % 3))[0] != ids[k]:
                        raise RuntimeError("VPhysics edge is not twinned with its reverse")
    if z_bounds is not None and any(abs(a - b) > 0.001 for a, b in zip((min(heights), max(heights)), z_bounds)):
        raise RuntimeError(f"VPhysics Z bounds {(min(heights), max(heights))} differ from {z_bounds}")
    if ledges != brushes:
        raise RuntimeError(f"expected {brushes} VPhysics ledges, got {ledges}")


def water_draw_checks(records):
    first, count = records[14][0][6:8]
    required = set()
    for cell, row in enumerate(records[107]):
        if row[3] < 0:
            continue
        root = records[119][cell]
        for (index,) in records[120][root[10]:root[10]+root[5]]:
            if first <= index < first+count and not records[80][index][-1] & 4:
                required.add(index)
                if not records[80][index][-1] & 0x200000:
                    raise RuntimeError(f'wet cell {cell} references above-only world mesh {index}')
    # Retail: bit 0x100000 for a mesh seen from dry cells, 0x200000 from wet ones.
    if any(row[3] >= 0 for row in records[107]):
        use = {}
        for cell, row in enumerate(records[107]):
            root = records[119][cell]
            for (index,) in records[120][root[10]:root[10]+root[5]]:
                use[index] = use.get(index, 0) | (0x200000 if row[3] >= 0 else 0x100000)
        for index in range(first, first + count):
            flags = records[80][index][-1]
            if index in use and not flags & 4 and flags & 0x300000 != use[index]:
                raise RuntimeError(f'world mesh {index} has water bits {flags & 0x300000:#x}, not {use[index]:#x}')
    if not records[36] and any(mesh[-1] & 0x200000 for mesh in records[80][first:first+count]):
        raise RuntimeError('dry fixture unexpectedly gained underwater draw flags')
    return required


def intermission_fixtures(folder, command, reports, game):
    world = '{\n"classname" "worldspawn"\n' + box((0, 0, 0), (256, 64, 128), 'bump') + '\n}\n'
    native = {'classname': 'info_spawnpoint_human_start', 'origin': '32 32 160', 'angles': '5 45 0'}
    regular = {'classname': 'info_spawnpoint_human', 'origin': '128 32 160', 'angles': '0 90 0'}
    authored = {'classname': 'info_intermission', 'origin': '1 2 3', 'angles': '4 5 6', 'targetname': 'authored'}
    legacy = {'classname': 'info_player_start', 'origin': '64 32 160', 'angle': '135'}
    cases = [('spawn-camera-fallback', [regular, native], native),
             ('spawn-camera-authored', [native, authored], authored),
             ('spawn-camera-legacy-yaw', [legacy], dict(legacy, angles='0 135 0')),
             ('spawn-camera-no-spawn', [], None)]
    for name, entities, expected in cases:
        path = folder / (name + '.map')
        path.write_text(world + ''.join('{\n' + ''.join(f'"{k}" "{v}"\n' for k, v in e.items()) + '}\n'
                                       for e in entities), encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        if validate(bsp)['issues']:
            raise RuntimeError(f'{name}: invalid BSP')
        entry = inspect(bsp)['lumps'][0]
        with bsp.open('rb') as stream:
            stream.seek(entry['offset'])
            emitted = [dict(pairs) for pairs in parse_entities(stream.read(entry['length']).decode('utf-8'))]
        cameras = [e for e in emitted if e.get('classname') == 'info_intermission']
        if expected is None:
            if cameras or 'No info_intermission or pilot spawn' not in path.with_suffix('.log').read_text():
                raise RuntimeError('no-spawn map must retain the diagnostic without inventing a camera')
        elif len(cameras) != 1 or any(cameras[0].get(k) != expected[k] for k in ('origin', 'angles')):
            raise RuntimeError(f'{name}: wrong camera: {cameras}')
        elif expected is authored and cameras[0].get('targetname') != 'authored':
            raise RuntimeError('authored intermission camera changed')
        reports.append({'game': game, 'fixture': name, 'issues': []})


def check_physics_triangles(bsp):
    # TF1 and TF2 pack one hull per solid TRICOLL header, as retail does.
    headers, records, data = physics_triangles.load_headers(bsp)
    contents = physics_triangles.header_contents(records)
    blobs = physics_triangles.split_lump(data)
    if len(blobs) != len(headers):
        raise RuntimeError(f'PHYSICS_TRIANGLES has {len(blobs)} entries for {len(headers)} headers')
    for i, ((vertices, triangles), blob) in enumerate(zip(headers, blobs)):
        solid = any(c & physics_triangles.SOLID_MASK for c in contents.get(i, ()))
        if i in contents and solid != (blob is not None):
            raise RuntimeError(f'PHYSICS_TRIANGLES entry {i} does not match contents {contents[i]}')
        if blob is None:
            continue
        problems = physics_triangles.check_blob(blob, len(vertices))
        hull = physics_triangles.parse_blob(blob)['hulls'][0]
        outside = physics_triangles.outside_distance(
            vertices, physics_triangles.hull_triangles(hull), {v for t in triangles for v in t})
        if problems or outside > 0.05:
            raise RuntimeError(f'PHYSICS_TRIANGLES hull {i}: {problems}, {outside} units outside')
    return sum(blob is not None for blob in blobs)


def physics_virtual_mesh_fixture(folder, command, reports, game):
    # World patches collide in VPhysics through the engine's TRICOLL virtual
    # meshes, not prisms. As in retail, only clip-only headers get keydata vtric
    # entries naming their collision contents; solid and bullet-clip do not.
    patches = [PATCH.replace('compat/bump', f'compat/{name}') for name in ('bump', 'playerclip', 'bulletclip')]
    patches = [p.replace('( -128 ', f'( {-128 + 512 * i} ').replace('( 0 ', f'( {512 * i} ').replace('( 128 ', f'( {128 + 512 * i} ')
               for i, p in enumerate(patches)]
    path = folder/'physics-virtual-mesh.map'
    path.write_text('{\n"classname" "worldspawn"\n' + box((-256, -256, -64), (1280, 256, -48), 'bump') + '\n' +
                    '\n'.join(patches) + '\n}\n')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1]+[str(path)],stdout=log,stderr=subprocess.STDOUT,check=True)
    bsp = path.with_suffix('.bsp')
    inventory = inspect(bsp)
    physics_checks(bsp, inventory, 1)  # the floor brush only: no patch prisms
    records = load_records(bsp, inventory)
    if len(records[69]) != 3:
        raise RuntimeError(f'expected three patch TRICOLL headers, got {len(records[69])}')
    contents = [c for (c,) in records[91]]
    header_contents = {}
    words = [w for _, n, w in records[87] if n == 1] + [w for (w,) in records[89]]
    for word in words:
        if word >> 24 == 0x40:
            header_contents[(word >> 8) & 0xffff] = contents[word & 0xff]
    with bsp.open('rb') as stream:
        entry = inventory['lumps'][29]
        stream.seek(entry['offset']); data = stream.read(entry['length'])
    _, size, keysize, _ = struct.unpack_from('<4i', data)
    keydata = data[16 + size:16 + size + keysize].decode('ascii')
    vtric = {int(i): int(c) for i, c in re.findall(r'vtric \{\n"index" "(\d+)"\n"contents" "(\d+)"\n\}', keydata)}
    expected = {h: c for h, c in header_contents.items() if c == 0x10000}
    if sorted(header_contents.values()) != [0x1, 0x10000, 0x480000] or vtric != expected:
        raise RuntimeError(f'vtric entries {vtric} do not match clip-only headers {header_contents}')
    if not keydata.index('virtualtrimeshes {}') < keydata.index('vtric {') < keydata.index('materialtable {'):
        raise RuntimeError('vtric entries are outside their retail keydata position')
    if check_physics_triangles(bsp) != 1:
        raise RuntimeError('PHYSICS_TRIANGLES must hold a hull for the solid header only')
    reports.append({'game': game, 'fixture': 'physics-virtual-mesh', 'issues': []})


def physics_mask_fixture(folder, command, reports, game):
    """World solids are built per contents mask, as in retail: a brush is in each one it meets, or in none."""
    kinds = ['bump', 'mask_grate', 'mask_two', 'playerclip', 'mask_sight', 'bulletclip']
    want = {0x2004003: ['bump', 'mask_grate'], 0x8: ['mask_grate'], 0x10000: ['mask_two', 'playerclip'], 0x200000: ['mask_two']}
    path = folder / 'physics-masks.map'
    path.write_text('{\n"classname" "worldspawn"\n' + '\n'.join(
        [box((128 * i, 0, 0), (128 * i + 64, 64, 64), kind) for i, kind in enumerate(kinds)] +
        [box((128 * i, 512, 0), (128 * i + 64, 576, 32 + 32 * i), 'water') for i in range(2)]) + '\n}\n' +
        entity(classname='info_player_start', origin='0 -128 0') +
        '{\n"classname" "func_brush"\n' + box((0, 1024, 0), (64, 1088, 64), 'bump') + '\n}\n', encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    issues = validate(bsp)['issues']
    inventory = inspect(bsp)
    brushes = load_records(bsp, inventory)[92]
    entry = inventory['lumps'][29]
    with bsp.open('rb') as stream:
        stream.seek(entry['offset'])
        data = stream.read(entry['length'])
    models, offset = [], 0
    while (header := struct.unpack_from('<4i', data, offset))[0] >= 0:
        models.append(header)
        offset += 16 + header[1] + header[2]
    keydata = data[16 + models[0][1]:16 + models[0][1] + models[0][2]].decode('ascii')
    solids, offset = [], 16
    for _ in range(models[0][3]):
        size = struct.unpack_from('<i', data, offset)[0]
        solid = data[offset + 4:offset + 4 + size]
        offset += 4 + size
        nodes, found = [28 + struct.unpack_from('<i', solid, 60)[0]], set()
        while nodes:
            node = nodes.pop()
            right, ledge = struct.unpack_from('<2i', solid, node)
            if right:
                nodes += [node + 28, node + right]
            else:
                brush = brushes[struct.unpack_from('<i', solid, node + ledge + 4)[0]]
                found.add(kinds[int(brush[0] // 128)] if brush[1] < 256 else 'water')
        solids.append(sorted(found))
    static = re.findall(r'staticsolid \{\n"index" "(\d+)"\n"contents" "(\d+)"', keydata)
    got = [(int(c), solids[int(i)]) for i, c in static]
    fluids = re.findall(r'fluid \{\n"index" "(\d+)".*?"contents" "(\d+)"\n"surfaceplane" "0.000000 0.000000 1.000000 ([\d.]+) "', keydata, re.S)
    if (issues or got != list(want.items()) or fluids != [('4', '32', '32.000000'), ('5', '32', '64.000000')]
            or solids[4:] != [['water']] * 2 or [m[0] for m in models] != [0, 1] or '"default_silent"' not in keydata):
        raise RuntimeError(f'{game} physics masks: {issues} {got} {fluids} {solids} {models} {keydata!r}')
    reports.append({'game': game, 'fixture': 'physics-masks', 'issues': []})


def physics_material_limit_fixture(folder, command, reports, game):
    # A full 1..127 table still accepts a reused property. A new 128th property
    # must fail instead of silently taking the first property's sound/friction.
    pieces = [box((i*32,0,0),(i*32+16,16,16),f'limit_{i:03}') for i in range(127)]
    pieces.append(box((4096,0,0),(4112,16,16),'limit_000'))
    path = folder/'physics-material-limit.map'
    path.write_text('{\n"classname" "worldspawn"\n'+'\n'.join(pieces)+'\n}\n')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1]+[str(path)],stdout=log,stderr=subprocess.STDOUT,check=True)
    bsp = path.with_suffix('.bsp')
    inventory = inspect(bsp)
    physics_checks(bsp,inventory,128)
    with bsp.open('rb') as stream:
        entry = inventory['lumps'][29]
        stream.seek(entry['offset']);data = stream.read(entry['length'])
    table = {(int(name),int(value)) for name,value in re.findall(rb'"limit_prop_(\d+)" "(\d+)"',data)}
    if table != {(i,i+1) for i in range(127)}:
        raise RuntimeError('Full VPhysics surface-property table was aliased or truncated')
    reports.append({'game':game,'fixture':'physics-material-limit','issues':[]})
    overflow = folder/'physics-material-overflow.map'
    overflow.write_text('{\n"classname" "worldspawn"\n'+'\n'.join(pieces[:-1])+ '\n'+
                        box((4096,0,0),(4112,16,16),'limit_127')+'\n}\n')
    with overflow.with_suffix('.log').open('wb') as log:
        result = subprocess.run(command[:-1]+[str(overflow)],stdout=log,stderr=subprocess.STDOUT)
    text = overflow.with_suffix('.log').read_text(errors='replace')
    if result.returncode == 0 or '127 distinct surface properties' not in text or overflow.with_suffix('.bsp').exists():
        raise RuntimeError('Unrepresentable VPhysics surface-property table was not rejected')
    reports.append({'game':game,'fixture':'physics-material-overflow-rejected','issues':[]})


def apex_probe_placement_fixture(folder, command, reports, game):
    """Apex light probes in two sealed rooms (APEX-16): a dark spawn room and a
    room lit by a realtime spot. No probe may sit outside the rooms (remap keeps
    faces that look into the void, whose seeds used to become probes), the dark
    room's probes must be black (CPU builds traced no probe rays, so sealed rooms
    saw the sun), and the spot room's probes must link the spot even outside its
    narrow cone. A large closed prop stands in the spawn room: no probe may sit inside it
    (such a probe sees only the prop, bakes black and lit the prop black), and the prop
    must take its light from a probe outside it, as must a second box in the spot room. Two more
    boxes in the dark room name one lighting origin in the spot room: they share a probe that
    links the spot. The last has disableshadows, which keeps it out of the sun's shadow tree."""
    models = folder.parent / 'assets/models/compat'
    models.mkdir(parents=True, exist_ok=True)
    # Editor copies are Y up: x, z, -y. A 120 x 120 x 180 box.
    corners = [(x, z, -y) for x in (-60, 60) for y in (-60, 60) for z in (0, 180)]
    faces = ((1, 2, 4, 3), (5, 7, 8, 6), (1, 5, 6, 2), (3, 4, 8, 7), (1, 3, 7, 5), (2, 6, 8, 4))
    (models / 'probe_box.obj').write_text(''.join(f'v {x} {y} {z}\n' for x, y, z in corners) +
                                          ''.join(f'f {a} {b} {c}\nf {a} {c} {d}\n' for a, b, c, d in faces), encoding='ascii')
    box_centre = (-1120, 96)
    path = folder / 'apex-probe-placement.map'
    path.write_text(
        '{\n"classname" "worldspawn"\n"_remap_all_shadow_casters" "1"\n' + _tf2_light_class_room(-1024) + '\n' + _tf2_light_class_room(0) + '\n}\n'
        + entity(classname='light_environment', origin='0 0 1024', pitch='-60', angles='60 30 0',
                 _light='255 255 255 50', _ambient='0 0 0 0')
        + entity(classname='light_spot', origin='-128 0 240', pitch='-90', angles='90 0 0', realtime='1',
                 _light='255 255 255 400', _distance='500', _cone='25', _inner_cone='15')
        + entity(classname='info_player_start', origin='-1024 0 16', angles='0 0 0')
        + ''.join(entity(classname='prop_static', model='models/compat/probe_box.obj', origin=f'{x} {box_centre[1]} 0')
                  for x in (box_centre[0], 100))
        + entity(classname='info_target', targetname='lit_here', origin='-128 0 120')
        + ''.join(entity(classname='prop_static', model='models/compat/probe_box.obj', origin=f'{x} -96 0', lightingorigin='lit_here', **keys)
                  for x, keys in ((box_centre[0], {}), (-930, {'disableshadows': '1'}))), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    inventory = inspect(bsp)
    if inventory['issues']:
        raise RuntimeError(f'Apex probe placement fixture inventory: {inventory["issues"]}')
    with bsp.open('rb') as stream:
        def payload(index):
            entry = inventory['lumps'][index]
            stream.seek(entry['offset'])
            return stream.read(entry['length'])
        probes = list(struct.iter_unpack('<12h3hh4B4HI', payload(0x65)))
        references = list(struct.iter_unpack('<3fIhH', payload(0x68)))
        world_lights = payload(0x36)
        parents = list(struct.iter_unpack('<7I', payload(0x04)))
        tree_nodes = len(payload(0x67)) // 8
        cubemap_count = len(payload(0x2a)) // 16
        prop_probes = [i for (i,) in struct.iter_unpack('<I', payload(0x66))]
        prop_base = struct.unpack_from('<4I', payload(0x7b))[3]
        casters = {i - prop_base for (i,) in struct.iter_unpack('<I', payload(0x64)) if i >= prop_base}
        prop_records = payload(0x23)[-64 * 4 - 4:-4]  # a count of 0 follows them

    def in_box(x, y, z):
        return abs(x - box_centre[0]) < 60 and abs(y - box_centre[1]) < 60 and 0 < z < 180
    inside = [r[:3] for r in references if in_box(*r[:3])]
    if inside:
        raise RuntimeError(f'Apex probes inside a static prop {inside}')
    # As in retail a prop has a probe of its own, which no reference names. The second box stands
    # outside the spotlight's cone, so it has no light; the last two take theirs from a point inside it.
    if (len(prop_probes) != 4 or set(prop_probes) & {r[3] for r in references} or prop_probes[2] != prop_probes[3]
            or len(set(prop_probes)) != 3 or [probes[i][20] == 0xFFFF for i in prop_probes] != [True, True, False, False]):
        raise RuntimeError(f'Apex prop probe {prop_probes}: {[probes[i] for i in prop_probes]}')
    if casters != {0, 1, 2}:
        raise RuntimeError(f'Apex props in the shadow tree: {casters}')
    records = [struct.unpack_from('<BHh', prop_records, 64 * i + 0x1F) for i in range(4)]
    if [r[0] for r in records] != [4, 4, 6, 0x16] or any(not 0 <= r[2] < cubemap_count for r in records):
        raise RuntimeError(f'Apex prop flags and cubemaps: {records}')
    # Retail S3 and S30: brush, cubemap, 0, first reference, references, first node, nodes.
    if parents != [(0, 0, 0, 0, len(references), 0, tree_nodes)]:
        raise RuntimeError(f'Apex probe parent info {parents}')
    if not cubemap_count or any(not 0 <= r[4] < cubemap_count for r in references):
        raise RuntimeError('Apex probe references must each name a cubemap')
    # ALL-13: the sky-ambient light's normal was never written, so it carried
    # stack garbage (often a heap address) into the BSP.
    ambient_normals = [world_lights[k + 0x18:k + 0x24] for k in range(0, len(world_lights), 112)
                       if struct.unpack_from('<i', world_lights, k + 0x34)[0] == 5]
    if not ambient_normals or any(normal != bytes(12) for normal in ambient_normals):
        raise RuntimeError(f'Apex sky-ambient normals must be zero: {[n.hex() for n in ambient_normals]}')
    rooms = {'spawn': -1024, 'spot': 0}

    def room(x, y, z):
        return next((name for name, cx in rooms.items()
                     if cx - 192 < x < cx + 192 and -192 < y < 192 and 0 < z < 256), None)
    placed = {name: [probes[r[3]] for r in references if room(*r[:3]) == name] for name in rooms}
    outside = [r[:3] for r in references if room(*r[:3]) is None]
    if outside or not all(placed.values()):
        raise RuntimeError(f'Apex probes outside the sealed rooms {outside} or a room without probes')
    if any(p[3] or p[7] or p[11] or any(i != 0xFFFF for i in p[20:24]) for p in placed['spawn']):
        raise RuntimeError(f'dark sealed room has lit probes: {placed["spawn"]}')
    if not all(any(i != 0xFFFF for i in p[20:24]) for p in placed['spot']):
        raise RuntimeError(f'realtime spot room probes lack a light link: {placed["spot"]}')
    reports.append({'game': game, 'fixture': 'apex-probe-placement',
                    'probes': {name: len(v) for name, v in placed.items()}, 'issues': []})


def apex_probe_light_fixture(folder, command, reports, game):
    """What Apex probes hold (APEX-13), as in retail S0-S3: harmonics with only the light
    surfaces send back, so over open ground the linear part points down, about -1 times the
    average, and a link to each local light, static ones too, whose direct light they leave out."""
    path = folder / 'apex-probe-light.map'
    path.write_text(
        '{\n"classname" "worldspawn"\n' + box((-1024, -1024, -16), (1024, 1024, 0), 'bump') + '\n}\n'
        + entity(classname='light_environment', origin='0 0 512', pitch='-60', angles='60 30 0',
                 _light='255 255 255 300', _ambient='255 255 255 150')
        + entity(classname='light', origin='600 600 96', _light='255 0 0 900', _distance='300', _fifty_percent_distance='150')
        + entity(classname='info_player_start', origin='0 0 16', angles='0 0 0'), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    data, lumps = path.with_suffix('.bsp').read_bytes(), inspect(path.with_suffix('.bsp'))['lumps']

    def payload(index):
        return data[lumps[index]['offset']:lumps[index]['offset'] + lumps[index]['length']]
    probes = list(struct.iter_unpack('<12h3hh4B4HI', payload(0x65)))
    near, far = [], []
    for x, y, z, index, _, _ in struct.iter_unpack('<3fIhH', payload(0x68)):
        distance = math.dist((x, y, z), (600, 600, 96))
        if distance < 150:
            near.append(probes[index])
        elif abs(x) < 400 and abs(y) < 400 and z < 200:
            far.append(probes[index])
    if not near or not far:
        raise RuntimeError(f'Apex probe light fixture has {len(near)} probes at the light and {len(far)} in the open')
    for probe in far:  # red x, y, z, average at 0-3; green at 4-7
        if probe[7] <= 0 or not -1.5 < probe[6] / probe[7] < -0.7 or probe[14] < 8000 or probe[15] != 8192:
            raise RuntimeError(f'Apex probe over open ground: {probe}')
        if any(link != 0xFFFF for link in probe[20:24]):
            raise RuntimeError(f'Apex probe links a light out of range: {probe}')
    for probe in near:  # hardware light 0 is the sun; the light's direct red would exceed 1
        if probe[20] != 1 or probe[16] != 255 or probe[3] > 8192:
            raise RuntimeError(f'Apex probe beside a static light: {probe}')
    reports.append({'game': game, 'fixture': 'apex-probe-light', 'probes': [len(near), len(far)], 'issues': []})


def apex_slot_overflow_fixture(folder, command, reports, game):
    """A lightmap texel has slots for four realtime lights. As in retail's Firing Range, a
    fifth one is baked into plane A; with four lights nothing is. A light keeps one slot over
    the whole floor, since the game filters the visibility of a slot between texels."""
    blue = {}
    for count in (4, 5):
        path = folder / f'apex-slot-overflow-{count}.map'
        path.write_text(
            '{\n"classname" "worldspawn"\n"_bouncescale" "0"\n' + box((32, 32, -16), (480, 480, 0), 'bump') + '\n}\n'
            + ''.join(entity(classname='light', origin=f'{224 + 16 * k} 256 96', _light='0 0 255 100' if k == 4 else '255 0 0 900',
                             _distance='400', realtime='1') for k in range(count))
            + entity(classname='info_player_start', origin='256 64 8'), encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        data, lumps = path.with_suffix('.bsp').read_bytes(), inspect(path.with_suffix('.bsp'))['lumps']
        _, width, height = struct.unpack_from('<IHH', data, lumps[0x53]['offset'])
        sky = data[lumps[0x62]['offset']:][:width * height * 4]
        lit = [(sky[i], sky[i + 2]) for i in range(0, len(sky), 4)
               if (sky[i] or sky[i + 2]) and sky[i:i + 4] != bytes([128] * 4)]  # the fill of unused texels
        if any(red for red, _ in lit):
            raise RuntimeError('A realtime light with a slot is baked too')
        blue[count] = len(lit)
        rtl = data[lumps[0x69]['offset']:]
        held = {(value >> 6 * slot & 63, slot) for value, in struct.iter_unpack('<I', rtl[:width * height * 4])
                for slot in range(4) if value >> 6 * slot & 63 != 63}
        if len(held) != 4 or len({light for light, _ in held}) != 4:
            raise RuntimeError(f'Realtime lights change slot on one floor: {sorted(held)}')
    if blue[4] or blue[5] < 200:
        raise RuntimeError(f'Lights without a realtime slot: {blue} baked texels')
    reports.append({'game': game, 'fixture': 'apex-slot-overflow', 'texels': blue[5], 'issues': []})


def apex_bake_fixture(folder, command, reports, game):
    """Apex lightmap bake (APEX-19): a curved patch awning must shadow the floor
    below it without shadowing itself, and sunlight on that floor must bounce."""
    rows = [' '.join(f'( {x} {y} {h} {i/2} {j/2} )' for j, y in enumerate((-128, 0, 128)))
            for i, (x, h) in enumerate(((-128, 96), (0, 160), (128, 96)))]
    awning = '{\npatchDef2\n{\ncompat/bump\n( 3 3 0 0 0 )\n(\n' + '\n'.join(f'( {r} )' for r in rows) + '\n)\n}\n}'
    planes = {}
    for name, bounce, parts in (('plain', '0', [awning]), ('bounce', '1', [awning]), ('open', '1', [])):
        path = folder / f'apex-bake-{name}.map'
        world = [box((-512, -512, -16), (512, 512, 0), 'bump'), box((-512, 512, 0), (512, 528, 256), 'bump'), *parts]
        path.write_text('{\n"classname" "worldspawn"\n"_bouncescale" "' + bounce + '"\n' + '\n'.join(world) + '\n}\n' +
            entity(classname='light_environment', origin='0 0 400', angles='80 90 0', pitch='-80',
                   _light='255 255 255 400', _ambient='0 0 0 0') +
            entity(classname='info_player_start', origin='0 -400 8'))
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        data = path.with_suffix('.bsp').read_bytes()
        lumps = inspect(path.with_suffix('.bsp'))['lumps']
        _, width, height = struct.unpack_from('<IHH', data, lumps[0x53]['offset'])
        texels, start = width * height, lumps[0x62]['offset']
        sky = data[start:start + texels * 8]
        colour = [sum(map(linear, sky[i * 4:i * 4 + 3])) * (sky[i * 4 + 3] / 255 * 3.984375 + 0.015625) / 3 for i in range(texels)]
        planes[name] = (colour, sky[texels * 4 + 3::4])
    if planes['plain'][1] != planes['bounce'][1]:
        raise RuntimeError('Apex bounce changed sun visibility')
    log = (folder / 'apex-bake-bounce.log').read_text(errors='replace')
    if '8 patch triangles for lighting' not in log:
        raise RuntimeError('Apex patches are not light occluders')
    gained = sum(b - a > 0.005 for a, b in zip(planes['plain'][0], planes['bounce'][0]))
    if gained < 50 or any(b < a - 0.005 for a, b in zip(planes['plain'][0], planes['bounce'][0])):
        raise RuntimeError(f'Apex bounce lit only {gained} texels or darkened some')
    # The 256-unit awning shadows about 17x17 floor texels. Its own chart faces
    # the sun, so more dark texels than that would mean it shadows itself.
    shadow = planes['bounce'][1].count(0) - planes['open'][1].count(0)
    if not 200 < shadow < 400:
        raise RuntimeError(f'Apex awning adds {shadow} sun-shadowed texels')
    reports.append({'game': game, 'fixture': 'apex-bake', 'issues': []})

    # A steep arch, half of it in its own shadow. Its outer texels lie on the rim, where a ray slips
    # past the edge: that row had a half shadow. Every texel of this map is fully lit or fully dark.
    rows = [' '.join(f'( {x} {y} {h} {i/2} {j/2} )' for j, y in enumerate((-100, 0, 100)))
            for i, (x, h) in enumerate(((0, 96), (64, 224), (128, 96)))]
    path = folder / 'apex-bake-rim.map'
    path.write_text('{\n"classname" "worldspawn"\n"_bouncescale" "0"\n{\npatchDef2\n{\ncompat/bump\n( 3 3 0 0 0 )\n(\n'
                    + '\n'.join(f'( {r} )' for r in rows) + '\n)\n}\n}\n}\n'
                    + entity(classname='light_environment', origin='0 0 900', angles='60 170 0', pitch='-60',
                             _light='255 255 255 400', _ambient='0 0 0 0')
                    + entity(classname='info_player_start', origin='0 -400 8'))
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    data, lumps = path.with_suffix('.bsp').read_bytes(), inspect(path.with_suffix('.bsp'))['lumps']
    _, width, height = struct.unpack_from('<IHH', data, lumps[0x53]['offset'])
    plane = data[lumps[0x62]['offset'] + width * height * 4:][:width * height * 4]
    sun = [plane[i + 3] for i in range(0, len(plane), 4) if plane[i:i + 4] != bytes([128] * 4)]  # the fill of unused texels
    if sun.count(255) < 100 or any(0 < value < 255 for value in sun):
        raise RuntimeError(f'Apex patch rim: {sum(0 < value < 255 for value in sun)} half-shadowed texels, {sun.count(255)} lit')
    reports.append({'game': game, 'fixture': 'apex-bake-rim', 'issues': []})

    # Large voxel imports request a coarse bake; this used to affect mesh UVs
    # while Apex silently continued baking at a fixed 16 units per texel.
    density_sizes = {}
    for name, keys in (('default', ''), ('explicit16', '"_remap_luxelsize" "16"\n'),
                       ('coarse96', '"_remap_luxelsize" "96"\n"_remap_preculled" "1"\n')):
        path = folder / f'apex-density-{name}.map'
        path.write_text('{\n"classname" "worldspawn"\n' + keys +
                        box((-512, -512, -16), (512, 512, 0), 'bump') + '\n}\n' +
                        entity(classname='info_player_start', origin='0 0 8'))
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + ['-singlelightprobe', str(path)], stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        density_sizes[name] = inspect(path.with_suffix('.bsp'))['lumps'][0x62]['length']
    if density_sizes['default'] != density_sizes['explicit16'] or not density_sizes['coarse96'] < density_sizes['default']:
        raise RuntimeError(f'Apex lightmap density ignored or default changed: {density_sizes}')
    reports.append({'game': game, 'fixture': 'apex-lightmap-density', 'sizes': density_sizes, 'issues': []})

    # Brush entities have charts of their own (they once reused world mesh 0's).
    path = folder / 'apex-brush-lightmap.map'
    path.write_text('{\n"classname" "worldspawn"\n' + box((-512, -512, -16), (512, 512, 0), 'bump') + '\n}\n' +
                    '{\n"classname" "func_brush"\n' + box((0, 0, 32), (64, 64, 96), 'bump') + '\n}\n' +
                    entity(classname='info_player_start', origin='0 0 8'))
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + ['-singlelightprobe', str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    data = path.with_suffix('.bsp').read_bytes()
    lumps = inspect(path.with_suffix('.bsp'))['lumps']
    models = [struct.unpack_from('<2I', data, lumps[0x0e]['offset'] + 64 * k + 24) for k in range(lumps[0x0e]['length'] // 64)]
    origins = [struct.unpack_from('<2H', data, lumps[0x50]['offset'] + 28 * k + 16) for k in range(lumps[0x50]['length'] // 28)]
    brush_meshes = range(models[1][0], sum(models[1]))
    if not brush_meshes or any(origins[k] == (0xffff, 0xffff) or origins[k] in origins[:models[0][1]] for k in brush_meshes):
        raise RuntimeError(f'Apex brush entity meshes have no lightmap charts: {models} {origins}')
    reports.append({'game': game, 'fixture': 'apex-brush-lightmap', 'issues': []})


def apex_envmap_volume_fixture(folder, command, reports, game):
    path = folder / 'apex-envmap-volume.map'
    path.write_text(TF2_ENVMAP_VOLUME_FIXTURE + entity(classname='info_player_start', origin='0 0 80'), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    issues = inspect(path.with_suffix('.bsp'))['issues']
    if issues:
        raise RuntimeError(f'Apex envmap volume: {issues}')
    envmap_volume_checks(path.with_suffix('.bsp'), apex=True)
    reports.append({'game': game, 'fixture': 'apex-envmap-volume', 'issues': []})


def apex_vertex_alpha_fixture(folder, command, reports, game):
    """"$vertexalpha" gives brush faces and patches the vertex alpha that blends a two-layer material:
    evenly, by slope, and inside volume brushes, which draw nothing."""
    assets = folder.parent / 'assets'
    (assets / 'shaders').mkdir(parents=True, exist_ok=True)
    (assets / 'shaders/vertexalpha.shader').write_text(
        'textures/compat/alpha_even\n{\n $shadertype LitBumpGeneric\n $vertexalpha set 0.2\n}\n'
        'textures/compat/alpha_slope\n{\n $shadertype LitBumpGeneric\n $vertexalpha slope 0 0 1 0.5 1\n}\n'
        'textures/compat/alpha_volume\n{\n $compileflag nodraw\n $contentflag nonsolid\n $vertexalpha volume 0.6\n}\n')
    path = folder / 'apex-vertex-alpha.map'
    path.write_text('{\n"classname" "worldspawn"\n' + box((-1024, -1024, -16), (1024, 1024, 0), 'bump') + '\n'
                    + box((-500, 0, 32), (-400, 100, 64), 'alpha_even') + '\n'
                    + box((0, 0, 32), (100, 100, 64), 'alpha_slope') + '\n'
                    + box((400, 0, 32), (500, 100, 64), 'bump') + '\n'
                    + box((390, -10, 20), (410, 110, 80), 'alpha_volume') + '\n}\n'
                    + entity(classname='info_player_start', origin='0 -400 8'), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    data, inventory = path.with_suffix('.bsp').read_bytes(), inspect(path.with_suffix('.bsp'))
    lump = lambda i: data[inventory['lumps'][i]['offset']:][:inventory['lumps'][i]['length']]
    points, normals = (list(struct.iter_unpack('<3f', lump(i))) for i in (0x03, 0x1E))
    found = {}
    for vertex in struct.iter_unpack('<2I2f4B2fI', lump(0x49)):
        x, _, z = points[vertex[0]]
        if z > 1:
            kind = 'even' if x < -300 else 'slope' if x < 300 else 'inside' if x < 450 else 'outside'
            if kind == 'slope':
                kind = 'top' if normals[vertex[1]][2] > 0.9 else 'side'
            found.setdefault(kind, set()).add(vertex[7])
    if inventory['issues'] or found != {'even': {51}, 'top': {255}, 'side': {0}, 'inside': {153}, 'outside': {255}}:
        raise RuntimeError(f'Apex vertex alpha: {inventory["issues"]} {found}')
    reports.append({'game': game, 'fixture': 'apex-vertex-alpha', 'issues': []})


def apex_shadow_casters_fixture(folder, command, reports, game):
    """Apex shadow casters, as in retail: a prop on open ground and one under another prop are in the
    CSM tree, one deep under a wide roof is not, and neither are the triangles of a pillar there.
    "_remap_all_shadow_casters" keeps everything."""
    models = folder.parent / 'assets/models/compat'
    models.mkdir(parents=True, exist_ok=True)
    faces = ((1, 2, 4, 3), (5, 7, 8, 6), (1, 5, 6, 2), (3, 4, 8, 7), (1, 3, 7, 5), (2, 6, 8, 4))
    for name, size in (('caster_box', 16), ('caster_slab', 400)):
        corners = [(x, z, -y) for x in (-size, size) for y in (-size, size) for z in (0, 32)]  # Y up
        (models / f'{name}.obj').write_text(''.join(f'v {x} {y} {z}\n' for x, y, z in corners)
                                            + ''.join(f'f {a} {b} {c}\nf {a} {c} {d}\n' for a, b, c, d in faces), encoding='ascii')
    prop = lambda name, x, z: entity(classname='prop_static', model=f'models/compat/{name}.obj', origin=f'{x} 0 {z}')
    found = {}
    for name, extra in (('apex-shadow-casters', ''), ('apex-shadow-casters-all', '"_remap_all_shadow_casters" "1"\n')):
        path = folder / f'{name}.map'
        path.write_text('{\n"classname" "worldspawn"\n"_bouncescale" "0"\n' + extra
                        + box((-2048, -1024, -32), (2048, 1024, 0), 'bump') + '\n'
                        + box((256, -1024, 200), (2048, 1024, 216), 'bump') + '\n'  # wide roof
                        + box((1184, -16, 8), (1216, 16, 160), 'bump') + '\n}\n'    # pillar under it
                        + entity(classname='info_player_start', origin='0 -300 8')
                        + entity(classname='light_environment', origin='0 0 600', angles='60 90 0', pitch='-60',
                                 _light='255 255 255 400', _ambient='90 90 90 100')
                        + prop('caster_box', -1000, 0) + prop('caster_slab', -1000, 128) + prop('caster_box', 1000, 0),
                        encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        inventory = inspect(bsp)
        if inventory['issues']:
            raise RuntimeError(f'{name} inventory: {inventory["issues"]}')
        data, lumps = bsp.read_bytes(), inventory['lumps']
        payload = lambda i: data[lumps[i]['offset']:lumps[i]['offset'] + lumps[i]['length']]
        prop_base = struct.unpack_from('<4I', payload(0x7B))[3]
        tree = {i - prop_base for (i,) in struct.iter_unpack('<I', payload(0x64)) if i >= prop_base}
        vertices = list(struct.iter_unpack('<3f', payload(0x7C)))
        indices = [i for (i,) in struct.iter_unpack('<H', payload(0x7E))]
        at = pillar = triangles = 0
        for first, count, _, _ in struct.iter_unpack('<IIHH', payload(0x7F)):
            for t in range(at, at + 3 * count, 3):
                corner = [vertices[first + i] for i in indices[t:t + 3]]
                pillar += all(1180 < p[0] < 1220 and 0 < p[2] < 170 for p in corner)
                triangles += 1
            at += 3 * count
        found[name] = tree, pillar, triangles
    (tree, pillar, count), (all_tree, all_pillar, all_count) = found.values()
    if tree != {0, 1} or pillar or not 0 < count < all_count:
        raise RuntimeError(f'Apex shadow casters: props {tree}, {pillar} pillar triangles, {count} of {all_count}')
    if all_tree != {0, 1, 2} or not all_pillar:
        raise RuntimeError(f'Apex shadow casters kept on request: props {all_tree}, {all_pillar} pillar triangles')
    reports.append({'game': game, 'fixture': 'apex-shadow-casters', 'issues': []})


def apex_shadow_environments_fixture(folder, command, reports, game):
    """Two Apex light environments, as retail S3 mp_rr_canyonlands_staging
    has them (APEX-18): environment *0 owns casters outside any volume, a
    light_environment_volume brush entity claims room B for *1. Each
    environment gets a contiguous range of shadow meshes, CSM nodes and CSM
    references, its own sun, and world lights follow environment order even
    when the *1 entity comes first in the file."""
    path = folder / 'apex-shadow-environments.map'
    pillar = lambda cx: box((cx - 32, -32, 0), (cx + 32, 32, 128), 'bump')
    path.write_text(
        '{\n"classname" "worldspawn"\n' + _tf2_light_class_room(0) + '\n' + pillar(0) + '\n'
        + _tf2_light_class_room(2048) + '\n' + pillar(2048) + '\n}\n'
        + entity(classname='light_environment', lightEnvironmentIndex='*1', origin='2048 0 1024', pitch='-35',
                 angles='35 200 0', _light='255 200 150 300', _ambient='255 255 255 10')
        + entity(classname='light_environment', lightEnvironmentIndex='*0', origin='0 0 1024', pitch='-60',
                 angles='60 30 0', _light='255 255 255 400', _ambient='255 255 255 20')
        + '{\n"classname" "light_environment_volume"\n"lightEnvironmentIndex" "*1"\n'
        + box((1700, -400, -64), (2400, 400, 400), 'skip') + '\n}\n'
        + entity(classname='info_player_start', origin='0 64 16', angles='0 0 0'), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    inventory = inspect(bsp)
    if inventory['issues']:
        raise RuntimeError(f'Apex shadow environments fixture inventory: {inventory["issues"]}')
    with bsp.open('rb') as stream:
        def payload(index):
            entry = inventory['lumps'][index]
            stream.seek(entry['offset'])
            return stream.read(entry['length'])
        environments = list(struct.iter_unpack('<6I3f', payload(0x05)))
        meshes = list(struct.iter_unpack('<IIHH', payload(0x7F)))
        nodes = list(struct.iter_unpack('<3fI3fI', payload(0x63)))
        refs = list(struct.unpack(f'<{len(payload(0x64)) // 4}I', payload(0x64)))
        vertices = list(struct.iter_unpack('<3f', payload(0x7C)))
        indices = list(struct.unpack(f'<{len(payload(0x7E)) // 2}H', payload(0x7E)))
        world_lights = payload(0x36)
    if len(environments) != 2:
        raise RuntimeError(f'expected 2 shadow environments, got {environments}')
    (a, b) = environments
    if a[:3] != (0, 0, 0) or b[:3] != a[3:6] or b[3:6] != (len(nodes), len(refs), len(meshes)) \
            or a[5] == 0 or b[5] == b[2]:
        raise RuntimeError(f'shadow environment ranges are not contiguous and non-empty: {environments}')
    if (nodes[b[0]][3] >> 8) & 0x3FFFFF < b[0] and nodes[b[0]][3] & 0xFF:
        raise RuntimeError('environment *1 CSM root points at nodes before its range')
    for env in environments:
        if any(not env[2] <= r < env[5] and r < len(meshes) for r in refs[env[1]:env[4]]):
            raise RuntimeError(f'CSM references leave their environment mesh range: {env}')

    def mesh_x(m):
        first, count = meshes[m][0], meshes[m][1]
        start = 3 * sum(meshes[k][1] for k in range(m))
        return [vertices[first + i][0] for i in indices[start:start + 3 * count]]
    if any(x > 1000 for m in range(a[2], a[5]) for x in mesh_x(m)) \
            or any(x < 1000 for m in range(b[2], b[5]) for x in mesh_x(m)):
        raise RuntimeError('shadow meshes are in the wrong environment')
    records = [world_lights[k:k + 112] for k in range(0, len(world_lights), 112)]
    kinds = [struct.unpack_from('<i', r, 0x34)[0] for r in records]
    suns = [struct.unpack_from('<3f', r, 0x18) for r, kind in zip(records, kinds) if kind == 3]
    ambient_origins = [struct.unpack_from('<3f', r, 0) for r, kind in zip(records, kinds) if kind == 5]
    if kinds[:4] != [5, 5, 3, 3] or ambient_origins != [(0, 0, 1024), (2048, 0, 1024)]:
        raise RuntimeError(f'world lights not in environment order: {kinds[:4]} {ambient_origins}')
    if any(max(abs(s - e) for s, e in zip(sun, env[6:])) > 1e-4 for sun, env in zip(suns, environments)) \
            or max(abs(s - e) for s, e in zip(suns[0], suns[1])) < 0.1:
        raise RuntimeError(f'shadow directions do not match their environment suns: {suns} {environments}')
    reports.append({'game': game, 'fixture': 'apex-shadow-environments',
                    'meshes': [a[5] - a[2], b[5] - b[2]], 'issues': []})


def apex_alpha_shadow_fixture(folder, command, reports, game):
    """Apex alpha-tested shadow casters, laid out as retail S3 does: opaque
    shadow meshes first (drawType 1, sort 0xFFFF), then one alpha mesh per
    material sort (drawType 0, the sort index) with position + UV vertices in
    0x7D, indices continuing the shared 0x7E stream."""
    path = folder / 'apex-alpha-shadow.map'
    caster = box((992, -32, 256), (1056, 32, 288), 'alpha_caster')
    glass = box((1200, -32, 301), (1264, 32, 311), 'glass_pane')
    dome = box((1400, -32, 341), (1464, 32, 351), 'dome_panel')
    path.write_text(TF2_ALPHA_SHADOW_FIXTURE.replace(caster, '\n'.join((caster, glass, dome))), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    inventory = inspect(bsp)
    if inventory['issues']:
        raise RuntimeError(f'Apex alpha-shadow fixture inventory: {inventory["issues"]}')
    with bsp.open('rb') as stream:
        def payload(index):
            entry = inventory['lumps'][index]
            stream.seek(entry['offset'])
            return stream.read(entry['length'])
        meshes = list(struct.iter_unpack('<IIHH', payload(0x7F)))
        alpha_vertices = list(struct.iter_unpack('<3f2f', payload(0x7D)))
        opaque_vertices = list(struct.iter_unpack('<3f', payload(0x7C)))
        first_decal, first_transparent, count = struct.unpack_from('<3I', payload(0x7B))
        index_count = len(payload(0x7E)) // 2
    kinds = [m[2] for m in meshes]
    alpha = [m for m in meshes if m[2] == 0]
    if not alpha or kinds != sorted(kinds, reverse=True) or any(m[3] == 0xFFFF for m in alpha):
        raise RuntimeError(f'Apex shadow meshes not opaque-then-alpha with material sorts: {meshes}')
    if any(m[2] == 1 and m[3] != 0xFFFF for m in meshes):
        raise RuntimeError(f'Apex opaque shadow meshes carry a material sort: {meshes}')
    if not alpha_vertices or sum(m[1] for m in alpha) * 3 > len(alpha_vertices) * 3 * 4 \
            or index_count != 3 * sum(m[1] for m in meshes):
        raise RuntimeError('Apex alpha shadow vertices or shared index stream are inconsistent')
    if not all(x - 1 < 1056 and x + 1 > 992 for x, *_ in alpha_vertices):
        raise RuntimeError('Apex alpha shadow stream holds more than the alpha caster')
    # Glass is drawn in the transparent range and casts no shadow.
    if any(abs(z - 306) < 6 for _, _, z in opaque_vertices + [v[:3] for v in alpha_vertices]):
        raise RuntimeError('Apex translucent brush casts a shadow')
    # Neither does an opaque one with $compileflag noshadow.
    if any(abs(z - 346) < 6 for _, _, z in opaque_vertices + [v[:3] for v in alpha_vertices]):
        raise RuntimeError('Apex noshadow brush casts a shadow')
    if not first_decal == first_transparent < count:
        raise RuntimeError(f'Apex translucent mesh not in the transparent range: {first_decal, first_transparent, count}')
    reports.append({'game': game, 'fixture': 'apex-alpha-shadow', 'alpha_meshes': len(alpha), 'issues': []})


def apex_viewportals_fixture(folder, command, reports, game):
    """Apex multi-cell visibility: the Titanfall 2 cell graph, one root per
    cell, world meshes split so each lies in exactly one cell (retail S3: 92-99%)."""
    path = folder / 'apex-viewportals.map'
    path.write_text(portal_fixture(sky=True), encoding='utf-8')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    inventory = inspect(bsp)
    if inventory['issues']:
        raise RuntimeError(f'Apex viewportals fixture inventory: {inventory["issues"]}')
    with bsp.open('rb') as stream:
        def payload(index):
            entry = inventory['lumps'][index]
            stream.seek(entry['offset'])
            return stream.read(entry['length'])
        cells = list(struct.iter_unpack('<HHHh', payload(0x6B)))
        portals = list(struct.iter_unpack('<BBBBHHI', payload(0x6C)))
        nodes = payload(0x77)
        references = [r[0] for r in struct.iter_unpack('<I', payload(0x78))]
        mesh_count = len(payload(0x50)) // 28
    if len(cells) < 2:
        raise RuntimeError(f'Apex viewportals fixture has {len(cells)} cell(s)')
    if not any(p[1] == 1 and p[5] == len(cells) + 1 for p in portals):
        raise RuntimeError('Apex viewportals fixture has no sky portal to cell count + 1')
    if not any(p[1] == 0 and p[5] < len(cells) for p in portals):
        raise RuntimeError('Apex viewportals fixture has no portal between cells')

    def word(index, offset):
        value = struct.unpack_from('<I', nodes, index * 32 + offset)[0]
        return value & 0xFF, (value >> 8) & 0x3FFFFF, (value >> 30) & 1

    holders = {}
    for cell in range(len(cells)):  # root i is cell i
        stack, seen = [cell], set()
        while stack:
            index = stack.pop()
            count, first, internal = word(index, 12)
            ref_count, ref_first, _ = word(index, 28)
            seen.update(references[ref_first:ref_first + ref_count])
            if internal:
                stack.extend(range(first, first + count))
        for obj in seen:
            holders.setdefault(obj, []).append(cell)
    meshes = {obj: owners for obj, owners in holders.items() if obj < mesh_count}
    if len(meshes) != mesh_count or any(len(owners) != 1 for owners in meshes.values()):
        raise RuntimeError(f'Apex world meshes are not one per cell: {meshes} of {mesh_count}')
    # Without the key the map gets the same cells; "0" keeps one.
    counts = {}
    for name, key in (('auto', ''), ('one', '"_viewportals" "0"\n')):
        variant = folder / f'apex-viewportals-{name}.map'
        variant.write_text(portal_fixture(sky=True).replace('"_viewportals" "1"\n', key), encoding='utf-8')
        with variant.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(variant)], stdout=log, stderr=subprocess.STDOUT, check=True)
        inventory = inspect(variant.with_suffix('.bsp'))
        if inventory['issues']:
            raise RuntimeError(f'Apex {name} cells inventory: {inventory["issues"]}')
        counts[name] = inventory['lumps'][0x6B]['length'] // 8
    if counts != {'auto': len(cells), 'one': 1}:
        raise RuntimeError(f'Apex cells without and against the key: {counts}, with it {len(cells)}')
    reports.append({'game': game, 'fixture': 'apex-viewportals', 'cells': len(cells),
                    'meshes': mesh_count, 'issues': []})


def apex_levelinfo_fixtures(folder, command, reports, game):
    """Original asset-free v47 metadata/reference controls across a 64-object boundary."""
    model_root = folder.parent / 'assets/models/compat'
    model_root.mkdir(parents=True, exist_ok=True)
    # A flat triangle has no Y extent, so its world AABB fails MinMax::valid()
    # and the prop is skipped by the visibility tree. Use a tetrahedron so the
    # fixture exercises the real 3D prop namespace.
    (model_root / 'apex-prop.obj').write_text(
        'v 0 0 0\nv 8 0 0\nv 0 0 4\nv 0 2 0\nf 1 2 3\nf 1 3 4\n', encoding='ascii')
    for count in (1, 70):
        path = folder / f'level-info-{count}.map'
        world = '{\n"classname" "worldspawn"\n"_viewportals" "0"\n' + '\n'.join(
            box((i * 128, 0, 0), (i * 128 + 64, 64, 64), f'limit_{i:03}')
            for i in range(count)) + '\n}\n'
        path.write_text(world + ''.join(entity(classname='prop_static',
            model='models/compat/apex-prop.obj', origin=f'{12000 + i * 128} 128 16')
            for i in range(2)), encoding='utf-8')
        with path.with_suffix('.log').open('wb') as log:
            subprocess.run(command[:-1] + [str(path)], stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix('.bsp')
        inventory = inspect(bsp)
        if inventory['issues']:
            raise RuntimeError(f'Apex metadata fixture inventory: {inventory["issues"]}')
        with bsp.open('rb') as stream:
            def payload(index):
                entry = inventory['lumps'][index]
                stream.seek(entry['offset'])
                return stream.read(entry['length'])
            level = struct.unpack('<5I3fI', payload(123))
            models = list(struct.iter_unpack('<6f6i3fi', payload(14)))
            references = [r[0] for r in struct.iter_unpack('<I', payload(120))]
            mesh_count = len(payload(80)) // 28
            game_lump = payload(35)
        first_prop = (mesh_count + 63) & ~63
        if mesh_count != count or level[:5] != (count, count, count, first_prop, 2):
            raise RuntimeError(f'Apex level metadata does not describe the map: {level}, meshes={mesh_count}')
        if len(models) != 1 or models[0][6:8] != (0, count) or models[0][:6] != (0, 0, 0, (count - 1) * 128 + 64, 64, 64):
            raise RuntimeError(f'Apex world model bounds/range incorrect: {models}')
        if sorted(references) != list(range(count)) + [first_prop, first_prop + 1]:
            raise RuntimeError(f'Apex prop namespace disagrees with level metadata: {references}')
        data_offset = struct.unpack_from('<I', game_lump, 12)[0] - inventory['lumps'][35]['offset']
        path_count = struct.unpack_from('<I', game_lump, data_offset)[0]
        prop_count = struct.unpack_from('<I', game_lump, data_offset + 4 + 128 * path_count)[0]
        if prop_count != level[4]:
            raise RuntimeError('Apex level prop count disagrees with GAME_LUMP')
        reports.append({'game': game, 'fixture': f'level-info-{count}', 'issues': []})


def apex_model_count_fixture(folder, command, reports, game):
    """LEVEL_INFO and the .ent headers count up to the last model with meshes, also behind a trigger without any.

    The brush entity's model lies around its centre, which becomes the entity's origin: the client needs that.
    """
    path = folder / 'apex-model-count.map'
    path.write_text('{\n"classname" "worldspawn"\n' + box((0, 0, 0), (256, 256, 16), 'floor') + '\n}\n' +
                    '{\n"classname" "trigger_multiple"\n' + box((0, 0, 16), (64, 64, 64), 'trigger') + '\n}\n' +
                    '{\n"classname" "func_brush"\n' + box((128, 0, 16), (192, 64, 64), 'crate') + '\n}\n')
    with path.with_suffix('.log').open('wb') as log:
        subprocess.run(command[:-1] + [str(path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    entry = inspect(bsp)['lumps'][123]
    count = struct.unpack_from('<I', bsp.read_bytes(), entry['offset'] + 32)[0]
    headers = {p.read_bytes().split(b'\n')[0] for p in folder.glob('apex-model-count_*.ent')}
    if count != 3 or headers - {b'ENTITIES02 num_models=3'}:
        raise RuntimeError(f'Apex model count {count}, partition headers {headers}')
    models = inspect(bsp)['lumps'][14]
    bounds = struct.unpack_from('<6f', bsp.read_bytes(), models['offset'] + 2 * 64)
    script = (folder / 'apex-model-count_script.ent').read_text()
    if bounds != (-32, -32, -24, 32, 32, 24) or '"origin" "160 32 40"' not in script:
        raise RuntimeError(f'Apex brush entity: model bounds {bounds}, partition {script}')
    reports.append({'game': game, 'fixture': 'apex-model-count', 'issues': []})


def apex_surface_leaves(bsp, props=None):
    """(surface name, surface type, points) of each triangle strip in the world's collision tree.

    The words of static prop leaves are added to the list PROPS.
    """
    data, lumps = bsp.read_bytes(), inspect(bsp)['lumps']

    def lump(index):
        return data[lumps[index]['offset']:][:lumps[index]['length']]

    names, vertices, surfaces, nodes, leaves, out = *(lump(i) for i in (15, 3, 17, 18, 19)), []
    base = struct.unpack_from('<i', lump(14), 40)[0]  # the world's first collision vertex

    def visit(index):
        meta = struct.unpack_from('<4I', nodes, index * 64 + 48)
        kinds = [meta[2] & 15, meta[2] >> 4 & 15, meta[3] & 15, meta[3] >> 4 & 15]
        for kind, child in zip(kinds, (m >> 8 for m in meta)):
            if kind == 0:
                visit(child)
            elif kind == 4:
                head = struct.unpack_from('<I', leaves, child * 4)[0]
                at, points = head >> 16 << 10, []
                for word in struct.unpack_from(f'<{(head >> 12 & 15) + 1}I', leaves, child * 4 + 4):
                    at += word & 0x7FF
                    for corner in (at, at + 1 + (word >> 11 & 511), at + 1 + (word >> 20 & 511)):
                        points.append(struct.unpack_from('<3f', vertices, (base + corner) * 12))
                _, surface, _, name = struct.unpack_from('<HBBI', surfaces, (head & 0xFFF) * 8)
                out.append((names[name:names.index(b'\0', name)].decode(), surface, points))
            elif kind == 9 and props is not None:
                props.append(struct.unpack_from('<I', leaves, child * 4)[0])
    visit(0)
    return out


def apex_surface_type_fixture(folder, command, reports, game):
    """$surfaceprop sets the collision surface type, and neighbours of other surfaces keep their own."""
    expected = {'SURFACE_CONCRETE': 15, 'SURFACE_METAL': 22, 'SURFACE_BY_ID': 48, 'SURFACE_NONE': 0,
                'SURFACE_UNKNOWN': 0, 'SURFACE_CLIP': 87}
    path = folder / 'apex-surface-types.map'
    # Two triangles a box face: a pair of small solids of different surfaces would fit one leaf.
    path.write_text('{\n"classname" "worldspawn"\n' + '\n'.join(
        box((i * 64, 0, 0), (i * 64 + 32, 32, 32), name.lower()) for i, name in enumerate(expected)) + '\n}\n')
    log = path.with_suffix('.log')
    with log.open('wb') as stream:
        subprocess.run(command[:-1] + [str(path)], stdout=stream, stderr=subprocess.STDOUT, check=True)
    triangles = dict.fromkeys(expected, 0)
    for name, surface, points in apex_surface_leaves(path.with_suffix('.bsp')):
        name = name.rsplit('\\', 1)[-1]
        x = list(expected).index(name) * 64
        if surface != expected[name] or any(not x - 0.1 <= p[0] <= x + 32.1 for p in points):
            raise RuntimeError(f'Apex surface {name}: type {surface}, points {points}')
        triangles[name] += len(points) // 3
    if set(triangles.values()) != {12} or b'"no_such_surface"' not in log.read_bytes():
        raise RuntimeError(f'Apex surface triangles {triangles}')
    reports.append({'game': game, 'fixture': 'apex-surface-types', 'issues': []})


def apex_contents_fixture(folder, command, reports, game):
    """Collision surfaces have retail's contents and surface flags, and none has the solid bit."""
    expected = {'SURFACE_NONE': (0x200, 0xEB1280), 'GLASS_PANE': (0x210, 0xE31240), 'ALPHA_CASTER': (0x200, 0xE31240),
                'MASK_GRATE': (0x200, 0xA30248), 'SKY_SHELL': (0x404, 0xFB1280), 'SURFACE_CLIP': (0x480, 0x10000),
                'APEX_NODRAW': (0x680, 0xEB1280), 'APEX_SIGHT': (0x480, 0x80000), 'APEX_AIRDROP': (0x680, 0x1000000)}
    path = folder / 'apex-contents.map'
    path.write_text('{\n"classname" "worldspawn"\n' + '\n'.join(
        box((i * 64, 0, 0), (i * 64 + 32, 32, 32), name.lower()) for i, name in enumerate(expected)) + '\n}\n' +
        '{\n"classname" "trigger_no_grapple"\n' + '\n'.join(
            box((i * 64, 256, 0), (i * 64 + 32, 288, 32), 'apex_nodraw') for i in range(5)) + '\n}\n' +
        '{\n"classname" "exposure_volume"\n"target" "room"\n' + box((0, 512, 0), (64, 640, 32), 'apex_nodraw') + '\n}\n'
        '{\n"classname" "env_exposure"\n"targetname" "room"\n"origin" "32 576 16"\n}\n')
    with path.with_suffix('.log').open('wb') as stream:
        subprocess.run(command[:-1] + [str(path)], stdout=stream, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix('.bsp')
    data, lumps = bsp.read_bytes(), inspect(bsp)['lumps']
    names, masks, surfaces = (data[lumps[i]['offset']:][:lumps[i]['length']] for i in (15, 16, 17))
    found = {}
    for flags, _, mask, name in struct.iter_unpack('<HBBI', surfaces):
        found[names[name:names.index(b'\0', name)].decode().rsplit('\\', 1)[-1]] = flags, struct.unpack_from('<I', masks, mask * 4)[0]
    if {k: found.get(k) for k in expected} != expected or any(m & 1 for (m,) in struct.iter_unpack('<I', masks)):
        raise RuntimeError(f'Apex contents {found}, masks {masks.hex()}')
    # The engine asks whether a point is inside this trigger: it needs bounds and a hull for each brush.
    models, nodes, leaves = (data[lumps[i]['offset']:][:lumps[i]['length']] for i in (14, 18, 19))
    bounds = struct.unpack_from('<6f', models, 64)
    first_node, first_leaf = struct.unpack_from('<2i', models, 64 + 32)
    hulls, waiting = [], [0]
    while waiting:
        meta = struct.unpack_from('<4I', nodes, (first_node + waiting.pop()) * 64 + 48)
        for kind, child in zip((meta[2] & 15, meta[2] >> 4 & 15, meta[3] & 15, meta[3] >> 4 & 15), (m >> 8 for m in meta)):
            if kind == 0:
                waiting.append(child)
            elif kind != 1:
                hulls.append((kind, leaves[(first_leaf + child) * 4:][:4]))
    if bounds != (-144, -16, -16, 144, 16, 16) or hulls != [(8, bytes((8, 6, 0, 1)))] * 5:
        raise RuntimeError(f'Apex trigger model {bounds} {hulls}')
    # Season 30: the client finds the camera in this hull, and reads both classes from the BSP's own lump.
    node = struct.unpack_from('<i', models, 128 + 32)[0]
    meta = struct.unpack_from('<4I', nodes, node * 64 + 48)
    entities = data[lumps[0]['offset']:][:lumps[0]['length']]
    if meta[2] & 15 != 8 or struct.unpack_from('<I', masks, (meta[0] & 255) * 4)[0] != 0x10E31240 or \
            b'"env_exposure"' not in entities or b'"exposure_volume"' not in entities:
        raise RuntimeError(f'Apex exposure volume {meta}')
    reports.append({'game': game, 'fixture': 'apex-contents', 'issues': []})


def apex_prop_solid_fixture(folder, command, reports, game):
    """A prop collides unless "solid" is 0, and "solid" 7 sets the top bit of its collision leaf."""
    path = folder / 'apex-prop-solid.map'
    solids = (None, 0, 6, 7)
    path.write_text('{\n"classname" "worldspawn"\n' + box((0, 0, -16), (1024, 256, 0), 'floor') + '\n}\n' + ''.join(
        entity(classname='prop_static', model='models/compat/probe_box.obj', origin=f'{128 + 256 * i} 128 0',
               **({} if solid is None else {'solid': str(solid)})) for i, solid in enumerate(solids)))
    with path.with_suffix('.log').open('wb') as stream:
        subprocess.run(command[:-1] + [str(path)], stdout=stream, stderr=subprocess.STDOUT, check=True)
    leaves = []
    apex_surface_leaves(path.with_suffix('.bsp'), leaves)
    if sorted(word >> 31 for word in leaves) != [0, 0, 1] or len({word & 0x7FFFFFFF for word in leaves}) != 3:
        raise RuntimeError(f'Apex prop leaves {[hex(word) for word in leaves]}')
    reports.append({'game': game, 'fixture': 'apex-prop-solid', 'issues': []})


def apex_overlay_glass_fixture(folder, command, reports, game):
    """Static props go in by class: opaque, partly translucent, translucent, and the header's two runs overlap in
    the middle one. "-overlays" draws a blended second mesh over a material, with the same triangles and light."""
    models = Path(command[4]) / 'assets/models/compat'
    corners = [(x, y, z) for x in (-16, 16) for y in (0, 32) for z in (-16, 16)]
    faces = ((1, 2, 4, 3), (5, 7, 8, 6), (1, 5, 6, 2), (3, 4, 8, 7), (1, 3, 7, 5), (2, 6, 8, 4))
    for name, materials in (('all_glass', ('compat/glass_pane',)), ('part_glass', ('compat/floor', 'compat/glass_pane'))):
        (models / f'{name}.obj').write_text(''.join(f'v {x} {y} {z}\n' for x, y, z in corners) + 'vt 0 0\n' + ''.join(
            f'usemtl {m}\n' + ''.join('f ' + ' '.join(f'{i}/1' for i in face) + '\n' for face in faces[k::len(materials)])
            for k, m in enumerate(materials)))
    path, overlays = folder / 'apex-overlay-glass.map', folder / 'apex-overlay-glass.txt'
    prop = lambda x, model, **keys: entity(classname='prop_static', model=f'models/compat/{model}.obj', origin=f'{x} 128 0', **keys)  # noqa: E731
    path.write_text('{\n"classname" "worldspawn"\n' + box((0, 0, -16), (1024, 256, 0), 'floor') + '\n' + box((400, 200, 0), (600, 216, 128), 'bump')
                    + '\n}\n' + entity(classname='light', origin='500 100 100', _light='255 255 255 300')
                    + prop(128, 'all_glass') + prop(256, 'part_glass') + prop(384, 'probe_box') + prop(700, 'probe_box', _remap_prop_class='2'))
    overlays.write_text('compat/bump compat/bump_glow\n')
    with path.with_suffix('.log').open('wb') as stream:
        subprocess.run(command[:-2] + ['-overlays', str(overlays)] + command[-2:-1] + [str(path)], stdout=stream, stderr=subprocess.STDOUT, check=True)
    tangent_checks(path.with_suffix('.bsp'), apex=True)
    data, lumps = path.with_suffix('.bsp').read_bytes(), inspect(path.with_suffix('.bsp'))['lumps']
    lump = lambda i: data[lumps[i]['offset']:lumps[i]['offset'] + lumps[i]['length']]  # noqa: E731
    props = lump(0x23)[20:]
    at = 4 + 128 * struct.unpack_from('<I', props)[0]
    order = [struct.unpack_from('<f', props, at + 12 + 64 * i)[0] for i in range(4)]
    if struct.unpack_from('<3I', props, at) != (4, 2, 1) or order != [384, 256, 128, 700]:
        raise RuntimeError(f'Apex static props {order}, header {struct.unpack_from("<3I", props, at)}')
    sorts, indices, vertices = list(struct.iter_unpack('<HhHHI', lump(0x52))), lump(0x4F), list(struct.iter_unpack('<2I2fi2fI', lump(0x49)))
    drawn = {}
    for i, record in enumerate(struct.iter_unpack('<IH16sHI', lump(0x50))):
        first, count, _, sort, flags = record
        texture, page, _, _, base = sorts[sort]
        start = struct.unpack_from('<I', lump(0x02), 16 * texture)[0]
        name = lump(0x0F)[start:].split(b'\0')[0].decode().lower().replace(chr(92), '/')
        corner = [v + base for v in struct.unpack_from(f'<{3 * count}H', indices, 2 * first)]
        if name.startswith('compat/bump'):
            drawn.setdefault(name[7:], []).append((i, page, [vertices[v][0] for v in corner], [vertices[v][5:7] for v in corner]))
    transparent = struct.unpack_from('<2I', lump(0x7B))[1]
    if sorted(drawn) != ['bump', 'bump_glow'] or [m[1:] for m in drawn['bump']] != [m[1:] for m in drawn['bump_glow']]:
        raise RuntimeError(f'Apex overlay differs from the mesh under it: { {k: len(v) for k, v in drawn.items()} }')
    if max(m[0] for m in drawn['bump']) >= transparent or min(m[0] for m in drawn['bump_glow']) < transparent:
        raise RuntimeError(f'Apex overlay is not among the translucent meshes (from {transparent})')
    reports.append({'game': game, 'fixture': 'apex-overlay-glass', 'issues': []})


def apex_record_checks(folder, reports, game):
    """Every map compiled so far passes the v47 validator, without the warnings retail does not give either."""
    maps = sorted(folder.glob('*.bsp'))
    for bsp in maps:
        report = validate(bsp)
        if report['issues'] or report['warnings'] or report['unchecked']:
            raise RuntimeError(f'{bsp.name}: {report["issues"] + report["warnings"]}, unchecked {report["unchecked"]}')
    reports.append({'game': game, 'fixture': 'apex-records', 'maps': len(maps), 'issues': []})


GAMES = ("titanfallonline", "titanfall2", "apexlegends")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remap", required=True, type=Path)
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--game", action="append", choices=GAMES, help="only this game (repeatable; default: all three)")
    args = parser.parse_args()
    root = args.work_dir.resolve()
    root.mkdir(parents=True, exist_ok=False)
    shaders = root / "assets/shaders"
    shaders.mkdir(parents=True)
    types = {"flat": "LitFlatGeneric", "bump": "LitBumpGeneric",
             "unlit": "UnlitGeneric", "ts": "UnlitTSGeneric",
             "overlap_extra": "UnlitGeneric", "overlap": "UnlitGeneric",
             "envmapped": "LitBumpGeneric", "vmt_bare": "LitBumpGeneric", "vmt_mixed": "LitBumpGeneric", "vmt_comment": "LitBumpGeneric",
             "vmt_inherit": "LitBumpGeneric", "vmt_replace": "LitBumpGeneric", "vmt_insert": "LitBumpGeneric",
             "vmt_chain": "LitBumpGeneric", "vmt_no_replace": "LitBumpGeneric", "vmt_cycle": "LitBumpGeneric",
             "vmt_proxy": "LitBumpGeneric"}
    (shaders / "compat.shader").write_text("\n".join(
        f"textures/compat/{name}\n{{\n $shadertype {kind}\n}}"
        for name, kind in types.items()) + '\ntextures/compat/sky\n{\n $shadertype LitBumpGeneric\n $compileflag sky\n $surfaceflag sky\n}\n' +
        ''.join(f'\ntextures/compat/{name}\n{{\n $contentflag nonsolid\n $contentflag {fluid}\n}}\n'
                for name, fluid in (('water', 'water'), ('water_alt', 'water'), ('slime', 'slime'))), encoding="utf-8")
    with (shaders / "compat.shader").open('a', encoding='utf-8') as stream:
        stream.write('\ntextures/compat/refract\n{\n $shadertype Refract\n}\n')
        stream.write('''
textures/compat/trigger
{
 $contentflag nonsolid
 $compileflag nodraw
}
''')
        for kind in ('hint', 'skip', 'areaportal'):
            stream.write(f'\ntextures/compat/{kind}\n{{\n $shadertype LitBumpGeneric\n'
                         f' $contentflag nonsolid\n $compileflag nodraw\n $compileflag {kind}\n}}\n')
    with (shaders / 'compat.shader').open('a',encoding='utf-8') as stream:
        stream.write('\ntextures/compat/sky_shell\n{\n $shadertype LitBumpGeneric\n $compileflag sky\n}\n')
        stream.write('\ntextures/compat/alpha_caster\n{\n $shadertype LitBumpGeneric\n $compileflag alphashadow\n}\n')
        stream.write('\ntextures/compat/glass_pane\n{\n $shadertype LitBumpGeneric\n $compileflag trans\n}\n')
        stream.write('\ntextures/compat/dome_panel\n{\n $shadertype LitBumpGeneric\n $compileflag noshadow\n}\n')
        stream.write('\ntextures/compat/sky_alpha\n{\n $shadertype LitBumpGeneric\n $compileflag sky\n $compileflag alphashadow\n}\n')
        for name, line in (('concrete', '$surfaceprop concrete'), ('metal', '$surfaceprop Metal'), ('by_id', '$surfaceprop 48'),
                           ('none', ''), ('unknown', '$surfaceprop no_such_surface'),
                           ('clip', '$contentflag nonsolid\n $contentflag playerclip\n $compileflag nodraw')):
            stream.write(f'\ntextures/compat/surface_{name}\n{{\n $shadertype LitBumpGeneric\n {line}\n}}\n')
        for name, flags in (('nodraw', ''), ('sight', ' $contentflag nonsolid\n $contentflag blocklosclip\n'),
                            ('airdrop', ' $contentflag nonsolid\n $contentflag noairdrop\n')):
            stream.write(f'\ntextures/compat/apex_{name}\n{{\n $compileflag nodraw\n{flags}}}\n')
        stream.write('\ntextures/compat/playerclip\n{\n $shadertype LitBumpGeneric\n $contentflag playerclip\n}\n')
        stream.write('\ntextures/compat/bulletclip\n{\n $shadertype LitBumpGeneric\n $contentflag bulletclip\n $contentflag blocklosclip\n}\n')
        for name, flags in (('grate', ('grate',)), ('two', ('playerclip', 'titanclip')), ('sight', ('nonsolid', 'opaque'))):
            stream.write(f'\ntextures/compat/mask_{name}\n{{\n $shadertype LitBumpGeneric\n' + ''.join(f' $contentflag {f}\n' for f in flags) + '}\n')
        for name, flag in (('bump', ''), ('plain', 'alphashadow'), ('trans', 'trans'), ('colour', ''), ('no_vmt_decal', 'decal'), ('no_vmt', '')):
            stream.write(f'\ntextures/compat/flag_{name}\n{{\n $shadertype LitBumpGeneric\n' + (f' $compileflag {flag}\n' if flag else '') + '}\n')
        for i in range(128):
            stream.write(f'\ntextures/compat/limit_{i:03}\n{{\n $shadertype LitBumpGeneric\n $surfaceprop limit_prop_{i:03}\n}}\n')
    vmts = root / 'assets/materials/compat'
    vmts.mkdir(parents=True)
    (vmts / 'envmapped.vmt').write_text('"LightmappedGeneric" { "$envmap" "env_cubemap" }')
    (vmts / 'vmt_bare.vmt').write_text('LightmappedGeneric { $surfaceprop metal }')
    (vmts / 'vmt_mixed.vmt').write_text('"LightmappedGeneric" { "$surfaceprop" "glass" }')
    (vmts / 'vmt_comment.vmt').write_text('LightmappedGeneric { // "$surfaceprop" "wrong"\n /* "$surfaceprop" "also_wrong" */ $surfaceprop "wood" }')
    (vmts / 'vmt_inherit.vmt').write_text('Patch { include "materials/compat/vmt_bare.vmt" insert { "$basetexture" "x" } }')
    (vmts / 'vmt_replace.vmt').write_text('Patch { include "materials/compat/vmt_bare.vmt" replace { "$surfaceprop" "rubber" } }')
    (vmts / 'vmt_insert.vmt').write_text('Patch { include "materials/compat/vmt_bare.vmt" insert { "$surfaceprop" "sand" } }')
    (vmts / 'vmt_chain.vmt').write_text('Patch { include "materials/compat/vmt_replace.vmt" replace { "$surfaceprop" "stone" } }')
    (vmts / 'vmt_empty.vmt').write_text('LightmappedGeneric { "$basetexture" "x" }')
    (vmts / 'vmt_no_replace.vmt').write_text('Patch { include "materials/compat/vmt_empty.vmt" replace { "$surfaceprop" "wrong" } }')
    (vmts / 'vmt_cycle.vmt').write_text('Patch { include "materials/compat/vmt_cycle.vmt" insert { "$surfaceprop" "wrong" } }')
    (vmts / 'vmt_proxy.vmt').write_text('LightmappedGeneric { Proxies { Test { "$surfaceprop" "wrong" } } "$surfaceprop" "dirt" }')
    (vmts / 'alpha_caster.vmt').write_text(
        'Patch { include "materials/compat/alpha_base.vmt" replace { "$basetexture" "compat\\alpha_image" } }')
    (vmts / 'alpha_base.vmt').write_text('LightmappedGeneric { "$basetexture" "compat/missing" "$alphatest" "1" "$bumpmap" "compat/x" }')
    (vmts / 'flag_bump.vmt').write_text('LightmappedGeneric { "$bumpmap" "compat/x" "$translucent" "0" "$vertexcolor" 0 }')
    (vmts / 'flag_plain.vmt').write_text('LightmappedGeneric { "$basetexture" "compat/x" "$alphatest" "1" }')
    (vmts / 'flag_trans.vmt').write_text('Patch { include "materials/compat/flag_bump.vmt" replace { "$translucent" "1" } }')
    (vmts / 'flag_colour.vmt').write_text('LightmappedGeneric { "$bumpmap" "compat/x" "$vertexalpha" "1" }')
    vtf = bytearray(80 + 128 * 256 * 4)
    struct.pack_into('<4sIIIHH', vtf, 0, b'VTF\0', 7, 2, 80, 128, 256)
    struct.pack_into('<H', vtf, 24, 1)
    struct.pack_into('<BI', vtf, 56, 1, 0xffffffff)
    struct.pack_into('<H', vtf, 63, 1)
    (vmts / 'alpha_image.vtf').write_bytes(vtf)
    geometry = '{\n"classname" "worldspawn"\n' + "\n".join([
        brush(0, True, ["bump"] * 6),
        brush(128, False, ["flat", "bump", "unlit", "ts", "flat", "bump"]),
        brush(256.25, False, ["overlap_extra"] * 6),
        brush(384.375, False, ["overlap"] * 6),
        brush(512.625, False, ["overlap"] * 6),
    ]) + "\n}\n"
    reports = []
    for game in args.game or GAMES:
        folder = root / game
        folder.mkdir()
        path = folder / "regression.map"
        path.write_text(geometry, encoding="utf-8")
        command = [str(args.remap.resolve()), "-game", game, "-fs_basepath", str(root),
                   "-bsp", str(path)]
        with (folder / "build.log").open("wb") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
        bsp = path.with_suffix(".bsp")
        report = inspect(bsp) if game == "apexlegends" else validate(bsp)
        if report["issues"]:
            raise RuntimeError(f"{game}: {report['issues']}")
        inventory = inspect(bsp)
        directory = inventory["lumps"]
        with bsp.open("rb") as stream:
            name_lump = directory[15 if game == "apexlegends" else 43]
            stream.seek(name_lump["offset"])
            names = stream.read(name_lump["length"])
            stream.seek(directory[2]["offset"])
            textures = stream.read(directory[2]["length"])
            if game == "apexlegends":
                texture_offsets = [v[0] for v in struct.iter_unpack("<4I", textures)]
            else:
                stream.seek(directory[44]["offset"])
                table = [v[0] for v in struct.iter_unpack("<I", stream.read(directory[44]["length"]))]
                texture_offsets = [table[v[3]] for v in struct.iter_unpack("<3f6i", textures)]
        texture_names = [names[v:names.index(b"\0", v)].decode() for v in texture_offsets]
        for name in ("compat\\overlap_extra", "compat\\overlap"):
            if texture_names.count(name) != 1:
                raise RuntimeError(f"{game}: missing or duplicated exact material {name}: {texture_names}")
        # Each authored vertex type must have emitted a pool, particularly 0x600.
        # TF1 draws lit-flat only on water and never unlit-TS, so v29 writes
        # authored lit-flat faces as lit-bump and unlit-TS as unlit.
        pools = {"apexlegends": (71, 73, 74), "titanfallonline": (71, 73)}.get(game, (71, 72, 73, 74))
        for pool in pools:
            if not inventory["lumps"][pool]["length"]:
                raise RuntimeError(f"{game}: expected populated vertex pool {pool}")
        if game == "titanfallonline" and inventory["lumps"][74]["length"]:
            raise RuntimeError("titanfallonline: unlit-TS vertices must be written as unlit")
        if game == "apexlegends":
            apex_levelinfo_fixtures(folder, command, reports, game)
            streaming_fixture(folder, command, reports, game)
            apex_viewportals_fixture(folder, command, reports, game)
            apex_alpha_shadow_fixture(folder, command, reports, game)
            apex_probe_placement_fixture(folder, command, reports, game)
            apex_probe_light_fixture(folder, command, reports, game)
            apex_shadow_casters_fixture(folder, command, reports, game)
            apex_vertex_alpha_fixture(folder, command, reports, game)
            apex_envmap_volume_fixture(folder, command, reports, game)
            apex_shadow_environments_fixture(folder, command, reports, game)
            apex_bake_fixture(folder, command, reports, game)
            apex_slot_overflow_fixture(folder, command, reports, game)
            spot_cone_fixture(folder, command, reports, game)
            apex_model_count_fixture(folder, command, reports, game)
            apex_surface_type_fixture(folder, command, reports, game)
            apex_contents_fixture(folder, command, reports, game)
            apex_prop_solid_fixture(folder, command, reports, game)
            apex_overlay_glass_fixture(folder, command, reports, game)
            brush_entity_origin_fixture(folder, command, reports, game)
            apex_record_checks(folder, reports, game)
        if game != "apexlegends":
            tangent_checks(bsp, game == "titanfallonline")
            if game == "titanfallonline":
                tf1_cubemap_fixture(folder, command, reports)
                prop_light_fixture(folder, command, reports, game)
                tf1_drawn_shadow_fixture(folder, command, reports)
                cutout_shadow_fixture(folder, command, reports, game)
                many_props_fixture(folder, command, reports, game)
                water_props_fixture(folder, command, reports, game)
                refract_fixture(folder, command, reports)
                occluder_fixture(folder, command, reports)
                initial_records = load_records(bsp, inventory)
                water_draw_checks(initial_records)
                if any(texture[-1] & 0x300000 for texture in initial_records[2]):
                    raise RuntimeError('v29 material flags contain mesh water-draw bits')
                physics_checks(bsp, inventory, 5)
                vmt_path = folder / 'vmt-physics.map'
                vmt_path.write_text('{\n"classname" "worldspawn"\n' + '\n'.join(
                    box((x, 0, 0), (x + 64, 64, 64), name) for x, name in
                    ((0, 'vmt_bare'), (128, 'vmt_mixed'), (256, 'vmt_comment'),
                     (384, 'vmt_inherit'), (512, 'vmt_replace'), (640, 'vmt_insert'),
                     (768, 'vmt_chain'), (896, 'vmt_no_replace'), (1024, 'vmt_cycle'),
                     (1152, 'vmt_proxy'))) + '\n}\n')
                with vmt_path.with_suffix('.log').open('wb') as log:
                    subprocess.run(command[:-1] + [str(vmt_path)], stdout=log, stderr=subprocess.STDOUT, check=True)
                if 'unable to resolve VMT materials/compat/vmt_cycle.vmt' not in vmt_path.with_suffix('.log').read_text(errors='replace'):
                    raise RuntimeError('cyclic VMT include did not produce a compiler warning')
                vmt_bsp = vmt_path.with_suffix('.bsp')
                vmt_lump = inspect(vmt_bsp)['lumps'][29]
                with vmt_bsp.open('rb') as stream:
                    stream.seek(vmt_lump['offset'])
                    physics = stream.read(vmt_lump['length'])
                _, data_size, key_size, _ = struct.unpack_from('<4i', physics)
                keydata = physics[16 + data_size:16 + data_size + key_size]
                table = {int(index): name.decode() for name, index in
                         re.findall(rb'"([^"\n]+)" "(\d+)"', keydata[keydata.index(b'materialtable {'):])}
                solid_size = struct.unpack_from('<i', physics, 16)[0]
                solid = physics[20:20 + solid_size]
                nodes = [28 + struct.unpack_from('<i', solid, 60)[0]]
                found = {}
                while nodes:
                    node = nodes.pop()
                    right, ledge = struct.unpack_from('<ii', solid, node)
                    if right:
                        nodes.extend((node + 28, node + right))
                        continue
                    ledge += node
                    point_offset = struct.unpack_from('<i', solid, ledge)[0]
                    triangle_count = struct.unpack_from('<h', solid, ledge + 12)[0]
                    vertex_ids, materials = set(), set()
                    for triangle in range(triangle_count):
                        tri = ledge + 16 + 16 * triangle
                        materials.add((struct.unpack_from('<I', solid, tri)[0] >> 24) & 127)
                        vertex_ids.update(struct.unpack_from('<I', solid, tri + 4 + 4 * k)[0] & 0xffff
                                          for k in range(3))
                    x = sum(struct.unpack_from('<f', solid, ledge + point_offset + 16 * vertex)[0]
                            for vertex in vertex_ids) * 39.3701 / len(vertex_ids)
                    found[round(x / 128)] = {table.get(material) for material in materials}
                if found != {0: {'metal'}, 1: {'glass'}, 2: {'wood'}, 3: {'metal'},
                             4: {'rubber'}, 5: {'sand'}, 6: {'stone'}, 7: {'default'},
                             8: {'default'}, 9: {'dirt'}}:
                    raise RuntimeError(f'VMT surface properties not assigned to their brushes: {found}')
                reports.append({'game': game, 'fixture': 'vmt-physics-materials', 'issues': []})
                physics_material_limit_fixture(folder,command,reports,game)
                physics_virtual_mesh_fixture(folder,command,reports,game)
                physics_mask_fixture(folder, command, reports, game)
                intermission_fixtures(folder,command,reports,game)
                fluid_path = folder / 'fluids.map'
                fluid_path.write_text('{\n"classname" "worldspawn"\n' +
                                      box((0, 0, -64), (64, 64, -16), 'bump') + '\n' +
                                      box((0, 0, 0), (64, 64, 64), 'water') + '\n' +
                                      box((128, 0, 0), (192, 64, 64), 'slime') + '\n' +
                                      box((256, 0, 0), (320, 64, 64), 'water_alt') + '\n' +
                                      box((384, 0, 0), (448, 64, 64.04), 'water') + '\n}\n')
                with fluid_path.with_suffix('.log').open('wb') as log:
                    subprocess.run(command[:-1] + [str(fluid_path)], stdout=log, stderr=subprocess.STDOUT, check=True)
                fluid_bsp = fluid_path.with_suffix('.bsp')
                fluid_lumps = inspect(fluid_bsp)['lumps']
                with fluid_bsp.open('rb') as stream:
                    stream.seek(fluid_lumps[29]['offset'])
                    physics = stream.read(fluid_lumps[29]['length'])
                    stream.seek(fluid_lumps[36]['offset'])
                    water_records = list(struct.iter_unpack('<ffi', stream.read(fluid_lumps[36]['length'])))
                if (physics.count(b'fluid {') != 4 or b'"contents" "16"' not in physics or
                        b'"contents" "32"' not in physics or len(water_records) != 4 or
                        len({record[2] for record in water_records}) != 3 or
                        len({record[0] for record in water_records}) != 2):
                    raise RuntimeError('fluids with different contents, surface materials or heights must be separate')
                reports.append({'game': game, 'fixture': 'distinct-fluids', 'issues': []})
                # A sloped clipping face can precede the horizontal surface in
                # the map. Its material must not replace the actual surface.
                clipped = box((0, 0, 0), (64, 64, 96), 'water')
                clipped = clipped.replace('{\n', '{\n( 64 0 64 ) ( 0 64 112 ) ( 64 64 64 ) compat/water_alt 0 0 0 1 1 0 0 0\n', 1)
                surface_path = folder / 'water-surface.map'
                surface_path.write_text('{\n"classname" "worldspawn"\n' + clipped + '\n}\n')
                with surface_path.with_suffix('.log').open('wb') as log:
                    subprocess.run(command[:-1] + [str(surface_path)], stdout=log, stderr=subprocess.STDOUT, check=True)
                surface_bsp = surface_path.with_suffix('.bsp')
                surface_inventory = inspect(surface_bsp)
                surface_lumps = surface_inventory['lumps']
                surface_records = load_records(surface_bsp, surface_inventory)
                if not any(brush[4] for brush in surface_records[92]):
                    raise RuntimeError('clipped-water fixture has no non-axial collision plane')
                with surface_bsp.open('rb') as stream:
                    stream.seek(surface_lumps[36]['offset'])
                    surface_water = list(struct.iter_unpack('<ffi', stream.read(surface_lumps[36]['length'])))
                    stream.seek(surface_lumps[43]['offset'])
                    surface_names = stream.read(surface_lumps[43]['length'])
                    stream.seek(surface_lumps[44]['offset'])
                    surface_table = [v[0] for v in struct.iter_unpack('<I', stream.read(surface_lumps[44]['length']))]
                    stream.seek(surface_lumps[2]['offset'])
                    surface_textures = list(struct.iter_unpack('<3f6i', stream.read(surface_lumps[2]['length'])))
                if len(surface_water) != 1:
                    raise RuntimeError(f'expected one clipped water record, got {len(surface_water)}')
                texture = surface_textures[surface_water[0][2]]
                offset = surface_table[texture[3]]
                surface_name = surface_names[offset:surface_names.index(b'\0', offset)].decode()
                if surface_name != 'compat\\water':
                    raise RuntimeError(f'water surface selected the wrong material: {surface_name}')
                reports.append({'game': game, 'fixture': 'water-clipped-surface', 'issues': []})
                water_cells = folder / 'water-cells.map'
                water_cells.write_text(portal_fixture()[:-2] +
                    box((-256, -128, 0), (-208, 128, 256), 'water') + '\n' +
                    box((208, -128, 0), (256, 128, 256), 'water') + '\n}\n')
                with water_cells.with_suffix('.log').open('wb') as log:
                    subprocess.run(command[:-1] + [str(water_cells)], stdout=log, stderr=subprocess.STDOUT, check=True)
                cell_bsp = water_cells.with_suffix('.bsp')
                cell_records = load_records(cell_bsp, inspect(cell_bsp))
                if not water_draw_checks(cell_records):
                    raise RuntimeError('water-cell fixture has no drawable wet world geometry')
                for point in ((-128, 0, 64), (128, 0, 64)):
                    cell_index = locate_cell(cell_records, point)
                    if cell_records[107][cell_index][3] != -1:
                        raise RuntimeError('empty space between separated water brushes was assigned to water')
                reports.append({'game': game, 'fixture': 'separated-water-cells', 'issues': []})
                typed_assets = folder / 'assets/shaders'
                typed_assets.mkdir(parents=True, exist_ok=True)
                (typed_assets / 'tf1-water.shader').write_text(
                    'textures/compat/typed_water\n{\n $shadertype Water\n}\n'
                    'textures/compat/typed_beneath\n{\n $shadertype WaterBeneath\n}\n')
                typed = folder / 'water-shader-profiles.map'
                typed.write_text(water_cells.read_text()[:-2].replace('compat/water', 'compat/typed_water') +
                                 PATCH.replace('compat/bump', 'compat/typed_beneath') + '\n}\n')
                typed_command = command[:-2] + ['-fs_basepath', str(folder)] + command[-2:-1] + [str(typed)]
                with typed.with_suffix('.log').open('wb') as log:
                    subprocess.run(typed_command, stdout=log, stderr=subprocess.STDOUT, check=True)
                typed_bsp = typed.with_suffix('.bsp')
                typed_inventory = inspect(typed_bsp)
                typed_records = load_records(typed_bsp, typed_inventory)
                if validate(typed_bsp)['issues'] or typed_records[69]:
                    raise RuntimeError('WaterBeneath must remain render-only and structurally valid')
                raw = typed_bsp.read_bytes()
                entry = typed_inventory['lumps'][43]
                names = raw[entry['offset']:entry['offset']+entry['length']]
                entry = typed_inventory['lumps'][44]
                table = [value[0] for value in struct.iter_unpack('<I',raw[entry['offset']:entry['offset']+entry['length']])]
                observed = {names[table[t[3]]:].split(b'\0',1)[0].decode(): t[-1] for t in typed_records[2]}
                if observed.get('compat\\typed_water') != 0x3008 or observed.get('compat\\typed_beneath') != 0x3408:
                    raise RuntimeError(f'v29 water material flags differ from the native layout: {observed}')
                water_draw_checks(typed_records)
                if not any(m[-1] & 0x600 == 0x400 for m in typed_records[80]):
                    raise RuntimeError('WaterBeneath did not emit an unlit mesh')
                # Native TF1's enum is not the compiler's internal pool index.
                for mesh in typed_records[80]:
                    expected_type = {0: 1, 0x200: 2, 0x400: 0, 0x600: 3}[mesh[-1] & 0x600]
                    if mesh[4] & 255 != expected_type:
                        raise RuntimeError('v29 mesh vertex-type byte disagrees with the native enum')
                for index, sort in enumerate(typed_records[82]):
                    meshes = [mesh for mesh in typed_records[80] if mesh[-2] == index]
                    if meshes:
                        span = max(mesh[2] + mesh[3] for mesh in meshes) - min(mesh[2] for mesh in meshes)
                        if sort[3] & 65535 != span:
                            raise RuntimeError('v29 material-sort vertex span disagrees with its meshes')
                reports.append({'game': game, 'fixture': 'tf1-water-shader-profiles', 'issues': []})
                # Cells follow water surfaces: a sloped pool's water is its own
                # cell, never merged with the air beside it within its bounding
                # box (both pools cover over half of that box).
                for label, tip in (('dry', -128), ('wet', 0)):
                    sloped = folder / ('water-triangle-'+label+'.map')
                    sloped.write_text(portal_fixture()[:-2] + triangle_prism(
                        ((-256,-128,256),(-256,128,256),(tip,-128,256)),0,'compat/water')+'\n}\n')
                    with sloped.with_suffix('.log').open('wb') as log:
                        subprocess.run(command[:-1]+[str(sloped)],stdout=log,stderr=subprocess.STDOUT,check=True)
                    sloped_bsp = sloped.with_suffix('.bsp')
                    water_records = load_records(sloped_bsp,inspect(sloped_bsp))
                    if validate(sloped_bsp)['issues']:
                        raise RuntimeError('Sloped water fixture failed validation')
                    wet = locate_cell(water_records,(-240,-100,64))
                    dry = locate_cell(water_records,(tip-40,64,64))  # air inside the pool's bounding box
                    if water_records[107][wet][3] != 0 or water_records[107][dry][3] != -1 or wet == dry:
                        raise RuntimeError('Sloped water was not separated from the air in its bounding box')
                    reports.append({'game':game,'fixture':'triangular-water-cell-'+label,'issues':[]})
            records = load_records(bsp, inventory)
            if not records[92][0][4] or records[92][1][4] != (4 if game == 'titanfall2' else 0) or not records[92][1][9]:
                raise RuntimeError("fixture must contain a sloped brush followed by an axial brush")
            # The box order is -X, +X, -Y, +Y, -Z, +Z (checked against retail maps).
            # Texture strings provide an independent check on axial surface identity.
            directory = inventory["lumps"]
            with bsp.open("rb") as stream:
                stream.seek(directory[43]["offset"])
                names = stream.read(directory[43]["length"])
                stream.seek(directory[44]["offset"])
                table = [v[0] for v in struct.iter_unpack("<I", stream.read(directory[44]["length"]))]
            start = 6 + records[92][1][9]
            materials = []
            for prop in records[94][start:start + 6]:
                texture = records[2][prop[0] & 0x3fff]
                offset = table[texture[3]]
                materials.append(names[offset:names.index(b"\0", offset)].decode())
            expected = ["bump", "ts", "unlit", "flat", "flat", "bump"]
            if materials != ["compat\\" + v for v in expected]:
                raise RuntimeError(f"axial material order incorrect: {materials}")
            for (_, count, word), bound in zip(records[87], records[88]):
                if count != 1 or word >> 24:
                    continue
                collision_brush = records[92][(word >> 8) & 0xffff]
                corners = brush_corners(records, (word >> 8) & 0xffff)
                if len(corners) < 4 or outside_collision_box(bound, corners, 0):
                    raise RuntimeError("rotated collision bounds lost a brush corner")
                for axis in range(3) if not bound[7] else (2,):
                    minimum = collision_brush[axis] - collision_brush[axis + 6]
                    maximum = collision_brush[axis] + collision_brush[axis + 6]
                    if bound[axis] - bound[axis + 4] > minimum - 0.05 + 0.001 or bound[axis] + bound[axis + 4] < maximum + 0.05 - 0.001:
                        raise RuntimeError("quantized collision bounds lost authored geometry or margin")
        reports.append({"game": game, "bsp": str(bsp), "issues": report["issues"]})
        if game != "apexlegends":
            sky_path = folder / "sky-only.map"
            sky_path.write_text('{\n"classname" "worldspawn"\n' + brush(0, False, ["sky"] * 6) + '\n}\n', encoding="utf-8")
            with (folder / "sky-only.log").open("wb") as log:
                subprocess.run(command[:-1] + [str(sky_path)], stdout=log, stderr=subprocess.STDOUT, check=True)
            sky_report = validate(sky_path.with_suffix(".bsp"))
            if sky_report["issues"]:
                raise RuntimeError(f"sky-only world: {sky_report['issues']}")
            reports.append({"game": game, "fixture": "sky-only", "issues": []})
        if game != "apexlegends":
            patch_entity = folder / 'patch-entities.map'
            # Keep a curved patch and a flat patch whose solid must extend below z=0.
            flat_patch = PATCH.replace(' 16 ', ' 0 ').replace(' 64 ', ' 0 ')
            patch_entity.write_text('{\n"classname" "worldspawn"\n' +
                box((1024, 0, -16), (1088, 64, 0), 'bump') + '\n}\n' +
                '{\n"classname" "func_brush"\n"targetname" "patch_only"\n' + PATCH + '\n}\n' +
                '{\n"classname" "func_brush"\n"targetname" "mixed_patch"\n' +
                box((512, 0, -16), (576, 64, 0), 'bump') + '\n' +
                flat_patch + '\n}\n')
            with patch_entity.with_suffix('.log').open('wb') as log:
                subprocess.run(command[:-1] + [str(patch_entity)], stdout=log, stderr=subprocess.STDOUT, check=True)
            patch_bsp = patch_entity.with_suffix('.bsp')
            patch_inventory = inspect(patch_bsp)
            if not check_physics_triangles(patch_bsp):
                raise RuntimeError('patch entities have no PHYSICS_TRIANGLES hull')
            patch_records = load_records(patch_bsp, patch_inventory)
            check_triangle_z_order(patch_records)
            if len(patch_records[14]) != 3 or any(not model[7] for model in patch_records[14]):
                raise RuntimeError('patch-only or mixed patch entity lost its render model')
            with patch_bsp.open('rb') as stream:
                entry = patch_inventory['lumps'][0]
                stream.seek(entry['offset'])
                patch_entities = [dict(values) for values in parse_entities(stream.read(entry['length']).decode('utf-8'))]
            for sidecar in folder.glob(patch_entity.stem + '_*.ent'):
                text = sidecar.read_text(encoding='utf-8')
                if text.startswith('ENTITIES'):
                    text = text.split('\n', 1)[1]
                patch_entities.extend(dict(values) for values in parse_entities(text))
            links = {e.get('targetname'): e.get('model') for e in patch_entities if e.get('classname') == 'func_brush'}
            if links != {'patch_only': '*1', 'mixed_patch': '*2'}:
                raise RuntimeError(f'patch entity model links missing: {links}')
            if len(patch_records[69]) != 2 or len(patch_records[66]) != 16:
                raise RuntimeError('patch entities lost their triangle collision')
            world_cells = patch_records[85][0][3] * patch_records[85][0][4]
            for model_index in (1, 2):
                first, count = patch_records[86][world_cells + model_index]
                words = []
                for _, primitives, word in patch_records[87][first:first + count]:
                    if primitives == 1:
                        words.append(word)
                    else:
                        start = (word >> 8) & 0xffff
                        words.extend(value[0] for value in patch_records[89][start:start + primitives])
                if not any(word >> 24 == 0x40 and ((word >> 8) & 0xffff) == model_index - 1 for word in words):
                    raise RuntimeError(f'patch entity {model_index} lacks its triangle collision in its model cell')
            if validate(patch_bsp)['issues']:
                raise RuntimeError('patch entity output failed record validation')
            if game == 'titanfallonline':
                physics_checks(patch_bsp, patch_inventory, 8, model_index=1, z_bounds=(-32, 64), brush_clients=False)
                physics_checks(patch_bsp, patch_inventory, 9, model_index=2, z_bounds=(-32, 0), brush_clients=False)
            reports.append({'game': game, 'fixture': 'patch-entities', 'issues': []})
        leak_fixture(folder, command, reports, game)
        if game != "apexlegends":
            collision_portal_fixtures(folder, command, reports, game)
            if game == 'titanfall2':
                recovered_sky_fixture(folder, command, reports)
            collision_brush_merge_fixtures(folder, command, reports, game)
            collision_brush_bevel_fixture(folder, command, reports, game)
            collapsed_path = folder/'collapsed-patch.map'
            collapsed_rows = ('( ( 0 0 64 0 0 ) ( 0 0 64 0 0 ) ( 0 0 64 0 0 ) )\n' * 2 +
                              '( ( 0 0 64 0 0 ) ( 64 0 64 0 0 ) ( 0 64 64 0 0 ) )\n')
            collapsed_path.write_text('{\n"classname" "worldspawn"\n{\npatchDef2\n{\ncompat/bump\n( 3 3 0 0 0 )\n(\n'+collapsed_rows+')\n}\n}\n}\n')
            with collapsed_path.with_suffix('.log').open('wb') as log:
                subprocess.run(command[:-1]+[str(collapsed_path)],stdout=log,stderr=subprocess.STDOUT,check=True)
            collapsed_bsp = collapsed_path.with_suffix('.bsp')
            collapsed_records = load_records(collapsed_bsp,inspect(collapsed_bsp))
            if validate(collapsed_bsp)['issues'] or any(abs(collapsed_records[30][v[1]][2]-1)>1e-5 for v in collapsed_records[73]):
                raise RuntimeError('Collapsed patch vertices lack their flat upward render normal')
            reports.append({'game':game,'fixture':'collapsed-patch-normals','issues':[]})
            portal_boundary_fixtures(folder, command, reports, game)
            portal_budget_fixture(folder, command, reports, game)
            many_rooms_fixture(folder, command, reports, game)
        if game == 'titanfallonline':
            tf1_shadow_fixture(folder, command, reports, game)
            tf1_realtime_light_fixture(folder, command, reports, game)
            tf1_editorclass_fixture(folder, command, reports, game)
            spot_cone_fixture(folder, command, reports, game)
        if game == "titanfall2":
            streaming_fixture(folder, command, reports, game)
            prop_light_fixture(folder, command, reports, game)
            cutout_shadow_fixture(folder, command, reports, game)
            lightmap_split_fixture(folder, command, reports, game)
            spot_cone_fixture(folder, command, reports, game)
            submodel_path = folder / 'submodel-bounds.map'
            submodel_path.write_text('{\n"classname" "worldspawn"\n' +
                box((0,0,0),(64,64,64),'bump') + '\n}\n' +
                '{\n"classname" "func_brush"\n' +
                box((8192,0,0),(8256,64,64),'bump') + '\n}\n')
            with submodel_path.with_suffix('.log').open('wb') as log:
                subprocess.run(command[:-1]+[str(submodel_path)],stdout=log,stderr=subprocess.STDOUT,check=True)
            sub_bsp = submodel_path.with_suffix('.bsp')
            sub_report = validate(sub_bsp)
            submodels = load_records(sub_bsp,inspect(sub_bsp))[14]
            if sub_report['issues'] or len(submodels) != 2 or submodels[1][:6] != (8192,0,0,8256,64,64):
                raise RuntimeError(f'Submodel inherited world bounds: {submodels}')
            reports.append({'game':game,'fixture':'submodel-bounds','issues':[]})
            models = root / "assets/models/compat"
            models.mkdir(parents=True, exist_ok=True)
            (models / "prop.obj").write_text("v 0 0 0\nv 8 0 0\nv 0 0 4\nf 1 2 3\n", encoding="ascii")
            prop_path = folder / "static-prop.map"
            prop_path.write_text(geometry + entity(classname="prop_static", model="models/compat/prop.obj",
                                                  origin="256 128 16", angle="90", modelscale="2.5", skin="7"),
                                 encoding="utf-8")
            with (folder / "static-prop.log").open("wb") as log:
                subprocess.run(command[:-1] + [str(prop_path)], stdout=log, stderr=subprocess.STDOUT, check=True)
            prop_bsp = prop_path.with_suffix(".bsp")
            prop_report = validate(prop_bsp)
            placement = inspect_game_lump(prop_bsp, True)["entries"][0]["placements"][0]
            if prop_report["issues"] or placement["scale"] != 2.5 or placement["skin"] != 7 or placement["angles_raw"] != (0, 90, 0):
                raise RuntimeError(f"static prop placement fields: {placement}")
            inv = inspect(prop_bsp)
            with prop_bsp.open("rb") as stream:
                entry = inv["lumps"][120]
                stream.seek(entry["offset"])
                references = [r[0] for r in struct.iter_unpack("<H", stream.read(entry["length"]))]
                entry = inv["lumps"][121]  # OBJ_REFERENCE_BOUNDS, one record per reference
                stream.seek(entry["offset"])
                bounds = list(struct.iter_unpack("<3fI3fI", stream.read(entry["length"])))
            # Assimp's +90 X conversion followed by native yaw 90, scale 2.5.
            expected_min, expected_max = (256, 128, 16), (266, 148, 16)
            with prop_bsp.open('rb') as stream:
                stream.seek(inv['lumps'][123]['offset'] + 8)
                first_sky = struct.unpack('<I',stream.read(4))[0]
            prop_base = (first_sky + 63) & ~63
            prop_bounds = [b for ref, b in zip(references, bounds) if ref == prop_base]
            if not prop_bounds or any(abs(b[i] - expected_min[i]) > 0.001 or
                                      abs(b[i + 4] - expected_max[i]) > 0.001
                                      for b in prop_bounds for i in range(3)):
                raise RuntimeError(f"static prop transformed bounds: {prop_bounds}")
            relocated = folder / "static-prop-relocated.bsp"
            relocate_bsp(prop_bsp, relocated)
            if validate(relocated)["issues"] or inspect_game_lump(relocated)["entries"][0]["sha256"] != inspect_game_lump(prop_bsp)["entries"][0]["sha256"]:
                raise RuntimeError("static prop relocation changed its payload")
            reports.append({"game": game, "fixture": "static-prop-and-relocation", "issues": []})
            lit_path = folder / "lit.map"
            lit_path.write_text(LIT_FIXTURE, encoding="utf-8")
            with (folder / "lit.log").open("wb") as log:
                subprocess.run(command[:-1] + [str(lit_path)], stdout=log, stderr=subprocess.STDOUT, check=True)
            lit_report = validate(lit_path.with_suffix(".bsp"))
            if lit_report["issues"]:
                raise RuntimeError(f"lit fixture: {lit_report['issues']}")
            lit_fixture_checks(lit_path.with_suffix(".bsp"))
            reports.append({"game": game, "fixture": "lit", "issues": []})
            sampled_path = folder / 'lit-sky-samples.map'
            sampled_path.write_text(LIT_FIXTURE.replace('"classname" "worldspawn"',
                                   '"classname" "worldspawn"\n"_skysamples" "128"', 1))
            with sampled_path.with_suffix('.log').open('wb') as log:
                subprocess.run(command[:-1] + [str(sampled_path)], stdout=log, stderr=subprocess.STDOUT, check=True)
            if validate(sampled_path.with_suffix('.bsp'))['issues']:
                raise RuntimeError('High-sample sky lighting failed structural validation')
            lit_fixture_checks(sampled_path.with_suffix('.bsp'))
            reports.append({'game': game, 'fixture': 'lit-sky-samples', 'issues': []})
            if game == "titanfall2":
                class_path = folder / "light-classes.map"
                class_path.write_text(TF2_LIGHT_CLASS_FIXTURE, encoding="utf-8")
                with (folder / "light-classes.log").open("wb") as log:
                    subprocess.run(command[:-1] + [str(class_path)], stdout=log,
                                   stderr=subprocess.STDOUT, check=True)
                class_bsp = class_path.with_suffix(".bsp")
                class_report = validate(class_bsp)
                if class_report["issues"]:
                    raise RuntimeError(f"light-class fixture: {class_report['issues']}")
                tf2_light_class_checks(class_bsp)
                reports.append({"game": game, "fixture": "light-classes", "issues": []})
                spot_path = folder / "tf2-targeted-spot.map"
                spot_path.write_text(TF2_TARGETED_SPOT_FIXTURE, encoding="utf-8")
                spot_log = folder / "tf2-targeted-spot.log"
                with spot_log.open("wb") as log:
                    subprocess.run(command[:-1] + [str(spot_path)], stdout=log,
                                   stderr=subprocess.STDOUT, check=True)
                spot_bsp = spot_path.with_suffix(".bsp")
                spot_report = validate(spot_bsp)
                if spot_report["issues"]:
                    raise RuntimeError(f"targeted-spot fixture: {spot_report['issues']}")
                tf2_targeted_spot_checks(spot_bsp, spot_log.read_text(encoding="utf-8", errors="replace"))
                reports.append({"game": game, "fixture": "tf2-targeted-spot", "issues": []})
                alpha_path = folder / "tf2-alpha-shadow.map"
                alpha_path.write_text(TF2_ALPHA_SHADOW_FIXTURE, encoding="utf-8")
                with (folder / "tf2-alpha-shadow.log").open("wb") as log:
                    subprocess.run(command[:-1] + [str(alpha_path)], stdout=log,
                                   stderr=subprocess.STDOUT, check=True)
                alpha_bsp = alpha_path.with_suffix(".bsp")
                alpha_report = validate(alpha_bsp)
                if alpha_report["issues"]:
                    raise RuntimeError(f"alpha-shadow fixture: {alpha_report['issues']}")
                tf2_alpha_shadow_checks(alpha_bsp)
                reports.append({"game": game, "fixture": "tf2-alpha-shadow", "issues": []})
                env_path = folder / "tf2-env-volume.map"
                env_path.write_text(TF2_ENV_VOLUME_FIXTURE, encoding="utf-8")
                with (folder / "tf2-env-volume.log").open("wb") as log:
                    subprocess.run(command[:-1] + [str(env_path)], stdout=log,
                                   stderr=subprocess.STDOUT, check=True)
                env_bsp = env_path.with_suffix(".bsp")
                env_report = validate(env_bsp)
                if env_report["issues"]:
                    raise RuntimeError(f"environment-volume fixture: {env_report['issues']}")
                tf2_env_volume_checks(env_bsp)
                reports.append({"game": game, "fixture": "tf2-env-volume", "issues": []})
                first_path = folder / "tf2-env-menu-first.map"
                first_path.write_text(TF2_ENV_MENU_FIRST_FIXTURE, encoding="utf-8")
                with (folder / "tf2-env-menu-first.log").open("wb") as log:
                    subprocess.run(command[:-1] + [str(first_path)], stdout=log,
                                   stderr=subprocess.STDOUT, check=True)
                first_bsp = first_path.with_suffix(".bsp")
                first_report = validate(first_bsp)
                if first_report["issues"]:
                    raise RuntimeError(f"menu-first environment fixture: {first_report['issues']}")
                tf2_env_menu_first_checks(first_bsp)
                reports.append({"game": game, "fixture": "tf2-env-menu-first", "issues": []})
                envmap_path = folder / "tf2-envmap-volume.map"
                envmap_path.write_text(TF2_ENVMAP_VOLUME_FIXTURE, encoding="utf-8")
                with (folder / "tf2-envmap-volume.log").open("wb") as log:
                    subprocess.run(command[:-1] + [str(envmap_path)], stdout=log,
                                   stderr=subprocess.STDOUT, check=True)
                envmap_bsp = envmap_path.with_suffix(".bsp")
                envmap_report = validate(envmap_bsp)
                if envmap_report["issues"]:
                    raise RuntimeError(f"envmap-volume fixture: {envmap_report['issues']}")
                envmap_volume_checks(envmap_bsp)
                reports.append({"game": game, "fixture": "tf2-envmap-volume", "issues": []})
            rotated_bounds_fixture(folder, command, reports, game)
            many_textures_fixture(folder, command, reports, game)
            material_flags_fixture(folder, command, reports, game)
            brush_entity_origin_fixture(folder, command, reports, game)
            if game == 'titanfallonline':
                tf1_lump_coverage(folder, reports)
            from decompile_bsp import decompile, rebuild, compile_scene
            project = folder / 'recovered-project'
            decompile(bsp, project)
            preserved = rebuild(project, folder / 'preserved-roundtrip')
            if Path(preserved['bsp']).read_bytes() != bsp.read_bytes():
                raise RuntimeError('Preservation round trip changed the compiler fixture')
            recovered = compile_scene(project, folder / 'recompiled-roundtrip', args.remap)
            if not recovered['prop_fields_equal']:
                raise RuntimeError('Scene round trip changed static props')
            reports.append({'game': game, 'fixture': 'decompile-and-rebuild', 'issues': []})
    (root / "results.json").write_text(json.dumps(reports, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(reports, indent=2))


if __name__ == "__main__":
    main()
