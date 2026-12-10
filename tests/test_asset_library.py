"""Pages are reviewed one at a time and reuse assets through the project library."""
from __future__ import annotations

import copy
import hashlib
import http.client
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

import yaml
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from asset_library import build_library, load_library, reference_key  # type: ignore[import-not-found] # noqa: E402
from prepare_sprite_reuse import prepare_reuse  # type: ignore[import-not-found] # noqa: E402
from split_sprite_sheet import SplitSettings, split_sprite_sheet  # type: ignore[import-not-found] # noqa: E402

BUTTON = (20, 12)


def button_image() -> Image.Image:
    image = Image.new('RGBA', BUTTON, (220, 60, 50, 255))
    ImageDraw.Draw(image).rectangle((6, 3, 13, 8), fill=(250, 240, 230, 255))
    return image


def make_shared_pack(root: Path, name: str = 'shared', component: str = 'close_button') -> Path:
    """Cut a one-button sheet the way a shared-asset batch is cut; returns its manifest."""
    sheet = root / f'{name}.png'
    canvas = Image.new('RGBA', (40, 30), (0, 0, 0, 0))
    canvas.paste(button_image(), (10, 9))
    canvas.save(sheet)
    split_sprite_sheet(
        sheet, root / name, root / f'{name}.zip', SplitSettings(padding=0, min_area=4),
        semantic_items=[{'semantic_name': f'{component}_normal', 'component_id': component, 'state': 'normal'}],
    )
    return root / name / 'sprite-manifest.yaml'


def make_page(path: Path, background: str) -> None:
    page = Image.new('RGBA', (120, 60), background)
    page.paste(button_image(), (90, 5))
    ImageDraw.Draw(page).ellipse((10, 20, 40, 50), fill=(40, 160, 90, 255))
    page.save(path)


