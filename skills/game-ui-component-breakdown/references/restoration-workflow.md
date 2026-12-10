# 固定重生入口、局部蒙版修复与可选修整参考

> **默认流程已升级**：标准页面拆图请直接遵循 [直接拆图层与 1:1 还原拼接规范](direct-layer-splitting.md)（**优先直接调用 Agent 自身内置/当前可用的生图能力**，按 `layer-bg.txt` / `layer-element.txt` 拆图层 → `matte_extract.py` → `measure_layers.py` → `rebuild_and_verify.py`）。本文档补充可选 CLI 封装 `regenerate_asset.py` 的调用方式、局部蒙版编辑规则，以及旧版雪碧图/可选人工修整约定。

## 1. 素材归属与 KEEP / REMOVE 清单（严禁自编美术形容词）

调用生图前，为每个图层明确两份清单；**严禁自编视觉/材质/描边/光影/颜色/形状修饰词**（如 `"dark hairline contour"`、`"glossy 3D"`、`"深色立体描边"`），只写“**通用实体词 + 参考图中的精确位置**”与“**明确需要移除的内容**”，一切视觉外观 100% 忠实取自参考原图像素：

- **KEEP（保留/生成目标）**：用通用实体词（`场景背景`、`弹窗底板`、`按钮底板`、`资源条胶囊`、`卡片底框`、`横幅底框`、`进度条底槽`、`进度条填充`、`开关底板`、`独立图标`、`角色主体`、`艺术字标题`、`徽章标签`、`装饰元素`）加位置指明提取对象。
- **REMOVE（移除/清理）**：明确列出需彻底清除的动态文字/数字、子图标、相邻控件、背景与外投影。
- 背景层必须对照完整原图逐项核对“独立导出的移除、未独立导出的保留”，防止遗漏或重复叠回。

## 2. 生图调用方式与可选 CLI 封装（`regenerate_asset.py`）

**默认优先使用 Agent 自身内置的高保真图生图/拆图层工具**（如内置 `image-generator` / Nano Banana）：直接传入参考原图并套用下方 `layer-bg.txt` / `layer-element.txt` 提示词规范（同时把完整提示词写入 `prompts/components/`）。

- **严禁静默降级到偏重绘的外部模型**：若当前子代理缺少内置 `image-generator` 权限，**不得**悄悄改用风格容易漂移的外部透明/贴纸重绘模型；应将生图任务委派给具备内置 `image-generator` 权限的子代理/会话（如带有 `image-generator` 的 `self` 子代理）。
- **高保真色键优于低保真重绘**：当内置高保真 `image-generator` 仅输出不透明 `.jpg`/`.png` 时，用 `#FF00FF`（或非冲突纯色）色键 4 条铁律 + `scripts/matte_extract.py`（泛洪/反混合/去溢色/`--pad 0`）提取透明图层，其原图像素保真度远高于换用外部透明贴纸模型重绘。

仅当用户明确指定本地 OpenAI 兼容生图脚本（如 `chatgpt-image-gen` 或自定义 `image_gen.py`）且无内置高保真工具时，才按需使用可选 CLI 封装 `skills/game-ui-component-breakdown/scripts/regenerate_asset.py`，脚本会在调用前将完整提示词持久化到 `--prompt-record`：

### 直接拆图层模式（默认推荐：局部裁切原位提取）

先用 `scripts/matte_extract.py --crop-roi x,y,w,h --crop-pad 32 --crop-only` 无损裁出目标局部小图，再传入内置高保真 `image-generator`（或可选 CLI `--reference`）执行**原位提取（严禁移动、缩放、居中或重绘；原图无深色外框时不添加描边）**；若控件落在均匀底板内且无文字遮挡，直接用 `matte_extract.py --crop-roi x,y,w,h --pad 0` 原像素直抠即可，无需生图：

- **`layer-bg`**（模板：[layer-bg.txt](regeneration-prompts/layer-bg.txt)）：生成不透明纯净场景底图，直接适用于内置生图工具或可选 CLI。
- **`layer-element`**（模板：[layer-element.txt](regeneration-prompts/layer-element.txt)）：直接提取独立前景/UI 图层；默认输出原生透明 PNG，内置生图工具或外部接口仅出不透明 `.jpg`/`.png` 时直接在提示词中启用 `#FF00FF` 色键 + 4 条铁律（可选 CLI 传 `--chroma-key "#FF00FF"`，自动追加 4 条色键铁律，不再要求伪造 `--user-feedback`）。

```bash
# 纯净背景
python3 skills/game-ui-component-breakdown/scripts/regenerate_asset.py layer-bg \
  --image-gen <path/to/image_gen.py> \
  --reference specs/<project-id>/assets/pages/home-final.png \
  --keep "整幅场景背景" \
  --remove "角色主体、艺术字标题、全部按钮底板、卡片底框、资源条胶囊、独立图标与文字及外投影" \
  --output specs/<project-id>/layers/01_bg_scene_full.png \
  --prompt-record specs/<project-id>/prompts/components/01_bg_scene_full.txt

# 独立 UI 图层（原生透明，或加 --chroma-key "#FF00FF" 走色键兜底）
python3 skills/game-ui-component-breakdown/scripts/regenerate_asset.py layer-element \
  --image-gen <path/to/image_gen.py> \
  --reference specs/<project-id>/assets/pages/home-final.png \
  --keep "画面中部下方的按钮底板" \
  --remove "按钮上的文字、页面其余全部元素与外投影" \
  --output specs/<project-id>/layers_raw/08_btn_start.png \
  --prompt-record specs/<project-id>/prompts/components/08_btn_start.txt
```

