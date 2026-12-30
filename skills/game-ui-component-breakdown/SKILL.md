---
name: game-ui-component-breakdown
description: Directly splits approved game UI pages into clean opaque backgrounds and isolated transparent PNG layers using AI image editing, extracts crisp mattes with pad=0 tight cropping, measures 1px coordinates, exports dual layers/ + layers_1to1/ + layout.json, and generates triple visual verification (side-by-side, zoomed crops, offline HTML preview).
---

# 游戏 UI 组件拆解（直接拆图层与 1:1 还原）

将已批准的游戏 UI 原图直接拆分为**纯净场景底图 + 独立透明图层**，按原图坐标与尺寸 **1:1 像素级还原拼接**，输出高清资产、1:1 切图、`layout.json` 及离线可验收 HTML。

全部 6 步参数细节、命令、9-Slice 规范、多页总览命令及避坑速查以 [direct-layer-splitting.md](references/direct-layer-splitting.md) 为单一真源。

## 前置门禁

必须读取：`contracts/style-contract.yaml`、`contracts/screen-contract.yaml`、`contracts/component-contract.yaml`、`contracts/asset-manifest.yaml` 与已批准源图（`approved: true` 且 `approvals.yaml` 含 `page-final`）。

## 6 步拆解与多页共享要点

1. **Step 1（规划）**：按底到顶 `zIndex`（遵循 [naming-conventions.md](references/naming-conventions.md)）规划纯净背景、`character`、`decoration`（固定美术字/整词艺术字 PNG）、`container`/`control`（去动态文字）与 `icon`（敏感图标独立提取）。文字按 3 档区分：**整词艺术字 PNG**（大标题/强装饰固定词，进 `layers[]`）、**位图艺术字**（可复用/动态拼字，英文默认一次生成完整英文字符集 `A-Z`、`a-z`、`0-9` 与常用符号 `/ ! ? . , : ; - + = % $ ( ) & # * ' " _ ~` 共 83 字形，而非仅当前文案子集；用 `scripts/build_bitmap_font.py` 打包至 `assets/fonts/<font_id>/` 输出 `.png + .fnt + .tp.json`，`texts[]` 填 `"font": "<font_id>"` 与可选 `"letterSpacing"`）、**普通文字**（`texts[]` 不填 `font`，运行时走项目自有字体）。
2. **Step 2（两级提取）**：均匀底板无遮挡图标优先 `matte_extract.py --crop-roi` 零 AI 直抠；其余用 `--crop-pad 32 --crop-only` 裁出局部原图，优先调用内置 `image-generator`（严禁缺权限时静默降级重绘，应委派给有权限子代理）套用 [layer-bg.txt](references/regeneration-prompts/layer-bg.txt) / [layer-element.txt](references/regeneration-prompts/layer-element.txt) 执行**原位提取**（仅写通用实体词 + 位置 + 移除项）。仅出不透明图时启用 `#FF00FF` 色键 + 4 铁律（每批 3–5 张，最多重试 2 次）。
3. **Step 3（抠图）**：`scripts/matte_extract.py`（泛洪 + 可选 `--no-holes` + 反混合去溢色 + `--pad 0` + `--min-component-area`）。
4. **Step 4（1px 测量）**：`scripts/measure_layers.py`（`diff-bg` / `diff-container` / `match-bg` / `check-symmetry`），误差 ±1px。
5. **Step 5（双目录与 v3 布局）**：输出 `layers/`（高清）与 `layers_1to1/`（可拉伸底板声明 `slice: {"type": "9-slice", ...}`），编写 v3 `layout.json`（含 `zIndex`、可选 `groups[]`、`shadow` 与 `texts[]`）。
6. **Step 5.5（UI 目录树与锚点）**：运行 `scripts/build_ui_tree.py <layout.json> --print-tree` 自动推断/校验每个节点的父子归属 `parent` 与锚点 `anchor`（9 宫格 + `stretch-*`），保留手工覆盖，供离线 HTML 验收与引擎导出生成真实树状 Prefab。
7. **Step 6（三重可视化验收）**：运行 `scripts/rebuild_and_verify.py` 导出 `comparison_side_by_side.png`、`zoom_verify_*.png`、`verification_report.json` 及离线 `rebuilt_preview.html`（侧边栏含可折叠 UI 目录树、锚点徽章与画布锚点准星，支持 `--template` 覆盖与并排/叠加/卷帘实时拼装）。
8. **多页公共复用与总览台**：同类公共控件仅从单基准源提取 1 份（不合并异形圆角、不打碎复合弹窗），用 `scripts/asset_library.py build --from-shared-dir` 构建 `contracts/asset-library.json`，汇总多页索引 `layout.json` 后运行 `rebuild_and_verify.py --build-overview` 输出 `verification/all_pages_overview.html` 与根级 `verification_report.json`。需中途对比审核公共图时按 [shared-resource-review.md](references/shared-resource-review.md) 执行；局部蒙版修补或可选 CLI 调用见 [restoration-workflow.md](references/restoration-workflow.md)。

## 验收标准

- `layers/`、`layers_1to1/` 完整，非背景层具真实 Alpha 通道且 `pad=0` 紧贴裁切；动态文字清除干净，无品红/背景溢色或封闭孔洞残留；
- 三列对比图、局部放大图与离线 HTML（50% 叠加无重影）均经实际看图验证，`zIndex` 与对称校验通过；
- `component-contract.yaml`、`asset-manifest.yaml` 与 `tasks.md` 同步登记真实路径、尺寸与 SHA-256，交付前提供可点击 HTML 预览链接。
