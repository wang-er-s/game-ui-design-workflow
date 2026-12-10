import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "experiments/home-element-gallery/build.py"
spec = importlib.util.spec_from_file_location("home_element_gallery", MODULE_PATH)
gallery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gallery)
SOURCE = ROOT / "specs/bridge-tails-island-hop/assets/pages/home-concept-b-v1.png"


@unittest.skipUnless(SOURCE.is_file(), "local experiment source image is absent")
class GalleryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="element-gallery-test-")
        cls.output = Path(cls.temp.name) / "fresh"
        cls.report = gallery.build(SOURCE, cls.output)
        cls.catalog = json.loads((gallery.HERE / "catalog.json").read_text())
        cls.manifest = json.loads((cls.output / "manifest.json").read_text())

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_every_crop_matches_original_pixels_and_metadata(self):
        with Image.open(SOURCE) as source:
            original = source.convert("RGB")
        for item in self.manifest["items"]:
            with self.subTest(item=item["id"]):
                x, y, w, h = item["bbox"]
                path = self.output / item["src"]
                with Image.open(path) as image:
                    self.assertEqual(image.size, (w, h))
                    self.assertEqual(image.tobytes(), original.crop((x, y, x+w, y+h)).tobytes())
                self.assertEqual(gallery.digest(path), item["sha256"])
        self.assertTrue(self.report["all_crops_pixel_identical"])
        self.assertEqual(gallery.digest(SOURCE), gallery.digest(self.output / "source.png"))

    def test_prop_cards_include_icons_and_all_internal_parts(self):
        expected = {"card", "title", "level", "effect", "effect-icon", "effect-value", "buy", "price-coin", "price-value"}
        ids = {item["id"] for item in self.catalog["items"]}
        for prefix, icon in [("energy", "rocket"), ("aim", "target"), ("income", "bag")]:
            self.assertTrue({f"{prefix}-{part}" for part in expected | {icon}} <= ids)
        for name in ["settings-gear", "stamina-add", "coins-add", "captain-anchor", "scene-sign-paw", "banner-text"]:
            self.assertIn(name, ids)

    def test_rebuild_in_second_empty_directory_is_identical(self):
        replay = Path(self.temp.name) / "replay"
        gallery.build(SOURCE, replay)
        for path in self.output.rglob("*"):
            if path.is_file():
                self.assertEqual(path.read_bytes(), (replay / path.relative_to(self.output)).read_bytes())

    def test_existing_run_is_never_overwritten(self):
        before = gallery.digest(self.output / "index.html")
        with self.assertRaises(FileExistsError):
            gallery.build(SOURCE, self.output)
        self.assertEqual(before, gallery.digest(self.output / "index.html"))

    def test_wrong_source_is_rejected_before_creating_output(self):
        wrong = Path(self.temp.name) / "wrong.png"
        Image.new("RGB", (1080, 1920), "white").save(wrong)
        output = Path(self.temp.name) / "wrong-output"
        with self.assertRaisesRegex(ValueError, "Source hash"):
            gallery.build(wrong, output)
        self.assertFalse(output.exists())

    def test_invalid_bounds_and_unsafe_ids_are_rejected(self):
        for bad in [[0, 0, 0, 3], [1070, 0, 20, 2], [-1, 0, 3, 3], [0, 0, 3.5, 3], [True, 0, 3, 3]]:
            catalog = copy.deepcopy(self.catalog)
            catalog["items"][0]["bbox"] = bad
            with self.subTest(bounds=bad), self.assertRaises(ValueError):
                gallery.validate(catalog, (1080, 1920))
        for bad in ["../outside", "", self.catalog["items"][1]["id"]]:
            catalog = copy.deepcopy(self.catalog)
            catalog["items"][0]["id"] = bad
            with self.subTest(id=bad), self.assertRaises(ValueError):
                gallery.validate(catalog, (1080, 1920))

    def test_offline_page_embeds_manifest_and_declares_crop_limits(self):
        page = (self.output / "index.html").read_text()
        self.assertNotIn("__GALLERY_DATA__", page)
        embedded = page.split('<script id="gallery-data" type="application/json">', 1)[1].split('</script>', 1)[0]
        self.assertEqual(json.loads(embedded), self.manifest)
        self.assertIn("不是独立透明素材", page)
        self.assertNotIn("fetch(", page)
        self.assertNotIn('src="https://', page)


if __name__ == "__main__":
    unittest.main()
