from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path

from PIL import Image, ImageDraw
import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import split_sprite_sheet as splitter_module  # type: ignore[import-not-found]  # noqa: E402
from split_sprite_sheet import SplitSettings, split_sprite_sheet  # type: ignore[import-not-found]  # noqa: E402


class SpriteSheetSplitterTests(unittest.TestCase):
    def test_splits_transparent_sheet_and_builds_zip(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "transparent.png"
            image = Image.new("RGBA", (120, 70), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            draw.rectangle((8, 10, 35, 42), fill=(220, 50, 40, 255))
            draw.ellipse((72, 14, 105, 47), fill=(40, 120, 230, 220))
            image.save(source)

            manifest = split_sprite_sheet(
                source,
                root / "items",
                root / "pack.zip",
                SplitSettings(prefix="ui", min_area=20, padding=3),
            )

            self.assertEqual(manifest["detected_mode"], "alpha")
            self.assertEqual(manifest["item_count"], 2)
            self.assertTrue((root / "items" / "ui_001.png").is_file())
            self.assertTrue((root / "items" / "ui_002.png").is_file())
            with zipfile.ZipFile(root / "pack.zip") as archive:
                self.assertEqual(
                    sorted(archive.namelist()),
                    [
                        "items/ui_001.png",
                        "items/ui_002.png",
                        "sprite-manifest.yaml",
                    ],
                )
                package_manifest = yaml.safe_load(archive.read("sprite-manifest.yaml"))
                package_item = package_manifest["items"][0]
                self.assertEqual(package_item["path"], "items/ui_001.png")
                self.assertEqual(
                    package_item["sha256"],
                    hashlib.sha256(archive.read(package_item["path"])).hexdigest(),
                )

    def test_final_crop_trims_alpha_and_scales_short_side(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            image = Image.new("RGBA", (100, 80), (0, 0, 0, 0))
            ImageDraw.Draw(image).rectangle((10, 15, 89, 34), fill=(200, 100, 20, 128))
            image.save(source)
            manifest = split_sprite_sheet(
                source, root / "items", root / "pack.zip", SplitSettings(mode="alpha"),
                regions={"image_size": [100, 80], "regions": [{"bbox": [0, 0, 100, 80]}]},
                semantic_items=[{"semantic_name": "button_disabled", "state": "disabled",
                                 "target_size": [90, 30]}],
            )
            item = manifest["items"][0]
            self.assertEqual(item["bbox"], [0, 0, 100, 80])
            self.assertEqual(item["trim_offset"], [10, 15])
            self.assertEqual(item["trimmed_size"], [80, 20])
            self.assertEqual(item["dimensions"], [128, 38])
            self.assertEqual(item["padding"], 4)
            self.assertEqual(item["resize_scale"], 1.5)
            self.assertEqual(item["state"], "disabled")
            with Image.open(root / "items" / "button_disabled.png") as output:
                self.assertEqual(output.size, (128, 38))
                self.assertEqual(output.getchannel("A").getbbox(), (4, 4, 124, 34))
                self.assertEqual(output.crop((4, 4, 124, 34)).getchannel("A").getextrema(), (128, 128))

    def test_trim_without_resize_preserves_faint_edges(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            image = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
            ImageDraw.Draw(image).rectangle((4, 3, 9, 14), fill=(255, 255, 255, 1))
            image.save(source)
            manifest = split_sprite_sheet(
                source, root / "items", root / "pack.zip",
                SplitSettings(mode="alpha", trim_transparent=True),
                regions={"image_size": [20, 20], "regions": [{"bbox": [0, 0, 20, 20]}]},
            )
            item = manifest["items"][0]
            self.assertEqual(item["dimensions"], [14, 20])
            self.assertEqual(item["trim_offset"], [4, 3])
            self.assertEqual(item["padding"], 4)
            with Image.open(root / "items" / item["path"]) as output:
                self.assertEqual(output.getchannel("A").getbbox(), (4, 4, 10, 16))
                self.assertEqual(output.getpixel((4, 4)), (255, 255, 255, 1))

    def test_trim_padding_preserves_interior_and_is_repeatable(self) -> None:
        image = Image.new("RGBA", (10, 9), (200, 100, 50, 0))
        image.putpixel((7, 1), (200, 100, 50, 1))
        image.putpixel((0, 8), (20, 30, 40, 255))
        for padding in (0, 2, 4):
            with self.subTest(padding=padding):
                output, metadata = splitter_module.finish_crop(image, trim=True, padding=padding)
                size = 8 + padding * 2
                self.assertEqual(output.size, (size, size))
                self.assertEqual(metadata["trim_offset"], [0, 1])
                self.assertEqual(metadata["trimmed_size"], [8, 8])
                self.assertEqual(metadata["padding"], padding)
                self.assertEqual(
                    output.crop((padding, padding, padding + 8, padding + 8)).tobytes(),
                    image.crop((0, 1, 8, 9)).tobytes(),
                )
                repeated, _ = splitter_module.finish_crop(output, trim=True, padding=padding)
                self.assertEqual(repeated.size, output.size)
                self.assertEqual(repeated.tobytes(), output.tobytes())

    def test_trim_rejects_empty_images_and_invalid_padding(self) -> None:
        image = Image.new("RGBA", (12, 12))
        with self.assertRaisesRegex(ValueError, "no visible pixels"):
            splitter_module.finish_crop(image, trim=True)
        for padding in (-1, 1.5, True):
            with self.subTest(padding=padding), self.assertRaisesRegex(ValueError, "padding"):
                splitter_module.finish_crop(image, trim=True, padding=padding)

    def test_trim_uses_configured_padding_and_rejects_existing_slice_margins(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            image = Image.new("RGBA", (12, 12))
            ImageDraw.Draw(image).rectangle((3, 2, 8, 9), fill=(20, 30, 40, 255))
            image.save(source)
            regions = {"image_size": [12, 12], "regions": [{"bbox": [0, 0, 12, 12]}]}
            settings = SplitSettings(mode="alpha", trim_transparent=True, padding=2)
            manifest = split_sprite_sheet(source, root / "items", root / "pack.zip",
                                          settings, regions=regions)
            self.assertEqual(manifest["items"][0]["dimensions"], [10, 12])
            self.assertEqual(manifest["items"][0]["padding"], 2)
            before = (root / "pack.zip").read_bytes()
            with self.assertRaisesRegex(ValueError, "re-reviewed 9-slice margins"):
                split_sprite_sheet(
                    source, root / "items", root / "pack.zip", settings, force=True, regions=regions,
                    semantic_items=[{"slice": {"type": "9-slice", "margins": [1, 1, 1, 1]}}],
                )
            self.assertEqual((root / "pack.zip").read_bytes(), before)

    def test_reviewed_nested_boxes_cut_inside_first_and_leave_hole(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            image = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            draw.rectangle((5, 5, 34, 34), fill=(20, 40, 200, 255))
            draw.rectangle((10, 10, 19, 19), fill=(240, 20, 20, 255))
            image.save(source)
            regions = {"image_size": [40, 40], "regions": [
                {"bbox": [5, 5, 30, 30]}, {"bbox": [10, 10, 10, 10]}]}
            manifest = split_sprite_sheet(source, root / "items", root / "pack.zip",
                                          SplitSettings(), regions=regions)
            self.assertEqual([item["bbox"] for item in manifest["items"]],
                             [[10, 10, 10, 10], [5, 5, 30, 30]])
            inner = Image.open(root / "items" / "element_001.png").convert("RGBA")
            outer = Image.open(root / "items" / "element_002.png").convert("RGBA")
            self.assertEqual(inner.getpixel((0, 0)), (240, 20, 20, 255))
            self.assertEqual(outer.getchannel("A").getpixel((5, 5)), 0)
            self.assertEqual(outer.getpixel((0, 0)), (20, 40, 200, 255))

    def test_text_boxes_preserve_pixels_and_do_not_become_assets(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = Image.new('RGBA', (20, 12), (16, 32, 64, 255))
            ImageDraw.Draw(image).rectangle((2, 2, 4, 6), fill='white')
            source = root / 'panel.png'
            image.save(source)
            panel = {'region_id': 'panel', 'role': 'export', 'bbox': [0, 0, 20, 12]}
            marks = [{'region_id': 'title', 'role': 'text-keep', 'bbox': panel['bbox']},
                     {'region_id': 'label', 'role': 'text-remove', 'bbox': [2, 2, 3, 5]}]
            result = split_sprite_sheet(source, root / 'items', root / 'pack.zip', SplitSettings(mode='alpha'),
                                        regions={'image_size': [20, 12], 'regions': [panel, *marks]})
            self.assertEqual(result['text_regions'], marks)
            self.assertEqual([p['region_id'] for p in result['placements']], ['panel'])
            self.assertEqual(len(result['items']), 1)
            with Image.open(root / 'items' / result['items'][0]['path']) as crop:
                self.assertEqual(crop.convert('RGBA').tobytes(), image.tobytes())

    def test_rejects_regions_outside_the_image(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            Image.new("RGBA", (20, 20)).save(source)
            with self.assertRaises(ValueError):
                split_sprite_sheet(source, root / "items", root / "pack.zip",
                                   SplitSettings(), regions={"image_size": [20, 20],
                                                             "regions": [{"bbox": [19, 19, 2, 2]}]})
            self.assertFalse((root / "items").exists())

    def test_removes_solid_background_from_items(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "solid.png"
            image = Image.new("RGB", (100, 60), (248, 248, 248))
            draw = ImageDraw.Draw(image)
            draw.rectangle((10, 12, 32, 38), fill=(15, 80, 160))
            draw.rectangle((65, 8, 88, 34), fill=(180, 70, 30))
            image.save(source)

            manifest = split_sprite_sheet(
                source,
                root / "items",
                root / "pack.zip",
                SplitSettings(prefix="icon", min_area=20, padding=2),
            )

            self.assertEqual(manifest["detected_mode"], "background")
            self.assertEqual(manifest["sampled_background"], [248, 248, 248])
            self.assertEqual(manifest["item_count"], 2)
            output = Image.open(root / "items" / "icon_001.png").convert("RGBA")
            self.assertEqual(output.getchannel("A").getextrema(), (0, 255))

    def test_filters_small_noise(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "noise.png"
            image = Image.new("RGBA", (80, 50), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            draw.rectangle((10, 10, 35, 35), fill=(255, 255, 255, 255))
            draw.point((70, 45), fill=(255, 255, 255, 255))
            image.save(source)

            manifest = split_sprite_sheet(
                source,
                root / "items",
                root / "pack.zip",
                SplitSettings(min_area=20, connect_gap=0),
            )

            self.assertEqual(manifest["item_count"], 1)

    def test_refuses_to_overwrite_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            image = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
            ImageDraw.Draw(image).rectangle(
                (10, 10, 30, 30), fill=(255, 255, 255, 255)
            )
            image.save(source)
            output = root / "items"
            package = root / "pack.zip"
            split_sprite_sheet(source, output, package, SplitSettings())

            with self.assertRaises(FileExistsError):
                split_sprite_sheet(source, output, package, SplitSettings())

    def test_failed_forced_split_preserves_previous_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            image = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
            ImageDraw.Draw(image).rectangle((10, 10, 30, 30), fill=(255, 255, 255, 255))
            image.save(source)
            output = root / "items"
            output.mkdir()
            sentinel = output / "keep.txt"
            sentinel.write_text("old output")
            package = root / "pack.zip"
            package.write_bytes(b"old package")

            with self.assertRaisesRegex(ValueError, "semantic_name"):
                split_sprite_sheet(
                    source, output, package, SplitSettings(), force=True,
                    semantic_items=[{"semantic_name": "Not Valid"}],
                )

            self.assertEqual(sentinel.read_text(), "old output")
            self.assertEqual(package.read_bytes(), b"old package")

    def test_commit_failure_restores_both_previous_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            image = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
            ImageDraw.Draw(image).rectangle((10, 10, 30, 30), fill=(255, 255, 255, 255))
            image.save(source)
            output = root / "items"
            output.mkdir()
            sentinel = output / "keep.txt"
            sentinel.write_text("old output")
            package = root / "pack.zip"
            package.write_bytes(b"old package")
            real_replace = splitter_module.os.replace

            def fail_new_zip(source_path: str | Path, destination: str | Path) -> None:
                if Path(destination) == package and Path(source_path).name.startswith(".pack.zip.stage-"):
                    raise OSError("injected ZIP commit failure")
                real_replace(source_path, destination)

            with patch.object(splitter_module.os, "replace", side_effect=fail_new_zip):
                with self.assertRaisesRegex(OSError, "injected ZIP commit failure"):
                    split_sprite_sheet(source, output, package, SplitSettings(), force=True)

            self.assertEqual(sentinel.read_text(), "old output")
            self.assertEqual(package.read_bytes(), b"old package")
    def test_zip_directory_is_never_removed_and_interrupted_commit_rolls_back(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            image = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
            ImageDraw.Draw(image).rectangle((3, 3, 16, 16), fill=(255, 0, 0, 255))
            image.save(source)
            package_dir = root / "pack.zip"
            package_dir.mkdir()
            marker = package_dir / "keep.txt"
            marker.write_text("keep")
            with self.assertRaises(IsADirectoryError):
                split_sprite_sheet(source, root / "items", package_dir, SplitSettings(), force=True)
            self.assertEqual(marker.read_text(), "keep")

            output = root / "items"
            output.mkdir()
            sentinel = output / "keep.txt"
            sentinel.write_text("old output")
            package_dir.rename(root / "old-package-dir")
            package = root / "pack.zip"
            package.write_bytes(b"old package")
            real_replace = splitter_module.os.replace

            def interrupt_new_zip(source_path: str | Path, destination: str | Path) -> None:
                if Path(destination) == package and Path(source_path).name.startswith(".pack.zip.stage-"):
                    raise KeyboardInterrupt
                real_replace(source_path, destination)

            with patch.object(splitter_module.os, "replace", side_effect=interrupt_new_zip):
                with self.assertRaises(KeyboardInterrupt):
                    split_sprite_sheet(source, output, package, SplitSettings(), force=True)
            self.assertEqual(sentinel.read_text(), "old output")
            self.assertEqual(package.read_bytes(), b"old package")

    def test_output_and_package_paths_cannot_overlap(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            Image.new("RGBA", (20, 20), "red").save(source)
            with self.assertRaisesRegex(ValueError, "separate, non-nested paths"):
                split_sprite_sheet(source, root / "items", root / "items" / "pack.zip", SplitSettings())
            with self.assertRaisesRegex(ValueError, "separate, non-nested paths"):
                split_sprite_sheet(source, root / "items" / "nested", root / "items", SplitSettings())

    def test_applies_semantic_mapping_to_filenames_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sheet.png"
            image = Image.new("RGBA", (100, 50), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            draw.rectangle((5, 8, 35, 38), fill=(255, 255, 255, 255))
            draw.rectangle((60, 8, 90, 38), fill=(255, 255, 255, 255))
            image.save(source)
            mapping = [
                {
                    "semantic_name": "shop_button_normal",
                    "component_id": "shop_button",
                    "category": "button",
                    "state": "normal",
                    "slice": {
                        "type": "9-slice",
                        "margins": [5, 5, 5, 5],
                    },
                },
                {
                    "semantic_name": "shop_button_pressed",
                    "component_id": "shop_button",
                    "category": "button",
                    "state": "pressed",
                    "slice": {
                        "type": "9-slice",
                        "margins": [5, 5, 5, 5],
                    },
                },
            ]

            manifest = split_sprite_sheet(
                source,
                root / "items",
                root / "pack.zip",
                SplitSettings(min_area=20),
                semantic_items=mapping,
            )

            self.assertTrue((root / "items/shop_button_normal.png").is_file())
            self.assertEqual(
                manifest["items"][1]["semantic_name"],
                "shop_button_pressed",
            )

    def test_popup_detection_ignores_background_and_keeps_original_coordinates(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, draft = root / 'page.png', root / 'draft.json'
            image = Image.new('RGBA', (100, 80))
            draw = ImageDraw.Draw(image)
            draw.rectangle((5, 5, 24, 24), fill='red')
            draw.rectangle((45, 25, 64, 44), fill='blue')
            image.save(source)
            with patch.object(sys, 'argv', ['split_sprite_sheet.py', str(source), '--review-output', str(draft),
                                          '--mode', 'alpha', '--connect-gap', '0', '--min-area', '1',
                                          '--padding', '2', '--popup-bbox', '40', '20', '40', '40']):
                self.assertEqual(splitter_module.main(), 0)
            data = json.loads(draft.read_text())
            self.assertEqual(data['image_size'], [100, 80])
            self.assertEqual(data['popup_bbox'], [40, 20, 40, 40])
            self.assertEqual([r['bbox'] for r in data['regions']], [[43, 23, 24, 24]])
            digest = splitter_module.regions_digest(data)
            data['popup_bbox'][0] = 39
            self.assertNotEqual(splitter_module.regions_digest(data), digest)

    def test_popup_rejects_background_regions_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'page.png'
            Image.new('RGBA', (100, 80), 'blue').save(source)
            for role in ('export', 'exclude', 'text-remove', 'text-keep'):
                with self.subTest(role=role), self.assertRaisesRegex(ValueError, '弹窗范围'):
                    split_sprite_sheet(source, root / 'items', root / 'pack.zip', SplitSettings(),
                                       regions={'image_size': [100, 80], 'popup_bbox': [40, 20, 40, 40],
                                                'regions': [{'bbox': [5, 5, 10, 10], 'role': role}]})
            self.assertFalse((root / 'items').exists())
            self.assertFalse((root / 'pack.zip').exists())


class ExclusionRegionTests(unittest.TestCase):
    def test_reuse_regions_cut_background_without_exporting_duplicate_assets(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'page.png'
            Image.new('RGBA', (100, 60), (20, 40, 80, 255)).save(source)
            regions = {'image_size': [100, 60], 'regions': [
                {'region_id': 'background', 'bbox': [0, 0, 100, 60]},
                {'region_id': 'bar_first', 'bbox': [5, 5, 20, 10], 'component_id': 'resource_bar', 'state': 'normal'},
                {'region_id': 'bar_second', 'bbox': [35, 5, 20, 10], 'role': 'exclude', 'asset_ref': 'bar_first'},
                {'region_id': 'bar_third', 'bbox': [65, 5, 20, 10], 'role': 'exclude', 'asset_ref': 'bar_first'},
                {'region_id': 'text', 'bbox': [5, 30, 15, 5], 'role': 'exclude'},
            ]}
            manifest = split_sprite_sheet(
                source, root / 'items', root / 'pack.zip', SplitSettings(mode='alpha'),
                regions=regions, semantic_items=[{'semantic_name': 'resource_bar'}, {'semantic_name': 'background'}],
            )
            self.assertEqual(manifest['item_count'], 2)
            self.assertEqual(manifest['items'][0]['source_region_id'], 'bar_first')
            self.assertEqual(manifest['items'][1]['nested_regions_removed'], 4)
            with Image.open(root / 'items' / 'background.png') as image:
                alpha = image.getchannel('A')
                for point in ((6, 6), (36, 6), (66, 6), (6, 31)):
                    self.assertEqual(alpha.getpixel(point), 0)
                self.assertEqual(alpha.getpixel((99, 59)), 255)
            placements = {p['region_id']: p for p in manifest['placements']}
            self.assertEqual(placements['bar_second']['bbox'], [35, 5, 20, 10])
            self.assertEqual(placements['bar_second']['sprite_id'], 'resource_bar')
            self.assertEqual(placements['bar_third']['component_id'], 'resource_bar')
            self.assertEqual(placements['bar_third']['state'], 'normal')
            self.assertIsNone(placements['text']['sprite_id'])
            self.assertNotIn('layout', placements['text'])
            self.assertNotIn('layout', placements['bar_first'])
            with zipfile.ZipFile(root / 'pack.zip') as archive:
                self.assertEqual(len([name for name in archive.namelist() if name.endswith('.png')]), 2)

    def test_reuse_layout_bottom_aligns_different_size_slots(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'page.png'
            Image.new('RGBA', (101, 80), (20, 40, 80, 255)).save(source)
            regions = {'image_size': [101, 80], 'regions': [
                {'region_id': 'bar', 'bbox': [2, 2, 20, 10]},
                {'region_id': 'small_slot', 'bbox': [35, 5, 11, 6],
                 'role': 'exclude', 'asset_ref': 'bar'},
                {'region_id': 'large_slot', 'bbox': [65, 20, 31, 30],
                 'role': 'exclude', 'asset_ref': 'bar'},
            ]}
            manifest = split_sprite_sheet(
                source, root / 'items', root / 'pack.zip', SplitSettings(mode='alpha'),
                regions=regions, semantic_items=[{'semantic_name': 'bar', 'target_size': [40, 20]}],
            )
            # The layout uses the slot bottom, independently of the exported PNG size.
            with Image.open(root / 'items' / 'bar.png') as asset:
                self.assertEqual(asset.size, (48, 28))
            placements = {p['region_id']: p for p in manifest['placements']}
            for region_id, anchor_position, expected_origin in (
                ('small_slot', [40.5, 11], [16.5, -17]),
                ('large_slot', [80.5, 50], [56.5, 22]),
            ):
                with self.subTest(region_id=region_id):
                    placement = placements[region_id]
                    self.assertEqual(placement['asset_ref'], 'bar')
                    self.assertEqual(placement['sprite_id'], 'bar')
                    layout = placement['layout']
                    self.assertEqual(layout['alignment'], 'bottom-center')
                    self.assertEqual(layout['anchor'], [0.5, 1.0])
                    self.assertEqual(layout['anchor_position'], anchor_position)
                    self.assertEqual(layout['size_policy'], 'use_final_asset_size')
                    # An independent layout consumer resolves the actual asset origin.
                    origin = [layout['anchor_position'][i] - layout['anchor'][i] * (48, 28)[i]
                              for i in range(2)]
                    self.assertEqual(origin, expected_origin)
            with zipfile.ZipFile(root / 'pack.zip') as archive:
                self.assertIn(b'bottom-center', archive.read('sprite-manifest.yaml'))


    def test_rejects_invalid_roles_and_dangling_links_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'page.png'
            Image.new('RGBA', (30, 20), 'red').save(source)
            cases = [
                [{'bbox': [0, 0, 10, 10], 'role': 'unknown'}],
                [{'bbox': [0, 0, 10, 10], 'role': 'exclude', 'asset_ref': 'missing'}],
                [{'bbox': [0, 0, 10, 10], 'role': 'export', 'asset_ref': 'missing'}],
                [{'bbox': [0, 0, 10, 10], 'region_id': 'same'},
                 {'bbox': [10, 0, 10, 10], 'region_id': 'same'}],
                [{'bbox': [0, 0, 10, 10], 'role': 'exclude', 'region_id': 'a', 'asset_ref': 'b'},
                 {'bbox': [10, 0, 10, 10], 'role': 'exclude', 'region_id': 'b'}],
            ]
            for records in cases:
                with self.subTest(records=records), self.assertRaises(ValueError):
                    split_sprite_sheet(source, root / 'items', root / 'pack.zip', SplitSettings(),
                                       regions={'image_size': [30, 20], 'regions': records})
                self.assertFalse((root / 'items').exists())
                self.assertFalse((root / 'pack.zip').exists())



if __name__ == "__main__":
    unittest.main()
