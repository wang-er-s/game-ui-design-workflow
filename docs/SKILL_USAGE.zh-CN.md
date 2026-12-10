# 游戏 UI 技能调用指南

本文说明如何在 Agent（Cursor / Antigravity 等）中安装和调用本仓库技能。阶段细则以各 `skills/*/SKILL.md` 为准，本文提供快捷流程与可直接复制的调用示例。

## 一、默认主流程总览

详见[总控技能](../skills/game-ui-workflow/SKILL.md)与[直接拆图层 SOP](../skills/game-ui-component-breakdown/references/direct-layer-splitting.md)：

1. **提供输入**：
   - **入口 A（已确认原图）**：直接提供原图路径与输出项目目录，跳过概念生图，直通第 4 步直接拆图层。
   - **入口 B（画风与线框）**：提供画风参考、每页线框图、设计分辨率（如 `1080×1920`）与文字/功能要求。
2. **约束与公共清单**：入口 B 一次确认设计约束、跨页公共元素清单与锚点页；入口 A 直接复用用户授权。
3. **概念页生成（仅入口 B）**：锚点页默认 A/B/C 选稿并验收 → 裁出公共参考板 → 其余页面默认沿用已选方向各生成一套并验收。
4. **直接拆图层与 1:1 还原（6 步 SOP，全自动连续执行）**：
   - Step 1：按底到顶顺序规划图层清单（纯净场景底图 + 角色/Logo + 去文字 UI 底板 + 独立图标；遵循公共图合理拆分粒度：仅合并圆角与轮廓真一致的控件、不打碎内聚复合弹窗、视觉敏感图标单独直取原图，跨页共用元素只拆一次）。
   - Step 2：AI 直接拆图层（优先直接调用 Agent 自身内置的高保真图生图能力如 `image-generator`，子代理缺权限时委派给具备权限的子代理，**严禁静默降级**到偏重绘外部模型；纯净背景套用 `layer-bg.txt` KEEP/REMOVE，前景套用 `layer-element.txt`，提示词只写**通用实体词 + 参考图位置 + 移除项**，严禁自编美术形容词；内置高保真工具仅出不透明图时直接启用 `#FF00FF` 色键 + 4 铁律兜底）。
   - Step 3：`scripts/matte_extract.py` 自动泛洪抠图、封闭孔洞清理、1–3px 反混合去溢色、`--pad 0` 紧贴裁切（支持并排小图标拆分）。
   - Step 4：`scripts/measure_layers.py` 1px 测量（`diff-bg`、`diff-container`、`match-bg`、`check-symmetry`）。
   - Step 5：导出高清 `layers/` + 支持**真 9-Slice 保角缩放**（`slice.margins` / `margins_ratio`）的 1:1 实寸 `layers_1to1/` + `layout.json`（含 `zIndex`、`texts` 与 Unity/Cocos 换算公式）。
   - Step 6：`scripts/rebuild_and_verify.py` 自动拼接并输出三重验收产物：`comparison_side_by_side.png`、`zoom_verify_*.png`、由独立可编辑模板 `templates/verification/rebuilt_preview.html`（支持 `--template` 覆盖）渲染的**离线 `rebuilt_preview.html`**（内联 `layoutData` 零 CORS、支持**并排 / 叠加 / 卷帘**实时散图拼装与原图对比、双画布同步标框与 Unity/Cocos 坐标）与 `verification_report.json`；**多页项目**同步用 `scripts/asset_library.py build --from-shared-dir ...` 构建 `contracts/asset-library.json`、汇总多页 v3 `layout.json` 并运行 `scripts/rebuild_and_verify.py --build-overview` 从 `templates/verification/all_pages_overview.html` 渲染 **`verification/all_pages_overview.html`**（页面实时拼装对比 + 公共散图池跨页跳转）。
5. **一次交付验收与校验**：展示三重验收产物、**可点击的离线 HTML 预览链接**（`rebuilt_preview.html` / 多页 `all_pages_overview.html`）与资产目录；用户批准后绑定 `layout_sha256`、`images_sha256` 与交付包哈希到 `contracts/approvals.yaml`，运行 `validate_project.py --strict --delivery`；按需导出 Unity / Cocos / Godot JSON 或可选 Atlas。

> **不再强制**：默认流程不再要求旧版逐页手工网页框选（`sprite_review_server.py`）、两轮雪碧图裁切或 macOS `/Applications/Patchy.app`。这些工具均已降级为“按需/可选”。

