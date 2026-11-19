# 对齐反馈与预算后的真实 LLM pilot

任务日期：2026-11-19。模型：`deepseek:deepseek-flash`，non-thinking，temperature 0。
执行后端为 Python simulator；不涉及 Revit。

**结论：d2 上 ours 通过 3/3，single-agent / unrestricted 各 1/3，one-shot 0/3；d1 上全部 0/3。**
这说明当前闭环能发现、修复部分可执行性和几何问题，也暴露了 Planner 的语义错误。
它不足以证明整体方法可靠，或在新的独立测试集上优于 baseline。

机器可读结果、逐样本分数、预算、源码 hashes 和审计结果：[aligned_llm_pilot.json](aligned_llm_pilot.json)。

## 这次具体比较什么

使用与上次 evaluator controls 相同的 3 个 MIC layout，各有 d1/d2，共 6 条 brief：

- `mic_concrete_MIC0182025_p001_l01_d1/d2`
- `mic_concrete_MIC0192025_p001_l01_d1/d2`
- `mic_steel_MIC0012025_p001_l01_d1/d2`

每条 brief 只调用一次真实 Planner 和 Coder，然后四种方法从完全相同的初始代码、预测需求出发。
Planner 只接收 brief、通用 constraint catalogue，没有 reference code、坐标标注、omission metadata 或训练样例。
不同 brief（包括同一 layout 的 d1/d2）分别生成，互不共享 Planner 输出。
reference 仅用于离线 final scoring 和事后的 Planner 诊断，不提供给修复过程。

| 方法 | 初始条件 | 修复方式 | Gate | Deterministic search |
|---|---|---|---|---|
| one_shot | 共享 brief-only plan + 共享初始代码 | 无 | 不适用 | 无 |
| single_agent | 同上 | 根据失败反馈重写完整程序 | 无 | 无 |
| unrestricted | 同上 | 允许修改任意行的 patch | 无 | 无 |
| ours | 同上 | 失败语句及其直接 anchors 范围内 patch | strict | 有 |

**这是 controlled repair comparison。** `single_agent` 指全文重写的 repair baseline，
共享 Planner 是所有方法共同的预处理，不应把该实验描述为无 Planner 的纯 single-agent 端到端实验。
one_shot 也得到共享 plan，因此不同于旧版的 bare Coder baseline。
后续要比较端到端架构时，需要另外报告独立 Planner/Coder、多个随机运行的结果。

修复了原先 `single_agent.plan=False` 导致仅检查 well-formedness、提前停止的问题。
本入口对所有方法注入同一组 hard requirements；patcher 与 rewriter 都看到完整需求列表和同一 verifier 的失败反馈。
Planner 标成 `assumed=true` 的要求不进入 hard feedback；这个选择不会自动纠正错误的 assumption 标记。
空/无效 hard plan 会记为 shared-generation failure，所有四个 arm 都留在分母，不切换到 GoldPlanner。

当前 scope 实现是 **失败语句 + 一跳父依赖**，不是 README 开头所泛指的所有下游 dependents。
插入新语句仍沿用现有实现：不受替换/删除的 scope 限制。该 pilot 没有改动这些 method 定义。

## 预算与实际消耗

每条 brief、每个 method 的相同上限：5 次 LLM request attempts、60,000 累计 input/output tokens、
每次最多 4,096 output tokens、最多 3 repair rounds、400 次 candidate simulator executions。
初始执行、搜索候选、拒绝的 patch 和接受的修复均计入 simulator 次数；最终独立 scoring 不计入方法的搜索预算。
搜索会为剩余 repair rounds 保留执行额度。所有 HTTP 自动重试关闭；失败调用也计入 attempt 数。

输入 token admission 使用 UTF-8 byte length + 256 的保守估计，响应后以 provider usage 更新。
这不是 provider 的精确 tokenizer；若 provider usage 超过 cap，arm 会标记 accounting error。
无 usage 或 API 错误按保留额度收费，不静默当成零成本。此次所有调用都正常返回 usage，未发生 overrun、截断或 API 错误。

