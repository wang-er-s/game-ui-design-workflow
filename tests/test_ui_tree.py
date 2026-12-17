from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_ui_tree import annotate_page_layout, build_ui_tree, format_tree  # noqa: E402
from export_engine_manifest import export_independent_v3  # noqa: E402
from layout_utils import compute_anchored_rect, validate_layout  # noqa: E402
from rebuild_and_verify import rebuild_and_verify  # noqa: E402


class UiTreeAndAnchorTests(unittest.TestCase):
    def _sample_layout(self) -> dict:
        return {
            "schema_version": 3,
            "screen_id": "modal-demo",
            "canvas": {"width": 800, "height": 1200},
            "layers": [
                {"zIndex": 0, "id": "bg_scene_full", "file": "layers_1to1/bg.png", "x": 0, "y": 0, "width": 800, "height": 1200},
                {"zIndex": 10, "id": "panel_modal", "file": "layers_1to1/panel.png", "x": 100, "y": 300, "width": 600, "height": 600},
                {"zIndex": 20, "id": "btn_ok", "file": "layers_1to1/btn.png", "x": 200, "y": 760, "width": 400, "height": 100},
                {"zIndex": 25, "id": "icon_star", "file": "layers_1to1/icon.png", "x": 220, "y": 780, "width": 60, "height": 60},
            ],
            "texts": [
                {"id": "txt_ok", "text": "Confirm", "centerX": 420, "centerY": 810, "fontSize": 32, "zIndex": 30},
            ],
        }

    def test_infer_hierarchy_and_anchors_and_preserve_overrides(self) -> None:
        data = self._sample_layout()
        data["layers"][1]["anchor"] = "top-center"  # manual override must be kept
        annotate_page_layout(data)

        by_id = {l["id"]: l for l in data["layers"]}
        self.assertIsNone(by_id["bg_scene_full"]["parent"])
        self.assertEqual(by_id["bg_scene_full"]["anchor"], "stretch-full")
        self.assertIsNone(by_id["panel_modal"]["parent"])
        self.assertEqual(by_id["panel_modal"]["anchor"], "top-center")
        self.assertEqual(by_id["btn_ok"]["parent"], "panel_modal")
        self.assertEqual(by_id["btn_ok"]["anchor"], "bottom-center")
        self.assertEqual(by_id["icon_star"]["parent"], "btn_ok")
        self.assertEqual(by_id["icon_star"]["anchor"], "middle-left")
        self.assertEqual(data["texts"][0]["parent"], "btn_ok")
        self.assertEqual(data["texts"][0]["anchor"], "center")

        tree_txt = format_tree(data)
        self.assertIn("panel_modal", tree_txt)
        self.assertIn("txt_ok", tree_txt)

    def test_anchored_rect_math_and_validation_rejects_cycles_and_bad_anchors(self) -> None:
        # stretch-full inside 800x1200 -> zero offsets
        full = compute_anchored_rect((0, 0, 800, 1200), (0, 0, 800, 1200), "stretch-full")
        self.assertEqual(full["offsetMin"], [0.0, 0.0])
        self.assertEqual(full["offsetMax"], [0.0, 0.0])

        # top-left child (120, 320, 60, 40) inside parent (100, 300, 600, 600)
        tl = compute_anchored_rect((120, 320, 60, 40), (100, 300, 600, 600), "top-left")
        # left=20, top=20 -> center at (+50, -40) relative to parent top-left
        self.assertEqual((tl["anchoredX"], tl["anchoredY"]), (50.0, -40.0))
        self.assertEqual(tl["sizeDelta"], [60.0, 40.0])

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "layers_1to1").mkdir()
            for fn, sz in (("bg.png", (800, 1200)), ("panel.png", (600, 600)), ("btn.png", (400, 100)), ("icon.png", (60, 60))):
                Image.new("RGBA", sz, (255, 255, 255, 255)).save(proj / "layers_1to1" / fn)

            data = self._sample_layout()
            annotate_page_layout(data)
            validate_layout(proj, data)

            # Cycle must be rejected
            cyclic = json.loads(json.dumps(data))
            cyclic["layers"][1]["parent"] = "btn_ok"
            with self.assertRaisesRegex(ValueError, "cyclic parent"):
                validate_layout(proj, cyclic)

            # Unknown anchor preset must be rejected
            bad_anc = json.loads(json.dumps(data))
            bad_anc["layers"][1]["anchor"] = "diagonal-weird"
            with self.assertRaisesRegex(ValueError, "unsupported anchor"):
                validate_layout(proj, bad_anc)

    def test_end_to_end_tree_export_and_html_preview(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "v3-direct-split-demo"
            shutil.copytree(ROOT / "examples" / "v3-direct-split-demo", proj)

            layout_path = proj / "layout.json"
            build_ui_tree(layout_path)
            layout = json.loads(layout_path.read_text(encoding="utf-8"))
            validate_layout(proj, layout)

            unity = export_independent_v3(proj, layout, "unity")
            self.assertTrue(all("anchor" in p and "parent" in p and "offsetMin" in p for p in unity["placements"]))

            out_dir = proj / "verification_tree_test"
            rebuild_and_verify(
                layout_path=layout_path,
                hires_dir=proj / "layers",
                out_1to1=proj / "layers_1to1",
                out_dir=out_dir,
                orig_path=proj / "assets/pages/home-final.png",
                project=proj,
            )
            html_txt = (out_dir / "rebuilt_preview.html").read_text(encoding="utf-8")
            for marker in ("btnTreeMode", "buildUiHierarchyModel", "renderAnchorOverlay", "anchor-badge"):
                self.assertIn(marker, html_txt)


if __name__ == "__main__":
    unittest.main()
