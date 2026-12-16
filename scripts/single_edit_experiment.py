#!/usr/bin/env python3
"""Change one statement in each of the 1,291 reference programs and score what survives.

Reproduces the single-edit results in the final report (Table 2 and Figure 17). No language model.

    python3 scripts/single_edit_experiment.py            # writes results/single_edit.json
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from evaluate_plans import box_overlap, evaluate_programs          # noqa: E402
from framework.agents.agents import corrupt                        # noqa: E402
from framework.constraints import norm                             # noqa: E402
from framework.dsl import parse_program, print_program             # noqa: E402
from framework.sim import simulate, snapshot_items                 # noqa: E402

DATASETS = ("mic", "gni", "mendeley", "shaw")
LENGTH_GROUPS = ((1, 10), (11, 30), (31, 100), (101, None))


def load_records(dataset: str) -> list[dict]:
    folder = ROOT / "datasets" / dataset / "extracted"
    if dataset == "mic":  # d1 and d2 share one program, so score each drawn view once
        return [r for r in json.loads((folder / "all_views.json").read_text()) if r["id"].endswith("_d1")]
    return [json.loads(p.read_text()) for p in sorted((folder / "by_pdf").glob("*.json"))]


def edit_once(code: str, dataset: str, record_id: str) -> str:
    rng = random.Random(f"mbl-control:0:{dataset}:{record_id}")
    for _ in range(128):
        edited = corrupt(code, 1, rng)
        if edited != code:
            return edited
    raise ValueError(f"No single edit found for {dataset}/{record_id}")


def matched_ious(reference, edited) -> list[float]:
    """IoU of same-name boxes, paired in descending order of overlap."""
    groups = [defaultdict(list), defaultdict(list)]
    for rows, group in zip((reference, edited), groups):
        for name, *box in rows:
            group[norm(name)].append(tuple(box))
    result = []
    for name in groups[0].keys() & groups[1].keys():
        pairs = []
        for i, a in enumerate(groups[0][name]):
            for j, b in enumerate(groups[1][name]):
                shared = box_overlap(a, b)
                union = a[2] * a[3] + b[2] * b[3] - shared
                if union:
                    pairs.append((shared / union, i, j))
        used_a, used_b = set(), set()
        for iou, i, j in sorted(pairs, reverse=True):
            if i not in used_a and j not in used_b:
                used_a.add(i)
                used_b.add(j)
                result.append(iou)
    return result


def score() -> list[dict]:
    rows = []
    for dataset in DATASETS:
        for record in load_records(dataset):
            program, _ = parse_program(record["code"])
            if not simulate(program).live_modules():
                continue  # three GNI views have no usable module geometry
            omitted = (record.get("extras") or {}).get("omitted") or []
            edited = edit_once(print_program(program), dataset, record["id"])
            scores, reference, changed = evaluate_programs(
                (record["code"], omitted, record["id"]), (edited, [], record["id"]), 0.5, 50)
            a, b = snapshot_items(reference), snapshot_items(changed)
            rows.append({"dataset": dataset, "statements": len(program.stmts), "scores": scores,
                         "iou": {k.lower(): matched_ious(a[k], b[k]) for k in a}})
    return rows


def summarize(rows: list[dict]) -> dict:
    def f1(key: str) -> float:
        s = [r["scores"][key] for r in rows]
        return round(200 * sum(x["matches"] for x in s)
                     / sum(x["reference_count"] + x["prediction_count"] for x in s), 2)

    def iou(key: str) -> float:
        values = [v for r in rows for v in r["iou"][key]]
        return round(100 * sum(values) / len(values), 2)

    kept = [r["scores"]["reference_requirements"]["pass"] for r in rows]
    violated = [bool(r["scores"]["new_hard_wellformedness_failures"]) for r in rows]
    return {"plans": len(rows), "instance_f1": f1("instance_f1"), "argument_f1": f1("argument_f1"),
            "module_iou": iou("module"), "unit_iou": iou("unit"), "room_iou": iou("room"),
            "broke_a_requirement": kept.count(False), "new_geometric_violation": sum(violated),
            "kept_everything": sum(k and not v for k, v in zip(kept, violated))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "single_edit.json")
    out = parser.parse_args().out
    rows = score()
    result = {"datasets": {d: summarize([r for r in rows if r["dataset"] == d]) for d in DATASETS},
              "pooled": summarize(rows), "by_length": []}
    for low, high in LENGTH_GROUPS:
        group = [r for r in rows if low <= r["statements"] <= (high or float("inf"))]
        violated = sum(bool(r["scores"]["new_hard_wellformedness_failures"]) for r in group)
        result["by_length"].append({
            "statements": f"{low}-{high}" if high else f"over {low - 1}", "plans": len(group),
            "mean_instance_f1": round(100 * sum(r["scores"]["instance_f1"]["f1"] for r in group) / len(group), 2),
            "new_violation_percent": round(100 * violated / len(group), 2)})
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
