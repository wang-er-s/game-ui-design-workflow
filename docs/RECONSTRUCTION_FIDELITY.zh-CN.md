# 切割、修复、重组的保真研究与审查层

## 架构演进：直接拆图层与 1px 测量 SOP（当前默认方案）

下文记录的历史问题定位揭示了旧版“矩形粗切 → 整件重绘 → `pad=4/8` 留白 → 底部居中回贴”必然失真的四大根因：
1. **参考裁切框 ≠ 主体尺寸真值**，直接按 PNG 外框底部居中会导致图标越界、卡片变矮、Logo 缩窄；
2. **四周透明留白（`pad=4/8`）**在缩放回原框时会挤占有效图形面积，使小图标和细按钮整体小一圈；
3. **纯颜色阈值**容易切掉按钮外圈 8–18px 的深色立体描边，而**纯 MAE 模板匹配**倾向把图标缩小 5%–10% 以避开高对比外边缘；
4. **全局按颜色去底**会误伤主体内部相近色（如粉色舌头/贝壳），JPEG 压缩过渡像素会在边缘留下品红/紫色脏边。

随着 AI 生图模型具备直接从完整概念图拆分干净背景和独立图层的能力，本仓库现已将 **[直接拆图层与 1:1 还原拼接 SOP](../skills/game-ui-component-breakdown/references/direct-layer-splitting.md)** 统一为默认高保真主流程，从根本上解决上述问题：

- **黄金基准纯净背景 + 1px 测量（`scripts/measure_layers.py`）**：先以 KEEP/REMOVE 清单直接生成完整纯净场景底图 `01_bg_scene_full.png`，再用 `|原图 - 纯背景|` 差分轮廓 + 水平/垂直中心线 1px RGB 跳变扫描（或容器均匀底色差分、纯背景掩码匹配与阵列对称性校验），将每个图层的位置与宽高精确测到 **±1px**（既保完整深色描边，又不把柔和投影算入主体）。
- **泛洪抠图 + 边缘反混合去溢色 + `pad=0` 铁律（`scripts/matte_extract.py`）**：优先原生透明 PNG；无 Alpha 时使用非冲突纯色色键（如 `#FF00FF` + 4 条铁律）并执行边界连通域泛洪 + 严格内部孔洞泛洪 + 1–3px Alpha 反混合与去溢色，最后强制 `--pad 0` 紧贴非透明像素裁切。
- **双目录输出、真 9-Slice 保角缩放与三重可视化验收（`scripts/rebuild_and_verify.py`）**：保留高清 `layers/` 与精确 1:1 缩放的 `layers_1to1/`、`layout.json`（含 `texts` 与 Unity/Cocos 坐标换算）；当 `layout.json` 为可拉伸底板声明 `slice: {"type": "9-slice", "margins": [l, r, t, b]}` 或 `margins_ratio: [l, r, t, b]` 时，导出 `layers_1to1/` 自动执行**真 9-Slice 保角缩放**（四角不压扁、边线单向拉伸），彻底解决复用按钮/面板圆角畸变；自动生成 `comparison_side_by_side.png`、`zoom_verify_*.png` 与由独立模板 `templates/verification/rebuilt_preview.html` / `all_pages_overview.html`（支持 `--template` 覆盖）渲染的**离线 `rebuilt_preview.html` / `all_pages_overview.html`**（内联数据零 CORS，50% 原图叠加无重影即达像素级对齐）。

### 13 页端到端复盘新增的保真铁律

1. **原图像素直抠优先 + 局部裁切原位提取（禁止居中重绘）**：
   - 落在均匀底色容器内且无文字遮挡的图标，直接运行 `matte_extract.py --crop-roi x,y,w,h --pad 0`（可选 `--no-holes`）算法直抠，0 次 AI 生图、100% 保留原像素；
   - 需去字或脱离复杂背景的元素，先用 `--crop-pad 32 --crop-only` 无损裁出局部原图，再做**原位提取**（锁死原有位置、大小与边缘像素；**原图无深色外框时严禁为区分色键背景自动添加深色描边**）。
