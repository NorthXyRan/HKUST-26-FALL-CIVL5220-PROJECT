# Evaluation-only protocol / 接口与评分规则

版本：`mic-explicit-brief-v1`；提交格式：`mic-code-predictions-v1`；整理日期：2026-11-19。

本模块接收已经生成的最终代码，独立计分。组员保留自己的 Planner、Coder、repair 和运行方式。
Evaluation 不调用 LLM、不提供生成需求图、不修改输出、不选择更优候选，也不运行 Revit。
责任边界、测试清单和 agent 问题分别见 [测试案例](evaluation_test_cases.md) 与
[组员交接清单](handoffs/agent_findings_20261119.md)。

## 1. 使用入口

```bash
python -m framework.evaluation \
  --dataset datasets/mic/extracted/unseen.json \
  --predictions runs/my_predictions.json \
  --out runs/my_evaluation.json
```

或者在 Python 中调用：

```python
from framework.evaluation import evaluate_submission, load_json
report = evaluate_submission(load_json("records.json"), load_json("predictions.json"))
```

`--dataset` 中的所有 record 都进入分母；不自动限制为此前 6 个 pilot 样本。
若只评一个预先选定的 subset，请给出仅包含该 subset 的 record-list JSON，并记录选择依据。
所有 method 评分同一组 ID。已有输出文件不覆盖；失败的 schema/annotation preflight 不写成绩。

各入口的区别：

| 入口 | 用途 | 会生成/修复方案吗 |
|---|---|---|
| `framework.evaluation` | 本协议：提交最终代码，离线评分 | 否 |
| `framework.brief_eval.score_record` | 现有底层单条评分函数 | 否 |
| `framework.brief_pilot` | 先前固定 6 条的诊断 controls / prediction scoring | 否 |
| `framework.aligned_eval` | 先前共享 plan/initial code 的 repair experiment | 会调用 LLM |
| `framework.eval` | 原始端到端实验入口及 legacy metrics | 取决于配置 |

不要把最后两个实验入口当成组员提交结果所必需的接口。本轮没有改变它们或 agent 逻辑。

## 2. 输入契约

### Dataset：沿用团队 record schema

仍是 JSON record list，保留 `id / description / code / coordinate / source / extras`。
本协议读取：

| 字段 | 要求/用途 |
|---|---|
| `id` | 非空、唯一；用于匹配 prediction，不依赖命名中是否含 E02 等样本特征 |
| `description` | 非空；须与当前 controlled-description 生成规则一致 |
| `code` | evaluator-only reference Text2MBL code；不可作为生成系统的输入 |
| `extras.description_variant` | `d1` 或 `d2` |
| `extras.omitted` | 必须是 list；d1 为 `[]`，d2 与受控描述的省略标注一致 |
| `source.annotation_quality` | 原样传到结果，区分 schematic estimates 与其他标注来源 |
| `coordinate` / 其他 metadata | 允许保留；本协议使用 reference program 的 simulator Snapshot，不以 coordinate 字符串再次计分 |

Preflight 对所有 reference 检查：可解析、可执行、描述/省略标注一致、reference 能通过显式需求及 well-formedness。
任一 reference 不合格，整个 batch 报 `EvaluationInputError`，先处理数据标注；不计为模型失败。
全量数据验收仍可使用团队 `scripts/check_dataset.py`；本接口不是它的替代品。

当前只支持这一受控 d1/d2 数据格式。自由文本改写、没有 omission 标注的其他数据集会明确拒绝，
不能将本协议称为已经能理解任意建筑 brief。新增样本若满足同一格式，可直接评分；新增格式需独立人工标注/适配。

### Predictions：方法名 → record ID → 最终代码字符串

```json
{
  "schema_version": "mic-code-predictions-v1",
  "methods": {
    "team_method_a": {
      "example_d1": "Module m = new Module(\"M\", initial_point, 4000, 6000);"
    },
    "team_method_b": {}
  }
}
```

这里的 `example_d1` 必须替换成提交 dataset 中的真实 ID；片段仅展示格式，不是该 ID 的标准答案。
正式 JSON Schema：[evaluation_submission.schema.json](schemas/evaluation_submission.schema.json)。
runtime 额外检查 record ID 是否属于当前 dataset。

