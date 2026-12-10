import copy
import hashlib
import json
import sys
from pathlib import Path
import tempfile
import unittest
import http.client
import threading

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from shared_resource_review_server import serve_batch

from PIL import Image
from shared_resource_review import build, load_batch


class SharedResourceReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "manifest.json"
        self.output = self.root / "index.html"
        self.data = {'project_id': self.root.name, 'items': []}
        images = {}
        for role in ["reference", "candidate"]:
            path = self.root / (role + " #1.png")
            Image.new("RGBA", (8, 6), (20, 100, 180, 160)).save(path)
            images[role] = {"path": path.name, "size": [8, 6], "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        self.data["items"].append({"id": "shared-test", "index": 1, "name": "测试", "resource_id": "shared-test", **images})

    def render(self):
        self.manifest.write_text(json.dumps(self.data), encoding="utf-8")
        return build(self.manifest, self.output, self.root)

    def test_build_is_default_pass_but_requires_user_submission(self):
        result = self.render()
        html = self.output.read_text()
        self.assertEqual(result["items"], 1)
        self.assertIn('"default_status": "pass"', html)
        self.assertIn('"user_submission_required": true', html)
        self.assertIn("reference%20%231.png", html)
        self.assertNotIn("/*__REVIEW_DATA__*/", html)
    def test_explicit_project_root_blocks_paths_outside_project(self):
        nested = self.root / self.root.name
        nested.mkdir()
        for role in ('reference', 'candidate'):
            (self.root / f'{role} #1.png').replace(nested / f'{role} #1.png')
        outside = self.root.parent / 'outside.png'
        Image.new('RGBA', (8, 6), (255, 0, 0, 255)).save(outside)
        self.data['items'][0]['candidate'] = {
            'path': '../../outside.png', 'size': [8, 6],
            'sha256': hashlib.sha256(outside.read_bytes()).hexdigest(),
        }
        manifest = nested / 'manifest.json'
        manifest.write_text(json.dumps(self.data), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'path escapes project'):
            load_batch(manifest, nested / 'index.html', self.root)

    def test_confirm_saves_current_batch_and_rejects_stale_or_cross_origin_writes(self):
        self.data['items'].append(dict(self.data['items'][0], id='second', index=2))
        batch = self.render()['batch_id']
        server = serve_batch(self.manifest, self.root)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_port}'
        dest = self.root / f'review-result-{batch}.json'
        req = dict(confirm=True, batch_id=batch, revision='', edits={'second': {'rejected': True, 'note': '保留立体阴影'}})
        def request(method, route, payload=None, origin=url):
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            try:
                conn.request(method, route, None if payload is None else json.dumps(payload),
                             {'Origin': origin, 'Content-Type': 'application/json'})
                response = conn.getresponse()
                return response.status, response.read()
            finally:
                conn.close()
        self.assertEqual(request('GET', '/images/1/reference')[0], 200)
        self.assertEqual(request('GET', '/manifest.json')[0], 404)
        self.assertEqual(request('POST', '/api/confirm', req, 'null')[0], 403)
        self.assertEqual(request('POST', '/api/confirm', dict(req, edits={'bad': {}}))[0], 400)
        self.assertFalse(dest.exists())
        status, body = request('POST', '/api/confirm', req)
        self.assertEqual(status, 200)
        saved = json.loads(dest.read_bytes())
        self.assertEqual([i['status'] for i in saved['items']], ['pass', 'reject'])
        self.assertEqual(saved['regenerate'][0]['note'], '保留立体阴影')
        self.assertIn(json.loads(body)['revision'].encode(), request('GET', '/')[1])
        self.assertEqual(request('POST', '/api/confirm', req)[0], 409)
        req['revision'] = json.loads(body)['revision']
        (self.root / 'candidate #1.png').write_bytes(b'changed')
        self.assertEqual(request('POST', '/api/confirm', req)[0], 400)
        self.assertEqual(saved, json.loads(dest.read_bytes()))

    def test_manifest_reordering_does_not_change_batch_identity(self):
        second = copy.deepcopy(self.data["items"][0])
        second.update(id="second", index=2)
        self.data["items"].append(second)
        first = self.render()["batch_id"]
        self.data["items"].reverse()
        self.assertEqual(first, self.render()["batch_id"])

    def test_source_change_requires_new_hash_and_new_review_batch(self):
        first = self.render()["batch_id"]
        path = self.root / self.data["items"][0]["reference"]["path"]
        Image.new("RGBA", (8, 6), "red").save(path)
        with self.assertRaisesRegex(ValueError, "stale reference"):
            self.render()
        self.data["items"][0]["reference"]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertNotEqual(first, self.render()["batch_id"])

    def test_batch_identity_binds_variant_and_component_state(self):
        first = self.render()['batch_id']
        self.data['items'][0]['variant'] = 'pressed'
        variant_batch = self.render()['batch_id']
        self.assertNotEqual(first, variant_batch)
        self.data['items'][0]['state'] = 'pressed'
        state_batch = self.render()['batch_id']
        self.assertNotEqual(variant_batch, state_batch)

    def test_duplicate_ids_and_indexes_are_rejected(self):
        self.data["items"].append(copy.deepcopy(self.data["items"][0]))
        with self.assertRaisesRegex(ValueError, "unique, nonempty id"):
            self.render()
        self.data["items"][1]["id"] = "different"
        with self.assertRaisesRegex(ValueError, "unique, positive integer index"):
            self.render()

    def test_review_paths_cannot_escape_project(self):
        outside = self.root.parent / f'{self.root.name}-outside.png'
        Image.new('RGBA', (8, 6), (20, 100, 180, 160)).save(outside)
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        self.data['items'][0]['reference']['path'] = f'../{outside.name}'
        with self.assertRaisesRegex(ValueError, 'path escapes project'):
            self.render()
        self.data['items'][0]['reference']['path'] = 'reference #1.png'
        self.data['items'][0]['parent_url'] = f'../{outside.name}'
        with self.assertRaisesRegex(ValueError, 'parent path escapes project'):
            self.render()

    def test_url_encoded_parent_path_resolves_inside_project(self):
        parent = self.root / 'parent image.png'
        Image.new('RGBA', (8, 6), 'blue').save(parent)
        self.data['items'][0]['parent_url'] = 'parent%20image.png'
        self.render()
        self.assertIn('parent%20image.png', self.output.read_text())

    def test_remote_reference_is_rejected(self):
        self.data["items"][0]["reference"]["path"] = "https://example.invalid/image.png"
        with self.assertRaisesRegex(ValueError, "local image"):
            self.render()

    def test_wrong_dimensions_are_rejected(self):
        self.data["items"][0]["candidate"]["size"] = [60, 80]
        with self.assertRaisesRegex(ValueError, "incorrect candidate dimensions"):
            self.render()

    def test_manifest_text_cannot_end_script_element(self):
        self.data["items"][0]["name"] = "</script><script>alert(1)</script>"
        self.render()
        html = self.output.read_text()
        self.assertNotIn("</script><script>alert(1)", html)
        self.assertIn("\\u003c/script>", html)


if __name__ == "__main__":
    unittest.main()