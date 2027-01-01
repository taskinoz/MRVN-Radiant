#!/usr/bin/env python3
"""Put captures side by side on one sheet and name the ones that look wrong.

Copyright (C) 2027 MRVN-Radiant contributors. GPL-2.0-or-later. Needs numpy and Pillow.

  python tools/respawn/compare_images.py --row retail RETAIL/*.png --row ours OURS/*.png --output sheet.png
  python tools/respawn/compare_images.py --again FIRST SECOND --output sheet.png

Each --row is a name and its pictures; a folder stands for the pictures in it. Column by column
the rows show the same view, and the first row is the reference. For each picture it prints the mean
brightness (linear, and as a ratio to the reference) and these warnings:

* missing   the magenta and black checkerboard of a missing material (Source's, drawn by every game here)
* black     most of the picture is black: unlit, or taken before the map was drawn
* flat      one colour: a menu, a loading screen or a failed capture
* differs   the picture and the reference show different things, not only different light: the edges
            do not match. Look at the geometry before the lighting

--again takes two captures of the same views from one session, where the camera came from
somewhere else each time (for example the views in order, then in reverse). Pixels that the map
does not draw keep what was there before, so they differ between the two: "stale" is that "hall of
mirrors". Moving things (water, particles) differ as well, so look at the marked picture.

Open the sheet and look at it. The numbers find a wrong picture among fifty; they do not say
that a picture is right. Exit code 1: a warning was printed.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

SUFFIXES = {'.png', '.jpg', '.jpeg', '.tga', '.bmp'}
SMALL = (480, 270)
STALE = 0.02  # share of the picture; two captures of retail maps reach 0.01 (grass, clouds, light shafts)
CHANGE = 48  # of 255, in most of a block
TILE = 15


def load(path):
    with Image.open(path) as image:
        return image.convert('RGB')


def linear(image):
    values = np.asarray(image, np.float32) / 255
    return np.where(values <= 0.04045, values / 12.92, ((values + 0.055) / 1.055) ** 2.4)


def brightness(image):
    return float((linear(image) @ np.float32((0.2126, 0.7152, 0.0722))).mean())


def missing_share(image):
    """Share of the picture that is the missing material's magenta (the black squares are not counted)."""
    values = np.asarray(image, np.int16)
    r, g, b = values[..., 0], values[..., 1], values[..., 2]
    return float(((r > 90) & (b > 90) & (g * 4 < r) & (abs(r - b) * 4 < r)).mean())


def edges(image):
    """Where the small grey picture changes, whatever its brightness."""
    grey = np.asarray(image.convert('L').resize((160, 90), Image.BOX), np.float32)
    grey = np.log1p(grey)
    return np.hypot(grey[1:, 1:] - grey[:-1, 1:], grey[1:, 1:] - grey[1:, :-1])


def likeness(a, b):
    """Correlation of the edges of two pictures, 1 for the same view in any light."""
    a, b = edges(a), edges(b)
    a, b = a - a.mean(), b - b.mean()
    size = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum()) / size if size > 1e-6 else 1.0


def findings(image, reference=None):
    """({numbers}, [warnings]) of one picture."""
    small = image.resize(SMALL, Image.BOX)
    values = np.asarray(small, np.float32)
    facts, warnings = {'brightness': round(brightness(small), 5)}, []
    share = missing_share(small)
    if share > 0.005:
        warnings.append(f'missing: {100 * share:.1f}% is the colour of a missing material')
    dark = float((values.max(2) < 4).mean())
    if values.std((0, 1)).max() < 2:
        warnings.append('flat: one colour')
    elif dark > 0.6:
        warnings.append(f'black: {100 * dark:.0f}% is black')
    if reference is not None:
        base = brightness(reference.resize(SMALL, Image.BOX))
        facts['ratio'] = round(facts['brightness'] / base, 3) if base else None
        facts['likeness'] = round(likeness(image, reference), 3)
        if facts['likeness'] < 0.5:
            warnings.append(f'differs: the edges match the reference by {facts["likeness"]:.2f} only')
    return facts, warnings


