#!/usr/bin/env python3
"""Assemble native transparent redraws using visible-body geometry, not crop size."""
import argparse
import base64
import importlib.util
import json
from pathlib import Path
import shutil

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE=Path(__file__).resolve().parent
SPEC=importlib.util.spec_from_file_location('baseline',HERE/'build.py')
BASE=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BASE)

PLATES={
 'settings-button':([42,29,130,123],'blue',33),
 'stamina-bar':([223,40,347,97],'cream',45),
 'coins-bar':([622,40,360,97],'cream',45),
 'theme-label':([368,368,345,91],'green',40),
 'change-button':([375,962,332,105],'blue',43),
 'endless-button':([42,1092,495,157],'orange',48),
 'level-button':([564,1092,476,157],'lime',48),
 'energy-card':([28,1280,327,429],'cream',42),
 'aim-card':([378,1280,327,429],'cream',42),
 'income-card':([727,1280,327,429],'cream',42),
 'energy-buy':([58,1606,266,78],'blue',34),
 'aim-buy':([408,1606,266,78],'blue',34),
 'income-buy':([757,1606,266,78],'blue',34),
 'banner-whole':([28,1734,1026,162],'cream',43),
}
TEXT={
 'stamina-value':'5/5','coins-value':'1250','theme-text':'绿野群岛',
 'change-text':'更换','endless-text':'无尽模式','level-text':'Level 2','banner-text':'Banner',
 'energy-title':'初始能量','aim-title':'敏锐感知','income-title':'招财领导',
}
for prefix in ['energy','aim','income']:
 TEXT[prefix+'-level']='Lv.2'
 TEXT[prefix+'-effect-value']='+1' if prefix=='energy' else '+5%'
 TEXT[prefix+'-price-value']='200'
PALETTES={
 'blue':('#00caff','#009cf0','#0074cb','#006cac'),
 'cream':('#fff9e4','#fff1d0','#ffe2ac','#d9b375'),
 'orange':('#ffd600','#ffb500','#ff9800','#d78c12'),
 'lime':('#a5ed00','#7cce00','#4ead00','#579823'),
 'green':('#49bc21','#2ba709','#278908','#27752a'),
}


def color(value):
 return np.array(tuple(bytes.fromhex(value.lstrip('#'))),dtype=float)


def plate(width,height,tone,radius):
 scale=4;pad=14
 size=((width+pad*2)*scale,(height+pad*2)*scale)
 x0=y0=pad*scale;x1=(pad+width)*scale;y1=(pad+height)*scale
 mask=Image.new('L',size);draw=ImageDraw.Draw(mask)
 draw.rounded_rectangle((x0,y0,x1,y1),radius=radius*scale,fill=255)
 shadow=Image.new('L',size);shadow.paste(mask,(0,4*scale))
 shadow=shadow.filter(ImageFilter.GaussianBlur(2.8*scale)).point(lambda value:round(value*.28))
 canvas=Image.new('RGBA',size,(12,76,86,0));canvas.putalpha(shadow)
 top,middle,bottom,edge=PALETTES[tone]
 rim=Image.new('RGBA',size,edge);rim.putalpha(mask);canvas.alpha_composite(rim)
 inner=Image.new('L',size);inside=ImageDraw.Draw(inner)
 inside.rounded_rectangle((x0+2*scale,y0+2*scale,x1-2*scale,y1-5*scale),radius=max(2,radius-2)*scale,fill=255)
 yy,xx=np.mgrid[:size[1],:size[0]]
 t=np.clip((yy-y0)/max(1,height*scale),0,1)
 first=np.clip(t/.48,0,1)[...,None];second=np.clip((t-.48)/.52,0,1)[...,None]
 rgb=color(top)*(1-first)+color(middle)*first
 rgb=rgb*(1-second)+color(bottom)*second
 if tone=='cream':
  glow=np.maximum(0,1-((xx-x0)/(width*scale)))*np.maximum(0,1-t)
  rgb+=glow[...,None]*np.array([0,2,4])
 surface=Image.fromarray(np.uint8(np.clip(rgb,0,255))).convert('RGBA');surface.putalpha(inner);canvas.alpha_composite(surface)
 shine=Image.new('L',size);sd=ImageDraw.Draw(shine)
 sd.rounded_rectangle((x0+5*scale,y0+5*scale,x1-5*scale,y1-6*scale),radius=max(2,radius-5)*scale,outline=255,width=round(1.8*scale))
 fade=np.clip(1-(yy-y0)/(max(20,height*.40)*scale),0,1)
 shine=Image.fromarray(np.uint8(np.array(shine)*fade*.82))
 highlight=Image.new('RGBA',size,'#fffef2');highlight.putalpha(shine);canvas.alpha_composite(highlight)
 canvas=canvas.convert('RGBa').resize((width+pad*2,height+pad*2),Image.Resampling.LANCZOS).convert('RGBA')
 return canvas,(-pad,-pad)


