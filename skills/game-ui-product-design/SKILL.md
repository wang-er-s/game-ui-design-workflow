---
name: game-ui-product-design
description: >-
  Writes and maintains game design docs (GDD), PRD, and UI interaction logic when users ask for
  planning before generating UI visuals. Use when users ask for a game design plan, PRD, product
  requirements, UI interaction logic, interaction flows, or state machines.
---

# 游戏策划 · PRD · UI 交互（按需）

本技能仅在用户要求策划文档，或项目确实需要补充玩法、需求与交互定义时调用。默认 UI 生成流程不要求先完成三份文档；若本项目启用了这些文档，页面生成应遵守已批准内容，不得把 draft 当成已确认约束。

## 输出文件

写入 `specs/<project-id>/`：

| 文件 | 中文名 | 用途 |
|---|---|---|
| `gdd.md` | 游戏策划方案 | 定位、核心循环、系统清单、经济与养成（策划层） |
| `prd.md` | 产品需求文档 | P0/P1 需求、信息架构、交付范围、验收 |
| `interaction.md` | UI 交互逻辑 | 导航、主流程、控件行为、状态机、跨页链路 |

模板来源：仓库 `templates/spec-kit/gdd.md`、`prd.md`、`interaction.md`。项目已初始化则直接编辑现有文件，不要另起平行文档。

## 何时使用

- 用户明确要求生成策划方案、PRD 或交互逻辑
- 新项目尚无视觉，且用户希望先明确游戏定位、需求范围或交互流程
- 用户要求延展或生图，并指出相关产品范围／状态机尚未定义
- 玩法或页面范围变更，需要回写需求与交互

缺少策划文档本身不是启动本技能或阻塞页面生成的充分理由。

## 输入

优先读取：

- `spec.md`，以及已启用的 `research.md`、`plan.md`
- 已有的 `gdd.md` / `prd.md` / `interaction.md`
- 若已有：`contracts/screen-contract.yaml`

信息不足时：只询问题材、平台、核心玩法、首发页面范围等阻断问题；其余给可调整默认值并标注。

## 工作流

复制并跟踪：

```text
进度:
- [ ] 1. 确认或初始化项目目录
- [ ] 2. 撰写/更新 gdd.md
- [ ] 3. 撰写/更新 prd.md
- [ ] 4. 撰写/更新 interaction.md
- [ ] 5. 交叉检查三文档一致
- [ ] 6. 停在人工批准门禁
```

### 1. 项目目录

策划三文档默认不建。项目目录或三文档不存在时执行（已有文件不会被覆盖）：

```bash
python3 scripts/init_project.py <project-id> --with gdd prd interaction
```

### 2. `gdd.md`（游戏策划方案）

必须覆盖：

- 一句话定位、目标用户、卖点（≤3）
- 核心循环表（回流 → 准备 → 玩法 → 成长 → 商业）
- 系统清单与优先级（`must-have` / `genre-specific` / `optional`）
- 资源与经济（策划层概述，禁止假装已有服务端公式）
- 养成与进度轴、世界观最小集、风险约束

`文档状态.status` 先保持 `draft`，待用户批准后再改 `approved`。

### 3. `prd.md`（产品需求）

必须覆盖：

- 产品目标与可验证成功指标
- 非目标（明确不做）
- P0 / P1 / P2 需求表（每条对应页面或系统）
- 信息架构与本迭代页面交付范围
- 数据依赖、边界异常、验收清单

每条 P0 必须能被后续某个 `screen-id` 承接。

### 4. `interaction.md`（UI 交互逻辑）

必须覆盖：

- 全局交互原则、全局导航、全局状态
- 每个 must-have 页面：目的、进出、主流程、控件表、状态机
- 跨页链路（至少核心循环相关）
- 「与视觉稿的约束」：首屏必露信息、禁遮挡区、主操作强调

状态名尽量与后续 `screen-contract.yaml` 的 `states` 一致（如 `default` / `loading` / `incomplete` / `low-currency`）。

### 5. 交叉检查

- `gdd` 核心循环中的界面 ⊆ `prd` 页面范围
- `prd` P0 页面 ⊆ `interaction` 分页面章节
- 商业/破坏性操作在 `interaction` 中有确认或失败路径
- 三文档互不矛盾；空洞模板不得标为 approved

### 6. 人工门禁（必须停止）

完成后输出：

```text
当前步骤：按需策划与 PRD／交互设计
完成状态：draft，等待批准
本步产物：gdd.md、prd.md、interaction.md
需要你检查：定位与循环、P0 范围、分页面主流程与状态
可选操作：修改文案 / 增删系统 / 批准三文档 / 明确跳过门禁
进入下一步的条件：本次要求的内容已完成；文档获用户批准，或用户明确要求保留 draft／跳过。
可直接复制的下一步调用文本：
批准 @specs/<project-id>/gdd.md、prd.md、interaction.md。
下一步按用户要求继续；需要页面设计时，从总控当前阶段进入约束确认或页面生成。
```

**本技能范围内**，策划文档须经用户批准后才能作为项目的已确认产品约束。若用户选择跳过或当前任务不需要这些文档，不得以本技能门禁阻止默认 UI 工作流。
用户说「跳过策划门禁」时：在 `tasks.md` 写明原因，三文档可保持 draft，但不得假装已批准。

## 批准操作

用户批准后：

1. 将三文档 `文档状态.status` 改为 `approved`
2. 更新 `tasks.md` 对应 `[product]` 项
3. 项目启用了 `plan.md` 时更新其质量门禁勾选
4. 建议下一步：`game-ui-specification` 或（样式已批准时）`game-ui-extension`

## 与其他技能的关系

```text
game-ui-product-design     ← 用户要求或项目需要时调用
game-ui-specification / 页面原型 / extension ← 按当前 UI 任务调用
game-ui-page-generator     ← 遵守已启用且已批准的策划文档；未启用时不设策划前置门槛
```

总控 `game-ui-workflow` 仅在用户要求或项目需要策划内容时调用本技能；不因“完整生成”自动触发，也不以策划三文档缺失阻塞生图。

## 完成定义

- 三文件存在于项目根且无 `{{PROJECT_ID}}` 占位符
- 各含 `status: draft` 或 `approved`
- 内容可支撑屏幕延展与单页生图（非空模板）
- 已停在批准门禁，或已按用户指示完成批准/跳过记录
