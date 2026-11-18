#!/usr/bin/env python3
"""Check that a dataset file follows docs/data_spec.md.

    python3 scripts/check_dataset.py datasets/mic/extracted/dataset.json
    python3 scripts/check_dataset.py datasets/text2mbl/origin/test.json --quirks text2mbl

Errors (exit code 1): missing/duplicate ids, missing fields, code that does not parse or
execute, `coordinate` that does not match what the code builds.
Warnings: well-formedness violations (overlaps, rooms outside hosts, doors off their wall).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.constraints import verify                                                 # noqa: E402
from framework.dsl import parse_program                                                  # noqa: E402
from framework.sim import compare_items, parse_coordinate_string, simulate, snapshot_items  # noqa: E402

REQUIRED = ("id", "description", "code", "coordinate")


def check(records: list[dict], quirks: str | None) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    if not records:
        errors.append("Dataset contains no records")
    ids = Counter(r.get("id") for r in records)
    for dup, n in ids.items():
        if n > 1:
            errors.append(f"id {dup!r} appears {n} times")
    for r in records:
        rid = r.get("id", "?")
        if (r.get("extras") or {}).get("completeness") == "partial":
            errors.append(f"{rid}: partial drawing annotation; complete missing dimensions before using as gold")
        if missing := [k for k in REQUIRED if not r.get(k)]:
            errors.append(f"{rid}: missing {missing}")
            continue
        program, issues = parse_program(r["code"])
        for i in issues:
            errors.append(f"{rid}: line {i.line} does not parse ({i.kind}): {i.message}")
        snap = simulate(program, quirks=quirks)
        for d in snap.diagnostics:
            (errors if d.level == "error" else warnings).append(f"{rid}: {d.sid}: {d.message}")
        if diffs := compare_items(snapshot_items(snap), parse_coordinate_string(r["coordinate"])):
            errors.append(f"{rid}: coordinate does not match the code ({len(diffs)} differences, e.g. {diffs[0]})")
        for res in verify(snap, []).failed:
            warnings.append(f"{rid}: {res.message}")
    return errors, warnings


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", type=Path)
    ap.add_argument("--quirks", choices=["text2mbl"], help="reproduce Text2MBL's coordinate.py bug (for its data only)")
    ap.add_argument("-q", "--quiet", action="store_true", help="print counts only")
    args = ap.parse_args()
    records = json.loads(args.path.read_text())
    errors, warnings = check(records, args.quirks)
    if not args.quiet:
        for line in errors:
            print("ERROR  ", line)
        for line in warnings:
            print("warning", line)
    print(f"{args.path}: {len(records)} records, {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
