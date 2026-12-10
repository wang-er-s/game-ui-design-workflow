# Roadmap

以下能力来自 Factory v2 设想，但尚未由仓库内置实现。它们不能在 README、技能或案例中被描述为已完成。

## Vision

- Grounding DINO 组件候选检测
- SAM2 精细分割
- OCR 文字区域自动检测
- 组件与 component contract 自动语义匹配

> 注：色键边界/孔洞泛洪抠图、1–3px 反混合去溢色（`matte_extract.py`）以及基于纯净背景差分与中心线扫描的 1px 测量（`measure_layers.py`）均已内置实现，不再属于未实现路线图。

## Image repair

- 非 AI 生成式的纯算法去文字与纹理修复
- 阴影独立分层与可配置重投影
- 重度粘连/遮挡像素的确定性几何恢复

## NinePatch

- 从像素自动识别 corner、border、center
- 自动推荐并预览 9-slice margins
- 多尺寸拉伸回归测试

## Native engine integrations

- Godot `.tres`、`.tscn` 与 Theme 插件
- Unity SpriteAtlas、`.meta` 与 Editor importer
- Cocos plist、meta 与项目导入器

## Dataset

- YOLO bounding-box 导出
- SAM2 mask 数据集
- 标注审核和模型版本追踪

这些能力在实现、测试和示例验证完成前，只作为路线图存在。
