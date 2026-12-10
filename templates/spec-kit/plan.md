# UI 实施计划

## 项目概览

- 项目 ID：`{{PROJECT_ID}}`
- 目标：
- 当前阶段：

## 阶段

1. 输入：收集已确认原图，或画风参考与每页线稿／线框图；记录设计分辨率、页面清单及文字／功能要求
2. 约束与清单：原图入口从源图提取约束、公共素材并复用用户授权，跳过阶段 3～5；生成入口解析画风与线框，列清单并选锚点页（停）。
3. 锚点页：默认 A／B／C → 选稿（停）→ 细化或直接采用 → 验收（停），回填视觉规则。
4. 公共参考板：从锚点页裁出公共元素、缺的低细节补画，排成带 ID 的参考板；不做最终素材，不单独停顿
5. 其余页面：默认按已选方向每页生成一套；用户要求比较或存在实质设计分歧时才生成多个候选。多候选先选稿（停），再验收（多页可合并）；新发现的公共元素补进参考板新版本。
6. 直接拆图层与 1:1 还原：按 6 步 SOP 执行（合理粒度图层清单 → 内置高保真 `image-generator` 直接拆纯净背景与原生透明/色键前景层，仅写通用实体词+位置+移除项、严禁静默降级到偏重绘外部模型 → `matte_extract.py` 泛洪/反混合/去溢色/`pad=0` 裁切 → `measure_layers.py` 1px 测量与对称校验 → `layers/` + 真 9-Slice 保角缩放 `layers_1to1/` + `layout.json` → `rebuild_and_verify.py` 三重可视化验收与由 `templates/verification/rebuilt_preview.html` 渲染的离线 `rebuilt_preview.html` 并排/叠加/卷帘实时散图拼装对比）；多页项目跨页公共素材按外形真一致原则只从来源页拆一次，通过 `asset_library.py --from-shared-dir` 建 `contracts/asset-library.json`、汇总多页 v3 `layout.json` 并用 `rebuild_and_verify.py --build-overview` 从 `templates/verification/all_pages_overview.html` 渲染 `verification/all_pages_overview.html`
7. 交付与按需导出：展示 `comparison_side_by_side.png`、`zoom_verify_*.png`、**可点击离线 HTML 预览链接**（单页 `verification/rebuilt_preview.html`；多页 `verification/all_pages_overview.html` 及各页 `rebuilt_preview.html`，支持并排/叠加/卷帘实时散图拼装对比）、`layers/` + `layers_1to1/` 与 `layout.json` 做一次交付验收（停）；用户原话与 `verification_report.json` 摘要写入 `delivery`，按需使用可选交互布局编辑或导出引擎 JSON（默认不生成 Atlas），最后跑 `validate_project.py --strict --delivery`

停顿节点以外的步骤展示结果后直接继续。每次确认在 `contracts/approvals.yaml` 追加一条用户原话。

策划三文档、玩家旅程和页面延展按需使用，已有已批准文档继续遵守。

## 屏幕路线

多个界面时，“页面”列与页面契约的 name 按确认顺序使用 `1-主页`、`2-商店` 等编号名称；沿用稳定页面 ID，新增页面接续编号，不自动重编号。

| 顺序 | 页面 ID | 页面 | 模块 | 优先级 | 依赖 | 状态 |
|---:|---|---|---|---|---|---|
| 1 | `home` | 首页 | core | must-have | - | planned |

## 页面变体与候选对比

先记录基准状态及变体差异，生成并验收锚点页候选后冻结设计方向；每个所需状态默认按该方向生成一套，以已选基准原图为实际参考。仅在用户要求比较或存在实质设计分歧时扩展候选。保留基准版本与状态映射；多候选时用代码合成真实图片总览，用户分别决定所需状态，对比图仅供选择。

## 页面生成批次

- 批次 1：
- 批次 2：
- 批次 3：

## 组件拆解范围

- 锚点页：
- 公共素材清单（组件 ID／用途／状态／出现页面）：
- 页面专属组件：

## 质量门禁

- [ ] 设计输入齐全；原图入口的明确授权已登记，生成入口的约束、清单和锚点页已确认
- [ ] 每页源图已有有效批准；生成入口保留用户选稿与验收，明确一次直接采用时可合并决定
- [ ] 生成入口的公共参考板已实际传入其余页面生成；最终公共素材已在各页重生前自检通过
- [ ] 页面确认后才拆图层；非背景层具真实透明通道且严格 `pad=0` 紧贴裁切，完成三列对比、局部放大与离线 `rebuilt_preview.html`（并排 / 叠加 50% 无重影 / 卷帘实时散图拼装对比）视觉检查（旧版雪碧图模式另保留选区人工确认记录）
- [ ] 已生成并向用户交付可点击离线 HTML 预览链接（单页 `verification/rebuilt_preview.html`；多页项目含 `contracts/asset-library.json`、多页 v3 `layout.json` 与 `verification/all_pages_overview.html`）
- [ ] `approvals.yaml` 覆盖全部停顿节点
- [ ] `spec.md` 无阻断性未决事项，样式契约字段完整，页面 ID 与屏幕契约一致
- [ ] 资源均登记到 manifest
- [ ] 校验脚本通过
