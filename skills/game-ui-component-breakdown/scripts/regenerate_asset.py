#!/usr/bin/env python3
"""Regenerate a UI asset with a fixed prompt and save the exact request text."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


TEMPLATES = Path(__file__).resolve().parents[1] / "references" / "regeneration-prompts"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("kind", choices=("component", "sheet", "background"))
    parser.add_argument("--image-gen", type=Path, required=True, help="Path to chatgpt-image-gen's image_gen.py")
    parser.add_argument("--reference", type=Path, nargs="+", required=True, help="Target crop or board first, context after")
    parser.add_argument("--mask", type=Path, help="Reviewed PNG mask aligned to the first reference")
    parser.add_argument("--size", default="auto", help="Canvas size accepted by image_gen.py")
    parser.add_argument("--output", type=Path, required=True, help="New versioned PNG path")
    parser.add_argument("--prompt-record", type=Path, required=True, help="New file under the project's prompts directory")
    parser.add_argument("--remove", action="append", default=[], metavar="CONTENT", help="Content to remove from this target; repeat for each item")
    parser.add_argument("--keep", action="append", default=[], metavar="CONTENT", help="Content to keep in this target; repeat for each item")
    parser.add_argument("--user-feedback", help="Verbatim feedback from the user for this asset version")
    parser.add_argument("--opaque", action="store_true", help="Use an opaque intermediate per explicit user feedback")
    args = parser.parse_args()

    if any(not item.strip() for item in [*args.remove, *args.keep]):
        parser.error("--remove and --keep must contain a content description")
    if set(map(str.strip, args.remove)) & set(map(str.strip, args.keep)):
        parser.error("the same content cannot appear in both --remove and --keep")
    if args.user_feedback is not None and not args.user_feedback.strip():
        parser.error("--user-feedback must contain the user's feedback")
    if args.opaque and (args.kind == "background" or args.user_feedback is None):
        parser.error("--opaque requires user feedback for a component or sheet")
    if args.output.suffix.lower() != ".png" or args.output.resolve() == args.prompt_record.resolve():
        parser.error("--output must be a .png path distinct from --prompt-record")
    inputs = [*args.reference, args.mask] if args.mask is not None else args.reference
    for path in inputs:
        if not path.is_file():
            parser.error(f"image input not found: {path}")

    try:
        prompt = (TEMPLATES / f"{args.kind}.txt").read_bytes().decode("utf-8")
        if args.remove or args.keep:
            prompt += ("\n## 本次素材的内容范围\n\n"
                       "以下清单优先于通用模板的默认去字与子组件清理规则，只规定内容取舍，不改变前述外观还原要求。"
                       "按首张参考图中的对象与位置处理；移除内容连同其附属描边、阴影一起清理，"
                       "按相邻材质和光照补全被遮挡的表面，不移除保留项自身的轮廓、高光与阴影。\n")
            for heading, items in (("需要移除", args.remove), ("需要保留", args.keep)):
                if items:
                    prompt += f"\n{heading}：\n" + "".join(f"- {item}\n" for item in items)
        if args.user_feedback is not None:
            prompt += f"\n## 用户对本次素材的反馈\n\n{args.user_feedback}\n"

        args.output.parent.mkdir(parents=True, exist_ok=True)
        lock = args.output.with_name(f".{args.output.name}.pending")
        lock.mkdir()
        try:
            if args.output.exists() or args.output.is_symlink():
                parser.error(f"output already exists: {args.output}")
            args.prompt_record.parent.mkdir(parents=True, exist_ok=True)
            with args.prompt_record.open("xb") as record:
                record.write(prompt.encode("utf-8"))

            if not args.image_gen.is_file():
                parser.error(f"image tool unavailable: {args.image_gen}")
            command = [
                sys.executable, str(args.image_gen.resolve()),
                "--edit", *(str(path.resolve()) for path in args.reference),
                "--prompt", prompt, "--output", str(args.output.resolve()), "--size", args.size,
            ]
            if args.mask is not None:
                command.extend(["--mask", str(args.mask.resolve())])
            if args.kind != "background" and not args.opaque:
                command.append("--transparent")
            return subprocess.run(command, check=False).returncode
        finally:
            lock.rmdir()
    except OSError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
