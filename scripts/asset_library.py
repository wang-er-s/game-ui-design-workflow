#!/usr/bin/env python3
"""Build the shared asset library from extracted Direct Layer Split PNGs."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from layout_utils import project_file, sha256_file
from shared_resource_review import load_batch, submitted_items

ID_PATTERN = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")


def library_key(component_id: str, state: str | None = None) -> str:
    return f"{component_id}@{state}" if state else component_id


def reference_key(reference: Any) -> str:
    """Key named by a shared library reference; malformed references raise ValueError."""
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
    return parent.parent if parent.name == "contracts" else parent


def load_library(path: Path) -> dict[str, dict[str, Any]]:
    """Read a library JSON into {key: asset}; each asset gains an absolute ``file``."""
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


def _load_batch_passed(project: Path, record: dict[str, Any], origin: str) -> set[tuple[str, str, str | None, str | None, str | None]]:
    if not str(record.get("quote") or "").strip() or not record.get("recorded_at"):
        raise ValueError(f"{origin}: missing user shared-assets approval")
    manifest = project_file(project, record.get("review_manifest"))
    batch = load_batch(manifest, manifest.with_name("index.html"), project)
    result = json.loads(project_file(project, record.get("review_result")).read_text(encoding="utf-8"))
    try:
        rows = submitted_items(batch, result)
    except ValueError as error:
        raise ValueError(f"{origin}: {error}") from error
    return {
        (item["resource_id"], item["candidate"]["sha256"], item.get("variant"), item.get("component_id"), item.get("state"))
        for item, row in zip(batch["items"], rows, strict=True)
        if row["status"] == "pass"
    }


def check_shared_reviews(project: Path, assets: list[dict[str, Any]]) -> None:
    """Enforce user shared-assets review only when an explicit review batch exists."""
    project = project.resolve()
    approvals_path = project / "contracts" / "approvals.yaml"
    approvals = yaml.safe_load(approvals_path.read_text(encoding="utf-8")) if approvals_path.is_file() else {}
    if not isinstance(approvals, dict) or not isinstance(approvals.get("approvals", []), list):
        raise ValueError("approvals.yaml requires an approvals list")
    batches = {
        row["target"]: row
        for row in approvals.get("approvals", [])
        if isinstance(row, dict)
        and isinstance(row.get("target"), str)
        and row.get("gate") == "shared-assets"
        and row.get("source", "user") == "user"
    }
    has_shared_review_batch = (
        (project / "shared-review" / "manifest.json").is_file()
        or (project / "shared-review.json").is_file()
        or bool(batches)
    )
    if not has_shared_review_batch:
        return

    passed: dict[str, set[tuple[str, str, str | None, str | None, str | None]]] = {}
    for asset in assets:
        if not asset.get("shared"):
            continue
        expected = (asset["name"], asset["sha256"], asset.get("variant"), asset.get("component_id"), asset.get("state"))
        explicit_batch = asset.get("batch_id")
        if isinstance(explicit_batch, str) and explicit_batch.strip():
            target = explicit_batch.strip()
            if target not in batches:
                raise ValueError(f"{target}: missing user shared-assets approval")
            if target not in passed:
                passed[target] = _load_batch_passed(project, batches[target], target)
            if expected not in passed[target]:
                raise ValueError(f"{target}: {asset['name']} has no passing review for this PNG and variant")
            continue

        if not batches:
            origin = str(asset.get("origin") or "shared-layers")
            raise ValueError(f"{origin}: missing user shared-assets approval")

        origin = str(asset.get("origin") or "")
        if origin in batches:
            if origin not in passed:
                passed[origin] = _load_batch_passed(project, batches[origin], origin)
            if expected not in passed[origin]:
                raise ValueError(f"{origin}: {asset['name']} has no passing review for this PNG and variant")
            continue

        # Without explicit batch_id or origin match, pass only if accepted in any approved shared-assets batch.
        matched = False
        for target, record in batches.items():
            if target not in passed:
                passed[target] = _load_batch_passed(project, record, target)
            if expected in passed[target]:
                matched = True
                break
        if not matched:
            raise ValueError(f"{origin or next(iter(batches))}: {asset['name']} has no passing review for this PNG and variant")


def _load_shared_manifest_index(shared_manifest: Path) -> dict[str, dict[str, Any]]:
    raw_text = shared_manifest.read_text(encoding="utf-8")
    data = json.loads(raw_text) if shared_manifest.suffix.lower() == ".json" else yaml.safe_load(raw_text)
    if not isinstance(data, dict):
        raise ValueError(f"shared manifest must be a JSON/YAML object: {shared_manifest}")
    entries = data.get("shared_assets") if data.get("shared_assets") is not None else data.get("assets")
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

    manifest_index = _load_shared_manifest_index(shared_manifest.resolve()) if shared_manifest is not None else {}
    output_dir = output.resolve().parent
    project_root = _infer_project_root(output, project)

    assets: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for png in png_files:
        meta = manifest_index.get(png.stem) or manifest_index.get(png.stem.replace("-", "_")) or {}
        raw_cid = str(meta.get("component_id") or meta.get("id") or png.stem).strip()
        component_id = raw_cid.replace("-", "_")
        state = meta.get("state")
        if isinstance(state, str):
            state = state.strip() or None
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
            "sha256": sha256_file(png),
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


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == "build":
        raw_argv = raw_argv[1:]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Library JSON, e.g. <project>/contracts/asset-library.json")
    parser.add_argument("--from-shared-dir", type=Path, required=True, help="Extracted shared PNGs directory (e.g. assets/shared/layers)")
    parser.add_argument("--shared-manifest", type=Path, default=None, help="Optional shared_manifest.json with component metadata")
    parser.add_argument("--project", type=Path, default=None, help="Optional project root directory")
    args = parser.parse_args(raw_argv)
    try:
        library = build_library_from_shared_dir(
            args.output,
            args.from_shared_dir,
            shared_manifest=args.shared_manifest,
            project=args.project,
        )
    except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
        parser.exit(2, f"error: {error}\n")
    print(f"Asset library: {args.output} ({len(library['assets'])} asset(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
