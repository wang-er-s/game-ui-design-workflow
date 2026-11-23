# 游戏 UI 技能调用指南

本文说明如何在 Cursor 中安装和调用技能。流程规则以各技能文件为准，本文只给调用方法和示例。

默认流程（详见[总控技能](../skills/game-ui-workflow/SKILL.md)）：

1. 提供已确认原图，或画风参考与每页线稿／线框图；补齐设计分辨率及文字／功能要求。
2. 原图入口提取约束并复用用户明确授权，跳过步骤 3～5；生成入口解析后一次确认设计约束、公共素材清单和锚点页。
3. 锚点页：默认三套方案 → 选稿 → 细化或直接采用 → 验收。
4. 从锚点页裁出公共元素排成参考板，只供生成其余页面参考，不单独确认。
5. 其余页面按批带参考板，默认沿用已选方向各生成一套；用户要求比较或有实质设计分歧时才增加候选，多候选才停下选稿，所有页面均验收。
6. agent 准备候选选区；用户在原网页逐页确认后初切参考；公共组件一批生成、自检后，提供稳定编号的原切图／生成资源对比页，等待人工审核。默认通过，用户只标不通过项并可备注；只修被标记项，通过版本入库后再逐页制作、裁切、Patchy 修整和叠回检查。
7. 保存拼接布局及展示版本摘要，一次交付验收覆盖素材和布局；审批绑定交付包 SHA-256 及布局／图片摘要后，输出 PNG、manifest、layout.json 和 ZIP。引擎 JSON 复用同次验收，默认不生成 Atlas。

生成入口保留约束确认和页面验收；锚点页默认三套，其他页面默认单候选，只有多候选才停下选稿。明确直接采用时，同一原话可同时完成选稿和验收。原图入口复用明确授权。公共素材生成后按[人工对比审核](../skills/game-ui-component-breakdown/references/shared-resource-review.md)停下等待用户提交；最终交付只验收一次并绑定精确版本。审核页默认通过，只标不通过或填写备注。

用户每次明确确认会记入项目的 `contracts/approvals.yaml`；选区人工审核由审核服务写入选区 JSON，用户点击“确认完成”后记录 `reviewed_by: user`；仅保存草稿不算确认。选区、公共标记或源图变化后须重审。审核页每个框选一种类型：导出素材、公共组件、引用或仅清理背景。多个页面保持独立选区和记录；已导出元素用“引用”选择素材库中的同一份，不再重复导出。跨页元素可在来源页标为“公共组件”并填组件 ID，其他页随后引用；左侧公共组件页签可查看来源和引用关系。

第 5 节及以后提供按需策划、原型、风格延展和独立资产交付的阶段示例，不是默认流程的前置条件。已批准的策划文档仍须遵守；生图前无需为了流程补齐三文档。Atlas／引擎交付示例仅供单独请求时参考。

默认调用示例：

```text
使用 game-ui-workflow。我会提供画风参考和每页线框图，先补齐设计分辨率（宽 × 高 px）及文字／功能要求，解析并让我确认约束和公共素材清单。
从锚点页开始默认给出三套完整方案和差异说明供我选稿；其余页面默认按已选方向各生成一套，只有需要比较时才增加候选。按我的决定细化或直接采用，页面完成后交我验收。
全部页面验收后，让我在选区网页确认切分和公共标记，再分组生成、裁切和自检，最后把素材与重组网页一起交我验收，再交付 PNG 和 ZIP。
```

只做组件阶段时直接调用组件技能，它会按需读取修复规则和切图脚本：

```text
使用 game-ui-component-breakdown，读取已验收页面、组件清单和选区。
按 references/restoration-workflow.md 保留原设计、修复提取瑕疵；先列背景保留／移除清单，大底板生成连续整体。
按实际主体裁片，用本机 Patchy 做必要尺寸修整，保留旧版，最后拼回原页供我检查。
```

## 1. 技能清单

