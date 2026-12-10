# 效果演示

本页展示仓库的轻量 v3 直接拆图层完整示例：`examples/v3-direct-split-demo/`。

## 示例内容

- 源图与共享底层资源：`assets/pages/home-final.png`、`assets/shared/layers/shared_btn.png`、`layers/`、`layers_1to1/`
- 单页 v3 布局：`examples/v3-direct-split-demo/layout.json`（含 `9-slice`、`shared_ref`、`texts[]` 与 `zIndex`）
- 三重视觉验收产物：`verification/comparison_side_by_side.png`、`verification/zoom_verify_*.png`、`verification/rebuilt_preview.html`、`verification/verification_report.json`
- 引擎导出清单与交付包：`exports/{unity,cocos,godot}/home.json`、`packages/v3-demo-pkg-v1.zip`、`contracts/approvals.yaml`

## 校验

```bash
python3 scripts/validate_project.py examples/v3-direct-split-demo --strict --delivery
```
