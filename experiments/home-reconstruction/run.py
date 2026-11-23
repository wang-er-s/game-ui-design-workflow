#!/usr/bin/env python3
"""Rebuild the approved home page from source groups and a freshly repaired background."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE / 'scripts' if (HERE / 'scripts').is_dir() else HERE.parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from reconstruction_review import boundary_matched_composite, locked_composite, review_images, save_review  # noqa: E402


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def layer_mask(size: tuple[int, int], layer: dict) -> Image.Image:
    x, y, width, height = layer['bbox']
    if not all(isinstance(v, int) for v in layer['bbox']) or min(x, y) < 0 or min(width, height) < 1:
        raise ValueError('invalid layer bounds')
    if x + width > size[0] or y + height > size[1]:
        raise ValueError('layer outside source image')
    mask = Image.new('L', size)
    draw = ImageDraw.Draw(mask)
    for sx, sy, sw, sh, radius in layer.get('shapes', [[x, y, width, height, layer.get('radius', 0)]]):
        if not all(isinstance(v, int) for v in (sx, sy, sw, sh, radius)) or radius < 0 or min(sw, sh) < 1:
            raise ValueError('invalid mask shape')
        if sx < x or sy < y or sx + sw > x + width or sy + sh > y + height:
            raise ValueError('mask shape outside layer bounds')
        draw.rounded_rectangle((sx, sy, sx + sw - 1, sy + sh - 1), radius=radius, fill=255)
    return mask


def frozen(output: Path, runtime: bool = True) -> dict:
    manifest = json.loads((output / 'manifest.json').read_text())
    for relative, expected in manifest['frozen_files'].items():
        path = (output / relative).resolve()
        if not path.is_relative_to(output) or digest(path) != expected:
            raise ValueError(f'frozen input changed: {relative}; create a new run')
    if runtime:
        if Path(__file__).resolve() != output / 'code/run.py' or Path(sys.prefix).resolve() != output / '.venv':
            raise ValueError('use this run\'s frozen code and dedicated .venv')
        if platform.python_version() != manifest['python_version']:
            raise ValueError('Python version changed')
        for package, version in manifest['dependencies'].items():
            if importlib.metadata.version(package) != version:
                raise ValueError(f'{package} version changed')
    return manifest


def prepare(source_path: Path, output: Path, image_cli: Path) -> None:
    case = json.loads((HERE / 'case.json').read_text())
    if digest(source_path) != case['source_sha256'] or not image_cli.is_file():
        raise ValueError('original source or image CLI does not match requirements')
    source = Image.open(source_path).convert('RGBA')
    if list(source.size) != case['size'] or source.getchannel('A').getextrema() != (255, 255):
        raise ValueError('expected the opaque 1080x1920 approved screenshot')
    identifiers = [layer['id'] for layer in case['layers']]
    if len(set(identifiers)) != len(identifiers) or any(not re.fullmatch(r'[a-z][a-z0-9-]*', name) for name in identifiers):
        raise ValueError('layer IDs must be unique safe file names')
    masks = [(layer, layer_mask(source.size, layer)) for layer in case['layers']]
    output.mkdir(parents=True, exist_ok=False)
    (output / 'code/scripts').mkdir(parents=True)
    (output / 'masks').mkdir()
    for name in ('run.py', 'case.json', 'viewer.html'):
        shutil.copyfile(HERE / name, output / 'code' / name)
    lock = HERE / 'requirements.lock'
    if not lock.exists():
        lock = HERE.parent / 'reconstruction-fidelity/requirements.lock'
    shutil.copyfile(lock, output / 'code/requirements.lock')
    shutil.copyfile(SCRIPTS / 'reconstruction_review.py', output / 'code/scripts/reconstruction_review.py')
    shutil.copyfile(image_cli, output / 'code/image_gen.py')
    shutil.copyfile(source_path, output / 'source.png')
    union = Image.new('L', source.size)
    for layer, mask in masks:
        mask.save(output / 'masks' / f"{layer['id']}.png")
        union = ImageChops.lighter(union, mask)
    native_mask = Image.new('RGBA', source.size)
    native_mask.putalpha(ImageChops.invert(union))
    native_mask.save(output / 'native-mask.png')
    for tile in case['tiles']:
        name = tile['id']
        source.crop(tile['crop']).resize((1024, 1024), Image.Resampling.LANCZOS).save(output / f'{name}-input.png')
        native_mask.crop(tile['crop']).resize((1024, 1024), Image.Resampling.NEAREST).save(output / f'{name}-mask.png')
        (output / f'{name}-prompt.txt').write_text(case['prompts'][name] + '\n')
    dependencies = dict(line.split('==') for line in lock.read_text().splitlines() if line)
    for package, version in dependencies.items():
        if importlib.metadata.version(package) != version:
            raise ValueError(f'prepare requires pinned {package}=={version}; use the bootstrap environment')
    write_json(output / 'manifest.json', {
        'source_sha256': digest(source_path), 'python_version': platform.python_version(), 'dependencies': dependencies,
        'policy': 'Original-only inputs; one request per tile; no retries, prior generated assets, or output overwrites.',
        'frozen_files': {str(p.relative_to(output)): digest(p) for p in sorted(output.rglob('*')) if p.is_file()},
    })
    frozen(output, runtime=False)
    print(json.dumps({'prepared': str(output), 'foreground_groups': len(masks)}))


def generate(output: Path, config: Path) -> None:
    manifest = frozen(output)
    case = json.loads((output / 'code/case.json').read_text())
    cfg = json.loads(config.read_text())
    provider = cfg['providers'][cfg['provider']]
    endpoint = urlsplit(provider['baseUrl'])
    if endpoint.scheme != 'https' or not endpoint.hostname or not provider.get('apiKey') or not provider.get('model'):
        raise ValueError('configured image provider must include HTTPS endpoint, model and credentials')
    raw = output / 'raw'
    raw.mkdir(exist_ok=False)
    record = {'status': 'running', 'provider': cfg['provider'], 'model': provider['model'],
              'endpoint': f'{endpoint.scheme}://{endpoint.hostname}{endpoint.path}', 'seed': None,
              'environment': {'python': platform.python_version(), 'virtualenv': sys.prefix,
                              'platform': platform.platform(), 'dependencies': manifest['dependencies']}, 'requests': []}
    env = {key: value for key, value in os.environ.items() if not key.startswith('CHATGPT_IMAGE_')}
    env['PYTHONNOUSERSITE'] = '1'
    for tile in case['tiles']:
        name = tile['id']
        argv = [sys.executable, str(output / 'code/image_gen.py'), '--config', str(config),
                '--backend', case['generation']['backend'], '--edit', str(output / f'{name}-input.png'),
                '--mask', str(output / f'{name}-mask.png'), '--prompt', case['prompts'][name],
                '--size', case['generation']['size'], '--quality', case['generation']['quality'],
                '--n', str(case['generation']['n']), '--output', str(raw / f'{name}.png')]
        request = {'tile': name, 'argv': argv, 'input_sha256': digest(output / f'{name}-input.png')}
        record['requests'].append(request)
        write_json(output / 'generation.json', record)
        start = time.monotonic()
        try:
            result = subprocess.run(argv, cwd=output, env=env, capture_output=True, text=True, timeout=300)
            (raw / f'{name}.log').write_text(result.stdout + result.stderr)
            request.update({'exit_code': result.returncode, 'elapsed_seconds': round(time.monotonic() - start, 2)})
            if result.returncode != 0 or not (raw / f'{name}.png').is_file():
                raise ValueError(f'{name} request failed; preserved raw evidence; no retry')
            request['output_sha256'] = digest(raw / f'{name}.png')
            image = Image.open(raw / f'{name}.png').convert('RGBA')
            if image.size != (1024, 1024) or image.getchannel('A').getextrema() != (255, 255):
                raise ValueError(f'{name} returned unexpected dimensions or transparency')
        except (subprocess.TimeoutExpired, ValueError) as error:
            record['status'] = 'failed'
            request['error'] = str(error)
            write_json(output / 'generation.json', record)
            raise ValueError(f'{name} failed; create a new run after inspection') from error
        write_json(output / 'generation.json', record)
    record['status'] = 'completed'
    write_json(output / 'generation.json', record)
    frozen(output)
    print(json.dumps({'generated': str(raw), 'requests': len(record['requests'])}))


def match_background(source: Image.Image, generated: Image.Image, layers: list[dict]) -> Image.Image:
    """Match coarse boundary color while retaining the generated interior detail."""
    result = source.copy()
    for layer in layers:
        x, y, width, height = layer['bbox']
        bounds = (x, y, x + width, y + height)
        patch = generated.crop(bounds)
        coarse_size = (max(2, round(width * min(1, 48 / max(width, height)))),
                       max(2, round(height * min(1, 48 / max(width, height)))))
        coarse = patch.resize(coarse_size, Image.Resampling.BOX)
        original = source.crop(bounds)
        reference = original.resize(coarse_size, Image.Resampling.BOX)
        # Sample native borders directly so downsampling cannot mix foreground colors into the correction.
        for cx in range(coarse_size[0]):
            px = round(cx * (width - 1) / (coarse_size[0] - 1))
            for cy, py in ((0, 0), (coarse_size[1] - 1, height - 1)):
                reference.putpixel((cx, cy), original.getpixel((px, py)))
                coarse.putpixel((cx, cy), patch.getpixel((px, py)))
        for cy in range(coarse_size[1]):
            py = round(cy * (height - 1) / (coarse_size[1] - 1))
            for cx, px in ((0, 0), (coarse_size[0] - 1, width - 1)):
                reference.putpixel((cx, cy), original.getpixel((px, py)))
                coarse.putpixel((cx, cy), patch.getpixel((px, py)))
        border = (0, 0, 0, 255)
        matched = boundary_matched_composite(
            ImageOps.expand(reference, 1, border), ImageOps.expand(coarse, 1, border),
            ImageOps.expand(Image.new('RGBA', coarse_size), 1, border)
        ).crop((1, 1, coarse_size[0] + 1, coarse_size[1] + 1))
        channels = []
        for channel in ('R', 'G', 'B'):
            correction = Image.new('F', coarse_size)
            correction.putdata([a - b for a, b in zip(matched.getchannel(channel).tobytes(), coarse.getchannel(channel).tobytes())])
            field = correction.resize(patch.size, Image.Resampling.BILINEAR)
            values = (max(0, min(255, round(value + delta)))
                      for value, delta in zip(patch.getchannel(channel).tobytes(), field.get_flattened_data()))
            channels.append(Image.frombytes('L', patch.size, bytes(values)))
        corrected = Image.merge('RGB', channels).convert('RGBA')
        mask = layer_mask(source.size, layer).crop(bounds)
        # shortcut: coarse color correction plus a narrow edge guard; moving assets need reviewed clean mattes.
        blend = ImageChops.multiply(mask, mask.filter(ImageFilter.MinFilter(9)).filter(ImageFilter.GaussianBlur(2)))
        result.paste(corrected, (x, y), blend)
    return result


def assemble(output: Path) -> None:
    frozen(output)
    case = json.loads((output / 'code/case.json').read_text())
    generation = json.loads((output / 'generation.json').read_text())
    if generation['status'] != 'completed' or len(generation['requests']) != len(case['tiles']):
        raise ValueError('this run has not completed fresh generation')
    for request in generation['requests']:
        if digest(output / 'raw' / f"{request['tile']}.png") != request['output_sha256']:
            raise ValueError('raw output changed; refusing derived evidence')
    source = Image.open(output / 'source.png').convert('RGBA')
    native_mask = Image.open(output / 'native-mask.png').convert('RGBA')
    background = source.copy()
    for tile in case['tiles']:
        cx, cy, cr, cb = tile['crop']
        ax, ay, ar, ab = tile['apply']
        raw = Image.open(output / 'raw' / f"{tile['id']}.png").convert('RGBA')
        if raw.size != (1024, 1024):
            raise ValueError('unexpected API dimensions')
        mapped = raw.resize((cr - cx, cb - cy), Image.Resampling.LANCZOS)
        background.paste(mapped.crop((ax - cx, ay - cy, ar - cx, ab - cy)), (ax, ay))
    background = locked_composite(source, match_background(source, background, case['layers']), native_mask)
    assets = output / 'assets'
    assets.mkdir(exist_ok=False)
    background.save(assets / 'background.png')
    rendered = background.copy()
    layers = []
    for layer in case['layers']:
        x, y, width, height = layer['bbox']
        bounds = (x, y, x + width, y + height)
        sprite = source.crop(bounds)
        sprite.putalpha(Image.open(output / 'masks' / f"{layer['id']}.png").crop(bounds))
        sprite.save(assets / f"{layer['id']}.png")
        rendered.alpha_composite(sprite, (x, y))
        layers.append({'id': layer['id'], 'label': layer['label'], 'bbox': layer['bbox'],
                       'src': f"assets/{layer['id']}.png", 'sha256': digest(assets / f"{layer['id']}.png"),
                       'source_regions': layer['source_regions'], 'portable_alpha': False})
    rendered.save(output / 'reconstructed.png')
    report = save_review(output / 'source.png', output / 'reconstructed.png', output / 'review')
    background_report = review_images(source, background, native_mask)
    write_json(output / 'background-review.json', background_report)
    if report['metrics']['changed_pixels'] != 0 or background_report['metrics']['protected_changed_pixels'] != 0:
        raise ValueError('source preservation failed; inspect this run without overwriting it')
    layout = {'size': list(source.size), 'background': 'assets/background.png', 'layers': layers,
              'source_sha256': digest(output / 'source.png'), 'reconstructed_sha256': digest(output / 'reconstructed.png'),
              'background_sha256': digest(assets / 'background.png'), 'policy': case['policy']}
    write_json(output / 'layout.json', layout)
    payload = json.dumps(layout, ensure_ascii=False).replace('<', '\\u003c')
    (output / 'index.html').write_text((output / 'code/viewer.html').read_text().replace('__LAYOUT_JSON__', payload))
    write_json(output / 'summary.json', {'foreground_groups': len(layers), 'rendered_layers': len(layers) + 1,
        'whole_page_changed_pixels': report['metrics']['changed_pixels'],
        'background_protected_changed_pixels': background_report['metrics']['protected_changed_pixels'],
        'background_changed_pixels': background_report['metrics']['changed_pixels'],
        'visual_status': 'pending', 'release_status': 'pending-visual-review',
        'limitations': ['Fixed-position raster groups; original text remains baked in.',
                        'Hidden background is generated, not recoverable ground truth.',
                        'No runtime gameplay or general-purpose clean alpha assets.']})
    frozen(output)
    print(json.dumps({'assembled': str(output / 'reconstructed.png'), 'layers': len(layers) + 1,
                      'changed_pixels': report['metrics']['changed_pixels']}))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('prepare')
    p.add_argument('source', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--image-cli', type=Path, required=True)
    for name in ('generate', 'assemble'):
        p = commands.add_parser(name)
        p.add_argument('output', type=Path)
        if name == 'generate':
            p.add_argument('--config', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == 'prepare':
            prepare(args.source.resolve(), args.output.resolve(), args.image_cli.resolve())
        elif args.command == 'generate':
            generate(args.output.resolve(), args.config.resolve())
        else:
            assemble(args.output.resolve())
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
