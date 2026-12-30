# 直接拆图层与 1:1 还原拼接规范（SOP）

本规范是 `game-ui-component-breakdown` 的默认执行标准。借助 AI 生图模型的直接拆图层能力，无需经过旧版“人工网页框选 → 初切参考 → 拼板重生 → Patchy 修整”，即可从已确认原图直接产出独立透明图层并按原图坐标 **1:1 像素级还原拼接**。

---

## 流程总览

```text
Step 1: 原图分析与图层清单规划（底→顶渲染顺序）
   │
   ▼
Step 2: AI 直接拆图层（纯净背景层 + 原生透明 / 色键兜底前景层）
   │
   ▼
Step 3: 自动抠图、边缘反混合去溢色与 pad=0 紧贴裁切（matte_extract.py）
   │
   ▼
Step 4: 1px 原图测量（|原图 - 纯背景| + 中心线扫描 + 容器差分 + 对称校验，measure_layers.py）
   │
   ▼
Step 5: 双目录导出（layers/ + layers_1to1/）与 layout.json（含 texts 与引擎坐标换算）
   │
   ▼
Step 6: 自动拼接、三重可视化验收与交互 HTML 交付
        （comparison_side_by_side + zoom_verify + 离线 rebuilt_preview.html 并排/叠加/卷帘实时散图拼装；
         多页项目：asset_library.py --from-shared-dir → 多页 v3 layout.json → rebuild_and_verify.py --build-overview → all_pages_overview.html）
```

---

## Step 1：原图分析与图层清单规划

1. 读取已确认原图的精确像素分辨率（例如 `1080×1920`），记录到 `spec.md` 与 `layout.json`。
2. 按从底到顶的渲染顺序（`zIndex` 从小到大）列出完整图层清单：
   - **场景底图层（不透明）**：
     - 整图纯净背景（如 `01_bg_scene_full.png`）：移除角色和全部 UI，保留完整场景；既直接当背景，更是后续做像素差分测坐标的“黄金基准图”。
     - 可选视差拆分：如需动效或换景，再拆为 `纯远景/海天` + `前景物件透明层`（如前景小岛）。
   - **角色与主视觉层（透明 PNG）**：
     - 独立角色、独立主 Logo（注意不要把下方的独立状态标签、角标粘连到 Logo 里）。
   - **可复用 UI 控件底板（透明 PNG，必须去文字）**：
     - 按钮底板、资源条胶囊、卡片底框、弹窗底板、横幅底框、进度条底槽、开关底板。
     - **原则**：凡程序动态渲染的文案/数字一律在生图阶段去除，只留干净底板；固定艺术字标题（如游戏主 Logo）和固定图形按钮（如设置齿轮、关闭叉号）整体保留。
   - **独立图标层（透明 PNG）**：
     - 顶部 HUD 图标、卡片大图标、按钮内小图标、属性徽章。
     - **保真优先原则**：视觉细节或画风敏感的独立图标**不要强行打包塞进同一提示词**（容易引发风格漂移），应直接针对参考原图逐个独立提取；仅极简单、完全同风格的微小徽章才按需宽幅大间距并排生成，再用 `matte_extract.py --split-side-by-side 2` 拆分。
3. **跨页复用与公共图单基准源提取规则**：
   - 多页项目核对跨页共用元素（`reusable: true`）：**同类共用控件只从一个最清晰来源页提取 1 份基准公共资产**（如绿按钮、橙按钮、蓝按钮、紫按钮、金币、视频图标、设置弹窗、Banner 各抽 1 份统一公共图），结合真 9-Slice 全项目复用，不再为每页拆出重复近似变体。
   - **外形真一致才合并**：若确实存在结构截然不同的变体（如纯小圆角矩形 vs 全半圆胶囊），再各自成组；**不把内聚复合弹窗/面板打碎**（如奶油色弹窗底板及其一体化的四角装饰叶、顶部弧形边栏应整块提取）。
   - **能直抠就不生图**：落在均匀纯色/平滑底板内、且无文字遮挡的独立图标（如开关内白图标、进度条终点旗）优先用 Step 2 的 Tier 1 算法直抠，**零生图消耗、100% 保留原图像素**。

---

## Step 2：AI 生图拆分提示词规范（内置高保真生图工具优先）

### 0. 工具选择铁律（严禁静默降级到重绘模型）

