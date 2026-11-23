# 组件语义命名规范

素材文件名、组件 ID、语义名和选区 ID 统一使用小写 `snake_case`，例如 `shop_buy_button_normal.png`；不使用连字符。

## 格式

`<scope>_<component>_<variant>_<state>.png`

- `scope`：页面或系统，如 `shop`、`battle`、`inventory`。
- `component`：组件职责，如 `buy_button`、`product_card`。
- `variant`：材质或语义变体，没有时可省略。
- `state`：如 `normal`、`pressed`、`disabled`。同一组件的所有状态共享 `component_id`。
- 自动检测序号只用于中间结果；最终交付使用语义名。
