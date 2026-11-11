# 框架设计：可靠的 Text-to-Revit（Proposal 第一、二部分）

Group 9 · 2026-11-11 · v1，已确认（2026-11-11）。依据见 [reference_notes.md](reference_notes.md)。

---

## 0. 先澄清：现在手上有什么

| 东西 | 实际是什么 | 来源 |
|---|---|---|
| `datasets/mic/raw_pdfs/` | 96 份屋宇署 MiC 认可图纸 PDF（原始图纸，2018–2026） | `get_mic.py` 爬取 |
| `datasets/mic/panels/` | 由上面切出来的 621 个图块 PDF（仍然是图，含平面、立面、剖面） | `split_mic.py` |
| `pipeline/pdf2json.py` | 视觉 LLM 读图块 → Layout JSON → 生成 `{id, description, code, coordinate}`。**格式模仿 Text2MBL，但 `code` 用的函数是自己编的**，Text2MBL 的库里没有 | CHIU |
| `datasets/text2mbl/origin/`（Text2MBL 原仓库里的 `data/dataset/origin/`） | 作者**人工标注**的 198 个户型 × 2 条人写描述 = 396 条，代码用**真实存在的** Text2MBL C# 库 | Wei & Li（HKU） |

关系：Text2MBL 作者用的就是同一批屋宇署图纸（户型编号 concrete 1–123、steel 1–75，没有对应到 PDF 文件名）。
`pdf2json.py` 其实是在**自动重做** Text2MBL 作者已经人工做好的事，而且做出来的代码跑不了。

## 1. 核心决定（已确认）

1. **动作语言用 Text2MBL 的 API**（`new Module / new Unit / new Room / Utils.CreateDoorFor* / CreateHole / SplitModule / MergeModules`）。
   理由：
   - 396 条人工标注的金标准已经存在，第一部分从"从零造数据"变成"在金标准上加东西"，省下几周。
   - 关系式调用（`module_2` 相对 `module_1` 放置，门挂在房间上）**本身就是依赖图**，正是"依赖感知修复"的前提。坐标式代码只有绝对坐标，依赖关系是隐含的。
   - C# 库已有，只用到 `Wall.Create / Floor.Create / NewRoom / NewFamilyInstance`，这些在 Revit 2025 都还在，移植基本只是重新编译（.NET 4.8 → .NET 8）。
   - 能直接和 NeurIPS 论文里的公开数字比（Qwen-7B 微调 pass 79%，gpt-4.1 pass 22.5%）。
   - Text2MBL 里也有绝对坐标的构造函数（`new Module(name, point, length, width)`、`new Room(name, unit, central_point, length, width)`），所以 CHIU 抽出来的坐标照样能表达。
2. **CHIU 的流水线保留，改用途**：只换掉 `make_record`，改成输出 Text2MBL 调用。用它处理 **2025–2026 年的新图纸（7 份 PDF）**，这些很可能不在 Text2MBL 数据里，人工核对后作为**无泄漏的"新项目"测试集**。
3. **LLM 不写自由 C#**：程序被解析成 AST（语句列表），同一份 AST 交给 Python 模拟器执行，也交给 Revit 里的**解释器**执行，不用 Roslyn 运行时编译。这样不会内存泄漏、不会死循环，也不会执行任意代码，而且每个报错都能精确定位到第 i 条语句。
4. **两个执行后端，一份快照格式**：Mac 上日常开发用 Python 模拟器（毫秒级），Revit 2025 用来做最终验证和标定模拟器。

## 2. 整体架构

```
  自然语言描述（brief）
        │
        ▼
 ┌────────────┐  需求图（带类型的约束，每条连到原文片段，分 hard/soft、需求/假设）
 │  Planner   │──────────────────────────────┐
 └────────────┘                              │
        │                                    │
        ▼                                    ▼
 ┌────────────┐  程序 AST（每条语句标注 satisfies: [c3, c7]）
 │   Coder    │──────────┐
 └────────────┘          │
                         ▼
               ┌───────────────────┐     ┌───────────────────────────┐
               │ Executor（确定性） │────▶│   Verifier（确定性）       │
               │ 模拟器 / Revit2025 │快照 │ 逐条约束：通过/失败、残差、 │
               └───────────────────┘     │ 涉及的语句                 │
                         ▲               └─────────────┬─────────────┘
                         │                             │ 有失败
                         │                             ▼
                         │               ┌───────────────────────────┐
                         │               │ Repairer                  │
                         │               │ 1) 定位：失败约束 → 语句   │
                         │               │    → 依赖闭包 = 可改范围   │
                         │               │ 2) 第一级：确定性参数搜索  │
                         │               │ 3) 第二级：LLM 只改范围内  │
                         │               │ 4) 规划错误 → 回 Planner   │
                         │               └─────────────┬─────────────┘
                         │                             ▼
                         │               ┌───────────────────────────┐
                         └── 执行候选 ───│ 接受检查（Gate）           │
                                         │ 已满足的约束一条都不能坏，  │
                                         │ 失败数必须严格下降；        │
                                         │ 否则回滚，最多 3 轮        │
                                         └───────────────────────────┘
```

