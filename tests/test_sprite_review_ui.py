"""Run editor regression checks without interacting with a user's browser."""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SpriteReviewUITests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for editor script checks')
    def test_autosave_and_edit_history(self) -> None:
        node = shutil.which('node')
        assert node is not None
        result = subprocess.run(
            [node, str(ROOT / 'tests' / 'sprite_review_ui.cjs')],
            capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS: automatic saves', result.stdout)


if __name__ == '__main__':
    unittest.main()
