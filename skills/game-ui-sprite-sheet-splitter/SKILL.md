---
name: game-ui-sprite-sheet-splitter
description: Optional/legacy sprite-sheet splitting and manual web region review tool. Splits a combined sprite sheet or side-by-side icon strip into individual transparent PNG elements, supports optional interactive region review, writes crop metadata, validates dimensions/alpha, and packages PNG files into a ZIP archive.
---

# 游戏 UI 雪碧图拆分与 PNG 打包（可选 / 旧版模式）

> **模式说明**：标准整页拆图层请优先使用 `game-ui-component-breakdown` 的[直接拆图层与 1:1 还原流程](../game-ui-component-breakdown/references/direct-layer-splitting.md)（无需手工网页框选与两轮雪碧图切图）。本技能仅用于以下场景：
> 1. 输入是**已合并的多元素雪碧图**，需要自动按连通域切成单元素透明 PNG；
> 2. 用户**明确要求**在本地网页手工框选切分或整理旧版选区项目；
> 3. 将最终透明 PNG 资产与 manifest 打包成可下载 ZIP。

## 前置条件

读取（按实际存在）：

- `contracts/component-contract.yaml`
- `contracts/asset-manifest.yaml`
- `contracts/sprite-contract.yaml`（存在时）

输入雪碧图必须是实际存在的图片文件；单元素最终 PNG 默认不含动态普通文字（艺术字/Logo 例外）。

## 快速路径 1：直接自动拆分雪碧图 / 打包 ZIP

适用于元素互不接触、背景为透明或均匀纯色的组件合图：

```bash
python3 scripts/split_sprite_sheet.py <source.png> \
  --output-dir <project>/assets/sprites/<pack-id>/items \
  --zip <project>/packages/<pack-id>-png.zip \
  --mode auto \
  --prefix <pack-id> \
  --trim-transparent --padding 0
```

- 语义映射 YAML（避免最终交付 `element-001.png`）：通过 `--mapping mappings/<pack-id>.yaml` 绑定 `semantic_name`、`component_id`、`category`、`state` 与 `slice`（命名遵循 [naming-conventions.md](../game-ui-component-breakdown/references/naming-conventions.md)，9-slice 遵循 [slice-rules.md](references/slice-rules.md)）。
- **宽幅并排生成的小图标（2–4 个水平排布）**且带色键背景时，更推荐使用 `scripts/matte_extract.py --split-side-by-side <N> --names id1,id2 --pad 0`，一步完成泛洪抠图、反混合去溢色、`pad=0` 紧贴裁切与语义命名。

### 裁边与 `padding` 规则

- **用于 1:1 还原拼接时必须 `--padding 0`**（`pad=0` 紧贴非透明像素裁切，避免透明留白挤占实测框导致图标偏小）。
- 仅在宽松组件包或后续打包 Atlas 需要安全边时，才显式指定 `--padding 4` 或 `--padding 8`。
- 不再强制要求本机 `/Applications/Patchy.app` 修尺寸；1:1 缩放统一由 `scripts/rebuild_and_verify.py` 跨平台完成。

### 常用检测参数微调

- 元素被拆碎：`--connect-gap 6`
- 多个元素粘连：`--connect-gap 0`
- 背景残留：`--mode background --background-tolerance 16`
- 浅色组件被误删：`--background-tolerance 8`
- 小图标被过滤：`--min-area 16`
- 覆盖已有输出：`--force`（不得静默覆盖已批准包）

## 快速路径 2：可选手工网页选区审核（Legacy / 复杂手工切分）

仅当用户明确要求手工框选、去重或维护旧版 `sprite-regions.json` 时执行：

1. 自动检测草稿：`python3 scripts/split_sprite_sheet.py <source.png> --review-output <project>/sprite-regions-draft.json`
2. 轻量去重与同图复用预处理：
   ```bash
   python3 scripts/dedupe_sprite_regions.py <project>/sprite-regions-draft.json \
     --output <project>/sprite-regions-clean-v1.json \
     --report <project>/sprite-regions-dedupe-v1.json
   python3 scripts/prepare_sprite_reuse.py <source.png> <project>/sprite-regions-clean-v1.json \
     --output <project>/sprite-regions-reuse-v1.json \
     --report <project>/sprite-reuse-report-v1.json
   ```
3. 启动本地选区服务，由用户在网页调整并点击“确认完成”（服务写入 `reviewed_by: user`；agent 不得代点）：
   ```bash
   python3 scripts/sprite_review_server.py <source.png> \
     --draft <project>/sprite-regions-reuse-v1.json \
     --regions <project>/sprite-regions.json
   ```
   - 多页项目使用 `--pages <project>/review-pages.json` 与 `scripts/asset_library.py` 维护 `asset-library.json`；各框支持 `export`、`shared: true`、`exclude + asset_ref/library_ref`、`text-remove`、`text-keep`。
4. 确认后按选区切图：
   ```bash
   python3 scripts/split_sprite_sheet.py <source.png> \
     --regions <project>/sprite-regions.json \
     --output-dir <project>/assets/sprites/<pack-id>/items \
     --zip <project>/packages/<pack-id>-png.zip
   ```
   - 切图脚本会校验 `confirmation` 摘要与源图一致，防止误用过期选区。

## 契约与人工验收

使用本技能导出雪碧图切片包时，更新 `contracts/sprite-contract.yaml` 与 `contracts/asset-manifest.yaml`，并检查：

- 每张 PNG 只含一个完整元素，无裁断、无粘连、无文字残影、无白边/色边污染
- 文件名使用稳定语义名（禁止 `element-001.png`），坐标与尺寸与 manifest 一致
- `review.text_free: true`，ZIP 可正常解压，项目严格校验通过

如需进一步打包 Atlas 或导出引擎 JSON，调用 `game-ui-asset-pipeline`。
