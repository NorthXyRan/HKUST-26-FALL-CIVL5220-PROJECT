"""Offline evaluation contract. No agents, generation, repair, network or API keys.

python -m framework.evaluation --dataset records.json --predictions predictions.json --out report.json
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

from .brief_eval import score_record
from .constraints.core import TOL, DOOR_TOL

PROTOCOL = "mic-explicit-brief-v1"
SUBMISSION_VERSION = "mic-code-predictions-v1"
STATUSES = ("passed", "failed_checks", "parse_error", "execution_error", "empty_prediction", "missing_prediction")


class EvaluationInputError(ValueError):
    """Dataset/submission contract failure; do not report it as a model score."""


def _reject_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise EvaluationInputError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise EvaluationInputError(f"non-finite JSON number: {value}")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        _reject_constant(value)
    return number


def load_json(path):
    """Reject duplicate IDs/method keys before JSON could silently overwrite them."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                          object_pairs_hook=_reject_duplicates, parse_constant=_reject_constant, parse_float=_finite_float)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise EvaluationInputError("invalid JSON: " + type(exc).__name__) from None


def _hash_json(value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _validate_records(records):
    if not isinstance(records, list) or not records:
        raise EvaluationInputError("dataset must be a nonempty record list")
    ids = set()
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise EvaluationInputError(f"dataset[{index}] must be an object")
        for key in ("id", "description", "code"):
            if not isinstance(record.get(key), str) or not record[key].strip():
                raise EvaluationInputError(f"dataset[{index}].{key} must be a nonempty string")
        rid = record["id"]
        if rid in ids:
            raise EvaluationInputError(f"duplicate record ID: {rid}")
        ids.add(rid)
        extras = record.get("extras")
        if (not isinstance(extras, dict) or extras.get("description_variant") not in ("d1", "d2")
                or not isinstance(extras.get("omitted"), list)):
            raise EvaluationInputError(f"{rid}: controlled d1/d2 extras with omitted list required")
        if "source" in record and not isinstance(record["source"], dict):
            raise EvaluationInputError(f"{rid}: source must be an object")
        try:
            reference = score_record(record, record["code"])
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            raise EvaluationInputError(f"{rid}: invalid/unsupported annotation ({exc})") from None
        if not reference["explicit"]["success"] or not reference["full_gold"]["success"]:
            raise EvaluationInputError(f"{rid}: reference fails checks; resolve annotation before scoring")
    return ids


def _validate_submission(submission, ids):
    if not isinstance(submission, dict) or set(submission) != {"schema_version", "methods"}:
        raise EvaluationInputError("submission requires exactly schema_version and methods")
    if submission["schema_version"] != SUBMISSION_VERSION:
        raise EvaluationInputError("unsupported submission schema_version")
    methods = submission["methods"]
    if not isinstance(methods, dict) or not methods:
        raise EvaluationInputError("methods must be a nonempty method-to-predictions object")
    for method, predictions in methods.items():
        if not isinstance(method, str) or not method.strip() or not isinstance(predictions, dict):
            raise EvaluationInputError("each method needs a nonempty name and an ID-to-code object")
        if set(predictions) - ids:
            raise EvaluationInputError(f"{method}: unknown prediction IDs: {sorted(set(predictions)-ids, key=str)}")
        if any(not isinstance(code, str) for code in predictions.values()):
            raise EvaluationInputError(f"{method}: predictions must be code strings; null/Snapshot/objects not accepted")
    return methods


def _status(code, result):
    if code is None:
        return "missing_prediction"
    if not code.strip():
        return "empty_prediction"
    explicit = result["explicit"]
    if not explicit["parse_ok"]:
        return "parse_error"
    if not explicit["exec_ok"]:
        return "execution_error"
    return "passed" if explicit["success"] else "failed_checks"


def _summarize(rows):
    groups = []
    for method in sorted({r["method"] for r in rows}):
        for variant in ("d1", "d2"):
            selected = [r for r in rows if r["method"] == method and r["variant"] == variant]
            if not selected:
                continue
            n = len(selected)
            counts = Counter(r["status"] for r in selected)
            explicit = [r["explicit"] for r in selected]
            passed, total = sum(s["passed"] for s in explicit), sum(s["constraints"] for s in explicit)
            groups.append({"method":method, "variant":variant, "expected":n,
                "submitted":n-counts["missing_prediction"], "status_counts":{k:counts[k] for k in STATUSES},
                "explicit_successes":counts["passed"], "explicit_success_rate":counts["passed"]/n,
                "explicit_passed":passed, "explicit_total":total,
                "explicit_micro_satisfaction":passed/total if total else None,
                "explicit_macro_satisfaction":sum(s["satisfaction"] for s in explicit)/n,
                "full_gold_successes":sum(r["full_gold"]["success"] for r in selected),
                "full_gold_success_rate":sum(r["full_gold"]["success"] for r in selected)/n,
                "wellformed_failures":sum(len(s["wellformed_failures"]) for s in explicit)})
    return groups


def _source_hashes():
    root = Path(__file__).resolve().parents[1]
    paths = [Path(__file__).resolve(), root/"framework/brief_eval.py", root/"framework/core.py", root/"pipeline/text2mbl.py"]
    for folder in ("constraints", "dsl", "sim"):
        paths.extend((root/"framework"/folder).glob("*.py"))
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def evaluate_submission(records, submission):
    """Score every supplied method on every supplied record; never generate/repair outputs.

    Unsupported annotations/submission schemas reject the batch. Missing, empty or
    malformed model programs remain in denominators. Internal exceptions propagate
    instead of being silently converted into model failures.
    """
    ids = _validate_records(records)
    methods = _validate_submission(submission, ids)
    rows = []
    for method, predictions in sorted(methods.items()):
        for record in records:
            code = predictions.get(record["id"])
            result = score_record(record, code if code is not None else "")
            rows.append({"method":method, "status":_status(code, result),
                         "prediction_sha256":hashlib.sha256(code.encode()).hexdigest() if code is not None else None,
                         **result})
    return {"protocol_version":PROTOCOL, "mode":"offline_provided_code",
            "record_ids":[r["id"] for r in records], "dataset_content_sha256":_hash_json(records),
            "submission_content_sha256":_hash_json(submission), "evaluator_sources_sha256":_source_hashes(),
            "thresholds":{"geometry_mm":TOL, "door_center_mm":DOOR_TOL,
                          "overlap_or_outside_area_mm2":TOL*1000, "thresholds_changed":False},
            "groups":_summarize(rows), "rows":rows,
            "not_evaluated":["planner_quality", "furniture_usability", "clear_floor_area", "building_code_compliance",
                             "revit_execution", "runtime_budget", "repair_regressions_without_trajectory"],
            "annotation_scope":"controlled d1/d2 only; schematic estimates are not measured ground truth"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--predictions", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("output already exists; choose a new path")
    try:
        report = evaluate_submission(load_json(args.dataset), load_json(args.predictions))
    except EvaluationInputError as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"protocol_version":PROTOCOL, "groups":report["groups"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
