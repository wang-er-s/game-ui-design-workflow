---
name: game-ui-workflow
description: Orchestrates game UI work from either user-approved page images or art references and wireframes, through optional concept generation, direct AI layer splitting, automated matte extraction, 1px measurement, 1:1 reconstruction with triple visual verification, and strict delivery validation.
---

# 游戏 UI 总控工作流

把对话需求转换成可复现的 UI 项目。项目事实必须写入 `specs/<project-id>/`；不要仅保留在对话中。

本文件只规定阶段顺序、停顿点和跨阶段规则。各阶段执行细则以对应技能为准，这里不重复。

## 快速路由

根据请求选择最小充分路径：

- 游戏策划、PRD、交互逻辑（按需）→ `game-ui-product-design`
- UI 规范、设计契约 → `game-ui-specification`
- 页面清单、玩家旅程、扩展页面（按需）→ `game-ui-extension`
- 画风与线框驱动的单页概念生成 → `game-ui-page-generator`
- **页面直接拆图层、透明素材提取与 1:1 还原拼接（默认主路径）** → `game-ui-component-breakdown`
- 可选/旧版：合并雪碧图切片、手工网页选区或 ZIP 打包 → `game-ui-sprite-sheet-splitter`
- 按需：9-slice、引擎 JSON（Unity/Cocos/Godot）或 Atlas → `game-ui-asset-pipeline`
- 完整项目或多阶段交付 → 按本工作流依次编排

用户明确要求单阶段时，不强迫执行完整流程，但要读取已有契约。策划、PRD、页面延展、雪碧图手工选区和 Atlas 均按需使用，不是默认前置或产物。

## 两种入口

- **入口 A — 用户提供已确认原图（最简路径）**：登记源图路径、分辨率与用户明确指定拆解/还原的原话后，**直接跳过阶段 3–5 进入阶段 6（直接拆图层与 1:1 还原）**。Steps 1–6 全自动连续执行，直到最终 **交付验收** 才停下等用户。
- **入口 B — 用户提供画风参考与线框图**：先完成设计约束确认（阶段 2），按阶段 3–5 生成完整页面候选、等待用户选稿并验收，定稿后的页面再进入阶段 6 拆图层与 1:1 还原。

## 流程总览

| 阶段 | 做什么 | 停下等用户 | 执行技能 |
| --- | --- | --- | --- |
| 1 输入 | 收集已确认原图，或画风参考与每页线框图；记录页面清单、文字功能与设计分辨率 | 缺必要输入时 | 本文件 |
| 2 约束与清单 | 提取画风/页面约束与跨页公共元素清单；入口 B 选锚点页 | **约束确认**（仅入口 B 一次；入口 A 复用授权） | `game-ui-specification` |
| 3 锚点页（仅入口 B） | 默认生成 A/B/C → 选稿 → 细化或直接采用 → 验收 | **选稿**、**页面验收** | `game-ui-page-generator` |
| 4 公共参考板（仅入口 B） | 从锚点页裁出公共元素排成参考板，仅用于生成其余页面对齐风格 | 无 | `game-ui-component-breakdown` |
| 5 其余页面（仅入口 B） | 默认每页沿用已选方向生成一套；需比较时才增加候选 | 多候选时**选稿**；每页**页面验收** | `game-ui-page-generator` |
| 6 直接拆图层与 1:1 还原 | Step 1 图层清单 → Step 2 AI 直接拆纯背景+前景层 → Step 3 `matte_extract.py`（泛洪/反混合/去溢色/`pad=0`）→ Step 4 `measure_layers.py`（1px 实测）→ Step 5 `layers/` + `layers_1to1/` + `layout.json` → Step 6 `rebuild_and_verify.py` 三重可视化验收（含离线 `rebuilt_preview.html` 并排/叠加/卷帘实时散图拼装对比；多页项目同步建 `contracts/asset-library.json`、汇总多页 v3 `layout.json` 并运行 `--build-overview` 生成 `verification/all_pages_overview.html`） | 无（多页项目仅当用户要求中途审核公共素材时停） | `game-ui-component-breakdown` |
| 7 交付与按需导出 | 展示三列对比图、局部放大图、可点击离线 HTML 预览链接（单页 `verification/rebuilt_preview.html`；多页 `verification/all_pages_overview.html` 及各页 `rebuilt_preview.html`）与素材包；验收后打包、按需导出引擎 JSON 并跑严格校验 | **交付验收（含布局）** | `game-ui-component-breakdown`、按需 `game-ui-asset-pipeline` |

## 停顿规则

只在以下节点停下等待用户；同一阶段有多页时合并为一条消息，每页分别记账：