- **首选内置高保真图生图/拆图层工具**：默认直接调用 **Agent 自身内置的高保真图生图/拆图层工具**（如内置 `image-generator` / Nano Banana），直接附上已确认原图作为参考图，套用下方 `layer-bg.txt` / `layer-element.txt` 规范编写提示词，并将实际发出的提示词保存到 `prompts/components/`。
- **严禁静默降级**：当执行子代理缺少内置 `image-generator` 权限时，**绝不允许**静默回退到偏重绘的外部模型（例如把原图重画成贴纸风格的外部透明/不透明重绘模型）。正确做法是将生图任务**委派给具备内置 `image-generator` 权限的子代理/会话**（如带有 `image-generator` 的 `self` 子代理），而不是牺牲原图保真度。
- **高保真不透明 + 色键 > 外部透明重绘**：若内置高保真 `image-generator` 仅输出无 Alpha 的 `.jpg`/`.png`，请直接采用 `#FF00FF`（或非冲突纯色）色键 4 条铁律 + `scripts/matte_extract.py`（泛洪/反混合/去溢色/`--pad 0`）抠图——其**原图像素保真度远高于**换用外部透明贴纸模型重绘。
- **可选 CLI 封装**：只有用户明确指定本地 OpenAI 兼容生图脚本（如 `chatgpt-image-gen` / 自定义 `image_gen.py`）且无内置高保真工具可用时，才按需调用 `skills/game-ui-component-breakdown/scripts/regenerate_asset.py`（支持 `layer-bg` / `layer-element` 及 `--chroma-key`）。

### 1. 通用实体词 + 参考图保真铁律（严禁自编美术描述词）

- **严禁自编美术形容词**：Agent 编写提示词时**严禁添加任何视觉/材质/描边/光影/颜色/形状修饰词**（例如禁止写 `"dark hairline contour"`、`"brown pole with round finial"`、`"glossy 3D"`、`"带高光的深色立体描边"` 等二次想象词）。
- **只提供两项事实**：
  1. **通用实体词 + 参考图中的精确位置**（例如：`顶部栏左侧的设置按钮`、`画面中部的按钮底板`、`进度条右端的终点旗`）；
  2. **明确需要移除的内容**（例如：`按钮上的文字与图标、背景与外投影`）。
  一切轮廓、比例、材质、配色、描边与光影 **100% 忠实直接取自参考原图像素**。
- **通用实体词词表**：
  `场景背景`、`弹窗底板`、`按钮底板`、`资源条胶囊`、`卡片底框`、`横幅底框`、`进度条底槽`、`进度条填充`、`开关底板`、`独立图标`、`角色主体`、`艺术字标题`、`徽章标签`、`装饰元素`

### 2. 纯净背景层（`layer-bg`）

- 提示词模板见 [layer-bg.txt](regeneration-prompts/layer-bg.txt)（**调用内置高保真生图工具时直接套用该模板**，在 KEEP / REMOVE 清单中只填通用实体词与位置）。
- 必须明确写出 **KEEP（完整保留）** 与 **REMOVE COMPLETELY（彻底移除并无缝补全）** 两段清单；**KEEP 清单的优先级高于通用去 UI / 去角色描述**。
  - **整页纯场景**：REMOVE 列出全部角色主体、艺术字标题、按钮底板、卡片底框、资源条胶囊、独立图标与文字，输出完全无 UI 的纯净场景背景。
  - **弹窗页底图（Modal Backdrop）**：在 KEEP 中显式列出需保留的底层场景背景、顶部栏资源条胶囊或底层角色主体，REMOVE 仅列出前景弹窗底板及其内部按钮底板/独立图标/文字，即可精准去掉弹窗并补全遮挡区，不会误擦底层 HUD。
- 构图、画幅比例、镜头机位、光照、色温与笔触 100% 继承参考原图像素。若生成底图与原图同比例但分辨率不同（如 `756×1344` vs `1080×1920`），用 LANCZOS 缩回原图精确尺寸存为不透明 RGB PNG。

```bash
# 可选 CLI 封装示例（仅当明确使用本地外部 image_gen.py 脚本时；使用自身内置生图工具时直接传参考图与同等提示词）
python3 skills/game-ui-component-breakdown/scripts/regenerate_asset.py layer-bg \
  --image-gen <image_gen.py> \
  --reference specs/<project-id>/assets/pages/home-final.png \
  --keep "整幅场景背景" \
  --remove "画面中央的角色主体、顶部艺术字标题、全部按钮底板、卡片底框、顶部资源条胶囊、底部横幅底框及全部文字与外投影" \
  --output specs/<project-id>/layers/01_bg_scene_full.png \
  --prompt-record specs/<project-id>/prompts/components/01_bg_scene_full.txt
```

### 3. 独立前景 / UI 元素：两级提取优先级（直抠零额度优先 + 局部裁切原位提取）

严禁把整张 `9:16` 大图丢给生图模型并要求“把角落元素居中放大到纯色画布中央”——换位置、换画幅与重新居中放大都会迫使扩散模型**变相重绘**。统一按以下 **2 级优先级**提取：

- **Tier 1 — 纯算法原图像素直抠（0 AI 调用、100% 原像素）**：
  - 凡落在**均匀/平滑底板内、且无文字遮挡**的独立图标或小组件（例如开关底板内的白图标、卡片内无字小图标），直接运行 `scripts/matte_extract.py --crop-roi x,y,w,h --key-color auto --pad 0`（若内部有不应镂空的纯色区域，加 `--no-holes`）直接从原图抠出透明 PNG，**零生图消耗、零风格漂移**。
  - **Tier 1 失败自动升级 Tier 2**：抠完立即在深色棋盘格核对；若因贴近底槽渐变边/低对比边界发生吃色或杂边（如进度条上的终点旗），先微调 `--tolerance`，仍不净则直接升级为下方 **Tier 2** 单件高清提取，不硬用残缺图。
