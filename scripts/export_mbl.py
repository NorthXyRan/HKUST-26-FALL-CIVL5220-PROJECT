#!/usr/bin/env python3
"""Validate local Text2MBL data and export one evaluator split per dataset."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import mkstemp
import os

from check_dataset import check

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ("mic", "gni", "mendeley")
SPLIT = Path("extracted/unseen.json")


def load_records(dataset: Path) -> tuple[list[dict], int]:
    if dataset.name == "mic":
        # Curate MiC from its reviewed drawing annotations with curate_mic.py.
        records = json.loads((dataset / SPLIT).read_text(encoding="utf-8"))
        if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
            raise ValueError("MiC extracted/unseen.json must be an array of record objects")
        return records, 0

    pdfs = {p.stem: p for p in (dataset / "panels").glob("*.pdf") if p.is_file()}
    files = {p.stem: p for p in (dataset / "extracted/by_pdf").glob("*.json") if p.is_file()}
    if not pdfs or pdfs.keys() != files.keys():
        missing = ", ".join(sorted(pdfs.keys() - files.keys()))
        extra = ", ".join(sorted(files.keys() - pdfs.keys()))
        raise ValueError(f"Expected one JSON per PDF in {dataset}. Missing JSONs: {missing or 'none'}. "
                         f"JSONs without PDFs: {extra or 'none'}.")

    eligible = []
    skipped = 0
    for stem, path in sorted(files.items()):
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or record.get("id") != stem:
            raise ValueError(f"{path} must hold one record with id {stem!r}")
        expected = pdfs[stem].relative_to(dataset).as_posix()
        if record.get("source", {}).get("pdf") != expected:
            raise ValueError(f"{path} must refer to {expected}")
        extras = record.get("extras") or {}
        if extras.get("evaluation_eligible") is False or extras.get("completeness") == "partial":
            skipped += 1
        else:
            eligible.append(record)
    return eligible, skipped


def write_split(destination: Path, records: list[dict]) -> None:
    data = json.dumps(records, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if destination.is_file() and json.loads(destination.read_text(encoding="utf-8")) == records:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = mkstemp(dir=destination.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(data)
        temp.chmod(0o644)
        temp.replace(destination)
    finally:
        temp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("datasets", metavar="DATASET", nargs="*",
                        help="mic, gni or mendeley. Defaults to all three.")
    parser.add_argument("--datasets-root", type=Path, default=ROOT / "datasets")
    parser.add_argument("--output-root", type=Path,
                        help="Write splits below this directory instead of the input datasets root")
    args = parser.parse_args()
    output = args.output_root or args.datasets_root
    names = tuple(dict.fromkeys(args.datasets)) or DATASETS
    if invalid := set(names) - set(DATASETS):
        parser.error("Unknown dataset(s): " + ", ".join(sorted(invalid)))
    packages = []
    for name in names:
        try:
            records, skipped = load_records(args.datasets_root / name)
            errors, warnings = check(records, quirks=None)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            parser.exit(1, f"ERROR {name}: {exc}\n")
        if errors:
            parser.exit(1, "".join(f"ERROR {name}: {msg}\n" for msg in errors))
        packages.append((name, records, skipped, len(warnings)))

    for name, records, skipped, warnings in packages:
        destination = output / name / SPLIT
        write_split(destination, records)
        print(f"{name}: {len(records)} records, 0 errors, {warnings} warnings, "
              f"{skipped} excluded. {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
