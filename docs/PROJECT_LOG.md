# 项目日志 · Group 9 · Reliable Text-to-Revit for Modular Housing

> 这份日志记录**做到哪了、发现了什么、接下来谁做什么**。
> **总览表固定放在最上面并随时更新；新条目加在总览表下面**（最新的在前）。
> 设计见 [framework_design.md](framework_design.md)，数据格式见 [data_spec.md](data_spec.md)，文献笔记见 [reference_notes.md](reference_notes.md)。

---

## 总览（截至 2026-11-19）

| Proposal 部分 | 内容 | 状态 |
|---|---|---|
| Part 1 数据集 | 屋宇署 MiC 图纸爬取、切图 | ✅（CHIU） |
| | 导入 Text2MBL 金标准（396 条） | ✅ `datasets/text2mbl/` |
| | 需求图（结构化约束） | ✅ 从金标准程序自动推出（`framework/constraints/derive.py`） |
| | `pdf2json` → Text2MBL 转换 | ✅（Tianyu）`pipeline/text2mbl.py` |
| | 2025–26 新图纸测试集 | ✅（Tianyu）`datasets/mic/extracted/unseen.json`，39 个户型 × d1/d2 = 78 条，**全部带估算值**；和 Text2MBL 是否重叠待作者确认 |
| | 部分描述版本（d2） | ✅ 新图纸集有 d2；评测已能按"放宽"计分 |
| | Revit 执行验证 | ⬜ |
| Part 2 多 agent 框架 | DSL 解析器、依赖图、模拟器 | ✅ |
| | 约束检查器 | ✅ 14 种精确约束 + 3 种放宽约束 + 5 条良构性规则 |
| | Planner / Coder / Rewriter / Repairer、搜索、Gate、编排器、评测 | ✅ v1；**真实 LLM 还没跑** |
| | Revit 2025 端 | ⬜ |
| Part 3 实验 | 离线修复实验（不需要 LLM） | ✅ [结果](results/offline_repair.md) |
| | LLM 基线和消融 | ⬜ 代码已就绪，等 API |
| | PDF ↔ 3D 回投评测（Codex 试点） | 🟡 只验证了评测器本身；标注未经人工审核；暂不在主实验内 |
| 交付 | 11/24 进度汇报（5 页 slides / 2.5 分钟） | ⬜ |
| | 12/15 展示 · 12/16 报告 | ⬜ |

---

## 2026-11-19 · 评测接上新数据集；d2 按"放宽"计分（LIN + Claude）

- **依赖**：`pyproject.toml` 新增 `pipeline` 依赖组，并让 `dev` 组包含它。现在 `uv run --group dev pytest` 在干净环境里也能直接跑（之前会因为缺 Pillow 出现 2 个假失败）。**131 个测试全部通过。**
- **评测能跑任意数据集**：`python -m framework.eval --data datasets/mic/extracted --split unseen ...`。split 名写错时会列出可用的 split。
- **d2 按"放宽"计分**（`framework/constraints/relax.py`）：
  - d2 的描述仍然提到这些房间、门和洞口，只是没给尺寸和位置，所以被省略的约束不能直接删掉，而是换成放宽版：
    - 房间的精确位置和尺寸 → `room_in(房间, 宿主)`：房间存在，并且在指定的模块或户里
    - 门的精确位置 → `door_on(宿主, 墙)`：这面墙上有门
    - 洞口的精确位置和宽度 → `hole_on(模块, 墙)`：这面墙上有通道
  - 现在同时报两个成功率：`success`（按放宽计分，主指标）和 `success_full`（按完整金标准，参考用）。另外按 d1/d2 分开统计。
  - 在 Text2MBL 测试集和新图纸集上，完美 oracle 都是 100%，说明评测本身是对的。
