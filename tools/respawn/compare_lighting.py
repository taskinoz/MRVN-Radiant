#!/usr/bin/env python3
"""Compare captures with matching camera, exposure and capture settings.

The input JSON names reference and candidate captures, their image/map/engine
SHA-256 hashes, camera pose, render settings and capture method. Paths are
relative to the JSON. Optional pixel ROI and metric limits bound the comparison.
No exposure fitting or image registration is applied.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image


def load_capture(record, directory):
    for field in ('image_sha256', 'map_sha256', 'engine_sha256'):
        value = record[field]
        if len(value) != 64 or any(c not in '0123456789abcdef' for c in value.lower()):
            raise ValueError(f'{field} must be a SHA-256 hash')
    path = directory / record['image']
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest.lower() != record['image_sha256'].lower():
        raise ValueError(f'image hash changed: {path}')
    with Image.open(path) as image:
        rgb = np.asarray(image.convert('RGB'), dtype=np.float64) / 255
    if record['render']['resolution'] != [rgb.shape[1], rgb.shape[0]]:
        raise ValueError('declared resolution differs from the capture')
    exposure = record['render']['exposure']
    value = exposure.get('value')
    if (exposure.get('method') != 'fixed' or type(value) not in (int, float)
            or not math.isfinite(value) or value <= 0):
        raise ValueError('comparison requires a recorded positive fixed exposure')
    return rgb


def compare(manifest, directory):
    reference, candidate = manifest['reference'], manifest['candidate']
    for field in ('camera', 'render', 'capture_method'):
        if not reference.get(field) or reference[field] != candidate.get(field):
            raise ValueError(f'capture {field} differs or is missing')
    for name in ('origin', 'angles'):
        vector = reference['camera'].get(name)
        if (not isinstance(vector, list) or len(vector) != 3
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in vector)):
            raise ValueError('camera origin and angles must be finite three-component vectors')
    fov = reference['render'].get('fov')
    if type(fov) not in (int, float) or not math.isfinite(fov) or not 0 < fov < 180:
        raise ValueError('render FOV must be between 0 and 180 degrees')
    a, b = load_capture(reference, directory), load_capture(candidate, directory)
    if a.shape != b.shape:
        raise ValueError('capture sizes differ')
    x, y, width, height = manifest.get('roi', [0, 0, a.shape[1], a.shape[0]])
    if (any(type(v) is not int for v in (x, y, width, height)) or x < 0 or y < 0
            or width <= 0 or height <= 0 or x + width > a.shape[1] or y + height > a.shape[0]):
        raise ValueError('ROI must lie inside the capture')
    a, b = a[y:y + height, x:x + width], b[y:y + height, x:x + width]
    linear_a = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    linear_b = np.where(b <= 0.04045, b / 12.92, ((b + 0.055) / 1.055) ** 2.4)
    luma_a, luma_b = linear_a @ [0.2126, 0.7152, 0.0722], linear_b @ [0.2126, 0.7152, 0.0722]
    delta, luma_delta = np.abs(a - b), np.abs(luma_a - luma_b)
    metrics = {'mean_absolute_srgb': float(delta.mean()),
               'maximum_absolute_srgb': float(delta.max()),
               'mean_absolute_luminance': float(luma_delta.mean()),
               'rmse_luminance': float(np.sqrt(np.mean((luma_b - luma_a) ** 2))),
               'p95_absolute_luminance': float(np.percentile(luma_delta, 95)),
               'reference_mean_luminance': float(luma_a.mean()),
               'candidate_mean_luminance': float(luma_b.mean())}
    limits = manifest.get('limits', {})
    for name, limit in limits.items():
        if name not in metrics or type(limit) not in (int, float) or not math.isfinite(limit) or limit < 0:
            raise ValueError(f'invalid metric limit: {name}')
    violations = [name for name, limit in limits.items() if metrics[name] > limit]
    report = {'reference': reference, 'candidate': candidate, 'roi': [x, y, width, height],
              'metrics': metrics, 'limits': limits, 'violations': violations,
              'within_limits': not violations if limits else None,
              'scope': 'pixel measurements in the recorded ROI; scene correspondence is supplied by the capture author'}
    heatmap = Image.fromarray(np.uint8(np.clip(delta.max(axis=2) * 255, 0, 255)))
    return report, heatmap


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        report, heatmap = compare(json.loads(args.manifest.read_text(encoding='utf-8')), args.manifest.parent)
        heatmap_path = args.output.with_suffix('.difference.png')
        heatmap.save(heatmap_path)
        report['difference_image'] = heatmap_path.name
        args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, str(error) + '\n')
    return int(bool(report['violations']))


if __name__ == '__main__':
    raise SystemExit(main())
