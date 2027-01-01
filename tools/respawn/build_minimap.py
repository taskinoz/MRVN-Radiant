#!/usr/bin/env python3
"""Draw a map's minimap from its BSP and write what each game loads for it.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later. Needs numpy and Pillow.

  python tools/respawn/build_minimap.py maps/mp_x.bsp --output NEW_FOLDER [--repak repak.exe] [--models DIR]

All the games read resource/overviews/LEVEL.txt: `pos_x` and `pos_y` are the world position of
the image's upper left corner (north is up) and `scale` the units one of 1,024 pixels covers
(one of 4,096 in Apex). The image it names is

* Titanfall 1 and Online: materials/overviews/LEVEL.vtf, through two materials in vgui/minimaps;
* Titanfall 2 and Apex Season 3: a UI image `overviews/LEVEL` in LEVEL_minimap.rpak (needs RePak).
* Flowstate: build_flowstate_map.py --minimap embeds the image in the map pak and wraps the
  overview in the client permanent pak. build_map.py enables it with a materials manifest.

The picture is a relief of the drawn world seen from above: brighter is higher. Only the part
around the spawn points counts, so a sky room or menu stage does not shrink it. Use --image for
a picture of your own of the same area, and --ceiling when a roof hides the map (one flat roof
over most of it is left out by itself). A copy
of the picture goes beside the folder, as NEW_FOLDER.png.

build_tf1_package.py makes the Titanfall 1 files itself. Titanfall 2: copy resource/ to the mod's
mod/resource/ and the pak to paks/, and add "LEVEL_minimap.rpak": "LEVEL" to paks/rpak.json.
Apex Season 3: stage_r5_map.py --minimap NEW_FOLDER.
"""
import argparse
import json
import struct
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from build_minecraft_ports import bc1_level, write_dds_bc1
from build_navmesh import seeds
from decompile_bsp import payload
from inspect_bsp import FormatError, inspect
from prop_collision import Models, game_lump_props
from rpak import RPak
from rpak_apex import ApexRPak

SKY = 4  # texture flag
CELL = 128.0  # units; coarse grid that finds the playable area
ROOF = 64.0  # units above the highest spawn point where a roof can start
MARGIN = 1500.0  # units shown beyond the outermost spawn points, or 15% of their spread
VERTEX_SIZE = {29: {0: 36, 0x200: 44, 0x400: 20, 0x600: 28}, 47: {0: 20, 0x200: 32, 0x400: 20, 0x600: 24}}
VERTEX_SIZE[37] = VERTEX_SIZE[29]
POOL = {0: 72, 0x200: 73, 0x400: 71, 0x600: 74}
PIXELS = {29: 1024, 37: 1024, 47: 4096}  # image pixels that `scale` counts in


def world_triangles(bsp, inventory, sky=False):
    """Drawn triangles of the world model as an (N, 3, 3) array, without its sky unless SKY."""
    version = inventory['version_raw']
    if version not in VERTEX_SIZE:
        raise FormatError(f'unsupported BSP version {version}')
    lump = lambda index: payload(bsp, inventory, index)  # noqa: E731
    points = np.frombuffer(lump(3), '<f4').reshape(-1, 3)
    size, at = (16, 12) if version == 47 else (36, 32)
    texture_flags = np.frombuffer(lump(2), np.dtype({'names': ['f'], 'formats': ['<u4'], 'offsets': [at], 'itemsize': size}))['f']
    sorts = np.frombuffer(lump(82), np.dtype([('texture', '<u2'), ('skip', '<u2', 3), ('vertex', '<u4')]))
    meshes = np.frombuffer(lump(80), np.dtype([('index', '<u4'), ('count', '<u2'), ('skip', '<u2', 8), ('sort', '<u2'), ('flags', '<u4')]))
    if len(lump(14)) < 32:
        raise FormatError('the BSP has no world model')
    first, count = struct.unpack_from('<2i', lump(14), 24)
    indices, pools, out = np.frombuffer(lump(79), '<u2'), {}, []
    for mesh in meshes[first:first + count]:
        sort = sorts[mesh['sort']]
        kind = int(mesh['flags']) & 0x600
        if not mesh['count'] or not sky and texture_flags[sort['texture']] & SKY:
            continue
        if kind not in pools:
            layout = np.dtype({'names': ['p'], 'formats': ['<u4'], 'offsets': [0], 'itemsize': VERTEX_SIZE[version][kind]})
            pools[kind] = np.frombuffer(lump(POOL[kind]), layout)['p']
        start = int(mesh['index'])
        run = indices[start:start + 3 * int(mesh['count'])].astype(np.int64) + int(sort['vertex'])
        out.append(points[pools[kind][run]].reshape(-1, 3, 3))
    return np.concatenate(out).astype(np.float64) if out else np.zeros((0, 3, 3))


