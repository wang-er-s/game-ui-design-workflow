#!/usr/bin/env python3
"""Compare draft crops before HTML review; link exact content and library assets for reuse."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
from typing import Any, cast

from PIL import Image, ImageChops, ImageStat
from asset_library import library_key, load_library
from split_sprite_sheet import reviewed_boxes, reviewed_region_records


def crop_features(crop: Image.Image) -> tuple[tuple[int, int], str, Image.Image] | None:
    """Trim only zero-alpha margins and ignore invisible RGB; never edit source pixels."""
    bounds = crop.getchannel('A').getbbox()
    if bounds is None:
        return None
    tight = crop.crop(bounds)
    extrema = cast(tuple[tuple[int, int], ...], tight.getextrema())
    if all(low == high for low, high in extrema):
        return None  # Uniform blank crops provide too little evidence of identity.
    visible = tight.getchannel('A').point([0] + [255] * 255)
    canonical = Image.composite(tight, Image.new('RGBA', tight.size), visible)
    digest = hashlib.sha256(f'{tight.width}x{tight.height}:'.encode() + canonical.tobytes()).hexdigest()
    thumb = canonical.resize((32, 32), Image.Resampling.LANCZOS)
    feature = Image.new('RGB', (64, 32))
    for x, color in ((0, 'black'), (32, 'white')):
        background = Image.new('RGBA', thumb.size, color)
        feature.paste(Image.alpha_composite(background, thumb).convert('RGB'), (x, 0))
    return tight.size, digest, feature


def overlaps(a: list[int], b: list[int]) -> bool:
    return (max(a[0], b[0]) < min(a[0] + a[2], b[0] + b[2])
            and max(a[1], b[1]) < min(a[1] + a[3], b[1] + b[3]))


def metadata_conflicts(first: dict[str, Any], second: dict[str, Any]) -> list[str]:
    conflicts = []
    # An unknown state must not be assumed equal to a known state.
    if first.get('state') != second.get('state'):
        conflicts.append('state')
    for key in ('component_id', 'category', 'slice'):
        if key in first and key in second and first[key] != second[key]:
            conflicts.append(key)
    return conflicts


def library_error(crop: Image.Image, asset: Image.Image) -> float | None:
    """Mean colour error over the asset's opaque pixels once it is fitted onto the crop."""
    bounds = asset.getchannel('A').getbbox()
    if bounds is None:
        return None
    asset = asset.crop(bounds)
    if abs((crop.width / crop.height) / (asset.width / asset.height) - 1) > 0.15:
        return None
    size = (48, 48)
    fitted = asset.resize(size, Image.Resampling.LANCZOS)
    opaque = fitted.getchannel('A').point([0] * 128 + [255] * 128)
    if opaque.getbbox() is None:
        return None
    page = crop.convert('RGB').resize(size, Image.Resampling.LANCZOS)
    return sum(ImageStat.Stat(ImageChops.difference(page, fitted.convert('RGB')), opaque).mean) / (3 * 255)