class AssetLibraryTests(unittest.TestCase):
    def test_library_lists_each_component_state_once(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shared = make_shared_pack(root)
            library_path = root / 'asset-library.json'
            build_library(library_path, [('home-v1', shared)])
            library = load_library(library_path)

            self.assertEqual(list(library), ['close_button@normal'])
            asset = library['close_button@normal']
            self.assertEqual((asset['origin'], asset['path'], asset['dimensions']),
                             ('home-v1', 'shared/close_button_normal.png', list(BUTTON)))
            self.assertEqual(asset['file'], (root / 'shared' / 'close_button_normal.png').resolve())

            # The same component exported from a second place is exactly what the library prevents.
            again = make_shared_pack(root, 'home')
            with self.assertRaisesRegex(ValueError, "'page-v1' and 'home'"):
                build_library(root / 'other.json', [('page-v1', shared), ('home', again)])

        self.assertEqual(reference_key({'component_id': 'close_button'}), 'close_button')
        for malformed in ('close_button', {'component_id': 'close-button'}, {'component_id': 'Close Button'}, {'component_id': 'a', 'state': ''},
                          {'component_id': 'a', 'path': 'x.png'}):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                reference_key(malformed)

    def test_shared_assets_are_not_promoted_without_a_human_batch_approval(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest_path = make_shared_pack(root)
            manifest = yaml.safe_load(manifest_path.read_text())
            manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))
            library_path = root / "asset-library.json"

            with self.assertRaisesRegex(ValueError, "missing user shared-assets approval"):
                build_library(library_path, [("shared-v1", manifest_path)])

            self.assertFalse(library_path.exists())


    def test_library_requires_a_current_user_result_for_the_exact_batch(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest_path = make_shared_pack(root)
            manifest = yaml.safe_load(manifest_path.read_text())
            manifest["items"][0]["variant"] = "normal"
            manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))
            item = manifest["items"][0]
            candidate = manifest_path.parent / item["path"]
            reference = root / "shared.png"
            digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
            review_manifest = root / "shared-review.json"
            review = {"project_id": root.name, "items": [{
                "id": "review-1", "index": 1, "resource_id": item["id"], "name": item["id"],
                "variant": item["variant"], "component_id": item["component_id"], "state": item["state"],
                "reference": {"path": reference.relative_to(root).as_posix(), "sha256": digest(reference), "size": list(Image.open(reference).size)},
                "candidate": {"path": candidate.relative_to(root).as_posix(), "sha256": digest(candidate), "size": list(Image.open(candidate).size)},
            }]}
            review_manifest.write_text(json.dumps(review))
            from shared_resource_review import load_batch  # noqa: E402
            batch = load_batch(review_manifest, root / "shared-review.html", root)
            batch_item = batch["items"][0]
            result = {
                "type": "shared-resource-human-review", "submitted_at": "2026-01-01T00:00:00Z",
                "batch_id": batch["batch_id"], "project_id": root.name,
                "items": [{
                    "id": batch_item["id"], "index": batch_item["index"], "name": batch_item.get("name"),
                    "resource_id": batch_item["resource_id"], "variant": batch_item.get("variant"), "status": "pass",
                    "reference": {"sha256": batch_item["reference"]["sha256"]},
                    "candidate": {"sha256": batch_item["candidate"]["sha256"]},
                }],
            }
            result_path = root / "shared-review-result.json"
            result_path.write_text(json.dumps(result))
            contracts = root / "contracts"
            contracts.mkdir()
            (contracts / "approvals.yaml").write_text(yaml.safe_dump({"approvals": [{
                "gate": "shared-assets", "target": "shared-v1", "quote": "通过",
                "recorded_at": "2026-01-01", "review_manifest": "shared-review.json",
                "review_result": "shared-review-result.json",
            }]}, allow_unicode=True))

            build_library(root / "asset-library.json", [("shared-v1", manifest_path)])
            manifest["items"][0]["variant"] = "hover"
            manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))
            with self.assertRaisesRegex(ValueError, "no passing review for this PNG and variant"):
                build_library(root / "wrong-variant.json", [("shared-v1", manifest_path)])
            manifest["items"][0]["variant"] = "normal"
            manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))
            result["items"][0]["candidate"]["sha256"] = "0" * 64
            result_path.write_text(json.dumps(result))
            with self.assertRaisesRegex(ValueError, "mismatched shared review item"):
                build_library(root / "changed.json", [("shared-v1", manifest_path)])
    def test_draft_reuses_labelled_library_assets_and_only_suggests_lookalikes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            build_library(root / 'asset-library.json', [('home-v1', make_shared_pack(root))])
            library = load_library(root / 'asset-library.json')
            make_page(root / 'shop.png', '#16202e')
            page = Image.open(root / 'shop.png')
            page.paste(button_image(), (60, 5))
            data = {'image_size': [120, 60], 'regions': [
                {'region_id': 'close', 'bbox': [90, 5, 20, 12], 'component_id': 'close_button', 'state': 'normal'},
                {'region_id': 'close_again', 'bbox': [0, 0, 5, 5], 'role': 'exclude', 'asset_ref': 'close'},
                {'region_id': 'unlabelled', 'bbox': [60, 5, 20, 12]},
                {'region_id': 'pressed', 'bbox': [60, 40, 20, 12], 'component_id': 'close_button', 'state': 'pressed'},
                {'region_id': 'badge', 'bbox': [10, 20, 31, 31]},
            ]}
            before = copy.deepcopy(data)

            output, report = prepare_reuse(page, data, library)

            self.assertEqual(data, before)
            reference = {'component_id': 'close_button', 'state': 'normal'}
            close, again, unlabelled, pressed, badge = output['regions']
            self.assertEqual((close['role'], close['library_ref']), ('exclude', reference))
            self.assertEqual((again['library_ref'], 'asset_ref' in again), (reference, False))
            # Looking the same is not enough to stop exporting; a different state never matches.
            for kept in (unlabelled, pressed, badge):
                self.assertEqual((kept['role'], 'library_ref' in kept), ('export', False))
            self.assertEqual(report['library_reused'], [{
                'library_ref': reference, 'match': 'component_identity', 'origin': 'home-v1',
                'region_ids': ['close', 'close_again'],
            }])
            self.assertEqual([(c['region_id'], c['library_ref'], c['requires_review'])
                              for c in report['library_candidates']], [('unlabelled', reference, True)])

    def test_cut_resolves_library_instances_into_placements(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            build_library(root / 'asset-library.json', [('page-v1', make_shared_pack(root))])
            library = load_library(root / 'asset-library.json')
            make_page(root / 'shop.png', '#16202e')
            reference = {'component_id': 'close_button', 'state': 'normal'}
            regions = {'image_size': [120, 60], 'regions': [
                {'region_id': 'badge', 'bbox': [10, 20, 31, 31]},
                {'region_id': 'close', 'bbox': [90, 5, 20, 12], 'role': 'exclude', 'library_ref': reference},
            ]}

            def cut(data: dict, name: str, shared: dict | None = library) -> dict:
                return split_sprite_sheet(root / 'shop.png', root / name, root / f'{name}.zip',
                                          SplitSettings(mode='alpha'), regions=data, library=shared)

            manifest = cut(regions, 'items')
            self.assertEqual([item['id'] for item in manifest['items']], ['element_001'])
            placement = manifest['placements'][1]
            self.assertEqual(
                {k: placement[k] for k in ('role', 'asset_ref', 'library_ref', 'component_id', 'state',
                                           'asset_path', 'asset_dimensions')},
                {'role': 'exclude', 'asset_ref': None, 'library_ref': reference, 'component_id': 'close_button',
                 'state': 'normal', 'asset_path': 'shared/close_button_normal.png', 'asset_dimensions': list(BUTTON)},
            )
            self.assertEqual(placement['layout']['anchor_position'], [100.0, 17])

            def changed(**fields: object) -> dict:
                data = copy.deepcopy(regions)
                data['regions'][1].update(fields)
                return data

            for data, shared, expected in (
                (regions, None, 'pass the asset library'),
                (changed(library_ref={'component_id': 'back_button'}), library, 'missing from the library: back_button'),
                (changed(role='export'), library, 'library_ref belongs on an exclusion region'),
                (changed(asset_ref='badge'), library, 'library_ref belongs on an exclusion region'),
                (changed(library_ref='close_button'), library, 'library_ref must be a mapping'),
            ):
                with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                    cut(data, 'refused', shared)
                self.assertFalse((root / 'refused').exists())

    def test_each_page_is_reviewed_and_confirmed_on_its_own(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shared = make_shared_pack(root)
            built = subprocess.run(
                [sys.executable, str(ROOT / 'scripts' / 'asset_library.py'), '--output', str(root / 'asset-library.json'),
                 '--manifest', f'page-v1={shared}'], capture_output=True, text=True, timeout=30, check=False,
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            make_page(root / 'home.png', '#203040')
            make_page(root / 'shop.png', '#16202e')
            badge = {'region_id': 'badge', 'bbox': [10, 20, 31, 31], 'role': 'export'}
            (root / 'shop-draft.json').write_text(json.dumps({'image_size': [120, 60], 'regions': [
                badge,
                {'region_id': 'close', 'bbox': [90, 5, 20, 12], 'component_id': 'close_button', 'state': 'normal'},
            ]}))
            (root / 'review-pages.json').write_text(json.dumps({'library': 'asset-library.json', 'pages': [
                {'id': 'home', 'title': '首页', 'source': 'home.png', 'regions': 'home.regions.json'},
                {'id': 'shop', 'title': '商店', 'source': 'shop.png', 'regions': 'shop.regions.json',
                 'draft': 'shop-draft.json'},
            ]}, ensure_ascii=False))
            process = subprocess.Popen(
                [sys.executable, str(ROOT / 'scripts' / 'sprite_review_server.py'), '--pages', str(root / 'review-pages.json')],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            self.addCleanup(process.kill)
            assert process.stdout is not None
            base = process.stdout.readline().strip().removeprefix('Open: ').rstrip('/')
            connection = http.client.HTTPConnection('127.0.0.1', int(base.rsplit(':', 1)[1]), timeout=5)
            headers = {'Content-Type': 'application/json', 'Origin': base}

            def get(path: str) -> tuple[int, bytes]:
                connection.request('GET', path)
                response = connection.getresponse()
                return response.status, response.read()

            def post(page: str, body: dict) -> tuple[int, dict]:
                connection.request('POST', f'/api/regions?page={page}', json.dumps(body), headers)
                response = connection.getresponse()
                return response.status, json.loads(response.read())

            def pages() -> list[tuple[str, bool, int]]:
                listing = json.loads(get('/api/pages?page=shop')[1])
                self.assertEqual(listing['current'], 'shop')
                return [(page['id'], page['confirmed'], page['region_count']) for page in listing['pages']]

            def cut(*extra: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [sys.executable, str(ROOT / 'scripts' / 'split_sprite_sheet.py'), str(root / 'shop.png'), '--mode', 'alpha',
                     '--regions', str(root / 'shop.regions.json'), '--output-dir', str(root / 'shop-items'),
                     '--zip', str(root / 'shop.zip'), *extra], capture_output=True, text=True, timeout=30, check=False,
                )

            self.assertEqual(pages(), [('home', False, 0), ('shop', False, 2)])
            key = 'close_button@normal'
            self.assertEqual([asset['key'] for asset in json.loads(get('/api/library')[1])['assets']], [key])
            self.assertEqual(get(f'/api/library/image?key={quote(key)}'),
                             (200, (root / 'shared' / 'close_button_normal.png').read_bytes()))
            for bad in ('missing', quote('../shop.png'), quote(str(root / 'shop.png'))):
                self.assertEqual(get(f'/api/library/image?key={bad}')[0], 404)
            self.assertEqual(get('/api/regions?page=nowhere')[0], 404)
            self.assertEqual(json.loads(get('/api/regions?page=home')[1])['regions'],
                             {'image_size': [120, 60], 'regions': []})

            # The shop draft arrives with its labelled close button already pointing at the library.
            reference = {'component_id': 'close_button', 'state': 'normal'}
            draft = json.loads(get('/api/regions?page=shop')[1])['regions']
            self.assertEqual([(r['region_id'], r['role'], r.get('library_ref')) for r in draft['regions']],
                             [('badge', 'export', None), ('close', 'exclude', reference)])

            status, result = post('shop', {**draft, 'confirm': True})
            self.assertEqual((status, result['confirmed']), (200, True))
            self.assertEqual(json.loads((root / 'shop.regions.json').read_text())['confirmation']['source'], 'shop.png')
            self.assertFalse((root / 'home.regions.json').exists())
            self.assertEqual(pages(), [('home', False, 0), ('shop', True, 2)])

            refused = cut()
            self.assertEqual(refused.returncode, 2)
            self.assertIn('pass the asset library', refused.stdout)
            accepted = cut('--library', str(root / 'asset-library.json'))
            self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
            placements = yaml.safe_load((root / 'shop-items' / 'sprite-manifest.yaml').read_text())['placements']
            self.assertEqual((placements[1]['library_ref'], placements[1]['asset_path']),
                             (reference, 'shared/close_button_normal.png'))

            # A draft may still name an asset the library lacks; a confirmation may not.
            dangling = {'image_size': [120, 60], 'regions': [
                badge, {'region_id': 'close', 'bbox': [90, 5, 20, 12], 'role': 'exclude',
                        'library_ref': {'component_id': 'back_button'}},
            ]}
            status, result = post('shop', {**dangling, 'confirm': True})
            self.assertEqual((status, result['error']), (400, 'library asset not found: back_button'))
            self.assertEqual(pages()[1], ('shop', True, 2))
            self.assertEqual(post('shop', dangling)[0], 200)
            self.assertEqual(pages()[1], ('shop', False, 2))
            connection.close()
            process.terminate()
            process.communicate(timeout=5)


    def test_a_page_marks_a_shared_component_that_other_pages_reference_before_it_exists(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_page(root / 'home.png', '#203040')
            make_page(root / 'shop.png', '#16202e')
            gem = {'region_id': 'gem', 'bbox': [10, 20, 31, 31], 'role': 'export', 'name': '宝石',
                   'component_id': 'gem_icon', 'state': 'normal', 'shared': True}
            home = {'image_size': [120, 60], 'regions': [gem]}
            # No library key and no library file yet: the default sits beside review-pages.json.
            (root / 'review-pages.json').write_text(json.dumps({'pages': [
                {'id': 'home', 'title': '首页', 'source': 'home.png', 'regions': 'home.regions.json'},
                {'id': 'shop', 'title': '商店', 'source': 'shop.png', 'regions': 'shop.regions.json'},
            ]}, ensure_ascii=False))
            process = subprocess.Popen(
                [sys.executable, str(ROOT / 'scripts' / 'sprite_review_server.py'), '--pages', str(root / 'review-pages.json')],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            self.addCleanup(process.kill)
            assert process.stdout is not None
            base = process.stdout.readline().strip().removeprefix('Open: ').rstrip('/')
            connection = http.client.HTTPConnection('127.0.0.1', int(base.rsplit(':', 1)[1]), timeout=5)
            headers = {'Content-Type': 'application/json', 'Origin': base}

            def get(path: str) -> tuple[int, bytes]:
                connection.request('GET', path)
                response = connection.getresponse()
                return response.status, response.read()

            def post(page: str, body: dict) -> tuple[int, dict]:
                connection.request('POST', f'/api/regions?page={page}', json.dumps(body), headers)
                response = connection.getresponse()
                return response.status, json.loads(response.read())

            def shared() -> dict:
                status, body = get('/api/library')
                self.assertEqual(status, 200)
                return json.loads(body)

            self.assertEqual(shared(), {'assets': [], 'marks': [], 'references': []})
            self.assertEqual(post('home', home)[0], 200)
            listing = shared()
            self.assertEqual([(m['key'], m['page'], m['title'], m['bbox'], m['confirmed'], m['in_library'])
                              for m in listing['marks']], [('gem_icon@normal', 'home', '首页', [10, 20, 31, 31], False, False)])

            # The pending component is previewed from its source page.
            status, body = get('/api/crop?page=home&bbox=10,20,31,31&size=240')
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(body)) as crop:
                self.assertEqual(crop.size, (31, 31))
            status, body = get('/api/crop?page=home&bbox=0,0,120,60&size=40')
            with Image.open(io.BytesIO(body)) as crop:
                self.assertEqual(crop.size, (40, 20))
            for bad in ('/api/crop?page=home&bbox=100,50,30,30', '/api/crop?page=home&bbox=a,b,c,d', '/api/crop?page=home'):
                self.assertEqual(get(bad)[0], 400)
            self.assertEqual(get('/api/crop?page=nowhere&bbox=0,0,5,5')[0], 404)

            # Another page references it at once and may confirm; it may not mark the same component again.
            reference = {'component_id': 'gem_icon', 'state': 'normal'}
            shop = {'image_size': [120, 60], 'regions': [
                {'region_id': 'close', 'bbox': [90, 5, 20, 12], 'role': 'export'},
                {'region_id': 'gem_copy', 'bbox': [10, 20, 31, 31], 'role': 'exclude', 'library_ref': reference},
            ]}
            status, result = post('shop', {**shop, 'confirm': True})
            self.assertEqual((status, result['confirmed']), (200, True))
            self.assertEqual(shared()['references'],
                             [{'key': 'gem_icon@normal', 'page': 'shop', 'title': '商店', 'region_ids': ['gem_copy']}])
            twice = copy.deepcopy(shop)
            twice['regions'][0].update(component_id='gem_icon', state='normal', shared=True)
            status, result = post('shop', twice)
            self.assertEqual(status, 400)
            self.assertIn('已在「首页」标记', result['error'])

            # While shop references it, home may not unmark, rename, exclude or delete it.
            stamp = json.loads((root / 'home.regions.json').read_text())
            for change in ({'shared': False}, {'component_id': 'gem_badge'}, {'state': 'pressed'},
                           {'role': 'exclude', 'shared': False}, None):
                with self.subTest(change=change):
                    body = {'image_size': [120, 60], 'regions': [] if change is None else [{**gem, **change}]}
                    status, result = post('home', body)
                    self.assertEqual(status, 409)
                    self.assertIn('仍被「商店」（1 处）引用', result['error'])
                    self.assertEqual(result['blocked'], [{'key': 'gem_icon@normal', 'pages': [
                        {'page': 'shop', 'title': '商店', 'region_ids': ['gem_copy']}]}])
                    self.assertEqual(json.loads((root / 'home.regions.json').read_text()), stamp)

            # The first-round cut of shop waits for nothing but says the reference is pending.
            def cut(*extra: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [sys.executable, str(ROOT / 'scripts' / 'split_sprite_sheet.py'), str(root / 'shop.png'), '--mode', 'alpha',
                     '--regions', str(root / 'shop.regions.json'), '--output-dir', str(root / 'shop-items'),
                     '--zip', str(root / 'shop.zip'), '--force', *extra], capture_output=True, text=True, timeout=30, check=False,
                )

            refused = cut()
            self.assertEqual(refused.returncode, 2)
            self.assertIn('--allow-pending-shared', refused.stdout)
            accepted = cut('--allow-pending-shared')
            self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
            manifest = yaml.safe_load((root / 'shop-items' / 'sprite-manifest.yaml').read_text())
            self.assertEqual(manifest['pending_shared'], ['gem_icon@normal'])
            self.assertEqual({k: manifest['placements'][1][k] for k in ('library_ref', 'component_id', 'state', 'pending')},
                             {'library_ref': reference, 'component_id': 'gem_icon', 'state': 'normal', 'pending': True})

            # The shared batch is generated and the library rebuilt; the server reads it without a restart.
            built = subprocess.run(
                [sys.executable, str(ROOT / 'scripts' / 'asset_library.py'), '--output', str(root / 'asset-library.json'),
                 '--manifest', f'page-v2={make_shared_pack(root, "shared-v2", "gem_icon")}'],
                capture_output=True, text=True, timeout=30, check=False,
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            listing = shared()
            self.assertEqual([a['key'] for a in listing['assets']], ['gem_icon@normal'])
            self.assertTrue(listing['marks'][0]['in_library'])
            self.assertEqual(get('/api/library/image?key=gem_icon%40normal')[0], 200)
            # A new mark cannot claim a component that the library already holds; the source may now drop its mark.
            status, result = post('shop', twice)
            self.assertEqual(status, 400)
            self.assertIn('素材库已有 gem_icon@normal', result['error'])
            self.assertEqual(post('home', {'image_size': [120, 60], 'regions': [{**gem, 'shared': False}]})[0], 200)

            again = cut('--library', str(root / 'asset-library.json'))
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            manifest = yaml.safe_load((root / 'shop-items' / 'sprite-manifest.yaml').read_text())
            self.assertNotIn('pending_shared', manifest)
            self.assertEqual(manifest['placements'][1]['asset_path'], 'shared-v2/gem_icon_normal.png')
            connection.close()
            process.terminate()
            process.communicate(timeout=5)

    def test_cut_records_shared_marks_and_rejects_malformed_ones(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_page(root / 'home.png', '#203040')
            gem = {'region_id': 'gem', 'bbox': [10, 20, 31, 31], 'component_id': 'gem_icon', 'shared': True}
            regions = {'image_size': [120, 60], 'regions': [gem, {'region_id': 'close', 'bbox': [90, 5, 20, 12]}]}

            def cut(data: dict, name: str, library: dict | None = None) -> dict:
                return split_sprite_sheet(root / 'home.png', root / name, root / f'{name}.zip',
                                          SplitSettings(mode='alpha'), regions=data, library=library)

            manifest = cut(regions, 'pending')
            self.assertEqual(manifest['items'][1]['shared'], True)
            self.assertEqual((manifest['placements'][0]['shared'], manifest['placements'][0]['pending']), (True, True))
            self.assertEqual(manifest['pending_shared'], ['gem_icon'])
            build_library(root / 'asset-library.json', [('page-v2', make_shared_pack(root, 'shared-v2', 'gem_icon'))])
            library = load_library(root / 'asset-library.json')
            stored = copy.deepcopy(regions)
            stored['regions'][0]['state'] = 'normal'
            manifest = cut(stored, 'stored', library)
            self.assertEqual(manifest['placements'][0]['asset_path'], 'shared-v2/gem_icon_normal.png')
            self.assertNotIn('pending', manifest['placements'][0])
            self.assertNotIn('pending_shared', manifest)

            for change, expected in (
                ({'shared': 'yes'}, 'shared must be true or false'),
                ({'role': 'exclude'}, 'must be an export region with component_id'),
                ({'component_id': None}, 'component_id must use snake_case'),
            ):
                data = copy.deepcopy(regions)
                data['regions'][0].update(change)
                if change.get('component_id', '') is None:
                    del data['regions'][0]['component_id']
                    expected = 'must be an export region with component_id'
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, expected):
                    cut(data, 'refused')
            twice = copy.deepcopy(regions)
            twice['regions'][1].update(component_id='gem_icon', shared=True)
            with self.assertRaisesRegex(ValueError, 'marked on more than one region'):
                cut(twice, 'refused')

    def test_draft_reuse_keeps_a_shared_mark_as_the_one_export(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_page(root / 'shop.png', '#16202e')
            page = Image.open(root / 'shop.png')
            page.paste(button_image(), (60, 5))
            data = {'image_size': [120, 60], 'regions': [
                {'region_id': 'first', 'bbox': [60, 5, 20, 12], 'state': 'normal'},
                {'region_id': 'marked', 'bbox': [90, 5, 20, 12], 'component_id': 'close_button', 'state': 'normal',
                 'shared': True},
            ]}
            output, report = prepare_reuse(page, data)
            first, marked = output['regions']
            self.assertEqual((first['role'], first['asset_ref']), ('exclude', 'marked'))
            self.assertEqual((marked['role'], marked['shared']), ('export', True))
            self.assertEqual([(r['region_id'], r['asset_ref']) for r in report['reused_regions']], [('first', 'marked')])
            # Once the library holds it, the mark gives way to a plain reference.
            build_library(root / 'asset-library.json', [('page-v1', make_shared_pack(root))])
            output, _ = prepare_reuse(page, data, load_library(root / 'asset-library.json'))
            self.assertEqual({k: output['regions'][1].get(k) for k in ('role', 'shared', 'library_ref')},
                             {'role': 'exclude', 'shared': None,
                              'library_ref': {'component_id': 'close_button', 'state': 'normal'}})

    def test_direct_layer_split_from_shared_dir_builds_library_without_legacy_review(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / 'multipage-project'
            shared_dir = project / 'assets' / 'shared' / 'layers'
            shared_dir.mkdir(parents=True)
            button_image().save(shared_dir / 'shared_btn_green.png')
            Image.new('RGBA', (32, 32), (255, 210, 40, 255)).save(shared_dir / 'shared_icon_coin.png')

            manifest_path = project / 'shared_manifest.json'
            manifest_path.write_text(json.dumps({
                'schema_version': 1,
                'project_id': 'multipage-project',
                'shared_assets': [
                    {
                        'id': 'shared_btn_green',
                        'file': 'assets/shared/layers/shared_btn_green.png',
                        'category': 'button',
                        'donor_page': 'home',
                        'used_in_pages': ['home', 'stamina'],
                        'slice_type': '9-slice',
                    },
                    {
                        'id': 'shared_icon_coin',
                        'file': 'assets/shared/layers/shared_icon_coin.png',
                        'category': 'icon',
                        'donor_page': 'home',
                        'used_in_pages': ['home', 'shop'],
                        'slice_type': '1:1',
                    },
                ],
            }), encoding='utf-8')

            out_lib = project / 'contracts' / 'asset-library.json'
            proc = subprocess.run(
                [
                    sys.executable, str(ROOT / 'scripts' / 'asset_library.py'),
                    'build',
                    '--output', str(out_lib),
                    '--from-shared-dir', str(shared_dir),
                    '--shared-manifest', str(manifest_path),
                ],
                capture_output=True, text=True, timeout=30, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue(out_lib.is_file())
            raw = json.loads(out_lib.read_text(encoding='utf-8'))
            self.assertEqual(raw['mode'], 'direct-layer-split')
            library = load_library(out_lib)
            self.assertEqual(sorted(library.keys()), ['shared_btn_green', 'shared_icon_coin'])
            self.assertEqual(library['shared_btn_green']['donor_page'], 'home')
            self.assertEqual(library['shared_btn_green']['dimensions'], list(BUTTON))
            self.assertEqual(library['shared_btn_green']['file'], (shared_dir / 'shared_btn_green.png').resolve())

            # When shared-review/manifest.json IS explicitly created, check_shared_reviews enforces review strictly!
            from asset_library import check_shared_reviews  # noqa: E402
            check_shared_reviews(project, raw['assets'])
            (project / 'shared-review').mkdir()
            (project / 'shared-review' / 'manifest.json').write_text(json.dumps({'project_id': project.name, 'items': []}))
            with self.assertRaisesRegex(ValueError, 'missing user shared-assets approval'):
                check_shared_reviews(project, raw['assets'])

            # Optional shared-review manifest + candidate SHA256 verification works cleanly in direct-layer-split mode too.
            from shared_resource_review import load_batch  # noqa: E402
            digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
            ref_png = shared_dir / 'shared_icon_coin.png'
            btn_png = shared_dir / 'shared_btn_green.png'
            for item in raw['assets']:
                item['batch_id'] = 'batch-v1'
            btn_meta = next(a for a in raw['assets'] if a['name'] == 'shared_btn_green')
            coin_meta = next(a for a in raw['assets'] if a['name'] == 'shared_icon_coin')
            batch_file = project / 'shared-review.json'
            batch_file.write_text(json.dumps({
                'project_id': project.name,
                'items': [
                    {
                        'id': 'b1', 'index': 1, 'resource_id': 'shared_btn_green', 'name': 'shared_btn_green',
                        'component_id': btn_meta.get('component_id'), 'state': btn_meta.get('state'),
                        'reference': {'path': ref_png.relative_to(project).as_posix(), 'sha256': digest(ref_png), 'size': list(Image.open(ref_png).size)},
                        'candidate': {'path': btn_png.relative_to(project).as_posix(), 'sha256': digest(btn_png), 'size': list(Image.open(btn_png).size)},
                    },
                    {
                        'id': 'b2', 'index': 2, 'resource_id': 'shared_icon_coin', 'name': 'shared_icon_coin',
                        'component_id': coin_meta.get('component_id'), 'state': coin_meta.get('state'),
                        'reference': {'path': ref_png.relative_to(project).as_posix(), 'sha256': digest(ref_png), 'size': list(Image.open(ref_png).size)},
                        'candidate': {'path': ref_png.relative_to(project).as_posix(), 'sha256': digest(ref_png), 'size': list(Image.open(ref_png).size)},
                    },
                ],
            }))
            batch_obj = load_batch(batch_file, project / 'shared-review.html', project)
            result_obj = {
                'type': 'shared-resource-human-review', 'submitted_at': '2026-12-10T00:00:00Z',
                'batch_id': batch_obj['batch_id'], 'project_id': project.name,
                'items': [
                    {
                        'id': it['id'], 'index': it['index'], 'name': it.get('name'),
                        'resource_id': it['resource_id'], 'status': 'pass',
                        'reference': {'sha256': it['reference']['sha256']},
                        'candidate': {'sha256': it['candidate']['sha256']},
                    }
                    for it in batch_obj['items']
                ],
            }
            (project / 'shared-review-result.json').write_text(json.dumps(result_obj))
            contracts_dir = project / 'contracts'
            contracts_dir.mkdir(exist_ok=True)
            (contracts_dir / 'approvals.yaml').write_text(yaml.safe_dump({
                'schema_version': 1, 'project_id': project.name,
                'approvals': [{'gate': 'shared-assets', 'target': 'batch-v1', 'quote': '一致', 'recorded_at': '2026-12-10',
                               'review_manifest': 'shared-review.json', 'review_result': 'shared-review-result.json'}],
            }, allow_unicode=True))
            check_shared_reviews(project, raw['assets'])
            result_obj['items'][0]['candidate']['sha256'] = '0' * 64
            (project / 'shared-review-result.json').write_text(json.dumps(result_obj))
            with self.assertRaisesRegex(ValueError, 'mismatched shared review item'):
                check_shared_reviews(project, raw['assets'])

    def test_from_shared_dir_normalizes_hyphenated_filenames_without_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp) / 'shared'
            shared.mkdir()
            Image.new('RGBA', BUTTON, 'cyan').save(shared / 'shared-btn-close.png')
            out_lib = Path(tmp) / 'asset-library.json'
            proc = subprocess.run(
                [sys.executable, str(ROOT / 'scripts' / 'asset_library.py'), 'build', '--from-shared-dir', str(shared), '--output', str(out_lib)],
                capture_output=True, text=True, timeout=30, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            lib = load_library(out_lib)
            self.assertIn('shared_btn_close', lib)

if __name__ == '__main__':
    unittest.main()