- **修了一个评测 bug**：新图纸集里有 **3 组共 6 条 d2 的描述一字不差，但对应不同的户型**（细节省略后就分不出来了）。原来 oracle 按描述去查金标准，会查错。现在每条记录只把自己的金标准交给 oracle。Text2MBL 没有重复描述，所以之前的离线实验结果不受影响。
- **新图纸集上的离线实验**（注入 2 个错误，Planner 用放宽后的金标准）：不修复时成功率 11.5%，搜索修复后 67.9%，回退 0 次。
- **总览表移回最上面**，内容更新到当前状态。

---

## 2026-11-18 · PDF → 3D 回投评测试点（Codex）

- 新增 `datasets/mic/reprojection_pilot/`：从两份原始 PDF 整理 3 个设计、6 个视图，含平面/立面/剖面配对、固定毫米坐标、来源 SHA256、尺度校准、参考轮廓和可视化。标注是 **assistant_draft，尚未独立人工审核**。
- 新增 `framework/reprojection/`：三角网格正投影轮廓及真正的平面剖切；固定视图，不拟合候选的尺度或位置；按类别和有效区计算线长 precision/recall/F1、平均/P95距离。
- 新增 `scripts/prepare_reprojection_pilot.py` 和 `scripts/evaluate_reprojection.py`：可复现参考资料与 synthetic controls，支持外部三维网格或 Revit 导出二维线稿，生成独立 HTML 叠加报告。
- 控制实验 F1：标称尺寸代理网格 100.0%，高度 ×1.2 为 78.2%，宽度 ×1.1 为 65.4%，去窗为 66.7%，空模型 0%。**这是评测器验证，不是建模 agent 性能。**
- 范围：当前只评包络和窗口组外轮廓；混凝土立面水平轴翻转；钢结构剖面只评剖切面后方窗口的投影。内部墙、门、材料、完整三维结构及 Revit 可编辑性未覆盖。25 mm 是试点描线容差，待人工复核，不代表工程验收标准。
- 使用和数据协议见 [reprojection_evaluation.md](reprojection_evaluation.md)，结果见 [交互报告](results/reprojection_pilot/index.html)。已有 Text2MBL 评测和原始图纸未修改。

---

## 2026-11-18 · 用户允许估算；新数据已交付

- 最新要求改为“那就估算吧……需要完成”，覆盖下方较早的“不估算”约束。本次按这个要求补齐
  45 个住宅图样；没有额外调用视觉 API，也不要求用户提供 key。
- `datasets/mic/estimated_extractions/` 保存 7 份完成后的 audit，仍保留原图 hash、原始未补齐转写、
  每个对象的 printed/derived/estimated 标记与证据。按尺寸图比例估算缺项，不声称有经过实测的误差范围。
- **交付**：`datasets/mic/extracted/unseen.json`，MIC 内按相同程序去重后 **39 个布局 × d1/d2 = 78 条**；
  `all_views.json` 保留全部 45 个图样的 90 条记录；`unseen_by_mic/` 按 6 个住宅 MIC 分文件。
  办公专用 MIC022026 已审阅并排除；管理室、消防控制室、保安室、公共走廊不计作住宅。
- 只输出 Text2MBL 支持的 Module / Unit / Room / Utils 调用。门保留抽取中心，门宽按库规范化为
  810 mm；原宽仍在 extras。`coordinate` 全由现有模拟器产生。两条描述直接从程序生成，d2 记录省略约束。
- `Unit.direction` 用于排除阳台且保留物理模块尺寸；接缝保持原值。旋转图的通道同步换位；原图画成
  连续接口墙的视图保持封闭，不自动加洞来制造连通。未标厨房、门、四处不含走廊板的住宅进深均标估算。
- 保留了 **278 个已知模块坐标/尺寸值、7 个已知浴室矩形、2 个已知入户门**；45 份原始转写都未丢失。
- **验收**：106 项测试通过；主文件、全视图文件和六个 MIC 文件均 **0 errors / 0 warnings**。
  `validation_report.json` 保存验收及证据保留检查；`layout_review.html` 可以逐个看布局、原图链接、描述和代码。
- 无 API 重建：`python scripts/curate_mic.py --source-dir datasets/mic/estimated_extractions --allow-estimates`，
  然后 `python scripts/review_mic.py`。更完整说明见 [MiC README](../datasets/mic/README.md) 和 data_spec §7。
