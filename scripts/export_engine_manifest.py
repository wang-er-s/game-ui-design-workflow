#!/usr/bin/env python3
"""Export deterministic Godot, Unity, Cocos, or generic JSON manifests for v3 layouts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from build_bitmap_font import resolve_bitmap_font
from layout_utils import (
    compute_anchored_rect,
    compute_nine_slice_target_margins,
    confirmed_layout,
    is_int,
    load_json,
    load_yaml,
    project_file,
    resolve_layer_hires_size,
    resolve_v3_path,
)


def margins(item: dict[str, Any]) -> list[int]:
    slice_value = item.get("slice", {})
    if isinstance(slice_value, dict) and slice_value.get("type") == "9-slice":
        value = slice_value.get("margins")
        if isinstance(value, list) and len(value) == 4 and all(is_int(part) and part >= 0 for part in value):
            return list(value)
    return [0, 0, 0, 0]


def export_godot(atlas: dict[str, Any]) -> dict[str, Any]:
    resources = {}
    for name, item in atlas["sprites"].items():
        resources[name] = {
            "texture": atlas["image"],
            "region": item["region"],
            "patch_margins": margins(item),
        }
    return {"texture": atlas["image"], "resources": resources}


def export_unity(atlas: dict[str, Any]) -> dict[str, Any]:
    sprites = []
    for name, item in atlas["sprites"].items():
        left, right, top, bottom = margins(item)
        sprites.append({
            "name": name,
            "rect": item["region"],
            "pivot": item.get("pivot", [0.5, 0.5]),
            "border": [left, bottom, right, top],
            "pixelsPerUnit": 100,
        })
    return {"texture": atlas["image"], "spriteMode": "Multiple", "sprites": sprites}


def export_cocos(atlas: dict[str, Any]) -> dict[str, Any]:
    frames = {}
    for name, item in atlas["sprites"].items():
        x, y, width, height = item["region"]
        frames[name] = {
            "rect": {"x": x, "y": y, "width": width, "height": height},
            "offset": {"x": 0, "y": 0},
            "originalSize": {"width": width, "height": height},
            "capInsets": margins(item),
        }
    return {"texture": atlas["image"], "frames": frames}


def export_generic(atlas: dict[str, Any]) -> dict[str, Any]:
    return {"texture": atlas["image"], "sprites": atlas["sprites"]}


EXPORTERS = {
    "godot": export_godot,
    "unity": export_unity,
    "cocos": export_cocos,
    "generic": export_generic,
}


def export_independent_v3(
    project: Path,
    layout: dict[str, Any],
    engine: str,
    *,
    layout_dir: Path | None = None,
    page_id: str | None = None,
) -> dict[str, Any]:
    """Export standalone 1:1 PNG layer manifests with Unity/Cocos center-origin coordinates."""
    project_root = project.resolve()
    if "pages" in layout and "layers" not in layout:
        pages_out: dict[str, Any] = {}
        for entry in layout["pages"]:
            pid = entry.get("page_id") or entry.get("id")
            page_layout_path = project_file(project_root, entry["layout_path"])
            page_layout = load_json(page_layout_path)
            pages_out[pid] = export_independent_v3(
                project_root,
                page_layout,
                engine,
                layout_dir=page_layout_path.parent,
                page_id=pid,
            )
        if engine == "unity":
            return {"spriteMode": "Single", "pages": pages_out}
        return {"pages": pages_out}

    canvas_w = float(layout["canvas"]["width"])
    canvas_h = float(layout["canvas"]["height"])
    canvas_rect = (0.0, 0.0, canvas_w, canvas_h)
    raw_sid = layout.get("screen_id") if isinstance(layout.get("screen_id"), str) else None
    screen_id = page_id or raw_sid
    placements = []
    sprites_unity = []
    frames_cocos = {}
    resources_godot = {}
    sprites_generic = {}

    node_rects: dict[str, tuple[float, float, float, float]] = {}
    for grp in layout.get("groups") or []:
        node_rects[grp["id"]] = (float(grp["x"]), float(grp["y"]), float(grp["width"]), float(grp["height"]))
    for lyr in layout["layers"]:
        node_rects[lyr["id"]] = (float(lyr["x"]), float(lyr["y"]), float(lyr["width"]), float(lyr["height"]))

    groups_out = []
    for grp in layout.get("groups") or []:
        pid_ref = grp.get("parent")
        prect = node_rects.get(pid_ref, canvas_rect) if pid_ref else canvas_rect
        grect = node_rects[grp["id"]]
        anc_info = compute_anchored_rect(grect, prect, grp.get("anchor"))
        groups_out.append({
            "id": grp["id"],
            "name": grp.get("name", grp["id"]),
            "zIndex": int(grp.get("zIndex", -1)),
            "parent": pid_ref,
            "topLeft": {"x": grp["x"], "y": grp["y"], "width": grp["width"], "height": grp["height"]},
            **anc_info,
        })

    for layer in sorted(layout["layers"], key=lambda item: (int(item.get("zIndex", 0)), str(item.get("id", "")))):
        asset_path = resolve_v3_path(project_root, layer["file"], layout_dir, screen_id, must_exist=True)
        texture_rel = asset_path.resolve().relative_to(project_root).as_posix()
        with Image.open(asset_path) as image:
            width, height = image.size
        layer_id = layer["id"]
        slice_spec = layer.get("slice") or {"type": "full", "margins": [0, 0, 0, 0]}
        hires_size = resolve_layer_hires_size(project_root, layer, layout_dir, screen_id)
        src_w, src_h = hires_size or (width, height)
        left, right, top, bottom = compute_nine_slice_target_margins(src_w, src_h, width, height, slice_spec)
        scaled_slice = (
            {"type": "9-slice", "margins": [left, right, top, bottom]}
            if isinstance(slice_spec, dict) and slice_spec.get("type") == "9-slice"
            else {"type": str(slice_spec.get("type", "full")) if isinstance(slice_spec, dict) else "full", "margins": [0, 0, 0, 0]}
        )

        pid_ref = layer.get("parent")
        prect = node_rects.get(pid_ref, canvas_rect) if pid_ref else canvas_rect
        lrect = (float(layer["x"]), float(layer["y"]), float(layer["width"]), float(layer["height"]))
        anc_info = compute_anchored_rect(lrect, prect, layer.get("anchor"))
        placements.append({
            "id": layer_id,
            "zIndex": int(layer["zIndex"]),
            "parent": pid_ref,
            "texture": texture_rel,
            "topLeft": {"x": layer["x"], "y": layer["y"], "width": layer["width"], "height": layer["height"]},
            **anc_info,
        })
        sprites_unity.append({
            "name": layer_id,
            "texture": texture_rel,
            "rect": [0, 0, width, height],
            "pivot": anc_info["anchor"]["pivot"],
            "border": [left, bottom, right, top],
            "pixelsPerUnit": 100,
        })
        frames_cocos[layer_id] = {
            "texture": texture_rel,
            "rect": {"x": 0, "y": 0, "width": width, "height": height},
            "offset": {"x": 0, "y": 0},
            "originalSize": {"width": width, "height": height},
            "capInsets": [left, right, top, bottom],
        }
        resources_godot[layer_id] = {
            "texture": texture_rel,
            "region": [0, 0, width, height],
            "patch_margins": [left, right, top, bottom],
        }
        sprites_generic[layer_id] = {
            "texture": texture_rel,
            "region": [0, 0, width, height],
            "slice": scaled_slice,
        }

    extra: dict[str, Any] = {}
    if groups_out:
        extra["groups"] = groups_out

    if engine == "unity":
        return {"spriteMode": "Single", "sprites": sprites_unity, "placements": placements, **extra}
    if engine == "cocos":
        return {"frames": frames_cocos, "placements": placements, **extra}
    if engine == "godot":
        return {"resources": resources_godot, "placements": placements, **extra}
    return {"sprites": sprites_generic, "placements": placements, **extra}


def export_independent_images(
    project: Path,
    layout: dict[str, Any],
    engine: str,
    *,
    layout_dir: Path | None = None,
) -> dict[str, Any]:
    if layout.get("schema_version") != 3:
        raise ValueError("independent PNG export requires layout schema_version 3")
    return export_independent_v3(project, layout, engine, layout_dir=layout_dir)


def _collect_manifest_bitmap_fonts(project_root: Path, layout: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Collect relative .fnt/.png/.tp.json paths for bitmap fonts referenced by exported layout(s)."""
    texts: list[dict[str, Any]] = []
    if "pages" in layout and "layers" not in layout:
        for entry in layout["pages"]:
            try:
                page_layout = load_json(project_file(project_root, entry["layout_path"]))
            except (OSError, ValueError, KeyError):
                continue
            texts.extend(t for t in (page_layout.get("texts") or []) if isinstance(t, dict))
    else:
        texts.extend(t for t in (layout.get("texts") or []) if isinstance(t, dict))

    fonts: dict[str, dict[str, str]] = {}
    for t in texts:
        font_ref = t.get("font")
        if not isinstance(font_ref, str) or not font_ref.strip() or font_ref in fonts:
            continue
        resolved = resolve_bitmap_font(project_root, font_ref)
        if resolved is None:
            continue
        fnt_path, png_path = resolved
        entry_map: dict[str, str] = {
            "fnt": fnt_path.resolve().relative_to(project_root).as_posix(),
            "texture": png_path.resolve().relative_to(project_root).as_posix(),
        }
        tp_path = fnt_path.with_suffix(".tp.json")
        if tp_path.is_file():
            entry_map["tpJson"] = tp_path.resolve().relative_to(project_root).as_posix()
        fonts[font_ref] = entry_map
    return fonts


