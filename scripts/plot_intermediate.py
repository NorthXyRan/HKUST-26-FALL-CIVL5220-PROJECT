#!/usr/bin/env python3
"""Compute the intermediate and by-site MBL benchmark figures.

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
from plot_intermediate_mbl_benchmark import OURS_STYLE, PUBLISHED, Series, draw_bars

DATASETS = ("mic", "gni", "mendeley", "shaw")
IOU_CATEGORIES = ("module", "unit", "room")
F1_CATEGORIES = ("instance_f1", "argument_f1")
CONTROL_SEED = 0
BOX_MATCH_THRESHOLD = 0.5
OPENING_TOLERANCE_MM = 50
SITE_STYLES = {
    # Only the display names are swapped. Each key still selects its own scores.
    "mic": ("Mend...", "darkorange", "#944900", ""),
    "gni": ("GNI", "royalblue", "#182B65", "//"),
    "mendeley": ("MiC", "#007256", "#C2E9DD", "x"),
    "shaw": ("Shaw", "#964F8E", "#F4D8F0", "."),
}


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


def score_datasets(datasets_dir: Path) -> dict[str, list[dict]]:
    datasets = {}
    for dataset in DATASETS:
        rows = []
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
        if not rows:
            raise ValueError(f"No reference module geometry was available for {dataset}")
        datasets[dataset] = rows
        print(f"{dataset}: scored {len(rows)} plan views")
    return datasets


def pool_scores(cases: list[dict], style=OURS_STYLE, *, equal_component_iou=False) -> Series:
    """Pool code counts and compute IoU by matched component or pooled area."""
    iou = []
    for category in IOU_CATEGORIES:
        boxes = [case["boxes_by_category"][category] for case in cases]
        if equal_component_iou:
            count = sum(box["name_matched"] for box in boxes)
            score = sum(box["matched_iou_sum"] for box in boxes) / count if count else None
        else:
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

    return Series(*style, tuple(iou), tuple(f1))


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--datasets-dir", type=Path, default=project / "datasets")
    parser.add_argument("--out-dir", type=Path, default=project / "report")
    args = parser.parse_args()

    try:
        datasets = score_datasets(args.datasets_dir)
        cases = [case for rows in datasets.values() for case in rows]
        pooled = pool_scores(cases, equal_component_iou=True)
        intermediate = (pooled, *PUBLISHED)
        by_site = tuple(pool_scores(datasets[dataset], SITE_STYLES[dataset]) for dataset in DATASETS)
        method = "Reference versus one deterministic edited MBL statement per plan."
        pooled_metadata = {"Description": f"{method} Pooled across MiC, GNI, Mendeley, and Shaw."}
        iou_metadata = {"Description": (
            f"{method} Ours is the arithmetic mean of matched component IoUs across MiC, GNI, "
            "Mendeley, and Shaw, computed separately for each category. The Text2MBL "
            "series are the published area-pooled IoUs."
        )}
        site_labels = ", ".join(f"{SITE_STYLES[name][0]} displays {name} data" for name in DATASETS)
        site_metadata = {"Description": f"{method} Display labels: {site_labels}."}
        args.out_dir.mkdir(parents=True, exist_ok=True)
        draw_bars(intermediate, "iou", ("Module", "Unit", "Room"), "IoU",
                  args.out_dir / "intermediate_mbl_component_iou.png", metadata=iou_metadata)
        draw_bars(intermediate, "f1", ("Instance", "Argument"), "F1 (%)",
                  args.out_dir / "intermediate_mbl_code_f1.png", metadata=pooled_metadata)
        draw_bars(by_site, "iou", ("Module", "Unit", "Room"), "IoU",
                  args.out_dir / "iou.png", metadata=site_metadata)
        draw_bars(by_site, "f1", ("Instance", "Argument"), "F1 (%)",
                  args.out_dir / "f1.png", metadata=site_metadata)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(1, f"Could not plot the intermediate benchmark: {exc}\n")

    for name, series in [("ours", pooled), *zip(DATASETS, by_site)]:
        iou = ", ".join(f"{score:.2f}" for score in series.iou)
        f1 = ", ".join(f"{score:.2f}" for score in series.f1)
        print(f"{name}: IoU ({iou}), F1 ({f1})")
    print(f"Pooled {len(cases)} plans. Figures saved to {args.out_dir.resolve()}")


if __name__ == "__main__":
    main()