- `game-ui-workflow`：规定阶段顺序、停顿节点、确认记录和生图失败处理，编排其余技能；每阶段读取更新 `tasks.md`。
- `game-ui-product-design`：按需撰写 `gdd.md`、`prd.md`、`interaction.md`。
- `game-ui-specification`：分别解析画风参考与线框，列出公共素材清单并选出锚点页，由用户确认后维护视觉与页面契约。
- `game-ui-extension`：按需扩展玩家旅程、页面地图与 `screen-contract.yaml`。
- `game-ui-page-generator`：锚点页默认生成三套完整方案；其余页面默认生成一套，只有需要比较时增加候选。多候选时选稿，页面均须验收。
- `game-ui-component-breakdown`：制作公共参考板和最终公共素材；根据初切图重生组件，小图按组合板生图、大图和背景单独生成并补全。
- `game-ui-sprite-sheet-splitter`：用户在选区网页确认后初切，重生后自动裁切，输出 PNG 和 ZIP。
- `game-ui-asset-pipeline`：历史独立交付能力，不属于当前默认流程。

一般项目优先调用 `game-ui-workflow`；只修改某一阶段时调用对应子技能。

策划三文档为可选输入；如果项目已有获批准的策划文档，后续设计仍应遵守。

## 2. 安装技能

### 安装到当前项目

在目标项目根目录执行：

```bash
mkdir -p .cursor/skills
cp -R /Users/csl/game-ui-design-workflow/skills/* .cursor/skills/
```

这种方式会把技能随项目共享给团队。

### 安装为个人技能

```bash
mkdir -p ~/.cursor/skills
cp -R /Users/csl/game-ui-design-workflow/skills/* ~/.cursor/skills/
```

个人技能可用于本机的其他项目。不要复制到 `~/.cursor/skills-cursor/`，该目录由 Cursor 管理。

安装后新建或继续一个 Agent 对话即可。技能不要求固定斜杠命令；直接在请求中写出技能名最可靠。

## 3. 初始化 UI 项目

在本仓库根目录执行：

```bash
python3 scripts/init_project.py <project-id>
```

`project-id` 只使用小写字母、数字和连字符，例如：

```bash
python3 scripts/init_project.py moon-palace-rpg
```

生成位置：

```text
specs/moon-palace-rpg/
├── spec.md
├── tasks.md
├── contracts/
├── prompts/
└── assets/
```

默认只建这两份文档：`spec.md` 写项目级信息，`tasks.md` 写进度和核对结论；每页约束、画风、确认原话和图片登记都在 `contracts/` 里，各记一处。需要策划方案、研究记录、排期或复现说明时再加：

```bash
python3 scripts/init_project.py moon-palace-rpg --with gdd prd interaction
python3 scripts/init_project.py moon-palace-rpg --with research plan quickstart
```

如果希望 Agent 自动初始化，可以直接调用总控技能：

```text
使用 game-ui-workflow 新建项目 moon-palace-rpg。
这是一个国风神话卡牌 RPG，手机竖屏 9:16，先完成需求澄清和 UI 规范。
请把所有产物写入 specs/moon-palace-rpg，不要只在对话中回答。
```

## 4. 引用需求和图片

在 Cursor 对话中通过 `@` 引用项目文档、参考图或已有视觉稿：

```text
使用 game-ui-workflow。
读取 @specs/moon-palace-rpg/spec.md 和 @references/home.png，
分析参考图的色彩、材质、光源和布局，但不要复刻其中的商标或角色。
```

推荐至少提供：

- 游戏类型与核心玩法
- 目标平台和比例
- 首个页面
- 视觉关键词或参考图片
- 是否需要实际生图
- 需要拆解的组件范围

信息不足时，技能会使用可调整的默认值；题材、平台、比例或交付范围不明确时会先询问。

## 5. 按需分阶段示例

以下示例只在项目需要对应产物时使用。默认流程无需先写 GDD／PRD／交互文档或原型，直接从已确认原图或画风与线框进入约束确认和锚点页；已有批准的策划文档仍须遵守。

