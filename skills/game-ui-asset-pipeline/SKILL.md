---
name: game-ui-asset-pipeline
description: Exports deterministic engine JSON handoff manifests for Unity, Cocos, Godot, or generic consumers directly from layout.json and transparent PNG layers, with optional 9-slice metadata and optional sprite atlas packing. Use when users explicitly request 9-slice configuration, engine JSON export, or atlas packing.
---

# 游戏 UI 9-Slice、Atlas 与引擎交付（按需）

将已验收的透明图层 PNG（`layers_1to1/` 或 `layers/`）与 `layout.json` 转换为确定性的引擎 JSON 交付清单，并按需打包 Atlas。本技能不执行像素识别，也不声称生成原生引擎工程文件（`.tscn` / `.tres` / `.meta` / `.prefab`）。

## 前置条件

已生成 `layers/`、`layers_1to1/`、`layout.json`（`schema_version: 3`）及 `verification/verification_report.json`，且用户已完成最终交付验收（`contracts/approvals.yaml` 含匹配当前 `layout_sha256`、`images_sha256` 的 `source: user` `delivery` 记录）。

## 9-Slice 切图元数据（可选）

可拉伸底板（按钮、面板、弹窗、进度条、资源条胶囊）建议在 `layout.json` 开启 `9-slice`，只需保留单张高清底图即可多尺寸复用：

- `9-slice`：按钮、面板、弹窗、进度条；`margins` 统一为 `[left, right, top, bottom]`（或 `margins_ratio`）。`export_engine_manifest.py` 与 `rebuild_and_verify.py` 共享完全一致的 9-slice 缩放算法，自动换算为 `1:1` 实寸边距。
- `full`：卡片、角色、徽章、背景。
- `1:1`：图标、货币。
- `tile`：可重复纹理。

## 坐标系换算约定（Unity UGUI / Cocos Creator）

`layout.json`（`schema_version: 3`）以**画布左上角为 `(0, 0)`、Y 轴向下**（宽 $W$，高 $H$）。导入中心锚点、Y 轴向上的引擎时：

```text
anchoredX = centerX - W / 2 = (x + width / 2) - W / 2
anchoredY = H / 2 - centerY = H / 2 - (y + height / 2)
sizeDelta = (width, height)
```

- Unity 9-slice `border` 顺序为 `[left, bottom, right, top]`（导出器自动从 `[left, right, top, bottom]` 转换）。

## 导出引擎 JSON（推荐独立 PNG 模式）

默认无需打包 Atlas：在 `contracts/export-contract.yaml` 中设置 `source_atlas_id: null`，指定目标引擎（`unity` / `cocos` / `godot` / `generic`）与 `layout_path: layout.json`，然后执行：

```bash
python3 scripts/export_engine_manifest.py specs/<project-id> --force
```

- 导出器会校验用户 `delivery` 验收记录与当前 `layout.json` 及图片哈希一致；缺少匹配用户验收或文件变动时拒绝导出（`--force` 不跳过验收检查，`source: test` 不放行）。
- 支持的清单格式：
  - **Unity JSON**：单图 `spriteMode: Single`（或 Atlas `Multiple`）、rect、pivot、border、pixelsPerUnit，及完整 `layout`（含 `groups`、`parent`、`anchor`、相对父节点的 `anchoredX` / `anchoredY` / `sizeDelta` / `offsetMin` / `offsetMax` 与 `texts`）。若 `texts[]` 引用了位图艺术字（`"font": "<font_id>"`），清单顶层会自动附带 `bitmapFonts`（`.fnt` / `.png` / `.tp.json` 相对路径）。配套 Unity Editor 导入器见 `unity/Editor/GameUiWorkflowImporter.cs`（放入 Unity 工程 `Assets/Editor/`，通过菜单 `Tools > Game UI Workflow > Import Unity JSON...` 或 `-executeMethod GameUiWorkflow.GameUiWorkflowImporter.ImportFromCommandLine` 自动写入 `spriteBorder`、将 `.fnt` 导入为 Color Bitmap `TMP_FontAsset`、按目录树嵌套节点并应用真实锚点生成 UGUI `.prefab`）。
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
