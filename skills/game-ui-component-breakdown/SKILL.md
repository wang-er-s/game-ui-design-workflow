---
name: game-ui-component-breakdown
description: Directly splits approved game UI pages into clean opaque backgrounds and isolated transparent PNG layers using AI image editing, extracts crisp mattes with pad=0 tight cropping, measures 1px coordinates, exports dual layers/ + layers_1to1/ + layout.json, and generates triple visual verification (side-by-side, zoomed crops, offline HTML preview).
---

# 游戏 UI 组件拆解（直接拆图层与 1:1 还原）

将已批准的游戏 UI 原图直接拆分为**纯净场景底图 + 独立透明图层**，按原图坐标与尺寸 **1:1 像素级还原拼接**，输出高清资产、1:1 切图、`layout.json` 及离线可验收 HTML。

默认执行 [直接拆图层与 1:1 还原拼接规范](references/direct-layer-splitting.md) 的 6 步流程；不再要求先做人工网页框选、两轮雪碧图裁切或本机 Patchy 修整。需要局部蒙版修补或处理已有雪碧图时，见文末“可选/旧版模式”。

## 前置门禁

必须读取：

- `contracts/style-contract.yaml`
- `contracts/screen-contract.yaml`
- `contracts/component-contract.yaml`
- `contracts/asset-manifest.yaml`
- 已批准源页面原图

源页面可以是用户明确指定用于拆解/还原的原图，也可以是经生成入口选稿并验收的页面。两种入口均要求对应 manifest 条目 `approved: true`，且 `contracts/approvals.yaml` 已有该页的 `page-final`（原图入口按总控复用用户明确授权，不强迫重新生成）。

## 分类与图层顺序

按从底到顶（`zIndex` 从小到大）规划图层清单：

- `background`：整图纯净场景底图（不透明，移除角色与全部 UI，是后续 `|原图 - 纯背景|` 1px 测量的“黄金基准图”）；需要动效或视差时再拆 `纯远景` + `前景透明层`。
- `character`：独立角色、NPC、宠物、立绘（透明 PNG）。
- `decoration`：独立主 Logo（固定美术字）、角标、光效、底座（注意不要把下方的独立状态标签粘在 Logo 里）。
- `container`：卡片底框、弹窗面板、资源条胶囊、Banner 底框（透明 PNG，**必须去动态文字**）。
- `control`：按钮底板（透明 PNG，**必须去动态文字**；纯图形按钮如设置齿轮/关闭叉号整体保留）。
- `icon`：顶部 HUD 图标、卡片内大图标、按钮小图标、属性徽章（视觉细节敏感的图标应直接从参考原图逐个独立提取，不要强行打包引发画风漂移；仅极简单、完全同风格的微小徽章才按需宽幅大间距并排后拆分）。

## 默认 6 步拆解与 1:1 还原流程

完整参数、算法公式与 8 条避坑速查见 [direct-layer-splitting.md](references/direct-layer-splitting.md)。

### Step 1：原图分析与图层清单规划

1. 读取源图分辨率（如 `1080×1920`），按 `zIndex` 从底到顶列出完整图层清单与语义 ID（遵循 [naming-conventions.md](references/naming-conventions.md)）。
2. 明确每个元素的文字处理：动态文案/数字一律从底板中去除，由 `layout.json` 的 `texts` 独立还原；固定美术字（如主 Logo）整体保留为图形层。
3. 弹窗页只拆最上层弹窗、附属按钮与文字，不拆遮罩后的底页；背景可用原图或去弹窗后的暗化底图。

### Step 2：两级提取（算法直抠零额度优先 + 局部裁切原位拆图）

**优先直接调用 Agent 自身内置的高保真图生图/拆图层工具**（如内置 `image-generator` / Nano Banana），禁止缺权限时静默回退到偏重绘的外部模型（委派给具备 `image-generator` 的子代理/会话）。`regenerate_asset.py` 仅作可选 CLI 封装。