- **Tier 2 — 无损局部裁切 + 单件高清原位提取（`layer-element`，超采样零重绘）**：
  - 需要清除叠加文字/子图标、或从复杂场景背景分离的元素，先用 `matte_extract.py --input <orig> --crop-roi x,y,w,h --crop-pad 32 --crop-only --output <crop.png>` 无损裁出目标局部小图（锁定画幅、位置与像素尺度），再将 `<crop.png>` 单独传给内置高保真 `image-generator` 并严格套用 [layer-element.txt](regeneration-prompts/layer-element.txt) 的 **极简 3 条原位规则**，在 `layers/` 产出约 `600–1200px` 的高清独立图（缩放到 `layers_1to1/` 时获得 `4×–8×` 超采样平滑边缘）：
    1. **锁死原位与边缘**：保持目标 `<通用实体词>` 在局部图中的原有位置、大小、圆角、配色与边缘像素完全不动（严禁移动、居中、缩放或重绘；**原图无深色外框时严禁为区分背景自动添加深色描边**）；
    2. **仅原位擦除叠压项**：仅擦除叠在上面的动态文字/子图标，按相邻底板像素无缝补平；
    3. **仅替换外围背景与投影**：输出原生透明 PNG，或仅将外围背景与投影替换为平坦均匀的非冲突纯色色键（**色键自动避冲突规则**：默认 `#FF00FF`；主体含紫/粉/大面积白毛/黑白高对比（如紫钮、视频图标、白兔、终点旗）切 `#00FF00`；两者皆含改 `#00FFFF`；禁渐变/暗角/棋盘格、禁投射外阴影、禁背景色溢色）。
  - **画幅比例自动映射**：按局部裁切框宽高比 `w/h` 自动匹配最接近标准比例——近似方形（`0.75–1.35`，如按钮/图标/宠物）用 `1:1`；宽条形（`>1.35`，如胶囊/横幅/标题/宽钮）用 `16:9`（中宽复合面板可用 `4:3`）；竖长形（`<0.75`，如竖卡/立绘）用 `3:4`。
  - **禁止整页直接切小控件**：`<=350px` 的 UI 控件（按钮、资源条、关闭/设置钮等）严禁直接从整页 `1080×1920` 色键批处理图中切片使用——零超采样会让 2–3px JPEG 边缘溢色与锯齿直接在 1:1 尺寸暴露。

```bash
# Tier 1 示例：均匀底色容器内无遮挡图标直接原像素抠图（0 次 AI 生图，加 --no-holes 保护内部彩色块）
python3 scripts/matte_extract.py \
  --input specs/<project-id>/assets/pages/settings-home-final.png \
  --crop-roi 192,810,160,160 \
  --key-color auto --alpha-threshold 16 --pad 0 --no-holes \
  --output specs/<project-id>/layers/10_icon_music.png

# Tier 2 示例：先无损局部裁切，再做原位去字/换底，最后 matte_extract.py 去底
python3 scripts/matte_extract.py \
  --input specs/<project-id>/assets/pages/home-final.png \
  --crop-roi 120,1450,420,150 --crop-pad 32 --crop-only \
  --output specs/<project-id>/layers_raw/06_btn_primary_crop.png

# 若使用可选本地 CLI（自身内置 image-generator 直接传入上方 06_btn_primary_crop.png 与同等 3 条原位提示词即可）：
python3 skills/game-ui-component-breakdown/scripts/regenerate_asset.py layer-element \
  --image-gen <image_gen.py> \
  --reference specs/<project-id>/layers_raw/06_btn_primary_crop.png \
  --keep "局部原图中央的按钮底板" \
  --remove "按钮上的文字、外围背景与外投影" \
  --chroma-key "#FF00FF" \
  --output specs/<project-id>/layers_raw/06_btn_primary.png \
  --prompt-record specs/<project-id>/prompts/components/06_btn_primary.txt
```

### 4. 批量调用稳定性

- 避免一次并发过多生图子代理触发地区限制（如 `FAILED_PRECONDITION (400): User location is not supported`）或限流。
- 分小批次（如每批 3–5 张）调用；遇到暂时性失败时按总控规则等待 5 秒后重试（最多 2 次），优先复用已连通的代理/子代理会话。

---

## Step 3：自动抠图、边缘反混合去溢色与 `pad=0` 紧贴裁切

禁止使用简单全局颜色替换，统一运行 `scripts/matte_extract.py` 执行 4 步算法：