def stale(first, second):
    """(share of the picture, mask) that differs clearly between two captures of one view, in blocks."""
    if first.size != second.size:
        raise ValueError('the two captures differ in size')
    change = np.abs(np.asarray(first, np.int16) - np.asarray(second, np.int16)).max(2)
    high, wide = (n // TILE * TILE for n in change.shape)
    blocks = np.median(change[:high, :wide].reshape(high // TILE, TILE, wide // TILE, TILE).swapaxes(1, 2).reshape(
        high // TILE, wide // TILE, -1), 2)
    mask = blocks > CHANGE
    return float(mask.mean()), mask


def pictures(paths):
    found = []
    for path in map(Path, paths):
        if path.is_dir():
            found += sorted(p for p in path.iterdir() if p.suffix.lower() in SUFFIXES)
        else:
            found.append(path)
    if not found:
        raise ValueError(f'no pictures in {", ".join(map(str, paths))}')
    return found


def sheet(rows, output, width=480):
    """ROWS: [[(image, caption, warned)]], every row from the left."""
    columns = max(map(len, rows))
    ratio = max(i.height / i.width for row in rows for i, _, _ in row)
    high = round(width * ratio)
    canvas = Image.new('RGB', (columns * width, len(rows) * (high + 32)), (24, 24, 24))
    draw = ImageDraw.Draw(canvas)
    for y, row in enumerate(rows):
        for x, (image, caption, warned) in enumerate(row):
            at = (x * width, y * (high + 32))
            canvas.paste(image.resize((width, round(width * image.height / image.width)), Image.LANCZOS), (at[0], at[1] + 32))
            draw.multiline_text((at[0] + 4, at[1] + 2), caption, fill=(255, 120, 90) if warned else (230, 230, 230), spacing=1)
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output)


def compare_rows(rows):
    """Cells for sheet() and the report of [(name, [paths])]."""
    cells, report = [], []
    references = [load(p) for p in rows[0][1]]
    for index, (name, paths) in enumerate(rows):
        if len(paths) != len(references):
            raise ValueError(f'row {name} has {len(paths)} pictures and {rows[0][0]} has {len(references)}')
        cells.append([])
        for path, reference in zip(paths, references):
            image = load(path)
            facts, warnings = findings(image, reference if index else None)
            report.append({'row': name, 'path': str(path), **facts, 'warnings': warnings})
            text = ', '.join(f'{k} {v}' for k, v in facts.items())
            cells[-1].append((image, f'{name}/{path.stem}  {text}\n{"; ".join(warnings)}', bool(warnings)))
    return cells, report


def compare_again(first, second):
    if len(first) != len(second):
        raise ValueError(f'{len(first)} pictures and {len(second)}')
    cells, report = [[], [], []], []
    for a, b in zip(first, second):
        one, two = load(a), load(b)
        share, mask = stale(one, two)
        warnings = [f'stale: {100 * share:.1f}% of the picture kept something else'] if share > STALE else []
        report.append({'path': str(a), 'again': str(b), 'stale': round(share, 4), 'warnings': warnings})
        marked = np.asarray(one).copy()
        whole = np.kron(mask, np.ones((TILE, TILE), bool))
        marked[:whole.shape[0], :whole.shape[1]][whole] = (255, 0, 0)
        for row, image, text in zip(cells, (one, two, Image.fromarray(marked)), (a.stem, 'again', f'{100 * share:.1f}% differs')):
            row.append((image, text, bool(warnings)))
    return cells, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--row', nargs='+', action='append', metavar=('NAME', 'PICTURE'), default=[])
    parser.add_argument('--again', nargs=2, metavar=('FIRST', 'SECOND'), help='two captures, or folders of them, of the same views')
    parser.add_argument('--output', required=True, type=Path, help='the sheet (.png)')
    parser.add_argument('--json', type=Path)
    args = parser.parse_args(argv)
    if bool(args.row) == bool(args.again) or any(len(row) < 2 for row in args.row):
        parser.error('give either --row NAME PICTURE... (one or more times) or --again FIRST SECOND')
    try:
        if args.again:
            cells, report = compare_again(*(pictures([p]) for p in args.again))
        else:
            cells, report = compare_rows([(row[0], pictures(row[1:])) for row in args.row])
        sheet(cells, args.output)
    except (OSError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    for item in report:
        facts = ', '.join(f'{k} {v}' for k, v in item.items() if k not in ('row', 'path', 'again', 'warnings'))
        print(f'{item.get("row", "again")} {Path(item["path"]).name}: {facts}' + ''.join(f'\n  {w}' for w in item['warnings']))
    print(f'sheet: {args.output.resolve()}')
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return int(any(item['warnings'] for item in report))


if __name__ == '__main__':
    sys.exit(main())
