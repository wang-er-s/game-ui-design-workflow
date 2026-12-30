#!/usr/bin/env python3
"""1:1 layer scaling, compositing, and triple visual verification builder.

Implements Steps 5-6 of the Direct Layer Splitting SOP:
1. Exports pad=0 tight-cropped 1:1 PNGs into --out-1to1 matching exact layout.json sizes
   (using true corner-preserving 9-Slice scaling whenever slice.type == "9-slice").
2. Composites rebuilt_no_text.png and rebuilt_with_text.png sorted by zIndex.
3. Generates triple visual verification outputs in --out-dir:
   - comparison_side_by_side.png (Original | Pure PNG Rebuild | Rebuild + Text)
   - zoom_verify_*.png (2x-3x top/bottom pixel comparisons of critical small elements)
   - rebuilt_preview.html (rendered from templates/verification/rebuilt_preview.html,
     100% offline file://-safe with inline layoutData, zero fetch())
   - verification_report.json (MAE/diff metrics, layer diagnostics, Unity/Cocos table,
     layout/image SHA-256)
4. Optional --build-overview mode assembles a multi-page v3 layout.json index + shared asset
   library into one offline file://-safe interactive HTML workbench (all_pages_overview.html,
   rendered from templates/verification/all_pages_overview.html).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from build_bitmap_font import parse_fnt, render_bitmap_text, resolve_bitmap_font
from layout_utils import (
    compute_nine_slice_target_margins,
    is_num,
    layout_snapshot,
    normalize_shared_ref,
    project_file,
    resolve_nine_slice_src_margins,
    resolve_shared_ref_file,
    resolve_v3_path,
)

_normalize_shared_ref = normalize_shared_ref


VERIFICATION_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "verification"

FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    px = max(8, int(round(size)))
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, px)
            except OSError:
                continue
    return ImageFont.load_default()


def _resolve_hires(
    layer: dict[str, Any],
    hires_dir: Path,
    project: Path | None,
    layout_dir: Path,
    shared_dir: Path | None = None,
    screen_id: str | None = None,
) -> Path:
    root = project.resolve() if project is not None else None
    hires_dir_res = hires_dir.resolve()
    layout_dir_res = layout_dir.resolve()

    def _safe_add(lst: list[Path], cand: Path, *, allow_dirs: tuple[Path, ...] = ()) -> None:
        resolved = cand.resolve()
        if root is not None and not any(resolved.is_relative_to(b) for b in (root, hires_dir_res, *allow_dirs)):
            return
        lst.append(resolved)

    extra_roots = (shared_dir.resolve(),) if shared_dir is not None else ()
    hires_ref = layer.get("hires_file")
    if isinstance(hires_ref, str) and hires_ref.strip():
        if root is not None:
            try:
                return resolve_v3_path(root, hires_ref, layout_dir_res, screen_id, must_exist=True)
            except FileNotFoundError:
                pass
        cands: list[Path] = []
        if root is None:
            cands.append(layout_dir_res / hires_ref)
        _safe_add(cands, hires_dir_res / hires_ref)
        _safe_add(cands, hires_dir_res / Path(hires_ref).name)
        if shared_dir is not None:
            _safe_add(cands, shared_dir.resolve() / hires_ref, allow_dirs=extra_roots)
            _safe_add(cands, shared_dir.resolve() / Path(hires_ref).name, allow_dirs=extra_roots)
        for cand in cands:
            if cand.is_file():
                return cand
        raise FileNotFoundError(f"layer {layer.get('id')!r}: missing hires_file {hires_ref!r}")

    shared_ref = layer.get("shared_ref")
    if isinstance(shared_ref, str) and shared_ref.strip():
        if root is not None:
            sp = resolve_shared_ref_file(root, shared_ref, shared_dir=shared_dir)
            if sp is not None:
                return sp
        elif shared_dir is not None:
            stem = normalize_shared_ref(shared_ref)
            for name in (f"{stem}.png", f"{stem.partition('@')[0]}.png"):
                cand = (shared_dir.resolve() / name).resolve()
                if cand.is_relative_to(shared_dir.resolve()) and cand.is_file():
                    return cand

    file_ref = str(layer.get("file", ""))
    candidates: list[Path] = []
    if file_ref:
        _safe_add(candidates, hires_dir_res / Path(file_ref).name)
        _safe_add(candidates, hires_dir_res / file_ref)
        if root is not None:
            try:
                candidates.append(resolve_v3_path(root, file_ref, layout_dir_res, screen_id, must_exist=False))
            except ValueError:
                pass
        else:
            candidates.append((layout_dir_res / file_ref).resolve())
    for path in candidates:
        if path.is_file():
            return path
    extra = f", shared_ref={shared_ref!r}, shared_dir={shared_dir}" if shared_ref else ""
    raise FileNotFoundError(
        f"layer {layer.get('id')!r}: hi-res source not found in {hires_dir} (checked file={file_ref!r}{extra})"
    )


def _resize_nine_slice(
    img: Image.Image,
    target_w: int,
    target_h: int,
    slice_cfg: dict[str, Any],
) -> Image.Image:
    """True 9-Slice scaling matching export_engine_manifest margins."""
    src_w, src_h = img.size
    if (src_w, src_h) == (target_w, target_h):
        return img.copy()
    if src_w < 3 or src_h < 3 or target_w < 3 or target_h < 3:
        return img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    src_l, src_r, src_t, src_b = resolve_nine_slice_src_margins(src_w, src_h, slice_cfg)
    if src_l == 0 and src_r == 0 and src_t == 0 and src_b == 0:
        return img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    dst_l, dst_r, dst_t, dst_b = compute_nine_slice_target_margins(src_w, src_h, target_w, target_h, slice_cfg)

    out = Image.new(img.mode, (target_w, target_h))
    src_x = (0, src_l, src_w - src_r, src_w)
    src_y = (0, src_t, src_h - src_b, src_h)
    dst_x = (0, dst_l, target_w - dst_r, target_w)
    dst_y = (0, dst_t, target_h - dst_b, target_h)

    for row in range(3):
        sy0, sy1 = src_y[row], src_y[row + 1]
        dy0, dy1 = dst_y[row], dst_y[row + 1]
        sh, dh = sy1 - sy0, dy1 - dy0
        if sh <= 0 or dh <= 0:
            continue
        for col in range(3):
            sx0, sx1 = src_x[col], src_x[col + 1]
            dx0, dx1 = dst_x[col], dst_x[col + 1]
            sw, dw = sx1 - sx0, dx1 - dx0
            if sw <= 0 or dw <= 0:
                continue
            patch = img.crop((sx0, sy0, sx1, sy1))
            if (sw, sh) != (dw, dh):
                patch = patch.resize((dw, dh), Image.Resampling.LANCZOS)
            out.paste(patch, (dx0, dy0))
    return out


def _is_nine_slice(slice_cfg: dict[str, Any] | None) -> bool:
    return isinstance(slice_cfg, dict) and str(slice_cfg.get("type", "")).strip().lower() == "9-slice"


def _check_and_prepare_layer(
    src_path: Path,
    target_w: int,
    target_h: int,
    *,
    alpha_threshold: int = 16,
    enforce_tight: bool = False,
    is_full_canvas: bool = False,
    slice_cfg: dict[str, Any] | None = None,
) -> tuple[Image.Image, str | None, bool, tuple[int, int]]:
    """Load hi-res PNG, verify/trim pad=0 tight bounds, and scale via LANCZOS or 9-Slice to 1:1.

    Preserves RGB mode for opaque RGB source layers (e.g. pure scene backgrounds).
    Returns (scaled_image, tight_crop_warning, nine_slice_applied, trimmed_source_size).
    """
    warning: str | None = None
    nine_slice_applied = False
    with Image.open(src_path) as raw:
        is_opaque_rgb = raw.mode == "RGB" and "transparency" not in raw.info
        if is_opaque_rgb:
            im = raw.convert("RGB")
            src_size = im.size
            if im.size != (target_w, target_h):
                if _is_nine_slice(slice_cfg):
                    im = _resize_nine_slice(im, target_w, target_h, slice_cfg or {})
                    nine_slice_applied = True
                else:
                    im = im.resize((target_w, target_h), Image.Resampling.LANCZOS)
            return im, None, nine_slice_applied, src_size

        im = raw.convert("RGBA")
        w, h = im.size
        alpha = np.array(im.getchannel("A"), dtype=np.uint8)
        has_transparency = bool((alpha <= alpha_threshold).any())

        if has_transparency and not is_full_canvas:
            ys, xs = np.nonzero(alpha > alpha_threshold)
            if ys.size == 0:
                raise ValueError(f"{src_path.name}: layer image is completely transparent")
            x0, y0 = int(xs.min()), int(ys.min())
            x1, y1 = int(xs.max()) + 1, int(ys.max()) + 1
            if x0 > 0 or y0 > 0 or x1 < w or y1 < h:
                msg = (
                    f"{src_path.name}: non-zero transparent border detected "
                    f"(left={x0}, top={y0}, right={w - x1}, bottom={h - y1})"
                )
                if enforce_tight:
                    raise ValueError(f"{msg}; --enforce-tight requires pad=0 source PNGs")
                warning = f"{msg}; auto-trimmed to pad=0 before 1:1 scaling"
                im = im.crop((x0, y0, x1, y1))

        src_size = im.size
        if im.size != (target_w, target_h):
            if _is_nine_slice(slice_cfg):
                im = _resize_nine_slice(im, target_w, target_h, slice_cfg or {})
                nine_slice_applied = True
            else:
                im = im.resize((target_w, target_h), Image.Resampling.LANCZOS)
        return im, warning, nine_slice_applied, src_size


def _parse_shadow_color(value: Any) -> tuple[int, int, int, int]:
    """Parse #RRGGBB, #RRGGBBAA, rgb(...), or rgba(...) into (r, g, b, a)."""
    if not isinstance(value, str) or not value.strip():
        return (0, 0, 0, 56)
    raw = value.strip()
    m_hex = re.fullmatch(r"#?([0-9a-fA-F]{6})([0-9a-fA-F]{2})?", raw)
    if m_hex:
        h6 = m_hex.group(1)
        h2 = m_hex.group(2)
        return (
            int(h6[0:2], 16),
            int(h6[2:4], 16),
            int(h6[4:6], 16),
            int(h2, 16) if h2 else 255,
        )
    m_rgba = re.fullmatch(
        r"rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)(?:\s*,\s*([0-9.]+))?\s*\)",
        raw,
        flags=re.IGNORECASE,
    )
    if m_rgba:
        r = max(0, min(255, int(round(float(m_rgba.group(1))))))
        g = max(0, min(255, int(round(float(m_rgba.group(2))))))
        b = max(0, min(255, int(round(float(m_rgba.group(3))))))
        a_raw = m_rgba.group(4)
        if a_raw is None:
            a = 255
        else:
            af = float(a_raw)
            a = max(0, min(255, int(round(af * 255.0 if af <= 1.0 else af))))
        return (r, g, b, a)
    return (0, 0, 0, 56)


