#!/usr/bin/env python3
"""Build, parse, resolve, and render AngelCode BMFont bitmap fonts for game UI art text.

Outputs per font in --output-dir:
  - <font_id>.png      compact RGBA32 glyph atlas
  - <font_id>.fnt      AngelCode BMFont text metadata (BMFont v3)
  - <font_id>.tp.json  TexturePacker JSON Array (Unity TMP Sprite Importer compatible)
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from layout_utils import project_file
from matte_extract import process_file


# ---------------------------------------------------------------------------
# Library API (reused by rebuild_and_verify.py and validate_project.py)
# ---------------------------------------------------------------------------


def _parse_kv_line(line: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for token in shlex.split(line):
        if "=" in token:
            k, v = token.split("=", 1)
            out[k] = v
    return out


def parse_fnt(fnt_path: Path) -> dict[str, Any]:
    """Parse an AngelCode text-format .fnt file into structured metadata."""
    text = fnt_path.read_text(encoding="utf-8")
    info: dict[str, Any] = {}
    common: dict[str, Any] = {
        "lineHeight": 64,
        "base": 56,
        "scaleW": 0,
        "scaleH": 0,
        "pages": 1,
    }
    pages: dict[int, str] = {}
    chars: dict[int, dict[str, int]] = {}

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        head = line.split(None, 1)[0]
        kv = _parse_kv_line(line[len(head) :])
        if head == "info":
            info.update(kv)
        elif head == "common":
            for key in ("lineHeight", "base", "scaleW", "scaleH", "pages"):
                if key in kv:
                    common[key] = int(kv[key])
        elif head == "page":
            pid = int(kv.get("id", "0"))
            pages[pid] = kv.get("file", "")
        elif head == "char":
            if "id" not in kv:
                continue
            cid = int(kv["id"])
            chars[cid] = {
                "id": cid,
                "x": int(kv.get("x", "0")),
                "y": int(kv.get("y", "0")),
                "width": int(kv.get("width", "0")),
                "height": int(kv.get("height", "0")),
                "xoffset": int(kv.get("xoffset", "0")),
                "yoffset": int(kv.get("yoffset", "0")),
                "xadvance": int(kv.get("xadvance", "0")),
                "page": int(kv.get("page", "0")),
            }

    return {
        "info": info,
        "lineHeight": int(common["lineHeight"]),
        "base": int(common["base"]),
        "scaleW": int(common["scaleW"]),
        "scaleH": int(common["scaleH"]),
        "page_file": pages.get(0, f"{fnt_path.stem}.png"),
        "pages": pages,
        "chars": chars,
    }


def resolve_bitmap_font(project_root: Path | None, font_ref: str) -> tuple[Path, Path] | None:
    """Safely resolve a font ID or relative .fnt path inside project_root.

    Returns (fnt_path, png_path) if both exist and stay within project_root, else None.
    """
    if not project_root or not font_ref or not isinstance(font_ref, str):
        return None
    ref = font_ref.strip()
    if not ref:
        return None
    root = project_root.resolve()
    candidates: list[str]
    if ref.lower().endswith(".fnt"):
        candidates = [ref]
    elif "/" in ref or "\\" in ref:
        candidates = [ref + ".fnt"]
    else:
        candidates = [
            f"assets/fonts/{ref}/{ref}.fnt",
            f"assets/fonts/{ref}.fnt",
        ]

    for rel in candidates:
        try:
            fnt_path = project_file(root, rel)
        except ValueError:
            continue
        if not fnt_path.is_file():
            continue
        try:
            fnt_data = parse_fnt(fnt_path)
            png_rel = (fnt_path.parent / fnt_data["page_file"]).resolve().relative_to(root).as_posix()
            png_path = project_file(root, png_rel)
        except (OSError, ValueError):
            continue
        if png_path.is_file():
            return fnt_path, png_path
    return None


def render_bitmap_text(
    text: str,
    fnt_data: dict[str, Any],
    atlas: Image.Image,
    font_size: float,
    letter_spacing: float = 0.0,
) -> Image.Image:
    """Render text into a transparent RGBA image using parsed BMFont metrics."""
    chars: dict[int, dict[str, int]] = fnt_data["chars"]
    line_h = max(1, int(fnt_data["lineHeight"]))
    scale = max(0.01, float(font_size) / float(line_h))
    space_info = chars.get(32)
    default_space = float(space_info["xadvance"]) if space_info else line_h * 0.45

    atlas_rgba = atlas.convert("RGBA")
    placements: list[tuple[Image.Image, float, float]] = []
    cursor_x = 0.0
    max_right = 0.0
    min_left = 0.0
    max_bottom = float(font_size)
    min_top = 0.0

    for idx, ch in enumerate(text):
        code = ord(ch)
        if code == 32:
            cursor_x += default_space * scale + (letter_spacing if idx < len(text) - 1 else 0.0)
            max_right = max(max_right, cursor_x)
            continue
        g = chars.get(code)
        if g is None:
            cursor_x += default_space * scale + (letter_spacing if idx < len(text) - 1 else 0.0)
            max_right = max(max_right, cursor_x)
            continue
        gw, gh = g["width"], g["height"]
        gx, gy = g["x"], g["y"]
        if gw > 0 and gh > 0:
            crop = atlas_rgba.crop((gx, gy, gx + gw, gy + gh))
            sw = max(1, int(round(gw * scale)))
            sh = max(1, int(round(gh * scale)))
            scaled = crop.resize((sw, sh), Image.LANCZOS)
            px = cursor_x + g["xoffset"] * scale
            py = g["yoffset"] * scale
            placements.append((scaled, px, py))
            min_left = min(min_left, px)
            min_top = min(min_top, py)
            max_right = max(max_right, px + sw)
            max_bottom = max(max_bottom, py + sh)
        cursor_x += g["xadvance"] * scale + (letter_spacing if idx < len(text) - 1 else 0.0)
        max_right = max(max_right, cursor_x)

    out_w = max(1, int(np.ceil(max_right - min_left)))
    out_h = max(1, int(np.ceil(max_bottom - min_top)))
    out = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    for img, px, py in placements:
        out.alpha_composite(img, (int(round(px - min_left)), int(round(py - min_top))))
    return out


# ---------------------------------------------------------------------------
# Sprite-sheet segmentation, normalization, packing & output generation
# ---------------------------------------------------------------------------


def _connected_bboxes(mask: np.ndarray, min_area: int = 40) -> list[tuple[int, int, int, int, int]]:
    """Return list of (x0, y0, x1, y1, area) for 4-connected components on bool mask."""
    h, w = mask.shape
    visited = np.zeros((h, w), dtype=bool)
    ys, xs = np.nonzero(mask)
    boxes: list[tuple[int, int, int, int, int]] = []
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if visited[sy, sx]:
            continue
        q: deque[tuple[int, int]] = deque([(sy, sx)])
        visited[sy, sx] = True
        x0 = x1 = sx
        y0 = y1 = sy
        area = 0
        while q:
            cy, cx = q.popleft()
            area += 1
            if cx < x0:
                x0 = cx
            if cx > x1:
                x1 = cx
            if cy < y0:
                y0 = cy
            if cy > y1:
                y1 = cy
            if cy > 0 and mask[cy - 1, cx] and not visited[cy - 1, cx]:
                visited[cy - 1, cx] = True
                q.append((cy - 1, cx))
            if cy + 1 < h and mask[cy + 1, cx] and not visited[cy + 1, cx]:
                visited[cy + 1, cx] = True
                q.append((cy + 1, cx))
            if cx > 0 and mask[cy, cx - 1] and not visited[cy, cx - 1]:
                visited[cy, cx - 1] = True
                q.append((cy, cx - 1))
            if cx + 1 < w and mask[cy, cx + 1] and not visited[cy, cx + 1]:
                visited[cy, cx + 1] = True
                q.append((cy, cx + 1))
        if area >= min_area:
            boxes.append((x0, y0, x1 + 1, y1 + 1, area))
    return boxes


def _merge_multipart_boxes(
    boxes: list[tuple[int, int, int, int, int]],
) -> list[tuple[int, int, int, int]]:
    """Merge multi-part glyph fragments (i/j/!/:/?/;/%/=/") using 75th-percentile height reference."""
    if not boxes:
        return []
    heights = [b[3] - b[1] for b in boxes]
    ref_h = float(np.percentile(heights, 75))
    v_gap_limit = max(10.0, ref_h * 0.38)
    merged = [[b[0], b[1], b[2], b[3]] for b in boxes]
    # Merge multi-part fragments greedily by smallest gap so dots of i/j bind to their stem below, not the row above.
    changed = True
    while changed:
        changed = False
        best_pair: tuple[float, int, int] | None = None
        for i in range(len(merged)):
            a = merged[i]
            aw, ah = a[2] - a[0], a[3] - a[1]
            for j in range(i + 1, len(merged)):
                b = merged[j]
                bw, bh = b[2] - b[0], b[3] - b[1]
                h_overlap = min(a[2], b[2]) - max(a[0], b[0])
                v_overlap = min(a[3], b[3]) - max(a[1], b[1])
                v_gap = max(a[1] - b[3], b[1] - a[3])
                h_gap = max(a[0] - b[2], b[0] - a[2])
                has_small_fragment = min(ah, bh) < ref_h * 0.58
                is_vertical_pair = has_small_fragment and h_overlap > 0.20 * min(aw, bw) and 0 <= v_gap <= v_gap_limit
                is_double_quote = (
                    max(aw, bw) < ref_h * 0.42
                    and max(ah, bh) < ref_h * 0.65
                    and v_overlap > 0.60 * min(ah, bh)
                    and 0 <= h_gap <= ref_h * 0.25
                )
                is_percent_dot = (
                    (aw < ref_h * 0.45 and ah < ref_h * 0.45 and bh >= ref_h * 0.65)
                    or (bw < ref_h * 0.45 and bh < ref_h * 0.45 and ah >= ref_h * 0.65)
                ) and h_gap <= ref_h * 0.12 and v_overlap > 0
                if is_vertical_pair or is_double_quote or is_percent_dot:
                    score = float(v_gap if is_vertical_pair else h_gap)
                    if best_pair is None or score < best_pair[0]:
                        best_pair = (score, i, j)
        if best_pair is not None:
            _, i, j = best_pair
            a, b = merged[i], merged[j]
            a[0] = min(a[0], b[0])
            a[1] = min(a[1], b[1])
            a[2] = max(a[2], b[2])
            a[3] = max(a[3], b[3])
            merged.pop(j)
            changed = True
    return [(m[0], m[1], m[2], m[3]) for m in merged]


def _group_rows(boxes: list[tuple[int, int, int, int]]) -> list[list[tuple[int, int, int, int]]]:
    if not boxes:
        return []
    heights = [b[3] - b[1] for b in boxes]
    ref_h = float(np.percentile(heights, 75))
    tol = max(12.0, ref_h * 0.65)
    sorted_boxes = sorted(boxes, key=lambda b: (b[1] + b[3]) / 2.0)
    rows: list[list[tuple[int, int, int, int]]] = []
    row_centers: list[float] = []
    for b in sorted_boxes:
        cy = (b[1] + b[3]) / 2.0
        placed = False
        for idx, rc in enumerate(row_centers):
            if abs(cy - rc) <= tol:
                rows[idx].append(b)
                row_centers[idx] = float(np.mean([(x[1] + x[3]) / 2.0 for x in rows[idx]]))
                placed = True
                break
        if not placed:
            rows.append([b])
            row_centers.append(cy)
    order = sorted(range(len(rows)), key=lambda idx: row_centers[idx])
    return [sorted(rows[idx], key=lambda b: b[0]) for idx in order]


def _save_debug_boxes(img: Image.Image, rows: list[list[tuple[int, int, int, int]]], path: Path) -> None:
    dbg = Image.new("RGBA", img.size, (32, 32, 40, 255))
    dbg.alpha_composite(img.convert("RGBA"))
    draw = ImageDraw.Draw(dbg)
    idx = 0
    for r_idx, row in enumerate(rows):
        color = (80, 240, 120, 255) if r_idx % 2 == 0 else (80, 200, 255, 255)
        for box in row:
            draw.rectangle(box, outline=color, width=3)
            draw.text((box[0] + 4, box[1] + 2), f"r{r_idx}:{idx}", fill=(255, 240, 80, 255))
            idx += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    dbg.save(path)


def _extract_sheet_rgba(
    sheet_path: Path,
    key_color: str,
    tolerance: int,
    unmix_radius: int,
    despill_strength: float,
    tmp_dir: Path,
) -> Image.Image:
    if key_color.lower() == "native-alpha":
        return Image.open(sheet_path).convert("RGBA")
    tmp_out = tmp_dir / f"{sheet_path.stem}_extracted.png"
    process_file(
        sheet_path,
        tmp_out,
        key_color=key_color,
        tolerance=tolerance,
        unmix_radius=unmix_radius,
        despill_strength=despill_strength,
        pad=0,
        min_component_area=40,
    )
    return Image.open(tmp_out).convert("RGBA")


def _tight_crop_glyph(rgba: Image.Image, alpha_threshold: int = 16) -> Image.Image:
    arr = np.array(rgba)
    ys, xs = np.nonzero(arr[:, :, 3] > alpha_threshold)
    if len(xs) == 0:
        return rgba
    return rgba.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))


