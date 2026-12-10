# 公共资源人工对比审核（多页按需）

> **适用范围**：本工具为**多页项目的可选中途审核环节**。单页拆图或快速直接拆图层流程无需在此停顿，直接进入最终三重可视化验收即可；当多页项目包含大量跨页共用底板/图标，且用户希望先集中审核公共素材再拆其余页面时启用本流程。

## 默认行为

- 每个共用组件、状态和共享派生项有稳定的数字索引、资源 ID 与变体名。排序、过滤和重生成不改变索引；新项追加编号。
- **全部默认通过，用户只标记不通过项，并可填写备注。** 通过项也允许备注，备注本身不自动改为不通过；不要求逐项点击通过。
- 显示原图参考切图和生成透明资源，保留宽高比、标出各自实际像素尺寸，提供原尺寸查看及棋盘/浅色/深色底切换，检查透明边缘与色键去溢色效果。
- 没有独立原图的变体，明确标为“需求表参考”或“同角色参考”，不得把旧生成结果冒充原图。
- 本审核属于批次审核，不代替最终整页拼接与交付验收。页面默认值、本地自动保存和 agent 测试导出不构成用户提交。

## 清单与启动方式

在项目中保存 `shared-review/manifest.json`，逐项记录：

| 字段 | 内容 |
| --- | --- |
| `project_id`、`title` | 项目稳定 ID、显示标题 |
| `items[].index` | 唯一正整数，重生成时保留 |
| `items[].id`、`resource_id` | 审核项稳定 ID、实际资源 ID |
| `name`、`variant`、`group` | 名称、状态/派生类型、分类 |
| `reference`、`candidate` | 各含 `path`、`label`、`size: [w,h]`、真实 `sha256` |
| `reference.kind`、`note` | 如 `source-crop` / `workbook-reference`，说明参考范围 |
| `reference.source_page`、`source_bbox` | 有原图实切时记录真实来源与 XYXY 裁切框 |

优先给用户本机审核链接：

```bash
python3 scripts/shared_resource_review_server.py specs/<project-id>/shared-review/manifest.json --project-root specs/<project-id>
```

打开终端打印的 `http://127.0.0.1:端口/`，用户点 **确认审核并提交** 后，服务校验图片哈希与批次并将结果写入同目录的 `review-result-<batch_id>.json`。

只需离线预览时，可生成离线 `file://` 页面：

```bash
python3 scripts/shared_resource_review.py <manifest.json> <index.html> --project-root specs/<project-id>
```

## 接收结果与重生成

1. 读取用户提交的结果文件，核对 `batch_id`、每项 ID 与两侧图片哈希仍与当前文件一致。
2. 仅重生成 `status: reject` 的条目，保留默认通过项的原文件与稳定编号。重生成调用 `regenerate_asset.py layer-element`（必要时附 `--chroma-key`），并将用户备注原话作为 `--user-feedback` 传入该项新版本；随后执行 `matte_extract.py --pad 0` 更新高清层。
3. 在 `contracts/approvals.yaml` 追加 `gate: shared-assets`（`target` 指向批次 ID，引用审核清单与结果文件，`quote` 保留用户原话；测试记 `source: test`）。
4. 通过的公共素材用 `scripts/asset_library.py` 登记到 `asset-library.json`，供其余页面直接通过 `shared_ref` 复用，不再重复生图。