def export_manifests(
    project: Path,
    atlas_contract_path: Path,
    export_contract_path: Path,
    force: bool = False,
) -> list[Path]:
    root = project.resolve()
    export_contract = load_yaml(export_contract_path)
    layout_rel = export_contract.get("layout_path", "layout.json")
    layout_file = project_file(root, layout_rel)
    layout = confirmed_layout(root, layout_rel)
    independent = "source_atlas_id" in export_contract and export_contract["source_atlas_id"] is None
    atlas: dict[str, Any] = {}
    if not independent:
        atlas_contract = load_yaml(atlas_contract_path)
        atlas_output = atlas_contract.get("output", {})
        if not isinstance(atlas_output, dict):
            raise ValueError("atlas contract requires output mapping")
        atlas_data_path = project_file(root, atlas_output.get("data_path"))
        atlas = load_json(atlas_data_path)
        if not isinstance(atlas.get("sprites"), dict):
            raise ValueError("atlas JSON requires a sprites object")

    targets = export_contract.get("targets")
    if not isinstance(targets, list):
        raise ValueError("export contract requires targets list")
    written: list[Path] = []
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError("every export target must be a mapping")
        engine = target.get("engine")
        if engine not in EXPORTERS:
            raise ValueError(f"unsupported engine: {engine!r}")
        if target.get("native_project_files") is True:
            raise ValueError(f"{engine}: built-in exporter only writes JSON handoff manifests")
        path = project_file(root, target.get("manifest_path"))
        if path.exists() and not force:
            raise FileExistsError(f"output already exists: {path}; use --force")
        path.parent.mkdir(parents=True, exist_ok=True)
        bmp_fonts = _collect_manifest_bitmap_fonts(root, layout)
        payload = {
            "schema_version": 1,
            "engine": engine,
            **(
                export_independent_images(root, layout, engine, layout_dir=layout_file.parent)
                if independent
                else {
                    "atlas_id": atlas.get("atlas_id"),
                    "atlas_size": atlas.get("size"),
                    **EXPORTERS[engine](atlas),
                }
            ),
            **({"bitmapFonts": bmp_fonts} if bmp_fonts else {}),
            "layout": layout,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(path)

    export_contract["status"] = "generated"
    export_contract["layout_path"] = layout_rel
    export_contract_path.write_text(yaml.safe_dump(export_contract, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--atlas-contract", type=Path, help="Defaults to <project>/contracts/atlas-contract.yaml.")
    parser.add_argument("--export-contract", type=Path, help="Defaults to <project>/contracts/export-contract.yaml.")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    project = args.project.resolve()
    atlas_contract = args.atlas_contract.resolve() if args.atlas_contract else project / "contracts" / "atlas-contract.yaml"
    export_contract = args.export_contract.resolve() if args.export_contract else project / "contracts" / "export-contract.yaml"
    try:
        paths = export_manifests(project, atlas_contract, export_contract, args.force)
    except (OSError, ValueError, json.JSONDecodeError, yaml.YAMLError) as error:
        print(f"ERROR: {error}")
        return 2
    for path in paths:
        print(f"Exported: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
