# 1:1 拼接验收与可选交互布局编辑

本规范包含两部分：
1. **默认方案（零服务器）**：直接基于 SOP `layout.json`（`schema_version: 3`）生成双目录资产与离线三重可视化验收包（`comparison_side_by_side.png`、`zoom_verify_*.png`、单页 `rebuilt_preview.html` 及多页 `verification/all_pages_overview.html`），支持**并排 / 叠加 / 卷帘**实时散图拼装与原图对比。
2. **可选交互编辑器**：当用户需要拖拽重构 GameObject 层级树、设置九点锚点或可视化拖动九宫格切线时，可启动 `scripts/layout_review_server.py`（`schema_version: 2`）。

---

## 一、默认方案：SOP `layout.json` 与离线三重验收

### 1. `layout.json`（`schema_version: 3`）结构

- `canvas`: `{"width": W, "height": H}`（与原图一致）
- `coordinateOrigin`: `"top-left"`（左上角 `(0, 0)`，Y 轴向下）
- `source`: 相对项目目录的已确认原图路径（用于对比与 50% 叠加校验）
- `layers`: 按 `zIndex` 从小到大（从底到顶）排列：
  - 必填：`zIndex`、`id`、`file`（指向 `layers_1to1/...`）、`x`、`y`、`width`、`height`、`centerX`、`centerY`
  - 可选：`hires_file`（指向 `layers/...`）、`shared_ref`（跨页公共素材 ID）、`slice`（`{"type": "9-slice", "margins": [left, right, top, bottom]}` 或比例边距 `{"type": "9-slice", "margins_ratio": [left, right, top, bottom]}`）、`shadow`（`{"offsetX": 0, "offsetY": 6, "blur": 12, "color": "rgba(0,0,0,0.22)"}`，在合成图与 HTML 中还原柔和外投影而不在散图 PNG 烘入脏边）。只要声明了 `9-slice`，`scripts/rebuild_and_verify.py` 导出 `layers_1to1/` 时会自动执行**真正的九宫格保角缩放**，避免复用按钮、弹窗底板与资源条胶囊在不同宽高比下圆角被压扁；同类公共控件只从最清晰单基准源拆 1 份，不强行合并异形轮廓。
- `texts`: 独立排版文字数组，记录 `id`、`text`、`centerX`、`centerY`、`fontSize`、`color`、`strokeColor`、`strokeWidth`（以及可选对齐/字体字段），方便程序还原或本地化替换。

```json
{
  "schema_version": 3,
  "canvas": { "width": 1080, "height": 1920 },
  "coordinateOrigin": "top-left",
  "source": "assets/pages/home-final.png",
  "layers": [
    {
      "zIndex": 0,
      "id": "bg_scene_full",
      "file": "layers_1to1/01_bg_scene_full.png",
      "hires_file": "layers/01_bg_scene_full.png",
      "x": 0, "y": 0, "width": 1080, "height": 1920,
      "centerX": 540, "centerY": 960
    }
  ],
  "texts": [
    {
      "id": "txt_play",
      "text": "开始游戏",
      "centerX": 540, "centerY": 1550,
      "fontSize": 48, "color": "#FFFFFF", "strokeColor": "#4B260A", "strokeWidth": 6
    }
  ]
}
```

### 2. 自动构建与三重可视化验收

```bash
python3 scripts/rebuild_and_verify.py \
  --layout specs/<project-id>/layout.json \
  --hires-dir specs/<project-id>/layers \
  --out-1to1 specs/<project-id>/layers_1to1 \
  --out-dir specs/<project-id>/verification \
  --orig specs/<project-id>/assets/pages/home-final.png \
  --zoom-rois auto \
  --project specs/<project-id> \
  --enforce-tight

# 多页项目：汇总全部页面与公共散图池为单个离线验收台 HTML
python3 scripts/rebuild_and_verify.py \
  --build-overview specs/<project-id>/layout.json \
  --out-html specs/<project-id>/verification/all_pages_overview.html \
  --project specs/<project-id> \
  --shared-library specs/<project-id>/contracts/asset-library.json
```

生成产物（零服务器即可打开与交付）：

