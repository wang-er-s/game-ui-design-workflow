# 最终素材拼接与布局审核

最终裁切、透明检查和 Patchy 修整完成后，先把最终 PNG 和独立文字拼成可编辑网页，叠加已确认原图作对照，再交付或生成引擎 JSON。网页沿用切图框选页的三栏布局，操作的是素材与文字实例，不修改源图片或选区。

## 准备布局草稿

由执行 agent 读取已确认的原页面选区／初切 manifest 的 `placements`、最终切图 manifest、页面文字约束和公共素材库，建立项目根目录的 `layout-draft.json`（schema_version: 2）。这是显式映射，不凭文件名猜组件，也不能将重生素材板上的裁切坐标当作页面坐标。

- **agent 先生成完整 Hierarchy**：按页面语义组织背景、顶部栏、内容区、卡片、按钮等，创建稳定 `id`、可读 `name` 和 `parent_id`。名字采用 `HeaderGroup`、`PurchaseButton`、`PriceLabel` 等语义命名，不能只输出 PNG 文件名，也不能把整理层级留给用户从零完成。文字也必须进入同一 GameObject 列表。
- 每页 `size` 使用原页面像素尺寸；`source` 指向已确认的完整原图（PNG／JPEG／WebP），尺寸必须一致，不用去字背景或素材板代替。原图默认 50% 叠加，不是节点、不可选中，鼠标操作穿透；不参与引擎场景。
- 项目级 `resources` 登记最终 PNG 和可复用的公共图片，一个文件只登记一次。每项包含稳定 `id`、可读 `name`、项目内相对路径 `asset`，及 `slice: {type, margins}`。图片实例使用 `type: "image"` 和 `resource_id` 引用，不重复保存资源路径／九宫格参数。可保留 `component_id`、`state`、`sprite_id` 等追溯信息。
- 空分组使用 `type: "group"`，不带图片或文字。空组、图片、文字都具有 `name`、`parent_id`、`anchor`、`bbox`；父节点可以是空组，也可以是图片或文字，例如按钮下面挂文案。根节点的 `parent_id` 为 null。禁止循环和跨页父级。
- agent 对照已确认原图逐项还原标题、按钮文案、数值、标签和说明，结合 `screen-contract.yaml` 的 `fixed.text` 核对。文字使用 `type: "text"`，写入真实 `text` 及完整字体样式，不能仅放在名称或原图里；看不清的文案先确认，不编造。网页读取节点，不自行运行 OCR。
- 文字可选 `stroke_width`（非负整数像素，默认 0）和 `stroke_color`（`#RRGGBB`，默认黑色）；先描边再填色，宽度为 0 时不描边。网页可编辑并保存这两个字段，导出时随文字节点保留。
- 文字不带 `asset` 或 `resource_id`，通常作为对应底板／按钮的子节点；无字 PNG 保持无字。契约明确烘焙的文字不要重复建立。
- 先根据已核对的页面位置求世界矩形，再换算为所选父级和锚点下的 bbox。不要直接把世界坐标当作子节点的锚点偏移。默认图片宽高为最终 PNG 的实际尺寸，背景最底层。
- `asset_ref`／`library_ref` 的重复位置各建实例，引用同一 resource。默认轻量流程沿用底部居中落点：原框 `[x,y,w,h]`、最终尺寸 `[W,H]`，世界矩形为 `[round(x+w/2-W/2), y+h-H, W, H]`。只清理背景的 exclude 不建节点。
- **保真分支**使用已确认的主体登记计算世界矩形。最终 PNG 已完成等比尺寸修整时，原页主体 `source_body=[sx,sy,sw,sh]`、最终文件内主体 `asset_body=[ax,ay,aw,ah]`、文件尺寸 `[W,H]` 对应的主体居中落点为 `[round(sx+sw/2-ax-aw/2), round(sy+sh/2-ay-ah/2), W, H]`；有明确登记锚点时按该锚点对齐。随后再换算父级与九点锚点下的局部 bbox。不能用原确认框的多余背景或最终 PNG 的留白代替主体范围。
- 保真分支每次缩放、裁边、修整后重新测量最终文件的 `asset_body`，另存 `source_body`、实际 `rendered_body`、效果边距和来源哈希，不把原始生成图的坐标直接套到最终 PNG。实际比例不符合约定时退回对应素材，不在布局阶段非等比拉伸，也不再次套用默认底部居中。主体登记保存在独立审查记录中；`layout-draft.json` 仍使用现有 v2 字段。
- `nodes` 为扁平存储、parent_id 表达树。同级按数组出现顺序从后向前叠放；先绘制父节点，再绘制完整子树。不同状态不同时叠放，未使用状态可留在公共资源面板。
- 九宫格 `type` 为 `full` 或 `9-slice`，`margins` 固定为 `[left,right,top,bottom]`，单位是源 PNG 像素。优先沿用已确认的 sprite contract；没有依据时先用 full，不猜切线。左右边距之和小于图片宽度，上下之和小于高度，边距为非负整数。所有引用共享设置。
- 缺少最终素材或映射不明确时先补齐，不用初切参考片冒充最终素材。已有 `layout.json` 时以人工调整为基底，不能用新草稿覆盖。v1 打开时在内存中升级为 v2，图片位置和已有文字保留，默认左上锚点；保存／确认才写入新版文件。
- agent 给旧项目补层级、原图或缺失文字前，先停止服务并备份已有 `layout.json`；保留稳定 ID、世界矩形和同级顺序，只补缺项并换算局部变换，移除旧 confirmation 后重启。网页内可直接增删实例、分组、改父级和资源引用；新增图片文件或更换原图／素材路径仍需更新登记后重启。