1. **边界连通域泛洪（Flood-Fill）**：从图像四条边向内泛洪标记背景，保护主体内部相近色（如粉色舌头、耳廓、贝壳不会被误抠）。
2. **内部封闭镂空处理（按需 `--no-holes` 开关）**：默认把满足极严格纯色键条件的内部像素（如品红 `R>180 && B>180 && min(R,B)-G>125 && |R-B|<55`）加入泛洪种子，精准抠空绳索/把手间的封闭洞口而不伤浅粉/暖粉高光；若图标内部存在应保留颜色而非镂空的洞孔（如带淡紫内孔的视频图标），传 `--no-holes` 关闭内部孔洞泛洪。
3. **1–3px 边缘向内采样反混合 + 去溢色（Color Decontamination & Despill）**：
   - 从内侧干净前景色（`~bg_mask & ~ring0` 且 `a_lb >= 0.85`）向边缘 `1–3px` 扩散采样真实前景色 $F_{\text{ref}}$，沿 $K \to F_{\text{ref}}$ 向量投影计算平滑 $\alpha$ 并反解/去溢色，保留 1px 实体深色描边，同时彻底消除蓝色前景上的紫边与米白前景上的黄绿偏色。
4. **铁律：`pad=0` 紧贴裁切 + 孤立杂点过滤（`--min-component-area`）+ 浅色控件参数提档与拼前棋盘格 QA 门禁**：
   - 按实际可见像素外接矩形（默认 `alpha > 16`）紧贴裁切，**四周严禁保留额外透明留白**（`--pad 0`）。
   - 默认过滤面积小于 `--min-component-area`（默认 `16` px）且不足最大连通域 5% 的孤立悬浮杂点，避免擦除残留碎点顶大画框（多笔画小图标自动受保护，传 `--min-component-area 0` 可关闭）。
   - **浅色控件参数提档**：米白/浅色控件（关闭钮、资源条、卡片）在 `#FF00FF` 上若默认 `--tolerance 60` 仍留 1px 浅边，直接重跑 `--tolerance 80–100 --unmix-radius 3 --despill-strength 1.0`。
   - **拼前棋盘格 QA 硬门禁**：在进入 Step 5 拼装前，必须把全部抠出 PNG 拼到深色棋盘格总览图目视检查并做自动化 `pad=0`/边缘溢色扫描；任意单件不过关当场复抠或重拆后再拼页。
   - 支持 `--crop-roi x,y,w,h` + `--crop-pad <px>` 先裁切再抠图，或加 `--crop-only` 导出无损局部原图供 Tier 2 原位编辑。

```bash
# 单图或整目录色键抠图 + pad=0 紧贴裁切（内部需保留实色孔洞时加 --no-holes）
python3 scripts/matte_extract.py \
  --input specs/<project-id>/layers_raw \
  --output specs/<project-id>/layers \
  --key-color auto \
  --alpha-threshold 16 \
  --tolerance 60 \
  --unmix-radius 2 \
  --despill-strength 0.7 \
  --pad 0 [--no-holes]

# 无损局部裁切（供 Tier 2 原位去字/换底）
python3 scripts/matte_extract.py \
  --input specs/<project-id>/assets/pages/home-final.png \
  --crop-roi 120,1450,420,150 --crop-pad 32 --crop-only \
  --output specs/<project-id>/layers_raw/06_btn_crop.png

# 原生透明图仅做 pad=0 紧贴裁切
python3 scripts/matte_extract.py \
  --input specs/<project-id>/layers_raw/02_char_hero.png \
  --output specs/<project-id>/layers/02_char_hero.png \
  --key-color native-alpha --alpha-threshold 16 --pad 0

# 宽幅并排生成的小图标自动左右拆分
python3 scripts/matte_extract.py \
  --input specs/<project-id>/layers_raw/icons_pair.png \
  --output specs/<project-id>/layers \
  --key-color "#FF00FF" --pad 0 \
  --split-side-by-side 2 --names 14_icon_badge_a,15_icon_badge_b
```

---

## Step 4：1 像素级原图测量

禁止肉眼估算坐标，也不要只靠颜色阈值或纯 MAE 模板匹配。按元素位置使用 `scripts/measure_layers.py` 分类测量，可将误差控制在 **±1px** 内：

| 元素类型 | 推荐方法与子命令 | 关键要点 |
| --- | --- | --- |
| **浮在场景背景上的 UI 与角色**（按钮、资源条、Logo、角色、卡片、Banner） | `diff-bg`：`\|原图 - 纯净背景\|` 差分轮廓 + 中心线 1px RGB 跳变扫描 | 1. 纯差分会包含底部柔和投影；中心线 1px 扫描可区分“实体深色描边”与“半透明外投影”，**既不丢描边、也不多算阴影**；<br>2. 若生成底图分辨率与原图不同但画幅比例一致，`diff-bg` 会自动 LANCZOS 对齐并记录 `bg_resized_from`；<br>3. 若原图带暗化遮罩、AI 底图略微提亮导致 `--diff-thresh 20` 撑满 ROI（`tight == roi`），自动升至 `--diff-thresh 40–45` 或改用原图局部渐变边缘扫描；固定图标/角色按 `layers/` 实图宽高比锁定 `"1:1"` 防拉伸。 |
| **均匀底色容器内的子控件与小图标**（资源条内闪电/加号、卡片内图标/价格钮、按钮内小金币） | `diff-container`：`\|局部像素 - 容器均匀底色\|` 差分 + 中心线 1px 扫描 | 容器底面色值均匀，直接与底色差分可拿到含完整描边的精确外框，远准于模板匹配。 |
| **前景大物件**（如独立前景小岛） | `match-bg`：在 `01_bg_scene_full.png` 纯净背景上做掩码匹配 | 避开原图中角色与 UI 遮挡，匹配误差大幅下降。 |
| **规律排布的阵列元素**（三张卡片、三个价格按钮、一排开关、左右按钮内同侧图标） | `check-symmetry`：对称性与等步进校验（非镜像重复元素可加 `--ignore-margin-symmetry`） | 核对宽高一致、步进等距与左右边距对称；对于并排按钮内“都靠左放置”的非镜像重复图标，传 `--ignore-margin-symmetry` 跳过左右画布边距对称检查。 |