def _composite_clipped(canvas: Image.Image, patch: Image.Image, x: int, y: int) -> None:
    """Alpha-composite patch onto canvas clipping negative/out-of-bounds edges."""
    rgba = patch if patch.mode == "RGBA" else patch.convert("RGBA")
    cx0 = max(0, x)
    cy0 = max(0, y)
    cx1 = min(canvas.width, x + rgba.width)
    cy1 = min(canvas.height, y + rgba.height)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    if (cx0, cy0, cx1, cy1) != (x, y, x + rgba.width, y + rgba.height):
        rgba = rgba.crop((cx0 - x, cy0 - y, cx1 - x, cy1 - y))
    canvas.alpha_composite(rgba, (cx0, cy0))


def _composite_with_shadow(
    canvas: Image.Image,
    layer_img: Image.Image,
    x: int,
    y: int,
    shadow_cfg: dict[str, Any],
) -> None:
    """Composite a soft Gaussian drop shadow underneath layer_img onto RGBA canvas."""
    rgba = layer_img.convert("RGBA")
    off_x = int(round(float(shadow_cfg.get("offsetX", 0))))
    off_y = int(round(float(shadow_cfg.get("offsetY", 4))))
    blur = max(0.0, float(shadow_cfg.get("blur", 8)))
    sr, sg, sb, sa = _parse_shadow_color(shadow_cfg.get("color", "rgba(0,0,0,0.22)"))

    if sa > 0:
        pad = int(math.ceil(blur * 3.0)) + 2
        alpha_src = rgba.getchannel("A")
        padded_alpha = Image.new("L", (rgba.width + 2 * pad, rgba.height + 2 * pad), 0)
        padded_alpha.paste(alpha_src, (pad, pad))
        if blur > 0.0:
            padded_alpha = padded_alpha.filter(ImageFilter.GaussianBlur(radius=blur))
        if sa < 255:
            alpha_arr = (np.array(padded_alpha, dtype=np.float32) * (sa / 255.0)).clip(0, 255).astype(np.uint8)
            padded_alpha = Image.fromarray(alpha_arr, mode="L")
        shadow_patch = Image.new("RGBA", padded_alpha.size, (sr, sg, sb, 0))
        shadow_patch.putalpha(padded_alpha)
        _composite_clipped(canvas, shadow_patch, x + off_x - pad, y + off_y - pad)

    _composite_clipped(canvas, rgba, x, y)


def _collect_bitmap_fonts(
    project_root: Path | None,
    texts: list[dict[str, Any]],
    base_dir: Path,
) -> dict[str, Any]:
    """Resolve and serialize bitmap font metadata referenced by texts[] for HTML preview."""
    fonts: dict[str, Any] = {}
    if project_root is None:
        return fonts
    for entry in texts:
        if not isinstance(entry, dict):
            continue
        font_ref = entry.get("font")
        if not isinstance(font_ref, str) or not font_ref.strip() or font_ref in fonts:
            continue
        resolved = resolve_bitmap_font(project_root, font_ref)
        if resolved is None:
            continue
        fnt_path, png_path = resolved
        fnt_data = parse_fnt(fnt_path)
        rel_src = os.path.relpath(png_path, base_dir).replace(os.sep, "/")
        compact_chars: dict[str, list[int]] = {}
        for cid, ch in fnt_data["chars"].items():
            compact_chars[str(cid)] = [
                ch["x"],
                ch["y"],
                ch["width"],
                ch["height"],
                ch["xoffset"],
                ch["yoffset"],
                ch["xadvance"],
            ]
        fonts[font_ref] = {
            "src": rel_src,
            "lineHeight": int(fnt_data["lineHeight"]),
            "base": int(fnt_data["base"]),
            "scaleW": int(fnt_data["scaleW"]),
            "scaleH": int(fnt_data["scaleH"]),
            "chars": compact_chars,
        }
    return fonts


