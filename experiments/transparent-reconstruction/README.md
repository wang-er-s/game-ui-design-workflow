# 透明组件与 HTML 重组实验

本实验区分两件事：固定画面像素还原，以及能独立换底、开关的透明组件。抠图对照可以零差异拼回原页，但仍可能保留边缘污染和底板残影；它不作为干净素材交付。

## 当前可查看结果

本机结果目录：`/Users/wang/Desktop/UIGen/transparent-reconstruction-runs/redraw-02/`。

- [打开离线 HTML](../../../transparent-reconstruction-runs/redraw-02/index.html)：49 个独立组件、原图并排、抠图对照、叠加、差异、五种底色、组件开关、搜索、预览与单个 PNG 保存。
- [完整并排图](../../../transparent-reconstruction-runs/redraw-02/review/comparison.png)：左边原图，右边由透明组件和背景重新合成。
- [深色／白色／粉色检查一](../../../transparent-reconstruction-runs/redraw-02/review/edge-review-1.png)、[检查二](../../../transparent-reconstruction-runs/redraw-02/review/edge-review-2.png)。
- `assets/*.png` 是实际组件文件；`manifest.json` 保存层序、像素坐标、尺寸、主体范围、Alpha 与哈希。

49 个前景层包括 14 个程序重绘底板、19 个重新渲染文字层和 16 个图像层。图像层来自本轮的 11 张透明生成原图，金币与加号等按不同落点复用。三张道具卡共 27 个可单独开关的部件，包含火箭、靶心、钱袋、增益小图标、等级、数值、购买底板和价格。

树、岛、海面和桥等场景装饰仍在一张背景中；没有宣称逐片分离全部场景细节。前景未使用原截图裁片充当最终组件。背景在许可区修补，许可区外保留原图像素。

## 方法

1. 冻结原图、组件 ID、布局和来源哈希。参考裁剪框只提供上下文，不决定最终显示尺寸。
2. 图标、角色和 Logo 参考原图生成真实 RGBA，保存 API 返回原字节。每个小图单独生成，避免在素材板里相互粘连或缩得过小。
3. 圆角卡片、按钮等规则底板用程序重绘；文字用字体重新渲染，避免把原卡片内容或底色带入新资产。
4. 分开记录可见主体范围与效果范围。按主体等比缩放并对齐主体中心，保留透明边距、抗锯齿及阴影；缩放时使用预乘 Alpha，避免透明像素颜色造成缩放色边。
5. 背景先补缺口，再用 Poisson 融合处理修补区边界；当前原图最外一像素是场景背景，予以保护作为边界条件。
6. 根据清单层序与坐标实际合成。HTML 使用独立 PNG 逐层绘制，原整页只用于参照与明确标注的叠加模式。
7. 同时检查整体差异和独立素材换底。低整页误差不能替代透明边缘、缺件、空底板、字体与主体比例检查。

## 已验证结果与限制

- 49 个资产全部有真实 Alpha，PNG 尺寸、位置和哈希与清单一致。
- 16 个图像层的可见主体中心误差最大 0.5 px；等比保形，因此个别图形的宽高不会同时与原形完全相等。
- 独立按清单重新合成与 `reconstructed.png` 像素一致。
- 浏览器 Canvas 与 Pillow 合成的最大通道差为 1，平均差约 0.0327/255，属于合成舍入差异。
- 原图与重绘重组的 RGB 平均绝对差为 **12.4526/255，即 4.8834%**。这不是视觉相似度；不能写成“95.12% 还原”。全图平均数还包含未修改的背景，不能替代组件局部评审。
- 背景许可区外变化为 0。关闭所有前景再切纯色背景时，画布确实不再含任何前景。
- 浏览器验证覆盖 49 层加载、内部图标独立显示、27 个道具卡部件、检索、换底预览、PNG 下载哈希、键盘关闭、叠加、差异、200% 放大和 390 px 布局。记录见 `review/browser-review.json`。
- 全仓库 125 项单元测试通过，其中透明实验相关 13 项。日志见 `review/full-test-log.txt`。