2. **通用实体词 + 参考图保真（严禁自编美术形容词）**：提示词只提供**通用实体词 + 参考图位置**与**移除项**，严禁编写视觉/材质/描边/光影/颜色/形状形容词，外观 100% 直接继承参考原图像素。
3. **内置高保真生图优先（严禁静默降级重绘模型）**：首选内置高保真图生图/拆图层工具（如内置 `image-generator` / Nano Banana）；子代理缺权限时应委派给具备权限的子代理（如 `self` 子代理），严禁静默回退到偏重绘的外部透明贴纸模型。
4. **单基准源公共图 + 真 9-Slice 保角缩放 + 可选柔和投影**：
   - 同类跨页公共控件只从一个最清晰来源页提取 **1 份统一基准图**（外形与圆角真正差异大时才单拆变体；复合弹窗整块提取不打碎），在 `layout.json` 中声明 `9-slice`（`margins` 或 `margins_ratio`）由 `rebuild_and_verify.py` 执行真 9-Slice 保角缩放；
   - 悬浮按钮/弹窗可在 `layout.json` 中声明可选 `shadow`（合成图与 HTML `drop-shadow` 还原柔和投影，而不把阴影烘进散图 PNG）。
5. **独立可编辑 HTML 验收模板**：`rebuilt_preview.html` 与 `all_pages_overview.html` 抽离为 `templates/verification/` 下的独立模板，支持 `--template` 覆盖定制。

原有的 `scripts/reconstruction_review.py` 与下方历史研究仍保留，可作为可选的定量差异/保护区审计工具与根因档案。

---

## 历史结论（旧版粗切重绘研究档案）

**已批准整页的固定画面复原：保留可见原像素，只修缺失区；尺寸与坐标由程序约束，重组后必须审查。** 这不能替代可换底的透明组件交付。裁片附带的上下文不再决定主体尺寸；整组件重绘会改变形状、材质与阴影，不能靠缩放保证恢复原貌。

**新项目：先批准组件、背景和文字，再由布局程序生成最终批准页面。** 后续直接使用同一套资源和布局。整页生图可以做风格探索；最终交付不再经历“从最终页重新拆开、重新画一遍”。

本次交付研究原型、可从零执行的实验、保真流程分支及审查证据；没有将实验素材登记为用户批准资产，也没有迁移现有生产页面。

## 追加验证：真正的透明组件与 HTML 重组

用户随后明确要求组件能独立使用，且允许用 HTML 验证。旧的矩形参考裁片、原像素零差异往返只证明固定画面覆盖完整，不能证明有干净的 Alpha，也不能证明重新生成的组件还原原图。

实验和可复现步骤见 [`experiments/transparent-reconstruction/README.md`](../experiments/transparent-reconstruction/README.md)。新一轮 `transparent-reconstruction-runs/redraw-02/` 在独立环境中从原图重新准备参考与生图，得到 49 个透明 PNG：14 个程序重绘底板、19 个重新渲染的文字层、16 个由当轮透明生成图校准得到的图像层。道具卡的图标、等级、增益图标、数值、购买底板和价格分别独立。场景装饰仍作为一张背景。

验证结果：

- 49 个组件都有实际 Alpha；主体定位使用可见主体而非参考图外框，16 个图像层的主体中心误差最大 0.5 px。
- HTML 实时合成与独立 Pillow 重组的最大通道差为 1，来自合成舍入；关闭所有前景后可得到纯色空画布，内嵌图标能单独显示。
- 原图与重绘重组图的 RGB 平均绝对差为 12.4526/255，即 4.8834%；不是视觉相似度，不是像素一致。角色、字体、高光和阴影有可见差异。
- 深色、白色、粉色底检查未见原截图的矩形底色被带入；模型生成本身仍可能有局部细节瑕疵，不能因此宣称所有尺寸下绝无毛边。
- 背景仅在许可区域修补，区域外原像素不变；单独显示背景时，天空局部仍有轻微矩形修补接缝。本方法不声称整页都由新像素生成，也不声称背景已无痕修复。没有进行原生游戏引擎导入验证，按用户要求验证 HTML。

