# UI 任务清单

每阶段开始、恢复会话、完成拆图层/校验和准备交付时读取并更新本文件。完成项注明真实产物路径后勾选，失败项保留未完成并记录原因与下一步；程序核验与视觉看图结论分开记录。

## 1. 输入与契约

- [ ] [input] 确认设计分辨率（宽 × 高 px）、页面清单、文字/功能要求及入口类型（入口 A：已确认原图；入口 B：画风参考 + 线框图）
- [ ] [spec] 更新 `spec.md`、`contracts/style-contract.yaml` 与 `contracts/screen-contract.yaml`；列出跨页公共元素清单（`reusable: true`）记入 `contracts/component-contract.yaml`
- [ ] [approval] 入口 A 登记源图路径、SHA-256 与用户指定原话（`constraints` / `page-selection` / `page-final`）；入口 B 停下完成 `constraints` 确认
- [ ] [execution] 委派 subagent 时按 `docs/SUBAGENT_EXECUTION.zh-CN.md` 记录执行模型、会话 ID 与写入范围（不委派则注明不适用）

## 2. 页面概念视觉（仅入口 B；入口 A 标为不适用）

- [ ] [page] 锚点页按设计分辨率生成 A/B/C 候选与对比图，停下选稿（`page-selection`）→ 细化或直接采用 → 验收（`page-final`）并回填样式契约
- [ ] [shared-ref] 从已验收锚点页裁出公共参考板（`assets/components/shared-ref/`，无公共元素则跳过）
- [ ] [page] 其余页面默认沿用已选方向各生成一套（需比较时再增候选）并逐页验收（`page-final`）

## 3. 直接拆图层与 1:1 还原（每页，按 SOP 6 步执行）

- [ ] [step1-manifest] 按底到顶 `zIndex` 列出完整图层清单（纯净场景底图 + 角色/艺术字标题 + 去动态文字底板 + 独立图标）；同类公共控件只从单基准源提取 1 份，外形真一致才合并、不打碎内聚复合弹窗、视觉敏感图标不强行打包
- [ ] [step2-split] 均匀底板内无遮挡图标优先用 `matte_extract.py --crop-roi` 原像素直抠（0 AI 调用）；需去字/换底时先 `--crop-pad 32 --crop-only` 局部裁切，再调用自身内置高保真生图工具做**原位提取**（禁止移动/居中/缩放重绘，原图无描边绝不加边；纯背景用 `layer-bg.txt`，前景用 `layer-element.txt` 且仅写**通用实体词 + 参考图位置 + 移除项**；子代理缺权限则委派给具备权限的子代理），提示词保存至 `prompts/components/`
- [ ] [step3-matte] 运行 `scripts/matte_extract.py`（边界泛洪 + 可选 `--no-holes` 内部孔洞保护 + 1–3px 反混合去溢色 + **`--pad 0` 紧贴裁切**；宽幅并排图标用 `--split-side-by-side` 拆分），导出高清透明图至 `layers/`
- [ ] [step4-measure] 运行 `scripts/measure_layers.py` 完成 1px 测量（`diff-bg` / `diff-container` / `match-bg`）及阵列对称性校验（`check-symmetry`）
- [ ] [step5-layout] 核对重叠交界处 `zIndex` 顺序，编写 `layout.json`（`schema_version: 3`，含 `layers[]`、`texts[]`、跨页 `shared_ref`、可拉伸底板的 `slice: {"type": "9-slice", "margins" / "margins_ratio": [l,r,t,b]}` 及可选 `shadow` 柔和投影）
- [ ] [step6-verify] 运行 `scripts/rebuild_and_verify.py` 执行真 9-Slice 保角缩放导出 `layers_1to1/` 与 `verification/`（`comparison_side_by_side.png`、`zoom_verify_*.png`、由 `templates/verification/rebuilt_preview.html` 渲染的离线内联 `rebuilt_preview.html`（支持 `--template` 覆盖与并排 / 叠加 / 卷帘实时散图拼装对比）、`verification_report.json`）
- [ ] [qa-visual] 实际看图完成三重视觉验收：三列对比无缺失/色偏、局部放大无 ±2px 偏移、离线 `rebuilt_preview.html` 并排/叠加（50% 无重影）/卷帘实时散图拼装核验通过、深浅底无品红/黑边色溢、底板无残留文字、`zIndex` 遮挡正确

## 4. 多页共享与可选工具（按需；单页注明不适用）

- [ ] [shared] 多页公共素材用 `scripts/asset_library.py build --from-shared-dir <shared_dir> [--shared-manifest <manifest>] --output contracts/asset-library.json` 登记，核对全部引用页 `shared_ref` 指向同一高清资产；汇总多页 v3 `layout.json` 并运行 `scripts/rebuild_and_verify.py --build-overview <layout.json> --out-html verification/all_pages_overview.html --project specs/{{PROJECT_ID}} --shared-library contracts/asset-library.json` 生成多页离线总览验收台与根级 `verification/verification_report.json`（含 `layout_sha256`、`images_sha256`）；若用户要求中途审核则运行 `shared_resource_review_server.py` 并记 `shared-assets`
- [ ] [optional] 若用户要求交互调整 Hierarchy/九宫格切线，运行 `scripts/layout_review_server.py`；若使用雪碧图模式，更新 `sprite-contract.yaml`

## 5. 交付验收、按需引擎导出与严格校验

- [ ] [register] 同步更新 `contracts/component-contract.yaml` 与 `contracts/asset-manifest.yaml`（真实路径、尺寸、SHA-256、来源链与 `matte_mode`）；失败项标 `pending-generation`
- [ ] [stop] 向用户展示 `comparison_side_by_side.png`、`zoom_verify_*.png`、**可点击离线 HTML 预览链接**（单页 `verification/rebuilt_preview.html`，多页 `verification/all_pages_overview.html` 及各页 `rebuilt_preview.html`，支持并排/叠加/卷帘实时散图拼装与原图对比）、`layers/` + `layers_1to1/` 与 `layout.json` 做**一次交付验收**；批准后按需用 `python3 -m zipfile -c` 打包交付物并按 `verification/verification_report.json` 写入 `contracts/approvals.yaml` 的 `delivery`（`target` 与 `asset` 均为交付包 manifest ID，绑定 `layout_path`、`layout_sha256`、`images_sha256` 与包哈希）
- [ ] [engine] 若用户要求引擎 JSON / 9-slice / 可选 Atlas，复用同一 `delivery` 记录运行 `scripts/export_engine_manifest.py`（按需先跑 `build_sprite_atlas.py`）；未要求则注明不适用
- [ ] [validate] 运行 `python3 scripts/validate_project.py specs/{{PROJECT_ID}} --strict --delivery` 并修复全部错误与警告

## 核验结论与已知限制

- 程序核验（Programmatic）：
- 视觉检查（Visual）：
- 已知限制 / 备注：
