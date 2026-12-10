# Game UI Factory v2 架构（已演进至直接拆图层 SOP）

Factory v2 架构将仓库从“单页概念图生成”扩展为可验证的 UI 资产交付流水线。当前默认主路径已升级为 **AI 直接拆图层 + 跨平台 Python 自动化抠图/1px 测量/三重验收**；原有的雪碧图切图、9-slice、Atlas 与引擎 JSON 清单保留为可选/按需模块。

## 流水线

```text
需求与参考图（或直接提供已确认原图）
→ style-contract + screen / component contracts
→ [可选] 锚点页 A/B/C 与其余页面生成验收
→ AI 直接拆图层（纯净背景层 + 原生透明/色键前景层）
→ matte_extract.py（边界/孔洞泛洪 + 1-3px 反混合去溢色 + pad=0 紧贴裁切）
→ measure_layers.py（|原图-纯背景| + 中心线 1px 扫描 / 容器差分 / 对称校验）
→ rebuild_and_verify.py（layers/ + layers_1to1/ + layout.json + 三重可视化验收 + 离线 rebuilt_preview.html 并排/叠加/卷帘实时散图拼装）
→ [多页] asset_library.py --from-shared-dir → 多页 v3 layout.json → rebuild_and_verify.py --build-overview → verification/all_pages_overview.html
→ 一次用户交付验收（展示对比图与可点击离线 HTML 预览链接，绑定 layout_sha256 & images_sha256）
→ [按需] 9-slice / 可选 Atlas / Unity・Cocos・Godot JSON handoff
```

*(旧版合并雪碧图切图 `split_sprite_sheet.py` 与手工网页选区 `sprite_review_server.py` 保留为可选/旧版模式。)*

## 九层能力映射

1. **Design**：Spec-Kit 契约与 `style-contract.yaml`（含 Design Tokens）
2. **Component & Direct Layer Split**：`component-contract.yaml` + `layer-bg` / `layer-element` 提示词模板（内置高保真 `image-generator` 优先、严禁自编美术形容词、仅提供通用实体词+位置+移除项、支持原生 Alpha 与非冲突色键 4 铁律）+ 合理粒度多页共享库 `asset_library.py`（外形真一致才合并、不打碎内聚复合弹窗、支持 `--from-shared-dir` / `--shared-manifest` 直接构建 `contracts/asset-library.json`）
3. **Matte & Vision**：`matte_extract.py`（连通域泛洪保护、严格封闭孔洞清理、1–3px 反混合去溢色、`pad=0` 紧贴裁切与并排图标拆分）+ `measure_layers.py`（`|orig - pure_bg|` + 中心线 1px 扫描、容器底色差分、纯背景掩码匹配、阵列对称校验）
4. **1:1 Rebuild & Verification**：`rebuild_and_verify.py` 支持**真 9-Slice 保角缩放**（`slice.margins` / `margins_ratio`）产出 `layers/` + `layers_1to1/` + `layout.json`（v3）+ 三列对比图、局部放大图与从独立可编辑模板 `templates/verification/rebuilt_preview.html` / `all_pages_overview.html`（支持 `--template` 覆盖）渲染的离线 `rebuilt_preview.html`（内联 `layoutData` 零 CORS、并排/叠加/卷帘实时散图拼装与原图对比、双画布同步标框与 Unity/Cocos 坐标）；多页项目通过 `--build-overview` + `--out-html` + `--project` + `--shared-library` 生成单文件 `verification/all_pages_overview.html`（含页面实时拼装对比与公共散图池跨页跳转）并在交付时提供可点击 HTML 链接
5. **Sprite Splitter（可选/旧版）**：`split_sprite_sheet.py` 支持合并雪碧图切片、ZIP 打包与可选网页选区
6. **NinePatch（按需）**：元数据与合法性校验 + 可选 `layout_review_server.py` 切线可视化编辑；自动像素推断属路线图
7. **Atlas（按需）**：`build_sprite_atlas.py` 确定性、不旋转 PNG + JSON 打包（默认不生成，引擎可直接消费独立 PNG）
8. **Engine Export（按需）**：`export_engine_manifest.py` 导出 Unity / Cocos / Godot / Generic JSON（含中心锚点 Y 向上坐标换算与 9-slice border 转换）
9. **Design Token**：扩展现有 `style-contract.yaml`，不建立平行体系

## 单一事实来源

- 全局视觉：`contracts/style-contract.yaml`
- 页面结构：`contracts/screen-contract.yaml`
- 组件语义、跨页复用与切图方式：`contracts/component-contract.yaml`
- 资产路径、版本、尺寸与哈希：`contracts/asset-manifest.yaml`
- 用户审批与交付哈希快照：`contracts/approvals.yaml`
- 1:1 最终坐标、层级 `zIndex` 与文字层：`layout.json`
- 可选雪碧图/图集/引擎目标：`sprite-contract.yaml`、`atlas-contract.yaml`、`export-contract.yaml`

## 9-slice 与引擎交付边界

- 9-slice `margins` 在 `layout.json` 与契约中统一为 `[left, right, top, bottom]`（四值非负、左右之和小于宽、上下之和小于高）；导出 Unity 时自动转换为 `[left, bottom, right, top]`。
- `export_engine_manifest.py` 支持 `source_atlas_id: null` 直接导出独立 PNG 清单（Unity / Cocos / Godot / Generic）或配合可选 Atlas 导出。
- 引擎 JSON 属于确定性交付清单（handoff），不调用引擎 SDK，不创建原生 `.tres`、`.tscn`、`.meta`、`.prefab` 或 SpriteAtlas 工程文件。

完整轻量示例见 [Factory v2 商店案例](../examples/factory-v2-shop/README.md)。
