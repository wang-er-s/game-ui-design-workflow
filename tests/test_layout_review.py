from __future__ import annotations

import copy
import http.client
import json
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from layout_review_server import confirmed_layout, layout_confirmed, validate_layout  # type: ignore[import-not-found] # noqa: E402


class LayoutReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        Image.new('RGBA', (100, 80), 'white').save(self.project / 'page.png')
        Image.new('RGBA', (20, 10), 'red').save(self.project / 'button.png')
        self.layout = {'schema_version': 1, 'coordinate_system': 'top-left', 'pages': [
            {'id': 'home', 'size': [100, 80], 'source': 'page.png', 'nodes': [
                {'id': 'first', 'asset': 'button.png', 'component_id': 'button',
                 'state': 'normal', 'bbox': [5, 6, 20, 10]},
                {'id': 'reused', 'asset': 'button.png', 'bbox': [40, 6, 20, 10]},
            ]},
            {'id': 'shop', 'size': [100, 80], 'nodes': [
                {'id': 'buy', 'asset': 'button.png', 'bbox': [20, 40, 20, 10]},
            ]},
        ]}
        (self.project / 'layout-draft.json').write_text(json.dumps(self.layout))

    def start_server(self) -> None:
        process = subprocess.Popen(
            [sys.executable, str(ROOT / 'scripts/layout_review_server.py'), str(self.project)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        def stop() -> None:
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=5)
        self.addCleanup(stop)
        assert process.stdout is not None
        if sys.platform == 'win32':
            import threading
            lines: list[str] = []
            reader = threading.Thread(target=lambda: lines.append(process.stdout.readline()), daemon=True)
            reader.start()
            reader.join(5)
            self.assertTrue(lines, 'server startup timed out')
            line = lines[0].strip()
        else:
            self.assertTrue(select.select([process.stdout], [], [], 5)[0], 'server startup timed out')
            line = process.stdout.readline().strip()
        self.assertTrue(line.startswith('Open: http://127.0.0.1:'), line)
        self.origin = line.removeprefix('Open: ').rstrip('/')
        self.port = int(self.origin.rsplit(':', 1)[1])

    def request(self, method: str, path: str, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            connection.request(method, path, json.dumps(body) if body is not None else None,
                               headers if headers is not None else {
                                   'Content-Type': 'application/json', 'Origin': self.origin})
            response = connection.getresponse()
            data = response.read()
            return response.status, json.loads(data) if 'application/json' in response.getheader('Content-Type', '') else {}
        finally:
            connection.close()

    def test_edit_confirm_resume_and_invalidate(self) -> None:
        self.start_server()
        status, initial = self.request('GET', '/api/layout')
        self.assertEqual(status, 200)
        self.assertFalse(initial['confirmed'])
        self.assertEqual(initial['asset_sizes']['button.png'], [20, 10])
        changed = copy.deepcopy(initial['layout'])
        changed['pages'][0]['nodes'][0]['bbox'] = [-2, 16, 30, 15]
        changed['pages'][0]['nodes'].reverse()
        payload = {'layout': changed, 'revision': initial['revision']}
        status, saved = self.request('POST', '/api/layout', payload)
        self.assertEqual(status, 200)
        self.assertFalse(saved['confirmed'])
        self.assertEqual(json.loads((self.project / 'layout.json').read_text()), changed)
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            confirmed_layout(self.project)
        status, confirmed = self.request('POST', '/api/layout', {
            **payload, 'revision': saved['revision'], 'confirm': True})
        self.assertEqual(status, 200)
        self.assertTrue(confirmed['confirmed'])
        self.assertEqual(confirmed_layout(self.project), changed)
        stamp = json.loads((self.project / 'layout.json').read_text())
        altered = copy.deepcopy(stamp)
        altered['pages'][0]['nodes'][0]['bbox'][0] += 1
        self.assertFalse(layout_confirmed(self.project, altered))
        self.start_server()
        _, restored = self.request('GET', '/api/layout')
        self.assertEqual(restored['layout'], changed)
        self.assertTrue(restored['confirmed'])
        self.assertEqual(json.loads((self.project / 'layout-draft.json').read_text()), self.layout)
        Image.new('RGBA', (20, 10), 'blue').save(self.project / 'button.png')
        with self.assertRaisesRegex(ValueError, 'images changed'):
            confirmed_layout(self.project)
        status, _ = self.request('POST', '/api/layout', {
            'layout': changed, 'revision': restored['revision'], 'confirm': True})
        self.assertEqual(status, 409, 'unseen changed images cannot be confirmed')
        self.assertEqual(json.loads((self.project / 'layout.json').read_text()), stamp)
        _, refreshed = self.request('GET', '/api/layout')
        self.assertFalse(refreshed['confirmed'])
        status, _ = self.request('POST', '/api/layout', {
            'layout': changed, 'revision': refreshed['revision'], 'confirm': True})
        self.assertEqual(status, 200)
        self.assertEqual(confirmed_layout(self.project), changed)
        _, refreshed = self.request('GET', '/api/layout')
        self.assertEqual(self.request('POST', '/api/layout', {
            'layout': changed, 'revision': refreshed['revision']})[0], 200)
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            confirmed_layout(self.project)

    def test_conflicts_and_invalid_requests_preserve_saved_work(self) -> None:
        self.start_server()
        _, initial = self.request('GET', '/api/layout')
        payload = {'layout': self.layout, 'revision': initial['revision'], 'confirm': True}
        self.assertEqual(self.request('POST', '/api/layout', payload)[0], 200)
        saved = (self.project / 'layout.json').read_bytes()
        self.assertEqual(self.request('POST', '/api/layout', payload)[0], 409)
        _, current = self.request('GET', '/api/layout')
        for mutation in ('bad-size', 'path-traversal', 'asset-change', 'missing-node', 'page-size'):
            with self.subTest(mutation=mutation):
                changed = copy.deepcopy(self.layout)
                node = changed['pages'][0]['nodes'][0]
                if mutation == 'bad-size':
                    node['bbox'][2] = 0
                elif mutation == 'path-traversal':
                    node['asset'] = '../outside.png'
                elif mutation == 'asset-change':
                    node['asset'] = 'page.png'
                elif mutation == 'missing-node':
                    changed['pages'][0]['nodes'].pop()
                else:
                    changed['pages'][1]['size'] = [200, 80]
                self.assertEqual(self.request('POST', '/api/layout', {
                    'layout': changed, 'revision': current['revision']})[0], 400)
                self.assertEqual((self.project / 'layout.json').read_bytes(), saved)
        self.assertEqual(self.request('GET', '/api/image?path=button.png')[0], 200)
        self.assertEqual(self.request('GET', '/api/image?path=layout.json')[0], 404)
        self.assertEqual(self.request('GET', '/api/image?path=../outside.png')[0], 404)
        self.assertEqual(self.request('POST', '/api/layout', payload, {
            'Content-Type': 'application/json', 'Origin': 'https://example.invalid'})[0], 403)
        self.assertEqual(self.request('GET', '/api/layout', headers={'Host': 'example.invalid'})[0], 403)
        self.assertEqual((self.project / 'layout.json').read_bytes(), saved)

    def test_validation_rejects_invalid_shapes_and_symlink_escape(self) -> None:
        for box in ([1, 2, 0, 4], [True, 2, 3, 4], [1, 2, 3.5, 4], [1, 2, 3], [1, 2, 3, -1]):
            with self.subTest(box=box):
                changed = copy.deepcopy(self.layout)
                changed['pages'][0]['nodes'][0]['bbox'] = box
                with self.assertRaises(ValueError):
                    validate_layout(self.project, changed)
        changed = copy.deepcopy(self.layout)
        changed['pages'][0]['nodes'][1]['id'] = 'first'
        with self.assertRaisesRegex(ValueError, 'duplicate node'):
            validate_layout(self.project, changed)
        changed = copy.deepcopy(self.layout)
        changed['pages'][1]['id'] = 'home'
        with self.assertRaisesRegex(ValueError, 'duplicate page'):
            validate_layout(self.project, changed)
        with tempfile.TemporaryDirectory() as outside:
            Image.new('RGBA', (20, 10)).save(Path(outside) / 'outside.png')
            (self.project / 'escape.png').symlink_to(Path(outside) / 'outside.png')
            changed = copy.deepcopy(self.layout)
            changed['pages'][0]['nodes'][0]['asset'] = 'escape.png'
            with self.assertRaisesRegex(ValueError, 'escapes project'):
                validate_layout(self.project, changed)

    def test_text_edit_confirm_restore_and_source_lock(self) -> None:
        text = {'id': 'label', 'type': 'text', 'text': '购买', 'bbox': [10, 40, 80, 30],
                'font_size': 20, 'color': '#ffffff', 'text_align': 'center'}
        self.layout['pages'][0]['nodes'].append(text)
        (self.project / 'layout-draft.json').write_text(json.dumps(self.layout))
        self.start_server()
        _, initial = self.request('GET', '/api/layout')
        changed = copy.deepcopy(initial['layout'])
        changed['pages'][0]['nodes'][-1].update(
            text='购买\n200', font_family='PingFang SC', font_size=18, line_height=22,
            font_weight='bold', color='#ffcc00', text_align='right', vertical_align='middle',
            stroke_width=4, stroke_color='#000080')
        status, saved = self.request('POST', '/api/layout', {
            'layout': changed, 'revision': initial['revision'], 'confirm': True})
        self.assertEqual(status, 200)
        self.assertTrue(saved['confirmed'])
        self.assertEqual(confirmed_layout(self.project), changed)
        self.start_server()
        _, restored = self.request('GET', '/api/layout')
        self.assertEqual(restored['layout'], changed)
        saved_bytes = (self.project / 'layout.json').read_bytes()
        for mutation in ('source', 'type', 'asset', 'id'):
            illegal = copy.deepcopy(changed)
            if mutation == 'source':
                illegal['pages'][0].pop('source')
            else:
                illegal['pages'][0]['nodes'][-1][mutation] = 'button.png'
            self.assertEqual(self.request('POST', '/api/layout', {
                'layout': illegal, 'revision': restored['revision']})[0], 400)
            self.assertEqual((self.project / 'layout.json').read_bytes(), saved_bytes)
        changed['pages'][0]['nodes'][-1]['text'] = '已修改'
        self.assertEqual(self.request('POST', '/api/layout', {
            'layout': changed, 'revision': restored['revision']})[0], 200)
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            confirmed_layout(self.project)

    def test_text_validation_and_text_only_pages(self) -> None:
        text = {'id': 'text', 'type': 'text', 'text': '<script>不是 HTML</script>',
                'bbox': [0, 0, 100, 80]}
        self.layout['pages'][0]['nodes'] = [text]
        self.layout['pages'] = self.layout['pages'][:1]
        self.assertEqual(set(validate_layout(self.project, self.layout)), {'page.png'})
        invalid = {'type': [[], 'unknown'], 'text': [None, 10],
                   'font_size': [0, -1, True, 1.5], 'line_height': [0, False],
                   'font_family': ['', '\nfont', None], 'font_weight': ['heavy', []],
                   'color': ['red', '#ffff', None], 'text_align': ['middle', []],
                   'stroke_width': [-1, True, 1.5, None], 'stroke_color': ['red', '#ffff', None],
                   'vertical_align': ['center', False], 'asset': ['button.png']}
        for key, values in invalid.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    changed = copy.deepcopy(self.layout)
                    changed['pages'][0]['nodes'][0][key] = value
                    with self.assertRaises(ValueError):
                        validate_layout(self.project, changed)


    def hierarchy_layout(self) -> dict:
        layout = copy.deepcopy(self.layout)
        layout['schema_version'] = 2
        layout['resources'] = [{'id': 'primary', 'name': 'PrimaryButton', 'asset': 'button.png',
                                'slice': {'type': '9-slice', 'margins': [3, 3, 2, 2]}}]
        for page in layout['pages']:
            for node in page['nodes']:
                node.pop('asset')
                node.update(type='image', name=node['id'], parent_id=None, anchor=[0, 0], resource_id='primary')
        layout['pages'][0]['nodes'].insert(0, {
            'id': 'group', 'type': 'group', 'name': 'PurchaseGroup', 'parent_id': None,
            'anchor': [0, 0], 'bbox': [0, 0, 100, 80]})
        layout['pages'][0]['nodes'][1].update(parent_id='group', anchor=[0.5, 0.5], bbox=[-35, -29, 20, 10])
        layout['pages'][0]['nodes'].append({
            'id': 'label', 'name': 'PriceLabel', 'type': 'text', 'text': '购买 200',
            'parent_id': 'first', 'anchor': [0.5, 0.5], 'bbox': [0, 0, 20, 10]})
        return layout

    def test_hierarchy_upgrade_save_restore_resources_and_confirmation(self) -> None:
        self.start_server()
        _, initial = self.request('GET', '/api/layout')
        self.assertEqual(self.request('GET', '/layout_model.js')[0], 200)
        changed = self.hierarchy_layout()
        status, saved = self.request('POST', '/api/layout', {
            'layout': changed, 'revision': initial['revision'], 'confirm': True})
        self.assertEqual(status, 200, saved)
        self.assertEqual(confirmed_layout(self.project), changed)
        self.assertEqual(json.loads((self.project / 'layout-draft.json').read_text()), self.layout)
        self.start_server()
        _, restored = self.request('GET', '/api/layout')
        self.assertEqual(restored['layout'], changed)
        self.assertTrue(restored['confirmed'])
        protected = (self.project / 'layout.json').read_bytes()
        illegal = copy.deepcopy(changed)
        illegal['resources'][0]['asset'] = 'page.png'
        self.assertEqual(self.request('POST', '/api/layout', {
            'layout': illegal, 'revision': restored['revision']})[0], 400)
        self.assertEqual(self.request('POST', '/api/layout', {
            'layout': self.layout, 'revision': restored['revision']})[0], 400, 'cannot downgrade and lose hierarchy')
        self.assertEqual((self.project / 'layout.json').read_bytes(), protected)
        changed['resources'][0]['name'] = 'SharedButton'
        changed['resources'][0]['slice']['margins'] = [4, 3, 2, 2]
        changed['pages'][1]['nodes'].append({
            'id': 'copy', 'name': 'SecondPurchase', 'type': 'image', 'parent_id': None,
            'anchor': [1, 1], 'bbox': [-5.5, -6, 40, 20], 'resource_id': 'primary'})
        changed['pages'][0]['nodes'][0]['name'] = 'FooterGroup'
        status, saved = self.request('POST', '/api/layout', {'layout': changed, 'revision': restored['revision']})
        self.assertEqual(status, 200, saved)
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            confirmed_layout(self.project)
        status, confirmed = self.request('POST', '/api/layout', {
            'layout': changed, 'revision': saved['revision'], 'confirm': True})
        self.assertEqual(status, 200, confirmed)
        self.assertEqual(confirmed_layout(self.project), changed)

    def test_hierarchy_validation_rejects_cycles_and_invalid_resources(self) -> None:
        good = self.hierarchy_layout()
        self.assertEqual(set(validate_layout(self.project, good)), {'button.png', 'page.png'})
        for field, values in {
            'parent_id': ['first', 'label', 'buy', 'missing', [], 1],
            'anchor': [[0.2, 0], [True, 0], [0], 'center'],
            'name': ['', '\ninvalid', None],
            'resource_id': ['missing', [], None],
            'bbox': [[0, 0, 0, 2], [float('nan'), 0, 1, 2], [0, float('inf'), 1, 2], [True, 0, 1, 2]],
        }.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    layout = copy.deepcopy(good)
                    layout['pages'][0]['nodes'][1][field] = value
                    with self.assertRaises(ValueError):
                        validate_layout(self.project, layout)
        for margins in ([1, 1, 1], [True, 1, 1, 1], [-1, 0, 0, 0], [10, 10, 0, 0], [0, 0, 5, 5]):
            with self.subTest(margins=margins):
                layout = copy.deepcopy(good)
                layout['resources'][0]['slice']['margins'] = margins
                with self.assertRaisesRegex(ValueError, 'slice margins'):
                    validate_layout(self.project, layout)
        for mutation in ('duplicate-id', 'duplicate-path', 'group-asset', 'bad-type', 'resource-path'):
            with self.subTest(mutation=mutation):
                layout = copy.deepcopy(good)
                if mutation.startswith('duplicate'):
                    extra = copy.deepcopy(layout['resources'][0])
                    if mutation == 'duplicate-path':
                        extra['id'] = 'another-resource'
                    layout['resources'].append(extra)
                elif mutation == 'group-asset':
                    layout['pages'][0]['nodes'][0]['resource_id'] = 'primary'
                elif mutation == 'bad-type':
                    layout['resources'][0]['slice']['type'] = 'unknown'
                else:
                    layout['resources'][0]['asset'] = '../outside.png'
                with self.assertRaises(ValueError):
                    validate_layout(self.project, layout)
        good['pages'][0]['nodes'] = []
        self.assertEqual(set(validate_layout(self.project, good)), {'button.png', 'page.png'},
                         'empty pages keep the shared resource catalog')

    @unittest.skipUnless(shutil.which('node'), 'Node.js required for geometry checks')
    def test_hierarchy_model(self) -> None:
        node = shutil.which('node')
        assert node is not None
        result = subprocess.run([node, str(ROOT / 'tests/layout_model.cjs')],
                                capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS: layout migration', result.stdout)

    @unittest.skipUnless(shutil.which('node'), 'Node.js required for editor checks')
    def test_browser_logic(self) -> None:
        node = shutil.which('node')
        assert node is not None
        result = subprocess.run([node, str(ROOT / 'tests/layout_review_ui.cjs')],
                                capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS: composition editing', result.stdout)

    def write_delivery_approval(self, snapshot: dict, **changes) -> None:
        approval = {'gate': 'delivery', 'target': 'game-ui-package', 'source': 'user',
                    'quote': '这个版本可以交付。', 'recorded_at': '2026-01-01T00:00:00+00:00',
                    'layout_path': 'layout.json', 'layout_sha256': snapshot['layout_sha256'],
                    'images_sha256': snapshot['images_sha256'], **changes}
        contracts = self.project / 'contracts'
        contracts.mkdir(exist_ok=True)
        (contracts / 'approvals.yaml').write_text(json.dumps({'schema_version': 1, 'approvals': [approval]}))

    def test_delivery_approval_replaces_layout_click_and_tracks_versions(self) -> None:
        self.layout = self.hierarchy_layout()
        (self.project / 'layout-draft.json').write_text(json.dumps(self.layout))
        self.start_server()
        _, initial = self.request('GET', '/api/layout')
        status, saved = self.request('POST', '/api/layout', {
            'layout': self.layout, 'revision': initial['revision']})
        self.assertEqual(status, 200)
        self.assertFalse(saved['confirmed'])
        _, snapshot = self.request('GET', '/api/layout')
        self.write_delivery_approval(snapshot)
        self.assertEqual(confirmed_layout(self.project), self.layout)
        self.assertNotIn('confirmation', json.loads((self.project / 'layout.json').read_text()))
        self.assertTrue(self.request('GET', '/api/layout')[1]['confirmed'])
        status, saved = self.request('POST', '/api/layout', {
            'layout': self.layout, 'revision': snapshot['revision']})
        self.assertEqual(status, 200)
        self.assertTrue(saved['confirmed'], 'saving identical approved content must not request another click')
        self.start_server()
        self.assertTrue(self.request('GET', '/api/layout')[1]['confirmed'])

        for name, size in [('button.png', (20, 10)), ('page.png', (100, 80))]:
            with self.subTest(changed_image=name):
                path = self.project / name
                original = path.read_bytes()
                Image.new('RGBA', size, 'blue').save(path)
                with self.assertRaisesRegex(ValueError, 'images changed'):
                    confirmed_layout(self.project)
                self.assertFalse(self.request('GET', '/api/layout')[1]['confirmed'])
                path.write_bytes(original)

        changed = copy.deepcopy(self.layout)
        changed['pages'][0]['nodes'][-1]['text'] = '购买 300'
        _, current = self.request('GET', '/api/layout')
        status, saved = self.request('POST', '/api/layout', {
            'layout': changed, 'revision': current['revision']})
        self.assertEqual(status, 200)
        self.assertFalse(saved['confirmed'])
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            confirmed_layout(self.project)

    def test_delivery_approval_requires_user_evidence_and_exact_snapshot(self) -> None:
        (self.project / 'layout.json').write_text(json.dumps(self.layout))
        self.start_server()
        _, snapshot = self.request('GET', '/api/layout')
        for changes in [
            {'source': 'test'}, {'source': 'agent'}, {'gate': 'page-final'},
            {'quote': ' '}, {'quote': []}, {'target': ''}, {'recorded_at': None},
            {'layout_path': 'another-layout.json'}, {'layout_sha256': '0' * 64},
            {'images_sha256': '0' * 64}, {'layout_sha256': None}, {'images_sha256': None},
        ]:
            with self.subTest(changes=changes):
                self.write_delivery_approval(snapshot, **changes)
                with self.assertRaisesRegex(ValueError, 'not confirmed'):
                    confirmed_layout(self.project)
        self.write_delivery_approval(snapshot)
        self.assertEqual(confirmed_layout(self.project), self.layout)
        (self.project / 'layout-copy.json').write_text(json.dumps(self.layout))
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            confirmed_layout(self.project, 'layout-copy.json')
        self.write_delivery_approval(snapshot, layout_path='layout-copy.json')
        self.assertEqual(confirmed_layout(self.project, 'layout-copy.json'), self.layout)
        self.assertFalse(layout_confirmed(self.project, self.layout))

        for malformed in [': [', 'approvals: wrong-type', '[]']:
            with self.subTest(malformed=malformed):
                (self.project / 'contracts/approvals.yaml').write_text(malformed)
                with self.assertRaisesRegex(ValueError, 'approvals.yaml'):
                    confirmed_layout(self.project)

    def test_multipage_v3_page_relative_assets_and_hires_nine_slice_and_export(self) -> None:
        import urllib.request
        from export_engine_manifest import export_manifests
        from layout_review_server import layout_snapshot

        shared_dir = self.project / 'assets' / 'shared' / 'layers'
        shared_dir.mkdir(parents=True)
        Image.new('RGBA', (200, 120), 'green').save(shared_dir / 'shared_btn.png')
        page_dir = self.project / 'pages' / 'home'
        (page_dir / 'layers_1to1').mkdir(parents=True)
        Image.new('RGBA', (100, 60), 'green').save(page_dir / 'layers_1to1' / 'btn.png')

        page_layout = {
            'schema_version': 3,
            'screen_id': 'home',
            'canvas': {'width': 400, 'height': 300},
            'coordinateOrigin': 'top-left',
            'layers': [
                {
                    'zIndex': 1, 'id': 'btn_hires_margins',
                    'file': 'layers_1to1/btn.png',
                    'hires_file': '../../assets/shared/layers/shared_btn.png',
                    'x': 20, 'y': 20, 'width': 100, 'height': 60,
                    'slice': {'type': '9-slice', 'margins': [40, 40, 24, 24]},
                },
                {
                    'zIndex': 2, 'id': 'btn_bare_slice',
                    'file': '../../assets/shared/layers/shared_btn.png',
                    'x': 150, 'y': 20, 'width': 100, 'height': 60,
                    'slice': {'type': '9-slice'},
                },
            ],
        }
        (page_dir / 'layout.json').write_text(json.dumps(page_layout))
        index_layout = {
            'schema_version': 3,
            'pages': [{'page_id': 'home', 'layout_path': 'pages/home/layout.json'}],
        }
        (self.project / 'layout.json').write_text(json.dumps(index_layout))
        self.layout = index_layout

        # Validate + snapshot + HTTP GET /api/layout + GET /api/image all handle multi-page relative paths & hi-res margins.
        files = validate_layout(self.project, index_layout)
        self.assertIn('pages/home/layers_1to1/btn.png', files)
        l_sha, i_sha = layout_snapshot(self.project, index_layout)
        self.write_delivery_approval({'layout_sha256': l_sha, 'images_sha256': i_sha})

        self.start_server()
        status, state = self.request('GET', '/api/layout')
        self.assertEqual(status, 200, state)
        self.assertEqual(state['asset_sizes'].get('pages/home/layers_1to1/btn.png'), [100, 60])
        with urllib.request.urlopen(f"{self.origin}/api/image?path=pages/home/layers_1to1/btn.png", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertTrue(resp.read().startswith(b'\x89PNG'))

        # Export independent v3 scales hi-res 9-slice [40,40,24,24] down 0.5x -> [20,20,12,12] and emits relative texture.
        (self.project / 'contracts' / 'atlas-contract.yaml').write_text('schema_version: 1\natlases: []\n')
        exp_contract = self.project / 'contracts' / 'export-contract.yaml'
        exp_contract.write_text(json.dumps({
            'schema_version': 1, 'project_id': self.project.name, 'status': 'draft',
            'source_atlas_id': None, 'layout_path': 'layout.json',
            'targets': [{'engine': 'unity', 'format': 'json-manifest', 'manifest_path': 'exports/unity/home.json', 'native_project_files': False}],
            'review': {'complete': True},
        }))
        export_manifests(self.project, self.project / 'contracts' / 'atlas-contract.yaml', exp_contract, force=True)
        unity_data = json.loads((self.project / 'exports/unity/home.json').read_text())
        hires_p = next(p for p in unity_data['pages']['home']['placements'] if p['id'] == 'btn_hires_margins')
        self.assertEqual(hires_p['texture'], 'pages/home/layers_1to1/btn.png')
        hires_s = next(s for s in unity_data['pages']['home']['sprites'] if s['name'] == 'btn_hires_margins')
        self.assertEqual(hires_s['border'], [20, 12, 20, 12])


if __name__ == '__main__':
    unittest.main()
