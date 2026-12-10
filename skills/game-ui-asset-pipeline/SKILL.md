---
name: game-ui-asset-pipeline
description: Exports deterministic engine JSON handoff manifests for Unity, Cocos, Godot, or generic consumers directly from layout.json and transparent PNG layers, with optional 9-slice metadata and optional sprite atlas packing. Use when users explicitly request 9-slice configuration, engine JSON export, or atlas packing.
---

# 游戏 UI 9-Slice、Atlas 与引擎交付（按需）

将已验收的透明图层 PNG（`layers_1to1/` 或 `layers/`）与 `layout.json` 转换为确定性的引擎 JSON 交付清单，并按需打包 Atlas。本技能不执行像素识别，也不声称生成原生引擎工程文件（`.tscn` / `.tres` / `.meta` / `.prefab`）。

## 前置条件

满足以下任一已验收输入即可，**不再强制要求旧版 `sprite-contract.yaml` 或 `layout_review_server.py` 网页点击**：

- **直接拆图层交付（默认）**：已生成 `layers/`、`layers_1to1/`、`layout.json`（`schema_version: 3`）及 `verification/verification_report.json`，且用户已完成最终交付验收（`contracts/approvals.yaml` 含匹配当前 `layout_sha256`、`images_sha256` 的 `source: user` `delivery` 记录）。
- **旧版/交互布局交付（兼容）**：已完成 `sprite-contract.yaml`（`approved`）与 `layout.json`（`schema_version: 2`）及匹配的用户交付验收或旧网页确认。

## 9-Slice 切图元数据（可选）

可拉伸底板（按钮、面板、弹窗、进度条、资源条胶囊）在引擎中建议开启九宫格，只需保留单张高清底图即可多尺寸复用：

- `9-slice`：按钮、面板、弹窗、进度条；`margins` 在 `layout.json` 与契约中统一使用 `[left, right, top, bottom]`（源 PNG 像素，满足 `left + right < width`、`top + bottom < height`）。
- `full`：卡片、角色、徽章、背景。
- `1:1`：图标、货币。
- `tile`：可重复纹理。

如需可视化拖拽 9-slice 切线或调整 GameObject 父子层级与九点锚点，可按需启动 `scripts/layout_review_server.py specs/<project-id>`（见 [layout-review.md](../game-ui-component-breakdown/references/layout-review.md)）。

## 坐标系换算约定（Unity UGUI / Cocos Creator）

SOP `layout.json`（`schema_version: 3`）默认以**画布左上角为 `(0, 0)`、Y 轴向下**（宽 $W$，高 $H$）。导入中心锚点、Y 轴向上的引擎（Unity UGUI / Cocos Creator）时：

```text
anchoredX = centerX - W / 2 = (x + width / 2) - W / 2
anchoredY = H / 2 - centerY = H / 2 - (y + height / 2)
sizeDelta = (width, height)
```

- Unity 9-slice `border` 顺序为 `[left, bottom, right, top]`（导出器自动从 `[left, right, top, bottom]` 转换）。
- v2 Hierarchy `layout.json` 中带九点锚点 `anchor: [ax, ay]` 的节点，导入 Unity 时为 `anchorMin = anchorMax = pivot = [ax, 1 - ay]`、`anchoredPosition = [posX, -posY]`、`sizeDelta = [width, height]`。

## 导出引擎 JSON（推荐独立 PNG 模式）

默认无需打包 Atlas：在 `contracts/export-contract.yaml` 中设置 `source_atlas_id: null`，指定目标引擎（`unity` / `cocos` / `godot` / `generic`）与 `layout_path: layout.json`，然后执行：

```bash
python3 scripts/export_engine_manifest.py specs/<project-id> --force
```

- 导出器会校验用户 `delivery` 验收记录与当前 `layout.json` 及图片哈希一致；缺少匹配用户验收或文件变动时拒绝导出（`--force` 不跳过验收检查，`source: test` 不放行）。
- 支持的清单格式：
  - **Unity JSON**：单图 `spriteMode: Single`（或 Atlas `Multiple`）、rect、pivot、border、pixelsPerUnit，及完整 `layout`（含换算后的 `anchoredX` / `anchoredY` / `sizeDelta` 与 `texts`）。
  - **Cocos JSON**：frame rect、original size、cap insets 与 `layout`。
  - **Godot JSON**：texture、region、patch margins 与 `layout`。
  - **Generic JSON**：图层、文字与元数据清单。

## 可选：打包 Sprite Atlas

仅当用户明确要求将独立透明 PNG 合并成图集（Atlas）时执行：

1. 配置 `contracts/atlas-contract.yaml`（不旋转、透明 PNG、可选 2 的幂尺寸与 padding）。
2. 运行打包并人工检查无重叠、无裁断、无透明污染：

```bash
python3 scripts/build_sprite_atlas.py specs/<project-id> --force
```

3. 人工确认无误后将 `atlas-contract.yaml` 状态设为 `approved`，再在 `export-contract.yaml` 指向该 `source_atlas_id` 并重新运行 `export_engine_manifest.py`。

## 完成定义

- 使用 Atlas 时：`atlas-contract.yaml` 为 `approved`，且 Atlas PNG 与 JSON 存在并通过人工检查
- `export-contract.yaml` 为 `approved`，目标引擎 JSON 存在且可解析
- 引擎 JSON 的图层、文字、9-slice 边距与验收版 `layout.json` 一致，独立 PNG 随包交付
- 不得宣称已生成原生引擎工程文件；`python3 scripts/validate_project.py specs/<project-id> --strict --delivery` 无错误
