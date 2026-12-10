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

    def test_direct_layer_bg_and_element_with_chroma_key(self) -> None:
        bg_res = self.generate(
            "layer-bg",
            "bg-pure-v1",
            "--keep", "海面与远山",
            "--remove", "弹窗与按钮",
        )
        self.assertEqual(bg_res.returncode, 0, bg_res.stderr)
        bg_sent = self.sent_arguments()
        self.assertNotIn("--transparent", bg_sent)
        self.assertIn("KEEP（完整保留）", bg_sent[bg_sent.index("--prompt") + 1])
        self.assertIn("REMOVE COMPLETELY", bg_sent[bg_sent.index("--prompt") + 1])

        el_native = self.generate("layer-element", "icon-native-v1")
        self.assertEqual(el_native.returncode, 0, el_native.stderr)
        self.assertIn("--transparent", self.sent_arguments())

        el_chroma = self.generate("layer-element", "icon-chroma-v1", "--chroma-key", "#FF00FF")
        self.assertEqual(el_chroma.returncode, 0, el_chroma.stderr)
        sent = self.sent_arguments()
        self.assertNotIn("--transparent", sent)
        prompt = sent[sent.index("--prompt") + 1]
        self.assertIn("#FF00FF", prompt)
        self.assertIn("严禁向 #FF00FF 背景投射任何外阴影", prompt)

        bad_bg_chroma = self.generate("layer-bg", "bg-bad-v1", "--chroma-key", "#FF00FF")
        self.assertNotEqual(bad_bg_chroma.returncode, 0)
        bad_hex = self.generate("layer-element", "el-bad-v1", "--chroma-key", "magenta")
        self.assertNotEqual(bad_hex.returncode, 0)

    def test_failed_backend_cleans_up_new_prompt_record_for_retry(self) -> None:
        self.backend.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        failed = self.generate("layer-element", "retry-v1")
        self.assertEqual(failed.returncode, 1)
        record = self.work / "prompts" / "retry-v1.txt"
        self.assertFalse(record.exists(), "prompt record should be cleaned up on backend failure")

        # Restore working backend and retry with the exact same --prompt-record path.
        self.backend.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            'Path("request.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")\n',
            encoding="utf-8",
        )
        retried = self.generate("layer-element", "retry-v1")
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.assertTrue(record.is_file())