- **Tier 1 — 原图像素直抠（0 AI 调用，失败自动升 Tier 2）**：落在均匀/平滑底板内且无文字遮挡的独立图标，先用 `scripts/matte_extract.py --crop-roi x,y,w,h --key-color auto --pad 0 [--no-holes]` 直取原像素；棋盘格复检若遇渐变边距吃色或撞边（如进度条终点旗）自动调参或升级 Tier 2。
- **Tier 2 — 无损局部裁切 + 单件高清原位提取（`layer-element`，超采样零重绘）**：先用 `matte_extract.py --crop-roi x,y,w,h --crop-pad 32 --crop-only` 裁出局部原图，按裁切宽高比自动选 `1:1` / `16:9` / `4:3` / `3:4` 单独送内置 `image-generator` 按 [layer-element.txt](references/regeneration-prompts/layer-element.txt) 仅传 **(a) 通用实体词 + 位置**（`场景背景`、`弹窗底板`、`按钮底板`、`资源条胶囊`、`卡片底框`、`横幅底框`、`进度条底槽`、`进度条填充`、`开关底板`、`独立图标`、`角色主体`、`艺术字标题`、`徽章标签`、`装饰元素`）与 **(b) 移除项**（严禁自编视觉形容词）：
  - 锁死原位置、大小、圆角与边缘像素不动（原图无深色外框时严禁自动加描边）；
  - 仅原位擦除叠压文字/子图标并按相邻像素补平；
  - 输出原生透明 PNG，或替换为平坦纯色色键（**默认 `#FF00FF`；含紫/粉/大白块/黑白高对比切 `#00FF00`；两者皆含用 `#00FFFF`**，无渐变/无阴影/无溢色）；`<=350px` 控件严禁从整页批处理图直切。
- **纯净背景（`layer-bg`）**：按 [layer-bg.txt](references/regeneration-prompts/layer-bg.txt) 提供 `KEEP` 与 `REMOVE COMPLETELY` 清单（`KEEP` 优先，支持弹窗保留底层 HUD）。
- **批量稳定性**：每批 3–5 张小批次执行；暂时性错误等 5 秒最多重试 2 次，仍失败标 `pending-generation`。

### Step 3：自动抠图、反混合去溢色与 `pad=0` 紧贴裁切

调用 `scripts/matte_extract.py` 处理原图局部（Tier 1）或 AI 输出图层（Tier 2）：