后续正式流程应优先使用原始分层资源和原字体；没有这些资源时，接受可审查的重绘差异。新项目由批准后的透明组件与布局生成最终整页，避免把一张合成截图当成唯一源资产。

### 多页面验证：图形和文字分开

上一轮将文字重新渲染成 PNG，是整页回拼实验，不是正式素材的推荐交付方式。普通文字应交给 HTML／引擎排版；图形对比排除文字、描边和阴影所在区域，排版质量单独检查。

新增 [`experiments/multi-page-transparent/README.md`](../experiments/multi-page-transparent/README.md) 与三页可切换 HTML：无尽模式、局内设置、失败结算。共 45 个透明图形层、20 处文字排版数据，文字 PNG 为 0。对应实验结果为仓库外 `../reconstruction-fresh-runs/multi-page-01/index.html`。

- 图形区域 RGB MAE / 255 分别为 6.0907%、7.9111%、5.5271%；已扣除文字矩形区，不是相似度，也不能与上轮整页指标直接比较。
- 45 层的主体中心偏差最大 0.5 px；23 个程序图形主体尺寸误差为 0。22 个等比缩放图像仍有轮廓比例差异，最大单边相对尺寸偏差 6.35%。
- 三页浏览器与独立 Pillow 重组的最大通道差均为 1/255；逐层开关、换底、空背景、PNG 下载和窄屏显示已验证。
- 25 个初始 API 请求中有 1 个齿轮不透明，保留失败记录，在独立新环境从原图重试后替换；原输出未覆写。
- 按钮高光与厚度、生成轮廓、背景局部修补仍有差异。素材未进入批准库；验证范围仍为 HTML。

## 问题定位

检查对象为 `specs/bridge-tails-island-hop/`，主要原图 `assets/pages/home-concept-b-v1.png`，1080×1920。对话中的 `#1` 没有可单独读取的附件，因此使用仓库已有原图和选区调查。

旧资产只用于定位根因，不作为新的生成实验输入：

| 组件 | 确认裁剪框 | 旧生成 PNG | 直接按 PNG 尺寸组装的问题 |
| --- | --- | --- | --- |
| 体力图标 | 61×83 | 100×130 | PNG 超出原区域，底部对齐后顶部越界 |
| 升级卡片 | 337×452 | 337×305 | 高度少147px，底部对齐后上沿下移 |
| Logo | 820×222 | 673×222 | 宽度少147px，外观与占位均改变 |

裁剪框只是参考窗口，**不是主体大小真值**。当前项目 `layout.json` 另有人工修改，历史 comparison 图片不能冒充当前布局结果。

相关代码与根因：

- `scripts/split_sprite_sheet.py::finish_crop` 已记录 `trim_offset`；`target_size` 使用短边匹配，不能同时保证主体两边一致。
- 复用落点及旧 `comparison/build_comparison.py` 使用最终 PNG 尺寸、底部中心定位。生成图内部留白与原图不同，直接沿用外框必然带来偏移。
- 重新生成还会改变轮廓、材质、投影及无需修改的背景。这些问题不能只靠“保持原尺寸”的提示词解决。

## 实验隔离与复现原则

按用户要求，后续实测全部从新环境开始：

1. 每轮输出目录必须不存在；只读取冻结的原始整页、固定标注及代码。
2. 新建独立 `.venv`，固定依赖；复制并校验脚本、切割器、生图 CLI、标注、提示词、蒙版和输入图的哈希。
3. 每轮重新生成一个透明图标、重新执行一次按钮去字；不读取旧生成资产，不自动重试或挑选最好样本。
4. 原始 API 输出保留在 `raw/`；只读它们生成本轮对照组，不把派生结果再次送去生成，也不覆盖旧版本。
5. 修改方法后必须建立下一轮新目录，不能用同一张生成图反复调到通过。
6. 相同版本至少跑两次，记录模型标识、接口、完整命令、耗时、环境、输入输出哈希及失败。

