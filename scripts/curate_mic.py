"""Build Text2MBL records from reviewed source drawings without extra API calls.

    python scripts/curate_mic.py
    python scripts/curate_mic.py --source-dir datasets/mic/estimated_extractions --allow-estimates

Strict mode retains unknown dimensions in partial drafts. Explicit estimates mode
accepts reviewed schematic annotations and preserves their original transcription.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.pdf2json import Layout, check_layout, json_write, mic_source
from pipeline.text2mbl import ConversionError, make_records


def _known(obj: dict) -> bool:
    return obj.get("basis") in ("printed", "derived") and all(
        isinstance(obj["rectangle"].get(k), (int, float)) and math.isfinite(obj["rectangle"][k])
        for k in ("x", "y", "length", "width"))


def curate(source_dir: Path, output: Path, allow_estimates: bool = False) -> dict:
    drafts, accepted, reviews = [], [], []
    for path in sorted(source_dir.glob("*.audit.json")):
        audit = json.loads(path.read_text())
        relative = Path(audit["source_pdf"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Invalid relative source PDF: {relative}")
        original = Path(__file__).resolve().parents[1] / "datasets/mic/raw_pdfs" / relative
        if not original.is_file() or hashlib.sha256(original.read_bytes()).hexdigest() != audit["sha256"]:
            raise ValueError(f"Source PDF is missing or changed since review: {relative}")
        group, year = mic_source(Path(audit["source_pdf"]))
        source_review = {"pdf": audit["source_pdf"], "mic": group, "scope": audit["scope"],
                         "notes": audit.get("notes", []), "pages": []}
        reviews.append(source_review)
        for page in audit["pages"]:
            page_review = {"page": page["page"], "excluded_views": page.get("excluded_views", []), "layouts": []}
            source_review["pages"].append(page_review)
            if audit["scope"] != "residential_candidate":
                continue
            for i, entry in enumerate(page.get("layouts", []), 1):
                layout = Layout.model_validate(entry["geometry"])
                problems = check_layout(layout, allow_estimates=allow_estimates, tolerance=0)
                problems += entry.get("needs_completion", [])
                source = {"pdf": audit["source_pdf"], "sha256": audit["sha256"], "mic": group,
                          "year": year, "page": page["page"], "layout": i, "split": "unseen_candidate",
                          "view_name": layout.name,
                          "extraction_method": audit["extraction_method"],
                          "overlap_with_text2mbl": "not_yet_verified"}
                base = f"mic_{group}_p{page['page']:03d}_l{i:02d}"
                review = {"id": base, "name": layout.name, "status": "needs_completion", "missing": problems}
                page_review["layouts"].append(review)
                options = entry.get("annotations", {}).get("rooms", {})
                unit_options = entry.get("annotations", {}).get("unit", {})
                approved = entry.get("review_status") == "approved" or (
                    allow_estimates and entry.get("review_status") == "approved_with_estimates")
                if not problems and approved:
                    try:
                        records = make_records(layout.model_dump(), base, source, options, unit_options)
                        if records[0]["extras"]["validation"]["wellformed_warnings"]:
                            raise ConversionError("Well-formedness warnings need explicit drawing review")
                        for record in records:
                            record["extras"]["completeness"] = "complete"
                            estimated = [{"kind": kind, "id": obj.id, "evidence": obj.evidence}
                                         for kind in ("modules", "rooms", "openings")
                                         for obj in getattr(layout, kind) if obj.basis == "estimated"]
                            record["extras"].update(contains_estimates=bool(estimated), estimated_objects=estimated,
                                                    estimation=entry.get("estimation", {}),
                                                    original_transcription=entry.get("original_geometry"))
                            record["extras"]["validation"]["drawing_review"] = (
                                "approved_schematic_with_estimates" if estimated else "approved")
                            record["source"]["split"] = "unseen"
                            record["source"]["annotation_quality"] = "schematic_estimated" if estimated else "measured"
                        accepted.extend(records)
                        review.update(status="schematic_reviewed" if estimated else "geometry_reviewed", missing=[],
                                      estimated_objects=len(estimated))
                        continue
                    except ConversionError as exc:
                        problems.append(str(exc))
                if not problems:
                    problems.append("Drawing review is not approved")
                # This is an auxiliary partial program, never a replacement for the full source geometry.
                known = copy.deepcopy(layout.model_dump())
                known["modules"] = [m for m in known["modules"] if _known(m)]
                module_ids = {m["id"] for m in known["modules"]}
                known["rooms"] = [r for r in known["rooms"] if _known(r)
                                  and (r["module_id"] is None or r["module_id"] in module_ids)]
                room_ids = {r["id"] for r in known["rooms"]}
                known["openings"] = [o for o in known["openings"] if o["basis"] in ("printed", "derived")
                                     and o["offset_mm"] is not None and o["width_mm"] is not None
                                     and (o["room_id"] in room_ids if o["room_id"] is not None
                                          else o["module_id"] in module_ids)]
                options = {k: v for k, v in options.items() if k in room_ids}
                if not known["modules"]:
                    review["draft_status"] = "no_complete_module_geometry"
                    continue
                try:
                    records = make_records(known, base, source, options, unit_options)
                except ConversionError as exc:
                    review["draft_status"] = "conversion_needs_review"
                    problems.append(str(exc))
                    continue
                for record in records:
                    record["extras"].update(completeness="partial", needs_completion=list(problems),
                                            full_source_geometry=layout.model_dump())
                drafts.extend(records)
                review["draft_status"] = "known_geometry_only"
    summary = {"policy": "user_authorized_labelled_estimates" if allow_estimates else "printed_or_derived_only_no_estimates", "source_pdfs": len(reviews),
               "reviewed_pages": sum(len(r["pages"]) for r in reviews),
               "residential_views_needing_completion": sum(
                   l["status"] == "needs_completion" for r in reviews for p in r["pages"] for l in p["layouts"]),
               "partial_draft_records": len(drafts), "complete_records": len(accepted),
               "reviews": reviews}
    # One d1/d2 pair per distinct program within each MIC; preserve every drawn view separately.
    first, unique = {}, []
    for record in accepted:
        key = (record["source"]["mic"], record["code"])
        base = record["id"].rsplit("_", 1)[0]
        first.setdefault(key, base)
        record["extras"]["duplicate_geometry_of"] = None if base == first[key] else first[key]
        if base == first[key]:
            unique.append(record)
    summary.update(all_view_records=len(accepted), deduplicated_records=len(unique),
                   deduplicated_layouts=len(unique) // 2,
                   estimated_records=sum(r["extras"]["contains_estimates"] for r in unique))
    json_write(output / "drafts_known_geometry.json", drafts)
    json_write(output / "needs_completion.json", summary)
    json_write(output / "source_review_report.json", summary)
    # Replace every generated split on each run, even if no layout was accepted.
    json_write(output / "geometry_reviewed.json", accepted)
    json_write(output / "all_views.json", accepted)
    json_write(output / "unseen.json", unique)
    split_dir = output / "unseen_by_mic"
    for stale in split_dir.glob("*.json"):
        stale.unlink()
    for mic in sorted({r["source"]["mic"] for r in unique}):
        json_write(split_dir / f"{mic}.json", [r for r in unique if r["source"]["mic"] == mic])
    print(json.dumps({k: v for k, v in summary.items() if k != "reviews"}, ensure_ascii=False))
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source-dir", type=Path, default=Path("datasets/mic/manual_extractions"))
    ap.add_argument("--output", type=Path, default=Path("datasets/mic/extracted"))
    ap.add_argument("--allow-estimates", action="store_true", help="Accept explicitly reviewed, labelled schematic estimates")
    args = ap.parse_args()
    if not args.source_dir.is_dir() or not list(args.source_dir.glob("*.audit.json")):
        ap.error("No manually reviewed extraction/audit files found")
    curate(args.source_dir, args.output, args.allow_estimates)
