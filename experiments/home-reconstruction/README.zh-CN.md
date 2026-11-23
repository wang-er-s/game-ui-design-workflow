# 主页整页还原

针对 `specs/bridge-tails-island-hop/assets/pages/home-concept-b-v1.png` 的 1080 × 1920 主页，导出可开关图层的本地预览、完整 PNG、12 组前景素材和坐标清单。

## 还原方式

1. 从原始截图提取 12 组前景，保持原像素、文字、尺寸和页面坐标。覆盖原标注的全部 23 个前景区域，并补入原标注漏掉的底部 Banner。
2. 在新的运行目录中，从同一原始截图准备上下两张输入和掩膜，各进行一次新生成，补全被 UI 和角色遮挡的背景。生成输入不含以往运行的生成素材。
3. 将生成图映射回原始坐标。直接采集原尺寸边界像素，避免缩图混入前景颜色；再用既有边界匹配方法计算低分辨率颜色修正，保留生成图的内部细节，并设置窄边缘过渡。掩膜外仍使用原始像素。
4. 将原像素前景按原坐标组合到补全背景上。默认预览实际渲染 1 张背景和 12 组前景；`source.png` 仅用于原图对照。
5. 分别审查完整画面、隐藏组件后的背景和浏览器行为。完整画面要求差异像素为 0；背景要求保护区变化为 0，同时检查接缝、残影和场景连续性。

这是固定位置的栅格界面还原。卡片内的标题、图标、等级和价格作为一组保留；文字不是动态文本，边缘仍可能带有原场景颜色。完整画面 0 差异不代表任意移动图层、更换背景或重新绘制前景后仍然一致。

## 从零运行

在仓库根目录执行。`RUN` 必须指定一个从未使用过的路径；示例使用 `run-04`，已存在时换新编号。需要本机可用的图片生成配置；生成会调用配置中的外部图片服务。

```bash
ROOT="$PWD"
BOOT="$(mktemp -d -t home-reconstruction-bootstrap)"
RUN="$(dirname "$ROOT")/reconstruction-home-runs/run-04"

python3 -m venv "$BOOT"
"$BOOT/bin/python" -m pip install -r experiments/reconstruction-fidelity/requirements.lock
"$BOOT/bin/python" experiments/home-reconstruction/run.py prepare \
  specs/bridge-tails-island-hop/assets/pages/home-concept-b-v1.png \
  "$RUN" --image-cli "$HOME/.agents/skills/chatgpt-image-gen/scripts/image_gen.py"

python3 -m venv "$RUN/.venv"
"$RUN/.venv/bin/python" -m pip install -r "$RUN/code/requirements.lock"
"$RUN/.venv/bin/python" "$RUN/code/run.py" generate "$RUN" \
  --config "$HOME/.agents/skills/chatgpt-image-gen/config.json"
"$RUN/.venv/bin/python" "$RUN/code/run.py" assemble "$RUN"
open "$RUN/index.html"
```

`prepare` 冻结源图、标注、掩膜、提示词、脚本、图片 CLI 和依赖锁。后续必须使用该目录的脚本和独立 `.venv`；输入哈希、Python 或依赖版本变化会拒绝继续。现有运行目录、原始生成目录和已组装素材不允许覆盖。生成没有自动重试；失败保留证据，修改方法后另建全新运行。

图片服务没有固定 seed。可复现的是输入、代码、参数、环境和几何约束，而不是两次服务响应完全相同。`generation.json` 保存实际请求、模型、原始输出哈希与耗时，不复制 API 密钥。

## 输出

| 文件 | 用途 |
| --- | --- |
| `index.html` | 可直接本地打开的预览；切换原图、分层画面和背景，逐组开关 |
| `reconstructed.png` | 1080 × 1920 完整还原 |
| `assets/background.png` | 本轮生成并按保护区合成的背景 |
| `assets/*.png` | 12 组原像素前景 |
| `layout.json` | 画布大小、图层路径、原始坐标、来源标注和文件哈希 |
| `review/side-by-side.png` | 原图与完整还原并排比较 |
| `review/difference-x4.png` | 放大四倍的差异图 |
| `review/report.json` | 完整画面的程序检查 |
| `background-review.json` | 背景与保护区的程序检查 |
| `visual-review.json` | 人工视觉结论，审查后另存；不会自动假定通过 |
| `manifest.json`、`generation.json`、`code/`、`raw/` | 输入、版本、请求和原始证据 |

自动组装生成的 `summary.json` 和程序审查报告保留 `pending-visual-review`。最终放行结论以另存的 `visual-review.json` 为准；不回写或覆盖原始证据。

## 检查

```bash
"$BOOT/bin/python" -m unittest discover -s tests
```

测试覆盖标注范围、二值掩膜、整页源像素恢复、输入不可变、路径越界、重复组装拒绝、边界颜色匹配和生成细节保留。浏览器还需检查全部图层、原图切换、单组开关、键盘操作和窄屏布局。

## 本次交付与审查结论

交付目录：`../../../reconstruction-home-runs/run-03/`。
可直接打开 [分层预览](../../../reconstruction-home-runs/run-03/index.html)、[整页 PNG](../../../reconstruction-home-runs/run-03/reconstructed.png) 和 [视觉审查记录](../../../reconstruction-home-runs/run-03/visual-review.json)。

- 12 组前景加 1 张背景，完整导出与原图差异为 **0 像素**；背景保护区变化也为 **0 像素**。
- 浏览器验证了 12 个独立图层开关、全部显示/隐藏、原图与背景模式、键盘焦点和 390px 窄屏布局，共 9 项检查通过。
- 仓库 **105 项测试通过**。另外在空目录重新执行准备步骤，26 个冻结文件的哈希全部一致。
- 三轮均使用新目录和独立虚拟环境，共调用 6 次新生成。前两轮失败素材与审查证据保留，没有以旧生成图作为下一轮输入。
- 第三轮消除了大块色差及浅色卡片残影；隐藏前景时，底图仍有细微标题边缘和下方卡片轮廓。

**放行范围：固定原位的完整界面与图层检查预览。** 底图尚未作为完全干净的独立背景放行；图层也没有作为可自由移动、更换场景的通用素材放行。程序的零像素差异结论只针对原尺寸完整 PNG，不等于浏览器缩放后的像素逐一相同。
