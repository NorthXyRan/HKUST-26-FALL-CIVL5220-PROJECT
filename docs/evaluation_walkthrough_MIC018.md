# 用 MIC018 的已有 d1/d2 结果演示 evaluation

日期：2026-11-19。这是已有生成结果的离线回放，没有重新调用模型、修改候选或调整评分规则。
选择一个 layout：`mic_concrete_MIC0182025_p001_l01`，主示例为 `one_shot` 的 d1/d2；
另外保留 `ours` 的同组输出，让读者理解报告中的 pass/fail 边界。
这些样本曾用于调试；其中尺寸属于 `schematic_estimated`，不是新核实的原图测量。

## 1. 组员收到什么，交回什么

Evaluation owner 先给组员 **ID + brief**，不把 reference code、reference coordinates、omission answer metadata 发给生成系统。
本机演示文件 `runs/evaluation_walkthrough_MIC018_20261119/briefs_for_teammate.json` 恰好只有这两个字段。

两条 brief 的区别：

- d1：Module 1 为 2985 × 6000 mm，原点 (0,0)，一个 Unit；明确规定 Bathroom、Open Kitchen 的尺寸和位置、
  Living Room 是剩余空间、Bathroom 封闭而 Kitchen 开放，以及门的位置。
- d2：保留模块尺寸、原点、Unit、三个房间属于哪个模块、门在哪个 host 的哪面墙；省略房间具体布局和门的中心位置。

组员分别生成两个完整 Text2MBL C# 程序，交回一个 JSON：

```json
{
  "schema_version": "mic-code-predictions-v1",
  "methods": {
    "one_shot": {
      "mic_concrete_MIC0182025_p001_l01_d1": "这里放该 brief 的完整生成代码",
      "mic_concrete_MIC0182025_p001_l01_d2": "这里放该 brief 的完整生成代码"
    }
  }
}
```

上面只是结构示意，中文占位内容不能用于正式评分。**实际可运行的完整提交**已保存在本机
`runs/evaluation_walkthrough_MIC018_20261119/predictions.json`，包含 one_shot 和 ours 两种方法的 4 个原始程序。
方法名称是标签，组员可用自己的方法名。可以只交一种方法，但不能把 d1/d2 的 ID 混用。
代码文本本身是答案；不需要提交模型自评、Planner graph、Revit 文件或手工生成 Snapshot。

为方便阅读，同一目录另存了 `one_shot_d1.cs`、`one_shot_d2.cs`、`ours_d1.cs`、`ours_d2.cs`。
这四个 .cs 文件是 submission 中代码字符串的可读副本，评分器真正读取的是 `predictions.json`。

## 2. Evaluation owner 如何运行

Evaluator 自己保管同一组 reference records：本机 `evaluator_records.json`，由现有 unseen.json 选出这两个 ID，未改写。
它与给生成系统的 `briefs_for_teammate.json` 是不同用途的文件。

在仓库根目录运行以下一行命令（PowerShell 也可直接使用）：

```text
python -m framework.evaluation --dataset runs/evaluation_walkthrough_MIC018_20261119/evaluator_records.json --predictions runs/evaluation_walkthrough_MIC018_20261119/predictions.json --out runs/evaluation_walkthrough_MIC018_20261119/report_rerun.json
```

本次实际运行生成了同目录的 `report.json`；示例命令用新的 `report_rerun.json` 避免覆盖。
每次重跑再选一个不存在的输出名。没有 API key 或网络调用。

内部顺序是：检查 dataset/submission → 解析生成代码 → simulator 构造 Snapshot → 独立需求和几何检查 → 报告。
评分依据来自 evaluator 的 brief/reference 标注，不读取该模型自己的 runtime solved 或 Planner 需求图。

## 3. one_shot 的 d1 怎么逐项评分

每条显式需求通过计 1，失败计 0；这些是 check counts，不是已经过权重校准的建筑质量总分。

| cid | 检查内容 | 实际结果 | 分数 |
|---|---|---|---:|
| c1 | Module 1 为 2985 × 6000 mm | 一致 | 1 |
| c2 | Unit 包含指定模块 | 一致 | 1 |
| c3 | Bathroom：1050 × 1500 mm，西南点 (1935,4500) | 一致 | 1 |
| c4 | Open Kitchen：1935 × 1800 mm，西南点 (0,4200) | 一致 | 1 |
| c5 | Living Room 使用 Module 1 的剩余空间 | kind 为 remainder | 1 |
| c6 | Module 1 南墙门中心距西端 1350 mm | 实际 1930 mm，偏差 580 mm > 50 mm 容差 | 0 |
| c7 | Bathroom 南墙门在该墙中点 | 一致 | 1 |
| brief:origin:s1 | Module 1 原点 (0,0) | 一致 | 1 |
| brief:open:s3 | Bathroom 封闭边界 | open=false | 1 |
| brief:open:s4 | Kitchen 开放边界 | open=true | 1 |

因此 `passed=9, constraints=10, satisfaction=0.9`。
parse_ok=true，exec_ok=true，无 well-formedness failure，但有一项显式需求失败，最终 **success=false**。

关键失败能直接定位到生成代码的门语句：

```csharp
Utils.CreateDoorForModule(module: module_1, direction: "south", alignment: "west", offset: 1350, set: "none", set_dimension: 0);
```

这套 API 的 module door centre distance 等于 offset + 580，所以实际距离是 1930 mm。
Evaluator 应按实际门中心评分，不能因为代码里出现了数字 1350 就给分，也不会替组员修改 offset。

## 4. 同一方法的 d2 怎么评分

d2 使用的是它自己那条 brief 的输出，不是把 d1 的输出换个 ID。

