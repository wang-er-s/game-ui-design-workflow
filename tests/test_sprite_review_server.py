from __future__ import annotations

import http.client
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import yaml
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import sprite_review_server as review  # noqa: E402


class SpriteReviewServerTests(unittest.TestCase):
    def test_saves_and_reloads_confirmed_regions(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'source.png'
            target = root / 'project' / 'regions.json'
            Image.new('RGBA', (30, 20), 'red').save(source)
            process = subprocess.Popen(
                [sys.executable, str(ROOT / 'scripts' / 'sprite_review_server.py'),
                 str(source), '--regions', str(target)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            self.addCleanup(process.kill)
            assert process.stdout is not None
            base = process.stdout.readline().strip().removeprefix('Open: ').rstrip('/')
            data = {'image_size': [30, 20], 'regions': [
                {'region_id': 'resource_first', 'bbox': [2, 3, 10, 8], 'role': 'export',
                 'name': '资源栏', 'component_id': 'resource_bar'},
                {'region_id': 'resource_second', 'bbox': [15, 3, 10, 8], 'role': 'exclude',
                 'asset_ref': 'resource_first'},
            ]}
            port = int(base.rsplit(':', 1)[1])
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            headers = {'Content-Type': 'application/json', 'Origin': base}
            connection.request('POST', '/api/regions', json.dumps(data), headers)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.read())['path'], str(target.resolve()))
            self.assertEqual(json.loads(target.read_text()), data)
            connection.request('GET', '/api/regions')
            response = connection.getresponse()
            self.assertEqual(json.loads(response.read())['regions'], data)
            invalid = {'image_size': [30, 20], 'regions': [{'bbox': [29, 0, 2, 2]}]}
            connection.request('POST', '/api/regions', json.dumps(invalid), headers)
            response = connection.getresponse()
            self.assertEqual(response.status, 400)
            response.read()
            for invalid in (
                {'image_size': [30, 20], 'regions': [{'bbox': [1, 1, 5, 5], 'role': 'invalid'}]},
                {'image_size': [30, 20], 'regions': [{'bbox': [1, 1, 5, 5], 'role': 'exclude', 'asset_ref': 'missing'}]},
            ):
                connection.request('POST', '/api/regions', json.dumps(invalid), headers)
                response = connection.getresponse()
                self.assertEqual(response.status, 400)
                response.read()
                self.assertEqual(json.loads(target.read_text()), data)
            connection.close()
            self.assertEqual(json.loads(target.read_text()), data)
            empty = {'image_size': [30, 20], 'regions': []}
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            connection.request('POST', '/api/regions', json.dumps(empty), headers)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            response.read()
            self.assertEqual(json.loads(target.read_text()), empty)
            connection.request('GET', '/api/regions')
            self.assertEqual(json.loads(connection.getresponse().read())['regions'], empty)
            invalid_empty = {'image_size': [31, 20], 'regions': []}
            connection.request('POST', '/api/regions', json.dumps(invalid_empty), headers)
            response = connection.getresponse()
            self.assertEqual(response.status, 400)
            response.read()
            self.assertEqual(json.loads(target.read_text()), empty)
            # Re-applying the previous state is how undo restores a cleared page.
            connection.request('POST', '/api/regions', json.dumps(data), headers)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            response.read()
            self.assertEqual(json.loads(target.read_text()), data)
            connection.close()
            process.terminate()
            process.communicate(timeout=5)

    def promotion_fixture(self, root: Path) -> tuple[list[review.Page], dict]:
        ref = {'component_id': 'close_button', 'state': 'normal'}
        documents = [
            [{'region_id': 'old_source', 'bbox': [2, 3, 10, 8], 'role': 'export', 'shared': True, **ref},
             {'region_id': 'old_copy', 'bbox': [15, 3, 10, 8], 'role': 'exclude', 'asset_ref': 'old_source'}],
            [{'region_id': 'new_source', 'bbox': [3, 4, 12, 9], 'role': 'exclude', 'library_ref': ref},
             {'region_id': 'ordinary', 'bbox': [20, 2, 5, 5], 'role': 'export'}],
            [{'region_id': 'remote_copy', 'bbox': [15, 3, 10, 8], 'role': 'exclude', 'library_ref': ref}],
        ]
        pages = []
        for page_id, regions in zip(('home', 'shop', 'battle'), documents, strict=True):
            source, destination = root / f'{page_id}.png', root / f'{page_id}.json'
            Image.new('RGBA', (30, 20), 'red').save(source)
            review.write_regions(destination, {'image_size': [30, 20], 'regions': regions, 'confirmation': {'old': True}})
            pages.append(review.Page(page_id, page_id, source, destination, None, (30, 20)))
        return pages, {'region_id': 'new_source', 'key': 'close_button@normal',
                       'old_page': 'home', 'old_id': 'old_source', 'delete_old': False}

    def test_promoting_across_pages_preserves_all_reference_identities(self) -> None:
        for delete_old in (False, True):
            with self.subTest(delete_old=delete_old), tempfile.TemporaryDirectory() as temp:
                pages, request = self.promotion_fixture(Path(temp))
                remote_before = pages[2].destination.read_bytes()
                review.promote_source(pages, pages[1], {**request, 'delete_old': delete_old}, {})
                source, target = (p.load()[0] for p in pages[:2])
                promoted = target['regions'][0]
                self.assertEqual((promoted['role'], promoted['shared'], promoted['component_id'], promoted['state']),
                                 ('export', True, 'close_button', 'normal'))
                self.assertNotIn('library_ref', promoted)
                self.assertNotIn('confirmation', source)
                self.assertNotIn('confirmation', target)
                self.assertEqual(pages[2].destination.read_bytes(), remote_before)
                originals = {r['region_id']: r for r in source['regions']}
                self.assertEqual(originals['old_copy']['library_ref'], {'component_id': 'close_button', 'state': 'normal'})
                self.assertNotIn('asset_ref', originals['old_copy'])
                if delete_old:
                    self.assertNotIn('old_source', originals)
                else:
                    self.assertEqual(originals['old_source']['role'], 'exclude')
                    self.assertEqual(originals['old_source']['library_ref'], originals['old_copy']['library_ref'])
                    self.assertNotIn('shared', originals['old_source'])

    def test_same_page_local_reference_can_become_the_shared_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pages, request = self.promotion_fixture(Path(temp))
            other_before = pages[1].destination.read_bytes()
            review.promote_source(pages, pages[0], {**request, 'region_id': 'old_copy', 'delete_old': True}, {})
            result = pages[0].load()[0]['regions']
            self.assertEqual(len(result), 1)
            self.assertEqual((result[0]['region_id'], review.shared_key(result[0])), ('old_copy', 'close_button@normal'))
            self.assertNotIn('asset_ref', result[0])
            self.assertEqual(pages[1].destination.read_bytes(), other_before)

    def test_promotion_rejects_stale_or_invalid_requests_without_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pages, request = self.promotion_fixture(Path(temp))
            before = [p.destination.read_bytes() for p in pages]
            for change in ({'old_id': 'stale'}, {'region_id': 'ordinary'}, {'delete_old': 'yes'},
                           {'key': 'close_button@pressed'}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    review.promote_source(pages, pages[1], {**request, **change}, {})
                self.assertEqual([p.destination.read_bytes() for p in pages], before)

    def test_in_library_source_becomes_pending_without_deleting_the_old_png(self) -> None:
        for has_old_frame in (True, False):
            with self.subTest(has_old_frame=has_old_frame), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                pages, request = self.promotion_fixture(root)
                if not has_old_frame:
                    doc = pages[0].load()[0]
                    doc['regions'] = []
                    review.write_regions(pages[0].destination, doc)
                    request.update(old_page=None, old_id=None)
                library_path = root / 'asset-library.json'
                review.write_regions(library_path, {'schema_version': 1, 'assets': [
                    {'component_id': 'close_button', 'state': 'normal', 'path': 'home.png'},
                    {'component_id': 'badge', 'path': 'shop.png'},
                ]})
                png_before = pages[0].source.read_bytes()
                review.promote_source(pages, pages[1], request, review.load_library(library_path), library_path)
                self.assertEqual(list(review.load_library(library_path)), ['badge'])
                self.assertEqual(review.shared_key(pages[1].load()[0]['regions'][0]), 'close_button@normal')
                self.assertEqual(pages[0].source.read_bytes(), png_before)

    def test_failed_promotion_restores_pages_and_library_exactly(self) -> None:
        for failure in (2, 3):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                pages, request = self.promotion_fixture(root)
                library_path = root / 'asset-library.json'
                review.write_regions(library_path, {'assets': [{'component_id': 'close_button', 'state': 'normal', 'path': 'home.png'}]})
                paths = [p.destination for p in pages] + [library_path]
                before = [p.read_bytes() for p in paths]
                write = review.write_regions
                calls = 0
                def fail_write(path, data):
                    nonlocal calls
                    calls += 1
                    if calls == failure:
                        raise OSError('disk full')
                    write(path, data)
                with patch.object(review, 'write_regions', side_effect=fail_write), self.assertRaisesRegex(OSError, 'disk full'):
                    review.promote_source(pages, pages[1], request, review.load_library(library_path), library_path)
                self.assertEqual([p.read_bytes() for p in paths], before)


    def test_draft_reuse_is_ready_before_first_get_and_saved_work_is_preserved(self) -> None:
        for mode in ('fresh', 'saved', 'empty'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                source, draft, target = (root / name for name in ('page.png', 'draft.json', 'regions.json'))
                image = Image.new('RGBA', (60, 20), 'white')
                draw = ImageDraw.Draw(image)
                for x in (2, 32):
                    draw.rectangle((x, 2, x + 18, 10), outline='black', fill='gold')
                    draw.rectangle((x + 5, 4, x + 8, 8), fill='blue')
                image.save(source)
                data = {'image_size': [60, 20], 'regions': [
                    {'region_id': 'first', 'role': 'export', 'bbox': [2, 2, 19, 9]},
                    {'region_id': 'second', 'role': 'export', 'bbox': [32, 2, 19, 9]},
                ]}
                if mode == 'empty':
                    data['regions'] = []
                draft.write_text(json.dumps(data))
                if mode == 'saved':
                    target.write_text(json.dumps(data))
                source_before, draft_before = source.read_bytes(), draft.read_bytes()
                process = subprocess.Popen(
                    [sys.executable, str(ROOT / 'scripts/sprite_review_server.py'), str(source),
                     '--draft', str(draft), '--regions', str(target)],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                try:
                    assert process.stdout is not None
                    line = process.stdout.readline().strip()
                    self.assertTrue(line.startswith('Open: '), line)
                    base = line.removeprefix('Open: ').rstrip('/')
                    port = int(base.rsplit(':', 1)[1])
                    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                    connection.request('GET', '/api/regions')
                    response = connection.getresponse()
                    self.assertEqual(response.status, 200)
                    initial = json.loads(response.read())['regions']
                    connection.close()
                    if mode == 'fresh':
                        self.assertEqual(initial['regions'][1]['role'], 'exclude')
                        self.assertEqual(initial['regions'][1]['asset_ref'], 'first')
                        self.assertEqual(initial['regions'][1]['bbox'], [32, 2, 19, 9])
                        audit = json.loads((root / 'regions-reuse-report-v1.json').read_text())
                        self.assertEqual(len(audit['reused_regions']), 1)
                        self.assertFalse(target.exists())
                    elif mode == 'saved':
                        self.assertEqual(initial, data)
                        self.assertEqual(target.read_bytes(), draft_before)
                        self.assertFalse((root / 'regions-reuse-report-v1.json').exists())
                    else:
                        self.assertEqual(initial, data)
                        self.assertFalse(target.exists())
                    self.assertEqual(source.read_bytes(), source_before)
                    self.assertEqual(draft.read_bytes(), draft_before)
                finally:
                    process.terminate()
                    process.communicate(timeout=5)

    def test_only_user_review_unlocks_cutting(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, other, target = root / 'page.png', root / 'other.png', root / 'regions.json'
            image = Image.new('RGBA', (30, 20), (0, 0, 0, 0))
            ImageDraw.Draw(image).rectangle((2, 3, 11, 10), fill='red')
            image.save(source)
            Image.new('RGBA', (30, 20), 'blue').save(other)
            process = subprocess.Popen(
                [sys.executable, str(ROOT / 'scripts' / 'sprite_review_server.py'),
                 str(source), '--regions', str(target)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            self.addCleanup(process.kill)
            assert process.stdout is not None
            base = process.stdout.readline().strip().removeprefix('Open: ').rstrip('/')
            connection = http.client.HTTPConnection('127.0.0.1', int(base.rsplit(':', 1)[1]), timeout=5)
            headers = {'Content-Type': 'application/json', 'Origin': base}
            data = {'image_size': [30, 20], 'regions': [
                {'region_id': 'badge', 'bbox': [2, 3, 10, 8], 'role': 'export', 'name': '徽章'},
            ]}

            def post(body: dict) -> tuple[int, dict]:
                connection.request('POST', '/api/regions', json.dumps(body), headers)
                response = connection.getresponse()
                return response.status, json.loads(response.read())

            def confirmed() -> bool:
                connection.request('GET', '/api/regions')
                return json.loads(connection.getresponse().read())['confirmed']

            def cut(image_path: Path, name: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [sys.executable, str(ROOT / 'scripts' / 'split_sprite_sheet.py'), str(image_path),
                     '--regions', str(target), '--output-dir', str(root / name), '--zip', str(root / f'{name}.zip')],
                    capture_output=True, text=True, timeout=30, check=False,
                )

            # An ordinary save cannot stamp itself, even when it sends a ready-made record.
            forged = {'confirmed_at': '2026-01-01T00:00:00+00:00', 'regions_sha256': 'x', 'source_sha256': 'x'}
            self.assertEqual(post({**data, 'confirmation': forged})[0], 200)
            self.assertEqual(json.loads(target.read_text()), data)
            self.assertFalse(confirmed())
            refused = cut(source, 'unconfirmed')
            self.assertEqual(refused.returncode, 2)
            self.assertIn('not confirmed', refused.stdout)
            self.assertFalse((root / 'unconfirmed').exists())

            for body in (
                {'image_size': [30, 20], 'regions': [], 'confirm': True},
            ):
                self.assertEqual(post(body)[0], 400)
            self.assertEqual(json.loads(target.read_text()), data)

            status, result = post({**data, 'confirm': True})
            self.assertEqual((status, result['confirmed']), (200, True))
            saved = json.loads(target.read_text())
            self.assertEqual(saved['regions'], data['regions'])
            self.assertEqual(saved['confirmation']['source'], 'page.png')
            self.assertNotIn('confirm', saved)
            self.assertTrue(confirmed())
            accepted = cut(source, 'confirmed')
            self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
            manifest = yaml.safe_load((root / 'confirmed' / 'sprite-manifest.yaml').read_text())
            self.assertEqual(manifest['regions_confirmation'], saved['confirmation'])

            # The stamp belongs to one image and one set of regions.
            self.assertEqual(cut(other, 'other-source').returncode, 2)
            edited = json.loads(target.read_text())
            edited['regions'][0]['bbox'] = [2, 3, 12, 8]
            target.write_text(json.dumps(edited))
            self.assertFalse(confirmed())
            self.assertEqual(cut(source, 'edited').returncode, 2)

            # Saving changes clears the stamp until another technical review.
            self.assertEqual(post({**data, 'confirm': True})[0], 200)
            self.assertEqual(post(data)[0], 200)
            self.assertNotIn('confirmation', json.loads(target.read_text()))
            self.assertFalse(confirmed())
            self.assertEqual(cut(source, 'resaved').returncode, 2)

            connection.request('GET', '/api/regions')
            snapshot = json.loads(connection.getresponse().read())
            user_review = {**data, 'confirm': True, 'reviewed_by': 'user',
                           'source_sha256': snapshot['source_sha256']}
            before = target.read_bytes()
            self.assertEqual(post({**data, 'confirm': True, 'reviewed_by': 'agent'})[0], 400)
            for invalid in (
                {**user_review, 'reviewed_by': 'agent'},
                {**user_review, 'reviewed_by': 'robot'},
                {**user_review, 'regions': [{'bbox': [29, 0, 2, 2]}]},
                {**user_review, 'regions': [*data['regions'],
                    {'bbox': [15, 3, 5, 8], 'role': 'exclude', 'library_ref': {'component_id': 'missing'}}]},
            ):
                self.assertEqual(post(invalid)[0], 400)
                self.assertEqual(target.read_bytes(), before)
            original = source.read_bytes()
            Image.new('RGBA', (30, 20), 'blue').save(source)
            self.assertEqual(post(user_review)[0], 409)
            self.assertEqual(target.read_bytes(), before)
            source.write_bytes(original)
            status, result = post(user_review)
            self.assertEqual((status, result['confirmed']), (200, True))
            saved = json.loads(target.read_text())
            self.assertEqual(saved['confirmation']['reviewed_by'], 'user')
            self.assertEqual(saved['confirmation']['source_sha256'], snapshot['source_sha256'])
            self.assertTrue(confirmed())
            saved['confirmation']['reviewed_by'] = 'agent'
            target.write_text(json.dumps(saved))
            self.assertFalse(confirmed())
            self.assertEqual(cut(source, 'old-agent-review').returncode, 2)
            connection.close()
            process.terminate()
            process.communicate(timeout=5)


if __name__ == '__main__':
    unittest.main()
