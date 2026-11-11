# 项目日志 · Group 9 · Reliable Text-to-Revit for Modular Housing

> 这份日志记录**做到哪了、发现了什么、接下来谁做什么**。每次有进展就在最上面加一条。
> 设计见 [framework_design.md](framework_design.md)，文献笔记见 [reference_notes.md](reference_notes.md)。

---

## 总览（截至 2026-11-11）

| Proposal 部分 | 内容 | 状态 |
|---|---|---|
| Part 1 数据集 | 屋宇署 MiC 图纸爬取、切图 | ✅ 完成（CHIU） |
| | `pipeline/pdf2json.py` 视觉抽取 | 🟡 代码写好了但还没跑出数据；生成的 API 要改成 Text2MBL 的 |
| | 导入 Text2MBL 金标准（396 条） | ✅ 完成，见 `datasets/text2mbl/` |
| | 需求图（结构化约束）、部分描述、Revit 执行验证 | ⬜ 未开始 |
| | 2025–26 新图纸测试集（无泄漏） | ⬜ 未开始 |
| Part 2 多 agent 框架 | DSL 解析器、依赖图、模拟器 | ✅ 完成，已在金标准上验证 |
| | 约束检查器（Verifier） | ⬜ 下一步 |
| | Planner / Coder / Repairer agents、Gate、编排器 | ⬜ 未开始 |
| | Revit 2025 端（移植 C# 库 + 解释器 + HTTP 桥） | ⬜ 未开始 |
| Part 3 实验 | 基线、消融、指标 | ⬜ 未开始 |
| 交付 | 11/24 进度汇报（5 页 slides / 2.5 分钟） | ⬜ |
| | 12/15 展示 · 12/16 报告 | ⬜ |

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

## 2026-11-11 · 第一个可运行版本（LIN + Claude）

### 定下来的决定
1. **动作语言用 Text2MBL 的 API**（`new Module / Unit / Room`、`Utils.CreateDoorFor* / CreateHole / SplitModule / MergeModules`），不用 `pdf2json.py` 里自己编的坐标式 API。原因见设计文档 §1。我们认识作者，数据可以用（仓库是私有的）。
2. **LLM 不写自由 C#**。程序被解析成一串语句（AST），Python 模拟器和 Revit 解释器执行的是同一份。
3. **Revit 用 2025**（组里有一台 Windows 电脑装了 Revit 2025）。Text2MBL 的 C# 库是为 Revit 2022 写的，要重新编译到 .NET 8。它用到的 API（`Wall.Create`、`Floor.Create`、`NewRoom`、`NewFamilyInstance`）在 2025 都还在。
4. `pdf2json.py` 保留，用途改成：把 2025–26 年的新图纸做成"新项目"测试集。

### 做了什么
| 文件 | 作用 |
|---|---|
| `.gitignore` | 忽略 `_local/`、`.DS_Store`、Revit/IFC 大文件、`.env`、pdf2json 的缓存 |
| `datasets/text2mbl/` | Text2MBL 金标准（origin = 具名参数，positional = 位置参数；训练/验证/测试 = 276/40/80 条）。来源 CI3LAB/Text2MBL @ `f0f6824` |
| `revit/text2mbl_csharp/` | Text2MBL 原版 C# 库（Revit 2022），后续在这里移植到 2025 |
| `framework/dsl/` | `signatures.py`：19 个重载的签名表（全系统共用）<br>`parser.py`：C# 子集解析器，支持具名和位置两种写法，按参数名和类型选重载；每条出错语句单独报错（`unknown_function / bad_arguments / undefined_variable / type_error / syntax`），不会让整段程序作废<br>`printer.py`：AST → C#<br>`graph.py`：语句依赖图（谁引用了谁），修复范围就从这里算 |
| `framework/sim/` | `snapshot.py`：快照格式（模块、户、房间、门、洞口、诊断信息），Revit 端以后也输出同样的格式<br>`simulator.py`：按 C# 的语义执行程序，门的位置常数取自 C#（门宽 810，模块门中心 = 角点 + offset + 580，房间门中心 = 角点 + offset + 576.2）<br>`compat.py`：快照与 Text2MBL 的 `coordinate` 字符串互相转换和比对 |
| `scripts/validate_simulator.py` | 用全部金标准验证解析器和模拟器 |
| `tests/` | 20 个单元测试（`uv run --group dev pytest`） |

### 验证结果
- **解析器**：origin 396/396 条全部解析成功；解析 → 打印 → 再解析，结构完全一致。
- **模拟器**（打开兼容 Text2MBL 的开关）：**394/396 条和金标准 `coordinate` 完全一致**，剩下 2 条是数据本身的错，见下。
- **positional 数据**：能解析的 392 条全部一致。

