---
name: game-ui-sprite-sheet-splitter
description: Splits a generated game UI sprite sheet or component board into individual transparent PNG elements, writes crop metadata, validates dimensions and alpha channels, and packages all PNG files into a ZIP archive. Use after component breakdown when users ask to cut a combined sprite sheet, isolate every button/icon/card/effect, export single elements, remove a solid background, or deliver a downloadable PNG asset pack.
---

# 游戏 UI 雪碧图拆分与 PNG 打包

把组件拆解阶段生成的整张雪碧图进一步切成独立透明 PNG，并打包成可下载 ZIP。不要把“生成组件清单”误当成“已经完成像素级切图”。

用户要求按原图保真重组时，先读取[组件拆解的保真分支](../game-ui-component-breakdown/SKILL.md#保真分支与独立审查)。本技能继续负责选区、实际像素裁切、透明检查和打包；可直接复用的干净资产不必重新生图或拼板。裁边后更新最终文件内的主体范围和效果边距，按主体登记回映射，不把 PNG 外框、格子或默认底部居中当作保真落点。

## 前置条件

读取：

- 已批准的组件拆解结果
- `contracts/style-contract.yaml`
- `contracts/component-contract.yaml`
- `contracts/asset-manifest.yaml`
- `contracts/sprite-contract.yaml`（存在时）

输入雪碧图必须是实际存在的图片文件。若只有提示词或组件列表，先完成组件图生成。

最终单元素 PNG 默认去掉全部普通文字，包括标题、按钮文案、数字标签、占位文字、水印和说明编号；普通文字由 HTML／引擎独立排版。只有契约明确纳入美术资产的 Logo／艺术字例外，按独立图形资产审查，不自动删除。

## 适用输入

- 透明背景雪碧图：优先按 Alpha 通道识别。
- 纯色或近似纯色背景：采样四周背景色并移除。
- 同一张图上的按钮、图标、卡片、装饰、特效和角色。

默认重生流程中，完整页面、遮挡或粘连图可通过 HTML 框选初切为重生成参考；它们不适合直接作为最终独立素材。页面初切使用 `--mode alpha` 保留背景像素，候选框无法自动识别时手工添加。初切后调用 `game-ui-component-breakdown`：小图分组生成素材板，大图及背景单独重生并补全，再对生成结果切割验收。保真项目的素材取得方式以该技能的保真分支为准。

## 输入雪碧图规范

组件生图时优先要求：

- 所有元素完整、互不接触、四周留白。
- 统一纯色背景或透明背景。
- 不要文字、编号、水印和说明线。
- 阴影不要跨越到相邻组件。
- 相似状态按固定顺序排列，但不绘制网格线。
- 不要把一个组件拆散成多个远离的碎片。

## 两轮切图

- 第一轮：由 agent 检查并精调候选选区，展示原选区网页，等待用户确认后初切；覆盖完整主体、减少明显大块背景与相邻组件，允许少量背景、阴影或遮挡缺口，不追加耗时的精细抠图。复核范围及主体大致比例作为后续参考基准；初切不可批准为最终素材，存于 `references/crops/` 等独立目录，临时 ZIP 仅作中间过程。用户可调整，须逐页点击“确认完成”。
- 中间生图：以切片和页面为参考，小组件每组合成一张参考板批量生图，大组件／背景单独生图，补全遮挡并清除其他元素。由组件技能执行，切图脚本本身不调用生图工具。
- 第二轮：重生素材板间距干净、顺序已知，默认直接走下文“自动拆分”并带 `--mapping`；mapping 条目数与检测数不一致时脚本会报错，裁出后逐个看切片核对 ID／状态。数量不符、元素粘连或被拆散时，由 agent 修正检测、映射或选区，按总控规则最多重试 2 次；需要固定框时走下文技术复核。仍失败保留未完成，不强行通过；仅素材归属或设计意图不明时问用户。大图按需裁边。保存独立的第二轮坐标和映射，最终 PNG、manifest 与 ZIP 来自重生结果，不生成 Atlas。

## 选区人工审核（切割前）

1. 先用自动检测生成待复核选区（仅生成 JSON，不切图）：

```bash
python3 scripts/split_sprite_sheet.py <source.png> --review-output <project>/sprite-regions-draft.json
```

2. 自动检测或 AI 补框后，先对草稿执行轻量去重，再复核（第一轮必做；第二轮回退到固定选区时执行）：

```bash
python3 scripts/dedupe_sprite_regions.py <project>/sprite-regions-draft.json \
  --output <project>/sprite-regions-clean-v1.json \
  --report <project>/sprite-regions-dedupe-v1.json
```

完全相同的选区记录保留第一份，保持顺序和元数据；相同坐标但元数据不同会列为冲突，不静默删除。高重叠且边界接近的框仅列为疑似重复，由 AI 看源图并核对组件／状态，确认同一实例才保留较完整贴合的一框；不同位置的重复图案、不同状态及父子嵌套框均保留。无需为去重追加生图或精细分割。复查报告后另存最终展示草稿，更新序号／mapping，不能把报告中的原序号当作删除后的新序号。

3. **打开 HTML 之前**，按粗选区临时取裁片并比对内容，建立素材复用：

```bash
python3 scripts/prepare_sprite_reuse.py <source.png> <project>/sprite-regions-clean-v1.json \
  --output <project>/sprite-regions-reuse-v1.json \
  --report <project>/sprite-reuse-report-v1.json
```

仅裁片内容完全一致、状态及已声明组件身份不冲突且选区互不重叠时自动复用：保留第一份 export，把其余框改成 exclude，并将 asset_ref 指向该 export 的稳定 region_id；原有复用引用一并重定向。保留所有位置、bbox、名称和其他实例元数据，不删掉不同位置的框。比较仅忽略外围全透明留白及不可见 RGB，不去背景、不抠阴影、不改原图。相似但不相同的裁片只列入报告，由 AI 看源图核实后才可在新草稿中关联；不同状态、身份冲突、嵌套／重叠框和无有效内容的空框不自动复用。临时裁片仅在内存中比对，不作为已批准素材导出，也无需追加生图。

4. 启动本地服务并打开地址，加载已完成去重和素材复用的草稿：

```bash
python3 scripts/sprite_review_server.py <source.png> \
  --draft <project>/sprite-regions-reuse-v1.json \
  --regions <project>/sprite-regions.json
```

服务在首次启动（提供 --draft 且 --regions 目标文件尚不存在）时，也会在开放 HTTP 页面前自动完成这轮比对，另存 `<目标名>-reuse-draft-vN.json` 与对应 report，作为漏执行预处理时的兜底。目标文件已存在时只加载用户保存的内容，不再自动改角色或关联；新一轮审核使用新的保存路径，不能覆盖用户正在编辑或已确认的文件。


页面通过本地服务自动加载源图和选区，无需手动选择文件或导入 JSON。三栏布局：左侧是带裁片小图的选区列表（可按类型筛选，未命名、引用失效等问题标点），中间是可缩放平移的画布，右侧是所选框的大图预览、名字、类型和坐标。在空白处拖动新建选区，点空白处取消选择；“画框”工具（B）可画在已有的框里面。选中的框四边和四角都能拖动缩放，方向键微调 1 px（按住 Shift 10 px），按 ? 查看全部快捷键。新增、删除、移动、缩放、坐标、类型、名字、引用和批量修改都会自动保存到 `--regions` 指定位置，无需点击应用或保存按钮；一次拖动或批量修改算一步，支持撤销／重做，最多保留当前页面的 100 步历史，刷新后清空历史。等待保存状态显示“已自动保存”；失败时保留页面修改，并显示“重试保存”按钮。已存在的保存文件优先于草稿加载，服务运行时保持终端开启。

5. **人工审核**：agent 自检后把当前选区网页地址交给用户并停下。用户核对切分边界、公共组件及各页复用关系，可调整后点击“确认完成”。自动保存不算确认，agent 不得代点或调用确认 API。
   服务检查选区、公共组件和素材库引用，写入 `confirmation`（时间、复核者、选区摘要、源图文件名与摘要）。不得手写该字段或把技术复核写成用户批准。用户点击后服务记录 `reviewed_by: user`。后续编辑清除记录，源图变更也须重新人工确认。缺少有效导出框或引用失效时不能通过。
6. 复核通过后使用保存的 JSON 正式切图：

```bash
python3 scripts/split_sprite_sheet.py <source.png> --regions <project>/sprite-regions.json \
  --output-dir <project>/assets/sprites/<pack-id>/items \
  --zip <project>/packages/<pack-id>-png.zip
```

`--regions` 只接受有效复核记录：缺少 `confirmation`、只有 agent 复核、确认后选区被改动或源图变化时，脚本报错退出，不产生输出。此时回到网页重新人工确认，不绕开 `--regions` 裁同一批选区。记录会抄入切图 manifest 的 `regions_confirmation`。摘要校验能防止误用旧版本，不能证明人工或视觉检查确实发生；复核者身份和检查结论必须如实记录。

选区使用原图像素坐标 `[x, y, width, height]`，以技术复核通过的 JSON 为准，切图后不能静默扩大、收紧或重新检测替换。HTML 预览显示原图参考裁片及宽高比；选区含留白时不等于主体范围。当 A 矩形完全包含在 B 内时，先导出 A，再导出 B；B 内 A 的矩形变透明，不会补出遮挡背景。初切 A 可带少量底板像素，交给后续参考生图处理，无需先精细抠图。部分重叠不互扣，最终素材仍需复查。
选区按面积从小到大、再按 y/x 排序；使用 `--mapping` 时，仅为 `role: export`（默认角色）的条目按实际导出顺序提供映射，不给仅排除框填写 mapping。保留确认 JSON 作为来源记录。

去重只处理候选草稿，不自动改写用户正在编辑或已复核的文件。扩充候选时把用户已保存记录放在前面，另存新版本并保留来源。发现新的重复或技术错误时，agent 在新版本中修正后交用户重新确认；涉及素材归属或设计意图的歧义才问用户，不能擅自覆盖人工调整。

### 仅排除与复用素材

每个框在右侧（或右键菜单）选一种类型，颜色和线型同时区分：

| 类型 | 画布 | 保存为 |
|---|---|---|
| 导出素材 | 蓝色实线 | `role: export` |
| 公共组件 | 金色双线 | `role: export` + `shared: true` + `component_id`（见下文“公共组件”） |
| 引用 | 绿色虚线 | `role: exclude` + `asset_ref`（本页素材）或 `library_ref`（公共组件） |
| 仅清理背景 | 灰色点线加斜纹 | `role: exclude`，不设关联 |
| 文字：去字重排 | 粉色点划线 | `role: text-remove` |
| 文字：保留字形 | 青色双线 | `role: text-keep` |

选“引用”时右侧展开缩略图网格，可搜索，从公共组件或本页素材里选一个顶替这里。每框保存稳定 `region_id`、原图 `bbox` 和 `role`，不再用易变的显示编号关联素材。例如三个资源底板只导出第一个，另两个设为引用并选第一个。

`asset_ref` 只接受本文件内的 export `region_id`。页面里的公共素材实例、以及别的页面已导出或标为公共组件的元素，同样标为 exclude，改用 `library_ref` 指向素材库里的那一份，见下文“多页面与素材库”。

agent 在草稿里为可辨认的文字准备文字框。用户在原网页点「文字框」可补框，默认「去字重排」，也可改成「保留字形」、移动、调整或删除，再点「确认完成」。文字框可与素材框重叠；它只记录决定，不导出 PNG，也不从底板扣像素。初切清单 `text_regions` 保存原图坐标和审核用途。

只有 export 导出 PNG；嵌套素材和 exclude 仍参与父框扣除。`asset_ref` 必须指向现存 export；`library_ref` 只能写在没有 `asset_ref` 的 exclude 上。旧的仅 bbox JSON 仍默认全部 export。

切图 manifest 的 `items` 记录 `source_region_id`，`placements` 按确认文件顺序记录各实例的 bbox、role、asset_ref、sprite_id、component_id、state；复用素材库的实例另记 `library_ref`、`asset_path` 和 `asset_dimensions`。未关联的 exclude 只清理背景、不参与排版。有关联的 exclude 默认按**水平居中、底部对齐**复用素材，空位大小不要求与素材一致。其 `layout` 记录 `alignment: bottom-center`、归一化 `anchor: [0.5, 1.0]`、原页面像素锚点 `anchor_position: [x + width/2, y + height]` 和 `size_policy: use_final_asset_size`。坐标原点为页面左上角，Y 向下。
生成最终布局 JSON 时保留原 bbox 和上述锚点，并关联最终素材路径与实际宽高；若素材有明确缩放，使用缩放后的最终尺寸。设素材最终尺寸为 W×H，其左上角为 `[anchor_position.x - W/2, anchor_position.y - H]`；不按空位左上角放置，不因空位尺寸不同而自动拉伸、截断或改变素材比例。最终资源经生图／修尺寸后仍须保留 region_id、裁边与变换，用最终尺寸重算落点，按原页面叠回检查；不得沿用初切尺寸算出的旧位置。位置清单不等于自动完成排版，不能直接用原切片冒充最终素材。

```json
{"image_size":[1000,600],"regions":[
  {"region_id":"bar_first","role":"export","component_id":"resource_bar","bbox":[20,20,200,60]},
  {"region_id":"bar_second","role":"exclude","asset_ref":"bar_first","bbox":[300,20,200,60]},
  {"region_id":"close","role":"exclude","library_ref":{"component_id":"close_button","state":"normal"},"bbox":[900,20,64,64]}
]}
```

### 多页面与素材库

多个页面不拼成一张图审核：每页一张源图、一个选区文件、一份技术复核记录，页面之间靠素材库复用，各页独立等待用户确认。

1. **建库**。素材库只收最终 PNG（公共素材批次、已完成第二轮裁切的页面），不收第一轮参考切片。`--manifest` 标签为 `shared` 或 `shared-...` 时，整批都视为公共素材，必须先有绑定当前图片哈希的用户审核记录；单项标记不能关闭这项要求。每多一份最终 manifest 就重建一次：

```bash
python3 scripts/asset_library.py --output <project>/asset-library.json \
  --manifest shared-v1=<project>/assets/components/shared-v1/sprite-manifest.yaml \
  --manifest home=<project>/assets/sprites/home/items/sprite-manifest.yaml
```

库里以 `component_id` 或 `component_id@state` 为键，同一个键只能来自一处；两份 manifest 导出了同一组件同一状态时脚本报错，保留一份、另一页改为复用。

2. **列出页面**，写一份 `review-pages.json`（路径相对该文件）：

```json
{"library": "asset-library.json", "pages": [
  {"id": "home", "title": "首页", "source": "assets/pages/home.png", "regions": "regions/home.regions.json", "draft": "regions/home-clean-v1.json"},
  {"id": "shop", "title": "商店", "source": "assets/pages/shop.png", "regions": "regions/shop.regions.json", "draft": "regions/shop-clean-v1.json"}
]}
```

3. **启动**：`python3 scripts/sprite_review_server.py --pages <project>/review-pages.json`。页面顶部显示当前页、上一页／下一页和确认进度，点页名弹出各页列表，一次只显示一页；切换前先保存当前页，保存失败时不切换。单页用法（位置参数加 `--regions`、`--draft`）不变，需要复用时加 `--library`。
4. **复用**。草稿预处理（`prepare_sprite_reuse.py --library`，服务首次启动时也会做）按两条规则处理：选区已标注的 `component_id` 和 `state` 与库里某项相同，草稿直接改成 exclude 并写入 `library_ref`，报告记在 `library_reused`；只是看起来像的列入 `library_candidates`，不改草稿。agent 结合源图和组件契约判断身份、状态及用途，无法确定时才问用户。自动关联也须在选区网页由用户核对，可调整后再确认。
5. **复核与切图**。每页必须由用户在原选区网页点击“确认完成”；有 `library_ref` 指向库里没有且未声明待生成的素材时不能通过（普通保存不受影响）。切图加 `--library <project>/asset-library.json`，缺少该参数或引用不存在时脚本报错、不产生输出；已声明待生成的公共组件按下文初切规则处理。
6. **顺序**。先逐页复核选区并初切，公共组件一批生成入库后，再逐页重生、第二轮裁切、重建素材库。跨页复用走公共组件，不引用其他页尚未重生的普通导出。服务每次请求都重新读取素材库和各页选区文件，重建后在页面上点“刷新”即可，不用重启。项目校验会核对库中每个文件存在且尺寸和摘要未变，文件改动后需重建。

### 公共组件

不必等来源页做完，其他页面就能复用：在来源页选中框，类型选“公共组件”，填写组件 ID（可加状态）后按回车，框上保存 `shared: true`。已有组件 ID 的导出框点一下就成为公共组件。

- 同一个 `组件 ID@状态` 只能在一处标记；素材库已有的不能再标，改为引用。同一页的其他实例照常用 `asset_ref` 指向它。
- 其他页面把框设为“引用”就能马上选到它（显示“待生成”，小图取自来源页原图），保存为普通的 `library_ref`，入库前后不用改。引用待生成组件的页面可以确认。
- 被其他页面引用时，来源框不能改成别的类型、改组件 ID 或状态、删除，撤销到这些状态也不行；页面和服务端都会拦下，并列出引用的页面，点击可跳过去改。入库之后来源框不再受限。
- 左侧“公共组件”页签用缩略图卡片列出素材库和待生成的全部公共组件、来源和引用数；点击一张弹出大图和引用页面。新增或取消标记后列表立即更新，别处的改动点“刷新”读取，打开引用选择时也会自动刷新。
- 选中一个公共组件引用，点「更换公共来源」。当前框接管原组件 ID 和状态，其他页的引用继续使用同一身份，同页指向旧来源的引用也会同步调整。弹窗可选「保留旧框为引用」「删除旧框」或取消；没有旧来源框时只确认更换。相关页面的确认记录失效，需要重新人工确认。若组件已入库，服务保留原 PNG 并移除旧库条目，按新来源重新生成、审核并入库；不要用旧 manifest 把旧条目重新加回。
- 生成时机见[组件拆解](../game-ui-component-breakdown/SKILL.md)“最终公共素材”：全部页面选区复核后，与清单里的公共元素一批生成、自检并重建素材库，再开始各页重生。
- 引用了待生成组件的页面，第一轮初切加 `--allow-pending-shared`，这些框只从背景扣除，manifest 的 `pending_shared` 列出仍在等待的组件，对应 placement 标 `pending: true`。这批入库后用 `--library --force` 重新裁一次这一页，placements 才写入素材路径和尺寸，最终叠回检查以它为准。来源页的公共框在 manifest 里同样记 `shared: true`，切片只作这批公共素材的参考。

## 自动拆分

执行：

```bash
python3 scripts/split_sprite_sheet.py <source.png> \
  --output-dir <project>/assets/sprites/<pack-id>/items \
  --zip <project>/packages/<pack-id>-png.zip \
  --mode auto \
  --prefix <pack-id>
```

默认行为：

1. 输入有透明通道时按 Alpha 检测。
2. 输入不透明时采样边缘背景色。
3. 合并距离较近的像素区域。
4. 过滤过小噪点。
5. 每个元素增加安全边距。
6. 导出独立透明 PNG。
7. 生成 `sprite-manifest.yaml`。
8. 生成包含 manifest 和全部 PNG 的 ZIP。

## 语义 mapping

自动序号不能作为最终资产名。准备按检测顺序排列的 YAML：

```yaml
items:
  - semantic_name: shop_buy_button_normal
    component_id: shop_buy_button
    category: button
    state: normal
    slice: {type: 9-slice, margins: [36, 36, 28, 28]}
```

执行时增加：

```bash
--mapping mappings/shop-components.yaml
```

工具会用 `semantic_name` 作为 PNG 文件名，并把组件 ID、分类、状态与 slice 写入 manifest。素材文件名、组件 ID、语义名和选区 ID 统一使用小写 `snake_case`，不使用连字符。命名和切图方式分别遵循组件技能的语义命名规范与[切图规则](references/slice-rules.md)。

## 最终切片裁边与尺寸

初切参考保留复核通过的矩形和原始像素，不裁边或自动缩放。最终切片使用 `--trim-transparent --padding 4`：取 Alpha>0 的外接矩形，仅裁掉四周整行／整列完全透明的留白，再在四边各补 4 px 透明 padding；不删除内部透明行列，不以 Alpha 阈值裁掉半透明阴影或发光。沿用现有 `--padding` 参数，设为 0 可不补边。默认先不填写 mapping 的 `target_size`，然后按组件技能用本机 Patchy（`/Applications/Patchy.app`）以原选区／主体大致比例或用户明确规格做必要修整；如修整改变了透明画布，最终 PNG 入库前重做裁边与补 padding。切片尺寸与主体尺寸分开理解，不为轻微轮廓差异反复生成。

脚本现有 `target_size: [宽, 高]` 仍可显式使用：自动裁边，并按 `scale = min(target_size) / min(trimmed_size)` 缩放，再补 padding；padding 不参与缩放。这是短边对齐策略，不保证精确宽高；只在明确选择该策略时填写，不作为默认修尺寸方法。比如可见内容 400×100、目标180×60，主体缩放后为240×60，默认补边后 PNG 为248×68。manifest 的 `bbox` 保留原选区，另存 `source_crop_size`、`trim_offset`、`trimmed_size`、`padding`、`target_size`、`resize_scale`，`dimensions` 为含 padding 的实际输出尺寸；源点换算为输出坐标时使用 `(源点 - trim_offset) × resize_scale + padding`。裁边与补 padding 必须先于布局定位与九宫格切线确认；已有 9-slice 元数据时脚本拒绝裁边／缩放，须另存新版本并重新确认边距。已验收资源不能只原地换 PNG 而不更新布局及引用。

逐项核对 mapping 的 state 与组件契约和图片一致；normal、disabled、pressed 不得统一写成 default，不能只改文件名。修改后检查 PNG、切图 manifest 和全局清单一致，并更新 `tasks.md` 的待办及证据。

自动切割不识字、不擦字。初切参考可带字；重生前按清单核对文字框：去字区补回连续表面，保留区作为图形验收。第二轮裁切前，去字区仍有残留时：

1. 优先带着更明确的忽略文字要求重新生成该组。
2. 无法重生时，对文字区域做蒙版修复或内容填充，补回底板纹理。
3. 修复后重新检查，不能只把文字裁掉而留下透明洞、色块或残影。

不得批准去字区仍有文字、或保留区字形缺失的切片。

## 参数调整

元素被拆得太碎：

```bash
--connect-gap 6
```

多个元素被粘成一张：

```bash
--connect-gap 0
```

背景残留：

```bash
--mode background --background-tolerance 16
```

浅色组件被误删：

```bash
--background-tolerance 8
```

小图标被过滤：

```bash
--min-area 16
```

需要更多裁切留白：

```bash
--padding 8
```

重新输出时显式使用 `--force`，不得静默覆盖已批准包。

## 项目契约

将结果写入 `contracts/sprite-contract.yaml`：

- 源雪碧图与源页面
- 检测模式和阈值
- 输出目录和 ZIP 路径
- 单元素 ID、路径、原图坐标、尺寸和透明状态
- 人工检查状态

在 `asset-manifest.yaml` 至少登记：

- 原始雪碧图：`kind: sprite-sheet`
- 最终压缩包：`kind: package`

单元素明细由 `sprite-contract.yaml` 管理，避免大型组件包让全局 manifest 失控。

## 人工验收

自动切图后逐项检查：

- 每个文件只包含一个完整元素。
- 元素没有被裁断。
- 相邻元素没有粘连。
- 阴影、发光和半透明边缘完整。
- 背景已透明，无白边、色边和脏点。
- 不含标题、按钮文案、数字标签、水印或文字残影。
- 文件名、坐标和尺寸与 manifest 一致。
- ZIP 可以解压，包含全部 PNG 和 manifest。

误切时先调整阈值重新生成；仍无法解决时，在 `sprite-contract.yaml` 记录人工裁切框，不要把错误结果标记为批准。

## 文件命名

```text
<pack-id>-001.png
<pack-id>-002.png
<pack-id>-003.png
...
<pack-id>-png.zip
```

确定组件语义后可重命名为：

```text
button-primary-default.png
nav-home-selected.png
currency-gold.png
effect-crescent-glow.png
```

重命名后同步更新 manifest，不能只改文件名。

## 完成定义

- 原始雪碧图可追踪
- 每个元素是独立透明 PNG
- 自动坐标和实际尺寸已记录
- 用到 `--regions` 的切图，其选区文件带有与当前选区和源图一致的 `confirmation`
- 人工验收通过
- `review.text_free: true`
- ZIP 包存在且可解压
- 最终 PNG 使用语义名称并关联 component ID
- 项目严格校验通过
- 解压和使用方式有说明（切图 manifest 或交付说明中）

需要继续生成 Atlas 和引擎 JSON 时，调用 `game-ui-asset-pipeline`。