上限相同不代表强制花完相同预算；one-shot 在初始生成后停止。
共享 Planner/Coder 的成本在每个 method 的 counterfactual 成本中各计一次；真实账单只发生一次，单独汇总。

| 方法 | 6 条 brief 的计费口径调用数 | Input+output tokens | Simulator executions |
|---|---:|---:|---:|
| one_shot | 12 | 45,272 | 6 |
| single_agent | 27 | 141,037 | 21 |
| unrestricted | 26 | 90,968 | 20 |
| ours | 20 | 74,131 | 1,216 |

实际网络调用共 **49 次**，input **198,348** + output **17,244** = **215,592 tokens**。
四个 method 表中的共享成本不能相加当作真实账单。没有估算美元费用。
ours 使用更少 LLM tokens，但显著增加 simulator 搜索；因此不能据此宣称总计算成本更低。
所有单个 arm 均满足上限，最大实际 tokens 为 31,680，最大 simulator 次数为 400。

## d1/d2 分开看

`explicit_success` 要求：parse、execute、所有显式需求和 well-formedness 全部通过。
表中满足数只统计显式需求，所以可能出现 8/8 但由于房间重叠而 overall fail。
`full_gold_success` 是完整 reference 重建一致性；d2 没有要求的细节仍计入它，不能拿它当 d2 的需求满足率。

| 方法 | d1 explicit success | d1 显式需求通过数 | d2 explicit success | d2 显式需求通过数 |
|---|---:|---:|---:|---:|
| one_shot | 0/3 | 32/43 | 0/3 | 35/38 |
| single_agent | 0/3 | 32/43 | 1/3 | 22/38 |
| unrestricted | 0/3 | 33/43 | 1/3 | 36/38 |
| ours | 0/3 | 33/43 | 3/3 | 38/38 |

四种方法在 d1、d2 的 full-gold success 都是 0/3。
不同 layout 的需求数不同；上述分数是 pooled counts，JSON 另外提供每个 layout 等权的 macro satisfaction。

### 逐样本显式需求分数

括号内表示 overall success，包括 well-formedness。

| Layout / variant | one_shot | single_agent | unrestricted | ours |
|---|---|---|---|---|
| MIC018 d1 | 9/10 (fail) | 9/10 (fail) | 9/10 (fail) | 9/10 (fail) |
| MIC019 d1 | 17/24 (fail) | 17/24 (fail) | 18/24 (fail) | 18/24 (fail) |
| MIC001 steel d1 | 6/9 (fail) | 6/9 (fail) | 6/9 (fail) | 6/9 (fail) |
| MIC018 d2 | 8/8 (fail) | 8/8 (pass) | 8/8 (pass) | 8/8 (pass) |
| MIC019 d2 | 19/22 (fail) | 6/22 (fail) | 20/22 (fail) | 22/22 (pass) |
| MIC001 steel d2 | 8/8 (fail) | 8/8 (fail) | 8/8 (fail) | 8/8 (pass) |

## 失败分析与可支持的结论

1. **Planner 会把自然语言位置转换成错误的 API 语义。** MIC018 d1 要求门中心距西端 1350 mm，
   Planner 输出 `door(alignment="none", offset=1350)`；但 verifier 中 `none` 表示墙中点，忽略 offset。
   正确的 reference API offset 是 770 mm（该 API 自带 580 mm edge 常量，不是半门宽 405 mm）。
   ours 最后把门移到了墙中点，runtime solved，但与 brief 要求相差 142.5 mm，因此独立 evaluator 仍判失败。
   MIC019 d1 的六扇门也出现同类错误。不能用 runtime solved 代替最终 success。
   d1 中 runtime false-success 计数为 single_agent 1、unrestricted 2、ours 2。

