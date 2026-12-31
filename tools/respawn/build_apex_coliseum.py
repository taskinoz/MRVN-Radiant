#!/usr/bin/env python3
"""Turn a recovered Titanfall 2 Coliseum into an Apex project that remap compiles.

Replaces port_tf2_to_apex.py, which spliced records into a donor BSP. Inputs come from your own
Titanfall 2: the project of ``decompile_bsp.py export``, the captured corners of the static props and
the textures RSX exports as PNG. The output is a project for ``build_map.py`` (targets r5reloaded and
flowstate) and holds game art, so keep it local. GPL-2.0-or-later.

The arena and its dome are kept. Retail also has a menu stage, sky rooms and a second floor 7,300
units down, all inside the same world model: players could end up there.
"""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import subprocess

import numpy as np
from PIL import Image

from apex_native_regression import box, entity
from decompile_bsp import collision_patch, write_mesh

DOME = 'world/test/kodai_fake_screen_01_world'
SPRAWL = (1100, -300, 1500)  # half width, floor and ceiling of what is kept
PREFIX = 'world/mrvn_coliseum/'
SKY_ROOM = (0, 0, -6144)
# Texture roles by file name ending, without the material's own folder. `mask` turns the alpha into a cut-out.
MATERIALS = {
    'landing_pad_diamond_plate': dict(surface='metal'),
    'landing_pad_mech_hatch': dict(surface='metal', kind='masked'),
    'landing_pad_mech_hatch_tape': dict(surface='metal', kind='masked'),
    'landing_pad_tile_05': dict(surface='metal'),
    'landing_pad_tile_07': dict(surface='metal'),
    'stasis_trim_01': dict(surface='metal'),
    'timeshift_metal_trim_01_destroyed': dict(surface='metal'),
    'street_curb_concrete_painted_red_01': dict(surface='concrete'),
    'kodai_ind_decals_01': dict(surface='concrete', kind='masked'),
    'blood_splat_01': dict(surface='concrete', kind='translucent'),
    'concrete_plates_plain_wet_bm': dict(surface='concrete', files=dict(
        albedo='concrete_plates_plain_col', normal='concrete_plates_plain_nml', gloss='concrete_plates_plain_exp',
        spec='concrete_plates_plain_spc', albedo2='concrete_plates_plain_wet_col', normal2='concrete_plates_plain_nml',
        mask='concrete_plates_plain_wet_bm')),
    'concrete_slab_cracked01_wet_puddles_bm': dict(surface='concrete', files=dict(
        albedo='concrete_slab_cracked01_wet_col', normal='concrete_slab_cracked01_nml', gloss='concrete_slab_cracked01_wet_exp',
        spec='concrete_slab_cracked01_wet_spc', albedo2='concrete_slab_cracked01_puddles_col', normal2='concrete_slab_cracked01_puddle_nml',
        gloss2='concrete_slab_cracked01_puddle_gls', spec2='concrete_slab_cracked01_puddle_spc', mask='concrete_slab_cracked01_bm')),
}
FORMATS = {'albedo': 'BC7_UNORM_SRGB', 'spec': 'BC7_UNORM_SRGB', 'normal': 'BC5_UNORM', 'gloss': 'BC4_UNORM', 'mask': 'BC4_UNORM', 'ao': 'BC4_UNORM'}
ENDINGS = {'_col.png': 'albedo', '_nml.png': 'normal', '_gls.png': 'gloss', '_exp.png': 'gloss', '_spc.png': 'spec', '_ao.png': 'ao'}


def leaf(material):
    return material.replace('\\', '/').rsplit('/', 1)[1].lower()


def kept(point):
    half, floor, roof = SPRAWL
    return abs(point[0]) <= half and abs(point[1]) <= half and floor <= point[2] <= roof


def crop(meshes):
    """Charts with only the triangles that lie wholly in the arena, vertices renumbered."""
    out = []
    for mesh in meshes:
        indices, order = [], {}
        for t in range(0, len(mesh['indices']), 3):
            triangle = mesh['indices'][t:t+3]
            if all(kept(mesh['vertices'][i]) for i in triangle):
                indices += [order.setdefault(i, len(order)) for i in triangle]
        if indices and 'sky' not in mesh['material']:
            out.append(dict(material=PREFIX+leaf(mesh['material']), vertices=[mesh['vertices'][i] for i in order], indices=indices))
    return out


