#!/usr/bin/env python3
"""Serve the local sprite editor and save confirmed regions, one page at a time."""
from __future__ import annotations

import argparse
import io
import json
import mimetypes
import os
import tempfile
import threading
from dataclasses import dataclass
from functools import lru_cache
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from PIL import Image
from asset_library import load_library, reference_key
from prepare_sprite_reuse import prepare_files
from split_sprite_sheet import file_digest, regions_confirmed, regions_digest, reviewed_boxes


class BlockedChange(ValueError):
    """A save that would leave other pages referencing a shared component that no longer exists."""

    def __init__(self, message: str, blocked: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.blocked = blocked


@dataclass
class Page:
    """One source image with its own regions file and its own confirmation."""
    id: str
    title: str
    source: Path
    destination: Path
    draft: Path | None
    image_size: tuple[int, int]

    def load(self) -> tuple[dict[str, Any], bool]:
        initial = self.destination if self.destination.is_file() else self.draft
        if initial is None:
            return {'image_size': list(self.image_size), 'regions': []}, False
        data = json.loads(initial.read_text(encoding='utf-8'))
        return data, initial == self.destination and regions_confirmed(data, self.source)


def shared_key(region: Any) -> str | None:
    """Library key of a region marked as a shared component; None for every other region."""
    if not isinstance(region, dict) or region.get('shared') is not True or region.get('role', 'export') != 'export':
        return None
    try:
        return reference_key({k: region[k] for k in ('component_id', 'state') if region.get(k) is not None})
    except ValueError:
        return None


def referenced_keys(regions: list[Any]) -> dict[str, list[str]]:
    """{library key: region IDs} for the regions of one page that reuse a library or shared component."""
    found: dict[str, list[str]] = {}
    for region in regions:
        if not isinstance(region, dict) or region.get('library_ref') is None:
            continue
        try:
            key = reference_key(region['library_ref'])
        except ValueError:
            continue
        found.setdefault(key, []).append(str(region.get('region_id')))
    return found


def page_regions(page: Page) -> tuple[list[Any], bool]:
    try:
        data, confirmed = page.load()
    except (OSError, ValueError):
        return [], False
    regions = data.get('regions') if isinstance(data, dict) else None
    return (regions if isinstance(regions, list) else []), confirmed


def describe_references(references: list[tuple[Page, list[str]]]) -> str:
    return '、'.join(f'「{page.title}」（{len(ids)} 处）' for page, ids in references)


def read_pages(args: argparse.Namespace, parser: argparse.ArgumentParser) -> tuple[list[Page], Path | None]:
    """Pages come from one source on the command line or from a --pages file."""
    if (args.source is None) == (args.pages is None):
        parser.error('give either a source image or --pages')
    library = args.library
    if args.pages:
        if args.regions or args.draft:
            parser.error('--pages lists regions and drafts per page; drop --regions and --draft')
        base = args.pages.resolve().parent
        try:
            config = json.loads(args.pages.read_text(encoding='utf-8'))
            entries = [
                (entry['id'], entry.get('title') or entry['id'], base / entry['source'],
                 base / entry['regions'], base / entry['draft'] if entry.get('draft') else None)
                for entry in config['pages']
            ]
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(f'cannot read --pages: {error!r}')
        if library is None:
            # The project library sits beside review-pages.json unless the file names another one.
            library = base / (config.get('library') or 'asset-library.json')
    else:
        entries = [('default', args.source.name, args.source,
                    args.regions or args.source.with_suffix('.regions.json'), args.draft)]
    protected = {Path(__file__).resolve(), Path(__file__).with_name('sprite_review.html').resolve()}
    pages: list[Page] = []
    for page_id, title, source, destination, draft in entries:
        source, destination = source.resolve(), destination.resolve()
        draft = draft.resolve() if draft else None
        if not source.is_file():
            parser.error(f'source image not found: {source}')
        if destination == source or destination in protected:
            parser.error('destination must not overwrite the source image or editor')
        if draft and not draft.is_file():
            parser.error(f'draft JSON not found: {draft}')
        if any(page_id == page.id or destination == page.destination for page in pages):
            parser.error(f'page IDs and regions files must be unique: {page_id}')
        with Image.open(source) as image:
            pages.append(Page(str(page_id), str(title), source, destination, draft, image.size))
    if not pages:
        parser.error('--pages lists no pages')
    return pages, library.resolve() if library else None


def write_regions(destination: Path, data: dict | bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_bytes(data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)


def promote_source(pages: list[Page], target_page: Page, request: dict, library: dict, library_path: Path | None = None) -> None:
    if not isinstance(request, dict) or type(request.get('delete_old')) is not bool:
        raise ValueError('请选择保留或删除原来源框')
    key = request.get('key')
    if not isinstance(key, str):
        raise ValueError('请选择要更换来源的公共组件')
    docs = {p.id: p.load()[0] for p in pages}
    marks = [(p, r) for p in pages for r in docs[p.id]['regions'] if shared_key(r) == key]
    if len(marks) > 1 or not marks and key not in library:
        raise ValueError('公共组件没有唯一来源，请刷新')
    old_page, old = marks[0] if marks else (None, None)
    expected = (old_page.id, old.get('region_id')) if old_page else (None, None)
    if expected != (request.get('old_page'), request.get('old_id')):
        raise ValueError('来源已经改变，请刷新')
    if old is None and request['delete_old']:
        raise ValueError('没有可删除的原来源框，请保留原框')
    source = old if old is not None else library[key]
    ref = {k: source[k] for k in ('component_id', 'state') if source.get(k) is not None}
    region = next((r for r in docs[target_page.id]['regions'] if r.get('region_id') == request.get('region_id')), None)
    if region is None or region.get('role') != 'exclude' or not (
        region.get('library_ref') is not None and reference_key(region['library_ref']) == key or
        old_page is target_page and region.get('asset_ref') == old['region_id']
    ):
        raise ValueError('选区已不再引用该公共组件，请刷新')
    if old_page:
        for r in docs[old_page.id]['regions']:
            if r.get('asset_ref') == old['region_id']:
                del r['asset_ref']
                r['library_ref'] = ref
    for field in ('asset_ref', 'library_ref', 'state'):
        region.pop(field, None)
    region.update(ref, role='export', shared=True)
    if old is not None:
        if request['delete_old']:
            docs[old_page.id]['regions'].remove(old)
        else:
            for field in ('shared', 'component_id', 'state'):
                old.pop(field, None)
            old.update(role='exclude', library_ref=ref)
    changed = [target_page] if old_page is None or old_page is target_page else [target_page, old_page]
    writes = []
    for p in changed:
        docs[p.id].pop('confirmation', None)
        if docs[p.id]['regions']:
            reviewed_boxes(docs[p.id], p.image_size)
        writes.append((p.destination, docs[p.id]))
    if key in library:
        if library_path is None:
            raise ValueError('找不到公共素材库，请刷新')
        data = json.loads(library_path.read_text(encoding='utf-8'))
        data['assets'] = [a for a in data['assets'] if reference_key({k: a[k] for k in ('component_id', 'state') if a.get(k) is not None}) != key]
        writes.append((library_path, data))
    backups = {path: path.read_bytes() if path.exists() else None for path, _ in writes}
    written = []
    try:
        for path, data in writes:
            write_regions(path, data)
            written.append(path)
    except OSError:
        for path in reversed(written):
            if backups[path] is None:
                path.unlink(missing_ok=True)
            else:
                write_regions(path, backups[path])
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs='?', help="Source image to review")
    parser.add_argument("--regions", type=Path, help="Destination JSON (default: <source>.regions.json)")
    parser.add_argument("--draft", type=Path, help="Optional initial detection JSON")
    parser.add_argument("--pages", type=Path, help="JSON listing several pages: {library?, pages: [{id, title?, source, regions, draft?}]}")
    parser.add_argument("--library", type=Path, help="Asset library JSON whose assets regions may reuse")
    parser.add_argument("--port", type=int, default=0, help="Local port; default chooses an available port")
    args = parser.parse_args()
    pages, library_path = read_pages(args, parser)

    def current_library() -> dict[str, dict[str, Any]]:
        """Read on every request: rebuilding the library needs no restart; a missing file is an empty library."""
        if library_path is None or not library_path.is_file():
            return {}
        return load_library(library_path)

    try:
        library = current_library()
    except (OSError, ValueError) as error:
        parser.error(f'cannot read asset library: {error}')
    prepared_reports = []
    for page in pages:
        if not page.draft or page.destination.exists():
            continue
        # Finish candidate reuse before exposing the page; never alter saved user work.
        version = 1
        while True:
            prepared = page.destination.with_name(f'{page.destination.stem}-reuse-draft-v{version}.json')
            reuse_report = page.destination.with_name(f'{page.destination.stem}-reuse-report-v{version}.json')
            if not prepared.exists() and not reuse_report.exists():
                break
            version += 1
        try:
            summary = prepare_files(page.source, page.draft, prepared, reuse_report, library_path if library else None)
        except (OSError, ValueError) as error:
            parser.error(f'cannot prepare reusable regions: {error}')
        page.draft = prepared
        prepared_reports.append((summary, reuse_report))
    by_id = {page.id: page for page in pages}
    editor = Path(__file__).with_name('sprite_review.html')

    # Checks read every page's file, so saves run one at a time.
    save_lock = threading.Lock()

    @lru_cache(maxsize=4)
    def page_image(page_id: str) -> Image.Image:
        with Image.open(by_id[page_id].source) as opened:
            return opened.convert('RGBA')

    def shared_listing(library: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """Shared marks and reuse references of every page, read from the regions files each time."""
        marks, references = [], []
        for page in pages:
            regions, confirmed = page_regions(page)
            for region in regions:
                key = shared_key(region)
                if key is not None:
                    marks.append({
                        'key': key, 'component_id': region['component_id'], 'state': region.get('state'),
                        'name': region.get('name'), 'page': page.id, 'title': page.title,
                        'region_id': region.get('region_id'), 'bbox': region.get('bbox'),
                        'confirmed': confirmed, 'in_library': key in library,
                    })
            for key, region_ids in referenced_keys(regions).items():
                references.append({'key': key, 'page': page.id, 'title': page.title, 'region_ids': region_ids})
        return {'marks': marks, 'references': references}

    def check_shared(page: Page, data: dict[str, Any], library: dict[str, dict[str, Any]]) -> None:
        """One source page per shared component; a pending one stays marked while other pages reference it."""
        new_marks = {key for key in map(shared_key, data['regions']) if key is not None}
        old_marks = {key for key in map(shared_key, page_regions(page)[0]) if key is not None}
        others = [(other, page_regions(other)[0]) for other in pages if other is not page]
        for key in sorted(new_marks):
            if key not in old_marks and key in library:
                raise ValueError(f'素材库已有 {key}，请改为引用它，不要再标为公共组件')
            owner = next((other for other, regions in others if key in map(shared_key, regions)), None)
            if owner is not None:
                raise ValueError(f'公共组件 {key} 已在「{owner.title}」标记，同一个组件只能有一个来源页；请改为引用它')
        blocked = []
        for key in sorted(old_marks - new_marks - set(library)):
            users = [(other, referenced_keys(regions)[key]) for other, regions in others
                     if key in referenced_keys(regions)]
            if users:
                blocked.append({'key': key, 'pages': [
                    {'page': other.id, 'title': other.title, 'region_ids': ids} for other, ids in users]})
        if blocked:
            first = blocked[0]
            users = [(by_id[entry['page']], entry['region_ids']) for entry in first['pages']]
            raise BlockedChange(
                f'公共组件 {first["key"]} 仍被{describe_references(users)}引用，请先到这些页面改掉引用', blocked)

    def check_library_links(page: Page, data: dict[str, Any], library: dict[str, dict[str, Any]]) -> None:
        # Shared components marked on other pages count as library assets that are still pending.
        marked = {key for other in pages if other is not page
                  for key in map(shared_key, page_regions(other)[0]) if key is not None}
        for region in data['regions']:
            if region.get('library_ref') is None:
                continue
            key = reference_key(region['library_ref'])
            if key not in library and key not in marked:
                raise ValueError(f'library asset not found: {key}')

    class Handler(BaseHTTPRequestHandler):
        def send_data(self, status: int, content_type: str, data: bytes, cache: bool = False) -> None:
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            # Crops of an unchanged source and versioned library images may be reused; everything else is live.
            self.send_header('Cache-Control', 'private, max-age=3600' if cache else 'no-store')
            self.end_headers()
            self.wfile.write(data)

        def send_json(self, status: int, payload: Any) -> None:
            self.send_data(status, 'application/json', json.dumps(payload, ensure_ascii=False).encode())

        def page(self) -> Page | None:
            """The page named by ?page=…; the first page when none is named."""
            requested = parse_qs(urlsplit(self.path).query).get('page')
            return by_id.get(requested[0]) if requested else pages[0]

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            page = self.page()
            if path == '/':
                self.send_data(200, 'text/html; charset=utf-8', editor.read_bytes())
            elif path == '/api/pages':
                listing = []
                for item in pages:
                    try:
                        data, confirmed = item.load()
                        count = len(data.get('regions') or [])
                    except (OSError, ValueError, AttributeError):
                        confirmed, count = False, 0
                    listing.append({'id': item.id, 'title': item.title, 'confirmed': confirmed, 'region_count': count})
                self.send_json(200, {'pages': listing, 'current': page.id if page else None})
            elif path == '/api/library':
                try:
                    library = current_library()
                except (OSError, ValueError) as error:
                    self.send_json(400, {'error': f'cannot read asset library: {error}'})
                    return
                self.send_json(200, {'assets': [
                    {k: asset.get(k) for k in ('key', 'component_id', 'state', 'name', 'origin', 'dimensions', 'sha256')}
                    for asset in library.values()
                ], **shared_listing(library)})
            elif path == '/api/library/image':
                # Only files the library lists can be read; the key never becomes a path.
                try:
                    asset = current_library().get((parse_qs(urlsplit(self.path).query).get('key') or [''])[0])
                except (OSError, ValueError):
                    asset = None
                if asset is None or not asset['file'].is_file():
                    self.send_error(404)
                else:
                    versioned = (parse_qs(urlsplit(self.path).query).get('v') or [''])[0]
                    self.send_data(200, 'image/png', asset['file'].read_bytes(),
                                   cache=bool(versioned) and str(asset.get('sha256', '')).startswith(versioned))
            elif page is None:
                self.send_error(404)
            elif path == '/api/image':
                self.send_data(200, mimetypes.guess_type(page.source.name)[0] or 'application/octet-stream', page.source.read_bytes())
            elif path == '/api/crop':
                # Thumbnail of a box on any page, e.g. a shared component that is still waiting to be generated.
                query = parse_qs(urlsplit(self.path).query)
                try:
                    x, y, w, h = (int(value) for value in (query.get('bbox') or [''])[0].split(','))
                    size = min(480, max(16, int((query.get('size') or ['240'])[0])))
                except ValueError:
                    self.send_error(400)
                    return
                width, height = page.image_size
                if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
                    self.send_error(400)
                    return
                crop = page_image(page.id).crop((x, y, x + w, y + h))
                crop.thumbnail((size, size))
                output = io.BytesIO()
                crop.save(output, 'PNG')
                self.send_data(200, 'image/png', output.getvalue(), cache=True)
            elif path == '/api/regions':
                try:
                    data, confirmed = page.load()
                    self.send_json(200, {'regions': data, 'destination': str(page.destination), 'confirmed': confirmed,
                                         'source_sha256': file_digest(page.source)})
                except (OSError, ValueError) as error:
                    self.send_json(400, {'error': str(error)})
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            page = self.page()
            route = urlsplit(self.path).path
            if route not in ('/api/regions', '/api/promote') or page is None:
                self.send_error(404)
                return
            expected_origin = f'http://127.0.0.1:{server.server_port}'
            if self.headers.get('Origin') != expected_origin or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                self.send_error(403, 'Invalid origin or content type')
                return
            destination = page.destination
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0 or length > 1_000_000:
                    raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(length))
                if route == '/api/promote':
                    with save_lock:
                        promote_source(pages, page, data, current_library(), library_path)
                    self.send_json(200, {'promoted': True})
                    return
                # Ordinary saves clear the user confirmation.
                confirm = isinstance(data, dict) and data.pop('confirm', False) is True
                reviewed_by = data.pop('reviewed_by', 'user') if isinstance(data, dict) else 'user'
                source_hash = data.pop('source_sha256', None) if isinstance(data, dict) else None
                if reviewed_by not in ('agent', 'user') or (confirm and reviewed_by != 'user'):
                    raise ValueError('Only a user can confirm regions in the sprite review page')
                if isinstance(data, dict):
                    data.pop('confirmation', None)
                if isinstance(data, dict) and data.get('regions') == []:
                    if data.get('image_size') != list(page.image_size):
                        raise ValueError('image_size must match the source image')
                    if confirm:
                        raise ValueError('cannot confirm without regions')
                else:
                    reviewed_boxes(data, page.image_size)
                with save_lock:
                    previous, _ = page.load()
                    if 'popup_bbox' in previous:
                        data['popup_bbox'] = previous['popup_bbox']
                        if data['regions']:
                            reviewed_boxes(data, page.image_size)
                    library = current_library()
                    check_shared(page, data, library)
                    if confirm:
                        if not data['regions']:
                            raise ValueError('at least one region is required to confirm')
                        fingerprint = file_digest(page.source)
                        if source_hash is not None and source_hash != fingerprint:
                            self.send_json(409, {'error': '源图已变化，请重新检查选区；未覆盖文件。'})
                            return
                        # Drafts may point at assets that do not exist yet; a review may not.
                        check_library_links(page, data, library)
                        data['confirmation'] = {
                            'confirmed_at': datetime.now().astimezone().isoformat(timespec='seconds'),
                            'reviewed_by': reviewed_by,
                            'regions_sha256': regions_digest(data),
                            'source': page.source.name,
                            'source_sha256': fingerprint,
                        }
                    write_regions(destination, data)
                self.send_json(200, {'path': str(destination), 'confirmed': confirm})
            except BlockedChange as error:
                self.send_json(409, {'error': str(error), 'blocked': error.blocked})
            except (ValueError, OSError, json.JSONDecodeError) as error:
                self.send_json(400, {'error': str(error)})

    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'Open: http://127.0.0.1:{server.server_port}/', flush=True)
    for page in pages:
        prefix = 'Saving to' if len(pages) == 1 else f'Page {page.id} saves to'
        print(f'{prefix}: {page.destination}', flush=True)
    if library_path:
        state = f'{len(library)} asset(s)' if library_path.is_file() else 'not built yet; read again on refresh'
        print(f'Asset library: {library_path} ({state})', flush=True)
    for summary, reuse_report in prepared_reports:
        print(f"Prepared reuse: {len(summary['reused_regions'])}; similar candidates: {len(summary['similar_candidates'])}; "
              f"library reuse: {len(summary['library_reused'])}; report: {reuse_report}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
