from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "measure_layers.py"


class MeasureLayersTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_diff_bg_excludes_soft_drop_shadow_and_keeps_dark_outline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # Pure ocean/sky gradient background (400x300).
            bg = np.zeros((300, 400, 3), dtype=np.uint8)
            bg[:, :] = (90, 175, 220)
            orig = bg.copy()

            # Soft drop shadow below button: y=180..192, x=100..300 (gradual darkening max 30).
            for dy in range(12):
                darken = int(round(30 * (1.0 - dy / 12.0)))
                orig[180 + dy, 100:300] = np.clip(
                    bg[180 + dy, 100:300].astype(int) - darken, 0, 255
                ).astype(np.uint8)

            # Solid button body at exact [100, 100, 200, 80] with 3px dark stroke + orange fill.
            orig[100:180, 100:300] = (40, 30, 20)
            orig[103:177, 103:297] = (250, 165, 20)

            bg_path = work / "pure_bg.png"
            orig_path = work / "orig.png"
            Image.fromarray(bg, mode="RGB").save(bg_path)
            Image.fromarray(orig, mode="RGB").save(orig_path)

            proc = self.run_cli(
                "diff-bg",
                "--orig", str(orig_path),
                "--bg", str(bg_path),
                "--roi", "80,80,240,130",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            self.assertLessEqual(abs(res["x"] - 100), 1)
            self.assertLessEqual(abs(res["y"] - 100), 1)
            self.assertLessEqual(abs(res["width"] - 200), 1)
            self.assertLessEqual(abs(res["height"] - 80), 1)
            self.assertGreaterEqual(res["shadow_margin_px"]["bottom"], 4)

    def test_diff_container_measures_child_icon_inside_uniform_card(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # Uniform cream card interior with a red-and-white target icon at [50, 60, 44, 44].
            img = np.zeros((200, 200, 3), dtype=np.uint8)
            img[:, :] = (248, 240, 218)
            img[60:104, 50:94] = (50, 20, 20)
            img[63:101, 53:91] = (220, 40, 40)
            img[72:92, 62:82] = (255, 255, 255)

            orig_path = work / "card.png"
            Image.fromarray(img, mode="RGB").save(orig_path)

            proc = self.run_cli(
                "diff-container",
                "--orig", str(orig_path),
                "--roi", "30,40,90,90",
                "--bg-color", "auto",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            self.assertEqual(res["bg_color"], "#F8F0DA")
            self.assertLessEqual(abs(res["x"] - 50), 1)
            self.assertLessEqual(abs(res["y"] - 60), 1)
            self.assertLessEqual(abs(res["width"] - 44), 1)
            self.assertLessEqual(abs(res["height"] - 44), 1)

    def test_match_bg_locates_foreground_prop_on_pure_bg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            bg = np.zeros((240, 320, 3), dtype=np.uint8)
            bg[:, :] = (30, 150, 210)

            # Distinct patterned prop (60x40) placed at (110, 95) on pure_bg.
            prop = np.zeros((40, 60, 4), dtype=np.uint8)
            prop[:, :, 3] = 255
            prop[0:20, 0:30, :3] = (80, 200, 60)
            prop[0:20, 30:60, :3] = (230, 190, 90)
            prop[20:40, 0:30, :3] = (160, 100, 45)
            prop[20:40, 30:60, :3] = (210, 80, 50)
            # Round transparent corners to test alpha masking.
            prop[0:4, 0:4, 3] = 0
            prop[0:4, 56:60, 3] = 0

            mask = prop[:, :, 3] > 0
            bg[95:135, 110:170][mask] = prop[:, :, :3][mask]

            bg_path = work / "pure_bg.png"
            layer_path = work / "prop.png"
            Image.fromarray(bg, mode="RGB").save(bg_path)
            Image.fromarray(prop, mode="RGBA").save(layer_path)

            proc = self.run_cli(
                "match-bg",
                "--pure-bg", str(bg_path),
                "--layer", str(layer_path),
                "--roi", "80,70,120,90",
                "--scale-range", "0.9,1.1",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            self.assertLessEqual(abs(res["x"] - 110), 2)
            self.assertLessEqual(abs(res["y"] - 95), 2)
            self.assertLessEqual(abs(res["width"] - 60), 2)
            self.assertLessEqual(abs(res["height"] - 40), 2)
            self.assertGreater(res["score"], 0.95)

    def test_check_symmetry_passes_balanced_array_and_flags_anomaly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            layout_path = work / "layout.json"
            layout = {
                "schema_version": 3,
                "canvas": {"width": 1080, "height": 1920},
                "coordinateOrigin": "top-left",
                "layers": [
                    {"zIndex": 1, "id": "card_1", "file": "c1.png", "x": 28, "y": 1200, "width": 327, "height": 428},
                    {"zIndex": 2, "id": "card_2", "file": "c2.png", "x": 376, "y": 1200, "width": 327, "height": 428},
                    {"zIndex": 3, "id": "card_3", "file": "c3.png", "x": 724, "y": 1200, "width": 327, "height": 428},
                ],
            }
            layout_path.write_text(json.dumps(layout), encoding="utf-8")

            ok = self.run_cli(
                "check-symmetry", "--layout", str(layout_path), "--groups", "card_1,card_2,card_3", "--max-delta", "2"
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)
            report = json.loads(ok.stdout)
            self.assertTrue(report["passed"])

            # Introduce an 8px shift anomaly on card_3.
            layout["layers"][2]["x"] = 732
            layout_path.write_text(json.dumps(layout), encoding="utf-8")
            bad = self.run_cli(
                "check-symmetry", "--layout", str(layout_path), "--groups", "card_1,card_2,card_3", "--max-delta", "2"
            )
            self.assertEqual(bad.returncode, 1)
            bad_report = json.loads(bad.stdout)
            self.assertFalse(bad_report["passed"])
            self.assertTrue(bad_report["groups"][0]["anomalies"])

            # Non-mirrored repeating icons (asymmetric left/right canvas margins) pass with --ignore-margin-symmetry.
            asym_layout = {
                "schema_version": 3,
                "canvas": {"width": 1080, "height": 1920},
                "coordinateOrigin": "top-left",
                "layers": [
                    {"zIndex": 1, "id": "vid_l", "file": "v1.png", "x": 146, "y": 1358, "width": 77, "height": 61},
                    {"zIndex": 2, "id": "vid_r", "file": "v2.png", "x": 592, "y": 1358, "width": 78, "height": 61},
                ],
            }
            layout_path.write_text(json.dumps(asym_layout), encoding="utf-8")
            strict_fail = self.run_cli("check-symmetry", "--layout", str(layout_path), "--groups", "vid_l,vid_r")
            self.assertEqual(strict_fail.returncode, 1)
            ignored_ok = self.run_cli(
                "check-symmetry", "--layout", str(layout_path), "--groups", "vid_l,vid_r", "--ignore-margin-symmetry"
            )
            self.assertEqual(ignored_ok.returncode, 0, ignored_ok.stderr)
            self.assertTrue(json.loads(ignored_ok.stdout)["passed"])

    def test_diff_bg_auto_resizes_aspect_matched_bg_and_rejects_mismatched_aspect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # 1080x1920 -> scaled down 360x640 vs aspect-matched 314x558 (~9:16).
            bg_full = np.zeros((640, 360, 3), dtype=np.uint8)
            bg_full[:, :] = (60, 140, 200)
            orig = bg_full.copy()
            orig[200:280, 100:260] = (240, 120, 30)

            orig_path = work / "orig.png"
            bg_small_path = work / "bg_small.png"
            bg_wide_path = work / "bg_wide.png"
            Image.fromarray(orig, mode="RGB").save(orig_path)
            Image.fromarray(bg_full, mode="RGB").resize((314, 558), Image.Resampling.LANCZOS).save(bg_small_path)
            Image.fromarray(bg_full, mode="RGB").resize((400, 400), Image.Resampling.LANCZOS).save(bg_wide_path)

            ok = self.run_cli("diff-bg", "--orig", str(orig_path), "--bg", str(bg_small_path), "--roi", "80,180,200,120")
            self.assertEqual(ok.returncode, 0, ok.stderr)
            res = json.loads(ok.stdout)
            self.assertEqual(res["bg_resized_from"], [314, 558])
            self.assertLessEqual(abs(res["x"] - 100), 1)
            self.assertLessEqual(abs(res["width"] - 160), 1)

            bad = self.run_cli("diff-bg", "--orig", str(orig_path), "--bg", str(bg_wide_path), "--roi", "80,180,200,120")
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("mismatched aspect ratio", bad.stderr)

    def test_high_contrast_solid_thresh_cap_match_bg_orig_resize_and_y_symmetry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # 1. High-contrast black shape on white bg: p85*0.55 > 125, capped at 96 keeps diff=105 outline.
            bg = np.full((200, 200, 3), 250, dtype=np.uint8)
            orig = bg.copy()
            # 105-diff dark outline around (60..140, 60..140) + solid core inside + faint 55-diff shadow below.
            orig[60:140, 60:140] = (145, 145, 145)
            orig[63:137, 63:137] = (10, 10, 10)
            orig[140:155, 65:135] = (195, 195, 195)
            orig_p = work / "hc_orig.png"
            bg_p = work / "hc_bg.png"
            Image.fromarray(orig, mode="RGB").save(orig_p)
            Image.fromarray(bg, mode="RGB").save(bg_p)
            res = json.loads(self.run_cli("diff-bg", "--orig", str(orig_p), "--bg", str(bg_p), "--roi", "40,40,120,130").stdout)
            self.assertEqual(res["height"], 80, res)
            self.assertEqual(res["width"], 80, res)

            # 2. match-bg with --orig and smaller aspect-matched --pure-bg.
            crop_p = work / "crop.png"
            bg_small_p = work / "hc_bg_small.png"
            grad = orig.copy()
            yy, xx = np.mgrid[0:80, 0:80]
            patch_rgb = np.stack([(xx * 3) % 256, (yy * 3) % 256, np.full_like(xx, 120)], axis=-1).astype(np.uint8)
            grad[60:140, 60:140] = patch_rgb
            Image.fromarray(grad, mode="RGB").save(orig_p)
            Image.fromarray(patch_rgb, mode="RGB").convert("RGBA").save(crop_p)
            Image.fromarray(grad, mode="RGB").resize((100, 100), Image.Resampling.LANCZOS).save(bg_small_p)
            mres = self.run_cli("match-bg", "--orig", str(orig_p), "--pure-bg", str(bg_small_p), "--layer", str(crop_p), "--roi", "40,40,120,120")
            self.assertEqual(mres.returncode, 0, mres.stderr)
            mjson = json.loads(mres.stdout)
            self.assertEqual(mjson["bg_resized_from"], [100, 100])
            self.assertLessEqual(abs(mjson["x"] - 60), 1)
            self.assertLessEqual(abs(mjson["y"] - 60), 1)

            # 3. check-symmetry --axis y checks top/bottom symmetry & vertical spacing.
            layout_p = work / "layout_y.json"
            layout_p.write_text(json.dumps({
                "schema_version": 3,
                "canvas": {"width": 400, "height": 1000},
                "coordinateOrigin": "top-left",
                "layers": [
                    {"zIndex": 1, "id": "bar_top", "file": "t.png", "x": 40, "y": 100, "width": 320, "height": 60},
                    {"zIndex": 2, "id": "bar_bot", "file": "b.png", "x": 40, "y": 840, "width": 320, "height": 60},
                ],
            }), encoding="utf-8")
            y_ok = self.run_cli("check-symmetry", "--layout", str(layout_p), "--groups", "bar_top,bar_bot", "--axis", "y")
            self.assertEqual(y_ok.returncode, 0, y_ok.stderr)
            self.assertEqual(json.loads(y_ok.stdout)["axis"], "y")

    def test_multipage_symmetry_and_match_bg_no_window_exit_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # 1. check-symmetry on multi-page index must raise clear error.
            idx_p = work / "index.json"
            idx_p.write_text(json.dumps({
                "schema_version": 3,
                "pages": [{"page_id": "home", "layout_path": "pages/home/layout.json"}],
            }), encoding="utf-8")
            sym_err = self.run_cli("check-symmetry", "--layout", str(idx_p), "--groups", "a,b")
            self.assertNotEqual(sym_err.returncode, 0)
            self.assertIn("multi-page", (sym_err.stderr + sym_err.stdout).lower())

            # 2. match-bg where layer is larger than orig -> no valid window -> non-zero exit (never mae=1e9 exit 0).
            orig_p = work / "orig.png"
            layer_p = work / "layer_too_big.png"
            Image.new("RGB", (40, 40), (10, 20, 30)).save(orig_p)
            Image.new("RGBA", (80, 80), (200, 50, 50, 255)).save(layer_p)
            m_err = self.run_cli("match-bg", "--orig", str(orig_p), "--layer", str(layer_p))
            self.assertNotEqual(m_err.returncode, 0)


if __name__ == "__main__":
    unittest.main()
