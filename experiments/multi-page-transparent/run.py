#!/usr/bin/env python3
"""Original-only transparent screen experiments; text is excluded from graphics metrics."""
import argparse
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHARED = HERE.parent / 'transparent-reconstruction'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DRAW = load('transparent_draw', SHARED / 'assemble_redraw.py')
GEN = load('transparent_generate', SHARED / 'regenerate.py')
DRAW.PALETTES['brown'] = ('#c59372', '#af7955', '#925b38', '#78462b')


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(screens):
    page_ids = set()
    for screen in screens:
        if screen['id'] in page_ids or not re.fullmatch(r'[a-z0-9-]+', screen['id']):
            raise ValueError('Invalid or duplicate page ID')
        page_ids.add(screen['id'])
        ids = set()
        for layer in screen['layers']:
            if layer['id'] in ids or not re.fullmatch(r'[a-z0-9-]+', layer['id']):
                raise ValueError('Invalid or duplicate layer ID')
            ids.add(layer['id'])
            if layer['kind'] not in ['native', 'plate', 'progress']:
                raise ValueError('Unsupported graphic layer')
        rects = screen['removal'] + [t['rect'] for t in screen['texts']]
        rects += [a['body'] for a in screen['layers']]
        rects += [a['crop'] for a in screen['layers'] if a['kind'] == 'native']
        for x, y, w, h in rects:
            if min(x, y) < 0 or min(w, h) <= 0 or x + w > 1080 or y + h > 1920:
                raise ValueError(f'Invalid rectangle on {screen["id"]}: {[x,y,w,h]}')


def rectangles(size, boxes, padding=0):
    result = Image.new('L', size)
    draw = ImageDraw.Draw(result)
    for x, y, w, h in boxes:
        draw.rectangle((max(0, x-padding), max(0, y-padding),
                        min(size[0]-1, x+w-1+padding), min(size[1]-1, y+h-1+padding)), fill=255)
    return result