```json
{
  "schema_version": 2,
  "coordinate_system": "top-left",
  "resources": [
    {
      "id": "home-background",
      "name": "HomeBackground",
      "asset": "assets/components/home-background-normal-v1.png",
      "slice": {"type": "full", "margins": [0, 0, 0, 0]}
    },
    {
      "id": "primary-button",
      "name": "PrimaryButton",
      "asset": "assets/components/start-button-normal-v1.png",
      "slice": {"type": "9-slice", "margins": [32, 32, 24, 24]}
    }
  ],
  "pages": [{
    "id": "home",
    "title": "首页",
    "size": [1080, 1920],
    "source": "assets/pages/home-final.png",
    "nodes": [
      {
        "id": "home-background-node", "name": "Background", "type": "image",
        "parent_id": null, "anchor": [0, 0], "bbox": [0, 0, 1080, 1920],
        "resource_id": "home-background"
      },
      {
        "id": "home-footer", "name": "FooterGroup", "type": "group",
        "parent_id": null, "anchor": [0.5, 1], "bbox": [0, 0, 1080, 440]
      },
      {
        "id": "home-start-button", "name": "StartButton", "type": "image",
        "parent_id": "home-footer", "anchor": [0.5, 0], "bbox": [0, 60, 320, 120],
        "resource_id": "primary-button", "component_id": "start-button", "state": "normal"
      },
      {
        "id": "home-start-label", "name": "StartLabel", "type": "text",
        "parent_id": "home-start-button", "anchor": [0.5, 0.5], "bbox": [0, 0, 280, 80],
        "text": "开始游戏", "font_family": "PingFang SC", "font_size": 40, "line_height": 48,
        "font_weight": "bold", "color": "#ffffff", "text_align": "center", "vertical_align": "middle"
      }
    ]
  }]
}
```

### Transform 与锚点语义

v2 的 `bbox` 是 `[posX,posY,width,height]`：Pos 是节点轴心相对于父矩形锚点的设计像素偏移，并非世界左上坐标。`anchor: [ax,ay]` 每轴只能取 0、0.5、1，共九点；左上为 `[0,0]`，右下为 `[1,1]`，Y 向下。轴心固定与锚点同值，不支持 stretch 或独立 pivot。宽高为正数；位置允许负值和半像素，以保留奇数尺寸对象的原始落点。

```text
worldX = parentX + parentWidth  * ax + posX - width  * ax
worldY = parentY + parentHeight * ay + posY - height * ay
```

根节点的父矩形为 `[0,0,pageWidth,pageHeight]`。改锚点／父级会反算 Pos，保留世界矩形；移动父级会带动整棵子树，调整父级宽高会按子节点锚点改变其位置，子节点尺寸不被整体拉伸。空组不绘制、不裁剪子节点，最终画面仅裁剪到页面边界。节点名称和文字均作为文本处理，不执行 HTML。v1 仍按原始页面 bbox 读取；新版保存使用上述 v2 语义。

文字的 `text` 是纯文本，支持换行，不解释 HTML；文本超宽自动换行，超出文本框部分裁剪。`font_size`、`line_height` 为正整数设计像素；调整文本框大小不拉伸字形，字号单独修改。`font_family` 是一个字体名称，使用本机已安装字体；缺字或未安装时浏览器回退。`color` 为 `#RRGGBB`；`font_weight` 为 `normal`／`bold`；`text_align` 为 `left`／`center`／`right`；`vertical_align` 为 `top`／`middle`／`bottom`。草稿应显式填全样式；兼容缺省值为 sans-serif、24 px、字号 × 1.2 四舍五入的行高、常规、白色、左上对齐。