1. **约束确认（仅入口 B，项目一次）**：确认固定结构、探索范围、公共素材清单与锚点页。入口 A 直接以用户指定源图的原话追加 `constraints`。
2. **选稿（仅入口 B 且多候选时）**：问清选哪套、保留/修改项、细化还是直接采用。单候选不单独停选稿；用户明确直接采用时，同一原话同时记录 `page-selection` 与 `page-final`。
3. **页面验收（仅入口 B）**：对照线框与公共参考板验收最终页面。入口 A 复用用户对源页的明确授权。
4. **公共素材中途审核（可选，仅多页项目且用户要求时）**：按 [shared-resource-review.md](../game-ui-component-breakdown/references/shared-resource-review.md) 展示编号对比页（默认通过，只标不通过项与备注）。单页或快速直拆不设此停点。
5. **交付验收（必需，打包/导出前一次完成）**：一并展示 `verification/comparison_side_by_side.png`、`verification/zoom_verify_*.png`、**离线可点击 HTML 实时散图拼装对比页**（单页交付 `verification/rebuilt_preview.html`，支持并排 / 叠加 / 卷帘实时散图拼装与原图对比；多页项目额外构建并交付 `verification/all_pages_overview.html` 总览台，含页面实时拼装对比与公共散图池跨页跳转）、`layers/`、`layers_1to1/` 与 `layout.json`。一次验收同时覆盖素材、文字与布局，不要求再点网页按钮。

其余步骤（图层规划、AI 拆图、自动抠图、1px 测量、拼接预览、对称校验与任务更新）全自动连续执行。技术检查通过不等于用户批准，不得提前将交付包标为 `approved`。

**长期授权**：用户说过“后续页面照此处理”一类的话后，记入 `spec.md`，后续不再重复询问细化还是直接采用，但多候选方向与最终验收仍由用户决定。

## 确认记录（`contracts/approvals.yaml`）

用户每次在停顿节点明确确认后追加一条（只增不改，`quote` 必须写用户原话，不得改写或编造）：

| gate | 对应节点 | target | 关键绑定字段 |
| --- | --- | --- | --- |
| `constraints` | 约束确认 | `project` | `quote` |
| `page-selection` | 选稿（入口 B）或源图授权（入口 A） | 页面 ID | `asset`、`asset_sha256`、`quote` |
| `page-final` | 页面验收（入口 B）或源图授权（入口 A） | 页面 ID | `asset`、`asset_sha256`、`quote` |
| `shared-assets` | 公共素材中途审核（多页可选） | 批次 ID（如 `shared-v1`） | 审核清单与结果路径、`quote` |
| `delivery` | 交付验收（含布局） | 交付包 ID | `asset`、`asset_sha256`、`layout_path`、`layout_sha256`、`images_sha256`、`quote` |

- `delivery` 的 `layout_sha256` 与 `images_sha256` 直接读取 `verification/verification_report.json`（若使用了可选交互布局服务，则读取 `/api/layout` 快照）。布局或图片变更后旧记录自动失效。
- 试跑/自动化测试中父会话代答的决定必须标 `source: test`（省略即 `user`），仅用于推进验证，不能让页面或交付包标 `approved: true`。

## 记录位置（单一事实来源）

每类事实只记一处，其他文件仅写路径或 ID：

| 事实 | 只记在 |
| --- | --- |
| 项目定位、输入原图/参考路径、页面清单、范围与长期授权 | `spec.md` |
| 每页的源图/线框、固定结构、文字功能、可探索范围 | `contracts/screen-contract.yaml` |
| 画风规则、参考尺寸、安全区 | `contracts/style-contract.yaml` |
| 图层/组件定义与跨页复用清单 | `contracts/component-contract.yaml` |
| 用户确认原话与哈希绑定 | `contracts/approvals.yaml` |
| 资产路径、状态、版本、尺寸、SHA-256 与来源链 | `contracts/asset-manifest.yaml` |
| 发给生图模型的提示词 | `prompts/` |
| 1:1 最终坐标、层级 `zIndex`、文字层与可选九宫格 | `layout.json` |
| 阶段进度、程序核验指标、视觉看图结论与已知限制 | `tasks.md` |

`gdd.md`、`prd.md`、`interaction.md`、`research.md`、`plan.md`、`quickstart.md` 按需用 `init_project.py <project-id> --with <文档名…>` 创建，默认不建。

## 汇报格式

停下等待用户时输出：

```text
当前步骤：
完成状态：
本步产物：
需要你检查：
可选操作：
进入下一步的条件：
可直接复制的下一步调用文本：
```

不停顿的步骤只报一行进度与产物路径；核验结论写入 `tasks.md`。

## 程序状态与初始化

