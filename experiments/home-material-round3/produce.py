"""Same ten Home references: fixed appearance template plus explicit content scope."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import datetime
import hashlib
import json
import subprocess
import sys
from PIL import Image

R = Path(__file__).resolve().parent
ROOT = R.parents[1]
P = ROOT / 'specs/test-pnds'
TEMPLATE = ROOT / 'skills/game-ui-component-breakdown/references/regeneration-prompts/component.txt'
RUNNER = ROOT / 'skills/game-ui-component-breakdown/scripts/regenerate_asset.py'
SOURCE = P / 'assets/pages/home-concept-b-v1.png'
IMAGE_GEN = Path.home() / '.agents/skills/chatgpt-image-gen/scripts/image_gen.py'
SCOPE = {
    'hud-stamina': (['左侧蓝色闪电图标', '中央数量文字“5/5”及其描边、投影', '右侧绿色加号按钮'], ['完整资源栏胶囊底板及其原有边框、高光、厚边和柔影']),
    'hud-coins': (['左侧金币图标', '中央数量文字“1250”及其描边、投影', '右侧绿色加号按钮'], ['完整资源栏胶囊底板及其原有边框、高光、厚边和柔影']),
    'endless-button': (['按钮中央“无尽模式”文字及其描边、投影'], ['完整按钮底板及其原有边框、高光、厚边和柔影']),
    'level-button': (['按钮中央“Level 2”文字及其描边、投影'], ['完整按钮底板及其原有边框、高光、厚边和柔影']),
    'change-button': (['按钮中央“更换”文字及其描边、投影', '按钮外混入的草地、海水与页面背景'], ['完整按钮底板及其原有边框、高光、厚边和柔影']),
    'upgrade-card': (['顶部“初始能量”标题及其描边、投影', '卡片中央火箭道具图标', '下部“Lv.2”、闪电小图标和“+1”加成及其附属描边、投影', '底部完整价格按钮，包括蓝色按钮底图、金币和“200”数字及其投影'], ['完整卡片底板及其原有边框、高光、厚边和柔影']),
    'upgrade-price': (['左侧金币图标', '中央“200”数字及其描边、投影', '价格按钮外混入的卡片底板'], ['完整价格按钮底板及其原有边框、高光、厚边和柔影']),
    'rocket-icon': (['图标外混入的卡片底板、文字和相邻组件'], ['完整火箭图标，包括头部、机身、舷窗、尾翼和尾焰', '图标自身的轮廓线、高光、体积明暗与阴影']),
    'target-icon': (['图标外混入的卡片底板、文字和相邻组件'], ['完整靶心图标，包括靶盘各层圆环、箭杆和箭尾', '图标自身的轮廓线、高光、体积明暗与阴影']),
    'moneybag-icon': (['图标外混入的卡片底板、文字和相邻组件'], ['完整钱袋图标，包括袋口、绑绳、袋身及袋身上的“$”识别符号', '图标自身的轮廓线、高光、体积明暗与阴影']),
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def prepare():
    old = json.loads((P / 'references/home-material-round2/preparation.json').read_text())
    assert {j['id'] for j in old['jobs']} == set(SCOPE)
    jobs = []
    for item in old['jobs']:
        cid = item['id']
        assert sha(P / item['reference']) == item['reference_sha256'], cid
        assert sha(SOURCE) == item['source_sha256'], cid
        job = dict(id=cid, title=item['title'], node_id=item['node_id'], source_bbox=item['source_bbox'],
                   reference=str((P / item['reference']).relative_to(ROOT)), reference_sha256=item['reference_sha256'],
                   source=str(SOURCE.relative_to(ROOT)), source_sha256=sha(SOURCE),
                   requested_size=item['requested_size'], remove=SCOPE[cid][0], keep=SCOPE[cid][1],
                   output=f'experiments/home-material-round3/assets/{cid}-v1.png',
                   prompt=f'experiments/home-material-round3/prompts/{cid}-v1.txt')
        for round_number, key in [(1, 'round1_asset'), (2, 'round2_asset')]:
            path = P / f'assets/components/home-material-round{round_number}/{cid}-normal-v1.png'
            job[key] = str(path.relative_to(ROOT))
            job[key + '_sha256'] = sha(path)
        assert not (ROOT / job['output']).exists() and not (ROOT / job['prompt']).exists()
        jobs.append(job)
    manifest = dict(round=3, jobs=jobs, template=str(TEMPLATE.relative_to(ROOT)), template_sha256=sha(TEMPLATE),
                    layout_sha256=sha(P / 'layout.json'),
                    scope='Identical references and requested sizes; fixed appearance template plus remove/keep content lists only.')
    save(R / 'preparation.json', manifest)
    print('Prepared', len(jobs), 'jobs; no API calls yet', flush=True)


def run(job):
    command = [sys.executable, str(RUNNER), 'component', '--image-gen', str(IMAGE_GEN),
               '--reference', str(ROOT / job['reference']), str(SOURCE),
               '--size', job['requested_size'], '--output', str(ROOT / job['output']),
               '--prompt-record', str(ROOT / job['prompt'])]
    for flag in ('remove', 'keep'):
        for item in job[flag]:
            command.extend(['--' + flag, item])
    started = datetime.datetime.now().astimezone().isoformat()
    with (R / (job['id'] + '.log')).open('xb') as log:
        result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=600)
    record = dict(job, started_at=started, finished_at=datetime.datetime.now().astimezone().isoformat(),
                  returncode=result.returncode, status='returned' if result.returncode == 0 else 'failed')
    prompt, output = ROOT / job['prompt'], ROOT / job['output']
    if prompt.exists():
        record['prompt_sha256'] = sha(prompt)
        record['fixed_template_prefix'] = prompt.read_text().startswith(TEMPLATE.read_text() + '\n## 本次素材的内容范围\n')
    if output.exists():
        with Image.open(output) as image:
            image.load()
            record.update(actual_size=list(image.size), mode=image.mode, sha256=sha(output))
            if 'A' in image.getbands():
                alpha = image.getchannel('A')
                record['alpha_extrema'] = list(alpha.getextrema())
                record['body_bbox'] = list(alpha.point(lambda a: 255 if a >= 100 else 0).getbbox() or (0, 0, 0, 0))
            if image.size != tuple(map(int, job['requested_size'].split('x'))):
                record['status'] = 'size-mismatch'
            if record.get('alpha_extrema', [255, 255])[0] != 0:
                record['status'] = 'alpha-review-required'
    save(R / (job['id'] + '-result.json'), record)
    print(job['id'], record['status'], flush=True)
    return record


if __name__ == '__main__':
    if sys.argv[1:] == ['--prepare']:
        prepare()
    else:
        prep = json.loads((R / 'preparation.json').read_text())
        assert sha(TEMPLATE) == prep['template_sha256']
        assert sha(P / 'layout.json') == prep['layout_sha256']
        for job in prep['jobs']:
            assert sha(ROOT / job['reference']) == job['reference_sha256']
            assert sha(ROOT / job['source']) == job['source_sha256']
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(run, prep['jobs']))
        save(R / 'results.json', results)
        assert sha(P / 'layout.json') == prep['layout_sha256']
        print('Completed', len(results), 'requests', flush=True)