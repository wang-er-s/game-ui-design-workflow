from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
import yaml
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import rebuild_and_verify as rv  # noqa: E402
from export_engine_manifest import export_manifests  # noqa: E402
from init_project import initialize  # noqa: E402
from layout_utils import layout_snapshot  # noqa: E402
from validate_project import validate  # noqa: E402
from workflow import workflow  # noqa: E402

REBUILD_SCRIPT = ROOT / "scripts" / "rebuild_and_verify.py"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assert_inline_js_valid(testcase: unittest.TestCase, html: str) -> None:
    """Validate every inline <script> block in generated HTML with node --check when node is available."""
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.DOTALL | re.IGNORECASE)
    testcase.assertTrue(scripts, "expected at least one inline <script> block")
    node = shutil.which("node")
    if not node:
        return
    with tempfile.TemporaryDirectory() as js_tmp:
        for idx, code in enumerate(scripts):
            js_file = Path(js_tmp) / f"inline_{idx}.js"
            js_file.write_text(code, encoding="utf-8")
            check = subprocess.run([node, "--check", str(js_file)], text=True, capture_output=True, check=False)
            testcase.assertEqual(check.returncode, 0, f"inline JS syntax error in script #{idx}: {check.stderr}")


class RebuildAndVerifyTests(unittest.TestCase):
    def _build_direct_split_project(self, root: Path) -> Path:
        shutil.copytree(ROOT / "templates", root / "templates")
        project, _ = initialize(root, "specs", "direct-split-demo", False)

        # Fill minimal required spec & style draft values so --strict passes.
        style_path = project / "contracts" / "style-contract.yaml"
        style = yaml.safe_load(style_path.read_text(encoding="utf-8"))
        style["status"] = "approved"
        style["platform"]["reference_size"] = [360, 640]
        style["visual"]["theme"] = "tropical-casual"
        style["visual"]["mood"] = "bright"
        for key in list(style["colors"]):
            if not style["colors"][key]:
                style["colors"][key] = "#FFFFFF"
        style_path.write_text(yaml.safe_dump(style, allow_unicode=True, sort_keys=False), encoding="utf-8")

        # Update screen-contract to have one clean screen `stamina`.
        screen_path = project / "contracts" / "screen-contract.yaml"
        screen_contract = {
            "schema_version": 1,
            "project_id": "direct-split-demo",
            "screens": [
                {
                    "id": "stamina",
                    "name": "体力弹窗",
                    "priority": "must-have",
                    "status": "approved",
                    "entry_points": ["home"],
                    "primary_actions": ["claim"],
                    "dependencies": [],
                    "components": ["bg_scene", "modal_panel", "btn_green", "icon_bolt"],
                    "states": ["default"],
                    "output": {"prompt": "", "image": "assets/pages/stamina-v1.png"},
                }
            ],
        }
        screen_path.write_text(yaml.safe_dump(screen_contract, allow_unicode=True, sort_keys=False), encoding="utf-8")

        comp_path = project / "contracts" / "component-contract.yaml"
        comp_contract = {
            "schema_version": 1,
            "project_id": "direct-split-demo",
            "source_screen_id": "stamina",
            "components": [
                {
                    "id": "bg_scene",
                    "category": "background",
                    "transparent_background": False,
                    "target_size": [360, 640],
                    "states": ["default"],
                    "slice": {"type": "full", "margins": [0, 0, 0, 0]},
                },
                {
                    "id": "modal_panel",
                    "category": "popup",
                    "transparent_background": True,
                    "target_size": [300, 260],
                    "states": ["default"],
                    "slice": {"type": "9-slice", "margins": [24, 24, 24, 24]},
                },
                {
                    "id": "btn_green",
                    "category": "button",
                    "transparent_background": True,
                    "target_size": [140, 48],
                    "states": ["default"],
                    "slice": {"type": "9-slice", "margins": [16, 16, 12, 12]},
                },
                {
                    "id": "icon_bolt",
                    "category": "icon",
                    "transparent_background": True,
                    "target_size": [48, 48],
                    "states": ["default"],
                    "slice": {"type": "1:1", "margins": [0, 0, 0, 0]},
                },
            ],
        }
        comp_path.write_text(yaml.safe_dump(comp_contract, allow_unicode=True, sort_keys=False), encoding="utf-8")

        # Synthesize hi-res layers (2x resolution) & matching original image.
        bg_hires = Image.new("RGB", (720, 1280), (40, 120, 180))
        panel_hires = Image.new("RGBA", (600, 520), (248, 236, 208, 255))
        btn_hires = Image.new("RGBA", (280, 96), (90, 210, 40, 255))
        # Deliberately give icon_bolt 4px transparent padding to test auto-trim & --enforce-tight.
        icon_arr = np.zeros((104, 104, 4), dtype=np.uint8)
        icon_arr[4:100, 4:100] = (60, 180, 255, 255)
        icon_hires = Image.fromarray(icon_arr, mode="RGBA")

        bg_hires.save(project / "layers" / "01_bg_scene.png")
        panel_hires.save(project / "layers" / "02_modal_panel.png")
        btn_hires.save(project / "layers" / "03_btn_green.png")
        icon_hires.save(project / "layers" / "04_icon_bolt.png")

        # Create exact composite original image at 360x640.
        orig = bg_hires.convert("RGBA").resize((360, 640), Image.Resampling.LANCZOS)
        orig.alpha_composite(panel_hires.resize((300, 260), Image.Resampling.LANCZOS), (30, 190))
        orig.alpha_composite(btn_hires.resize((140, 48), Image.Resampling.LANCZOS), (110, 380))
        orig.alpha_composite(
            Image.fromarray(icon_arr[4:100, 4:100], mode="RGBA").resize((48, 48), Image.Resampling.LANCZOS),
            (156, 250),
        )
        orig_path = project / "assets" / "pages" / "stamina-v1.png"
        orig.convert("RGB").save(orig_path)

        layout = {
            "schema_version": 3,
            "screen_id": "stamina",
            "canvas": {"width": 360, "height": 640},
            "coordinateOrigin": "top-left",
            "source": "assets/pages/stamina-v1.png",
            "layers": [
                {
                    "zIndex": 0,
                    "id": "bg_scene",
                    "file": "layers_1to1/01_bg_scene.png",
                    "hires_file": "layers/01_bg_scene.png",
                    "x": 0,
                    "y": 0,
                    "width": 360,
                    "height": 640,
                    "centerX": 180,
                    "centerY": 320,
                    "slice": {"type": "full", "margins": [0, 0, 0, 0]},
                },
                {
                    "zIndex": 10,
                    "id": "modal_panel",
                    "file": "layers_1to1/02_modal_panel.png",
                    "hires_file": "layers/02_modal_panel.png",
                    "x": 30,
                    "y": 190,
                    "width": 300,
                    "height": 260,
                    "centerX": 180,
                    "centerY": 320,
                    "slice": {"type": "9-slice", "margins": [24, 24, 24, 24]},
                },
                {
                    "zIndex": 20,
                    "id": "icon_bolt",
                    "file": "layers_1to1/04_icon_bolt.png",
                    "hires_file": "layers/04_icon_bolt.png",
                    "x": 156,
                    "y": 250,
                    "width": 48,
                    "height": 48,
                    "centerX": 180,
                    "centerY": 274,
                    "slice": {"type": "1:1", "margins": [0, 0, 0, 0]},
                },
                {
                    "zIndex": 30,
                    "id": "btn_green",
                    "file": "layers_1to1/03_btn_green.png",
                    "hires_file": "layers/03_btn_green.png",
                    "x": 110,
                    "y": 380,
                    "width": 140,
                    "height": 48,
                    "centerX": 180,
                    "centerY": 404,
                    "slice": {"type": "9-slice", "margins": [16, 16, 12, 12]},
                },
            ],
            "texts": [
                {
                    "id": "txt_claim",
                    "text": "领取 +5",
                    "centerX": 180,
                    "centerY": 404,
                    "fontSize": 20,
                    "color": "#FFFFFF",
                    "strokeColor": "#1A5A10",
                    "strokeWidth": 2,
                    "zIndex": 100,
                },
                {
                    "id": "txt_alias",
                    "text": "x5",
                    "x": 200,
                    "y": 290,
                    "fontSize": 22,
                    "fill": "#FF0000",
                    "stroke": "#0000FF",
                    "strokeWidth": 2,
                    "zIndex": 101,
                },
            ],
        }
        (project / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2), encoding="utf-8")
        return project

    def test_rebuild_verify_export_and_strict_delivery_without_legacy_web_servers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = self._build_direct_split_project(Path(tmp))

            # 1. --enforce-tight rejects padded icon_bolt source.
            strict_fail = subprocess.run(
                [
                    sys.executable, str(REBUILD_SCRIPT),
                    "--layout", str(project / "layout.json"),
                    "--hires-dir", str(project / "layers"),
                    "--out-1to1", str(project / "layers_1to1"),
                    "--out-dir", str(project / "verification"),
                    "--orig", str(project / "assets/pages/stamina-v1.png"),
                    "--project", str(project),
                    "--enforce-tight",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(strict_fail.returncode, 0)
            self.assertIn("non-zero transparent border", strict_fail.stderr)

            # 2. Normal run auto-trims with warning and emits full triple verification.
            proc = subprocess.run(
                [
                    sys.executable, str(REBUILD_SCRIPT),
                    "--layout", str(project / "layout.json"),
                    "--hires-dir", str(project / "layers"),
                    "--out-1to1", str(project / "layers_1to1"),
                    "--out-dir", str(project / "verification"),
                    "--orig", str(project / "assets/pages/stamina-v1.png"),
                    "--project", str(project),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(len(report["tight_crop_warnings"]), 1)
            self.assertLess(report["metrics"]["no_text_vs_orig"]["mae"], 1.5)

            # Verify 1:1 output dimensions and color modes (RGB preserved for opaque bg, RGBA for transparent layers).
            for name, expected_size, expected_mode in (
                ("01_bg_scene.png", (360, 640), "RGB"),
                ("02_modal_panel.png", (300, 260), "RGBA"),
                ("03_btn_green.png", (140, 48), "RGBA"),
                ("04_icon_bolt.png", (48, 48), "RGBA"),
            ):
                with Image.open(project / "layers_1to1" / name) as im:
                    self.assertEqual(im.size, expected_size)
                    self.assertEqual(im.mode, expected_mode)

            # Verify 3-column comparison image, zoom_verify_*.png (wide enough for unclipped header), and offline HTML (zero fetch!).
            comp_path = project / "verification" / "comparison_side_by_side.png"
            with Image.open(comp_path) as comp_im:
                self.assertEqual(comp_im.width, 360 * 3 + 12 * 2)
            self.assertTrue(report["outputs"]["zoom_verify"])
            for zname in report["outputs"]["zoom_verify"]:
                zpath = project / "verification" / zname
                self.assertTrue(zpath.is_file())
                with Image.open(zpath) as zim:
                    self.assertGreaterEqual(zim.width, 280)

            html = (project / "verification" / "rebuilt_preview.html").read_text(encoding="utf-8")
            self.assertIn("const layoutData =", html)
            self.assertIn("origSlider", html)
            self.assertIn("curtainSlider", html)
            self.assertIn("并排对比", html)
            self.assertIn("叠加对比", html)
            self.assertIn("卷帘对比", html)
            self.assertIn("origSyncBbox", html)
            self.assertIn("rebuiltSyncBbox", html)
            self.assertIn("btnSharedOutline", html)
            self.assertIn("btnManifest", html)
            self.assertIn('data-zoom="fit"', html)
            self.assertIn('data-zoom="0.5"', html)
            self.assertIn('data-zoom="1"', html)
            self.assertIn("layers_1to1/04_icon_bolt.png", html)
            self.assertIn("t.color || t.fill", html)
            self.assertIn("t.strokeColor || t.stroke_color || t.stroke", html)
            self.assertIn("if (isCentered)", html)
            self.assertNotIn("fetch(", html)
            assert_inline_js_valid(self, html)

            # Verify fill/stroke alias actually painted red/blue pixels onto rebuilt_with_text.png.
            with Image.open(project / "verification" / "rebuilt_with_text.png") as with_text_im:
                patch = np.array(with_text_im.convert("RGB").crop((195, 285, 245, 325)), dtype=np.uint8)
                red_pixels = (patch[:, :, 0] > 200) & (patch[:, :, 1] < 80) & (patch[:, :, 2] < 80)
                self.assertTrue(red_pixels.any(), "expected fill=#FF0000 alias to render red text pixels")

            # Verify layout_sha256 & images_sha256 match layout_utils.layout_snapshot().
            layout_data = json.loads((project / "layout.json").read_text(encoding="utf-8"))
            l_hash, i_hash = layout_snapshot(project, layout_data)
            self.assertEqual(report["layout_sha256"], l_hash)
            self.assertEqual(report["images_sha256"], i_hash)

            # 3. Package 1:1 layers + layout.json into a delivery ZIP and register contracts.
            pkg_path = project / "packages" / "stamina-delivery.zip"
            with zipfile.ZipFile(pkg_path, "w") as archive:
                archive.write(project / "layout.json", "layout.json")
                for p in sorted((project / "layers_1to1").glob("*.png")):
                    archive.write(p, f"layers_1to1/{p.name}")

            orig_path = project / "assets/pages/stamina-v1.png"
            orig_sha = sha256_file(orig_path)
            pkg_sha = sha256_file(pkg_path)

            manifest = {
                "schema_version": 1,
                "project_id": "direct-split-demo",
                "assets": [
                    {
                        "id": "page-stamina-v1",
                        "kind": "page",
                        "screen_id": "stamina",
                        "status": "approved",
                        "approved": True,
                        "source_type": "user-supplied",
                        "provenance": "User-supplied concept image",
                        "path": "assets/pages/stamina-v1.png",
                        "dimensions": [360, 640],
                        "transparent_background": False,
                        "sha256": orig_sha,
                    },
                    {
                        "id": "layer-1to1-icon-bolt",
                        "kind": "layer-1to1",
                        "screen_id": "stamina",
                        "component_id": "icon_bolt",
                        "status": "approved",
                        "approved": True,
                        "source_type": "derived",
                        "source_asset": "page-stamina-v1",
                        "source_sha256": orig_sha,
                        "path": "layers_1to1/04_icon_bolt.png",
                        "dimensions": [48, 48],
                        "transparent_background": True,
                        "sha256": sha256_file(project / "layers_1to1/04_icon_bolt.png"),
                    },
                    {
                        "id": "pkg-stamina-v1",
                        "kind": "package",
                        "screen_id": "stamina",
                        "status": "approved",
                        "approved": True,
                        "source_type": "programmatic",
                        "generation_method": "rebuild_and_verify.py",
                        "path": "packages/stamina-delivery.zip",
                        "sha256": pkg_sha,
                    },
                ],
            }
            (project / "contracts/asset-manifest.yaml").write_text(
                yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )

            # Remove unused optional atlas-contract — Direct Layer Split needs no atlas.
            (project / "contracts" / "atlas-contract.yaml").unlink(missing_ok=True)

            approvals = {
                "schema_version": 1,
                "project_id": "direct-split-demo",
                "approvals": [
                    {"gate": "constraints", "target": "project", "quote": "按直接拆图层SOP执行", "recorded_at": "2026-12-09"},
                    {
                        "gate": "page-selection",
                        "target": "stamina",
                        "asset": "page-stamina-v1",
                        "asset_sha256": orig_sha,
                        "quote": "采用原图",
                        "recorded_at": "2026-12-09",
                    },
                    {
                        "gate": "page-final",
                        "target": "stamina",
                        "asset": "page-stamina-v1",
                        "asset_sha256": orig_sha,
                        "quote": "原图确认",
                        "recorded_at": "2026-12-09",
                    },
                    {
                        "gate": "delivery",
                        "target": "pkg-stamina-v1",
                        "asset": "pkg-stamina-v1",
                        "asset_sha256": pkg_sha,
                        "layout_path": "layout.json",
                        "layout_sha256": l_hash,
                        "images_sha256": i_hash,
                        "quote": "三重对比通过，交付验收",
                        "recorded_at": "2026-12-09",
                    },
                ],
            }
            (project / "contracts/approvals.yaml").write_text(
                yaml.safe_dump(approvals, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )

            # 4. Export independent PNG manifests for Unity, Cocos, Godot from SOP v3 layout.json!
            export_contract = {
                "schema_version": 1,
                "project_id": "direct-split-demo",
                "status": "draft",
                "source_atlas_id": None,
                "layout_path": "layout.json",
                "targets": [
                    {"engine": "unity", "format": "json-manifest", "manifest_path": "exports/unity/stamina.json", "native_project_files": False},
                    {"engine": "cocos", "format": "json-manifest", "manifest_path": "exports/cocos/stamina.json", "native_project_files": False},
                    {"engine": "godot", "format": "json-manifest", "manifest_path": "exports/godot/stamina.json", "native_project_files": False},
                ],
                "review": {"complete": True},
            }
            export_contract_path = project / "contracts/export-contract.yaml"
            export_contract_path.write_text(
                yaml.safe_dump(export_contract, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )

            exported = export_manifests(
                project, project / "contracts/atlas-contract.yaml", export_contract_path, force=True
            )
            self.assertEqual(len(exported), 3)
            unity_manifest = json.loads((project / "exports/unity/stamina.json").read_text(encoding="utf-8"))
            self.assertEqual(unity_manifest["spriteMode"], "Single")
            btn_placement = next(p for p in unity_manifest["placements"] if p["id"] == "btn_green")
            # Formula check: anchoredX = centerX - W/2 = 180 - 180 = 0; anchoredY = H/2 - centerY = 320 - 404 = -84
            self.assertEqual(btn_placement["anchoredX"], 0.0)
            self.assertEqual(btn_placement["anchoredY"], -84.0)
            self.assertEqual(btn_placement["sizeDelta"], [140, 48])

            # 5. Strict delivery validation + workflow state check must BOTH pass with 0 errors!
            val_report = validate(project, strict=True, delivery=True)
            self.assertEqual(val_report.errors, [], val_report.errors)
            self.assertEqual(val_report.warnings, [], val_report.warnings)

            wf = workflow(project)
            self.assertEqual(wf["pages"]["stamina"]["step"], "direct-layer-split")
            self.assertEqual(wf["next"]["state"], "complete")
            self.assertEqual(wf["next"]["step"], "delivery")

    def test_multipage_shared_ref_auto_detect_and_collision_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "multipage-demo"
            shared_dir = project / "assets" / "shared" / "layers"
            shared_dir.mkdir(parents=True)
            page_dir = project / "pages" / "home"
            page_hires = page_dir / "layers"
            page_hires.mkdir(parents=True)
            page_1to1 = page_dir / "layers_1to1"
            page_ver = page_dir / "verification"
            orig_dir = project / "assets" / "pages"
            orig_dir.mkdir(parents=True)

            # Shared background + shared green pill button (reused at 2 different sizes).
            bg_img = Image.new("RGB", (240, 320), (30, 140, 210))
            bg_img.save(shared_dir / "shared_bg_ocean.png")
            btn_img = Image.new("RGBA", (200, 80), (70, 200, 60, 255))
            btn_img.save(shared_dir / "shared_btn_green_pill.png")
            # Page-unique icon in pages/home/layers.
            icon_img = Image.new("RGBA", (64, 64), (255, 200, 40, 255))
            icon_img.save(page_hires / "unique_badge.png")

            # Build matching 120x160 original image.
            orig = bg_img.convert("RGBA").resize((120, 160), Image.Resampling.LANCZOS)
            orig.alpha_composite(btn_img.resize((80, 32), Image.Resampling.LANCZOS), (20, 90))
            orig.alpha_composite(btn_img.resize((60, 24), Image.Resampling.LANCZOS), (30, 130))
            orig.alpha_composite(icon_img.resize((32, 32), Image.Resampling.LANCZOS), (44, 20))
            orig_path = orig_dir / "home-final.png"
            orig.convert("RGB").save(orig_path)

            # 1. Collision check: two instances sharing the same destination filename with different (w, h) MUST fail.
            colliding_layout = {
                "schema_version": 3,
                "screen_id": "home",
                "canvas": {"width": 120, "height": 160},
                "coordinateOrigin": "top-left",
                "source": "assets/pages/home-final.png",
                "layers": [
                    {"zIndex": 0, "id": "bg", "file": "pages/home/layers_1to1/bg.png", "shared_ref": "shared_bg_ocean", "x": 0, "y": 0, "width": 120, "height": 160},
                    {"zIndex": 10, "id": "btn_large", "file": "pages/home/layers_1to1/btn_green.png", "shared_ref": "shared_btn_green_pill", "x": 20, "y": 90, "width": 80, "height": 32},
                    {"zIndex": 11, "id": "btn_small", "file": "pages/home/layers_1to1/btn_green.png", "shared_ref": "shared_btn_green_pill.png", "x": 30, "y": 130, "width": 60, "height": 24},
                ],
            }
            layout_path = page_dir / "layout.json"
            layout_path.write_text(json.dumps(colliding_layout, indent=2), encoding="utf-8")

            collision = subprocess.run(
                [
                    sys.executable, str(REBUILD_SCRIPT),
                    "--layout", str(layout_path),
                    "--hires-dir", str(page_hires),
                    "--out-1to1", str(page_1to1),
                    "--out-dir", str(page_ver),
                    "--project", str(project),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(collision.returncode, 0)
            self.assertIn("collision", collision.stderr.lower())

            # 2. Unique per-instance filenames resolve shared_ref via auto-detected --project assets/shared/layers.
            clean_layout = {
                "schema_version": 3,
                "screen_id": "home",
                "canvas": {"width": 120, "height": 160},
                "coordinateOrigin": "top-left",
                "source": "assets/pages/home-final.png",
                "layers": [
                    {"zIndex": 0, "id": "bg", "file": "pages/home/layers_1to1/bg.png", "shared_ref": "shared_bg_ocean", "x": 0, "y": 0, "width": 120, "height": 160},
                    {"zIndex": 10, "id": "btn_large", "file": "pages/home/layers_1to1/btn_large.png", "shared_ref": "shared_btn_green_pill", "x": 20, "y": 90, "width": 80, "height": 32},
                    {"zIndex": 11, "id": "btn_small", "file": "pages/home/layers_1to1/btn_small.png", "shared_ref": "shared_btn_green_pill.png", "x": 30, "y": 130, "width": 60, "height": 24},
                    {"zIndex": 20, "id": "badge", "file": "pages/home/layers_1to1/unique_badge.png", "x": 44, "y": 20, "width": 32, "height": 32},
                ],
            }
            layout_path.write_text(json.dumps(clean_layout, indent=2), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable, str(REBUILD_SCRIPT),
                    "--layout", str(layout_path),
                    "--hires-dir", str(page_hires),
                    "--out-1to1", str(page_1to1),
                    "--out-dir", str(page_ver),
                    "--orig", str(orig_path),
                    "--project", str(project),
                    "--enforce-tight",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertLess(report["metrics"]["no_text_vs_orig"]["mae"], 1.5)
            self.assertNotIn("snapshot_warning", report)

            l_hash, i_hash = layout_snapshot(project, clean_layout, layout_dir=layout_path.parent)
            self.assertEqual(report["layout_sha256"], l_hash)
            self.assertEqual(report["images_sha256"], i_hash)

            # Verify offline HTML preview resolves pages/home/layers_1to1/... cleanly to relative URL ../layers_1to1/...
            html = (page_ver / "rebuilt_preview.html").read_text(encoding="utf-8")
            self.assertIn("../layers_1to1/btn_large.png", html)
            self.assertIn("../layers_1to1/btn_small.png", html)
            self.assertIn("../../../assets/pages/home-final.png", html)

            # 3. Explicit --shared-dir works even without --project and on a 100%-shared page with empty hires_dir.
            empty_hires = project / "pages" / "pure_shared" / "layers"
            pure_1to1 = project / "pages" / "pure_shared" / "layers_1to1"
            pure_ver = project / "pages" / "pure_shared" / "verification"
            pure_layout_path = project / "pages" / "pure_shared" / "layout.json"
            pure_layout_path.parent.mkdir(parents=True, exist_ok=True)
            pure_layout_path.write_text(
                json.dumps({
                    "schema_version": 3,
                    "screen_id": "pure_shared",
                    "canvas": {"width": 120, "height": 160},
                    "coordinateOrigin": "top-left",
                    "layers": [
                        {"zIndex": 0, "id": "bg", "file": "layers_1to1/bg.png", "shared_ref": "shared_bg_ocean", "x": 0, "y": 0, "width": 120, "height": 160},
                        {"zIndex": 10, "id": "btn", "file": "layers_1to1/btn.png", "shared_ref": "shared_btn_green_pill", "x": 20, "y": 90, "width": 80, "height": 32},
                    ],
                }),
                encoding="utf-8",
            )
            explicit_proc = subprocess.run(
                [
                    sys.executable, str(REBUILD_SCRIPT),
                    "--layout", str(pure_layout_path),
                    "--hires-dir", str(empty_hires),
                    "--shared-dir", str(shared_dir),
                    "--out-1to1", str(pure_1to1),
                    "--out-dir", str(pure_ver),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(explicit_proc.returncode, 0, explicit_proc.stderr)
            self.assertTrue((pure_1to1 / "btn.png").is_file())

    def test_build_overview_multipage_live_preview_and_shared_gallery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "overview-demo"
            shared_dir = project / "assets" / "shared" / "layers"
            shared_dir.mkdir(parents=True)
            orig_dir = project / "assets" / "pages"
            orig_dir.mkdir(parents=True)
            contracts_dir = project / "contracts"
            contracts_dir.mkdir(parents=True)

            # Shared assets: background + green button
            bg_img = Image.new("RGB", (240, 320), (35, 130, 200))
            bg_img.save(shared_dir / "shared_bg_ocean.png")
            btn_img = Image.new("RGBA", (180, 72), (75, 205, 55, 255))
            btn_img.save(shared_dir / "shared_btn_green.png")

            # Build two pages: home & stamina
            pages_spec = [
                ("home", (255, 190, 40, 255), "开始"),
                ("stamina", (230, 80, 120, 255), "恢复体力"),
            ]
            index_pages = []
            for pid, unique_color, label in pages_spec:
                pdir = project / "pages" / pid
                hires = pdir / "layers"
                hires.mkdir(parents=True)
                unique_img = Image.new("RGBA", (64, 64), unique_color)
                unique_img.save(hires / f"unique_{pid}.png")

                orig = bg_img.convert("RGBA").resize((120, 160), Image.Resampling.LANCZOS)
                orig.alpha_composite(btn_img.resize((80, 32), Image.Resampling.LANCZOS), (20, 100))
                orig.alpha_composite(unique_img.resize((32, 32), Image.Resampling.LANCZOS), (44, 24))
                orig_path = orig_dir / f"{pid}-final.png"
                orig.convert("RGB").save(orig_path)

                page_layout = {
                    "schema_version": 3,
                    "screen_id": pid,
                    "canvas": {"width": 120, "height": 160},
                    "coordinateOrigin": "top-left",
                    "source": f"assets/pages/{pid}-final.png",
                    "layers": [
                        {"zIndex": 0, "id": "bg", "file": f"pages/{pid}/layers_1to1/01_bg.png", "shared_ref": "shared_bg_ocean", "x": 0, "y": 0, "width": 120, "height": 160},
                        {"zIndex": 10, "id": "btn_main", "file": f"pages/{pid}/layers_1to1/02_btn.png", "shared_ref": "shared_btn_green", "slice": {"type": "9-slice", "margins": [12, 12, 10, 10]}, "x": 20, "y": 100, "width": 80, "height": 32},
                        {"zIndex": 20, "id": f"icon_{pid}", "file": f"pages/{pid}/layers_1to1/03_unique_{pid}.png", "hires_file": f"pages/{pid}/layers/unique_{pid}.png", "x": 44, "y": 24, "width": 32, "height": 32},
                    ],
                    "texts": [
                        {"id": f"txt_{pid}", "text": label, "centerX": 60, "centerY": 116, "fontSize": 14, "color": "#FFFFFF", "strokeColor": "#000000", "strokeWidth": 1},
                    ],
                }
                lp = pdir / "layout.json"
                lp.write_text(json.dumps(page_layout, ensure_ascii=False, indent=2), encoding="utf-8")
                index_pages.append({"page_id": pid, "layout_path": f"pages/{pid}/layout.json", "source": f"assets/pages/{pid}-final.png"})

                proc = subprocess.run(
                    [
                        sys.executable, str(REBUILD_SCRIPT),
                        "--layout", str(lp),
                        "--hires-dir", str(hires),
                        "--shared-dir", str(shared_dir),
                        "--out-1to1", str(pdir / "layers_1to1"),
                        "--out-dir", str(pdir / "verification"),
                        "--orig", str(orig_path),
                        "--project", str(project),
                        "--enforce-tight",
                    ],
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

            index_path = project / "layout.json"
            index_path.write_text(
                json.dumps({"schema_version": 3, "coordinateOrigin": "top-left", "pages": index_pages}, indent=2),
                encoding="utf-8",
            )

            lib_path = contracts_dir / "asset-library.json"
            lib_data = {
                "schema_version": 1,
                "mode": "direct-layer-split",
                "assets": [
                    {
                        "component_id": "shared_bg_ocean",
                        "path": "../assets/shared/layers/shared_bg_ocean.png",
                        "dimensions": [240, 320],
                        "category": "background",
                        "slice_type": "1:1",
                        "used_in_pages": ["home", "stamina"],
                    },
                    {
                        "component_id": "shared_btn_green",
                        "path": "../assets/shared/layers/shared_btn_green.png",
                        "dimensions": [180, 72],
                        "category": "button",
                        "slice_type": "9-slice",
                        "used_in_pages": ["home", "stamina"],
                    },
                ],
            }
            lib_path.write_text(json.dumps(lib_data, indent=2), encoding="utf-8")

            out_html = project / "verification" / "all_pages_overview.html"
            ov_proc = subprocess.run(
                [
                    sys.executable, str(REBUILD_SCRIPT),
                    "--build-overview", str(index_path),
                    "--out-html", str(out_html),
                    "--project", str(project),
                    "--shared-library", str(lib_path),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(ov_proc.returncode, 0, ov_proc.stderr)
            ov_report = json.loads(ov_proc.stdout)
            self.assertEqual(ov_report["summary"]["total_pages"], 2)
            self.assertEqual(ov_report["summary"]["shared_assets"], 2)
            self.assertEqual(ov_report["page_ids"], ["home", "stamina"])
            self.assertTrue(out_html.is_file())

            html = out_html.read_text(encoding="utf-8")
            self.assertIn("const overviewData =", html)
            self.assertNotIn("fetch(", html)
            for token in (
                "页面实时拼装对比",
                "公共散图池",
                "并排对比",
                "叠加对比",
                "卷帘对比",
                "origSlider",
                "curtainSlider",
                "origSyncBbox",
                "rebuiltSyncBbox",
                "btnSharedOutline",
                "page-pill",
                "../pages/home/layers_1to1/02_btn.png",
                "../pages/stamina/layers_1to1/03_unique_stamina.png",
                "../assets/pages/home-final.png",
                "../assets/shared/layers/shared_btn_green.png",
                "../pages/home/verification/rebuilt_preview.html",
            ):
                self.assertIn(token, html)

            # Verify every embedded relative URL actually exists on disk relative to out_html.parent.
            match = re.search(r"const overviewData = (\{.*?\});\s*\n", html, flags=re.DOTALL)
            self.assertIsNotNone(match, "failed to extract inline overviewData JSON")
            parsed = json.loads(match.group(1))
            for page in parsed["pages"]:
                for key in ("origUrl", "previewHref", "comparisonSrc", "layoutHref"):
                    self.assertTrue(page[key], f"missing {key} on page {page['page_id']}")
                    self.assertTrue((out_html.parent / page[key]).is_file(), f"broken path: {page[key]}")
                for layer in page["layers"]:
                    self.assertTrue((out_html.parent / layer["previewSrc"]).is_file(), f"broken layer path: {layer['previewSrc']}")
            for asset in parsed["shared_assets"]:
                self.assertTrue((out_html.parent / asset["previewSrc"]).is_file(), f"broken shared path: {asset['previewSrc']}")
                self.assertEqual(asset["page_count"], 2)
                self.assertEqual(asset["reuse_count"], 2)

            assert_inline_js_valid(self, html)

    @staticmethod
    def _make_rounded_border_box(w: int = 400, h: int = 200, radius: int = 48, border_w: int = 16) -> Image.Image:
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle(
            [0, 0, w - 1, h - 1],
            radius=radius,
            fill=(40, 200, 90, 255),
            outline=(240, 60, 40, 255),
            width=border_w,
        )
        return img

    @staticmethod
    def _measure_border_widths(img: Image.Image) -> tuple[int, int, int, int]:
        """Return (left, right, top, bottom) red-border stroke widths measured at edge midpoints."""
        arr = np.array(img.convert("RGBA"), dtype=np.uint8)
        h, w = arr.shape[:2]
        is_red = (arr[:, :, 0] > 180) & (arr[:, :, 1] < 120) & (arr[:, :, 3] > 200)
        mid_y, mid_x = h // 2, w // 2

        def _run_len(line: np.ndarray) -> int:
            count = 0
            for flag in line:
                if flag:
                    count += 1
                elif count > 0:
                    break
            return count

        left_w = _run_len(is_red[mid_y, : w // 2])
        right_w = _run_len(is_red[mid_y, w // 2 :][::-1])
        top_w = _run_len(is_red[: h // 2, mid_x])
        bottom_w = _run_len(is_red[h // 2 :, mid_x][::-1])
        return left_w, right_w, top_w, bottom_w

    def test_nine_slice_preserves_corners_and_borders_on_stretch_and_shrink(self) -> None:
        src = self._make_rounded_border_box(400, 200, radius=48, border_w=16)
        src_arr = np.array(src, dtype=np.uint8)
        self.assertEqual(self._measure_border_widths(src), (16, 16, 16, 16))

        # 1. Stretch 400x200 -> 900x200: 9-slice preserves exact 16px borders & untouched 60x60 corners.
        stretched = rv._resize_nine_slice(src, 900, 200, {"type": "9-slice", "margins": [60, 60, 60, 60]})
        self.assertEqual(stretched.size, (900, 200))
        self.assertEqual(stretched.mode, "RGBA")
        self.assertEqual(self._measure_border_widths(stretched), (16, 16, 16, 16))
        stretched_arr = np.array(stretched, dtype=np.uint8)
        self.assertTrue(np.array_equal(stretched_arr[:60, :60], src_arr[:60, :60]))
        self.assertTrue(np.array_equal(stretched_arr[:60, -60:], src_arr[:60, -60:]))
        self.assertTrue(np.array_equal(stretched_arr[-60:, :60], src_arr[-60:, :60]))
        self.assertTrue(np.array_equal(stretched_arr[-60:, -60:], src_arr[-60:, -60:]))

        # Contrast against naive resize(): horizontal border gets stretched to ~36px (> 28px).
        naive_wide = src.resize((900, 200), Image.Resampling.LANCZOS)
        nl, nr, nt, nb = self._measure_border_widths(naive_wide)
        self.assertGreater(nl, 28)
        self.assertEqual(nt, 16)

        # 2. Shrink 400x200 -> 240x200 (default hi-res safe uniform scale s=0.6):
        #    all 4 borders scale uniformly (~10px) so circular corners stay circular.
        shrunk_uniform = rv._resize_nine_slice(src, 240, 200, {"type": "9-slice", "margins": [60, 60, 60, 60]})
        self.assertEqual(shrunk_uniform.size, (240, 200))
        sl, sr, st, sb = self._measure_border_widths(shrunk_uniform)
        self.assertEqual(sl, sr)
        self.assertEqual(st, sb)
        self.assertLessEqual(abs(sl - st), 1, f"expected uniform stroke thickness, got {(sl, sr, st, sb)}")

        # Contrast against naive resize((240, 200)): squashes left/right border to ~10px while top/bottom stay 16px.
        naive_narrow = src.resize((240, 200), Image.Resampling.LANCZOS)
        nnl, _, nnt, _ = self._measure_border_widths(naive_narrow)
        self.assertGreaterEqual(abs(nnl - nnt), 5)

        # Explicit border_scale=1.0 on 400x200 -> 240x200 keeps exact 16px borders & pixel-identical corners.
        shrunk_exact = rv._resize_nine_slice(
            src, 240, 200, {"type": "9-slice", "margins": [60, 60, 60, 60], "border_scale": 1.0}
        )
        self.assertEqual(self._measure_border_widths(shrunk_exact), (16, 16, 16, 16))
        shrunk_exact_arr = np.array(shrunk_exact, dtype=np.uint8)
        self.assertTrue(np.array_equal(shrunk_exact_arr[:60, :60], src_arr[:60, :60]))
        self.assertTrue(np.array_equal(shrunk_exact_arr[-60:, -60:], src_arr[-60:, -60:]))

        # 3. margins_ratio, omitted-margins default [0.25]*4, extreme clamping, and RGB mode preservation.
        by_ratio = rv._resize_nine_slice(src, 900, 200, {"type": "9-slice", "margins_ratio": [0.15, 0.15, 0.3, 0.3]})
        self.assertEqual(self._measure_border_widths(by_ratio), (16, 16, 16, 16))

        by_default = rv._resize_nine_slice(src, 900, 200, {"type": "9-slice"})
        self.assertEqual(self._measure_border_widths(by_default), (16, 16, 16, 16))

        clamped = rv._resize_nine_slice(
            src, 100, 60, {"type": "9-slice", "margins": [180, 180, 90, 90], "border_scale": 1.0}
        )
        self.assertEqual(clamped.size, (100, 60))

        rgb_src = Image.new("RGB", (400, 200), (20, 40, 80))
        rgb_out = rv._resize_nine_slice(rgb_src, 900, 200, {"type": "9-slice"})
        self.assertEqual(rgb_out.mode, "RGB")
        self.assertEqual(rgb_out.size, (900, 200))

        # 4. End-to-end rebuild_and_verify records nine_slice_applied in verification_report.json.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hires = root / "layers"
            hires.mkdir()
            bg = Image.new("RGB", (1000, 300), (20, 30, 50))
            bg.save(hires / "bg.png")
            src.save(hires / "btn.png")
            layout_path = root / "layout.json"
            layout_path.write_text(
                json.dumps(
                    {
                        "schema_version": 3,
                        "screen_id": "slice-check",
                        "canvas": {"width": 1000, "height": 300},
                        "coordinateOrigin": "top-left",
                        "layers": [
                            {"zIndex": 0, "id": "bg", "file": "layers_1to1/bg.png", "hires_file": "layers/bg.png", "x": 0, "y": 0, "width": 1000, "height": 300, "slice": {"type": "full"}},
                            {"zIndex": 10, "id": "btn_wide", "file": "layers_1to1/btn_wide.png", "hires_file": "layers/btn.png", "x": 50, "y": 50, "width": 900, "height": 200, "slice": {"type": "9-slice", "margins": [60, 60, 60, 60]}},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            report = rv.rebuild_and_verify(
                layout_path,
                hires,
                root / "layers_1to1",
                root / "verification",
            )
            by_id = {row["id"]: row for row in report["layers"]}
            self.assertFalse(by_id["bg"]["nine_slice_applied"])
            self.assertTrue(by_id["btn_wide"]["nine_slice_applied"])
            saved_report = json.loads((root / "verification" / "verification_report.json").read_text(encoding="utf-8"))
            self.assertTrue(any(row["id"] == "btn_wide" and row["nine_slice_applied"] is True for row in saved_report["layers"]))
            with Image.open(root / "layers_1to1" / "btn_wide.png") as exported_btn:
                self.assertEqual(self._measure_border_widths(exported_btn), (16, 16, 16, 16))

    def test_verification_html_templates_exist_valid_js_and_custom_override(self) -> None:
        tpl_dir = ROOT / "templates" / "verification"
        preview_tpl = tpl_dir / "rebuilt_preview.html"
        overview_tpl = tpl_dir / "all_pages_overview.html"
        self.assertTrue(preview_tpl.is_file(), f"missing {preview_tpl}")
        self.assertTrue(overview_tpl.is_file(), f"missing {overview_tpl}")

        for tpl_path, token in (
            (preview_tpl, "/*__LAYOUT_DATA_JSON__*/null"),
            (overview_tpl, "/*__OVERVIEW_DATA_JSON__*/null"),
        ):
            raw = tpl_path.read_text(encoding="utf-8")
            self.assertIn("__TITLE__", raw)
            self.assertIn(token, raw)
            self.assertNotIn("fetch(", raw)
            assert_inline_js_valid(self, raw)

        # Verify XSS-safe escaping of title & script-closing sequences + valid JS in rendered outputs.
        rendered_preview = rv._render_offline_html(
            {
                "schema_version": 3,
                "screen_id": "test</script><img src=x>",
                "canvas": {"width": 100, "height": 100},
                "layers": [{"id": "l1", "zIndex": 0, "x": 0, "y": 0, "width": 100, "height": 100, "previewSrc": "a.png"}],
                "texts": [{"id": "t1", "text": "</script>\u2028\u2029", "x": 10, "y": 10}],
            },
            "orig.png",
        )
        self.assertNotIn("fetch(", rendered_preview)
        self.assertNotIn("<img src=x>", rendered_preview)
        self.assertIn("\\u003c/script>", rendered_preview)
        assert_inline_js_valid(self, rendered_preview)

        rendered_overview = rv._render_overview_html(
            {
                "schema_version": 1,
                "summary": {"project_name": "proj<tag>", "total_pages": 0, "shared_assets": 0},
                "pages": [],
                "shared_assets": [],
            }
        )
        self.assertNotIn("fetch(", rendered_overview)
        self.assertIn("proj&lt;tag&gt;", rendered_overview)
        assert_inline_js_valid(self, rendered_overview)

        # Verify custom --template override works.
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "custom.html"
            custom.write_text(
                "<!DOCTYPE html><html><head><title>__TITLE__</title></head>"
                "<body><script>const layoutData = /*__LAYOUT_DATA_JSON__*/null; const origImageUrl = /*__ORIG_URL_JSON__*/null;</script></body></html>",
                encoding="utf-8",
            )
            out = rv._render_offline_html(
                {"screen_id": "custom", "canvas": {"width": 10, "height": 10}, "layers": []},
                None,
                template_path=custom,
            )
            self.assertIn('"screen_id": "custom"', out)
            assert_inline_js_valid(self, out)

    def test_optional_shadow_and_margins_ratio_without_dummy_margins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hires = root / "layers"
            hires.mkdir()
            # Bright sky background so dark drop shadow underneath floating button is clearly measurable.
            bg = Image.new("RGB", (300, 200), (220, 235, 250))
            bg.save(hires / "bg.png")

            btn = Image.new("RGBA", (120, 60), (255, 180, 30, 255))
            btn.save(hires / "btn.png")

            layout_data = {
                "schema_version": 3,
                "screen_id": "shadow-test",
                "canvas": {"width": 300, "height": 200},
                "coordinateOrigin": "top-left",
                "layers": [
                    {
                        "zIndex": 0,
                        "id": "bg",
                        "file": "layers_1to1/bg.png",
                        "hires_file": "layers/bg.png",
                        "x": 0,
                        "y": 0,
                        "width": 300,
                        "height": 200,
                        "slice": {"type": "1:1"},
                    },
                    {
                        "zIndex": 10,
                        "id": "btn_float",
                        "file": "layers_1to1/btn_float.png",
                        "hires_file": "layers/btn.png",
                        "x": 70,
                        "y": 60,
                        "width": 160,
                        "height": 60,
                        "slice": {"type": "9-slice", "margins_ratio": [0.2, 0.2, 0.25, 0.25]},
                        "shadow": {"offsetX": 0, "offsetY": 8, "blur": 6, "color": "rgba(0,0,0,0.45)"},
                    },
                ],
            }
            layout_path = root / "layout.json"
            layout_path.write_text(json.dumps(layout_data), encoding="utf-8")

            report = rv.rebuild_and_verify(
                layout_path,
                hires,
                root / "layers_1to1",
                root / "verification",
                project=root,
            )
            self.assertIn("layout_sha256", report)
            self.assertNotIn("snapshot_warning", report)

            # Verify soft shadow darkened pixels immediately below the button (y=124..132, x=110..190).
            with Image.open(root / "verification" / "rebuilt_no_text.png") as rebuilt:
                arr = np.array(rebuilt.convert("RGB"), dtype=np.uint8)
                below_btn = arr[124:132, 110:190]
                far_sky = arr[10:20, 10:50]
                self.assertLess(float(below_btn.mean()), float(far_sky.mean()) - 15.0)

            # Verify HTML template emits CSS drop-shadow and passes JS syntax check.
            html = (root / "verification" / "rebuilt_preview.html").read_text(encoding="utf-8")
            self.assertIn("drop-shadow(", html)
            self.assertIn("rgba(0,0,0,0.45)", html)
            assert_inline_js_valid(self, html)

    def test_nine_slice_upscale_cap_texts_zindex_overview_report_and_template_xss_null_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. _resize_nine_slice 2D upscale must NOT stretch 20x20 corners to 40x40 when border_scale=0.
            src = Image.new("RGBA", (100, 60), (20, 120, 220, 255))
            # Paint pure red inside top-left 20x20 corner and green in center.
            for py in range(20):
                for px in range(20):
                    src.putpixel((px, py), (255, 0, 0, 255))
            for py in range(20, 40):
                for px in range(20, 80):
                    src.putpixel((px, py), (0, 220, 0, 255))
            stretched = rv._resize_nine_slice(src, 200, 120, {"type": "9-slice", "margins": [20, 20, 20, 20]})
            self.assertEqual(stretched.size, (200, 120))
            # At x=25, y=10 (beyond 20px top-left corner), stretched top-center edge should NOT be red corner.
            self.assertEqual(stretched.getpixel((25, 10))[:3], (20, 120, 220))

            # 2. Multi-page build_overview: preserves @state, prefers page layers_1to1, writes verification_report.json.
            page_dir = root / "pages" / "home"
            (page_dir / "layers").mkdir(parents=True)
            (page_dir / "layers_1to1").mkdir(parents=True)
            (root / "assets" / "shared" / "layers").mkdir(parents=True)
            Image.new("RGBA", (80, 40), (10, 200, 80, 255)).save(root / "assets" / "shared" / "layers" / "shared_btn.png")
            # Put green panel in layers/ for rebuild_and_verify so BEHIND (z=5) is occluded by opaque green panel (z=10).
            Image.new("RGBA", (60, 60), (0, 200, 20, 255)).save(page_dir / "layers" / "panel.png")
            page_layout = {
                "schema_version": 3,
                "screen_id": "home",
                "canvas": {"width": 120, "height": 120},
                "coordinateOrigin": "top-left",
                "layers": [
                    {
                        "zIndex": 1, "id": "b_norm", "file": "layers_1to1/b_norm.png",
                        "shared_ref": "shared_btn@normal", "x": 10, "y": 10, "width": 40, "height": 20,
                    },
                    {
                        "zIndex": 2, "id": "b_dis", "file": "layers_1to1/b_dis.png",
                        "shared_ref": "shared_btn@disabled", "x": 10, "y": 40, "width": 40, "height": 20,
                    },
                    {
                        "zIndex": 10, "id": "panel", "file": "layers_1to1/panel.png",
                        "x": 20, "y": 60, "width": 60, "height": 60,
                        "slice": {"type": "9-slice", "margins": [10, 10, 10, 10]},
                    },
                ],
                "texts": [
                    {"text": "BEHIND", "x": 30, "y": 70, "fontSize": 24, "color": "#FF0000", "zIndex": 5},
                ],
            }
            page_layout_path = page_dir / "layout.json"
            page_layout_path.write_text(json.dumps(page_layout), encoding="utf-8")
            (root / "layout.json").write_text(json.dumps({
                "schema_version": 3,
                "pages": [{"page_id": "home", "layout_path": "pages/home/layout.json"}],
            }), encoding="utf-8")
            (root / "contracts").mkdir()
            (root / "contracts" / "asset-library.json").write_text(json.dumps({
                "schema_version": 1,
                "assets": [
                    {"component_id": "shared_btn", "state": "normal", "path": "assets/shared/layers/shared_btn.png", "dimensions": [80, 40]},
                    {"component_id": "shared_btn", "state": "disabled", "path": "assets/shared/layers/shared_btn.png", "dimensions": [80, 40]},
                ],
            }), encoding="utf-8")

            # Verify Pillow texts[].zIndex interleaving on page rebuild: BEHIND (zIndex=5) must stay occluded by opaque green panel (zIndex=10).
            Image.new("RGBA", (40, 20), (10, 200, 80, 255)).save(page_dir / "layers_1to1" / "b_norm.png")
            Image.new("RGBA", (40, 20), (10, 200, 80, 255)).save(page_dir / "layers_1to1" / "b_dis.png")
            rv.rebuild_and_verify(page_layout_path, page_dir / "layers", page_dir / "layers_1to1", page_dir / "verification", project=root)
            with Image.open(page_dir / "verification" / "rebuilt_with_text.png") as rwt:
                center_rgb = rwt.convert("RGB").getpixel((45, 85))
                self.assertEqual(center_rgb, (0, 200, 20))
            preview_html = (page_dir / "verification" / "rebuilt_preview.html").read_text(encoding="utf-8")
            self.assertIn("escHtml(", preview_html)
            self.assertIn("sanitizeCssColor(", preview_html)
            self.assertIn("isolation:isolate", preview_html)
            assert_inline_js_valid(self, preview_html)

            # Put red in layers/ AFTER rebuild_and_verify so build_overview proves layers_1to1/ green takes priority over hires layers/.
            Image.new("RGBA", (60, 60), (255, 0, 0, 255)).save(page_dir / "layers" / "panel.png")
            ov_html = root / "verification" / "all_pages_overview.html"
            ov_report = rv.build_overview(
                root / "layout.json",
                ov_html,
                project=root,
                shared_library=root / "contracts" / "asset-library.json",
            )
            self.assertIn("layout_sha256", ov_report)
            self.assertIn("images_sha256", ov_report)
            self.assertTrue((root / "verification" / "verification_report.json").is_file())
            ov_text = ov_html.read_text(encoding="utf-8")
            self.assertIn("shared_btn@normal", ov_text)
            self.assertIn("shared_btn@disabled", ov_text)
            assert_inline_js_valid(self, ov_text)

            # 3. Raw templates with unreplaced null JSON placeholders must not crash when parsed/run under Node.
            node = shutil.which("node")
            if node:
                for tmpl_name in ("rebuilt_preview.html", "all_pages_overview.html"):
                    raw_html = (ROOT / "templates" / "verification" / tmpl_name).read_text(encoding="utf-8")
                    assert_inline_js_valid(self, raw_html)
                    m = re.search(r"<script>([\s\S]*?)</script>", raw_html)
                    assert m is not None
                    stub = (
                        "const el = () => ({style:{},classList:{toggle(){},add(){},remove(){}},addEventListener(){},appendChild(){},insertBefore(){},removeAttribute(){},setAttribute(){},querySelectorAll(){return [];},value:'',innerHTML:''});"
                        "global.document={getElementById:el,createElement:el,querySelectorAll:()=>[]};"
                        "global.window={addEventListener(){}};\n" + m.group(1)
                    )
                    res = subprocess.run([node, "-e", stub], capture_output=True, text=True, timeout=15, check=False)
                    self.assertEqual(res.returncode, 0, f"{tmpl_name} null-guard failed: {res.stderr}")

    def test_negative_bleed_nested_subdirs_shared_resolution_and_slice_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "p2-edge-proj"
            root.mkdir()
            orig_p = root / "assets" / "pages" / "home.png"
            orig_p.parent.mkdir(parents=True)
            Image.new("RGBA", (100, 100), (20, 40, 80, 255)).save(orig_p)

            shared_dir = root / "assets" / "shared" / "layers"
            shared_dir.mkdir(parents=True)
            Image.new("RGBA", (40, 40), (250, 180, 30, 255)).save(shared_dir / "custom_btn.png")
            (root / "contracts").mkdir()
            (root / "contracts" / "asset-library.json").write_text(json.dumps({
                "schema_version": 1,
                "assets": [
                    {"component_id": "btn-primary", "path": "assets/shared/layers/custom_btn.png", "dimensions": [40, 40]},
                ],
            }), encoding="utf-8")

            page_dir = root / "pages" / "home"
            (page_dir / "layers" / "icons").mkdir(parents=True)
            (page_dir / "layers_1to1" / "icons").mkdir(parents=True)
            # Negative x=-10, y=-10 bleed without shadow, plus nested subdir layers_1to1/icons/coin.png.
            bleed_img = Image.new("RGBA", (40, 40), (200, 60, 60, 255))
            bleed_img.save(page_dir / "layers" / "bleed.png")
            bleed_img.save(page_dir / "layers_1to1" / "bleed.png")
            Image.new("RGBA", (24, 24), (255, 220, 40, 255)).save(page_dir / "layers" / "icons" / "coin.png")
            Image.new("RGBA", (24, 24), (255, 220, 40, 255)).save(page_dir / "layers_1to1" / "icons" / "coin.png")

            page_layout = {
                "schema_version": 3,
                "screen_id": "home",
                "canvas": {"width": 100, "height": 100},
                "coordinateOrigin": "top-left",
                "source": "assets/pages/home.png",
                "layers": [
                    {"zIndex": 0, "id": "bleed", "file": "layers_1to1/bleed.png", "x": -10, "y": -10, "width": 40, "height": 40},
                    {"zIndex": 1, "id": "coin", "file": "layers_1to1/icons/coin.png", "shared_ref": "btn-primary@normal", "x": 50, "y": 50, "width": 24, "height": 24},
                    {"zIndex": 2, "id": "coin2", "file": "../../assets/shared/layers/custom_btn.png", "shared_ref": "btn-primary@pressed", "x": 10, "y": 50, "width": 40, "height": 40},
                ],
            }
            page_layout_p = page_dir / "layout.json"
            page_layout_p.write_text(json.dumps(page_layout), encoding="utf-8")

            # _resolve_hires reads asset-library.json for hyphenated shared_ref 'btn-primary@normal'.
            resolved_hires = rv._resolve_hires(
                page_layout["layers"][1], page_dir / "layers", root, page_dir, shared_dir=shared_dir
            )
            self.assertEqual(resolved_hires, (shared_dir / "custom_btn.png").resolve())

            report = rv.rebuild_and_verify(
                page_layout_p, page_dir / "layers", page_dir / "layers_1to1", page_dir / "verification", project=root
            )
            self.assertEqual(report["canvas"], {"width": 100, "height": 100})
            with Image.open(page_dir / "verification" / "rebuilt_with_text.png") as rebuilt:
                self.assertEqual(rebuilt.convert("RGB").getpixel((5, 5)), (200, 60, 60))
            self.assertTrue((page_dir / "layers_1to1" / "icons" / "coin.png").is_file())

            # Same rel_out ('icons/coin.png') with different slice spec MUST raise ValueError collision.
            bad_layout = json.loads(json.dumps(page_layout))
            bad_layout["layers"][1]["slice"] = {"type": "9-slice", "margins": [4, 4, 4, 4]}
            bad_layout["layers"].append({
                "zIndex": 3, "id": "coin_dup", "file": "layers_1to1/icons/coin.png",
                "hires_file": "layers/icons/coin.png", "x": 0, "y": 0, "width": 24, "height": 24,
            })
            bad_p = page_dir / "bad_collision.json"
            bad_p.write_text(json.dumps(bad_layout), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "collision"):
                rv.rebuild_and_verify(bad_p, page_dir / "layers", page_dir / "layers_1to1", page_dir / "verification", project=root)

            # build_overview merges unstated library entry + @state variants into 1 card, prefers explicit ../../ custom_btn.png, and rejects escaping layout_path.
            idx_p = root / "layout.json"
            idx_p.write_text(json.dumps({"schema_version": 3, "pages": [{"page_id": "home", "layout_path": "pages/home/layout.json"}]}), encoding="utf-8")
            ov_html = root / "verification" / "overview.html"
            ov_rep = rv.build_overview(idx_p, ov_html, project=root, shared_library=root / "contracts" / "asset-library.json")
            self.assertEqual(ov_rep["summary"]["shared_assets"], 1)
            self.assertEqual(ov_rep["summary"]["shared_instances"], 2)
            ov_text = ov_html.read_text(encoding="utf-8")
            self.assertEqual(len(re.findall(r'"component_id"\s*:\s*"btn-primary(?:@[^"]+)?"', ov_text)), 1)
            self.assertIn("custom_btn.png", ov_text)

            idx_p.write_text(json.dumps({"schema_version": 3, "pages": [{"page_id": "home", "layout_path": "../outside.json"}]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                rv.build_overview(idx_p, ov_html, project=root)


if __name__ == "__main__":
    unittest.main()