- 这些是**含明确估算标记的示意布局数据**，不是逐毫米实测还原。Revit 实际执行尚未验证；2025/2026
  文件名也不能单独证明与原 Text2MBL 源设计没有重叠。数据留作新项目评测，不混入训练；d2 的省略感知
  计分仍需评测组单独处理。上述差别已在数据与说明中写清。

---

## 2026-11-18 · 改用直接读图；用户确认“不估算”

- 用户明确：只用图上标注或尺寸链可推导的数据，其他留待补充。数据工作不以用户提供 API key 为前提；
  自动 `pdf2json` 调用才需要 key。本次直接查看本地 PDF 的 28 页预览并转写，无额外 API 调用。
- `datasets/mic/manual_extractions/` 保存 7 份来源 audit：原图 hash、页码、布局、可确认尺寸和证据；
  不知道的房间/门尺寸仍是 null，记录需要什么补充。没有使用像素比例估计。
- 图中共整理 45 个住宅平面视图（含重复类型/旋转，尚不等于 45 个独立户型）。其中 41 个视图的
  已知模块/部分房间可输出 d1/d2 草稿，共 82 条，存于 `extracted/drafts_known_geometry.json`。
  `extracted/needs_completion.json` 是逐户型缺项清单。**完整金标准仍为 0 条**；正式测试集未交付。
- 草稿只表达已知几何，完整未补齐源信息另保存在 `extras.full_source_geometry`；全部标记 partial。
  数据检查器现在拒绝 partial 记录和空数据集，避免“删掉未知对象/输出空文件也算 0 error”。
- `steel_MIC022026` 明确为办公用途，不混入住宅；`steel_MIC032026` 的管理室、消防控制室和保安室
  也排除。源图中的公共走廊、剖面和仅在标题提及的镜像版本不作为额外住宅。
- 有些原图的整体尺寸包含外挑走廊板，不能直接拿来当围合住宅模块进深；四个视图的模块高度因此
  保留待补充。多数厨房完整进深、门宽和沿墙位置未标，不能凭门扇弧线补出精确值。
- `steel_MIC012026` 两个入户门的 950 mm 门宽和起点可从底部尺寸链推导，已保存原值及证据。
- **验证**：94 项测试通过。82 条草稿程序均能解析/模拟，坐标一致，0 几何 warning；但按 partial
  标记明确拒绝作为金标准。`python scripts/curate_mic.py` 可无 API 重建全部结果，并核对源 PDF hash。
- 真实图纸还暴露出多模块接缝处的余量房间包围盒问题，转换器已修复，并有回归测试。
- 下一项外部输入是带完整房间边界、厨房尺寸和门定位/门窗表的详图；API 调用无法替代未标尺寸的证据。

---

## 2026-11-18 · 数据生成已接入 Text2MBL（转换完成，真实数据待抽取）

- 保留 `Layout` schema、抽取 prompt 和 `check_layout`。`pipeline/pdf2json.py` 的输出改为调用
  `pipeline/text2mbl.py`，只生成框架支持的 Text2MBL 指令。
- 转换器识别模块相邻关系、条带/角落/中心点房间；门按中心位置换算 offset，通道按宿主坐标换算。
  模块统一平移到首个模块的原点；小间隙保持原样。`coordinate` 由模拟器生成。
- 额外将原始抽取矩形、门中心、可支持通道的位置与执行结果比对；不能仅用“代码和 coordinate 一致”
  代替转换检查。810 mm 标准门放不下时，留待复核，不移动门来消除错误。原始门宽、窗和不支持的
  内墙通道保存在 extras。开放边界/余量房间支持 audit 中的人工 annotations，见 data_spec §6。
- 每个布局输出 `d1/d2` 两条描述、相同代码和坐标。描述由程序生成可核对的英文句子；d2 省略项用
  `extras.omitted` 记录对应金标准约束。来源含 MIC 分组、页码和布局号，保留在 `unseen` 候选测试集。