def bounds(alpha, threshold):
 box=Image.fromarray(np.uint8(np.array(alpha)>=threshold)*255).getbbox()
 if box is None:
  raise ValueError('No visible opaque body')
 return box


def fit_sprite(sprite,target):
 sprite=sprite.convert('RGBA')
 if sprite.getchannel('A').getextrema()[0] != 0:
  raise ValueError('Sprite must have actual transparent background')
 core=bounds(sprite.getchannel('A'),200)
 support=bounds(sprite.getchannel('A'),2)
 x,y,w,h=target
 factor=min(w/(core[2]-core[0]),h/(core[3]-core[1]))
 cropped=sprite.crop(support)
 resized=cropped.convert('RGBa').resize((max(1,round(cropped.width*factor)),max(1,round(cropped.height*factor))),Image.Resampling.LANCZOS).convert('RGBA')
 sx=resized.width/cropped.width;sy=resized.height/cropped.height
 px=round(x+w/2-((core[0]+core[2])/2-support[0])*sx)
 py=round(y+h/2-((core[1]+core[3])/2-support[1])*sy)
 return resized,[px,py],{'input_support_bbox':list(support),'input_body_bbox':list(core),'scale':[sx,sy],'fit':'contain; body centered; original alpha retained'}


def text_sprite(text,target,identifier):
 cjk=any(ord(char)>255 for char in text)
 fontpath='/System/Library/Fonts/STHeiti Medium.ttc' if cjk else '/System/Library/Fonts/Supplemental/Arial Rounded Bold.ttf'
 font=ImageFont.truetype(fontpath,200,index=1 if cjk else 0)
 weight=8 if cjk else 6
 box=font.getbbox(text,stroke_width=weight+4)
 image=Image.new('RGBA',(box[2]-box[0]+40,box[3]-box[1]+40))
 draw=ImageDraw.Draw(image)
 white=(identifier in ['theme-text','change-text','endless-text','level-text'] or identifier.endswith('-price-value'))
 fill='#fffdf1' if white else ('#684820' if identifier=='stamina-value' else '#0b5560')
 outline=('#784512' if identifier=='endless-text' else '#186b8a') if white else '#fffbdf'
 draw.text((20-box[0],22-box[1]),text,font=font,fill=outline,stroke_width=weight+4,stroke_fill=outline)
 draw.text((20-box[0],20-box[1]),text,font=font,fill=fill,stroke_width=weight,stroke_fill=fill)
 image=image.crop(image.getbbox())
 x,y,w,h=target
 image=image.convert('RGBa').resize((w,h),Image.Resampling.LANCZOS).convert('RGBA')
 padded=Image.new('RGBA',(w+4,h+4));padded.alpha_composite(image,(2,2))
 return padded,[x-2,y-2],{'text':text,'font':font.getname(),'method':'font-rendered; glyph bounds fitted to source geometry'}


def icon_target(source,entry,baseline):
 x,y,w,h=entry['bbox'];rgb=np.array(source.crop((x,y,x+w,y+h))).astype(float)
 r,g,b=rgb[:,:,0],rgb[:,:,1],rgb[:,:,2]
 identifier=entry['id']
 if identifier in ['energy-rocket','aim-target','income-bag']:
  mask=(r*.2126+g*.7152+b*.0722)<145
 elif 'coin' in identifier or identifier=='income-effect-icon':
  mask=(r>150)&(r>b*1.3)&(b<160)
 elif identifier in ['energy-effect-icon','aim-effect-icon']:
  mask=(np.abs(r-g)<25)&(b>r*.91)&(r<250)
 elif identifier=='stamina-icon':
  mask=(b>r*1.5)&(g>r*1.15)
 elif identifier=='settings-gear':
  mask=(r>205)&(g>205)&(b>205)
 elif identifier.endswith('-add'):
  mask=(g>r*1.08)&(g>b*1.5)&(g>100)
 else:
  return source_body(baseline)
 box=Image.fromarray(np.uint8(mask)*255).getbbox()
 if box is None:
  raise ValueError(f'No source body for {identifier}')
 return [x+box[0],y+box[1],box[2]-box[0],box[3]-box[1]]