这里的“独立环境”是新目录、独立虚拟环境及冻结输入，不是另建操作系统。外部生成服务没有固定 seed，服务内部权重也不可锁定；因此保证流程可重新执行与几何约束可验证，不承诺两次生成字节相同。

本次输入 SHA256：`94d3b0166729ba3703a807a2a9e341480e7b9521f50041abeed998f7ec630148`。实测 Python `3.13.14`、Pillow `12.3.0`、PyYAML `6.0.3`；依赖固定在 `experiments/reconstruction-fidelity/requirements.lock`。

## 新环境实测结果

全部新实测保存在仓库同级 `../reconstruction-fresh-runs/run-01` 至 `run-06`，共6个独立环境、12次新生成请求。每对实验冻结输入和代码完全一致。早先 `experiments/reconstruction-fidelity/results-v2/` 仅保留为历史探索，不作为本报告的可复现主证据。

| 独立轮次 | 方法 | 发现 |
| --- | --- | --- |
| run-01 / run-02 | 主体登记＋许可区硬合成 | 保护区可以锁死；主体比例和修复接缝仍需检查 |
| run-03 / run-04 | 增加逐列边界色差匹配 | 边缘噪声向内部延伸成竖纹，否决此版本 |
| run-05 / run-06 | 边界色差平滑扩散＋许可区合成 | 当前按钮的矩形接缝改善，未见前版贯穿竖纹；重绘图标仍不能通过保真外观审查 |

失败版本及原始返回均保留，没有拿前一轮的生成素材验证后一版方法。

### 最终方法的两轮独立结果

| 检查项 | run-05 | run-06 |
| --- | ---: | ---: |
| 原像素切割后按原坐标放回：差异像素 | 0 | 0 |
| 直接按画布适配：主体 xywh 最大误差 | 10.288px | 9.752px |
| 主体登记后：主体 xywh 最大误差 | 0.234px | 2.178px |
| 图标几何检查，阈值1px | 通过 | 失败 |
| API 原始返回：保护区变化像素，1024×1024请求空间 | 1,007,157 | 1,007,327 |
| 映回原页并锁定许可区：保护区变化像素 | 0 | 0 |
| 边界修正后整页变化像素，1080×1920原页空间 | 9,760 | 9,761 |
| 图标外观审查 | 失败 | 失败 |

这里的 xywh 误差是4项绝对误差的最大值，不是全图视觉分数。请求空间与原页空间不同，不能直接相减比较像素数量。

- **原像素往返为0差异只证明坐标与覆盖正确。** 裁片仍可能带背景和文字，不等于已得到可移动、可换底的透明组件；也没有恢复被遮挡的底图。
- **尺寸通过不等于外观通过。** run-05 的尺寸误差仅0.234px，但闪电的转折、下部轮廓、体积感和投影已改变。run-06 同时出现比例与外观偏差；程序拒绝用非等比拉伸掩盖它。
- **局部修复成立的是保护区保证。** 修复后的按钮保留外轮廓与高光，文字已去除；隐藏在字下的原始背景没有真值，不能宣称唯一恢复。
- **整个候选仍未获准交付。** 两轮图标都被退回。`visual-review.json` 记录本次图片哈希、失败原因及限制；这是助手视觉检查，不是另一独立视觉模型或用户批准。

查看证据：

- `run-05/evaluated/geometry-comparison.png`：原图、画布适配、主体登记。
- `run-05/evaluated/repair-comparison.png` 和 `run-06/evaluated/repair-comparison.png`：原图、硬合成、边界修正。
- 每轮的 `manifest.json`、`generation.json`、`evaluated/summary.json`。
- 最终两轮的 `visual-review.json`；前期失败图也保留在各自目录。

## 推荐工作流

### 已有整页需要保真