> **避坑**：不要单独使用**颜色阈值**（易切掉按钮外围 8–18px 深色立体描边与高光边）或**纯 MAE 模板匹配**（模板会系统性偏小 5%–10% 以躲开高对比外描边）。

```bash
# 浮在背景上的元素测量
python3 scripts/measure_layers.py diff-bg \
  --orig specs/<project-id>/assets/pages/home-final.png \
  --bg specs/<project-id>/layers/01_bg_scene_full.png \
  --roi 120,1450,840,180 --diff-thresh 18 --scan-lines 5

# 均匀底色容器内子图标测量
python3 scripts/measure_layers.py diff-container \
  --orig specs/<project-id>/assets/pages/home-final.png \
  --roi 40,60,300,90 --bg-color auto --diff-thresh 16

# 纯净背景上的前景大物件匹配
python3 scripts/measure_layers.py match-bg \
  --pure-bg specs/<project-id>/layers/01_bg_scene_full.png \
  --layer specs/<project-id>/layers/02_fg_island.png \
  --roi 0,700,1080,800 --scale-range 0.5,1.5

# 阵列元素对称性校验（非镜像重复元素如双按钮内左对齐图标可加 --ignore-margin-symmetry）
python3 scripts/measure_layers.py check-symmetry \
  --layout specs/<project-id>/layout.json \
  --groups "card_left,card_mid,card_right" --max-delta 2 [--ignore-margin-symmetry]
```

---

## Step 5：双目录导出与 `layout.json` 规范

1. **保留双目录**：
   - `layers/`：原始高清 `pad=0` 透明拆分图（保留最高清晰度，便于二次编辑或高分辨率设备）。
   - `layers_1to1/`：由 `rebuild_and_verify.py` 按 `layout.json` 精确缩放至原图 1:1 尺寸的切图，直接 1.0x 贴图即可还原。
2. **真 9-Slice 保角缩放与复用素材多尺寸处理**：
   - **真 9-Slice 保角缩放**：只要在 `layout.json` 中为可拉伸底板（按钮底板、弹窗底板、卡片底框、资源条胶囊、进度条底槽）声明 `slice: {"type": "9-slice", "margins": [l, r, t, b]}`（源图像素边距）或 `slice: {"type": "9-slice", "margins_ratio": [l, r, t, b]}`（相对源图宽高的比例边距），`scripts/rebuild_and_verify.py` 导出 `layers_1to1/` 时会自动执行**真正的九宫格保角缩放**（四角保持原始比例不压扁、四边单向拉伸、中心填充），避免不同宽高比的复用按钮/面板出现圆角拉伸畸变。
   - **多尺寸复用**：同一公共底板/图标若在同一画面出现多种尺寸（前提是圆角半径与轮廓形态真正匹配，不强行合并圆角矩形与全半圆胶囊），在 `layers_1to1/` 按实际尺寸分别导出唯一文件名（如 `06` / `06b`、`13` / `13b` / `13c`），`hires_file` / `shared_ref` 共同指向同一张高清源图；导入 Unity / Cocos 时同步保留 9-Slice 配置。
   - **YAML 1.1 避坑**：在 `component-contract.yaml` 中为图标填写 `slice.type` 时，务必加引号写成 `"1:1"`（`slice: {type: "1:1", margins: [0, 0, 0, 0]}`）；不加引号的 `1:1` 会被 PyYAML 解析为六十进制整数 `61` 导致校验报错。
3. **严格核对 `zIndex` 遮挡与可选投影 `shadow`**：
   - 逐一检查交界重叠处的前后顺序（如状态标签压在 Logo 木牌下方时，必须确保 `badge.zIndex < logo.zIndex`）。
   - 若原图悬浮按钮/弹窗下方有柔和外投影，保持导出散图本身无投影干净透明，在 `layout.json` 对应层加可选 `"shadow": {"offsetX": 0, "offsetY": 6, "blur": 12, "color": "rgba(0,0,0,0.22)"}`：`rebuild_and_verify.py` 合成图与离线 HTML（CSS `drop-shadow`）会自动在底层还原柔和立体投影，消除“漂浮感”。
4. **`layout.json`（schema_version: 3）格式示例**：

