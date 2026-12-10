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

try:
    from layout_review_server import layout_snapshot
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from layout_review_server import layout_snapshot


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
) -> Path:
    candidates: list[Path] = []
    hires_ref = layer.get("hires_file")
    if isinstance(hires_ref, str) and hires_ref:
        if project is not None:
            candidates.append(project / hires_ref)
        candidates.append(layout_dir / hires_ref)
        candidates.append(hires_dir / Path(hires_ref).name)
        candidates.append(hires_dir / hires_ref)
        if shared_dir is not None:
            candidates.append(shared_dir / Path(hires_ref).name)
            candidates.append(shared_dir / hires_ref)

    shared_ref = layer.get("shared_ref")
    if isinstance(shared_ref, str) and shared_ref.strip():
        ref = shared_ref.strip()
        ref_names = [ref] if ref.lower().endswith(".png") else [f"{ref}.png", ref]
        if "@" in ref:
            comp, _, state = ref.partition("@")
            if comp and state:
                ref_names.extend([f"{comp}_{state}.png", f"{comp}.png"])
        search_shared: list[Path] = []
        if shared_dir is not None:
            search_shared.append(shared_dir)
        if project is not None:
            default_shared = project / "assets" / "shared" / "layers"
            if default_shared not in search_shared:
                search_shared.append(default_shared)
        for sdir in search_shared:
            for rname in ref_names:
                candidates.append(sdir / rname)
                candidates.append(sdir / Path(rname).name)
        if project is not None:
            for rname in ref_names:
                candidates.append(project / rname)

    file_ref = str(layer.get("file", ""))
    if file_ref:
        candidates.append(hires_dir / Path(file_ref).name)
        candidates.append(hires_dir / file_ref)
        if project is not None:
            candidates.append(project / file_ref)
        candidates.append(layout_dir / file_ref)
    for path in candidates:
        if path.is_file():
            return path.resolve()
    extra = f", shared_ref={shared_ref!r}, shared_dir={shared_dir}" if shared_ref else ""
    raise FileNotFoundError(
        f"layer {layer.get('id')!r}: hi-res source not found in {hires_dir} (checked file={file_ref!r}{extra})"
    )


def _resolve_nine_slice_margins(
    src_w: int,
    src_h: int,
    slice_cfg: dict[str, Any],
) -> tuple[int, int, int, int]:
    """Resolve source [left, right, top, bottom] pixel margins for 9-slice scaling."""
    raw_margins = slice_cfg.get("margins")
    raw_ratio = slice_cfg.get("margins_ratio")
    if (
        isinstance(raw_margins, (list, tuple))
        and len(raw_margins) == 4
        and any(float(v) > 0 for v in raw_margins)
    ):
        src_l, src_r, src_t, src_b = (max(0, int(round(float(v)))) for v in raw_margins)
    elif isinstance(raw_ratio, (list, tuple)) and len(raw_ratio) == 4:
        rl, rr, rt, rb = (max(0.0, float(v)) for v in raw_ratio)
        src_l = int(round(src_w * rl))
        src_r = int(round(src_w * rr))
        src_t = int(round(src_h * rt))
        src_b = int(round(src_h * rb))
    else:
        src_l = int(round(src_w * 0.25))
        src_r = int(round(src_w * 0.25))
        src_t = int(round(src_h * 0.25))
        src_b = int(round(src_h * 0.25))

    src_l, src_r = _clamp_margin_pair(src_l, src_r, src_w)
    src_t, src_b = _clamp_margin_pair(src_t, src_b, src_h)
    return src_l, src_r, src_t, src_b


def _clamp_margin_pair(a: int, b: int, limit: int) -> tuple[int, int]:
    """Clamp margin pair proportionally so a + b < limit (center strip >= 1px)."""
    if a + b < limit:
        return a, b
    max_sum = max(0, limit - 1)
    if max_sum == 0 or (a + b) == 0:
        return 0, 0
    ratio = max_sum / (a + b)
    na = int(math.floor(a * ratio))
    nb = int(math.floor(b * ratio))
    while na + nb > max_sum:
        if na >= nb and na > 0:
            na -= 1
        elif nb > 0:
            nb -= 1
        else:
            break
    return na, nb


