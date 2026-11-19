# 交给 agent/framework 组员的问题清单

来源：2026-11-19 的 [真实 DeepSeek pilot](../results/aligned_llm_pilot.md)，模型 `deepseek-flash`，
共享 brief-only Planner / 初始代码，3 个 layout 的 d1/d2，共 24 个 method-sample 结果。
这份清单是故障证据和待核查项，**本次 evaluation 工作没有实现下面的 agent 修改**。
参考交付接口：[evaluation protocol](../evaluation_protocol.md)。

## A01 — Planner 的门中心与 API offset 语义错配

- 样本：`mic_concrete_MIC0182025_p001_l01_d1`。
- Brief：门中心距 Module 1 南墙西端 1350 mm。
- 实际 Planner 输出：`door(host="Module 1", side="south", alignment="none", offset=1350)`。
- 接口含义：`alignment="none"` 是墙中点；module door 的西端中心距离等于 `offset + 580`。
  因此该 brief 对应 API `alignment="west", offset=770`，不是 offset=1350，也不是减半门宽 405。
- 影响：ours runtime solved，但门被移到墙中点，与 brief 相差 142.5 mm，独立 evaluation 仍为 9/10。
  MIC019 d1 的六个门条件出现同类问题。
- 归属：Planner/接口语义 owner。Evaluation 保留实际位置偏差和失败证据；不替换模型输出。
- 验收建议：新增不同 host、墙端、中心距离的独立样例，检查 requirement 语义与最终 Snapshot 位置一致。

## A02 — d2 被额外要求默认居中

- 样本：`mic_concrete_MIC0182025_p001_l01_d2`。
- Brief 只说明 host 与墙面；Planner 使用 `door(host=..., side=...)`，其默认 alignment 会要求居中。
- 影响：合法但不居中的 reference 被 runtime graph 拒绝；修复浪费在 brief 未要求的目标上。
- 归属：Planner owner。Evaluation 主指标只检查 brief 保留的信息，不把默认 API 参数当作用户需求。
- 验收建议：给同一 brief 配置多个合法门位置，均应满足 runtime 的显式需求，不使用 reference 位置提示模型。

## A03 — Planner requirement enum 未校验

- 样本：`mic_concrete_MIC0192025_p001_l01_d2`。
- 实际输出：两条 `brief_opening(..., kind="passage")`；Snapshot 的合法 opening kind 是 `door` / `hole`。
- 当前共享 `validate` 检查参数名和必需字段，没有检查 enum value。
- 影响：两条 runtime 条件无法满足；ours 的独立评分已达到 22/22，但 runtime 不结束，直到 3 rounds / 400 executions。
- 归属：Planner requirement schema / runtime verifier owner，需协调修正，不能只改最后的评分报告。
- 与 evaluation 区分：最终代码中非法 `direction="diagonal"` 已由现有 DSL parser 判 invalid；
  这不代表 Planner JSON 的 enum 校验也已经完成。
- 验收建议：在生成需求图的接口上明确拒绝/处理非法枚举；不要让无法满足的条件进入 repair loop。

## A04 — 明确需求被错误标成 assumptions

- 样本：`mic_steel_MIC0012025_p001_l01_d1`。
- 两条明确写出的门位置被 Planner 标成 `assumed=true`，没有进入共享 hard feedback。
- 影响：runtime 不再追踪这两条显式要求，最终 evaluator 仍会扣分。这是质量问题，不是修改评分标准的理由。
- 归属：Planner owner。Evaluation 需要独立标注，不能只拿 predicted requirement graph 当最终 rubric。
- 验收建议：检查明确语句的 coverage 与 assumed 标记；此处仅有个案证据，尚未提供完整 Planner precision/recall benchmark。

## A05 — 全文重写的 regression 与无效依赖

- 样本：`mic_concrete_MIC0192025_p001_l01_d2`，single-agent。
- 初始显式需求为 19/22，最终 6/22；split ratio / 变量绑定及语法错误导致 Unit、rooms、openings 连锁失败。
- 归属：Coder/Rewriter/framework owner。是否增加 gate、修复约束或改变策略属于他们的方法设计，不属于评价器调参。
- Evaluation 提供 parse/exec diagnostics 与最终需求失败；要统计每一步 regression，需提交完整 accepted trajectory。

## A06 — 中心坐标房间修复未成功

- 样本：`mic_steel_MIC0012025_p001_l01_d1`。
- Bathroom 需要二维位置；single-agent 重复原代码，patcher 将 east offset 改成 north offset，修 y 时丢失 x。
- 影响：修复仍失败，gate 拒绝，最终各方法保持 6/9。
- 归属：Coder/Repairer owner。Evaluation 只报告期望与实际位置、未通过的 `room_center`。

## 组间接口待确认

上一轮比较将 shared Planner/initial code 作为共同预处理，single-agent 是全文重写的 repair baseline。
它不能自动等同于“无 Planner 的纯单 agent”端到端定义。由团队确认正式 baseline 定义、共同预算和提交 trajectory 格式；
Evaluation 不再调整其 preset、调用次数或反馈逻辑。

组员可以先按最终代码提交格式交付，评分器不要求他们采用我们的生成入口。
这些 MIC 样本已经用于调试，修复后应使用冻结版本和新的 held-out source groups 验证，保留本轮失败记录。
完整 prompt/response 仍在本机 ignored runs；本清单仅摘录必要的故障证据，未自动发送外部消息。
