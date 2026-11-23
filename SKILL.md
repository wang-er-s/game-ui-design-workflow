---
name: game-ui-design-workflow
description: Provides game UI design workflows, page image generation, component restoration, sprite slicing, and PNG delivery using the bundled skills and Python tools. Use when designing game interfaces, generating game UI pages, extracting UI assets, or using the game-ui-design-workflow repository.
---

# 游戏 UI 设计工作流入口

本目录是一套完整的技能与工具仓库。本文件负责导航；按当前任务读取对应阶段技能，不一次性加载全部文档，也不重复实现已有脚本。

## 路径与执行约定

- 以本文件所在目录为仓库根目录；下文链接和路径均相对此目录，不能假定它等于当前工作目录。
- 保留 `skills/`、`scripts/`、`templates/`、`schemas/`、`config/` 和 `docs/` 的目录关系；只复制本文件不能获得完整能力。
- 子技能中的 `scripts/...`、`templates/...` 和默认 `specs/...` 均相对仓库根目录；子技能 Markdown 的相对链接则相对该 Markdown 文件。
- 默认在仓库根目录执行命令，产物写入 `specs/<project-id>/`。用户指定其他产物目录时，先检查相应脚本支持的参数；不要把 `init_project.py --root` 当成纯输出目录参数，它还决定模板来源。
- 已有项目先读取其 `spec.md`、`tasks.md` 和相关 `contracts/`，继续已有状态，不重新初始化或覆盖成果。

## 选择入口

| 当前任务 | 需要读取的技能 |
| --- | --- |
| 完整流程、多阶段任务、无法确定阶段 | [总控工作流](skills/game-ui-workflow/SKILL.md) |
| 游戏策划、PRD、交互逻辑 | [产品设计](skills/game-ui-product-design/SKILL.md) |
| UI 规范、统一风格、设计契约 | [UI 规范](skills/game-ui-specification/SKILL.md) |
| 页面清单、玩家旅程、扩展页面 | [页面延展](skills/game-ui-extension/SKILL.md) |
| 画风与线框驱动的多方案选稿、选中方案细化 | [页面生成](skills/game-ui-page-generator/SKILL.md) |
| 页面拆解、透明组件、素材重生与修复 | [组件拆解](skills/game-ui-component-breakdown/SKILL.md) |
| 选区审核、雪碧图切割、PNG 与 ZIP | [切图交付](skills/game-ui-sprite-sheet-splitter/SKILL.md) |
| 公共资源生成后的原切图对比、默认通过、拒绝项与备注 | [公共资源人工审核](skills/game-ui-component-breakdown/references/shared-resource-review.md) |
| 最终 PNG／文字拼接、Hierarchy 分组与命名、九点锚点、共享九宫格、布局确认 | [素材拼接审核](skills/game-ui-component-breakdown/references/layout-review.md) |
| 用户明确要求 9-slice、Atlas 或引擎 JSON | [资产管线](skills/game-ui-asset-pipeline/SKILL.md) |

单阶段任务直接读取相应技能及其必要引用；完整任务先读总控，再按阶段加载。阶段执行细则以相应技能为准，README 和调用指南中的历史示例不替代当前技能规则。

涉及委派时，先读 [Subagent 执行与证据检查](docs/SUBAGENT_EXECUTION.zh-CN.md)，使用其中的最简任务模板；本轮输入和范围由父会话提供，公共素材、保真与 HTML 审阅的通用做法由阶段技能负责。

## 开始使用

以下命令在仓库根目录执行。需要运行 Python 工具时先检查 Python 及 `requirements.txt` 中的依赖；缺失时报告具体依赖。

新项目使用稳定的小写字母、数字和连字符 ID：

```bash
python3 scripts/init_project.py <project-id>
```

完整流程有两种入口：画风／线框入口先确认约束与公共素材清单，锚点页默认 A／B／C，其他页面默认沿用所选方向生成一套，只有需要比较时才增加候选；已确认原图入口登记来源与用户明确授权后直接拆解，不重走选稿。所有生成页面仍需验收。源页定稿后由用户在选区网页确认切分与公共组件、初切参考、制作公共素材，展示编号对比页由用户审核后定稿入库，再逐页制作独立组件、按真实落点拼接，最后交付验收。保真任务按组件技能的分支执行，不强制所有素材整件重生。策划三文档和 Atlas／引擎交付均按需，不是默认前置或产物。

- 停顿点以总控为准；选区须由用户在原审核网页逐页确认；布局技术复核通过后直接继续。公共素材生成后必须展示原切图与生成结果并等待人工审核：默认通过，用户只标不通过项并可备注。原图授权不等于公共素材审核或最终交付批准；多候选选稿不等于验收，单候选明确直接采用时可一次完成。
- 用户决定向 `contracts/approvals.yaml` 追加真实原话；用户在选区页点击“确认完成”后由服务记录 `reviewed_by: user`；源图、选区或公共标记改变后重审。
- agent 生成语义命名的 GameObject 层级、独立文字、空分组、九点锚点及公共资源，并展示拼接网页。保存的 layout.json 与素材绑定同一次用户交付验收；按需导出引擎 JSON 不再要求重复确认布局，后续变更使旧验收失效。
- 生图使用当前环境实际可用的图片生成／编辑工具；参考图必须实际传入。组件、素材板及背景重生使用固定通用模板保留原图感觉；agent 仅补充剔除、生成／保留及补全的内容与位置，不追加图片效果描述，调用方法见[固定素材重生提示词](skills/game-ui-component-breakdown/references/restoration-workflow.md#2-固定素材重生提示词)。工具不可用时保存提示词并标记 `pending-generation`，不把裁片冒充重生成素材。
- 需要 Patchy 的尺寸修整使用本机 `/Applications/Patchy.app`，不可用时标记待处理；保真分支另按主体登记核对尺寸与效果边距。
- 每阶段读取并更新 `tasks.md`，记录真实文件、版本和资源来源。先完成用户可审阅的 HTML 与候选包，明确待验收及剩余问题；未批准不标最终交付，不覆盖已批准资源。

交付前运行严格交付校验；错误和警告都须修复，不能以记录限制代替通过：

```bash
python3 scripts/validate_project.py specs/<project-id> --strict --delivery
```

## 调用示例

```text
读取 game-ui-design-workflow/SKILL.md，按其中的总控工作流新建项目 my-game。
我要设计首页和商城页，设计分辨率为 1080 × 1920。
我会提供画风参考和每页线框图；先解析并让我确认约束和公共素材清单，再从锚点页开始给出三套方案供我选稿；其余页面默认沿用已选方向各生成一套，只有需要比较时才增加候选。所有页面都由我验收。
```

```text
读取 game-ui-design-workflow/SKILL.md，按总控处理我明确指定用于拆解／还原的页面。
页面与文件：<页面 ID 和可读原图路径>；输出：<项目目录>。
完成独立素材和 HTML 原图／重组／组件展示，做到待最终验收。
```