- 默认只选 2025–2026 的 7 份原始 PDF（28 页）；`.env` 可配置 API；增加
  `--from-extraction <audit.json/目录>`，可以离线重建，避免反复调用视觉模型。
- **验证**：91 项测试通过（原 30 项 + 61 项数据转换/离线重建测试）；合成转换样例经
  `scripts/check_dataset.py` 得到 0 errors / 0 warnings。原数据验证仍为 origin 394 条匹配 + 2 条
  已知坐标错误；positional 为 392 条匹配 + 4 条已知参数顺序错误。7 份原始 PDF 已全部生成预览。
- **尚未完成**：当前机器没有读图 API key，且网络无法解析 `api.openai.com`，所以没有运行真实视觉
  抽取，也没有交付可用于正式评测的新图纸数据。合成验证样例只在 `_local/`，没有混入数据集。
  实际查看的图纸中，部分房间/门没有完整尺寸，后续应补证据或列为待复核，不能当精确值猜填。
- 年份只是候选筛选条件，仍需作者提供 MIC 对照以确认不重叠；`drawing_review` 和真实 Revit
  验证也仍待完成。完整金标准评测目前不会自动排除 d2 的 omitted 要求，评测组需要区分。

---

---|---|
| Part 1 数据集 | 屋宇署 MiC 图纸爬取、切图 | ✅ 完成（CHIU） |
| | `pipeline/pdf2json.py` 视觉抽取 | 🟡 代码写好了但还没跑出数据；`make_record` 要按 [data_spec.md](data_spec.md) 改成输出 Text2MBL 调用 |
| | 导入 Text2MBL 金标准（396 条） | ✅ `datasets/text2mbl/` |
| | 需求图（结构化约束） | ✅ 能从金标准程序自动推出（`framework/constraints/derive.py`） |
| | 部分描述版本、Revit 执行验证 | ⬜ |
| | 2025–26 新图纸测试集（无泄漏） | ⬜（CHIU，按 data_spec.md） |
| Part 2 多 agent 框架 | DSL 解析器、依赖图、模拟器 | ✅ 已在金标准上验证 |
| | 约束检查器（Verifier） | ✅ 14 种约束 + 5 条良构性规则 |
| | Planner / Coder / Rewriter / Repairer、搜索、Gate、编排器、评测 | ✅ v1 已完成，离线跑通；**真实 LLM 还没跑（缺 API key）** |
| | Revit 2025 端（移植 C# 库 + 解释器 + HTTP 桥） | ⬜ |
| Part 3 实验 | 离线修复实验（注入错误，不需要 LLM） | ✅ [结果](results/offline_repair.md) |
| | LLM 基线和消融（one-shot / 单 agent / 不受限修复 / 我们的方法） | ⬜ 代码已就绪，等 API key |
| 交付 | 11/24 进度汇报（5 页 slides / 2.5 分钟） | ⬜ |
| | 12/15 展示 · 12/16 报告 | ⬜ |

---

## 2026-11-11 · 多 agent 框架 v1 + 约束检查器（LIN + Claude）

### 架构：一个状态、一个循环、方法即配置
```
plan → code → [ search → repair → gate ] × 3 轮
```
- **`Candidate`**（`framework/core.py`）：所有 agent 读写的唯一状态，包括程序、解析结果、快照和检查报告。只能通过 `evaluate()` 生成，所以每个候选程序都用同一把尺子评判。
- **4 个 agent**（`framework/agents/agents.py`），每个只负责一件事：
  - `Planner`：描述 → 需求图（JSON）
  - `Coder`：描述 → 整段程序
  - `Rewriter`：根据反馈重写整段程序（单 agent 基线用）
  - `Repairer`：按行号打补丁（`L3: …` 替换、`L7: DELETE` 删除、`L7+: …` 插入），只读行不能改
