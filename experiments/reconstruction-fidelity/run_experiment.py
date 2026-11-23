#!/usr/bin/env python3
"""Freeze original-only inputs, generate once in isolation, and retain independent review evidence."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'scripts'))

from reconstruction_review import boundary_matched_composite, locked_composite, register_asset, review_images, save_review  # noqa: E402
from split_sprite_sheet import SplitSettings, split_sprite_sheet  # noqa: E402


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_frozen(output: Path) -> dict:
    manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
    for name, expected in manifest['frozen_files'].items():
        path = (output / name).resolve()
        if not path.is_relative_to(output.resolve()) or sha256(path) != expected:
            raise ValueError(f'frozen input changed: {name}; start a new run')
    return manifest


def check_environment(output: Path, manifest: dict) -> None:
    if Path(__file__).resolve() != output / 'code/experiments/reconstruction-fidelity/run_experiment.py':
        raise ValueError('run the frozen code snapshot, not the working repository')
    if sys.prefix == sys.base_prefix:
        raise ValueError('a fresh virtual environment is required')
    if platform.python_version() != manifest['python_version']:
        raise ValueError('Python version differs from the frozen experiment')
    for name, version in manifest['dependencies'].items():
        if importlib.metadata.version(name) != version:
            raise ValueError(f'{name} version differs from requirements.lock')


def roundtrip(source_path: Path, regions_path: Path, output: Path) -> tuple[Image.Image, dict]:
    source = Image.open(source_path).convert('RGBA')
    if source.getchannel('A').getextrema() != (255, 255):
        raise ValueError('this diagnostic baseline requires an opaque source screenshot')
    data = json.loads(regions_path.read_text(encoding='utf-8'))
    records = [{'region_id': region['region_id'].replace('-', '_'), 'bbox': region['bbox'],
                'semantic_name': region['region_id'].replace('-', '_'), 'role': 'export'} for region in data['regions']]
    # Diagnostic fragments retain source context; they are not approved reusable assets.
    full_box = [0, 0, source.width, source.height]
    residual_added = not any(record['bbox'] == full_box for record in records)
    if residual_added:
        records.append({'region_id': 'diagnostic_unassigned_background', 'bbox': full_box,
                        'semantic_name': 'diagnostic_unassigned_background', 'role': 'export'})
    manifest = split_sprite_sheet(source_path, output / 'fragments', output / 'fragments.zip',
                                  SplitSettings(mode='alpha', trim_transparent=True, padding=0),
                                  regions={'image_size': data['image_size'], 'regions': records})
    reconstructed = Image.new('RGBA', source.size)
    for item in sorted(manifest['items'], key=lambda i: -(i['bbox'][2] * i['bbox'][3])):
        x, y = item['bbox'][:2]
        dx, dy = item.get('trim_offset', [0, 0])
        fragment = Image.open(output / 'fragments' / item['path']).convert('RGBA')
        reconstructed.alpha_composite(fragment, (x + dx, y + dy))
    report = review_images(source, reconstructed)
    report['residual_background_added'] = residual_added
    return reconstructed, report


def prepare(source_path: Path, output: Path, image_cli: Path) -> None:
    case = json.loads((HERE / 'case.json').read_text(encoding='utf-8'))
    if sha256(source_path) != case['source_sha256']:
        raise ValueError('source does not match the frozen original screenshot annotations')
    source = Image.open(source_path).convert('RGBA')
    if list(source.size) != case['source_size']:
        raise ValueError('source dimensions do not match case.json')
    if not image_cli.is_file():
        raise ValueError('image generation CLI is missing')
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(source_path, output / 'source.png')
    files = ['experiments/reconstruction-fidelity/run_experiment.py',
             'experiments/reconstruction-fidelity/case.json',
             'experiments/reconstruction-fidelity/requirements.lock',
             'scripts/reconstruction_review.py', 'scripts/split_sprite_sheet.py', 'scripts/asset_library.py']
    for name in files:
        target = output / 'code' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    shutil.copyfile(image_cli, output / 'code/image_gen.py')

    icon = case['icon']
    source.crop(icon['crop_xyxy']).resize((324, 412), Image.Resampling.LANCZOS).save(output / 'icon-input.png')
    repair = case['repair']
    crop, offset, scale = repair['crop_xyxy'], repair['canvas_offset'], repair['scale']
    width, height = crop[2] - crop[0], crop[3] - crop[1]
    input_image = Image.new('RGBA', (1024, 1024), source.getpixel(tuple(crop[:2])))
    input_image.paste(source.crop(crop).resize((width * scale, height * scale), Image.Resampling.LANCZOS), tuple(offset))
    input_image.save(output / 'repair-input.png')
    edit = repair['edit_xyxy']
    native_mask = Image.new('RGBA', source.size, (0, 0, 0, 255))
    ImageDraw.Draw(native_mask).rectangle((edit[0], edit[1], edit[2] - 1, edit[3] - 1), fill=(0, 0, 0, 0))
    native_mask.save(output / 'native-mask.png')
    mask = Image.new('RGBA', input_image.size, (0, 0, 0, 255))
    local = [offset[0] + (edit[0] - crop[0]) * scale, offset[1] + (edit[1] - crop[1]) * scale,
             offset[0] + (edit[2] - crop[0]) * scale, offset[1] + (edit[3] - crop[1]) * scale]
    ImageDraw.Draw(mask).rectangle((local[0], local[1], local[2] - 1, local[3] - 1), fill=(0, 0, 0, 0))
    mask.save(output / 'repair-mask.png')
    for name in ('icon', 'repair'):
        (output / f'{name}-prompt.txt').write_text(case[name]['prompt'] + '\n', encoding='utf-8')
    write_json(output / 'regions.json', {'image_size': list(source.size), 'regions': [
        {'region_id': 'energy-icon', 'bbox': icon['selection_xywh']},
        {'region_id': 'button-context', 'bbox': [crop[0], crop[1], width, height]}]})
    dependencies = dict(line.split('==') for line in (HERE / 'requirements.lock').read_text().splitlines() if line)
    write_json(output / 'manifest.json', {
        'schema_version': 1, 'source_original_path': str(source_path),
        'python_version': platform.python_version(), 'dependencies': dependencies,
        'input_policy': 'Original screenshot and fixed annotations only; no prior generated asset inputs.',
        'generation_policy': 'One request per case; never retry or refine an output in this run.',
        'frozen_files': {str(p.relative_to(output)): sha256(p) for p in sorted(output.rglob('*')) if p.is_file()},
    })
    print(json.dumps({'prepared': str(output), 'frozen_files': len(verify_frozen(output)['frozen_files'])}))


def generate(output: Path, config: Path) -> None:
    manifest = verify_frozen(output)
    check_environment(output, manifest)
    case = json.loads((output / 'code/experiments/reconstruction-fidelity/case.json').read_text())
    cfg = json.loads(config.read_text(encoding='utf-8'))
    provider = cfg['providers'][cfg['provider']]
    endpoint = urlsplit(provider['baseUrl'])
    if not provider.get('apiKey') or not provider.get('model') or endpoint.scheme != 'https':
        raise ValueError('configured image provider is incomplete or not HTTPS')
    raw = output / 'raw'
    raw.mkdir(exist_ok=False)
    evidence = {'provider': cfg['provider'], 'model': provider['model'],
                'endpoint': f'{endpoint.scheme}://{endpoint.hostname}{endpoint.path}',
                'environment': {'python': platform.python_version(), 'dependencies': manifest['dependencies'],
                                'platform': platform.platform(), 'virtualenv': sys.prefix},
                'requests': [], 'status': 'running', 'seed': None}
    env = {key: value for key, value in os.environ.items() if not key.startswith('CHATGPT_IMAGE_')}
    env['PYTHONNOUSERSITE'] = '1'
    for name in ('icon', 'repair'):
        argv = [sys.executable, str(output / 'code/image_gen.py'), '--config', str(config),
                '--backend', case['generation']['backend'], '--edit', str(output / f'{name}-input.png'),
                '--prompt', case[name]['prompt'], '--size', case['generation']['size'],
                '--quality', case['generation']['quality'], '--n', str(case['generation']['n']),
                '--output', str(raw / f'{name}.png')]
        argv += ['--transparent'] if name == 'icon' else ['--mask', str(output / 'repair-mask.png')]
        record = {'case': name, 'argv': argv, 'input_sha256': sha256(output / f'{name}-input.png')}
        evidence['requests'].append(record)
        write_json(output / 'generation.json', evidence)
        start = time.monotonic()
        try:
            result = subprocess.run(argv, cwd=output, env=env, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            record['error'] = 'request timed out; no automatic retry'
            evidence['status'] = 'failed'
            write_json(output / 'generation.json', evidence)
            raise ValueError(record['error']) from None
        record.update({'exit_code': result.returncode, 'elapsed_seconds': round(time.monotonic() - start, 2)})
        (raw / f'{name}.log').write_text(result.stdout + result.stderr, encoding='utf-8')
        if (raw / f'{name}.png').exists():
            record['output_sha256'] = sha256(raw / f'{name}.png')
        if result.returncode != 0 or 'output_sha256' not in record:
            evidence['status'] = 'failed'
            write_json(output / 'generation.json', evidence)
            raise ValueError(f'{name} request failed; preserved raw evidence, no retry: {raw}')
        write_json(output / 'generation.json', evidence)
    evidence['status'] = 'completed'
    write_json(output / 'generation.json', evidence)
    verify_frozen(output)
    print(json.dumps({'generated': str(raw), 'requests': len(evidence['requests'])}))


def evaluate(output: Path) -> None:
    manifest = verify_frozen(output)
    check_environment(output, manifest)
    generation = json.loads((output / 'generation.json').read_text())
    if generation['status'] != 'completed' or [r['case'] for r in generation['requests']] != ['icon', 'repair']:
        raise ValueError('this run must contain both successful fresh generation requests')
    for request in generation['requests']:
        name = request['case']
        if sha256(output / 'raw' / f'{name}.png') != request['output_sha256']:
            raise ValueError('raw API output changed; never modify or substitute a generated asset')
    case = json.loads((output / 'code/experiments/reconstruction-fidelity/case.json').read_text())
    source = Image.open(output / 'source.png').convert('RGBA')
    result_dir = output / 'evaluated'
    result_dir.mkdir(exist_ok=False)
    baseline, _ = roundtrip(output / 'source.png', output / 'regions.json', result_dir / 'baseline')
    baseline.save(result_dir / 'roundtrip.png')
    baseline_review = save_review(output / 'source.png', result_dir / 'roundtrip.png', result_dir / 'review-roundtrip')
    if baseline_review['metrics']['changed_pixels'] != 0:
        raise AssertionError('source split/reassembly baseline is not exact')

    asset = Image.open(output / 'raw/icon.png').convert('RGBA')
    threshold = case['icon']['alpha_threshold']
    bounds = asset.getchannel('A').point(lambda value: 255 if value >= threshold else 0).getbbox()
    if asset.size != (1024, 1024) or bounds is None or asset.getchannel('A').getextrema()[0] != 0:
        raise ValueError('fresh icon output must have the requested canvas, visible content and transparency')
    ax, ay, right, bottom = bounds
    fitted, origin, geometry = register_asset(asset, case['icon']['source_body'],
                                             [ax, ay, right - ax, bottom - ay], 'energy-icon')
    fitted.save(result_dir / 'registered-icon.png')
    write_json(result_dir / 'geometry.json', [geometry])
    geometry_review = review_images(source, source, geometry=[geometry])
    write_json(result_dir / 'geometry-report.json', geometry_review)
    x, y, w, h = case['icon']['selection_xywh']
    naive = asset.resize((w, h), Image.Resampling.LANCZOS)
    naive_geometry = {**geometry, 'rendered_body': [x + ax * w / asset.width, y + ay * h / asset.height,
                                                   (right - ax) * w / asset.width, (bottom - ay) * h / asset.height]}
    naive_review = review_images(source, source, geometry=[naive_geometry])
    write_json(result_dir / 'canvas-fit-report.json', naive_review)
    board = Image.new('RGB', (1170, 550), '#e6e6e6')
    for index, label in enumerate(('SOURCE', 'CANVAS FIT', 'BODY REGISTERED')):
        canvas = Image.new('RGBA', source.size, '#fff3d6')
        if index == 0:
            canvas = source
        else:
            canvas.alpha_composite(naive if index == 1 else fitted, (x, y) if index == 1 else origin)
        board.paste(canvas.crop((220, 0, 350, 170)).resize((390, 510), Image.Resampling.NEAREST).convert('RGB'), (index * 390, 30))
        ImageDraw.Draw(board).text((index * 390 + 6, 8), label, fill='black')
    board.save(result_dir / 'geometry-comparison.png')
    backgrounds = Image.new('RGB', (fitted.width * 2, fitted.height))
    for index, color in enumerate(('#ffffff', '#202020')):
        backdrop = Image.new('RGBA', fitted.size, color)
        backdrop.alpha_composite(fitted)
        backgrounds.paste(backdrop.convert('RGB'), (index * fitted.width, 0))
    backgrounds.resize((backgrounds.width * 4, backgrounds.height * 4)).save(result_dir / 'icon-backgrounds-x4.png')

    generated = Image.open(output / 'raw/repair.png').convert('RGBA')
    if generated.size != (1024, 1024):
        raise ValueError('API dimensions differ; refusing to rescale an unexpected output')
    raw_review = save_review(output / 'repair-input.png', output / 'raw/repair.png',
                             result_dir / 'review-api-raw', output / 'repair-mask.png')
    repair = case['repair']
    crop, scale = repair['crop_xyxy'], repair['scale']
    x, y = repair['canvas_offset']
    w, h = crop[2] - crop[0], crop[3] - crop[1]
    repaired = generated.crop((x, y, x + w * scale, y + h * scale)).resize((w, h), Image.Resampling.LANCZOS)
    proposed = source.copy()
    proposed.paste(repaired, tuple(crop[:2]))
    native_mask = Image.open(output / 'native-mask.png')
    locked = locked_composite(source, proposed, native_mask)
    locked.save(result_dir / 'home-locked-repair.png')
    locked_review = save_review(output / 'source.png', result_dir / 'home-locked-repair.png',
                                result_dir / 'review-locked', output / 'native-mask.png')
    result = boundary_matched_composite(source, proposed, native_mask)
    result.save(result_dir / 'home-boundary-matched-repair.png')
    final_review = save_review(output / 'source.png', result_dir / 'home-boundary-matched-repair.png',
                               result_dir / 'review-boundary-matched', output / 'native-mask.png')
    if final_review['metrics']['protected_changed_pixels'] != 0:
        raise AssertionError('masked compositing modified protected source pixels')
    board = Image.new('RGB', (w * 3, h + 40), '#e6e6e6')
    for index, (image, label) in enumerate(((source, 'SOURCE'), (locked, 'LOCKED COMPOSITE'), (result, 'BOUNDARY MATCHED'))):
        board.paste(image.crop(crop).convert('RGB'), (index * w, 30))
        ImageDraw.Draw(board).text((index * w + 4, 8), label, fill='black')
    board.save(result_dir / 'repair-comparison.png')
    result.crop((450, 960, 640, 1065)).resize((760, 420), Image.Resampling.NEAREST).save(result_dir / 'repair-detail-x4.png')
    summary = {'baseline': baseline_review['metrics'], 'raw_api': raw_review['metrics'],
               'locked_page': locked_review['metrics'], 'boundary_matched_page': final_review['metrics'],
               'canvas_fit_error_px': naive_review['geometry'][0]['max_error_px'],
               'registered_body_error_px': geometry_review['geometry'][0]['max_error_px'],
               'icon_geometry_status': geometry_review['automatic_status'], 'repair_automatic_status': final_review['automatic_status'],
               'visual_status': 'pending', 'release_status': 'blocked' if geometry_review['automatic_status'] == 'failed' else 'pending-visual-review'}
    write_json(result_dir / 'summary.json', summary)
    verify_frozen(output)
    print(json.dumps(summary))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    first = commands.add_parser('prepare')
    first.add_argument('source', type=Path)
    first.add_argument('output', type=Path)
    first.add_argument('--image-cli', type=Path, required=True)
    second = commands.add_parser('generate')
    second.add_argument('output', type=Path)
    second.add_argument('--config', type=Path, required=True)
    third = commands.add_parser('evaluate')
    third.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        output = args.output.resolve()
        if args.command == 'prepare':
            prepare(args.source.resolve(), output, args.image_cli.resolve())
        elif args.command == 'generate':
            generate(output, args.config.resolve())
        else:
            evaluate(output)
    except (OSError, ValueError, KeyError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())