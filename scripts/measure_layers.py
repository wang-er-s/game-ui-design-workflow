#!/usr/bin/env python3
"""1-pixel-level UI element measurement CLI for Direct Layer Splitting SOP.

Subcommands:
  diff-bg         |orig - pure_bg| diff contour + centerline 1px edge scan
  diff-container  |roi - uniform_container_bg| diff + centerline 1px scan
  match-bg        Alpha-masked template match of a foreground prop on pure_bg
  check-symmetry  Validate width/height/pitch/margin symmetry of arrayed items
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def parse_roi(value: str, width: int, height: int) -> tuple[int, int, int, int]:
    parts = [p.strip() for p in value.split(",")]
    if len(parts) != 4:
        raise ValueError(f"invalid --roi {value!r}; expected x,y,w,h")
    x, y, w, h = (int(p) for p in parts)
    if w <= 0 or h <= 0:
        raise ValueError("ROI width and height must be positive")
    x0 = max(0, min(x, width - 1))
    y0 = max(0, min(y, height - 1))
    x1 = max(x0 + 1, min(x + w, width))
    y1 = max(y0 + 1, min(y + h, height))
    return x0, y0, x1 - x0, y1 - y0


def parse_hex_color(value: str) -> tuple[int, int, int]:
    match = HEX_COLOR_RE.fullmatch(value.strip())
    if not match:
        raise ValueError(f"invalid hex color {value!r}; expected #RRGGBB")
    raw = match.group(1)
    return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))


def _largest_significant_mask(binary: np.ndarray) -> np.ndarray:
    """Keep the main foreground connected component(s) and drop 1-2px noise specks."""
    h, w = binary.shape
    parents: list[int] = []
    areas: list[int] = []

    def find(x: int) -> int:
        while parents[x] != x:
            parents[x] = parents[parents[x]]
            x = parents[x]
        return x

    def union(a: int, b: int) -> int:
        ra, rb = find(a), find(b)
        if ra == rb:
            return ra
        if ra > rb:
            ra, rb = rb, ra
        parents[rb] = ra
        areas[ra] += areas[rb]
        return ra

    row_runs: list[list[tuple[int, int, int]]] = []
    prev_runs: list[tuple[int, int, int]] = []
    for y in range(h):
        row = binary[y]
        if not row.any():
            row_runs.append([])
            prev_runs = []
            continue
        padded = np.empty(w + 2, dtype=np.int8)
        padded[0] = 0
        padded[1 : w + 1] = row
        padded[w + 1] = 0
        diff = np.diff(padded)
        starts = np.nonzero(diff == 1)[0]
        ends = np.nonzero(diff == -1)[0]
        curr_runs: list[tuple[int, int, int]] = []
        p_idx = 0
        p_len = len(prev_runs)
        for s_np, e_np in zip(starts, ends):
            s, e = int(s_np), int(e_np)
            label = len(parents)
            parents.append(label)
            areas.append(e - s)
            while p_idx < p_len and prev_runs[p_idx][1] <= s:
                p_idx += 1
            scan = p_idx
            while scan < p_len and prev_runs[scan][0] < e:
                label = union(label, prev_runs[scan][2])
                scan += 1
            curr_runs.append((s, e, label))
        row_runs.append(curr_runs)
        prev_runs = curr_runs

    if not parents:
        return np.zeros_like(binary, dtype=bool)
    root_areas: dict[int, int] = {}
    for i in range(len(parents)):
        r = find(i)
        root_areas[r] = areas[r]
    max_area = max(root_areas.values())
    min_keep = max(4, int(max_area * 0.05))
    keep_roots = {r for r, a in root_areas.items() if a >= min_keep}

    out = np.zeros_like(binary, dtype=bool)
    for y, runs in enumerate(row_runs):
        for s, e, label in runs:
            if find(label) in keep_roots:
                out[y, s:e] = True
    return out


def _bbox_from_mask(mask: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(mask)
    if ys.size == 0:
        raise ValueError("no foreground pixels detected in ROI")
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    return x0, y0, x1 - x0 + 1, y1 - y0 + 1


def measure_diff_region(
    orig_roi: np.ndarray,
    ref_roi: np.ndarray,
    roi_origin: tuple[int, int],
    *,
    diff_thresh: int = 18,
    scan_lines: int = 5,
) -> dict[str, Any]:
    """Measure exact element bounds using |orig - ref| + centerline 1px edge scan.

    Distinguishes crisp solid outlines/bodies from soft outer drop shadows by
    combining high-diff solid thresholds with 1px spatial gradient jumps along
    central horizontal and vertical scanlines.
    """
    orig_f = orig_roi.astype(np.float32)
    ref_f = ref_roi.astype(np.float32)
    diff_map = np.max(np.abs(orig_f - ref_f), axis=2)

    raw_mask = _largest_significant_mask(diff_map > float(diff_thresh))
    rx, ry, rw, rh = _bbox_from_mask(raw_mask)

    # Directional 1px spatial gradient: assign the edge jump ONLY to the higher-diff
    # (foreground/inside) side so adjacent soft drop-shadow/background pixels are never dilated.
    gx = np.zeros_like(diff_map)
    gy = np.zeros_like(diff_map)
    if orig_f.shape[1] > 1:
        step_x = np.max(np.abs(orig_f[:, 1:, :] - orig_f[:, :-1, :]), axis=2)
        right_higher = diff_map[:, 1:] >= diff_map[:, :-1]
        left_higher = diff_map[:, :-1] >= diff_map[:, 1:]
        gx[:, 1:] = np.maximum(gx[:, 1:], np.where(right_higher, step_x, 0.0))
        gx[:, :-1] = np.maximum(gx[:, :-1], np.where(left_higher, step_x, 0.0))
    if orig_f.shape[0] > 1:
        step_y = np.max(np.abs(orig_f[1:, :, :] - orig_f[:-1, :, :]), axis=2)
        down_higher = diff_map[1:, :] >= diff_map[:-1, :]
        up_higher = diff_map[:-1, :] >= diff_map[1:, :]
        gy[1:, :] = np.maximum(gy[1:, :], np.where(down_higher, step_y, 0.0))
        gy[:-1, :] = np.maximum(gy[:-1, :], np.where(up_higher, step_y, 0.0))
    grad_map = np.maximum(gx, gy)

    fg_diffs = diff_map[raw_mask]
    p85 = float(np.percentile(fg_diffs, 85)) if fg_diffs.size else float(diff_thresh)
    solid_thresh = max(
        float(diff_thresh) + 4.0,
        min(96.0, max(float(diff_thresh) * 2.2, 42.0, p85 * 0.55)),
    )
    grad_thresh = max(24.0, solid_thresh * 0.85)

    # Solid foreground = clearly different from background OR crisp edge jump inside diff region.
    solid_mask = raw_mask & ((diff_map >= solid_thresh) | (grad_map >= grad_thresh))
    if not solid_mask.any():
        solid_mask = raw_mask
    else:
        solid_mask = _largest_significant_mask(solid_mask)

    sx, sy, sw, sh = _bbox_from_mask(solid_mask)

    # Centerline 1px scan across central horizontal & vertical lines for diagnostics & refinement.
    n_lines = max(1, int(scan_lines))
    cx_min = max(sx, sx + int(round(sw * 0.30)))
    cx_max = min(sx + sw - 1, sx + int(round(sw * 0.70)))
    cy_min = max(sy, sy + int(round(sh * 0.30)))
    cy_max = min(sy + sh - 1, sy + int(round(sh * 0.70)))

    h_ys = sorted({int(round(v)) for v in np.linspace(cy_min, cy_max, n_lines)})
    v_xs = sorted({int(round(v)) for v in np.linspace(cx_min, cx_max, n_lines)})

    left_hits: list[int] = []
    right_hits: list[int] = []
    for y in h_ys:
        xs_solid = np.nonzero(solid_mask[y, rx : rx + rw])[0]
        if xs_solid.size:
            left_hits.append(rx + int(xs_solid.min()))
            right_hits.append(rx + int(xs_solid.max()))

    top_hits: list[int] = []
    bottom_hits: list[int] = []
    for x in v_xs:
        ys_solid = np.nonzero(solid_mask[ry : ry + rh, x])[0]
        if ys_solid.size:
            top_hits.append(ry + int(ys_solid.min()))
            bottom_hits.append(ry + int(ys_solid.max()))

    ox, oy = roi_origin
    final_x = ox + sx
    final_y = oy + sy
    final_w = sw
    final_h = sh

    raw_full = [ox + rx, oy + ry, rw, rh]
    shadow_margin = {
        "left": sx - rx,
        "right": (rx + rw) - (sx + sw),
        "top": sy - ry,
        "bottom": (ry + rh) - (sy + sh),
    }

    return {
        "x": final_x,
        "y": final_y,
        "width": final_w,
        "height": final_h,
        "centerX": round(final_x + final_w / 2.0, 2),
        "centerY": round(final_y + final_h / 2.0, 2),
        "raw_diff_bbox": raw_full,
        "shadow_margin_px": shadow_margin,
        "thresholds": {
            "diff_thresh": diff_thresh,
            "solid_thresh": round(solid_thresh, 2),
            "grad_thresh": round(grad_thresh, 2),
        },
        "centerline_scan": {
            "horizontal_ys": [oy + y for y in h_ys],
            "left_edges": [ox + v for v in left_hits],
            "right_edges": [ox + v for v in right_hits],
            "vertical_xs": [ox + x for x in v_xs],
            "top_edges": [oy + v for v in top_hits],
            "bottom_edges": [oy + v for v in bottom_hits],
        },
    }


def cmd_diff_bg(args: argparse.Namespace) -> dict[str, Any]:
    bg_resized_from: list[int] | None = None
    with Image.open(args.orig) as orig_im, Image.open(args.bg) as bg_im:
        orig_rgb = orig_im.convert("RGB")
        bg_rgb = bg_im.convert("RGB")
        if orig_rgb.size != bg_rgb.size:
            orig_ratio = orig_rgb.width / orig_rgb.height
            bg_ratio = bg_rgb.width / bg_rgb.height
            if abs(orig_ratio - bg_ratio) / orig_ratio <= 0.02:
                bg_resized_from = [bg_rgb.width, bg_rgb.height]
                bg_rgb = bg_rgb.resize(orig_rgb.size, Image.Resampling.LANCZOS)
            else:
                raise ValueError(
                    f"image sizes differ with mismatched aspect ratio: orig={orig_rgb.size} vs bg={bg_rgb.size}"
                )
        w, h = orig_rgb.size
        rx, ry, rw, rh = parse_roi(args.roi, w, h)
        orig_roi = np.array(
            orig_rgb.crop((rx, ry, rx + rw, ry + rh)), dtype=np.uint8
        )
        bg_roi = np.array(
            bg_rgb.crop((rx, ry, rx + rw, ry + rh)), dtype=np.uint8
        )

    result = measure_diff_region(
        orig_roi,
        bg_roi,
        (rx, ry),
        diff_thresh=args.diff_thresh,
        scan_lines=args.scan_lines,
    )
    result["method"] = "diff-bg"
    result["roi"] = [rx, ry, rw, rh]
    if bg_resized_from is not None:
        result["bg_resized_from"] = bg_resized_from
    return result


def cmd_diff_container(args: argparse.Namespace) -> dict[str, Any]:
    with Image.open(args.orig) as orig_im:
        w, h = orig_im.size
        rx, ry, rw, rh = parse_roi(args.roi, w, h)
        orig_roi = np.array(
            orig_im.convert("RGB").crop((rx, ry, rx + rw, ry + rh)), dtype=np.uint8
        )

    if args.bg_color.strip().lower() == "auto":
        band = min(2, max(1, min(rw, rh) // 8))
        samples = np.concatenate(
            [
                orig_roi[:band, :, :].reshape(-1, 3),
                orig_roi[-band:, :, :].reshape(-1, 3),
                orig_roi[:, :band, :].reshape(-1, 3),
                orig_roi[:, -band:, :].reshape(-1, 3),
            ],
            axis=0,
        )
        med = np.median(samples, axis=0)
        bg_rgb = (int(round(med[0])), int(round(med[1])), int(round(med[2])))
    else:
        bg_rgb = parse_hex_color(args.bg_color)

    ref_roi = np.empty_like(orig_roi)
    ref_roi[:, :, 0] = bg_rgb[0]
    ref_roi[:, :, 1] = bg_rgb[1]
    ref_roi[:, :, 2] = bg_rgb[2]

    result = measure_diff_region(
        orig_roi,
        ref_roi,
        (rx, ry),
        diff_thresh=args.diff_thresh,
        scan_lines=args.scan_lines,
    )
    result["method"] = "diff-container"
    result["roi"] = [rx, ry, rw, rh]
    result["bg_color"] = "#{:02X}{:02X}{:02X}".format(*bg_rgb)
    return result


def _masked_mae(bg_patch: np.ndarray, tpl_rgb: np.ndarray, tpl_mask: np.ndarray) -> float:
    diff = np.abs(bg_patch.astype(np.float32) - tpl_rgb.astype(np.float32))
    return float(diff[tpl_mask].mean())


def cmd_match_bg(args: argparse.Namespace) -> dict[str, Any]:
    parts = [p.strip() for p in args.scale_range.split(",")]
    if len(parts) != 2:
        raise ValueError("--scale-range must be min,max (e.g. 0.5,1.5)")
    s_min, s_max = float(parts[0]), float(parts[1])
    if s_min <= 0 or s_max < s_min:
        raise ValueError("invalid --scale-range bounds")

    bg_resized_from: list[int] | None = None
    with Image.open(args.pure_bg) as bg_im, Image.open(args.layer) as layer_im:
        bg_rgb_im = bg_im.convert("RGB")
        if getattr(args, "orig", None) is not None:
            with Image.open(args.orig) as orig_im:
                orig_size = orig_im.size
            if bg_rgb_im.size != orig_size:
                orig_ratio = orig_size[0] / orig_size[1]
                bg_ratio = bg_rgb_im.width / bg_rgb_im.height
                if abs(orig_ratio - bg_ratio) / orig_ratio <= 0.02:
                    bg_resized_from = [bg_rgb_im.width, bg_rgb_im.height]
                    bg_rgb_im = bg_rgb_im.resize(orig_size, Image.Resampling.LANCZOS)
                else:
                    raise ValueError(
                        f"image sizes differ with mismatched aspect ratio: orig={orig_size} vs pure_bg={bg_rgb_im.size}"
                    )
        bw, bh = bg_rgb_im.size
        if args.roi:
            rx, ry, rw, rh = parse_roi(args.roi, bw, bh)
        else:
            rx, ry, rw, rh = 0, 0, bw, bh
        bg_roi_im = bg_rgb_im.crop((rx, ry, rx + rw, ry + rh))

        layer_rgba = layer_im.convert("RGBA")
        alpha_arr = np.array(layer_rgba.getchannel("A"), dtype=np.uint8)
        ys, xs = np.nonzero(alpha_arr > 16)
        if ys.size == 0:
            raise ValueError("layer image has no visible pixels")
        layer_tight = layer_rgba.crop(
            (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
        )
        lw, lh = layer_tight.size

    # Coarse search on downscaled canvas for speed.
    coarse_factor = 0.25 if max(rw, rh) >= 400 else 0.5
    c_bg = np.array(
        bg_roi_im.resize(
            (max(8, int(round(rw * coarse_factor))), max(8, int(round(rh * coarse_factor)))),
            Image.Resampling.BILINEAR,
        ),
        dtype=np.uint8,
    )
    ch, cw, _ = c_bg.shape

    scales = np.linspace(s_min, s_max, 19) if s_max > s_min else np.array([s_min])
    if s_min <= 1.0 <= s_max and not np.any(np.isclose(scales, 1.0)):
        scales = np.sort(np.append(scales, 1.0))
    candidates: list[tuple[float, float, int, int]] = []

    for scale in scales:
        tw = max(4, int(round(lw * scale * coarse_factor)))
        th = max(4, int(round(lh * scale * coarse_factor)))
        if tw > cw or th > ch:
            continue
        tpl = np.array(layer_tight.resize((tw, th), Image.Resampling.BILINEAR), dtype=np.uint8)
        tmask = tpl[:, :, 3] > 128
        if tmask.sum() < 8:
            continue
        trgb = tpl[:, :, :3]
        step = max(1, min(tw, th) // 16)
        best_local = (1e9, 0, 0)
        for y in range(0, ch - th + 1, step):
            for x in range(0, cw - tw + 1, step):
                mae = _masked_mae(c_bg[y : y + th, x : x + tw], trgb, tmask)
                if mae < best_local[0]:
                    best_local = (mae, x, y)
        candidates.append((best_local[0], float(scale), best_local[1], best_local[2]))

    if not candidates:
        raise ValueError("layer does not fit inside pure_bg ROI for the given --scale-range")

    candidates.sort(key=lambda item: item[0])
    top_candidates = candidates[:3]

    # Fine 1:1 refinement around top coarse hits.
    full_bg = np.array(bg_roi_im, dtype=np.uint8)
    best = (1e9, s_min, 0, 0, lw, lh)

    for _, c_scale, cx, cy in top_candidates:
        base_x = int(round(cx / coarse_factor))
        base_y = int(round(cy / coarse_factor))
        scale_step = max(0.01, (s_max - s_min) / 18.0) if s_max > s_min else 0.0
        fine_scales = (
            np.linspace(max(s_min, c_scale - scale_step), min(s_max, c_scale + scale_step), 5)
            if scale_step > 0
            else np.array([c_scale])
        )
        if max(s_min, c_scale - scale_step) <= 1.0 <= min(s_max, c_scale + scale_step) and not np.any(np.isclose(fine_scales, 1.0)):
            fine_scales = np.sort(np.append(fine_scales, 1.0))
        search_r = max(4, int(round(2.0 / coarse_factor)))
        fine_stride = 1 if search_r <= 8 else 2
        for scale in fine_scales:
            tw = max(2, int(round(lw * scale)))
            th = max(2, int(round(lh * scale)))
            if tw > rw or th > rh:
                continue
            tpl = np.array(layer_tight.resize((tw, th), Image.Resampling.LANCZOS), dtype=np.uint8)
            tmask = tpl[:, :, 3] > 128
            if tmask.sum() < 8:
                continue
            trgb = tpl[:, :, :3]
            x_lo = max(0, base_x - search_r)
            x_hi = min(rw - tw, base_x + search_r)
            y_lo = max(0, base_y - search_r)
            y_hi = min(rh - th, base_y + search_r)
            for y in range(y_lo, y_hi + 1, fine_stride):
                for x in range(x_lo, x_hi + 1, fine_stride):
                    mae = _masked_mae(full_bg[y : y + th, x : x + tw], trgb, tmask)
                    if mae < best[0]:
                        best = (mae, float(scale), x, y, tw, th)

    # Final 1px polish around the best match.
    _, b_scale, bx, by, bw_t, bh_t = best
    tpl = np.array(layer_tight.resize((bw_t, bh_t), Image.Resampling.LANCZOS), dtype=np.uint8)
    tmask = tpl[:, :, 3] > 128
    trgb = tpl[:, :, :3]
    for y in range(max(0, by - 2), min(rh - bh_t, by + 2) + 1):
        for x in range(max(0, bx - 2), min(rw - bw_t, bx + 2) + 1):
            mae = _masked_mae(full_bg[y : y + bh_t, x : x + bw_t], trgb, tmask)
            if mae < best[0]:
                best = (mae, b_scale, x, y, bw_t, bh_t)

    mae, b_scale, bx, by, bw_t, bh_t = best
    fx, fy = rx + bx, ry + by
    result = {
        "method": "match-bg",
        "x": fx,
        "y": fy,
        "width": bw_t,
        "height": bh_t,
        "centerX": round(fx + bw_t / 2.0, 2),
        "centerY": round(fy + bh_t / 2.0, 2),
        "scale": round(b_scale, 4),
        "mae": round(mae, 3),
        "score": round(max(0.0, 1.0 - mae / 255.0), 4),
    }
    if bg_resized_from is not None:
        result["bg_resized_from"] = bg_resized_from
    return result


def _extract_layout_items(data: dict[str, Any]) -> tuple[int, int, dict[str, dict[str, float]]]:
    """Read canvas (width, height) and {id: {x, y, width, height}} from SOP or v1/v2 layout.json."""
    items: dict[str, dict[str, float]] = {}
    if isinstance(data.get("canvas"), dict) and isinstance(data.get("layers"), list):
        canvas_w = int(data["canvas"]["width"])
        canvas_h = int(data["canvas"]["height"])
        for layer in data["layers"]:
            if isinstance(layer, dict) and isinstance(layer.get("id"), str):
                items[layer["id"]] = {
                    "x": float(layer["x"]),
                    "y": float(layer["y"]),
                    "width": float(layer["width"]),
                    "height": float(layer["height"]),
                }
        return canvas_w, canvas_h, items
    if isinstance(data.get("pages"), list) and data["pages"]:
        page = data["pages"][0]
        canvas_w = int(page["size"][0])
        canvas_h = int(page["size"][1])
        for node in page.get("nodes", []):
            if isinstance(node, dict) and isinstance(node.get("id"), str) and isinstance(node.get("bbox"), list):
                x, y, w, h = node["bbox"]
                items[node["id"]] = {
                    "x": float(x),
                    "y": float(y),
                    "width": float(w),
                    "height": float(h),
                }
        return canvas_w, canvas_h, items
    raise ValueError("unrecognized layout.json structure")


def cmd_check_symmetry(args: argparse.Namespace) -> tuple[dict[str, Any], bool]:
    data = json.loads(args.layout.read_text(encoding="utf-8"))
    canvas_w, canvas_h, items = _extract_layout_items(data)
    axis = getattr(args, "axis", "x")
    raw_groups = [g.strip() for g in args.groups.split(";") if g.strip()]
    if not raw_groups:
        raise ValueError("--groups must list at least one comma-separated group")

    max_delta = float(args.max_delta)
    reports: list[dict[str, Any]] = []
    all_passed = True

    for raw in raw_groups:
        ids = [item.strip() for item in raw.split(",") if item.strip()]
        if len(ids) < 2:
            raise ValueError(f"group {raw!r} needs at least 2 layer IDs")
        missing = [i for i in ids if i not in items]
        if missing:
            raise ValueError(f"unknown layer ID(s) in layout: {', '.join(missing)}")
        sort_key = "y" if axis == "y" else "x"
        entries = sorted(((i, items[i]) for i in ids), key=lambda pair: pair[1][sort_key])
        widths = [e["width"] for _, e in entries]
        heights = [e["height"] for _, e in entries]
        ys = [e["y"] for _, e in entries]
        xs = [e["x"] for _, e in entries]
        coords = ys if axis == "y" else xs
        cross = xs if axis == "y" else ys
        pitches = [coords[i + 1] - coords[i] for i in range(len(coords) - 1)]

        if axis == "y":
            start_margin = ys[0]
            end_margin = canvas_h - (ys[-1] + entries[-1][1]["height"])
            margin_keys = ("top_margin", "bottom_margin")
        else:
            start_margin = xs[0]
            end_margin = canvas_w - (xs[-1] + entries[-1][1]["width"])
            margin_keys = ("left_margin", "right_margin")
        width_delta = max(widths) - min(widths)
        height_delta = max(heights) - min(heights)
        cross_delta = max(cross) - min(cross)
        pitch_delta = (max(pitches) - min(pitches)) if len(pitches) >= 2 else 0.0
        margin_delta = abs(start_margin - end_margin)

        anomalies: list[str] = []
        if width_delta > max_delta:
            anomalies.append(f"width_delta={width_delta:.2f} > {max_delta}")
        if height_delta > max_delta:
            anomalies.append(f"height_delta={height_delta:.2f} > {max_delta}")
        cross_name = "x_delta" if axis == "y" else "y_delta"
        if cross_delta > max_delta:
            anomalies.append(f"{cross_name}={cross_delta:.2f} > {max_delta}")
        if pitch_delta > max_delta:
            anomalies.append(f"pitch_delta={pitch_delta:.2f} > {max_delta}")
        if not getattr(args, "ignore_margin_symmetry", False) and margin_delta > max_delta:
            anomalies.append(f"margin_delta={margin_delta:.2f} > {max_delta}")

        passed = not anomalies
        all_passed = all_passed and passed
        reports.append(
            {
                "axis": axis,
                "ids": [i for i, _ in entries],
                "widths": widths,
                "heights": heights,
                "pitches": pitches,
                margin_keys[0]: round(start_margin, 2),
                margin_keys[1]: round(end_margin, 2),
                "ignore_margin_symmetry": bool(getattr(args, "ignore_margin_symmetry", False)),
                "deltas": {
                    "width": round(width_delta, 2),
                    "height": round(height_delta, 2),
                    ("x" if axis == "y" else "y"): round(cross_delta, 2),
                    "pitch": round(pitch_delta, 2),
                    "margin": round(margin_delta, 2),
                },
                "max_delta": max_delta,
                "passed": passed,
                "anomalies": anomalies,
            }
        )

    return {"passed": all_passed, "axis": axis, "canvas_width": canvas_w, "canvas_height": canvas_h, "groups": reports}, all_passed


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_bg = sub.add_parser("diff-bg", help="Measure element over pure background.")
    p_bg.add_argument("--orig", type=Path, required=True)
    p_bg.add_argument("--bg", type=Path, required=True)
    p_bg.add_argument("--roi", required=True, help="x,y,w,h")
    p_bg.add_argument("--diff-thresh", type=int, default=18)
    p_bg.add_argument("--scan-lines", type=int, default=5)

    p_ct = sub.add_parser("diff-container", help="Measure child element inside uniform container.")
    p_ct.add_argument("--orig", type=Path, required=True)
    p_ct.add_argument("--roi", required=True, help="x,y,w,h")
    p_ct.add_argument("--bg-color", default="auto", help="auto or #RRGGBB")
    p_ct.add_argument("--diff-thresh", type=int, default=16)
    p_ct.add_argument("--scan-lines", type=int, default=5)

    p_mb = sub.add_parser("match-bg", help="Alpha-masked match of a prop layer onto pure_bg.")
    p_mb.add_argument("--pure-bg", type=Path, required=True)
    p_mb.add_argument("--orig", type=Path, default=None, help="Optional reference page image for aspect-matched pure_bg resizing")
    p_mb.add_argument("--layer", type=Path, required=True)
    p_mb.add_argument("--roi", default=None, help="Optional x,y,w,h search ROI")
    p_mb.add_argument("--scale-range", default="0.5,1.5", help="min,max scale")

    p_sym = sub.add_parser("check-symmetry", help="Check arrayed element symmetry in layout.json.")
    p_sym.add_argument("--layout", type=Path, required=True)
    p_sym.add_argument("--groups", required=True, help='Comma-separated IDs (";" between groups)')
    p_sym.add_argument("--axis", choices=["x", "y"], default="x", help="Layout axis for array check: x (horizontal row) or y (vertical stack)")
    p_sym.add_argument("--max-delta", type=float, default=2.0)
    p_sym.add_argument(
        "--ignore-margin-symmetry",
        action="store_true",
        help="Skip left/right canvas margin symmetry check (for non-mirrored repeating icons inside containers).",
    )

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "diff-bg":
            payload = cmd_diff_bg(args)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.command == "diff-container":
            payload = cmd_diff_container(args)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.command == "match-bg":
            payload = cmd_match_bg(args)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.command == "check-symmetry":
            payload, passed = cmd_check_symmetry(args)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0 if passed else 1
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