新项目使用小写字母、数字和连字符 ID 初始化：

```bash
python3 scripts/init_project.py <project-id>
python3 scripts/workflow.py status specs/<project-id>
```

- `init_project.py` 自动创建 `spec.md`、`tasks.md`、`contracts/`、`prompts/`、`assets/`、`layers/`、`layers_1to1/`、`verification/`。
- `workflow.py status` 只读判定每个页面的下一待办（支持直接拆图层路径，不再强制要求旧版 `sprite-regions.json`）。
- 已有项目先读 `spec.md`、`tasks.md` 和相关契约，续跑不覆盖已有成果。

## 阶段执行要点

### 阶段 1–2：输入、约束与公共清单

按入口收集原图或画风参考+线框、设计分辨率（宽 × 高 px）与文字功能；调用 `game-ui-specification` 写入样式与页面契约，列出跨页共用元素（`reusable: true`）并写入组件契约。

### 阶段 3–5：页面生成（仅入口 B）

调用 `game-ui-page-generator` 完成锚点页（默认 A/B/C → 选稿 → 细化/采用 → 验收），按需裁出公共参考板（`assets/components/shared-ref/`），再分批生成其余页面（默认每页 1 套）并验收。全部指定页面验收后进入阶段 6。

### 阶段 6：直接拆图层与 1:1 还原

调用 `game-ui-component-breakdown` 按 [direct-layer-splitting.md](../game-ui-component-breakdown/references/direct-layer-splitting.md) 连续完成 6 步：

1. **图层清单**：从底到顶（`zIndex`）规划纯背景（黄金基准图）、可选视差、角色/主 Logo、无文字可复用底板、独立图标（极小图标可宽幅并排）。
2. **AI 原位直拆与直抠**：均匀底板内无遮挡图标优先用 `matte_extract.py --crop-roi` 原像素直抠（0 AI 调用）；需去字或换底时先用 `--crop-pad 32 --crop-only` 裁出局部原图，再**优先直接调用 Agent 自身内置的高保真图生图/拆图层能力**（如内置 `image-generator` / Nano Banana），套用 `layer-bg.txt`（KEEP/REMOVE 清单）与 `layer-element.txt` 做**原位提取**（仅写**通用实体词 + 参考图位置 + 移除项**，严禁自编美术形容词；锁死原位置/尺寸与边缘不动，原图无描边绝不加边；仅输出不透明图时启用 `#FF00FF` 色键），同时把提示词写入 `prompts/`。**严禁**在子代理缺少 `image-generator` 权限时静默降级到偏重绘外部模型（应委派给具备该权限的子代理/会话）。多页同类公共元素只从单基准来源页拆一次存入共享目录（不强行合并异形圆角、不打碎内聚复合弹窗），其余页面跳过重复生图。
3. **自动抠图与 `pad=0` 紧贴裁切**：运行 `scripts/matte_extract.py`（边界泛洪 + 可选 `--no-holes` 内部孔洞保护 + 1–3px 反混合去溢色 + `--pad 0`），宽幅并排图标用 `--split-side-by-side` 自动拆分，输出高清图至 `layers/`。
4. **1px 精确测量**：运行 `scripts/measure_layers.py`（`diff-bg` / `diff-container` / `match-bg` / `check-symmetry`），将位置与宽高误差控制在 ±1px。
5. **真 9-Slice 双目录导出与 `layout.json`**：核对 `zIndex` 重叠顺序、编写 `layout.json`（`schema_version: 3`，含 `layers[]`、可选 `shadow` 柔和投影、`texts[]` 与跨页 `shared_ref`，为可拉伸底板声明 `slice: {"type": "9-slice", "margins" / "margins_ratio": [l, r, t, b]}` 触发真 9-Slice 保角缩放），保留 `layers/`（高清）与 `layers_1to1/`（1:1 实寸）。
6. **三重可视化验收与多页总览 HTML**：运行 `scripts/rebuild_and_verify.py` 生成 `layers_1to1/`、`verification/comparison_side_by_side.png`、`verification/zoom_verify_*.png`、由独立可编辑模板 `templates/verification/rebuilt_preview.html`（支持 `--template` 覆盖）渲染的离线 `verification/rebuilt_preview.html`（内联 `layoutData` 零 CORS，支持**并排 / 叠加 / 卷帘**实时散图拼装与原图对比、双画布同步标框与 Unity/Cocos 坐标检查）与 `verification_report.json`；**多页项目**必须通过 `scripts/asset_library.py build --from-shared-dir <shared_dir> [--shared-manifest <manifest>] --output contracts/asset-library.json` 建共享库、汇总项目根目录多页 v3 `layout.json`，再运行 `scripts/rebuild_and_verify.py --build-overview <layout.json> --out-html verification/all_pages_overview.html --project <project> --shared-library contracts/asset-library.json` 从 `templates/verification/all_pages_overview.html` 渲染多页总览验收台；实际看图检查并在 `tasks.md` 分别记录程序与视觉结论。

