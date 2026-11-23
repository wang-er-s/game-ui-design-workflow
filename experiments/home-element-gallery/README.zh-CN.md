# 主页元素库

把原始 `1080×1920` 主页细拆成 **82 个可浏览裁片、19 个图标、9 个区域分组**。每张道具卡有 10 个条目，覆盖卡片整体、标题、主图标、等级、增益整体与内部图标/数值、购买按钮与内部金币/价格。

交付预览：[`../../../home-element-gallery-runs/run-03/index.html`](../../../home-element-gallery-runs/run-03/index.html)。直接用浏览器打开即可，无服务器、网络请求或前端依赖。

## 能做什么

- 按区域、类型与关键词组合筛选；可单独查看全部 19 个图标。
- 点击元素查看 PNG、原尺寸、坐标，以及原图上的位置框。
- 适应预览区域 / 原尺寸 1:1 切换，单张 PNG 与完整 JSON 清单下载。
- 支持键盘操作、Esc 关闭弹窗与焦点恢复，提供窄屏布局。

**这些是原图矩形裁片，保留底色，未重新生图、去背景或缩放。** 相同金币在不同位置分别列出；组合与内部条目有意重叠。角色细节与场景装饰可能带遮挡，并非可自由移动的透明素材。场景按可辨识的对象分组，没有逐一列出每片树叶、每条波纹。

## 重建

每轮使用空输出目录和全新虚拟环境，只读原始整页；已有输出禁止覆盖。之前的裁片或生成图不参与下一轮输入。

在仓库根目录运行：

```bash
ENV=$(mktemp -d /tmp/home-element-gallery-venv.XXXXXX)
python3 -m venv "$ENV"
"$ENV/bin/python" -m pip install -r experiments/reconstruction-fidelity/requirements.lock
"$ENV/bin/python" experiments/home-element-gallery/build.py \
  specs/bridge-tails-island-hop/assets/pages/home-concept-b-v1.png \
  ../home-element-gallery-runs/run-new
"$ENV/bin/python" -m unittest discover -s tests
```

`catalog.json` 固定源图哈希，逐项记录 `id/name/group/kind/bbox`。坐标格式为 `[x, y, width, height]`，单位为原图像素。修改标注或网页后，请生成到另一个新目录。

## 输出与证据

| 文件 | 内容 |
| --- | --- |
| `index.html` | 内嵌清单的离线网页 |
| `source.png` | 与源文件字节相同的原图 |
| `items/*.png` | 82 张原像素裁片 |
| `manifest.json` | 分组、坐标、尺寸、说明与裁片哈希 |
| `code/` | 冻结的标注、构建脚本与网页模板 |
| `review.json` | 源图未改、裁片像素相同的程序检查 |
| `review/` | 单独保存的浏览器截图与审查记录 |

程序报告保留 `browser_review: pending`，浏览器审查结果另存于 `review/browser-review.json`，不回改生成证据。

测试检查所有裁片与原图逐像素相同、82项清单完整性、道具内部元素、越界坐标/危险文件名/错误源图拒绝、已有目录保护、离线页面内嵌清单，以及空目录重建字节一致。
