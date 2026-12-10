from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1] / "skills" / "game-ui-component-breakdown"
RUNNER = SKILL / "scripts" / "regenerate_asset.py"
TEMPLATES = SKILL / "references" / "regeneration-prompts"


class AssetRegenerationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name).resolve()
        self.backend = self.work / "image gen.py"
        self.capture = self.work / "request.json"
        self.backend.write_text(
            "import json, sys\n"
            "from pathlib import Path\n"
            'Path("request.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")\n',
            encoding="utf-8",
        )
        for name in ("reference crop.png", "approved page.png", "mask.png"):
            (self.work / name).touch()

    def generate(self, kind: str, version: str, *options: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable, str(RUNNER), kind,
                "--image-gen", str(self.backend),
                "--reference", "reference crop.png", "approved page.png",
                "--output", f"assets/{version}.png",
                "--prompt-record", f"prompts/{version}.txt",
                *options,
            ],
            cwd=self.work,
            text=True,
            capture_output=True,
            check=False,
        )

    def sent_arguments(self) -> list[str]:
        return json.loads(self.capture.read_text(encoding="utf-8"))

    def test_default_requests_use_fixed_templates_and_reference_order(self) -> None:
        for kind in ("layer-element", "layer-bg"):
            with self.subTest(kind=kind):
                result = self.generate(kind, kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                sent = self.sent_arguments()
                self.assertEqual(sent[:3], [
                    "--edit", str(self.work / "reference crop.png"), str(self.work / "approved page.png"),
                ])
                template = (TEMPLATES / f"{kind}.txt").read_bytes()
                self.assertEqual(sent[sent.index("--prompt") + 1].encode(), template)
                self.assertEqual((self.work / "prompts" / f"{kind}.txt").read_bytes(), template)
                self.assertEqual("--transparent" in sent, kind != "layer-bg")
                self.assertNotIn("--mask", sent)

    def test_background_forwards_optional_mask_and_size(self) -> None:
        result = self.generate("layer-bg", "background-v1", "--mask", "mask.png", "--size", "1536x1024")
        self.assertEqual(result.returncode, 0, result.stderr)
        sent = self.sent_arguments()
        self.assertEqual(sent[sent.index("--mask") + 1], str(self.work / "mask.png"))
        self.assertEqual(sent[sent.index("--size") + 1], "1536x1024")
        self.assertEqual(
            sent[sent.index("--prompt") + 1].encode(), (TEMPLATES / "layer-bg.txt").read_bytes(),
        )

    def test_user_feedback_and_content_scope_append_cleanly(self) -> None:
        feedback = "把按钮的外发光减弱。\n保留底板亮度。 "
        result = self.generate(
            "layer-element", "button-v2",
            "--remove", "资源数量 5/5", "--keep", "资源底板",
            "--user-feedback", feedback,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        sent = self.sent_arguments()
        request = sent[sent.index("--prompt") + 1]
        template = (TEMPLATES / "layer-element.txt").read_text(encoding="utf-8")
        self.assertTrue(request.startswith(template + "\n## 本次拆图内容清单\n"))
        self.assertIn("KEEP（完整保留）：\n- 资源底板\n", request)
        self.assertIn("REMOVE COMPLETELY（彻底移除并无缝补全）：\n- 资源数量 5/5\n", request)
        self.assertTrue(request.endswith(f"## 用户对本次素材的反馈\n\n{feedback}\n"))
        self.assertEqual((self.work / "prompts" / "button-v2.txt").read_text(encoding="utf-8"), request)

    def test_validation_and_preservation_guards(self) -> None:
        for options in (("--remove", ""), ("--keep", "  "), ("--remove", " 文字 ", "--keep", "文字")):
            with self.subTest(options=options):
                result = self.generate("layer-element", "invalid-v1", *options)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.capture.exists())

        self.assertNotEqual(self.generate("layer-element", "x", "--prompt", "override").returncode, 0)
        self.assertNotEqual(self.generate("layer-bg", "bg-op", "--opaque").returncode, 0)
        self.assertEqual(self.generate("layer-element", "el-op", "--opaque").returncode, 0)
        self.assertNotIn("--transparent", self.sent_arguments())

        record = self.work / "prompts" / "button-v1.txt"
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_bytes(b"previous prompt")
        self.assertNotEqual(self.generate("layer-element", "button-v1").returncode, 0)
        self.assertEqual(record.read_bytes(), b"previous prompt")

    def test_unavailable_image_tool_keeps_prompt_record(self) -> None:
        self.backend.unlink()
        result = self.generate("layer-element", "button-v1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("image tool unavailable", result.stderr)
        self.assertEqual(
            (self.work / "prompts" / "button-v1.txt").read_bytes(),
            (TEMPLATES / "layer-element.txt").read_bytes(),
        )
        self.assertFalse(list((self.work / "assets").iterdir()))

    def test_direct_layer_bg_and_element_with_chroma_key(self) -> None:
        el_chroma = self.generate("layer-element", "icon-chroma-v1", "--chroma-key", "#FF00FF")
        self.assertEqual(el_chroma.returncode, 0, el_chroma.stderr)
        sent = self.sent_arguments()
        self.assertNotIn("--transparent", sent)
        prompt = sent[sent.index("--prompt") + 1]
        self.assertIn("#FF00FF", prompt)
        self.assertIn("严禁向 #FF00FF 背景投射任何外阴影", prompt)

        self.assertNotEqual(self.generate("layer-bg", "bg-bad-v1", "--chroma-key", "#FF00FF").returncode, 0)
        self.assertNotEqual(self.generate("layer-element", "el-bad-v1", "--chroma-key", "magenta").returncode, 0)

    def test_failed_backend_cleans_up_new_prompt_record_for_retry(self) -> None:
        self.backend.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        failed = self.generate("layer-element", "retry-v1")
        self.assertEqual(failed.returncode, 1)
        record = self.work / "prompts" / "retry-v1.txt"
        self.assertFalse(record.exists(), "prompt record should be cleaned up on backend failure")

        self.backend.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            'Path("request.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")\n',
            encoding="utf-8",
        )
        retried = self.generate("layer-element", "retry-v1")
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.assertTrue(record.is_file())


if __name__ == "__main__":
    unittest.main()