## 打开并调整

在仓库根目录运行（项目路径可以是绝对路径）：

```bash
python3 scripts/layout_review_server.py specs/<project-id>
```

打开终端输出的 `http://127.0.0.1:<port>/`。默认从 `layout-draft.json` 初始化，保存至 `layout.json`；重启优先加载已保存布局。自定义路径用 `--draft <项目内相对路径>`、`--layout <项目内相对路径>`；若改输出路径，同步设置 export contract 的 `layout_path`。

网页支持：

- 逐页切换；Hierarchy 展示图片、文字和空节点，支持折叠、重命名、拖入父级或用下拉菜单改父级、包成分组、解散分组、移除子树。空节点和文字也可在网页补建。选中节点时，若当前为 Hierarchy，自动展开其父级并仅滚动层级侧栏，使对应条目居中，已经可见也居中；首尾受滚动范围限制时尽量居中，画布保留键盘焦点。公共资源标签不会被强制切换，返回 Hierarchy 时再居中当前节点。
- 空组、图片和文字均可拖动、八方向缩放、输入 Pos／宽高、选择九点锚点；可锁定宽高比，图片可恢复原尺寸。选中框中心蓝点始终等比缩放：上／右放大，下／左缩小，框中心固定；自由拖动尺寸按设计像素取整，吸附时允许小数以保持精确对齐及比例，最短边至少 1 px；每次拖动算一次撤销，Esc 可取消。
- 移动、拉边框和中心点缩放均支持对齐吸附，默认开启；紫线提示与页面、父组或同级元素的边缘／中线对齐，排除自己的子节点和其他分支。距离按 6 个屏幕像素计算，不随画布缩放改变手感；“吸附”开关可关闭，按住 Alt 临时绕过，松开恢复。自由拉边框保留对侧边，角点横纵分别吸附；锁定比例或中心缩放优先保持比例和固定点，冲突时选最近且不会导致另一条边大幅跳动的线。松开或取消后辅助线消失，只保存最终 Transform；辅助线及开关状态不进入布局 JSON。
- 修改文字内容、字体、字号、行高、颜色、字重及水平／垂直对齐；图片节点可更换已登记的公共资源引用。点击“选中公共资源”定位该图片的共享资源。
- 公共资源面板提供源图和切线预览、普通／九宫格模式、四边距、资源重命名及引用到当前页。选中空组时新引用放在该组下，否则作为当前选中节点的同级。九宫格在画布实时渲染；目标小于边距总和时同比压缩边角。
- 九宫格可直接拖动四条切线，或在源图内拖框指定中心拉伸区域；数值输入与预览同步，缩放后的鼠标／触屏位置换算成源 PNG 像素。切线不能交叉，中心至少保留 1 px；每次拖动算一次撤销，松开后自动保存，Esc 或手势取消会恢复拖动前设置。聚焦切线后，方向键移动 1 px，Shift＋方向键移动 10 px，Home／End 移到可用范围的起点／终点。
- 同级层次调整、撤销／重做；移除空组会移除子树，“解散分组”则保留子节点。实例 Transform 互不影响，资源切片设置对全部页面引用生效；这些编辑均自动保存并取消旧确认。
- 适应画布、1:1、画布缩放和平移；锁定原图的透明度可在 0%～100% 调整，0% 检查完整拼接，50% 检查错位，100% 查看原图。透明度只影响对照，不改布局、不取消确认、不参与引擎渲染。
- 画布方向键移动 1 px，Shift＋方向键移动 10 px。Hierarchy 上下键选择、左右键展开／折叠或进入父子级、Home／End 跳首尾，F2 聚焦名称；父级下拉和数值输入提供拖动替代。
- 编辑自动保存；失败显示原因并可重试；切页前保存失败则留在原页。不同窗口同时修改时拒绝覆盖旧版本。

展示网页，让用户检查所有页面并按需调整；最终交付只验收一次，同时覆盖素材、文字排版和布局。PNG 单独交付也展示此网页，并交付保存后的 `layout.json`。

一次验收的记录步骤：

