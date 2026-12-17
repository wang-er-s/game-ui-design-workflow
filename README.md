# Game UI Design Workflow

[![Release](https://img.shields.io/github/v/release/guiguiyan930-source/game-ui-design-workflow)](https://github.com/guiguiyan930-source/game-ui-design-workflow/releases)
[![License](https://img.shields.io/github/license/guiguiyan930-source/game-ui-design-workflow)](LICENSE)

![Game UI Design Workflow](docs/assets/social-preview.png)

一个面向 AI Agent 的游戏 UI 设计、**直接拆图层**与 **1:1 像素级还原拼接**技能仓库。通过 Spec-Kit 契约文档 + 跨平台 Python 工具链（仅依赖 `PyYAML`、`Pillow`、`numpy`），将概念图直接拆成纯净背景与独立透明图层并输出可验证的交付包。

> 完整 6 步拆解与拼接细节以 [直接拆图层 SOP](skills/game-ui-component-breakdown/references/direct-layer-splitting.md) 为单一事实源；总控阶段与停顿规则见 [总控工作流](skills/game-ui-workflow/SKILL.md)。

## 30 秒使用方法

安装到当前项目（或直接使用仓库根目录的 [SKILL.md](SKILL.md)）：

```bash
./install.sh --project /path/to/your-game
```

安装依赖并初始化项目：

```bash
pip install -r requirements.txt
python3 scripts/init_project.py your-game-id
python3 scripts/workflow.py status specs/your-game-id
```

在 Agent 中调用（已确认原图直接拆图层）：

```text
读取 game-ui-design-workflow/SKILL.md，按总控直接拆解并 1:1 还原我指定的原图：
页面与文件：home -> /path/to/home-concept.png；输出：specs/your-game-id。
请完成纯净背景与独立透明图层拆分、pad=0 抠图、1px 测量、layers/ + layers_1to1/ + layout.json 导出，
以及 comparison_side_by_side.png、zoom_verify_*.png 和离线 rebuilt_preview.html（并排/叠加/卷帘实时散图拼装对比；多页项目同步生成 all_pages_overview.html）三重验收，并提供可点击 HTML 链接供我最终验收。
```

详细调用示例与命令行速查见 [中文调用指南](docs/SKILL_USAGE.zh-CN.md)；子代理委派见 [Subagent 执行与证据检查](skills/game-ui-workflow/references/subagent-execution.md)。

## 默认工作流

```text
入口 A：已确认原图（登记授权，跳过生成阶段）
入口 B：画风参考 + 线框图 + 分辨率 → 【停：约束确认】→ 锚点页 A/B/C【停：选稿/验收】→ 其余页面【停：验收】
  │
  ▼  直接拆图层与 1:1 还原拼接（6 步 SOP，全自动连续执行）
Step 1  原图分析与底→顶图层清单（纯背景 + 角色/Logo + 去文字底板 + 独立图标；跨页共用标 reusable）
Step 2  局部直抠 / 原位拆图（matte_extract.py --crop-roi 直抠，或 --crop-only 后用内置 image-generator 原位提取）
Step 3  matte_extract.py（边界/孔洞泛洪 + 1-3px 反混合去溢色 + pad=0 紧贴裁切）
Step 4  measure_layers.py（diff-bg / diff-container / match-bg / check-symmetry，±1px）
Step 5  导出 layers/ + layers_1to1/（真 9-Slice 保角缩放）+ layout.json（v3）
Step 6  rebuild_and_verify.py → comparison_side_by_side.png + zoom_verify_*.png + rebuilt_preview.html
        多页项目：asset_library.py --from-shared-dir → rebuild_and_verify.py --build-overview → all_pages_overview.html
  │
  ▼
【停：一次交付验收（展示对比图与可点击离线 HTML 预览链接）】→ 绑定 verification_report.json 哈希至 approvals.yaml
  │
  ▼
最终资产包 + validate_project.py --strict --delivery（按需 export_engine_manifest.py / build_sprite_atlas.py）
```

各阶段文档：
- [总控工作流](skills/game-ui-workflow/SKILL.md)
- [组件拆解与直接拆图层 SOP](skills/game-ui-component-breakdown/references/direct-layer-splitting.md)
- [公共资源人工审核（多页按需）](skills/game-ui-component-breakdown/references/shared-resource-review.md)
- [页面视觉生成](skills/game-ui-page-generator/SKILL.md)
- [按需 9-Slice / 引擎 JSON / Atlas](skills/game-ui-asset-pipeline/SKILL.md)

## 核心特性

- **7 个模块化 Agent Skills**：覆盖策划/规范/页面生成/直接拆图层/引擎 JSON 导出
- **跨平台纯 Python 工具链**（`PyYAML` + `Pillow` + `numpy`，零 macOS/Patchy 依赖）
- **统一核心公共模块**（`scripts/layout_utils.py`）：集中校验 v3 路径边界、布局快照、共享资产解析与真 9-Slice 缩放（渲染与引擎导出数值 1:1 一致）
- **零服务器离线可点击 HTML 验收台**：共享模板片段渲染单页 `rebuilt_preview.html` 与多页 `--build-overview` `all_pages_overview.html`（支持 `--template` 覆盖与并排/叠加/卷帘实时拼装）
- Spec-Kit 契约与审批哈希绑定，支持 `--strict --delivery` 严格交付校验

## 目录结构

```text
SKILL.md                              # 仓库统一导航入口
skills/
  game-ui-workflow/                   # 总控工作流（含 references/subagent-execution.md）
  game-ui-component-breakdown/        # 直接拆图层与 1:1 还原（含 direct-layer-splitting.md）
  game-ui-page-generator/             # 单页概念视觉生成
  game-ui-specification/              # UI 规范与契约
  game-ui-product-design/             # 按需策划 / PRD / 交互
  game-ui-extension/                  # 按需屏幕延展
  game-ui-asset-pipeline/             # 按需 9-slice / 引擎 JSON / Atlas
scripts/
  layout_utils.py                     # v3 路径边界、共享资产查找、布局/树/锚点校验与 9-slice 公共核心
  matte_extract.py                    # 色键泛洪抠图、反混合去溢色、pad=0 紧贴裁切、并排拆分
  measure_layers.py                   # 1px 测量（diff-bg / diff-container / match-bg / check-symmetry）
  build_ui_tree.py                    # Step 5.5：UI 目录树（parent）与 9 宫格/拉伸锚点（anchor）推断与校验
  rebuild_and_verify.py               # 1:1 缩放、三重视觉对比图、含目录树/锚点的离线 HTML 及多页总览
  init_project.py                     # 项目脚手架
  workflow.py                         # v3 阶段状态判定
  validate_project.py                 # 契约与交付严格校验
  validate_skills.py                  # 技能元数据与链接校验
  export_engine_manifest.py           # Unity / Cocos / Godot / Generic JSON 导出
  build_sprite_atlas.py               # 可选 Atlas 打包
  asset_library.py                    # 跨页公共素材库索引（--from-shared-dir / --shared-manifest）
  shared_resource_review*.py          # 可选多页公共资源中途审核页
templates/                            # Spec-Kit、契约与共享 HTML 验收模板（verification/）
unity/Editor/                         # Unity Editor 端 JSON→Sprite/9-Slice/Prefab 一键导入脚本
tests/                                # 单元与集成测试
examples/                             # 轻量 v3 直接拆图层示例（v3-direct-split-demo）
```

## 安装与质量检查

```bash
./install.sh --project /path/to/your-game
python3 -m unittest discover -s tests -v
python3 scripts/validate_skills.py
python3 scripts/validate_project.py examples/v3-direct-split-demo --strict --delivery
```

## 文档索引

- 调用指南：[docs/SKILL_USAGE.zh-CN.md](docs/SKILL_USAGE.zh-CN.md)
- Subagent 执行规范：[skills/game-ui-workflow/references/subagent-execution.md](skills/game-ui-workflow/references/subagent-execution.md)
- v3 架构概览：[docs/GAME_UI_FACTORY_V2.zh-CN.md](docs/GAME_UI_FACTORY_V2.zh-CN.md)
- 效果演示：[docs/DEMO.zh-CN.md](docs/DEMO.zh-CN.md)
- 兼容性说明：[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) · 安全说明：[docs/SECURITY.md](docs/SECURITY.md) · 路线图：[docs/ROADMAP.md](docs/ROADMAP.md)
- 契约迁移：[docs/MIGRATION.md](docs/MIGRATION.md) · 发布说明：[docs/RELEASE.md](docs/RELEASE.md) · 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md) · 版本记录：[CHANGELOG.md](CHANGELOG.md)