> 如用户提供的是已合并雪碧图或明确要求手工网页框选，转用 `game-ui-sprite-sheet-splitter`（旧版/可选模式）。

### 阶段 7：交付、按需引擎导出与严格校验

1. 打包候选项并向用户展示三重验收产物及**可点击的离线 HTML 预览链接**（单页 `verification/rebuilt_preview.html`；多页 `verification/all_pages_overview.html` 及各页 `rebuilt_preview.html`）做**一次交付验收**；收到用户明确批准后，将原话与 `verification_report.json` 中的 `layout_sha256`、`images_sha256` 及包摘要写入 `contracts/approvals.yaml` 的 `delivery`。
2. 用户需要交互式调整 Hierarchy/九宫格切线时，可选启动 `scripts/layout_review_server.py`。
3. 用户需要 Unity / Cocos / Godot 引擎 JSON（或可选 Atlas）时，复用同一 `delivery` 记录调用 `game-ui-asset-pipeline`。
4. 交付前必须通过严格校验，修复所有错误与警告：

```bash
python3 scripts/validate_project.py specs/<project-id> --strict --delivery
```

## 生图与 Subagent 规则

1. **内置高保真生图工具优先，严禁静默降级**：页面生成与直接拆图层默认直接调用 **Agent 自身内置的高保真图生图/拆图层工具**（如内置 `image-generator` / Nano Banana），实际传入参考原图文件，按 `layer-bg.txt` / `layer-element.txt` 规范仅用**通用实体词 + 参考图位置 + 移除项**编写提示词（严禁自编视觉/材质/描边/光影/颜色/形状形容词），并将完整提示词持久化至 `prompts/`。**严禁**在子代理缺少 `image-generator` 权限时静默回退到偏重绘的外部模型（如把原图重画成贴纸风格的外部模型）：无权限的子代理必须将生图步骤**委派给具备内置 `image-generator` 权限的子代理/会话**（如带有 `image-generator` 的 `self` 子代理）。`regenerate_asset.py` / `chatgpt-image-gen` 仅作可选 CLI 封装。
2. **高保真色键兜底优于外部重绘**：若内置高保真生图工具支持原生 Alpha 则直接输出原生透明 PNG；若仅输出不透明图（`.jpg` 或无 Alpha `.png`），**不要换用外部透明重绘模型**，而是直接在提示词中切换为非冲突纯色色键模式（`#FF00FF` + 4 条铁律；用 `regenerate_asset.py` 时传 `--chroma-key "#FF00FF"`），再经 `matte_extract.py` 泛洪/反混合/去溢色/`--pad 0` 抠图并如实记录 `matte_mode: chroma-key`——原图像素保真度远高于外部重绘。禁止把未去底或低质量抠图冒充原生透明。
3. **批量与失败处理**：生图按每批 3–5 张小批次执行，降低并发触发地区/限流错误风险。暂时性失败（超时、繁忙、空返回）等待 5 秒后同参数最多重试 2 次；鉴权/参数错误立即停止，仍失败标 `pending-generation` 并保留提示词，不伪造结果。
4. **Subagent 委派**：主会话负责编排与停顿节点，实际拆图层、抠图、测量、拼接与校验默认委派给 subagent 执行；委派前读取 [SUBAGENT_EXECUTION.zh-CN.md](../../docs/SUBAGENT_EXECUTION.zh-CN.md)，使用最简委派模板，阶段开始/结束更新并读回 `tasks.md`。

## 完成定义

- 设计分辨率、页面范围、原图/参考路径与用户原话已完整登记
- `layers/`（高清 `pad=0`）、`layers_1to1/`（1:1 实寸）、`layout.json` 与 `verification/` 三重验收产物（含支持并排/叠加/卷帘实时散图拼装对比的离线 `rebuilt_preview.html`）齐全，已实际看图核验并向用户提供可点击 HTML 预览链接
- 多页项目已完成 `contracts/asset-library.json`、多页 v3 `layout.json` 与 `verification/all_pages_overview.html`（`--build-overview`），公共素材只拆分一次并可追踪复用；各契约 ID、路径与 SHA-256 一致
- `contracts/approvals.yaml` 覆盖本入口所需停点（入口 A 含源图授权与最终 `delivery`）
- `tasks.md` 分别记录程序核验与视觉检查结论；`validate_project.py --strict --delivery` 无错误无警告