def facing(mesh):
    """Sign of the vertex order against the normals: +1 or -1."""
    v = np.array([row[:6] for row in mesh['vertices']])
    a, b, c = (v[mesh['indices'][k::3]] for k in range(3))
    return float(np.sign(np.sum(np.cross(b[:, :3]-a[:, :3], c[:, :3]-a[:, :3])*a[:, 3:])))


def sphere_uv(points, centre):
    """Panorama coordinates of points that lie close together as seen from `centre`, not wrapping between them."""
    uv, poles = [], []
    for i, p in enumerate(points):
        d = np.asarray(p, float)-centre
        if math.hypot(d[0], d[1]) < 1e-3*np.linalg.norm(d): poles.append(i)
        uv.append([(math.atan2(d[1], d[0])+math.pi)/(2*math.pi), math.acos(max(-1, min(1, d[2]/np.linalg.norm(d))))/math.pi])
    others = [u for i, (u, _) in enumerate(uv) if i not in poles]
    if others and max(others)-min(others) > .5:
        uv = [[u+(u < .5), v] for u, v in uv]
        others = [u for i, (u, _) in enumerate(uv) if i not in poles]
    for i in poles: uv[i][0] = sum(others)/len(others) if others else 0  # any direction will do straight up
    return uv


def refine(triangles, centre, error=1/400, shortest=12):
    """Split triangles until the panorama bends little along every edge. Straight edges do not follow it, most
    of all near the zenith. An edge is judged by its ends alone, so neighbours split it alike and leave no gap."""
    centre, known = np.asarray(centre, float), {}

    def bend(a, b):
        key = (a, b) if a < b else (b, a)
        if key not in known:
            p, q = map(np.array, key)
            if np.linalg.norm(p-q) < shortest: known[key] = 0
            else:
                uv = np.array(sphere_uv([p, (p+q)/2, q], centre)); off = uv[1]-(uv[0]+uv[2])/2
                known[key] = float(np.hypot(off[0], off[1]))
        return known[key]
    out, work = [], [tuple(tuple(map(float, p)) for p in t) for t in triangles]
    while work:
        a, b, c = work.pop()
        worst, a, b, c = max((bend(a, b), a, b, c), (bend(b, c), b, c, a), (bend(c, a), c, a, b), key=lambda e: e[0])
        if worst <= error: out.append((a, b, c)); continue
        low, high = sorted((a, b))
        middle = tuple((x+y)/2 for x, y in zip(low, high))
        work += [(a, middle, c), (middle, b, c)]
    return out


def unlit(triangles, material, centre, sign):
    """Charts of an inward-facing unlit panorama; `sign` is the world's vertex order."""
    out = []
    for start in range(0, len(triangles), 1000):
        vertices = []
        for points in triangles[start:start+1000]:
            points = [np.asarray(p, float) for p in points]
            normal = np.cross(points[1]-points[0], points[2]-points[0])
            inward = np.asarray(centre)-sum(points)/3
            if np.dot(normal, inward)*sign < 0: points = [points[0], points[2], points[1]]
            for p, uv in zip(points, sphere_uv(points, centre)):
                n = (np.asarray(centre)-p)/np.linalg.norm(np.asarray(centre)-p)
                vertices.append([*map(float, p), *map(float, n), *uv, 255, 255, 255, 255, 0., 0.])
        out.append(dict(material=material, vertices=vertices, indices=list(range(len(vertices)))))
    return out


def dome_triangles(props):
    """World corners of the dome: it stands at the origin, turned by its yaw."""
    item = next(p for p in props if p['prop']['model'].endswith('mp_coliseum_dome_01.mdl'))
    if item['prop']['origin'] != [0, 0, 0] or item['prop']['scale'] != 1 or item['prop']['angles_raw'][::2] != [0, 0]:
        raise ValueError('the dome is expected upright at the origin')
    yaw = math.radians(item['prop']['angles_raw'][1]); c, s = math.cos(yaw), math.sin(yaw)
    return [[[c*x-s*y, s*x+c*y, z] for (x, y, z), *_ in corners] for _, _, corners in item['triangles']]


def ball(centre, radius, rings=12, sides=24):
    def at(i, j):
        a, b = math.pi*i/rings, 2*math.pi*j/sides
        return [centre[0]+radius*math.sin(a)*math.cos(b), centre[1]+radius*math.sin(a)*math.sin(b), centre[2]+radius*math.cos(a)]
    out = []
    for i in range(rings):
        for j in range(sides):
            a, b, c, d = at(i, j), at(i+1, j), at(i+1, j+1), at(i, j+1)
            if i < rings-1: out.append([a, b, c])
            if i: out.append([a, c, d])
    return out


