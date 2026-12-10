import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / 'experiments/transparent-reconstruction'


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ModuleNotFoundError:
        return None
    return module


ASSEMBLE = load('assemble_redraw')
GENERATE = load('regenerate')


@unittest.skipIf(ASSEMBLE is None or GENERATE is None, "optional experiment dependency unavailable")
class TransparentRedrawTest(unittest.TestCase):
    def test_empty_canvas_padding_does_not_change_assembled_size_or_position(self):
        sprite = Image.new('RGBA', (140, 160))
        ImageDraw.Draw(sprite).rounded_rectangle((40, 20, 100, 140), radius=20, fill=(20, 90, 200, 255))
        padded = Image.new('RGBA', (900, 900))
        padded.alpha_composite(sprite, (300, 250))
        first, position1, _ = ASSEMBLE.fit_sprite(sprite, [200, 300, 75, 140])
        second, position2, _ = ASSEMBLE.fit_sprite(padded, [200, 300, 75, 140])
        self.assertEqual(position1, position2)
        self.assertEqual(first.size, second.size)
        self.assertEqual(first.tobytes(), second.tobytes())

    def test_sprite_uses_contain_without_stretching(self):
        sprite = Image.new('RGBA', (200, 200))
        ImageDraw.Draw(sprite).rectangle((20, 40, 119, 89), fill=(200, 110, 10, 255))
        output, position, _ = ASSEMBLE.fit_sprite(sprite, [10, 20, 80, 80])
        self.assertEqual(output.size, (80, 40))
        self.assertEqual(position, [10, 40])

    def test_opaque_rectangle_is_not_accepted_as_a_transparent_asset(self):
        with self.assertRaises(ValueError):
            ASSEMBLE.fit_sprite(Image.new('RGB', (20, 20), 'white'), [0, 0, 20, 20])

    def test_plate_has_true_alpha_and_a_clean_empty_center(self):
        image, offset = ASSEMBLE.plate(160, 60, 'blue', 24)
        pixels = np.array(image)
        self.assertEqual(offset, (-14, -14))
        self.assertEqual(image.size, (188, 88))
        self.assertEqual(int(pixels[0, 0, 3]), 0)
        self.assertEqual(int(pixels[44, 94, 3]), 255)
        self.assertGreater(int(pixels[44, 94, 2]), int(pixels[44, 94, 0]) + 100)
        self.assertTrue(((pixels[:, :, 3] > 0) & (pixels[:, :, 3] < 255)).any())

    def test_all_roles_have_a_single_declared_generation_method(self):
        catalog = json.loads((ROOT / 'experiments/home-element-gallery/catalog.json').read_text())
        definitions = ASSEMBLE.BASE.definitions(catalog, 'full')
        ids = {item['id'] for item in definitions}
        self.assertEqual(len(ids), 49)
        self.assertEqual(len(ASSEMBLE.PLATES), 14)
        self.assertEqual(len(ASSEMBLE.TEXT), 19)
        self.assertFalse(set(ASSEMBLE.PLATES) & set(ASSEMBLE.TEXT))
        self.assertTrue(set(ASSEMBLE.PLATES) | set(ASSEMBLE.TEXT) <= ids)

    def test_native_alpha_accepts_slightly_translucent_bodies_and_rejects_fake_transparency(self):
        geometry = {'icon_cells':[{'id':'test-icon','rect':[0,0,512,341]}]}
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run/'raw').mkdir()
            Image.new('RGB',(1536,1024),'white').save(run/'raw/icons.png')
            with self.assertRaisesRegex(ValueError,'Invalid native alpha'):
                ASSEMBLE.load_icons(run,geometry)
            (run/'raw/icons').mkdir()
            icon = Image.new('RGBA',(100,100))
            ImageDraw.Draw(icon).ellipse((10,10,90,90),fill=(10,90,200,254))
            icon.save(run/'raw/icons/test-icon.png')
            loaded = ASSEMBLE.load_icons(run,geometry)
            self.assertEqual(loaded['test-icon'].getchannel('A').getextrema(),(0,254))
            ImageDraw.Draw(icon).rectangle((0,0,20,20),fill='red')
            icon.save(run/'raw/icons/test-icon.png')
            with self.assertRaisesRegex(ValueError,'canvas edge'):
                ASSEMBLE.load_icons(run,geometry)

    def test_background_blend_removes_color_seams_and_protects_unedited_pixels(self):
        source = Image.new('RGB',(100,100),(80,130,180))
        ImageDraw.Draw(source).rectangle((35,35,65,65),fill='red')
        generated = Image.new('RGB',(100,100),(140,170,210))
        mask = Image.new('L',(100,100))
        ImageDraw.Draw(mask).rectangle((20,20,80,80),fill=255)
        result = np.array(ASSEMBLE.blend_background(source,generated,mask))
        np.testing.assert_array_equal(result[np.array(mask)==0],np.array(source)[np.array(mask)==0])
        self.assertLess(np.abs(result[50,50].astype(int)-[80,130,180]).max(),4)
        with self.assertRaisesRegex(ValueError,'dimensions'):
            ASSEMBLE.blend_background(source,generated.resize((50,50)),mask)

    def test_prepare_uses_original_only_and_preserves_all_requests(self):
        source = ROOT / 'specs/bridge-tails-island-hop/assets/pages/home-concept-b-v1.png'
        original_hash = ASSEMBLE.BASE.sha(source)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'fresh-run'
            requests = GENERATE.prepare(source, output)
            self.assertEqual(ASSEMBLE.BASE.sha(output / 'source.png'), original_hash)
            self.assertEqual(len(requests), 12)
            self.assertEqual(sum(item['transparent'] for item in requests), 11)
            self.assertEqual(list((output/'raw/icons').iterdir()),[])
            geometry = json.loads((output / 'inputs/geometry.json').read_text())
            self.assertEqual(len(geometry['icon_cells']), 9)
            with Image.open(output / 'inputs/background-mask.png') as image:
                self.assertEqual(image.getchannel('A').getextrema(), (0, 255))
            with self.assertRaises(FileExistsError):
                GENERATE.prepare(source, output)
            self.assertEqual(sum(item['name'].startswith('icons/') for item in requests),9)
            for item in requests:
                self.assertTrue((output/'inputs'/item['reference']).is_file())
            with self.assertRaises(FileExistsError):
                GENERATE.prepare_individual_icons(output)
        self.assertEqual(ASSEMBLE.BASE.sha(source), original_hash)


if __name__ == '__main__':
    unittest.main()