```json
{
  "schema_version": 3,
  "canvas": { "width": 1080, "height": 1920 },
  "coordinateOrigin": "top-left",
  "source": "assets/pages/home-final.png",
  "layers": [
    {
      "zIndex": 0,
      "id": "bg_scene_full",
      "file": "layers_1to1/01_bg_scene_full.png",
      "hires_file": "layers/01_bg_scene_full.png",
      "x": 0, "y": 0, "width": 1080, "height": 1920,
      "centerX": 540, "centerY": 960
    },
    {
      "zIndex": 10,
      "id": "btn_primary",
      "file": "layers_1to1/06_btn_primary.png",
      "hires_file": "layers/06_btn_primary.png",
      "shared_ref": "primary_button@normal",
      "slice": { "type": "9-slice", "margins": [32, 32, 24, 24] },
      "shadow": { "offsetX": 0, "offsetY": 6, "blur": 12, "color": "rgba(0,0,0,0.22)" },
      "x": 220, "y": 1480, "width": 640, "height": 140,
      "centerX": 540, "centerY": 1550
    }
  ],
  "texts": [
    {
      "id": "txt_start",
      "text": "开始游戏",
      "centerX": 540, "centerY": 1550,
      "fontSize": 48,
      "color": "#FFFFFF",
      "strokeColor": "#5A2D0C",
      "strokeWidth": 6
    }
  ]
}
```

### 游戏引擎坐标系快速换算（Unity UGUI / Cocos Creator）

`layout.json` 默认画布左上角为 `(0, 0)`、Y 轴向下（画布宽高 $W, H$）。导入中心锚点、Y 轴向上的引擎坐标系时：

$$\text{anchoredX} = \text{centerX} - \frac{W}{2} = \left(x + \frac{\text{width}}{2}\right) - \frac{W}{2}$$

$$\text{anchoredY} = \frac{H}{2} - \text{centerY} = \frac{H}{2} - \left(y + \frac{\text{height}}{2}\right)$$

$$\text{sizeDelta} = (\text{width},\ \text{height})$$

---

## Step 5.5：UI 目录树（Hierarchy）与锚点（Anchor）标注

在 `rebuild_and_verify.py` 之前运行 `scripts/build_ui_tree.py`，为单页或多页 v3 `layout.json` 补齐父子目录树（`parent`）与适配锚点（`anchor`）：

```bash
# 单页或多页索引 layout.json 均可直接运行（保留已手工标注的 parent / anchor）
python3 scripts/build_ui_tree.py specs/<project-id>/layout.json --print-tree
```

- **父子目录树（`parent` + 可选 `groups[]`）**：
  - 全屏底图 / 全屏暗遮罩保持在根节点，不吞并前景 UI；
  - 按包围盒包含度与 `zIndex` 顺序，自动将按钮图标/文案归入 `btn_*`、胶囊文本归入 `pill_*`、进度填充归入 `progress_track`、弹窗内元件归入 `panel_*`/`modal_*`；
  - 如需纯逻辑空容器（无 PNG），可在页面 `layout.json` 添加可选 `groups: [{id, name, parent, x, y, width, height, anchor}]`，`layout_utils.py` 自动校验无环、无悬空引用。
- **锚点预设（`anchor`）**：支持 `top-left`、`top-center`、`top-right`、`middle-left`、`center`、`middle-right`、`bottom-left`、`bottom-center`、`bottom-right`、`stretch-full`、`stretch-top`、`stretch-bottom`、`stretch-left`、`stretch-right` 或自定义 `{min:[x,y], max:[x,y], pivot:[x,y]}`。
- **HTML 与引擎端联动**：离线 `rebuilt_preview.html` 与 `all_pages_overview.html` 侧边栏默认展示可折叠**目录树 + 锚点徽章**，悬停/选中时在画布同步渲染父容器虚线框与锚点准星；`export_engine_manifest.py` 与 `unity/Editor/GameUiWorkflowImporter.cs` 据此生成带真实父子嵌套与锚点适配的 UGUI Prefab。

---

## Step 6：自动拼接、三重可视化验收与交互 HTML 交付

本步骤为**必交环节**。运行 `scripts/rebuild_and_verify.py` 一次性生成 `layers_1to1/`、合成图与全部验收产物（多页项目可自动解析 `<project>/assets/shared/layers` 或显式传入 `--shared-dir` 来匹配 `shared_ref`，且会检测同页 `layers_1to1/` 同名不同尺寸碰撞）；多页项目须按以下 3 步顺序构建共享库、多页索引与总览验收台：

1. `scripts/asset_library.py build --from-shared-dir ... [--shared-manifest ...] --output contracts/asset-library.json` 构建共享资产库；
2. 汇总项目根目录多页 v3 索引 `layout.json`（含各页 `page_id` 与 `layout_path`）；
3. `scripts/rebuild_and_verify.py --build-overview ... --out-html ... --project ... --shared-library ...` 生成单文件离线 `verification/all_pages_overview.html`。

