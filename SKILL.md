---
name: game-ui-design-workflow
description: Provides game UI design workflows, page image generation, direct AI layer splitting, automated matte extraction, 1px measurement, 1:1 reconstruction with triple visual verification, and PNG/engine JSON delivery using the bundled skills and Python tools.
---

# 游戏 UI 设计工作流入口

本目录是一套完整的技能与工具仓库。本文件负责导航；按当前任务读取对应阶段技能，不一次性加载全部文档，也不重复实现已有脚本。

## 路径与执行约定

- 以本文件所在目录为仓库根目录；下文链接和路径均相对此目录，不能假定它等于当前工作目录。
- 保留 `skills/`、`scripts/`、`templates/`、`schemas/`、`config/` 和 `docs/` 的目录关系；只复制本文件不能获得完整能力。
- 子技能中的 `scripts/...`、`templates/...` 和默认 `specs/...` 均相对仓库根目录；子技能 Markdown 的相对链接则相对该 Markdown 文件。
- 默认在仓库根目录执行命令，产物写入 `specs/<project-id>/`。用户指定其他产物目录时，先检查相应脚本支持的参数；不要把 `init_project.py --root` 当成纯输出目录参数，它还决定模板来源。
- 已有项目先读取其 `spec.md`、`tasks.md` 和相关 `contracts/`，继续已有状态，不重新初始化或覆盖成果。

## 选择入口

| 当前任务 | 需要读取的技能 |
| --- | --- |
| 完整流程、多阶段任务、无法确定阶段 | [总控工作流](skills/game-ui-workflow/SKILL.md) |
| 游戏策划、PRD、交互逻辑（按需） | [产品设计](skills/game-ui-product-design/SKILL.md) |
| UI 规范、统一风格、设计契约 | [UI 规范](skills/game-ui-specification/SKILL.md) |
| 页面清单、玩家旅程、扩展页面（按需） | [页面延展](skills/game-ui-extension/SKILL.md) |
| 画风与线框驱动的多方案选稿、选中方案细化 | [页面生成](skills/game-ui-page-generator/SKILL.md) |
| **页面直接拆图层、透明素材提取与 1:1 还原拼接（默认）** | [组件拆解](skills/game-ui-component-breakdown/SKILL.md) |
| 直接拆图层 6 步 SOP、抠图算法、1px 测量与避坑表 | [直接拆图层 SOP](skills/game-ui-component-breakdown/references/direct-layer-splitting.md) |
| 1:1 拼接验收、`layout.json` 与可选交互布局编辑 | [素材拼接验收](skills/game-ui-component-breakdown/references/layout-review.md) |
| 可选：多页公共资源中途人工对比审核 | [公共资源人工审核](skills/game-ui-component-breakdown/references/shared-resource-review.md) |
| 可选/旧版：合并雪碧图自动切图、手工网页选区与 ZIP 打包 | [切图交付](skills/game-ui-sprite-sheet-splitter/SKILL.md) |
| 按需：9-slice、引擎 JSON（Unity/Cocos/Godot）或 Atlas | [资产管线](skills/game-ui-asset-pipeline/SKILL.md) |

单阶段任务直接读取相应技能及其必要引用；完整任务先读总控，再按阶段加载。阶段执行细则以相应技能为准，README 和调用指南中的示例不替代当前技能规则。

涉及委派时，先读 [Subagent 执行与证据检查](docs/SUBAGENT_EXECUTION.zh-CN.md)，使用其中的最简任务模板。

## 开始使用

以下命令在仓库根目录执行。运行 Python 工具前先检查 Python 及 `requirements.txt` 中的依赖（`PyYAML`、`Pillow`、`numpy`）；缺失时报告具体依赖。

新项目使用稳定的小写字母、数字和连字符 ID：

```bash
python3 scripts/init_project.py <project-id>
```

完整流程有两种入口，均共用全新的 **直接拆图层与 1:1 还原拼接（6 步 SOP）**：

- **入口 A（已确认原图）**：登记源图与用户明确授权后，**直接跳过选稿与手工网页框选**，自动执行 6 步拆图层（原图分析与图层清单 → AI 直接拆纯净背景 + 透明/色键前景层 → `scripts/matte_extract.py` 泛洪/反混合/去溢色/`pad=0` 紧贴裁切 → `scripts/measure_layers.py` 1px 测量 → 导出双目录 `layers/` + `layers_1to1/` 与 `layout.json` → `scripts/rebuild_and_verify.py` 三重可视化验收与离线交互 HTML 实时散图拼装对比；多页项目同步建 `contracts/asset-library.json` 与 `verification/all_pages_overview.html`），并交付可点击 HTML 链接待最终验收。
- **入口 B（画风与线框）**：先确认设计约束与公共素材清单；锚点页默认 A/B/C 选稿并验收，其余页面默认沿用所选方向生成一套并验收；页面定稿后再走上述 6 步直接拆图层与 1:1 还原（多页项目同步产出 `verification/all_pages_overview.html`）。

