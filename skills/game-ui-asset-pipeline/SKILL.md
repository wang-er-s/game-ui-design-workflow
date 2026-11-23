---
name: game-ui-asset-pipeline
description: Packs semantically named transparent game UI PNG files into an atlas, preserves component states and reviewed 9-slice metadata, and exports deterministic JSON handoff manifests for Godot, Unity, Cocos, or generic consumers. Use after sprite-sheet splitting when users ask for atlas packing, nine-patch metadata, engine delivery, Unity sprites, Godot regions, Cocos frames, or a Game UI Factory production handoff.
---

# 游戏 UI Atlas 与引擎交付

把已经批准的语义 PNG 转换成 Atlas 与引擎 JSON。此技能不执行像素识别，不自动猜测语义，也不声称生成原生引擎工程文件。

## 前置条件

- `sprite-contract.yaml` 状态为 `approved`
- 所有 PNG 使用语义名称
- 每个 item 关联 `component_id`、`state` 和 `slice`
- `review.text_free: true`
- 9-slice margins 已人工预览
- 最终 PNG 和 `layout.json` 已纳入用户的同次交付验收，路径与布局／图片摘要匹配当前文件；旧网页确认仍兼容

## 切图方式

- `9-slice`：按钮、面板、弹窗、进度条
- `full`：卡片、角色、徽章、背景
- `1:1`：图标、货币
- `tile`：可重复纹理

9-slice margins 格式：

```yaml
slice:
  type: 9-slice
  margins: [left, right, top, bottom]
```

## 素材拼接（引擎 JSON 前必做）

最终拆分后先执行[素材拼接审核](../game-ui-component-breakdown/references/layout-review.md)。agent 生成 v2 layout-draft.json，包含语义命名的空组／图片／文字 Hierarchy、父级与九点锚点、公共 resources 和共享九宫格设置，以及原图 source。运行 `python3 scripts/layout_review_server.py specs/<project-id>`，用户可调整层级、名称、Transform、文字及公共资源切片。保存后保留本次展示版本的路径、布局及图片摘要；用户明确交付验收后，将原话和这份快照写入 delivery，导出复用同次验收，无需再点“确认布局”。已有 layout.json 优先恢复，不覆盖人工调整。

## Atlas

读取 `contracts/atlas-contract.yaml`，执行：

```bash
python3 scripts/build_sprite_atlas.py specs/<project-id> --force
```

内置打包器：

- 使用透明 PNG
- 不旋转素材
- 可补齐到 2 的幂尺寸
- 保存 region、pivot、state、component ID 和 slice
- 生成 Atlas PNG 与 JSON
- 更新 atlas contract 为 `packed`

打包完成后人工检查，再将状态改为 `approved`。

## 引擎 JSON

读取 `contracts/export-contract.yaml`，执行：

```bash
python3 scripts/export_engine_manifest.py specs/<project-id> --force
```

导出器读取 layout_path（默认 layout.json），缺少匹配的用户交付验收或旧网页确认、图片变化或布局缺失时拒绝导出。delivery 必须来自 user，并与当前布局路径、布局及图片摘要一致；测试记录不算用户验收。每种引擎 JSON 保留完整 layout：节点名称、父子关系、锚点偏移与尺寸、文字、公共资源及九宫格设置。与 Atlas source_path 匹配的资源以已验收布局中的切片覆盖引擎边距参数，改回 full 则清零；Atlas 文件及 region 不改写。Unity border 使用 [left,bottom,right,top]，layout margins 保持 [left,right,top,bottom]。独立 PNG 随包交付；导入器按 v2 坐标约定创建层级并转换锚点。--force 不跳过验收。

支持：

- Godot JSON：texture、region、patch margins
- Unity JSON：Sprite Multiple rect、pivot、border、pixels per unit
- Cocos JSON：frame rect、original size、cap insets
- Generic JSON：Atlas 与 sprite metadata

这些文件是确定性交付清单。原生 `.tres`、`.tscn`、Unity SpriteAtlas 和 Cocos 工程导入器不在内置实现范围内。

Unity 也支持独立 PNG：在 export contract 显式设置 `source_atlas_id: null`，targets 仅列 Unity。导出仍验证同次布局与图片验收，省略 Atlas 读取与 Atlas 字段；`spriteMode: Single`，每条 sprites 包含资源 ID 对应的 name、相对项目目录的 texture、整张 PNG rect、pivot、border 与 pixelsPerUnit。布局 resources 通过 ID 关联 sprites，九宫格边距仍转换为 Unity 顺序。此模式无需 Atlas 人工验收及下面的 Atlas 完成条件。

## 人工验收

- Atlas 无重叠、裁断和透明污染
- region 与源 PNG 尺寸一致
- 9-slice 留有可拉伸中心
- 所有语义名称唯一
- 引擎 JSON 引用同一 Atlas
- 禁止把 native project files 标记为已生成

## 完成定义

- 使用 Atlas 时，`atlas-contract.yaml` 状态为 `approved` 且 Atlas PNG 与 JSON 存在
- `export-contract.yaml` 状态为 `approved`
- 每个目标引擎 JSON 存在并可解析
- 引擎 JSON 的 layout 与确认文件一致，层级名称、空组、文字、锚点和共享九宫格无遗漏；对应 Atlas 资源边距已使用网页设置
- 项目严格校验通过