def _resize_nine_slice(
    img: Image.Image,
    target_w: int,
    target_h: int,
    slice_cfg: dict[str, Any],
) -> Image.Image:
    """True 9-Slice scaling with hi-res safe uniform corner scaling.

    Scales the 4 corners uniformly by s = min(target_w/src_w, target_h/src_h)
    (or slice_cfg['border_scale'] if provided) to preserve circular corner radius
    and uniform stroke thickness, stretching only the 4 edge strips and center patch.
    """
    src_w, src_h = img.size
    if (src_w, src_h) == (target_w, target_h):
        return img.copy()
    if src_w < 3 or src_h < 3 or target_w < 3 or target_h < 3:
        return img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    src_l, src_r, src_t, src_b = _resolve_nine_slice_margins(src_w, src_h, slice_cfg)
    if src_l == 0 and src_r == 0 and src_t == 0 and src_b == 0:
        return img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    border_scale = slice_cfg.get("border_scale")
    if border_scale is not None and float(border_scale) > 0:
        s = float(border_scale)
    else:
        # Preserve original corner pixels when upscaling; shrink uniformly only when downscaling.
        s = min(1.0, target_w / src_w, target_h / src_h)

    # Clamp uniform scale so destination center strip stays at least 1px on both axes.
    if src_l + src_r > 0 and (src_l + src_r) * s >= target_w:
        s = min(s, (target_w - 1) / (src_l + src_r))
    if src_t + src_b > 0 and (src_t + src_b) * s >= target_h:
        s = min(s, (target_h - 1) / (src_t + src_b))

    dst_l = max(1, int(round(src_l * s))) if src_l > 0 else 0
    dst_r = max(1, int(round(src_r * s))) if src_r > 0 else 0
    dst_t = max(1, int(round(src_t * s))) if src_t > 0 else 0
    dst_b = max(1, int(round(src_b * s))) if src_b > 0 else 0

    dst_l, dst_r = _clamp_margin_pair(dst_l, dst_r, target_w)
    dst_t, dst_b = _clamp_margin_pair(dst_t, dst_b, target_h)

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

        sx = x + off_x - pad
        sy = y + off_y - pad
        cx0 = max(0, sx)
        cy0 = max(0, sy)
        cx1 = min(canvas.width, sx + shadow_patch.width)
        cy1 = min(canvas.height, sy + shadow_patch.height)
        if cx1 > cx0 and cy1 > cy0:
            cropped_shadow = shadow_patch.crop((cx0 - sx, cy0 - sy, cx1 - sx, cy1 - sy))
            canvas.alpha_composite(cropped_shadow, (cx0, cy0))

    lx0 = max(0, x)
    ly0 = max(0, y)
    lx1 = min(canvas.width, x + rgba.width)
    ly1 = min(canvas.height, y + rgba.height)
    if lx1 > lx0 and ly1 > ly0:
        cropped_fg = rgba.crop((lx0 - x, ly0 - y, lx1 - x, ly1 - y)) if (lx0 != x or ly0 != y or lx1 != x + rgba.width or ly1 != y + rgba.height) else rgba
        canvas.alpha_composite(cropped_fg, (lx0, ly0))