- **边界连通域泛洪（Flood-Fill）**保护主体内部相近色；默认内部纯色种子泛洪清理封闭孔洞（需保留彩色内孔时传 `--no-holes`）；
- **1–3px 边缘向内采样反混合 + 去溢色**彻底消除紫边与浅色偏色；浅色/奶油色控件若默认 `tol=60` 留 1px 浅边，提档 `--tolerance 80–100 --unmix-radius 3 --despill-strength 1.0`；
- **铁律 `--pad 0` 紧贴裁切 + `--min-component-area` 杂点过滤 + 拼前棋盘格 QA 门禁**（详规见 [direct-layer-splitting.md](references/direct-layer-splitting.md#step-3自动抠图边缘反混合去溢色与-pad0-紧贴裁切)）。

### Step 4：1 像素级原图测量

调用 `scripts/measure_layers.py` 按位置分类实测（误差控制在 ±1px，禁用单靠颜色阈值或纯 MAE 模板匹配）：

- **浮在场景背景上的 UI 与角色**：`diff-bg`（`|原图 - 纯净背景|` 差分轮廓 + 水平/垂直中心线 1px 跳变扫描，保留完整深色描边、剔除柔和投影；若因原图暗化/底图提亮使 `--diff-thresh 20` 撑满 ROI，升至 `40–45` 或局部渐变扫边，固定图标按 `layers/` 实图宽高比锁定 `"1:1"`）。
- **均匀底色容器内子控件/小图标**：`diff-container`（`|局部像素 - 容器均匀底色|` 差分 + 中心线 1px 扫描）。
- **前景场景大物件**（如前景小岛）：`match-bg`（在 `01_bg_scene_full.png` 纯净背景上做掩码匹配，避开角色与 UI 遮挡）。
- **阵列元素**（多张卡片、一排按钮/开关/小金币）：`check-symmetry` 校验等宽等高、等步进与左右对称。

### Step 5：真 9-Slice 双目录导出与 `layout.json`

1. 保留双目录：`layers/`（原始高清 `pad=0` 透明图）与 `layers_1to1/`（按原图精确缩放的 1:1 切图）。
2. **真 9-Slice 保角缩放与多尺寸复用**：在 `layout.json` 中为可拉伸底板（按钮底板、弹窗底板、卡片底框、资源条胶囊等）声明 `slice: {"type": "9-slice", "margins": [l, r, t, b]}` 或比例边距 `margins_ratio: [l, r, t, b]` 后，`scripts/rebuild_and_verify.py` 导出 `layers_1to1/` 时会自动执行**真 9-Slice 保角缩放**，避免复用按钮/面板圆角被压扁。同一公共底板/图标若在同一页面出现多种尺寸，在 `layers_1to1/` 按使用尺寸分别导出唯一文件名（如 `06` / `06b`、`13` / `13b` / `13c`），`hires_file` / `shared_ref` 指向同一高清源图。
3. 核对所有重叠交界处的 `zIndex` 前后顺序（避免下层标签盖住上层 Logo 等反向遮挡）；悬浮按钮/弹窗如需还原原图柔和投影，保持散图 PNG 无投影，在 `layout.json` 对应层加可选 `"shadow": {"offsetX": 0, "offsetY": 6, "blur": 12, "color": "rgba(0,0,0,0.22)"}`。
4. 编写 `layout.json`（`schema_version: 3`，左上角原点，记录 `canvas`、`source`、`layers[]` 与 `texts[]`），详见 [direct-layer-splitting.md](references/direct-layer-splitting.md#step-5双目录导出与-layoutjson-规范)。

### Step 6：自动拼接、三重可视化验收与离线 HTML 交付

运行 `scripts/rebuild_and_verify.py` 自动生成 `layers_1to1/` 与全部验收产物，并逐项实际看图检查：

1. **`verification/comparison_side_by_side.png`**：三列并排（原图 | 纯透明 PNG 无字拼接 | 拼接 + 文字层）。
2. **`verification/zoom_verify_*.png`**：顶部资源条、细按钮、小图标等关键区域 1:1 放大上下对照，排查 ±2px 以上偏差。
3. **`verification/rebuilt_preview.html`（单页必交）**：从可独立编辑的模板 `templates/verification/rebuilt_preview.html` 渲染生成（支持可选 `--template <path>` 覆盖），离线单页 HTML（`layoutData` 内联写入 `<script>`，零 `fetch()` CORS 问题），内置 **3 种实时散图拼装与原图对比模式**——**`并排对比`**（左原图 / 右按 `layout.json` 实时拼装 `layers_1to1/*.png`）、**`叠加对比`**（`0%–100%` 原图透明度滑块，`50%` 无重影即像素对齐）与 **`卷帘对比`**（`0%–100%` 可拖拽分割线），并支持双画布同步悬停/点击标框、逐层开关、公共图标亮与 Unity/Cocos 坐标查看。
4. 记录 `verification/verification_report.json` 中的程序指标及视觉检查结论到 `tasks.md`；将资产路径、SHA-256、尺寸与来源登记到 `component-contract.yaml` 与 `asset-manifest.yaml`；并在交付汇报时向用户提供**可点击的离线 HTML 预览链接**（单页 `verification/rebuilt_preview.html`，多页另见下节 `verification/all_pages_overview.html`）。

## 多页项目的公共素材复用、拆分粒度与总览验收台

跨两个及以上页面出现的共用元素（按钮底板、货币图标、关闭按钮、顶部资源条等）：

1. **公共图单基准源与合理拆分粒度规则**：
   - **同类公共控件只从单基准源提取 1 份**：跨页共用的绿/橙/蓝/紫按钮、金币、视频图标、弹窗、Banner 等只选画得最清晰的一个来源页拆分 1 份高清公共图，靠真 9-Slice 全项目复用，不再为每页拆出重复近似变体。
   - **外形真一致才合并**：若存在结构截然不同的异形变体（如纯小圆角矩形 vs 全半圆胶囊），再分拆变体；
   - **不把内聚复合弹窗/面板过度打碎**：例如带有整体弧形顶栏、一体化四角装饰叶/花边的弹窗，应作为**一整块复合弹窗底板**直接提取，不要拆成 4 个独立 AI 生图零件导致接缝与光影失配。
   - **视觉敏感图标直取原图**：细节或风格敏感的独立图标优先直接算法直抠或逐个原位局部提取，不强行打包进同一提示词导致风格漂移。
2. **生成入口阶段 4（公共参考板，可选）**：锚点页验收后，用代码裁出公共元素排成参考板存入 `assets/components/shared-ref/`，仅用于保持后续页面生成风格一致，不做最终素材。
3. **拆图层阶段一次拆分、全项目复用**：
   - 在清单中标为 `reusable: true`，只从画得最清晰完整的来源页（或锚点页）拆分一次高清图，存入公共目录（如 `assets/shared/layers/`）并用 `scripts/asset_library.py build --from-shared-dir assets/shared/layers [--shared-manifest shared_manifest.json] --output contracts/asset-library.json` 直接建库登记（无需旧版 `sprite-manifest.yaml`）。
   - 其余页面在 Step 2 **跳过重复生成**该公共素材；仅在 Step 4 实测它在本页的 `x, y, width, height`，在 `pages/<page-id>/layout.json` 中用 `shared_ref` 指向同一公共 ID 并声明 `slice`（`9-slice`），由 `rebuild_and_verify.py`（通过 `--shared-dir` 或 `--project` 自动定位 `assets/shared/layers/`）按真 9-Slice 保角缩放生成本页对应的 `pages/<page-id>/layers_1to1/`（同页多实例需使用唯一 `file` 名称，防止同名不同尺寸覆盖）。
   - 能用独立半透明暗色遮罩表达弹窗变暗时，复用同一底图加遮罩层，不重复复制暗化 PNG。
4. **多页总览离线 HTML 验收台（多页必交）**：
   - 汇总项目根目录多页 v3 索引 `layout.json`（列出各页 `page_id` 与 `layout_path`），运行：
     ```bash
     python3 scripts/rebuild_and_verify.py \
       --build-overview specs/<project-id>/layout.json \
       --out-html specs/<project-id>/verification/all_pages_overview.html \
       --project specs/<project-id> \
       --shared-library specs/<project-id>/contracts/asset-library.json
     ```
   - 从独立可编辑模板 `templates/verification/all_pages_overview.html`（支持可选 `--template <path>` 覆盖）渲染生成单文件离线 **`verification/all_pages_overview.html`**（含 `页面实时拼装对比` 并排/叠加/卷帘 3 模式与 `公共散图池` 跨页高亮跳转），交付时将可点击的 `verification/all_pages_overview.html`（及各页 `rebuilt_preview.html`）链接交给用户验收。
5. **可选中途审核**：多页项目若用户希望先集中审核公共素材再拆其余页面，可按 [shared-resource-review.md](references/shared-resource-review.md) 启动编号对比页（默认通过、只标拒绝项与备注）；单页或快速拆图项目无需此中途停顿。

## 可选 / 旧版模式

- **局部蒙版修补与手动修整**：只需在原图局部去字/去物件而不整层拆分，或需要蒙版编辑/外轮廓修整时，见 [restoration-workflow.md](references/restoration-workflow.md)。
- **交互式层级与九宫格编辑**：需调整 GameObject 父子分组、九点锚点或拖拽九宫格切线时，可启动 [layout-review.md](references/layout-review.md) 中的 `scripts/layout_review_server.py`。
- **已有雪碧图自动切图 / 手工网页选区**：输入为合并雪碧图或用户明确要求在网页手工框选时，调用 [game-ui-sprite-sheet-splitter](../game-ui-sprite-sheet-splitter/SKILL.md)。

## 验收标准

- `layers/` 与 `layers_1to1/` 文件完整，全部非背景层具真实 Alpha 通道且严格 `pad=0` 紧贴裁切
- 动态文字已从可复用底板中清除干净，无乱码、残影、品红/背景色溢色或封闭孔洞残留
- `comparison_side_by_side.png`、`zoom_verify_*.png` 与离线 `rebuilt_preview.html`（并排 / 叠加 / 卷帘实时散图拼装对比，50% 叠加无重影）均经实际看图验证；多页项目同步产出 `contracts/asset-library.json`、多页 v3 `layout.json` 与 `verification/all_pages_overview.html`，交付时向用户提供可点击 HTML 预览链接
- `zIndex` 遮挡顺序与原图完全一致；阵列元素通过对称性校验
- `component-contract.yaml`、`asset-manifest.yaml` 与 `tasks.md` 同步登记真实路径、尺寸、SHA-256 与来源链；工具不可用时标 `pending-generation`，不得伪造透明图
