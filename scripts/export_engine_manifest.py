#!/usr/bin/env python3
"""Export deterministic Godot, Unity, Cocos, or generic JSON atlas manifests."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml
from PIL import Image
from layout_review_server import _resolve_layer_hires_size, _resolve_v3_path, confirmed_layout, project_file


def load_yaml(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"YAML root must be a mapping: {path}")
    return value


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read JSON {path}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return value


def margins(item: dict[str, Any]) -> list[int]:
    slice_value = item.get("slice", {})
    if isinstance(slice_value, dict) and slice_value.get("type") == "9-slice":
        value = slice_value.get("margins")
        if (
            isinstance(value, list)
            and len(value) == 4
            and all(isinstance(part, int) and part >= 0 for part in value)
        ):
            return value
    return [0, 0, 0, 0]


def export_godot(atlas: dict[str, Any]) -> dict[str, Any]:
    resources = {}
    for name, item in atlas["sprites"].items():
        resources[name] = {
            "texture": atlas["image"],
            "region": item["region"],
            "patch_margins": margins(item),
            "component_id": item.get("component_id"),
            "state": item.get("state"),
        }
    return {"texture": atlas["image"], "resources": resources}


def export_unity(atlas: dict[str, Any]) -> dict[str, Any]:
    sprites = []
    for name, item in atlas["sprites"].items():
        left, right, top, bottom = margins(item)
        sprites.append(
            {
                "name": name,
                "rect": item["region"],
                "pivot": item.get("pivot", [0.5, 0.5]),
                "border": [left, bottom, right, top],
                "pixelsPerUnit": 100,
            }
        )
    return {"texture": atlas["image"], "spriteMode": "Multiple", "sprites": sprites}


def export_unity_images(project: Path, layout: dict[str, Any]) -> dict[str, Any]:
    if layout['schema_version'] not in (2, 3):
        raise ValueError('independent Unity PNG export requires layout schema_version 2 or 3')
    if layout['schema_version'] == 3:
        return export_independent_v3(project, layout, 'unity')
    sprites = []
    for resource in layout['resources']:
        with Image.open(project_file(project, resource['asset'])) as image:
            width, height = image.size
        texture = export_unity({
            'image': resource['asset'],
            'sprites': {resource['id']: {
                'region': [0, 0, width, height], 'slice': resource['slice'],
            }},
        })
        sprites.append({**texture['sprites'][0], 'texture': resource['asset']})
    return {'spriteMode': 'Single', 'sprites': sprites}


def _clamp_margin_pair(a: int, b: int, limit: int) -> tuple[int, int]:
    if a + b < limit:
        return a, b
    excess = (a + b) - (limit - 1)
    reduce_a = (excess * a) // max(1, a + b)
    a = max(0, a - reduce_a)
    b = max(0, b - (excess - reduce_a))
    if a + b >= limit:
        b = max(0, limit - 1 - a)
    if a + b >= limit:
        a = max(0, limit - 1)
        b = 0
    return a, b


def _resolve_v3_export_margins(
    project: Path,
    layer: dict[str, Any],
    target_w: int,
    target_h: int,
    layout_dir: Path | None,
    screen_id: str | None,
) -> list[int]:
    """Compute exact 1:1 texture 9-slice margins [left, right, top, bottom] for v3 layers."""
    slice_value = layer.get("slice")
    if not isinstance(slice_value, dict) or slice_value.get("type") != "9-slice":
        return [0, 0, 0, 0]

    raw_margins = slice_value.get("margins")
    raw_ratio = slice_value.get("margins_ratio")
    if (
        isinstance(raw_margins, list)
        and len(raw_margins) == 4
        and all(isinstance(v, int) and v >= 0 for v in raw_margins)
    ):
        l, r, t, b = (int(v) for v in raw_margins)
        if l + r < target_w and t + b < target_h:
            hires_size = _resolve_layer_hires_size(project, layer, layout_dir, screen_id)
            if hires_size is None or hires_size == (target_w, target_h):
                return [l, r, t, b]
            src_w, src_h = hires_size
        else:
            hires_size = _resolve_layer_hires_size(project, layer, layout_dir, screen_id)
            src_w, src_h = hires_size if hires_size is not None else (max(target_w, l + r + 1), max(target_h, t + b + 1))
        border_scale = slice_value.get("border_scale")
        s = float(border_scale) if border_scale is not None and float(border_scale) > 0 else min(1.0, target_w / src_w, target_h / src_h)
        dst_l = max(1, int(round(l * s))) if l > 0 else 0
        dst_r = max(1, int(round(r * s))) if r > 0 else 0
        dst_t = max(1, int(round(t * s))) if t > 0 else 0
        dst_b = max(1, int(round(b * s))) if b > 0 else 0
        dl, dr = _clamp_margin_pair(dst_l, dst_r, target_w)
        dt, db = _clamp_margin_pair(dst_t, dst_b, target_h)
        return [dl, dr, dt, db]

    if (
        isinstance(raw_ratio, list)
        and len(raw_ratio) == 4
        and all(isinstance(v, (int, float)) and v >= 0 for v in raw_ratio)
    ):
        ratios = [float(v) for v in raw_ratio]
    else:
        ratios = [0.25, 0.25, 0.25, 0.25]

    dl = max(1, int(round(target_w * ratios[0]))) if ratios[0] > 0 else 0
    dr = max(1, int(round(target_w * ratios[1]))) if ratios[1] > 0 else 0
    dt = max(1, int(round(target_h * ratios[2]))) if ratios[2] > 0 else 0
    db = max(1, int(round(target_h * ratios[3]))) if ratios[3] > 0 else 0
    dl, dr = _clamp_margin_pair(dl, dr, target_w)
    dt, db = _clamp_margin_pair(dt, db, target_h)
    return [dl, dr, dt, db]


def export_independent_v3(
    project: Path,
    layout: dict[str, Any],
    engine: str,
    *,
    layout_dir: Path | None = None,
    page_id: str | None = None,
) -> dict[str, Any]:
    """Export standalone PNG layer manifest with Unity/Cocos center-origin coordinates."""
    project_root = project.resolve()
    if 'pages' in layout and 'layers' not in layout:
        pages_out: dict[str, Any] = {}
        for entry in layout['pages']:
            pid = entry.get('page_id') or entry.get('id')
            page_layout_path = project_file(project_root, entry['layout_path'])
            page_layout = load_json(page_layout_path)
            pages_out[pid] = export_independent_v3(
                project_root,
                page_layout,
                engine,
                layout_dir=page_layout_path.parent,
                page_id=pid,
            )
        if engine == 'unity':
            return {'spriteMode': 'Single', 'pages': pages_out}
        return {'pages': pages_out}

    canvas_w = float(layout['canvas']['width'])
    canvas_h = float(layout['canvas']['height'])
    half_w, half_h = canvas_w / 2.0, canvas_h / 2.0
    raw_sid = layout.get('screen_id') if isinstance(layout.get('screen_id'), str) else None
    screen_id = page_id or raw_sid
    placements = []
    sprites_unity = []
    frames_cocos = {}
    resources_godot = {}
    sprites_generic = {}

    for layer in sorted(layout['layers'], key=lambda item: (int(item.get('zIndex', 0)), str(item.get('id', '')))):
        asset = layer['file']
        asset_path = _resolve_v3_path(project_root, asset, layout_dir, screen_id)
        texture_rel = asset_path.resolve().relative_to(project_root).as_posix()
        with Image.open(asset_path) as image:
            width, height = image.size
        layer_id = layer['id']
        slice_spec = layer.get('slice') or {'type': 'full', 'margins': [0, 0, 0, 0]}
        left, right, top, bottom = _resolve_v3_export_margins(
            project_root, layer, width, height, layout_dir, screen_id
        )
        cx = float(layer.get('centerX', float(layer['x']) + float(layer['width']) / 2.0))
        cy = float(layer.get('centerY', float(layer['y']) + float(layer['height']) / 2.0))
        placements.append({
            'id': layer_id,
            'zIndex': int(layer['zIndex']),
            'texture': texture_rel,
            'topLeft': {'x': layer['x'], 'y': layer['y'], 'width': layer['width'], 'height': layer['height']},
            'anchoredX': round(cx - half_w, 2),
            'anchoredY': round(half_h - cy, 2),
            'sizeDelta': [layer['width'], layer['height']],
        })
        sprites_unity.append({
            'name': layer_id,
            'texture': texture_rel,
            'rect': [0, 0, width, height],
            'pivot': [0.5, 0.5],
            'border': [left, bottom, right, top],
            'pixelsPerUnit': 100,
        })
        frames_cocos[layer_id] = {
            'texture': texture_rel,
            'rect': {'x': 0, 'y': 0, 'width': width, 'height': height},
            'offset': {'x': 0, 'y': 0},
            'originalSize': {'width': width, 'height': height},
            'capInsets': [left, right, top, bottom],
        }
        resources_godot[layer_id] = {
            'texture': texture_rel,
            'region': [0, 0, width, height],
            'patch_margins': [left, right, top, bottom],
        }
        sprites_generic[layer_id] = {
            'texture': texture_rel,
            'region': [0, 0, width, height],
            'slice': slice_spec,
        }

    if engine == 'unity':
        return {'spriteMode': 'Single', 'sprites': sprites_unity, 'placements': placements}
    if engine == 'cocos':
        return {'frames': frames_cocos, 'placements': placements}
    if engine == 'godot':
        return {'resources': resources_godot, 'placements': placements}
    return {'sprites': sprites_generic, 'placements': placements}


def export_independent_images(project: Path, layout: dict[str, Any], engine: str) -> dict[str, Any]:
    if layout['schema_version'] == 3:
        return export_independent_v3(project, layout, engine)
    if engine == 'unity':
        return export_unity_images(project, layout)
    if layout['schema_version'] != 2:
        raise ValueError('independent PNG export requires layout schema_version 2 or 3')
    frames = {}
    resources = {}
    generic = {}
    for resource in layout['resources']:
        with Image.open(project_file(project, resource['asset'])) as image:
            width, height = image.size
        m = margins({'slice': resource['slice']})
        rid = resource['id']
        frames[rid] = {
            'texture': resource['asset'],
            'rect': {'x': 0, 'y': 0, 'width': width, 'height': height},
            'offset': {'x': 0, 'y': 0},
            'originalSize': {'width': width, 'height': height},
            'capInsets': m,
        }
        resources[rid] = {'texture': resource['asset'], 'region': [0, 0, width, height], 'patch_margins': m}
        generic[rid] = {'texture': resource['asset'], 'region': [0, 0, width, height], 'slice': resource['slice']}
    if engine == 'cocos':
        return {'frames': frames}
    if engine == 'godot':
        return {'resources': resources}
    return {'sprites': generic}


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


def export_manifests(
    project: Path,
    atlas_contract_path: Path,
    export_contract_path: Path,
    force: bool = False,
) -> list[Path]:
    export_contract = load_yaml(export_contract_path)
    layout_path = export_contract.get("layout_path", "layout.json")
    layout = confirmed_layout(project, layout_path)
    independent = 'source_atlas_id' in export_contract and export_contract['source_atlas_id'] is None
    atlas = {}
    if not independent:
        atlas_contract = load_yaml(atlas_contract_path)
        atlas_output = atlas_contract.get("output", {})
        if not isinstance(atlas_output, dict):
            raise ValueError("atlas contract requires output mapping")
        atlas_data_path = project / str(atlas_output.get("data_path", ""))
        atlas = load_json(atlas_data_path)
        if not isinstance(atlas.get("sprites"), dict):
            raise ValueError("atlas JSON requires a sprites object")
        if layout['schema_version'] == 2:
            slices = {(project / resource['asset']).resolve(): resource['slice']
                      for resource in layout['resources']}
            for item in atlas['sprites'].values():
                source = item.get('source_path')
                if isinstance(source, str) and (project / source).resolve() in slices:
                    item['slice'] = slices[(project / source).resolve()]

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
            raise ValueError(
                f"{engine}: built-in exporter only writes JSON handoff manifests"
            )
        path_value = target.get("manifest_path")
        path = project / str(path_value) if path_value else None
        if not path:
            raise ValueError(f"{engine}: manifest_path is required")
        if path.exists() and not force:
            raise FileExistsError(f"output already exists: {path}; use --force")
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "engine": engine,
            **(export_independent_images(project, layout, engine) if independent else {
                'atlas_id': atlas.get('atlas_id'),
                'atlas_size': atlas.get('size'),
                **EXPORTERS[engine](atlas),
            }),
            "layout": layout,
        }
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        written.append(path)

    export_contract["status"] = "generated"
    export_contract["layout_path"] = layout_path
    export_contract_path.write_text(
        yaml.safe_dump(export_contract, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return written


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument(
        "--atlas-contract",
        type=Path,
        help="Defaults to <project>/contracts/atlas-contract.yaml.",
    )
    parser.add_argument(
        "--export-contract",
        type=Path,
        help="Defaults to <project>/contracts/export-contract.yaml.",
    )
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    project = args.project.resolve()
    atlas_contract = (
        args.atlas_contract.resolve()
        if args.atlas_contract
        else project / "contracts" / "atlas-contract.yaml"
    )
    export_contract = (
        args.export_contract.resolve()
        if args.export_contract
        else project / "contracts" / "export-contract.yaml"
    )
    try:
        paths = export_manifests(
            project,
            atlas_contract,
            export_contract,
            args.force,
        )
    except (OSError, ValueError, json.JSONDecodeError, yaml.YAMLError) as error:
        print(f"ERROR: {error}")
        return 2
    for path in paths:
        print(f"Exported: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
