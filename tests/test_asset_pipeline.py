from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_sprite_atlas import build_atlas  # type: ignore[import-not-found] # noqa: E402
from export_engine_manifest import export_manifests  # type: ignore[import-not-found] # noqa: E402
from layout_review_server import digest, image_fingerprint, validate_layout  # type: ignore[import-not-found] # noqa: E402
from validate_project import Report, validate_export_contract  # type: ignore[import-not-found] # noqa: E402


class AssetPipelineTests(unittest.TestCase):
    def copy_factory_example(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temp_dir = tempfile.TemporaryDirectory()
        project = Path(temp_dir.name) / "factory-v2-shop"
        shutil.copytree(ROOT / "examples" / "factory-v2-shop", project)
        return temp_dir, project

    def test_builds_semantic_atlas(self) -> None:
        temp_dir, project = self.copy_factory_example()
        self.addCleanup(temp_dir.cleanup)

        data = build_atlas(
            project,
            project / "contracts" / "sprite-contract.yaml",
            project / "contracts" / "atlas-contract.yaml",
            force=True,
        )

        self.assertEqual(len(data["sprites"]), 9)
        self.assertIn("shop-buy-button-normal", data["sprites"])
        self.assertEqual(
            data["sprites"]["shop-buy-button-normal"]["slice"]["type"],
            "9-slice",
        )
        self.assertTrue((project / data["image"]).is_file())

    def test_exports_three_engine_manifests(self) -> None:
        temp_dir, project = self.copy_factory_example()
        self.addCleanup(temp_dir.cleanup)
        layout = {'schema_version': 1, 'coordinate_system': 'top-left', 'pages': [
            {'id': 'shop', 'size': [1080, 1920], 'nodes': [
                {'id': 'buy', 'asset': 'assets/sprites/shop-components/items/shop-buy-button-normal.png',
                 'state': 'normal', 'bbox': [123, 456, 240, 80]},
                {'id': 'buy-label', 'type': 'text', 'text': '购买', 'bbox': [123, 456, 240, 80],
                 'font_family': 'PingFang SC', 'font_size': 28, 'line_height': 34,
                 'font_weight': 'bold', 'color': '#ffffff',
                 'text_align': 'center', 'vertical_align': 'middle'},
            ]},
        ]}
        stamp = {'confirmed_at': 'test-fixture', 'layout_sha256': digest(layout),
                 'images_sha256': image_fingerprint(validate_layout(project, layout))}
        (project / 'layout.json').write_text(json.dumps({**layout, 'confirmation': stamp}))
        paths = export_manifests(
            project,
            project / "contracts" / "atlas-contract.yaml",
            project / "contracts" / "export-contract.yaml",
            force=True,
        )

        self.assertEqual(len(paths), 3)
        godot = json.loads((project / "exports/godot/shop-ui.json").read_text())
        unity = json.loads((project / "exports/unity/shop-ui.json").read_text())
        cocos = json.loads((project / "exports/cocos/shop-ui.json").read_text())
        self.assertEqual(godot["engine"], "godot")
        self.assertEqual(
            godot["resources"]["shop-buy-button-normal"]["patch_margins"],
            [36, 36, 28, 28],
        )
        self.assertEqual(unity["spriteMode"], "Multiple")
        self.assertIn("shop-buy-button-normal", cocos["frames"])
        for manifest in (godot, unity, cocos):
            self.assertEqual(manifest['layout'], layout)
            self.assertNotIn('confirmation', manifest['layout'])
        export = yaml.safe_load((project / 'contracts/export-contract.yaml').read_text())
        self.assertEqual(export['layout_path'], 'layout.json')
        report = Report()
        validate_export_contract(project, export, 'shop-ui', report)
        self.assertEqual(report.errors, [])
        godot['layout']['pages'][0]['nodes'][0]['bbox'][0] += 1
        (project / 'exports/godot/shop-ui.json').write_text(json.dumps(godot))
        report = Report()
        validate_export_contract(project, export, 'shop-ui', report)
        self.assertTrue(any('layout does not match' in error for error in report.errors))

    def test_exports_hierarchy_text_anchors_and_shared_slice_overrides(self) -> None:
        temporary, project = self.copy_factory_example()
        self.addCleanup(temporary.cleanup)
        asset = 'assets/sprites/shop-components/items/shop-buy-button-normal.png'
        layout = {'schema_version': 2, 'coordinate_system': 'top-left',
                  'resources': [{'id': 'primary', 'name': 'PrimaryButton', 'asset': asset,
                                 'slice': {'type': '9-slice', 'margins': [10, 20, 5, 8]}}],
                  'pages': [{'id': 'shop', 'size': [1080, 1920], 'nodes': [
                      {'id': 'footer', 'name': 'FooterGroup', 'type': 'group', 'parent_id': None,
                       'anchor': [0, 1], 'bbox': [0, 0, 1080, 200]},
                      {'id': 'buy', 'name': 'PurchaseButton', 'type': 'image', 'parent_id': 'footer',
                       'anchor': [1, 1], 'bbox': [-30, -40, 240, 80], 'resource_id': 'primary'},
                      {'id': 'label', 'name': 'PriceLabel', 'type': 'text', 'text': '购买 200',
                       'parent_id': 'buy', 'anchor': [0.5, 0.5], 'bbox': [0, 0, 200, 60]},
                  ]}, {'id': 'detail', 'size': [1080, 1920], 'nodes': [
                      {'id': 'buy', 'name': 'DetailPurchase', 'type': 'image', 'parent_id': None,
                       'anchor': [0.5, 0.5], 'bbox': [0, 0, 300, 100], 'resource_id': 'primary'},
                  ]}]}
        atlas_contract = project / 'contracts/atlas-contract.yaml'
        atlas_path = project / yaml.safe_load(atlas_contract.read_text())['output']['data_path']
        original_atlas = atlas_path.read_bytes()
        contract = project / 'contracts/export-contract.yaml'
        for mode in ('9-slice', 'full'):
            with self.subTest(mode=mode):
                layout['resources'][0]['slice']['type'] = mode
                stamp = {'confirmed_at': 'test-fixture', 'layout_sha256': digest(layout),
                         'images_sha256': image_fingerprint(validate_layout(project, layout))}
                (project / 'layout.json').write_text(json.dumps({**layout, 'confirmation': stamp}))
                paths = export_manifests(project, atlas_contract, contract, force=True)
                manifests = {json.loads(path.read_text())['engine']: json.loads(path.read_text()) for path in paths}
                for manifest in manifests.values():
                    self.assertEqual(manifest['layout'], layout)
                    self.assertNotIn('confirmation', manifest['layout'])
                expected = [10, 20, 5, 8] if mode == '9-slice' else [0, 0, 0, 0]
                self.assertEqual(manifests['godot']['resources']['shop-buy-button-normal']['patch_margins'], expected)
                self.assertEqual(manifests['cocos']['frames']['shop-buy-button-normal']['capInsets'], expected)
                sprite = next(item for item in manifests['unity']['sprites'] if item['name'] == 'shop-buy-button-normal')
                self.assertEqual(sprite['border'], [expected[0], expected[3], expected[1], expected[2]])
                self.assertEqual(atlas_path.read_bytes(), original_atlas, 'export overrides must not rewrite the atlas')
                report = Report()
                validate_export_contract(project, yaml.safe_load(contract.read_text()), 'shop-ui', report)
                self.assertEqual(report.errors, [])

    def test_missing_or_unconfirmed_layout_never_overwrites_exports(self) -> None:
        temp_dir, project = self.copy_factory_example()
        self.addCleanup(temp_dir.cleanup)
        outputs = {path: path.read_bytes() for path in (project / 'exports').rglob('*.json')}
        contract = project / 'contracts/export-contract.yaml'
        original_contract = contract.read_bytes()
        for contents in (None, {'schema_version': 1, 'coordinate_system': 'top-left', 'pages': [
            {'id': 'shop', 'size': [1080, 1920], 'nodes': [
                {'id': 'buy', 'asset': 'assets/sprites/shop-components/items/shop-buy-button-normal.png',
                 'bbox': [0, 0, 100, 40]},
            ]},
        ]}):
            with self.subTest(missing=contents is None):
                if contents is not None:
                    (project / 'layout.json').write_text(json.dumps(contents))
                with self.assertRaisesRegex(ValueError, 'layout not'):
                    export_manifests(project, project / 'contracts/atlas-contract.yaml', contract, force=True)
                self.assertEqual(contract.read_bytes(), original_contract)
                self.assertEqual({path: path.read_bytes() for path in outputs}, outputs)

    def test_one_bound_delivery_approval_unlocks_exports_without_a_layout_click(self) -> None:
        temporary, project = self.copy_factory_example()
        self.addCleanup(temporary.cleanup)
        asset = 'assets/sprites/shop-components/items/shop-buy-button-normal.png'
        layout = {'schema_version': 1, 'coordinate_system': 'top-left', 'pages': [
            {'id': 'shop', 'size': [1080, 1920], 'nodes': [
                {'id': 'buy', 'asset': asset, 'bbox': [123, 456, 240, 80]},
            ]},
        ]}
        layout_path = project / 'layout.json'
        layout_path.write_text(json.dumps(layout))
        approvals_path = project / 'contracts/approvals.yaml'
        project_id = yaml.safe_load((project / 'contracts/asset-manifest.yaml').read_text())['project_id']
        approvals = {'schema_version': 1, 'project_id': project_id, 'approvals': []}
        record = {'gate': 'delivery', 'target': 'shop-ui-package', 'source': 'test',
                  'quote': '这个版本可以交付。', 'recorded_at': '2026-01-01T00:00:00+00:00',
                  'layout_path': 'layout.json', 'layout_sha256': digest(layout),
                  'images_sha256': image_fingerprint(validate_layout(project, layout))}
        approvals['approvals'].append(record)
        approvals_path.write_text(yaml.safe_dump(approvals))
        contract = project / 'contracts/export-contract.yaml'
        original_contract = contract.read_bytes()
        outputs = {path: path.read_bytes() for path in (project / 'exports').rglob('*.json')}
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            export_manifests(project, project / 'contracts/atlas-contract.yaml', contract, force=True)
        self.assertEqual(contract.read_bytes(), original_contract)
        self.assertEqual({path: path.read_bytes() for path in outputs}, outputs)

        record['source'] = 'user'
        approvals_path.write_text(yaml.safe_dump(approvals))
        paths = export_manifests(project, project / 'contracts/atlas-contract.yaml', contract, force=True)
        self.assertEqual(len(paths), 3)
        self.assertNotIn('confirmation', json.loads(layout_path.read_text()))
        for path in paths:
            self.assertEqual(json.loads(path.read_text())['layout'], layout)
        report = Report()
        validate_export_contract(project, yaml.safe_load(contract.read_text()), 'shop-ui', report)
        self.assertEqual(report.errors, [])
        accepted_contract = contract.read_bytes()
        accepted_exports = {path: path.read_bytes() for path in paths}
        layout['pages'][0]['nodes'][0]['bbox'][0] += 1
        layout_path.write_text(json.dumps(layout))
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            export_manifests(project, project / 'contracts/atlas-contract.yaml', contract, force=True)
        self.assertEqual(contract.read_bytes(), accepted_contract)
        self.assertEqual({path: path.read_bytes() for path in paths}, accepted_exports)

    def test_unity_independent_pngs_need_no_atlas_and_keep_approval_guard(self) -> None:
        temporary, project = self.copy_factory_example()
        self.addCleanup(temporary.cleanup)
        asset = 'assets/sprites/shop-components/items/shop-buy-button-normal.png'
        layout = {'schema_version': 2, 'coordinate_system': 'top-left',
                  'resources': [{'id': 'primary', 'name': 'Primary', 'asset': asset,
                                 'slice': {'type': '9-slice', 'margins': [10, 20, 5, 8]}}],
                  'pages': [{'id': 'shop', 'size': [1080, 1920], 'nodes': [
                      {'id': 'footer', 'name': 'Footer', 'type': 'group', 'parent_id': None,
                       'anchor': [0, 1], 'bbox': [0, 0, 1080, 200]},
                      {'id': 'buy', 'name': 'Buy', 'type': 'image', 'parent_id': 'footer',
                       'anchor': [1, 1], 'bbox': [-30, -40, 240, 80], 'resource_id': 'primary'},
                      {'id': 'label', 'name': 'Label', 'type': 'text', 'text': '购买',
                       'parent_id': 'buy', 'anchor': [0.5, 0.5], 'bbox': [0, 0, 200, 60]},
                  ]}]}
        stamp = {'confirmed_at': 'test-fixture', 'layout_sha256': digest(layout),
                 'images_sha256': image_fingerprint(validate_layout(project, layout))}
        (project / 'layout.json').write_text(json.dumps({**layout, 'confirmation': stamp}))
        contract = project / 'contracts/export-contract.yaml'
        export = yaml.safe_load(contract.read_text())
        export['source_atlas_id'] = None
        export['targets'] = [t for t in export['targets'] if t['engine'] == 'unity']
        contract.write_text(yaml.safe_dump(export))
        atlas_contract = project / 'contracts/atlas-contract.yaml'
        atlas_path = project / yaml.safe_load(atlas_contract.read_text())['output']['data_path']
        atlas_path.unlink()
        atlas_contract.unlink()
        paths = export_manifests(project, atlas_contract, contract, force=True)
        self.assertEqual(len(paths), 1)
        manifest = json.loads(paths[0].read_text())
        self.assertEqual(manifest['layout'], layout)
        self.assertNotIn('atlas_id', manifest)
        self.assertEqual(manifest['spriteMode'], 'Single')
        self.assertEqual(manifest['sprites'][0]['name'], 'primary')
        self.assertEqual(manifest['sprites'][0]['texture'], asset)
        self.assertEqual(manifest['sprites'][0]['border'], [10, 8, 20, 5])
        from PIL import Image
        with Image.open(project / asset) as image:
            self.assertEqual(manifest['sprites'][0]['rect'], [0, 0, *image.size])
        report = Report()
        validate_export_contract(project, yaml.safe_load(contract.read_text()), 'shop-ui', report)
        self.assertEqual(report.errors, [])
        original_output = paths[0].read_bytes()
        layout['pages'][0]['nodes'][1]['bbox'][0] += 1
        (project / 'layout.json').write_text(json.dumps({**layout, 'confirmation': stamp}))
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            export_manifests(project, atlas_contract, contract, force=True)
        self.assertEqual(paths[0].read_bytes(), original_output)



if __name__ == "__main__":
    unittest.main()
