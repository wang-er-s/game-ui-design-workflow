"""Verify frozen inputs and create raw-only comparison boards; no asset rewriting."""
from pathlib import Path
import hashlib, json
from PIL import Image, ImageDraw, ImageFont, ImageOps

R = Path(__file__).resolve().parent
ROOT = R.parents[1]
P = ROOT / 'specs/test-pnds'
FONT = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf', 18)


def sha(path):
 return hashlib.sha256(path.read_bytes()).hexdigest()


def tile(image, size, crop=None):
 if crop:
  image = image.crop(crop)
 im = ImageOps.contain(image.convert('RGBA'), size)
 background = Image.new('RGB', size, '#204353')
 background.paste(im, ((size[0]-im.width)//2, (size[1]-im.height)//2), im)
 return background


def build():
 prep = json.loads((R/'preparation.json').read_text())
 immutable = all(sha(ROOT/path) == digest for path,digest in prep['immutable'].items())
 assert immutable, 'An existing asset or layout was changed'
 feedback = json.loads((R/'user-feedback.json').read_text()) if (R/'user-feedback.json').exists() else {}
 snapshot = json.loads((R/'before-user-revision.json').read_text()) if (R/'before-user-revision.json').exists() else {}
 acceptance = json.loads((R/'acceptance.json').read_text()) if (R/'acceptance.json').exists() else {}
 items, warnings, failures = [], [], []
 for job in prep['jobs']:
  result_file = R/(job['id']+'-result.json')
  assert result_file.exists(), ('Missing request result',job['id'])
  repair_file = R/(job['id']+'-content-fix-result.json')
  final_file = R/(job['id']+'-content-final-result.json')
  if repair_file.exists(): result_file = repair_file
  if final_file.exists(): result_file = final_file
  revision_file = R/(job['id']+'-user-revision-result.json')
  if revision_file.exists(): result_file = revision_file
  item = json.loads(result_file.read_text())
  item['request_id'] = item['id']
  item['id'] = job['id']
  notes_file = R/'visual-review.json'
  item['visual_notes'] = json.loads(notes_file.read_text()).get(item['id'], []) if notes_file.exists() else []
  for key in ['reference','source']:
   assert sha(ROOT/item[key]) == item[key+'_sha256'], (item['id'], key)
  prompt = (ROOT/item['prompt']).read_text()
  template = ROOT/'skills/game-ui-component-breakdown/references/regeneration-prompts'/f'{item["kind"]}.txt'
  assert sha(template) == prep['template_sha256'][item['kind']]
  assert prompt.startswith(template.read_text()+'\n## 本次素材的内容范围\n'), item['id']
  assert all(text in prompt for text in item['remove']+item['keep']), item['id']
  assert '用户反馈' not in prompt.split('## 本次素材的内容范围\n',1)[1], item['id']
  path = ROOT/item['output']
  item['warnings'] = []
  if not path.exists():
   failures.append(item['id']); item['warnings'].append('没有可用返回')
  else:
   assert sha(path) == item['sha256'], item['id']
   with Image.open(path) as im:
    assert im.format == 'PNG', item['id']
    item['actual_size'] = list(im.size)
    if item['kind'] == 'component':
     if 'A' not in im.getbands() or im.getchannel('A').getextrema()[0] != 0:
      item['warnings'].append('透明背景未通过')
     else:
      alpha = im.getchannel('A')
      hist = alpha.histogram()
      assert hist[0] and sum(hist[1:]), item['id']
      item['view_bbox'] = list(alpha.point(lambda a:255 if a>=10 else 0).getbbox())
      item['transparent_fraction'] = hist[0]/(im.width*im.height)
      corners = [alpha.getpixel(pt) for pt in [(0,0),(im.width-1,0),(0,im.height-1),(im.width-1,im.height-1)]]
      if max(corners)>2: item['warnings'].append('画布角点存在可见像素，检查裁断或底色')
    if not item['size_matches_request']: item['warnings'].append('返回画布尺寸与请求不同；按主体等比预览，未修整原文件')
    if item['returncode'] != 0 and item['status'] not in ['size-mismatch']: item['warnings'].append('生成工具校验未全部通过')
  approved = acceptance.get('items', {}).get(item['id'])
  item['visual_status'] = 'accepted' if approved or item['id'] in feedback.get('approved_unchanged', []) else 'pending'
  if approved:
   assert item['output'] == approved['output'] and sha(path) == approved['sha256'], ('Accepted candidate changed', item['id'])
  if item['id'] in feedback.get('approved_unchanged', []):
   assert item['output'] == snapshot[item['id']]['output'] and sha(path) == snapshot[item['id']]['sha256'], ('Approved candidate changed', item['id'])
  if revision_file.exists() and item['id'] == 'start-level':
   item['body_target_bbox'] = [92, 8, 627, 168]
   item['reuse_overlays'] = [
    dict(id='victory-title-accents', crop=[14, 140, 221, 438], target_bbox=[6, 26, 70, 132]),
    dict(id='victory-title-accents', crop=[1317, 140, 1525, 438], target_bbox=[735, 26, 69, 132])]
  if revision_file.exists() and item['id'] == 'start-endless': item['body_target_bbox'] = [8, 8, 653, 167]
  if item['warnings']: warnings.append(dict(id=item['id'],warnings=item['warnings']))
  items.append(item)
 report = dict(items=items, warnings=warnings, failures=failures, existing_files_unchanged=immutable, no_spec_changes=True,
  generated_count=len([i for i in items if (ROOT/i['output']).exists()]), expected_count=len(prep['jobs']),
  excluded_pages=prep['frozen_pages'], excluded_shared=prep['frozen_shared'], reused_ten=prep['reused_ten'],
  rendering_note='Raw comparisons contain no layout text or child overlays. Composed preview is separately labelled; body bounds approximate, API PNGs unchanged.')
 (R/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
 for page in sorted({i['page'] for i in items}):
  group = [i for i in items if i['page']==page and (ROOT/i['output']).exists()]
  board = Image.new('RGB',(1080,70+240*len(group)),'#17212c');d=ImageDraw.Draw(board)
  d.text((10,8),page+' | Original crop / Previous / Generated',font=FONT,fill='white')
  for n,item in enumerate(group):
   y=60+n*240;d.text((10,y),item['id']+(' [size]' if not item.get('size_matches_request') else ''),font=FONT,fill='#f5d98c')
   for k,key in enumerate(['reference','before_asset','output']):
    with Image.open(ROOT/item[key]) as im:
     crop=item.get('view_bbox') if key=='output' and item['kind']=='component' else None
     board.paste(tile(im,(350,202),crop),(5+k*360,y+27))
  board.save(R/(page+'-raw-comparison.jpg'),quality=88)
 backgrounds=[i for i in items if i['kind']=='background' and (ROOT/i['output']).exists()]
 overview=Image.new('RGB',(1080,1020),'#17212c');d=ImageDraw.Draw(overview)
 for n,item in enumerate(backgrounds):
  x=(n%4)*270;y=(n//4)*510
  d.text((x+5,y+5),item['page'],font=FONT,fill='white')
  with Image.open(ROOT/item['output']) as im:overview.paste(tile(im,(260,470)),(x+5,y+32))
 overview.save(R/'backgrounds-overview.jpg',quality=88)
 print(json.dumps({k:v for k,v in report.items() if k not in ['items','reused_ten','rendering_note']},ensure_ascii=False))


if __name__=='__main__': build()