### 按需：策划与 PRD

```text
使用 game-ui-product-design，读取 @specs/<project-id>。
按本项目需要完成 gdd.md、prd.md、interaction.md；完成后停止等我批准。
若本项目启用这些策划文档，批准前不要根据其未定内容生成页面视觉。
```

只有项目需要完整策划时才检查三文档的状态、核心循环、P0 需求与分页面状态机；不需要时在 `tasks.md` 记为“不适用”，不阻塞后续工作。

### 按需：原型生成视觉

目标：用一个基准页面验证题材、构图和信息层级；不是默认流程必经阶段。

开始前确认：

- 仅当本项目启用策划三文档时，确认其已批准或在 `tasks.md` 记录不适用
- 已创建 `specs/<project-id>/`
- 已明确游戏类型、平台、比例和首个页面
- 有参考图时使用 `@图片路径` 引用
- `style-contract.yaml` 可以处于 `draft`

调用：

```text
使用 game-ui-workflow，当前执行第 2 步“原型生成视觉”。
项目目录是 @specs/moon-palace-rpg。

若本项目启用策划三文档，先确认其已批准；否则读取 `spec.md` 和 `contracts/` 后直接继续。
为 screen-id=home 生成一张基准原型视觉：
1. 补全最小可用的视觉约束；
2. 输出页面定位、布局、组件清单、正向提示词和反向限制；
3. 实际调用图片生成工具；
4. 保存提示词到 prompts/pages/home.md；
5. 保存图片到 assets/pages/home-v1.png；
6. 更新 screen-contract.yaml 和 asset-manifest.yaml；
7. 保持 approved=false，等待我验收。

完成后请按“本步产物、检查重点、可选调整、下一步调用文本”给出操作指引。
```

本步产物：

- `prompts/pages/home.md`
- `assets/pages/home-v1.*`，或图片工具不可用时的 `pending-generation`
- `screen-contract.yaml` 中的首页定义
- `asset-manifest.yaml` 中未批准的页面条目

用户检查：

- 主操作能否在三秒内识别
- 主视觉是否符合游戏题材
- 顶部资源、中部内容和底部导航是否层级清楚
- 比例、安全区、文字策略是否合理
- 是否存在乱码、商标、按钮变形或元素粘连

如果构图不满意：

```text
保持当前 UI 风格不变，只修正 home-v1 的构图：
【写明问题，例如主按钮不突出、入口太多、角色遮挡】。
生成 home-v2，保留 v1，不要开始风格切换或页面延展。
```

进入下一步的条件：原型构图和功能层级基本成立；页面仍可保持未批准状态。

### 第三步：UI 风格切换

目标：在相同页面结构下比较不同视觉方向，选定后冻结为全项目风格。

不要直接覆盖原型。每个风格方案生成独立版本，并在 manifest 保留来源关系。

调用：

```text
使用 game-ui-workflow，当前执行第 3 步“UI 风格切换”。
读取 @specs/moon-palace-rpg 和现有 home-v1。

保持首页的信息结构、主操作和组件位置不变，
将视觉从【当前风格】切换为【目标风格】：
- 目标关键词：【例如青白玉石、冷月银、轻盈半透明】
- 保留内容：【例如月轮构图、六项底部导航】
- 禁止内容：【例如暖金主色、厚重金属、复杂纹理】

先生成候选 style-contract；
再生成 home-v2 作为风格对比稿，不覆盖 home-v1。
完成后列出两个版本在色彩、材质、光源、圆角、图标和可读性上的差异，
等待我选择，不要开始 UI 延展。
```

用户选择风格：

```text
确认采用 home-v2 的视觉方向。
将对应 style-contract.yaml 设为 approved，
将 home-v2 标记为 approved，home-v1 保留为历史方案；
同步更新 screen-contract.yaml 和 asset-manifest.yaml。
完成后给出第 4 步“UI 延展”的建议页面列表和调用文本。
```

