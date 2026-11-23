"""Repeat four requests with corrected content lists; leave the fixed template alone."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
from produce import run

R = Path(__file__).resolve().parent

if __name__ == '__main__':
    prep = json.loads((R / 'preparation.json').read_text())
    jobs = []
    import sys
    targets = sys.argv[1:] or ['gameplay-level-background', 'victory-route', 'start-level', 'start-endless']
    for cid in targets:
        job = dict(next(j for j in prep['jobs'] if j['id'] == cid))
        job['original_id'] = cid
        job['id'] = cid + '-content-fix'
        job['output'] = job['output'].replace('-v1.png', '-content-fix-v1.png')
        job['prompt'] = job['prompt'].replace('-v1.txt', '-content-fix-v1.txt')
        if cid == 'gameplay-level-background':
            job['remove'] = job['remove'] + ['画面上方远端岛屿的猫、画面左下近端岛屿的船长犬，移除全部角色身体、帽子、围巾及角色投影；场景中不保留任何动物']
        elif cid == 'victory-route':
            job['remove'] = ['右侧岛屿上整枚金色水滴形定位头像，包括圆框、犬头像、下方尖角和独立绿色圆底座；定位头像属于独立组件，不属于路线面板', '面板以外的背景、普通文字和相邻组件']
            job['keep'] = ['完整矩形路线面板、面板外框、面板内部岛屿、路线、所有绿色站点及站点上的爪印符号，补全定位头像遮挡的岛屿和站点；不得再次生成定位头像']
        elif cid == 'unlock-card-scene':
            job['remove'] = ['整张极地浮冰场景缩略图，包括缩略图边框、蓝色场景名称按钮及按钮文字', '顶部新场景标题，以及卡片之外的页面背景和相邻组件']
            job['keep'] = ['完整空白卡片底板和外框，补全原来被标题、场景缩略图与蓝色按钮遮挡的全部表面；卡片内部不生成场景图或按钮']
        elif cid == 'unlock-captain':
            job['remove'] = ['角色背后的卡片底板、普通文字及相邻组件；不要删除角色左右两侧的黄色提示片']
            job['keep'] = ['完整船长犬角色，包括帽子、围巾、尾巴，以及头部左侧和右侧全部黄色提示片']
        else:
            job['remove'] = ['按钮中央的 Tap to Start 字样及其描边、投影', '目标之外的海水背景、普通文字和相邻组件；不要删除按钮两侧的黄色提示片']
            job['keep'] = ['完整开始按钮底板，以及按钮左侧和右侧的全部独立黄色提示片；补全文字遮挡的按钮表面']
        jobs.append(job)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, jobs))
    filename = 'content-repair-additional-results.json' if sys.argv[1:] else 'content-repair-results.json'
    (R / filename).write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n')
    print('Content repairs complete', len(results), flush=True)
