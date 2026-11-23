#!/usr/bin/env python3
"""Generate native-alpha redraw candidates from the approved original only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE_HASH = '94d3b0166729ba3703a807a2a9e341480e7b9521f50041abeed998f7ec630148'
IMAGE_CLI = Path('/Users/wang/.agents/skills/chatgpt-image-gen/scripts/image_gen.py')
ICONS = ['energy-rocket','aim-target','income-bag','coins-icon','energy-effect-icon','aim-effect-icon','stamina-icon','settings-gear','stamina-add']
ROOT_IDS = ['settings-button','stamina-bar','coins-bar','logo-whole','theme-label','captain-whole','change-button','endless-button','level-button','energy-card','aim-card','income-card','banner-whole']


def save_json(path, value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def prepare(source, output):
    if hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_HASH:
        raise ValueError('Unexpected original source')
    if output.exists():
        raise FileExistsError('A run directory must be new')
    for folder in ['inputs','raw','assets','code','logs','review']:
        (output/folder).mkdir(parents=True)
    shutil.copy2(source,output/'source.png')
    for path in [Path(__file__),HERE/'build.py',HERE/'assemble_redraw.py',HERE/'viewer.html',HERE/'requirements.lock',IMAGE_CLI]:
        shutil.copy2(path,output/'code'/path.name)
    catalog=json.loads((ROOT/'experiments/home-element-gallery/catalog.json').read_text())
    save_json(output/'code/catalog.json',catalog)
    items={item['id']:item for item in catalog['items']}
    image=Image.open(source).convert('RGB')
    atlas=Image.new('RGB',(1536,1024),'white')
    cells=[]
    for n,name in enumerate(ICONS):
        x,y,w,h=items[name]['bbox']
        crop=image.crop((x-3,y-3,x+w+3,y+h+3))
        scale=min(270/crop.width,270/crop.height)
        crop=crop.resize((round(crop.width*scale),round(crop.height*scale)),Image.Resampling.LANCZOS)
        x0=(n%3)*512;y0=(n//3)*341
        atlas.paste(crop,(x0+(512-crop.width)//2,y0+(341-crop.height)//2))
        cells.append({'id':name,'rect':[x0,y0,512,341],'source_rect':items[name]['bbox']})
    atlas.save(output/'inputs/icons-reference.png')
    common='Use the attached original as the visual authority. Preserve the design, palette, lighting, object proportions and viewing angle. Redraw cleanly for a polished mobile game. Native transparent PNG with real alpha, not a painted checkerboard. No ground, backdrop, colored fringe, key color, text labels, frame or extra objects. Preserve intentional outlines and internal details. No new design or pose. '
    requests=prepare_individual_icons(output)
    for name,identifier,size in [('captain','captain-whole',(1024,1536)),('logo','logo-whole',(1536,1024))]:
        x,y,w,h=items[identifier]['bbox']
        crop=image.crop((x,y,x+w,y+h))
        scale=min((size[0]-96)/w,(size[1]-96)/h)
        crop=crop.resize((round(w*scale),round(h*scale)),Image.Resampling.LANCZOS)
        reference=Image.new('RGB',size,'white')
        reference.paste(crop,((size[0]-crop.width)//2,(size[1]-crop.height)//2))
        reference.save(output/'inputs'/f'{name}-reference.png')
        detail=('One Shiba Inu captain, full body including all paws and curled tail. Match the original stance, facial expression, cap, anchor emblem and blue neckerchief exactly. Remove all sky, grass, island and ground. Leave transparent space around ears, tail and paws.' if name=='captain' else 'One complete logo: exact yellow raised lettering "BRIDGE TAILS", with the wooden sign reading exactly "ISLAND HOP" and the two leaf clusters. Preserve the paw-shaped letter dots and dark navy outline. Exclude the green Chinese label beneath the logo. Reconstruct the small covered part of the wooden sign. No extra words. Leave transparent space around the full silhouette.')
        requests.append({'name':name,'size':f'{size[0]}x{size[1]}','transparent':True,'reference':f'{name}-reference.png','prompt':common+detail})
    background=Image.new('RGB',(1024,1536))
    scaled=image.resize((864,1536),Image.Resampling.LANCZOS)
    background.paste(scaled,(80,0))
    background.paste(scaled.crop((0,0,1,1536)).resize((80,1536)),(0,0))
    background.paste(scaled.crop((863,0,864,1536)).resize((80,1536)),(944,0))
    background.save(output/'inputs/background-reference.png')
    mask=Image.new('RGBA',background.size,(255,255,255,255));draw=ImageDraw.Draw(mask)
    removal=[]
    for name in ROOT_IDS:
        x,y,w,h=items[name]['bbox']
        box=[max(0,x-14),max(0,y-14),min(1080,x+w+14),min(1920,y+h+14)]
        removal.append(box)
        draw.rectangle((round(80+box[0]*.8),round(box[1]*.8),round(80+box[2]*.8),round(box[3]*.8)),fill=(255,255,255,0))
    mask.save(output/'inputs/background-mask.png')
    requests.append({'name':'background','size':'1024x1536','transparent':False,'reference':'background-reference.png','mask':'background-mask.png','prompt':'Repair the masked regions of this exact mobile-game screen to form its empty background. Erase all interface elements: counters, gear, logo, all lettering, green label, Shiba Inu dog, buttons, three cream upgrade cards, icons and bottom banner. Preserve the tropical island, palm tree, signpost, beach, ocean, dock, distant islands, sky, clouds, camera, colors and lighting. Reconstruct natural background behind the erased content. No animals, typography, buttons or interface anywhere. Upper area is sky; beneath the dog is island grass; beneath the bottom cards is the existing turquoise water. Keep the composition fixed. The left/right 80-pixel margins are padding; main scene is x=80..944. Opaque PNG.'})
    save_json(output/'inputs/requests.json',requests)
    save_json(output/'inputs/geometry.json',{'source_sha256':SOURCE_HASH,'canvas':[1080,1920],'icon_cells':cells,'background_frame':[80,0,864,1536],'background_removal':removal})
    return requests


def prepare_individual_icons(output):
    source = output/'source.png'
    if hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_HASH:
        raise ValueError('Unexpected original source')
    for folder in ['inputs/icons','raw/icons','logs/icons']:
        (output/folder).mkdir()
    catalog = json.loads((output/'code/catalog.json').read_text())
    items = {item['id']:item for item in catalog['items']}
    original = Image.open(source).convert('RGB')
    names = ['red-white-blue rocket and flame','red-white target and blue dart','gold dollar money bag','gold paw coin','silver lightning coin','silver clock coin','blue energy bolt','white settings gear with an open center hole','green plus sign']
    requests = []
    for identifier, description in zip(ICONS, names):
        x,y,w,h = items[identifier]['bbox']
        reference = original.crop((x,y,x+w,y+h))
        reference.thumbnail((700,700),Image.Resampling.LANCZOS)
        canvas = Image.new('RGB',(1024,1024),'white')
        factor = min(700/reference.width,700/reference.height)
        reference = reference.resize((round(reference.width*factor),round(reference.height*factor)),Image.Resampling.LANCZOS)
        canvas.paste(reference,((1024-reference.width)//2,(1024-reference.height)//2))
        filename = f'icons/{identifier}.png'
        canvas.save(output/'inputs'/filename)
        prompt = f'Recreate only this one {description} as a production game sprite. Match the attached original exactly: shape, orientation, perspective, colors, thick outline, bevel and highlights. Remove the surrounding UI card or button and any other objects. Center the full sprite with empty margins. Output a PNG with a real transparent alpha channel: all empty pixels must have alpha zero. Do not draw a background, white rectangle, gray texture, checkerboard or transparency visualization. No ground, cast shadow, caption, watermark or new details. Preserve the original silhouette and proportions. The hole in a gear is also alpha zero.'
        requests.append({'name':'icons/'+identifier,'size':'1024x1024','transparent':True,'reference':filename,'prompt':prompt})
    save_json(output/'inputs/individual-icon-requests.json',requests)
    shutil.copy2(Path(__file__),output/'code/regenerate-individual.py')
    return requests


def generate(output, requests):
    def run(request):
        destination=output/'raw'/f'{request["name"]}.png'
        if destination.exists():
            raise FileExistsError(f'Preserve the existing result before retrying: {destination}')
        command=[sys.executable,str(IMAGE_CLI),'--edit',str(output/'inputs'/request['reference']),'--prompt',request['prompt'],'--size',request['size'],'--quality','high','--output',str(destination)]
        if request['transparent']:
            command.append('--transparent')
        if request.get('mask'):
            command.extend(['--mask',str(output/'inputs'/request['mask'])])
        try:
            result=subprocess.run(command,capture_output=True,text=True,timeout=300)
            log=result.stdout+'\n'+result.stderr
            code=result.returncode
        except subprocess.TimeoutExpired as error:
            log=str(error);code=124
        (output/'logs'/f'{request["name"]}.txt').write_text(log)
        return {'name':request['name'],'exit_code':code,'output_exists':destination.exists()}
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(run,requests))
    report=output/'generation-report.json'
    previous=json.loads(report.read_text()) if report.exists() else []
    save_json(report,previous+results)
    print(json.dumps(results,ensure_ascii=False))
    if any(item['exit_code'] != 0 for item in results):
        raise RuntimeError('Generation or native-alpha validation failed; inspect saved originals before retrying')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--individual-icons',action='store_true')
    args=parser.parse_args()
    if args.individual_icons and hashlib.sha256(args.source.read_bytes()).hexdigest()!=SOURCE_HASH:
        raise ValueError('Unexpected original source')
    requests=prepare_individual_icons(args.output) if args.individual_icons else prepare(args.source,args.output)
    generate(args.output,requests)
