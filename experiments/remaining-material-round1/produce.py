"""Regenerate unfrozen resources from original pages with content-only scopes."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import datetime, hashlib, json, subprocess, sys, time
import yaml
from PIL import Image

R = Path(__file__).resolve().parent
ROOT = R.parents[1]
P = ROOT / 'specs/test-pnds'
RUNNER = ROOT / 'skills/game-ui-component-breakdown/scripts/regenerate_asset.py'
IMAGE_GEN = Path.home() / '.agents/skills/chatgpt-image-gen/scripts/image_gen.py'
TEMPLATES = ROOT / 'skills/game-ui-component-breakdown/references/regeneration-prompts'
FROZEN_PAGES = {'failure', 'revive', 'settings-home', 'settings-gameplay', 'stamina'}
FROZEN_SHARED = {'coins-gameplay-normal', 'flight-header-normal', 'victory-meter-normal'}
TEN = {'change-button', 'endless-button', 'level-button', 'upgrade-card', 'upgrade-price', 'rocket-icon', 'target-icon', 'moneybag-icon'}
SCOPES = {
 'gear-home': ([], ['完整齿轮设置按钮，含中央齿轮符号和外圆按钮']),
 'stamina-hud-icon': ([], ['完整闪电资源图标']),
 'stamina-hud-add': ([], ['完整加号按钮，含按钮底板与中央加号']),
 'gameplay-coin': ([], ['完整爪印金币，包括圆形币身和中央爪印']),
 'home-logo': (['下方群岛名称条及其文字'], ['完整游戏Logo及其全部艺术字，不改写文字，不生成下方名称条']),
 'home-world-label': (['中央“喵喵群岛”文字及其描边、投影', '上方混入的游戏Logo'], ['完整群岛名称底板，补全被文字遮挡的部分']),
 'home-character': (['脚下的岛屿地面、草地和周围页面背景'], ['完整柯基角色，包括耳朵、脸、身体、四肢和尾部，补全裁断部位']),
 'upgrade-energy-stat': (['相邻的“Lv.2”“+1”文字和卡片底板'], ['完整闪电加成图标']),
 'upgrade-clock-stat': (['相邻的“Lv.2”“+5%”文字和卡片底板'], ['完整计时图标']),
 'banner-home': (['Banner中央普通文字及其描边、投影'], ['完整Banner底板，包括原本属于底板的爪印装饰']),
 'white-bg': (['中央“Level 2”文字及其描边、投影'], ['完整关卡名底板，补全文字遮挡部分']),
 'level-progress': (['左段进度填充', '角色头像与其附属标记', '右端旗帜'], ['完整空进度轨道，包括轨道凹槽和两端，补全被覆盖部分']),
 'level-progress-fill': (['底下的轨道和外框', '角色头像、标记和旗帜'], ['独立进度填充条，包括完整两端，不生成轨道']),
 'level-progress-avatar': (['下方轨道和填充条', '周围相邻组件'], ['完整角色头像标记，保留标记本身的底座']),
 'level-progress-flag': (['下方轨道、进度填充和页面背景'], ['完整旗帜，包括旗杆与旗面']),
 'level-player': (['脚下的草地、地面和相邻场景结构'], ['完整玩家角色，包括头部、身体、四肢和尾部，补全被遮挡处']),
 'level-rescue': (['角色周围的地面、平台和场景背景'], ['完整待救援角色，包括头部、身体和四肢']),
 'start-level': (['中央“点击开始游戏”文字及其描边、投影'], ['完整开始按钮底板，补全文字遮挡部分']),
 'banner-level': (['Banner中的普通文字及其描边、投影'], ['完整Banner底板和原有装饰']),
 'start-endless': (['中央“点击开始游戏”文字及其描边、投影'], ['完整开始按钮底板，补全文字遮挡部分']),
 'banner-endless': (['Banner中的普通文字及其描边、投影'], ['完整Banner底板和原有装饰']),
 'flight-fire': (['相邻飞行距离数字和顶部栏底板'], ['完整飞行火焰图标']),
 'aim-upper-bolt': (['倍率数字及其描边、投影', '下方倍率按钮底板'], ['完整闪电倍率图标']),
 'boost-characters': (['下方椭圆数值底板，包括闪电图标和倍率数字', '顶部距离栏和背景云朵'], ['原图中的整组飞行角色，包括角色身体与附属飞行装备，保持组内角色关系']),
 'aim-characters': (['下方椭圆数值底板，包括闪电图标和倍率数字', '顶部距离栏和背景云朵'], ['原图中的整组飞行角色，包括角色身体与附属飞行装备，保持组内角色关系']),
 'aim-meter': (['盘上全部数字、文字及其描边、投影', '盘中央独立指针'], ['完整分档倍率盘，保留各分档与刻度，不生成指针']),
 'aim-pointer': (['下方倍率盘、数字与页面背景'], ['完整独立指针，包括指针自身的中心部位']),
 'aim-pointer-gold': (['下方倍率盘、数字与页面背景'], ['完整独立指针，包括指针自身的中心部位']),
 'victory-route': (['面板中的独立角色定位标'], ['完整路线面板，包括面板内岛屿、航线及属于面板的场景装饰，补全定位标遮挡部分']),
 'victory-route-pin': (['下方路线面板、岛屿和周围背景'], ['完整定位标，包括角色头像与标记外框']),
 'victory-ad': (['左侧视频广告图标', '中央“观看广告”等文字及其描边、投影'], ['完整广告按钮底板，补全图标和文字遮挡部分']),
 'victory-ad-icon': (['广告按钮底板和相邻文字'], ['完整视频广告图标，包括内部播放符号']),
 'victory-claim': (['“领取”文字、奖励数量及其描边、投影', '中央奖励金币图标'], ['完整领取按钮底板，补全文字和图标遮挡部分']),
 'victory-banner': (['中央“Banner”文字及其描边、投影'], ['完整Banner底板及原有爪印装饰']),
 'unlock-ribbon-three': (['中央解锁标题文字及其描边、投影', '下方角色卡片'], ['完整丝带，包括左右飘带，补全文字遮挡部分']),
 'unlock-ribbon-two': (['中央解锁标题文字及其描边、投影', '下方卡片'], ['完整丝带，包括左右飘带，补全文字遮挡部分']),
 'unlock-card-cat': (['卡片上方名称文字及其描边、投影', '卡片中的完整角色图案'], ['完整单张卡片底板，补全标题和角色遮挡区域，不生成角色']),
 'unlock-card-captain': (['卡片上方“船长”名称文字及其描边、投影', '卡片中的船长角色'], ['完整单张卡片底板，补全标题和角色遮挡区域，不生成角色']),
 'unlock-card-scene': (['上方“极地”名称文字及其描边、投影', '卡片中的场景预览和下方“极地”标签底板'], ['完整单张卡片底板，补全场景及标签遮挡区域']),
 'unlock-cat': (['角色外卡片底板、名称文字及相邻角色'], ['完整猫角色，包括耳朵、脸、身体、四肢与尾部']),
 'unlock-corgi': (['角色外卡片底板、名称文字及相邻角色'], ['完整柯基角色，包括耳朵、脸、身体、四肢与尾部']),
 'unlock-rabbit': (['角色外卡片底板、名称文字及相邻角色'], ['完整兔子角色，包括双耳、脸、身体和四肢']),
 'unlock-captain': (['角色外卡片底板、名称文字及相邻场景'], ['完整船长角色，包括帽子、面部、身体、四肢与角色装备']),
 'polar-preview': (['场景外卡片底板', '下方“极地”文字及其独立标签底板'], ['完整场景预览，包括冰雪岛屿、海水及原有场景物件，不生成外层卡片和标签']),
 'polar-label': (['中央“极地”文字及其描边、投影', '标签外场景预览与卡片'], ['完整场景名称标签底板，补全文字遮挡部分']),
 'victory-title-accents': (['中央“营救成功!”标题及其描边、投影'], ['标题左右两侧全部装饰线条和小符号，保留左右两侧相对位置，中央留空']),
}
for prefix in ['boost', 'aim']:
 for part in ['upper', 'active', 'lower']:
  SCOPES[f'{prefix}-step-{part}'] = (['左侧闪电倍率图标', '倍率数字及其描边、投影'], ['完整倍率按钮底板，保持参考中当前状态，不生成图标或数字'])


def sha(path):
 return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
 with path.open('x') as stream:
  json.dump(value, stream, ensure_ascii=False, indent=2)


def prepare():
 layout = json.loads((P / 'layout.json').read_text())
 prior = json.loads((ROOT / 'experiments/home-material-round3/preparation.json').read_text())
 comps = json.loads((P / 'references/all-remaining-v1/preparation.json').read_text())['components']
 definitions = {c['id']: c for c in yaml.safe_load((P / 'contracts/component-contract.yaml').read_text())['components']}
 regions = {p['id']: json.loads((P / f'regions/text-review-v3/{p["id"]}.regions.json').read_text())['regions'] for p in layout['pages'][:8]}
 frozen = {n['resource_id'] for pg in layout['pages'] if pg['id'] in FROZEN_PAGES for n in pg['nodes'] if n.get('resource_id')} | FROZEN_SHARED
 used = {n['resource_id'] for pg in layout['pages'] for n in pg['nodes'] if n.get('resource_id')}
 immutable = {str((P / 'layout.json').relative_to(ROOT)): sha(P / 'layout.json')}
 for resource in layout['resources']:
  immutable[str((P / resource['asset']).relative_to(ROOT))] = sha(P / resource['asset'])
 for job in prior['jobs']:
  immutable[job['output']] = sha(ROOT / job['output'])
 jobs = []
 for resource in layout['resources']:
  cid, rid = resource['component_id'], resource['id']
  if rid in frozen or cid in TEN or rid not in used:
   continue
  pg = next(pg for pg in layout['pages'] if any(n.get('resource_id') == rid for n in pg['nodes']))
  kind = 'background' if cid.endswith('-background') else 'component'
  metadata = comps.get(cid)
  if metadata:
   pg = next(pg for pg in layout['pages'] if pg['id'] == metadata['page'])
   box = metadata['bbox']
  elif kind == 'background':
   box = [0, 0, *pg['size']]
  else:
   preferred = definitions.get(cid, {}).get('source_screen_id')
   candidates = [(page, reg) for page in layout['pages'][:8] for reg in regions[page['id']] if reg.get('component_id', reg.get('region_id')) == cid]
   if cid == 'aim-pointer-gold':
    candidates = [(page, reg) for page in layout['pages'][:8] if page['id'] == 'finish-aim' for reg in regions[page['id']] if reg.get('region_id') == 'aim-pointer']
   if cid == 'victory-title-accents':
    candidates = [(page, reg) for page in layout['pages'][:8] if page['id'] == 'victory-none' for reg in regions[page['id']] if reg.get('region_id') == 'region-001']
   assert candidates, ('missing-original-region', cid)
   pg, region = next(((page, reg) for page, reg in candidates if page['id'] == preferred), candidates[0])
   box = region['bbox']
  entries = regions[pg['id']]
  source = P / pg['source']
  reference = R / 'references' / (cid + '.png')
  reference.parent.mkdir(exist_ok=True)
  with Image.open(source) as image:
   x, y, w, h = box
   image.crop((x, y, x+w, y+h)).save(reference)
  if kind == 'background':
   remove = [f'{reg.get("name", "顶部标题及两侧装饰")}，原页区域{x[0]},{x[1]},{x[2]},{x[3]}（完整移除该对象及附属描边、投影）' for reg in entries if reg.get('role') != 'text-keep' and (x := reg['bbox']) != box]
   keep = ['完整连续的场景背景，补全被以上独立组件和文字遮挡的区域', '未被上方清单列出的场景结构、地面、平台、岛屿、海水、天空及装饰，保留原页构图；不生成已移除组件']
   size = '1088x1920'
  else:
   assert cid in SCOPES, ('missing-content-scope', cid)
   remove, keep = SCOPES[cid]
   remove = [*remove, '目标之外混入的页面背景、相邻组件、普通文字及残片（不移除保留清单中的目标结构与识别符号）']
   size = '1536x1024' if box[2] / box[3] > 1.8 else '1024x1024'
  jobs.append(dict(id=cid, resource_id=rid, kind=kind, page=pg['id'], title=definitions.get(cid, {}).get('name', cid),
   reference=str(reference.relative_to(ROOT)), reference_sha256=sha(reference), source=str(source.relative_to(ROOT)), source_sha256=sha(source),
   source_bbox=box, requested_size=size, remove=remove, keep=keep, before_asset=str((P / resource['asset']).relative_to(ROOT)),
   output=str((R / 'assets' / (cid + '-v1.png')).relative_to(ROOT)), prompt=str((R / 'prompts' / (cid + '-v1.txt')).relative_to(ROOT))))
 assert len(jobs) == 60, len(jobs)
 assert len({j['resource_id'] for j in jobs}) == len(jobs)
 assert not any(j['resource_id'] in frozen or j['id'] in TEN for j in jobs)
 excluded = [r['id'] for r in layout['resources'] if r['id'] in frozen or r['component_id'] in TEN or r['id'] not in used]
 save(R / 'preparation.json', dict(jobs=jobs, excluded_resources=excluded, frozen_pages=sorted(FROZEN_PAGES), frozen_shared=sorted(FROZEN_SHARED),
  reused_ten=prior['jobs'], immutable=immutable, template_sha256={kind: sha(TEMPLATES / (kind + '.txt')) for kind in ['component', 'background']}))
 print('Prepared', len(jobs), 'unique resources; excluded', len(excluded), flush=True)


def run(job):
 for attempt in range(1, 4):
  output = ROOT / job['output'].replace('-v1.png', f'-v{attempt}.png')
  prompt = ROOT / job['prompt'].replace('-v1.txt', f'-v{attempt}.txt')
  command = [sys.executable, str(RUNNER), job['kind'], '--image-gen', str(IMAGE_GEN), '--reference', str(ROOT / job['reference']), str(ROOT / job['source']),
   '--size', job['requested_size'], '--output', str(output), '--prompt-record', str(prompt)]
  for flag in ['remove', 'keep']:
   for item in job[flag]: command.extend(['--' + flag, item])
  record = dict(job, attempt=attempt, output=str(output.relative_to(ROOT)), prompt=str(prompt.relative_to(ROOT)), started_at=datetime.datetime.now().astimezone().isoformat())
  try:
   with (R / f'{job["id"]}-v{attempt}.log').open('xb') as log:
    result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=600)
   record.update(returncode=result.returncode, status='failed')
   if output.exists():
    with Image.open(output) as im:
     im.load()
     record.update(actual_size=list(im.size), sha256=sha(output), mode=im.mode)
     if 'A' in im.getbands():
      a = im.getchannel('A')
      record['alpha_extrema'] = list(a.getextrema())
      record['body_bbox'] = list(a.point(lambda v: 255 if v >= 100 else 0).getbbox() or (0,0,0,0))
     record['size_matches_request'] = im.size == tuple(map(int, job['requested_size'].split('x')))
     record['status'] = 'returned' if result.returncode == 0 else 'review-required'
     if not record['size_matches_request']: record['status'] = 'size-mismatch'
     if job['kind'] == 'component' and record.get('alpha_extrema', [255,255])[0] != 0: record['status'] = 'alpha-review-required'
  except Exception as exc:
   record.update(status='failed', error=str(exc))
  record['finished_at'] = datetime.datetime.now().astimezone().isoformat()
  record['fixed_template_prefix'] = prompt.exists() and prompt.read_text().startswith((TEMPLATES / (job['kind'] + '.txt')).read_text() + '\n## 本次素材的内容范围\n')
  save(R / f'{job["id"]}-v{attempt}-result.json', record)
  if output.exists() or attempt == 3: break
  time.sleep(5)
 save(R / f'{job["id"]}-result.json', record)
 print(job['id'], record['status'], flush=True)
 return record


if __name__ == '__main__':
 if sys.argv[1:] == ['--prepare']:
  prepare()
 else:
  prep = json.loads((R / 'preparation.json').read_text())
  assert all(sha(ROOT / path) == digest for path, digest in prep['immutable'].items())
  for kind, digest in prep['template_sha256'].items(): assert sha(TEMPLATES / (kind + '.txt')) == digest
  for job in prep['jobs']:
   assert sha(ROOT / job['reference']) == job['reference_sha256']
   assert sha(ROOT / job['source']) == job['source_sha256']
  with ThreadPoolExecutor(max_workers=6) as pool:
   results = list(pool.map(run, prep['jobs']))
  save(R / 'results.json', results)
  assert all(sha(ROOT / path) == digest for path, digest in prep['immutable'].items())
  print('Completed', len(results), 'unique requests; all frozen files unchanged', flush=True)