核心执行约束：

- **零额外操作系统依赖**：不再要求 macOS `/Applications/Patchy.app`、两轮雪碧图裁切或强制手工网页点选；全部抠图、1px 测量、1:1 缩放与验收预览均由跨平台 Python 脚本（Pillow + NumPy）确定性完成。
- **优先使用内置高保真生图工具（严禁静默降级到重绘模型）**：页面生成与直接拆图层默认直接调用 **Agent 自身内置的高保真图生图/拆图层工具**（如内置 `image-generator` / Nano Banana），实际传入参考原图并按 `layer-bg.txt` / `layer-element.txt` 规范编写提示词（**严禁自编视觉/材质/描边/光影/颜色/形状形容词**，仅提供**通用实体词 + 参考图位置**与**移除项**，并保存提示词到 `prompts/`）。**严禁**在子代理缺少 `image-generator` 权限时静默降级到偏重绘的外部透明/贴纸模型；此时应将生图任务委派给具备 `image-generator` 权限的子代理/会话（如 `self` 子代理）。`regenerate_asset.py` / `chatgpt-image-gen` 仅作可选 CLI 封装。
- **高保真色键兜底优于外部重绘（原位直抠/局部裁切，不重绘）**：均匀底板内无遮挡图标优先用 `matte_extract.py --crop-roi x,y,w,h --pad 0` 直接提取原像素（0 次 AI 生图）；需去字或换底时先用 `--crop-pad 32 --crop-only` 裁出局部原图，再交给内置高保真 `image-generator` 做**原位提取**（锁死原位置、尺寸与边缘，原图无深色外框时不添加描边），仅出不透明图时配合 `#FF00FF` 色键与 `matte_extract.py` 泛洪/反混合/去溢色/`--pad 0` 紧贴裁切——其保真度远高于换用外部透明贴纸模型重绘。工具不可用时保存提示词并标 `pending-generation`，不得伪造结果。
- **真 9-Slice 保角缩放、三重可视化验收与可编辑 HTML 模板**：`scripts/rebuild_and_verify.py` 对 `layout.json` 中声明了 `slice: {"type": "9-slice", "margins" / "margins_ratio": [l, r, t, b]}` 的底板自动执行**真 9-Slice 保角缩放**；交付前必须产出 `verification/comparison_side_by_side.png`、`verification/zoom_verify_*.png` 与**离线 `verification/rebuilt_preview.html`**（由可独立编辑的模板 `templates/verification/rebuilt_preview.html` 渲染，支持 `--template` 覆盖，`layoutData` 内联写入 `<script>` 零 CORS，支持**并排 / 叠加 / 卷帘**实时散图拼装与原图对比及 50% 重影检查）；多页项目还须用 `scripts/asset_library.py --from-shared-dir` 建 `contracts/asset-library.json`、汇总多页 v3 `layout.json` 并运行 `scripts/rebuild_and_verify.py --build-overview` 从 `templates/verification/all_pages_overview.html` 渲染 **`verification/all_pages_overview.html`**，在交付时向用户提供可点击的 HTML 预览链接。
- **审批与校验**：用户决定向 `contracts/approvals.yaml` 追加真实原话；交付验收绑定 `verification_report.json` 中的 `layout_sha256`、`images_sha256` 及交付包摘要，按需导出引擎 JSON 复用同次验收。
- 每阶段读取并更新 `tasks.md`，分别记录程序核验指标与视觉看图结论；未批准不标最终交付，不覆盖已批准资源。

交付前运行严格交付校验；错误和警告都须修复，不能以记录限制代替通过：

```bash
python3 scripts/validate_project.py specs/<project-id> --strict --delivery
```

## 调用示例

```text
读取 game-ui-design-workflow/SKILL.md，按总控处理我明确指定用于拆解/还原的页面。
页面与文件：<页面 ID 和可读原图路径>；输出：specs/<project-id>。
直接拆分为纯净背景与独立透明图层，完成 1px 测量、layers/ + layers_1to1/ + layout.json 导出及三重可视化验收（并排对比、局部放大、支持并排/叠加/卷帘实时散图拼装对比的离线 rebuilt_preview.html；多页项目一并构建 verification/all_pages_overview.html），提供可点击 HTML 预览链接供我最终验收。
```

```text
读取 game-ui-design-workflow/SKILL.md，按其中的总控工作流新建项目 my-game。
我要设计首页和商城页，设计分辨率为 1080 × 1920。
我会提供画风参考和每页线框图；先解析并让我确认约束和公共素材清单，再从锚点页开始给出三套方案供我选稿；其余页面默认沿用已选方向各生成一套。所有页面验收后直接拆图层并输出 1:1 还原验收包（含 contracts/asset-library.json、各页 rebuilt_preview.html 与多页总览 verification/all_pages_overview.html 可点击预览链接）。
```