- **修复的三个机制**都在 `framework/repair.py` 里，各是一个函数：
  - `scope`：失败约束 → 生成相关实体的语句，再加上它们直接依附的语句（往上一层）
  - `search`：不调用 LLM 的第一级搜索，用封闭的编辑词表（枚举值、描述里出现过的数字、同类型的其他变量、长宽互换）
  - `gate`：三种模式
    - `strict`（我们的方法）：原来通过的一条都不能坏，失败数必须下降
    - `total`（PSDL 风格）：失败总数下降就接受，允许拿一条换一条
    - `none`（Text2BIM 风格）：任何修改都接受
- **所有方法都是 `Strategy` 配置**（`framework/orchestrator.py`），基线和消融不用另写代码：
  - `one_shot`、`single_agent`、`unrestricted`、`ours`
  - 消融：`ours-no_gate`、`ours-no_scope`、`ours-no_search`、`ours-no_plan`
  - 纯搜索：`search_only*`
- **检查器**（`framework/constraints/`）：每种约束就是一个加了装饰器的函数。函数签名就是它的参数格式，docstring 就是给 Planner 看的说明（Planner 的 prompt 由此自动生成），Verifier 也直接调用它。所有检查都看几何结果，不看代码怎么写。
- **LLM 层**（`framework/agents/llm.py`）：支持 OpenAI 和 Anthropic，不依赖 SDK。key 放在 `.env` 里（已被 git 忽略）。每次调用都记账：调用次数、token、用时。
- **Coder 的 prompt** 直接用了 Text2MBL 论文自己的 GPT prompt。它的 3 个示例都来自训练集，没有泄漏。这样我们的 one-shot 结果可以和论文里 gpt-4.1 的数字（pass 22.5%）直接对比。

### 验证
- 从 396 条金标准推出 **5893 条约束，在金标准上全部通过**。说明推导和检查两边的逻辑是一致的。
- 用一个完美的 oracle 当 Coder，在测试集上所有指标都是 100%，说明评测流程本身没问题。
- **30 个单元测试**全部通过。其中用一个假 LLM 覆盖了 Planner、Coder、Repairer 和补丁协议，并验证了两件事：Gate 会拒绝让结果变差的补丁；`unrestricted` 会把这种补丁收下。

### 新发现：金标准本身有几何矛盾（可以写进报告）
- **198 个户型里有 23 个**，按它自己的代码执行会违反良构性：
  - 模块重叠，例如 `concrete_94` 的 Module 4 压在 Module 1 上；
  - 房间超出所在模块，例如 `concrete_83` 的卫生间比所在模块宽了 100；
  - 门放在墙外，例如 `concrete_109` 的门离北端 1900，可墙只有 2225 长。
- 评测时只统计"金标准里没有、新出现的"良构性违规，所以不会冤枉模型。

### 第一批结果：离线修复实验（不需要 LLM）
- **设置**：把金标准程序注入 k 个错误当作 Coder 的输出；Planner 直接用金标准需求图；测试集 80 条 × 3 个种子。错误类型来自 Text2MBL 论文：方向或角落写错、数字写错、锚点写错、长宽写反、漏掉门或洞口。完整表格见 [results/offline_repair.md](results/offline_repair.md)。

| 注入错误数 k | 不修复 | **我们的方法（依赖范围 + strict gate）** | 范围 = 全部 | gate = total |
|---:|---:|---:|---:|---:|
| 1 | 13.3% | **81.7%** | 82.5% | 81.2%（1 次回退） |
| 2 | 2.9% | **55.4%** | 38.3% | 55.8%（2 次回退） |
| 3 | 1.7% | **28.7%** | 21.7% | 28.7%（3 次回退） |

- **依赖范围**：在同样的搜索预算下，k=2、3 时明显优于"所有行都可以改"，而且模拟次数更少（228 次对 339 次）。
- **strict gate** 保证零回退；`total` 模式会出现少量回退。在搜索这一级里两者差别不大，因为搜索本来就会挑最好的候选。Gate 真正的作用要在 LLM 补丁上才看得出来（Text2BIM 式的修复会把东西改坏），**这需要真实 LLM 才能验证**。
- 搜索修不好的错误主要是**漏掉的语句**：搜索只能改参数，不能新增语句，这部分要靠 LLM Repairer。