def _shelf_pack(
    glyphs: list[tuple[int, str, Image.Image, int]],
    padding: int,
    max_width: int = 1024,
) -> tuple[Image.Image, list[dict[str, Any]]]:
    """Pack (code, char, image, yoffset) using simple shelf packing."""
    ordered = sorted(glyphs, key=lambda item: (-item[2].height, item[0]))
    if not ordered:
        empty = Image.new("RGBA", (max(1, padding * 2), max(1, padding * 2)), (0, 0, 0, 0))
        return empty, []

    widest = max(item[2].width for item in ordered)
    atlas_w = max(max_width, widest + padding * 2)

    cur_x = padding
    cur_y = padding
    row_h = 0
    placed: list[tuple[int, str, Image.Image, int, int, int]] = []
    used_w = 0
    for code, ch, im, yoff in ordered:
        if cur_x + im.width + padding > atlas_w and cur_x > padding:
            cur_x = padding
            cur_y += row_h + padding
            row_h = 0
        placed.append((code, ch, im, yoff, cur_x, cur_y))
        used_w = max(used_w, cur_x + im.width + padding)
        cur_x += im.width + padding
        row_h = max(row_h, im.height)

    atlas_h = cur_y + row_h + padding
    atlas_w_final = max(1, min(atlas_w, used_w))
    atlas = Image.new("RGBA", (atlas_w_final, atlas_h), (0, 0, 0, 0))
    entries: list[dict[str, Any]] = []
    for code, ch, im, yoff, px, py in placed:
        atlas.alpha_composite(im, (px, py))
        entries.append(
            {
                "id": code,
                "char": ch,
                "x": px,
                "y": py,
                "width": im.width,
                "height": im.height,
                "xoffset": 0,
                "yoffset": yoff,
                "image": im,
            }
        )
    entries.sort(key=lambda e: e["id"])
    return atlas, entries


