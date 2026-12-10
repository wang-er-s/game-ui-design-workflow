#!/usr/bin/env python3
"""Shared pure-v3 path, layout validation, snapshot, and 9-slice helpers."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from PIL import Image


ID_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SLICE_TYPES = {"1:1", "9-slice", "full", "tile"}


def is_int(value: Any) -> bool:
    """Return True strictly for integers (rejecting booleans)."""
    return type(value) is int


def is_num(value: Any) -> bool:
    """Return True strictly for int/float (rejecting booleans)."""
    return not isinstance(value, bool) and isinstance(value, (int, float))


def load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"YAML root must be a mapping: {path}")
    return data


def load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return data


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def parse_hex_color(value: str) -> tuple[int, int, int]:
    cleaned = value.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"expected #RRGGBB hex color, got {value!r}")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def project_file(project: Path, relative: Any) -> Path:
    """Resolve a path strictly contained inside project root (blocking escapes & symlinks)."""
    if not isinstance(relative, str) or not relative.strip():
        raise ValueError("path must be a non-empty string")
    raw = relative.strip().replace("\\", "/")
    if urlsplit(raw).scheme or raw.startswith(("/", "//")):
        raise ValueError(f"path must stay relative inside project: {relative!r}")
    candidate = Path(raw)
    if candidate.is_absolute():
        raise ValueError(f"absolute paths are not allowed: {relative!r}")
    root = project.resolve()
    resolved = (root / candidate).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"file path escapes project: {relative!r}")
    return resolved


def normalize_shared_ref(ref: str | None, state: str | None = None) -> str:
    """Normalize a shared_ref string while preserving @state when non-empty."""
    if not ref or not isinstance(ref, str):
        return ""
    stem = Path(ref.strip().replace("\\", "/")).name
    if stem.lower().endswith(".png"):
        stem = stem[:-4]
    if "@" in stem:
        base, _, st = stem.partition("@")
        return f"{base}@{st}" if st else base
    if isinstance(state, str) and state.strip():
        return f"{stem}@{state.strip()}"
    return stem


def resolve_v3_path(
    project: Path,
    raw_path: str,
    layout_dir: Path | None = None,
    screen_id: str | None = None,
    *,
    must_exist: bool = True,
) -> Path:
    """Resolve a v3 asset path safely within project_root without false path-escape errors."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("asset path must be a non-empty string")
    raw = raw_path.strip().replace("\\", "/")
    if urlsplit(raw).scheme or raw.startswith(("/", "//")) or Path(raw).is_absolute():
        raise ValueError(f"asset path must be relative: {raw_path!r}")
    root = project.resolve()
    bases: list[Path] = []
    if layout_dir is not None:
        bases.append(layout_dir.resolve())
    if screen_id and isinstance(screen_id, str):
        bases.append((root / "pages" / screen_id).resolve())
    bases.append(root)

    seen_bases: set[Path] = set()
    in_project: list[Path] = []
    for base in bases:
        if base in seen_bases:
            continue
        seen_bases.add(base)
        cand = (base / raw).resolve()
        if cand.is_relative_to(root):
            in_project.append(cand)
            if cand.is_file():
                return cand
    if not in_project:
        raise ValueError(f"file path escapes project: {raw_path!r}")
    if must_exist:
        raise FileNotFoundError(f"referenced asset not found: {raw_path!r}")
    return in_project[0]


