---
name: game-ui-design-workflow
description: Provides game UI design workflows, page image generation, direct AI layer splitting, automated matte extraction, 1px measurement, 1:1 reconstruction with triple visual verification, and PNG/engine JSON delivery using the bundled skills and Python tools.
---

# 游戏 UI 设计工作流入口

本目录是一套完整的技能与工具仓库。本文件负责导航；按当前任务读取对应阶段技能，不一次性加载全部文档，也不重复实现已有脚本。

## 路径与执行约定

- 以本文件所在目录为仓库根目录；下文链接和路径均相对此目录，不能假定它等于当前工作目录。
- 保留 `skills/`、`scripts/`、`templates/` 和 `docs/` 的目录关系；只复制本文件不能获得完整能力。
- 子技能中的 `scripts/...`、`templates/...` 和默认 `specs/...` 均相对仓库根目录；子技能 Markdown 的相对链接则相对该 Markdown 文件。
- 默认在仓库根目录执行命令，产物写入 `specs/<project-id>/`。已有项目先读取其 `spec.md`、`tasks.md` 和相关 `contracts/`，续跑不覆盖已有成果。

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
| 可选：多页公共资源中途人工对比审核 | [公共资源人工审核](skills/game-ui-component-breakdown/references/shared-resource-review.md) |
| 按需：9-slice、引擎 JSON（Unity/Cocos/Godot）或 Atlas | [资产管线](skills/game-ui-asset-pipeline/SKILL.md) |

涉及 subagent 委派时，先读 [Subagent 执行与证据检查](skills/game-ui-workflow/references/subagent-execution.md)。

## 开始使用

以下命令在仓库根目录执行，依赖为 Python 3.9+ 与 `PyYAML`、`Pillow`、`numpy`（`pip install -r requirements.txt`）：

```bash
python3 scripts/init_project.py <project-id>
```

两条主入口均统一收敛到 **直接拆图层 6 步 SOP**：

- **入口 A（已确认原图）**：登记源图与用户授权后跳过概念生成，全自动执行 6 步 SOP，最终提供对比图与**可点击离线 HTML 预览链接**（`rebuilt_preview.html` / 多页 `all_pages_overview.html`）待交付验收。
- **入口 B（画风与线框）**：一次确认设计约束与公共清单 → 锚点页 A/B/C 选稿并验收 → 其余页面生成并验收 → 执行 6 步 SOP 并交付验收。

核心约束（细则以 [直接拆图层 SOP](skills/game-ui-component-breakdown/references/direct-layer-splitting.md) 为准）：

- **内置高保真生图工具优先，严禁静默降级**：直接调用 Agent 自身内置 `image-generator`；无权限子代理须委派给有权限子代理；提示词只写**通用实体词 + 参考图位置 + 移除项**，持久化到 `prompts/`。
- **零重绘直抠优先 + 色键兜底**：均匀底板内无遮挡图标优先 `matte_extract.py --crop-roi` 直抠；其余先 `--crop-only` 裁出局部原图做原位提取，仅出不透明图时切 `#FF00FF` 色键 + 4 铁律 → `matte_extract.py`（泛洪/反混合/`--pad 0`）→ `measure_layers.py`（±1px）→ `rebuild_and_verify.py`（真 9-Slice + 三重验收 + 离线 HTML）。
- **审批绑定与严格校验**：交付验收由 `verification/verification_report.json` 绑定 `layout_sha256`、`images_sha256` 到 `contracts/approvals.yaml`，并通过严格校验：

```bash
python3 scripts/validate_project.py specs/<project-id> --strict --delivery
```
