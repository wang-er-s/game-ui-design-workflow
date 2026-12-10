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

FALLBACK_TEMPLATES: dict[str, str] = {
    "layer-bg": (
        "以首张已确认完整原图为唯一视觉参考，生成干净、连续、不透明的底层场景背景图。\n"
        "严禁自由发挥或重新设计；构图、画幅比例、机位、配色、光影、材质与笔触必须 100% 忠实于参考原图像素，不添加任何未在原图出现的细节。\n"
        "严格按下方 KEEP（仅以通用实体词+原图位置指代）与 REMOVE COMPLETELY 清单执行：完整保留 KEEP 中的场景背景或底层元素，"
        "彻底移除 REMOVE 中的全部 UI 控件、按钮底板、弹窗底板、独立图标、角色主体、文字及其外投影，并严格沿原图相邻像素自然无缝补全被遮挡区域。\n"
        "输出完整不透明背景图，无残留 UI、文字或补丁接缝。"
    ),
    "layer-element": (
        "以所附参考原图（推荐由 matte_extract.py --crop-roi x,y,w,h --crop-pad 32 --crop-only 导出的无损局部裁切图）为唯一视觉依据，对目标进行原位直接提取，严禁移动、缩放、重新居中或重绘。\n"
        "严格规则：清单中仅使用通用实体词+参考图位置指代目标（禁止编造颜色、材质、描边、光影等主观视觉形容词）；\n"
        "通用实体词参考：场景背景、弹窗底板、按钮底板、资源条胶囊、卡片底框、横幅底框、进度条底槽、进度条填充、开关底板、独立图标、角色主体、艺术字标题、徽章标签、装饰元素。\n"
        "原位提取 3 条铁律：\n"
        "1. 保持目标的原有位置、宽高尺寸、圆角、配色与边缘像素完全不动（原图无深色外框时严禁为了区分背景而自动添加深色描边）；\n"
        "2. 仅原位擦除 KEEP/REMOVE 中指定的叠加动态文字、数字或子图标，按相邻底板像素自然补平；\n"
        "3. 仅将外围背景与外投影替换为透明背景（或指定纯平非冲突纯色），不得产生外阴影或色溢。"
    ),
}


def _load_template(kind: str) -> str:
    path = TEMPLATES / f"{kind}.txt"
    if path.is_file():
        return path.read_bytes().decode("utf-8")
    if kind in FALLBACK_TEMPLATES:
        return FALLBACK_TEMPLATES[kind]
    raise FileNotFoundError(f"prompt template not found: {path}")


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
        choices=("component", "sheet", "background", "layer-bg", "layer-element"),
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

    is_bg = args.kind in ("background", "layer-bg")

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
            parser.error("--chroma-key cannot be used with background or layer-bg")
    if args.opaque and (is_bg or (args.kind in ("component", "sheet") and args.user_feedback is None)):
        parser.error("--opaque requires user feedback for a component or sheet")
    if args.output.suffix.lower() != ".png" or args.output.resolve() == args.prompt_record.resolve():
        parser.error("--output must be a .png path distinct from --prompt-record")
    inputs = [*args.reference, args.mask] if args.mask is not None else args.reference
    for path in inputs:
        if not path.is_file():
            parser.error(f"image input not found: {path}")

    try:
        prompt = _load_template(args.kind)
        if args.remove or args.keep:
            if args.kind in ("layer-bg", "layer-element"):
                prompt += "\n## 本次拆图内容清单\n"
                for heading, items in (("KEEP（完整保留）", args.keep), ("REMOVE COMPLETELY（彻底移除并无缝补全）", args.remove)):
                    if items:
                        prompt += f"\n{heading}：\n" + "".join(f"- {item}\n" for item in items)
            else:
                prompt += ("\n## 本次素材的内容范围\n\n"
                           "以下清单优先于通用模板的默认去字与子组件清理规则，只规定内容取舍，不改变前述外观还原要求。"
                           "按首张参考图中的对象与位置处理；移除内容连同其附属描边、阴影一起清理，"
                           "按相邻材质和光照补全被遮挡的表面，不移除保留项自身的轮廓、高光与阴影。\n")
                for heading, items in (("需要移除", args.remove), ("需要保留", args.keep)):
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
