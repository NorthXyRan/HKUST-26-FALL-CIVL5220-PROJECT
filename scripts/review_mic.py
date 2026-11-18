#!/usr/bin/env python3
"""Check the curated MiC handoff and produce a report and browsable layout preview.

    python scripts/review_mic.py

Checks source provenance and preserved dimensioned geometry in addition to the
standard dataset checker. The preview depicts simulator geometry, not Revit output.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import sys
import textwrap
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.dsl import parse_program
from framework.sim import Rect, simulate
from pipeline.pdf2json import json_write
from pipeline.text2mbl import make_records
from scripts.check_dataset import check


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate(root: Path) -> dict:
    out = root / "extracted"
    errors, warnings, file_reports = [], [], []
    unique, views = read(out / "unseen.json"), read(out / "all_views.json")
    for path in [out / "unseen.json", out / "all_views.json", *sorted((out / "unseen_by_mic").glob("*.json"))]:
        records = read(path)
        e, w = check(records, None)
        errors.extend(e)
        warnings.extend(w)
        file_reports.append({"file": str(path.relative_to(out)), "records": len(records),
                             "errors": len(e), "warnings": len(w)})
    groups = sorted({r["source"]["mic"] for r in unique})
    split_records = [r for mic in groups for r in read(out / "unseen_by_mic" / f"{mic}.json")]
    if sorted(split_records, key=lambda r: r["id"]) != sorted(unique, key=lambda r: r["id"]):
        errors.append("MIC files do not partition unseen.json exactly")
    if read(out / "geometry_reviewed.json") != views:
        errors.append("geometry_reviewed.json differs from all_views.json")
    source_index, fingerprints, preserved_views, preserved_numbers = {}, 0, 0, 0
    preserved_rooms, preserved_openings = 0, 0
    for path in sorted((root / "estimated_extractions").glob("*.audit.json")):
        audit, original = read(path), read(root / "manual_extractions" / path.name)
        source = root / "raw_pdfs" / audit["source_pdf"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != audit["sha256"]:
            errors.append(f"Source fingerprint changed: {source.name}")
        else:
            fingerprints += 1
        for page, before_page in zip(audit["pages"], original["pages"], strict=True):
            for i, (entry, before) in enumerate(zip(page.get("layouts", []), before_page.get("layouts", []), strict=True), 1):
                key = (audit["source_pdf"], page["page"], i)
                source_index[key] = entry
                if entry["original_geometry"] != before["geometry"]:
                    errors.append(f"Original transcription changed: {key}")
                else:
                    preserved_views += 1
                after = entry["geometry"]
                for kind in ("modules", "rooms", "openings"):
                    by_id = {o["id"]: o for o in after[kind]}
                    for obj in before["geometry"][kind]:
                        if kind == "modules":
                            for field, value in obj["rectangle"].items():
                                if value is not None:
                                    if by_id[obj["id"]]["rectangle"][field] != value:
                                        errors.append(f"Known module value changed: {key} {obj['id']} {field}")
                                    else:
                                        preserved_numbers += 1
                        elif obj["basis"] in ("printed", "derived"):
                            fields = ("rectangle",) if kind == "rooms" else ("wall", "offset_mm", "width_mm", "module_id", "room_id")
                            if obj["id"] not in by_id or any(by_id[obj["id"]][k] != obj[k] for k in fields):
                                errors.append(f"Dimensioned {kind} changed: {key} {obj['id']}")
                            elif kind == "rooms":
                                preserved_rooms += 1
                            else:
                                preserved_openings += 1
    pairs = defaultdict(list)
    for record in views:
        source = record["source"]
        key = (source["pdf"], source["page"], source["layout"])
        pairs[key].append(record)
    if set(pairs) != set(source_index):
        errors.append("Source views and dataset views do not correspond exactly")
    first, expected_unique = {}, []
    for key, records in pairs.items():
        entry = source_index[key]
        base = records[0]["id"].rsplit("_", 1)[0]
        annotations = entry.get("annotations", {})
        expected = make_records(entry["geometry"], base, room_options=annotations.get("rooms"),
                                unit_options=annotations.get("unit"))
        if len(records) != 2 or {r["extras"]["description_variant"] for r in records} != {"d1", "d2"}:
            errors.append(f"Expected one d1/d2 pair: {key}")
            continue
        for actual, reference in zip(records, expected):
            if any(actual[k] != reference[k] for k in ("description", "code", "coordinate")):
                errors.append(f"Record differs from its reviewed annotation: {actual['id']}")
            if actual["extras"]["original_transcription"] != entry["original_geometry"]:
                errors.append(f"Record lost original transcription: {actual['id']}")
            if not actual["extras"].get("contains_estimates") or actual["extras"].get("completeness") != "complete":
                errors.append(f"Missing estimate/completeness label: {actual['id']}")
            if actual["extras"]["validation"]["revit_validated"]:
                errors.append(f"Unexpected native Revit validation claim: {actual['id']}")
            duplicate_key = (actual["source"]["mic"], actual["code"])
            first.setdefault(duplicate_key, base)
            if base == first[duplicate_key]:
                expected_unique.append(actual)
    if expected_unique != unique:
        errors.append("unseen.json is not the canonical within-MIC deduplication of all_views.json")
    return {
        "status": "passed" if not errors and not warnings else "needs_review",
        "quality": "schematic_estimated", "intended_split": "unseen_evaluation",
        "records": len(unique), "layout_programs": len(unique) // 2,
        "all_view_records": len(views), "drawn_residential_views": len(pairs),
        "estimated_records": sum(r["extras"]["contains_estimates"] for r in unique),
        "mic_groups": dict(sorted(Counter(r["source"]["mic"] for r in unique).items())),
        "source_pdf_fingerprints_verified": fingerprints,
        "original_transcriptions_preserved": preserved_views,
        "known_module_coordinates_and_dimensions_preserved": preserved_numbers,
        "dimensioned_bathroom_rectangles_preserved": preserved_rooms,
        "dimensioned_entry_openings_preserved": preserved_openings,
        "checked_files": file_reports, "errors": errors, "warnings": warnings,
        "limits": [
            "Unmeasured geometry is a labelled plan-proportion estimate, without a measured error bound.",
            "Door centres are preserved; door widths use Text2MBL's 810 mm family. Source widths remain in extras.",
            "Room-level schematic geometry omits fixtures, facade/window details and internal cubicle partitions.",
            "Closed module interfaces remain as drawn; connectivity after site assembly is not inferred.",
            "Native Revit execution has not been performed.",
            "Overlap with the original Text2MBL source designs has not been verified.",
            "Keep all MIC groups and both descriptions reserved for evaluation; d2 omission-aware scoring is separate.",
        ],
    }


def svg(record: dict) -> str:
    program, _ = parse_program(record["code"])
    snap = simulate(program)
    bounds = Rect.bbox([m.rect for m in snap.modules])
    scale = min(620 / bounds.length, 470 / bounds.width)
    width, height = bounds.length * scale + 60, bounds.width * scale + 70
    x = lambda v: 30 + (v - bounds.x) * scale
    y = lambda v: 25 + (bounds.y2 - v) * scale
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:g} {height:g}" role="img" aria-label="Estimated layout">']

    def rect(r, fill, stroke, dash="", stroke_width=1):
        parts.append(f'<rect x="{x(r.x):g}" y="{y(r.y2):g}" width="{r.length*scale:g}" height="{r.width*scale:g}" '
                     f'fill="{fill}" stroke="{stroke}" stroke-width="{stroke_width}" stroke-dasharray="{dash}"/>')

    def label(px, py, value, size=11):
        parts.append(f'<text x="{x(px):g}" y="{y(py):g}" text-anchor="middle" font-family="sans-serif" '
                     f'font-size="{size}">{html.escape(value)}</text>')

    for module in snap.modules:
        rect(module.rect, "#f1f2f4", "none")
    for unit in snap.units:
        for part in unit.parts:
            rect(part, "#e6f0e6", "none")
    regular = [r for r in snap.rooms if r.kind != "remainder"]
    for room in regular:
        fill = "#dbeafe" if "bath" in room.name.lower() else "#ffedd5" if "kitchen" in room.name.lower() else "#e2e8f0"
        rect(room.rect, fill, "#53616d", "4 3" if room.open else "")
    for module in snap.modules:
        rect(module.rect, "none", "#374151", "", 1.5)
    for opening in snap.openings:
        if opening.side in ("north", "south"):
            a, b = (x(opening.start), y(opening.fixed)), (x(opening.end), y(opening.fixed))
        else:
            a, b = (x(opening.fixed), y(opening.start)), (x(opening.fixed), y(opening.end))
        color = "#dc2626" if opening.kind == "door" else "#15803d"
        parts.append(f'<line x1="{a[0]:g}" y1="{a[1]:g}" x2="{b[0]:g}" y2="{b[1]:g}" stroke="white" stroke-width="5"/>')
        parts.append(f'<line x1="{a[0]:g}" y1="{a[1]:g}" x2="{b[0]:g}" y2="{b[1]:g}" stroke="{color}" stroke-width="3"/>')
    for room in snap.rooms:
        cx, cy = room.rect.x + room.rect.length/2, room.rect.y + room.rect.width/2
        short = {"Unlabelled Main Room": "Room A", "Unlabelled Remaining Room": "Room B",
                 "Unlabelled South Room": "South Room", "Unlabelled Room 1": "Room 1"}.get(room.name, room.name)
        lines = textwrap.wrap(short, max(8, int(room.rect.length*scale/6)))
        if room.kind == "remainder":
            # Keep the label's entire box inside a remaining module region, clear of interfaces/rooms.
            tw = (max(map(len, lines))*5.5 + 12) / scale
            th = (len(lines)*12 + 12) / scale
            candidates = [(room.rect.x + room.rect.length*i/20, room.rect.y + room.rect.width*j/20)
                          for i in range(2, 19) for j in range(2, 19)]
            candidates.sort(key=lambda p: (p[0]-cx)**2 + (p[1]-cy)**2)
            def fits(p):
                box = Rect(p[0]-tw/2, p[1]-th/2, tw, th)
                return (room.rect.contains(box) and any(part.contains(box) for part in snap.units[0].parts)
                        and not any(r.rect.overlap_area(box) > 0 for r in regular))
            cx, cy = next((p for p in candidates if fits(p)), (cx, cy))
        for i, line in enumerate(lines):
            label(cx, cy - (i - (len(lines)-1)/2)*12/scale, line, 10)
    parts.append('</svg>')
    return "".join(parts)


def preview(records: list[dict]) -> str:
    cards = []
    for a, b in zip(records[::2], records[1::2]):
        src = a["source"]
        link = f'../raw_pdfs/{src["pdf"]}#page={src["page"]}'
        dimensions = " · ".join(f"{html.escape(m['name'])}: {m['rectangle']['length']:g} × {m['rectangle']['width']:g} mm"
                                for m in a["extras"]["source_geometry"]["modules"])
        cards.append(f'<article><h2>{html.escape(src["mic"])} · p{src["page"]} · {html.escape(src["view_name"])}</h2>'
                     f'<p><a href="{html.escape(link)}">Source PDF</a> · {html.escape(a["id"].rsplit("_",1)[0])}</p>'
                     f'{svg(a)}<p>{dimensions}</p><details><summary>Descriptions and code</summary><p><b>d1:</b> {html.escape(a["description"])}</p>'
                     f'<p><b>d2:</b> {html.escape(b["description"])}</p><pre>{html.escape(a["code"])}</pre></details></article>')
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><title>MiC estimated layout review</title>'
            '<style>body{font:15px/1.5 sans-serif;margin:30px;color:#17212b;background:#f5f6f8}h1{font-size:24px}'
            'main{display:grid;grid-template-columns:repeat(auto-fit,minmax(350px,1fr));gap:22px}'
            'article{padding:20px;background:white;border:1px solid #d6dce2;border-radius:10px}h2{font-size:16px}'
            'svg{display:block;width:100%;height:430px}pre{overflow:auto;font-size:11px}details p{font-size:13px}'
            'a{color:#1d4ed8}</style><h1>MiC estimated layout review</h1>'
            f'<p>{len(records)//2} program layouts / {len(records)} briefs. North is up. All layouts contain labelled estimates; these are simulator previews.</p>'
            '<p>Blue: bathroom · orange: kitchen · pale green: remaining dwelling · grey: excluded/other space. '
            '<span style="color:#dc2626">Red: 810 mm door</span> · <span style="color:#15803d">Green: passage</span>. '
            'Dashed room boundaries are open. Module joints retain their source dimensions. '
            'Room A/B are shortened neutral names; full names appear in the descriptions.</p><main>'
            + "".join(cards) + '</main></html>')


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path("datasets/mic"))
    args = ap.parse_args()
    report = validate(args.root)
    json_write(args.root / "extracted/validation_report.json", report)
    print(json.dumps({k: report[k] for k in ("status", "records", "layout_programs", "errors", "warnings")}))
    if report["errors"] or report["warnings"]:
        return 1
    (args.root / "extracted/layout_review.html").write_text(preview(read(args.root / "extracted/unseen.json")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
