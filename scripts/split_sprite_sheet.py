#!/usr/bin/env python3
"""Split a sprite sheet into transparent PNG elements and a ZIP package."""

from __future__ import annotations

import argparse
import os
import hashlib
import json
import re
import shutil
import tempfile
import uuid
import statistics
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import yaml
from PIL import Image, ImageChops, ImageFilter
from asset_library import load_library, reference_key


ID_PATTERN = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")


@dataclass(frozen=True)
class SplitSettings:
    mode: str = "auto"
    alpha_threshold: int = 8
    background_tolerance: int = 24
    connect_gap: int = 2
    min_area: int = 64
    padding: int = 4
    prefix: str = "element"
    trim_transparent: bool = False


def sample_background(image: Image.Image) -> tuple[int, int, int]:
    rgb = image.convert("RGB")
    width, height = rgb.size
    step_x = max(1, width // 128)
    step_y = max(1, height // 128)
    samples: list[tuple[int, int, int]] = []
    for x in range(0, width, step_x):
        samples.append(cast(tuple[int, int, int], rgb.getpixel((x, 0))))
        samples.append(cast(tuple[int, int, int], rgb.getpixel((x, height - 1))))
    for y in range(0, height, step_y):
        samples.append(cast(tuple[int, int, int], rgb.getpixel((0, y))))
        samples.append(cast(tuple[int, int, int], rgb.getpixel((width - 1, y))))
    return cast(tuple[int, int, int], tuple(
        round(statistics.median(pixel[channel] for pixel in samples))
        for channel in range(3)
    ))


def make_foreground_mask(
    image: Image.Image,
    settings: SplitSettings,
) -> tuple[Image.Image, str, tuple[int, int, int] | None]:
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    mode = settings.mode
    if mode == "auto":
        alpha_min, _ = cast(tuple[int, int], alpha.getextrema())
        mode = "alpha" if alpha_min < 255 else "background"

    if mode == "alpha":
        mask = alpha.point(
            [255 if value > settings.alpha_threshold else 0 for value in range(256)]
        )
        return mask, mode, None
    if mode != "background":
        raise ValueError(f"unsupported split mode: {mode}")

    background = sample_background(rgba)
    solid = Image.new("RGB", rgba.size, background)
    red, green, blue = ImageChops.difference(rgba.convert("RGB"), solid).split()
    difference = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    mask = difference.point(
        [255 if value > settings.background_tolerance else 0 for value in range(256)]
    )
    visible_alpha = alpha.point(
        [255 if value > settings.alpha_threshold else 0 for value in range(256)]
    )
    return ImageChops.multiply(mask, visible_alpha), mode, background


def connected_boxes(mask: Image.Image, min_area: int) -> list[tuple[int, int, int, int]]:
    binary = mask.convert("L")
    width, height = binary.size
    pixels = binary.tobytes()
    parents: list[int] = []
    runs: list[tuple[int, int, int, int]] = []
    previous: list[tuple[int, int, int]] = []

    def new_label() -> int:
        label = len(parents)
        parents.append(label)
        return label

    def find(label: int) -> int:
        while parents[label] != label:
            parents[label] = parents[parents[label]]
            label = parents[label]
        return label

    def union(left: int, right: int) -> None:
        root_left = find(left)
        root_right = find(right)
        if root_left != root_right:
            parents[root_right] = root_left

    for y in range(height):
        row_offset = y * width
        current: list[tuple[int, int, int]] = []
        x = 0
        while x < width:
            while x < width and pixels[row_offset + x] == 0:
                x += 1
            if x >= width:
                break
            start = x
            while x < width and pixels[row_offset + x] != 0:
                x += 1
            end = x
            overlaps = [
                label
                for prev_start, prev_end, label in previous
                if prev_start < end and start < prev_end
            ]
            label = overlaps[0] if overlaps else new_label()
            for other in overlaps[1:]:
                union(label, other)
            current.append((start, end, label))
            runs.append((y, start, end, label))
        previous = current

    stats: dict[int, list[int]] = {}
    for y, start, end, label in runs:
        root = find(label)
        if root not in stats:
            stats[root] = [start, y, end, y + 1, end - start]
        else:
            item = stats[root]
            item[0] = min(item[0], start)
            item[1] = min(item[1], y)
            item[2] = max(item[2], end)
            item[3] = max(item[3], y + 1)
            item[4] += end - start

    boxes = [
        (left, top, right, bottom)
        for left, top, right, bottom, area in stats.values()
        if area >= min_area
    ]
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def tighten_and_pad(
    box: tuple[int, int, int, int],
    mask: Image.Image,
    padding: int,
) -> tuple[int, int, int, int] | None:
    local = mask.crop(box).getbbox()
    if local is None:
        return None
    left = box[0] + local[0]
    top = box[1] + local[1]
    right = box[0] + local[2]
    bottom = box[1] + local[3]
    width, height = mask.size
    return (
        max(0, left - padding),
        max(0, top - padding),
        min(width, right + padding),
        min(height, bottom + padding),
    )


TEXT_ROLES = ("text-remove", "text-keep")


def popup_bounds(bbox, size):
    if not isinstance(bbox, list) or len(bbox) != 4 or not all(type(v) is int for v in bbox):
        raise ValueError('popup_bbox requires x y width height')
    x, y, w, h = bbox
    if min(x, y) < 0 or min(w, h) <= 0 or x+w > size[0] or y+h > size[1]:
        raise ValueError('popup_bbox outside source image')
    return x, y, x+w, y+h


def reviewed_boxes(data: Any, image_size: tuple[int, int]) -> list[tuple[int, int, int, int]]:
    """Validate reviewed [x, y, width, height] regions, children first."""
    if not isinstance(data, dict) or data.get("image_size") != list(image_size):
        raise ValueError("regions image_size must match the source image")
    regions = data.get("regions")
    if not isinstance(regions, list) or not regions:
        raise ValueError("regions must be a non-empty list")
    boxes = []
    text_boxes = set()
    width, height = image_size
    left, top, right, bottom = popup_bounds(data['popup_bbox'], image_size) if 'popup_bbox' in data else (0, 0, width, height)
    for region in regions:
        bbox = region.get("bbox") if isinstance(region, dict) else None
        if (not isinstance(bbox, list) or len(bbox) != 4
                or any(type(value) is not int for value in bbox)):
            raise ValueError("each bbox must contain four integers: x, y, width, height")
        x, y, w, h = bbox
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
            raise ValueError(f"region outside source image or empty: {bbox}")
        if x < left or y < top or x+w > right or y+h > bottom:
            raise ValueError(f'选区超出前景弹窗范围: {bbox}')
        box = (x, y, x + w, y + h)
        if region.get("role") in TEXT_ROLES:
            if box in text_boxes:
                raise ValueError(f"duplicate text region: {bbox}")
            text_boxes.add(box)
            continue
        if box in boxes:
            raise ValueError(f"duplicate region: {bbox}")
        boxes.append(box)
    reviewed_region_records(regions)
    return sorted(boxes, key=lambda box: ((box[2] - box[0]) * (box[3] - box[1]), box[1], box[0]))


def reviewed_region_records(regions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize stable instance IDs and validate optional reuse links, without editing input."""
    used: set[str] = set()
    for region in regions:
        if "region_id" not in region:
            continue
        region_id = region["region_id"]
        if not isinstance(region_id, str) or not ID_PATTERN.fullmatch(region_id):
            raise ValueError("region_id must use snake_case")
        if region_id in used:
            raise ValueError(f"duplicate region_id: {region_id}")
        used.add(region_id)
    records = []
    shared_keys: set[str] = set()
    sequence = 1
    for region in regions:
        record = {**region, "bbox": list(region["bbox"])}
        if "region_id" not in record:
            while f"region_{sequence:03d}" in used:
                sequence += 1
            record["region_id"] = f"region_{sequence:03d}"
            used.add(record["region_id"])
        record["role"] = record.get("role", "export")
        if record["role"] not in ("export", "exclude", *TEXT_ROLES):
            raise ValueError("region role must be export, exclude, text-remove or text-keep")
        if "component_id" in record and (
            not isinstance(record["component_id"], str) or not ID_PATTERN.fullmatch(record["component_id"])
        ):
            raise ValueError("component_id must use snake_case")
        if record.get("shared") is not None:
            # A shared component is exported here once and referenced by other pages through library_ref.
            if not isinstance(record["shared"], bool):
                raise ValueError("shared must be true or false")
            if record["shared"]:
                if record["role"] != "export" or "component_id" not in record:
                    raise ValueError("a shared component must be an export region with component_id")
                key = reference_key({k: record[k] for k in ("component_id", "state") if record.get(k) is not None})
                if key in shared_keys:
                    raise ValueError(f"shared component {key} is marked on more than one region")
                shared_keys.add(key)
        records.append(record)
    by_id = {record["region_id"]: record for record in records}
    for record in records:
        reference = record.get("asset_ref")
        if record.get("library_ref") is not None:
            # An instance of an asset that another page or the shared batch already exports.
            if record["role"] != "exclude" or reference is not None:
                raise ValueError("library_ref belongs on an exclusion region without asset_ref")
            reference_key(record["library_ref"])
        if reference is None:
            continue
        if record["role"] != "exclude":
            raise ValueError("only exclusion regions may set asset_ref")
        if not isinstance(reference, str) or reference not in by_id or by_id[reference]["role"] != "export":
            raise ValueError("asset_ref must reference an existing export region_id")
    return records


def regions_digest(data: dict[str, Any]) -> str:
    """Hash the reviewed image size and regions; the confirmation record is excluded."""
    payload = {"image_size": data.get("image_size"), "regions": data.get("regions")}
    if 'popup_bbox' in data:
        payload['popup_bbox'] = data['popup_bbox']
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def regions_confirmed(data: Any, source: Path | None = None) -> bool:
    """True when the review page stamped exactly these regions (and this source image)."""
    confirmation = data.get("confirmation") if isinstance(data, dict) else None
    if not isinstance(confirmation, dict) or not confirmation.get("confirmed_at"):
        return False
    if confirmation.get("reviewed_by", "user") != "user" or confirmation.get("regions_sha256") != regions_digest(data):
        return False
    return source is None or confirmation.get("source_sha256") == file_digest(source)


def contains_box(parent: tuple[int, int, int, int], child: tuple[int, int, int, int]) -> bool:
    return (parent != child and parent[0] <= child[0] and parent[1] <= child[1]
            and parent[2] >= child[2] and parent[3] >= child[3])


def prepare_output(directory: Path, force: bool) -> None:
    if directory.exists() and any(directory.iterdir()):
        if not force:
            raise FileExistsError(
                f"output directory is not empty: {directory}; use --force"
            )
        try:
            shutil.rmtree(directory)
        except OSError as error:
            raise OSError(f"cannot clear output directory {directory}: {error}") from error
    directory.mkdir(parents=True, exist_ok=True)


def finish_crop(
    crop: Image.Image, target_size: Any = None, trim: bool = False, padding: int = 4,
 ) -> tuple[Image.Image, dict[str, Any]]:
    """Trim zero-alpha borders, align short sides, then add transparent padding."""
    if type(padding) is not int or padding < 0:
        raise ValueError("padding must be a non-negative integer")
    original_size = list(crop.size)
    bounds = (0, 0, crop.width, crop.height)
    if trim or target_size is not None:
        visible = crop.getchannel("A").getbbox()
        if visible is None:
            raise ValueError("reviewed crop contains no visible pixels")
        bounds = visible
        crop = crop.crop(bounds)
    trimmed_size = list(crop.size)
    scale = 1.0
    if target_size is not None:
        if (not isinstance(target_size, list) or len(target_size) != 2
                or any(type(value) is not int or value <= 0 for value in target_size)):
            raise ValueError("target_size must be [positive width, positive height]")
        scale = min(target_size) / min(crop.size)
        size = (max(1, round(crop.width * scale)), max(1, round(crop.height * scale)))
        crop = crop.resize(size, Image.Resampling.LANCZOS)
    if padding and (trim or target_size is not None):
        padded = Image.new("RGBA", (crop.width + padding * 2, crop.height + padding * 2))
        padded.paste(crop, (padding, padding))
        crop = padded
    return crop, {
        "source_crop_size": original_size,
        "trim_offset": [bounds[0], bounds[1]],
        "trimmed_size": trimmed_size,
        "padding": padding if trim or target_size is not None else 0,
        "target_size": target_size,
        "resize_scale": scale,
        "resize_policy": "short-side" if target_size is not None else "none",
    }


def _split_sprite_sheet_staged(
    source: Path,
    output_dir: Path,
    zip_path: Path,
    settings: SplitSettings,
    force: bool = False,
    semantic_items: list[dict[str, Any]] | None = None,
    regions: Any = None,
    library: dict[str, dict[str, Any]] | None = None,
    allow_pending: bool = False,
) -> dict[str, Any]:
    if not source.is_file():
        raise FileNotFoundError(f"sprite sheet not found: {source}")

    image = Image.open(source).convert("RGBA")
    original_mask, detected_mode, background = make_foreground_mask(image, settings)
    detection_mask = original_mask
    if settings.connect_gap > 0:
        size = settings.connect_gap * 2 + 1
        detection_mask = original_mask.filter(ImageFilter.MaxFilter(size))
    boxes = (reviewed_boxes(regions, image.size) if regions is not None
             else connected_boxes(detection_mask, settings.min_area))
    records = reviewed_region_records(regions["regions"]) if regions is not None else []
    by_box = {(r["bbox"][0], r["bbox"][1],
               r["bbox"][0] + r["bbox"][2], r["bbox"][1] + r["bbox"][3]): r for r in records if r["role"] not in TEXT_ROLES}
    export_boxes = [box for box in boxes if not records or by_box[box]["role"] == "export"]
    library_keys = {reference_key(r["library_ref"]) for r in records if r.get("library_ref") is not None}
    # Shared components reach the library only after their batch is generated; until then they are pending.
    pending_keys = library_keys - set(library or {})
    shared_keys = {
        reference_key({k: r[k] for k in ("component_id", "state") if r.get(k) is not None})
        for r in records if r.get("shared") is True
    }
    if library_keys and library is None and not allow_pending:
        raise ValueError(
            "regions reuse library assets; pass the asset library (--library), or --allow-pending-shared "
            "for a first-round reference cut while shared components wait to be generated"
        )
    if pending_keys and not allow_pending:
        raise ValueError(
            "regions reuse assets missing from the library: " + ", ".join(sorted(pending_keys))
            + " (a first-round reference cut may pass --allow-pending-shared while they wait to be generated)"
        )
    if semantic_items is not None and len(semantic_items) != len(export_boxes):
        raise ValueError(
            f"mapping contains {len(semantic_items)} item(s), "
            f"but detection found {len(export_boxes)} export regions (exclusions are not mapped)"
        )

    if zip_path.exists() and not force:
        raise FileExistsError(f"package already exists: {zip_path}; use --force")
    prepare_output(output_dir, force)
    if zip_path.exists():
        zip_path.unlink()
    zip_path.parent.mkdir(parents=True, exist_ok=True)

    items: list[dict[str, Any]] = []
    for box in export_boxes:
        crop_box = box if regions is not None else tighten_and_pad(box, original_mask, settings.padding)
        if crop_box is None:
            continue
        crop = image.crop(crop_box)
        if detected_mode == "background":
            crop.putalpha(original_mask.crop(crop_box))
        if regions is not None:
            alpha = crop.getchannel("A")
            for child in boxes:
                if contains_box(box, child):
                    alpha.paste(0, (child[0] - box[0], child[1] - box[1],
                                    child[2] - box[0], child[3] - box[1]))
            crop.putalpha(alpha)
        index = len(items) + 1
        record = by_box.get(box, {})
        semantic = {key: record[key] for key in (
            "semantic_name", "component_id", "category", "state", "slice", "target_size", "shared"
        ) if key in record}
        if record:
            semantic.setdefault("component_id", record["region_id"])
        if semantic_items is not None:
            semantic.update(semantic_items[index - 1])
        semantic_name = semantic.get("semantic_name")
        if semantic_name is not None and (
            not isinstance(semantic_name, str)
            or not ID_PATTERN.fullmatch(semantic_name)
        ):
            raise ValueError(
                f"mapping item {index}: semantic_name must use snake_case"
            )
        item_id = semantic_name or f"{settings.prefix.replace('-', '_')}_{index:03d}"
        if any(item["id"] == item_id for item in items):
            raise ValueError(f"mapping item {index}: duplicate ID {item_id!r}")
        processing: dict[str, Any] = {}
        if settings.trim_transparent or semantic.get("target_size") is not None:
            if semantic.get("slice", {}).get("type") == "9-slice":
                raise ValueError("trim/resize requires re-reviewed 9-slice margins; omit slice metadata first")
            crop, processing = finish_crop(
                crop, semantic.get("target_size"), settings.trim_transparent, settings.padding,
            )
        filename = f"{item_id}.png"
        path = output_dir / filename
        crop.save(path, "PNG", optimize=True)
        item = {
            "id": item_id,
            "path": filename,
            "bbox": [
                crop_box[0],
                crop_box[1],
                crop_box[2] - crop_box[0],
                crop_box[3] - crop_box[1],
            ],
            "dimensions": [crop.width, crop.height],
            "sha256": file_digest(path),
            "transparent_background": True,
        }
        item.update(processing)
        for key in ("semantic_name", "component_id", "category", "state", "slice", "shared"):
            if key in semantic:
                item[key] = semantic[key]
        if regions is not None:
            item["nested_regions_removed"] = sum(contains_box(box, child) for child in boxes)
            item["source_region_id"] = record["region_id"]
        items.append(item)

    if not items and not records:
        raise ValueError("no sprite elements detected; adjust mode or thresholds")

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "source_sheet": source.name,
        "detected_mode": detected_mode,
        "sampled_background": list(background) if background else None,
        "settings": {
            "alpha_threshold": settings.alpha_threshold,
            "background_tolerance": settings.background_tolerance,
            "connect_gap": settings.connect_gap,
            "min_area": settings.min_area,
            "padding": settings.padding,
            "trim_transparent": settings.trim_transparent,
        },
        "item_count": len(items),
        "items": items,
    }
    if records:
        items_by_region = {item["source_region_id"]: item for item in items}
        manifest["image_size"] = list(image.size)
        placements = []
        for record in records:
            if record["role"] in TEXT_ROLES:
                manifest.setdefault("text_regions", []).append(record)
                continue
            reference = record["region_id"] if record["role"] == "export" else record.get("asset_ref")
            asset = items_by_region.get(reference, {})
            placement = {
                "region_id": record["region_id"], "role": record["role"],
                "bbox": record["bbox"], "asset_ref": reference,
                "sprite_id": asset.get("id"), "component_id": asset.get("component_id"),
                "state": asset.get("state"),
            }
            if record.get("shared") is True:
                key = reference_key({k: record[k] for k in ("component_id", "state") if record.get(k) is not None})
                placement["shared"] = True
                if library is not None and key in library:
                    # The final asset comes from the shared batch; this page's crop was only its reference.
                    placement.update({"asset_path": library[key]["path"],
                                      "asset_dimensions": library[key].get("dimensions")})
                else:
                    placement["pending"] = True
            if record.get("library_ref") is not None:
                key = reference_key(record["library_ref"])
                if key in pending_keys:
                    placement.update({
                        "library_ref": record["library_ref"], "component_id": record["library_ref"]["component_id"],
                        "state": record["library_ref"].get("state"), "pending": True,
                    })
                elif library is not None:
                    shared = library[key]
                    placement.update({
                        "library_ref": record["library_ref"], "component_id": shared["component_id"],
                        "state": shared.get("state"), "asset_path": shared["path"],
                        "asset_dimensions": shared.get("dimensions"),
                    })
            if record["role"] == "exclude" and (reference is not None or "library_ref" in placement):
                x, y, width, height = record["bbox"]
                placement["layout"] = {
                    "alignment": "bottom-center",
                    "anchor": [0.5, 1.0],
                    "anchor_position": [x + width / 2, y + height],
                    "size_policy": "use_final_asset_size",
                }
            placements.append(placement)
        manifest["placements"] = placements
        waiting = pending_keys | (shared_keys - set(library or {}))
        if waiting:
            manifest["pending_shared"] = sorted(waiting)
        if isinstance(regions.get("confirmation"), dict):
            manifest["regions_confirmation"] = regions["confirmation"]
    manifest_path = output_dir / "sprite-manifest.yaml"
    manifest_path.write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    package_manifest = {
        **manifest,
        "items": [{**item, "path": f"items/{item['path']}"} for item in items],
    }
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "sprite-manifest.yaml",
            yaml.safe_dump(package_manifest, allow_unicode=True, sort_keys=False),
        )
        for item in items:
            path = output_dir / item["path"]
            archive.write(path, f"items/{path.name}")
    manifest["package"] = str(zip_path)
    return manifest


def split_sprite_sheet(
    source: Path, output_dir: Path, zip_path: Path, settings: SplitSettings,
    force: bool = False, semantic_items: list[dict[str, Any]] | None = None,
    regions: Any = None, library: dict[str, dict[str, Any]] | None = None,
    allow_pending: bool = False,
 ) -> dict[str, Any]:
    output_path, package_path, source_path = output_dir.resolve(), zip_path.resolve(), source.resolve()
    if output_path == package_path or output_path in package_path.parents or package_path in output_path.parents:
        raise ValueError("output directory and package ZIP must be separate, non-nested paths")
    if (output_path == source_path or output_path in source_path.parents
            or source_path == package_path or package_path in source_path.parents):
        raise ValueError("source image must remain outside the output directory and package ZIP")
    if zip_path.is_dir():
        raise IsADirectoryError(f"package path must be a file, not a directory: {zip_path}")
    if output_dir.exists() and not output_dir.is_dir():
        raise NotADirectoryError(f"output path must be a directory: {output_dir}")
    if output_dir.exists() and any(output_dir.iterdir()) and not force:
        raise FileExistsError(f"output directory is not empty: {output_dir}; use --force")
    if zip_path.exists() and not force:
        raise FileExistsError(f"package already exists: {zip_path}; use --force")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    stage_root = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.stage-", dir=output_dir.parent))
    stage_output = stage_root / "output"
    stage_output.mkdir()
    descriptor, stage_zip_name = tempfile.mkstemp(prefix=f".{zip_path.name}.stage-", dir=zip_path.parent)
    os.close(descriptor)
    stage_zip = Path(stage_zip_name)
    stage_zip.unlink()
    token = uuid.uuid4().hex
    backup_output = output_dir.with_name(f".{output_dir.name}.backup-{token}")
    backup_zip = zip_path.with_name(f".{zip_path.name}.backup-{token}")
    moved_output = moved_zip = installed_output = installed_zip = False

    def discard(path: Path) -> None:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()

    try:
        result = _split_sprite_sheet_staged(
            source, stage_output, stage_zip, settings, False, semantic_items, regions, library, allow_pending,
        )
        try:
            if output_dir.exists():
                os.replace(output_dir, backup_output)
                moved_output = True
            if zip_path.exists():
                os.replace(zip_path, backup_zip)
                moved_zip = True
            os.replace(stage_output, output_dir)
            installed_output = True
            os.replace(stage_zip, zip_path)
            installed_zip = True
        except BaseException:
            if installed_zip:
                discard(zip_path)
            if installed_output:
                discard(output_dir)
            if moved_output:
                os.replace(backup_output, output_dir)
            if moved_zip:
                os.replace(backup_zip, zip_path)
            raise
        if moved_output:
            discard(backup_output)
        if moved_zip:
            discard(backup_zip)
        result["package"] = str(zip_path)
        return result
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)
        if stage_zip.exists():
            stage_zip.unlink()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Input sprite-sheet image.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Output directory. Defaults to <source-stem>-items.",
    )
    parser.add_argument(
        "--zip",
        dest="zip_path",
        type=Path,
        help="ZIP path. Defaults to <source-stem>-png.zip.",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "alpha", "background"),
        default="auto",
    )
    parser.add_argument("--alpha-threshold", type=int, default=8)
    parser.add_argument("--background-tolerance", type=int, default=24)
    parser.add_argument("--connect-gap", type=int, default=2)
    parser.add_argument("--min-area", type=int, default=64)
    parser.add_argument("--padding", type=int, default=4, help="Detection padding and final transparent padding per side (default: 4).")
    parser.add_argument("--prefix", default="element")
    parser.add_argument("--trim-transparent", action="store_true", help="Trim zero-alpha borders, then add --padding per side; target_size mapping also enables trim.")
    parser.add_argument(
        "--mapping",
        type=Path,
        help="YAML file with an ordered 'items' list for semantic filenames.",
    )
    parser.add_argument("--regions", type=Path, help="Regions JSON confirmed in the HTML editor; unconfirmed files are refused.")
    parser.add_argument("--library", type=Path, help="Asset library JSON; required when regions reuse library assets.")
    parser.add_argument(
        "--allow-pending-shared", action="store_true",
        help="First-round reference cut only: accept references to shared components not yet in the library.",
    )
    parser.add_argument('--popup-bbox', nargs=4, type=int, metavar=('X','Y','W','H'), help='Detect only the foreground dialog in original image coordinates (with --review-output).')
    parser.add_argument("--review-output", type=Path, help="Write detected regions JSON without cutting.")
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    source = args.source.resolve()
    output_dir = (
        args.output_dir.resolve()
        if args.output_dir
        else source.with_name(f"{source.stem}-items")
    )
    zip_path = (
        args.zip_path.resolve()
        if args.zip_path
        else source.with_name(f"{source.stem}-png.zip")
    )
    settings = SplitSettings(
        mode=args.mode,
        alpha_threshold=args.alpha_threshold,
        background_tolerance=args.background_tolerance,
        connect_gap=max(0, args.connect_gap),
        min_area=max(1, args.min_area),
        padding=max(0, args.padding),
        prefix=args.prefix,
        trim_transparent=args.trim_transparent,
    )
    try:
        if args.popup_bbox and not args.review_output:
            raise ValueError('--popup-bbox requires --review-output')
        if args.review_output:
            if args.regions or args.mapping:
                raise ValueError("--review-output cannot be combined with --regions or --mapping")
            image = Image.open(source).convert("RGBA")
            bounds = popup_bounds(args.popup_bbox, image.size) if args.popup_bbox else (0, 0, *image.size)
            mask, _, _ = make_foreground_mask(image.crop(bounds), settings)
            detection = mask.filter(ImageFilter.MaxFilter(settings.connect_gap * 2 + 1)) if settings.connect_gap else mask
            detected = connected_boxes(detection, settings.min_area)
            boxes = [tighten_and_pad(box, mask, settings.padding) for box in detected]
            data = {"image_size": list(image.size), "regions": [
                {"bbox": [bounds[0]+box[0], bounds[1]+box[1], box[2] - box[0], box[3] - box[1]]}
                for box in boxes if box is not None
            ]}
            if args.popup_bbox:
                data['popup_bbox'] = args.popup_bbox
            if args.review_output.exists() and not args.force:
                raise FileExistsError(f"review file already exists: {args.review_output}; use --force")
            args.review_output.parent.mkdir(parents=True, exist_ok=True)
            args.review_output.write_text(json.dumps(data, indent=2), encoding="utf-8")
            print(f"Review regions: {args.review_output} ({len(data['regions'])} detected)")
            return 0
        regions = json.loads(args.regions.read_text(encoding="utf-8")) if args.regions else None
        if regions is not None and not regions_confirmed(regions, source):
            raise ValueError(
                "regions are not confirmed for this source image: confirm the regions in the review page "
                "through sprite_review_server.py (changed regions or images need a new review)"
            )
        semantic_items = None
        if args.mapping:
            mapping = yaml.safe_load(args.mapping.read_text(encoding="utf-8"))
            if not isinstance(mapping, dict) or not isinstance(mapping.get("items"), list):
                raise ValueError("mapping YAML requires an 'items' list")
            semantic_items = mapping["items"]
            if not all(isinstance(item, dict) for item in semantic_items):
                raise ValueError("every mapping item must be a mapping")
        manifest = split_sprite_sheet(
            source,
            output_dir,
            zip_path,
            settings,
            args.force,
            semantic_items,
            regions,
            load_library(args.library) if args.library else None,
            args.allow_pending_shared,
        )
    except (FileNotFoundError, FileExistsError, ValueError, OSError, yaml.YAMLError) as error:
        print(f"ERROR: {error}")
        return 2
    print(f"Split {manifest['item_count']} element(s) into: {output_dir}")
    print(f"Package: {zip_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