def _draw_texts(
    canvas: Image.Image,
    texts: list[dict[str, Any]],
    project_root: Path | None = None,
) -> Image.Image:
    out = canvas.copy()
    draw = ImageDraw.Draw(out)
    font_cache: dict[str, tuple[dict[str, Any], Image.Image] | None] = {}
    for entry in texts:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text") or "")
        if not text:
            continue
        raw_fs = entry.get("fontSize") if is_num(entry.get("fontSize")) else entry.get("font_size")
        font_size = float(raw_fs) if is_num(raw_fs) else 36.0
        font_ref = entry.get("font")
        if isinstance(font_ref, str) and font_ref.strip() and project_root is not None:
            if font_ref not in font_cache:
                resolved = resolve_bitmap_font(project_root, font_ref)
                if resolved is not None:
                    fnt_path, png_path = resolved
                    font_cache[font_ref] = (parse_fnt(fnt_path), Image.open(png_path).convert("RGBA"))
                else:
                    font_cache[font_ref] = None
            cached = font_cache[font_ref]
            if cached is not None:
                fnt_data, atlas_im = cached
                raw_ls = entry.get("letterSpacing") if is_num(entry.get("letterSpacing")) else 0.0
                rendered = render_bitmap_text(text, fnt_data, atlas_im, font_size, letter_spacing=float(raw_ls))
                cx_val, cy_val = entry.get("centerX"), entry.get("centerY")
                if is_num(cx_val) and is_num(cy_val):
                    px = int(round(float(cx_val) - rendered.width / 2.0))
                    py = int(round(float(cy_val) - rendered.height / 2.0))
                else:
                    x_val, y_val = entry.get("x"), entry.get("y")
                    px = int(round(float(x_val) if is_num(x_val) else 0.0))
                    py = int(round(float(y_val) if is_num(y_val) else 0.0))
                _composite_clipped(out, rendered, px, py)
                continue

        font = load_font(int(round(font_size)))
        fill = str(entry.get("color") or entry.get("fill") or "#FFFFFF")
        raw_sw = entry.get("strokeWidth") if is_num(entry.get("strokeWidth")) else entry.get("stroke_width")
        stroke_width = max(0, int(round(float(raw_sw)))) if is_num(raw_sw) else 0
        stroke_fill = (
            str(entry.get("strokeColor") or entry.get("stroke_color") or entry.get("stroke") or "#000000")
            if stroke_width > 0
            else None
        )

        cx_val, cy_val = entry.get("centerX"), entry.get("centerY")
        if is_num(cx_val) and is_num(cy_val):
            draw.text(
                (float(cx_val), float(cy_val)),
                text,
                font=font,
                fill=fill,
                anchor="mm",
                stroke_width=stroke_width,
                stroke_fill=stroke_fill,
            )
        else:
            x_val = entry.get("x")
            y_val = entry.get("y")
            draw.text(
                (float(x_val) if is_num(x_val) else 0.0, float(y_val) if is_num(y_val) else 0.0),
                text,
                font=font,
                fill=fill,
                stroke_width=stroke_width,
                stroke_fill=stroke_fill,
            )
    return out


def _make_comparison(
    orig: Image.Image | None,
    rebuilt_no_text: Image.Image,
    rebuilt_with_text: Image.Image,
) -> Image.Image:
    panels: list[tuple[str, Image.Image]] = []
    if orig is not None:
        panels.append(("Original", orig.convert("RGB")))
    panels.append(("Rebuilt (Pure PNGs)", rebuilt_no_text.convert("RGB")))
    panels.append(("Rebuilt + Text", rebuilt_with_text.convert("RGB")))

    w, h = rebuilt_no_text.size
    header_h = 56
    gap = 12
    total_w = w * len(panels) + gap * (len(panels) - 1)
    strip = Image.new("RGB", (total_w, h + header_h), (24, 26, 32))
    draw = ImageDraw.Draw(strip)
    font = load_font(28)

    for idx, (title, img) in enumerate(panels):
        x0 = idx * (w + gap)
        strip.paste(img, (x0, header_h))
        draw.text((x0 + w / 2, header_h / 2), title, font=font, fill=(240, 244, 250), anchor="mm")
    return strip


def _auto_zoom_rois(
    layers: list[dict[str, Any]], canvas_w: int, canvas_h: int
) -> list[dict[str, Any]]:
    """Automatically choose up to 3 critical small/thin/HUD regions for zoom verification."""
    non_bg = [
        layer
        for layer in layers
        if not (
            int(layer["x"]) == 0
            and int(layer["y"]) == 0
            and int(layer["width"]) >= canvas_w - 4
            and int(layer["height"]) >= canvas_h - 4
        )
    ]
    if not non_bg:
        return []

    rois: list[dict[str, Any]] = []

    # 1. Top HUD strip (if elements exist in top 18% of canvas).
    top_items = [l for l in non_bg if int(l["y"]) < canvas_h * 0.18]
    if top_items:
        x0 = max(0, min(int(l["x"]) for l in top_items) - 12)
        y0 = max(0, min(int(l["y"]) for l in top_items) - 12)
        x1 = min(canvas_w, max(int(l["x"]) + int(l["width"]) for l in top_items) + 12)
        y1 = min(canvas_h, max(int(l["y"]) + int(l["height"]) for l in top_items) + 12)
        rois.append({"name": "top_hud", "roi": [x0, y0, x1 - x0, y1 - y0], "scale": 2})

    # 2. Smallest icons / badges (by area).
    by_area = sorted(non_bg, key=lambda l: int(l["width"]) * int(l["height"]))
    small = by_area[0]
    pad = 24
    sx0 = max(0, int(small["x"]) - pad)
    sy0 = max(0, int(small["y"]) - pad)
    sx1 = min(canvas_w, int(small["x"]) + int(small["width"]) + pad)
    sy1 = min(canvas_h, int(small["y"]) + int(small["height"]) + pad)
    rois.append({"name": f"small_{small['id']}", "roi": [sx0, sy0, sx1 - sx0, sy1 - sy0], "scale": 3})

    # 3. Thinnest wide control/button (highest aspect ratio w/h or mid/bottom button).
    wide = sorted(
        non_bg,
        key=lambda l: -(int(l["width"]) / max(1, int(l["height"]))),
    )[0]
    if wide["id"] != small["id"]:
        wx0 = max(0, int(wide["x"]) - 16)
        wy0 = max(0, int(wide["y"]) - 16)
        wx1 = min(canvas_w, int(wide["x"]) + int(wide["width"]) + 16)
        wy1 = min(canvas_h, int(wide["y"]) + int(wide["height"]) + 16)
        rois.append({"name": f"thin_{wide['id']}", "roi": [wx0, wy0, wx1 - wx0, wy1 - wy0], "scale": 2})

    return rois