def prop_triangles(bsp, inventory, folders):
    """Collision triangles of the static props whose models are in FOLDERS, wound like the world's."""
    models = Models(folders)
    found = [t[::-1] for prop in game_lump_props(payload(bsp, inventory, 0x23)) for _, t in models.placed(prop)]
    return (np.array(found, np.float64) if found else np.zeros((0, 3, 3))), sorted(models.missing)


def upward(triangles):
    """Triangles (clockwise from outside) that face up, and their unit normals."""
    normal = np.cross(triangles[:, 2] - triangles[:, 0], triangles[:, 1] - triangles[:, 0])
    length = np.linalg.norm(normal, axis=1)
    keep = (length > 0) & (normal[:, 2] > 1e-3 * length)
    return triangles[keep], normal[keep] / length[keep, None]


def raster(xy, z, value, width, height):
    """Highest surface at every pixel centre: (height, value of that triangle), -inf where empty."""
    depth, picture = np.full(width * height, -np.inf), np.zeros(width * height)
    limits = np.array((width, height))
    low, high = np.floor(xy.min(1)), np.ceil(xy.max(1))
    inside = (high > 0).all(1) & (low < limits).all(1)
    low = np.maximum(low, 0).astype(np.int64)
    side = np.where(inside, (np.minimum(high, limits).astype(np.int64) - low).max(1), 0)
    a, b, c = xy[:, 0], xy[:, 1], xy[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    size = 1
    while size < 2 * max(width, height):  # triangles of similar size together, so numpy does the loops
        chosen = np.flatnonzero((side > size // 2) & (side <= size) & (np.abs(area) > 1e-9))
        grid = np.stack(np.meshgrid(np.arange(size), np.arange(size)), -1).reshape(-1, 2)
        step = max(1, (1 << 21) // len(grid))
        for at in range(0, len(chosen), step):
            t = chosen[at:at + step]
            pixel = low[t, None] + grid[None]
            p = pixel + 0.5

            def weight(u, v):
                u, v = u[t, None], v[t, None]
                return ((v[..., 0] - u[..., 0]) * (p[..., 1] - u[..., 1]) - (v[..., 1] - u[..., 1]) * (p[..., 0] - u[..., 0])) / area[t, None]

            wa, wb, wc = weight(b, c), weight(c, a), weight(a, b)
            hit = (wa >= -1e-9) & (wb >= -1e-9) & (wc >= -1e-9) & (pixel < limits).all(-1)
            where = (pixel[..., 1] * width + pixel[..., 0])[hit]
            deep = (wa * z[t, None, 0] + wb * z[t, None, 1] + wc * z[t, None, 2])[hit]
            np.maximum.at(depth, where, deep)
            top = deep >= depth[where]
            picture[where[top]] = np.broadcast_to(value[t, None], hit.shape)[hit][top]
        size *= 2
    return depth.reshape(height, width), picture.reshape(height, width)


def playable(triangles, points, smallest=0.0):
    """Square (left, top, size) around the surfaces connected, seen from above, to POINTS.

    Maps continue into scenery far outside the play area, so it ends a margin beyond the points.
    Apex's full map takes no scale below 1, which is a SMALLEST side of 4,096 units."""
    points = np.asarray(points, float).reshape(-1, 3)[:, :2]
    if not len(points):
        raise FormatError('the map has no spawn points; give the area with --area')
    if not len(triangles):
        raise FormatError('the world draws nothing')
    low = triangles[:, :, :2].min((0, 1)) - 2 * CELL
    shape = np.ceil((triangles[:, :, :2].max((0, 1)) + 2 * CELL - low) / CELL).astype(int)
    depth, _ = raster((triangles[:, :, :2] - low) / CELL, triangles[:, :, 2], np.zeros(len(triangles)), *map(int, shape))
    ground = np.isfinite(depth)
    near = ground.copy()
    for axis in (0, 1):  # bridge gaps of two cells
        near |= np.roll(near, 1, axis) | np.roll(near, -1, axis)
    reached, pending = np.zeros_like(near), []
    for x, y in (points - low) / CELL:
        pending.append((int(y), int(x)))
    while pending:
        y, x = pending.pop()
        if 0 <= y < shape[1] and 0 <= x < shape[0] and near[y, x] and not reached[y, x]:
            reached[y, x] = True
            pending += [(y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)]
    reached &= ground
    margin = max(MARGIN, 0.15 * (points.max(0) - points.min(0)).max())
    (x0, y0), (x1, y1) = points.min(0) - margin, points.max(0) + margin
    if reached.any():  # else the spawn points stand on props
        rows, columns = np.flatnonzero(reached.any(1)), np.flatnonzero(reached.any(0))
        x0, x1 = max(x0, low[0] + CELL * columns[0]), min(x1, low[0] + CELL * (columns[-1] + 1))
        y0, y1 = max(y0, low[1] + CELL * rows[0]), min(y1, low[1] + CELL * (rows[-1] + 1))
    size = max(x1 - x0, y1 - y0, smallest)
    return float(x0 + x1 - size) / 2, float(y0 + y1 + size) / 2, float(size)


def below_roof(triangles, area, points):
    """TRIANGLES without a flat roof that hides half of the area and lies above every spawn point."""
    top = max(p[2] for p in points) + ROOF
    while len(triangles):
        xy = np.stack((triangles[:, :, 0] - area[0], area[1] - triangles[:, :, 1]), -1) * 128 / area[2]
        depth, _ = raster(xy, triangles[:, :, 2], np.zeros(len(triangles)), 128, 128)
        heights, count = np.unique(np.round(depth[np.isfinite(depth)]), return_counts=True)
        if not len(count) or count.max() < 0.5 * count.sum() or heights[count.argmax()] < top:
            break
        triangles = triangles[triangles[:, :, 2].max(1) < heights[count.argmax()] - 1]
    return triangles


def draw(triangles, area, pixels):
    """Relief of TRIANGLES in the square AREA, north up."""
    left, top, size = area
    faces, normal = upward(triangles)
    xy = np.stack((faces[:, :, 0] - left, top - faces[:, :, 1]), -1) * pixels / size
    sun = np.array((-0.45, 0.45, 0.77))
    depth, light = raster(xy, faces[:, :, 2], np.clip(normal @ (sun / np.linalg.norm(sun)), 0, 1), pixels, pixels)
    solid = np.isfinite(depth)
    if not solid.any():
        raise FormatError('nothing is drawn in the area')
    low, high = np.percentile(depth[solid], (2, 98))
    filled = np.where(solid, depth, low)
    tone = np.clip((filled - low) / max(high - low, 1), 0, 1)[..., None]
    dark, bright = np.array((84, 94, 106)), np.array((222, 220, 210))
    colour = (dark + tone * (bright - dark)) * (0.45 + 0.6 * light[..., None])
    step = np.zeros_like(filled)
    for axis in (0, 1):  # a dark line at the foot of a wall
        for by in (1, -1):
            step = np.maximum(step, np.roll(filled, by, axis) - filled)
    colour[step > max(40, 1.5 * size / pixels)] *= 0.55
    colour[~solid] = (18, 20, 24)
    return Image.fromarray(np.clip(colour, 0, 255).astype(np.uint8), 'RGB')


def overview(level, area, version):
    left, top, size = area
    keys = f'\tpos_x {left:g}\n\tpos_y {top:g}\n\tscale {size / PIXELS[version]:g}\n\tdisplayDist 2048\n'
    if version == 29:
        return f'"{level}"\n{{\n\tmaterial vgui/minimaps/{level}\n\tmaterial_alt vgui/minimaps/fullscreen/{level}\n{keys}}}\n'
    threat = (2500, 500, 2000) if version == 47 else (1400, 420, 1260)
    return (f'"{level}"\n{{\n\tassets\n\t{{\n\t\tminimap overviews\\{level}\n\t}}\n\n{keys}'
            + '\tthreatMaxDist %d\n\tthreatNearDist %d\n\tthreatFarDist %d\n}\n' % threat)


def vtf(image):
    """Clamped BC1 VTF 7.2 with all mips and no low-res image."""
    levels, im = [], image.convert('RGBA')
    while True:
        levels.append(bc1_level(*im.size, im.tobytes()))
        if im.size == (1, 1):
            break
        im = im.resize((max(1, im.width // 2), max(1, im.height // 2)), Image.Resampling.BOX)
    header = bytearray(80)
    struct.pack_into('<4s3I2HI2H', header, 0, b'VTF\0', 7, 2, 80, *image.size, 0x30C, 1, 0)
    struct.pack_into('<3f', header, 32, .2, .2, .2)
    struct.pack_into('<fiBiBBH', header, 48, 1, 13, len(levels), -1, 0, 0, 1)
    return bytes(header) + b''.join(reversed(levels))


VMT = '''"UnlitTwoTexture"
{
	"$basetexture" "%s"
	"$Texture2" "overviews/%s"
	"$translucent" "1"
	"$vertexcolor" "1"
	"$vertexalpha" "1"
	"$ignorez" "1"
	"Proxies"
	{
		"MiniMap"
		{
			"resultVar" "$texture2transform"
		}
	}
}
'''


def set_atlas(path, version, atlas, image):
    """Write the sizes of a one-image UI atlas: RePak adc52f7 reads them from the wrong place and leaves 2x0."""
    pak = ApexRPak(path) if version == 8 else RPak(Path(path))
    asset, = (a for a in pak.assets if a['type'] == 'uimg')
    data, (width, height) = bytearray(pak.data), atlas
    struct.pack_into('<2f2H', data, pak.address(asset['header']), 1 / width, 1 / height, width, height)
    struct.pack_into('<4f', data, pak.address(asset['cpu']), 2 / width, 2 / height, image[0] / width, image[1] / height)
    Path(path).write_bytes(data)


def image_pak(image, name, pak, version, repak, output):
    """OUTPUT/PAK.rpak with one UI image NAME (as scripts write it, without the $)."""
    output = Path(output)
    work = output / f'{pak}-source'
    border = image.convert('RGB').resize((image.width + 4, image.height + 4))  # retail keeps two texels around an image
    border.paste(image, (2, 2))
    write_dds_bc1(work / 'assets' / 'texture' / f'{name}.dds', [(*border.size, border.convert('RGBA').tobytes())])
    manifest = {'version': version, 'name': pak, 'keepDevOnly': False, 'assetsDir': str((work / 'assets').resolve()),
                'outputDir': str(output.resolve()), 'compressLevel': 0, 'hasDynamicLibrary': False,
                'files': [{'_type': 'uimg', '_path': f'ui_image_atlas/{name}.rpak', 'atlas': f'texture/{name}.rpak',
                           'images': [{'path': name, 'posX': 2, 'posY': 2, 'width': image.width, 'height': image.height}]}]}
    (work / 'build.json').write_text(json.dumps(manifest, indent=2))
    with (work / 'repak.log').open('wb') as log:
        subprocess.run([str(Path(repak).resolve()), str((work / 'build.json').resolve())], cwd=work, stdout=log,
                       stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, check=True)
    result = output / f'{pak}.rpak'
    if not result.is_file():
        raise FormatError(f'RePak wrote no pak; see {work / "repak.log"}')
    set_atlas(result, version, border.size, image.size)
    return result


def tf1_files(level, area, picture):
    """What Titanfall 1 and Online load, by game path."""
    return {f'resource/overviews/{level}.txt': overview(level, area, 29).encode(),
            f'materials/overviews/{level}.vtf': vtf(picture),
            f'materials/vgui/minimaps/{level}.vmt': (VMT % ('vgui/hud/threathud_minimap_alpha', level)).encode(),
            f'materials/vgui/minimaps/fullscreen/{level}.vmt':
                (VMT % ('ui/menu/spectator/spectatorHUDAssets/spectator_map_mask', level)).encode()}


def minimap(bsp, image=None, area=None, ceiling=None, pixels=None, models=()):
    """(picture, area, models not found) of a map."""
    bsp = Path(bsp)
    inventory = inspect(bsp)
    version = inventory['version_raw']
    pixels = pixels or (2048 if version == 47 else 1024)
    if pixels % 4:
        raise FormatError('--pixels must be a multiple of 4')
    missing = []
    if image is None or area is None:
        triangles = world_triangles(bsp, inventory)
        if ceiling is not None:
            triangles = triangles[triangles[:, :, 2].max(1) <= ceiling]
        triangles, points = upward(triangles)[0], seeds(bsp, inventory)
        area = area or playable(triangles, points, 4096.0 if version == 47 else 0.0)
        if ceiling is None and points:
            triangles = below_roof(triangles, area, points)
        if models and version != 29:
            props, missing = prop_triangles(bsp, inventory, models)
            if ceiling is not None:
                props = props[props[:, :, 2].max(1) <= ceiling]
            triangles = np.concatenate((triangles, props))
    if image:
        return Image.open(image).convert('RGB').resize((pixels, pixels), Image.Resampling.LANCZOS), area, missing
    return draw(triangles, area, pixels), area, missing


def flowstate_overview(bsp, level, models=()):
    """The map pak's UI image and the client BSP pak's overview, under the mod's level name."""
    picture, area, _ = minimap(bsp, pixels=1024, models=models)
    return picture, overview(level, area, 47).encode()


def build(bsp, output, level=None, repak=None, **options):
    bsp, output = Path(bsp), Path(output)
    version, level = inspect(bsp)['version_raw'], level or bsp.stem
    if version not in PIXELS:
        raise FormatError(f'unsupported BSP version {version}')
    if version != 29 and not repak:
        raise FormatError('Titanfall 2 and Apex need --repak for the image')
    picture, area, missing = minimap(bsp, **options)
    files = tf1_files(level, area, picture) if version == 29 else {
        f'resource/overviews/{level}.txt': overview(level, area, version).encode()}
    output.mkdir(parents=True, exist_ok=False)
    picture.save(output.with_name(output.name + '.png'))
    for name, data in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    result = {'level': level, 'corner': list(area[:2]), 'units': area[2], 'files': sorted(files), 'missing_models': missing}
    if version != 29:
        image_pak(picture, f'overviews/{level}', f'{level}_minimap', 8 if version == 47 else 7, repak, output)
        result['files'].append(f'{level}_minimap.rpak')
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('bsp', type=Path)
    p.add_argument('--output', type=Path, required=True, help='new folder')
    p.add_argument('--level', help='level name (default: the BSP file name)')
    p.add_argument('--repak', type=Path, help='RePak executable (Titanfall 2 and Apex)')
    p.add_argument('--image', type=Path, help='square picture to use instead of the relief')
    p.add_argument('--area', type=float, nargs=3, metavar=('LEFT', 'TOP', 'SIZE'),
                   help='west edge, north edge and side of the square, in units')
    p.add_argument('--ceiling', type=float, help='leave out everything that reaches above this height')
    p.add_argument('--pixels', type=int, help='side of the image (default 1024, Apex 2048)')
    p.add_argument('--models', type=Path, action='append', default=[],
                   help='folder of .mdl/.rmdl files, to draw static props (Titanfall 2, Apex)')
    a = p.parse_args(argv)
    print(json.dumps(build(a.bsp, a.output, a.level, a.repak, image=a.image, area=a.area, ceiling=a.ceiling, pixels=a.pixels,
                           models=a.models), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