- 方法名由提交者提供，本模块不限定 baseline 名称，也不替组员决定 baseline 实现。
- 代码可以包含换行；仅支持团队 Text2MBL C# subset，不是任意可执行 C#。
- 某个 ID 缺失：记为 `missing_prediction`，仍在分母中。空字符串：`empty_prediction`。
- `null`、Snapshot object、数组等非字符串值：整个 submission schema error，避免静默转换成空代码。
- 未知 ID、重复 JSON key、重复 dataset ID、NaN/Infinity/浮点溢出：明确拒绝。
- 不接收 Planner constraints、runtime solved、模型自评分等字段；这些字段不能覆盖独立评分依据。

### Snapshot 边界

内部链路：提交代码 → 团队 DSL parser → Python simulator → 现有 `Snapshot` → verifier → 本协议结果。
Snapshot 沿用 `framework/sim/snapshot.py`，单位 **mm**，x 朝东、y 朝北；Rect 的 x/y 是西南角，
length 沿 x、width 沿 y。开口使用 `door/hole` 和 `north/south/east/west`，保留 host 与 sid。
`coordinate` 中的包围盒不能替代 openings、diagnostics、failed 等信息。

**v1 不开放外部 Snapshot JSON 提交。** 当前通过现有 parser/simulator 构造 Snapshot，保留 parse/exec 证据。
以后若增加 Snapshot 输入，需另外明确 enum、单位、host 引用、唯一标识、执行状态和 provenance 校验，
不能直接信任外部 JSON 中的 `ok=true`。

## 3. 评分规则

| 项目 | d1 | d2 |
|---|---|---|
| 模块尺寸、位置、相对关系 | 检查明确给出的内容 | 保留给出的内容；模块-only 特例按 omitted 标注放宽尺寸 |
| Unit 成员/占用条带 | 检查 reference 对应的显式要求 | 同样检查保留要求 |
| 房间名称与 host | 检查 | 必须保留，不能因省略尺寸而允许房间消失或换 host |
| 房间形状、位置、尺寸、open 边界 | 检查 d1 中陈述的要求 | 被省略时不要求复制 reference 几何 |
| 门 | 检查指定墙面和中心位置 | 检查指定 host 墙面上存在门；不默认居中 |
| Passage | 检查指定墙面和开口区间 | 检查指定 host 墙面上存在 `hole`；不强制省略的区间 |
| parse / execute / well-formedness | 必须通过 | 必须通过，省略需求不等于允许重叠、越界等错误 |

主指标 `explicit_success`：显式需求集合非空、所有需求通过、没有 parse/exec 错误，且没有 hard well-formedness 失败。
每条显式需求等权，不额外设人工权重或总分 8/8。
`explicit.satisfaction = passed / constraints` 只是需求满足比例，**不能代替整体通过**。
例如 8/8 需求满足，但两间房重叠，仍应判失败。

辅助指标 `full_gold` 使用完整 reference-derived requirement graph，衡量被省略细节也一致的程度。
它不是完整图形逐像素相同，也不是 d2 的主指标；d2 的合理不同布局可以 explicit pass、full_gold fail。

### 冻结的容差（本轮没有调参）

| 检查 | 当前阈值 | 边界规则 |
|---|---:|---|
| 一般坐标/尺寸、墙面固定坐标、开口越墙距离 | 1 mm | 对应 residual ≤ 1 可通过 |
| 门中心沿墙位置 | 50 mm | residual ≤ 50 可通过 |
| 模块/房间重叠面积、房间越界面积 | 1000 mm² = 0.001 m² | area > 1000 判失败 |

最后一项来自现有实现 `TOL * 1000`，是面积阈值，**不能称为 1 mm 的距离容差**。
这些是当前实现约定，不是施工验收或法规标准。本轮仅加边界测试，未按模型结果挑阈值。
若以后调整，应先说明依据、用独立 controls 校准、升级协议版本，然后重评所有方法；不只重评某个 baseline。

