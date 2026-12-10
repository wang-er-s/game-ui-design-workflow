#!/usr/bin/env python3
"""Chroma-key matte extraction, edge alpha unmixing/despill, and pad=0 tight crop.

Implements Step 3 of the Direct Layer Splitting SOP using only Pillow, NumPy,
and Python stdlib:
1. Border-connected flood-fill (protects internal foreground colors like pink).
2. Strict internal-hole flood-fill (clears enclosed background holes).
3. 1-3px edge alpha unmixing + key-color despill.
4. Strict pad=0 tight crop (alpha > alpha_threshold), plus optional
   --split-side-by-side N for horizontally packed small icons.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from layout_utils import parse_hex_color

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def sample_border_color(rgb: np.ndarray) -> tuple[int, int, int]:
    """Estimate background color from the four corners and border strips."""
    h, w, _ = rgb.shape
    border = np.concatenate(
        [
            rgb[0, :, :],
            rgb[h - 1, :, :],
            rgb[:, 0, :],
            rgb[:, w - 1, :],
        ],
        axis=0,
    )
    med = np.median(border, axis=0)
    return (int(round(med[0])), int(round(med[1])), int(round(med[2])))


def has_native_alpha(rgba: np.ndarray, alpha_threshold: int = 16) -> bool:
    """Return True if the image already has transparent border pixels."""
    alpha = rgba[:, :, 3]
    border = np.concatenate(
        [alpha[0, :], alpha[-1, :], alpha[:, 0], alpha[:, -1]]
    )
    return bool((border <= alpha_threshold).mean() >= 0.25)


def _dilate3x3(mask: np.ndarray) -> np.ndarray:
    """Fast 8-neighbor binary dilation in pure NumPy."""
    padded = np.pad(mask, 1, mode="constant", constant_values=False)
    out = np.zeros_like(mask, dtype=bool)
    for dy in range(3):
        for dx in range(3):
            out |= padded[dy : dy + mask.shape[0], dx : dx + mask.shape[1]]
    return out


def _connected_bg_flood_fill(
    candidate: np.ndarray, strict_hole_seeds: np.ndarray
) -> tuple[np.ndarray, int]:
    """Find 4-connected components of candidate touching border or strict hole seeds.

    Uses row-run Union-Find so 1080x1920 images finish in tens of milliseconds
    without OpenCV or SciPy.
    """
    h, w = candidate.shape
    parents: list[int] = []
    touches_border: list[bool] = []
    touches_hole_seed: list[bool] = []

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
        touches_border[ra] = touches_border[ra] or touches_border[rb]
        touches_hole_seed[ra] = touches_hole_seed[ra] or touches_hole_seed[rb]
        return ra

    row_runs: list[list[tuple[int, int, int]]] = []
    prev_runs: list[tuple[int, int, int]] = []

    for y in range(h):
        row = candidate[y]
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

        seed_row = strict_hole_seeds[y]
        curr_runs: list[tuple[int, int, int]] = []
        p_idx = 0
        p_len = len(prev_runs)

        for s_np, e_np in zip(starts, ends):
            s = int(s_np)
            e = int(e_np)
            label = len(parents)
            parents.append(label)
            is_border = y == 0 or y == h - 1 or s == 0 or e == w
            has_seed = bool(seed_row[s:e].any())
            touches_border.append(is_border)
            touches_hole_seed.append(has_seed)

            while p_idx < p_len and prev_runs[p_idx][1] <= s:
                p_idx += 1
            scan = p_idx
            while scan < p_len and prev_runs[scan][0] < e:
                label = union(label, prev_runs[scan][2])
                scan += 1
            curr_runs.append((s, e, label))

        row_runs.append(curr_runs)
        prev_runs = curr_runs

    keep_roots: set[int] = set()
    hole_roots: set[int] = set()
    for idx in range(len(parents)):
        root = find(idx)
        if touches_border[root]:
            keep_roots.add(root)
        elif touches_hole_seed[root]:
            keep_roots.add(root)
            hole_roots.add(root)

    bg_mask = np.zeros((h, w), dtype=bool)
    for y, runs in enumerate(row_runs):
        for s, e, label in runs:
            if find(label) in keep_roots:
                bg_mask[y, s:e] = True

    return bg_mask, len(hole_roots)


def _key_masks(
    rgb: np.ndarray, key_color: tuple[int, int, int], tolerance: int
) -> tuple[np.ndarray, np.ndarray, str]:
    """Build (candidate_mask, strict_hole_seed_mask, key_family)."""
    r = rgb[:, :, 0].astype(np.float32)
    g = rgb[:, :, 1].astype(np.float32)
    b = rgb[:, :, 2].astype(np.float32)
    kr, kg, kb = (float(c) for c in key_color)
    edist = np.sqrt(((r - kr) ** 2 + (g - kg) ** 2 + (b - kb) ** 2) / 3.0)
    max_abs = np.maximum(np.maximum(np.abs(r - kr), np.abs(g - kg)), np.abs(b - kb))

    if kr >= 200 and kb >= 200 and kg <= 55:
        family = "magenta"
        rb_min = np.minimum(r, b)
        rb_diff = np.abs(r - b)
        candidate = (edist <= max(20.0, tolerance * 1.15)) | (
            (r > 135.0)
            & (b > 135.0)
            & ((rb_min - g) > max(35.0, float(tolerance)))
            & (rb_diff < 85.0)
        )
        strict_hole = (
            (r > 180.0)
            & (b > 180.0)
            & ((rb_min - g) > 125.0)
            & (rb_diff < 55.0)
        )
    elif kg >= 200 and kr <= 55 and kb <= 55:
        family = "green"
        rb_max = np.maximum(r, b)
        candidate = (edist <= max(20.0, tolerance * 1.15)) | (
            (g > 135.0) & ((g - rb_max) > max(35.0, float(tolerance)))
        )
        strict_hole = (g > 180.0) & ((g - rb_max) > 125.0) & (np.abs(r - b) < 55.0)
    elif kb >= 200 and kr <= 55 and kg <= 55:
        family = "blue"
        rg_max = np.maximum(r, g)
        candidate = (edist <= max(20.0, tolerance * 1.15)) | (
            (b > 135.0) & ((b - rg_max) > max(35.0, float(tolerance)))
        )
        strict_hole = (b > 180.0) & ((b - rg_max) > 125.0) & (np.abs(r - g) < 55.0)
    else:
        family = "generic"
        candidate = (edist <= float(tolerance)) & (max_abs <= float(tolerance) * 1.45)
        strict_hole = (edist <= max(14.0, float(tolerance) * 0.35)) & (
            max_abs <= max(20.0, float(tolerance) * 0.45)
        )
    return candidate, strict_hole, family


def _min_valid_alpha_batch(pix: np.ndarray, k: np.ndarray) -> np.ndarray:
    """Exact lower bound on alpha so F = (C - (1-a)K)/a stays in [0, 255]."""
    a_min = np.zeros(pix.shape[0], dtype=np.float32)
    for c in range(3):
        kc = float(k[c])
        pc = pix[:, c]
        below = np.where(kc > 0.0, (kc - pc) / max(kc, 1.0), 0.0)
        above = np.where(kc < 255.0, (pc - kc) / max(255.0 - kc, 1.0), 0.0)
        req = np.where(pc < kc, below, above)
        a_min = np.maximum(a_min, req)
    return np.clip(a_min, 0.0, 1.0)


def _propagate_clean_foreground(
    rgb_f: np.ndarray, clean_mask: np.ndarray, fg_mask: np.ndarray, max_iterations: int
) -> tuple[np.ndarray, np.ndarray]:
    """Propagate clean interior RGB outward across connected foreground until convergence."""
    h, w, _ = rgb_f.shape
    ref_rgb = rgb_f.copy()
    known = clean_mask.copy()
    if not known.any():
        return ref_rgb, known
    for _ in range(max(1, max_iterations)):
        missing = fg_mask & ~known
        if not missing.any():
            break
        sum_rgb = np.zeros_like(ref_rgb)
        cnt = np.zeros((h, w), dtype=np.float32)
        p_rgb = np.pad(ref_rgb * known[:, :, None], ((1, 1), (1, 1), (0, 0)), mode="constant")
        p_cnt = np.pad(known.astype(np.float32), ((1, 1), (1, 1)), mode="constant")
        for dy in range(3):
            for dx in range(3):
                if dy == 1 and dx == 1:
                    continue
                sum_rgb += p_rgb[dy : dy + h, dx : dx + w]
                cnt += p_cnt[dy : dy + h, dx : dx + w]
        fill = missing & (cnt > 0.0)
        if not fill.any():
            break
        ref_rgb[fill] = sum_rgb[fill] / cnt[fill, None]
        known |= fill
    return ref_rgb, known


def _color_unmix_and_despill(
    rgb: np.ndarray,
    bg_mask: np.ndarray,
    key_color: tuple[int, int, int],
    key_family: str,
    unmix_radius: int,
    despill_strength: float,
) -> np.ndarray:
    """Apply 1-3px inward clean-foreground decontamination and key-spill removal."""
    h, w, _ = rgb.shape
    out_rgb = rgb.astype(np.float32).copy()
    alpha = np.where(bg_mask, 0.0, 1.0).astype(np.float32)

    radius = max(0, min(3, int(unmix_radius)))
    rings: list[np.ndarray] = []
    prev = bg_mask
    for _ in range(max(radius, 1) + 1):
        nxt = _dilate3x3(prev)
        rings.append(nxt & ~prev)
        prev = nxt

    k = np.array(key_color, dtype=np.float32)
    fg_mask = ~bg_mask
    a_lb_all = _min_valid_alpha_batch(out_rgb.reshape(-1, 3), k).reshape(h, w)
    # Seed interior >=2px from background regardless of hue, plus high-purity ring 1 outlines.
    ring1 = rings[1] if len(rings) > 1 else np.zeros_like(fg_mask)
    clean_mask = (fg_mask & (~rings[0]) & (~ring1)) | (ring1 & (a_lb_all >= 0.85))
    ref_rgb, has_ref_mask = _propagate_clean_foreground(
        out_rgb, clean_mask, fg_mask, max(64, max(radius, 1) + 4)
    )

    strength = float(np.clip(despill_strength, 0.0, 1.0))

    # Ring 0 (outermost 1px touching bg) and optional Ring 1 color decontamination.
    unmix_rings = rings[: max(1, min(radius, 2))] if radius > 0 else []
    for ring_idx, ring in enumerate(unmix_rings):
        ys, xs = np.nonzero(ring)
        if ys.size == 0:
            continue
        pix = out_rgb[ys, xs]
        fref = ref_rgb[ys, xs]
        has_ref = has_ref_mask[ys, xs]
        a_lb = a_lb_all[ys, xs]
        v = fref - k[None, :]
        norm2 = np.sum(v * v, axis=1)
        alpha_proj = np.clip(
            np.sum((pix - k[None, :]) * v, axis=1) / np.maximum(norm2, 1.0),
            0.0,
            1.0,
        )
        proj_rgb = k[None, :] + alpha_proj[:, None] * v
        orth_dist = np.sqrt(np.mean((pix - proj_rgb) ** 2, axis=1))
        collinear = has_ref & (norm2 >= 625.0) & (orth_dist <= 45.0)

        a_est = np.maximum(alpha_proj, a_lb)
        if ring_idx == 0:
            col_hit = collinear & (a_est < 0.94)
            if col_hit.any():
                c_ys, c_xs = ys[col_hit], xs[col_hit]
                ca = a_est[col_hit]
                cpix = pix[col_hit]
                cfref = fref[col_hit]
                out_alpha = np.where(ca < 0.06, 0.0, ca)
                blend = np.where(
                    ca < 0.85,
                    1.0,
                    np.clip(strength * (1.0 - ca) + 0.5 * strength, 0.0, 1.0),
                )
                out_rgb[c_ys, c_xs] = cpix * (1.0 - blend[:, None]) + cfref * blend[:, None]
                alpha[c_ys, c_xs] = out_alpha

            # Conservative fallback when no clean interior ref reaches thin strokes or off-axis pixels.
            fb_hit = (~collinear) & (a_lb < 0.85)
            if fb_hit.any():
                f_ys, f_xs = ys[fb_hit], xs[fb_hit]
                ba = np.clip(a_lb[fb_hit] / 0.85, 0.0, 1.0)
                safe_a = np.maximum(ba, 0.05)[:, None]
                unmixed = np.clip((pix[fb_hit] - (1.0 - ba[:, None]) * k[None, :]) / safe_a, 0.0, 255.0)
                if strength > 0.0:
                    if key_family == "magenta":
                        spill = np.maximum(0.0, np.minimum(unmixed[:, 0], unmixed[:, 2]) - unmixed[:, 1])
                        unmixed[:, 0] = np.clip(unmixed[:, 0] - 0.5 * strength * spill, 0.0, 255.0)
                        unmixed[:, 2] = np.clip(unmixed[:, 2] - 0.5 * strength * spill, 0.0, 255.0)
                    elif key_family == "green":
                        spill = np.maximum(0.0, unmixed[:, 1] - np.maximum(unmixed[:, 0], unmixed[:, 2]))
                        unmixed[:, 1] = np.clip(unmixed[:, 1] - 0.5 * strength * spill, 0.0, 255.0)
                    elif key_family == "blue":
                        spill = np.maximum(0.0, unmixed[:, 2] - np.maximum(unmixed[:, 0], unmixed[:, 1]))
                        unmixed[:, 2] = np.clip(unmixed[:, 2] - 0.5 * strength * spill, 0.0, 255.0)
                    elif key_family == "red":
                        spill = np.maximum(0.0, unmixed[:, 0] - np.maximum(unmixed[:, 1], unmixed[:, 2]))
                        unmixed[:, 0] = np.clip(unmixed[:, 0] - 0.5 * strength * spill, 0.0, 255.0)
                out_rgb[f_ys, f_xs] = unmixed
                alpha[f_ys, f_xs] = ba
        else:
            col_soft = collinear & (a_est < 0.72)
            if col_soft.any():
                s_ys, s_xs = ys[col_soft], xs[col_soft]
                sa = np.clip(a_est[col_soft], 0.06, 1.0)
                out_rgb[s_ys, s_xs] = fref[col_soft]
                alpha[s_ys, s_xs] = sa

            fb_soft = (~collinear) & (a_lb < 0.55)
            if fb_soft.any():
                f_ys, f_xs = ys[fb_soft], xs[fb_soft]
                ba = np.clip(a_lb[fb_soft] / 0.55, 0.0, 1.0)
                safe_a = np.maximum(ba, 0.05)[:, None]
                out_rgb[f_ys, f_xs] = np.clip(
                    (pix[fb_soft] - (1.0 - ba[:, None]) * k[None, :]) / safe_a, 0.0, 255.0
                )
                alpha[f_ys, f_xs] = ba

    # Projection-based spill removal along (K - F_ref) across rings 0..radius (skipped if radius == 0).
    if strength > 0.0 and radius > 0:
        weights = [1.0, 0.75, 0.45, 0.25]
        for ring_idx, ring in enumerate(rings[: radius + 1]):
            ys, xs = np.nonzero(ring)
            if ys.size == 0:
                continue
            w_ring = strength * weights[min(ring_idx, len(weights) - 1)]
            pix = out_rgb[ys, xs]
            fref = ref_rgb[ys, xs]
            has_ref = has_ref_mask[ys, xs]
            kv = k[None, :] - fref
            norm2 = np.sum(kv * kv, axis=1)
            proj_rgb = fref + np.clip(
                np.sum((pix - fref) * kv, axis=1) / np.maximum(norm2, 1.0), 0.0, 1.0
            )[:, None] * kv
            orth_dist = np.sqrt(np.mean((pix - proj_rgb) ** 2, axis=1))
            spill = np.clip(
                np.sum((pix - fref) * kv, axis=1) / np.maximum(norm2, 1.0),
                0.0,
                1.0,
            )
            hit = has_ref & (norm2 >= 625.0) & (orth_dist <= 45.0) & (spill > 0.02)
            if hit.any():
                pix[hit] = np.clip(pix[hit] - (w_ring * spill[hit])[:, None] * kv[hit], 0.0, 255.0)
            # Gentle fallback despill for <=2px disconnected thin strokes with no clean interior seed.
            fb_mask = ~has_ref
            if fb_mask.any():
                r_ch, g_ch, b_ch = pix[fb_mask, 0], pix[fb_mask, 1], pix[fb_mask, 2]
                if key_family == "magenta":
                    ex = np.maximum(0.0, np.minimum(r_ch, b_ch) - g_ch)
                    sub = ex > 0.0
                    if sub.any():
                        idx_fb = np.nonzero(fb_mask)[0][sub]
                        sh = ex[sub] * (w_ring * 0.65)
                        pix[idx_fb, 0] = np.clip(pix[idx_fb, 0] - sh, 0.0, 255.0)
                        pix[idx_fb, 2] = np.clip(pix[idx_fb, 2] - sh, 0.0, 255.0)
                elif key_family == "green":
                    ex = np.maximum(0.0, g_ch - np.maximum(r_ch, b_ch))
                    sub = ex > 0.0
                    if sub.any():
                        idx_fb = np.nonzero(fb_mask)[0][sub]
                        pix[idx_fb, 1] = np.clip(pix[idx_fb, 1] - ex[sub] * (w_ring * 0.65), 0.0, 255.0)
                elif key_family == "blue":
                    ex = np.maximum(0.0, b_ch - np.maximum(r_ch, g_ch))
                    sub = ex > 0.0
                    if sub.any():
                        idx_fb = np.nonzero(fb_mask)[0][sub]
                        pix[idx_fb, 2] = np.clip(pix[idx_fb, 2] - ex[sub] * (w_ring * 0.65), 0.0, 255.0)
            out_rgb[ys, xs] = pix

    # Zero RGB on fully transparent pixels for clean PNG compression.
    alpha_u8 = np.clip(np.round(alpha * 255.0), 0, 255).astype(np.uint8)
    out_rgb[alpha_u8 == 0] = 0.0
    rgba_out = np.empty((h, w, 4), dtype=np.uint8)
    rgba_out[:, :, :3] = np.clip(np.round(out_rgb), 0, 255).astype(np.uint8)
    rgba_out[:, :, 3] = alpha_u8
    return rgba_out


def _remove_tiny_specks(
    rgba: np.ndarray, alpha_threshold: int, min_component_area: int
) -> tuple[np.ndarray, int]:
    """Drop tiny isolated foreground specks while keeping multi-part icon strokes."""
    if min_component_area <= 0:
        return rgba, 0
    fg = rgba[:, :, 3] > alpha_threshold
    h, w = fg.shape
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
        row = fg[y]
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
            # 8-connected check keeps thin diagonal strokes unified.
            while p_idx < p_len and prev_runs[p_idx][1] < s:
                p_idx += 1
            scan = p_idx
            while scan < p_len and prev_runs[scan][0] <= e:
                label = union(label, prev_runs[scan][2])
                scan += 1
            curr_runs.append((s, e, label))
        row_runs.append(curr_runs)
        prev_runs = curr_runs

    if not parents:
        return rgba, 0
    root_areas = {find(idx): areas[find(idx)] for idx in range(len(parents))}
    largest_area = max(root_areas.values())
    drop_roots = {
        root for root, area in root_areas.items()
        if area < min_component_area and area < largest_area * 0.05
    }
    if not drop_roots:
        return rgba, 0

    drop_mask = np.zeros((h, w), dtype=bool)
    for y, runs in enumerate(row_runs):
        for s, e, label in runs:
            if find(label) in drop_roots:
                drop_mask[y, s:e] = True
    cleaned = rgba.copy()
    cleaned[drop_mask] = 0
    return cleaned, len(drop_roots)


def tight_crop_rgba(
    rgba: np.ndarray, alpha_threshold: int = 16, pad: int = 0
) -> tuple[np.ndarray, list[int]]:
    """Crop RGBA strictly to visible pixels (alpha > alpha_threshold) with pad (default 0)."""
    h, w, _ = rgba.shape
    ys, xs = np.nonzero(rgba[:, :, 3] > alpha_threshold)
    if ys.size == 0:
        raise ValueError("no visible pixels remained after matte extraction")
    x0 = max(0, int(xs.min()) - pad)
    y0 = max(0, int(ys.min()) - pad)
    x1 = min(w, int(xs.max()) + 1 + pad)
    y1 = min(h, int(ys.max()) + 1 + pad)
    return rgba[y0:y1, x0:x1].copy(), [x0, y0, x1 - x0, y1 - y0]


def split_side_by_side_slices(
    rgba: np.ndarray, count: int, alpha_threshold: int = 16
) -> list[tuple[np.ndarray, int]]:
    """Split horizontally packed elements into `count` left-to-right slices."""
    if count < 2:
        raise ValueError("--split-side-by-side must be >= 2")
    w = rgba.shape[1]
    col_fg = (rgba[:, :, 3] > alpha_threshold).any(axis=0)
    if not col_fg.any():
        raise ValueError("no visible pixels to split")

    # Find foreground column spans and gaps between them.
    padded = np.empty(w + 2, dtype=np.int8)
    padded[0] = 0
    padded[1 : w + 1] = col_fg
    padded[w + 1] = 0
    diff = np.diff(padded)
    starts = list(map(int, np.nonzero(diff == 1)[0]))
    ends = list(map(int, np.nonzero(diff == -1)[0]))

    # Merge tiny internal gaps (<= 3px) first.
    merged: list[list[int]] = []
    for s, e in zip(starts, ends):
        if merged and s - merged[-1][1] <= 3:
            merged[-1][1] = e
        else:
            merged.append([s, e])

    if len(merged) >= count:
        # Pick the (count - 1) widest gaps between spans as split boundaries.
        gaps = [
            (merged[i + 1][0] - merged[i][1], (merged[i][1] + merged[i + 1][0]) // 2)
            for i in range(len(merged) - 1)
        ]
        gaps.sort(key=lambda item: (-item[0], item[1]))
        cuts = sorted(mid for _, mid in gaps[: count - 1])
    else:
        # Fallback: split the occupied horizontal span into `count` equal bands.
        left = merged[0][0]
        right = merged[-1][1]
        step = (right - left) / count
        cuts = [int(round(left + step * i)) for i in range(1, count)]

    bounds = [0, *cuts, w]
    return [(rgba[:, bounds[i] : bounds[i + 1]].copy(), bounds[i]) for i in range(count)]


def parse_crop_roi(value: str) -> tuple[int, int, int, int]:
    """Parse 'x,y,w,h' integer ROI string with positive width and height."""
    parts = [p.strip() for p in value.split(",")]
    if len(parts) != 4:
        raise ValueError(f"--crop-roi requires 'x,y,w,h', got {value!r}")
    try:
        x, y, w, h = (int(p) for p in parts)
    except ValueError as err:
        raise ValueError(f"--crop-roi coordinates must be integers: {value!r}") from err
    if w <= 0 or h <= 0:
        raise ValueError(f"--crop-roi width and height must be positive: {value!r}")
    return (x, y, w, h)


def crop_image_roi(
    image: Image.Image,
    crop_roi: tuple[int, int, int, int],
    crop_pad: int = 0,
) -> tuple[Image.Image, list[int]]:
    """Expand ROI by crop_pad clamped to image bounds and return cropped Image + [x, y, w, h]."""
    rx, ry, rw, rh = crop_roi
    x0 = max(0, rx - crop_pad)
    y0 = max(0, ry - crop_pad)
    x1 = min(image.width, rx + rw + crop_pad)
    y1 = min(image.height, ry + rh + crop_pad)
    if x1 <= x0 or y1 <= y0:
        raise ValueError(
            f"--crop-roi {crop_roi} with --crop-pad {crop_pad} lies outside image {image.size}"
        )
    return image.crop((x0, y0, x1, y1)), [x0, y0, x1 - x0, y1 - y0]


def extract_matte_array(
    image: Image.Image,
    key_color: str = "auto",
    alpha_threshold: int = 16,
    tolerance: int = 60,
    unmix_radius: int = 2,
    despill_strength: float = 0.7,
    no_holes: bool = False,
    min_component_area: int = 16,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Run matte extraction on a PIL Image without cropping yet."""
    rgba = np.array(image.convert("RGBA"), dtype=np.uint8)
    mode = key_color.strip().lower()
    if mode == "native-alpha" or (mode == "auto" and has_native_alpha(rgba, alpha_threshold)):
        cleaned, specks_removed = _remove_tiny_specks(
            rgba, alpha_threshold, min_component_area
        )
        return cleaned, {
            "mode": "native-alpha",
            "key_color": None,
            "holes_removed": 0,
            "specks_removed": specks_removed,
        }

    rgb = rgba[:, :, :3]
    input_alpha = rgba[:, :, 3]
    if mode == "auto":
        key_rgb = sample_border_color(rgb)
    else:
        key_rgb = parse_hex_color(key_color)

    candidate, strict_hole, family = _key_masks(rgb, key_rgb, tolerance)
    if no_holes:
        strict_hole = np.zeros_like(candidate, dtype=bool)
    has_alpha = bool((input_alpha < 255).any())
    native_transparent = (input_alpha <= alpha_threshold) if has_alpha else np.zeros(rgb.shape[:2], dtype=bool)
    flood_bg, holes_removed = _connected_bg_flood_fill(candidate | native_transparent, strict_hole)
    # Feed only chroma-key pixels to color unmixing so native transparent edges are never treated as key spill.
    chroma_bg = flood_bg & (~native_transparent)
    extracted = _color_unmix_and_despill(
        rgb, chroma_bg, key_rgb, family, unmix_radius, despill_strength
    )
    if has_alpha:
        extracted[native_transparent, 3] = 0
        combined_alpha = np.round(extracted[:, :, 3].astype(np.float32) * (input_alpha.astype(np.float32) / 255.0))
        extracted[:, :, 3] = np.clip(combined_alpha, 0, 255).astype(np.uint8)
        extracted[extracted[:, :, 3] == 0, :3] = 0
    extracted, specks_removed = _remove_tiny_specks(
        extracted, alpha_threshold, min_component_area
    )
    return extracted, {
        "mode": "chroma-key",
        "key_color": "#{:02X}{:02X}{:02X}".format(*key_rgb),
        "key_family": family,
        "holes_removed": holes_removed,
        "specks_removed": specks_removed,
    }