编排器用普通 Python 状态机写，不用 LangGraph 或 AutoGen：流程确定、好记录日志、好统计预算（token 数和执行次数）。LLM 客户端做成可切换的，方便比较不同模型。

## 3. 各组件

### 3.1 程序表示（`dsl/`）
- 解析器：Text2MBL 风格的 C# ↔ AST。语句结构是 `{id, var, call, args, satisfies}`，具名参数和位置参数两种写法都支持。可以参考 Text2MBL `utils/coordinate.py` 里的正则解析器。
- 依赖图：参数里引用了其他变量就连一条边（例如 `module: module_1` 让 `module_2` 依赖 `module_1`，`room: bathroom` 让门依赖房间）。
- 打印器：AST → C#，用于给人看、给 LLM 看、存进数据集。

### 3.2 模拟器（`sim/`）
- 执行 AST，得到快照。快照包括：
  - 模块、户、房间的矩形
  - 墙段（谁拥有）
  - 门和洞口（在哪段墙上、连接哪两个房间）
  - 每个元素是由哪条语句创建的
  - 诊断信息
- Text2MBL 的 `coordinate.py` 只算模块、户、房间，没有门、洞口和 MergeModules。我们的模拟器已经补上（`framework/sim/`）。
- **第一个验收标准**：在 396 条金标准代码上，模拟器的输出要和数据里的 `coordinate` 字段完全一致。

### 3.3 约束和检查器（`constraints/`）
约束类型从 Text2MBL 的领域里归纳：

| 类型 | 例子 | 硬/软 |
|---|---|---|
| ModuleDim | Module 1 为 5655×2710 | 硬 |
| ModuleAdjacent | Module 2 在 Module 1 北边，东墙对齐 | 硬 |
| RoomInHost | 卫生间在 Module 2 内 | 硬 |
| RoomPlacement | 卫生间距西侧 1700 / 在西北角 2260×1238 | 硬 |
| RoomRemainder | "剩下的是客厅" | 硬 |
| Opening | 卫生间东墙中点有门；北墙离东侧 2305 处有 850 宽的洞口 | 硬 |
| Connectivity | 每个房间都能从入户门走到 | 软 |
| Well-formed | 能执行；模块之间、房间之间不重叠；门在墙上 | 硬（总是检查） |

- 检查**基于几何**（看快照），不看语法。这样写法不同但几何正确的程序也算通过。
- `derive.py`：从金标准程序加模拟器**自动推出金标准需求图**，这就是第一部分要求的"结构化需求图"，再人工抽查一个样本。

### 3.4 修复（`repair/`）
- **定位**：失败约束 → 标注了 `satisfies` 的语句，以及创建了相关元素的语句 → 在依赖图上取闭包。可改范围是这些语句本身，加上它们的祖先语句里的可调参数（PSDL 的经验：很多错误要改上游参数才能修好）。
- **第一级，确定性搜索**：编辑词表是封闭的，只有 direction（4 个方向）、alignment、offset、corner 这几种。描述里给出的尺寸冻结不动。候选按"能过 Gate → 软约束损失更小 → 改动幅度更小"排序。
- **第二级，LLM 补丁**：把整个程序给 LLM 看，范围外的语句标为只读，LLM 只能重写范围内的语句。
- **分流**：如果约束之间本身就矛盾，或者需求图和描述对不上（属于 DESIGN 错误），就退回 Planner，只重新规划相关的约束；其余属于 CODE 错误，在本地修。
- **Gate**：候选程序执行后，满足三点才接受：(a) 能执行；(b) 原来通过的约束全部仍然通过；(c) 失败的硬约束数量严格减少。否则丢弃，继续用原程序（Revit 里是 `TransactionGroup.RollBack`）。最多 3 轮。

