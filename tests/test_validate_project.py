from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from validate_project import inspect_image, validate  # type: ignore[import-not-found]  # noqa: E402


class ValidateProjectTests(unittest.TestCase):
    def copy_example(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temp_dir = tempfile.TemporaryDirectory()
        project = Path(temp_dir.name) / "factory-v2-shop"
        shutil.copytree(ROOT / "examples" / "factory-v2-shop", project)
        return temp_dir, project

    def test_complete_example_passes_strict_validation(self) -> None:
        report = validate(ROOT / "examples" / "factory-v2-shop", strict=True)

        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])

    def test_delivery_approval_must_match_current_page_hash(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        manifest_path = project / "contracts" / "asset-manifest.yaml"
        manifest = yaml.safe_load(manifest_path.read_text())
        page = next(asset for asset in manifest["assets"] if asset.get("kind") == "page")
        package = next(asset for asset in manifest["assets"] if asset.get("kind") == "package")
        package["status"] = "generated"
        package["approved"] = False
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))
        page_path = project / page["path"]
        page_hash = hashlib.sha256(page_path.read_bytes()).hexdigest()
        approvals = {"schema_version": 1, "project_id": manifest["project_id"], "approvals": [
            {"gate": "constraints", "target": "project", "quote": "确认", "recorded_at": "2026-01-01"},
            {"gate": "page-selection", "target": page["screen_id"], "asset": page["id"],
             "asset_sha256": page_hash, "quote": "就用这张", "recorded_at": "2026-01-01"},
            {"gate": "page-final", "target": page["screen_id"], "asset": page["id"],
             "asset_sha256": page_hash, "quote": "验收通过", "recorded_at": "2026-01-01"},
        ]}
        approvals_path = project / "contracts" / "approvals.yaml"
        approvals_path.write_text(yaml.safe_dump(approvals, allow_unicode=True, sort_keys=False))

        report = validate(project, strict=False, delivery=True)
        self.assertTrue(any("requires at least one approved package" in error for error in report.errors), report.errors)
        self.assertFalse(any("page-final approval does not match current page" in error for error in report.errors), report.errors)
        page_path.write_bytes(page_path.read_bytes() + b"stale")
        report = validate(project, strict=False, delivery=True)
        self.assertTrue(any("page-final approval does not match current page" in error for error in report.errors), report.errors)

    def test_asset_source_types_require_matching_evidence(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        manifest_path = project / "contracts" / "asset-manifest.yaml"
        manifest = yaml.safe_load(manifest_path.read_text())
        assets = manifest["assets"]
        digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        page = assets[0]
        page_path = project / page["path"]
        reference_path = next(path for path in project.rglob("*.png") if path != page_path)
        page.update(
            source_type="generated", sha256=digest(page_path),
            reference_inputs=[{"path": reference_path.relative_to(project).as_posix(), "sha256": digest(reference_path)}],
        )
        user_asset = assets[1]
        user_path = project / user_asset["path"]
        user_asset.update(source_type="user-supplied", provenance="用户提供原图", sha256=digest(user_path))
        derived_asset = {**user_asset, "id": "derived-sheet"}
        assets.append(derived_asset)
        derived_path = project / derived_asset["path"]
        derived_asset.update(source_type="derived", source_asset=page["id"], source_sha256=digest(page_path), sha256=digest(derived_path))
        package = next(asset for asset in assets if asset.get("kind") == "package")
        package_path = project / package["path"]
        package.update(source_type="programmatic", generation_method="测试打包器", sha256=digest(package_path))
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))

        report = validate(project, strict=False)
        self.assertEqual(report.errors, [], report.errors)
        page.pop("source_type")
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))
        report = validate(project, strict=False, delivery=True)
        self.assertTrue(any("delivery requires explicit source_type provenance" in error for error in report.errors), report.errors)
        page["source_type"] = "generated"
        page["reference_inputs"][0]["sha256"] = "0" * 64
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))
        report = validate(project, strict=False)
        self.assertTrue(any("file changed since it was recorded" in error for error in report.errors), report.errors)

    def test_generated_pages_allow_draft_planning_documents(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        for name in ("gdd.md", "prd.md", "interaction.md"):
            path = project / name
            path.write_text(path.read_text().replace("- status: approved", "- status: draft"))

        report = validate(project, strict=True)

        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])

    def test_detects_manifest_dimension_mismatch(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        manifest_path = project / "contracts" / "asset-manifest.yaml"
        manifest = yaml.safe_load(manifest_path.read_text())
        manifest["assets"][0]["dimensions"] = [1, 1]
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))

        report = validate(project, strict=False)

        self.assertTrue(
            any("do not match actual" in error for error in report.errors),
            report.errors,
        )

    def test_detects_missing_png_alpha_channel(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        manifest_path = project / "contracts" / "asset-manifest.yaml"
        manifest = yaml.safe_load(manifest_path.read_text())
        manifest["assets"][0]["transparent_background"] = True
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))

        report = validate(project, strict=False)

        self.assertTrue(
            any("has no alpha channel" in error for error in report.errors),
            report.errors,
        )

    def test_inspects_svg_dimensions_and_transparency(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "button.svg"
            path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="192"><rect x="8" y="8" width="624" height="176"/></svg>')
            self.assertEqual(inspect_image(path), ([640, 192], True))

    def test_detects_sprite_package_missing_item(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        package = project / "packages" / "shop-components-png.zip"
        replacement = project / "packages" / "replacement.zip"
        with zipfile.ZipFile(package) as source, zipfile.ZipFile(
            replacement, "w", zipfile.ZIP_DEFLATED
        ) as target:
            for name in source.namelist():
                if name != "items/shop-sale-badge-default.png":
                    target.writestr(name, source.read(name))
        replacement.replace(package)

        report = validate(project, strict=False)

        self.assertTrue(
            any("ZIP is missing manifest item" in error for error in report.errors),
            report.errors,
        )

    def test_sprite_package_rejects_unsafe_zip_paths(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        package = project / "packages" / "shop-components-png.zip"
        replacement = project / "packages" / "replacement.zip"
        unsafe_paths = ("../escape.png", "/escape.png", "C:/escape.png", "items\\escape.png")
        with zipfile.ZipFile(package) as source:
            entries = {name: source.read(name) for name in source.namelist()}

        for unsafe_path in unsafe_paths:
            with self.subTest(path=unsafe_path), zipfile.ZipFile(
                replacement, "w", zipfile.ZIP_DEFLATED
            ) as target:
                for name, content in entries.items():
                    if name == "sprite-manifest.yaml":
                        packaged = yaml.safe_load(content)
                        packaged["items"][0]["path"] = unsafe_path
                        content = yaml.safe_dump(packaged, sort_keys=False).encode()
                    target.writestr(name, content)
            replacement.replace(package)
            errors = validate(project, strict=False).errors
            self.assertTrue(
                any("unsafe or invalid ZIP item path" in error for error in errors), errors
            )

    def test_approved_sprite_pack_must_be_text_free(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        contract_path = project / "contracts" / "sprite-contract.yaml"
        contract = yaml.safe_load(contract_path.read_text())
        contract["review"]["text_free"] = False
        contract_path.write_text(yaml.safe_dump(contract, sort_keys=False))

        report = validate(project, strict=False)

        self.assertTrue(
            any("review.text_free=true" in error for error in report.errors),
            report.errors,
        )

    def test_detects_invalid_nine_slice_margins(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        contract_path = project / "contracts" / "component-contract.yaml"
        contract = yaml.safe_load(contract_path.read_text())
        contract["components"][0]["slice"]["margins"] = [200, 200, 10, 10]
        contract_path.write_text(yaml.safe_dump(contract, sort_keys=False))

        report = validate(project, strict=False)

        self.assertTrue(
            any("leave no stretchable center" in error for error in report.errors),
            report.errors,
        )


    def write_approvals(self, project: Path, approvals: list[dict[str, str]]) -> None:
        manifest = yaml.safe_load((project / "contracts" / "asset-manifest.yaml").read_text())
        (project / "contracts" / "approvals.yaml").write_text(yaml.safe_dump({
            "schema_version": 1,
            "project_id": manifest["project_id"],
            "approvals": approvals,
        }, allow_unicode=True, sort_keys=False))

    def test_recorded_approvals_cover_every_gate_the_assets_depend_on(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        approvals = [
            {"gate": gate, "target": target, "quote": "可以", "recorded_at": "2026-11-11", **extra}
            for gate, target, extra in (
                ("constraints", "project", {}), ("page-selection", "shop", {"asset": "page-shop-v1"}),
                ("page-final", "shop", {"asset": "page-shop-v1"}), ("delivery", "package-shop-components-v1", {}),
            )
        ]
        self.write_approvals(project, approvals)

        report = validate(project, strict=True)

        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])

        for index, expected in enumerate((
            "without a recorded constraints approval",
            "approved page but no page-selection approval",
            "no page-final approval",
            "without a recorded delivery approval",
        )):
            with self.subTest(missing=approvals[index]["gate"]):
                self.write_approvals(project, approvals[:index] + approvals[index + 1:])
                errors = validate(project, strict=False).errors
                self.assertTrue(any(expected in error for error in errors), errors)

    def test_approval_records_need_a_known_gate_target_and_user_quote(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        base = {"gate": "page-final", "target": "shop", "asset": "page-shop-v1", "quote": "可以",
                "recorded_at": "2026-11-11"}
        for change, expected in (
            ({"gate": "looks-good"}, "gate must be one of"),
            ({"target": ""}, "target is required"),
            ({"target": "missing-screen"}, "unknown screen 'missing-screen'"),
            ({"quote": " "}, "quote must record the user's own words"),
            ({"recorded_at": ""}, "recorded_at is required"),
            ({"source": "agent"}, "source must be one of"),
            # A choice is written down only here, so it has to say which image it is about.
            ({"asset": None}, "asset must name the manifest ID"),
            ({"asset": "page-shop-v9"}, "asset 'page-shop-v9' is not in asset-manifest.yaml"),
            ({"asset": "page-shop-v1", "target": "formation"}, "asset 'page-shop-v1' belongs to screen 'shop'"),
        ):
            with self.subTest(change=change):
                self.write_approvals(project, [{**base, **change}])
                errors = validate(project, strict=False).errors
                self.assertTrue(any(expected in error for error in errors), errors)

    def test_delivery_layout_binding_requires_a_complete_safe_snapshot(self) -> None:
        temporary, project = self.copy_example()
        self.addCleanup(temporary.cleanup)
        existing = [
            {'gate': gate, 'target': target, 'quote': '可以', 'recorded_at': '2026-01-01', **extra}
            for gate, target, extra in (
                ('constraints', 'project', {}), ('page-selection', 'shop', {'asset': 'page-shop-v1'}),
                ('page-final', 'shop', {'asset': 'page-shop-v1'}),
            )
        ]
        base = {'gate': 'delivery', 'target': 'package-shop-components-v1', 'source': 'user',
                'quote': '这个版本可以交付。', 'recorded_at': '2026-01-01T00:00:00+00:00',
                'layout_path': 'layout.json', 'layout_sha256': 'a' * 64, 'images_sha256': 'b' * 64}
        for change, expected in (
            ({'gate': 'constraints'}, 'layout binding is only valid for delivery'),
            ({'layout_path': None}, 'layout_path must name'),
            ({'layout_path': '../layout.json'}, 'layout_path must name'),
            ({'layout_path': '/tmp/layout.json'}, 'layout_path must name'),
            ({'layout_path': 'layout.txt'}, 'layout_path must name'),
            ({'layout_sha256': None}, 'layout_sha256 must be a SHA-256'),
            ({'images_sha256': 'G' * 64}, 'images_sha256 must be a SHA-256'),
        ):
            with self.subTest(change=change):
                self.write_approvals(project, [*existing, {**base, **change}])
                errors = validate(project, strict=False).errors
                self.assertTrue(any(expected in error for error in errors), errors)
        self.write_approvals(project, [*existing, base])
        self.assertEqual(validate(project, strict=True).errors, [])


    def test_test_decisions_let_work_continue_but_approve_nothing(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        approvals = [
            {"gate": gate, "target": target, "quote": "测试决定：通过", "recorded_at": "2026-11-11",
             "source": "test", **extra}
            for gate, target, extra in (
                ("constraints", "project", {}), ("page-selection", "shop", {"asset": "page-shop-v1"}),
                ("page-final", "shop", {"asset": "page-shop-v1"}), ("delivery", "package-shop-components-v1", {}),
            )
        ]
        self.write_approvals(project, approvals)

        errors = validate(project, strict=False).errors

        # The example marks its page and package approved; stand-in decisions do not cover that.
        self.assertEqual(sorted(error.split("approvals.yaml: ")[1] for error in errors), [
            "a package is approved without a recorded delivery approval",
            "screen 'shop' has an approved page but no page-final approval",
            "screen 'shop' has an approved page but no page-selection approval",
        ])

    def test_only_spec_and_tasks_are_required_documents(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        for name in ("gdd.md", "prd.md", "interaction.md", "research.md", "plan.md", "quickstart.md"):
            (project / name).unlink()
        # The page brief duplicated the screen entry; a contract without it is complete.
        contract = project / "contracts" / "screen-contract.yaml"
        screens = yaml.safe_load(contract.read_text())
        for screen in screens["screens"]:
            screen["output"].pop("brief", None)
        contract.write_text(yaml.safe_dump(screens, allow_unicode=True, sort_keys=False))

        report = validate(project, strict=True)

        self.assertEqual(report.errors, [])
        self.assertEqual(report.warnings, [])

        (project / "gdd.md").write_text("# {{PROJECT_ID}} 策划\n\n- status: draft\n")
        (project / "plan.md").write_text("")
        (project / "tasks.md").unlink()
        errors = validate(project, strict=False).errors
        for expected in ("gdd.md: unresolved PROJECT_ID placeholder", "plan.md: document is empty",
                         "missing required document"):
            self.assertTrue(any(expected in error for error in errors), (expected, errors))

    def test_asset_library_must_match_the_files_it_lists(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        png = next(path for path in sorted(project.rglob("*.png")) if inspect_image(path)[1])
        asset = {
            "component_id": "primary_button", "state": "default", "path": png.relative_to(project).as_posix(),
            "dimensions": inspect_image(png)[0], "sha256": hashlib.sha256(png.read_bytes()).hexdigest(),
        }

        def errors(*assets: object) -> list[str]:
            (project / "asset-library.json").write_text(json.dumps({"schema_version": 1, "assets": list(assets)}))
            return [error for error in validate(project, strict=False).errors if "asset-library.json" in error]

        self.assertEqual(errors(asset), [])
        for changed, expected in (
            ([{**asset, "sha256": "0" * 64}], "file changed since the library was built"),
            ([{**asset, "dimensions": [1, 1]}], "file changed since the library was built"),
            ([{**asset, "path": "assets/missing.png"}], "PNG path does not exist"),
            ([{**asset, "component_id": "Primary Button"}], "expected lowercase snake_case ID"),
            ([{**asset, "component_id": "primary-button"}], "expected lowercase snake_case ID"),
            ([asset, asset], "duplicate component and state"),
            (["primary-button"], "must be a mapping"),
        ):
            with self.subTest(expected=expected):
                found = errors(*changed)
                self.assertTrue(any(expected in error for error in found), found)
        (project / "asset-library.json").write_text("[]")
        self.assertTrue(any("must be JSON with an 'assets' list" in e for e in validate(project, strict=False).errors))

    def test_delivery_approval_requires_a_real_asset_hash(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        manifest_path = project / "contracts" / "asset-manifest.yaml"
        manifest = yaml.safe_load(manifest_path.read_text())
        page = next(asset for asset in manifest["assets"] if asset.get("kind") == "page")
        page["path"] = "assets/missing-page.png"
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))
        self.write_approvals(project, [
            {"gate": "page-selection", "target": page["screen_id"], "asset": page["id"],
             "quote": "就用这张", "recorded_at": "2026-01-01"},
            {"gate": "page-final", "target": page["screen_id"], "asset": page["id"],
             "quote": "验收通过", "recorded_at": "2026-01-01"},
        ])
        errors = validate(project, strict=False, delivery=True).errors
        self.assertTrue(any("lacks a current user page-selection approval" in error for error in errors), errors)

    def test_yaml_unquoted_1_1_slice_type_emits_clear_hint(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        comp_path = project / "contracts" / "component-contract.yaml"
        data = yaml.safe_load(comp_path.read_text(encoding="utf-8"))
        data["components"][0]["slice"] = {"type": 61, "margins": [0, 0, 0, 0]}
        comp_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        errors = validate(project, strict=False).errors
        self.assertTrue(any('invalid slice type 61 (quote "1:1" in YAML)' in err for err in errors), errors)

    def test_direct_layer_split_ignores_untouched_placeholder_sprite_contract(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        # Create v3 layout + layers_1to1 to mark Direct Layer Splitting mode.
        (project / "layers_1to1").mkdir(exist_ok=True)
        bg = project / "layers_1to1" / "01_bg.png"
        shutil.copyfile(project / "assets/pages/shop-v1.png", bg)
        (project / "layout.json").write_text(
            json.dumps({
                "schema_version": 3,
                "screen_id": "shop",
                "canvas": {"width": 1080, "height": 1920},
                "coordinateOrigin": "top-left",
                "layers": [{"zIndex": 0, "id": "bg", "file": "layers_1to1/01_bg.png", "x": 0, "y": 0, "width": 1080, "height": 1920}],
            }),
            encoding="utf-8",
        )
        # Replace sprite-contract.yaml with untouched scaffold placeholder referencing nonexistent screen_id 'home'.
        placeholder = yaml.safe_load((ROOT / "templates/contracts/sprite-contract.yaml").read_text(encoding="utf-8"))
        placeholder["project_id"] = project.name
        (project / "contracts/sprite-contract.yaml").write_text(
            yaml.safe_dump(placeholder, sort_keys=False), encoding="utf-8"
        )
        errors = [e for e in validate(project, strict=False).errors if "sprite-contract.yaml" in e]
        self.assertEqual(errors, [], errors)

    def test_multipage_direct_layer_split_shared_screen_id_index_and_delivery(self) -> None:
        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        from PIL import Image
        from asset_library import build_library_from_shared_dir
        from layout_review_server import layout_snapshot, validate_layout

        # Remove legacy contracts & replace sprite-contract with untouched placeholder.
        (project / "contracts" / "atlas-contract.yaml").unlink(missing_ok=True)
        placeholder = yaml.safe_load((ROOT / "templates/contracts/sprite-contract.yaml").read_text(encoding="utf-8"))
        placeholder["project_id"] = project.name
        (project / "contracts/sprite-contract.yaml").write_text(
            yaml.safe_dump(placeholder, sort_keys=False), encoding="utf-8"
        )

        # Create shared layer PNG + contracts/asset-library.json (Direct Layer Split mode).
        shared_dir = project / "assets" / "shared" / "layers"
        shared_dir.mkdir(parents=True, exist_ok=True)
        shared_btn = shared_dir / "shared_btn_buy.png"
        Image.new("RGBA", (64, 32), (80, 200, 60, 255)).save(shared_btn)
        build_library_from_shared_dir(project / "contracts" / "asset-library.json", shared_dir)

        # Create per-page Direct Layer Split output under pages/shop/.
        shop_page = project / "assets" / "pages" / "shop-v1.png"
        shop_dims = inspect_image(shop_page)[0]
        page_1to1 = project / "pages" / "shop" / "layers_1to1"
        page_1to1.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(shop_page, page_1to1 / "01_bg.png")
        shutil.copyfile(shared_btn, page_1to1 / "02_btn.png")
        shop_layout = {
            "schema_version": 3,
            "screen_id": "shop",
            "canvas": {"width": shop_dims[0], "height": shop_dims[1]},
            "coordinateOrigin": "top-left",
            "source": "assets/pages/shop-v1.png",
            "layers": [
                {"zIndex": 0, "id": "bg", "file": "pages/shop/layers_1to1/01_bg.png", "x": 0, "y": 0, "width": shop_dims[0], "height": shop_dims[1]},
                {"zIndex": 10, "id": "btn", "file": "pages/shop/layers_1to1/02_btn.png", "shared_ref": "shared_btn_buy", "x": 10, "y": 10, "width": 64, "height": 32},
            ],
        }
        (project / "pages" / "shop" / "layout.json").write_text(json.dumps(shop_layout), encoding="utf-8")

        # Validate missing shared_ref errors immediately when assets/shared/layers exists.
        bad_layout = json.loads(json.dumps(shop_layout))
        bad_layout["layers"][1]["shared_ref"] = "shared_missing_icon"
        with self.assertRaisesRegex(ValueError, "shared_ref 'shared_missing_icon' not found"):
            validate_layout(project, bad_layout, layout_dir=project / "pages" / "shop")

        # Multi-page v3 index layout.json.
        index_layout = {
            "schema_version": 3,
            "coordinateOrigin": "top-left",
            "pages": [{"page_id": "shop", "layout_path": "pages/shop/layout.json", "source": "assets/pages/shop-v1.png"}],
        }
        (project / "layout.json").write_text(json.dumps(index_layout), encoding="utf-8")
        l_hash, i_hash = layout_snapshot(project, index_layout)

        # Build delivery package + manifest using screen_id: shared for the shared layer!
        pkg_path = project / "packages" / "multipage-delivery.zip"
        with zipfile.ZipFile(pkg_path, "w") as archive:
            archive.write(project / "layout.json", "layout.json")
            archive.write(project / "pages/shop/layout.json", "pages/shop/layout.json")
        shop_sha = hashlib.sha256(shop_page.read_bytes()).hexdigest()
        shared_sha = hashlib.sha256(shared_btn.read_bytes()).hexdigest()
        pkg_sha = hashlib.sha256(pkg_path.read_bytes()).hexdigest()

        manifest = {
            "schema_version": 1,
            "project_id": project.name,
            "assets": [
                {
                    "id": "page-shop-v1", "kind": "page", "screen_id": "shop",
                    "status": "approved", "approved": True,
                    "source_type": "user-supplied", "provenance": "User-supplied shop image",
                    "path": "assets/pages/shop-v1.png", "dimensions": shop_dims,
                    "transparent_background": False, "sha256": shop_sha,
                },
                {
                    "id": "shared-btn-buy", "kind": "layer-hires", "screen_id": "shared",
                    "status": "approved", "approved": True,
                    "source_type": "derived", "source_asset": "page-shop-v1", "source_sha256": shop_sha,
                    "path": "assets/shared/layers/shared_btn_buy.png", "dimensions": [64, 32],
                    "transparent_background": True, "sha256": shared_sha,
                },
                {
                    "id": "pkg-multipage-v1", "kind": "package", "screen_id": "shared",
                    "status": "approved", "approved": True,
                    "source_type": "programmatic", "generation_method": "rebuild_and_verify.py",
                    "path": "packages/multipage-delivery.zip", "sha256": pkg_sha,
                },
            ],
        }
        (project / "contracts/asset-manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
        (project / "contracts/export-contract.yaml").write_text(yaml.safe_dump({
            "schema_version": 1, "project_id": project.name, "status": "draft",
            "source_atlas_id": None, "layout_path": "layout.json",
            "targets": [{"engine": "unity", "format": "json-manifest", "manifest_path": "exports/unity/ui.json", "native_project_files": False}],
            "review": {"complete": True},
        }, sort_keys=False), encoding="utf-8")
        self.write_approvals(project, [
            {"gate": "constraints", "target": "project", "quote": "确认", "recorded_at": "2026-12-09"},
            {"gate": "page-selection", "target": "shop", "asset": "page-shop-v1", "asset_sha256": shop_sha, "quote": "选定", "recorded_at": "2026-12-09"},
            {"gate": "page-final", "target": "shop", "asset": "page-shop-v1", "asset_sha256": shop_sha, "quote": "通过", "recorded_at": "2026-12-09"},
            {
                "gate": "delivery", "target": "pkg-multipage-v1", "asset": "pkg-multipage-v1",
                "asset_sha256": pkg_sha, "layout_path": "layout.json",
                "layout_sha256": l_hash, "images_sha256": i_hash,
                "quote": "交付通过", "recorded_at": "2026-12-09",
            },
        ])

        # Multi-page direct split passes --strict --delivery with placeholder sprite-contract, screen_id: shared, and no legacy shared-review/!
        report = validate(project, strict=True, delivery=True)
        self.assertEqual(report.errors, [], report.errors)
        self.assertEqual(report.warnings, [], report.warnings)

        # Page asset with screen_id: shared MUST still be rejected.
        manifest["assets"][0]["screen_id"] = "shared"
        (project / "contracts/asset-manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
        errors = validate(project, strict=False).errors
        self.assertTrue(any("unknown screen_id 'shared'" in err for err in errors), errors)

    def test_draft_layout_validation_and_component_schema_constraints(self) -> None:
        schema = json.loads((ROOT / "schemas/component.schema.json").read_text(encoding="utf-8"))
        self.assertIn("transparent_background", schema["required"])
        self.assertEqual(schema["properties"]["transparent_background"]["type"], "boolean")
        self.assertNotIn("minimum", schema["properties"]["z_index"])
        self.assertNotIn("minLength", schema["properties"]["hires_path"])
        self.assertNotIn("minLength", schema["properties"]["scaled_1to1_path"])

        temp_dir, project = self.copy_example()
        self.addCleanup(temp_dir.cleanup)
        exp_path = project / "contracts/export-contract.yaml"
        exp = yaml.safe_load(exp_path.read_text(encoding="utf-8"))
        exp["status"] = "draft"
        exp_path.write_text(yaml.safe_dump(exp, sort_keys=False), encoding="utf-8")
        # Corrupt layout.json while export-contract is still draft -> validate() MUST catch it!
        bad_layout = {
            "schema_version": 2,
            "resources": [{"id": "btn", "asset": "assets/pages/shop-v1.png", "size": [100, 100]}],
            "pages": [{
                "screen_id": "shop", "source_page": "assets/pages/shop-v1.png",
                "canvas": {"width": 100, "height": 100},
                "nodes": [{"id": "n1", "type": "image", "resource_id": "missing_resource", "bbox": [0, 0, 10, 10]}],
            }],
        }
        (project / "layout.json").write_text(json.dumps(bad_layout), encoding="utf-8")
        errors = validate(project, strict=False).errors
        self.assertTrue(any("layout.json:" in err for err in errors), errors)


if __name__ == "__main__":
    unittest.main()
