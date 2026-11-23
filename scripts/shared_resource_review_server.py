#!/usr/bin/env python3
"""Serve one shared-resource review and persist explicit confirmations on this machine."""
import argparse
import hashlib
import json
import mimetypes
import os
import tempfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import unquote

from shared_resource_review import load_batch, render_html


def serve_batch(manifest: Path, project_root: Path, port: int = 0) -> ThreadingHTTPServer:
    manifest = manifest.resolve()
    project_root = project_root.resolve()
    page = manifest.with_name('index.html')
    data = load_batch(manifest, page, project_root)
    dest = manifest.with_name('review-result-' + data['batch_id'] + '.json')
    files = {}
    items = {item['id']: item for item in data['items']}
    for item in items.values():
        for role in ('reference', 'candidate', 'parent'):
            url = item.get('parent_url') if role == 'parent' else item[role]['url']
            if not url:
                continue
            path = (page.parent / unquote(url)).resolve()
            if path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp', '.gif'} or not path.is_file():
                raise ValueError(f'Invalid review image: {url}')
            route = f"/images/{item['index']}/{role}"
            files[route] = path
            if role == 'parent':
                item['parent_url'] = route
            else:
                item[role]['url'] = route
    lock = Lock()

    def stored():
        if not dest.exists():
            return '', {}
        raw = dest.read_bytes()
        edits = {i['id']: {'rejected': i['status'] == 'reject', 'note': i['note']}
                 for i in json.loads(raw)['items'] if i['status'] == 'reject' or i['note']}
        return hashlib.sha256(raw).hexdigest(), edits

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body, media='application/json; charset=utf-8'):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', media)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.end_headers()
            self.wfile.write(body)

        def host(self):
            return f'127.0.0.1:{self.server.server_port}'

        def do_GET(self):
            if self.headers.get('Host') != self.host():
                return self.reply(403, {'error': 'Host 不匹配'})
            try:
                if self.path == '/':
                    revision, edits = stored()
                    html = render_html(dict(data, submission={'revision': revision, 'edits': edits}))
                    return self.reply(200, html.encode(), 'text/html; charset=utf-8')
                if self.path in files:
                    path = files[self.path]
                    return self.reply(200, path.read_bytes(), mimetypes.guess_type(path.name)[0])
                return self.reply(404, {'error': '没有此资源'})
            except (OSError, ValueError, KeyError) as error:
                self.reply(500, {'error': str(error)})

        def do_POST(self):
            if self.path != '/api/confirm':
                return self.reply(404, {'error': '没有此接口'})
            if (self.headers.get('Host') != self.host() or self.headers.get('Origin') != 'http://' + self.host()
                    or self.headers.get_content_type() != 'application/json'):
                return self.reply(403, {'error': '只允许从本机审核页面提交'})
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length <= 2_000_000:
                    raise ValueError('请求大小无效')
                req = json.loads(self.rfile.read(length))
                if not isinstance(req, dict) or req.get('confirm') is not True or not isinstance(req.get('edits'), dict):
                    raise ValueError('缺少明确确认或审核标记')
                edits = req['edits']
                for k, v in edits.items():
                    if k not in items or not isinstance(v, dict) or type(v.get('rejected')) is not bool or not isinstance(v.get('note'), str):
                        raise ValueError('资源编号或标记无效')
                with lock:
                    if req.get('revision') != stored()[0] or req.get('batch_id') != data['batch_id']:
                        return self.reply(409, {'error': '批次或审核记录已变化，未覆盖；请刷新核对。'})
                    current = load_batch(manifest, page, project_root)
                    if current['batch_id'] != data['batch_id'] or current['project_id'] != data['project_id']:
                        return self.reply(409, {'error': '素材已变化，未提交；请重启审核服务。'})
                    rows = []
                    for item in current['items']:
                        edit = edits.get(item['id'], {})
                        row = {k: item.get(k) for k in ('index', 'id', 'resource_id', 'name', 'variant', 'reference', 'candidate')}
                        rows.append(dict(row, status='reject' if edit.get('rejected') else 'pass', note=edit.get('note', '')))
                    result = dict(schema_version=1, type='shared-resource-human-review', project_id=data['project_id'],
                                  batch_id=data['batch_id'], default_status='pass', submitted_at=datetime.now(timezone.utc).isoformat(),
                                  items=rows, regenerate=[row for row in rows if row['status'] == 'reject'])
                    raw = (json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode()
                    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix='.review-', suffix='.tmp')
                    try:
                        with os.fdopen(fd, 'wb') as out:
                            out.write(raw)
                        os.replace(tmp, dest)
                    finally:
                        Path(tmp).unlink(missing_ok=True)
                    self.reply(200, {'revision': hashlib.sha256(raw).hexdigest(), 'rejected': len(result['regenerate'])})
            except (ValueError, OSError, KeyError) as error:
                self.reply(400, {'error': str(error)})

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--project-root', type=Path, required=True)
    args = parser.parse_args()
    with serve_batch(args.manifest, args.project_root, args.port) as server:
        print(f'Open: http://127.0.0.1:{server.server_port}/', flush=True)
        server.serve_forever()
