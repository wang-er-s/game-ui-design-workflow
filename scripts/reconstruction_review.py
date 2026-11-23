#!/usr/bin/env python3
"""Register visible bodies, preserve unedited pixels, and review reconstruction evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageStat


def box(value: Any, label: str) -> list[float]:
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in value)
            or value[2] <= 0 or value[3] <= 0):
        raise ValueError(f'{label} must be finite [x, y, width, height] with positive size')
    return list(value)


def register_asset(asset: Image.Image, source_body: list[float], asset_body: list[float],
                   component_id: str) -> tuple[Image.Image, tuple[int, int], dict[str, Any]]:
    """Uniformly fit explicitly reviewed body landmarks, retaining effect/canvas offsets."""
    x, y, w, h = box(source_body, 'source_body')
    ax, ay, aw, ah = box(asset_body, 'asset_body')
    if ax < 0 or ay < 0 or ax + aw > asset.width or ay + ah > asset.height:
        raise ValueError('asset_body must be inside the asset canvas')
    scale = min(w / aw, h / ah)
    size = (max(1, round(asset.width * scale)), max(1, round(asset.height * scale)))
    fitted = asset.convert('RGBA').resize(size, Image.Resampling.LANCZOS)
    sx, sy = size[0] / asset.width, size[1] / asset.height
    left = round(x + (w - aw * sx) / 2 - ax * sx)
    top = round(y + (h - ah * sy) / 2 - ay * sy)
    return fitted, (left, top), {
        'id': component_id, 'source_body': list(source_body), 'asset_body': list(asset_body),
        'rendered_body': [left + ax * sx, top + ay * sy, aw * sx, ah * sy],
        'asset_size': list(asset.size), 'rendered_size': list(size),
        'origin': [left, top], 'policy': 'uniform-contain-body',
    }


def editable_mask(mask: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Use the API mask convention: alpha=0 editable, alpha=255 protected."""
    if mask.size != size or 'A' not in mask.getbands():
        raise ValueError('mask must have alpha and match source dimensions')
    alpha = mask.getchannel('A')
    histogram = alpha.histogram()
    if any(histogram[1:255]):
        raise ValueError('soft masks require an explicit blending policy; use a binary alpha mask')
    if not histogram[0] or not histogram[255]:
        raise ValueError('mask must contain both editable and protected pixels')
    return ImageChops.invert(alpha)


def locked_composite(source: Image.Image, generated: Image.Image, mask: Image.Image) -> Image.Image:
    if generated.size != source.size:
        raise ValueError('generated dimensions differ; do not silently stretch a masked edit')
    editable = editable_mask(mask, source.size)
    return Image.composite(generated.convert('RGBA'), source.convert('RGBA'), editable)


def boundary_matched_composite(source: Image.Image, generated: Image.Image, mask: Image.Image) -> Image.Image:
    """Match a rectangular repair's four boundaries, then preserve all protected pixels."""
    if generated.size != source.size:
        raise ValueError('generated dimensions differ')
    editable = editable_mask(mask, source.size)
    left, top, right, bottom = editable.getbbox()
    width, height = right - left, bottom - top
    if width < 2 or height < 2 or editable.histogram()[255] != width * height:
        raise ValueError('boundary matching requires one solid rectangular edit region at least 2x2')
    original, candidate = source.convert('RGBA'), generated.convert('RGBA')
    if original.getchannel('A').getextrema() != (255, 255) or candidate.getchannel('A').getextrema() != (255, 255):
        raise ValueError('boundary matching requires opaque source and generated images')
    src, dst = original.load(), candidate.load()
    def delta(x: int, y: int) -> tuple[int, ...]:
        return tuple(src[x, y][channel] - dst[x, y][channel] for channel in range(3))
    top_edge = [delta(x, top) for x in range(left, right)]
    bottom_edge = [delta(x, bottom - 1) for x in range(left, right)]
    left_edge = [delta(left, y) for y in range(top, bottom)]
    right_edge = [delta(right - 1, y) for y in range(top, bottom)]
    # shortcut: assumes a clean rectangular boundary; use reviewed contours and a texture-aware solver for irregular repairs.
    corrections = [[] for _ in range(3)]
    for j in range(height):
        v = j / (height - 1)
        for i in range(width):
            u = i / (width - 1)
            for channel in range(3):
                corners = ((1 - u) * (1 - v) * top_edge[0][channel] + u * (1 - v) * top_edge[-1][channel]
                           + (1 - u) * v * bottom_edge[0][channel] + u * v * bottom_edge[-1][channel])
                corrections[channel].append((1 - u) * left_edge[j][channel] + u * right_edge[j][channel]
                                            + (1 - v) * top_edge[i][channel] + v * bottom_edge[i][channel] - corners)
    # Diffuse boundary noise inward instead of extending each noisy boundary sample into a stripe.
    for field in corrections:
        for _ in range(400):
            largest_change = 0.0
            for j in range(1, height - 1):
                for index in range(j * width + 1, (j + 1) * width - 1):
                    value = (field[index - 1] + field[index + 1] + field[index - width] + field[index + width]) / 4
                    largest_change = max(largest_change, abs(value - field[index]))
                    field[index] = value
            if largest_change < 0.02:
                break
    for j in range(height):
        for i in range(width):
            pixel = tuple(max(0, min(255, round(dst[left + i, top + j][channel] + corrections[channel][j * width + i])))
                          for channel in range(3))
            dst[left + i, top + j] = (*pixel, 255)
    return locked_composite(original, candidate, mask)


