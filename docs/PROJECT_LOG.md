# 项目日志 · Group 9 · Reliable Text-to-Revit for Modular Housing

> 这份日志记录**做到哪了、发现了什么、接下来谁做什么**。每次有进展就在最上面加一条。
> 设计见 [framework_design.md](framework_design.md)，数据格式见 [data_spec.md](data_spec.md)，文献笔记见 [reference_notes.md](reference_notes.md)。

---

## 总览（截至 2026-11-11）

| Proposal 部分 | 内容 | 状态 |
|---|---|---|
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
| B4 | 按 [data_spec.md](data_spec.md) 改 `make_record`；跑 2025–26 年的 7 份图纸；人工核对；`check_dataset.py` 0 错误后 push | CHIU |
| B5 | 生成部分描述版本（`d2`）的测试集 | 写作/评测角色 |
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
