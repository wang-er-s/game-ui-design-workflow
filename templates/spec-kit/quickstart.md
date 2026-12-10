# 项目复现与验收

## 项目

- 项目 ID：`{{PROJECT_ID}}`
- 当前可交付版本：
- 本次范围（做到哪个阶段、哪些阶段不适用及原因）：

## 输入

- 需求文件：`spec.md`（已确认原图，或画风参考与线稿／线框图；页面清单、设计分辨率和用户原始说明）
- 研究记录：`research.md`
- 视觉契约：`contracts/style-contract.yaml`
- 页面契约：`contracts/screen-contract.yaml`
- 组件契约：`contracts/component-contract.yaml`
- 确认记录：`contracts/approvals.yaml`
- 策划文档（按需，未启用时写“未启用”）：`gdd.md`、`prd.md`、`interaction.md`

## 复现步骤

不在本次范围内的步骤写明“不适用”，不要照做。

1. 安装仓库中的技能，让 Agent 读取 `spec.md`、`research.md`、`plan.md`、`tasks.md` 与 `contracts/`。
2. 明确入口：已确认原图提取约束并复用用户授权，跳过步骤 3～5；画风与线稿入口先解析约束、公共素材清单及锚点页，请用户确认后继续。
3. 锚点页默认生成 A／B／C，用户选稿后细化或直接采用并验收；其余页面默认按已选方向各生成一套，只有需要比较时才增加候选。
4. 清单不为空时从锚点页裁出公共参考板，保存到 `assets/components/shared-ref/`，不单独确认。
5. 其余页面按批带锚点页和参考板生成；有多个候选才单独选稿，最终页面仍需用户验收，多页可合并一次确认。
6. 源页面确认后，执行直接拆图层 6 步 SOP：规划图层清单 → AI 原位直接拆纯背景与透明/色键前景 → `matte_extract.py --pad 0` 抠图 → `measure_layers.py` 1px 测量 → `rebuild_and_verify.py` 导出 `layers/` + `layers_1to1/` + v3 `layout.json`（含真 `9-slice` 与 `texts[]`）并产出三重验收产物与离线 `rebuilt_preview.html`（多页项目另运行 `asset_library.py --from-shared-dir` 与 `rebuild_and_verify.py --build-overview` 生成 `all_pages_overview.html`）。
7. 向用户展示对比图与可点击离线 HTML 预览链接一次完成交付验收。用户明确批准后，按 `verification/verification_report.json` 在 `contracts/approvals.yaml` 的 `delivery` 记录绑定交付包哈希和 `layout_sha256` / `images_sha256`；按需用 `export_engine_manifest.py` 导出引擎 JSON。内容变化后旧验收失效。

## 校验

```bash
python3 scripts/validate_project.py specs/{{PROJECT_ID}}
```

- 校验结果（错误、警告及处理）：

## 人工验收

只勾选本次范围内的条目，其余标“不适用”。

- [ ] 画面比例与安全区正确
- [ ] 主操作清晰且信息层级稳定
- [ ] 色彩、材质、光源、描边和圆角一致
- [ ] 中文清晰，无乱码和错误商标
- [ ] 每个停顿节点的确认已记入 `contracts/approvals.yaml`
- [ ] 公共素材在各页直接复用，没有重复导出
- [ ] 组件无粘连、无脏边、无意外裁切
- [ ] 非背景组件满足透明背景要求
- [ ] 最终素材按尺寸叠回原页面后位置和外观一致
- [ ] PNG 压缩包可以解压且包含 manifest
- [ ] 已启用的策划文档与页面一致

## 已知限制

-
