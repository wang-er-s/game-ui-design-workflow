# 多页面透明组件重组实验

本实验验证三张原图中的图形组件重生、主体尺寸校准和 HTML 重组。普通文字不交给生图，也不导出文字 PNG；文字只保留为排版数据，预览默认关闭。文字区域及其边缘留白不参与图形误差计算。

## 已完成的三页

| 页面 | 原图 | 图形层 | 排除文字区 | 图形区域 RGB MAE / 255 |
| --- | --- | ---: | ---: | ---: |
| 无尽模式 | `gameplay-endless-refinement-v1.png` | 10 | 4 | 6.0907% |
| 局内设置 | `settings-gameplay-refinement-v2.png` | 21 | 9 | 7.9111% |
| 失败结算 | `result-failure-refinement-v1.png` | 14 | 7 | 5.5271% |

原图均来自 `specs/bridge-tails-island-hop/assets/pages/`。冻结输入和结果保存在仓库外的 `../reconstruction-fresh-runs/multi-page-01/`，入口为该目录的 `index.html`。独立齿轮重试位于相邻的 `multi-page-gear-retry-01/`。

合计 45 个真实 RGBA 图形层：22 个当轮生成并校准的图像、21 个程序绘制的规则底板、2 个进度填充。另有 3 张修补背景、20 处文字排版数据，文字 PNG 数量为 0。设置页场景角色仍属于背景；这里只拆出设置弹窗、HUD 和控件，不声称重建了全部场景对象的原始层级。

## 采用的方法

1. 在 `screens.json` 中分别标注参考裁剪框、可见主体框、文字框和背景移除区域。参考框允许上下文，不决定最终主体尺寸。
2. 从冻结原图准备参考。角色、图标、复杂边框要求生成真实透明 PNG；排除文字和邻近组件。
3. 按生成图的高 Alpha 主体等比缩放，将主体中心对齐原图主体中心。保留原生 Alpha 和合理效果，不按返回画布定位，也不拉伸角色。
4. 规则底板和进度条由程序固定主体尺寸；内部图标、底板、文字分别组织。
5. 修补原图中被独立移除的区域，区域外像素保持原样。不将原截图前景贴回充当新透明素材。
6. HTML 从空背景和独立 PNG 实时组合，支持逐层开关、单独显示、换底和 PNG 下载。文字可单独开启，仅验证排版，不验证原字体还原。

## 指标与检查

`graphics_mae_percent` 是组件主体矩形各外扩 14 px 后的区域并集，扣除文字矩形各外扩 10 px 后，RGB 平均绝对差除以 255。它不是感知相似度，不能解释成“还原度 92%”，也不能与此前使用整页或包含文字的指标直接比较。文字框是矩形排除区，并非逐字抠出的墨迹蒙版。

- 45 个 PNG 的 Alpha 范围均为 0–255；22 个生成图的边缘和孔洞已在深色、粉色底上查看。
- 按当前人工主体框与 Alpha 阈值测量，45 层主体中心偏差均不超过 0.5 px。23 个程序图形主体尺寸误差为 0。
- 22 个等比缩放图像仍有轮廓比例差异；最大单边相对尺寸偏差为 6.35%（设置页音符宽度少 8 px）。设置面板高度少 31 px，约 4.12%。这类差异不能用中心已对齐掩盖，也不通过强行拉伸消除。
- 三页浏览器 Canvas 与独立 Pillow 重组的最大颜色通道差均为 1/255，属于合成舍入。关闭全部组件后，浏览器画面与空背景逐像素一致。
- 浏览器实测覆盖三页切换、文字开关、文字排除标记、全部隐藏、单层显示、四种换底、组件 PNG 下载。下载内容与 manifest 哈希一致；375 px 宽视口无横向溢出。
- 在记录的实验虚拟环境中通过全部 131 项单元测试。系统 Python 缺少 OpenCV，不能代替该环境运行图像相关测试。

机器装配报告保留生成时的 `visual_review: pending`；后续视觉检查、渲染核验和交互证据单独保存在 `review/`。实验资产未标记为用户批准素材。

## 生成失败与追溯

初始 25 个 API 请求中，24 个通过，`failure/gear` 返回不透明图片。失败原图及记录保持不变；在独立新环境中，仅从同一原始截图重新准备参考并重试该齿轮。替代结果具有原生 Alpha，外缘与中心孔透明。

`review/accepted-generation-exceptions.json` 关联失败输出哈希、重试目录和替代输出哈希。组装检查成功重试记录、替代文件哈希、原图来源哈希及 Alpha；未复核失败会阻止组装。没有覆写旧失败文件，也没有将不透明图静默降级为手工蒙版。

`code/` 保留生成阶段快照；`code-assembly-v1/` 保留加入受控重试替代逻辑后的组装快照，哈希分别记录在 `environment.json` 与 `assembly-environment.json`。

## 从零运行

在仓库根目录执行。需要本机已有 `chatgpt-image-gen` 的可用配置；生成会实际调用图片 API。每轮使用新的环境和输出目录。

```sh
UIGEN_EXPERIMENT="$(mktemp -d "${TMPDIR:-/tmp}/uigen-multipage.XXXXXX")"
python3 -m venv "$UIGEN_EXPERIMENT/.venv"
UIGEN_PYTHON="$UIGEN_EXPERIMENT/.venv/bin/python"
UIGEN_RUN="$UIGEN_EXPERIMENT/run"

"$UIGEN_PYTHON" -m pip install -r experiments/transparent-reconstruction/requirements.lock
"$UIGEN_PYTHON" experiments/multi-page-transparent/run.py prepare "$UIGEN_RUN"
"$UIGEN_PYTHON" "$UIGEN_RUN/code/multi-page-transparent/run.py" generate "$UIGEN_RUN"
"$UIGEN_PYTHON" "$UIGEN_RUN/code/multi-page-transparent/run.py" assemble "$UIGEN_RUN"
```

直接在浏览器打开 `$UIGEN_RUN/index.html`；资源内嵌，不需要服务端。生成或 Alpha 校验失败时停止组装、保留证据；重试另建目录，不在原输出上反复覆盖。

检查代码：

```sh
"$UIGEN_PYTHON" -m unittest discover -s tests -q
python3 scripts/validate_skills.py
git diff --check
```

## 证据入口

以下路径相对于已完成的 `multi-page-01/`：

- `index.html`：三页交互对比。
- `pages/<page>/manifest.json`：层、坐标、主体框、尺寸、Alpha、变换与哈希。
- `pages/<page>/review/comparison.jpg`：原图与无文字重组图。
- `pages/<page>/review/text-exclusion-mask.png`：图形指标排除区域。
- `review/browser-functional-checks.json`：真实浏览器交互检查。
- `review/render-verification.json`：浏览器与独立渲染逐像素核验。
- `review/body-registration.json`：逐组件尺寸和中心偏差。
- `review/native-alpha-contact.jpg`：22 个生成图在深色与粉色底上的检查。
- `review/visual-review.json`：视觉观察与未消除的差异。

## 适用边界

本轮解决了参考留白参与缩放、文字污染图形指标、图标与底板粘连等流程问题，但不是逐像素复刻。程序底板的高光、厚度、渐变与原图不同，生成角色、面板、图标也有轮廓细节差异；背景局部修补可能留下轻微色调接缝。

普通文字交给 HTML 或引擎排版；固定 Logo、艺术字只有在组件契约明确要求时才作为图形素材单独审查。本轮失败标题整体排除，未重建其立体字体。未验证原生游戏引擎导入、动画或字体授权；按本次范围完成 HTML 重组验证。