def difference_map(source: Image.Image, candidate: Image.Image) -> Image.Image:
    if source.size != candidate.size:
        raise ValueError('candidate dimensions must match source')
    bands = ImageChops.difference(source.convert('RGBA'), candidate.convert('RGBA')).split()
    result = bands[0]
    for channel in bands[1:]:
        result = ImageChops.lighter(result, channel)
    return result


def review_images(source: Image.Image, candidate: Image.Image, mask: Image.Image | None = None,
                  geometry: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    difference = difference_map(source, candidate)
    editable = editable_mask(mask, source.size) if mask is not None else Image.new('L', source.size)
    protected = ImageChops.multiply(difference, ImageChops.invert(editable))
    total = source.width * source.height
    changed = total - difference.histogram()[0]
    protected_changed = total - protected.histogram()[0]
    checks = []
    ids: set[str] = set()
    if geometry is not None and not isinstance(geometry, list):
        raise ValueError('geometry must be a list')
    for record in geometry or []:
        if not isinstance(record, dict) or not isinstance(record.get('id'), str) or not record['id']:
            raise ValueError('geometry records require a non-empty id')
        if record['id'] in ids:
            raise ValueError('duplicate geometry id')
        ids.add(record['id'])
        expected = box(record.get('source_body'), 'source_body')
        actual = box(record.get('rendered_body'), 'rendered_body')
        errors = [abs(a - b) for a, b in zip(expected, actual)]
        checks.append({'id': record['id'], 'source_body': expected, 'rendered_body': actual,
                       'errors_xywh': errors, 'max_error_px': max(errors),
                       'passed': max(errors) <= 1.0})
    automatic_passed = protected_changed == 0 and all(c['passed'] for c in checks)
    alpha = candidate.convert('RGBA').getchannel('A')
    return {
        'schema_version': 1, 'size': list(source.size),
        'automatic_status': 'passed' if automatic_passed else 'failed',
        'visual_status': 'pending',
        'release_status': 'pending-visual-review' if automatic_passed else 'blocked',
        'metrics': {'pixels': total, 'changed_pixels': changed,
                    'changed_fraction': changed / total, 'max_channel_error': difference.getextrema()[1],
                    'mean_max_channel_error': ImageStat.Stat(difference).mean[0],
                    'editable_pixels': total - editable.histogram()[0],
                    'protected_changed_pixels': protected_changed},
        'candidate_alpha': {'range': list(alpha.getextrema()),
                            'visible_bbox_xyxy': alpha.getbbox()},
        'geometry': checks,
        'policy': {'protected_pixel_tolerance': 0, 'geometry_tolerance_px': 1,
                   'mask': 'alpha=0 editable; alpha=255 protected',
                   'visual_checks': ['identity and state', 'missing or duplicate objects',
                                     'layer ownership and occlusion', 'edges on light and dark',
                                     'repair seams, shape, texture and text']},
    }


def save_review(source_path: Path, candidate_path: Path, output: Path,
                mask_path: Path | None = None, geometry_path: Path | None = None) -> dict[str, Any]:
    source = Image.open(source_path).convert('RGBA')
    candidate = Image.open(candidate_path).convert('RGBA')
    mask = Image.open(mask_path) if mask_path else None
    geometry = json.loads(geometry_path.read_text(encoding='utf-8')) if geometry_path else None
    report = review_images(source, candidate, mask, geometry)
    report['inputs'] = {
        name: {'path': str(path.resolve()), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        for name, path in [('source', source_path), ('candidate', candidate_path),
                           ('mask', mask_path), ('geometry', geometry_path)] if path is not None
    }
    output.mkdir(parents=True, exist_ok=False)
    pair = Image.new('RGBA', (source.width * 2, source.height))
    pair.paste(source, (0, 0))
    pair.paste(candidate, (source.width, 0))
    pair.save(output / 'side-by-side.png')
    Image.blend(source, candidate, 0.5).save(output / 'overlay.png')
    difference_map(source, candidate).point(lambda v: min(v * 4, 255)).save(output / 'difference-x4.png')
    backgrounds = Image.new('RGB', (candidate.width * 2, candidate.height))
    for index, color in enumerate(('#ffffff', '#202020')):
        backdrop = Image.new('RGBA', candidate.size, color)
        backdrop.alpha_composite(candidate)
        backgrounds.paste(backdrop.convert('RGB'), (index * candidate.width, 0))
    backgrounds.save(output / 'candidate-backgrounds.png')
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--output', type=Path, required=True, help='New review directory; never overwrite evidence.')
    parser.add_argument('--mask', type=Path, help='Binary alpha repair mask in source coordinates.')
    parser.add_argument('--geometry', type=Path, help='JSON list of reviewed source_body and measured rendered_body.')
    args = parser.parse_args()
    try:
        report = save_review(args.source, args.candidate, args.output, args.mask, args.geometry)
    except (OSError, ValueError) as error:
        print(f'ERROR: {error}')
        return 2
    print(json.dumps({'automatic_status': report['automatic_status'],
                      'release_status': report['release_status'], 'report': str(args.output / 'report.json')}))
    return 0 if report['automatic_status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())