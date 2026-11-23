"""Pre-review reuse changes drafts, never user files or distinct component states."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from prepare_sprite_reuse import prepare_reuse  # type: ignore[import-not-found] # noqa: E402
from split_sprite_sheet import SplitSettings, split_sprite_sheet  # type: ignore[import-not-found] # noqa: E402


class PrepareSpriteReuseTests(unittest.TestCase):
    def fixture(self):
        pattern = Image.new('RGBA', (20, 12), (220, 170, 60, 255))
        draw = ImageDraw.Draw(pattern)
        draw.rectangle((1, 1, 18, 10), outline=(100, 50, 20, 255))
        draw.rectangle((6, 3, 10, 8), fill=(30, 120, 230, 255))
        image = Image.new('RGBA', (120, 60), (15, 22, 31, 255))
        image.paste(pattern, (5, 5))
        image.paste(pattern, (40, 5))
        data = {'image_size': [120, 60], 'notes': 'draft', 'regions': [
            {'region_id': 'first', 'bbox': [5, 5, 20, 12], 'name': '底板'},
            {'region_id': 'second', 'bbox': [40, 5, 20, 12], 'name': '右侧空位'},
        ]}
        return image, data, pattern

    def test_exact_crops_become_reuse_before_review_without_deleting_slots(self):
        image, data, _ = self.fixture()
        before = copy.deepcopy(data)
        pixels = image.tobytes()
        output, report = prepare_reuse(image, data)
        self.assertEqual(data, before)
        self.assertEqual(image.tobytes(), pixels)
        self.assertEqual(len(output['regions']), 2)
        self.assertEqual(output['regions'][0]['role'], 'export')
        self.assertEqual(output['regions'][1]['role'], 'exclude')
        self.assertEqual(output['regions'][1]['asset_ref'], 'first')
        self.assertEqual(output['regions'][1]['bbox'], [40, 5, 20, 12])
        self.assertEqual(output['regions'][1]['name'], '右侧空位')
        self.assertEqual(report['export_count_before'], 2)
        self.assertEqual(report['export_count_after'], 1)
        self.assertEqual(report['reused_regions'][0]['match'], 'exact_content')
        # A later confirmed cut exports one asset and retains both layout instances.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'page.png'
            image.save(source)
            manifest = split_sprite_sheet(source, root / 'items', root / 'pack.zip',
                                          SplitSettings(mode='alpha'), regions=output)
            self.assertEqual(manifest['item_count'], 1)
            self.assertEqual(manifest['placements'][1]['asset_ref'], 'first')
            self.assertEqual(manifest['placements'][1]['layout']['alignment'], 'bottom-center')

    def test_state_and_explicit_identity_conflicts_are_not_auto_reused(self):
        for key, first, second in (('state', 'normal', 'disabled'),
                                   ('state', 'normal', None),
                                   ('component_id', 'buy', 'close'),
                                   ('category', 'button', 'panel')):
            with self.subTest(key=key, second=second):
                image, data, _ = self.fixture()
                data['regions'][0][key] = first
                if second is not None:
                    data['regions'][1][key] = second
                output, report = prepare_reuse(image, data)
                self.assertEqual(output['regions'][1]['role'], 'export')
                self.assertEqual(report['reused_regions'], [])
                self.assertIn(key, report['protected_matches'][0]['fields'])

    def test_near_pixels_only_create_a_review_candidate(self):
        image, data, _ = self.fixture()
        image.putpixel((46, 8), (31, 121, 231, 255))
        output, report = prepare_reuse(image, data)
        self.assertEqual(output['regions'][1]['role'], 'export')
        self.assertEqual(report['reused_regions'], [])
        self.assertTrue(report['similar_candidates'][0]['requires_review'])

    def test_transparent_margins_and_invisible_rgb_do_not_prevent_exact_reuse(self):
        _, _, pattern = self.fixture()
        pattern.putpixel((2, 2), (10, 20, 30, 0))
        image = Image.new('RGBA', (90, 30))
        image.paste(pattern, (5, 5))
        image.paste(pattern, (50, 5))
        image.putpixel((52, 7), (240, 120, 60, 0))
        data = {'image_size': [90, 30], 'regions': [
            {'region_id': 'first', 'bbox': [0, 0, 30, 22]},
            {'region_id': 'second', 'bbox': [48, 3, 25, 17]},
        ]}
        output, report = prepare_reuse(image, data)
        self.assertEqual(output['regions'][1]['asset_ref'], 'first')
        self.assertEqual(output['regions'][1]['bbox'], [48, 3, 25, 17])
        self.assertEqual(report['reused_regions'][0]['content_size'], [20, 12])

    def test_overlapping_and_uniform_crops_are_retained(self):
        image = Image.new('RGBA', (40, 12), 'white')
        for x in range(0, 40, 2):
            ImageDraw.Draw(image).line((x, 0, x, 11), fill='black')
        data = {'image_size': [40, 12], 'regions': [
            {'region_id': 'first', 'bbox': [0, 0, 20, 12]},
            {'region_id': 'second', 'bbox': [10, 0, 20, 12]},
        ]}
        output, report = prepare_reuse(image, data)
        self.assertEqual(report['reused_regions'], [])
        self.assertTrue(all(r['role'] == 'export' for r in output['regions']))
        _, report = prepare_reuse(Image.new('RGBA', (40, 12), 'white'), data)
        self.assertEqual(len(report['skipped_regions']), 2)

    def test_existing_reuse_links_follow_a_deduplicated_export(self):
        image, data, _ = self.fixture()
        data['regions'].append({'region_id': 'third', 'role': 'exclude',
                                'asset_ref': 'second', 'bbox': [75, 5, 20, 12]})
        output, report = prepare_reuse(image, data)
        self.assertEqual(output['regions'][2]['asset_ref'], 'first')
        self.assertEqual(report['reused_regions'][0]['retargeted_region_ids'], ['third'])
        # A second pass is stable: only the first export remains eligible.
        again, report = prepare_reuse(image, output)
        self.assertEqual(again, output)
        self.assertEqual(report['reused_regions'], [])

    def test_cli_writes_new_draft_and_report_without_overwriting_inputs(self):
        image, data, _ = self.fixture()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, draft, output, report = (root / name for name in ('page.png', 'draft.json', 'reuse.json', 'audit.json'))
            image.save(source)
            draft.write_text(json.dumps(data))
            original = (source.read_bytes(), draft.read_bytes())
            command = [sys.executable, str(ROOT / 'scripts/prepare_sprite_reuse.py'),
                       str(source), str(draft), '--output', str(output), '--report', str(report)]
            result = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(output.read_text())['regions'][1]['asset_ref'], 'first')
            self.assertIn('source_sha256', json.loads(report.read_text()))
            self.assertEqual((source.read_bytes(), draft.read_bytes()), original)
            saved = output.read_bytes()
            result = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(output.read_bytes(), saved)
            command[command.index('--output') + 1] = str(draft)
            result = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertEqual((source.read_bytes(), draft.read_bytes()), original)


if __name__ == '__main__':
    unittest.main()