def resolve_shared_ref_file(
    project: Path,
    shared_ref: str,
    *,
    shared_dir: Path | None = None,
) -> Path | None:
    """Resolve a shared_ref via asset-library.json first, then shared directories."""
    stem = normalize_shared_ref(shared_ref)
    if not stem:
        return None
    root = project.resolve()
    comp_id, _, state = stem.partition("@")
    snake_comp = comp_id.replace("-", "_")

    for lib_path in (root / "contracts" / "asset-library.json", root / "asset-library.json"):
        if not lib_path.is_file():
            continue
        try:
            lib_data = json.loads(lib_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        entries = lib_data.get("assets") if isinstance(lib_data, dict) else None
        if not isinstance(entries, list):
            continue
        exact: list[dict[str, Any]] = []
        fallback: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            eid = str(entry.get("component_id") or "")
            est = str(entry.get("state") or "")
            if eid not in {comp_id, snake_comp}:
                continue
            if state:
                if est == state:
                    exact.append(entry)
                elif not est:
                    fallback.append(entry)
            else:
                if not est or est == "default":
                    exact.append(entry)
                else:
                    fallback.append(entry)
        for entry in (*exact, *fallback):
            rel = entry.get("path")
            if not isinstance(rel, str) or not rel.strip():
                continue
            for base in (lib_path.parent.resolve(), root):
                cand = (base / rel).resolve()
                if cand.is_relative_to(root) and cand.is_file():
                    return cand

    names: list[str] = [f"{stem}.png"]
    if state:
        names.extend([f"{comp_id}_{state}.png", f"{snake_comp}_{state}.png", f"{comp_id}.png", f"{snake_comp}.png"])
    else:
        names.extend([f"{snake_comp}.png", f"{comp_id.replace('_', '-')}.png"])
    dedup_names = list(dict.fromkeys(names))

    search_roots: list[tuple[Path, Path]] = []
    if shared_dir is not None:
        sd = shared_dir.resolve()
        search_roots.append((sd, sd))
    search_roots.append((root / "assets" / "shared" / "layers", root))
    search_roots.append((root / "assets" / "shared", root))

    for base_dir, boundary in search_roots:
        if not base_dir.is_dir():
            continue
        for name in dedup_names:
            cand = (base_dir / name).resolve()
            if cand.is_relative_to(boundary) and cand.is_file():
                return cand
    return None


def resolve_layer_hires_size(
    project: Path,
    layer: dict[str, Any],
    layout_dir: Path | None = None,
    screen_id: str | None = None,
    shared_dir: Path | None = None,
) -> tuple[int, int] | None:
    """Resolve hi-res dimensions from hires_file, shared_ref, or default layers/<name>."""
    hires_ref = layer.get("hires_file")
    if isinstance(hires_ref, str) and hires_ref.strip():
        hp = resolve_v3_path(project, hires_ref, layout_dir, screen_id, must_exist=True)
        with Image.open(hp) as im:
            return im.size

    shared_ref = layer.get("shared_ref")
    if isinstance(shared_ref, str) and shared_ref.strip():
        sp = resolve_shared_ref_file(project, shared_ref, shared_dir=shared_dir)
        if sp is not None and sp.is_file():
            with Image.open(sp) as im:
                return im.size

    file_ref = layer.get("file")
    if isinstance(file_ref, str) and file_ref.strip():
        basename = Path(file_ref.strip().replace("\\", "/")).name
        root = project.resolve()
        for cand_dir in (
            (layout_dir.resolve() / "layers") if layout_dir is not None else None,
            (root / "pages" / str(screen_id) / "layers") if screen_id else None,
            root / "layers",
        ):
            if cand_dir is None:
                continue
            cand = (cand_dir / basename).resolve()
            if cand.is_relative_to(root) and cand.is_file():
                with Image.open(cand) as im:
                    return im.size
    return None


def clamp_margin_pair(a: int, b: int, limit: int) -> tuple[int, int]:
    """Clamp margin pair proportionally so a>=0, b>=0, a+b<limit and symmetry is preserved."""
    a = max(0, int(a))
    b = max(0, int(b))
    if limit <= 1:
        return (0, 0)
    total = a + b
    if total < limit:
        return (a, b)
    cap = limit - 1
    na = (a * cap) // total
    nb = (b * cap) // total
    return (na, nb)


def resolve_nine_slice_src_margins(
    src_w: int,
    src_h: int,
    slice_cfg: dict[str, Any] | None,
) -> tuple[int, int, int, int]:
    """Resolve 9-slice [left, right, top, bottom] margins in source pixel coordinates."""
    if not isinstance(slice_cfg, dict) or slice_cfg.get("type") != "9-slice":
        return (0, 0, 0, 0)

    raw_margins = slice_cfg.get("margins")
    if isinstance(raw_margins, (list, tuple)) and len(raw_margins) == 4:
        vals = [max(0, int(round(float(v)))) for v in raw_margins]
        if all(v == 0 for v in vals):
            return (0, 0, 0, 0)
        l, r = clamp_margin_pair(vals[0], vals[1], src_w)
        t, b = clamp_margin_pair(vals[2], vals[3], src_h)
        return (l, r, t, b)

    raw_ratio = slice_cfg.get("margins_ratio")
    if isinstance(raw_ratio, (list, tuple)) and len(raw_ratio) == 4:
        ratios = [max(0.0, min(0.49, float(v))) for v in raw_ratio]
        if all(v == 0.0 for v in ratios):
            return (0, 0, 0, 0)
    else:
        ratios = [0.25, 0.25, 0.25, 0.25]

    l = max(1, int(round(src_w * ratios[0]))) if ratios[0] > 0 else 0
    r = max(1, int(round(src_w * ratios[1]))) if ratios[1] > 0 else 0
    t = max(1, int(round(src_h * ratios[2]))) if ratios[2] > 0 else 0
    b = max(1, int(round(src_h * ratios[3]))) if ratios[3] > 0 else 0
    l, r = clamp_margin_pair(l, r, src_w)
    t, b = clamp_margin_pair(t, b, src_h)
    return (l, r, t, b)


def compute_nine_slice_target_margins(
    src_w: int,
    src_h: int,
    target_w: int,
    target_h: int,
    slice_cfg: dict[str, Any] | None,
) -> tuple[int, int, int, int]:
    """Compute target 9-slice margins identically for Pillow rendering and engine exports."""
    src_l, src_r, src_t, src_b = resolve_nine_slice_src_margins(src_w, src_h, slice_cfg)
    if (src_l, src_r, src_t, src_b) == (0, 0, 0, 0):
        return (0, 0, 0, 0)

    border_scale = float(slice_cfg.get("border_scale", 0) or 0) if isinstance(slice_cfg, dict) else 0.0
    s = border_scale if border_scale > 0 else min(1.0, target_w / max(src_w, 1), target_h / max(src_h, 1))
    if src_l + src_r > 0 and (src_l + src_r) * s >= target_w:
        s = min(s, max(target_w - 1, 0) / (src_l + src_r))
    if src_t + src_b > 0 and (src_t + src_b) * s >= target_h:
        s = min(s, max(target_h - 1, 0) / (src_t + src_b))

    dl = max(1, int(round(src_l * s))) if (src_l > 0 and s > 0) else 0
    dr = max(1, int(round(src_r * s))) if (src_r > 0 and s > 0) else 0
    dt = max(1, int(round(src_t * s))) if (src_t > 0 and s > 0) else 0
    db = max(1, int(round(src_b * s))) if (src_b > 0 and s > 0) else 0
    dl, dr = clamp_margin_pair(dl, dr, target_w)
    dt, db = clamp_margin_pair(dt, db, target_h)
    return (dl, dr, dt, db)


def layout_content(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if key != "confirmation"}


def _validate_slice_spec(
    slice_cfg: Any,
    layer_id: str,
    file_size: tuple[int, int],
    hires_size: tuple[int, int] | None,
) -> None:
    if slice_cfg is None:
        return
    if not isinstance(slice_cfg, dict):
        raise ValueError(f"layer {layer_id!r} slice must be an object")
    stype = slice_cfg.get("type")
    if stype not in SLICE_TYPES:
        raise ValueError(f"layer {layer_id!r} unsupported slice.type {stype!r}")
    if "border_scale" in slice_cfg and slice_cfg["border_scale"] is not None:
        bs = slice_cfg["border_scale"]
        if not is_num(bs) or float(bs) < 0:
            raise ValueError(f"layer {layer_id!r} slice.border_scale must be a non-negative number")
    if stype != "9-slice":
        return

    mw = max(file_size[0], hires_size[0] if hires_size else 0)
    mh = max(file_size[1], hires_size[1] if hires_size else 0)
    margins = slice_cfg.get("margins")
    if margins is not None:
        if not isinstance(margins, list) or len(margins) != 4 or not all(is_int(v) and v >= 0 for v in margins):
            raise ValueError(f"layer {layer_id!r} 9-slice margins must be 4 non-negative integers")
        if margins[0] + margins[1] >= mw or margins[2] + margins[3] >= mh:
            raise ValueError(f"layer {layer_id!r} 9-slice margins must leave a positive center")
    margins_ratio = slice_cfg.get("margins_ratio")
    if margins_ratio is not None:
        if (
            not isinstance(margins_ratio, list)
            or len(margins_ratio) != 4
            or not all(is_num(v) and 0.0 <= float(v) < 0.5 for v in margins_ratio)
        ):
            raise ValueError(f"layer {layer_id!r} 9-slice margins_ratio must be 4 numbers in [0, 0.5)")
        if float(margins_ratio[0]) + float(margins_ratio[1]) >= 1.0 or float(margins_ratio[2]) + float(margins_ratio[3]) >= 1.0:
            raise ValueError(f"layer {layer_id!r} 9-slice margins_ratio must leave a positive center")


def _validate_texts(texts: Any) -> None:
    if texts is None:
        return
    if not isinstance(texts, list):
        raise ValueError("texts must be a list")
    for idx, entry in enumerate(texts):
        if not isinstance(entry, dict) or not isinstance(entry.get("text"), str):
            raise ValueError(f"texts[{idx}] must be an object with string 'text'")
        for num_key in ("x", "y", "centerX", "centerY", "fontSize", "font_size", "strokeWidth", "stroke_width"):
            val = entry.get(num_key)
            if val is not None and not is_num(val):
                raise ValueError(f"texts[{idx}].{num_key} must be numeric")
        if entry.get("zIndex") is not None and not is_int(entry.get("zIndex")):
            raise ValueError(f"texts[{idx}].zIndex must be an integer")


def validate_layout(
    project: Path,
    data: dict[str, Any],
    *,
    layout_dir: Path | None = None,
    shared_dir: Path | None = None,
    _seen_layouts: set[Path] | None = None,
) -> dict[str, Path]:
    """Validate pure schema_version 3 layout (single-page or multi-page index) and collect referenced files."""
    if not isinstance(data, dict):
        raise ValueError("layout must be an object")
    if data.get("schema_version") != 3:
        raise ValueError("only layout schema_version 3 is supported")
    if "pages" in data and "layers" in data:
        raise ValueError("layout cannot mix multi-page 'pages' index and single-page 'layers'")

    root = project.resolve()
    files: dict[str, Path] = {}
    seen_layouts = set() if _seen_layouts is None else _seen_layouts

    if "pages" in data:
        pages = data.get("pages")
        if not isinstance(pages, list) or not pages:
            raise ValueError("multi-page layout 'pages' must be a non-empty list")
        seen_ids: set[str] = set()
        for entry in pages:
            if not isinstance(entry, dict):
                raise ValueError("every page index entry must be an object")
            pid = entry.get("page_id") or entry.get("id")
            if not isinstance(pid, str) or not ID_PATTERN.fullmatch(pid) or pid in seen_ids:
                raise ValueError(f"invalid or duplicate page_id in index: {pid!r}")
            seen_ids.add(pid)
            lp = project_file(root, entry.get("layout_path"))
            if not lp.is_file():
                raise ValueError(f"missing page layout file: {entry.get('layout_path')!r}")
            if lp in seen_layouts:
                raise ValueError(f"cyclic layout_path reference: {entry.get('layout_path')!r}")
            seen_layouts.add(lp)
            rel_lp = lp.relative_to(root).as_posix()
            files[rel_lp] = lp
            if isinstance(entry.get("source"), str) and entry["source"].strip():
                src_path = resolve_v3_path(root, entry["source"], root, pid, must_exist=True)
                files[src_path.relative_to(root).as_posix()] = src_path
            sub_data = json.loads(lp.read_text(encoding="utf-8"))
            if not isinstance(sub_data, dict) or "layers" not in sub_data:
                raise ValueError(f"page layout {rel_lp!r} must be a single-page v3 layout with 'layers'")
            sub_files = validate_layout(
                root, sub_data, layout_dir=lp.parent, shared_dir=shared_dir, _seen_layouts=seen_layouts
            )
            files.update(sub_files)
        return files

    canvas = data.get("canvas")
    if not isinstance(canvas, dict) or not is_int(canvas.get("width")) or not is_int(canvas.get("height")) or canvas["width"] <= 0 or canvas["height"] <= 0:
        raise ValueError("canvas must have positive integer width and height")
    screen_id = data.get("screen_id")
    if screen_id is not None and (not isinstance(screen_id, str) or not ID_PATTERN.fullmatch(screen_id)):
        raise ValueError(f"invalid screen_id: {screen_id!r}")
    if isinstance(data.get("source"), str) and data["source"].strip():
        src_path = resolve_v3_path(root, data["source"], layout_dir, screen_id, must_exist=True)
        files[src_path.relative_to(root).as_posix()] = src_path

    layers = data.get("layers")
    if not isinstance(layers, list):
        raise ValueError("layout 'layers' must be a list")
    seen_layer_ids: set[str] = set()
    for idx, layer in enumerate(layers):
        if not isinstance(layer, dict):
            raise ValueError(f"layers[{idx}] must be an object")
        lid = layer.get("id")
        if not isinstance(lid, str) or not lid or lid in seen_layer_ids:
            raise ValueError(f"duplicate or invalid layer id: {lid!r}")
        seen_layer_ids.add(lid)
        if not is_int(layer.get("zIndex")):
            raise ValueError(f"layer {lid!r} requires integer zIndex")
        for coord in ("x", "y"):
            if not is_int(layer.get(coord)):
                raise ValueError(f"layer {lid!r} requires integer {coord}")
        for dim in ("width", "height"):
            if not is_int(layer.get(dim)) or layer[dim] <= 0:
                raise ValueError(f"layer {lid!r} requires positive integer {dim}")

        asset_path = resolve_v3_path(root, layer.get("file", ""), layout_dir, screen_id, must_exist=True)
        with Image.open(asset_path) as image:
            file_size = image.size
            image.verify()
        files[asset_path.relative_to(root).as_posix()] = asset_path

        if isinstance(layer.get("hires_file"), str) and layer["hires_file"].strip():
            hires_path = resolve_v3_path(root, layer["hires_file"], layout_dir, screen_id, must_exist=True)
            with Image.open(hires_path) as him:
                him.verify()
            files[hires_path.relative_to(root).as_posix()] = hires_path

        hires_size = resolve_layer_hires_size(root, layer, layout_dir, screen_id, shared_dir=shared_dir)
        shared_ref = layer.get("shared_ref")
        if isinstance(shared_ref, str) and shared_ref.strip():
            has_shared_source = (
                shared_dir is not None
                or (root / "contracts" / "asset-library.json").is_file()
                or (root / "asset-library.json").is_file()
                or (root / "assets" / "shared" / "layers").is_dir()
            )
            if has_shared_source and resolve_shared_ref_file(root, shared_ref, shared_dir=shared_dir) is None:
                raise ValueError(f"layer {lid!r}: shared_ref {shared_ref!r} not found in shared library or assets/shared/layers")
        _validate_slice_spec(layer.get("slice"), lid, file_size, hires_size)

    _validate_texts(data.get("texts"))
    return files


def image_fingerprint(files: dict[str, Path]) -> str:
    return digest({name: sha256_file(path) for name, path in sorted(files.items())})


def layout_snapshot(
    project: Path,
    data: dict[str, Any],
    *,
    layout_dir: Path | None = None,
    shared_dir: Path | None = None,
) -> tuple[str, str]:
    files = validate_layout(project, data, layout_dir=layout_dir, shared_dir=shared_dir)
    return digest(layout_content(data)), image_fingerprint(files)


def layout_confirmed(project: Path, data: dict[str, Any], layout_path: str = "layout.json") -> bool:
    approvals_path = project / "contracts" / "approvals.yaml"
    if not approvals_path.is_file():
        return False
    approvals = yaml.safe_load(approvals_path.read_text(encoding="utf-8"))
    if not isinstance(approvals, dict) or not isinstance(approvals.get("approvals", []), list):
        raise ValueError("approvals.yaml requires an approvals list")
    layout_dir = project_file(project, layout_path).parent
    layout_hash, images_hash = layout_snapshot(project, data, layout_dir=layout_dir)
    return any(
        isinstance(row, dict)
        and row.get("gate") == "delivery"
        and row.get("source", "user") == "user"
        and str(row.get("target") or "").strip()
        and isinstance(row.get("quote"), str)
        and row["quote"].strip()
        and row.get("recorded_at")
        and row.get("layout_path") == layout_path
        and row.get("layout_sha256") == layout_hash
        and row.get("images_sha256") == images_hash
        for row in approvals.get("approvals", [])
    )


def confirmed_layout(project: Path, layout_path: str = "layout.json") -> dict[str, Any]:
    path = project_file(project, layout_path)
    if not path.is_file():
        raise ValueError("layout is missing; finish layout generation first")
    data = json.loads(path.read_text(encoding="utf-8"))
    layout_hash, images_hash = layout_snapshot(project, data, layout_dir=path.parent)
    approvals_path = project / "contracts" / "approvals.yaml"
    if not approvals_path.is_file():
        raise ValueError("layout is not confirmed in contracts/approvals.yaml")
    approvals = yaml.safe_load(approvals_path.read_text(encoding="utf-8"))
    if not isinstance(approvals, dict) or not isinstance(approvals.get("approvals", []), list):
        raise ValueError("approvals.yaml requires an approvals list")
    matches = [
        row
        for row in approvals.get("approvals", [])
        if isinstance(row, dict)
        and row.get("gate") == "delivery"
        and row.get("source", "user") == "user"
        and str(row.get("target") or "").strip()
        and isinstance(row.get("quote"), str)
        and row["quote"].strip()
        and row.get("recorded_at")
        and row.get("layout_path") == layout_path
    ]
    if not matches:
        raise ValueError("layout is not confirmed in contracts/approvals.yaml")
    if any(row.get("layout_sha256") == layout_hash and row.get("images_sha256") == images_hash for row in matches):
        return layout_content(data)
    if any(row.get("layout_sha256") == layout_hash for row in matches):
        raise ValueError("images changed after delivery approval")
    raise ValueError("layout changed or not confirmed for current version")
