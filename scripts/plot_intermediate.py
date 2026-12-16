#!/usr/bin/env python3
"""Compute and plot the pooled intermediate MBL benchmark.

Reuse the repository's single-edit control generator, evaluator, and renderer.
The scorer consumes the dataset MBL code directly and keeps scores in memory.

    python scripts/plot_intermediate.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random

from evaluate_plans import code_prf, evaluate_programs, summarize_boxes
from framework.agents.agents import corrupt
from framework.dsl import parse_program, print_program
from framework.sim import simulate
from plot_intermediate_mbl_benchmark import PUBLISHED, Series, draw_bars

DATASETS = ("mic", "gni", "mendeley")
IOU_CATEGORIES = ("module", "unit", "room")
F1_CATEGORIES = ("instance_f1", "argument_f1")
CONTROL_SEED = 0
BOX_MATCH_THRESHOLD = 0.5
OPENING_TOLERANCE_MM = 50


def load_reference_records(datasets_dir: Path, dataset: str) -> list[dict]:
    extracted = datasets_dir / dataset / "extracted"
    if dataset == "mic":
        records = json.loads((extracted / "all_views.json").read_text(encoding="utf-8"))
        # The d1 and d2 descriptions share geometry. Score each drawn view once.
        records = [record for record in records if record["id"].endswith("_d1")]
    else:
        records = [json.loads(path.read_text(encoding="utf-8"))
                   for path in sorted((extracted / "by_pdf").glob("*.json"))]
    if not records:
        raise ValueError(f"No {dataset} reference MBL records found in {extracted}")
    if len({record["id"] for record in records}) != len(records):
        raise ValueError(f"Duplicate reference record IDs in {dataset}")
    return records


def make_control(code: str, dataset: str, record_id: str) -> str:
    """Use the same reproducible one-statement perturbation as the earlier run."""
    rng = random.Random(f"mbl-control:{CONTROL_SEED}:{dataset}:{record_id}")
    for _ in range(128):
        edited = corrupt(code, 1, rng)
        if edited != code:
            return edited
    raise ValueError(f"Could not produce a single-edit control for {dataset}/{record_id}")


def score_datasets(datasets_dir: Path) -> list[dict]:
    rows = []
    for dataset in DATASETS:
        scored = 0
        for record in load_reference_records(datasets_dir, dataset):
            record_id = record["id"]
            code = record["code"]
            program, issues = parse_program(code)
            snapshot = simulate(program)
            if issues or not snapshot.ok:
                raise ValueError(f"Invalid reference MBL in {dataset}/{record_id}")
            if not snapshot.live_modules():
                print(f"Skipping {dataset}/{record_id} because it has no reference module geometry.")
                continue

            control = make_control(print_program(program), dataset, record_id)
            omissions = (record.get("extras") or {}).get("omitted") or []
            scores, _, _ = evaluate_programs(
                (code, omissions, record_id), (control, [], record_id),
                BOX_MATCH_THRESHOLD, OPENING_TOLERANCE_MM,
            )
            rows.append(scores)
            scored += 1
        if not scored:
            raise ValueError(f"No reference module geometry was available for {dataset}")
        print(f"{dataset}: scored {scored} plan views")
    return rows


def pool_scores(cases: list[dict]) -> Series:
    """Pool intersection/union areas and code match counts across the plans."""
    iou = []
    for category in IOU_CATEGORIES:
        boxes = [case["boxes_by_category"][category] for case in cases]
        score = summarize_boxes(boxes)["matched_iou"]
        if score is None:
            raise ValueError(f"No matched component geometry available for {category}")
        iou.append(score * 100)

    f1 = []
    for metric in F1_CATEGORIES:
        scores = [case[metric] for case in cases]
        reference_count = sum(score["reference_count"] for score in scores)
        prediction_count = sum(score["prediction_count"] for score in scores)
        matches = sum(score["matches"] for score in scores)
        score = code_prf(reference_count, prediction_count, matches)["f1"]
        if score is None:
            raise ValueError(f"No code items available for {metric}")
        f1.append(score * 100)

    return Series("Ours", "#285570", "#1D3D53", "", tuple(iou), tuple(f1))


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--datasets-dir", type=Path, default=project / "datasets")
    parser.add_argument("--out-dir", type=Path, default=project / "report")
    args = parser.parse_args()

    try:
        cases = score_datasets(args.datasets_dir)
        series = (pool_scores(cases), *PUBLISHED)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        draw_bars(series, "iou", ("Module", "Unit", "Room"), "IoU",
                  args.out_dir / "intermediate_pooled_component_iou.png")
        draw_bars(series, "f1", ("Instance", "Argument"), "F1 (%)",
                  args.out_dir / "intermediate_pooled_code_f1.png")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(1, f"Could not plot the intermediate benchmark: {exc}\n")

    print(f"Pooled {len(cases)} plans. Figures saved to {args.out_dir.resolve()}")


if __name__ == "__main__":
    main()
