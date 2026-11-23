#!/usr/bin/env python3
"""Build the project asset library that page reviews reuse instead of exporting again."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import yaml
from PIL import Image
from layout_review_server import project_file
from shared_resource_review import load_batch, submitted_items

ID_PATTERN = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")


def library_key(component_id: str, state: str | None = None) -> str:
    return f"{component_id}@{state}" if state else component_id


def reference_key(reference: Any) -> str:
    """Key named by a region's library_ref; malformed references raise ValueError."""
    if not isinstance(reference, dict) or set(reference) - {"component_id", "state"}:
        raise ValueError("library_ref must be a mapping with component_id and optional state")
    component_id, state = reference.get("component_id"), reference.get("state")
    if not isinstance(component_id, str) or not ID_PATTERN.fullmatch(component_id):
        raise ValueError("library_ref.component_id must use snake_case")
    if state is not None and (not isinstance(state, str) or not state):
        raise ValueError("library_ref.state must be a non-empty string")
    return library_key(component_id, state)


def load_library(path: Path) -> dict[str, dict[str, Any]]:
    """Read a library file into {key: asset}; each asset gains an absolute ``file``."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid asset library JSON: {path}: {error}") from error
    assets = data.get("assets") if isinstance(data, dict) else None
    if not isinstance(assets, list):
        raise ValueError(f"asset library requires an 'assets' list: {path}")
    library: dict[str, dict[str, Any]] = {}
    for asset in assets:
        if not isinstance(asset, dict) or not isinstance(asset.get("path"), str):
            raise ValueError("every library asset needs component_id and path")
        key = reference_key({k: asset[k] for k in ("component_id", "state") if asset.get(k) is not None})
        if key in library:
            raise ValueError(f"asset library lists {key!r} more than once")
        library[key] = {**asset, "key": key, "file": (path.parent / asset["path"]).resolve()}
    return library


def check_shared_reviews(project: Path, assets: list[dict[str, Any]]) -> None:
    """Only promote the exact resource and PNG accepted in the latest user batch."""
    approvals_path = project / 'contracts/approvals.yaml'
    approvals = yaml.safe_load(approvals_path.read_text()) if approvals_path.is_file() else {}
    if not isinstance(approvals, dict) or not isinstance(approvals.get('approvals', []), list):
        raise ValueError('approvals.yaml requires an approvals list')
    batches = {row['target']: row for row in approvals.get('approvals', [])
               if isinstance(row, dict) and isinstance(row.get('target'), str)
               and row.get('gate') == 'shared-assets' and row.get('source', 'user') == 'user'}
    passed: dict[str, set[tuple[str, str, str | None, str | None, str | None]]] = {}
    for asset in assets:
        origin = asset.get('origin') or ''
        if not asset.get('shared'):
            continue
        if origin not in passed:
            record = batches.get(origin)
            if not record or not str(record.get('quote') or '').strip() or not record.get('recorded_at'):
                raise ValueError(f'{origin}: missing user shared-assets approval')
            manifest = project_file(project, record.get('review_manifest'))
            batch = load_batch(manifest, manifest.with_name('index.html'), project)
            result = json.loads(project_file(project, record.get('review_result')).read_text())
            try:
                rows = submitted_items(batch, result)
            except ValueError as error:
                raise ValueError(f'{origin}: {error}') from error
            passed[origin] = {
                (item['resource_id'], item['candidate']['sha256'], item.get('variant'),
                 item.get('component_id'), item.get('state'))
                for item, row in zip(batch['items'], rows, strict=True) if row['status'] == 'pass'
            }
        expected = (asset['name'], asset['sha256'], asset.get('variant'), asset.get('component_id'), asset.get('state'))
        if expected not in passed[origin]:
            raise ValueError(f'{origin}: {asset["name"]} has no passing review for this PNG and variant')


def build_library(output: Path, manifests: list[tuple[str, Path]]) -> dict[str, Any]:
    """Collect the items of split manifests; the same component and state may come from one place only."""
    assets: list[dict[str, Any]] = []
    origins: dict[str, str] = {}
    for label, manifest_path in manifests:
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
        items = manifest.get("items") if isinstance(manifest, dict) else None
        if not isinstance(items, list) or not items:
            raise ValueError(f"split manifest has no items: {manifest_path}")
        shared_batch = label == "shared" or label.startswith("shared-")
        for item in items:
            file = (manifest_path.parent / item["path"]).resolve()
            if not file.is_file():
                raise ValueError(f"{label}: missing PNG {file}")
            component_id, state = item.get("component_id") or item["id"], item.get("state")
            key = reference_key({"component_id": component_id, **({"state": state} if state else {})})
            if key in origins:
                raise ValueError(
                    f"{key!r} is exported by both {origins[key]!r} and {label!r}; "
                    "keep one export and reuse it from the other page"
                )
            origins[key] = label
            with Image.open(file) as image:
                dimensions = list(image.size)
            asset = {
                "component_id": component_id, "state": state, "variant": item.get("variant"),
                "name": item["id"], "origin": label,
                "path": Path(os.path.relpath(file, output.parent.resolve())).as_posix(),
                "dimensions": dimensions, "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
                **({"shared": True} if shared_batch or item.get("shared") is True else {}),
            }
            assets.append({k: v for k, v in asset.items() if v is not None})
    check_shared_reviews(output.parent, assets)
    library = {"schema_version": 1, "assets": assets}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(library, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return library


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Library JSON, usually <project>/asset-library.json")
    parser.add_argument(
        "--manifest", action="append", required=True, metavar="LABEL=PATH",
        help="A sprite-manifest.yaml and where it comes from (shared-v1, a page ID …); repeatable",
    )
    args = parser.parse_args()
    manifests = []
    for value in args.manifest:
        label, separator, path = value.partition("=")
        if not separator or not label or not path:
            parser.error(f"--manifest expects LABEL=PATH, got {value!r}")
        manifests.append((label, Path(path)))
    try:
        library = build_library(args.output, manifests)
    except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
        parser.exit(2, f"error: {error}\n")
    print(f"Asset library: {args.output} ({len(library['assets'])} asset(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