def process_file(
    input_path: Path,
    output_path: Path,
    *,
    key_color: str = "auto",
    alpha_threshold: int = 16,
    tolerance: int = 60,
    unmix_radius: int = 2,
    despill_strength: float = 0.7,
    pad: int = 0,
    split_count: int | None = None,
    names: list[str] | None = None,
    crop_roi: tuple[int, int, int, int] | None = None,
    crop_pad: int = 0,
    crop_only: bool = False,
    no_holes: bool = False,
    min_component_area: int = 16,
) -> list[dict[str, Any]]:
    """Extract matte from one image file and write 1 (or N) tight-cropped PNG(s)."""
    if crop_only and crop_roi is None:
        raise ValueError("--crop-only requires --crop-roi")
    with Image.open(input_path) as image:
        input_size = [image.width, image.height]
        roi_bbox: list[int] | None = None
        working_image = image
        if crop_roi is not None:
            working_image, roi_bbox = crop_image_roi(image, crop_roi, crop_pad=crop_pad)
        if crop_only:
            dest = output_path / f"{input_path.stem}.png" if output_path.is_dir() else output_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            working_image.save(dest, format="PNG")
            return [
                {
                    "input": str(input_path),
                    "output": str(dest),
                    "mode": "crop-only",
                    "input_size": input_size,
                    "crop_bbox": roi_bbox,
                    "output_size": [working_image.width, working_image.height],
                    "crop_pad": crop_pad,
                    "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
                }
            ]

        rgba, meta = extract_matte_array(
            working_image,
            key_color=key_color,
            alpha_threshold=alpha_threshold,
            tolerance=tolerance,
            unmix_radius=unmix_radius,
            despill_strength=despill_strength,
            no_holes=no_holes,
            min_component_area=min_component_area,
        )
        if roi_bbox is not None:
            meta["roi_bbox"] = roi_bbox
            meta["crop_pad"] = crop_pad

    roi_ox = roi_bbox[0] if roi_bbox is not None else 0
    roi_oy = roi_bbox[1] if roi_bbox is not None else 0
    results: list[dict[str, Any]] = []
    if split_count is not None:
        slices = split_side_by_side_slices(rgba, split_count, alpha_threshold)
        out_dir = output_path if output_path.suffix.lower() != ".png" else output_path.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        if names and len(names) != split_count:
            raise ValueError(f"--names count ({len(names)}) must match --split-side-by-side ({split_count})")
        for idx, (sub_rgba, x_offset) in enumerate(slices):
            cropped, local_bbox = tight_crop_rgba(sub_rgba, alpha_threshold=alpha_threshold, pad=pad)
            if names:
                stem = names[idx]
                dest = out_dir / (stem if stem.lower().endswith(".png") else f"{stem}.png")
            else:
                dest = out_dir / f"{input_path.stem}_{idx + 1}.png"
            Image.fromarray(cropped, mode="RGBA").save(dest, format="PNG")
            results.append(
                {
                    "input": str(input_path),
                    "output": str(dest),
                    "input_size": input_size,
                    "crop_bbox": [local_bbox[0] + x_offset + roi_ox, local_bbox[1] + roi_oy, local_bbox[2], local_bbox[3]],
                    "output_size": [int(cropped.shape[1]), int(cropped.shape[0])],
                    "pad": pad,
                    "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
                    **meta,
                }
            )
    else:
        cropped, crop_bbox = tight_crop_rgba(rgba, alpha_threshold=alpha_threshold, pad=pad)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(cropped, mode="RGBA").save(output_path, format="PNG")
        results.append(
            {
                "input": str(input_path),
                "output": str(output_path),
                "input_size": input_size,
                "crop_bbox": [crop_bbox[0] + roi_ox, crop_bbox[1] + roi_oy, crop_bbox[2], crop_bbox[3]],
                "output_size": [int(cropped.shape[1]), int(cropped.shape[0])],
                "pad": pad,
                "sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(),
                **meta,
            }
        )
    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Input image file or directory.")
    parser.add_argument("--output", type=Path, required=True, help="Output PNG file or directory.")
    parser.add_argument(
        "--key-color",
        default="auto",
        help="auto | native-alpha | #RRGGBB (default: auto).",
    )
    parser.add_argument(
        "--alpha-threshold",
        type=int,
        default=16,
        help="Visible pixel threshold for tight crop (default: 16).",
    )
    parser.add_argument(
        "--tolerance",
        type=int,
        default=60,
        help="Chroma-key background flood-fill tolerance (default: 60).",
    )
    parser.add_argument(
        "--unmix-radius",
        type=int,
        default=2,
        help="Edge pixel radius (0-3) for color unmixing & despill (default: 2).",
    )
    parser.add_argument(
        "--despill-strength",
        type=float,
        default=0.7,
        help="Despill strength 0.0-1.0 on inner boundary rings (default: 0.7).",
    )
    parser.add_argument(
        "--pad",
        type=int,
        default=0,
        help="Transparent crop padding in pixels (SOP iron rule default: 0).",
    )
    parser.add_argument(
        "--split-side-by-side",
        type=int,
        default=None,
        help="Split horizontally packed small icons into N tight-cropped PNGs.",
    )
    parser.add_argument(
        "--names",
        default=None,
        help="Comma-separated output names for --split-side-by-side.",
    )
    parser.add_argument(
        "--crop-roi",
        default=None,
        help="Optional 'x,y,w,h' ROI to crop before extraction (or save directly with --crop-only).",
    )
    parser.add_argument(
        "--crop-pad",
        type=int,
        default=0,
        help="Extra margin in pixels around --crop-roi clamped to image bounds (default: 0).",
    )
    parser.add_argument(
        "--crop-only",
        action="store_true",
        help="Save lossless cropped ROI directly to --output without chroma-key extraction (requires --crop-roi).",
    )
    parser.add_argument(
        "--no-holes",
        action="store_true",
        help="Disable internal enclosed-hole flood-fill so colored interior cutouts stay solid.",
    )
    parser.add_argument(
        "--min-component-area",
        type=int,
        default=16,
        help="Drop isolated foreground specks smaller than this pixel area when a much larger main component exists (0 disables, default: 16).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if (
        args.pad < 0
        or args.crop_pad < 0
        or args.min_component_area < 0
        or not 0 <= args.alpha_threshold <= 254
    ):
        print(
            "ERROR: --pad, --crop-pad, and --min-component-area must be >= 0 and --alpha-threshold in 0..254",
            file=sys.stderr,
        )
        return 2
    names = [n.strip() for n in args.names.split(",") if n.strip()] if args.names else None
    try:
        crop_roi = parse_crop_roi(args.crop_roi) if args.crop_roi else None
        if args.crop_only and crop_roi is None:
            raise ValueError("--crop-only requires --crop-roi")
        all_results: list[dict[str, Any]] = []
        if args.input.is_dir():
            if args.split_side_by_side is not None:
                raise ValueError("--split-side-by-side requires a single image --input")
            if args.crop_only or crop_roi is not None:
                raise ValueError("--crop-roi / --crop-only require a single image --input")
            args.output.mkdir(parents=True, exist_ok=True)
            files = sorted(
                p for p in args.input.iterdir()
                if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
            )
            if not files:
                raise ValueError(f"no supported image files found in {args.input}")
            for src in files:
                dest = args.output / f"{src.stem}.png"
                all_results.extend(
                    process_file(
                        src,
                        dest,
                        key_color=args.key_color,
                        alpha_threshold=args.alpha_threshold,
                        tolerance=args.tolerance,
                        unmix_radius=args.unmix_radius,
                        despill_strength=args.despill_strength,
                        pad=args.pad,
                        no_holes=args.no_holes,
                        min_component_area=args.min_component_area,
                    )
                )
        elif args.input.is_file():
            dest = args.output
            if args.split_side_by_side is None and dest.is_dir():
                dest = dest / f"{args.input.stem}.png"
            all_results.extend(
                process_file(
                    args.input,
                    dest,
                    key_color=args.key_color,
                    alpha_threshold=args.alpha_threshold,
                    tolerance=args.tolerance,
                    unmix_radius=args.unmix_radius,
                    despill_strength=args.despill_strength,
                    pad=args.pad,
                    split_count=args.split_side_by_side,
                    names=names,
                    crop_roi=crop_roi,
                    crop_pad=args.crop_pad,
                    crop_only=args.crop_only,
                    no_holes=args.no_holes,
                    min_component_area=args.min_component_area,
                )
            )
        else:
            raise FileNotFoundError(f"input not found: {args.input}")
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    payload: Any = all_results[0] if len(all_results) == 1 else {"items": all_results}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