### 在 Text2MBL 数据里发现的问题（可以写进报告）
1. **`coordinate.py` 有 bug，影响 36 条记录**：`new Unit(..., direction, dimensions)` 算户的范围时，用了模块的完整尺寸，而不是 `dimension` 那条带。例如 `steel_72_d1` 里，Kitchen 1 的坐标是 y=16628，在楼外面（楼总共只有 12394 高）。C# 的实现是对的。所以 Text2MBL 论文的 IoU 指标在这 36 条上用的是错的标准答案。我们的模拟器默认按 C# 来，`quirks="text2mbl"` 才会复现这个 bug。
2. **`concrete_43_d1/d2`（训练集）的 `coordinate` 字段是另一个户型的**：描述和代码都说 Module 1 是 6105×3040，`coordinate` 却写 5985×2930。
3. **positional 数据里 `steel_3`、`steel_10`（共 4 条）的参数顺序是错的**：房间和户写反了，这在 C# 里根本编译不过。
4. `pdf2json.py` 生成的 `CreateRoomAtCoordinates` 等函数在 Text2MBL 库里不存在。

### 怎么跑
```bash
uv run --group dev pytest                    # 单元测试
python3 scripts/validate_simulator.py        # 和金标准对比
python3 scripts/validate_simulator.py --faithful -v   # 按 C# 语义跑，列出受 bug 影响的记录
```

---

## 接下来要做的（按顺序）

### 目标 A：11/20 前，拿到进度汇报用的数字
| # | 任务 | 建议负责人 | 说明 |
|---|---|---|---|
| A1 | **约束检查器** `framework/constraints/`：约束类型、`derive.py`（从金标准程序自动推出需求图）、`check.py`（按几何逐条判断） | LIN / 组员 B | 约束类型表见设计文档 §3.3。要把"几何依赖"和"只是归属关系"区分开：比如房间引用 `unit` 只表示属于哪个户，但现在的依赖图会因此把整个户的所有模块都算进祖先，修复范围会偏大 |
| A2 | 良构性检查：模块之间、房间之间不重叠；房间在宿主内；门和洞口在墙上、没有越界；房间能从入户门走到 | 组员 B | 只要快照，用不到 LLM |
| A3 | LLM 客户端加 **one-shot 基线**：描述 → 程序 → 模拟 → 检查，在 80 条测试集上跑 | LIN | 第一批结果，可以和论文里 gpt-4.1 的数字对比 |
| A4 | 11/24 的 5 页 slides | 组员 E | 问题 → 方法图 → 数据集发现（上面 1–3）→ 第一批结果 → 计划 |

### 目标 B：11/30 前，修复循环跑通、Revit 能跑
| # | 任务 | 建议负责人 |
|---|---|---|
| B1 | Planner、Coder（带 `satisfies` 标注）、Repairer（定位 → 第一级确定性搜索 → 第二级 LLM 补丁 → Gate）、编排器 | LIN |
| B2 | **Revit 2025 端**：把 `revit/text2mbl_csharp` 移植到 net8.0；写 AST 解释器；HTTP 监听接 `ExternalEvent`；`TransactionGroup` → 快照 → `RollBack`；用 `IFailuresPreprocessor` 处理警告 | 有 Windows 电脑的组员 |
| B3 | 模拟器和 Revit 互相标定：396 条金标准两边各跑一遍，比较快照 | B2 的负责人 + 组员 B |
| B4 | `pipeline/pdf2json.py` 的 `make_record` 改为输出 Text2MBL 调用；跑 2025–26 年的图纸；人工核对 | CHIU |
| B5 | 生成"部分描述"版本的测试集（删掉一部分规格，标出哪些是假设） | 组员 E |

### 目标 C：12/7 前，跑完全部实验
基线 B0–B2、我们的方法、4 个消融；端到端成功率、约束满足率、IoU、回退数、成本。最终输出要在 Revit 里验证。

---

## 待确认的问题
- [ ] Revit 2025 那台电脑是谁的？能不能和 Mac 在同一个网络里（局域网或 Tailscale）？
- [ ] CHIU 有没有在本地跑过 `pdf2json.py`？有产出的话请放到 `datasets/mic/extracted/` 再 push（`.gitignore` 已经放行了，只忽略缓存）。
- [ ] 问 Text2MBL 作者：198 个户型分别对应屋宇署哪个 MIC 编号？用于排除泄漏。
- [ ] 5 个人的分工按上表行不行？
- [ ] 用哪个 LLM 做主力（OpenAI / Claude / 本地 Qwen）？API key 谁出？
