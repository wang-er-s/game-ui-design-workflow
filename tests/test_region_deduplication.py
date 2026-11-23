"""Draft-only de-duplication must not delete legitimate UI components."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dedupe_sprite_regions import dedupe_regions  # type: ignore[import-not-found] # noqa: E402


class RegionDeduplicationTests(unittest.TestCase):
    def document(self, *regions):
        return {"image_size": [1024, 1536], "regions": list(regions)}

    def test_exact_duplicates_keep_first_order_and_metadata(self):
        first = {"bbox": [10, 20, 100, 60], "state": "normal", "notes": "user confirmed"}
        second = {"bbox": [150, 20, 100, 60]}
        source = self.document(first, second, copy.deepcopy(first))
        before = copy.deepcopy(source)
        output, report = dedupe_regions(source)
        self.assertEqual(source, before)
        self.assertEqual(output["regions"], [first, second])
        self.assertEqual(report["kept_original_indices"], [1, 2])
        self.assertEqual(report["removed_exact_duplicates"], [{"removed_index": 3, "kept_index": 1}])

    def test_near_match_is_flagged_without_merging(self):
        source = self.document({"bbox": [100, 100, 200, 100]}, {"bbox": [103, 101, 200, 100]})
        output, report = dedupe_regions(source)
        self.assertEqual(output, source)
        self.assertTrue(report["needs_review"])
        self.assertEqual(len(report["near_duplicate_candidates"]), 1)

    def test_nested_adjacent_and_different_states_are_retained(self):
        source = self.document(
            {"bbox": [0, 0, 1024, 1536]},
            {"bbox": [100, 100, 200, 100]},
            {"bbox": [101, 101, 198, 98]},
            {"bbox": [300, 100, 200, 100]},
            {"bbox": [600, 100, 200, 100], "component_id": "buy", "state": "normal"},
            {"bbox": [602, 101, 200, 100], "component_id": "buy", "state": "disabled"},
        )
        output, report = dedupe_regions(source)
        self.assertEqual(output, source)
        self.assertEqual(report["removed_exact_duplicates"], [])
        self.assertEqual(len(report["near_duplicate_candidates"]), 1)
        self.assertTrue(report["near_duplicate_candidates"][0]["contained"])
        self.assertEqual(report["near_duplicate_candidates"][0]["first_index"], 2)
        self.assertEqual(report["near_duplicate_candidates"][0]["second_index"], 3)

    def test_exact_boxes_with_conflicting_metadata_require_review(self):
        source = self.document({"bbox": [10, 20, 100, 60], "state": "normal"}, {"bbox": [10, 20, 100, 60], "state": "disabled"})
        output, report = dedupe_regions(source)
        self.assertEqual(output, source)
        self.assertTrue(report["needs_review"])
        self.assertEqual(len(report["exact_metadata_conflicts"]), 1)

    def test_invalid_regions_are_rejected(self):
        for bbox in ([0, 0, 0, 10], [0, 0, 1025, 10], [True, 0, 10, 10], [0, 0, 1.5, 10]):
            with self.subTest(bbox=bbox), self.assertRaises(ValueError):
                dedupe_regions(self.document({"bbox": bbox}))

    def test_cli_preserves_input_and_refuses_overwrite(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "dedupe_sprite_regions.py"
        with tempfile.TemporaryDirectory() as directory:
            source, output, report = (Path(directory) / name for name in ("input.json", "clean.json", "audit.json"))
            source.write_text(json.dumps(self.document({"bbox": [0, 0, 10, 10]}, {"bbox": [0, 0, 10, 10]})))
            original = source.read_bytes()
            command = [sys.executable, str(script), str(source), "--output", str(output), "--report", str(report)]
            result = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(len(json.loads(output.read_text())["regions"]), 1)
            saved = output.read_bytes()
            result = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(output.read_bytes(), saved)
            result = subprocess.run([sys.executable, str(script), str(source), "--output", str(source)], capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(source.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