### 怎么跑
```bash
uv run --group dev pytest                                   # 30 个测试
python3 scripts/offline_repair_experiment.py                # 离线修复实验，约 5 分钟
python3 -m framework.eval --method one_shot --coder oracle:0 --planner gold -v   # 评测流程自检，应该全部 100%
# 有 API key 之后（写进 .env：OPENAI_API_KEY=... 或 ANTHROPIC_API_KEY=...）：
python3 -m framework.eval --method one_shot --llm openai:gpt-4.1 --limit 10 -v
python3 -m framework.eval --method ours     --llm openai:gpt-4.1 --limit 10 -v
python3 scripts/check_dataset.py datasets/mic/extracted/test.json      # 检查数据集格式
```
结果写在 `runs/` 下（git 忽略），每次运行一个子目录，包含 `records.jsonl` 和 `summary.json`。

### 数据统一
- [data_spec.md](data_spec.md) 规定了所有数据集必须遵守的格式，包括：怎么把 `pdf2json` 抽出的 Layout JSON 转成 Text2MBL 代码（门的 offset 怎么换算等）、描述怎么写、按户型划分数据集、用 `scripts/check_dataset.py` 验收。
- 用 Text2MBL 数据试跑检查脚本：只报出 `concrete_43` 的 2 个错误，和之前的发现一致。

---

## 2026-11-11 · 仓库整理（LIN + Claude）

**⚠️ 组员 pull 之后请注意：目录变了。**

| 原来 | 现在 |
|---|---|
| `get_mic.py`、`split_mic.py`、`pdf2json.py`、`requirements.txt` | `pipeline/` |
| `mic_data/` | `datasets/mic/raw_pdfs/` |
| `mic_input/` | `datasets/mic/panels/` |
| （`pdf2json.py` 的输出 `mic_json/`） | `datasets/mic/extracted/` |

- 三个脚本**只改了默认路径**，逻辑没动；要在仓库根目录运行，例如 `python pipeline/pdf2json.py --dry-run --limit 1`。
- `pipeline/requirements.txt` 补上了缺的依赖：`requests`、`beautifulsoup4`、`pydantic`。
- 只在本地用的东西（个人作业、1 GB 的 BKC Revit 模型）统一放进 `_local/`，整个目录被 git 忽略。以后不想推送的文件也放这里。
- 课程说明和 proposal 放进了 `docs/course/` 和 `docs/deliverables/`。
- 每个数据目录和 `revit/` 都有自己的 README，说明里面是什么、状态如何、有哪些已知问题。

---

## 2026-11-11 · 第一个可运行版本：解析器 + 模拟器（LIN + Claude）

### 定下来的决定
1. **动作语言用 Text2MBL 的 API**（`new Module / Unit / Room`、`Utils.CreateDoorFor* / CreateHole / SplitModule / MergeModules`），不用 `pdf2json.py` 里自己编的坐标式 API。原因见设计文档 §1。我们认识作者，数据可以用（仓库是私有的）。
2. **LLM 不写自由 C#**。程序被解析成一串语句（AST），Python 模拟器和 Revit 解释器执行的是同一份。
3. **Revit 用 2025**（组里有一台 Windows 电脑装了 Revit 2025）。Text2MBL 的 C# 库是为 Revit 2022 写的，要重新编译到 .NET 8。它用到的 API（`Wall.Create`、`Floor.Create`、`NewRoom`、`NewFamilyInstance`）在 2025 都还在。
4. `pdf2json.py` 保留，用途改成：把 2025–26 年的新图纸做成"新项目"测试集。

### 做了什么
- `framework/dsl/`：签名表（19 个重载）、解析器（具名和位置两种写法；每条出错语句单独报错，不会让整段程序作废）、打印器、依赖图。
- `framework/sim/`：快照格式、按 C# 语义执行的模拟器（门的位置常数取自 C#）、与 Text2MBL `coordinate` 字符串的转换和比对。
- `scripts/validate_simulator.py`：用全部金标准验证解析器和模拟器。

