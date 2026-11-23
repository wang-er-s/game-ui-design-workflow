"""Exercise whole-page source preservation without calling an image provider."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('home_reconstruction', ROOT / 'experiments/home-reconstruction/run.py')
home = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(home)


class HomeReconstructionTests(unittest.TestCase):
    def test_shapes_are_binary_and_within_crop(self):
        layer = {'bbox': [2, 3, 9, 8], 'shapes': [[2, 3, 5, 5, 2], [7, 7, 4, 4, 1]]}
        mask = home.layer_mask((16, 16), layer)
        self.assertEqual(mask.getbbox(), (2, 3, 11, 11))
        self.assertEqual(set(mask.tobytes()), {0, 255})

    def test_invalid_shape_is_rejected(self):
        for layer in ({'bbox': [-1, 0, 4, 4]}, {'bbox': [0, 0, 20, 4]},
                      {'bbox': [0, 0, 4, 4], 'shapes': [[0, 0, 5, 4, 0]]},
                      {'bbox': [0, 0, 4, 4], 'radius': -1}):
            with self.subTest(layer=layer), self.assertRaises(ValueError):
                home.layer_mask((10, 10), layer)

    def test_real_annotation_recomposes_every_source_pixel(self):
        case = json.loads((home.HERE / 'case.json').read_text())
        path = ROOT / 'specs/bridge-tails-island-hop/assets/pages/home-concept-b-v1.png'
        if not path.is_file():
            self.skipTest('approved project screenshot is not included in this checkout')
        self.assertEqual(home.digest(path), case['source_sha256'])
        source = Image.open(path).convert('RGBA')
        union = Image.new('L', source.size)
        for layer in case['layers']:
            union = ImageChops.lighter(union, home.layer_mask(source.size, layer))
        self.assertGreater(union.histogram()[255], 100000)
        native = Image.new('RGBA', source.size)
        native.putalpha(ImageChops.invert(union))
        result = home.locked_composite(source, Image.new('RGBA', source.size, 'magenta'), native)
        for layer in case['layers']:
            x, y, w, h = layer['bbox']
            bounds = (x, y, x + w, y + h)
            sprite = source.crop(bounds)
            sprite.putalpha(home.layer_mask(source.size, layer).crop(bounds))
            result.alpha_composite(sprite, (x, y))
        self.assertEqual(home.review_images(source, result)['metrics']['changed_pixels'], 0)
        self.assertEqual(len(case['layers']), 12)
        self.assertEqual(case['layers'][-1]['id'], 'banner')

    def test_frozen_input_changes_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'input.txt'
            path.write_text('original')
            home.write_json(root / 'manifest.json', {'frozen_files': {'input.txt': home.digest(path)}})
            home.frozen(root, runtime=False)
            path.write_text('changed')
            with self.assertRaisesRegex(ValueError, 'frozen input changed'):
                home.frozen(root, runtime=False)

    def test_frozen_paths_cannot_escape_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            home.write_json(root / 'manifest.json', {'frozen_files': {'../outside': 'irrelevant'}})
            with self.assertRaisesRegex(ValueError, 'frozen input changed'):
                home.frozen(root, runtime=False)

    def test_background_matching_corrects_color_and_keeps_detail(self):
        source = Image.new('RGBA', (64, 64), (30, 80, 140, 255))
        generated = Image.new('RGBA', source.size, (45, 95, 155, 255))
        generated.putpixel((30, 30), (75, 125, 185, 255))
        layer = {'bbox': [10, 10, 40, 40], 'radius': 4}
        result = home.match_background(source, generated, [layer])
        self.assertEqual(result.getpixel((20, 20)), (30, 80, 140, 255))
        self.assertEqual(result.getpixel((30, 30)), (60, 110, 170, 255))
        native = Image.new('RGBA', source.size)
        native.putalpha(ImageChops.invert(home.layer_mask(source.size, layer)))
        self.assertEqual(home.review_images(source, result, native)['metrics']['protected_changed_pixels'], 0)


    def test_coarse_boundary_sampling_excludes_foreground_colors(self):
        source = Image.new('RGBA', (920, 500), (30, 80, 140, 255))
        source.paste((255, 255, 255, 255), (28, 28, 892, 472))
        generated = Image.new('RGBA', source.size, (40, 90, 150, 255))
        result = home.match_background(source, generated, [{'bbox': [20, 20, 880, 460], 'radius': 12}])
        self.assertEqual(result.getpixel((460, 250)), (30, 80, 140, 255))


    def test_assembly_exports_layers_and_refuses_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for name in ('code', 'raw', 'masks'):
                (root / name).mkdir()
            source = Image.new('RGBA', (8, 8), (30, 80, 140, 255))
            source.save(root / 'source.png')
            layer = {'id': 'button', 'label': '按钮', 'bbox': [1, 2, 5, 4], 'radius': 1, 'source_regions': []}
            mask = home.layer_mask(source.size, layer)
            mask.save(root / 'masks/button.png')
            native = Image.new('RGBA', source.size)
            native.putalpha(ImageChops.invert(mask))
            native.save(root / 'native-mask.png')
            Image.new('RGB', (1024, 1024), 'red').save(root / 'raw/tile.png')
            home.write_json(root / 'generation.json', {'status': 'completed', 'requests': [
                {'tile': 'tile', 'output_sha256': home.digest(root / 'raw/tile.png')}]})
            home.write_json(root / 'code/case.json', {'policy': 'fixture', 'layers': [layer],
                'tiles': [{'id': 'tile', 'crop': [0, 0, 8, 8], 'apply': [0, 0, 8, 8]}]})
            (root / 'code/viewer.html').write_text('<script>const layout = __LAYOUT_JSON__;</script>')
            with patch.object(home, 'frozen', return_value={}):
                home.assemble(root)
                with self.assertRaises(FileExistsError):
                    home.assemble(root)
            summary = json.loads((root / 'summary.json').read_text())
            self.assertEqual(summary['whole_page_changed_pixels'], 0)
            self.assertEqual(summary['background_protected_changed_pixels'], 0)
            self.assertEqual(summary['visual_status'], 'pending')
            with Image.open(root / 'assets/button.png') as sprite:
                self.assertEqual(sprite.size, (5, 4))
            self.assertNotIn('__LAYOUT_JSON__', (root / 'index.html').read_text())
            self.assertEqual(source.tobytes(), Image.open(root / 'reconstructed.png').tobytes())


if __name__ == '__main__':
    unittest.main()
