#!/usr/bin/env python3
"""Pack transparent PNG layers from v3 layout.json into a sprite atlas and JSON metadata."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from layout_utils import (
    compute_nine_slice_target_margins,
    is_int,
    load_json,
    load_yaml,
    project_file,
    resolve_layer_hires_size,
    resolve_v3_path,
    validate_layout,
)


def next_power_of_two(value: int) -> int:
    return 1 if value <= 1 else 1 << (value - 1).bit_length()


def _collect_v3_atlas_entries(
    project_root: Path,
    layout: dict[str, Any],
    layout_dir: Path,
    screen_id: str | None = None,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if "pages" in layout and "layers" not in layout:
        for entry in layout["pages"]:
            pid = entry.get("page_id") or entry.get("id")
            sub_path = project_file(project_root, entry["layout_path"])
            entries.extend(_collect_v3_atlas_entries(project_root, load_json(sub_path), sub_path.parent, pid))
        return entries

    sid = screen_id or (layout.get("screen_id") if isinstance(layout.get("screen_id"), str) else None)
    for layer in layout.get("layers", []):
        asset_path = resolve_v3_path(project_root, layer["file"], layout_dir, sid, must_exist=True)
        rel_asset = asset_path.relative_to(project_root).as_posix()
        with Image.open(asset_path) as im:
            w, h = im.size
        hires_size = resolve_layer_hires_size(project_root, layer, layout_dir, sid)
        src_w, src_h = hires_size or (w, h)
        slice_cfg = layer.get("slice") or {"type": "full", "margins": [0, 0, 0, 0]}
        stype = slice_cfg.get("type", "full")
        margins = list(compute_nine_slice_target_margins(src_w, src_h, w, h, slice_cfg))
        entries.append({
            "id": f"{sid}/{layer['id']}" if sid else layer["id"],
            "semantic_name": f"{sid}__{layer['id']}" if ("pages" in layout or sid) else layer["id"],
            "path": rel_asset,
            "resolved_path": asset_path,
            "slice": {"type": stype, "margins": margins} if stype == "9-slice" else {"type": stype, "margins": [0, 0, 0, 0]},
        })
    return entries


def pack_items(
    project: Path,
    items: list[dict[str, Any]],
    max_size: tuple[int, int],
    padding: int,
    power_of_two: bool,
) -> tuple[Image.Image, list[dict[str, Any]]]:
    root = project.resolve()
    loaded: list[tuple[dict[str, Any], Image.Image]] = []
    seen_names: set[str] = set()
    for index, item in enumerate(items):
        name = item.get("semantic_name") or item.get("id")
        if not isinstance(name, str) or not name:
            raise ValueError(f"sprite item {index} requires semantic_name or id")
        if name in seen_names:
            raise ValueError(f"duplicate semantic sprite name: {name}")
        seen_names.add(name)
        path = item.get("resolved_path")
        if not isinstance(path, Path):
            path = project_file(root, item.get("path"))
        elif not path.resolve().is_relative_to(root):
            raise ValueError(f"file path escapes project: {path}")
        if not path.is_file():
            raise FileNotFoundError(f"sprite PNG not found: {item.get('path')!r}")
        with Image.open(path) as im:
            loaded.append((item, im.convert("RGBA")))

    loaded.sort(key=lambda pair: (-pair[1].height, -pair[1].width, str(pair[0].get("semantic_name"))))
    max_width, max_height = max_size
    cursor_x = cursor_y = padding
    row_height = used_width = used_height = 0
    packed: list[dict[str, Any]] = []
    placements: list[tuple[Image.Image, int, int]] = []
    for item, image in loaded:
        if image.width + padding * 2 > max_width:
            raise ValueError(f"sprite is wider than atlas: {item.get('id')}")
        if cursor_x + image.width + padding > max_width:
            cursor_x = padding
            cursor_y += row_height + padding
            row_height = 0
        if cursor_y + image.height + padding > max_height:
            raise ValueError("sprites do not fit within configured atlas max_size")
        placements.append((image, cursor_x, cursor_y))
        entry = {
            "id": item.get("id"),
            "semantic_name": item.get("semantic_name") or item.get("id"),
            "source_path": item.get("path"),
            "region": [cursor_x, cursor_y, image.width, image.height],
            "pivot": [0.5, 0.5],
            "rotated": False,
            "slice": item.get("slice", {"type": "full", "margins": [0, 0, 0, 0]}),
        }
        packed.append(entry)
        cursor_x += image.width + padding
        row_height = max(row_height, image.height)
        used_width = max(used_width, cursor_x)
        used_height = max(used_height, cursor_y + image.height + padding)

    width = next_power_of_two(used_width) if power_of_two else used_width
    height = next_power_of_two(used_height) if power_of_two else used_height
    if width > max_width or height > max_height:
        raise ValueError("power-of-two atlas exceeds configured max_size")
    atlas = Image.new("RGBA", (max(1, width), max(1, height)), (0, 0, 0, 0))
    for image, x, y in placements:
        atlas.alpha_composite(image, (x, y))
    return atlas, packed


def build_atlas(
    project: Path,
    atlas_contract_path: Path,
    *,
    layout_path: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    root = project.resolve()
    atlas_contract = load_yaml(atlas_contract_path)
    settings = atlas_contract.get("settings", {})
    output = atlas_contract.get("output", {})
    if not isinstance(settings, dict) or not isinstance(output, dict):
        raise ValueError("atlas contract requires settings and output mappings")
    max_size_value = settings.get("max_size")
    if not isinstance(max_size_value, list) or len(max_size_value) != 2 or not all(is_int(v) and v > 0 for v in max_size_value):
        raise ValueError("atlas settings.max_size must contain two positive integers")
    padding = settings.get("padding")
    if not is_int(padding) or padding < 0:
        raise ValueError("atlas settings.padding must be a non-negative integer")
    if settings.get("allow_rotation") is not False:
        raise ValueError("built-in atlas packing does not rotate sprites")

    rel_layout = layout_path or atlas_contract.get("layout_path", "layout.json")
    layout_file = project_file(root, rel_layout)
    if not layout_file.is_file():
        raise FileNotFoundError(f"layout JSON not found: {rel_layout!r}")
    layout_data = load_json(layout_file)
    validate_layout(root, layout_data, layout_dir=layout_file.parent)

    image_path = project_file(root, output.get("image_path"))
    data_path = project_file(root, output.get("data_path"))
    for path in (image_path, data_path):
        if path.exists() and not force:
            raise FileExistsError(f"output already exists: {path}; use --force")
        path.parent.mkdir(parents=True, exist_ok=True)

    raw_items = _collect_v3_atlas_entries(root, layout_data, layout_file.parent)
    # Deduplicate shared PNG paths into unique atlas entries while keeping unique names.
    dedup_items: list[dict[str, Any]] = []
    seen_paths: dict[tuple[str, str], str] = {}
    for entry in raw_items:
        key = (entry["path"], json.dumps(entry["slice"], sort_keys=True))
        if key not in seen_paths:
            seen_paths[key] = entry["semantic_name"]
            dedup_items.append(entry)

    atlas, packed = pack_items(
        root,
        dedup_items,
        (max_size_value[0], max_size_value[1]),
        padding,
        settings.get("power_of_two") is True,
    )
    atlas.save(image_path, "PNG", optimize=True)
    sprites = {item["semantic_name"]: item for item in packed}
    data = {
        "schema_version": 1,
        "atlas_id": atlas_contract.get("atlas_id"),
        "image": image_path.relative_to(root).as_posix(),
        "size": [atlas.width, atlas.height],
        "sprites": sprites,
    }
    data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    atlas_contract["status"] = "packed"
    atlas_contract["layout_path"] = rel_layout
    atlas_contract["items"] = packed
    atlas_contract_path.write_text(yaml.safe_dump(atlas_contract, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--atlas-contract", type=Path, help="Defaults to <project>/contracts/atlas-contract.yaml.")
    parser.add_argument("--layout", default=None, help="Optional project-relative layout JSON path.")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    project = args.project.resolve()
    atlas_contract = args.atlas_contract.resolve() if args.atlas_contract else project / "contracts" / "atlas-contract.yaml"
    try:
        data = build_atlas(project, atlas_contract, layout_path=args.layout, force=args.force)
    except (OSError, ValueError, json.JSONDecodeError, yaml.YAMLError) as error:
        print(f"ERROR: {error}")
        return 2
    print(f"Packed {len(data['sprites'])} sprite(s) into {data['image']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
