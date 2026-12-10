"""Tests for pure v3 direct-layer-split asset library construction and batch review checks."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from asset_library import (  # type: ignore[import-not-found] # noqa: E402
    build_library_from_shared_dir,
    check_shared_reviews,
    load_library,
    reference_key,
)
from shared_resource_review import load_batch  # type: ignore[import-not-found] # noqa: E402

BUTTON = (20, 12)


def make_button_png(path: Path, color: tuple[int, int, int, int] = (220, 60, 50, 255)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", BUTTON, color)
    ImageDraw.Draw(im).rectangle((6, 3, 13, 8), fill=(250, 240, 230, 255))
    im.save(path)


class AssetLibraryTests(unittest.TestCase):
    def test_reference_key_and_load_library_validation(self) -> None:
        self.assertEqual(reference_key({"component_id": "close_button"}), "close_button")
        self.assertEqual(reference_key({"component_id": "close_button", "state": "normal"}), "close_button@normal")
        for malformed in (
            "close_button",
            {"component_id": "close-button"},
            {"component_id": "Close Button"},
            {"component_id": "a", "state": ""},
            {"component_id": "a", "path": "x.png"},
        ):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                reference_key(malformed)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            btn = root / "assets" / "shared" / "layers" / "close_button.png"
            make_button_png(btn)
            lib_path = root / "contracts" / "asset-library.json"
            build_library_from_shared_dir(lib_path, btn.parent, project=root)
            loaded = load_library(lib_path)
            self.assertEqual(list(loaded), ["close_button"])
            self.assertEqual(loaded["close_button"]["file"], btn.resolve())

    def test_direct_layer_split_from_shared_dir_builds_library_and_optional_batch_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "multipage-project"
            shared_dir = project / "assets" / "shared" / "layers"
            make_button_png(shared_dir / "shared_btn_green.png")
            make_button_png(shared_dir / "shared_icon_coin.png", (240, 200, 40, 255))

            manifest_path = project / "shared_manifest.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "shared_assets": [
                            {
                                "id": "shared_btn_green",
                                "file": "assets/shared/layers/shared_btn_green.png",
                                "category": "button",
                                "donor_page": "home",
                                "used_in_pages": ["home", "shop"],
                                "slice_type": "9-slice",
                            },
                            {
                                "id": "shared_icon_coin",
                                "file": "assets/shared/layers/shared_icon_coin.png",
                                "category": "icon",
                                "donor_page": "home",
                                "used_in_pages": ["home", "shop"],
                                "slice_type": "1:1",
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )

            out_lib = project / "contracts" / "asset-library.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "asset_library.py"),
                    "build",
                    "--output",
                    str(out_lib),
                    "--from-shared-dir",
                    str(shared_dir),
                    "--shared-manifest",
                    str(manifest_path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            raw = json.loads(out_lib.read_text(encoding="utf-8"))
            self.assertEqual(raw["mode"], "direct-layer-split")
            library = load_library(out_lib)
            self.assertEqual(sorted(library.keys()), ["shared_btn_green", "shared_icon_coin"])

            # Without explicit review batch, check_shared_reviews passes in direct-layer-split mode.
            check_shared_reviews(project, raw["assets"])

            # With explicit shared-review.json batch, approval & candidate SHA-256 verification are enforced.
            digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
            ref_png = shared_dir / "shared_icon_coin.png"
            btn_png = shared_dir / "shared_btn_green.png"
            for item in raw["assets"]:
                item["batch_id"] = "batch-v1"
            btn_meta = next(a for a in raw["assets"] if a["name"] == "shared_btn_green")
            coin_meta = next(a for a in raw["assets"] if a["name"] == "shared_icon_coin")
            batch_file = project / "shared-review.json"
            batch_file.write_text(
                json.dumps(
                    {
                        "project_id": project.name,
                        "items": [
                            {
                                "id": "b1",
                                "index": 1,
                                "resource_id": "shared_btn_green",
                                "name": "shared_btn_green",
                                "component_id": btn_meta.get("component_id"),
                                "state": btn_meta.get("state"),
                                "reference": {"path": ref_png.relative_to(project).as_posix(), "sha256": digest(ref_png), "size": list(BUTTON)},
                                "candidate": {"path": btn_png.relative_to(project).as_posix(), "sha256": digest(btn_png), "size": list(BUTTON)},
                            },
                            {
                                "id": "b2",
                                "index": 2,
                                "resource_id": "shared_icon_coin",
                                "name": "shared_icon_coin",
                                "component_id": coin_meta.get("component_id"),
                                "state": coin_meta.get("state"),
                                "reference": {"path": ref_png.relative_to(project).as_posix(), "sha256": digest(ref_png), "size": list(BUTTON)},
                                "candidate": {"path": ref_png.relative_to(project).as_posix(), "sha256": digest(ref_png), "size": list(BUTTON)},
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            batch_obj = load_batch(batch_file, project / "shared-review.html", project)
            result_obj = {
                "type": "shared-resource-human-review",
                "submitted_at": "2026-12-10T00:00:00Z",
                "batch_id": batch_obj["batch_id"],
                "project_id": project.name,
                "items": [
                    {
                        "id": it["id"],
                        "index": it["index"],
                        "name": it.get("name"),
                        "resource_id": it["resource_id"],
                        "status": "pass",
                        "reference": {"sha256": it["reference"]["sha256"]},
                        "candidate": {"sha256": it["candidate"]["sha256"]},
                    }
                    for it in batch_obj["items"]
                ],
            }
            (project / "shared-review-result.json").write_text(json.dumps(result_obj), encoding="utf-8")
            (project / "contracts" / "approvals.yaml").write_text(
                yaml.safe_dump(
                    {
                        "schema_version": 1,
                        "project_id": project.name,
                        "approvals": [
                            {
                                "gate": "shared-assets",
                                "target": "batch-v1",
                                "quote": "一致",
                                "recorded_at": "2026-12-10",
                                "review_manifest": "shared-review.json",
                                "review_result": "shared-review-result.json",
                            }
                        ],
                    },
                    allow_unicode=True,
                ),
                encoding="utf-8",
            )
            check_shared_reviews(project, raw["assets"])

            # Regression P1 #7: explicit unapproved batch_id MUST NOT fall back to old approved batch-v1!
            raw["assets"][0]["batch_id"] = "batch-v2"
            with self.assertRaisesRegex(ValueError, "batch-v2: missing user shared-assets approval"):
                check_shared_reviews(project, raw["assets"])
            raw["assets"][0]["batch_id"] = "batch-v1"

            # Tampered SHA-256 fails batch verification.
            result_obj["items"][0]["candidate"]["sha256"] = "0" * 64
            (project / "shared-review-result.json").write_text(json.dumps(result_obj), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "mismatched shared review item"):
                check_shared_reviews(project, raw["assets"])

    def test_from_shared_dir_normalizes_hyphenated_filenames_without_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp) / "shared"
            make_button_png(shared / "shared-btn-close.png")
            out_lib = Path(tmp) / "asset-library.json"
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "asset_library.py"), "build", "--from-shared-dir", str(shared), "--output", str(out_lib)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            lib = load_library(out_lib)
            self.assertIn("shared_btn_close", lib)


if __name__ == "__main__":
    unittest.main()