1. **`verification/comparison_side_by_side.png`**：三列并排（左：原图 | 中：纯透明 PNG 无字拼接 | 右：拼接 + 文字层）。
2. **`verification/zoom_verify_*.png`**：小图标、细按钮、顶栏等重点区域 1:1 放大对照，肉眼核查 ±2px 以上偏移。
3. **`verification/rebuilt_preview.html`（及多页 `verification/all_pages_overview.html`）**：
   - **独立可编辑模板**：两个 HTML 均由独立模板 `templates/verification/rebuilt_preview.html` 与 `templates/verification/all_pages_overview.html` 渲染生成，支持传入可选 `--template <path>` 覆盖默认模板，按需定制页面样式或交互而无需改脚本源码。
   - **关键避坑**：`layoutData` / `overviewData` 必须内联写入 `<script>`，严禁 `fetch()`，确保本地双击 `file://` 无 CORS 报错；图片统一走相对路径。
   - **3 种交互对比模式**：**`并排对比`**（默认，左原图 / 右按 `layout.json` 实时拼装散图）、**`叠加对比`**（`0%–100%` 透明度滑块与 `0%`/`50%`/`100%` 速跳）、**`卷帘对比`**（`0%–100%` 可拖拽垂直分割线）。
   - **双画布同步检查与控件**：悬停或点击任意图层在原图与实时拼装画布同步显示 bbox，Inspector 展示散图路径、`shared_ref` 归属及 Unity/Cocos 坐标；内置逐层开关、`"仅标亮公共图 (shared_ref)"` 轮廓、文字层开关、缩放（`自适应`/`50%`/`100%`）、棋盘格/深浅换底与 `"散图路径清单"`；多页 `--build-overview` 额外提供 `公共散图池` 筛选画廊与跨页高亮跳转。
4. **`verification/verification_report.json`**：输出定量 MAE 指标以及与 `layout_review_server.layout_snapshot` 口径一致的 `layout_sha256`、`images_sha256`，直接用于 `contracts/approvals.yaml` 的 `delivery` 审批绑定。

### 3. 交付验收展示与记录（一次验收同时覆盖素材与布局）

1. **必交展示项**：向用户一并展示 `comparison_side_by_side.png`、`zoom_verify_*.png`、**可点击的离线 HTML 实时散图拼装对比链接**（单页 `verification/rebuilt_preview.html`；多页项目必须先通过 `rebuild_and_verify.py --build-overview` 构建并提供 `verification/all_pages_overview.html` 总览台及各页 `rebuilt_preview.html`）、`layers/` + `layers_1to1/` 与 `layout.json`。
2. 收到用户明确验收后，读取 `verification/verification_report.json` 中的 `layout_sha256` 与 `images_sha256`（以及交付包 SHA-256），连同用户原话写入 `contracts/approvals.yaml` 的 `gate: delivery`（`source: user`）。
3. 无需额外点击网页“确认布局”按钮；后续按需导出引擎 JSON 时复用该 `delivery` 记录。若修改了布局或图片，旧验收自动失效，需重跑验收（含重新生成 `rebuilt_preview.html` / `all_pages_overview.html`）并追加新记录。

### 4. Unity UGUI / Cocos 坐标系换算

画布宽 $W$、高 $H$，中心锚点且 Y 轴向上时：

```text
anchoredX = centerX - W / 2
anchoredY = H / 2 - centerY
sizeDelta = (width, height)
```

---

## 二、可选交互布局编辑器（`layout_review_server.py`）

仅当用户明确需要**交互式拖拽编辑** GameObject 父子层级（含空分组 `group`）、九点锚点或拖拽调整共享九宫格切线时使用：

```bash
python3 scripts/layout_review_server.py specs/<project-id>
```

- 打开终端输出的 `http://127.0.0.1:<port>/`，从 `layout-draft.json`（v2 schema）初始化并保存至 `layout.json`（已有 `layout.json` 时保留人工修改）。
- 支持三栏编辑：左侧 Hierarchy（空组/图片/文字、父级与同级排序）、中间画布（6px 智能对齐吸附、0%–100% 锁定原图叠加、缩放平移）、右侧 Transform（九点锚点 `anchor: [ax, ay]`，轴心固定同锚点）与公共资源九宫格切线拖拽。
- v2 Transform 与世界坐标换算公式：

```text
worldX = parentX + parentWidth  * ax + posX - width  * ax
worldY = parentY + parentHeight * ay + posY - height * ay
```

- 导入 Unity 时，v2 节点对应：`anchorMin = anchorMax = pivot = [ax, 1 - ay]`，`anchoredPosition = [posX, -posY]`，`sizeDelta = [width, height]`；Unity border 顺序为 `[left, bottom, right, top]`（`layout.json` 内统一保持 `[left, right, top, bottom]`）。
- 保存后同样读取 `/api/layout` 返回的 `destination`、`layout_sha256`、`images_sha256` 并绑定到 `approvals.yaml` 的 `delivery` 记录，供 `scripts/export_engine_manifest.py` 导出 Godot / Unity / Cocos / Generic JSON。
