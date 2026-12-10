# 直接拆图层 v3 工作流架构

本仓库已收敛为 **v3 直接拆图层与 1:1 还原交付管线**，覆盖概念生图、AI 原位直接拆图层、跨平台自动抠图/1px 测量/真 9-Slice 三重验收与引擎 JSON 清单导出。

## 流水线

```text
需求与参考图（或直接提供已确认原图）
→ style-contract + screen / component contracts
→ [可选] 锚点页 A/B/C 与其余页面生成验收
→ AI 直接拆图层（纯净背景层 + 原生透明/色键前景层）
→ matte_extract.py（边界/孔洞泛洪 + 1-3px 反混合去溢色 + pad=0 紧贴裁切）
→ measure_layers.py（|原图-纯背景| + 中心线 1px 扫描 / 容器差分 / 对称校验）
→ rebuild_and_verify.py（layers/ + layers_1to1/ + layout.json v3 + 三重可视化验收 + 离线 rebuilt_preview.html）
→ [多页] asset_library.py --from-shared-dir → 多页 v3 layout.json → rebuild_and_verify.py --build-overview → verification/all_pages_overview.html
→ 一次用户交付验收（绑定 verification_report.json 中 layout_sha256 & images_sha256）
→ [按需] 9-slice / Atlas / Unity・Cocos・Godot・Generic JSON handoff
```

## 模块映射

1. **Design**：Spec-Kit 契约与 `style-contract.yaml`（含 Design Tokens）
2. **Direct Layer Split**：`component-contract.yaml` + `layer-bg` / `layer-element` 提示词模板（内置 `image-generator` 优先、通用实体词 + 位置 + 移除项）+ 多页共享库 `asset_library.py`（支持 `--from-shared-dir` / `--shared-manifest`）
3. **Matte & Vision**：`matte_extract.py` + `measure_layers.py`
4. **1:1 Rebuild & Verification**：`layout_utils.py` + `rebuild_and_verify.py`（真 9-Slice、`rebuilt_preview.html`、`all_pages_overview.html` 与 `verification_report.json`）
5. **Atlas（按需）**：`build_sprite_atlas.py` 从 v3 `layout.json` 打包不旋转 RGBA Atlas
6. **Engine Export（按需）**：`export_engine_manifest.py` 导出 Unity / Cocos / Godot / Generic JSON（与 `rebuild_and_verify.py` 共用 `compute_nine_slice_target_margins`，不生成原生引擎工程文件）

## 单一事实来源

- 全局视觉：`contracts/style-contract.yaml`
- 页面结构：`contracts/screen-contract.yaml`
- 组件语义与复用：`contracts/component-contract.yaml`
- 资产路径、版本、尺寸与哈希：`contracts/asset-manifest.yaml`
- 用户审批与交付哈希快照：`contracts/approvals.yaml`
- 1:1 最终坐标、层级 `zIndex` 与文字层：`layout.json`（v3）
- 按需图集/引擎目标：`atlas-contract.yaml`、`export-contract.yaml`

完整轻量 v3 示例见 [v3 直接拆图层示例](../examples/v3-direct-split-demo/layout.json)。