def prepare(run, config):
    screens = json.loads(config.read_text())
    validate(screens)
    if run.exists():
        raise FileExistsError('Use a new output directory; prior runs must be preserved')
    for name in ['inputs', 'raw', 'logs', 'pages', 'review', 'code/multi-page-transparent', 'code/transparent-reconstruction']:
        (run / name).mkdir(parents=True)
    for path in [Path(__file__), config, HERE/'viewer.html']:
        shutil.copy2(path, run/'code/multi-page-transparent'/path.name)
    for name in ['assemble_redraw.py', 'build.py', 'regenerate.py', 'requirements.lock']:
        shutil.copy2(SHARED/name, run/'code/transparent-reconstruction'/name)
    shutil.copy2(GEN.IMAGE_CLI, run/'code/image_gen.py')
    requests = []
    for screen in screens:
        page_id = screen['id']
        for folder in ['inputs', 'raw', 'logs']:
            (run/folder/page_id).mkdir()
        original = ROOT/screen['source']
        with Image.open(original) as image:
            if image.size != (1080, 1920):
                raise ValueError('Annotations require a 1080 x 1920 original')
            source = image.convert('RGB')
        shutil.copy2(original, run/'inputs'/page_id/'source.png')
        screen['source_sha256'] = sha(original)
        for layer in screen['layers']:
            if layer['kind'] != 'native':
                continue
            x, y, w, h = layer['crop']
            crop = source.crop((x, y, x+w, y+h))
            size = tuple(map(int, layer.get('size', '1024x1024').split('x')))
            factor = min(size[0]*0.74/w, size[1]*0.74/h)
            crop = crop.resize((round(w*factor), round(h*factor)), Image.Resampling.LANCZOS)
            reference = Image.new('RGB', size, 'white')
            reference.paste(crop, ((size[0]-crop.width)//2, (size[1]-crop.height)//2))
            name = f'{page_id}/{layer["id"]}'
            reference.save(run/'inputs'/f'{name}.png')
            prompt = ('Recreate ONLY this precise game artwork from the attached ORIGINAL reference: '
                      + layer['detail'] + '. Preserve the original shape, proportions, pose, perspective, palette, '
                      'exposure, bevels and intentional outlines. No redesign. Output one complete isolated sprite '
                      'with genuine RGBA transparency. Keep generous transparent margins on all four sides. '
                      'Do not draw a white rectangle, checkerboard, key color, background, caption, words or numbers. '
                      'Do not include surrounding scene pixels. Retain alpha antialiasing and intentional subtle shadow. '
                      'Any intentional hole inside the sprite is transparent. Graphical plus and X control symbols are allowed.')
            requests.append({'name': name, 'reference': f'{name}.png', 'size': f'{size[0]}x{size[1]}',
                             'transparent': True, 'prompt': prompt})
        scaled = source.resize((864, 1536), Image.Resampling.LANCZOS)
        reference = Image.new('RGB', (1024, 1536))
        reference.paste(scaled, (80, 0))
        reference.paste(scaled.crop((0,0,1,1536)).resize((80,1536)), (0,0))
        reference.paste(scaled.crop((863,0,864,1536)).resize((80,1536)), (944,0))
        reference.save(run/'inputs'/page_id/'background.png')
        mask = Image.new('RGBA', reference.size, (255,255,255,255))
        draw = ImageDraw.Draw(mask)
        for x,y,w,h in screen['removal']:
            draw.rectangle((round(80+x*.8), round(y*.8), round(80+(x+w)*.8), round((y+h)*.8)), fill=(255,255,255,0))
        mask.save(run/'inputs'/page_id/'background-mask.png')
        requests.append({'name': f'{page_id}/background', 'reference': f'{page_id}/background.png',
                         'mask': f'{page_id}/background-mask.png', 'size': '1024x1536', 'transparent': False,
                         'prompt': 'Repair only masked areas into the empty underlying scene. Remove all HUD, panels, '
                         'buttons, bars, banner, labels and lettering in those regions, including title word art. '
                         +screen['scene']+' Match surrounding texture, composition and lighting exactly. No new UI or text. '
                         'The original scene is x=80..944; outer columns are padding. Opaque PNG.'})
    save_json(run/'screens.json', screens)
    save_json(run/'inputs/requests.json', requests)
    save_json(run/'environment.json', {'python': sys.executable, 'prefix': sys.prefix,
              'source_policy': 'Only these three frozen originals and source-derived references; no previous generated assets',
              'text_policy': 'Native canvas text only, off by default; text regions excluded from graphics metrics',
              'code_sha256': {str(p.relative_to(run/'code')): sha(p) for p in (run/'code').rglob('*') if p.is_file()}})
    print(json.dumps({'prepared': str(run), 'pages': len(screens), 'requests': len(requests)}))


def progress_sprite(width, height):
    pad = 4
    mask = Image.new('L', ((width+pad*2)*4, (height+pad*2)*4))
    ImageDraw.Draw(mask).rounded_rectangle((pad*4,pad*4,(width+pad)*4,(height+pad)*4), radius=height*2, fill=255)
    mask = mask.resize((width+pad*2,height+pad*2), Image.Resampling.LANCZOS)
    yy,xx = np.mgrid[:height+pad*2,:width+pad*2]
    t = np.clip((xx-pad)/max(width-1,1),0,1)[...,None]
    rgb = np.array([0,145,255])*(1-t)+np.array([90,222,100])*t
    rgb += np.clip(1-(yy-pad)/max(height*.4,1),0,1)[...,None]*32
    sprite = Image.fromarray(np.uint8(np.clip(rgb,0,255))).convert('RGBA')
    sprite.putalpha(mask)
    return sprite, [-pad,-pad]


def metrics(source, rendered, text_mask, graphics_mask):
    diff = np.abs(np.asarray(source.convert('RGB'),dtype=np.int16)-np.asarray(rendered.convert('RGB'),dtype=np.int16))
    excluded = np.asarray(text_mask)>0
    roi = (np.asarray(graphics_mask)>0) & ~excluded
    if not roi.any() or excluded.all():
        raise ValueError('No graphic pixels remain for evaluation')
    mean = float(diff[roi].mean())
    return {'graphics_mae': mean, 'graphics_mae_percent': mean/255*100,
            'graphics_pixels': int(roi.sum()), 'text_excluded_pixels': int(excluded.sum()),
            'full_frame_excluding_text_mae': float(diff[~excluded].mean()),
            'metric_definition': 'RGB mean absolute error over graphic component regions only, with text regions excluded; not perceptual similarity'}


def generation_sources(run):
    generation = json.loads((run/'generation-report.json').read_text())
    expected = {item['name'] for item in json.loads((run/'inputs/requests.json').read_text())}
    if len(generation) != len(expected) or {item['name'] for item in generation} != expected:
        raise ValueError('Incomplete or duplicate generation report')
    approval_path = run/'review/accepted-generation-exceptions.json'
    approved = {item['name']:item for item in json.loads(approval_path.read_text())} if approval_path.exists() else {}
    paths, recovered = {}, []
    for item in generation:
        name = item['name']; raw = run/'raw'/f'{name}.png'
        if not raw.is_file():
            raise ValueError('Missing API output: '+name)
        if item['exit_code'] != 0:
            approval = approved.get(name)
            if not approval or approval['sha256'] != sha(raw):
                raise ValueError('Unreviewed API validation failure: '+name)
            if approval.get('retry_run'):
                retry = Path(approval['retry_run'])
                replacement = retry/'raw'/f'{name}.png'
                report = json.loads((retry/'generation-report.json').read_text())
                metadata = json.loads((retry/'environment.json').read_text())
                if not any(row['name']==name and row['exit_code']==0 for row in report):
                    raise ValueError('Replacement API validation failed: '+name)
                if sha(replacement)!=approval['replacement_sha256'] or metadata['source_sha256']!=sha(run/'inputs'/name.split('/')[0]/'source.png'):
                    raise ValueError('Replacement provenance mismatch: '+name)
                raw = replacement; recovered.append(name)
        paths[name] = raw
    return paths, recovered


def assemble(run):
    if (run/'summary.json').exists() or any((run/'pages').glob('*/manifest.json')):
        raise FileExistsError('Do not overwrite a previously assembled experiment')
    screens = json.loads((run/'screens.json').read_text())
    native_paths, recovered = generation_sources(run)
    prepared = []
    for screen in screens:
        source_path = run/'inputs'/screen['id']/'source.png'
        if sha(source_path) != screen['source_sha256']:
            raise ValueError('Frozen original changed')
        source = Image.open(source_path).convert('RGB')
        raw_bg = Image.open(native_paths[f'{screen["id"]}/background']).convert('RGB')
        if raw_bg.size != (1024,1536):
            raise ValueError('Background geometry changed; do not silently resize')
        repaired = raw_bg.crop((80,0,944,1536)).resize(source.size, Image.Resampling.LANCZOS)
        mask = rectangles(source.size, screen['removal'])
        ImageDraw.Draw(mask).rectangle((0,0,1079,1919),outline=0,width=1)
        background = DRAW.blend_background(source, repaired, mask)
        layers = []
        for item in screen['layers']:
            x,y,w,h = item['body']
            if item['kind'] == 'native':
                native_path = native_paths[f'{screen["id"]}/{item["id"]}']
                with Image.open(native_path) as image:
                    if image.mode != 'RGBA':
                        raise ValueError('Expected true RGBA: '+item['id'])
                    native = image.copy()
                alpha = np.asarray(native.getchannel('A'))
                if alpha.min()!=0 or alpha.max()<200:
                    raise ValueError('Invalid alpha: '+item['id'])
                if any((edge>8).any() for edge in [alpha[:3],alpha[-3:],alpha[:,:3],alpha[:,-3:]]):
                    raise ValueError('Visible native artwork clipped by canvas: '+item['id'])
                sprite,position,registration = DRAW.fit_sprite(native, item['body'])
                registration['native_sha256'] = sha(native_path)
                registration['native_source'] = str(native_path)
                registration['native_size'] = list(native.size)
            else:
                sprite,offset = (DRAW.plate(w,h,item['tone'],item['radius']) if item['kind']=='plate' else progress_sprite(w,h))
                if item.get('brightness',1)!=1:
                    rgba = np.array(sprite)
                    rgba[:,:,:3] = np.uint8(rgba[:,:,:3]*item['brightness'])
                    sprite = Image.fromarray(rgba)
                position = [x+offset[0],y+offset[1]]
                registration = {'method': 'procedural transparent graphic'}
            bx0,by0,bx1,by1 = DRAW.bounds(sprite.getchannel('A'),200)
            actual = [position[0]+bx0,position[1]+by0,bx1-bx0,by1-by0]
            registration['source_body'] = item['body']
            registration['rendered_body'] = actual
            registration['body_size_error_px'] = [actual[2]-w,actual[3]-h]
            registration['body_center_error_px'] = [actual[0]+actual[2]/2-x-w/2,actual[1]+actual[3]/2-y-h/2]
            layers.append({**item, 'position':position, 'size':list(sprite.size), 'registration':registration, '_image':sprite})
        rendered = background.convert('RGBA')
        for layer in layers:
            rendered.alpha_composite(layer['_image'], tuple(layer['position']))
        text_mask = rectangles(source.size, [t['rect'] for t in screen['texts']], padding=10)
        graphics_mask = rectangles(source.size, [a['body'] for a in screen['layers']], padding=14)
        report = metrics(source,rendered,text_mask,graphics_mask)
        report.update({'layer_count':len(layers),'text_region_count':len(screen['texts']),
                       'foreground_copied_from_source':False,'text_png_count':0,
                       'background_protected_pixels_changed':int(np.any(np.asarray(source)!=np.asarray(background),axis=2)[np.asarray(mask)==0].sum()),
                       'recovered_requests':[name for name in recovered if name.startswith(screen['id']+'/')],
                       'assembly_code_sha256':sha(Path(__file__)), 'visual_review':'pending'})
        prepared.append((screen,source,background,rendered,layers,text_mask,graphics_mask,report))
    payload = []
    for screen,source,background,rendered,layers,text_mask,graphics_mask,report in prepared:
        page = run/'pages'/screen['id']
        (page/'assets').mkdir(parents=True)
        (page/'review').mkdir()
        source.save(page/'source.png'); background.save(page/'assets/background.png')
        rendered.save(page/'reconstructed-graphics.png')
        text_mask.save(page/'review/text-exclusion-mask.png');graphics_mask.save(page/'review/graphics-evaluation-mask.png')
        comparison = Image.new('RGB',(2160,1920));comparison.paste(source,(0,0));comparison.paste(rendered.convert('RGB'),(1080,0))
        comparison.save(page/'review/comparison.jpg',quality=92)
        annotated = source.convert('RGBA');overlay = Image.new('RGBA',source.size)
        draw=ImageDraw.Draw(overlay)
        for text in screen['texts']:
            x,y,w,h=text['rect'];draw.rectangle((x-10,y-10,x+w+9,y+h+9),fill=(255,0,120,65),outline=(255,0,120,255),width=3)
        annotated.alpha_composite(overlay);annotated.save(page/'review/text-regions.png')
        exported=[]
        for layer in layers:
            sprite=layer.pop('_image');path=page/'assets'/f'{layer["id"]}.png';sprite.save(path)
            exported.append({**layer,'src':f'assets/{path.name}','sha256':sha(path),'alpha_range':list(sprite.getchannel('A').getextrema())})
        manifest={'id':screen['id'],'title':screen['title'],'canvas':[1080,1920],'source_sha256':screen['source_sha256'],
                  'background':'assets/background.png','layers':exported,'texts':screen['texts'],
                  'text_exclusion_padding':10,'graphics_evaluation_padding':14}
        save_json(page/'manifest.json',manifest);save_json(page/'report.json',report)
        encoded=lambda p:'data:image/png;base64,'+base64.b64encode(p.read_bytes()).decode()
        payload.append({**manifest,'report':report,'sourceData':encoded(page/'source.png'),
                        'backgroundData':encoded(page/'assets/background.png'),
                        'layers':[{**layer,'data':encoded(page/layer['src'])} for layer in exported]})
    save_json(run/'summary.json',[{'id':item['id'],'title':item['title'],**item['report']} for item in payload])
    encoded=json.dumps(payload,ensure_ascii=False).replace('<','\\u003c')
    (run/'index.html').write_text((HERE/'viewer.html').read_text().replace('__PAGES__',encoded))
    print(json.dumps([{'id':item['id'],'layers':len(item['layers']),'graphics_mae_percent':item['report']['graphics_mae_percent']} for item in payload]))


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('stage', choices=['prepare','generate','assemble'])
    parser.add_argument('run',type=Path)
    parser.add_argument('--config',type=Path,default=HERE/'screens.json')
    args=parser.parse_args()
    if args.stage=='prepare': prepare(args.run,args.config)
    elif args.stage=='generate': GEN.generate(args.run,json.loads((args.run/'inputs/requests.json').read_text()))
    else: assemble(args.run)
