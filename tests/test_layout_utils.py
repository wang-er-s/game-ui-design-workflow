from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from layout_utils import (  # noqa: E402
    clamp_margin_pair,
    compute_nine_slice_target_margins,
    normalize_shared_ref,
    project_file,
    resolve_layer_hires_size,
    resolve_v3_path,
    validate_layout,
)


class LayoutUtilsTests(unittest.TestCase):
    def test_project_file_and_resolve_v3_path_containment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "demo"
            (project / "assets" / "shared" / "layers").mkdir(parents=True)
            (project / "pages" / "home" / "layers_1to1").mkdir(parents=True)
            btn = project / "assets" / "shared" / "layers" / "shared_btn.png"
            Image.new("RGBA", (80, 40), (10, 200, 60, 255)).save(btn)
            page_dir = project / "pages" / "home"

            self.assertEqual(
                resolve_v3_path(project, "../../assets/shared/layers/shared_btn.png", page_dir, "home"),
                btn.resolve(),
            )
            # Missing in-project file raises FileNotFoundError, NOT 'escapes project'.
            with self.assertRaises(FileNotFoundError):
                resolve_v3_path(project, "../../assets/shared/layers/missing.png", page_dir, "home")
            # Outside project raises ValueError.
            with self.assertRaisesRegex(ValueError, "escapes project"):
                resolve_v3_path(project, "../../../outside.png", page_dir, "home")
            with self.assertRaisesRegex(ValueError, "relative"):
                project_file(project, "/etc/passwd")

    def test_nine_slice_margin_parity_symmetric_clamp_zero_and_omitted_hires(self) -> None:
        # Symmetric clamp preserves symmetry (5, 5, 8) -> (3, 3).
        self.assertEqual(clamp_margin_pair(5, 5, 8), (3, 3))
        # Explicit all-zero 9-slice margins stay zero instead of falling back to 0.25 ratio.
        self.assertEqual(
            compute_nine_slice_target_margins(200, 100, 200, 100, {"type": "9-slice", "margins": [0, 0, 0, 0]}),
            (0, 0, 0, 0),
        )
        # Dual-axis proportional cap when border_scale=1.0 hits narrow axis limit.
        m = compute_nine_slice_target_margins(
            200, 200, 300, 100, {"type": "9-slice", "margins": [80, 80, 80, 80], "border_scale": 1.0}
        )
        self.assertEqual(m[0], m[1])
        self.assertEqual(m[2], m[3])
        self.assertLess(m[0] + m[1], 110)
        self.assertLess(m[2] + m[3], 100)

        # resolve_layer_hires_size falls back to layers/<basename> when hires_file is omitted.
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "layers").mkdir()
            (project / "layers_1to1").mkdir()
            Image.new("RGBA", (200, 120), "red").save(project / "layers" / "panel.png")
            Image.new("RGBA", (100, 60), "red").save(project / "layers_1to1" / "panel.png")
            self.assertEqual(
                resolve_layer_hires_size(project, {"id": "p", "file": "layers_1to1/panel.png"}, project),
                (200, 120),
            )

    def test_validate_layout_rejects_bool_bad_border_scale_and_hires_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "secret.png"
            Image.new("RGBA", (20, 20), "red").save(outside)
            project = Path(tmp) / "proj"
            (project / "layers_1to1").mkdir(parents=True)
            Image.new("RGBA", (20, 20), "blue").save(project / "layers_1to1" / "a.png")

            base = {
                "schema_version": 3,
                "screen_id": "home",
                "canvas": {"width": 100, "height": 100},
                "layers": [{"zIndex": 0, "id": "a", "file": "layers_1to1/a.png", "x": 0, "y": 0, "width": 20, "height": 20}],
            }
            self.assertEqual(list(validate_layout(project, base)), ["layers_1to1/a.png"])

            for mut_fn, msg in [
                (lambda d: d.update({"pages": [], "layers": []}), "cannot mix"),
                (lambda d: d["layers"][0].update({"zIndex": True}), "integer zIndex"),
                (lambda d: d["layers"][0].update({"hires_file": "../../../secret.png"}), "escapes project"),
                (lambda d: d["layers"][0].update({"slice": {"type": "9-slice", "border_scale": "bad"}}), "border_scale"),
                (lambda d: d.update({"texts": [{"text": "hi", "zIndex": True}]}), "texts\\[0\\]\\.zIndex"),
            ]:
                bad = json.loads(json.dumps(base))
                mut_fn(bad)
                with self.assertRaisesRegex(ValueError, msg):
                    validate_layout(project, bad)

            self.assertEqual(normalize_shared_ref("assets/shared/layers/btn.png", "hover"), "btn@hover")
            self.assertEqual(normalize_shared_ref("btn@disabled"), "btn@disabled")


if __name__ == "__main__":
    unittest.main()