2. **d2 可能被 Planner 加上没有要求的约束。** MIC018 d2 只规定门在哪面墙，Planner 选择了默认居中的 `door`，
   没有使用只验证墙面的 `brief_opening`。MIC019 d2 则生成 `kind="passage"`，而 Snapshot 使用 `hole`。
   `validate` 当前只校验参数名/必需参数，没有 enum 值检查；这两条条件无法满足。
   因此 MIC019 d2 的 ours 已通过独立 evaluator 22/22，但 runtime 仍未 solved，耗尽 3 rounds / 400 executions。

3. **single-agent 的完整重写存在 regression。** MIC019 d2 从初始 19/22 降到 6/22，
   生成的 split/变量依赖出现错误，Unit、rooms 和 openings 随之失效。
   三个 d2 样本 accepted-state transitions 累计新增显式需求失败：single-agent 16 次，unrestricted 7 次，ours 0 次。
   这是逐步 regression 事件数，包含后来可能修回的错误，不是失败样本数或去重后的约束数。

4. **Gate 保护已有结果，也不能保证修复成功。** steel MIC001 d1 的 Bathroom 同时需要正确的 x/y 位置。
   single-agent 重复原方案；patcher 把 east offset 改成 north offset，纠正 y 时丢失 x，仍然失败，gate 拒绝。
   两条显式门位置要求又被 Planner 错标为 assumptions，不在 runtime hard feedback 中。
   所有方法最后都是 6/9，不能把这一失败归因于 baseline 预算不足。

当前结果支持“在这三个 d2 layout 上，带 search/gate 的组合能避免部分全文重写破坏并修复几何问题”。
它不区分 search、scope 和 gate 各自的贡献；需要 no-search/no-gate/no-scope ablations 才能归因。
没有在看到结果后改变 rubric、prompt、样本或预算再挑选较好的一轮。

## 复现、验证与边界

```bash
python -m framework.aligned_eval --llm deepseek:deepseek-flash \
  --out runs/aligned_pilot_new --workers 2
python -m pytest tests/test_aligned_eval.py tests/test_brief_eval.py \
  tests/test_framework.py tests/test_sim.py tests/test_dsl.py -q
```

API key 使用环境变量 `DEEPSEEK_API_KEY` 或本机 git-ignored `.env`。
输出目录必须不存在，避免覆盖或静默恢复导致重复计费/挑选结果。
DeepSeek endpoint 与 non-thinking 参数依据 [官方 Chat Completions 文档](https://api-docs.deepseek.com/api/create-chat-completion/)。
模型名是服务端 alias，不是可永久复现的固定权重版本；temperature 0 也不保证 bitwise deterministic。

验证：49 项测试通过；24/24 arm 完成；49/49 API attempts 成功，无截断；
相同样本四个方法的 initial-code/constraint hashes 一致；全部预算检查通过；运行源文件 hashes 与 manifest 一致。
局部测试涵盖共享输入、single-agent 的需求反馈、API failure accounting、token admission、simulator cap、空 Planner、
预算终止时保留最后 accepted state。未运行依赖未下载大文件的全仓库数据/渲染测试。

本机 raw prompts/replies、共享代码和完整结果保存在 `runs/aligned_deepseek_pilot_20261119/`，由 `.gitignore` 排除；
提交的 JSON 只含汇总、分数、配置、hashes 和小型诊断，不含原始数据或完整生成代码。

这些样本虽然位于 `unseen.json`，但前一轮已经用于 evaluator 调试，**不是新的 blind holdout**。
只有 3 个独立 layout、单模型、单次共享生成；d1/d2 是配对观测，不能当 6 个独立布局。
测量和 reference 仍包含 `schematic_estimated`，没有现场尺寸验证。
评价覆盖 nominal Snapshot 的显式布局约束和 well-formedness；不覆盖家具可用性、净面积、法规合规或 Revit 成功率。

下一步应先解决通用接口语义：把门的自然语言中心位置与 API offset 分离、校验 enum、检查 Planner coverage/assumptions。
然后冻结版本，使用未参与上述调试的 MIC groups 和多次生成再评估；当前这一轮保留作未经挑选的失败证据。
