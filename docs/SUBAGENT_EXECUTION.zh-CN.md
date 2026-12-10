# Subagent 执行与证据检查

总控工作流默认把每批执行（直接拆图层、抠图、1px 测量、1:1 拼接验收与校验）委派给 subagent（用户明确不要时除外）。本指引约束任务边界、批量稳定性、证据留痕与验收分工，确保子代理能够端到端自主跑通 6 步 SOP，同时不将“文件存在”混同于“视觉验收通过”。

## 委派前固定执行范围

父会话只需传递本轮任务参数，不手工编写组件清单、坐标或生图提示词：

- 本轮输入（页面 ID 与可读原图/参考图路径，或已有项目目录）
- 项目 ID 与允许写入目录（`specs/<project-id>/`）
- 期望产物范围（默认做到待最终验收：高清 `layers/`、1:1 `layers_1to1/`、`layout.json`、三重可视化验收产物含离线 `rebuilt_preview.html` 并排/叠加/卷帘实时散图拼装对比；多页项目含 `contracts/asset-library.json`、多页 v3 `layout.json` 与 `verification/all_pages_overview.html`；以及 `tasks.md`）
- 当前已确认的用户决定/特殊限制，以及指定的执行模型/思考档位（执行模型与生图服务模型分开记录）

阶段顺序、6 步直接拆图层 SOP、停顿点与脚本调用均由子代理自行读取[总控工作流](../skills/game-ui-workflow/SKILL.md)及[直接拆图层 SOP](../skills/game-ui-component-breakdown/references/direct-layer-splitting.md)执行。

## 最简委派文本

```text
读取 <仓库路径>/SKILL.md，按总控及直接拆图层 SOP 执行。
任务：将我明确指定用于拆解/还原的下列页面直接拆分为纯净背景与独立透明图层，并完成 1:1 还原拼接与三重可视化验收。
输入：<页面 ID 与实际可读的原图路径；已有项目则提供项目路径>。
项目/允许写入范围：<project-id 与项目目录>。
交付：layers/（高清）、layers_1to1/（pad=0 1:1 实寸）、layout.json、verification/（comparison_side_by_side.png、zoom_verify_*.png、离线 rebuilt_preview.html 支持并排/叠加/卷帘实时散图拼装对比、verification_report.json；多页项目另建 contracts/asset-library.json、多页 v3 layout.json 与 verification/all_pages_overview.html），并汇总可点击 HTML 预览路径，做到待最终验收。
已确认事项与特殊限制：<用户原话或已有记录位置；无额外限制则省略>。
```

- **单页或多页直通**：入口 A（已确认原图）无需在中途为手工网页框选（`sprite_review_server.py`）或 Patchy 停顿；子代理从 Step 1 连续执行至 Step 6，完成程序核验与看图检查后，将完整验收包交回父会话等待用户的**一次交付验收**。
- **多页共享复用与总览台**：子代理按组件拆解技能自行识别跨页共用底板/图标，在来源页拆分一次存入公共目录并用 `scripts/asset_library.py build --from-shared-dir ... [--shared-manifest ...] --output contracts/asset-library.json` 建库，其余页面跳过重复生图、仅做 1px 测量与 `shared_ref` 引用；全部页面完成后汇总多页 v3 `layout.json` 并运行 `scripts/rebuild_and_verify.py --build-overview ... --out-html verification/all_pages_overview.html --project ... --shared-library contracts/asset-library.json`，向父会话一并返回可点击 HTML 预览路径。
- **纯流程验证留痕**：若父会话额外提供了逐组件坐标、提示词或手工修图建议，须在 `tasks.md` 留痕并标为“有父代理补充指导”，不能称为纯流程验证。

## 批量生图稳定性与中断恢复

1. **内置高保真生图工具优先 + 自动分片并发**：子代理拆图层默认直接调用 **Agent 自身内置的高保真图生图/拆图层工具**（如内置 `image-generator` / Nano Banana），按 [direct-layer-splitting.md](../skills/game-ui-component-breakdown/references/direct-layer-splitting.md) 自动执行画幅比例映射、色键避冲突与 `Tier 1 -> Tier 2` 失败升级，提示词严禁自编美术修饰词。多页/大批量（待拆元素 `>12` 件）时，主代理自动按写入互斥拆为 **2–3 个并行 `self` 子代理**（如“背景+通用底板 / 公共图标与控件 / 页面专属元素”），每组内部按 **3–4 张/波** 受控并发；无 `image-generator` 权限时必须委派给具备该权限的 `self` 子代理，严禁静默降级到外部重绘模型。
2. **高保真色键兜底 + 拼前棋盘格 QA 门禁**：内置高保真 `image-generator` 仅返回不透明 `.jpg`/`.png` 时，启用 `#FF00FF` / `#00FF00` / `#00FFFF` 非冲突色键，经 `scripts/matte_extract.py`（默认 `--pad 0`，浅色控件必要时提档 `--tolerance 80–100 --unmix-radius 3 --despill-strength 1.0`）抠图，并如实记录 `matte_mode: chroma-key`。在运行 `rebuild_and_verify.py` 拼装前，必须将全部 PNG 合成深色棋盘格总览图目视检查与脚本审计通过后再进入拼装。
3. **中断后优先恢复原会话**：记录子代理会话 ID、执行模型、输出目录与最后完成阶段。超时或中断后先查磁盘产物、`tasks.md` 与在途请求；工具支持时优先恢复原会话从首个未完成项续跑，不重复生成已完成图层，不静默换模型重跑。

## `tasks.md` 更新与读回

- 阶段开始前读取 `tasks.md`；每完成一批（拆图层、抠图、测量、拼接验收、校验）写回真实产物路径、SHA-256、命令与结论，再读回核对。
- 不得用无命中检查的盲替换，不得在收尾时伪造前序阶段证据；失败项保留未勾选状态并记录原因与下一步。

## 程序核验与视觉看图必须分开报告

子代理交回父会话的结果必须明确拆分为两栏，严禁把程序退出码 0 等同于视觉通过：

| 核验维度 | 核查内容 | 典型工具/产物 |
| --- | --- | --- |
| **程序核验（Programmatic）** | 文件齐全、PNG 真实尺寸与 Alpha、`pad=0` 紧贴边界、1px 测量与对称性校验、`layout.json` 合法、离线 `rebuilt_preview.html`（及多页 `contracts/asset-library.json` + `all_pages_overview.html`）生成无报错、`verification_report.json` 哈希、`validate_project.py --strict` | `matte_extract.py`、`measure_layers.py`、`asset_library.py`、`rebuild_and_verify.py`（含 `--build-overview`）、`validate_project.py` |
| **视觉检查（Visual）** | 整体构图与色差、小元件 ±2px 精度、并排/叠加（50% 无重影）/卷帘实时散图拼装对齐、边缘无品红/黑边色溢、封闭孔洞干净、底板无残留文字、`zIndex` 遮挡正确、多页公共散图池跨页跳转正常 | 实际查看 `comparison_side_by_side.png`、`zoom_verify_*.png` 与离线 `rebuilt_preview.html` / `all_pages_overview.html`（交回父会话时附可点击 HTML 链接） |

- 停顿点交回父会话由用户决定；父会话若仅作自动化试跑代答，须在 `approvals.yaml` 标记 `source: test`，对应交付包保持 `approved: false`。
- 程序校验可验证哈希、结构、尺寸与存在性，不能替代真实看图或用户批准；所有限制与已知偏差须如实写入 `tasks.md`。
