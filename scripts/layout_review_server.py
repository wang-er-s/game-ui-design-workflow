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


def _resolve_v3_path(
    project: Path,
    value: Any,
    layout_dir: Path | None = None,
    screen_id: str | None = None,
) -> Path:
    """Resolve a v3 layout file path relative to layout_dir, pages/<screen_id>, or project root."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'file path must stay inside {project.name}')
    raw = value.strip()
    if '\\' in raw or raw.startswith('/') or Path(raw).is_absolute():
        raise ValueError(f'file path escapes project: {value!r}')
    project_root = project.resolve()
    candidates: list[Path] = []
    if layout_dir is not None:
        candidates.append((layout_dir.resolve() / raw).resolve())
    if isinstance(screen_id, str) and screen_id.strip():
        candidates.append((project_root / 'pages' / screen_id / raw).resolve())
    for candidate in candidates:
        if candidate.is_relative_to(project_root) and candidate.is_file():
            return candidate
    primary = project_file(project_root, raw)
    if primary.is_file():
        return primary
    for candidate in candidates:
        if not candidate.is_relative_to(project_root):
            raise ValueError(f'file path escapes project: {value!r}')
    return primary


def _resolve_layer_hires_size(
    project: Path,
    layer: dict[str, Any],
    layout_dir: Path | None,
    screen_id: str | None,
) -> tuple[int, int] | None:
    """Return hi-res (w, h) for hires_file or shared_ref when resolvable inside project."""
    candidates: list[Path] = []
    hires_ref = layer.get('hires_file')
    if isinstance(hires_ref, str) and hires_ref.strip():
        try:
            candidates.append(_resolve_v3_path(project, hires_ref, layout_dir, screen_id))
        except ValueError:
            pass
    shared_ref = layer.get('shared_ref')
    if isinstance(shared_ref, str) and shared_ref.strip():
        try:
            shared_path = _resolve_shared_ref(project, shared_ref, str(layer.get('id', 'layer')))
            if shared_path is not None:
                candidates.append(shared_path)
        except ValueError:
            pass
    for path in candidates:
        if path.is_file():
            try:
                with Image.open(path) as image:
                    if image.format == 'PNG':
                        return image.size
            except (OSError, ValueError):
                continue
    return None


def _resolve_shared_ref(project: Path, shared_ref: Any, layer_id: str) -> Path | None:
    """Validate a layer's shared_ref against assets/shared/layers/ or asset-library.json when present."""
    if not isinstance(shared_ref, str) or not shared_ref.strip():
        raise ValueError(f'{layer_id}: shared_ref must be a non-empty string')
    ref = shared_ref.strip()
    ref_path = Path(ref)
    if ref_path.is_absolute() or '..' in ref_path.parts or '\\' in ref or ref.startswith('/'):
        raise ValueError(f'{layer_id}: invalid shared_ref path: {shared_ref!r}')

    project_root = project.resolve()
    shared_dir = project_root / 'assets' / 'shared' / 'layers'
    has_shared_dir = shared_dir.is_dir()
    if has_shared_dir:
        shared_dir_resolved = shared_dir.resolve()
        names = [ref] if ref.lower().endswith('.png') else [f'{ref}.png', ref]
        if '@' in ref:
            comp, _, state = ref.partition('@')
            if comp and state:
                names.extend([f'{comp}_{state}.png', f'{comp}.png'])
        for name in names:
            candidate = (shared_dir_resolved / name).resolve()
            if candidate.is_relative_to(shared_dir_resolved) and candidate.is_file():
                return candidate

    library_paths = [
        path for path in (project_root / 'asset-library.json', project_root / 'contracts' / 'asset-library.json')
        if path.is_file()
    ]
    for lib_path in library_paths:
        try:
            lib_data = json.loads(lib_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        assets = lib_data.get('assets') if isinstance(lib_data, dict) else None
        if not isinstance(assets, list):
            continue
        for asset in assets:
            if not isinstance(asset, dict) or not isinstance(asset.get('path'), str):
                continue
            comp_id = asset.get('component_id')
            state = asset.get('state')
            name = asset.get('name')
            keys = {k for k in (comp_id, name, f'{comp_id}@{state}' if comp_id and state else None) if k}
            if ref in keys or (ref.lower().endswith('.png') and ref[:-4] in keys):
                for base in (lib_path.parent.resolve(), project_root):
                    candidate = (base / asset['path']).resolve()
                    if candidate.is_relative_to(project_root) and candidate.is_file():
                        return candidate

    if has_shared_dir or library_paths:
        raise ValueError(f'{layer_id}: shared_ref {shared_ref!r} not found in assets/shared/layers/')
    return None


def validate_layout(project: Path, data: Any, *, layout_dir: Path | None = None) -> dict[str, Path]:
    """Validate legacy placement, hierarchy, single-page v3, or multi-page v3 index layouts."""
    if (not isinstance(data, dict) or type(data.get('schema_version')) is not int
            or data['schema_version'] not in (1, 2, 3)):
        raise ValueError('layout requires schema_version: 1, 2 or 3')
    version = data['schema_version']
    if version == 3 and 'pages' in data and 'layers' not in data:
        origin = data.get('coordinateOrigin', data.get('coordinate_system'))
        if origin is not None and origin != 'top-left':
            raise ValueError('v3 layout coordinateOrigin must be top-left')
        pages = data.get('pages')
        if not isinstance(pages, list) or not pages:
            raise ValueError('v3 multi-page layout index requires a non-empty pages list')
        project_root = project.resolve()
        files: dict[str, Path] = {}
        seen_pages: set[str] = set()
        for entry in pages:
            if not isinstance(entry, dict):
                raise ValueError('each v3 index page entry must be an object')
            page_id = entry.get('page_id') or entry.get('id')
            if not isinstance(page_id, str) or not page_id.strip():
                raise ValueError('each v3 index page entry requires a non-empty page_id')
            if page_id in seen_pages:
                raise ValueError(f'duplicate page_id in v3 layout index: {page_id}')
            seen_pages.add(page_id)
            layout_ref = entry.get('layout_path')
            page_layout_path = project_file(project_root, layout_ref)
            if page_layout_path.suffix != '.json' or not page_layout_path.is_file():
                raise ValueError(f'{page_id}: layout_path does not exist or is not JSON: {layout_ref!r}')
            try:
                page_data = json.loads(page_layout_path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as error:
                raise ValueError(f'{page_id}: cannot read {layout_ref}: {error}') from error
            if not isinstance(page_data, dict) or page_data.get('schema_version') != 3 or 'layers' not in page_data:
                raise ValueError(f'{page_id}: {layout_ref} must be a single-page v3 layout')
            files[page_layout_path.relative_to(project_root).as_posix()] = page_layout_path
            page_files = validate_layout(project_root, page_data, layout_dir=page_layout_path.parent)
            for ref_path in page_files.values():
                files[ref_path.relative_to(project_root).as_posix()] = ref_path
            if entry.get('source') is not None:
                src_path = project_file(project_root, entry['source'])
                with Image.open(src_path) as image:
                    if image.format not in {'PNG', 'JPEG', 'WEBP'}:
                        raise ValueError(f'{page_id}: source must be a PNG, JPEG or WebP image')
                files[src_path.relative_to(project_root).as_posix()] = src_path
        digest(data)
        return files
    if version == 3:
        origin = data.get('coordinateOrigin', data.get('coordinate_system'))
        if origin != 'top-left':
            raise ValueError('v3 layout coordinateOrigin must be top-left')
        canvas = data.get('canvas')
        if (not isinstance(canvas, dict)
                or type(canvas.get('width')) is not int or canvas['width'] <= 0
                or type(canvas.get('height')) is not int or canvas['height'] <= 0):
            raise ValueError('v3 layout requires canvas {width, height} with positive integers')
        screen_id = data.get('screen_id') if isinstance(data.get('screen_id'), str) else None
        files: dict[str, Path] = {}
        png_sizes: dict[str, tuple[int, int]] = {}
        if data.get('source') is not None:
            path = _resolve_v3_path(project, data['source'], layout_dir, screen_id)
            with Image.open(path) as image:
                if list(image.size) != [canvas['width'], canvas['height']]:
                    raise ValueError('v3 layout source dimensions must match canvas size')
                if image.format not in {'PNG', 'JPEG', 'WEBP'}:
                    raise ValueError('source must be a PNG, JPEG or WebP image')
            files[data['source']] = path
        layers = data.get('layers')
        if not isinstance(layers, list) or not layers:
            raise ValueError('v3 layout requires a non-empty layers list')
        layer_ids: set[str] = set()
        for layer in layers:
            if not isinstance(layer, dict) or not isinstance(layer.get('id'), str) or not layer['id'].strip():
                raise ValueError('each v3 layer requires a non-empty string id')
            if layer['id'] in layer_ids:
                raise ValueError(f'duplicate layer id: {layer["id"]}')
            layer_ids.add(layer['id'])
            if type(layer.get('zIndex')) is not int:
                raise ValueError(f'{layer["id"]}: zIndex must be an integer')
            for field in ('x', 'y', 'width', 'height'):
                val = layer.get(field)
                if type(val) not in (int, float) or not math.isfinite(val) or abs(val) > 1e9:
                    raise ValueError(f'{layer["id"]}: {field} must be a finite number')
            if layer['width'] <= 0 or layer['height'] <= 0:
                raise ValueError(f'{layer["id"]}: width and height must be positive')
            if 'shared_ref' in layer and layer['shared_ref'] is not None:
                _resolve_shared_ref(project, layer['shared_ref'], layer['id'])
            file_ref = layer.get('file')
            path = _resolve_v3_path(project, file_ref, layout_dir, screen_id)
            if file_ref not in png_sizes:
                with Image.open(path) as image:
                    if image.format != 'PNG':
                        raise ValueError('v3 layer asset must be PNG')
                    png_sizes[file_ref] = image.size
                    image.verify()
            files[file_ref] = path
            if 'slice' in layer and layer['slice'] is not None:
                slicing = layer['slice']
                pw, ph = png_sizes[file_ref]
                if not isinstance(slicing, dict) or slicing.get('type') not in ('full', '9-slice', '1:1', 'tile'):
                    raise ValueError(f'{layer["id"]}: invalid slice type')
                margins = slicing.get('margins')
                margins_ratio = slicing.get('margins_ratio')
                if margins is not None:
                    if (not isinstance(margins, list) or len(margins) != 4
                            or any(type(v) is not int or v < 0 for v in margins)):
                        raise ValueError(f'{layer["id"]}: slice margins must be four non-negative integers')
                    if slicing.get('type') == '9-slice':
                        fits_1to1 = margins[0] + margins[1] < pw and margins[2] + margins[3] < ph
                        if not fits_1to1:
                            hires_size = _resolve_layer_hires_size(project, layer, layout_dir, screen_id)
                            fits_hires = (
                                hires_size is not None
                                and margins[0] + margins[1] < hires_size[0]
                                and margins[2] + margins[3] < hires_size[1]
                            )
                            if not fits_hires:
                                raise ValueError(f'{layer["id"]}: 9-slice margins must leave a positive center')
                if margins_ratio is not None:
                    if (not isinstance(margins_ratio, list) or len(margins_ratio) != 4
                            or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 or v >= 0.5 for v in margins_ratio)):
                        raise ValueError(f'{layer["id"]}: slice margins_ratio must be four numbers in [0, 0.5)')
                    if margins_ratio[0] + margins_ratio[1] >= 1.0 or margins_ratio[2] + margins_ratio[3] >= 1.0:
                        raise ValueError(f'{layer["id"]}: 9-slice margins_ratio must leave a positive center')
            if 'shadow' in layer and layer['shadow'] is not None:
                shadow = layer['shadow']
                if not isinstance(shadow, dict):
                    raise ValueError(f'{layer["id"]}: shadow must be an object')
                for sfield in ('offsetX', 'offsetY'):
                    if sfield in shadow and shadow[sfield] is not None:
                        sv = shadow[sfield]
                        if type(sv) not in (int, float) or not math.isfinite(sv):
                            raise ValueError(f'{layer["id"]}: shadow.{sfield} must be a finite number')
                if 'blur' in shadow and shadow['blur'] is not None:
                    bv = shadow['blur']
                    if type(bv) not in (int, float) or not math.isfinite(bv) or bv < 0:
                        raise ValueError(f'{layer["id"]}: shadow.blur must be a non-negative finite number')
                if 'color' in shadow and shadow['color'] is not None and (not isinstance(shadow['color'], str) or not shadow['color'].strip()):
                    raise ValueError(f'{layer["id"]}: shadow.color must be a non-empty string')
        texts = data.get('texts', [])
        if not isinstance(texts, list):
            raise ValueError('v3 layout texts must be a list')
        for text_node in texts:
            if not isinstance(text_node, dict) or not isinstance(text_node.get('text'), str):
                raise ValueError('each v3 text node requires a string text')
        digest(data)
        return files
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


def layout_snapshot(project: Path, data: dict[str, Any], *, layout_dir: Path | None = None) -> tuple[str, str]:
    return digest(layout_content(data)), image_fingerprint(validate_layout(project, data, layout_dir=layout_dir))


def layout_confirmed(project: Path, data: dict[str, Any], value: str = 'layout.json') -> bool:
    layout_dir = project_file(project, value).parent
    layout_hash, images_hash = layout_snapshot(project, data, layout_dir=layout_dir)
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
    if data['schema_version'] == 3:
        if 'pages' in data and 'layers' not in data:
            return {
                'metadata': {key: value for key, value in layout_content(data).items()
                             if key not in {'schema_version', 'pages'}},
                'pages': data['pages'],
                'assets': sorted({page['layout_path'] for page in data['pages']}),
            }
        return {
            'metadata': {key: value for key, value in layout_content(data).items()
                         if key not in {'schema_version', 'layers'}},
            'pages': [],
            'assets': sorted({layer['file'] for layer in data['layers']}),
        }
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
        files = validate_layout(project, baseline, layout_dir=initial.parent)
        if destination in files.values() or destination in {editor.resolve(), Path(__file__).resolve()}:
            raise ValueError('layout destination would overwrite an input or editor')
        identity = editable_identity(baseline) if baseline['schema_version'] == 1 else None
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
        validate_layout(project, data, layout_dir=path.parent)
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
                            if path.suffix.lower() == '.json':
                                continue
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
                    if (
                        path is None
                        or path.suffix.lower() == '.json'
                        or not path.is_file()
                        or not path.resolve().is_relative_to(project.resolve())
                    ):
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
                validate_layout(project, data, layout_dir=destination.parent)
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