---

## 二、最常用调用示例

### 场景 1：已有确认原图 → 直接拆图层与 1:1 还原（最常用）

```text
读取 game-ui-design-workflow/SKILL.md，按总控处理我明确指定用于拆解/还原的页面。
页面与文件：home -> /path/to/home-concept.png；输出：specs/my-game。
请按直接拆图层 6 步 SOP 完成：
1. 列出底到顶图层清单，拆出纯净背景与独立透明前景/UI 底板（动态文字全部去除）；
2. 用 matte_extract.py 完成泛洪抠图、去溢色与 pad=0 紧贴裁切；
3. 用 measure_layers.py 完成 1px 精确测量并校验阵列对称性；
4. 导出 layers/、layers_1to1/ 与 layout.json（含 texts 与 zIndex）；
5. 用 rebuild_and_verify.py 生成 comparison_side_by_side.png、zoom_verify_*.png 与离线 rebuilt_preview.html（支持并排/叠加/卷帘实时散图拼装与原图对比），
   实际看图检查无重影与脏边后，提供可点击 HTML 预览链接交我做最终验收。
```

### 场景 2：画风参考 + 线框图 → 生成概念页并拆图层交付

```text
读取 game-ui-design-workflow/SKILL.md，按总控新建项目 my-game。
我要设计首页和商店页，设计分辨率 1080 × 1920。
我会提供画风参考和每页线框图：先解析并让我确认设计约束、公共素材清单和锚点页；
锚点页默认给出 A/B/C 三套方案供我选稿并验收，其余页面默认沿用已选方向各生成一套并验收；
全部页面验收后直接拆图层（跨页公共底板和图标只拆一次复用并建 contracts/asset-library.json），输出 layers/、layers_1to1/、多页 v3 layout.json、各页 rebuilt_preview.html 与多页总览 verification/all_pages_overview.html 可点击预览链接供我最终验收。
```

### 场景 3：仅运行拆图层阶段（单技能调用）

```text
使用 game-ui-component-breakdown，读取 @specs/my-game 已验收的 home 页面。
按 references/direct-layer-splitting.md 直接拆出纯净背景与独立透明图层，
使用 matte_extract.py (--pad 0)、measure_layers.py 与 rebuild_and_verify.py 完成 1:1 还原与三重验收预览。
```

---

## 三、安装与初始化

### 安装技能

```bash
# 安装到当前项目（团队共享）
./install.sh --project /path/to/your-game

# 或安装为个人技能
./install.sh --personal
```

### 安装依赖与初始化项目

```bash
pip install -r requirements.txt
python3 scripts/init_project.py my-game
```

生成目录结构：

```text
specs/my-game/
├── spec.md
├── tasks.md
├── contracts/
├── prompts/
├── assets/
├── layers/
├── layers_1to1/
└── verification/
```

按需增加策划或排期文档：

```bash
python3 scripts/init_project.py my-game --with gdd prd interaction
python3 scripts/init_project.py my-game --with research plan quickstart
```

查看当前项目状态：

```bash
python3 scripts/workflow.py status specs/my-game
```

---

## 四、工具链命令行速查

### 1. 自动抠图与 `pad=0` 紧贴裁切

```bash
python3 scripts/matte_extract.py \
  --input specs/my-game/layers_raw \
  --output specs/my-game/layers \
  --key-color auto --alpha-threshold 16 --pad 0

# 宽幅并排小图标拆分
python3 scripts/matte_extract.py \
  --input specs/my-game/layers_raw/badges_pair.png \
  --output specs/my-game/layers \
  --key-color "#FF00FF" --pad 0 \
  --split-side-by-side 2 --names 14_badge_a,15_badge_b
```

### 2. 1px 原图测量

```bash
# 浮在背景上的 UI/角色
python3 scripts/measure_layers.py diff-bg \
  --orig specs/my-game/assets/pages/home-final.png \
  --bg specs/my-game/layers/01_bg_scene_full.png \
  --roi 100,1400,880,220

# 均匀底色容器内小图标
python3 scripts/measure_layers.py diff-container \
  --orig specs/my-game/assets/pages/home-final.png \
  --roi 40,60,300,90 --bg-color auto

# 阵列元素对称性校验
python3 scripts/measure_layers.py check-symmetry \
  --layout specs/my-game/layout.json \
  --groups "card_1,card_2,card_3" --max-delta 2
```