**未达到逐像素一致。** 中文字形与原图差异明显，角色姿态、Logo、部分图标角度、高光、阴影和底板质感也有差异。深浅与粉底检查未见原截图的矩形底色，但模型本身仍可能产生局部细节瑕疵。单独显示背景时，天空局部仍可见轻微矩形修补接缝，尚非无痕修补成品。文字是透明位图，尚未改成引擎原生文本。只按用户要求验证 HTML，没有进行原生游戏引擎导入、动态图集、九宫格或多分辨率渲染验证。

正式追求一致时，优先取得原分层资产和原字体。新项目则先批准组件，再由这些组件生成最终页面，避免反向从合成截图恢复丢失的分层信息。

## 当轮异常与处理记录

`redraw-02` 使用独立虚拟环境与空输出目录，12 个生成请求全部以当前原图派生参考为输入，没有使用前轮生成图作参考。

- Logo 请求 1536×1024，接口实际返回 1536×528，生成工具因此退出 1。原始 PNG 有真实 Alpha，内容完整；经本次 agent 视觉复核，按实际主体范围接受，未伪造请求尺寸、未改写原始返回。`generation-report.json` 保留退出码，具体复核见 `review/native-generation-review.json`。
- 第一次组装在写入资产前因修补蒙版触及底边而停止。检查原图底边确为场景后，修正为保护外侧一像素，再首次完成组装。旧代码保留为 `code/assemble_redraw-before-border-fix.py`。
- 浏览器检查时修正了背景来源说明，并让“只看道具卡”滚到道具所在区域；没有更换素材。旧模板保留为 `code/viewer-before-usability-fix.html`。

这是一轮使用全新生成素材完成并审查的结果，不声称最终冻结代码已经完成第二次独立复现，也不把失败退出码当成自动通过。

## 从原图重新执行

在仓库根目录分步执行。使用本机 Python、全新虚拟环境和全新输出目录；先安装锁定依赖。当前字体路径为 macOS 的 STHeiti Medium 与 Arial Rounded Bold，生成入口使用本机 `chatgpt-image-gen` 技能配置。其他机器需要显式替换这些环境依赖，不能静默换字体后宣称结果相同。

```bash
UI_ENV=$(mktemp -d /tmp/transparent-ui-env-XXXXXX)
UI_PARENT=$(mktemp -d /tmp/transparent-ui-run-XXXXXX)
UI_RUN="$UI_PARENT/run"
python3 -m venv "$UI_ENV"
"$UI_ENV/bin/python" -m pip install -r experiments/transparent-reconstruction/requirements.lock
"$UI_ENV/bin/python" -m unittest discover -s tests
```

生成新原始素材，会调用图像生成 API：

```bash
"$UI_ENV/bin/python" experiments/transparent-reconstruction/regenerate.py \
  specs/bridge-tails-island-hop/assets/pages/home-concept-b-v1.png "$UI_RUN"
```

先检查退出码、`generation-report.json`、`logs/` 和 `raw/`。任何非零退出码均须查明原因；只有实际尺寸不符但内容完整、Alpha 合格的情况，才可记录视觉复核后按实际几何继续。尺寸异常不能通过覆盖原文件、补白、拉伸或把失败标记改成成功来掩盖。其他异常保留原证据，另开实验目录。

生成抠图对照，再组装重绘组件：

```bash
"$UI_ENV/bin/python" experiments/transparent-reconstruction/build.py \
  "$UI_RUN/source.png" "$UI_RUN/baseline" --scope full
"$UI_ENV/bin/python" experiments/transparent-reconstruction/assemble_redraw.py "$UI_RUN"
open "$UI_RUN/index.html"
```

`prepare` 拒绝已有输出目录，生成器拒绝覆盖已有原始图，组装器拒绝覆盖已有 `manifest.json`。不要通过删除保护文件重复覆盖结果。

## 文件职责

- `regenerate.py`：从冻结原图准备参考、请求与代码快照，生成并保留原始 API 图像。
- `build.py`：抠图对照与原像素往返，不是干净透明资产的验收结论。
- `assemble_redraw.py`：新底板、文字、透明图像校准、背景融合、PNG 清单和对比图。
- `viewer.html`：单文件离线查看与真实 Canvas 逐层重组。
- `../../tests/test_transparent_reconstruction.py`、`../../tests/test_transparent_redraw.py`：抠图基线、主体定位、透明通道、裁断拒绝、背景保护与原图来源检查。