1. **冻结源图与几何**：记录源图哈希、组件 ID/state、父子关系、主体、效果、上下文裁剪范围及原页落点。
2. **先做原像素往返**：验证所有区域有归属，背景剩余区域也明确保存。失败先修坐标，不进入重绘。
3. **优先提取原像素**：已有干净透明资产直接用；规则控件用精确路径，复杂主体可用交互分割获得候选，随后检查抗锯齿、边缘背景污染、发光及投影。
4. **仅生成缺失区**：去字、去子控件、补遮挡及断边。生成返回映回源空间后，仅使用许可区，其他像素强制从原图取得。
5. **修复接缝**：规则、不透明且边界干净的按钮可尝试本原型的边界色差平滑扩散；复杂纹理、软边和不规则孔洞不能直接套用。修正结果仍须视觉审查。
6. **登记主体，再决定落点**：复杂图标等比；规则面板可使用已审查的九宫格。保存裁边、补边、缩放、取整与逆变换，禁止把 PNG 外框当成主体尺寸。
7. **素材审查→整页审查→交付**：失败退回具体组件；任何资产、蒙版或布局变动都使旧审查失效。

必须分开记录：

| 字段 | 含义 |
| --- | --- |
| `crop_bbox` | 原页参考窗口，可以包含上下文 |
| `source_body` | 原图已审查主体 `[x,y,w,h]` |
| `asset_body` | 素材内部对应主体 `[x,y,w,h]` |
| `rendered_body` | 实际缩放取整和定位后的主体 `[x,y,w,h]` |
| `asset_size` / `rendered_size` | 包含透明边距、阴影和效果的画布尺寸 |

`register_asset` 根据主体等比缩放，并把主体中心映回原位置，保留主体在 PNG 内部的偏移。比例不符时审查失败，不强行拉伸。实验的源主体标注和 Alpha≥128 范围仅用于这个图标，不能当作任意图的自动主体检测。

### 新项目从源头避免二次重绘

风格探索→批准组件和背景→原生文字与布局→程序合成整页→批准整页→使用相同资产交付。最后批准页就是真实资产的合成结果，减少再次切割、重新生成造成的信息损失。

单张截图只包含前景、背景、Alpha 混合后的颜色；被遮挡的颜色与原始 Alpha 不完整。不能从任意截图唯一恢复原始分层。要求组件动态移动后仍完全一致时，需要原分层资源，或采用上述先资产后整页的流程。

## 审查层

### 程序检查

运行 `scripts/reconstruction_review.py`，输出带输入 SHA256 的 `report.json`、并排图、半透明叠加图、放大差异图和深浅底预览。检查：

- 保护区变化像素必须为0；主体 xywh 每项误差不超过1px。阈值仅用于本保真分支。
- 原图、候选图与蒙版尺寸一致；不偷偷拉伸。
- 当前只接受二值许可蒙版，并要求同时有保护区与编辑区；不能把全页设成可编辑来“通过”。软蒙版需另定义混合策略。
- 输出目录必须全新。几何必须来自实际渲染或已审查测量，工具不会验证手写测量是否真实。

状态与退出码：

- 程序失败：`automatic_status=failed`、`release_status=blocked`，退出码1。
- 程序通过：`automatic_status=passed`、`visual_status=pending`、`release_status=pending-visual-review`，退出码0。**0只表示程序检查通过。**
- 参数或输入错误：退出码2。

### 视觉检查

素材阶段检查轮廓、比例、材质、阴影、深浅底边缘和状态身份；整页阶段检查缺件、重复、层级、父子归属、文字、接缝与视觉权重。记录 `component_id/state`、失败类型、位置、严重度、证据哈希和退回建议。

输入必须同时包括原图、实际资产、原落点、重组图、程序报告和许可修改清单。视觉意见不能覆盖程序硬失败；全图平均差异也不能让大背景掩盖小图标的错误。

当前提供分离的程序审查与视觉记录，没有自动写入 `approvals.yaml`，也没有接管引擎发布器。完整生产门禁仍需接到实际交付入口。

