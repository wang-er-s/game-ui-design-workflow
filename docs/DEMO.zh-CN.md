# 效果演示

本页展示仓库唯一保留的轻量完整示例：[Game UI Factory v2 商店](../examples/factory-v2-shop/README.md)。

## 页面与设计文档

示例为 16:9 欧美卡通生存商店，包含资源栏、分类、商品卡、角色区和成长进度。

![重构商店页面](../examples/factory-v2-shop/assets/pages/shop-v1.png)

- [游戏策划方案](../examples/factory-v2-shop/gdd.md)
- [产品需求](../examples/factory-v2-shop/prd.md)
- [UI 交互逻辑](../examples/factory-v2-shop/interaction.md)

策划文档按任务需要使用；页面与素材是否批准以当前项目的确认记录为准。

## 雪碧图与透明 PNG

![无文字组件雪碧图](../examples/factory-v2-shop/assets/sprites/shop-components-sheet.png)

示例包含 9 个语义命名的透明 PNG、切图 mapping 和 [PNG 压缩包](../examples/factory-v2-shop/packages/shop-components-png.zip)。

## Atlas 与引擎清单

![Shop UI Atlas](../examples/factory-v2-shop/assets/atlases/shop-ui.png)

示例包含人工确认的 9-slice 配置，以及 Godot / Unity / Cocos JSON 清单。JSON 清单不是原生引擎工程；重新生成和导出须按[示例说明](../examples/factory-v2-shop/README.md)完成审核。

## 使用与校验

```text
使用 game-ui-workflow，参考 @examples/factory-v2-shop。
为我的游戏建立商店页，先确认画风、页面线框和公共素材清单，再按阶段生成并审核。
```

```bash
python3 scripts/validate_project.py examples/factory-v2-shop --strict
```
