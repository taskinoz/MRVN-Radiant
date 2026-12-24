#!/usr/bin/env python3
"""Give a recovered TF2 project the retail albedo of its materials, for bake parity tests.

A project from `decompile_bsp.py export` names retail materials but has no images, so remap bakes
every surface with the placeholder albedo 0.5. Retail Stacks averages 0.094 (face-weighted linear
luminance), so bounce light and cubemaps come out several times too bright. This tool reads the
`_col` textures that RSX exported from the user's own install (`rsx_nogui -nogui -export
-exportfullpaths --exporttypes txtr --exportdir DIR <level>(NN).rpak`, and the same for
`common(NN).rpak`) and writes a 4x4 image of each material's mean colour to
`PROJECT/assets/textures/<material>.png`, which remap averages for the bake's albedo.

`--specular` adds the mean of the material's `_spc` texture. Metals have a nearly black `_col` and
keep their reflectance in `_spc`. The baked SKY A matches retail better without it (TF2-13).

The images are derived from game files: keep them local, never commit or ship them.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
"""
import argparse
import collections
from pathlib import Path

# Retail texture names that differ from their material's name.
ALIASES = {'s2s_painted_metal_01_bullets_bm': 's2s_painted_metal_bulletholes_01'}


def candidates(material):
    """Texture names to try for a material: its own name, its folder (models/x/y/y), an alias, then
    the name with trailing variant tokens (_bm, _dirty, _vertcol, ...) removed one at a time."""
    folder, leaf = material.rsplit('/', 1) if '/' in material else ('', material)
    yield material
    if folder:
        yield folder
    if leaf in ALIASES:
        yield (folder + '/' if folder else '') + ALIASES[leaf]
    parts = leaf.split('_')
    while len(parts) > 1:
        yield (folder + '/' if folder else '') + '_'.join(parts)
        parts = parts[:-1]


def material_uses(project):
    """Faces per render material (`usemtl` in the project's model_*.obj), lower case."""
    uses = collections.Counter()
    for obj in sorted(Path(project).glob('model_*.obj')):
        current = None
        with obj.open(encoding='utf-8', errors='replace') as f:
            for line in f:
                if line.startswith('usemtl '):
                    current = line.split(None, 1)[1].strip().lower()
                elif line.startswith('f ') and current:
                    uses[current] += 1
    return uses


def colour_textures(dirs):
    """`_col` PNGs in RSX export folders, keyed by path without `texture/` and `_col.png`."""
    found = {}
    for d in dirs:
        d = Path(d)
        for p in d.rglob('*_col.png'):
            rel = p.relative_to(d).as_posix().lower()
            rel = rel[len('texture/'):] if rel.startswith('texture/') else rel
            found.setdefault(rel[:-len('_col.png')], p)
    return found


def match(material, textures, by_leaf):
    for c in candidates(material):
        if c in textures:
            return textures[c]
    for c in candidates(material):
        hits = by_leaf.get(c.rsplit('/', 1)[-1])
        if hits:
            return hits[0]
    return None


def mean_linear(path):
    """Mean colour in linear light; remap applies 2.2 back."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:
        px = np.asarray(image.convert('RGB'), np.float64) / 255
    return (px ** 2.2).reshape(-1, 3).mean(axis=0)


def reflectance(colour, specular=False):
    """Mean linear reflectance of a `_col` texture, with its `_spc` neighbour (0.04 without one)."""
    mean = mean_linear(colour)
    if specular:
        spc = colour.with_name(colour.name[:-len('_col.png')] + '_spc.png')
        mean = (mean + (mean_linear(spc) if spc.exists() else 0.04)).clip(0, 0.95)
    return mean


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('project', type=Path, help='recovered project (decompile_bsp.py export)')
    ap.add_argument('textures', type=Path, nargs='+', help='RSX txtr export folders, level pak first')
    ap.add_argument('--specular', action='store_true', help='add the mean of the _spc textures')
    ap.add_argument('--dry-run', action='store_true', help='report coverage only')
    args = ap.parse_args()
    import numpy as np
    from PIL import Image
    uses = material_uses(args.project)
    textures = colour_textures(args.textures)
    by_leaf = collections.defaultdict(list)
    for k, p in textures.items():
        by_leaf[k.rsplit('/', 1)[-1]].append(p)
    found = {m: p for m in uses if (p := match(m, textures, by_leaf))}
    total = sum(uses.values()) or 1
    print(f'{len(found)} of {len(uses)} materials, {100 * sum(uses[m] for m in found) / total:.1f}% of faces')
    for m, n in collections.Counter({m: n for m, n in uses.items() if m not in found}).most_common(10):
        print(f'  no texture: {m} ({n} faces)')
    if args.dry_run or not found:
        return
    weighted = 0.0
    for m, p in found.items():
        linear = reflectance(p, args.specular)
        srgb = (linear ** (1 / 2.2) * 255).round().astype(np.uint8)
        out = args.project / 'assets/textures' / f'{m}.png'
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(np.tile(srgb, (4, 4, 1))).save(out)
        weighted += uses[m] * float(linear @ [0.2126, 0.7152, 0.0722])
    print(f'wrote {len(found)} images; face-weighted linear albedo luminance {weighted / sum(uses[m] for m in found):.3f}')


if __name__ == '__main__':
    main()