### 门位置的计分语义

评测比较实际 Snapshot 中的门中心。Text2MBL API 的 `offset` 与自然语言中心距离不同：
module 门采用 `centre_distance = offset + 580 mm`，room 门采用 `offset + 576.2 mm`；
东/北端对齐则从对应墙端反向测量。门宽固定 810 mm，不用 405 mm 代替上述 API 常量。
`alignment="none"` 表示墙中点，offset 不决定中心位置。
这是记录接口语义，修正 Planner 的转换代码由 agent owner 负责。

## 4. 输出与汇总

顶层返回 protocol、输入内容 hashes、evaluator 源码 hashes、阈值、`rows`、`groups` 和未评价范围。
每条 row 包括 method、ID、variant、status、prediction hash、`explicit`、`full_gold`、annotation quality。
`failed` / `wellformed_failures` 保留 cid、type、message、residual、subjects、sids，供组员定位；无穷 residual 写成 JSON `null`。
原始生成代码不复制到评分报告。

互斥 status 按以下优先级确定；详尽失败项仍全部保留：

| status | 含义 |
|---|---|
| `missing_prediction` | 该方法没有提交该 ID |
| `empty_prediction` | 提交了空/全空白字符串 |
| `parse_error` | 程序不符合 DSL；例如代码里的非法 direction enum |
| `execution_error` | DSL 已解析，但执行失败，如不合法 split ratio |
| `failed_checks` | 可解析、可执行，但需求或 well-formedness 失败 |
| `passed` | 满足主指标的全部条件 |

数据/标注错误是 batch-level exception，不属于上表。内部 evaluator 异常也向外报告，不吞掉后伪装成模型失败。
部分程序即使有错误，仍可能满足一些需求；保留 partial score，但 success 为 false。

每个 method × variant 分组分别给出：

- `expected`：当前 dataset 该 variant 的全部记录数；缺失/空/错误输出不从分母剔除。
- `submitted`、各 status 数量、explicit/full-gold successes 与 success rate。
- micro satisfaction：所有记录 passed 总和 / constraints 总和。
- macro satisfaction：先计算每条记录的 satisfaction，再等权平均。
- wellformed_failures：失败事件数量，不能当作独立样本数。

不合并 d1/d2 成一个主成功率，不把两种描述当成两个独立 source layout。
本接口只接收最终代码，因此不从它推断 LLM 成本、budget adherence 或 repair regression；这些需要另外的调用/trajectory 记录。

## 5. 当前覆盖范围与已知限制

- Snapshot 覆盖 nominal module/unit/room/opening 几何。没有家具、净面积、可达性、门扇开启碰撞、法规或 Revit 评分。
- well-formedness 的 overlap 检查排除 remainder rooms，按当前 simulator 的 region 语义处理，不等于全面面积可用性检验。
  当前也未检查 remainder 的有效面积为正；MIC018 的已有 d2 输出中，Living Room 占整个模块、
  另外两个房间为 remainder，仍能通过 v1。见 [完整演示与具体盲点](evaluation_walkthrough_MIC018.md)。
  该 pass 不证明房间实际可用；补充规则时须升级协议、统一重评并保留历史结果。
- d2 开口条件目前是存在性检查；同一 host/side/kind 的重复语句不做一对一数量匹配。
  d1 沿用共享 verifier 的物理墙面几何匹配，d2 沿用明确 host/side 匹配；复杂共墙归属另需专项验证。
- 未实现对所有额外对象、重复实体名或不被 brief 约束的几何的全面惩罚；不能从 pass 推断“没有任何多余内容”。
- 本轮没有修改共享 verifier、parser、simulator 或 Planner catalogue。上述限制作为 evaluator 后续工作记录，
  不通过修改 agent 来掩盖，也不悄悄重写旧实验分数。
- schematic_estimated reference 是标注假设，不是原图实测事实；保留 provenance。
- 已经用来调试的 MIC groups 不能再称为 blind holdout。扩展评测时按 MIC/source design 划分并冻结版本。

本轮验证证据：[测试案例与离线回放](evaluation_test_cases.md)。