```bash
# 1) 单页或根目录模式（必产 verification/rebuilt_preview.html）
python3 scripts/rebuild_and_verify.py \
  --layout specs/<project-id>/layout.json \
  --hires-dir specs/<project-id>/layers \
  --out-1to1 specs/<project-id>/layers_1to1 \
  --out-dir specs/<project-id>/verification \
  --orig specs/<project-id>/assets/pages/home-final.png \
  --zoom-rois auto \
  --project specs/<project-id> \
  --enforce-tight

# 2) 多页 + 公共素材复用模式：建共享库 -> 逐页 rebuild_and_verify -> 汇总多页 v3 layout.json -> 构建总览台
python3 scripts/asset_library.py build \
  --output specs/<project-id>/contracts/asset-library.json \
  --from-shared-dir specs/<project-id>/assets/shared/layers \
  --shared-manifest specs/<project-id>/shared_manifest.json

python3 scripts/rebuild_and_verify.py \
  --layout specs/<project-id>/pages/<page-id>/layout.json \
  --hires-dir specs/<project-id>/pages/<page-id>/layers \
  --shared-dir specs/<project-id>/assets/shared/layers \
  --out-1to1 specs/<project-id>/pages/<page-id>/layers_1to1 \
  --out-dir specs/<project-id>/pages/<page-id>/verification \
  --orig specs/<project-id>/assets/pages/<page-id>-final.png \
  --zoom-rois auto \
  --project specs/<project-id> \
  --enforce-tight

# 多页汇总离线验收台（必产 verification/all_pages_overview.html 与根目录 verification/verification_report.json）
python3 scripts/rebuild_and_verify.py \
  --build-overview specs/<project-id>/layout.json \
  --out-html specs/<project-id>/verification/all_pages_overview.html \
  --project specs/<project-id> \
  --shared-library specs/<project-id>/contracts/asset-library.json

# 按需打包并写入交付包 SHA-256（approvals.yaml delivery.target 与 asset 均填该交付包 manifest ID，例如 delivery-bundle-v1）
python3 -m zipfile -c specs/<project-id>/exports/<project-id>-delivery-v1.zip \
  specs/<project-id>/layout.json specs/<project-id>/pages specs/<project-id>/assets specs/<project-id>/verification
```

以下 **必交可视化验收产物与交付动作** 缺一不可（程序指标与看图结论分别记录到 `tasks.md`）：

1. **三列整图并排对比（`verification/comparison_side_by_side.png`）**：
   - 左：`原图` | 中：`纯透明 PNG 拼接（无文字）` | 右：`拼接 + 文字层`。检查构图、色差、缺失项和层级遮挡。
2. **重点小元件 1:1 局部放大对照（`verification/zoom_verify_*.png`）**：
   - 对顶部资源条、细按钮、卡片小图标等易偏区域裁剪放大并上下紧贴对比，肉眼排查 ±2px 以上差异。
3. **单页离线实时散图拼装对比页（`verification/rebuilt_preview.html`，单页/每页必交）**：
   - 由可独立编辑的模板 `templates/verification/rebuilt_preview.html` 渲染生成（支持可选 `--template <path>` 参数覆盖模板路径），将 `layoutData` 直接内联写入 HTML `<script>`（严禁 `fetch()`，避免本地 `file://` 双击触发 CORS 拦截），所有散图与原图均走相对路径。
   - 内置 **3 种实时对比模式**：**`并排对比`**（默认，左原图 / 右按 `layout.json` 实时拼装 `layers_1to1/*.png`）、**`叠加对比`**（`0%–100%` 原图透明度滑块与 `0%`/`50%`/`100%` 速跳，拖至 `50%` 无重影即像素对齐）、**`卷帘对比`**（`0%–100%` 可拖拽垂直分割线）。
   - 支持**双画布同步悬停/点击标框**（原图与拼装画布同步高亮精确 bbox）、Inspector 查看散图路径 / `shared_ref` 徽标 / Unity-Cocos 坐标、逐层开关、`"仅标亮公共图 (shared_ref)"` 轮廓开关、文字层开关、缩放（`自适应`/`50%`/`100%`）、棋盘格/深浅换底与 `"散图路径清单"`。
4. **多页总览离线验收台（`verification/all_pages_overview.html`，多页项目必交）**：
   - 通过 `rebuild_and_verify.py --build-overview` 从独立模板 `templates/verification/all_pages_overview.html` 渲染生成（同样支持可选 `--template <path>` 覆盖），汇总全部页面与 `contracts/asset-library.json`，内联 `overviewData` 零 CORS，提供 **`页面实时拼装对比`**（左侧页面列表 + 中间并排/叠加/卷帘 3 模式实时拼装对比 + 右侧图层与坐标检查器）与 **`公共散图池`**（筛选画廊，点击页签直达该页并高亮对应公共散图）双视图。
5. **验收报告与可点击 HTML 交付（必执行）**：
   - 同步输出 `verification/verification_report.json`（含 MAE 与 `layout_sha256` / `images_sha256`），用于 `contracts/approvals.yaml` 的交付绑定；
   - 向用户提请交付验收时，**必须提供可点击的离线 HTML 预览链接**（单页提供 `verification/rebuilt_preview.html`，多页优先提供 `verification/all_pages_overview.html` 并附各页 `rebuilt_preview.html`），连同 `comparison_side_by_side.png`、`zoom_verify_*.png` 与资产目录一并交付。

---

## 艺术字双模式（整词艺术字 PNG + 位图艺术字 BMFont）

