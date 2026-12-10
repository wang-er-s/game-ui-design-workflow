import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
_SKIP_REASON = None
RUN = None
try:
    SPEC = importlib.util.spec_from_file_location('multi_page', ROOT/'experiments/multi-page-transparent/run.py')
    RUN = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(RUN)
except ModuleNotFoundError as exc:
    _SKIP_REASON = f"optional experiment dependency unavailable: {exc}"


@unittest.skipIf(_SKIP_REASON is not None, _SKIP_REASON or "")
class MultiPageTransparentTests(unittest.TestCase):
    def test_text_only_difference_is_excluded_but_graphics_difference_counts(self):
        source = Image.new('RGB', (60, 60), 'white')
        rendered = source.copy()
        rendered.paste('black', (20, 20, 30, 30))
        excluded = RUN.rectangles(source.size, [[20, 20, 10, 10]])
        graphics = Image.new('L', source.size, 255)
        result = RUN.metrics(source, rendered, excluded, graphics)
        self.assertEqual(result['graphics_mae'], 0)
        self.assertEqual(result['text_excluded_pixels'], 100)
        self.assertEqual(result['graphics_pixels'], 3500)
        rendered.putpixel((0, 0), (0, 0, 0))
        result = RUN.metrics(source, rendered, excluded, graphics)
        self.assertAlmostEqual(result['graphics_mae'], 255/3500)

    def test_graphics_metric_cannot_be_diluted_by_unchanged_background(self):
        source = Image.new('RGB', (100, 100), 'white')
        rendered = source.copy()
        rendered.paste('black', (20, 20, 30, 30))
        roi = RUN.rectangles(source.size, [[20, 20, 10, 10]])
        result = RUN.metrics(source, rendered, Image.new('L', source.size), roi)
        self.assertEqual(result['graphics_mae'], 255)
        self.assertEqual(result['graphics_mae_percent'], 100)
        self.assertEqual(result['graphics_pixels'], 100)
        self.assertAlmostEqual(result['full_frame_excluding_text_mae'], 2.55)

    def test_no_graphics_pixels_is_an_error(self):
        source = Image.new('RGB', (10, 10))
        with self.assertRaises(ValueError):
            RUN.metrics(source, source, Image.new('L', source.size, 255), Image.new('L', source.size, 255))

    def test_three_pages_have_only_graphic_assets_and_valid_rectangles(self):
        screens = json.loads((ROOT/'experiments/multi-page-transparent/screens.json').read_text())
        RUN.validate(screens)
        self.assertEqual([screen['id'] for screen in screens], ['endless', 'settings', 'failure'])
        self.assertEqual(sum(len(screen['layers']) for screen in screens), 45)
        self.assertEqual(sum(len(screen['texts']) for screen in screens), 20)
        screens[0]['layers'][0]['body'] = [1000, 100, 200, 100]
        with self.assertRaises(ValueError):
            RUN.validate(screens)

    def test_progress_has_real_alpha_without_padding_in_body(self):
        sprite, offset = RUN.progress_sprite(200, 30)
        self.assertEqual(sprite.mode, 'RGBA')
        self.assertEqual(sprite.size, (208, 38))
        self.assertEqual(offset, [-4, -4])
        alpha = np.asarray(sprite.getchannel('A'))
        self.assertEqual(int(alpha[0, 0]), 0)
        self.assertEqual(int(alpha[19, 104]), 255)
        body = sprite.getchannel('A').point(lambda value: 255 if value >= 200 else 0).getbbox()
        self.assertLessEqual(abs((body[2]-body[0])-200), 1)
        self.assertLessEqual(abs((body[3]-body[1])-30), 1)

    def test_failed_native_output_requires_verified_original_only_retry(self):
        with TemporaryDirectory() as temp:
            run, retry = Path(temp)/'run', Path(temp)/'retry'
            for base in [run, retry]:
                for folder in ['inputs/failure', 'raw/failure', 'review']:
                    (base/folder).mkdir(parents=True)
            original = run/'inputs/failure/source.png'
            Image.new('RGB', (8, 8), 'blue').save(original)
            raw = run/'raw/failure/gear.png'
            replacement = retry/'raw/failure/gear.png'
            Image.new('RGB', (8, 8), 'gray').save(raw)
            Image.new('RGBA', (8, 8), (255, 255, 255, 0)).save(replacement)
            RUN.save_json(run/'inputs/requests.json', [{'name':'failure/gear'}])
            RUN.save_json(run/'generation-report.json', [{'name':'failure/gear','exit_code':1}])
            with self.assertRaisesRegex(ValueError, 'Unreviewed API validation failure'):
                RUN.generation_sources(run)
            approval = {'name':'failure/gear','sha256':RUN.sha(raw),'retry_run':str(retry),
                        'replacement_sha256':RUN.sha(replacement)}
            RUN.save_json(run/'review/accepted-generation-exceptions.json', [approval])
            RUN.save_json(retry/'generation-report.json', [{'name':'failure/gear','exit_code':0}])
            RUN.save_json(retry/'environment.json', {'source_sha256':RUN.sha(original)})
            paths, recovered = RUN.generation_sources(run)
            self.assertEqual(paths['failure/gear'], replacement)
            self.assertEqual(recovered, ['failure/gear'])
            self.assertEqual(RUN.sha(raw), approval['sha256'])
            RUN.save_json(retry/'environment.json', {'source_sha256':'different-original'})
            with self.assertRaisesRegex(ValueError, 'Replacement provenance mismatch'):
                RUN.generation_sources(run)
            RUN.save_json(run/'generation-report.json', [])
            with self.assertRaisesRegex(ValueError, 'Incomplete or duplicate generation report'):
                RUN.generation_sources(run)



if __name__ == '__main__':
    unittest.main()