def _save_zoom_verifications(
    orig: Image.Image,
    rebuilt: Image.Image,
    rois: list[dict[str, Any]],
    out_dir: Path,
) -> list[str]:
    written: list[str] = []
    w, h = orig.size
    font = load_font(20)
    for idx, spec in enumerate(rois):
        raw_name = str(spec.get("name", f"roi_{idx + 1}"))
        safe_name = "".join(c if c.isalnum() or c in "_-" else "_" for c in raw_name)
        rx, ry, rw, rh = (int(v) for v in spec["roi"])
        x0 = max(0, min(rx, w - 1))
        y0 = max(0, min(ry, h - 1))
        x1 = max(x0 + 1, min(rx + rw, w))
        y1 = max(y0 + 1, min(ry + rh, h))
        scale = max(1, int(spec.get("scale", 2)))
        crop_o = orig.convert("RGB").crop((x0, y0, x1, y1))
        crop_r = rebuilt.convert("RGB").crop((x0, y0, x1, y1))
        zw = max(1, (x1 - x0) * scale)
        zh = max(1, (y1 - y0) * scale)
        up_o = crop_o.resize((zw, zh), Image.Resampling.NEAREST)
        up_r = crop_r.resize((zw, zh), Image.Resampling.NEAREST)

        bar_h = 34
        sep_h = 6
        top_title = f"TOP: Original [{x0},{y0} {x1 - x0}x{y1 - y0}] @{scale}x"
        bot_title = f"BOTTOM: Rebuilt [{safe_name}]"
        measure_draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        needed_w = int(
            math.ceil(
                max(
                    measure_draw.textlength(top_title, font=font),
                    measure_draw.textlength(bot_title, font=font),
                )
            )
        ) + 24
        canvas_w = max(zw, needed_w)
        x_pad = (canvas_w - zw) // 2

        out = Image.new("RGB", (canvas_w, bar_h + zh + sep_h + bar_h + zh), (20, 22, 28))
        draw = ImageDraw.Draw(out)
        draw.text((10, bar_h // 2), top_title, font=font, fill=(140, 235, 255), anchor="lm")
        out.paste(up_o, (x_pad, bar_h))
        draw.rectangle([0, bar_h + zh, canvas_w, bar_h + zh + sep_h], fill=(255, 70, 130))
        draw.text((10, bar_h + zh + sep_h + bar_h // 2), bot_title, font=font, fill=(160, 255, 160), anchor="lm")
        out.paste(up_r, (x_pad, bar_h + zh + sep_h + bar_h))

        dest = out_dir / f"zoom_verify_{safe_name}.png"
        out.save(dest, format="PNG")
        written.append(dest.name)
    return written


def _compute_metrics(orig: Image.Image, rebuilt: Image.Image) -> dict[str, float]:
    a = np.array(orig.convert("RGB"), dtype=np.float32)
    b = np.array(rebuilt.convert("RGB"), dtype=np.float32)
    diff = np.abs(a - b)
    mae = float(diff.mean())
    mse = float(((a - b) ** 2).mean())
    psnr = 99.99 if mse <= 1e-9 else float(20.0 * math.log10(255.0 / math.sqrt(mse)))
    return {
        "mae": round(mae, 3),
        "max_channel_error": round(float(diff.max()), 1),
        "psnr_db": round(psnr, 2),
    }


def _unity_cocos_coords(
    layers: list[dict[str, Any]], canvas_w: int, canvas_h: int
) -> list[dict[str, Any]]:
    rows = []
    half_w = canvas_w / 2.0
    half_h = canvas_h / 2.0
    for layer in sorted(layers, key=lambda item: (int(item.get("zIndex", 0)), str(item.get("id", "")))):
        x = float(layer["x"])
        y = float(layer["y"])
        w = float(layer["width"])
        h = float(layer["height"])
        cx = float(layer.get("centerX", x + w / 2.0))
        cy = float(layer.get("centerY", y + h / 2.0))
        rows.append(
            {
                "id": layer["id"],
                "zIndex": int(layer.get("zIndex", 0)),
                "file": str(layer.get("file") or f"layers_1to1/{layer['id']}.png"),
                "anchoredX": round(cx - half_w, 2),
                "anchoredY": round(half_h - cy, 2),
                "sizeDelta": [round(w, 2), round(h, 2)],
            }
        )
    return rows


def _safe_json_for_script(obj: Any) -> str:
    return (
        json.dumps(obj, ensure_ascii=False, indent=2)
        .replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _normalize_shared_ref(ref: str, state: Any = None) -> str:
    cleaned = ref.strip()
    if cleaned.lower().endswith(".png"):
        cleaned = cleaned[:-4]
    if "@" in cleaned:
        comp, _, ref_state = cleaned.partition("@")
        comp_name = Path(comp).name
        return f"{comp_name}@{ref_state}" if ref_state else comp_name
    base = Path(cleaned).name
    if isinstance(state, str) and state.strip():
        return f"{base}@{state.strip()}"
    return base


def _load_html_template(default_name: str, template_path: Path | None = None) -> str:
    path = template_path.resolve() if template_path is not None else (VERIFICATION_TEMPLATES_DIR / default_name)
    if not path.is_file():
        raise FileNotFoundError(f"HTML verification template not found: {path}")
    return path.read_text(encoding="utf-8")


def _single_pass_replace(tpl: str, replacements: dict[str, str]) -> str:
    """Substitute template markers in one pass so injected values are never re-expanded."""
    if not replacements:
        return tpl
    pattern = re.compile("|".join(re.escape(k) for k in sorted(replacements, key=len, reverse=True)))
    return pattern.sub(lambda m: replacements[m.group(0)], tpl)


def _shared_preview_tokens() -> dict[str, str]:
    tokens: dict[str, str] = {}
    css_file = VERIFICATION_TEMPLATES_DIR / "_shared_preview.css"
    js_file = VERIFICATION_TEMPLATES_DIR / "_shared_preview.js"
    if css_file.is_file():
        tokens["/*__SHARED_PREVIEW_CSS__*/"] = css_file.read_text(encoding="utf-8")
    if js_file.is_file():
        tokens["/*__SHARED_PREVIEW_JS__*/"] = js_file.read_text(encoding="utf-8")
    return tokens


def _render_offline_html(
    layout_inline: dict[str, Any],
    orig_rel_url: str | None,
    *,
    template_path: Path | None = None,
) -> str:
    """Build a 100% offline file://-compatible preview HTML (inline layoutData, zero fetch())."""
    tpl = _load_html_template("rebuilt_preview.html", template_path)
    if "/*__LAYOUT_DATA_JSON__*/null" not in tpl:
        raise ValueError("rebuilt_preview template missing placeholder: /*__LAYOUT_DATA_JSON__*/null")
    payload = _safe_json_for_script(layout_inline)
    orig_js = _safe_json_for_script(orig_rel_url)
    screen_id = layout_inline.get("screen_id")
    title = f"1:1 Rebuilt Layer Preview — {screen_id} (Offline)" if screen_id else "1:1 Rebuilt Layer Preview (Offline)"
    return _single_pass_replace(
        tpl,
        {
            **_shared_preview_tokens(),
            "__TITLE__": html.escape(title, quote=True),
            "/*__LAYOUT_DATA_JSON__*/null": payload,
            "/*__ORIG_URL_JSON__*/null": orig_js,
        },
    )


def _render_overview_html(
    overview_payload: dict[str, Any],
    *,
    template_path: Path | None = None,
) -> str:
    """Build a 100% offline file://-safe multi-page live assembly + shared pool overview HTML."""
    tpl = _load_html_template("all_pages_overview.html", template_path)
    if "/*__OVERVIEW_DATA_JSON__*/null" not in tpl:
        raise ValueError("all_pages_overview template missing placeholder: /*__OVERVIEW_DATA_JSON__*/null")
    payload = _safe_json_for_script(overview_payload)
    summary = overview_payload.get("summary") or {}
    proj = summary.get("project_name") or "UI Project"
    n_pages = summary.get("total_pages", 0)
    n_shared = summary.get("shared_assets", 0)
    title = f"{proj} — {n_pages} Pages Live Preview & {n_shared} Shared Assets (Offline)"
    return _single_pass_replace(
        tpl,
        {
            **_shared_preview_tokens(),
            "__TITLE__": html.escape(title, quote=True),
            "/*__OVERVIEW_DATA_JSON__*/null": payload,
        },
    )


def build_overview(
    index_layout_path: Path,
    out_html_path: Path,
    *,
    project: Path | None = None,
    shared_library: Path | None = None,
    template_path: Path | None = None,
) -> dict[str, Any]:
    """Build one self-contained offline multi-page live preview & shared pool HTML."""
    index_layout_path = index_layout_path.resolve()
    out_html_path = out_html_path.resolve()
    project_root = project.resolve() if project is not None else index_layout_path.parent.resolve()

    index_data = json.loads(index_layout_path.read_text(encoding="utf-8"))
    if not isinstance(index_data, dict):
        raise ValueError("overview index layout.json must be a JSON object")

    raw_pages = index_data.get("pages")
    if isinstance(raw_pages, list) and raw_pages:
        page_entries = raw_pages
    elif isinstance(index_data.get("layers"), list):
        rel_index = index_layout_path.relative_to(project_root).as_posix() if index_layout_path.is_relative_to(project_root) else index_layout_path.name
        page_entries = [
            {
                "page_id": str(index_data.get("screen_id") or index_layout_path.parent.name),
                "layout_path": rel_index,
                "source": index_data.get("source"),
            }
        ]
    else:
        raise ValueError("overview index layout.json must contain a non-empty 'pages' list")

    out_parent = out_html_path.parent
    out_parent.mkdir(parents=True, exist_ok=True)

    def _rel(target: Path) -> str:
        return os.path.relpath(target.resolve(), out_parent).replace(os.sep, "/")

    pages_payload: list[dict[str, Any]] = []
    page_order: list[str] = []
    shared_usage: dict[str, dict[str, Any]] = {}
    total_layers = 0
    total_shared_instances = 0
    mae_wt_values: list[float] = []
    psnr_wt_values: list[float] = []

    for entry in page_entries:
        if not isinstance(entry, dict):
            continue
        layout_rel = entry.get("layout_path")
        page_layout_path = project_file(project_root, layout_rel)
        if not page_layout_path.is_file():
            raise FileNotFoundError(f"page layout.json not found for entry {entry!r}")

        page_data = json.loads(page_layout_path.read_text(encoding="utf-8"))
        canvas = page_data.get("canvas") or {}
        canvas_w = int(canvas.get("width", 0))
        canvas_h = int(canvas.get("height", 0))
        if canvas_w <= 0 or canvas_h <= 0:
            raise ValueError(f"{page_layout_path}: invalid canvas dimensions")

        page_id = str(entry.get("page_id") or entry.get("screen_id") or page_data.get("screen_id") or page_layout_path.parent.name)
        page_order.append(page_id)

        orig_ref = page_data.get("source") or entry.get("source")
        resolved_orig: Path | None = None
        if isinstance(orig_ref, str) and orig_ref.strip():
            try:
                resolved_orig = resolve_v3_path(project_root, orig_ref, page_layout_path.parent, page_id, must_exist=True)
            except (FileNotFoundError, ValueError):
                resolved_orig = None

        ver_dir = page_layout_path.parent / "verification"
        report_path = ver_dir / "verification_report.json"
        metrics: dict[str, Any] = {}
        warnings_count = 0
        layout_sha256: str | None = None
        if report_path.is_file():
            try:
                rep = json.loads(report_path.read_text(encoding="utf-8"))
                if isinstance(rep, dict):
                    metrics = rep.get("metrics") or {}
                    warnings_count = len(rep.get("tight_crop_warnings") or [])
                    layout_sha256 = rep.get("layout_sha256")
            except (OSError, json.JSONDecodeError):
                pass

        wt_m = metrics.get("with_text_vs_orig") or metrics.get("no_text_vs_orig")
        if isinstance(wt_m, dict):
            if "mae" in wt_m:
                mae_wt_values.append(float(wt_m["mae"]))
            if "psnr_db" in wt_m:
                psnr_wt_values.append(float(wt_m["psnr_db"]))

        preview_html_path = ver_dir / "rebuilt_preview.html"
        comp_png_path = ver_dir / "comparison_side_by_side.png"

        raw_layers = page_data.get("layers") or []
        sorted_layers = sorted(
            enumerate(raw_layers),
            key=lambda pair: (int(pair[1].get("zIndex", 0)), pair[0]),
        )
        inline_layers: list[dict[str, Any]] = []
        page_shared_refs: set[str] = set()
        page_shared_count = 0

        for _, layer in sorted_layers:
            layer_id = str(layer["id"])
            file_ref = str(layer.get("file") or f"layers_1to1/{layer_id}.png")
            resolved_png: Path | None = None
            try:
                resolved_png = resolve_v3_path(project_root, file_ref, page_layout_path.parent, page_id, must_exist=True)
            except (FileNotFoundError, ValueError):
                fallback_cand = (page_layout_path.parent / "layers_1to1" / Path(file_ref).name).resolve()
                if fallback_cand.is_relative_to(project_root) and fallback_cand.is_file():
                    resolved_png = fallback_cand
            if resolved_png is not None:
                preview_src = _rel(resolved_png)
            else:
                preview_src = _rel(page_layout_path.parent / file_ref)

            x = int(round(float(layer["x"])))
            y = int(round(float(layer["y"])))
            w = int(round(float(layer["width"])))
            h = int(round(float(layer["height"])))
            shared_ref = layer.get("shared_ref")
            if isinstance(shared_ref, str) and shared_ref.strip():
                page_shared_count += 1
                norm_ref = _normalize_shared_ref(shared_ref)
                page_shared_refs.add(norm_ref)
                usage = shared_usage.setdefault(
                    norm_ref,
                    {"pages": set(), "instances": 0, "per_page_counts": {}, "fallback_src": preview_src},
                )
                usage["pages"].add(page_id)
                usage["instances"] += 1
                usage["per_page_counts"][page_id] = usage["per_page_counts"].get(page_id, 0) + 1

            inline_layers.append(
                {
                    **layer,
                    "x": x,
                    "y": y,
                    "width": w,
                    "height": h,
                    "centerX": layer.get("centerX", round(x + w / 2.0, 2)),
                    "centerY": layer.get("centerY", round(y + h / 2.0, 2)),
                    "previewSrc": preview_src,
                }
            )

        texts = page_data.get("texts") or []
        layer_count = len(inline_layers)
        total_layers += layer_count
        total_shared_instances += page_shared_count

        pages_payload.append(
            {
                "page_id": page_id,
                "canvas": {"width": canvas_w, "height": canvas_h},
                "origUrl": _rel(resolved_orig) if resolved_orig is not None else None,
                "origName": resolved_orig.name if resolved_orig is not None else None,
                "previewHref": _rel(preview_html_path) if preview_html_path.is_file() else None,
                "comparisonSrc": _rel(comp_png_path) if comp_png_path.is_file() else None,
                "layoutHref": _rel(page_layout_path),
                "layerCount": layer_count,
                "sharedCount": page_shared_count,
                "uniqueCount": layer_count - page_shared_count,
                "textCount": len(texts),
                "sharedRefs": sorted(page_shared_refs),
                "metrics": metrics,
                "warnings": warnings_count,
                "layoutSha256": layout_sha256,
                "groups": page_data.get("groups") or [],
                "layers": inline_layers,
                "texts": texts,
            }
        )

    # Load shared asset library (explicit or auto-detected)
    resolved_lib: Path | None = None
    if shared_library is not None:
        resolved_lib = shared_library.resolve()
        if not resolved_lib.is_file():
            raise FileNotFoundError(f"shared library not found: {shared_library}")
    else:
        auto_lib = project_root / "contracts" / "asset-library.json"
        if auto_lib.is_file():
            resolved_lib = auto_lib.resolve()

    shared_assets_payload: list[dict[str, Any]] = []
    consumed_usage_keys: set[str] = set()
    order_rank = {pid: idx for idx, pid in enumerate(page_order)}

    def _collect_usage(norm_id: str) -> dict[str, Any]:
        if "@" in norm_id:
            if norm_id in shared_usage:
                consumed_usage_keys.add(norm_id)
                return shared_usage[norm_id]
            return {}
        merged_pages: set[str] = set()
        merged_counts: dict[str, int] = {}
        merged_instances = 0
        fallback = ""
        prefix = f"{norm_id}@"
        for k, u in shared_usage.items():
            if k == norm_id or k.startswith(prefix):
                consumed_usage_keys.add(k)
                merged_pages.update(u.get("pages") or set())
                merged_instances += int(u.get("instances") or 0)
                for p, cnt in (u.get("per_page_counts") or {}).items():
                    merged_counts[p] = merged_counts.get(p, 0) + int(cnt)
                if not fallback:
                    fallback = str(u.get("fallback_src") or "")
        if merged_instances == 0 and not merged_pages:
            return {}
        return {"pages": merged_pages, "instances": merged_instances, "per_page_counts": merged_counts, "fallback_src": fallback}

    if resolved_lib is not None:
        lib_data = json.loads(resolved_lib.read_text(encoding="utf-8"))
        lib_assets = lib_data.get("assets") if isinstance(lib_data, dict) else []
        if isinstance(lib_assets, list):
            for item in lib_assets:
                if not isinstance(item, dict):
                    continue
                comp_id = str(item.get("component_id") or item.get("name") or "").strip()
                if not comp_id:
                    continue
                norm_id = _normalize_shared_ref(comp_id, item.get("state"))
                base_id = norm_id.partition("@")[0]

                raw_path = str(item.get("path") or "")
                cand_paths: list[Path] = []
                if raw_path:
                    cand_paths.append((resolved_lib.parent / raw_path).resolve())
                    cand_paths.append((project_root / raw_path).resolve())
                cand_paths.append((project_root / "assets" / "shared" / "layers" / f"{base_id}.png").resolve())
                resolved_img = next((p for p in cand_paths if p.is_relative_to(project_root) and p.is_file()), None)

                usage = _collect_usage(norm_id)
                if resolved_img is not None:
                    preview_src = _rel(resolved_img)
                    display_path = resolved_img.relative_to(project_root).as_posix()
                else:
                    preview_src = str(usage.get("fallback_src") or raw_path)
                    display_path = raw_path or preview_src

                used_pages_set = set(usage.get("pages") or set())
                for p in item.get("used_in_pages") or []:
                    if isinstance(p, str) and p in order_rank:
                        used_pages_set.add(p)
                used_pages = sorted(used_pages_set, key=lambda pid: order_rank.get(pid, 9999))
                per_page_counts = dict(usage.get("per_page_counts") or {})
                reuse_count = int(usage.get("instances") or len(used_pages))

                shared_assets_payload.append(
                    {
                        "component_id": norm_id,
                        "previewSrc": preview_src,
                        "displayPath": display_path,
                        "dimensions": item.get("dimensions"),
                        "category": item.get("category") or "",
                        "slice_type": item.get("slice_type") or "",
                        "donor_page": item.get("donor_page") or item.get("origin") or "",
                        "used_in_pages": used_pages,
                        "page_count": len(used_pages),
                        "reuse_count": reuse_count,
                        "per_page_counts": per_page_counts,
                    }
                )

    # Add any shared_ref found in pages that wasn't matched to an entry in asset-library.json
    for norm_id, usage in sorted(shared_usage.items()):
        if norm_id in consumed_usage_keys:
            continue
        cand = resolve_shared_ref_file(project_root, norm_id)
        dims = None
        if cand is not None and cand.is_file():
            preview_src = _rel(cand)
            display_path = cand.resolve().relative_to(project_root).as_posix()
            try:
                with Image.open(cand) as im:
                    dims = [im.width, im.height]
            except OSError:
                pass
        else:
            preview_src = str(usage.get("fallback_src") or "")
            display_path = preview_src
        used_pages = sorted(usage["pages"], key=lambda pid: order_rank.get(pid, 9999))
        shared_assets_payload.append(
            {
                "component_id": norm_id,
                "previewSrc": preview_src,
                "displayPath": display_path,
                "dimensions": dims,
                "category": "",
                "slice_type": "",
                "donor_page": used_pages[0] if used_pages else "",
                "used_in_pages": used_pages,
                "page_count": len(used_pages),
                "reuse_count": int(usage["instances"]),
                "per_page_counts": dict(usage["per_page_counts"]),
            }
        )

    reuse_rate = round((total_shared_instances / total_layers) * 100.0, 1) if total_layers > 0 else 0.0
    summary = {
        "project_name": project_root.name,
        "total_pages": len(pages_payload),
        "shared_assets": len(shared_assets_payload),
        "total_layers": total_layers,
        "shared_instances": total_shared_instances,
        "unique_instances": total_layers - total_shared_instances,
        "reuse_rate_pct": reuse_rate,
        "avg_mae_with_text": round(sum(mae_wt_values) / len(mae_wt_values), 2) if mae_wt_values else None,
        "avg_psnr_with_text": round(sum(psnr_wt_values) / len(psnr_wt_values), 2) if psnr_wt_values else None,
    }
    all_texts_for_overview: list[dict[str, Any]] = [
        t for p in pages_payload for t in (p.get("texts") or []) if isinstance(t, dict)
    ]
    overview_payload = {
        "schema_version": 1,
        "summary": summary,
        "pages": pages_payload,
        "shared_assets": shared_assets_payload,
        "bitmapFonts": _collect_bitmap_fonts(project_root, all_texts_for_overview, out_parent),
    }
    out_html_path.write_text(
        _render_overview_html(overview_payload, template_path=template_path),
        encoding="utf-8",
    )
    snapshot_info: dict[str, Any] = {}
    try:
        l_hash, i_hash = layout_snapshot(project_root, index_data, layout_dir=index_layout_path.parent)
        snapshot_info = {"layout_sha256": l_hash, "images_sha256": i_hash}
    except (ValueError, OSError) as err:
        snapshot_info = {"snapshot_warning": str(err)}
    try:
        layout_rel_str = index_layout_path.relative_to(project_root).as_posix()
    except ValueError:
        layout_rel_str = str(index_layout_path)
    overview_report_path = out_parent / "verification_report.json"
    overview_report_payload = {
        "schema_version": 1,
        "mode": "direct-layer-split-overview",
        "layout_path": layout_rel_str,
        "out_html": str(out_html_path),
        "summary": summary,
        "page_ids": [p["page_id"] for p in pages_payload],
        **snapshot_info,
    }
    overview_report_path.write_text(
        json.dumps(overview_report_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "schema_version": 1,
        "out_html": str(out_html_path),
        "verification_report": str(overview_report_path),
        "summary": summary,
        "page_ids": [p["page_id"] for p in pages_payload],
        **snapshot_info,
    }


def rebuild_and_verify(
    layout_path: Path,
    hires_dir: Path,
    out_1to1: Path,
    out_dir: Path,
    *,
    orig_path: Path | None = None,
    zoom_rois: str = "auto",
    project: Path | None = None,
    shared_dir: Path | None = None,
    enforce_tight: bool = False,
    template_path: Path | None = None,
) -> dict[str, Any]:
    layout_path = layout_path.resolve()
    hires_dir = hires_dir.resolve()
    out_1to1 = out_1to1.resolve()
    out_dir = out_dir.resolve()
    project_root = project.resolve() if project is not None else None
    if shared_dir is not None:
        resolved_shared_dir: Path | None = shared_dir.resolve()
    else:
        resolved_shared_dir = None
        shared_candidates: list[Path] = []
        if project_root is not None:
            shared_candidates.append(project_root / "assets" / "shared" / "layers")
        shared_candidates.append(layout_path.parent / "assets" / "shared" / "layers")
        if layout_path.parent.parent.name == "pages":
            shared_candidates.append(layout_path.parent.parent.parent / "assets" / "shared" / "layers")
        for candidate in shared_candidates:
            if candidate.is_dir():
                resolved_shared_dir = candidate.resolve()
                break

    data = json.loads(layout_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("canvas"), dict) or not isinstance(data.get("layers"), list):
        raise ValueError("layout.json must contain 'canvas' {width, height} and 'layers' list")

    canvas_w = int(data["canvas"]["width"])
    canvas_h = int(data["canvas"]["height"])
    if canvas_w <= 0 or canvas_h <= 0:
        raise ValueError("canvas width and height must be positive integers")

    layers: list[dict[str, Any]] = data["layers"]
    texts: list[dict[str, Any]] = data.get("texts") or []
    if not layers:
        raise ValueError("layout.json layers list cannot be empty")

    # Resolve original image if provided or referenced by layout.source.
    resolved_orig: Path | None = None
    if orig_path is not None:
        resolved_orig = orig_path.resolve()
        if not resolved_orig.is_file():
            raise FileNotFoundError(f"original image not found: {orig_path}")
    elif isinstance(data.get("source"), str) and data["source"].strip():
        try:
            resolved_orig = resolve_v3_path(project_root, data["source"], layout_path.parent, data.get("screen_id"), must_exist=True)
        except (FileNotFoundError, ValueError):
            resolved_orig = None

    out_1to1.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    sorted_layers = sorted(
        enumerate(layers),
        key=lambda pair: (int(pair[1].get("zIndex", 0)), pair[0]),
    )
    rebuilt_no_text = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    tight_warnings: list[str] = []
    exported_files: dict[str, str] = {}
    exported_specs: dict[Path, tuple[str, tuple[int, int], Path, str]] = {}
    inline_layers: list[dict[str, Any]] = []
    layer_diagnostics: list[dict[str, Any]] = []

    screen_id = data.get("screen_id") if isinstance(data.get("screen_id"), str) else None
    prepared_layers: list[tuple[int, int, int, int, Image.Image, dict[str, Any] | None]] = []
    for idx, (_, layer) in enumerate(sorted_layers):
        layer_id = str(layer["id"])
        x = int(round(float(layer["x"])))
        y = int(round(float(layer["y"])))
        w = int(round(float(layer["width"])))
        h = int(round(float(layer["height"])))
        if w <= 0 or h <= 0:
            raise ValueError(f"layer {layer_id!r}: width and height must be positive")
        src = _resolve_hires(layer, hires_dir, project_root, layout_path.parent, resolved_shared_dir, screen_id=screen_id)
        is_full = x == 0 and y == 0 and w == canvas_w and h == canvas_h
        slice_cfg = layer.get("slice") if isinstance(layer.get("slice"), dict) else None
        scaled, warning, nine_slice_applied, src_size = _check_and_prepare_layer(
            src,
            w,
            h,
            enforce_tight=enforce_tight,
            is_full_canvas=is_full,
            slice_cfg=slice_cfg,
        )
        if warning:
            tight_warnings.append(warning)

        raw_file = str(layer.get("file") or f"{layer_id}.png").replace("\\", "/").lstrip("/")
        if "/layers_1to1/" in f"/{raw_file}":
            rel_out = raw_file.split("layers_1to1/", 1)[1]
        elif raw_file.startswith("layers_1to1/"):
            rel_out = raw_file[len("layers_1to1/"):]
        else:
            rel_out = Path(raw_file).name
        dest_1to1 = (out_1to1 / rel_out).resolve()
        if not dest_1to1.is_relative_to(out_1to1.resolve()):
            raise ValueError(f"layer {layer_id!r} output escapes out_1to1: {layer.get('file')!r}")
        slice_sig = json.dumps(slice_cfg or {}, sort_keys=True)
        if dest_1to1 in exported_specs:
            prev_id, prev_size, prev_src, prev_slice = exported_specs[dest_1to1]
            if prev_size != (w, h):
                raise ValueError(
                    f"layers_1to1 filename collision on {rel_out!r}: layer {layer_id!r} "
                    f"({w}x{h}) conflicts with layer {prev_id!r} ({prev_size[0]}x{prev_size[1]}); "
                    "use unique 'file' names per instance"
                )
            if prev_src != src or prev_slice != slice_sig:
                raise ValueError(
                    f"layers_1to1 filename collision on {rel_out!r}: layer {layer_id!r} "
                    f"(source {src.name!r}) conflicts with layer {prev_id!r} (source {prev_src.name!r}); "
                    "use unique 'file' names per instance"
                )
        else:
            exported_specs[dest_1to1] = (layer_id, (w, h), src, slice_sig)
            dest_1to1.parent.mkdir(parents=True, exist_ok=True)
            scaled.save(dest_1to1, format="PNG")
        exported_files[layer_id] = str(dest_1to1)

        diag: dict[str, Any] = {
            "id": layer_id,
            "file": str(layer.get("file") or rel_out),
            "source_size": [src_size[0], src_size[1]],
            "target_size": [w, h],
            "mode": scaled.mode,
            "nine_slice_applied": nine_slice_applied,
        }
        if nine_slice_applied and slice_cfg is not None:
            diag["slice"] = slice_cfg
        layer_diagnostics.append(diag)

        shadow_cfg = layer.get("shadow") if isinstance(layer.get("shadow"), dict) else None
        if shadow_cfg is not None:
            _composite_with_shadow(rebuilt_no_text, scaled, x, y, shadow_cfg)
        else:
            _composite_clipped(rebuilt_no_text, scaled, x, y)
        prepared_layers.append((int(layer.get("zIndex", 0)), idx, x, y, scaled, shadow_cfg))
        rel_src = os.path.relpath(dest_1to1, out_dir).replace(os.sep, "/")
        inline_layers.append(
            {
                **layer,
                "x": x,
                "y": y,
                "width": w,
                "height": h,
                "centerX": layer.get("centerX", round(x + w / 2.0, 2)),
                "centerY": layer.get("centerY", round(y + h / 2.0, 2)),
                "previewSrc": rel_src,
            }
        )

    has_text_z = any(isinstance(t, dict) and isinstance(t.get("zIndex"), int) for t in texts)
    if has_text_z:
        timeline: list[tuple[int, int, int, str, Any]] = []
        for lz, idx, x, y, scaled, shadow_cfg in prepared_layers:
            timeline.append((lz, 0, idx, "layer", (x, y, scaled, shadow_cfg)))
        for tidx, entry in enumerate(texts):
            if isinstance(entry, dict):
                tz = int(entry["zIndex"]) if isinstance(entry.get("zIndex"), int) else 9000
                timeline.append((tz, 1, tidx, "text", entry))
        timeline.sort(key=lambda item: (item[0], item[1], item[2]))
        rebuilt_with_text = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        for _, _, _, kind, payload in timeline:
            if kind == "layer":
                x, y, scaled, shadow_cfg = payload
                if shadow_cfg is not None:
                    _composite_with_shadow(rebuilt_with_text, scaled, x, y, shadow_cfg)
                else:
                    _composite_clipped(rebuilt_with_text, scaled, x, y)
            else:
                rebuilt_with_text = _draw_texts(rebuilt_with_text, [payload], project_root=project_root)
    else:
        rebuilt_with_text = _draw_texts(rebuilt_no_text, texts, project_root=project_root)

    no_text_path = out_dir / "rebuilt_no_text.png"
    with_text_path = out_dir / "rebuilt_with_text.png"
    rebuilt_no_text.save(no_text_path, format="PNG")
    rebuilt_with_text.save(with_text_path, format="PNG")

    orig_im: Image.Image | None = None
    orig_rel_url: str | None = None
    if resolved_orig is not None:
        orig_im = Image.open(resolved_orig).convert("RGBA")
        if orig_im.size != (canvas_w, canvas_h):
            raise ValueError(
                f"original image size {orig_im.size} does not match canvas {(canvas_w, canvas_h)}"
            )
        orig_rel_url = os.path.relpath(resolved_orig, out_dir).replace(os.sep, "/")

    comparison = _make_comparison(orig_im, rebuilt_no_text, rebuilt_with_text)
    comparison_path = out_dir / "comparison_side_by_side.png"
    comparison.save(comparison_path, format="PNG")

    zoom_files: list[str] = []
    if orig_im is not None and zoom_rois.lower() != "none":
        if zoom_rois.lower() == "auto":
            roi_specs = _auto_zoom_rois(layers, canvas_w, canvas_h)
        else:
            roi_specs = json.loads(Path(zoom_rois).read_text(encoding="utf-8"))
        zoom_files = _save_zoom_verifications(orig_im, rebuilt_with_text, roi_specs, out_dir)

    metrics: dict[str, Any] = {}
    if orig_im is not None:
        metrics["no_text_vs_orig"] = _compute_metrics(orig_im, rebuilt_no_text)
        metrics["with_text_vs_orig"] = _compute_metrics(orig_im, rebuilt_with_text)

    html_content = _render_offline_html(
        {
            "schema_version": data.get("schema_version", 3),
            "screen_id": data.get("screen_id"),
            "canvas": {"width": canvas_w, "height": canvas_h},
            "coordinateOrigin": data.get("coordinateOrigin", "top-left"),
            "metrics": metrics,
            "groups": data.get("groups") or [],
            "layers": inline_layers,
            "texts": texts,
            "bitmapFonts": _collect_bitmap_fonts(project_root, texts, out_dir),
        },
        orig_rel_url,
        template_path=template_path,
    )
    html_path = out_dir / "rebuilt_preview.html"
    html_path.write_text(html_content, encoding="utf-8")

    snapshot_info: dict[str, Any] = {}
    if project_root is not None:
        try:
            l_hash, i_hash = layout_snapshot(project_root, data, layout_dir=layout_path.parent)
            snapshot_info = {"layout_sha256": l_hash, "images_sha256": i_hash}
        except (ValueError, OSError) as err:
            snapshot_info = {"snapshot_warning": str(err)}
    else:
        content = {k: v for k, v in data.items() if k != "confirmation"}
        l_hash = hashlib.sha256(
            json.dumps(content, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
        ).hexdigest()
        img_digests = {}
        for layer in layers:
            ref = str(layer.get("file") or f"{layer['id']}.png")
            img_digests[ref] = hashlib.sha256((out_1to1 / Path(ref).name).read_bytes()).hexdigest()
        if resolved_orig is not None and isinstance(data.get("source"), str):
            img_digests[data["source"]] = hashlib.sha256(resolved_orig.read_bytes()).hexdigest()
        i_hash = hashlib.sha256(
            json.dumps(img_digests, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        snapshot_info = {"layout_sha256": l_hash, "images_sha256": i_hash}

    report: dict[str, Any] = {
        "schema_version": 1,
        "canvas": {"width": canvas_w, "height": canvas_h},
        "layer_count": len(layers),
        "text_count": len(texts),
        "outputs": {
            "layers_1to1": str(out_1to1),
            "rebuilt_no_text": str(no_text_path),
            "rebuilt_with_text": str(with_text_path),
            "comparison_side_by_side": str(comparison_path),
            "zoom_verify": zoom_files,
            "rebuilt_preview_html": str(html_path),
        },
        "layers": layer_diagnostics,
        "tight_crop_warnings": tight_warnings,
        "metrics": metrics,
        "unity_cocos_coords": _unity_cocos_coords(layers, canvas_w, canvas_h),
        **snapshot_info,
    }
    report_path = out_dir / "verification_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build-overview",
        type=Path,
        default=None,
        help="Multi-page v3 index layout.json to assemble into a single offline overview HTML",
    )
    parser.add_argument(
        "--out-html",
        type=Path,
        default=None,
        help="Output HTML path for --build-overview (default: <project>/verification/all_pages_overview.html)",
    )
    parser.add_argument(
        "--shared-library",
        type=Path,
        default=None,
        help="Optional contracts/asset-library.json for --build-overview shared asset gallery",
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=None,
        help="Optional custom HTML template overriding templates/verification/rebuilt_preview.html or all_pages_overview.html",
    )
    parser.add_argument("--layout", type=Path, default=None, help="Path to SOP layout.json")
    parser.add_argument("--hires-dir", type=Path, default=None, help="Directory with hi-res extracted PNGs (layers/)")
    parser.add_argument("--out-1to1", type=Path, default=None, help="Output directory for 1:1 scaled PNGs (layers_1to1/)")
    parser.add_argument("--out-dir", type=Path, default=None, help="Output directory for verification artifacts")
    parser.add_argument("--orig", type=Path, default=None, help="Original source image for comparison & overlay")
    parser.add_argument(
        "--zoom-rois",
        default="auto",
        help="auto | none | path to JSON list of {name, roi:[x,y,w,h], scale}",
    )
    parser.add_argument("--project", type=Path, default=None, help="Optional project root for delivery layout_snapshot hashes")
    parser.add_argument(
        "--shared-dir",
        type=Path,
        default=None,
        help="Optional shared hi-res layers directory (auto-detects <project>/assets/shared/layers when --project is set)",
    )
    parser.add_argument(
        "--enforce-tight",
        action="store_true",
        help="Fail instead of auto-trimming if a non-opaque hi-res layer has transparent padding.",
    )
    args = parser.parse_args(argv)
    if args.build_overview is None:
        missing = [
            flag
            for flag, val in (
                ("--layout", args.layout),
                ("--hires-dir", args.hires_dir),
                ("--out-1to1", args.out_1to1),
                ("--out-dir", args.out_dir),
            )
            if val is None
        ]
        if missing:
            parser.error(f"the following arguments are required: {', '.join(missing)} (or pass --build-overview)")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.build_overview is not None:
            proj_root = args.project if args.project is not None else args.build_overview.resolve().parent
            out_html = args.out_html if args.out_html is not None else (proj_root / "verification" / "all_pages_overview.html")
            report = build_overview(
                args.build_overview,
                out_html,
                project=args.project,
                shared_library=args.shared_library,
                template_path=args.template,
            )
        else:
            report = rebuild_and_verify(
                args.layout,
                args.hires_dir,
                args.out_1to1,
                args.out_dir,
                orig_path=args.orig,
                zoom_rois=args.zoom_rois,
                project=args.project,
                shared_dir=args.shared_dir,
                enforce_tight=args.enforce_tight,
                template_path=args.template,
            )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