本步检查：

- 风格切换只改变视觉语言，不破坏原型的信息架构
- 色值、材质、光向、圆角、描边和图标视角均进入契约
- 只有被选中的风格和基准页标记为 `approved`
- 未采用版本保留，不伪装成最终资源

进入下一步的条件：`style-contract.yaml` 已批准，至少一个基准页面已批准。

### 第四步：UI 延展

目标：以批准的风格和基准页扩展页面系统，再逐页生成视觉。

先做屏幕地图，不要立即批量生图：

```text
使用 game-ui-workflow，当前执行第 4 步“UI 延展”。
读取 @specs/moon-palace-rpg、已批准的 style-contract 和 home 基准页。

先调用 game-ui-extension：
1. 根据玩家旅程找出首发版本必需页面；
2. 标记 must-have、genre-specific 和 optional；
3. 为每页定义目的、入口、主操作、依赖、组件、状态和边界场景；
4. 更新 plan.md、screen-contract.yaml 和 tasks.md；
5. 按依赖关系给出页面生成批次。

本轮不要生成图片。完成后等待我确认页面范围，
并给出“建议先生成哪一页、原因、下一步调用文本”。
```

确认页面范围后，逐页生成：

```text
页面范围确认。现在只生成 screen-id=formation。
使用 game-ui-page-generator，严格继承已批准的 style-contract 和 home 基准页。
保存 formation-v1、提示词和 manifest 条目，approved=false。
完成后停止，给出本页检查重点和下一页建议。
```

每完成一页，用户需要：

1. 查看视觉稿。
2. 要求修订或明确批准。
3. 批准后再生成下一页。
4. 不满意时生成 `v2`，不要覆盖 `v1`。

本步检查：

- 新页面延续色彩、材质、光向、圆角和导航规则
- 功能重点随页面变化，但不另起视觉系统
- 页面之间入口、返回路径和状态闭合
- 每次只生成一个页面，资源均登记到 manifest

进入下一步的条件：需要拆解的源页面已标记 `approved: true`。

### 第五步：UI 组件拆解

目标：把批准页面拆成可复用、可合成、可开发交付的独立素材。

先确认拆解范围：

- 页面专属：背景、角色底座、主题装饰
- 跨页复用：按钮、卡片、导航、货币栏、图标
- 需要的状态：默认、按下、选中、禁用、锁定、已领取

调用：

```text
使用 game-ui-workflow，当前执行第 5 步“UI 组件拆解”。
源页面为已批准的 screen-id=home。

调用 game-ui-component-breakdown，拆解：
1. 无 UI 控件和角色的首页背景；
2. 无文字主按钮的默认、按下、禁用状态；
3. 六个底部导航图标；
4. 金币、月玉、体力图标；
5. 页面主题装饰。

要求：
- 除背景外全部透明背景；
- 使用“雪碧图模式”生成组件合图，所有元素完整、互不接触并留有间距；
- 雪碧图只作为待切割中间产物，不作为最终组件交付；
- 每个组件仍需单独保存提示词和契约；
- 文件名包含 component-id、state 和版本；
- 更新 component-contract.yaml 和 asset-manifest.yaml。

完成后按“雪碧图路径、组件数量、元素间距、背景类型、下一步拆分参数”给出指引，
不要提前声称已经得到独立 PNG。
```

本步检查：

- 源页面已批准
- 非背景组件存在透明通道
- 无文字、乱码、脏边、裁切和背景残留
- 同组图标的透视、描边和光源一致
- 主按钮与次按钮视觉权重正确
- 每个元素完整且互不粘连

进入下一步的条件：组件雪碧图已经生成并登记，背景透明或颜色基本统一。

### 第六步：雪碧图拆分与 PNG 打包

目标：把组件合图自动切成单元素透明 PNG，生成坐标清单并打包 ZIP。

调用：