### 旧版裁片/素材板重生模式（兼容保留）

当项目沿用旧版“初切参考切片 → 重生”或需要修补已有素材板时，继续支持：

- `component`（[component.txt](regeneration-prompts/component.txt)）
- `sheet`（[sheet.txt](regeneration-prompts/sheet.txt)）
- `background`（[background.txt](regeneration-prompts/background.txt)）

```bash
python3 skills/game-ui-component-breakdown/scripts/regenerate_asset.py component \
  --image-gen <path/to/image_gen.py> \
  --reference specs/<project-id>/references/button-crop.png specs/<project-id>/assets/pages/approved-page.png \
  --remove "按钮中央的普通文字及其描边、投影" \
  --keep "完整按钮底板和原有边框" \
  --output specs/<project-id>/assets/components/button-default-v1.png \
  --prompt-record specs/<project-id>/prompts/components/button-default-v1.txt
```

仅当用户针对某素材明确提出修改意见时，使用 `--user-feedback` 原样附带用户反馈；不得由 agent 自行编造反馈。工具不可用时保存提示词记录并标记 `pending-generation`。

## 3. 大底板连续性与局部蒙版编辑（按需）

1. **大底板必须是一块整体**：移除子卡片、价格钮、图标与文字后，应恢复连续表面与完整外框，不保留人工矩形洞或“板上贴板”的补丁接缝。若局部修补出现拼接感，直接重生成整板并另存版本。
2. **局部蒙版编辑（可选）**：仅需限定原图局部修复范围时，传入与首张参考图同尺寸的 PNG `--mask`（Alpha=0 可编辑，Alpha=255 保护）：
   - 保存输入、Mask、完整提示词、API 原始输出与合成图；
   - API Mask 只是引导，不能保证保护区像素逐点不变；若严格要求保护区不变，在输出尺寸一致前提下按 Mask Alpha 程序合成，并看图检查接缝（保护区差值为 0 仍可能有色差/纹理接缝）；
   - 二值 Mask 不能替代精细抠图（Matting），透明去底统一走 `scripts/matte_extract.py`。

## 4. 透明失败与色键回退

- 优先请求原生透明 PNG，并核验真实 Alpha 与深浅底边缘（防黑底、低 Alpha 色雾与未抠净矩形底）。
- 暂时性错误或透明校验失败时，按总控规则等待 5 秒后同参数最多重试 2 次。
- 若自身内置高保真生图工具（如内置 `image-generator`）本身仅返回无 Alpha 的不透明 `.jpg`/`.png`，**严禁降级换用偏重绘的外部透明贴纸模型**，而是直接在提示词中采用 `#FF00FF`（或与主体不冲突的纯色）+ 4 条铁律（使用可选 CLI 时传 `--chroma-key "#FF00FF"`）生成平坦纯色底图，再由 `scripts/matte_extract.py` 执行边界泛洪 + 封闭孔洞泛洪 + 1–3px 反混合去溢色 + `--pad 0` 紧贴裁切，保留原始生图与抠图版本，如实记录 `matte_mode: chroma-key`。

## 5. 尺寸缩放与可选人工修整

- **默认跨平台方案**：使用 `scripts/matte_extract.py --pad 0` 紧贴裁切 + `scripts/measure_layers.py` 1px 测量 + `scripts/rebuild_and_verify.py` 精确缩放输出 `layers_1to1/`。无需任何特定操作系统软件。
- **可选人工精修**：若设计师在 macOS 上安装了 `/Applications/Patchy.app`（或 Photoshop/Figma 等外部工具）并主动要求人工微调某些复杂边缘或圆角中段，可作为可选后处理；修改后须重新跑一次 `matte_extract.py --key-color native-alpha --pad 0` 与 `rebuild_and_verify.py`，更新版本、哈希与验收预览。Patchy **不再是**工作流前置或阻塞依赖。

## 6. 交付前看图核对

交付前必须区分并分别记录**程序检查**与**视觉看图**结论：

- **程序检查**：文件存在、真实尺寸、Alpha 通道、`pad=0` 边界、对称性校验、`verification_report.json` 哈希与 `validate_project.py --strict --delivery`。
- **视觉检查**：查看 `verification/comparison_side_by_side.png`、`verification/zoom_verify_*.png` 与离线 `verification/rebuilt_preview.html`（50% 原图叠加无重影、深浅底无品红边/黑块、文字区干净、遮挡 `zIndex` 正确）。
- 局部返工只替换受影响图层并另存新版本，保留旧版与未改动文件哈希，重跑 `rebuild_and_verify.py` 刷新验收包。