### 3. 1:1 重建、三重可视化验收与多页总览 HTML

```bash
# 单页重建与离线交互预览（生成 verification/rebuilt_preview.html）
python3 scripts/rebuild_and_verify.py \
  --layout specs/my-game/layout.json \
  --hires-dir specs/my-game/layers \
  --out-1to1 specs/my-game/layers_1to1 \
  --out-dir specs/my-game/verification \
  --orig specs/my-game/assets/pages/home-final.png \
  --zoom-rois auto --project specs/my-game --enforce-tight

# 多页项目：构建共享资产库（contracts/asset-library.json）
python3 scripts/asset_library.py build \
  --output specs/my-game/contracts/asset-library.json \
  --from-shared-dir specs/my-game/assets/shared/layers \
  --shared-manifest specs/my-game/shared_manifest.json

# 多页项目：生成单文件离线总览验收台（verification/all_pages_overview.html）
python3 scripts/rebuild_and_verify.py \
  --build-overview specs/my-game/layout.json \
  --out-html specs/my-game/verification/all_pages_overview.html \
  --project specs/my-game \
  --shared-library specs/my-game/contracts/asset-library.json
```

### 4. 严格交付校验

```bash
python3 scripts/validate_project.py specs/my-game --strict --delivery
```

---

## 五、按需 / 进阶技能调用

| 需求 | 调用技能 / 命令 | 说明 |
| --- | --- | --- |
| 策划案 / PRD / 交互逻辑 | `game-ui-product-design` | 仅用户需要时启用，不阻塞生图 |
| UI 规范与 Design Tokens | `game-ui-specification` | 维护 `style-contract.yaml` 与 `screen-contract.yaml` |
| 玩家旅程与多页系统延展 | `game-ui-extension` | 输出 `plan.md` 与完整页面清单 |
| 单页概念生图 / 风格切换 | `game-ui-page-generator` | 锚点页 A/B/C，其余页面默认单套 |
| Unity / Cocos / Godot JSON 与 9-slice / 可选 Atlas | `game-ui-asset-pipeline` (`scripts/export_engine_manifest.py`) | 复用 `delivery` 验收记录直接从 `layout.json` 导出，默认 `source_atlas_id: null` 独立 PNG 模式 |
| 交互式拖拽 Hierarchy / 九宫格切线 | `python3 scripts/layout_review_server.py specs/<id>` | 可选本机网页编辑器 |
| 多页公共素材中途人工审核 | `python3 scripts/shared_resource_review_server.py ...` | 可选编号对比页，默认通过只标拒绝项 |
| 已有合并雪碧图切图 / 手工网页框选 | `game-ui-sprite-sheet-splitter` (`scripts/split_sprite_sheet.py` / `sprite_review_server.py`) | 可选/旧版模式 |

---

## 六、常见问题排查

- **小图标或细按钮还原后偏小**：检查是否误加了 `--padding 4/8`；1:1 拼接必须使用 `matte_extract.py --pad 0` 并用 `measure_layers.py`（而非纯颜色阈值或纯 MAE 模板匹配）实测外描边。
- **抠品红底时角色粉色部位被抠穿或孔洞残留**：必须使用 `scripts/matte_extract.py`（边界泛洪 + 严格内部孔洞种子泛洪 + 1–3px 反混合去溢色），切勿用全局色替换。
- **双击 `rebuilt_preview.html` 报加载失败**：确保由 `rebuild_and_verify.py` 生成（`layoutData` 已内联写入 `<script>`，不使用 `fetch('./layout.json')`），并保持与 `layers_1to1/` 的相对目录关系。
- **拆出的图层风格漂移或按钮圆角被压扁**：检查是否在提示词中自编了美术形容词或静默降级到了偏重绘的外部模型（必须使用内置高保真 `image-generator` + 仅写通用实体词与位置）；复用底板须在 `layout.json` 中声明 `slice: {"type": "9-slice", "margins" / "margins_ratio": [l,r,t,b]}` 走真 9-Slice 保角缩放，且不强行合并不同圆角轮廓的按钮。
- **图片工具不可用或批量限流**：若子代理缺内置 `image-generator` 权限，委派给具备该权限的子代理而非降级到重绘模型；按 3–5 张小批次执行；暂时失败等 5 秒最多重试 2 次；工具不可用时保存提示词并标 `pending-generation`，禁止伪造图片。