```text
使用 game-ui-workflow，当前执行第 6 步“雪碧图拆分与 PNG 打包”。
输入雪碧图是 @specs/moon-palace-rpg/assets/sprites/home-components.png。

调用 game-ui-sprite-sheet-splitter：
1. 去掉标题、按钮文案、数字标签、水印和文字残影；
2. 自动判断透明背景或纯色背景；
3. 检测互不接触的独立元素；
4. 导出单元素透明 PNG 到 assets/sprites/home-components/items；
5. 生成 sprite-manifest.yaml，记录坐标、尺寸和文件名；
6. 打包为 packages/home-components-png.zip；
7. 更新 sprite-contract.yaml 和 asset-manifest.yaml；
8. 检查文字、裁断、粘连、阴影、透明边缘和 ZIP 完整性。

完成后列出成功切片、修正记录、仍未解决的问题和下载包路径。
```

对应命令：

```bash
python3 scripts/split_sprite_sheet.py \
  specs/moon-palace-rpg/assets/sprites/home-components.png \
  --output-dir specs/moon-palace-rpg/assets/sprites/home-components/items \
  --zip specs/moon-palace-rpg/packages/home-components-png.zip \
  --mode auto \
  --prefix home-component
```

误切调整：

- 元素被拆碎：提高 `--connect-gap`
- 多个元素粘连：降低 `--connect-gap`
- 背景残留：调整 `--background-tolerance`
- 小图标消失：降低 `--min-area`
- 发光被裁断：提高 `--padding`

本步检查：

- 每张 PNG 只包含一个完整元素
- 每张 PNG 不含标题、按钮文案、数字标签、水印或文字残影
- PNG 具有真实透明通道
- 原图坐标、实际尺寸和 manifest 一致
- 阴影与发光没有被裁断
- ZIP 可解压并包含所有 PNG 和 manifest
- 原始雪碧图、拆分目录和压缩包均可追踪

### 第七步：素材拼接网页

全部素材拆分与修整后，agent 按[素材拼接审核](../skills/game-ui-component-breakdown/references/layout-review.md)生成 v2 layout-draft.json：预先命名 GameObject，组织空组／图片／独立文字的父子层级，设置九点锚点和共享资源。图片落点来自原页面，不能使用素材板裁切坐标；每页保留 source 作锁定原图叠加。

```bash
python3 scripts/layout_review_server.py specs/<project-id>
```

打开本地网址：左侧 Hierarchy 可分组、重命名、拖放父级；右侧 Transform 可调整位置、尺寸与九点锚点，空组也支持这些操作。公共资源面板设置普通／九宫格及四边距，可引用到其他页面并共享切片配置。原图透明度可调且不可选，文字独立可编辑。保存 layout.json 后，保留 /api/layout 的 destination、layout_sha256 和 images_sha256，再展示这一版本。用户明确交付验收后，将其原话和上述快照写入 approvals.yaml 的 delivery；引擎 JSON 复用该记录，无需再点“确认布局”。旧网页确认仍兼容；实际布局或图片变化后旧验收失效，不能替旧记录补写新版本摘要。

### 第八步：9-slice、Atlas 与引擎交付（按需）

目标：把语义 PNG 转成开发可读取的 Atlas 和引擎 JSON。

```text
使用 game-ui-asset-pipeline。
先完成包含当前 layout.json 的交付验收；再检查 sprite-contract.yaml 中每个 item 已关联
component_id、state、semantic_name 和 slice，9-slice margins 已人工预览。

生成不旋转的 Atlas PNG 与 JSON，
再为 Godot、Unity 和 Cocos 生成 JSON handoff。
不要声称已经生成原生引擎工程文件。
```

对应命令：

```bash
python3 scripts/build_sprite_atlas.py specs/<project-id> --force
python3 scripts/export_engine_manifest.py specs/<project-id> --force
```

本步检查：

