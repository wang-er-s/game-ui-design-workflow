# Game UI Design Workflow

[![Validate](https://github.com/guiguiyan930-source/game-ui-design-workflow/actions/workflows/validate.yml/badge.svg)](https://github.com/guiguiyan930-source/game-ui-design-workflow/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/guiguiyan930-source/game-ui-design-workflow)](https://github.com/guiguiyan930-source/game-ui-design-workflow/releases)
[![License](https://img.shields.io/github/license/guiguiyan930-source/game-ui-design-workflow)](LICENSE)

![Game UI Design Workflow](docs/assets/social-preview.png)

一个面向 Cursor Agent 的游戏 UI 设计技能仓库。它用 Spec-Kit 风格的项目文档串联能力：

1. **确认设计输入**：已确认原图，或画风参考与每页线稿／线框图；记录页面清单、必须保留的文字和功能及设计分辨率（宽 × 高 px）。
2. **约束与公共素材清单**：原图入口提取约束并复用用户明确授权，跳过步骤 3～5；生成入口解析画风和线框，列出公共元素、选择锚点页并一并确认。
3. **锚点页**：默认生成 A／B／C 三套完整方案，由用户选稿后细化或直接采用并验收，定下视觉规则。
4. **公共参考板**：从锚点页裁出按钮底板、货币图标等公共元素，缺的低细节补画，排成带 ID 的参考板，只供生成其余页面参考，不做最终素材。
5. **其余页面**：逐页带着锚点页和参考板默认生成一套；用户要求比较或存在实质设计分歧时才增加候选。多候选由用户选稿，所有页面均需验收并对照参考板检查一致性。
6. **拆图与重生**：用户在选区网页逐页确认后初切参考，公共组件一批生成、自检，展示原切图与生成资源的编号对比页供人工审核；默认通过，用户只标不通过项并可备注，按结果定稿入库。再逐页分组重生、自动裁切、Patchy 修整和叠回检查。
7. **交付**：语义命名、登记并展示拼接网页；一次交付验收覆盖素材和布局，审批记录绑定交付包 SHA-256 与该版本布局／图片摘要后，输出 PNG、manifest、layout.json 和 ZIP；按需导出引擎 JSON，默认不生成 Atlas。

生成入口保留约束确认和页面验收；锚点页默认三套候选，其他页面默认单候选，只有多候选才单独停下选稿。用户明确直接采用时可在同一原话中完成选稿和验收。原图入口复用明确授权。选区网页须经人工确认；布局技术复核自动继续，公共素材生成后增加[人工对比审核](skills/game-ui-component-breakdown/references/shared-resource-review.md)：默认通过，只标不通过与备注；最终交付仍只验收一次并绑定精确版本。

策划、PRD、UI 规范和屏幕地图可按项目需要补充，不是提示词生图的前置条件。

`game-ui-workflow` 是总控技能；阶段技能也可独立调用。项目事实保存在 `specs/<project>/`，避免只依赖对话上下文。

## 使用场景

- 只有游戏概念，需要先写策划方案、PRD 和 UI 交互逻辑再生图。
- 只有游戏概念或参考图，需要先生成一张可讨论的 UI 原型视觉。
- 已有页面结构，需要切换国风、科幻、卡通等视觉方向并保留版本对比。
- 已有首页，需要延展编队、关卡、战斗、商城、活动等完整页面系统。
- 页面已批准，需要拆成透明背景按钮、图标、卡片、角色和装饰素材。
- 已生成组件雪碧图，需要自动切成单元素 PNG 并提供 ZIP 下载包。
- 已有语义 PNG，需要生成 9-slice、Atlas 和引擎交付清单。
- 团队需要把 UI 决策沉淀为可复用契约，避免连续页面风格漂移。
- 设计成果需要交付开发，希望页面、组件、状态、尺寸和资源来源可追踪。

不适合直接用来替代游戏客户端实现、服务端接口设计或未经确认的大批量最终生图。

## 30 秒使用方法

安装到当前项目：

```bash
./install.sh --project /path/to/your-game
```

初始化 UI 工作区：

```bash
python3 scripts/init_project.py your-game-id
```

在 Cursor 中调用：

```text
使用 game-ui-workflow，读取 @specs/your-game-id 和我的参考图。
我会提供画风参考和每页线框图；先补齐设计分辨率及文字／功能要求，解析并让我确认设计约束和公共素材清单，再从锚点页开始生成三套方案。其余页面默认沿用已选方向各生成一套；需要比较时才增加候选。
全部页面验收后在选区网页让我确认切分及公共标记后初切并制作公共素材，先展示编号对比页让我只标不通过项和备注。通过后继续各页组件制作，最后展示素材和重组网页让我验收，再交付 PNG 和 ZIP。
```

恢复项目时先查看程序判定的下一步。已明确授权的原图完成选区复核后，可续跑参考切片：

```bash
python3 scripts/workflow.py status specs/your-game-id
python3 scripts/workflow.py resume specs/your-game-id
```

`status` 只读，输出每页状态和下一步；`resume` 复用同版本切片，把新版本写到 `references/crops/`。状态依据契约、实际文件与用户审批。

详细方法见 [中文调用指南](docs/SKILL_USAGE.zh-CN.md)。

使用子代理时见 [最简委派文本与会话恢复](docs/SUBAGENT_EXECUTION.zh-CN.md)：只传本轮输入、范围和用户要求，公共素材判定、主体定位及 HTML 审阅由对应技能负责。测试仅凭流程能否完成时，额外制作指导必须留痕，不将带指导的试跑称为纯流程验证。

## 默认工作流

```text
画风参考 + 每页线框图 + 设计分辨率（宽 × 高 px）+ 文字／功能要求
  → 解析画风和线框 + 公共素材清单 + 锚点页        【停：约束确认】
  → 锚点页默认三套方案                         【停：选稿】【停：验收】
  → 从锚点页裁出公共参考板（不停）
  → 其余页面默认单候选；需比较时再扩展候选          【多候选停：选稿；全部页面停：验收】
  → 逐页：候选去重与复用 → 选区网页【停：用户确认本页切分和公共标记】
  → 逐页初切参考
  → 公共组件一批生成、自检 → 原切图／生成资源编号对比 【停：人工审核，默认通过，只标不通过＋备注】
  → 按审核结果只修不通过项，通过版本入库
  → 逐页：小图分组／大图单独重生 → 自动裁切 → Patchy 修整 → 叠回检查
  → 素材拼接网页：具名 Hierarchy、空组／文字、九点锚点、共享九宫格，保存 layout.json
  → 语义命名、登记，保存展示版本摘要              【停：一次交付验收，包含布局】
  → PNG + manifest + layout.json + ZIP；按需生成引擎 JSON
```

用户直接提供已确认原图时，登记来源与授权后从选区人工审核开始。三处保留程序检查：

- **确认记录**：用户确认在 `contracts/approvals.yaml` 追加原话及资产哈希；`validate_project.py --strict --delivery` 检查审批门槛、当前文件版本哈希和交付布局／图片快照。
- **选区人工审核**：用户在原网页点“确认完成”，服务记录 `reviewed_by: user`，`split_sprite_sheet.py --regions` 仍拒绝缺少记录、选区改动或源图不符的文件；每页须人工确认。
- **交付与布局验收合并**：用户 `delivery` 记录绑定交付包 SHA-256、布局路径、布局及图片摘要即可导出引擎 JSON，无需重复点击；文件或布局变化会使验收失效。

这些检查能发现漏掉或过期的确认，不能防止有意伪造记录。

多个页面保留独立选区和技术复核记录，不拼成一张图，各页确认后才能初切。公共素材和已完成页面的最终 PNG 登记在 `asset-library.json`（`asset_library.py` 生成），其他页面用 `library_ref` 复用；切图脚本将路径和落点写进各页 manifest，引用无效时拒绝通过。跨页公共组件可先在来源页标记，其他页引用待生成项，下一批统一生成并自检。被引用的公共组件不能在来源页删除或取消。

素材重生传入实际参考图，由脚本为单组件、素材板或背景发送固定提示词。裁切扣掉的区域按参考图补全，用户原话只追加到对应素材的新版本。每次请求保存实际提示词。[固定素材重生入口](skills/game-ui-component-breakdown/references/restoration-workflow.md#2-固定素材重生提示词)

各阶段的做法见对应技能：[页面生成](skills/game-ui-page-generator/SKILL.md)、[组件拆解与公共素材](skills/game-ui-component-breakdown/SKILL.md)、[选区复核与切图](skills/game-ui-sprite-sheet-splitter/SKILL.md)、[素材修复与 Patchy 修整](skills/game-ui-component-breakdown/references/restoration-workflow.md)。`build_sprite_atlas.py` 等 Atlas 工具保留供单独使用，不属于默认流程。

输入格式和启动方式见[素材拼接审核](skills/game-ui-component-breakdown/references/layout-review.md)。agent 先生成具名 GameObject 层级（含独立文字与空组）、锚点和共享资源，再运行 `python3 scripts/layout_review_server.py specs/<project-id>`。网页支持 Hierarchy 分组／重命名、Transform 九点锚点、公共资源九宫格及跨页引用，原图可透明叠加且不可选中。所有编辑保存到 layout.json，并完整进入引擎交付 JSON；已有人工布局优先恢复。

## 特性

- 8 个可自动触发或显式调用的 Cursor Agent Skills
- 需求、研究、计划、任务、契约和复现文档持久化
- 页面和组件提示词、图片、状态、版本及来源可追踪
- PNG 真实尺寸、透明通道和 SVG 尺寸校验
- 自动化测试与 GitHub Actions 持续验证
- 图片工具不可用时安全降级为 `pending-generation`

## 目录

```text
skills/
  game-ui-workflow/
  game-ui-product-design/
  game-ui-specification/
  game-ui-extension/
  game-ui-page-generator/
  game-ui-component-breakdown/
  game-ui-sprite-sheet-splitter/
  game-ui-asset-pipeline/
templates/
  spec-kit/
  contracts/
scripts/
  init_project.py
  validate_project.py
  validate_skills.py
  split_sprite_sheet.py
  dedupe_sprite_regions.py
  prepare_sprite_reuse.py
  asset_library.py
  sprite_review.html
  sprite_review_server.py
  layout_review.html
  layout_review_server.py
  build_sprite_atlas.py
  export_engine_manifest.py
schemas/
config/
tests/
install.sh
specs/
examples/
```

## 安装

使用一键安装脚本安装到指定项目：

```bash
./install.sh --project /path/to/your-game
```

安装为个人技能：

```bash
./install.sh --personal
```

默认不会覆盖同名技能；确认升级时增加 `--force`。不要安装到 Cursor 内置的 `~/.cursor/skills-cursor/`。

完整的安装、显式调用、分阶段确认、页面批准和组件拆解示例见
[游戏 UI 技能调用指南](docs/SKILL_USAGE.zh-CN.md)。

仓库仅保留一个轻量完整示例：[欧美卡通生存商店：Token、语义切图、Atlas 与引擎 JSON](examples/factory-v2-shop/README.md)，素材与配置合计约 896 KiB。

示例入口见 [示例索引](examples/README.md)；分阶段操作见 [游戏 UI 技能调用指南](docs/SKILL_USAGE.zh-CN.md)。

视觉对比和完整操作链路见 [效果演示](docs/DEMO.zh-CN.md)。

## 快速开始

```bash
python3 scripts/init_project.py guofeng-card-rpg
python3 scripts/validate_project.py examples/factory-v2-shop
```

然后在 Cursor 中提出：

```text
使用 game-ui-workflow，为一款国风卡牌 RPG 设计首页和商城页。
我会提供画风参考和每页线框图，先解析并让我确认设计约束和公共素材清单，再从锚点页开始生成三套方案。其余页面默认沿用已选方向各生成一套；需要比较时才增加候选。
```

流程见上文“默认工作流”。

## 阶段调用

- “建立这个游戏的 UI 规范” → `game-ui-specification`
- “基于现有首页延展完整页面” → `game-ui-extension`
- “生成商城页视觉并保存图片” → `game-ui-page-generator`
- “把这个页面拆成透明背景组件” → `game-ui-component-breakdown`
- “把组件雪碧图切成单个 PNG 并打包” → `game-ui-sprite-sheet-splitter`
- “生成 9-slice、Atlas 和引擎 JSON” → `game-ui-asset-pipeline`
- “从需求一直做到组件交付” → `game-ui-workflow`

图片生成工具可用时，技能应实际生成并保存图片；不可用时保留完整提示词，将资源状态标为 `pending-generation`，不能伪造文件。

## 项目约束

- 每类事实只记一处：`spec.md` 记项目级信息，`contracts/` 记每页约束、画风、组件、确认原话和图片登记，`tasks.md` 记进度和核对结论；其他文件只引用，不抄写。`research.md`、`plan.md`、`quickstart.md` 和策划文档按需用 `init_project.py --with` 建立。
- `contracts/` 是跨阶段视觉一致性的唯一来源；后续阶段不得静默改写。
- 页面生成一次只处理一个页面，锚点页最先；仅选稿不等于批准。所有指定页面验收后才进入组件拆解。
- 用户的每次明确确认记入 `contracts/approvals.yaml`；第一轮选区由用户在选区网页确认，最终用户验收绑定所展示版本，不把技术通过写成用户批准。
- 所有资源必须登记到 `contracts/asset-manifest.yaml`。
- 修改项目后运行校验脚本；失败项修复前不得宣称交付完成。

## 质量检查

```bash
python3 -m unittest discover -s tests -v
python3 scripts/validate_skills.py
python3 scripts/validate_project.py examples/factory-v2-shop --strict
```

GitHub Actions 会在 push 和 pull request 时自动运行这些检查。

## 参与贡献与版本

- 贡献方式：[CONTRIBUTING.md](CONTRIBUTING.md)
- 版本记录：[CHANGELOG.md](CHANGELOG.md)
- 发布与安装：[docs/RELEASE.md](docs/RELEASE.md)
- 兼容性说明：[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)
- Factory v2 架构：[docs/GAME_UI_FACTORY_V2.zh-CN.md](docs/GAME_UI_FACTORY_V2.zh-CN.md)
- 路线图与未实现能力：[docs/ROADMAP.md](docs/ROADMAP.md)
- 隐私与版权：[docs/SECURITY.md](docs/SECURITY.md)
- 契约迁移：[docs/MIGRATION.md](docs/MIGRATION.md)
- 问题与建议：[GitHub Issues](https://github.com/guiguiyan930-source/game-ui-design-workflow/issues)

## 项目来源与演进

本仓库由作者此前创建并维护的四个游戏 UI 技能整合演进而来：

- [Game-UI-Extension](https://github.com/guiguiyan930-source/Game-UI-Extension)
- [game-ui-page-generator](https://github.com/guiguiyan930-source/game-ui-page-generator)
- [game-ui-specification](https://github.com/guiguiyan930-source/game-ui-specification)
- [game-ui-component-breakdown](https://github.com/guiguiyan930-source/game-ui-component-breakdown)

这些仓库属于同一作者的早期实践，并非本项目引入的第三方技能。整合原因、能力映射和新增内容见 [ORIGIN.md](ORIGIN.md)。
