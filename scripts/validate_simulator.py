#!/usr/bin/env python3
"""Validate parser + simulator against the Text2MBL gold data.

For every record: parse `code`, simulate it, and compare module/unit/room rectangles with
the record's `coordinate` field.  Run from the repo root:

    python3 scripts/validate_simulator.py            # both styles, Text2MBL-compatible mode
    python3 scripts/validate_simulator.py --faithful # C#-faithful mode (no coordinate.py quirk)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.dsl import parse_program                                   # noqa: E402
from framework.sim import compare_items, parse_coordinate_string, simulate, snapshot_items  # noqa: E402

# Records whose `coordinate` field does not describe their own code/description
# (checked by hand on 2026-11-11; the code matches the description).
KNOWN_BAD_GOLD = {"concrete_43_d1", "concrete_43_d2"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("datasets/text2mbl"))
    ap.add_argument("--faithful", action="store_true", help="disable the coordinate.py unit quirk")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    quirks = None if args.faithful else "text2mbl"
    unexpected = 0
    for style in ("origin", "positional"):
        stats: Counter = Counter()
        for split in ("train", "dev", "test"):
            for rec in json.loads((args.data / style / f"{split}.json").read_text()):
                program, issues = parse_program(rec["code"])
                if issues:
                    stats["parse_issues"] += 1
                    if args.verbose:
                        print(f"[{style}] {rec['id']}: parse: {issues[0].message}")
                    continue
                snap = simulate(program, quirks=quirks)
                if snap.failed:
                    stats["exec_errors"] += 1
                diffs = compare_items(snapshot_items(snap), parse_coordinate_string(rec["coordinate"]))
                if not diffs:
                    stats["match"] += 1
                elif rec["id"] in KNOWN_BAD_GOLD:
                    stats["known_bad_gold"] += 1
                else:
                    stats["mismatch"] += 1
                    if quirks:
                        unexpected += 1
                    if args.verbose:
                        print(f"[{style}] {rec['id']}: {diffs[:3]}")
                stats["warnings"] += sum(d.level == "warning" for d in snap.diagnostics)
        total = sum(stats[k] for k in ("parse_issues", "match", "known_bad_gold", "mismatch"))
        print(f"{style:10s} records={total} " + " ".join(f"{k}={v}" for k, v in sorted(stats.items())))
    return 1 if unexpected else 0


if __name__ == "__main__":
    raise SystemExit(main())
