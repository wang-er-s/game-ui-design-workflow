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
SCRIPT = ROOT / "scripts" / "matte_extract.py"


class MatteExtractTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_chroma_key_flood_fill_protects_pink_clears_hole_unmixes_and_pad0_crops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # 160x120 magenta canvas with a 80x60 object at x=40..120, y=30..90.
            arr = np.zeros((120, 160, 3), dtype=np.uint8)
            arr[:, :] = (255, 0, 255)

            # Solid orange body with dark border.
            arr[30:90, 40:120] = (45, 25, 15)
            arr[33:87, 43:117] = (240, 155, 30)

            # Interior warm-pink accent (like Shiba tongue) — MUST NOT be punched out!
            arr[42:56, 55:75] = (245, 145, 165)

            # Enclosed pure magenta hole (like rope triangle) — MUST be cleared!
            arr[60:74, 85:100] = (255, 0, 255)

            # Simulated 1px JPEG blended magenta fringe along top outer edge (y=29, x=42..118).
            # 50% dark border (45, 25, 15) + 50% magenta (255, 0, 255) = (150, 12, 135).
            arr[29, 42:118] = (150, 12, 135)

            src = work / "raw_chroma.jpg"
            Image.fromarray(arr, mode="RGB").save(src, format="PNG")
            out = work / "extracted.png"

            proc = self.run_cli(
                "--input", str(src),
                "--output", str(out),
                "--key-color", "#FF00FF",
                "--pad", "0",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            meta = json.loads(proc.stdout)
            self.assertEqual(meta["mode"], "chroma-key")
            self.assertEqual(meta["key_color"], "#FF00FF")
            self.assertEqual(meta["holes_removed"], 1)
            self.assertEqual(meta["pad"], 0)

            with Image.open(out) as res_im:
                res = np.array(res_im.convert("RGBA"), dtype=np.uint8)

            # Strict pad=0: every border row/col has visible pixels (>16 alpha).
            alpha = res[:, :, 3]
            self.assertTrue((alpha[0, :] > 16).any())
            self.assertTrue((alpha[-1, :] > 16).any())
            self.assertTrue((alpha[:, 0] > 16).any())
            self.assertTrue((alpha[:, -1] > 16).any())

            # Map original coordinates into cropped image using crop_bbox.
            cx0, cy0, cw, ch = meta["crop_bbox"]
            self.assertEqual([cw, ch], meta["output_size"])

            # Warm pink tongue interior must remain completely opaque (alpha == 255).
            pink_patch = res[45 - cy0 : 53 - cy0, 58 - cx0 : 72 - cx0]
            self.assertTrue((pink_patch[:, :, 3] == 255).all())

            # Enclosed magenta hole must be fully transparent (alpha == 0).
            hole_patch = res[62 - cy0 : 72 - cy0, 87 - cx0 : 98 - cx0]
            self.assertTrue((hole_patch[:, :, 3] == 0).all())

            # Unmixed fringe row (if retained above alpha threshold) must have low magenta spill.
            if cy0 <= 29:
                fringe_row = res[29 - cy0, 44 - cx0 : 116 - cx0]
                vis = fringe_row[fringe_row[:, 3] > 16]
                if vis.size:
                    magenta_excess = np.minimum(vis[:, 0].astype(int), vis[:, 2].astype(int)) - vis[:, 1].astype(int)
                    self.assertLess(float(magenta_excess.mean()), 45.0)

    def test_native_alpha_passthrough_tight_crops_to_pad0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            arr = np.zeros((100, 100, 4), dtype=np.uint8)
            arr[20:70, 15:85] = (30, 180, 90, 255)
            src = work / "native.png"
            out = work / "tight.png"
            Image.fromarray(arr, mode="RGBA").save(src)

            proc = self.run_cli("--input", str(src), "--output", str(out), "--key-color", "auto")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            meta = json.loads(proc.stdout)
            self.assertEqual(meta["mode"], "native-alpha")
            self.assertEqual(meta["output_size"], [70, 50])
            self.assertEqual(meta["crop_bbox"], [15, 20, 70, 50])

    def test_split_side_by_side_two_icons(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            arr = np.zeros((80, 200, 3), dtype=np.uint8)
            arr[:, :] = (255, 0, 255)
            # Left icon: 30x40 at x=20..50, y=20..60
            arr[20:60, 20:50] = (50, 180, 250)
            # Right icon: 36x32 at x=130..166, y=24..56
            arr[24:56, 130:166] = (250, 200, 40)

            src = work / "packed_icons.png"
            out_dir = work / "split"
            Image.fromarray(arr, mode="RGB").save(src)

            proc = self.run_cli(
                "--input", str(src),
                "--output", str(out_dir),
                "--key-color", "#FF00FF",
                "--split-side-by-side", "2",
                "--names", "badge_bolt,badge_clock",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            items = payload["items"]
            self.assertEqual(len(items), 2)
            self.assertTrue((out_dir / "badge_bolt.png").is_file())
            self.assertTrue((out_dir / "badge_clock.png").is_file())
            self.assertEqual(items[0]["output_size"], [30, 40])
            self.assertEqual(items[1]["output_size"], [36, 32])

    def test_crop_roi_crop_only_and_direct_roi_matte_with_no_holes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # 200x160 image: uniform green panel on right (x=90..190, y=20..140)
            arr = np.zeros((160, 200, 3), dtype=np.uint8)
            arr[:, :] = (30, 60, 120)
            arr[20:140, 90:190] = (100, 200, 60)

            # White icon inside green panel (x=115..165, y=45..105) with enclosed matching-green cutout (130..150, 65..85)
            arr[45:105, 115:165] = (255, 255, 255)
            arr[65:85, 130:150] = (100, 200, 60)

            src = work / "full.png"
            Image.fromarray(arr, mode="RGB").save(src)

            # 1. --crop-roi + --crop-pad + --crop-only saves lossless expanded ROI without matte/trim.
            crop_only_out = work / "crop_only.png"
            proc_crop = self.run_cli(
                "--input", str(src),
                "--output", str(crop_only_out),
                "--crop-roi", "115,45,50,60",
                "--crop-pad", "10",
                "--crop-only",
            )
            self.assertEqual(proc_crop.returncode, 0, proc_crop.stderr)
            meta_crop = json.loads(proc_crop.stdout)
            self.assertEqual(meta_crop["mode"], "crop-only")
            self.assertEqual(meta_crop["crop_bbox"], [105, 35, 70, 80])
            self.assertEqual(meta_crop["output_size"], [70, 80])
            with Image.open(crop_only_out) as cim:
                self.assertEqual(cim.size, (70, 80))
                self.assertEqual(cim.mode, "RGB")

            # 2. Direct ROI matte extraction without --no-holes clears the interior pure-green cutout.
            matte_holes_out = work / "matte_holes.png"
            proc_holes = self.run_cli(
                "--input", str(src),
                "--output", str(matte_holes_out),
                "--crop-roi", "105,35,70,80",
                "--key-color", "auto",
                "--pad", "0",
            )
            self.assertEqual(proc_holes.returncode, 0, proc_holes.stderr)
            meta_holes = json.loads(proc_holes.stdout)
            self.assertEqual(meta_holes["holes_removed"], 1)
            self.assertEqual(meta_holes["output_size"], [50, 60])
            with Image.open(matte_holes_out) as him:
                harr = np.array(him.convert("RGBA"), dtype=np.uint8)
                self.assertTrue((harr[20:40, 15:35, 3] == 0).all())

            # 3. Direct ROI matte extraction WITH --no-holes keeps the enclosed interior solid.
            matte_noholes_out = work / "matte_noholes.png"
            proc_noholes = self.run_cli(
                "--input", str(src),
                "--output", str(matte_noholes_out),
                "--crop-roi", "105,35,70,80",
                "--key-color", "auto",
                "--pad", "0",
                "--no-holes",
            )
            self.assertEqual(proc_noholes.returncode, 0, proc_noholes.stderr)
            meta_noholes = json.loads(proc_noholes.stdout)
            self.assertEqual(meta_noholes["holes_removed"], 0)
            self.assertEqual(meta_noholes["output_size"], [50, 60])
            with Image.open(matte_noholes_out) as nhim:
                nharr = np.array(nhim.convert("RGBA"), dtype=np.uint8)
                self.assertTrue((nharr[20:40, 15:35, 3] == 255).all())

    def test_blue_on_magenta_has_no_purple_halo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            arr = np.zeros((100, 100, 3), dtype=np.uint8)
            arr[:, :] = (255, 0, 255)
            fg = np.array((15, 110, 250), dtype=np.float32)
            bg = np.array((255, 0, 255), dtype=np.float32)
            arr[22:78, 22:78] = fg.astype(np.uint8)
            # 2px blended fringe: 80% fg on ring 1, 50% fg on outer ring 0.
            ring1_col = np.round(0.8 * fg + 0.2 * bg).astype(np.uint8)
            ring0_col = np.round(0.5 * fg + 0.5 * bg).astype(np.uint8)
            arr[21, 21:79] = ring1_col
            arr[78, 21:79] = ring1_col
            arr[21:79, 21] = ring1_col
            arr[21:79, 78] = ring1_col
            arr[20, 20:80] = ring0_col
            arr[79, 20:80] = ring0_col
            arr[20:80, 20] = ring0_col
            arr[20:80, 79] = ring0_col

            src = work / "blue.png"
            out = work / "blue_out.png"
            Image.fromarray(arr, mode="RGB").save(src)

            proc = self.run_cli("--input", str(src), "--output", str(out), "--key-color", "#FF00FF", "--pad", "0")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with Image.open(out) as im:
                res = np.array(im.convert("RGBA"), dtype=np.uint8)
            edge = np.concatenate([res[0, :, :], res[1, :, :]], axis=0)
            vis = edge[edge[:, 3] > 16]
            self.assertGreater(vis.size, 0)
            self.assertLess(float(vis[:, 0].mean()), 45.0)
            self.assertGreater(float(res[0, 30, 3]), 60.0)
            self.assertLess(float(res[0, 30, 3]), 200.0)

    def test_cream_on_magenta_has_no_yellowgreen_shift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            arr = np.zeros((100, 100, 3), dtype=np.uint8)
            arr[:, :] = (255, 0, 255)
            fg = np.array((240, 190, 130), dtype=np.float32)
            bg = np.array((255, 0, 255), dtype=np.float32)
            arr[22:78, 22:78] = fg.astype(np.uint8)
            ring1_col = np.round(0.8 * fg + 0.2 * bg).astype(np.uint8)
            ring0_col = np.round(0.65 * fg + 0.35 * bg).astype(np.uint8)
            arr[21, 21:79] = ring1_col
            arr[20, 20:80] = ring0_col

            src = work / "cream.png"
            out = work / "cream_out.png"
            Image.fromarray(arr, mode="RGB").save(src)

            proc = self.run_cli("--input", str(src), "--output", str(out), "--key-color", "#FF00FF", "--pad", "0")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with Image.open(out) as im:
                res = np.array(im.convert("RGBA"), dtype=np.uint8)
            top_edge = res[0:2, :, :]
            vis = top_edge[top_edge[:, :, 3] > 16]
            self.assertGreater(vis.size, 0)
            self.assertTrue((vis[:, 1] <= vis[:, 0]).all())
            self.assertLessEqual(int(vis[:, 1].max()), 205)

    def test_thin_1px_dark_outline_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            arr = np.zeros((100, 100, 3), dtype=np.uint8)
            arr[:, :] = (255, 0, 255)
            arr[21:79, 21:79] = (240, 155, 30)
            # 1px dark brown outline.
            arr[20, 20:80] = (45, 25, 15)
            arr[79, 20:80] = (45, 25, 15)
            arr[20:80, 20] = (45, 25, 15)
            arr[20:80, 79] = (45, 25, 15)
            # 1px blended fringe outside the dark outline.
            arr[19, 20:80] = (150, 12, 135)

            src = work / "outline.png"
            out = work / "outline_out.png"
            Image.fromarray(arr, mode="RGB").save(src)

            proc = self.run_cli("--input", str(src), "--output", str(out), "--key-color", "#FF00FF", "--pad", "0")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            meta = json.loads(proc.stdout)
            cx0, cy0, _, _ = meta["crop_bbox"]
            with Image.open(out) as im:
                res = np.array(im.convert("RGBA"), dtype=np.uint8)
            outline_row = res[20 - cy0, 25 - cx0 : 75 - cx0]
            self.assertTrue((outline_row[:, 3] == 255).all())
            self.assertLess(int(outline_row[:, :3].max()), 70)

    def test_tiny_isolated_specks_removed_but_multipart_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            arr = np.zeros((140, 140, 3), dtype=np.uint8)
            arr[:, :] = (255, 0, 255)
            # Main 60x60 body (3600 px).
            arr[40:100, 40:100] = (60, 190, 240)
            # Legitimate 8x8 secondary dot (64 px >= 16).
            arr[108:116, 60:68] = (255, 255, 255)
            # Stray 2x2 isolated speck (4 px < 16) far above.
            arr[10:12, 70:72] = (250, 250, 250)

            src = work / "speck.png"
            out_clean = work / "clean.png"
            out_raw = work / "raw_keep.png"
            Image.fromarray(arr, mode="RGB").save(src)

            proc = self.run_cli("--input", str(src), "--output", str(out_clean), "--key-color", "#FF00FF", "--pad", "0")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            meta = json.loads(proc.stdout)
            self.assertEqual(meta["specks_removed"], 1)
            # Tight crop starts at y=40 (stray speck at y=10..12 excluded) and ends at y=116 (keeps 8x8 dot).
            self.assertEqual(meta["crop_bbox"], [40, 40, 60, 76])

            proc_keep = self.run_cli(
                "--input", str(src), "--output", str(out_raw),
                "--key-color", "#FF00FF", "--pad", "0", "--min-component-area", "0",
            )
            self.assertEqual(proc_keep.returncode, 0, proc_keep.stderr)
            meta_keep = json.loads(proc_keep.stdout)
            self.assertEqual(meta_keep["specks_removed"], 0)
            self.assertEqual(meta_keep["crop_bbox"][1], 10)

    def test_midgray_and_royalblue_decontaminated_without_ring1_bypass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            bg = np.array([255, 0, 255], dtype=np.float32)
            for name, fg_rgb in [("midgray", (128, 128, 128)), ("royalblue", (60, 100, 230))]:
                with self.subTest(color=name):
                    arr = np.zeros((100, 100, 3), dtype=np.uint8)
                    arr[:, :] = (255, 0, 255)
                    fg = np.array(fg_rgb, dtype=np.float32)
                    arr[22:78, 22:78] = fg.astype(np.uint8)
                    # Ring-1 and Ring-0 blended with #FF00FF where min(dG) would have slipped through old ring1 bypass.
                    arr[21, 21:79] = np.round(0.85 * fg + 0.15 * bg).astype(np.uint8)
                    arr[20, 20:80] = np.round(0.60 * fg + 0.40 * bg).astype(np.uint8)
                    src = work / f"{name}.png"
                    out = work / f"{name}_out.png"
                    Image.fromarray(arr, mode="RGB").save(src)
                    proc = self.run_cli("--input", str(src), "--output", str(out), "--key-color", "#FF00FF", "--pad", "0")
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    with Image.open(out) as im:
                        res = np.array(im.convert("RGBA"), dtype=np.uint8)
                    top = res[0:2, :, :]
                    vis = top[top[:, :, 3] > 20]
                    self.assertGreater(vis.size, 0)
                    # On midgray/royalblue, R minus G should not jump to magenta-polluted levels (+15..+50).
                    max_rg_diff = int((vis[:, 0].astype(np.int32) - vis[:, 1].astype(np.int32)).max())
                    self.assertLessEqual(max_rg_diff, 15, f"magenta spill remained on {name}: R-G={max_rg_diff}")

    def test_rgba_alpha_preserved_native_speck_removed_zero_unmix_and_crop_roi_offset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # 1. Chroma-key with pre-existing alpha=80 edge + crop-roi full-image offset.
            rgba = np.zeros((120, 120, 4), dtype=np.uint8)
            rgba[:, :] = (255, 0, 255, 255)
            rgba[30:90, 40:100] = (40, 180, 240, 255)
            rgba[88:95, 45:95] = (40, 180, 240, 80)
            src_rgba = work / "rgba_src.png"
            out_rgba = work / "rgba_out.png"
            Image.fromarray(rgba, mode="RGBA").save(src_rgba)
            proc = self.run_cli(
                "--input", str(src_rgba), "--output", str(out_rgba),
                "--key-color", "#FF00FF", "--pad", "0", "--crop-roi", "20,20,90,90",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            meta = json.loads(proc.stdout)
            self.assertEqual(meta["crop_bbox"], [40, 30, 60, 65])
            with Image.open(out_rgba) as im:
                out_arr = np.array(im.convert("RGBA"), dtype=np.uint8)
            shadow_row = out_arr[-2, 10:40, 3]
            self.assertTrue(((shadow_row > 60) & (shadow_row < 110)).all(), shadow_row)

            # 2. Native-alpha removes isolated 2x2 alpha speck.
            nat = np.zeros((100, 100, 4), dtype=np.uint8)
            nat[30:70, 30:70] = (100, 200, 100, 255)
            nat[5:7, 5:7] = (255, 255, 255, 255)
            src_nat = work / "nat.png"
            out_nat = work / "nat_out.png"
            Image.fromarray(nat, mode="RGBA").save(src_nat)
            proc_nat = self.run_cli("--input", str(src_nat), "--output", str(out_nat), "--pad", "0")
            self.assertEqual(proc_nat.returncode, 0, proc_nat.stderr)
            meta_nat = json.loads(proc_nat.stdout)
            self.assertEqual(meta_nat["specks_removed"], 1)
            self.assertEqual(meta_nat["crop_bbox"], [30, 30, 40, 40])

            # 3. --unmix-radius 0 skips ring-0 despill alteration.
            arr0 = np.zeros((80, 80, 3), dtype=np.uint8)
            arr0[:, :] = (255, 0, 255)
            arr0[21:59, 21:59] = (230, 230, 230)
            arr0[20, 20:60] = (240, 140, 240)
            src0 = work / "no_unmix.png"
            out0 = work / "no_unmix_out.png"
            Image.fromarray(arr0, mode="RGB").save(src0)
            proc0 = self.run_cli(
                "--input", str(src0), "--output", str(out0),
                "--key-color", "#FF00FF", "--pad", "0", "--unmix-radius", "0",
            )
            self.assertEqual(proc0.returncode, 0, proc0.stderr)
            with Image.open(out0) as im:
                res0 = np.array(im.convert("RGBA"), dtype=np.uint8)
            self.assertGreater(int(res0[0, 10, 0]), 220)
            self.assertGreater(int(res0[0, 10, 2]), 220)

    def test_green_stroke_preservation_and_rgba_outer_transparent_floodfill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # 1. P1 #8: 2px pure-green (0, 200, 0) stroke on #FF00FF must preserve G > 140 after despill.
            arr_g = np.zeros((80, 80, 3), dtype=np.uint8)
            arr_g[:, :] = (255, 0, 255)
            arr_g[20:60, 20:60] = (0, 200, 0)
            arr_g[22:58, 22:58] = (230, 230, 230)
            src_g = work / "green_stroke.png"
            out_g = work / "green_stroke_out.png"
            Image.fromarray(arr_g, mode="RGB").save(src_g)
            proc_g = self.run_cli("--input", str(src_g), "--output", str(out_g), "--key-color", "#FF00FF", "--pad", "0")
            self.assertEqual(proc_g.returncode, 0, proc_g.stderr)
            with Image.open(out_g) as im:
                res_g = np.array(im.convert("RGBA"), dtype=np.uint8)
            # Outer boundary of green stroke (row 0 of cropped output) should keep vibrant green G > 140.
            self.assertGreater(int(res_g[0, 20, 1]), 140)
            self.assertGreater(int(res_g[0, 20, 3]), 200)

            # 2. P2 #8: RGBA outer transparent border around #FF00FF bg + interior transparent hole with --no-holes.
            arr_rgba = np.zeros((80, 80, 4), dtype=np.uint8)
            arr_rgba[:, :] = (0, 0, 0, 0)  # outer transparent margin
            arr_rgba[5:75, 5:75] = (255, 0, 255, 255)  # inner key background
            arr_rgba[20:60, 20:60] = (220, 40, 40, 255)  # opaque red frame
            arr_rgba[32:48, 32:48] = (0, 0, 0, 0)  # enclosed native transparent hole
            src_rgba = work / "outer_trans.png"
            out_rgba = work / "outer_trans_out.png"
            Image.fromarray(arr_rgba, mode="RGBA").save(src_rgba)
            proc_r = self.run_cli(
                "--input", str(src_rgba), "--output", str(out_rgba),
                "--key-color", "#FF00FF", "--no-holes", "--pad", "0",
            )
            self.assertEqual(proc_r.returncode, 0, proc_r.stderr)
            meta_r = json.loads(proc_r.stdout)
            self.assertEqual(meta_r["crop_bbox"], [20, 20, 40, 40])
            with Image.open(out_rgba) as im:
                res_r = np.array(im.convert("RGBA"), dtype=np.uint8)
            # Enclosed native transparent hole stays alpha=0, frame stays opaque red.
            self.assertEqual(int(res_r[20, 20, 3]), 0)
            self.assertEqual(int(res_r[5, 5, 0]), 220)
            self.assertEqual(int(res_r[5, 5, 3]), 255)


if __name__ == "__main__":
    unittest.main()
