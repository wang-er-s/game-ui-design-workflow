# 组件与图层语义命名规范

素材文件名、图层 ID、组件 ID 与语义名统一使用小写 `snake_case`（不含空格与连字符）。

## 1. 单页直接拆图层命名（`layers/` 与 `layers_1to1/`）

推荐带两位数顺序前缀，直观反映从底到顶的渲染层级（`zIndex`）：

```text
<order>_<category>_<name>.png
```

示例：

- `01_bg_scene_full.png`（整图纯净场景底图，黄金基准图）
- `02_fg_island.png`（可选前景视差层）
- `03_char_shiba.png`（独立角色）
- `04_logo_main.png`（主视觉美术字 Logo）
- `05_panel_card_cream.png`（无文字卡片底板）
- `06_btn_blue_pill.png` / `06b_btn_blue_price.png`（同一底板在 `layers_1to1/` 中按不同尺寸导出时使用 `b/c` 后缀，`hires_file` 仍共享 `layers/06_btn_blue_pill.png`）
- `12_icon_lightning.png` / `13_icon_coin.png`

## 2. 跨页公共素材与引擎交付命名

跨页共用组件、状态变体或导出 Atlas / 引擎资产时采用稳定语义名：

```text
<scope>_<component>[_<variant>]_<state>.png
```

- `scope`：系统或页面，如 `common`、`home`、`shop`、`battle`。
- `component`：组件职责，如 `primary_button`、`currency_coin`、`product_card`。
- `variant`：颜色/材质语义变体，没有时可省略。
- `state`：如 `normal`、`pressed`、`disabled`、`selected`；同一组件多状态共享 `component_id`。
- 禁止把自动检测中间名（如 `element_001.png`）作为最终交付资产名。
