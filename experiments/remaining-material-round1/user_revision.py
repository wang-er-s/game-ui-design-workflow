"""Regenerate only the three items identified in the user review."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib, json
from produce import run

R = Path(__file__).resolve().parent
ROOT = R.parents[1]
TARGETS = {'level-progress', 'start-level', 'start-endless'}

if __name__ == '__main__':
    report = json.loads((R / 'verification.json').read_text())
    snapshot = {i['id']: {'output': i['output'], 'sha256': hashlib.sha256((ROOT / i['output']).read_bytes()).hexdigest()} for i in report['items']}
    (R / 'before-user-revision.json').write_text(json.dumps(snapshot, indent=2) + '\n')
    feedback = {'user_text': 'level-progress · gameplay-level  底部有漏的蓝色。  start-endless · gameplay-endless 没有两边的奶白色东西\n start-level · gameplay-level 这个也不用奶白色那个 victory-title-accents · victory-none 奶白色两边可以用这个图。\n其他没什么问题', 'approved_unchanged': sorted(set(snapshot) - TARGETS), 'revise': sorted(TARGETS), 'reuse_accents': 'victory-title-accents', 'scope': 'experiments only; no Spec or formal layout changes'}
    (R / 'user-feedback.json').write_text(json.dumps(feedback, ensure_ascii=False, indent=2) + '\n')
    jobs = []
    for item in report['items']:
        if item['id'] not in TARGETS:
            continue
        job = dict(item)
        job['original_id'] = item['id']
        job['id'] = item['id'] + '-user-revision'
        job['output'] = 'experiments/remaining-material-round1/assets/' + job['id'] + '-v1.png'
        job['prompt'] = 'experiments/remaining-material-round1/prompts/' + job['id'] + '-v1.txt'
        if item['id'] == 'level-progress':
            job['remove'] = ['轨道内部全部蓝色进度填充，包括底部沿凹槽下边缘漏出的细蓝线、青蓝色细条与所有填充残片', '角色头像、右端旗帜、页面背景及全部文字']
            job['keep'] = ['完整空进度轨道、外框、两端与连续凹槽底板；补全原蓝色填充遮挡的全部底板，凹槽下边缘不保留蓝色填充内容']
        else:
            job['remove'] = ['Tap to Start 字样及文字描边、投影', '蓝色按钮左右两侧全部独立提示片，包括奶白色、黄色小块、放射形提示线与相邻装饰；提示片不属于本次按钮底板', '页面背景与相邻组件']
            job['keep'] = ['仅一块完整蓝色开始按钮底板，包括自身边框、两端圆角与按钮本身的投影；补全原文字遮挡的按钮表面，左右两侧留空且不生成任何提示片']
        jobs.append(job)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run, jobs))
    (R / 'user-revision-results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n')
    print('Three user revisions returned', flush=True)
