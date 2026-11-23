#!/usr/bin/env python3
"""Review final PNG composition before exporting engine JSON handoff manifests."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import mimetypes
import os
import re
import tempfile
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import yaml
from PIL import Image

TEXT_FIELDS = {'text', 'font_family', 'font_size', 'font_weight', 'color',
               'text_align', 'vertical_align', 'line_height', 'stroke_width', 'stroke_color'}


def project_file(project: Path, value: Any) -> Path:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError('file paths must be non-empty and relative to the project')
    path = (project / value).resolve()
    if not path.is_relative_to(project.resolve()):
        raise ValueError(f'file path escapes project: {value}')
    return path


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


def layout_content(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if key != 'confirmation'}


def validate_layout(project: Path, data: Any) -> dict[str, Path]:
    """Validate legacy placement or a hierarchy with shared, allowlisted PNGs."""
    if (not isinstance(data, dict) or type(data.get('schema_version')) is not int
            or data['schema_version'] not in (1, 2)):
        raise ValueError('layout requires schema_version: 1 or 2')
    version = data['schema_version']
    if data.get('coordinate_system') != 'top-left':
        raise ValueError('layout coordinate_system must be top-left')
    pages = data.get('pages')
    if not isinstance(pages, list) or not pages:
        raise ValueError('layout requires at least one page')
    files: dict[str, Path] = {}
    png_sizes: dict[str, tuple[int, int]] = {}

    def png(value: Any) -> tuple[int, int]:
        path = project_file(project, value)
        if value not in png_sizes:
            with Image.open(path) as image:
                if image.format != 'PNG':
                    raise ValueError('final asset must be PNG')
                png_sizes[value] = image.size
                image.verify()
        files[value] = path
        return png_sizes[value]

    def name(value: Any) -> bool:
        return (isinstance(value, str) and bool(value.strip()) and len(value) <= 200
                and not any(ord(char) < 32 for char in value))

    resources: dict[str, Any] = {}
    if version == 2:
        if not isinstance(data.get('resources'), list):
            raise ValueError('v2 layout requires resources list')
        resource_paths: set[str] = set()
        for resource in data['resources']:
            if not isinstance(resource, dict) or not name(resource.get('id')) or not name(resource.get('name')):
                raise ValueError('each resource requires an id and name')
            if resource['id'] in resources:
                raise ValueError('duplicate resource id')
            width, height = png(resource.get('asset'))
            if resource['asset'] in resource_paths:
                raise ValueError('duplicate resource asset; reuse one resource_id')
            resource_paths.add(resource['asset'])
            slicing = resource.get('slice')
            if not isinstance(slicing, dict) or slicing.get('type') not in ('full', '9-slice'):
                raise ValueError('resource slice type must be full or 9-slice')
            margins = slicing.get('margins')
            if (not isinstance(margins, list) or len(margins) != 4
                    or any(type(v) is not int or v < 0 for v in margins)
                    or margins[0] + margins[1] >= width or margins[2] + margins[3] >= height):
                raise ValueError('slice margins [left, right, top, bottom] must leave a positive center')
            resources[resource['id']] = resource

    page_ids: set[str] = set()
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get('id'), str) or not page['id']:
            raise ValueError('each page requires a non-empty string id')
        if page['id'] in page_ids:
            raise ValueError(f'duplicate page id: {page["id"]}')
        page_ids.add(page['id'])
        size = page.get('size')
        if (not isinstance(size, list) or len(size) != 2
                or any(type(v) is not int or v <= 0 for v in size)):
            raise ValueError(f'{page["id"]}: size must be positive integer [width, height]')
        if page.get('source') is not None:
            path = project_file(project, page['source'])
            with Image.open(path) as image:
                if list(image.size) != size:
                    raise ValueError(f'{page["id"]}: source dimensions must match page size')
                if image.format not in {'PNG', 'JPEG', 'WEBP'}:
                    raise ValueError('source must be a PNG, JPEG or WebP image')
            files[page['source']] = path
        nodes = page.get('nodes')
        if not isinstance(nodes, list) or (version == 1 and not nodes):
            raise ValueError(f'{page["id"]}: nodes must be a list, non-empty in v1')
        node_ids: set[str] = set()
        for node in nodes:
            if not isinstance(node, dict) or not isinstance(node.get('id'), str) or not node['id']:
                raise ValueError('each node requires a non-empty string id')
            if node['id'] in node_ids:
                raise ValueError(f'duplicate node id: {node["id"]}')
            node_ids.add(node['id'])
            box = node.get('bbox')
            if (not isinstance(box, list) or len(box) != 4
                    or any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e9 for v in box)
                    or (version == 1 and any(type(v) is not int for v in box))
                    or box[2] <= 0 or box[3] <= 0):
                raise ValueError(f'{node["id"]}: bbox requires finite [x, y, width, height], with positive size')
            if version == 2:
                anchor = node.get('anchor')
                if (not isinstance(anchor, list) or len(anchor) != 2
                        or any(type(v) not in (int, float) or v not in (0, 0.5, 1) for v in anchor)):
                    raise ValueError(f'{node["id"]}: anchor must be one of nine fixed presets')
                if not name(node.get('name')):
                    raise ValueError(f'{node["id"]}: name must be non-empty')
                if 'parent_id' not in node or (node['parent_id'] is not None and not name(node['parent_id'])):
                    raise ValueError(f'{node["id"]}: parent_id must be a node id or null')
                if 'asset' in node:
                    raise ValueError('v2 nodes reference resources; asset belongs to the resource')
            kind = node.get('type', 'image')
            if kind not in (('image', 'text', 'group') if version == 2 else ('image', 'text')):
                raise ValueError(f'{node["id"]}: invalid node type')
            if kind != 'image' and ('asset' in node or 'resource_id' in node):
                raise ValueError(f'{node["id"]}: text/group nodes must not contain an asset or resource_id')
            if kind == 'group':
                if any(field in node for field in TEXT_FIELDS):
                    raise ValueError('group nodes must not contain text properties')
                continue
            if kind == 'text':
                if not isinstance(node.get('text'), str):
                    raise ValueError(f'{node["id"]}: text must be a string')
                for field in ('font_size', 'line_height'):
                    value = node.get(field, 24 if field == 'font_size' else 29)
                    if type(value) is not int or value <= 0:
                        raise ValueError(f'{node["id"]}: {field} must be a positive integer')
                if not name(node.get('font_family', 'sans-serif')):
                    raise ValueError(f'{node["id"]}: font_family must be a font name')
                stroke_width = node.get('stroke_width', 0)
                if type(stroke_width) is not int or stroke_width < 0:
                    raise ValueError(f'{node["id"]}: stroke_width must be a non-negative integer')
                for field, default in (('color', '#ffffff'), ('stroke_color', '#000000')):
                    color = node.get(field, default)
                    if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                        raise ValueError(f'{node["id"]}: {field} must be #RRGGBB')
                for field, allowed, default in (
                    ('font_weight', ('normal', 'bold'), 'normal'),
                    ('text_align', ('left', 'center', 'right'), 'left'),
                    ('vertical_align', ('top', 'middle', 'bottom'), 'top'),
                ):
                    if node.get(field, default) not in allowed:
                        raise ValueError(f'{node["id"]}: invalid {field}')
            elif version == 2:
                if not isinstance(node.get('resource_id'), str) or node['resource_id'] not in resources:
                    raise ValueError(f'{node["id"]}: unknown resource_id')
            else:
                png(node.get('asset'))
        if version == 2:
            parents = {node['id']: node['parent_id'] for node in nodes}
            for node in nodes:
                seen: set[str] = set()
                cursor = node['id']
                while cursor is not None:
                    if cursor not in parents:
                        raise ValueError(f'{node["id"]}: parent must exist on the same page')
                    if cursor in seen:
                        raise ValueError('hierarchy contains a cycle')
                    seen.add(cursor)
                    if len(seen) > 100:
                        raise ValueError('hierarchy is deeper than 100 levels')
                    cursor = parents[cursor]
    digest(data)
    return files


def image_fingerprint(files: dict[str, Path]) -> str:
    return digest({name: hashlib.sha256(path.read_bytes()).hexdigest()
                   for name, path in sorted(files.items())})


def layout_snapshot(project: Path, data: dict[str, Any]) -> tuple[str, str]:
    return digest(layout_content(data)), image_fingerprint(validate_layout(project, data))


def layout_confirmed(project: Path, data: dict[str, Any], value: str = 'layout.json') -> bool:
    layout_hash, images_hash = layout_snapshot(project, data)
    stamp = data.get('confirmation')
    if (isinstance(stamp, dict) and bool(stamp.get('confirmed_at'))
            and stamp.get('layout_sha256') == layout_hash
            and stamp.get('images_sha256') == images_hash):
        return True
    approvals = project_file(project, 'contracts/approvals.yaml')
    if not approvals.is_file():
        return False
    try:
        records = yaml.safe_load(approvals.read_text(encoding='utf-8'))
    except (OSError, yaml.YAMLError) as error:
        raise ValueError(f'cannot read approvals.yaml: {error}') from error
    if not isinstance(records, dict) or not isinstance(records.get('approvals'), list):
        raise ValueError('approvals.yaml requires an approvals list')
    return any(
        isinstance(record, dict) and record.get('gate') == 'delivery'
        and record.get('source', 'user') == 'user'
        and isinstance(record.get('target'), str) and bool(record['target'].strip())
        and isinstance(record.get('quote'), str) and bool(record['quote'].strip())
        and bool(record.get('recorded_at'))
        and record.get('layout_path') == value
        and record.get('layout_sha256') == layout_hash
        and record.get('images_sha256') == images_hash
        for record in records['approvals']
    )


def confirmed_layout(project: Path, value: str = 'layout.json') -> dict[str, Any]:
    path = project_file(project, value)
    if not path.is_file():
        raise ValueError(f'layout not found: {value}; prepare layout-draft.json and run layout_review_server.py')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise ValueError(f'cannot read layout {value}: {error}') from error
    if not layout_confirmed(project, data, value):
        raise ValueError('layout not confirmed or images changed; record delivery approval for this reviewed version '
                         'or confirm it in layout_review_server.py')
    return layout_content(data)


def editable_identity(data: dict[str, Any]) -> dict[str, Any]:
    """Keep image paths, source pages and node identities immutable during editing."""
    return {**layout_content(data), 'pages': [
        {**page, 'nodes': sorted((
            {key: value for key, value in node.items()
             if key != 'bbox' and not (node.get('type') == 'text' and key in TEXT_FIELDS)}
            for node in page['nodes']), key=lambda node: node['id'])}
        for page in data['pages']
    ]}


def editor_catalog(data: dict[str, Any]) -> dict[str, Any]:
    """Hierarchy edits may change instances, never the registered image/source files."""
    assets = ({resource['asset'] for resource in data['resources']}
              if data['schema_version'] == 2 else
              {node['asset'] for page in data['pages'] for node in page['nodes']
               if node.get('type', 'image') == 'image'})
    return {
        'metadata': {key: value for key, value in layout_content(data).items()
                     if key not in {'schema_version', 'pages', 'resources'}},
        'pages': [{key: value for key, value in page.items() if key != 'nodes'} for page in data['pages']],
        'assets': sorted(assets),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('--layout', default='layout.json', help='Project-relative saved layout JSON')
    parser.add_argument('--draft', default='layout-draft.json', help='Project-relative initial composition JSON')
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    project = args.project.resolve()
    editor = Path(__file__).with_name('layout_review.html')
    model = Path(__file__).with_name('layout_model.js')
    try:
        destination = project_file(project, args.layout)
        draft = project_file(project, args.draft)
        if destination.suffix != '.json':
            raise ValueError('--layout must name a JSON file')
        if destination == draft:
            raise ValueError('--layout and --draft must be different files')
        initial = destination if destination.exists() else draft
        baseline = json.loads(initial.read_text(encoding='utf-8'))
        files = validate_layout(project, baseline)
        if destination in files.values() or destination in {editor.resolve(), Path(__file__).resolve()}:
            raise ValueError('layout destination would overwrite an input or editor')
        identity = editable_identity(baseline)
        catalog = editor_catalog(baseline)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    lock = threading.Lock()

    def allowed(data: dict[str, Any]) -> bool:
        if data['schema_version'] == 1:
            return baseline['schema_version'] == 1 and editable_identity(data) == identity
        return editor_catalog(data) == catalog

    def load() -> dict[str, Any]:
        path = destination if destination.exists() else draft
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise ValueError(f'cannot read layout {path.name}: {error}') from error
        validate_layout(project, data)
        if not allowed(data):
            raise ValueError('layout asset list changed outside the editor; restart the server')
        return data

    class Handler(BaseHTTPRequestHandler):
        def send_data(self, status: int, kind: str, data: bytes) -> None:
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(data)

        def send_json(self, status: int, payload: Any) -> None:
            self.send_data(status, 'application/json; charset=utf-8', json.dumps(payload, ensure_ascii=False).encode())

        def valid_host(self) -> bool:
            return self.headers.get('Host') == f'127.0.0.1:{server.server_port}'

        def do_GET(self) -> None:
            if not self.valid_host():
                self.send_error(403)
                return
            route = urlsplit(self.path)
            try:
                if route.path == '/':
                    self.send_data(200, 'text/html; charset=utf-8', editor.read_bytes())
                elif route.path == '/layout_model.js':
                    self.send_data(200, 'text/javascript; charset=utf-8', model.read_bytes())
                elif route.path == '/api/layout':
                    with lock:
                        data = load()
                        sizes = {}
                        for name, path in files.items():
                            with Image.open(path) as image:
                                sizes[name] = list(image.size)
                        fingerprint = image_fingerprint(files)
                        self.send_json(200, {'layout': layout_content(data), 'revision': digest([data, fingerprint]),
                                             'confirmed': layout_confirmed(project, data, args.layout),
                                             'layout_sha256': digest(layout_content(data)),
                                             'images_sha256': fingerprint,
                                             'asset_sizes': sizes, 'destination': args.layout})
                elif route.path == '/api/image':
                    name = (parse_qs(route.query).get('path') or [''])[0]
                    path = files.get(name)
                    if path is None or project_file(project, name) != path:
                        self.send_error(404)
                    else:
                        self.send_data(200, mimetypes.guess_type(path.name)[0] or 'image/png', path.read_bytes())
                else:
                    self.send_error(404)
            except (OSError, ValueError) as error:
                self.send_json(400, {'error': str(error)})

        def do_POST(self) -> None:
            if urlsplit(self.path).path != '/api/layout':
                self.send_error(404)
                return
            if (not self.valid_host() or self.headers.get('Origin') != f'http://127.0.0.1:{server.server_port}'
                    or self.headers.get('Content-Type', '').split(';')[0] != 'application/json'):
                self.send_error(403)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 2_000_000:
                    raise ValueError('invalid request size')
                request = json.loads(self.rfile.read(length))
                if not isinstance(request, dict):
                    raise ValueError('request must be an object')
                data = request.get('layout')
                if not isinstance(data, dict):
                    raise ValueError('layout must be an object')
                validate_layout(project, data)
                data = layout_content(data)
                if not allowed(data):
                    raise ValueError('registered resources, source pages and page sizes cannot change in the editor')
                confirm = request.get('confirm') is True
                with lock:
                    current = load()
                    fingerprint = image_fingerprint(files)
                    if request.get('revision') != digest([current, fingerprint]):
                        self.send_json(409, {'error': '布局或图片已变化，请保留当前数值后刷新检查；未覆盖文件。'})
                        return
                    if confirm:
                        data['confirmation'] = {
                            'confirmed_at': datetime.now().astimezone().isoformat(timespec='seconds'),
                            'layout_sha256': digest(data),
                            'images_sha256': fingerprint,
                        }
                    confirmed = layout_confirmed(project, data, args.layout)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    fd, temporary = tempfile.mkstemp(prefix='.layout-', suffix='.tmp', dir=destination.parent)
                    try:
                        with os.fdopen(fd, 'w', encoding='utf-8') as output:
                            json.dump(data, output, ensure_ascii=False, indent=2, allow_nan=False)
                            output.write('\n')
                        os.replace(temporary, destination)
                    finally:
                        if os.path.exists(temporary):
                            os.unlink(temporary)
                    self.send_json(200, {'revision': digest([data, fingerprint]), 'confirmed': confirmed, 'path': args.layout})
            except (OSError, ValueError) as error:
                self.send_json(400, {'error': str(error)})

    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'Open: http://127.0.0.1:{server.server_port}/', flush=True)
    print(f'Saving to: {destination}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