普通动态文字（`texts[]` 不填 `font` 字段）保留在布局文本中，运行时走项目自有字体；仅对**艺术字**使用以下两种模式：

1. **整词艺术字 PNG（Wordmark）**：用于大标题、弧形/3D/强装饰固定短词（如 `NO ADS`、`DELETE`、`PAUSE`、`WIN!`）。按 Step 2 原位提取为透明 PNG 并写入 `layers[]`，不再写入 `texts[]`。
2. **位图艺术字（BMFont）**：用于跨页复用或动态拼字的艺术字（如标签、宠物名、页码数字）。英文位图字体**默认一次生成完整英文字符集**（`A-Z`、`a-z`、`0-9` 及常用符号 `/ ! ? . , : ; - + = % $ ( ) & # * ' " _ ~`，共 83 字形 + 空格），避免后续新增文案缺字返工。将角色/参考字形以纯 `#FF00FF` 底按整齐行列生成字符表后，运行：

```bash
python3 scripts/build_bitmap_font.py \
  --font-id <font_id> \
  --output-dir specs/<project-id>/assets/fonts/<font_id> \
  --sheet <upper_sheet.jpg>:ABCDEFGHIJKLMNOPQRSTUVWXYZ \
  --sheet <lower_sheet.jpg>:abcdefghijklmnopqrstuvwxyz \
  --sheet <digit_sheet.jpg>:0123456789/ \
  --sheet "<punct_sheet.jpg>:!?.,:;-+=%$()&#*'\"_~" \
  --line-height 128 --padding 6 --tracking 6 \
  --preview-out <qa_sheet.png>
```

脚本一次输出 `<font_id>.png`、`<font_id>.fnt`（AngelCode，预览器 / Cocos / Godot / Unity Editor 导入脚本直读）与 `<font_id>.tp.json`（TexturePacker JSON，Unity `TMP Sprite Importer` 直读）。在 `layout.json` 的 `texts[]` 中设置 `"font": "<font_id>"`（可选 `"letterSpacing"`），`rebuild_and_verify.py` 与离线 HTML 会自动逐字渲染；单字瑕疵可用 `--override <char>=<png>` 替换。

## 常见踩坑与避坑速查表

| # | 踩坑现象 | 根本原因 | 正确解法 |
| --- | --- | --- | --- |
| 1 | 拼接后小图标、细按钮明显比原图小一圈 | 抠图时加了 `pad=4/8` 透明留白，按原图框缩放挤占了有效面积 | 拼接用图必须 **`--pad 0` 紧贴非透明像素裁切** |
| 2 | 按钮/胶囊高度少了一截、显薄 | 颜色阈值只圈中亮部，切掉了外围深色 3D 描边与高光边 | 用 `diff-bg`（`\|原图 - 纯背景\|` + 中心线 1px 扫描）找真实外描边 |
| 3 | 模板匹配出来的图标普遍小 5%–10% | 纯 RGB 均方误差（MAE）倾向缩小模板避开高对比外描边 | 均匀底色容器内部用 `diff-container` 底色差分轮廓直接实测 |
| 4 | 抠品红底时把角色的粉舌头/粉贝壳抠穿了 | 全局按颜色删像素，误伤主体内部暖粉色 | 必须用 `matte_extract.py` 边界连通域泛洪（Flood-Fill） |
| 5 | 绳索/把手中间的封闭孔洞残留品红块 | 仅从外框泛洪，进不到封闭孔洞内部 | 启用严格纯色键内部孔洞种子泛洪（避开浅粉/暖粉） |
| 6 | 透明 PNG 边缘有一圈粉边/紫边 | JPEG 压缩过渡像素残留品红背景色 | 启用 1–3px **Alpha 反混合（Unmix）+ 去溢色（Despill）** |
| 7 | 相邻两层遮挡关系与原图相反 | 未按真实前后关系排 `zIndex` | 对照原图交界处像素决定 `zIndex` 顺序 |
| 8 | 双击 `rebuilt_preview.html` 报加载失败 | `file://` 协议下 `fetch('./layout.json')` 触发浏览器 CORS 限制 | 使用 `rebuild_and_verify.py`（基于 `templates/verification/*.html` 模板内联写入 `<script>`），图片走相对路径 |
| 9 | 拆出的图标/按钮画风漂移、多出原图没有的描边或圆角变形 | 整图输入让模型“居中放大重绘”、提示词自编了视觉形容词，或静默降级到了重绘模型 | 优先 Tier 1 `matte_extract.py --crop-roi` 原像素直抠；需去字时用 `--crop-only` 裁出局部原图做**原位提取**（不移动/不居中/不缩放、无描边绝不加边、只写通用实体词+位置），首选内置 `image-generator` |
| 10 | 复用按钮/面板圆角被压扁，公共变体太多或贴图显“飘” | 未声明 9-Slice、每页拆近似按钮、打碎复合弹窗，或去投影后未补柔和阴影 | 同类公共控件仅从单基准源拆 1 份 + `9-slice` 真保角缩放；复合弹窗整块提取；悬浮控件在 `layout.json` 加可选 `shadow` 还原立体落感 |