def collision(text):
    """The arena's collision triangles of the recovered map as [(points, material)]."""
    world = text[:text.index('"classname" "misc_model"')]
    out = []
    for m in re.finditer(r'\{\npatchDef2\n\{\n(\S+)\n\([^\n]*\n\(\n(.*?)\n\)\n\}', world, re.S):
        points = [tuple(map(float, p.split()[:3])) for p in re.findall(r'\( ([^()]+) \)', m[2])][:3]
        if all(map(kept, points)):
            out.append((points, 'mrvn_coliseum/dome_clip' if 'toolsclip' in m[1] else PREFIX+leaf(m[1])))
    return out


def shell(lo, hi, texture, wall=64):
    """Six brushes around a box."""
    out = []
    for axis in range(3):
        for low in (True, False):
            a, b = [v-wall for v in lo], [v+wall for v in hi]
            if low: b[axis] = lo[axis]
            else: a[axis] = hi[axis]
            out.append(box(*a, *b, texture))
    return out


def textures(source, root, texconv, panorama):
    """DDS files and the manifest of apex_materials.py and flowstate_materials.py."""
    source, manifest, jobs, work = Path(source), {}, {}, root/'png'
    work.mkdir()
    for name, info in MATERIALS.items():
        folder = source/f'{name}_wld'
        files = {role: folder/f'{stem}.png' for role, stem in info.get('files', {}).items()}
        if not files:
            for path in sorted(folder.glob('*.png')):
                for ending, role in ENDINGS.items():
                    if path.name.endswith(ending): files[role] = path
        entry = {k: v for k, v in info.items() if k != 'files'}
        for role, path in files.items():
            if not path.is_file(): raise FileNotFoundError(path)
            stem = f'{name}_{role}'
            if role == 'albedo':
                image = Image.open(path).convert('RGBA')
                cut = next(folder.glob('*_opa.png'), None)
                if cut: image.putalpha(Image.open(cut).convert('L').resize(image.size))
                elif info.get('kind') is None: image.putalpha(255)
                image.save(work/f'{stem}.png')
            else:
                shutil.copyfile(path, work/f'{stem}.png')
            jobs.setdefault(FORMATS[role.rstrip('2')], []).append(work/f'{stem}.png')
            entry[role] = f'dds/{stem}.dds'
        manifest[PREFIX+name] = entry
    shutil.copyfile(panorama, work/'dome.png')
    jobs['BC7_UNORM_SRGB'].append(work/'dome.png')
    manifest[PREFIX+'dome'] = dict(albedo='dds/dome.dds', kind='unlit', surface='glass', shadows=False)
    (root/'dds').mkdir()
    for form, paths in jobs.items():
        # RSX marks every PNG as sRGB; without --ignore-srgb texconv turns the flat 128 of a normal map into 55.
        subprocess.run([str(texconv), '-nologo', '-y', '-m', '0', '-f', form, '-srgbi' if 'SRGB' in form else '--ignore-srgb',
                        '-o', str(root/'dds'), *map(str, paths)], check=True, stdout=subprocess.DEVNULL)
    (root/'materials.json').write_text(json.dumps(manifest, indent=1))
    return manifest


def shaders(manifest):
    out = []
    for name, entry in manifest.items():
        # Lit vertices for the unlit dome too: the Season 30 client draws nothing with UnlitGeneric ones.
        lines = ['$shadertype LitBumpGeneric', f'$surfaceprop {entry["surface"]}']
        if entry.get('kind') == 'masked': lines.append('$compileflag alphashadow')
        if entry.get('kind') == 'translucent': lines.append('$compileflag trans')
        # The dome is opaque to the eye, but the sun and the sky's light come through it, as in Titanfall 2.
        if entry.get('kind') == 'unlit': lines.append('$compileflag noshadow')
        out.append(f'textures/{name}\n{{\n '+'\n '.join(lines)+'\n}\n')
    out.append('textures/mrvn_coliseum/dome_clip\n{\n $compileflag nodraw\n $contentflag playerclip\n $surfaceprop concrete\n}\n')
    out.append('textures/tools/toolsskybox\n{\n $shadertype UnlitGeneric\n $compileflag sky\n $surfaceflag sky\n}\n')
    return ''.join(out)


