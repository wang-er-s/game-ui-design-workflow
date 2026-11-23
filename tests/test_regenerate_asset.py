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
        for kind in ("component", "sheet", "background"):
            with self.subTest(kind=kind):
                result = self.generate(kind, kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                sent = self.sent_arguments()
                self.assertEqual(sent[:3], [
                    "--edit", str(self.work / "reference crop.png"), str(self.work / "approved page.png"),
                ])
                template = (TEMPLATES / f"{kind}.txt").read_bytes()
                self.assertIn("裁切扣掉".encode(), template)
                self.assertIn("根据参考图和相邻可见部分补全".encode(), template)
                self.assertEqual(sent[sent.index("--prompt") + 1].encode(), template)
                self.assertEqual((self.work / "prompts" / f"{kind}.txt").read_bytes(), template)
                self.assertEqual("--transparent" in sent, kind != "background")
                self.assertNotIn("--mask", sent)

    def test_background_forwards_optional_mask_and_size(self) -> None:
        result = self.generate("background", "background-v1", "--mask", "mask.png", "--size", "1536x1024")
        self.assertEqual(result.returncode, 0, result.stderr)
        sent = self.sent_arguments()
        self.assertEqual(sent[sent.index("--mask") + 1], str(self.work / "mask.png"))
        self.assertEqual(sent[sent.index("--size") + 1], "1536x1024")
        self.assertEqual(
            sent[sent.index("--prompt") + 1].encode(), (TEMPLATES / "background.txt").read_bytes(),
        )

    def test_user_feedback_is_verbatim_and_applies_to_one_request(self) -> None:
        feedback = "把按钮的外发光减弱。\n保留底板亮度。 "
        result = self.generate("component", "button-v2", "--user-feedback", feedback)
        self.assertEqual(result.returncode, 0, result.stderr)
        sent = self.sent_arguments()
        template = (TEMPLATES / "component.txt").read_text(encoding="utf-8")
        request = f"{template}\n## 用户对本次素材的反馈\n\n{feedback}\n"
        self.assertEqual(sent[sent.index("--prompt") + 1], request)
        record = self.work / "prompts" / "button-v2.txt"
        self.assertEqual(record.read_text(encoding="utf-8"), request)

        result = self.generate("component", "another-v1")
        self.assertEqual(result.returncode, 0, result.stderr)
        sent = self.sent_arguments()
        self.assertEqual(sent[sent.index("--prompt") + 1], template)
        self.assertEqual(record.read_text(encoding="utf-8"), request)

    def test_content_scope_appends_to_template_without_rewriting_it(self) -> None:
        feedback = "保留本次修改范围。"
        for kind in ("component", "sheet", "background"):
            with self.subTest(kind=kind):
                version = f"{kind}-scope-v1"
                result = self.generate(
                    kind, version,
                    "--remove", "资源数量 5/5", "--remove", "右侧加号",
                    "--keep", "资源底板", "--keep", "底板原有装饰",
                    "--user-feedback", feedback,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                sent = self.sent_arguments()
                request = sent[sent.index("--prompt") + 1]
                template = (TEMPLATES / f"{kind}.txt").read_text(encoding="utf-8")
                self.assertTrue(request.startswith(template + "\n## 本次素材的内容范围\n"))
                self.assertIn("需要移除：\n- 资源数量 5/5\n- 右侧加号\n", request)
                self.assertIn("需要保留：\n- 资源底板\n- 底板原有装饰\n", request)
                self.assertIn("优先于通用模板的默认去字与子组件清理规则", request)
                self.assertTrue(request.endswith(f"## 用户对本次素材的反馈\n\n{feedback}\n"))
                self.assertEqual((self.work / "prompts" / f"{version}.txt").read_text(encoding="utf-8"), request)
        result = self.generate("component", "without-scope-v1")
        self.assertEqual(result.returncode, 0, result.stderr)
        sent = self.sent_arguments()
        self.assertEqual(sent[sent.index("--prompt") + 1], (TEMPLATES / "component.txt").read_text(encoding="utf-8"))

    def test_empty_or_conflicting_content_scope_rejected_before_call(self) -> None:
        for options in (("--remove", ""), ("--keep", "  "),
                        ("--remove", " 数量文字 ", "--keep", "数量文字")):
            with self.subTest(options=options):
                result = self.generate("component", "invalid-v1", *options)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.capture.exists())
                self.assertFalse((self.work / "prompts").exists())
                self.assertFalse((self.work / "assets").exists())

    def test_default_has_no_prompt_override(self) -> None:
        result = self.generate("component", "button-v1", "--prompt", "replace template")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unrecognized arguments: --prompt", result.stderr)
        self.assertFalse(self.capture.exists())

    def test_opaque_intermediate_requires_user_feedback(self) -> None:
        result = self.generate("component", "button-v1", "--opaque")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.capture.exists())
        result = self.generate("component", "button-v1", "--opaque", "--user-feedback", "先用不透明白底。")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--transparent", self.sent_arguments())

    def test_existing_records_and_images_are_preserved(self) -> None:
        record = self.work / "prompts" / "button-v1.txt"
        record.parent.mkdir()
        record.write_bytes(b"previous prompt")
        result = self.generate("component", "button-v1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(record.read_bytes(), b"previous prompt")
        output = self.work / "assets" / "button-v2.png"
        output.write_bytes(b"previous image")
        result = self.generate("component", "button-v2")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(output.read_bytes(), b"previous image")
        self.assertFalse(self.capture.exists())

    def test_unavailable_image_tool_keeps_prompt_record(self) -> None:
        self.backend.unlink()
        result = self.generate("component", "button-v1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("image tool unavailable", result.stderr)
        self.assertEqual(
            (self.work / "prompts" / "button-v1.txt").read_bytes(),
            (TEMPLATES / "component.txt").read_bytes(),
        )
        self.assertFalse(list((self.work / "assets").iterdir()))
