from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from build_bitmap_font import _parse_sheet_spec, build_bitmap_font, parse_fnt, render_bitmap_text, resolve_bitmap_font
from export_engine_manifest import export_manifests
from rebuild_and_verify import rebuild_and_verify
from validate_project import validate


def _make_glyph_sheet(path: Path, rows: list[str], bg=(255, 0, 255), fg=(107, 52, 16)) -> None:
    cell_w, cell_h = 80, 90
    cols = max(len(r) for r in rows)
    im = Image.new("RGB", (cols * cell_w + 40, len(rows) * cell_h + 40), bg)
    draw = ImageDraw.Draw(im)
    for r_idx, row in enumerate(rows):
        for c_idx, ch in enumerate(row):
            x0 = 25 + c_idx * cell_w + 15
            y0 = 25 + r_idx * cell_h + 15
            # Draw distinct solid block shapes on magenta background
            draw.rounded_rectangle((x0, y0, x0 + 38, y0 + 54), radius=8, fill=fg)
            if ch in ("B", "D", "O", "0"):
                draw.ellipse((x0 + 11, y0 + 16, x0 + 27, y0 + 38), fill=bg)
    im.save(path)


class TestBitmapFontPipeline(unittest.TestCase):
    def _create_minimal_project(self, root: Path, with_font: bool = True, font_ref: str | None = "demo_font") -> Path:
        proj = root / "proj"
        (proj / "pages" / "main" / "layers").mkdir(parents=True)
        (proj / "pages" / "main" / "layers_1to1").mkdir(parents=True)
        (proj / "contracts").mkdir(parents=True)

        bg = Image.new("RGBA", (200, 120), (255, 245, 224, 255))
        bg.save(proj / "pages" / "main" / "layers" / "01_bg.png")
        bg.save(proj / "pages" / "main" / "layers_1to1" / "01_bg.png")

        if with_font:
            s1 = root / "sheet_alpha.png"
            s2 = root / "sheet_num.png"
            _make_glyph_sheet(s1, ["AB", "CD"])
            _make_glyph_sheet(s2, ["01/"])
            build_bitmap_font(
                font_id="demo_font",
                output_dir=proj / "assets" / "fonts" / "demo_font",
                sheets=[(s1, "ABCD"), (s2, "01/")],
                line_height=64,
                padding=4,
                tracking=4,
            )

        texts = []
        if font_ref is not None:
            texts.append({
                "id": "txt_label",
                "text": "AB 1/0",
                "centerX": 100,
                "centerY": 60,
                "fontSize": 32,
                "font": font_ref,
                "letterSpacing": 2,
            })
        else:
            texts.append({
                "id": "txt_label",
                "text": "AB 1/0",
                "centerX": 100,
                "centerY": 60,
                "fontSize": 32,
                "color": "#6B3410",
            })

        layout = {
            "schema_version": 3,
            "screen_id": "main",
            "canvas": {"width": 200, "height": 120},
            "coordinateOrigin": "top-left",
            "layers": [{
                "zIndex": 0,
                "id": "bg",
                "file": "layers_1to1/01_bg.png",
                "hires_file": "layers/01_bg.png",
                "x": 0,
                "y": 0,
                "width": 200,
                "height": 120,
            }],
            "texts": texts,
        }
        (proj / "pages" / "main" / "layout.json").write_text(json.dumps(layout), encoding="utf-8")
        index_layout = {
            "schema_version": 3,
            "pages": [{"page_id": "main", "layout_path": "pages/main/layout.json"}],
        }
        (proj / "layout.json").write_text(json.dumps(index_layout), encoding="utf-8")
        return proj

    def test_build_parse_render_and_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = self._create_minimal_project(root, with_font=True, font_ref="demo_font")
            fdir = proj / "assets" / "fonts" / "demo_font"
            self.assertTrue((fdir / "demo_font.png").is_file())
            self.assertTrue((fdir / "demo_font.fnt").is_file())
            self.assertTrue((fdir / "demo_font.tp.json").is_file())

            resolved = resolve_bitmap_font(proj, "demo_font")
            self.assertIsNotNone(resolved)
            fnt_data = parse_fnt(resolved[0])
            for ch in "ABCD01/ ":
                self.assertIn(ord(ch), fnt_data["chars"])

            tp = json.loads((fdir / "demo_font.tp.json").read_text(encoding="utf-8"))
            self.assertEqual(tp["meta"]["image"], "demo_font.png")
            self.assertEqual(len(tp["frames"]), 7)

            atlas = Image.open(resolved[1]).convert("RGBA")
            rendered = render_bitmap_text("AB 1/0", fnt_data, atlas, font_size=32, letter_spacing=2)
            self.assertGreater(rendered.width, 40)
            self.assertGreater(int(np.array(rendered)[:, :, 3].max()), 200)

    def test_rebuild_renders_bitmap_font_and_embeds_html_meta(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = self._create_minimal_project(root, with_font=True, font_ref="demo_font")
            page_dir = proj / "pages" / "main"
            rebuild_and_verify(
                layout_path=page_dir / "layout.json",
                orig_path=None,
                out_dir=page_dir / "verification",
                hires_dir=page_dir / "layers",
                out_1to1=page_dir / "layers_1to1",
                project=proj,
                enforce_tight=False,
                zoom_rois="none",
            )
            no_txt = np.array(Image.open(page_dir / "verification" / "rebuilt_no_text.png").convert("RGB"))
            with_txt = np.array(Image.open(page_dir / "verification" / "rebuilt_with_text.png").convert("RGB"))
            self.assertGreater(float(np.abs(with_txt.astype(float) - no_txt.astype(float)).mean()), 0.5)

            html_txt = (page_dir / "verification" / "rebuilt_preview.html").read_text(encoding="utf-8")
            self.assertIn('"bitmapFonts"', html_txt)
            self.assertIn('"demo_font"', html_txt)

    def test_validate_project_checks_missing_font(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = self._create_minimal_project(root, with_font=False, font_ref="missing_font")
            rep = validate(proj, strict=False, delivery=False)
            self.assertTrue(any("missing_font" in e for e in rep.errors), f"expected missing font error, got {rep.errors}")

    def test_export_engine_manifest_includes_or_omits_bitmap_fonts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj_with = self._create_minimal_project(root / "with", with_font=True, font_ref="demo_font")
            ec_with = proj_with / "contracts" / "export-contract.yaml"
            ec_with.write_text(
                "schema_version: 1\nstatus: draft\nlayout_path: layout.json\nsource_atlas_id: null\n"
                "targets:\n  - engine: unity\n    manifest_path: exports/unity.json\n",
                encoding="utf-8",
            )
            layout_with = json.loads((proj_with / "layout.json").read_text(encoding="utf-8"))
            with mock.patch("export_engine_manifest.confirmed_layout", return_value=layout_with):
                export_manifests(proj_with, proj_with / "contracts" / "atlas-contract.yaml", ec_with, force=True)
            data_with = json.loads((proj_with / "exports" / "unity.json").read_text(encoding="utf-8"))
            self.assertIn("bitmapFonts", data_with)
            self.assertEqual(data_with["bitmapFonts"]["demo_font"]["fnt"], "assets/fonts/demo_font/demo_font.fnt")
            self.assertEqual(data_with["bitmapFonts"]["demo_font"]["tpJson"], "assets/fonts/demo_font/demo_font.tp.json")

            proj_without = self._create_minimal_project(root / "without", with_font=False, font_ref=None)
            ec_without = proj_without / "contracts" / "export-contract.yaml"
            ec_without.write_text(
                "schema_version: 1\nstatus: draft\nlayout_path: layout.json\nsource_atlas_id: null\n"
                "targets:\n  - engine: unity\n    manifest_path: exports/unity.json\n",
                encoding="utf-8",
            )
            layout_without = json.loads((proj_without / "layout.json").read_text(encoding="utf-8"))
            with mock.patch("export_engine_manifest.confirmed_layout", return_value=layout_without):
                export_manifests(proj_without, proj_without / "contracts" / "atlas-contract.yaml", ec_without, force=True)
            data_without = json.loads((proj_without / "exports" / "unity.json").read_text(encoding="utf-8"))
            self.assertNotIn("bitmapFonts", data_without)

    def test_full_english_lowercase_and_punctuation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bg = (255, 0, 255)
            fg = (107, 52, 16)
            sheet_path = root / "mixed_sheet.png"
            # Layout 1 row: A, b, g, -, ', : (with ':' requiring smart left-to-right spec parsing)
            im = Image.new("RGB", (760, 180), bg)
            draw = ImageDraw.Draw(im)
            # A (tall 100px)
            draw.rounded_rectangle((30, 30, 80, 130), radius=6, fill=fg)
            # b (tall ascender 100px)
            draw.rounded_rectangle((130, 30, 180, 130), radius=6, fill=fg)
            # g (descender box 95px)
            draw.rounded_rectangle((230, 55, 280, 150), radius=6, fill=fg)
            # - (short horizontal bar 24px)
            draw.rounded_rectangle((330, 75, 380, 99), radius=4, fill=fg)
            # ' (short vertical apostrophe 30px)
            draw.rounded_rectangle((430, 35, 448, 65), radius=4, fill=fg)
            # : (two stacked dots merged vertically)
            draw.ellipse((520, 55, 544, 79), fill=fg)
            draw.ellipse((520, 95, 544, 119), fill=fg)
            im.save(sheet_path)

            parsed_path, parsed_chars = _parse_sheet_spec(f"{sheet_path}:Abg-':")
            self.assertEqual(parsed_path, sheet_path)
            self.assertEqual(parsed_chars, "Abg-':")

            out_dir = root / "font_out"
            build_bitmap_font(
                font_id="eng_font",
                output_dir=out_dir,
                sheets=[(parsed_path, parsed_chars)],
                line_height=100,
                padding=4,
                tracking=4,
            )
            fnt = parse_fnt(out_dir / "eng_font.fnt")
            base = fnt["base"]
            chars = fnt["chars"]
            # 'g' descender extends below baseline
            self.assertGreater(chars[ord("g")]["yoffset"] + chars[ord("g")]["height"], base)
            # '-' is vertically mid-aligned (below top, above baseline)
            self.assertGreater(chars[ord("-")]["yoffset"], 10)
            self.assertLess(chars[ord("-")]["yoffset"] + chars[ord("-")]["height"], base)
            # "'" is top-aligned near cap top (higher than '-')
            self.assertLess(chars[ord("'")]["yoffset"], chars[ord("-")]["yoffset"])
            # 'b' sits on baseline with same cap height as 'A'
            self.assertEqual(chars[ord("b")]["height"], chars[ord("A")]["height"])
            self.assertEqual(chars[ord("b")]["yoffset"] + chars[ord("b")]["height"], base)
            # ':' parsed and merged cleanly
            self.assertIn(ord(":"), chars)
            atlas = Image.open(out_dir / "eng_font.png").convert("RGBA")
            rendered = render_bitmap_text("Abg - 'A:b'", fnt, atlas, font_size=48, letter_spacing=2)
            self.assertGreater(rendered.width, 60)
            self.assertGreater(int(np.array(rendered)[:, :, 3].max()), 200)


if __name__ == "__main__":
    unittest.main()
