#!/usr/bin/env python3
"""Regenerate or directly split a UI layer/asset with a fixed prompt and save the exact request text."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path


TEMPLATES = Path(__file__).resolve().parents[1] / "references" / "regeneration-prompts"
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _load_template(kind: str) -> str:
    path = TEMPLATES / f"{kind}.txt"
    if not path.is_file():
        raise FileNotFoundError(f"prompt template not found: {path}")
    return path.read_bytes().decode("utf-8")


def _chroma_key_clause(color: str) -> str:
    hex_color = color.upper()
    return (
        f"\n## 色键背景输出约束（{hex_color}）\n\n"
        f"由于本次输出采用色键兜底，必须严格满足以下 4 条规则：\n"
        f"1. 仅将目标外围背景与外投影替换为完全平坦、均匀的纯色 {hex_color}（严禁渐变、严禁暗角、严禁棋盘格）；\n"
        f"2. 严禁向 {hex_color} 背景投射任何外阴影或半透明投影；\n"
        f"3. 保持目标在局部原图中的原有位置、大小与圆角不变，不移动也不缩放；\n"
        f"4. 严格保留原图边缘像素——原图无深色外框时严禁为区分 {hex_color} 背景而自动添加深色描边，也不得沾染 {hex_color} 溢色。\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "kind",
        choices=("layer-bg", "layer-element"),
    )
    parser.add_argument("--image-gen", type=Path, required=True, help="Path to chatgpt-image-gen's image_gen.py")
    parser.add_argument("--reference", type=Path, nargs="+", required=True, help="Target crop, source page, or board first, context after")
    parser.add_argument("--mask", type=Path, help="Reviewed PNG mask aligned to the first reference")
    parser.add_argument("--size", default="auto", help="Canvas size accepted by image_gen.py")
    parser.add_argument("--output", type=Path, required=True, help="New versioned PNG path")
    parser.add_argument("--prompt-record", type=Path, required=True, help="New file under the project's prompts directory")
    parser.add_argument("--remove", action="append", default=[], metavar="CONTENT", help="Content to remove from this target; repeat for each item")
    parser.add_argument("--keep", action="append", default=[], metavar="CONTENT", help="Content to keep in this target; repeat for each item")
    parser.add_argument("--user-feedback", help="Verbatim feedback from the user for this asset version")
    parser.add_argument("--opaque", action="store_true", help="Use an opaque intermediate per explicit user feedback")
    parser.add_argument(
        "--chroma-key",
        default=None,
        metavar="#RRGGBB",
        help="Chroma-key solid background fallback (e.g. #FF00FF) for isolated layers when backend lacks native alpha",
    )
    args = parser.parse_args()

    is_bg = args.kind == "layer-bg"

    if any(not item.strip() for item in [*args.remove, *args.keep]):
        parser.error("--remove and --keep must contain a content description")
    if set(map(str.strip, args.remove)) & set(map(str.strip, args.keep)):
        parser.error("the same content cannot appear in both --remove and --keep")
    if args.user_feedback is not None and not args.user_feedback.strip():
        parser.error("--user-feedback must contain the user's feedback")
    if args.chroma_key is not None:
        if not HEX_COLOR_RE.fullmatch(args.chroma_key.strip()):
            parser.error("--chroma-key must be a #RRGGBB hex color (e.g. #FF00FF)")
        if is_bg:
            parser.error("--chroma-key cannot be used with layer-bg")
    if args.opaque and is_bg:
        parser.error("--opaque cannot be used with layer-bg")
    if args.output.suffix.lower() != ".png" or args.output.resolve() == args.prompt_record.resolve():
        parser.error("--output must be a .png path distinct from --prompt-record")
    inputs = [*args.reference, args.mask] if args.mask is not None else args.reference
    for path in inputs:
        if not path.is_file():
            parser.error(f"image input not found: {path}")

    try:
        prompt = _load_template(args.kind)
        if args.remove or args.keep:
            prompt += "\n## 本次拆图内容清单\n"
            for heading, items in (("KEEP（完整保留）", args.keep), ("REMOVE COMPLETELY（彻底移除并无缝补全）", args.remove)):
                if items:
                    prompt += f"\n{heading}：\n" + "".join(f"- {item}\n" for item in items)
        if args.chroma_key is not None:
            prompt += _chroma_key_clause(args.chroma_key.strip())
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
            if not is_bg and not args.opaque and args.chroma_key is None:
                command.append("--transparent")
            try:
                returncode = subprocess.run(command, check=False).returncode
            except OSError:
                args.prompt_record.unlink(missing_ok=True)
                raise
            if returncode != 0 and not args.output.exists():
                args.prompt_record.unlink(missing_ok=True)
            return returncode
        finally:
            lock.rmdir()
    except OSError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
