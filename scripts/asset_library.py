#!/usr/bin/env python3
"""Build the project asset library that page reviews reuse instead of exporting again."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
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


def _infer_project_root(output: Path, explicit_project: Path | None = None) -> Path:
    if explicit_project is not None:
        return explicit_project.resolve()
    parent = output.resolve().parent
    if parent.name == "contracts":
        return parent.parent
    return parent


def _is_direct_layer_split(project: Path) -> bool:
    """Return True when the project uses Direct Layer Splitting without legacy sprite-regions."""
    if (project / "sprite-regions.json").is_file() or (project / "review-pages.json").is_file():
        return False
    regions_dir = project / "regions"
    if regions_dir.is_dir() and any(regions_dir.glob("*.regions.json")):
        return False
    layout_candidates = [project / "layout.json"]
    pages_dir = project / "pages"
    if pages_dir.is_dir():
        layout_candidates.extend(sorted(pages_dir.glob("*/layout.json")))
    for layout_path in layout_candidates:
        if layout_path.is_file():
            try:
                data = json.loads(layout_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("schema_version") == 3:
                    return True
            except (OSError, ValueError):
                pass
    layers_1to1 = project / "layers_1to1"
    if layers_1to1.is_dir() and any(layers_1to1.glob("*.png")):
        return True
    if pages_dir.is_dir():
        for page_1to1 in pages_dir.glob("*/layers_1to1"):
            if page_1to1.is_dir() and any(page_1to1.glob("*.png")):
                return True
    shared_layers = project / "assets" / "shared" / "layers"
    if shared_layers.is_dir() and any(shared_layers.glob("*.png")):
        return True
    return False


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
    base = path.resolve().parent
    project_fallback = base.parent if base.name == "contracts" else None
    for asset in assets:
        if not isinstance(asset, dict) or not isinstance(asset.get("path"), str):
            raise ValueError("every library asset needs component_id and path")
        key = reference_key({k: asset[k] for k in ("component_id", "state") if asset.get(k) is not None})
        if key in library:
            raise ValueError(f"asset library lists {key!r} more than once")
        resolved = (base / asset["path"]).resolve()
        if not resolved.is_file() and project_fallback is not None:
            alt = (project_fallback / asset["path"]).resolve()
            if alt.is_file():
                resolved = alt
        library[key] = {**asset, "key": key, "file": resolved}
    return library


def check_shared_reviews(project: Path, assets: list[dict[str, Any]]) -> None:
    """Only promote the exact resource and PNG accepted in the latest user batch.

    Direct Layer Splitting projects treat mid-way shared-review batches as optional:
    when neither ``shared-review/manifest.json`` nor a ``gate: shared-assets`` approval
    exists, direct-layer-split shared assets do not require legacy review clicks.
    When a shared-review batch was explicitly created (or legacy sprite-sheet mode is
    active), strict batch review verification is enforced.
    """
    project = project.resolve()
    approvals_path = project / 'contracts/approvals.yaml'
    approvals = yaml.safe_load(approvals_path.read_text(encoding='utf-8')) if approvals_path.is_file() else {}
    if not isinstance(approvals, dict) or not isinstance(approvals.get('approvals', []), list):
        raise ValueError('approvals.yaml requires an approvals list')
    batches = {row['target']: row for row in approvals.get('approvals', [])
               if isinstance(row, dict) and isinstance(row.get('target'), str)
               and row.get('gate') == 'shared-assets' and row.get('source', 'user') == 'user'}
    has_shared_review_batch = (project / 'shared-review' / 'manifest.json').is_file() or bool(batches)
    project_direct_split = _is_direct_layer_split(project)
    passed: dict[str, set[tuple[str, str, str | None, str | None, str | None]]] = {}
    for asset in assets:
        origin = asset.get('origin') or ''
        if not asset.get('shared'):
            continue
        if not has_shared_review_batch and (
            asset.get('mode') == 'direct-layer-split' or project_direct_split
        ):
            continue
        batch_key = asset.get('batch_id') or origin
        if (asset.get('mode') == 'direct-layer-split' or project_direct_split) and batch_key not in batches and batches:
            batch_key = next(reversed(list(batches.keys())))
        origin = batch_key
        if origin not in passed:
            record = batches.get(origin)
            if not record or not str(record.get('quote') or '').strip() or not record.get('recorded_at'):
                raise ValueError(f'{origin}: missing user shared-assets approval')
            manifest = project_file(project, record.get('review_manifest'))
            batch = load_batch(manifest, manifest.with_name('index.html'), project)
            result = json.loads(project_file(project, record.get('review_result')).read_text(encoding='utf-8'))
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


def _load_shared_manifest_index(shared_manifest: Path) -> dict[str, dict[str, Any]]:
    raw_text = shared_manifest.read_text(encoding="utf-8")
    data = json.loads(raw_text) if shared_manifest.suffix.lower() == ".json" else yaml.safe_load(raw_text)
    if not isinstance(data, dict):
        raise ValueError(f"shared manifest must be a JSON/YAML object: {shared_manifest}")
    entries = data.get("shared_assets")
    if entries is None:
        entries = data.get("assets")
    if not isinstance(entries, list):
        raise ValueError(f"shared manifest requires a 'shared_assets' or 'assets' list: {shared_manifest}")
    index: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry_id = entry.get("id")
        if isinstance(entry_id, str) and entry_id.strip():
            index[entry_id.strip()] = entry
        file_ref = entry.get("file")
        if isinstance(file_ref, str) and file_ref.strip():
            index[Path(file_ref).stem] = entry
    return index


def build_library_from_shared_dir(
    output: Path,
    shared_dir: Path,
    *,
    shared_manifest: Path | None = None,
    project: Path | None = None,
) -> dict[str, Any]:
    """Build asset-library.json directly from extracted Direct Layer Split shared PNGs."""
    shared_dir = shared_dir.resolve()
    if not shared_dir.is_dir():
        raise ValueError(f"shared layers directory does not exist: {shared_dir}")
    png_files = sorted(shared_dir.glob("*.png"))
    if not png_files:
        raise ValueError(f"shared layers directory contains no PNG files: {shared_dir}")

    manifest_index: dict[str, dict[str, Any]] = (
        _load_shared_manifest_index(shared_manifest.resolve()) if shared_manifest is not None else {}
    )
    output_dir = output.resolve().parent
    project_root = _infer_project_root(output, project)

    assets: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for png in png_files:
        meta = manifest_index.get(png.stem, {})
        raw_component_id = str(meta.get("component_id") or meta.get("id") or png.stem.replace("-", "_"))
        component_id = raw_component_id.replace("-", "_") if not ID_PATTERN.fullmatch(raw_component_id) and "-" in raw_component_id else raw_component_id
        state = meta.get("state")
        key = reference_key({"component_id": component_id, **({"state": state} if state else {})})
        if key in seen_keys:
            raise ValueError(f"duplicate shared library asset key: {key!r}")
        seen_keys.add(key)

        with Image.open(png) as image:
            if image.format != "PNG":
                raise ValueError(f"shared layer must be a valid PNG: {png}")
            dimensions = list(image.size)

        asset: dict[str, Any] = {
            "component_id": component_id,
            "state": state,
            "name": str(meta.get("id") or png.stem),
            "origin": str(meta.get("batch_id") or meta.get("donor_page") or "shared-layers"),
            "mode": "direct-layer-split",
            "path": Path(os.path.relpath(png, output_dir)).as_posix(),
            "dimensions": dimensions,
            "sha256": hashlib.sha256(png.read_bytes()).hexdigest(),
            "shared": True,
        }
        for extra_key in ("category", "donor_page", "batch_id", "used_in_pages", "slice_type"):
            if meta.get(extra_key) is not None:
                asset[extra_key] = meta[extra_key]
        assets.append({k: v for k, v in asset.items() if v is not None})

    check_shared_reviews(project_root, assets)
    library = {"schema_version": 1, "mode": "direct-layer-split", "assets": assets}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(library, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return library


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
    check_shared_reviews(_infer_project_root(output), assets)
    library = {"schema_version": 1, "assets": assets}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(library, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return library


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == "build":
        raw_argv = raw_argv[1:]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Library JSON, usually <project>/asset-library.json or <project>/contracts/asset-library.json")
    parser.add_argument(
        "--manifest", action="append", default=[], metavar="LABEL=PATH",
        help="A sprite-manifest.yaml and where it comes from (shared-v1, a page ID …); repeatable",
    )
    parser.add_argument(
        "--from-shared-dir", type=Path, default=None,
        help="Direct Layer Split mode: build library directly from extracted shared PNGs (e.g. assets/shared/layers)",
    )
    parser.add_argument(
        "--shared-manifest", type=Path, default=None,
        help="Optional shared_manifest.json with category/donor_page/used_in_pages metadata for --from-shared-dir",
    )
    parser.add_argument(
        "--project", type=Path, default=None,
        help="Optional project root directory (auto-inferred from --output if omitted)",
    )
    args = parser.parse_args(raw_argv)
    if not args.manifest and args.from_shared_dir is None:
        parser.error("either --manifest or --from-shared-dir is required")
    if args.manifest and args.from_shared_dir is not None:
        parser.error("use either --manifest or --from-shared-dir, not both")
    if args.shared_manifest is not None and args.from_shared_dir is None:
        parser.error("--shared-manifest requires --from-shared-dir")
    try:
        if args.from_shared_dir is not None:
            library = build_library_from_shared_dir(
                args.output,
                args.from_shared_dir,
                shared_manifest=args.shared_manifest,
                project=args.project,
            )
        else:
            manifests = []
            for value in args.manifest:
                label, separator, path = value.partition("=")
                if not separator or not label or not path:
                    parser.error(f"--manifest expects LABEL=PATH, got {value!r}")
                manifests.append((label, Path(path)))
            library = build_library(args.output, manifests)
    except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
        parser.exit(2, f"error: {error}\n")
    print(f"Asset library: {args.output} ({len(library['assets'])} asset(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
