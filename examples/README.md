# 示例索引

仓库仅保留一个完整示例：[v3 直接拆图层示例](v3-direct-split-demo/README.md)。

示例包含原图、`layers/` 与 `layers_1to1/` 散图、共享图层库 `asset-library.json`、`layout.json`、校验图与离线 HTML、交付 ZIP 及 Godot / Unity JSON 清单。

```bash
python3 scripts/validate_project.py examples/v3-direct-split-demo --strict --delivery
```

分阶段调用见 [游戏 UI 技能调用指南](../docs/SKILL_USAGE.zh-CN.md)。
