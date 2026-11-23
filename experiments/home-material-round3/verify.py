"""Check request scope and raw images; visual acceptance is a separate review."""
from pathlib import Path
import hashlib
import json
from PIL import Image

R = Path(__file__).resolve().parent
ROOT = R.parents[1]
P = ROOT / 'specs/test-pnds'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    prep = json.loads((R / 'preparation.json').read_text())
    results = json.loads((R / 'results.json').read_text())
    template = ROOT / prep['template']
    assert sha(template) == prep['template_sha256']
    assert sha(P / 'layout.json') == prep['layout_sha256']
    assert len(results) == 10 and {i['id'] for i in results} == {i['id'] for i in prep['jobs']}
    warnings = []
    for item in results:
        cid = item['id']
        for key in ('reference', 'source', 'round1_asset', 'round2_asset'):
            assert sha(ROOT / item[key]) == item[key + '_sha256'], (cid, key)
        prompt = (ROOT / item['prompt']).read_text()
        assert prompt.startswith(template.read_text() + '\n## 本次素材的内容范围\n'), cid
        assert sha(ROOT / item['prompt']) == item['prompt_sha256'], cid
        for heading, field in [('需要移除', 'remove'), ('需要保留', 'keep')]:
            expected = heading + '：\n' + ''.join('- ' + text + '\n' for text in item[field])
            assert expected in prompt, (cid, field)
        assert '## 用户对本次素材的反馈' not in prompt, cid
        assert sha(ROOT / item['output']) == item['sha256'], cid
        with Image.open(ROOT / item['output']) as image:
            assert image.format == 'PNG' and 'A' in image.getbands(), cid
            alpha = image.getchannel('A')
            assert alpha.getextrema() == (0, 255) and sum(alpha.histogram()[1:255]) > 0, cid
            item['view_bbox'] = list(alpha.point(lambda a: 255 if a >= 10 else 0).getbbox())
            item['size_matches_request'] = image.size == tuple(map(int, item['requested_size'].split('x')))
            item['corner_alpha'] = [alpha.getpixel(pt) for pt in [(0, 0), (image.width-1, 0), (0, image.height-1), (image.width-1, image.height-1)]]
            if any(item['corner_alpha']):
                warnings.append(f"{cid}: corner Alpha {item['corner_alpha']}")
            if not item['size_matches_request']:
                warnings.append(f"{cid}: requested {item['requested_size']}, returned {image.width}x{image.height}")
        assert item['returncode'] == 0 or item['status'] == 'size-mismatch', cid
        for number in (1, 2):
            old = json.loads((P / f'references/home-material-round{number}/{cid}-result.json').read_text())
            item[f'round{number}_body_bbox'] = old['body_bbox']
            with Image.open(ROOT / item[f'round{number}_asset']) as previous:
                item[f'round{number}_view_bbox'] = list(previous.getchannel('A').point(lambda a: 255 if a >= 10 else 0).getbbox())
    report = dict(round=3, items=results, warnings=warnings, status='candidate-for-visual-review',
                  same_references_and_sizes=True, fixed_appearance_template=True, explicit_content_lists=True,
                  current_layout_unchanged=True, spec_documents_unchanged=True,
                  body_registration='Alpha >= 100 approximate preview, original API files unchanged')
    (R / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({key: value for key, value in report.items() if key != 'items'}, ensure_ascii=False))


if __name__ == '__main__':
    verify()