def _draw_texts(canvas: Image.Image, texts: list[dict[str, Any]]) -> Image.Image:
    out = canvas.copy()
    draw = ImageDraw.Draw(out)
    for entry in texts:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text", ""))
        if not text:
            continue
        font_size = int(entry.get("fontSize", entry.get("font_size", 36)))
        font = load_font(font_size)
        fill = str(entry.get("color", entry.get("fill", "#FFFFFF")))
        stroke_width = int(entry.get("strokeWidth", entry.get("stroke_width", 0)))
        stroke_fill = (
            str(entry.get("strokeColor", entry.get("stroke_color", entry.get("stroke", "#000000"))))
            if stroke_width > 0
            else None
        )

        if "centerX" in entry and "centerY" in entry:
            cx, cy = float(entry["centerX"]), float(entry["centerY"])
            draw.text(
                (cx, cy),
                text,
                font=font,
                fill=fill,
                anchor="mm",
                stroke_width=stroke_width,
                stroke_fill=stroke_fill,
            )
        else:
            x = float(entry.get("x", 0))
            y = float(entry.get("y", 0))
            draw.text(
                (x, y),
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
    return (
        tpl
        .replace("__TITLE__", html.escape(title, quote=True))
        .replace("/*__LAYOUT_DATA_JSON__*/null", payload)
        .replace("/*__ORIG_URL_JSON__*/null", orig_js)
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
    return (
        tpl
        .replace("__TITLE__", html.escape(title, quote=True))
        .replace("/*__OVERVIEW_DATA_JSON__*/null", payload)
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
        page_entries = [
            {
                "page_id": str(index_data.get("screen_id") or index_layout_path.parent.name),
                "layout_path": str(index_layout_path),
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
        if not isinstance(layout_rel, str) or not layout_rel:
            raise ValueError(f"page entry missing 'layout_path': {entry!r}")

        lp_candidates = [Path(layout_rel), project_root / layout_rel, index_layout_path.parent / layout_rel]
        page_layout_path = next((p.resolve() for p in lp_candidates if p.is_file()), None)
        if page_layout_path is None:
            raise FileNotFoundError(f"page layout.json not found for entry {entry!r}")

        page_data = json.loads(page_layout_path.read_text(encoding="utf-8"))
        canvas = page_data.get("canvas") or {}
        canvas_w = int(canvas.get("width", 0))
        canvas_h = int(canvas.get("height", 0))
        if canvas_w <= 0 or canvas_h <= 0:
            raise ValueError(f"{page_layout_path}: invalid canvas dimensions")

        page_id = str(entry.get("page_id") or entry.get("screen_id") or page_data.get("screen_id") or page_layout_path.parent.name)
        page_order.append(page_id)

        # Resolve original source image
        orig_ref = page_data.get("source") or entry.get("source")
        resolved_orig: Path | None = None
        if isinstance(orig_ref, str) and orig_ref:
            for base in (project_root, page_layout_path.parent, index_layout_path.parent):
                cand = base / orig_ref
                if cand.is_file():
                    resolved_orig = cand.resolve()
                    break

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
            png_candidates = [
                page_layout_path.parent / "layers_1to1" / Path(file_ref).name,
                page_layout_path.parent / file_ref,
                project_root / file_ref,
            ]
            resolved_png = next((p.resolve() for p in png_candidates if p.is_file()), None)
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
    seen_shared_ids: set[str] = set()
    order_rank = {pid: idx for idx, pid in enumerate(page_order)}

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
                seen_shared_ids.add(norm_id)

                raw_path = str(item.get("path") or "")
                cand_paths: list[Path] = []
                if raw_path:
                    cand_paths.append(resolved_lib.parent / raw_path)
                    cand_paths.append(project_root / raw_path)
                cand_paths.append(project_root / "assets" / "shared" / "layers" / f"{base_id}.png")
                resolved_img = next((p.resolve() for p in cand_paths if p.is_file()), None)

                usage = shared_usage.get(norm_id) or (shared_usage.get(base_id) if "@" not in norm_id else {}) or {}
                if resolved_img is not None:
                    preview_src = _rel(resolved_img)
                    try:
                        display_path = os.path.relpath(resolved_img, project_root).replace(os.sep, "/")
                    except ValueError:
                        display_path = raw_path or preview_src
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

    # Add any shared_ref found in pages that wasn't already listed in asset-library.json
    shared_dir = project_root / "assets" / "shared" / "layers"
    for norm_id, usage in sorted(shared_usage.items()):
        if norm_id in seen_shared_ids:
            continue
        cand = shared_dir / f"{norm_id}.png"
        dims = None
        if cand.is_file():
            preview_src = _rel(cand)
            display_path = os.path.relpath(cand.resolve(), project_root).replace(os.sep, "/")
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
    overview_payload = {
        "schema_version": 1,
        "summary": summary,
        "pages": pages_payload,
        "shared_assets": shared_assets_payload,
    }
    out_html_path.write_text(
        _render_overview_html(overview_payload, template_path=template_path),
        encoding="utf-8",
    )
    snapshot_info: dict[str, Any] = {}
    try:
        l_hash, i_hash = layout_snapshot(project_root, index_data, layout_dir=index_layout_path.parent)
        snapshot_info = {"layout_sha256": l_hash, "images_sha256": i_hash}
    except ValueError as err:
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
    elif isinstance(data.get("source"), str) and data["source"]:
        orig_bases: list[Path | None] = [project_root, layout_path.parent]
        if layout_path.parent.parent.name == "pages":
            orig_bases.append(layout_path.parent.parent.parent)
        for base in orig_bases:
            if base is not None and (base / data["source"]).is_file():
                resolved_orig = (base / data["source"]).resolve()
                break

    out_1to1.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    sorted_layers = sorted(
        enumerate(layers),
        key=lambda pair: (int(pair[1].get("zIndex", 0)), pair[0]),
    )
    rebuilt_no_text = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    tight_warnings: list[str] = []
    exported_files: dict[str, str] = {}
    exported_specs: dict[Path, tuple[str, tuple[int, int], Path]] = {}
    inline_layers: list[dict[str, Any]] = []
    layer_diagnostics: list[dict[str, Any]] = []

    prepared_layers: list[tuple[int, int, int, int, Image.Image, dict[str, Any] | None]] = []
    for idx, (_, layer) in enumerate(sorted_layers):
        layer_id = str(layer["id"])
        x = int(round(float(layer["x"])))
        y = int(round(float(layer["y"])))
        w = int(round(float(layer["width"])))
        h = int(round(float(layer["height"])))
        if w <= 0 or h <= 0:
            raise ValueError(f"layer {layer_id!r}: width and height must be positive")
        src = _resolve_hires(layer, hires_dir, project_root, layout_path.parent, resolved_shared_dir)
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

        out_name = Path(str(layer.get("file") or f"{layer_id}.png")).name
        dest_1to1 = out_1to1 / out_name
        if dest_1to1 in exported_specs:
            prev_id, prev_size, prev_src = exported_specs[dest_1to1]
            if prev_size != (w, h):
                raise ValueError(
                    f"layers_1to1 filename collision on {out_name!r}: layer {layer_id!r} "
                    f"({w}x{h}) conflicts with layer {prev_id!r} ({prev_size[0]}x{prev_size[1]}); "
                    "use unique 'file' names per instance"
                )
            if prev_src != src:
                raise ValueError(
                    f"layers_1to1 filename collision on {out_name!r}: layer {layer_id!r} "
                    f"(source {src.name!r}) conflicts with layer {prev_id!r} (source {prev_src.name!r}); "
                    "use unique 'file' names per instance"
                )
        else:
            exported_specs[dest_1to1] = (layer_id, (w, h), src)
            scaled.save(dest_1to1, format="PNG")
        exported_files[layer_id] = str(dest_1to1)

        diag: dict[str, Any] = {
            "id": layer_id,
            "file": str(layer.get("file") or out_name),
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
            rebuilt_no_text.alpha_composite(scaled.convert("RGBA"), (x, y))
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
                    rebuilt_with_text.alpha_composite(scaled.convert("RGBA"), (x, y))
            else:
                rebuilt_with_text = _draw_texts(rebuilt_with_text, [payload])
    else:
        rebuilt_with_text = _draw_texts(rebuilt_no_text, texts)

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
            "layers": inline_layers,
            "texts": texts,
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
        except ValueError as err:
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