def source_body(layer):
 image=Image.open(layer['_path']).convert('RGBA')
 box=bounds(image.getchannel('A'),240)
 return [layer['position'][0]+box[0],layer['position'][1]+box[1],box[2]-box[0],box[3]-box[1]]


def blend_background(source,repaired,mask):
 if source.size!=repaired.size or mask.size!=source.size:
  raise ValueError('Background repair dimensions differ')
 box=mask.getbbox()
 if box is None:
  return source.convert('RGB')
 if box[0]==0 or box[1]==0 or box[2]==source.width or box[3]==source.height:
  raise ValueError('Background repair needs a protected border')
 center=((box[0]+box[2])//2,(box[1]+box[3])//2)
 result=cv2.seamlessClone(np.array(repaired.convert('RGB')),np.array(source.convert('RGB')),np.array(mask.convert('L')),center,cv2.NORMAL_CLONE)
 return Image.composite(Image.fromarray(result),source.convert('RGB'),mask)


def load_icons(run,geometry):
 individual=(run/'raw/icons').is_dir()
 sheet=None if individual else Image.open(run/'raw/icons.png').convert('RGBA')
 if sheet is not None and sheet.size != (1536,1024):
  raise ValueError('Unexpected atlas dimensions')
 icons={}
 for cell in geometry['icon_cells']:
  if individual:
   image=Image.open(run/'raw/icons'/f'{cell["id"]}.png').convert('RGBA')
  else:
   x,y,w,h=cell['rect'];image=sheet.crop((x,y,x+w,y+h))
  alpha=np.array(image.getchannel('A'))
  if alpha.min()!=0 or alpha.max()<200:
   raise ValueError(f'Invalid native alpha: {cell["id"]}')
  if (alpha[:3]>4).any() or (alpha[-3:]>4).any() or (alpha[:,:3]>4).any() or (alpha[:,-3:]>4).any():
   raise ValueError(f'Icon reaches its canvas edge: {cell["id"]}')
  icons[cell['id']]=image
 return icons


def assemble(run):
 for name in ['captain','logo','background']:
  if not (run/'raw'/f'{name}.png').exists():
   raise FileNotFoundError(f'Native generation missing: {name}')
 if (run/'manifest.json').exists():
  raise FileExistsError('Do not overwrite an assembled run')
 geometry=json.loads((run/'inputs/geometry.json').read_text())
 if BASE.sha(run/'source.png')!=geometry['source_sha256']:
  raise ValueError('Source changed after preparation')
 catalog=json.loads((run/'code/catalog.json').read_text());items={item['id']:item for item in catalog['items']}
 baseline=json.loads((run/'baseline/manifest.json').read_text())
 bases={item['id']:{**item,'_path':run/'baseline'/item['src']} for item in baseline['layers']}
 source=Image.open(run/'source.png').convert('RGB')
 icons=load_icons(run,geometry)
 repaired=Image.open(run/'raw/background.png').convert('RGB')
 if repaired.size != (1024,1536):
  raise ValueError('Unexpected background dimensions')
 repaired=repaired.crop((80,0,944,1536)).resize(source.size,Image.Resampling.LANCZOS)
 mask=Image.new('L',source.size);draw=ImageDraw.Draw(mask)
 # Keep the original one-pixel scene border for Poisson boundary conditions.
 for x0,y0,x1,y1 in geometry['background_removal']:
  draw.rectangle((max(1,x0),max(1,y0),min(source.width-2,x1),min(source.height-2,y1)),fill=255)
 background=blend_background(source,repaired,mask)
 background.save(run/'assets/background.png');mask.save(run/'inputs/background-composite-mask.png')
 layers=[]
 for definition in reversed(BASE.definitions(catalog,'full')):
  identifier=definition['id'];target=source_body(bases[identifier]);extra={}
  if identifier in PLATES:
   target,tone,radius=PLATES[identifier]
   sprite,offset=plate(target[2],target[3],tone,radius)
   position=[target[0]+offset[0],target[1]+offset[1]];method='procedural_rgba'
   extra={'palette':tone,'radius':radius,'source_geometry':'reviewed visible face; excludes contextual crop padding'}
  elif identifier in TEXT:
   sprite,position,extra=text_sprite(TEXT[identifier],target,identifier);method='font_rgba'
  else:
   target=icon_target(source,items[identifier],bases[identifier]);key=identifier
   if identifier.endswith('-price-coin') or identifier=='income-effect-icon':key='coins-icon'
   if identifier=='coins-add':key='stamina-add'
   if identifier=='captain-whole':raw=Image.open(run/'raw/captain.png')
   elif identifier=='logo-whole':
    raw=Image.open(run/'raw/logo.png');target=[146,165,787,226]
   else:raw=icons[key]
   sprite,position,extra=fit_sprite(raw,target);method='native_generated_rgba'
  path=run/'assets'/f'{identifier}.png';sprite.save(path)
  alpha=np.array(sprite.getchannel('A'));body=bounds(sprite.getchannel('A'),200)
  actual=[position[0]+body[0],position[1]+body[1],body[2]-body[0],body[3]-body[1]]
  layers.append({'id':identifier,'name':definition['name'],'parent':definition['parent'],'kind':definition['method_kind'],'method':method,'src':str(path.relative_to(run)),'position':position,'size':list(sprite.size),'target_body_bbox':target,'actual_body_bbox':actual,'alpha_range':[int(alpha.min()),int(alpha.max())],'semi_transparent_pixels':int(((alpha>0)&(alpha<255)).sum()),'sha256':BASE.sha(path),'calibration':extra})
 rendered=background.convert('RGBA')
 for layer in layers:
  rendered.alpha_composite(Image.open(run/layer['src']).convert('RGBA'),tuple(layer['position']))
 rendered.save(run/'reconstructed.png')
 diff=np.abs(np.array(rendered.convert('RGB')).astype(int)-np.array(source).astype(int))
 Image.fromarray(np.uint8(np.clip(diff*4,0,255))).save(run/'review/difference-x4.png')
 comparison=Image.new('RGB',(2160,1920));comparison.paste(source);comparison.paste(rendered,(1080,0));comparison.save(run/'review/comparison.png')
 BASE.save_contact(run,layers)
 manifest={'source_sha256':BASE.sha(run/'source.png'),'canvas':[1080,1920],'coordinate_system':'top-left pixels','composition_order':'layers listed back-to-front','background':'assets/background.png','background_method':'AI inpaint with Poisson boundary blending; original retained outside repair mask','layers':layers}
 report={'layer_count':len(layers),'all_components_have_true_alpha':all(layer['alpha_range'][0]==0 and layer['alpha_range'][1]>=200 for layer in layers),'mean_absolute_error':float(diff.mean()),'normalized_mean_error_percent':float(diff.mean()/255*100),'max_channel_error':int(diff.max()),'changed_pixels':int(np.any(diff,axis=2).sum()),'pixel_identical':bool(not diff.any()),'source_pixels_in_foreground':False,'text_policy':'New font-rendered transparent glyphs; original typeface not available, visual approximation.','native_engine_review':'Not requested; HTML verification is required.','visual_review':'pending'}
 BASE.write_json(run/'manifest.json',manifest);BASE.write_json(run/'report.json',report)
 for path in [Path(__file__),HERE/'viewer.html']:
  shutil.copy2(path,run/'code'/path.name)
 def embedded(data,base):
  result=json.loads(json.dumps(data))
  for layer in result['layers']:
   layer['data']='data:image/png;base64,'+base64.b64encode((base/layer['src']).read_bytes()).decode()
  result['backgroundData']='data:image/png;base64,'+base64.b64encode((base/data['background']).read_bytes()).decode()
  return result
 data={'redraw':embedded(manifest,run),'baseline':embedded(baseline,run/'baseline'),'report':report,'source':'data:image/png;base64,'+base64.b64encode((run/'source.png').read_bytes()).decode()}
 payload=json.dumps(data,ensure_ascii=False).replace('<','\\u003c')
 (run/'index.html').write_text((HERE/'viewer.html').read_text().replace('__DATA__',payload))
 print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('run',type=Path)
 assemble(parser.parse_args().run)