1. 等待所有编辑保存到 `layout.json`，读取 `/api/layout` 的 `destination`、`layout_sha256`、`images_sha256`，保留本次展示版本的快照。
2. 展示这一版本并收到用户明确验收后，在 `contracts/approvals.yaml` 追加 `gate: delivery`，保留真实 `quote`、`recorded_at`、交付包 `target` 和 `source: user`；将快照字段写为 `layout_path`、`layout_sha256`、`images_sha256`。未验收时不能预写；不能用后续修改的摘要替换已展示版本。
3. 导出器接受与当前文件完全匹配的用户交付记录，无需再点击“确认布局”。`source: test`、缺少批准原话、路径或摘要不匹配均不能放行。网页刷新后会显示已有确认；按钮保留为用户自愿使用的独立入口，agent 不代点。

## 原图、重组与组件审阅

用户要求 HTML 对比展示，或执行保真分支时，至少提供以下检查；单页同样适用，多页在同一入口切换：

- 同时可见的原图与实际重组，并提供叠加、滑块或差异图中的至少一种。使用相同设计尺寸；重组必须读取独立资源和文字节点，不能用整页截图、原图覆盖层或旧重组 PNG 冒充实时拼接。
- 每页的组件列表和图层开关，能单独查看组件、只看背景及关闭全部图层。已拆成独立组件的内容在背景中不得残留；未独立拆解的场景内容按归属清单保留并明确说明。
- 公共资源库显示稳定 ID、真实文件和引用页面／实例；组件可独立在棋盘、深色、浅色和高饱和度底色上预览。检查完整阴影、发光、半透明边缘与背景残色，而非只检查文件带 Alpha 通道。
- 普通文字独立开关。图形对比默认使用覆盖文字、描边和阴影的同一排除范围，记录指标分母；文字内容、字体与排版另查。遵循[组件技能的独立审查要求](../SKILL.md#保真分支与独立审查)，不得把全图平均差异当成相似度。

当前布局审核页未提供上述全部操作时，用独立 HTML 验证页补齐。验证页从当前 `layout.json` 与最终素材读取或导出数据，保留布局和图片摘要；不得另维护一套手工坐标。验证页不代替正式布局或用户验收，也不声称现有审核服务已经实现所有对比功能。

实际在浏览器逐页检查无缺图、图层开关、文字开关、对比和换底；核对导出的 PNG、资源清单与独立渲染一致，分别记录程序与视觉结论。HTML 与素材使用可解析的项目内路径；需要本地服务时给出启动方式，未验证前不声称可直接双击打开。

## 导出约定

`layout.json` 是最终布局的唯一事实来源，不把修改回写到初切坐标或素材板 manifest。用户交付记录绑定布局路径、布局内容、所有最终 PNG 和对照图摘要；实际布局或图片变化后旧记录失效，原样保存不改变该验收。旧网页 `confirmation` 继续兼容。没有版本摘要的旧交付记录不能自动批准当前布局；不回填无法核实的历史版本。它是本地工作流状态校验，不是用户身份认证。

`export_engine_manifest.py` 默认读取 `layout.json`，或 export contract 的 `layout_path`。文件缺失、既没有匹配的用户交付记录也没有有效网页确认，或图片已变化时，在写任何引擎 JSON 前报错；`--force` 只允许覆盖输出，不能跳过验收检查。

Godot、Unity、Cocos、Generic 的交付 JSON 保留完整 `layout`：页面、语义名称、稳定 ID、parent_id、九点 anchor、局部 bbox、文字内容和样式、公共 resources 及共享九宫格设置。引擎侧按层级创建空节点、图片和文字，不把组／文字当作纹理查找；source 仅作对照元数据，不创建 GameObject。

若公共 resource 的 asset 与 Atlas 条目的 source_path 指向同一个文件，导出器以已确认的资源切片覆盖对应的引擎九宫格参数；改回 full 会清零边距。Atlas 文件和 region 不改写。Unity border 顺序为 `[left,bottom,right,top]`，layout 中始终保留 `[left,right,top,bottom]`。未装入 Atlas 的独立 PNG 仍通过 resources 保留，必须随包交付，不能凭文件名强行匹配。

引擎导入器负责坐标系、字体和排版转换。导入 Unity 时固定锚点的 anchorMin=anchorMax=pivot=`[ax,1-ay]`，anchoredPosition=`[posX,-posY]`，sizeDelta=`[width,height]`。这份数据已能表达父子关系和变换，不仅是平面的图片落点表。

当前预览支持九宫格，不生成原生场景、交互脚本或引擎导入器；不含 stretch 锚点、旋转和独立缩放。旧版已生成且未声明 layout_path 的清单仍可校验；重新导出必须有上述有效验收记录。