- 最终文件不是 `element-001.png`，而是稳定语义名称
- 9-slice 左右与上下 margins 保留可拉伸中心
- Atlas 无旋转、重叠、裁断或透明污染
- regions、pivot、state 与源 PNG 一致
- 各引擎 JSON 引用同一 Atlas
- 各引擎 JSON 的 layout 与网页保存的 bbox、层级、页面尺寸和最终 PNG 路径一致
- JSON handoff 与原生引擎导入能力明确区分

最终验收：

```text
使用 game-ui-workflow 验收整个项目。
运行 `validate_project.py --strict --delivery`，校验交付门槛和被验收文件哈希，
检查页面与组件 ID、选区、ZIP 内容、资源路径、真实尺寸、透明背景和版本来源；Atlas／引擎 JSON 仅在本次范围包含时检查。
修复所有错误与警告；`tasks.md` 记录已知限制供追踪，但不能替代严格校验通过。
```

### 每一步完成后的固定汇报格式

要求总控技能在每一步结束时使用：

```text
当前步骤：
完成状态：
本步产物：
需要你检查：
可选操作：
进入下一步的条件：
可直接复制的下一步调用文本：
```

这样用户无需记忆流程，也不会在页面未批准时误入组件拆解，或在雪碧图不存在时伪造切片包。

## 6. 端到端调用

以下提示按需执行规范、页面延展、组件拆解、雪碧图拆分和校验；Atlas／引擎 JSON 仅在用户要求开发交付时生成：

```text
使用 game-ui-workflow，为 moon-palace-rpg 完成一轮端到端 UI 设计。

要求：
1. 读取 specs/moon-palace-rpg 下与本次范围相关的现有文档和 contracts。
2. 根据现有输入解析设计约束、公共素材清单和锚点页，确认后开始生成；策划文档和页面延展按需补充。
3. 锚点页默认生成 A／B／C 三套方案，用户选稿、细化或直接采用并验收。
4. 其余页面默认按已选方向各生成一套；只有需要比较时才生成多候选，页面均由我验收。
5. 页面验收后拆解组件；公共组件生成、自检后先交我审核原图与生成资源对比。
6. 按页面需求裁切、整理并登记 PNG、manifest、layout.json 和 ZIP，展示该版本供我一次交付验收。
7. 仅在本次要求时生成 9-slice、Atlas 或引擎 JSON，并复用同一交付验收。
8. 为选稿、页面验收和交付记录绑定被确认文件的 SHA-256；提交所需素材和审核结果登记到对应契约。
9. 最后运行 validate_project.py --strict --delivery；有错误或警告时修复后再交付。
```

如果希望在关键阶段人工确认：

```text
使用 game-ui-workflow 分阶段执行。每完成一个阶段先停止并汇报变更：
第一阶段只完成 spec 和 style-contract；
我确认后再执行页面延展；
首页视觉必须经我明确批准后才能拆组件；
组件雪碧图生成后先让我检查，再执行自动切片和打包。
```

## 7. 单独调用子技能

### 7.1 生成 UI 规范

```text
使用 game-ui-specification，读取 @specs/moon-palace-rpg/spec.md。

为手机竖屏国风卡牌 RPG 建立可执行 UI 规范：
- 明确色值、字体层级、安全区、圆角、描边和按钮尺寸；
- 定义默认、按下、选中、禁用、加载和已领取状态；
- 写入 contracts/style-contract.yaml；
- 完成后将 status 设为 approved。
```

主要输出：

- `contracts/style-contract.yaml`
- `contracts/screen-contract.yaml` 中每页的固定内容与探索范围
- `tasks.md` 中的规范任务状态

### 7.2 延展页面系统

```text
使用 game-ui-extension，读取 @specs/moon-palace-rpg。
基于首页和核心循环扩展首发版本页面，不要无差别加入所有常见系统。

请为每个页面定义目的、入口、1–3 个主操作、依赖、组件、
默认/空/锁定/错误状态、边界场景和数据需求。
更新 plan.md、screen-contract.yaml 和 tasks.md。
```