| cid | d2 还要求什么 | 实际结果 | 分数 |
|---|---|---|---:|
| c1 | Module 1 为 2985 × 6000 mm | 一致 | 1 |
| c2 | Unit 包含指定模块 | 一致 | 1 |
| c3 | Bathroom 存在且属于 Module 1 | 一致 | 1 |
| c4 | Open Kitchen 存在且属于 Module 1 | 一致 | 1 |
| c5 | Living Room 存在且属于 Module 1 | 一致 | 1 |
| c6 | Module 1 南墙存在门 | 有门；不要求 d1 的中心距离 | 1 |
| c7 | Bathroom 南墙存在门 | 有门；不要求 d1 的中点位置 | 1 |
| brief:origin:s1 | Module 1 原点 (0,0) | 一致 | 1 |

显式需求为 **8/8**。但是它把三个房间都写成 `regular: true`（whole module），
每间房覆盖 2985 × 6000 = 17.91 m²，三个房间两两重叠。

| 独立几何检查 | 实际结果 |
|---|---|
| Bathroom vs Kitchen | 重叠 17.91 m²，失败 |
| Bathroom vs Living Room | 重叠 17.91 m²，失败 |
| Kitchen vs Living Room | 重叠 17.91 m²，失败 |

这三项来自 `wellformed_failures`，不塞进 8 条显式需求的分母。
最终是 `satisfaction=1.0`、`wellformed_failures` 长度为 3、**success=false**。
所以要同时读需求满足情况和几何失败，不能只截取“8/8”作为结论。

## 5. report.json 应该怎么看

先看 `groups`：method × d1/d2 的汇总。再在 `rows` 找到对应 ID，看失败细节。

| 方法 | Variant | 显式需求满足 | 几何/执行失败项数* | status | full_gold |
|---|---|---:|---:|---|---:|
| one_shot | d1 | 9/10 | 0 | failed_checks | 6/7，整体未通过 |
| one_shot | d2 | 8/8 | 3 | failed_checks | 3/7，整体未通过 |
| ours | d1 | 9/10 | 0 | failed_checks | 6/7，整体未通过 |
| ours | d2 | 8/8 | 0 | passed（见下一节限制） | 3/7，整体未通过 |

*本表计数对应 `explicit.wellformed_failures`。这 4 个程序均能 parse 和 execute。
各 method × variant 只有一个样本，所以 success rate 只有 0 或 1；不要把它当成可信的总体成功率估计。

报告中最值得先读的字段：

| 字段 | 怎么读 |
|---|---|
| row.status | 程序属于哪种结果状态：passed / failed_checks / parse_error / execution_error 等 |
| row.explicit.passed / constraints | 哪些 brief 要求满足了；失败输出也可能有部分分数 |
| row.explicit.success | 主指标是否通过；同时要求需求、parse、exec、well-formedness 通过 |
| row.explicit.failed | 哪条显式需求失败、为什么、偏差多大 |
| row.explicit.wellformed_failures | 重叠、越界、执行等独立失败 |
| row.full_gold | 对完整 reference 的辅助一致性结果；d2 不因此额外扣主指标 |
| group.expected / submitted | 应交多少、实际交多少；缺失输出不从分母删除 |

本例 d1 的 failure `cid=c6, type=door, residual=580` 指门中心位置误差 **580 mm**，
`sids=[s1,s6]` 指 host 模块与门的语句，可用于定位。
d2 overlap failure 的 residual 是 **17,910,000 mm²**，即 17.91 m²。
residual 的单位随 check type 而变，不是统一的“扣分值”。

`full_gold` 的 7 项与 `explicit` 的 10/8 项不是同一张 rubric：
explicit 添加了原点/open 边界检查，并对 d2 省略要求作了替换。
不要直接拿两个百分比分高低，也不能把 full_gold=3/7 解读为 d2 用户明确要求只有 3 条满足。

## 6. 本例暴露的 evaluator 限制：passed 不保证剩余房间可用

ours 的 d2 Snapshot 将 Bathroom 和 Kitchen 标成 `remainder`，Living Room 标成 `whole`。
当前 `rooms_disjoint` 排除了 remainder rooms，并没有计算、验证 remainder 的有效面积为正。
客厅已经占满整个模块时，另外两间“剩余空间”并不能据此证明具有可用面积。

因此报告原样保留 `passed`，但正确解读是：**通过现有 v1 检查集合，尚未证明空间有效/可用**。
这是真实评测盲点，属于 evaluation 后续应该补的检查；不是让 Planner 改写提示就能替代的工作。
它也限制了上一轮 d2 success 数字能支持的结论，不能据 3/3 宣称布局已经有效可用。

本次只演示和记录，不调整 scorer、不回改历史分数。如果补充 remainder 面积检查，
应升级 protocol 并统一重评所有已保存的方法输出，分别报告旧、新规则结果。

## 7. 本次实际生成的演示文件与验证

本机目录：`runs/evaluation_walkthrough_MIC018_20261119/`（git-ignored）。

- `briefs_for_teammate.json`：两条 ID + description，给生成方的输入视图。
- `evaluator_records.json`：评测方持有的两条 reference records。
- `predictions.json`：两种方法的完整提交，全部来自已有 pilot final_code。
- `one_shot_d1.cs` / `one_shot_d2.cs` / `ours_d1.cs` / `ours_d2.cs`：可读代码副本。
- `report.json`：本次 CLI 生成的正式结果。
- `per_check_and_snapshot.json`：演示用的逐项通过状态及 Snapshot，方便核对物理坐标。

验证：4/4 输出的显式分数、success 与 full-gold success 均与既有 pilot 一致；
给组员的 brief 文件不含 reference 字段；新增 LLM 调用为 0；没有修改 agent/scorer/数据集源文件。
复用这些已保存的 prediction 是流程示范，不能当成新的 held-out 实验。
