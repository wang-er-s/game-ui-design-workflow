#!/usr/bin/env python3
"""Read project workflow status or resume reviewed cuts from authorized original pages."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile
from zlib import error as ZipDataError

import yaml
from PIL import Image

from asset_library import check_shared_reviews, library_key, load_library, reference_key
from layout_review_server import _resolve_v3_path, layout_snapshot, project_file
from shared_resource_review import load_batch, submitted_items
from split_sprite_sheet import (
    SplitSettings, file_digest, regions_confirmed, reviewed_boxes, split_sprite_sheet,
)
from validate_project import ID_PATTERN, PAGE_GATES, user_approvals, validate

DATA_ERRORS = (OSError, ValueError, TypeError, KeyError, yaml.YAMLError, Image.DecompressionBombError)
ZIP_ERRORS = (BadZipFile, ZipDataError, RuntimeError, EOFError)


def action(state: str, step: str, reason: str, **details: Any) -> dict:
    return dict(state=state, step=step, reason=reason, **details)


def read_data(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    data = json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected a mapping")
    return data


def rows(data: dict, key: str) -> list[dict]:
    value = data.get(key)
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"{key}: expected a list of mappings")
    return value


def indexed(data: dict, key: str) -> dict[str, dict]:
    result = {}
    for row in rows(data, key):
        name = row.get("id")
        if not isinstance(name, str) or not ID_PATTERN.fullmatch(name) or name in result:
            raise ValueError(f"{key}: invalid or duplicate ID {name!r}")
        result[name] = row
    return result


def cut_is_intact(project: Path, manifest_path: Path, confirmation: dict, package: Path | None = None) -> bool:
    try:
        manifest = read_data(project_file(project, str(manifest_path)))
        recorded = manifest.get("regions_confirmation")
        if not isinstance(recorded, dict) or recorded.get("reviewed_by", "user") != "user" or any(
            recorded.get(key) != confirmation[key] for key in ("source_sha256", "regions_sha256")
        ):
            return False
        items = rows(manifest, "items")
        for item in items:
            name = item["path"]
            if not isinstance(name, str) or Path(name).name != name:
                return False
            if file_digest(project_file(project, str(manifest_path.parent / name))) != item["sha256"]:
                return False
        if package is not None:
            with ZipFile(project_file(project, str(package))) as archive:
                packaged = {**manifest, "items": [{**item, "path": f"items/{item['path']}"} for item in items]}
                if yaml.safe_load(archive.read("sprite-manifest.yaml")) != packaged:
                    return False
                if sorted(archive.namelist()) != sorted(["sprite-manifest.yaml", *(i["path"] for i in packaged["items"])]):
                    return False
                for item in packaged["items"]:
                    path = manifest_path.parent / Path(item["path"]).name
                    if archive.read(item["path"]) != project_file(project, str(path)).read_bytes():
                        return False
        return manifest.get("item_count") == len(items)
    except DATA_ERRORS + ZIP_ERRORS:
        return False


def reference_cut(project: Path, asset_id: str, source: Path, regions_path: Path,
                  regions: dict, resume: bool) -> dict:
    confirmation = regions["confirmation"]
    root = Path("references/crops")
    base = root / asset_id
    version = f"{confirmation['source_sha256']}-{confirmation['regions_sha256']}"
    revision = 1
    while True:
        relative = base / (version if revision == 1 else f"{version}-v{revision}")
        destination = project_file(project, str(relative))
        if (project / relative).is_symlink():
            raise ValueError(f"cut destination is a symlink: {relative}")
        manifest = relative / "items/sprite-manifest.yaml"
        package = relative / "reference.zip"
        if not destination.exists():
            break
        if cut_is_intact(project, manifest, confirmation, package):
            return action("complete", "reference-cut", "Current reference cut exists",
                          manifest=str(manifest), package=str(package))
        revision += 1
    crop_dir = project_file(project, str(root))
    for existing in sorted(crop_dir.rglob("sprite-manifest.yaml")):
        legacy = existing.relative_to(crop_dir)
        if len(legacy.parts) == 4 and legacy.parts[1].startswith(version) and legacy.parts[2] == "items":
            continue
        existing = root / legacy
        if cut_is_intact(project, existing, confirmation):
            return action("complete", "reference-cut", "Current reference cut exists", manifest=str(existing))
    evidence = {"manifest": str(manifest), "package": str(package)}
    if not resume:
        return action("ready", "reference-cut", "Reviewed regions can be cut", **evidence)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".cut-", dir=destination.parent) as directory:
        stage = Path(directory)
        copy = stage / "source" / source.name
        copy.parent.mkdir()
        shutil.copyfile(source, copy)
        if not regions_confirmed(regions, copy):
            raise ValueError("source changed after the region review")
        output = stage / "reference"
        split_sprite_sheet(copy, output / "items", output / "reference.zip",
                           SplitSettings(mode="alpha"), regions=regions, allow_pending=True)
        current = read_data(regions_path)
        if not regions_confirmed(current, source) or any(
            current["confirmation"][key] != confirmation[key] for key in ("source_sha256", "regions_sha256")
        ):
            raise ValueError("source or regions changed during the cut")
        try:
            if destination.exists():
                raise FileExistsError(destination)
            output.rename(destination)
        except OSError:
            if not cut_is_intact(project, manifest, confirmation, package):
                raise
            return action("complete", "reference-cut", "Current reference cut exists", **evidence)
    return action("complete", "reference-cut", "Reference cut written", wrote=True, **evidence)


def page_status(project: Path, screen: dict, assets: dict, approvals: list[dict],
                review_pages: dict, single_page: bool, resume: bool) -> dict:
    screen_id = screen["id"]
    available = [row for row in assets.values() if row.get("kind") == "page"
                 and row.get("screen_id") == screen_id and row.get("status") in ("generated", "approved")]
    current = [row for row in available if row["status"] == "approved"]
    originals = [row for row in available if row.get("source_type") == "user-supplied"]
    decisions = [row for row in approvals if row.get("target") == screen_id]
    constraints = any(row.get("gate") == "constraints" and row.get("target") == "project" for row in approvals)
    if not available:
        wireframe = screen.get("wireframe")
        if not wireframe or not project_file(project, wireframe).is_file():
            return action("missing-input", "page-input", "Register a source page or provide a wireframe")
        if not constraints:
            return action("needs-user", "constraints", "User constraints approval is missing")
        return action("needs-agent", "generate-page", "Generate the page using the page generator skill")
    if not constraints:
        return action("needs-user", "constraints", "User constraints approval is missing")
    if not current:
        current = originals
    if not current:
        by_id = {row["id"]: row for row in available}
        selection = next((row for row in reversed(decisions) if row.get("gate") == "page-selection"), {})
        asset_id = selection.get("asset")
        if isinstance(asset_id, str) and asset_id in by_id:
            path = project_file(project, by_id[asset_id].get("path"))
            if path.is_file() and selection.get("asset_sha256") == file_digest(path):
                current = [by_id[asset_id]]
    if not current:
        if len(available) > 1:
            return action("needs-user", "page-selection", "Select a current page candidate",
                          candidates=[row["id"] for row in available])
        current = available
    if len(current) != 1:
        return action("needs-agent", "page-version", "Identify the current page and mark superseded versions stale",
                      candidates=[row["id"] for row in current])

    page = current[0]
    source = project_file(project, page.get("path"))
    info = {"asset": page["id"], "source": page["path"]}
    if not source.is_file():
        return action("missing-input", "page-input", "Registered source image is missing", **info)
    sha256 = file_digest(source)
    original = page.get("source_type") == "user-supplied"
    if original and (page.get("sha256") != sha256 or not isinstance(page.get("provenance"), str)
                     or not page["provenance"].strip()):
        return action("needs-agent", "register-source", "Record the source provenance and current file SHA-256", **info)

    lineage = {page["id"]: sha256}
    ancestor = page.get("source_asset")
    while not original and isinstance(ancestor, str) and ancestor in assets and ancestor not in lineage:
        prior = assets[ancestor]
        if prior.get("kind") != "page" or prior.get("screen_id") != screen_id:
            break
        path = project_file(project, prior.get("path"))
        lineage[ancestor] = file_digest(path) if path.is_file() else None
        ancestor = prior.get("source_asset")
    matching = [row for row in decisions if isinstance(row.get("asset"), str)
                and lineage.get(row["asset"]) is not None and row.get("asset_sha256") == lineage[row["asset"]]]
    missing = [gate for gate in PAGE_GATES if not any(
        row.get("gate") == gate and (gate != "page-final" or row["asset"] == page["id"]) for row in matching
    )]
    if missing:
        step = "page-selection" if not original and "page-selection" in missing and len(available) > 1 else "page-final"
        return action("needs-user", step, "User approval is missing for the current page bytes",
                      missing_gates=missing, asset_sha256=sha256, **info)
    if page["status"] != "approved" or page.get("approved") is not True:
        return action("needs-agent", "register-approved-page", "Record the reviewed page as approved in the manifest", **info)

    review = review_pages.get(screen_id)
    if review and project_file(project, review.get("source")) != source:
        return action("needs-agent", "review-regions", "Review configuration refers to a different source page", **info)
    region_file = review.get("regions") if review else (
        "sprite-regions.json" if single_page else f"regions/{screen_id}.regions.json"
    )
    region_path = project_file(project, region_file)
    info["regions"] = region_file
    with Image.open(source) as image:
        image_size = image.size
        if list(image_size) != page.get("dimensions"):
            return action("needs-agent", "register-source", "Registered dimensions differ from the source image", **info)
        image.verify()
    candidate_path = region_path
    if not candidate_path.is_file() and review and review.get("draft"):
        candidate_path = project_file(project, review["draft"])
    if not candidate_path.is_file():
        # Support Direct Layer Splitting SOP (per-page pages/<screen_id>/layout.json + layers_1to1/,
        # or single-page root layout.json / layers_1to1/) without legacy sprite-regions.json.
        if not review:
            page_layout_rel = f"pages/{screen_id}/layout.json"
            page_layout_path = project_file(project, page_layout_rel)
            page_1to1_dir = project / "pages" / screen_id / "layers_1to1"
            has_page_1to1 = page_1to1_dir.is_dir() and any(page_1to1_dir.glob("*.png"))
            if page_layout_path.is_file():
                try:
                    page_layout = read_data(page_layout_path)
                except DATA_ERRORS:
                    page_layout = {}
                if (
                    page_layout.get("schema_version") == 3
                    and isinstance(page_layout.get("layers"), list)
                    and page_layout["layers"]
                    and page_layout.get("screen_id") in (None, screen_id)
                    and has_page_1to1
                ):
                    return action(
                        "complete",
                        "direct-layer-split",
                        "Direct layer split layout and 1:1 layers exist",
                        layout=page_layout_rel,
                        **info,
                        shared_keys=[],
                    )

            direct_layout_path = project_file(project, "layout.json")
            layers_1to1_dir = project / "layers_1to1"
            has_root_1to1 = layers_1to1_dir.is_dir() and any(layers_1to1_dir.glob("*.png"))
            if direct_layout_path.is_file():
                try:
                    direct_layout = read_data(direct_layout_path)
                except DATA_ERRORS:
                    direct_layout = {}
                if direct_layout.get("schema_version") == 3:
                    if isinstance(direct_layout.get("pages"), list) and "layers" not in direct_layout:
                        for entry in direct_layout["pages"]:
                            if not isinstance(entry, dict):
                                continue
                            entry_id = entry.get("page_id") or entry.get("id")
                            entry_layout = entry.get("layout_path")
                            if entry_id == screen_id and isinstance(entry_layout, str):
                                try:
                                    entry_path = project_file(project, entry_layout)
                                    entry_data = read_data(entry_path) if entry_path.is_file() else {}
                                except DATA_ERRORS:
                                    entry_data = {}
                                entry_1to1 = entry_path.parent / "layers_1to1" if isinstance(entry_layout, str) else page_1to1_dir
                                has_entry_1to1 = (entry_1to1.is_dir() and any(entry_1to1.glob("*.png"))) or has_page_1to1 or has_root_1to1
                                if entry_data.get("schema_version") == 3 and isinstance(entry_data.get("layers"), list) and entry_data["layers"] and has_entry_1to1:
                                    return action(
                                        "complete",
                                        "direct-layer-split",
                                        "Direct layer split layout and 1:1 layers exist",
                                        layout=entry_layout,
                                        **info,
                                        shared_keys=[],
                                    )
                    else:
                        layout_screen = direct_layout.get("screen_id")
                        layout_source = direct_layout.get("source")
                        source_matches = False
                        if isinstance(layout_source, str) and layout_source:
                            try:
                                source_matches = _resolve_v3_path(project, layout_source, direct_layout_path.parent, layout_screen or screen_id) == source
                            except DATA_ERRORS:
                                source_matches = False
                        matches_this_screen = (
                            layout_screen == screen_id
                            or (layout_screen is None and source_matches)
                            or (single_page and layout_screen is None and layout_source is None)
                        )
                        if matches_this_screen and has_root_1to1:
                            return action(
                                "complete",
                                "direct-layer-split",
                                "Direct layer split layout and 1:1 layers exist",
                                layout="layout.json",
                                **info,
                                shared_keys=[],
                            )
            if (single_page and (has_root_1to1 or direct_layout_path.is_file())) or (has_page_1to1 and not page_layout_path.is_file()):
                return action(
                    "needs-agent",
                    "direct-layer-split",
                    f"Complete direct-layer-split outputs (both layout.json and layers_1to1 PNGs) for {screen_id!r}",
                    **info,
                )
            is_multipage_direct = (
                (project / "pages" / screen_id).is_dir()
                or (project / "assets" / "shared" / "layers").is_dir()
                or (project / "shared_manifest.json").is_file()
                or ((project / "pages").is_dir() and any((project / "pages").glob("*/layout.json")))
            )
            if is_multipage_direct:
                return action(
                    "needs-agent",
                    "direct-layer-split",
                    f"Split page {screen_id!r} into pages/{screen_id}/layers_1to1/ and pages/{screen_id}/layout.json",
                    **info,
                )
        return action("needs-agent", "review-regions", "Prepare candidate regions for the sprite review page", **info)
    try:
        regions = read_data(candidate_path)
        reviewed_boxes(regions, image_size)
        if (candidate_path != region_path or not regions_confirmed(regions)
                or regions["confirmation"].get("source_sha256") != sha256):
            return action("needs-user", "review-regions", "Confirm the regions and shared components in the sprite review page", **info)
        shared_keys = {reference_key(region["library_ref"]) for region in regions["regions"]
                       if region.get("library_ref") is not None}
        shared_keys.update(library_key(region["component_id"], region.get("state"))
                           for region in regions["regions"] if region.get("shared") is True)
    except DATA_ERRORS as error:
        return action("needs-agent", "review-regions", str(error), **info)
    result = reference_cut(project, page["id"], source, region_path, regions, resume and original)
    if not original and result["state"] == "ready":
        result.update(state="needs-agent", reason="Use the existing splitter for generated pages")
    return {**result, **info, "shared_keys": sorted(shared_keys)}


def shared_status(
    project: Path,
    approvals: list[dict],
    keys: set[str],
    components: set[str],
    *,
    direct_split: bool = False,
) -> dict:
    manifest = project_file(project, "shared-review/manifest.json")
    library_path = project_file(project, "asset-library.json")
    if not library_path.is_file():
        contracts_library = project_file(project, "contracts/asset-library.json")
        if contracts_library.is_file():
            library_path = contracts_library
    approved = [row for row in approvals if row.get("gate") == "shared-assets"]
    if direct_split and not manifest.is_file() and not keys and not approved:
        if library_path.is_file():
            try:
                library = load_library(library_path)
                for asset in library.values():
                    file = asset["file"]
                    if not file.is_relative_to(project) or file_digest(file) != asset.get("sha256"):
                        raise ValueError(f"Library asset changed: {asset['path']}")
                check_shared_reviews(project, list(library.values()))
            except DATA_ERRORS as error:
                return action("needs-agent", "build-shared-library", str(error))
            return action(
                "complete",
                "shared-assets",
                "Direct layer split shared asset library verified",
                shared_count=len(library),
            )
        shared_layers_dir = project / "assets" / "shared" / "layers"
        if shared_layers_dir.is_dir() and any(shared_layers_dir.glob("*.png")):
            return action("complete", "shared-assets", "Direct layer split shared layers exist")
        return action("complete", "shared-assets", "No shared resource batch")
    if not (keys or components or manifest.is_file() or approved):
        return action("complete", "shared-assets", "No shared resource batch")
    batch = None
    if manifest.is_file():
        manifest_name = manifest.relative_to(project).as_posix()
        try:
            batch = load_batch(manifest, manifest.with_name("index.html"), project)
        except DATA_ERRORS as error:
            return action("needs-agent", "prepare-shared-review", str(error), review_manifest=manifest_name)
        record = next((row for row in reversed(approved) if row.get("review_manifest") == manifest_name), None)
        submission = manifest.with_name(f"review-result-{batch['batch_id']}.json")
        result_path = project_file(project, submission.relative_to(project).as_posix())
        if not result_path.is_file() and record:
            result_path = project_file(project, record.get("review_result"))
        evidence = {"batch_id": batch["batch_id"], "review_manifest": manifest_name,
                    "review_result": result_path.relative_to(project).as_posix()}
        if not result_path.is_file():
            return action("needs-user", "shared-assets", "Submit the review for the current batch", **evidence)
        try:
            decisions = submitted_items(batch, read_data(result_path))
        except DATA_ERRORS as error:
            return action("needs-user", "shared-assets", str(error), **evidence)
        if not record or project_file(project, record.get("review_result")) != result_path:
            return action("needs-agent", "record-shared-review", "Record the real user submission in approvals.yaml", **evidence)
        regenerate = [
            {**item, "note": decision.get("note", "")}
            for item, decision in zip(batch["items"], decisions, strict=True) if decision["status"] == "reject"
        ]
        if regenerate:
            return action("needs-agent", "regenerate-shared", "Regenerate the rejected resources",
                          regenerate=regenerate, **evidence)
    if not library_path.is_file():
        return action("needs-agent", "build-shared-library" if approved else "prepare-shared-review",
                      "Build the library with the existing asset library script" if approved else "Prepare the shared review batch")
    try:
        library = load_library(library_path)
        for asset in library.values():
            file = asset["file"]
            if not file.is_relative_to(project) or file_digest(file) != asset.get("sha256"):
                raise ValueError(f"Library asset changed: {asset['path']}")
        check_shared_reviews(project, list(library.values()))
        shared = {key: asset for key, asset in library.items() if asset.get("shared") is True}
        if not shared or not keys <= shared.keys() or not components <= {asset["component_id"] for asset in shared.values()}:
            raise ValueError("The library lacks required shared components or states")
        checked = {(asset['name'], asset['sha256'], asset.get('variant'), asset.get('component_id'), asset.get('state'))
                   for asset in shared.values()}
        if batch and any((item.get('resource_id'), item['candidate']['sha256'], item.get('variant'),
                          item.get('component_id'), item.get('state')) not in checked for item in batch['items']):
            raise ValueError("The library lacks assets from the reviewed shared batch")
    except DATA_ERRORS as error:
        return action("needs-agent", "build-shared-library", str(error))
    return action("complete", "shared-assets", "Current shared assets have passing user reviews")


def delivery_status(project: Path, assets: dict, approvals: list[dict], pages: dict) -> dict:
    packages = [row for row in assets.values() if row.get("kind") == "package"
                and row.get("status") in ("generated", "approved")]
    per_page_layouts = {
        page_id: f"pages/{page_id}/layout.json"
        for page_id in pages
        if project_file(project, f"pages/{page_id}/layout.json").is_file()
    }
    try:
        export = project_file(project, "contracts/export-contract.yaml")
        layout_name = read_data(export).get("layout_path", "layout.json") if export.is_file() else "layout.json"
        layout = project_file(project, layout_name)
        if not layout.is_file():
            if per_page_layouts:
                for page_id, rel_path in per_page_layouts.items():
                    page_layout_path = project_file(project, rel_path)
                    page_data = read_data(page_layout_path)
                    layout_snapshot(project, page_data, layout_dir=page_layout_path.parent)
                    src_ref = page_data.get("source")
                    if src_ref and _resolve_v3_path(project, src_ref, page_layout_path.parent, page_id) != project_file(project, pages[page_id]["source"]):
                        raise ValueError(f"Layout source for {page_id} is not the current approved page")
                complete_count = len(per_page_layouts)
                missing_pages = [pid for pid in pages if pid not in per_page_layouts]
                return action(
                    "needs-agent",
                    "prepare-delivery",
                    f"{complete_count}/{len(pages)} pages have valid direct-layer-split layouts; prepare {layout_name} and a registered candidate ZIP",
                    layout_path=layout_name,
                    complete_layouts=complete_count,
                    total_pages=len(pages),
                    missing_layouts=missing_pages,
                )
            return action("needs-agent", "prepare-delivery", "Prepare final assets, a saved layout, and a registered candidate ZIP",
                          layout_path=layout_name)
        data = read_data(layout)
        layout_hash, images_hash = layout_snapshot(project, data, layout_dir=layout.parent)
        complete_count: int | None = None
        if data.get("schema_version") == 3 and isinstance(data.get("pages"), list) and "layers" not in data:
            index_by_id: dict[str, dict] = {}
            for entry in data["pages"]:
                if isinstance(entry, dict):
                    pid = entry.get("page_id") or entry.get("id")
                    if isinstance(pid, str):
                        index_by_id[pid] = entry
            for page_id, current in pages.items():
                if page_id not in index_by_id:
                    raise ValueError(f"Layout index is missing page {page_id!r}")
                entry = index_by_id[page_id]
                page_layout_path = project_file(project, entry["layout_path"])
                page_data = read_data(page_layout_path)
                source_ref = entry.get("source") or page_data.get("source")
                src_base = project if entry.get("source") else page_layout_path.parent
                if source_ref and _resolve_v3_path(project, source_ref, src_base, page_id) != project_file(project, current["source"]):
                    raise ValueError(f"Layout source for {page_id} is not the current approved page")
            complete_count = len(index_by_id)
        elif data.get("schema_version") == 3:
            if len(pages) > 1 and layout_name == "layout.json":
                raise ValueError(
                    f"Multi-page project ({len(pages)} pages) requires a multi-page v3 layout index at {layout_name}"
                )
            source_ref = data.get("source")
            if source_ref:
                target_screen = data.get("screen_id")
                if target_screen and target_screen in pages:
                    if _resolve_v3_path(project, source_ref, layout.parent, target_screen) != project_file(project, pages[target_screen]["source"]):
                        raise ValueError(f"Layout source for {target_screen} is not the current approved page")
                elif len(pages) == 1:
                    only = next(iter(pages.values()))
                    if _resolve_v3_path(project, source_ref, layout.parent, only.get("screen_id")) != project_file(project, only["source"]):
                        raise ValueError("Layout source is not the current approved page")
            complete_count = 1
        else:
            layout_pages = indexed(data, "pages")
            for page_id, current in pages.items():
                if page_id not in layout_pages or not layout_pages[page_id].get("source"):
                    raise ValueError(f"Layout needs the source page for {page_id}")
                if project_file(project, layout_pages[page_id]["source"]) != project_file(project, current["source"]):
                    raise ValueError(f"Layout source for {page_id} is not the current approved page")
        if not packages:
            extra = (
                {"complete_layouts": complete_count, "total_pages": len(pages)}
                if complete_count is not None
                else {}
            )
            return action("needs-agent", "prepare-delivery", "Prepare final assets, a saved layout, and a registered candidate ZIP",
                          layout_path=layout_name, **extra)
        snapshots = []
        for row in packages:
            package = project_file(project, row.get("path"))
            with ZipFile(package) as archive:
                if not archive.namelist() or archive.testzip() is not None:
                    raise ValueError(f"Invalid or empty delivery ZIP: {row['path']}")
            snapshots.append(dict(gate="delivery", target=row["id"], asset=row["id"],
                                  asset_sha256=file_digest(package), layout_path=layout_name,
                                  layout_sha256=layout_hash, images_sha256=images_hash))
    except DATA_ERRORS + ZIP_ERRORS as error:
        return action("needs-agent", "prepare-delivery", str(error))
    missing = [snapshot for snapshot in snapshots if not any(
        all(record.get(key) == value for key, value in snapshot.items()) for record in approvals
    )]
    if missing:
        return action("needs-user", "delivery", "User approval is missing for the current ZIP, layout and image snapshot",
                      snapshots=missing)
    if any(row["status"] != "approved" for row in packages):
        return action("needs-agent", "register-delivery", "Register the reviewed package versions and run strict delivery validation")
    report = validate(project, strict=True, delivery=True)
    if report.errors:
        return action("needs-agent", "validate-delivery", "Strict delivery validation found errors", errors=report.errors)
    return action("complete", "delivery", "Current delivery versions passed strict validation")


def workflow(project: Path, resume: bool = False) -> dict:
    project = project.resolve()
    paths = {name: project_file(project, f"contracts/{name}.yaml")
             for name in ("screen-contract", "asset-manifest", "approvals", "component-contract")}
    for name in ("screen-contract", "asset-manifest"):
        if not paths[name].is_file():
            return {"project_id": project.name, "pages": {},
                    "next": action("missing-input", "project-input", f"Missing contracts/{name}.yaml")}
    screens = indexed(read_data(paths["screen-contract"]), "screens")
    if not screens:
        return {"project_id": project.name, "pages": {},
                "next": action("missing-input", "project-input", "Register at least one page")}
    assets = indexed(read_data(paths["asset-manifest"]), "assets")
    approvals = []
    if paths["approvals"].is_file():
        evidence = read_data(paths["approvals"])
        if evidence.get("project_id", project.name) != project.name:
            raise ValueError("approvals.yaml project_id does not match the current project")
        approvals = user_approvals(rows(evidence, "approvals"))
    components = set()
    if paths["component-contract"].is_file():
        contract = indexed(read_data(paths["component-contract"]), "components")
        components = {key for key, row in contract.items() if row.get("reusable") is True}
    config = project_file(project, "review-pages.json")
    review_pages = indexed(read_data(config), "pages") if config.is_file() else {}
    pages = {}
    for screen_id, screen in screens.items():
        try:
            pages[screen_id] = page_status(project, screen, assets, approvals, review_pages, len(screens) == 1, resume)
        except DATA_ERRORS as error:
            pages[screen_id] = action("needs-agent", "check-page", str(error))
    result = {"project_id": project.name, "pages": pages}
    result["next"] = next((dict(row, screen_id=key) for key, row in pages.items() if row["state"] != "complete"), None)
    if result["next"] is None:
        keys = {key for row in pages.values() for key in row["shared_keys"]}
        all_direct_split = bool(pages) and all(row.get("step") == "direct-layer-split" for row in pages.values())
        has_shared_batch = (
            (project / "shared-review" / "manifest.json").is_file()
            or any(row.get("gate") == "shared-assets" for row in approvals)
        )
        effective_components = (
            set()
            if all_direct_split and not keys and not has_shared_batch
            else components
        )
        try:
            result["shared"] = shared_status(
                project, approvals, keys, effective_components, direct_split=all_direct_split
            )
        except DATA_ERRORS as error:
            result["shared"] = action("needs-agent", "check-shared-review", str(error))
        result["next"] = result["shared"]
        if result["shared"]["state"] == "complete":
            result["next"] = delivery_status(project, assets, approvals, pages)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "resume"))
    parser.add_argument("project", type=Path)
    args = parser.parse_args()
    try:
        result = workflow(args.project, resume=args.command == "resume")
    except DATA_ERRORS as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
