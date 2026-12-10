import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
_SKIP_REASON = None
MODULE = None
try:
    SPEC = importlib.util.spec_from_file_location("transparent_reconstruction", ROOT / "experiments/transparent-reconstruction/build.py")
    MODULE = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(MODULE)
except ModuleNotFoundError as exc:
    _SKIP_REASON = f"optional experiment dependency unavailable: {exc}"


@unittest.skipIf(_SKIP_REASON is not None, _SKIP_REASON or "")
class TransparentReconstructionTest(unittest.TestCase):
    def test_harmonic_fill_recovers_linear_surface(self):
        y, x = np.mgrid[:40, :50]
        original = np.stack([60+x+2*y, 90+x, 120+y], axis=-1).astype(np.uint8)
        missing = np.zeros((40, 50), dtype=bool)
        missing[8:33, 9:41] = True
        dirty = original.copy()
        dirty[missing] = [255, 0, 255]
        restored = MODULE.harmonic_fill(dirty, missing)
        np.testing.assert_array_equal(restored, original)

    def test_harmonic_fill_requires_closed_boundary(self):
        image = np.zeros((15, 20, 3), dtype=np.uint8)
        mask = np.ones((15, 20), dtype=bool)
        with self.assertRaises(ValueError):
            MODULE.harmonic_fill(image, mask)

    def test_transparent_sprite_composes_back_without_rectangular_background(self):
        bg = Image.new("RGB", (120, 100), (60, 180, 210))
        alpha = Image.new("L", (480, 400))
        ImageDraw.Draw(alpha).ellipse((110, 70, 370, 330), fill=255)
        alpha = alpha.resize(bg.size, Image.Resampling.LANCZOS)
        foreground = Image.new("RGB", bg.size, (240, 180, 35))
        original = Image.composite(foreground, bg, alpha)
        rgba, clean, _, _ = MODULE.separate(np.array(original), "icon")
        reconstructed = Image.alpha_composite(Image.fromarray(clean).convert("RGBA"), Image.fromarray(rgba)).convert("RGB")
        self.assertLessEqual(np.abs(np.array(reconstructed).astype(int)-np.array(original).astype(int)).max(), 1)
        self.assertEqual(int(rgba[0, 0, 3]), 0)
        self.assertEqual(int(rgba[50, 60, 3]), 255)
        self.assertTrue(np.all(rgba[rgba[:, :, 3] == 0, :3] == 0))
        self.assertTrue(((rgba[:, :, 3] > 0) & (rgba[:, :, 3] < 255)).any())

    def test_decomposition_has_no_duplicate_parent_and_composite_effect(self):
        catalog = json.loads((ROOT / "experiments/home-element-gallery/catalog.json").read_text())
        definitions = MODULE.definitions(catalog, "full")
        ids = [item["id"] for item in definitions]
        self.assertEqual(len(ids), 49)
        self.assertEqual(len(set(ids)), len(ids))
        self.assertNotIn("income-effect", ids)
        self.assertIn("income-effect-icon", ids)
        self.assertIn("income-effect-value", ids)
        for item in definitions:
            if item["parent"] != "scene":
                self.assertLess(ids.index(item["id"]), ids.index(item["parent"]))

    def test_rejects_wrong_source_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "wrong.png"
            source.write_bytes(b"not the approved source")
            output = Path(tmp) / "run"
            with self.assertRaises(ValueError):
                MODULE.build(source, output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