def _write_fnt(
    path: Path,
    font_id: str,
    atlas_name: str,
    atlas_w: int,
    atlas_h: int,
    line_height: int,
    base: int,
    entries: list[dict[str, Any]],
    space_advance: int,
    tracking: int,
) -> None:
    char_records = [
        f"char id=32   x=0    y=0    width=0    height=0    xoffset=0    yoffset=0    xadvance={space_advance:<4d} page=0  chnl=15"
    ]
    for e in entries:
        xadv = e["width"] + tracking
        char_records.append(
            f"char id={e['id']:<4d} x={e['x']:<4d} y={e['y']:<4d} "
            f"width={e['width']:<4d} height={e['height']:<4d} "
            f"xoffset={e['xoffset']:<4d} yoffset={e['yoffset']:<4d} "
            f"xadvance={xadv:<4d} page=0  chnl=15"
        )
    lines = [
        f'info face="{font_id}" size={line_height} bold=0 italic=0 charset="" unicode=1 stretchH=100 smooth=1 aa=1 padding=0,0,0,0 spacing={tracking},{tracking} outline=0',
        f"common lineHeight={line_height} base={base} scaleW={atlas_w} scaleH={atlas_h} pages=1 packed=0 alphaChnl=0 redChnl=4 greenChnl=4 blueChnl=4",
        f'page id=0 file="{atlas_name}"',
        f"chars count={len(char_records)}",
        *char_records,
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _tp_frame_name(ch: str, code: int) -> str:
    if ch.isalnum():
        return ch
    return f"u{code:04x}"


def _write_tp_json(
    path: Path,
    atlas_name: str,
    atlas_w: int,
    atlas_h: int,
    entries: list[dict[str, Any]],
) -> None:
    frames = []
    for e in entries:
        w, h = e["width"], e["height"]
        frames.append(
            {
                "filename": _tp_frame_name(e["char"], e["id"]),
                "frame": {"x": e["x"], "y": e["y"], "w": w, "h": h},
                "rotated": False,
                "trimmed": False,
                "spriteSourceSize": {"x": 0, "y": 0, "w": w, "h": h},
                "sourceSize": {"w": w, "h": h},
                "pivot": {"x": 0.5, "y": 0.5},
            }
        )
    payload = {
        "frames": frames,
        "meta": {
            "app": "game-ui-design-workflow",
            "version": "1.0",
            "format": "RGBA8888",
            "image": atlas_name,
            "size": {"w": atlas_w, "h": atlas_h},
            "scale": "1",
        },
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _checkerboard(w: int, h: int, tile: int = 16) -> Image.Image:
    yy, xx = np.mgrid[0:h, 0:w]
    c = ((xx // tile) + (yy // tile)) % 2
    arr = np.where(c[:, :, None] == 0, 210, 240).astype(np.uint8)
    return Image.fromarray(
        np.concatenate([np.repeat(arr, 3, axis=2), np.full((h, w, 1), 255, dtype=np.uint8)], axis=2),
        "RGBA",
    )


def _save_preview_sheet(
    preview_path: Path,
    font_id: str,
    fnt_data: dict[str, Any],
    atlas: Image.Image,
    entries: list[dict[str, Any]],
    words: list[str],
) -> None:
    cols = 10
    cell_w, cell_h = 128, 152
    rows_n = max(1, (len(entries) + cols - 1) // cols)
    grid_w = cols * cell_w + 40
    grid_h = rows_n * cell_h + 70
    word_row_h = 74
    words_h = max(1, len(words)) * word_row_h + 40 if words else 0
    total_w = max(grid_w, 1280)
    total_h = grid_h + words_h

    sheet = Image.new("RGBA", (total_w, total_h), (28, 30, 36, 255))
    draw = ImageDraw.Draw(sheet)
    draw.text((20, 16), f"BMFont QA: {font_id} ({len(entries)} glyphs, atlas={atlas.width}x{atlas.height})", fill=(240, 244, 250, 255))

    for i, e in enumerate(entries):
        r, c = divmod(i, cols)
        cx0 = 20 + c * cell_w
        cy0 = 50 + r * cell_h
        cb = _checkerboard(cell_w - 10, cell_h - 32)
        im = e["image"]
        im_copy = im.copy()
        im_copy.thumbnail((cell_w - 22, cell_h - 44), Image.LANCZOS)
        cb.alpha_composite(im_copy, ((cb.width - im_copy.width) // 2, (cb.height - im_copy.height) // 2))
        sheet.paste(cb, (cx0 + 5, cy0 + 22))
        draw.text((cx0 + 8, cy0 + 4), f"{e['char']} ({e['width']}x{e['height']})", fill=(255, 224, 120, 255))

    if words:
        half_w = (total_w - 60) // 2
        cream_bg = Image.new("RGBA", (half_w, words_h - 20), (255, 244, 224, 255))
        dark_bg = Image.new("RGBA", (half_w, words_h - 20), (30, 32, 40, 255))
        for idx, word in enumerate(words):
            rendered = render_bitmap_text(word, fnt_data, atlas, font_size=52.0)
            if rendered.width > half_w - 30:
                scale = (half_w - 30) / rendered.width
                rendered = rendered.resize(
                    (max(1, int(rendered.width * scale)), max(1, int(rendered.height * scale))),
                    Image.LANCZOS,
                )
            py = 14 + idx * word_row_h + max(0, (word_row_h - rendered.height) // 2 - 4)
            cream_bg.alpha_composite(rendered, (16, py))
            dark_bg.alpha_composite(rendered, (16, py))
        sheet.paste(cream_bg, (20, grid_h + 10))
        sheet.paste(dark_bg, (40 + half_w, grid_h + 10))

    preview_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(preview_path)


TALL_REF_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789bdfhkl!?/%$()&#")
DESCENDER_CHARS = set("gjpqy")
SLIGHT_DESCENDER_CHARS = set(",;")
MID_ALIGN_CHARS = set("-+=~")
TOP_ALIGN_CHARS = set("'\"*")
BRACKET_CHARS = set("()[]{}")


def _glyph_yoffset(ch: str, nh: int, base: int, target_cap_h: int) -> int:
    if ch in DESCENDER_CHARS:
        return max(0, base + round(target_cap_h * 0.22) - nh)
    if ch in SLIGHT_DESCENDER_CHARS:
        return max(0, base + round(target_cap_h * 0.10) - nh)
    if ch in MID_ALIGN_CHARS:
        return max(0, round(base - target_cap_h * 0.45 - nh / 2.0))
    if ch in TOP_ALIGN_CHARS:
        return max(0, base - target_cap_h)
    if ch in BRACKET_CHARS:
        return max(0, round(base - target_cap_h * 0.48 - nh / 2.0))
    return max(0, base - nh)


def build_bitmap_font(
    font_id: str,
    output_dir: Path,
    sheets: list[tuple[Path, str]],
    *,
    key_color: str = "#FF00FF",
    tolerance: int = 65,
    unmix_radius: int = 2,
    despill_strength: float = 0.85,
    line_height: int = 128,
    padding: int = 6,
    tracking: int = 6,
    space_ratio: float = 0.45,
    overrides: dict[str, Path] | None = None,
    preview_out: Path | None = None,
    preview_words: list[str] | None = None,
    debug_dir: Path | None = None,
) -> dict[str, Any]:
    """Segment sheets, normalize glyphs, pack atlas, and write .png + .fnt + .tp.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = debug_dir or (output_dir / "_tmp_extract")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    created_tmp = debug_dir is None

    target_cap_h = max(8, int(round(line_height * 0.88)))
    base = max(target_cap_h, int(round(line_height * 0.94)))
    raw_glyphs: list[tuple[int, str, Image.Image, float | None]] = []
    global_cap_samples: list[float] = []

    try:
        for s_idx, (sheet_path, chars) in enumerate(sheets):
            rgba = _extract_sheet_rgba(sheet_path, key_color, tolerance, unmix_radius, despill_strength, tmp_dir)
            alpha_mask = np.array(rgba)[:, :, 3] > 20
            raw_boxes = _connected_bboxes(alpha_mask, min_area=40)
            merged = _merge_multipart_boxes(raw_boxes)
            rows = _group_rows(merged)
            ordered_boxes = [b for row in rows for b in row]
            if len(ordered_boxes) != len(chars):
                dbg_path = tmp_dir / f"debug_sheet_{s_idx}_{sheet_path.stem}.png"
                _save_debug_boxes(rgba, rows, dbg_path)
                row_counts = [len(r) for r in rows]
                raise ValueError(
                    f"sheet {sheet_path.name}: expected {len(chars)} glyphs for {chars!r}, "
                    f"detected {len(ordered_boxes)} (rows={row_counts}). Debug image: {dbg_path}"
                )
            tall_heights = [b[3] - b[1] for ch, b in zip(chars, ordered_boxes) if ch in TALL_REF_CHARS]
            all_heights = [b[3] - b[1] for b in ordered_boxes]
            sheet_cap_h: float | None = (
                float(np.median(tall_heights))
                if tall_heights
                else (float(np.median(all_heights)) if all_heights else None)
            )
            if tall_heights and any(ch.isupper() or ch.isdigit() for ch in chars):
                global_cap_samples.append(float(np.median(tall_heights)))
            for ch, box in zip(chars, ordered_boxes):
                crop = _tight_crop_glyph(rgba.crop(box))
                raw_glyphs.append((ord(ch), ch, crop, sheet_cap_h))

        global_cap_h = float(np.median(global_cap_samples)) if global_cap_samples else float(target_cap_h)

        # Apply optional single-glyph overrides
        if overrides:
            glyph_map = {ch: (code, ch, im, sc_h) for code, ch, im, sc_h in raw_glyphs}
            for ch, ov_path in overrides.items():
                ov_rgba = _extract_sheet_rgba(ov_path, key_color, tolerance, unmix_radius, despill_strength, tmp_dir)
                ov_crop = _tight_crop_glyph(ov_rgba)
                glyph_map[ch] = (ord(ch), ch, ov_crop, float(ov_crop.height) if ch in TALL_REF_CHARS else global_cap_h)
            raw_glyphs = sorted(glyph_map.values(), key=lambda g: g[0])

        # Normalize height relative to each sheet's tall-char cap height and align by typographic class
        normalized: list[tuple[int, str, Image.Image, int]] = []
        for code, ch, crop, sheet_cap_h in raw_glyphs:
            ref_cap = sheet_cap_h if sheet_cap_h and sheet_cap_h > 0 else global_cap_h
            scale = target_cap_h / max(1.0, ref_cap)
            nw = max(1, int(round(crop.width * scale)))
            nh = max(1, int(round(crop.height * scale)))
            resized = crop.resize((nw, nh), Image.LANCZOS)
            yoff = _glyph_yoffset(ch, nh, base, target_cap_h)
            normalized.append((code, ch, resized, yoff))

        atlas, entries = _shelf_pack(normalized, padding=padding, max_width=1024)
        atlas_name = f"{font_id}.png"
        png_path = output_dir / atlas_name
        fnt_path = output_dir / f"{font_id}.fnt"
        tp_path = output_dir / f"{font_id}.tp.json"
        space_adv = max(4, int(round(line_height * space_ratio)))

        atlas.save(png_path, format="PNG")
        _write_fnt(fnt_path, font_id, atlas_name, atlas.width, atlas.height, line_height, base, entries, space_adv, tracking)
        _write_tp_json(tp_path, atlas_name, atlas.width, atlas.height, entries)

        fnt_data = parse_fnt(fnt_path)
        if preview_out is not None:
            _save_preview_sheet(preview_out, font_id, fnt_data, atlas, entries, preview_words or [])
    finally:
        if created_tmp and tmp_dir.exists():
            for child in tmp_dir.iterdir():
                if child.is_file() and child.name.endswith("_extracted.png"):
                    child.unlink(missing_ok=True)
            try:
                tmp_dir.rmdir()
            except OSError:
                pass

    return {
        "font_id": font_id,
        "atlas": str(png_path),
        "fnt": str(fnt_path),
        "tp_json": str(tp_path),
        "atlas_size": [atlas.width, atlas.height],
        "glyph_count": len(entries),
        "line_height": line_height,
        "base": base,
    }


def _parse_sheet_spec(spec: str) -> tuple[Path, str]:
    # Scan ":" left-to-right (skipping Windows drive letter i==1) so ':' can appear inside chars
    if ":" not in spec:
        raise ValueError(f"--sheet must be '<path>:<chars>', got {spec!r}")
    for i, ch in enumerate(spec):
        if ch != ":" or i == 1:
            continue
        candidate = Path(spec[:i])
        if candidate.exists():
            chars = spec[i + 1 :]
            if not chars:
                raise ValueError(f"--sheet must have non-empty chars, got {spec!r}")
            return candidate, chars
    path_s, chars = spec.rsplit(":", 1)
    if not path_s or not chars:
        raise ValueError(f"--sheet must have non-empty path and chars, got {spec!r}")
    return Path(path_s), chars


def _parse_override_spec(spec: str) -> tuple[str, Path]:
    if "=" not in spec:
        raise ValueError(f"--override must be '<char>=<path>', got {spec!r}")
    ch, path_s = spec.split("=", 1)
    if len(ch) != 1 or not path_s:
        raise ValueError(f"--override must be single '<char>=<path>', got {spec!r}")
    return ch, Path(path_s)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font-id", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--sheet", action="append", default=[], help="Repeatable '<image_path>:<chars_string>'.")
    parser.add_argument("--input", type=Path, help="Single-sheet shorthand input image.")
    parser.add_argument("--chars", help="Single-sheet shorthand character sequence.")
    parser.add_argument("--key-color", default="#FF00FF")
    parser.add_argument("--tolerance", type=int, default=65)
    parser.add_argument("--unmix-radius", type=int, default=2)
    parser.add_argument("--despill-strength", type=float, default=0.85)
    parser.add_argument("--line-height", type=int, default=128)
    parser.add_argument("--padding", type=int, default=6)
    parser.add_argument("--tracking", type=int, default=6)
    parser.add_argument("--space-ratio", type=float, default=0.45)
    parser.add_argument("--override", action="append", default=[], help="Repeatable '<char>=<png_path>'.")
    parser.add_argument("--preview-out", type=Path)
    parser.add_argument("--preview-words", default="", help="Pipe-separated sample words for QA sheet.")
    parser.add_argument("--debug-dir", type=Path)
    args = parser.parse_args()

    try:
        sheets: list[tuple[Path, str]] = [_parse_sheet_spec(s) for s in args.sheet]
        if args.input is not None:
            if not args.chars:
                raise ValueError("--input requires --chars")
            sheets.append((args.input, args.chars))
        if not sheets:
            raise ValueError("provide at least one --sheet or --input/--chars")
        overrides = dict(_parse_override_spec(o) for o in args.override)
        words = [w for w in args.preview_words.split("|") if w] if args.preview_words else []
        result = build_bitmap_font(
            font_id=args.font_id,
            output_dir=args.output_dir,
            sheets=sheets,
            key_color=args.key_color,
            tolerance=args.tolerance,
            unmix_radius=args.unmix_radius,
            despill_strength=args.despill_strength,
            line_height=args.line_height,
            padding=args.padding,
            tracking=args.tracking,
            space_ratio=args.space_ratio,
            overrides=overrides,
            preview_out=args.preview_out,
            preview_words=words,
            debug_dir=args.debug_dir,
        )
    except (OSError, ValueError) as err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
