#!/usr/bin/env python3
"""Build a file://-compatible, default-pass human review from a paired-image manifest."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from PIL import Image


def load_batch(manifest_path: Path, output_path: Path, project_root: Path) -> dict:
    manifest_path, output_path = manifest_path.resolve(), output_path.resolve()
    data = json.loads(manifest_path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('project_id'), str) or not data['project_id']:
        raise ValueError('project_id is required')
    project_root = project_root.resolve()
    if project_root.name != data['project_id'] or not manifest_path.is_relative_to(project_root):
        raise ValueError('manifest must be inside the matching project directory')
    items = data.get('items')
    if not isinstance(items, list) or not items:
        raise ValueError('items must be a nonempty list')
    ids, indexes, snapshot = set(), set(), []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('Each item must be an object')
        identity, index = item.get('id'), item.get('index')
        if not isinstance(identity, str) or not identity or identity in ids:
            raise ValueError('Each item needs a unique, nonempty id')
        if type(index) is not int or index < 1 or index in indexes:
            raise ValueError('Each item needs a unique, positive integer index')
        ids.add(identity)
        indexes.add(index)
        for field in ('reference', 'candidate'):
            image = item.get(field)
            if not isinstance(image, dict):
                raise ValueError(f'{identity}: {field} must be an image object')
            raw = image.get('path', '')
            if not isinstance(raw, str) or not raw or urlsplit(raw).scheme or raw.startswith('//'):
                raise ValueError(f'{identity}: {field} must name a local image')
            path = (manifest_path.parent / raw).resolve()
            if not path.is_relative_to(project_root):
                raise ValueError(f'{identity}: {field} path escapes project')
            if not path.is_file():
                raise ValueError(f'{identity}: missing {field}: {path}')
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if image.get('sha256') != digest:
                raise ValueError(f'{identity}: stale {field} SHA256')
            with Image.open(path) as im:
                if image.get('size') != list(im.size):
                    raise ValueError(f'{identity}: incorrect {field} dimensions')
                im.verify()
            image['url'] = quote(os.path.relpath(path, output_path.parent).replace(os.sep, '/'), safe='/')
        parent = item.get('parent_url')
        if parent is not None:
            if not isinstance(parent, str) or not parent or urlsplit(parent).scheme or parent.startswith('//'):
                raise ValueError(f'{identity}: parent must name a local image')
            path = (output_path.parent / unquote(parent)).resolve()
            if not path.is_relative_to(project_root):
                raise ValueError(f'{identity}: parent path escapes project')
            if path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp', '.gif'} or not path.is_file():
                raise ValueError(f'{identity}: invalid parent image: {parent}')
            item['parent_url'] = quote(os.path.relpath(path, output_path.parent).replace(os.sep, '/'), safe='/')
        reviewed_state = [item.get(key) for key in ('resource_id', 'name', 'variant', 'component_id', 'state')]
        snapshot.append([index, identity, *reviewed_state, item['reference']['sha256'], item['candidate']['sha256']])
    data['items'] = sorted(items, key=lambda item: item['index'])
    snapshot.sort()
    data['batch_id'] = hashlib.sha256(json.dumps(snapshot, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    data['default_status'] = 'pass'
    data['user_submission_required'] = True
    return data


def submitted_items(batch: dict, result: dict) -> list[dict]:
    """Verify every submitted decision against the current batch before using it."""
    if (not isinstance(result, dict) or result.get('type') != 'shared-resource-human-review'
            or not result.get('submitted_at') or result.get('batch_id') != batch['batch_id']
            or result.get('project_id') != batch['project_id']):
        raise ValueError('shared review result does not match current batch')
    rows = result.get('items')
    if (not isinstance(rows, list) or len(rows) != len(batch['items'])
            or any(not isinstance(row, dict) or not isinstance(row.get('id'), str) for row in rows)):
        raise ValueError('incomplete shared review result')
    by_id = {row['id']: row for row in rows}
    for item in batch['items']:
        row = by_id.get(item['id'], {})
        if (any(row.get(k) != item.get(k) for k in ('index', 'resource_id', 'name', 'variant'))
                or row.get('status') not in ('pass', 'reject')
                or any(not isinstance(row.get(k), dict) or row[k].get('sha256') != item[k]['sha256']
                       for k in ('candidate', 'reference'))):
            raise ValueError(f'mismatched shared review item {item["id"]}')
    return [by_id[item['id']] for item in batch['items']]


def render_html(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    if template.count("/*__REVIEW_DATA__*/") != 1:
        raise ValueError("Review template must have exactly one data marker")
    return template.replace("/*__REVIEW_DATA__*/", "window.RESOURCE_REVIEW = " + payload + ";")


def build(manifest_path: Path, output_path: Path, project_root: Path) -> dict:
    data = load_batch(manifest_path, output_path, project_root)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_html(data), encoding="utf-8")
    return {"items": len(data['items']), "batch_id": data['batch_id'], "html": str(output_path)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--project-root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.manifest, args.output, args.project_root), ensure_ascii=False))