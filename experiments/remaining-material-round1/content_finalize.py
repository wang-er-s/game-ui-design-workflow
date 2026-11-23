"""Repeat two content requests that still lost or retained independent parts."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
from produce import run

R = Path(__file__).resolve().parent
if __name__ == '__main__':
    jobs = []
    for cid in ['start-endless', 'unlock-card-scene']:
        job = json.loads((R / (cid + '-content-fix-result.json')).read_text())
        job['id'] = cid + '-content-final'
        job['output'] = job['output'].replace('-content-fix-', '-content-final-')
        job['prompt'] = job['prompt'].replace('-content-fix-', '-content-final-')
        if cid == 'start-endless':
            job['keep'] = ['完整蓝色开始按钮，以及按钮左侧三块、右侧三块共六块独立黄色提示片；六块黄色提示片都必须出现在画布内，和按钮一起作为目标素材；补全中央文字遮挡的按钮表面']
        else:
            job['remove'] += ['卡片上方的整条木制横幅，包括横幅左右的全部绿叶；木横幅及绿叶是另一件独立组件，不属于本次目标']
            job['keep'] = ['仅保留一张完整空白卡片底板及自身边框；补全被木横幅、文字、缩略图和蓝色按钮遮挡的部分；不生成木横幅、树叶、标题、场景图或按钮']
        jobs.append(job)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, jobs))
    (R / 'content-final-results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n')
    print('Final content requests returned', len(results), flush=True)
