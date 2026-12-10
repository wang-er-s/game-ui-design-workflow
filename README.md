# Game UI Design Workflow

[![Validate](https://github.com/guiguiyan930-source/game-ui-design-workflow/actions/workflows/validate.yml/badge.svg)](https://github.com/guiguiyan930-source/game-ui-design-workflow/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/guiguiyan930-source/game-ui-design-workflow)](https://github.com/guiguiyan930-source/game-ui-design-workflow/releases)
[![License](https://img.shields.io/github/license/guiguiyan930-source/game-ui-design-workflow)](LICENSE)

![Game UI Design Workflow](docs/assets/social-preview.png)

一个面向 AI Agent 的游戏 UI 设计、**直接拆图层**与 **1:1 像素级还原拼接**技能仓库。通过 Spec-Kit 契约文档 + 跨平台 Python 工具链（仅依赖 `PyYAML`、`Pillow`、`numpy`），将概念图直接拆成纯净背景与独立透明图层并输出可验证的交付包：

1. **确认设计输入**：提供已确认原图（入口 A），或画风参考与每页线框图（入口 B），记录页面清单、文字功能与设计分辨率（如 `1080×1920`）。
2. **约束与公共清单**：入口 A 复用用户授权直接进入拆图层；入口 B 解析约束、跨页公共元素清单与锚点页并一次确认。
3. **页面概念生成（仅入口 B）**：锚点页默认 A/B/C 选稿并验收 → 裁出公共参考板 → 其余页面默认各生成一套并验收。
4. **AI 原位直拆与直抠（Step 1–2）**：按底到顶顺序规划图层清单（同类公共控件只从单基准源提取 1 份，不强行合并异形圆角、不打碎一体化复合弹窗）。均匀底板内无遮挡图标优先用 `matte_extract.py --crop-roi` **原像素直抠（0 AI 调用）**；需去字/去背景时先 `--crop-only` 无损局部裁切，再调用 **Agent 自身内置高保真图生图能力**（如内置 `image-generator` / Nano Banana；子代理缺权限时委派给具备权限的子代理，**严禁静默降级**到重绘模型）套用 `layer-bg.txt` / `layer-element.txt` 做**原位提取**（仅用**通用实体词 + 参考图位置 + 移除项**，锁死位置/尺寸与无描边边界，禁止移动居中重绘）。
5. **自动抠图与 1px 精确测量（Step 3–4）**：`matte_extract.py` 完成边界泛洪 + 可选 `--no-holes` 封闭孔洞保护 + 1–3px 反混合去溢色 + **`pad=0` 紧贴裁切**；`measure_layers.py` 用 `|原图 - 纯背景|` + 中心线 1px 扫描、容器底色差分与对称性校验将坐标误差控制在 ±1px。
6. **真 9-Slice 双目录导出、可选投影与可编辑 HTML 模板验收（Step 5–6）**：`rebuild_and_verify.py` 导出高清 `layers/`、支持**真 9-Slice 保角缩放**（`slice.margins` / `margins_ratio`）的 1:1 实寸 `layers_1to1/`、`layout.json`（含 `texts`、可选柔和外投影 `shadow` 与 Unity/Cocos 坐标换算），以及 `comparison_side_by_side.png`、`zoom_verify_*.png` 与从独立可编辑模板 `templates/verification/rebuilt_preview.html`（支持 `--template` 覆盖）渲染的**离线 `rebuilt_preview.html`**（内联 `layoutData` 零 CORS、支持**并排 / 叠加 / 卷帘**实时散图拼装与原图对比）；多页项目同步通过 `asset_library.py --from-shared-dir` 构建 `contracts/asset-library.json`、维护多页 v3 `layout.json` 并运行 `rebuild_and_verify.py --build-overview` 从 `templates/verification/all_pages_overview.html` 渲染 **`verification/all_pages_overview.html`** 总览验收台。
7. **交付与按需引擎导出**：一次交付验收同时覆盖素材与布局，向用户展示三列对比图、局部放大图及**可点击的离线 HTML 预览链接**（`rebuilt_preview.html` / 多页 `all_pages_overview.html`），绑定哈希并跑 `validate_project.py --strict --delivery`；按需导出 Unity / Cocos / Godot JSON、9-slice 或可选 Atlas。

> **为什么更简单**：不再强制要求旧版逐页手工网页框选（`sprite_review_server.py`）、两轮雪碧图裁切与 macOS 专属 `/Applications/Patchy.app`。旧版雪碧图切图、交互布局编辑器与公共素材中途审核页仍保留为**按需/可选工具**。

## 使用场景

- **已有确认原图，需要拆成独立透明图层并 1:1 还原拼接**（单页或多页均可直通）。
- 只有画风参考和线框图，需要从锚点页选稿、扩展多页并最终拆分交付。
- 需要跨页复用公共 UI 底板/图标，避免重复生图并保持风格一致。
- 需要将透明图层与 `layout.json` 导出为 Unity UGUI / Cocos / Godot JSON 清单（含可选 9-slice / Atlas）。
- 只有游戏概念时，按需先写策划方案（GDD）、PRD、交互逻辑或扩展完整屏幕系统。

不适合直接替代游戏客户端业务代码、服务端接口或原生引擎 `.prefab`/`.tscn` 工程文件。

## 30 秒使用方法

安装到当前项目（或直接使用仓库根目录的 `SKILL.md`）：

```bash
./install.sh --project /path/to/your-game
```

安装依赖并初始化项目：

```bash
pip install -r requirements.txt
python3 scripts/init_project.py your-game-id
```

在 Agent 中调用（已确认原图直接拆图层）：

```text
读取 game-ui-design-workflow/SKILL.md，按总控直接拆解并 1:1 还原我指定的原图：
页面与文件：home -> /path/to/home-concept.png；输出：specs/your-game-id。
请完成纯净背景与独立透明图层拆分、pad=0 抠图、1px 测量、layers/ + layers_1to1/ + layout.json 导出，
以及 comparison_side_by_side.png、zoom_verify_*.png 和离线 rebuilt_preview.html（并排/叠加/卷帘实时散图拼装对比；多页项目同步生成 all_pages_overview.html）三重验收，并提供可点击 HTML 链接供我最终验收。
```

查看项目程序状态：

```bash
python3 scripts/workflow.py status specs/your-game-id
```

详细用法见 [中文调用指南](docs/SKILL_USAGE.zh-CN.md)；子代理委派见 [Subagent 执行与证据检查](docs/SUBAGENT_EXECUTION.zh-CN.md)。

## 默认工作流

```text
入口 A：已确认原图（登记授权，跳过生成阶段）
入口 B：画风参考 + 线框图 + 分辨率 → 【停：约束确认】→ 锚点页 A/B/C【停：选稿/验收】→ 其余页面【停：验收】
  │
  ▼  直接拆图层与 1:1 还原拼接（6 步 SOP，全自动连续执行）
Step 1  原图分析与底→顶图层清单（纯背景 + 角色/Logo + 去文字底板 + 独立/并排图标；跨页共用标 reusable）
Step 2  AI 直接拆图层（优先使用 Agent 自身内置生图能力；套用 layer-bg.txt KEEP/REMOVE 与 layer-element.txt 原生透明 / #FF00FF 色键 4 铁律）
Step 3  matte_extract.py（边界泛洪 + 封闭孔洞泛洪 + 1-3px 反混合去溢色 + pad=0 紧贴裁切）
Step 4  measure_layers.py（|原图-纯背景| + 中心线 1px 扫描 / 容器底色差分 / 纯背景掩码匹配 / 对称校验）
Step 5  导出 layers/（高清）+ layers_1to1/（1:1 实寸）+ layout.json（含 zIndex、texts、Unity/Cocos 换算）
Step 6  rebuild_and_verify.py → comparison_side_by_side.png + zoom_verify_*.png + 离线 rebuilt_preview.html（并排/叠加/卷帘实时散图拼装）
        多页项目：asset_library.py --from-shared-dir → 多页 v3 layout.json → rebuild_and_verify.py --build-overview → verification/all_pages_overview.html
  │
  ▼
【停：一次交付验收（展示对比图与可点击离线 HTML 预览链接，覆盖素材、文字与布局）】→ 绑定哈希至 approvals.yaml
  │
  ▼
最终资产包 + validate_project.py --strict --delivery（按需导出 Unity/Cocos/Godot JSON 或可选 Atlas）
```

各阶段详细规则：
- [总控工作流](skills/game-ui-workflow/SKILL.md)
- [组件拆解与直接拆图层 SOP](skills/game-ui-component-breakdown/references/direct-layer-splitting.md)
- [拼接验收与可选交互布局编辑](skills/game-ui-component-breakdown/references/layout-review.md)
- [页面视觉生成](skills/game-ui-page-generator/SKILL.md)
- [可选/旧版雪碧图切图](skills/game-ui-sprite-sheet-splitter/SKILL.md)
- [按需 9-Slice / 引擎 JSON / Atlas](skills/game-ui-asset-pipeline/SKILL.md)

## 核心特性

- 8 个模块化 Agent Skills（自动触发或显式调用）
- **跨平台纯 Python 工具链**（`PyYAML` + `Pillow` + `numpy`，Windows / macOS / Linux 通用，零 Patchy 依赖）
- **内置高保真生图优先 + 通用实体词保真**：页面生成与拆图层默认直接调用 Agent 自身内置的高保真图生图工具（如内置 `image-generator`，严禁缺权限时静默降级到重绘模型）；提示词仅使用**通用实体词 + 参考图位置 + 移除项**，配合 `#FF00FF` 色键 4 铁律最大化保真
- **自动化高保真抠图、测量与真 9-Slice 保角缩放**：泛洪保护 + 封闭孔洞清理 + Alpha 反混合去溢色 + `pad=0` 铁律 + ±1px 差分/中心线测量 + `rebuild_and_verify.py` 真 9-Slice 保角缩放（防复用按钮/面板圆角压扁）
- **可编辑模板驱动的零服务器离线验收页**：`rebuilt_preview.html`（单页）与 `all_pages_overview.html`（多页 `--build-overview`）均从独立模板 `templates/verification/rebuilt_preview.html` / `all_pages_overview.html` 渲染（支持 `--template` 覆盖），内联 `layoutData`/`overviewData` 杜绝 `file://` CORS 报错，内置**并排 / 叠加 / 卷帘**实时散图拼装与原图对比、双画布同步标框、公共散图池跨页跳转与 Unity/Cocos 坐标显示
- Spec-Kit 契约与审批哈希绑定，支持 `--strict --delivery` 自动化严格校验

## 目录结构

```text
SKILL.md                         # 仓库统一导航入口
skills/
  game-ui-workflow/              # 总控工作流
  game-ui-component-breakdown/   # 直接拆图层与 1:1 还原（含 direct-layer-splitting.md）
  game-ui-page-generator/        # 单页概念视觉生成
  game-ui-specification/         # UI 规范与契约
  game-ui-product-design/        # 按需策划 / PRD / 交互
  game-ui-extension/             # 按需屏幕延展
  game-ui-sprite-sheet-splitter/ # 可选/旧版雪碧图切图与手工选区
  game-ui-asset-pipeline/        # 按需 9-slice / 引擎 JSON / Atlas
scripts/
  matte_extract.py               # 色键泛洪抠图、反混合去溢色、pad=0 紧贴裁切、并排图标拆分
  measure_layers.py              # 1px 测量（diff-bg / diff-container / match-bg / check-symmetry）
  rebuild_and_verify.py          # 1:1 缩放、三列对比图、局部放大图、离线 rebuilt_preview.html 及多页 --build-overview 总览台
  init_project.py                # 项目脚手架
  workflow.py                    # 阶段状态判定
  validate_project.py            # 契约与交付严格校验
  validate_skills.py             # 技能元数据与链接校验
  export_engine_manifest.py      # Unity / Cocos / Godot / Generic JSON 导出
  build_sprite_atlas.py          # 可选 Atlas 打包
  asset_library.py               # 跨页公共素材库索引（支持 --from-shared-dir / --shared-manifest）
  reconstruction_review.py       # 可选定量差异审查
  split_sprite_sheet.py          # 可选/旧版雪碧图切图
  layout_review_server.py        # 可选交互布局与九宫格编辑器
  sprite_review_server.py        # 可选/旧版网页选区编辑器
  shared_resource_review_server.py # 可选多页公共资源中途审核页
templates/                       # Spec-Kit、契约与可编辑 HTML 验收模板
  verification/                  # rebuilt_preview.html 与 all_pages_overview.html 独立模板（支持 --template 覆盖）
schemas/                         # JSON Schema
config/                          # 切图与导出默认参数
tests/                           # 单元与集成测试
examples/                        # 轻量完整示例
```

## 安装与质量检查

```bash
# 安装技能到目标项目或个人目录
./install.sh --project /path/to/your-game
./install.sh --personal

# 运行完整质量检查
python3 -m unittest discover -s tests -v
python3 scripts/validate_skills.py
python3 scripts/validate_project.py examples/factory-v2-shop --strict
```

## 文档索引

- 调用指南：[docs/SKILL_USAGE.zh-CN.md](docs/SKILL_USAGE.zh-CN.md)
- Subagent 执行规范：[docs/SUBAGENT_EXECUTION.zh-CN.md](docs/SUBAGENT_EXECUTION.zh-CN.md)
- 保真研究与演进：[docs/RECONSTRUCTION_FIDELITY.zh-CN.md](docs/RECONSTRUCTION_FIDELITY.zh-CN.md)
- Factory v2 架构：[docs/GAME_UI_FACTORY_V2.zh-CN.md](docs/GAME_UI_FACTORY_V2.zh-CN.md)
- 效果演示：[docs/DEMO.zh-CN.md](docs/DEMO.zh-CN.md)
- 路线图：[docs/ROADMAP.md](docs/ROADMAP.md)
- 契约迁移：[docs/MIGRATION.md](docs/MIGRATION.md)
- 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md) · 版本记录：[CHANGELOG.md](CHANGELOG.md)