主要输出：

- `plan.md` 中的页面路线与生成批次
- `contracts/screen-contract.yaml`
- 按优先级拆分的后续任务

### 7.3 生成一个页面

```text
使用 game-ui-page-generator，读取 @specs/moon-palace-rpg。
只生成 screen-id 为 home 的首页。

要求：
- 严格继承 style-contract.yaml；
- 输出具体布局、组件清单、正向提示词和反向限制；
- 实际调用图片生成工具；
- 保存到 assets/pages/home-v1.png；
- 提示词保存到 prompts/pages/home.md；
- 更新 screen-contract.yaml 和 asset-manifest.yaml；
- 未经我确认不要把 approved 设为 true。
```

页面技能一次只处理一个 `screen-id`。继续生成其他页面时，应明确继承已批准基准页：

```text
使用 game-ui-page-generator 继续生成 formation 页面。
继承已批准的 home 页面以及全部视觉契约，只改变页面功能重点。
```

### 7.4 批准页面

确认视觉稿符合要求后调用：

```text
检查 @specs/moon-palace-rpg/assets/pages/home-v1.png。
如果它满足比例、安全区、主操作、视觉契约和文字策略，
将对应 manifest 条目改为 approved，并同步 screen-contract.yaml；
如果不满足，列出问题并生成 v2，不要覆盖 v1。
```

只有页面 manifest 条目为 `approved: true`，组件技能才会继续。

### 7.5 拆解组件

```text
使用 game-ui-component-breakdown，读取已批准的 home 页面和全部 contracts。

拆解：
- 无 UI 控件的首页背景；
- 无文字主按钮的默认、按下、禁用状态；
- 六个底部导航图标；
- 金币、月玉和体力图标。

除背景外全部要求透明背景。默认每个组件单独生成；
如果后续需要自动切图，则使用雪碧图模式，保证元素完整、互不接触并留有间距。
```

主要输出：

- `contracts/component-contract.yaml`
- `prompts/components/<component-id>.md`
- `assets/components/`
- `contracts/asset-manifest.yaml`

### 7.6 拆分雪碧图并打包

```text
使用 game-ui-sprite-sheet-splitter，
读取 @specs/moon-palace-rpg/assets/sprites/home-components.png。

自动识别背景并把每个元素导出为透明 PNG，
保存坐标和尺寸 manifest，打包为 home-components-png.zip。
先去掉所有文字，再检查裁断、粘连、阴影、透明边缘和 ZIP 完整性，
更新 sprite-contract.yaml 和 asset-manifest.yaml。
```

主要输出：

- `assets/sprites/<pack-id>/items/*.png`
- `assets/sprites/<pack-id>/items/sprite-manifest.yaml`
- `packages/<pack-id>-png.zip`
- `contracts/sprite-contract.yaml`

### 7.7 打包 Atlas 与引擎 JSON

```text
使用 game-ui-asset-pipeline，
读取已批准的 sprite-contract、atlas-contract 和 export-contract。
确认语义命名与 9-slice margins 后生成 Atlas，
并导出 Godot、Unity、Cocos JSON handoff。
```

主要输出：

- `assets/atlases/<atlas-id>.png`
- `assets/atlases/<atlas-id>.json`
- `exports/<engine>/<atlas-id>.json`
- `contracts/atlas-contract.yaml`
- `contracts/export-contract.yaml`

## 8. 修改已有项目

### 修改整体风格

```text
使用 game-ui-specification，把整体视觉从深蓝鎏金调整为青白玉石。
先更新 spec.md 和 style-contract.yaml，
再将受影响的已生成页面和组件标记为 stale。
不要直接覆盖已批准资源。
```

### 增加新页面

```text
使用 game-ui-extension，为当前项目增加公会系统。
先补充公会大厅、成员、活动和管理页面契约，
说明它们与首页、聊天和活动中心的入口关系，不要立即生图。
```