### 3.5 Revit 2025 端（`revit/`，在组员的 Windows 机器上）
- 把 Text2MBL 的 C# 库移植到 Revit 2025（net8.0-windows）。模板里必须有 `Level 0`、`Wall-Ret_152.4`、`Floor_Timber_22Cbd-225Joist` 和 `Doors_IntSgl` 这几个类型，否则改掉硬编码。
- 加一个解释器：把 AST 语句映射到库函数，用一张分发表实现。
- 加一个 HTTP 监听器，通过 `ExternalEvent` 回到 Revit 主线程执行：
  - 每次运行：`TransactionGroup` → 逐条执行并捕获该语句的异常 → `Regenerate` → 导出快照（房间边界和面积、门的 `FromRoom/ToRoom`、Revit 警告）→ `RollBack`。
  - 用 `IFailuresPreprocessor` 吞掉警告弹窗，但把警告内容记进诊断，因为"房间不封闭""墙重叠"这类警告本身就是有用的检查信号。
- Mac 和 Windows 在同一个局域网，或者用 Tailscale 打通。Revit 主要做批量验证，不在日常开发循环里。

## 4. 实验

**基线**（预算对齐：LLM 调用次数、token 数和执行次数都一样）：
- B0 one-shot：只有 Coder，生成一次。
- B1 单 agent + 反馈：拿 Verifier 的反馈整段重写，最多 3 轮。
- B2 不受限修复的多 agent（Text2BIM 风格）：Reviewer 想改哪里都行，没有 Gate，也不回滚。
- 我们的完整方法。

**消融**：去掉依赖范围（随便改，但保留 Gate）、去掉 Gate、去掉第一级搜索、去掉 Planner（只检查良构性）。

**测试集**：
1. Text2MBL 测试集：80 条记录，40 个户型。
2. 新项目：2025–26 年图纸经 CHIU 流水线处理并人工核对。
3. 部分描述版本：故意删掉一部分规格，要求模型把补上的东西标成"假设"。

**指标**：
- 主指标是端到端成功：在 Revit 里能执行，并且所有金标准硬约束都满足。
- 其他：约束满足率、IoU（和 Text2MBL 可比）、修复引入的回退数、关系保持率、被拒绝的补丁数、token/时间/执行次数、模拟器与 Revit 的一致率。

## 5. 代码结构（✅ 已有，⬜ 计划）

```
framework/
  dsl/              ✅ signatures.py  parser.py  printer.py  graph.py
  sim/              ✅ snapshot.py  simulator.py  compat.py
  constraints/      ✅ core.py（注册表 / World / verify）  types.py（14 种约束 + 5 条良构性规则）  derive.py
  agents/           ✅ llm.py  prompts.py  agents.py（Planner / Coder / Rewriter / Repairer + 离线 oracle）
  core.py           ✅ Candidate + evaluate()
  repair.py         ✅ scope / search / gate / apply_patch
  orchestrator.py   ✅ 唯一的循环；所有方法都是 Strategy 配置
  eval.py           ✅ 和金标准对比的评测
revit/
  text2mbl_csharp/  ✅ 原版 C# 库（Revit 2022）
  RevitBridge/      ⬜ 移植到 2025 的库 + 解释器 + HTTP
```
整个仓库的目录结构见根目录 README。

## 6. 分工与时间线

| 人 | 负责 |
|---|---|
| LIN（Mac） | 编排器、agents、修复和 Gate |
| 组员 B | DSL 解析器、模拟器（补门、洞口和合并）、约束检查器 |
| 有 Revit 2025 的组员 | 移植 C# 库、解释器、HTTP 桥、快照导出 |
| CHIU | `pdf2json` 改为输出 Text2MBL 调用；处理 2025–26 新图纸并人工核对；问作者要户型编号和 PDF 的对应表 |
| 组员 E | 部分描述生成、基线、评测脚本、幻灯片和报告 |

- **11/20 前**：模拟器在 396 条金标准上完全复现 `coordinate`，检查器能跑，拿到 one-shot 基线数字，用于 11/24 的进度汇报。
- **11/30 前**：完整修复循环能在模拟器上跑通；Revit 端能跑通金标准程序。
- **12/7 前**：跑完全部基线和消融，最终输出在 Revit 里验证。
- **12/8–15**：分析结果，做幻灯片，写报告。

## 7. 风险

- **模拟器和 Revit 结果不一致**（墙连接、房间边界）：用金标准程序在两边各跑一遍，对比结果并标定。
- **金标准需求图是从金标准代码推出来的**，可能偏向 Text2MBL 的写法：所以检查只看几何，并人工抽查。
- **泄漏**：Text2MBL 的户型和我们的 PDF 对不上号。新项目测试集只用 2025 年以后的图纸，并向作者确认对应关系。
- **Text2MBL 只做二维**，不支持窗、墙高和楼板厚：这些作为扩展，不进主实验。
