# 可选 CLI 生图与局部蒙版修整参考

> **默认主路径**：常规页面拆图请遵循 [直接拆图层 SOP](direct-layer-splitting.md)，优先直接调用 Agent 自身内置的高保真生图能力（`image-generator`）并保持本地局部裁切原位提取。本文仅覆盖可选 CLI 封装 `regenerate_asset.py` 与局部蒙版编辑规则。

## 1. 可选 CLI 调用（`regenerate_asset.py`）

仅当用户明确指定本地 OpenAI 兼容生图脚本（如 `chatgpt-image-gen` 或自定义 `image_gen.py`）且无内置高保真工具时，才调用 `skills/game-ui-component-breakdown/scripts/regenerate_asset.py`，脚本会在运行前将完整提示词写入 `--prompt-record`（仅支持 `layer-bg` 与 `layer-element`）：

```bash
# 1) 纯净背景
python3 skills/game-ui-component-breakdown/scripts/regenerate_asset.py layer-bg \
  --image-gen <path/to/image_gen.py> \
  --reference specs/<project-id>/assets/pages/home-final.png \
  --keep "整幅场景背景" \
  --remove "角色主体、艺术字标题、全部按钮底板、卡片底框、资源条胶囊、独立图标与文字及外投影" \
  --output specs/<project-id>/layers/01_bg_scene_full.png \
  --prompt-record specs/<project-id>/prompts/components/01_bg_scene_full.txt

# 2) 独立 UI 图层（必须先 --crop-only 裁出局部原图再传入；仅出不透明图时加 --chroma-key "#FF00FF"）
python3 scripts/matte_extract.py \
  --input specs/<project-id>/assets/pages/home-final.png \
  --output specs/<project-id>/layers_crops/08_btn_crop.png \
  --crop-roi 340,1420,400,150 --crop-pad 32 --crop-only

python3 skills/game-ui-component-breakdown/scripts/regenerate_asset.py layer-element \
  --image-gen <path/to/image_gen.py> \
  --reference specs/<project-id>/layers_crops/08_btn_crop.png \
  --chroma-key "#FF00FF" \
  --keep "局部图中央的按钮底板" \
  --remove "按钮上的文字、外围背景与外投影" \
  --output specs/<project-id>/layers_raw/08_btn_start.png \
  --prompt-record specs/<project-id>/prompts/components/08_btn_start.txt
```

仅当用户针对某素材明确提出修改意见时，使用 `--user-feedback` 原样附带用户反馈；不得由 agent 自行编造反馈。工具不可用时保存提示词记录并标记 `pending-generation`。

## 2. 大底板连续性与局部蒙版编辑

1. **大底板必须是一块整体**：移除子卡片、价格钮、图标与文字后，应恢复连续表面与完整外框，不保留矩形洞或“板上贴板”接缝。
2. **局部蒙版编辑（可选）**：传入与首张参考图同尺寸 PNG `--mask`（Alpha=0 可编辑，Alpha=255 保护），保存输入、Mask、完整提示词、原始输出与合成图；AI Mask 只是引导，需按 Mask Alpha 核验保护区并看图检查接缝；透明去底统一走 `scripts/matte_extract.py`。
3. **局部返工**：只替换受影响图层并另存版本，重跑 `rebuild_and_verify.py` 刷新 `verification_report.json` 与预览页。