### 重新生成页面版本

```text
使用 game-ui-page-generator，修正 home-v1 中主按钮不突出的问题。
保持其他契约不变，生成 home-v2，并在 manifest 中保留 v1 的来源关系。
```

## 9. 校验交付物

普通校验：

```bash
python3 scripts/validate_project.py specs/moon-palace-rpg
```

严格校验：

```bash
python3 scripts/validate_project.py specs/moon-palace-rpg --strict --delivery
```

也可以让总控技能执行：

```text
使用 game-ui-workflow 验收 @specs/moon-palace-rpg。
运行严格交付校验，修复审批缺漏／过期哈希、合同 ID、资源路径、尺寸、透明背景和 manifest 引用问题。
严格校验中的错误或警告都须修复；限制写入 tasks.md 便于追踪，但不会使校验通过。
```

## 10. 图片工具不可用时

技能必须安全降级：

- 保存完整正向提示词和反向限制
- 不创建虚假图片
- manifest 使用 `status: pending-generation`
- 设置 `approved: false`
- 图片工具恢复后根据提示词继续生成

调用示例：

```text
使用 game-ui-page-generator 生成 home 页面。
如果当前无法调用图片工具，只保存可直接执行的提示词，
并在 manifest 标记 pending-generation，不要伪造图片路径。
```

## 11. 推荐调用顺序

新项目：

```text
game-ui-workflow（从已确认输入和约束开始）
→ game-ui-product-design（仅用户需要 GDD / PRD / 交互设计时）
→ game-ui-specification（解析约束、公共素材清单和锚点页）
→ game-ui-extension（仅用户要求扩展页面系统时）
→ game-ui-page-generator（锚点页默认 A／B／C；其余页面默认单候选）
→ 页面批准
→ game-ui-component-breakdown
→ game-ui-sprite-sheet-splitter
→ game-ui-asset-pipeline（需要开发交付时）
→ validate_project.py
```

已有规范、只做单页：

```text
读取现有 spec.md、contracts 和适用的批准记录
→ game-ui-page-generator
→ 页面批准
→ game-ui-component-breakdown（可选）
→ game-ui-sprite-sheet-splitter（组件合图时可选）
→ game-ui-asset-pipeline（需要 Atlas 时可选）
```

只有参考图、需要扩展整套页面：

```text
game-ui-workflow
→ game-ui-product-design（仅用户需要策划文档时）
→ 参考图研究
→ game-ui-specification
→ game-ui-extension
```

## 12. 常见问题

### 技能没有自动触发

在请求第一句明确写：

```text
使用 game-ui-workflow。
```

并确认技能已安装到当前项目 `.cursor/skills/` 或个人 `~/.cursor/skills/`。

### 连续页面风格不一致

要求页面技能读取已批准页面、`style-contract.yaml` 和 `asset-manifest.yaml`，不要只引用聊天中的风格描述。

### 组件仍带背景或文字

明确指定“除背景外透明背景、不要文字、每个组件单独生成”，并检查 `component-contract.yaml` 中的 `transparent_background` 和 `text_policy`。

### 页面还没确认就开始拆组件

先批准页面并更新 manifest。组件拆解技能应在 `approved: true` 之前停止。

### 图片比例与契约不一致

在 manifest 记录工具返回的真实尺寸，不要伪造目标尺寸；随后重新生成或裁切为契约比例。

### 雪碧图被拆成太多碎片

提高 `--connect-gap`，让同一元素中距离较近的阴影、发光和装饰合并；仍然碎裂时应重新生成结构更连贯的雪碧图。

### 多个元素被切在同一个 PNG

降低 `--connect-gap`。如果元素原本已经接触或遮挡，自动算法无法恢复边界，应重新生成元素互不接触的组件雪碧图。

### 透明 PNG 有白边或背景残留

使用 `--mode background` 并调整 `--background-tolerance`。背景本身复杂或渐变时，优先重新生成纯色或透明背景雪碧图。
