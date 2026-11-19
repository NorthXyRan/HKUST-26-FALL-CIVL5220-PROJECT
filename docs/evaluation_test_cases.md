# Evaluator 测试案例与验收记录

目的：验证评分和输入契约，不优化生成模型。测试 fixtures 是程序内手写的 synthetic layout，
并对现有 78 条 reference 做 replay；没有新增或修改团队数据标注。

## 必须满足的行为

| 测试内容 | 预期 | 主要测试位置 |
|---|---|---|
| 正确 reference | d1/d2 explicit 与 full-gold 均通过 | `test_brief_eval.py::test_all_current_records_replay` |
| 换一套实体名、ID 的新 synthetic 样本 | 同一评分器直接通过，不依赖 E02 / pilot ID | `test_evaluation_contract.py::test_reference_and_renamed_unseen_entities_pass` |
| 门移动 150 mm | d1 失败，d2 在仍合法时通过；full-gold 失败 | `test_brief_eval.py::test_paired_controls` |
| 门中心误差 ±50 mm 与超出边界 | ≤50 通过，超出失败；d2 不要求省略位置 | `test_door_tolerance_boundary_is_frozen` |
| 模块尺寸误差 ±1 mm 与超出边界 | module_size 按 1 mm 阈值判定 | `test_module_size_tolerance_boundary` |
| 改变 d2 省略的房间尺寸 | d2 可以通过，d1/full-gold 失败 | `test_d2_omitted_room_geometry_can_differ_but_wrong_host_cannot` |
| 改房间名称、host 或门所在墙 | d2 仍需失败，不能把省略理解成删除所有要求 | `test_d2_still_requires_opening_wall_and_room_identity` 及上项 |
| d1 open 边界被改变、初始 origin 被移动 | 失败并定位到对应 check | `test_brief_eval.py` 中 boundary/origin tests |
| 全部显式需求满足，但新增房间重叠 | satisfaction 可为 1，success 必须 false | `test_full_requirement_score_does_not_override_overlap_failure` |
| d2 门越墙距离 1 mm / 1.001 mm | 前者通过，后者 well-formedness 失败，即使需求通过 | `test_d2_door_position_is_free_but_wall_fit_is_required` |
| 房间重叠/越界面积在 1000 mm² 及超出边界 | ≤1000 可通过，超出则失败；不误当距离阈值 | `test_overlap_area_threshold_is_area_not_distance` / `test_outside_area_threshold` |
| 缺失、空白、非法 enum、执行失败 | 分别记录 missing/empty/parse/exec；全部保留分母 | `test_statuses_and_missing_outputs_stay_in_denominators` |
| 不同需求数的样本 | micro 与 macro 分开；缺失样本算失败 | `test_macro_and_micro_and_fixed_denominators` |
| 提交对象代替代码、未知 ID、空方法集合、版本错误 | 拒绝 submission，不静默变成零分记录 | contract validation tests |
| reference 描述漂移、omission 不匹配、reference 自己失败 | annotation error，拒绝 batch，不归咎于模型 | `test_annotation_errors_are_not_model_failures` |
| 重复 JSON key、NaN/Infinity、数值溢出、损坏 JSON | 明确报输入错误 | `test_strict_json_loader_rejects_ambiguous_input` |
| CLI 文件输入输出、重复写同一路径 | 正常评分；已有报告不覆盖 | `test_cli_offline_roundtrip_and_no_overwrite` |

没有标文件前缀的函数均在 `tests/test_evaluation_contract.py`。
这些测试不证明全部建筑有效性；未覆盖范围必须按 protocol 的限制解释。

## 复现命令

```bash
python -m pytest tests/test_evaluation_contract.py tests/test_brief_eval.py \
  tests/test_aligned_eval.py tests/test_framework.py tests/test_sim.py tests/test_dsl.py -q
```

原有 agent/framework 测试只作为 compatibility regression checks，没有改其逻辑或 prompts。
最终验证：**93 passed**（其中本轮新增 44 个 parametrized test cases）。
补充越界边界测试时，曾发现 synthetic fixture 的 outward corner offset 会被现有 simulator 忽略；
已改用 central-point overload，并先断言实际 Snapshot 越界量，再检验评分阈值。未改动 simulator。

## 本次离线验收

将前一轮已保存的 6 条 brief × 4 种方法 = 24 个最终代码作为纯 prediction 输入，重新通过本入口评分。
这是 saved-output replay，没有重新调用 DeepSeek、选择候选、修改 rubric 或再次做 generation 实验。

检查逐条 explicit passed/total、success、full-gold success，以及每个 d1/d2 分组的聚合结果。
结果应与已发布 [真实 LLM pilot](results/aligned_llm_pilot.md) 一致：

| 方法 | d1 通过 | d2 通过 |
|---|---:|---:|
| one_shot | 0/3 | 0/3 |
| single_agent | 0/3 | 1/3 |
| unrestricted | 0/3 | 1/3 |
| ours | 0/3 | 3/3 |

机器可读验收摘要：[evaluation_contract_validation.json](results/evaluation_contract_validation.json)。
详细回放产物保存在本机 git-ignored `runs/evaluation_contract_20261119/`；原始生成输出不重复提交。
这次增加的是可独立使用的 evaluation contract 和诊断状态，不将旧结果宣称为新的 benchmark。