def build(recovered, props, exported, panorama, texconv, output, loadscreen=None):
    recovered, root = Path(recovered), Path(output).resolve()
    (root/'maps').mkdir(parents=True)
    scene = json.loads((recovered/'scene.json').read_text())
    meshes = crop(scene['models'][0])
    sign = facing(max(meshes, key=lambda m: len(m['indices'])))
    dome = dome_triangles(json.loads(Path(props).read_text()))
    meshes += unlit(refine(dome, (0, 0, 64)), PREFIX+'dome', (0, 0, 64), sign)
    meshes += unlit(ball(SKY_ROOM, 120), PREFIX+'dome', SKY_ROOM, sign)
    write_mesh(root/'assets/models/recovered/arena.rsm', meshes)
    manifest = textures(exported, root, texconv, panorama)
    used = {m['material'] for m in meshes}
    if used-set(manifest): raise ValueError(f'no textures for {sorted(used-set(manifest))}')
    (root/'assets/shaders').mkdir(parents=True)
    (root/'assets/shaders/mrvn_coliseum.shader').write_text(shaders(manifest))

    triangles = collision((recovered/'mp_coliseum.map').read_text('latin1'))
    solid = [collision_patch(points, material) for points, material in triangles]
    solid += [collision_patch(points, PREFIX+'dome') for points in dome]
    sky = 'tools/toolsskybox'
    walls = shell((-1152, -1152, -320), (1152, 1152, 1088), sky)
    walls += shell([c-256 for c in SKY_ROOM], [c+256 for c in SKY_ROOM], sky)
    world = entity('worldspawn', '\n'.join(walls+solid), mapversion=220, _remap_mesh='models/recovered/arena.rsm')
    entities = [world]
    add = lambda kind, **keys: entities.append(entity(kind, **keys))  # noqa: E731
    # Retail's sun and sky. Titanfall's arena starts: 48 units either side of the middle, 752 out.
    add('light_environment', origin='0 0 512', angles='22.4887 -143.639 0', pitch='-22.4887', _light='255 237 211 765',
        _ambient='232 247 255 204')
    add('sky_camera', origin='%d %d %d' % SKY_ROOM, angles='0 0 0', scale=1, skyscale=1000, use_angles=0, useworldfog=0,
        fogenable=0, targetname='skybox_cam_level')
    add('env_cubemap', origin='0 0 128')  # one open disc under one sky
    for team, y, yaw in ((3, -752, 90), (2, 752, -90)):
        for x in (-192, -48, 48, 192):
            for kind in ('info_spawnpoint_human_start', 'info_spawnpoint_human'):
                add(kind, origin=f'{x} {y} 16', angles=f'0 {yaw} 0', teamnum=team, teamnumber=team)
    add('info_player_start', origin='0 -600 16', angles='0 90 0')
    (root/'maps/mp_mrvn_coliseum.map').write_text('\n'.join(entities), encoding='ascii')
    settings = dict(name='MRVN.Coliseum', version='0.2.2', title='Coliseum', basepath='..', materials='../materials.json',
                    description="Titanfall 2's Coliseum for Apex", required_hulls=['small'], play_area='-1024 -1024 -300 1024 1024 1000')
    if loadscreen:
        shutil.copyfile(loadscreen, root/'loadscreen.png')
        settings['loadscreen'] = '../loadscreen.png'
    (root/'maps/mp_mrvn_coliseum.build.json').write_text(json.dumps(settings, indent=1))
    return dict(render_charts=len(meshes), render_triangles=sum(len(m['indices']) for m in meshes)//3,
                collision_triangles=len(solid), materials=len(manifest), output=str(root))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--recovered', type=Path, required=True, help='folder from decompile_bsp.py export')
    p.add_argument('--props', type=Path, required=True, help='JSON with the static props\' corners')
    p.add_argument('--exported', type=Path, required=True, help='RSX folder with one <material>_wld folder of PNG files each')
    p.add_argument('--panorama', type=Path, required=True, help='dome-composite.png of build_apex_coliseum_materials.py')
    p.add_argument('--texconv', type=Path, required=True)
    p.add_argument('--loadscreen', type=Path, help='1920x1080 picture for the loading screen')
    p.add_argument('--output', type=Path, required=True, help='new project folder')
    print(json.dumps(build(**vars(p.parse_args())), indent=1))


if __name__ == '__main__':
    main()