## 从零复现

在仓库根目录运行。需要本机已有的 `chatgpt-image-gen` CLI 和有效配置；命令中的配置仅供调用，密钥不复制进实验快照。先建立固定依赖的准备环境，再为每轮建立独立运行环境，不依赖全局安装的 Pillow/PyYAML。`prepare` 不调用 API；每轮 `generate` 执行两次新生成，不能重复使用一个轮次目录。

```bash
(
  set -eu
  SOURCE=specs/bridge-tails-island-hop/assets/pages/home-concept-b-v1.png
  IMAGE_CLI="$HOME/.agents/skills/chatgpt-image-gen/scripts/image_gen.py"
  IMAGE_CONFIG="$HOME/.agents/skills/chatgpt-image-gen/config.json"
  EXPERIMENT_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/ui-fidelity.XXXXXX")"
  python3 -m venv "$EXPERIMENT_ROOT/bootstrap"
  "$EXPERIMENT_ROOT/bootstrap/bin/python" -m pip install \
    -r experiments/reconstruction-fidelity/requirements.lock

  for n in 01 02; do
    RUN="$EXPERIMENT_ROOT/run-$n"
    "$EXPERIMENT_ROOT/bootstrap/bin/python" experiments/reconstruction-fidelity/run_experiment.py \
      prepare "$SOURCE" "$RUN" --image-cli "$IMAGE_CLI"
    python3 -m venv "$RUN/.venv"
    "$RUN/.venv/bin/python" -m pip install \
      -r "$RUN/code/experiments/reconstruction-fidelity/requirements.lock"
    "$RUN/.venv/bin/python" "$RUN/code/experiments/reconstruction-fidelity/run_experiment.py" \
      generate "$RUN" --config "$IMAGE_CONFIG"
    "$RUN/.venv/bin/python" "$RUN/code/experiments/reconstruction-fidelity/run_experiment.py" \
      evaluate "$RUN"
  done
  printf 'Results: %s\n' "$EXPERIMENT_ROOT"
)
```

`case.json` 明确固定本次源图哈希和人工标注。换图必须先新增/审查标注，不能复用本例坐标。运行时校验 Python 与依赖版本、隔离环境及冻结文件；原始输出哈希也须与本轮调用记录一致。

`evaluate` 是对照实验报告器，成功运行不代表所有候选通过；必须读取 `evaluated/summary.json` 及单项审查报告，再完成视觉审查。新实验不自动继承旧的视觉记录。

单独审查同尺寸编辑：

```bash
python3 scripts/reconstruction_review.py original.png candidate.png \
  --mask repair-mask.png --geometry geometry.json --output review-v1
```

不传蒙版表示全图受保护。`geometry.json` 为列表，每项含唯一 `id`、`source_body` 与 `rendered_body`，均为 `[x,y,w,h]`；没有几何文件时不会声称已检查组件尺寸。

本次验证：

```bash
python3 -m unittest discover -s tests -q
python3 scripts/validate_skills.py
git diff --check
```

97项测试通过，其中23项覆盖新审查及独立实验；8个技能文件校验通过。测试包括留白与主体登记、几何失败、保护区、非法蒙版、边界噪声、禁止环境污染、冻结文件篡改、拒绝重复运行以及输出来源校验。

## 依据与边界

- OpenAI 图像生成指南将蒙版描述为引导，并不保证精确遵守形状：`https://developers.openai.com/api/docs/guides/image-generation`。本次使用本机配置通道，官方说明不构成对该通道模型身份的认证；数值来自实际调用。
- W3C Alpha 合成定义：`https://www.w3.org/TR/compositing-1/`。由混合方程可知，单次混合颜色不足以唯一确定原始前景、背景与 Alpha。

尚未验证任意复杂图的自动精细分层、跨分辨率/动画、整项目透明资产迁移及真实引擎交付；未运行另一独立视觉模型。当前规则边界修复不应推广为通用去字或精确还原方案。