from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from reconstruction_review import (  # noqa: E402
    boundary_matched_composite, locked_composite, register_asset, review_images, save_review,
 )


class ReconstructionReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = Image.new('RGBA', (32, 24), (25, 40, 90, 255))
        self.generated = Image.new('RGBA', self.source.size, (150, 60, 10, 255))
        self.mask = Image.new('RGBA', self.source.size, (0, 0, 0, 255))
        ImageDraw.Draw(self.mask).rectangle((10, 8, 15, 11), fill=(0, 0, 0, 0))

    def test_rgb_difference_is_detected_even_when_alpha_is_unchanged(self) -> None:
        report = review_images(self.source, self.generated, self.mask)
        self.assertEqual(report['metrics']['changed_pixels'], 32 * 24)
        self.assertEqual(report['metrics']['protected_changed_pixels'], 32 * 24 - 24)
        self.assertEqual(report['release_status'], 'blocked')

    def test_locked_edit_preserves_every_protected_pixel(self) -> None:
        result = locked_composite(self.source, self.generated, self.mask)
        report = review_images(self.source, result, self.mask)
        self.assertEqual(report['metrics']['changed_pixels'], 24)
        self.assertEqual(report['metrics']['protected_changed_pixels'], 0)
        self.assertEqual(report['automatic_status'], 'passed')
        self.assertEqual(report['visual_status'], 'pending')
        self.assertEqual(report['release_status'], 'pending-visual-review')
        self.assertEqual(result.getpixel((10, 8)), self.generated.getpixel((10, 8)))
        self.assertEqual(result.getpixel((9, 8)), self.source.getpixel((9, 8)))

    def test_unchanged_picture_does_not_approve_visual_quality(self) -> None:
        report = review_images(self.source, self.source)
        self.assertEqual(report['metrics']['changed_pixels'], 0)
        self.assertEqual(report['release_status'], 'pending-visual-review')

    def test_alpha_only_difference_is_detected(self) -> None:
        candidate = self.source.copy()
        candidate.putpixel((0, 0), (25, 40, 90, 0))
        self.assertEqual(review_images(self.source, candidate)['metrics']['changed_pixels'], 1)

    def test_size_mismatch_is_never_resized(self) -> None:
        candidate = self.generated.resize((31, 24))
        with self.assertRaises(ValueError):
            locked_composite(self.source, candidate, self.mask)
        with self.assertRaises(ValueError):
            review_images(self.source, candidate)

    def test_ambiguous_or_unrestricted_masks_are_rejected(self) -> None:
        masks = [Image.new('RGB', self.source.size),
                 Image.new('RGBA', (1, 1)),
                 Image.new('RGBA', self.source.size, (0, 0, 0, 128)),
                 Image.new('RGBA', self.source.size, (0, 0, 0, 0)),
                 Image.new('RGBA', self.source.size, (0, 0, 0, 255))]
        for mask in masks:
            with self.subTest(mode=mask.mode, size=mask.size, pixel=mask.getpixel((0, 0))):
                with self.assertRaises(ValueError):
                    locked_composite(self.source, self.generated, mask)

    def test_body_registration_ignores_asymmetric_padding(self) -> None:
        image = Image.new('RGBA', (100, 90))
        ImageDraw.Draw(image).rectangle((30, 10, 69, 69), fill='white')
        fitted, origin, geometry = register_asset(image, [100, 200, 20, 30], [30, 10, 40, 60], 'icon')
        self.assertEqual(fitted.size, (50, 45))
        self.assertEqual(origin, (85, 195))
        self.assertEqual(geometry['rendered_body'], [100, 200, 20, 30])
        self.assertTrue(review_images(self.source, self.source, geometry=[geometry])['geometry'][0]['passed'])

    def test_wrong_aspect_ratio_is_blocked_instead_of_stretched(self) -> None:
        image = Image.new('RGBA', (100, 50), 'white')
        fitted, _, geometry = register_asset(image, [0, 0, 100, 100], [0, 0, 100, 50], 'panel')
        self.assertEqual(fitted.size, (100, 50))
        report = review_images(self.source, self.source, geometry=[geometry])
        self.assertFalse(report['geometry'][0]['passed'])
        self.assertEqual(report['release_status'], 'blocked')

    def test_invalid_registration_geometry(self) -> None:
        for value in ([0, 0, 0, 4], [0, 0, float('nan'), 4], [0, 0, True, 4], [0, 0, 4]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                register_asset(self.source, value, [0, 0, 4, 4], 'icon')
        with self.assertRaises(ValueError):
            register_asset(self.source, [0, 0, 4, 4], [30, 0, 4, 4], 'icon')

    def test_geometry_requires_unique_ids_and_actual_measurements(self) -> None:
        record = {'id': 'icon', 'source_body': [0, 0, 4, 4], 'rendered_body': [0, 0, 4, 4]}
        for records in ({}, [record, record], [{'id': 'icon'}]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                review_images(self.source, self.source, geometry=records)

    def test_evidence_is_hashed_and_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.source.save(root / 'source.png')
            self.source.save(root / 'candidate.png')
            output = root / 'review'
            report = save_review(root / 'source.png', root / 'candidate.png', output)
            self.assertEqual(len(report['inputs']['source']['sha256']), 64)
            saved = (output / 'report.json').read_bytes()
            self.assertEqual(json.loads(saved)['release_status'], 'pending-visual-review')
            self.assertTrue((output / 'difference-x4.png').is_file())
            with self.assertRaises(FileExistsError):
                save_review(root / 'source.png', root / 'candidate.png', output)
            self.assertEqual((output / 'report.json').read_bytes(), saved)

    def test_boundary_matching_removes_color_bias_without_restoring_text(self) -> None:
        clean = Image.new('RGBA', self.source.size)
        generated = clean.copy()
        for y in range(clean.height):
            for x in range(clean.width):
                clean.putpixel((x, y), (30 + x * 2, 40 + y * 3, 80, 255))
                generated.putpixel((x, y), (45 + x * 2, 60 + y * 3, 105, 255))
        source = clean.copy()
        source.putpixel((12, 9), (255, 255, 255, 255))
        result = boundary_matched_composite(source, generated, self.mask)
        self.assertEqual(result.tobytes(), clean.tobytes())
        self.assertEqual(review_images(source, result, self.mask)['metrics']['protected_changed_pixels'], 0)

    def test_boundary_matching_retains_every_boundary_and_protected_pixel(self) -> None:
        result = boundary_matched_composite(self.source, self.generated, self.mask)
        for y in range(8, 12):
            for x in range(10, 16):
                if x in (10, 15) or y in (8, 11):
                    self.assertEqual(result.getpixel((x, y)), self.source.getpixel((x, y)))
        self.assertEqual(review_images(self.source, result, self.mask)['metrics']['protected_changed_pixels'], 0)

    def test_boundary_matching_rejects_irregular_regions_and_transparency(self) -> None:
        irregular = self.mask.copy()
        irregular.putpixel((12, 9), (0, 0, 0, 255))
        with self.assertRaisesRegex(ValueError, 'solid rectangular'):
            boundary_matched_composite(self.source, self.generated, irregular)
        transparent = self.generated.copy()
        transparent.putpixel((0, 0), (0, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, 'opaque'):
            boundary_matched_composite(self.source, transparent, self.mask)

    def test_boundary_noise_does_not_turn_into_interior_stripes(self) -> None:
        source = Image.new('RGBA', (32, 24), (50, 80, 100, 255))
        generated = Image.new('RGBA', source.size, (80, 110, 130, 255))
        mask = Image.new('RGBA', source.size, (0, 0, 0, 255))
        ImageDraw.Draw(mask).rectangle((8, 4, 23, 19), fill=(0, 0, 0, 0))
        for x in range(8, 24):
            noise = 10 if x % 2 else -10
            generated.putpixel((x, 4), (80 + noise, 110 + noise, 130 + noise, 255))
        result = boundary_matched_composite(source, generated, mask)
        row = [result.getpixel((x, 12))[0] for x in range(11, 21)]
        self.assertLessEqual(max(row) - min(row), 1)
        self.assertEqual(review_images(source, result, mask)['metrics']['protected_changed_pixels'], 0)


if __name__ == '__main__':
    unittest.main()