### 验证结果
- 解析器在 396/396 条上全部成功。模拟器（打开兼容 Text2MBL 的开关）在 **394/396 条**上和金标准 `coordinate` 完全一致，剩下 2 条是数据本身的错。

### 在 Text2MBL 数据里发现的问题
1. **`coordinate.py` 有 bug，影响 36 条记录**：`Unit(direction)` 算户的范围时用了模块的完整尺寸，所以论文的 IoU 在这 36 条上用的是错的标准答案。例如 `steel_72_d1` 的厨房被放到了楼外。
2. **`concrete_43_d1/d2` 的 `coordinate` 字段是另一个户型的。**
3. **positional 数据里 `steel_3`、`steel_10` 共 4 条的参数顺序写反了**，在 C# 里编译不过。
4. `pdf2json.py` 生成的 `CreateRoomAtCoordinates` 等函数在 Text2MBL 库里不存在。

---

## 接下来要做的（按顺序）

### 目标 A：11/20 前，拿到真实 LLM 的数字（用于 11/24 汇报）
| # | 任务 | 负责人 | 状态 |
|---|---|---|---|
| A0 | **定下用哪个 LLM，谁出 API key**，写进 `.env` | LIN | ⬜ 卡住了 A3 |
| A1 | 约束检查器 | LIN + Claude | ✅ |
| A2 | 良构性检查 | LIN + Claude | ✅（"房间能从入户门走到"还没做） |
| A3 | 在测试集上跑 `one_shot`、`single_agent`、`unrestricted`、`ours`：先 10 条试跑，再跑满 80 条 | LIN | ⬜ 代码已就绪 |
| A4 | 11/24 的 5 页 slides：问题 → 架构图 → 数据集里的发现 → 离线实验 + LLM 结果 → 计划 | 写作/评测角色 | ⬜ |

### 目标 B：11/30 前
| # | 任务 | 负责人 |
|---|---|---|
| B1 | 用真实 LLM 调 Planner 和 Repairer 的 prompt；看 Planner 推出的需求图和金标准差多少 | LIN |
| B2 | **Revit 2025 端**：把 `revit/text2mbl_csharp` 移植到 net8.0；写 AST 解释器；HTTP 监听接 `ExternalEvent`；`TransactionGroup` → 快照 → `RollBack`；用 `IFailuresPreprocessor` 处理警告。见 [revit/README.md](../revit/README.md) | 有 Windows 电脑的组员 |
| B3 | 模拟器和 Revit 互相标定：396 条金标准两边各跑一遍，比较快照 | B2 的负责人 + 检查器角色 |
| B4 | ~~按 data_spec.md 改 `make_record`；跑 2025–26 年的图纸~~ ✅ 11/18 由 Tianyu 完成（78 条，含估算） | Tianyu |
| B5 | ~~生成部分描述版本（`d2`）~~ ✅ 新图纸集已有；评测按放宽计分 ✅ 11/19 | Tianyu / LIN |
| B6 | 检查器扩展：房间连通性（入户门能走到每个房间）；给 Planner 的需求图打分（和金标准比） | 检查器角色 |

### 目标 C：12/7 前
跑完全部基线和消融，指标包括端到端成功率、约束满足率、IoU、回退数、成本，最终输出在 Revit 里验证。

---

## 待确认的问题
- [ ] **用哪个 LLM 做主力（OpenAI / Claude / 本地 Qwen）？API key 谁出？**（最急）
- [ ] Revit 2025 那台电脑是谁的？能不能和 Mac 在同一个网络里（局域网或 Tailscale）？
- [ ] CHIU 有没有在本地跑过 `pdf2json.py`？
- [ ] 问 Text2MBL 作者：198 个户型分别对应屋宇署哪个 MIC 编号？用于排除泄漏。
- [ ] 5 个人的分工：Revit 端、检查器扩展、写作/评测分别由谁负责？
