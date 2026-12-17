#!/usr/bin/env python3
"""Infer and validate UI hierarchy (parent) and layout anchors on v3 layout.json."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from layout_utils import load_json, project_file, resolve_anchor

BG_NAME_TOKENS = ("bg_scene", "bg_full", "background", "backdrop", "dim_mask", "modal_mask", "mask_overlay")


def _rect_of(item: dict[str, Any]) -> tuple[float, float, float, float]:
    return (float(item["x"]), float(item["y"]), float(item["width"]), float(item["height"]))


def _overlap_ratio(child: tuple[float, float, float, float], parent: tuple[float, float, float, float], tol: float = 4.0) -> float:
    cx, cy, cw, ch = child
    px, py, pw, ph = parent
    area = cw * ch
    if area <= 0:
        return 0.0
    ix0 = max(cx, px - tol)
    iy0 = max(cy, py - tol)
    ix1 = min(cx + cw, px + pw + tol)
    iy1 = min(cy + ch, py + ph + tol)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    return ((ix1 - ix0) * (iy1 - iy0)) / area


def _is_fullscreen_bg(item: dict[str, Any], canvas_w: float, canvas_h: float) -> bool:
    area_ratio = (float(item["width"]) * float(item["height"])) / max(1.0, canvas_w * canvas_h)
    if area_ratio >= 0.88:
        return True
    lid = str(item.get("id", "")).lower()
    return area_ratio >= 0.78 and any(tok in lid for tok in BG_NAME_TOKENS)


def infer_anchor(
    rect: tuple[float, float, float, float],
    parent_rect: tuple[float, float, float, float],
    *,
    is_root_child: bool,
) -> str:
    """Infer a standard 9-point or stretch anchor preset relative to parent_rect."""
    x, y, w, h = rect
    px, py, pw, ph = parent_rect
    pw = max(1.0, pw)
    ph = max(1.0, ph)

    w_ratio = w / pw
    h_ratio = h / ph
    rel_left = (x - px) / pw
    rel_top = (y - py) / ph
    rel_bottom = ((y + h) - py) / ph
    rel_cx = ((x + w / 2.0) - px) / pw
    rel_cy = ((y + h / 2.0) - py) / ph

    if w_ratio >= 0.92 and h_ratio >= 0.92:
        return "stretch-full"
    if w_ratio >= 0.90 and h_ratio <= 0.25:
        if rel_top <= 0.08:
            return "stretch-top"
        if rel_bottom >= 0.92:
            return "stretch-bottom"
    if h_ratio >= 0.90 and w_ratio <= 0.25:
        if rel_left <= 0.08:
            return "stretch-left"
        if (rel_left + w_ratio) >= 0.92:
            return "stretch-right"

    if not is_root_child and abs(rel_cx - 0.5) <= 0.18 and abs(rel_cy - 0.5) <= 0.18:
        return "center"

    if is_root_child:
        v_band = "top" if rel_cy <= 0.22 else ("bottom" if rel_cy >= 0.78 else "middle")
        h_band = "left" if rel_cx <= 0.33 else ("right" if rel_cx >= 0.67 else "center")
    else:
        v_band = "top" if rel_cy <= 0.30 else ("bottom" if rel_cy >= 0.70 else "middle")
        h_band = "left" if rel_cx <= 0.30 else ("right" if rel_cx >= 0.70 else "center")

    if v_band == "middle" and h_band == "center":
        return "center"
    return f"{v_band}-{h_band}"


def infer_text_anchor(
    tx: dict[str, Any],
    parent_rect: tuple[float, float, float, float],
    *,
    is_root_child: bool,
) -> str:
    px, py, pw, ph = parent_rect
    pw = max(1.0, pw)
    ph = max(1.0, ph)
    cx = float(tx.get("centerX", tx.get("x", px + pw / 2.0)))
    cy = float(tx.get("centerY", tx.get("y", py + ph / 2.0)))
    rel_cx = (cx - px) / pw
    rel_cy = (cy - py) / ph

    if not is_root_child and abs(rel_cx - 0.5) <= 0.22 and abs(rel_cy - 0.5) <= 0.25:
        return "center"
    if is_root_child:
        v_band = "top" if rel_cy <= 0.22 else ("bottom" if rel_cy >= 0.78 else "middle")
        h_band = "left" if rel_cx <= 0.33 else ("right" if rel_cx >= 0.67 else "center")
    else:
        v_band = "top" if rel_cy <= 0.30 else ("bottom" if rel_cy >= 0.70 else "middle")
        h_band = "left" if rel_cx <= 0.30 else ("right" if rel_cx >= 0.70 else "center")
    return "center" if (v_band == "middle" and h_band == "center") else f"{v_band}-{h_band}"


def annotate_page_layout(data: dict[str, Any], *, overwrite: bool = False) -> dict[str, Any]:
    """Populate missing parent and anchor fields on groups[], layers[], and texts[] in-place."""
    canvas_w = float(data["canvas"]["width"])
    canvas_h = float(data["canvas"]["height"])
    canvas_rect = (0.0, 0.0, canvas_w, canvas_h)

    groups: list[dict[str, Any]] = data.get("groups") or []
    layers: list[dict[str, Any]] = data.get("layers") or []
    texts: list[dict[str, Any]] = data.get("texts") or []

    # Indexed draw order for layers + groups so only earlier/lower-z containers become parents.
    containers: list[tuple[int, int, str, dict[str, Any], tuple[float, float, float, float], bool]] = []
    node_rects: dict[str, tuple[float, float, float, float]] = {}

    for idx, grp in enumerate(groups):
        rect = _rect_of(grp)
        gid = grp["id"]
        node_rects[gid] = rect
        z = int(grp.get("zIndex", -1))
        containers.append((z, idx, gid, grp, rect, False))

    for idx, layer in enumerate(layers):
        rect = _rect_of(layer)
        lid = layer["id"]
        node_rects[lid] = rect
        z = int(layer.get("zIndex", 0))
        containers.append((z, len(groups) + idx, lid, layer, rect, _is_fullscreen_bg(layer, canvas_w, canvas_h)))

    containers.sort(key=lambda row: (row[0], row[1]))
    order_rank = {row[2]: i for i, row in enumerate(containers)}

    def _would_cycle(nid: str, cand: str) -> bool:
        cur: str | None = cand
        while cur is not None:
            if cur == nid:
                return True
            cur = parent_of.get(cur)
        return False

    parent_of: dict[str, str | None] = {}
    for _, _, nid, node, _, _ in containers:
        if not overwrite and "parent" in node:
            parent_of[nid] = node["parent"]

    # 1. Resolve parent for groups & layers
    for z, _, nid, node, rect, is_bg in containers:
        if overwrite or "parent" not in node:
            if is_bg:
                node["parent"] = None
            else:
                area = rect[2] * rect[3]
                best_parent: str | None = None
                best_area = float("inf")
                for pz, _, pid, _, prect, pis_bg in containers:
                    if pid == nid or pis_bg:
                        continue
                    if pz > z or (pz == z and order_rank[pid] >= order_rank[nid]):
                        continue
                    parea = prect[2] * prect[3]
                    if parea <= area * 1.05:
                        continue
                    if _overlap_ratio(rect, prect, tol=4.0) >= 0.82 and not _would_cycle(nid, pid):
                        if parea < best_area:
                            best_area = parea
                            best_parent = pid
                node["parent"] = best_parent
            parent_of[nid] = node["parent"]

    # 2. Resolve anchor for groups & layers relative to assigned parent
    for _, _, nid, node, rect, _ in containers:
        pid = node.get("parent")
        prect = node_rects[pid] if pid and pid in node_rects else canvas_rect
        if overwrite or not node.get("anchor"):
            node["anchor"] = infer_anchor(rect, prect, is_root_child=(pid is None))
        else:
            resolve_anchor(node["anchor"])

    # 3. Resolve parent & anchor for texts[]
    for idx, tx in enumerate(texts):
        if "id" not in tx or not tx["id"]:
            tx["id"] = f"txt_{idx + 1:02d}"
        tz = int(tx["zIndex"]) if tx.get("zIndex") is not None else 10**6
        cx = float(tx.get("centerX", tx.get("x", canvas_w / 2.0)))
        cy = float(tx.get("centerY", tx.get("y", canvas_h / 2.0)))

        if overwrite or "parent" not in tx:
            best_parent = None
            best_area = float("inf")
            for pz, _, pid, _, prect, pis_bg in containers:
                if pis_bg or pz > tz:
                    continue
                px, py, pw, ph = prect
                if (px - 8.0) <= cx <= (px + pw + 8.0) and (py - 8.0) <= cy <= (py + ph + 8.0):
                    parea = pw * ph
                    if parea < best_area:
                        best_area = parea
                        best_parent = pid
            tx["parent"] = best_parent

        pid = tx.get("parent")
        prect = node_rects[pid] if pid and pid in node_rects else canvas_rect
        if overwrite or not tx.get("anchor"):
            tx["anchor"] = infer_text_anchor(tx, prect, is_root_child=(pid is None))
        else:
            resolve_anchor(tx["anchor"])

    return data


def format_tree(data: dict[str, Any]) -> str:
    """Format an ASCII directory tree showing parent-child nesting, kind, zIndex, and anchor."""
    screen = data.get("screen_id") or "root"
    canvas = data.get("canvas") or {}
    lines = [f"{screen} ({canvas.get('width', '?')}x{canvas.get('height', '?')})"]

    children: dict[str | None, list[tuple[int, int, str, str]]] = {}
    order = 0

    for grp in data.get("groups") or []:
        anc = grp.get("anchor")
        anc_str = anc.get("preset", "custom") if isinstance(anc, dict) else (anc or "center")
        children.setdefault(grp.get("parent"), []).append(
            (int(grp.get("zIndex", -1)), order, grp["id"], f"[group] {grp['id']}  anchor={anc_str}")
        )
        order += 1

    for layer in data.get("layers") or []:
        anc = layer.get("anchor")
        anc_str = anc.get("preset", "custom") if isinstance(anc, dict) else (anc or "center")
        children.setdefault(layer.get("parent"), []).append(
            (int(layer.get("zIndex", 0)), order, layer["id"], f"[img z{layer.get('zIndex', 0)}] {layer['id']}  anchor={anc_str}")
        )
        order += 1

    for idx, tx in enumerate(data.get("texts") or []):
        anc = tx.get("anchor")
        anc_str = anc.get("preset", "custom") if isinstance(anc, dict) else (anc or "center")
        tid = tx.get("id") or f"txt_{idx + 1:02d}"
        tz = int(tx["zIndex"]) if tx.get("zIndex") is not None else 9000
        preview = str(tx.get("text", "")).replace("\n", " ")[:18]
        children.setdefault(tx.get("parent"), []).append(
            (tz, order, tid, f"[txt z{tz}] {tid} \"{preview}\"  anchor={anc_str}")
        )
        order += 1

    def walk(parent_id: str | None, prefix: str) -> None:
        items = sorted(children.get(parent_id, []), key=lambda r: (r[0], r[1]))
        for i, (_, _, nid, label) in enumerate(items):
            last = i == len(items) - 1
            branch = "└── " if last else "├── "
            lines.append(f"{prefix}{branch}{label}")
            if nid in children:
                walk(nid, prefix + ("    " if last else "│   "))

    walk(None, "")
    return "\n".join(lines)


def build_ui_tree(
    layout_path: Path,
    *,
    project: Path | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
) -> list[tuple[Path, dict[str, Any]]]:
    """Annotate single-page or multi-page v3 layout.json with hierarchy parent + anchor fields."""
    resolved = layout_path.resolve()
    data = load_json(resolved)
    if data.get("schema_version") != 3:
        raise ValueError(f"build_ui_tree requires layout schema_version 3: {resolved}")

    results: list[tuple[Path, dict[str, Any]]] = []
    if "pages" in data and "layers" not in data:
        root = project.resolve() if project else resolved.parent
        for entry in data["pages"]:
            sub_path = project_file(root, entry["layout_path"])
            sub_data = load_json(sub_path)
            annotate_page_layout(sub_data, overwrite=overwrite)
            if not dry_run:
                sub_path.write_text(json.dumps(sub_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            results.append((sub_path, sub_data))
        return results

    annotate_page_layout(data, overwrite=overwrite)
    if not dry_run:
        resolved.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    results.append((resolved, data))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", type=Path, help="Path to single-page or multi-page v3 layout.json")
    parser.add_argument("--project", type=Path, help="Project root for multi-page layout.json (default: layout parent)")
    parser.add_argument("--overwrite", action="store_true", help="Re-infer parent and anchor even if already set")
    parser.add_argument("--dry-run", action="store_true", help="Do not write changes back to disk")
    parser.add_argument("--print-tree", action="store_true", help="Print ASCII directory tree with anchors")
    args = parser.parse_args()

    try:
        updated = build_ui_tree(args.layout, project=args.project, overwrite=args.overwrite, dry_run=args.dry_run)
    except (OSError, ValueError, json.JSONDecodeError) as err:
        print(f"ERROR: {err}")
        return 2

    for path, page_data in updated:
        n_layers = len(page_data.get("layers") or [])
        n_nested = sum(1 for l in (page_data.get("layers") or []) if l.get("parent"))
        n_texts = len(page_data.get("texts") or [])
        n_texts_nested = sum(1 for t in (page_data.get("texts") or []) if t.get("parent"))
        print(
            f"{'[DRY-RUN] ' if args.dry_run else ''}Annotated {path.name} ({page_data.get('screen_id') or path.parent.name}): "
            f"layers={n_layers} ({n_nested} nested), texts={n_texts} ({n_texts_nested} nested)"
        )
        if args.print_tree:
            print(format_tree(page_data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
