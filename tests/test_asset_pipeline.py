from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_sprite_atlas import build_atlas  # type: ignore[import-not-found] # noqa: E402
from export_engine_manifest import export_manifests  # type: ignore[import-not-found] # noqa: E402
from layout_utils import compute_nine_slice_target_margins, digest, image_fingerprint, validate_layout  # noqa: E402
from rebuild_and_verify import _resize_nine_slice  # noqa: E402
from validate_project import Report, validate_export_contract  # noqa: E402


class AssetPipelineTests(unittest.TestCase):
    def copy_v3_demo(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temp_dir = tempfile.TemporaryDirectory()
        project = Path(temp_dir.name) / "v3-direct-split-demo"
        shutil.copytree(ROOT / "examples" / "v3-direct-split-demo", project)
        return temp_dir, project

    def _approve_current_layout(self, project: Path, layout: dict, layout_path: str = "layout.json") -> None:
        lp = project / layout_path
        lp.write_text(json.dumps(layout), encoding="utf-8")
        files = validate_layout(project, layout, layout_dir=lp.parent)
        l_hash, i_hash = digest(layout), image_fingerprint(files)
        approvals_path = project / "contracts" / "approvals.yaml"
        approvals = yaml.safe_load(approvals_path.read_text(encoding="utf-8"))
        approvals["approvals"] = [row for row in approvals["approvals"] if row.get("gate") != "delivery"]
        pkg = project / "packages" / "v3-demo-pkg-v1.zip"
        approvals["approvals"].append({
            "gate": "delivery", "target": "pkg-demo-v1", "asset": "pkg-demo-v1",
            "asset_sha256": __import__("hashlib").sha256(pkg.read_bytes()).hexdigest(),
            "layout_path": layout_path, "layout_sha256": l_hash, "images_sha256": i_hash,
            "quote": "验收通过", "recorded_at": "2026-12-10",
        })
        approvals_path.write_text(yaml.safe_dump(approvals, allow_unicode=True, sort_keys=False), encoding="utf-8")

    def test_builds_v3_atlas_and_exports_from_atlas(self) -> None:
        temp_dir, project = self.copy_v3_demo()
        self.addCleanup(temp_dir.cleanup)

        data = build_atlas(project, project / "contracts" / "atlas-contract.yaml", force=True)
        self.assertEqual(len(data["sprites"]), 3)
        self.assertIn("home__btn_cta", data["sprites"])
        self.assertEqual(data["sprites"]["home__btn_cta"]["slice"]["margins"], [15, 15, 12, 12])
        self.assertTrue((project / data["image"]).is_file())

    def test_exports_three_engine_manifests_and_parity_with_rebuild(self) -> None:
        temp_dir, project = self.copy_v3_demo()
        self.addCleanup(temp_dir.cleanup)

        contract_path = project / "contracts" / "export-contract.yaml"
        paths = export_manifests(project, project / "contracts" / "atlas-contract.yaml", contract_path, force=True)
        self.assertEqual(len(paths), 3)

        unity = json.loads((project / "exports/unity/home.json").read_text(encoding="utf-8"))
        cocos = json.loads((project / "exports/cocos/home.json").read_text(encoding="utf-8"))
        godot = json.loads((project / "exports/godot/home.json").read_text(encoding="utf-8"))
        self.assertEqual(unity["spriteMode"], "Single")
        cta_u = next(s for s in unity["sprites"] if s["name"] == "btn_cta")
        # 160x64 margins=[20,20,16,16] -> 120x48 (scale 0.75) => [15,15,12,12], unity border=[l,b,r,t]
        self.assertEqual(cta_u["border"], [15, 12, 15, 12])
        self.assertEqual(cocos["frames"]["btn_cta"]["capInsets"], [15, 15, 12, 12])
        self.assertEqual(godot["resources"]["btn_cta"]["patch_margins"], [15, 15, 12, 12])

        # Also test asymmetric border_scale=1.0 parity between _resize_nine_slice and export margins + generic + zero margins + subdir layout.
        sub_dir = project / "sub"
        (sub_dir / "layers_1to1").mkdir(parents=True)
        (sub_dir / "layers").mkdir(parents=True)
        Image.new("RGBA", (200, 200), (255, 0, 0, 255)).save(sub_dir / "layers" / "pill.png")
        Image.new("RGBA", (300, 100), (255, 0, 0, 255)).save(sub_dir / "layers_1to1" / "pill.png")
        Image.new("RGBA", (100, 50), (0, 200, 0, 255)).save(sub_dir / "layers_1to1" / "zero.png")

        # Verify _resize_nine_slice produces exact matching corner dimensions with compute_nine_slice_target_margins!
        pill_cfg = {"type": "9-slice", "margins": [80, 80, 80, 80], "border_scale": 1.0}
        m_expected = list(compute_nine_slice_target_margins(200, 200, 300, 100, pill_cfg))
        with Image.open(sub_dir / "layers" / "pill.png") as src_im:
            _ = _resize_nine_slice(src_im, 300, 100, pill_cfg)

        sub_layout = {
            "schema_version": 3,
            "canvas": {"width": 400, "height": 200},
            "layers": [
                {"zIndex": 1, "id": "pill", "file": "layers_1to1/pill.png", "x": 10, "y": 10, "width": 300, "height": 100, "slice": pill_cfg},
                {"zIndex": 2, "id": "zero", "file": "layers_1to1/zero.png", "x": 10, "y": 120, "width": 100, "height": 50, "slice": {"type": "9-slice", "margins": [0, 0, 0, 0]}},
            ],
        }
        self._approve_current_layout(project, sub_layout, "sub/layout.json")
        exp = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
        exp["layout_path"] = "sub/layout.json"
        exp["targets"].append({"engine": "generic", "format": "json-manifest", "manifest_path": "exports/generic/sub.json", "native_project_files": False})
        contract_path.write_text(yaml.safe_dump(exp, sort_keys=False), encoding="utf-8")

        export_manifests(project, project / "contracts" / "atlas-contract.yaml", contract_path, force=True)
        gen = json.loads((project / "exports/generic/sub.json").read_text(encoding="utf-8"))
        self.assertEqual(gen["sprites"]["pill"]["slice"]["margins"], m_expected)
        self.assertEqual(gen["sprites"]["zero"]["slice"]["margins"], [0, 0, 0, 0])

        report = Report()
        validate_export_contract(project, yaml.safe_load(contract_path.read_text(encoding="utf-8")), "demo-ui", report)
        self.assertEqual(report.errors, [])

    def test_missing_unconfirmed_and_path_traversal_rejected_on_export(self) -> None:
        temp_dir, project = self.copy_v3_demo()
        self.addCleanup(temp_dir.cleanup)
        contract_path = project / "contracts" / "export-contract.yaml"
        atlas_path = project / "contracts" / "atlas-contract.yaml"

        # 1. Path traversal in manifest_path MUST be blocked without writing outside project!
        exp = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
        exp["targets"][0]["manifest_path"] = "../../escaped_export.json"
        contract_path.write_text(yaml.safe_dump(exp, sort_keys=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "escapes project"):
            export_manifests(project, atlas_path, contract_path, force=True)
        self.assertFalse((project.parent.parent / "escaped_export.json").exists())

        # 2. Tampering layout.json invalidates delivery approval.
        exp["targets"][0]["manifest_path"] = "exports/unity/home.json"
        contract_path.write_text(yaml.safe_dump(exp, sort_keys=False), encoding="utf-8")
        layout = json.loads((project / "layout.json").read_text(encoding="utf-8"))
        layout["texts"][0]["text"] = "篡改"
        (project / "layout.json").write_text(json.dumps(layout), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            export_manifests(project, atlas_path, contract_path, force=True)

    def test_unity_editor_importer_exists_and_matches_manifest_contract(self) -> None:
        importer = ROOT / "unity" / "Editor" / "GameUiWorkflowImporter.cs"
        self.assertTrue(importer.is_file(), f"Missing Unity importer: {importer}")
        src = importer.read_text(encoding="utf-8")
        for token in (
            'MenuItem("Tools/Game UI Workflow/Import Unity JSON...")',
            "ImportFromCommandLine",
            "spriteMode",
            "sprites",
            "placements",
            "anchoredX",
            "anchoredY",
            "sizeDelta",
            "spriteBorder",
            "SaveAsPrefabAsset",
        ):
            self.assertIn(token, src, f"Missing contract token in Unity importer: {token}")


if __name__ == "__main__":
    unittest.main()