def link_library(
    rgba: Image.Image, records: list[dict[str, Any]], library: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Reuse library assets a region is already labelled as; only suggest look-alikes."""
    linked: list[dict[str, Any]] = []
    for record in records:
        if record['role'] != 'export' or 'component_id' not in record:
            continue
        key = library_key(record['component_id'], record.get('state'))
        if key not in library:
            continue
        reference = {'component_id': record['component_id']}
        if record.get('state'):
            reference['state'] = record['state']
        record['role'] = 'exclude'
        record['library_ref'] = reference
        record.pop('shared', None)  # The library already holds it; this page only references it.
        instances = [record['region_id']]
        for dependent in records:
            if dependent.get('asset_ref') == record['region_id']:
                del dependent['asset_ref']
                dependent['library_ref'] = dict(reference)
                instances.append(dependent['region_id'])
        linked.append({'library_ref': reference, 'match': 'component_identity', 'origin': library[key].get('origin'),
                       'region_ids': instances})
    candidates: list[dict[str, Any]] = []
    images: dict[str, Image.Image] = {}
    for record in records:
        if record['role'] != 'export':
            continue
        x, y, w, h = record['bbox']
        crop, best = rgba.crop((x, y, x + w, y + h)), None
        for key, asset in library.items():
            if key not in images:
                with Image.open(asset['file']) as opened:
                    images[key] = opened.convert('RGBA')
            score = library_error(crop, images[key])
            if score is not None and score <= 0.1 and (best is None or score < best[0]):
                best = (score, asset)
        if best is not None:
            reference = {k: best[1][k] for k in ('component_id', 'state') if best[1].get(k)}
            candidates.append({'region_id': record['region_id'], 'library_ref': reference,
                               'mean_color_error': round(best[0], 6), 'requires_review': True})
    return linked, candidates


def prepare_reuse(
    image: Image.Image, data: Any, library: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if isinstance(data, dict) and data.get('regions') == []:
        if data.get('image_size') != list(image.size):
            raise ValueError('image_size must match the source image')
        records = []
    else:
        reviewed_boxes(data, image.size)
        records = reviewed_region_records(data['regions'])
    rgba = image.convert('RGBA')
    representatives: list[tuple[dict[str, Any], tuple[int, int], str, Image.Image]] = []
    reused: list[dict[str, Any]] = []
    similar: list[dict[str, Any]] = []
    protected: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    initial_export_count = sum(record['role'] == 'export' for record in records)
    library_reused, library_candidates = link_library(rgba, records, library) if library else ([], [])
    # A shared component is the one export of its content, so other identical crops reuse it.
    for record in sorted(records, key=lambda r: r.get('shared') is not True):
        if record['role'] != 'export':
            continue
        x, y, w, h = record['bbox']
        features = crop_features(rgba.crop((x, y, x + w, y + h)))
        if features is None:
            skipped.append({'region_id': record['region_id'], 'reason': 'transparent_or_uniform_crop'})
            continue
        size, digest, feature = features
        local_candidates = []
        matched = False
        for canonical, canonical_size, canonical_digest, canonical_feature in representatives:
            # Nested or overlapping instances have different cutting semantics.
            if overlaps(canonical['bbox'], record['bbox']):
                continue
            conflicts = metadata_conflicts(canonical, record)
            if digest == canonical_digest:
                pair = {'region_id': record['region_id'], 'asset_ref': canonical['region_id']}
                if conflicts:
                    protected.append({**pair, 'reason': 'metadata_conflict', 'fields': conflicts})
                    continue
                if record.get('shared') is True:
                    protected.append({**pair, 'reason': 'shared_component'})
                    continue
                record['role'] = 'exclude'
                record['asset_ref'] = canonical['region_id']
                retargeted = []
                for dependent in records:
                    if dependent.get('asset_ref') == record['region_id']:
                        dependent['asset_ref'] = canonical['region_id']
                        retargeted.append(dependent['region_id'])
                reused.append({**pair, 'match': 'exact_content', 'content_size': list(size),
                               'retargeted_region_ids': retargeted})
                matched = True
                break
            if conflicts:
                continue
            aspect_ratio_delta = abs((size[0] / size[1]) / (canonical_size[0] / canonical_size[1]) - 1)
            if aspect_ratio_delta > 0.03:
                continue
            score = sum(ImageStat.Stat(ImageChops.difference(feature, canonical_feature)).mean) / (3 * 255)
            if score <= 0.035:
                local_candidates.append({'region_id': record['region_id'], 'asset_ref': canonical['region_id'],
                                         'mean_color_error': round(score, 6), 'requires_review': True})
        if not matched:
            representatives.append((record, size, digest, feature))
            similar.extend(local_candidates)
    # Check re-targeted relationships before emitting a new draft.
    if records:
        reviewed_region_records(records)
    output = copy.deepcopy(data)
    output['regions'] = records
    report = {
        'schema_version': 1,
        'input_count': len(records), 'output_count': len(records),
        'export_count_before': initial_export_count,
        'export_count_after': sum(record['role'] == 'export' for record in records),
        'reused_regions': reused, 'similar_candidates': similar,
        'protected_matches': protected, 'skipped_regions': skipped,
        'library_reused': library_reused, 'library_candidates': library_candidates,
        'policy': ('Before HTML review only. Exact crop content becomes exclude + asset_ref; '
                   'keep every region ID, bbox and instance metadata. Zero-alpha margins/invisible RGB '
                   'are ignored. State/identity conflicts and overlapping regions are never auto-linked. '
                   'Near matches need review. Confirmed files are never overwritten. '
                   'With a library, regions labelled with a library component and state become '
                   'exclude + library_ref; look-alikes are only listed.'),
    }
    return output, report


def prepare_files(
    source: Path, draft: Path, output: Path, report_path: Path, library_path: Path | None = None,
) -> dict[str, Any]:
    paths = [path.resolve() for path in (source, draft, output, report_path)]
    if len(set(paths)) != 4:
        raise ValueError('source, draft, output and report must use different paths')
    for target in (output, report_path):
        if target.exists():
            raise ValueError(f'output already exists; choose a new version: {target}')
    raw = draft.read_bytes()
    with Image.open(source) as image:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError(f'invalid draft JSON: {draft}: {error}') from error
        result, report = prepare_reuse(image, data, load_library(library_path) if library_path else None)
    report['source_sha256'] = hashlib.sha256(source.read_bytes()).hexdigest()
    report['draft_sha256'] = hashlib.sha256(raw).hexdigest()
    for target, payload in ((output, result), (report_path, report)):
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('x', encoding='utf-8') as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Source page or sprite sheet')
    parser.add_argument('draft', type=Path, help='Deduplicated candidate regions JSON')
    parser.add_argument('--output', type=Path, required=True, help='New draft for HTML review')
    parser.add_argument('--report', type=Path, required=True, help='New JSON audit report')
    parser.add_argument('--library', type=Path, help='Asset library JSON to reuse from')
    args = parser.parse_args()
    try:
        report = prepare_files(args.source, args.draft, args.output, args.report, args.library)
    except (OSError, ValueError) as error:
        parser.exit(2, f'error: {error}\n')
    print(f"Reusable exact crops: {len(report['reused_regions'])}; similar candidates: {len(report['similar_candidates'])}")
    if args.library:
        print(f"Library reuse: {len(report['library_reused'])}; library look-alikes: {len(report['library_candidates'])}")
    print(f'HTML draft: {args.output}; report: {args.report}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
